#!/usr/bin/env python3
"""gx80cam.py - Panasonic GX80 (firmware v1.2 + NOVA) -> Linux virtual webcam (v4l2loopback).   pass eveCAM, 19 Nov 2026

Sources (pick one with --source):
  test            synthetic colour bars + moving box + counter (no camera needed)
  file:PATH       MJPEG file (concatenated JPEGs), a directory of *.jpg, or '-' / 'pipe' = MJPEG on stdin
  usb             camera over the USB cable (04da:2370 vendor interface): NOVA's usbcam ring, read with the
                  firmware's CBW "E2" bulk memory read (map/webcam.md). UNTESTED ON HARDWARE.
  wifi[:IP]       camera's own Wi-Fi remote live view (cam.cgi?mode=startstream + UDP JPEG). No firmware mod
                  needed. UNTESTED WITH A REAL CAMERA (tested only against the built-in protocol simulator).
Sinks (--sink):
  v4l2            write YUYV (or MJPEG with --v4l2-mjpeg) frames straight into a v4l2loopback device (--device)
  ffmpeg          pipe the stream into ffmpeg (default output: -f v4l2 DEVICE; override with --ffmpeg-out)
  file:PATH       store the stream (MJPEG: concatenated JPEGs; raw: frames as received)
  http[:[HOST:]PORT]  MJPEG over HTTP (multipart) - for OBS / OBS Virtual Camera on Windows and macOS
  null            statistics only
Examples:
  sudo modprobe v4l2loopback devices=1 video_nr=10 card_label="GX80" exclusive_caps=1
  ./gx80cam.py --source usb --start mjpeg --sink v4l2 --device /dev/video10
  ./gx80cam.py --source wifi:192.168.54.1 --sink ffmpeg --device /dev/video10
  ./gx80cam.py --source test --sink file:/tmp/t.mjpeg --frames 60
  ./gx80cam.py --selftest
Python: needs Pillow + numpy for the native v4l2 sink / raw frames / test source (the project venv has both);
the ffmpeg sink works with neither for MJPEG sources.
"""
import argparse, ctypes, ctypes.util, fcntl, glob, io, os, select, socket, struct, subprocess, sys, threading, time
import urllib.parse, urllib.request, uuid

try:
    import numpy as np
except ImportError:
    np = None
try:
    from PIL import Image, ImageDraw
except ImportError:
    Image = None


# ------------------------------------------------------------------------------------------------ frames / helpers
class Frame:
    __slots__ = ('fmt', 'w', 'h', 'stride', 'data', 'seq', 't')

    def __init__(self, fmt, w, h, data, seq=0, stride=0, t=None):
        self.fmt, self.w, self.h, self.data, self.seq, self.stride = fmt, w, h, data, seq, stride
        self.t = time.time() if t is None else t


def log(*a):
    print('[gx80cam]', *a, file=sys.stderr, flush=True)


def jpeg_dims(b):
    """(w, h) from the SOFn marker of a baseline/progressive JPEG, or None."""
    if len(b) < 4 or b[0] != 0xff or b[1] != 0xd8:
        return None
    i = 2
    while i + 9 < len(b):
        if b[i] != 0xff:
            i += 1
            continue
        m = b[i + 1]
        if m in (0xd8, 0x01) or 0xd0 <= m <= 0xd7:
            i += 2
            continue
        if m == 0xff:
            i += 1
            continue
        ln = (b[i + 2] << 8) | b[i + 3]
        if m in (0xc0, 0xc1, 0xc2, 0xc3, 0xc9, 0xca, 0xcb):
            return (b[i + 7] << 8) | b[i + 8], (b[i + 5] << 8) | b[i + 6]
        if m == 0xda:
            return None
        i += 2 + ln
    return None


def split_jpegs(buf):
    """Yield complete JPEGs from a bytearray (consumed in place). Scans SOI..EOI; markers inside entropy-coded data
    are byte-stuffed (FF 00) so FF D9 only appears as EOI (thumbnails in APP1 are skipped by walking the headers)."""
    while True:
        s = buf.find(b'\xff\xd8')
        if s < 0:
            del buf[:max(0, len(buf) - 1)]
            return
        if s:
            del buf[:s]
        # walk header segments up to SOS so that an embedded EXIF thumbnail's EOI is not taken for ours
        i = 2
        while i + 4 <= len(buf):
            if buf[i] != 0xff:
                break
            m = buf[i + 1]
            if m == 0xda or m == 0xd9:
                break
            if m == 0xff:
                i += 1
                continue
            i += 2 + ((buf[i + 2] << 8) | buf[i + 3])
        if i + 4 > len(buf):
            return
        e = buf.find(b'\xff\xd9', i)
        if e < 0:
            return
        yield bytes(buf[:e + 2])
        del buf[:e + 2]


def _need(mod, what):
    if mod is None:
        raise SystemExit('this needs %s (install Pillow and numpy, or use --sink ffmpeg)' % what)


_LIM_Y = _LIM_C = None


def _limited_luts():
    global _LIM_Y, _LIM_C
    if _LIM_Y is None:
        x = np.arange(256, dtype=np.int32)
        _LIM_Y = (16 + (x * 219 + 127) // 255).astype(np.uint8)
        _LIM_C = (128 + ((x - 128) * 224 + (127 if True else 0)) // 255).clip(16, 240).astype(np.uint8)
    return _LIM_Y, _LIM_C


def ycc444_to_yuyv(y, cb, cr, limited=True):
    """full-range planar 4:4:4 (h x w uint8) -> packed YUYV bytes (chroma = mean of each pixel pair)."""
    h, w = y.shape
    w2 = w & ~1
    y, cb, cr = y[:, :w2], cb[:, :w2].astype(np.uint16), cr[:, :w2].astype(np.uint16)
    u = ((cb[:, 0::2] + cb[:, 1::2] + 1) >> 1).astype(np.uint8)
    v = ((cr[:, 0::2] + cr[:, 1::2] + 1) >> 1).astype(np.uint8)
    if limited:
        ly, lc = _limited_luts()
        y, u, v = ly[y], lc[u], lc[v]
    out = np.empty((h, w2 * 2), np.uint8)
    out[:, 0::4], out[:, 1::4], out[:, 2::4], out[:, 3::4] = y[:, 0::2], u, y[:, 1::2], v
    return out.tobytes()


def jpeg_to_yuyv(data, w, h, limited=True):
    _need(Image, 'Pillow'); _need(np, 'numpy')
    im = Image.open(io.BytesIO(data))
    im.draft('YCbCr', (w, h))
    im = im.convert('YCbCr')
    if im.size != (w, h):
        im = im.resize((w, h), Image.BILINEAR)
    a = np.asarray(im)
    return ycc444_to_yuyv(a[:, :, 0], a[:, :, 1], a[:, :, 2], limited)


def nv16_to_yuyv(data, w, h, stride, swap_uv=False, limited=False):
    """camera MONW frame: Y plane (stride x h) then interleaved CbCr plane (stride x h), 4:2:2."""
    _need(np, 'numpy')
    a = np.frombuffer(data, np.uint8, count=stride * h * 2)
    y = a[:stride * h].reshape(h, stride)[:, :w]
    c = a[stride * h:].reshape(h, stride)[:, :w]
    u, v = (c[:, 1::2], c[:, 0::2]) if swap_uv else (c[:, 0::2], c[:, 1::2])
    if limited:
        ly, lc = _limited_luts()
        y, u, v = ly[y], lc[u], lc[v]
    out = np.empty((h, w * 2), np.uint8)
    out[:, 0::4], out[:, 1::4], out[:, 2::4], out[:, 3::4] = y[:, 0::2], u, y[:, 1::2], v
    return out.tobytes()


def yuyv_to_jpeg(data, w, h, q=85):
    _need(Image, 'Pillow'); _need(np, 'numpy')
    a = np.frombuffer(data, np.uint8).reshape(h, w * 2)
    y = a[:, 0::2]
    u = np.repeat(a[:, 1::4], 2, axis=1)
    v = np.repeat(a[:, 3::4], 2, axis=1)
    im = Image.fromarray(np.dstack([y, u, v]), 'YCbCr')
    b = io.BytesIO()
    im.save(b, 'JPEG', quality=q)
    return b.getvalue()


# ------------------------------------------------------------------------------------------------ sources
class Source:
    def __iter__(self):
        return self

    def close(self):
        pass


class TestSource(Source):
    """colour bars, a moving white box and a frame counter; fmt 'jpeg' (Pillow) or 'yuyv'."""

    def __init__(self, w=640, h=480, fps=30, fmt='jpeg'):
        _need(Image, 'Pillow'); _need(np, 'numpy')
        self.w, self.h, self.fps, self.fmt, self.n, self.t0 = w, h, fps, fmt, 0, time.time()
        bars = [(235, 235, 235), (235, 235, 16), (16, 235, 235), (16, 235, 16), (235, 16, 235), (235, 16, 16), (16, 16, 235), (16, 16, 16)]
        self.base = Image.new('RGB', (w, h))
        d = ImageDraw.Draw(self.base)
        for i, c in enumerate(bars):
            d.rectangle([i * w // 8, 0, (i + 1) * w // 8 - 1, h - 1], fill=c)

    def __next__(self):
        due = self.t0 + self.n / self.fps
        dt = due - time.time()
        if dt > 0:
            time.sleep(dt)
        im = self.base.copy()
        d = ImageDraw.Draw(im)
        x = (self.n * 7) % (self.w - 60)
        d.rectangle([x, self.h // 2 - 30, x + 60, self.h // 2 + 30], fill=(255, 255, 255))
        d.text((10, 10), 'GX80 test %06d' % self.n, fill=(0, 0, 0))
        self.n += 1
        if self.fmt == 'jpeg':
            b = io.BytesIO()
            im.save(b, 'JPEG', quality=85)
            return Frame('jpeg', self.w, self.h, b.getvalue(), self.n)
        a = np.asarray(im.convert('YCbCr'))
        return Frame('yuyv', self.w, self.h, ycc444_to_yuyv(a[:, :, 0], a[:, :, 1], a[:, :, 2], False), self.n)


class MjpegFileSource(Source):
    def __init__(self, path, fps=30.0, loop=False):
        self.fps, self.loop, self.n, self.t0 = fps, loop, 0, None
        self.files = None
        if path in ('-', 'pipe'):
            self.f = sys.stdin.buffer
            self.fps = 0                                       # a pipe paces itself
        elif os.path.isdir(path):
            self.files = sorted(glob.glob(os.path.join(path, '*.jp*g')) + glob.glob(os.path.join(path, '*.JP*G')))
            if not self.files:
                raise SystemExit('no JPEG files in ' + path)
            self.fi = 0
        else:
            self.path, self.f = path, open(path, 'rb')
        self.buf, self.q = bytearray(), []

    def _next_jpeg(self):
        if self.files is not None:
            if self.fi >= len(self.files):
                if not self.loop:
                    raise StopIteration
                self.fi = 0
            self.fi += 1
            return open(self.files[self.fi - 1], 'rb').read()
        while not self.q:
            chunk = self.f.read1(1 << 16) if hasattr(self.f, 'read1') else self.f.read(1 << 16)
            if not chunk:
                if self.loop and self.f is not sys.stdin.buffer:
                    self.f.seek(0)
                    self.buf.clear()
                    continue
                raise StopIteration
            self.buf += chunk
            self.q.extend(split_jpegs(self.buf))
        return self.q.pop(0)

    def __next__(self):
        j = self._next_jpeg()
        if self.fps:
            if self.t0 is None:
                self.t0 = time.time()
            dt = self.t0 + self.n / self.fps - time.time()
            if dt > 0:
                time.sleep(dt)
        self.n += 1
        d = jpeg_dims(j) or (0, 0)
        return Frame('jpeg', d[0], d[1], j, self.n)


# ---------------------------------------------------------------- USB transport (ctypes libusb-1.0, no pyusb needed)
class UsbError(RuntimeError):
    pass


class LibUsb:
    def __init__(self):
        name = ctypes.util.find_library('usb-1.0') or 'libusb-1.0.so.0'
        self.L = ctypes.CDLL(name)
        self.ctx, self.h = ctypes.c_void_p(), None
        L = self.L
        L.libusb_init.argtypes = [ctypes.POINTER(ctypes.c_void_p)]
        L.libusb_open_device_with_vid_pid.restype = ctypes.c_void_p
        L.libusb_open_device_with_vid_pid.argtypes = [ctypes.c_void_p, ctypes.c_uint16, ctypes.c_uint16]
        L.libusb_claim_interface.argtypes = [ctypes.c_void_p, ctypes.c_int]
        L.libusb_release_interface.argtypes = [ctypes.c_void_p, ctypes.c_int]
        L.libusb_close.argtypes = [ctypes.c_void_p]
        L.libusb_exit.argtypes = [ctypes.c_void_p]
        L.libusb_clear_halt.argtypes = [ctypes.c_void_p, ctypes.c_ubyte]
        L.libusb_bulk_transfer.argtypes = [ctypes.c_void_p, ctypes.c_ubyte, ctypes.c_void_p, ctypes.c_int,
                                           ctypes.POINTER(ctypes.c_int), ctypes.c_uint]
        L.libusb_control_transfer.argtypes = [ctypes.c_void_p, ctypes.c_ubyte, ctypes.c_ubyte, ctypes.c_uint16,
                                              ctypes.c_uint16, ctypes.c_void_p, ctypes.c_uint16, ctypes.c_uint]
        if L.libusb_init(ctypes.byref(self.ctx)) < 0:
            raise UsbError('libusb_init failed')

    def open(self, vid=0x04da, pid=0x2370, iface=0):
        self.h = self.L.libusb_open_device_with_vid_pid(self.ctx, vid, pid)
        if not self.h:
            raise UsbError('camera %04x:%04x not found (or no permission: udev rule / plugdev)' % (vid, pid))
        rc = self.L.libusb_claim_interface(self.h, iface)
        if rc < 0:
            raise UsbError('claim_interface: libusb %d (is mon.py or another tool still running?)' % rc)
        self.iface = iface

    def bulk_out(self, ep, data, timeout_ms=1000):
        buf = ctypes.create_string_buffer(bytes(data), len(data))
        n = ctypes.c_int()
        rc = self.L.libusb_bulk_transfer(self.h, ep, buf, len(data), ctypes.byref(n), timeout_ms)
        if rc < 0 or n.value != len(data):
            raise UsbError('bulk OUT ep %#x: rc %d, %d/%d bytes' % (ep, rc, n.value, len(data)))

    def bulk_in(self, ep, size, timeout_ms=1000):
        buf = ctypes.create_string_buffer(size)
        n = ctypes.c_int()
        rc = self.L.libusb_bulk_transfer(self.h, ep, buf, size, ctypes.byref(n), timeout_ms)
        if rc < 0 and not (rc == -8 and n.value):                           # -8 = overflow
            raise UsbError('bulk IN ep %#x: rc %d (%d bytes)' % (ep, rc, n.value))
        return buf.raw[:n.value]

    def prepare(self, index):                                               # vendor "prepare" (simple protocol)
        rc = self.L.libusb_control_transfer(self.h, 0x40, 0, 0, index, None, 0, 1500)
        if rc != 0:
            raise UsbError('control transfer: %d' % rc)

    def clear_halt(self, ep):
        self.L.libusb_clear_halt(self.h, ep)

    def close(self):
        if self.h:
            self.L.libusb_release_interface(self.h, self.iface)
            self.L.libusb_close(self.h)
            self.h = None
        if self.ctx:
            self.L.libusb_exit(self.ctx)
            self.ctx = None


def build_cbw_e2(tag, addr, nbytes):
    """CBW for postboot5 0x139558a: CDB[0]=0xE2, address CDB[2..5] big-endian, count CDB[7..10] big-endian in
    512-byte units (map/usb-flash-factory.md 2.2, CERTAIN). dCBWDataTransferLength is only echoed (not used)."""
    assert nbytes > 0 and nbytes % 512 == 0 and 0 <= addr < 0x20000000
    cdb = bytes([0xE2, 0]) + addr.to_bytes(4, 'big') + b'\0' + (nbytes // 512).to_bytes(4, 'big') + bytes(5)
    return struct.pack('<4sIIBBB', b'USBC', tag, nbytes, 0x80, 0, 16) + cdb


class E2Transport:
    """Bulk memory read through the firmware's CBW E2 command. CBWs are sent WITHOUT the vendor 'prepare' control
    request: in the vendor personality an OUT armed in sub-state 2 enters state 3, whose completion leads to state 8
    = 'CBW data-IN allowed' (postboot5 0x1360a8a, 0x13608ee, 0x1360b10; LIKELY - first hardware test)."""

    def __init__(self, usb, chunk=65536, prefix='auto', timeout_ms=2000):
        self.u, self.chunk, self.prefix, self.tag, self.to = usb, chunk, prefix, 0x47580000, timeout_ms
        self.bytes = 0
        self.calls = 0

    def _one(self, addr, n):
        self.tag = (self.tag + 1) & 0xffffffff
        self.u.bulk_out(0x01, build_cbw_e2(self.tag, addr, n), self.to)
        extra = 512 if self.prefix in ('auto', '1') else 0
        data = self.u.bulk_in(0x82, n + extra, self.to)
        if len(data) == 13 and data[:4] == b'USBS':
            raise UsbError('E2 %#x+%#x: CSW instead of data (status %d)' % (addr, n, data[12]))
        if len(data) == n + 1:                                              # 1-byte response-type prefix variant
            data = data[1:]
            self.prefix = '1'
        elif len(data) != n:
            raise UsbError('E2 %#x: got %d bytes, expected %d' % (addr, len(data), n))
        csw = self.u.bulk_in(0x82, 512, self.to)
        if len(csw) >= 13 and csw[-13:-9] == b'USBS':
            csw = csw[-13:]
        if len(csw) != 13 or csw[:4] != b'USBS' or struct.unpack_from('<I', csw, 4)[0] != self.tag:
            raise UsbError('E2: bad CSW %r' % csw[:16])
        self.bytes += n
        self.calls += 1
        return data

    def read(self, addr, n):
        out = bytearray()
        a0 = addr & ~511
        end = (addr + n + 511) & ~511
        a = a0
        while a < end:
            k = min(self.chunk, end - a)
            out += self._one(a, k)
            a += k
        return bytes(out[addr - a0:addr - a0 + n])

    def poke16(self, addr, v):
        """simple-protocol opcode 0x76: halfword write at 0x10000000 + 2*idx (uncached alias; postboot5 0x13fd9fc,
        CERTAIN). Used only to write the usbcam command mailbox."""
        assert addr % 2 == 0 and addr < 0x10000000
        p = bytearray(16)
        p[0], p[2], p[3] = 8, 0xff, 0x76
        p[4:8] = (addr >> 1).to_bytes(4, 'little')
        p[8:10] = (v & 0xffff).to_bytes(2, 'little')
        p[14] = sum(p[1:14]) & 0xff
        self.u.prepare(0)
        self.u.bulk_out(0x01, p)
        time.sleep(0.01)
        self.u.prepare(1)
        if self.u.bulk_in(0x82, 1) != b'\x08':
            raise UsbError('poke: unexpected response type')
        self.u.prepare(1)
        r = self.u.bulk_in(0x82, 16)
        if r[:4] != b'\x08\x00\xff\x01' or r[4] != 0:
            raise UsbError('poke not acknowledged: %s' % r.hex())


# ---------------------------------------------------------------- the usbcam ring (protocol defined in usbcam.h)
UCAM_MAGIC = 0x4d435847
FMT_MJPEG, FMT_NV16 = 1, 2
ST_NAMES = {0: 'off', 1: 'running', 2: 'stopping', 3: 'error'}


class Hdr:
    def __init__(self, raw):
        (self.magic, self.version, self.hdr_size, self.state, self.format, self.width, self.height, self.stride,
         self.nslots, self.latest, self.seq, self.produced, self.dropped, self.too_big, self.last_err, self.tick,
         self.fw_frames, self.heartbeat, self.slot_size, self.cmd, self.cmd_arg, self.cmd_seq, self.cmd_ack,
         self.cmd_ret, self.budget) = struct.unpack_from('<5I2H18I', raw, 0)
        self.slots = [struct.unpack_from('<4I', raw, 0x80 + 16 * i) for i in range(4)]   # (seq, len, addr, tick)

    def ok(self):
        return self.magic == UCAM_MAGIC and self.version == 1 and self.hdr_size == 512 and self.nslots <= 4


class Ring:
    def __init__(self, tr, hdr_addr):
        self.tr, self.addr = tr, hdr_addr

    def hdr(self):
        return Hdr(self.tr.read(self.addr, 512))

    @staticmethod
    def locate(tr, lo=0x800000, hi=0x910000, step=0x10000):
        for a in range(lo, hi, step):
            blk = tr.read(a, step)
            for off in range(0, step, 512):
                if blk[off:off + 4] == b'GXCM' and Hdr(blk[off:off + 512]).ok():
                    return a + off
        return None

    def command(self, cmd, arg=0, timeout=3.0):
        h = self.hdr()
        q = (h.cmd_ack + 1) & 0xffff or 1
        for off, v in ((0x48, cmd), (0x4c, arg)):
            self.tr.poke16(self.addr + off, v & 0xffff)
            self.tr.poke16(self.addr + off + 2, v >> 16)
        self.tr.poke16(self.addr + 0x50, q)
        t0 = time.time()
        while time.time() - t0 < timeout:
            h = self.hdr()
            if h.cmd_ack == q:
                r = h.cmd_ret - (1 << 32) if h.cmd_ret >= 1 << 31 else h.cmd_ret
                return r
            time.sleep(0.05)
        raise UsbError('camera did not acknowledge command %d (is NOVA running ucam_poll?)' % cmd)

    def frames(self, poll_s=0.002, stats=None):
        """Yield frames. Torn-read check: the header read after a slot read must still show the same seq for it."""
        last_seq, pend = None, None
        while True:
            h = self.hdr()
            if not h.ok():
                raise UsbError('usbcam header vanished at %#x' % self.addr)
            if pend is not None:
                idx, seq, fr = pend
                if h.slots[idx][0] == seq:
                    yield fr
                elif stats is not None:
                    stats['torn'] = stats.get('torn', 0) + 1
                pend = None
            if h.state != 1 or h.latest >= h.nslots or h.seq == last_seq:
                time.sleep(poll_s if h.state == 1 else 0.1)
                continue
            seq, ln, addr, _ = h.slots[h.latest]
            if seq == 0 or seq != h.seq or ln == 0 or ln > max(h.slot_size, 0x400000):
                continue
            data = self.tr.read(addr, ln)
            if stats is not None and last_seq is not None and seq - last_seq > 1:
                stats['skipped'] = stats.get('skipped', 0) + seq - last_seq - 1
            last_seq = seq
            if h.format == FMT_MJPEG:
                fr = Frame('jpeg', h.width, h.height, data, seq)
            else:
                fr = Frame('nv16', h.width, h.height, data, seq, stride=h.stride)
            pend = (h.latest, seq, fr)


class UsbSource(Source):
    def __init__(self, args):
        self.u = LibUsb()
        self.u.open()
        self.tr = E2Transport(self.u, chunk=args.chunk, prefix=args.e2_prefix)
        a = args.hdr if args.hdr is not None else Ring.locate(self.tr)
        if a is None:
            raise SystemExit('usbcam header not found in 0x800000..0x910000 (is NOVA with usbcam loaded?)')
        self.ring = Ring(self.tr, a)
        h = self.ring.hdr()
        log('usbcam header at %#x: state %s format %d %dx%d produced %d' % (a, ST_NAMES.get(h.state, h.state), h.format,
                                                                         h.width, h.height, h.produced))
        self.started = False
        if args.start:
            if h.state == 1:
                log('already running')
            else:
                arg = (1 if args.small else 0) | (args.budget << 8)
                r = self.ring.command(1 if args.start == 'mjpeg' else 2, arg)
                if r < 0:
                    raise SystemExit('camera refused start: error %d (see usbcam.h UCAM_E_*)' % r)
                self.started = True
        self.stats = {}
        self.it = self.ring.frames(stats=self.stats)
        self.stop_on_exit = args.stop_on_exit

    def __next__(self):
        return next(self.it)

    def close(self):
        try:
            if self.started and self.stop_on_exit:
                self.ring.command(3)
        except Exception as e:
            log('stop failed:', e)
        self.u.close()


# ---------------------------------------------------------------- Wi-Fi live view (cam.cgi + UDP), no firmware mod
def parse_lumix_udp(d):
    """One datagram -> (frag_index, more, payload_after_32_byte_header, info_len). Layout from program 0x1b02a8
    (map/usb-flash-factory.md 5.B.2): BE16 length, BE16 0x0100, BE32 fragment index, u8 more-fragments, ...,
    BE16 at 30 = length of the camera-info block that precedes the JPEG in fragment 0."""
    if len(d) < 32:
        return None
    ln, ver, idx, more = struct.unpack_from('>HHIB', d, 0)
    info = struct.unpack_from('>H', d, 30)[0]
    return idx, more, d[32:min(len(d), ln) if ln >= 32 else len(d)], info


class WifiSource(Source):
    def __init__(self, ip='192.168.54.1', port=49199, name='gx80cam', keepalive=2.0, restream=0.0, http_port=80, size='vga'):
        self.ip, self.port, self.base = ip, port, 'http://%s:%d/cam.cgi' % (ip, http_port)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 21)
        self.sock.bind(('', port))
        self.sock.settimeout(1.0)
        ident = str(uuid.uuid5(uuid.NAMESPACE_DNS, socket.gethostname()))
        r = self.cgi(mode='accctrl', type='req_acc', value=ident, value2=name)   # may need confirming on the camera
        log('accctrl:', r)
        log('recmode:', self.cgi(mode='camcmd', value='recmode'))
        if size:                                   # 'vga' 640x480 / 'qvga' 320x240 (postboot5 menu XML)
            log('liveviewsize:', self.cgi(mode='setsetting', type='liveviewsize', value=size))
        log('startstream:', self.cgi(mode='startstream', value=str(port)))
        self.alive, self.n, self.parts, self.info, self.expect = True, 0, [], 0, 0
        self.keep = threading.Thread(target=self._keepalive, args=(keepalive, restream), daemon=True)
        self.keep.start()

    def cgi(self, **q):
        url = self.base + '?' + urllib.parse.urlencode(q)
        try:
            with urllib.request.urlopen(url, timeout=3) as r:
                return r.read(400).decode('latin1', 'replace').replace('\n', ' ')
        except Exception as e:
            return 'ERROR %s' % e

    def _keepalive(self, every, restream):
        t_rs = time.time()
        while self.alive:
            time.sleep(every)
            self.cgi(mode='getstate')
            if restream and time.time() - t_rs > restream:
                self.cgi(mode='startstream', value=str(self.port))
                t_rs = time.time()

    def __next__(self):
        while True:
            try:
                d, _ = self.sock.recvfrom(0x10000)
            except socket.timeout:
                continue
            p = parse_lumix_udp(d)
            if p is None:
                continue
            idx, more, pay, info = p
            if idx == 0:
                self.parts, self.info, self.expect = [pay], info, 1
            elif idx == self.expect and self.parts:
                self.parts.append(pay)
                self.expect += 1
            else:
                self.parts = []                                              # lost fragment: drop the frame
                continue
            if more:
                continue
            blob = b''.join(self.parts)
            self.parts = []
            j = blob[self.info:] if blob[self.info:self.info + 2] == b'\xff\xd8' else blob[max(0, blob.find(b'\xff\xd8')):]
            if j[:2] != b'\xff\xd8':
                continue
            self.n += 1
            dm = jpeg_dims(j) or (0, 0)
            return Frame('jpeg', dm[0], dm[1], j, self.n)

    def close(self):
        self.alive = False
        log('stopstream:', self.cgi(mode='stopstream'))
        self.sock.close()


# ------------------------------------------------------------------------------------------------ sinks
def _IOC(d, t, nr, size):
    return (d << 30) | (size << 16) | (ord(t) << 8) | nr


class v4l2_pix_format(ctypes.Structure):
    _fields_ = [(n, ctypes.c_uint32) for n in
                'width height pixelformat field bytesperline sizeimage colorspace priv flags ycbcr_enc quantization xfer_func'.split()]


class _v4l2_fmt_u(ctypes.Union):
    _fields_ = [('pix', v4l2_pix_format), ('raw', ctypes.c_uint8 * 200), ('_align', ctypes.c_void_p)]


class v4l2_format(ctypes.Structure):
    _fields_ = [('type', ctypes.c_uint32), ('fmt', _v4l2_fmt_u)]


class v4l2_capability(ctypes.Structure):
    _fields_ = [('driver', ctypes.c_char * 16), ('card', ctypes.c_char * 32), ('bus_info', ctypes.c_char * 32),
                ('version', ctypes.c_uint32), ('capabilities', ctypes.c_uint32), ('device_caps', ctypes.c_uint32),
                ('reserved', ctypes.c_uint32 * 3)]


VIDIOC_QUERYCAP = _IOC(2, 'V', 0, ctypes.sizeof(v4l2_capability))
VIDIOC_S_FMT = _IOC(3, 'V', 5, ctypes.sizeof(v4l2_format))
V4L2_BUF_TYPE_VIDEO_OUTPUT, V4L2_FIELD_NONE = 2, 1
FOURCC = lambda s: struct.unpack('<I', s.encode())[0]


class V4L2Sink:
    """Native v4l2loopback writer: S_FMT on the OUTPUT queue, then write() one frame per call."""

    def __init__(self, dev, w, h, mjpeg=False, limited=True, swap_uv=False, raw_limited=False):
        self.dev, self.w, self.h, self.mjpeg, self.limited, self.swap, self.raw_limited = dev, w, h, mjpeg, limited, swap_uv, raw_limited
        self.fd = os.open(dev, os.O_RDWR)
        cap = v4l2_capability()
        fcntl.ioctl(self.fd, VIDIOC_QUERYCAP, cap)
        if b'loopback' not in cap.driver.lower() and b'loopback' not in cap.card.lower():
            log('warning: %s is %r/%r, not v4l2loopback' % (dev, cap.driver, cap.card))
        f = v4l2_format()
        f.type = V4L2_BUF_TYPE_VIDEO_OUTPUT
        p = f.fmt.pix
        p.width, p.height, p.field = w, h, V4L2_FIELD_NONE
        if mjpeg:
            p.pixelformat, p.bytesperline, p.sizeimage, p.colorspace = FOURCC('MJPG'), 0, w * h * 2, 7  # JPEG
        else:
            p.pixelformat, p.bytesperline, p.sizeimage, p.colorspace = FOURCC('YUYV'), w * 2, w * h * 2, 8  # sRGB
        fcntl.ioctl(self.fd, VIDIOC_S_FMT, f)
        log('%s: %dx%d %s' % (dev, f.fmt.pix.width, f.fmt.pix.height, 'MJPG' if mjpeg else 'YUYV'))

    def write(self, fr):
        if self.mjpeg and fr.fmt == 'jpeg':
            os.write(self.fd, fr.data)
            return
        if fr.fmt == 'jpeg':
            b = jpeg_to_yuyv(fr.data, self.w, self.h, self.limited)
        elif fr.fmt == 'nv16':
            b = nv16_to_yuyv(fr.data, fr.w, fr.h, fr.stride, self.swap, self.raw_limited)
        elif fr.fmt == 'yuyv':
            b = fr.data
        else:
            raise ValueError(fr.fmt)
        os.write(self.fd, b)

    def close(self):
        os.close(self.fd)


class FfmpegSink:
    def __init__(self, out_args, fps=30, extra_in=None):
        self.out_args, self.fps, self.p, self.kind = out_args, fps, None, None

    def _start(self, fr):
        if fr.fmt == 'jpeg':
            inp = ['-f', 'mjpeg', '-framerate', str(self.fps), '-i', '-']
            self.kind = 'jpeg'
        elif fr.fmt == 'nv16':
            inp = ['-f', 'rawvideo', '-pix_fmt', 'nv16', '-video_size', '%dx%d' % (fr.stride, fr.h),
                   '-framerate', str(self.fps), '-i', '-', '-vf', 'crop=%d:%d:0:0' % (fr.w, fr.h)]
            self.kind = 'nv16'
        else:
            inp = ['-f', 'rawvideo', '-pix_fmt', 'yuyv422', '-video_size', '%dx%d' % (fr.w, fr.h),
                   '-framerate', str(self.fps), '-i', '-']
            self.kind = 'yuyv'
        cmd = ['ffmpeg', '-hide_banner', '-loglevel', 'error', '-flags', 'low_delay'] + inp + \
              ['-fps_mode', 'passthrough', '-pix_fmt', 'yuyv422'] + self.out_args
        log('ffmpeg:', ' '.join(cmd))
        self.p = subprocess.Popen(cmd, stdin=subprocess.PIPE)

    def write(self, fr):
        if self.p is None:
            self._start(fr)
        self.p.stdin.write(fr.data)
        self.p.stdin.flush()

    def close(self):
        if self.p:
            self.p.stdin.close()
            self.p.wait(10)


class FileSink:
    def __init__(self, path):
        self.f = open(path, 'wb')

    def write(self, fr):
        self.f.write(fr.data)

    def close(self):
        self.f.close()


class HttpMjpegSink:
    """multipart/x-mixed-replace MJPEG server (http://HOST:PORT/) - for OBS 'Media Source'/browser on any OS, e.g. to
    feed OBS Virtual Camera on Windows/macOS. Non-JPEG frames are JPEG-encoded with Pillow."""

    def __init__(self, port, host='127.0.0.1'):
        import http.server, socketserver
        self.cond, self.jpeg, self.n = threading.Condition(), None, 0
        sink = self

        class Hd(http.server.BaseHTTPRequestHandler):
            def do_GET(s):
                s.send_response(200)
                s.send_header('Content-Type', 'multipart/x-mixed-replace; boundary=gx80frame')
                s.send_header('Cache-Control', 'no-cache')
                s.end_headers()
                last = -1
                try:
                    while True:
                        with sink.cond:
                            sink.cond.wait_for(lambda: sink.n != last, timeout=5)
                            j, last = sink.jpeg, sink.n
                        if j is None:
                            continue
                        s.wfile.write(b'--gx80frame\r\nContent-Type: image/jpeg\r\nContent-Length: %d\r\n\r\n' % len(j) + j + b'\r\n')
                except (BrokenPipeError, ConnectionResetError):
                    pass

            def log_message(s, *a):
                pass

        class Srv(socketserver.ThreadingMixIn, http.server.HTTPServer):
            daemon_threads = True
        self.srv = Srv((host, port), Hd)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        log('MJPEG over HTTP on http://%s:%d/' % (host, self.srv.server_address[1]))

    def write(self, fr):
        if fr.fmt == 'jpeg':
            j = fr.data
        elif fr.fmt == 'nv16':
            j = yuyv_to_jpeg(nv16_to_yuyv(fr.data, fr.w, fr.h, fr.stride), fr.w, fr.h)
        else:
            j = yuyv_to_jpeg(fr.data, fr.w, fr.h)
        with self.cond:
            self.jpeg, self.n = j, self.n + 1
            self.cond.notify_all()

    def close(self):
        self.srv.shutdown()


class NullSink:
    def write(self, fr):
        pass

    def close(self):
        pass


# ------------------------------------------------------------------------------------------------ main loop
def run(src, sink, max_frames=0, stats_every=2.0):
    n, nb, t0 = 0, 0, time.time()
    tl, nl = t0, 0
    try:
        for fr in src:
            sink.write(fr)
            n += 1
            nb += len(fr.data)
            now = time.time()
            if now - tl >= stats_every:
                log('%d frames, %.1f fps, %.0f KiB/frame, %dx%d %s' % (n, (n - nl) / (now - tl), nb / n / 1024, fr.w, fr.h, fr.fmt)
                    + ('' if not getattr(src, 'stats', None) else ' %s' % src.stats))
                tl, nl = now, n
            if max_frames and n >= max_frames:
                break
    except KeyboardInterrupt:
        pass
    finally:
        src.close()
        sink.close()
    dt = time.time() - t0
    log('done: %d frames in %.1f s (%.1f fps)' % (n, dt, n / dt if dt else 0))
    return n


def make_source(args):
    s = args.source
    if s == 'test':
        return TestSource(args.width, args.height, args.fps, 'yuyv' if args.test_yuyv else 'jpeg')
    if s.startswith('file:'):
        return MjpegFileSource(s[5:], args.fps, args.loop)
    if s in ('-', 'pipe'):
        return MjpegFileSource('-', args.fps)
    if s == 'usb':
        return UsbSource(args)
    if s.startswith('wifi'):
        ip = s.split(':', 1)[1] if ':' in s else '192.168.54.1'
        return WifiSource(ip, args.udp_port, restream=args.restream, size=args.wifi_size)
    raise SystemExit('unknown source ' + s)


def make_sink(args, first):
    s = args.sink
    if s == 'v4l2':
        w, h = (args.out_width or first.w or args.width), (args.out_height or first.h or args.height)
        return V4L2Sink(args.device, w, h, args.v4l2_mjpeg, not args.full_range, args.swap_uv, args.raw_limited)
    if s == 'ffmpeg':
        out = args.ffmpeg_out.split() if args.ffmpeg_out else ['-f', 'v4l2', args.device]
        return FfmpegSink(out, args.fps)
    if s.startswith('file:'):
        return FileSink(s[5:])
    if s == 'null':
        return NullSink()
    if s.startswith('http'):
        hp = s.split(':')[1:] or ['8080']
        return HttpMjpegSink(int(hp[-1]), hp[0] if len(hp) == 2 else '127.0.0.1')
    raise SystemExit('unknown sink ' + s)


class _Peek(Source):
    def __init__(self, first, src):
        self.first, self.src = first, src

    def __next__(self):
        if self.first is not None:
            f, self.first = self.first, None
            return f
        return next(self.src)

    def close(self):
        self.src.close()

    @property
    def stats(self):
        return getattr(self.src, 'stats', None)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--source', default='test')
    ap.add_argument('--sink', default='v4l2')
    ap.add_argument('--device', default='/dev/video10')
    ap.add_argument('--fps', type=float, default=30)
    ap.add_argument('--width', type=int, default=640)
    ap.add_argument('--height', type=int, default=480)
    ap.add_argument('--out-width', type=int, default=0, help='v4l2 sink size (default: source size)')
    ap.add_argument('--out-height', type=int, default=0)
    ap.add_argument('--frames', type=int, default=0, help='stop after N frames')
    ap.add_argument('--loop', action='store_true', help='file source: loop')
    ap.add_argument('--test-yuyv', action='store_true')
    ap.add_argument('--v4l2-mjpeg', action='store_true', help='v4l2 sink: pass JPEGs through as MJPG (no decode)')
    ap.add_argument('--full-range', action='store_true', help='v4l2 sink: keep JPEG full-range YCbCr (default: limited)')
    ap.add_argument('--swap-uv', action='store_true', help='raw NV16 frames: chroma order Cr,Cb (unverified order)')
    ap.add_argument('--raw-limited', action='store_true', help='raw NV16 frames are full range: compress to limited')
    ap.add_argument('--ffmpeg-out', default='', help='ffmpeg output args (default: -f v4l2 DEVICE)')
    # usb
    ap.add_argument('--hdr', type=lambda s: int(s, 0), default=None, help='usbcam header address (default: scan)')
    ap.add_argument('--start', choices=('mjpeg', 'raw'), help='usb: start the camera-side stream via the mailbox')
    ap.add_argument('--small', action='store_true', help='usb mjpeg: 320x240')
    ap.add_argument('--budget', type=lambda s: int(s, 0), default=0, help='usb mjpeg: JPEG size budget (bytes, 0 = firmware)')
    ap.add_argument('--stop-on-exit', action='store_true')
    ap.add_argument('--chunk', type=lambda s: int(s, 0), default=65536, help='usb: bytes per E2 transfer (multiple of 512)')
    ap.add_argument('--e2-prefix', choices=('auto', '0', '1'), default='auto')
    # wifi
    ap.add_argument('--udp-port', type=int, default=49199)
    ap.add_argument('--wifi-size', choices=('vga', 'qvga', ''), default='vga', help="wifi: live view size ('' = leave)")
    ap.add_argument('--restream', type=float, default=0.0, help='wifi: resend startstream every N s (0 = never)')
    ap.add_argument('--selftest', action='store_true', help='run the offline tests (no camera, no v4l2loopback)')
    args = ap.parse_args(argv)
    if args.selftest:
        import gx80cam_selftest
        return gx80cam_selftest.main()
    src = make_source(args)
    try:
        first = next(src)
    except StopIteration:
        raise SystemExit('source produced no frames')
    if not first.w and first.fmt == 'jpeg':
        first.w, first.h = jpeg_dims(first.data) or (args.width, args.height)
    sink = make_sink(args, first)
    return 0 if run(_Peek(first, src), sink, args.frames) else 1


if __name__ == '__main__':
    sys.exit(main())
