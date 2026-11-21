/* usbcam.h — "USB webcam" streaming service for NOVA (GX80 firmware v1.2). Pass eveCAM, 19 Nov 2026.
 * NOTHING HERE HAS RUN ON HARDWARE. Evidence for every address: map/webcam.md.
 *
 * Architecture ("pull" over the existing vendor interface, no new USB code in the camera):
 *   camera  : a frame source fills a small ring of frame slots in group-A DRAM and publishes a 512-byte header
 *             (ucam_hdr) next to it.
 *   host    : reads the header and then the newest slot with the firmware's own CBW "E2" bulk memory read
 *             (postboot5 0x139558a: one 31-byte CBW, then ONE DMA bulk-IN transfer of N*512 bytes straight from RAM,
 *             then a 13-byte CSW). That command is already in the firmware, ungated, and shares endpoints 0x01/0x82
 *             with the simple service protocol used by mon.py; the two never run at the same time because the host
 *             issues them one after another from one process.
 *   torn-read protection: a slot's seq is set to 0 *before* the producer starts writing it and to a fresh non-zero
 *             value after; the host re-reads the header after reading the slot (that read is also the next frame's
 *             header read) and keeps the frame only if the slot's seq is unchanged.
 *
 * Sources (one at a time; both use the display object's MONW capture service, so they also exclude NOVA's own
 * live-view analysis p_lv_start() and the camera's Wi-Fi remote live view):
 *   UCAM_FMT_MJPEG : the firmware's Wi-Fi live-view JPEG pipeline (display capture -> hardware resize -> hardware
 *                    JPEG encoder), started WITHOUT Wi-Fi through app_net_if_start_rec_liveview (0x2df304); the
 *                    per-frame callback pointer at RAM 0x0200d140 (normally 0x2defe5 = hand the frame to netmw) is
 *                    replaced by ucam_jpeg_cb, which copies the JPEG into the ring. 640x480 (or 320x240), ~30 KB.
 *   UCAM_FMT_NV16  : raw 4:2:2 semi-planar 640x480 (stride 896) captured by MONW directly into ring slots in the R1
 *                    work area (only in plain recording-mode live view, p_arena_free()). 860160 bytes per frame.
 * Constraints: freestanding C, plat.h only, no float, no 64-bit division, no unaligned access. */
#pragma once
#include "plat.h"

#define UCAM_MAGIC      0x4d435847u      /* "GXCM" little-endian, at hdr+0                                       */
#define UCAM_VERSION    1u
#define UCAM_HDR_SIZE   512u
#define UCAM_NSLOT_MAX  4u

enum { UCAM_FMT_NONE = 0, UCAM_FMT_MJPEG = 1, UCAM_FMT_NV16 = 2 };
enum { UCAM_ST_OFF = 0, UCAM_ST_RUN = 1, UCAM_ST_STOPPING = 2, UCAM_ST_ERR = 3 };
enum { UCAM_CMD_NONE = 0, UCAM_CMD_START_MJPEG = 1, UCAM_CMD_START_RAW = 2, UCAM_CMD_STOP = 3 };

/* error codes (negative returns and hdr.last_err) */
enum { UCAM_E_STATE = -1, UCAM_E_BUSY = -2, UCAM_E_ORIG = -3, UCAM_E_NOOBJ = -4, UCAM_E_MEM = -5, UCAM_E_CFG = -6 };

typedef struct {            /* 16 bytes */
    u32 seq;                /* 0 = being written / invalid, else frame sequence number (never 0 when valid)      */
    u32 len;                /* payload bytes (JPEG length, or stride*h*2 for NV16)                                */
    u32 addr;               /* CPU address of the payload (group A, < 0x10000000, 512-aligned) - host reads here  */
    u32 tick;               /* p_ticks() when published                                                           */
} ucam_slot;

/* The header (512 bytes). Offsets are part of the host protocol (gx80cam.py, class Ring):
 * 0x00 magic UCAM_MAGIC | 0x04 version | 0x08 hdr_size 512 | 0x0c state UCAM_ST_*
 * 0x10 format UCAM_FMT_* | 0x14 u16 width, u16 height | 0x18 stride (NV16 luma line bytes, 0 for MJPEG) | 0x1c nslots
 * 0x20 latest (newest complete slot, 0xffffffff = none) | 0x24 seq of that frame | 0x28 produced | 0x2c dropped
 * 0x30 too_big (JPEG > slot_size) | 0x34 last_err | 0x38 tick of last publish | 0x3c fw_frames (encoder counter
 *      [0x01d7c910+0x44] for MJPEG, captures for NV16) | 0x40 heartbeat (++ per ucam_poll) | 0x44 slot_size
 * 0x48 cmd (UCAM_CMD_*, host-written with pokes) | 0x4c cmd_arg (MJPEG: bits 0..3 size 0=640x480 1=320x240,
 *      bits 8..31 JPEG budget, 0 = default) | 0x50 cmd_seq (host ++ after writing cmd/arg) | 0x54 cmd_ack (camera
 *      copies cmd_seq when done) | 0x58 cmd_ret | 0x5c budget in use | 0x60..0x7f reserved | 0x80 slot[4] (16 B each) */
typedef struct {
    u32 magic, version, hdr_size, state;              /* 0x00 */
    u32 format; u16 width, height; u32 stride, nslots;/* 0x10 */
    u32 latest, seq, produced, dropped;               /* 0x20 */
    u32 too_big, last_err, tick, fw_frames;           /* 0x30 */
    u32 heartbeat, slot_size, cmd, cmd_arg;           /* 0x40 */
    u32 cmd_seq, cmd_ack, cmd_ret, budget;            /* 0x50 cmd_ret = result of the last command, budget = JPEG budget in use */
    u32 rsv[8];                                       /* 0x60 */
    ucam_slot slot[UCAM_NSLOT_MAX];                   /* 0x80 */
    u32 pad[(UCAM_HDR_SIZE - 0x80 - UCAM_NSLOT_MAX * 16) / 4];
} ucam_hdr;

/* ---- API (NOVA task context unless stated) ---- */
int  ucam_init(void);                         /* once; builds the header (state OFF). 0 = ok                       */
u32  ucam_hdr_addr(void);                     /* CPU address of the header (what the host reads)                   */
int  ucam_start_mjpeg(int size, u32 budget);  /* size 0 = 640x480, 1 = 320x240; budget 0 = firmware default         */
int  ucam_start_raw(void);                    /* NV16 640x480 into the R1 arena (plain live view only)              */
int  ucam_stop(void);                         /* asynchronous; finished by ucam_poll() >= UCAM_STOP_MS later       */
void ucam_poll(void);                         /* call every ~10..100 ms from NOVA's task: host commands, stop, heartbeat */
int  ucam_state(void);
u32  ucam_frames(void);                       /* frames published since start (menu status line) */
int  ucam_last_err(void);

/* exported for the emulation test / hooks */
void ucam_jpeg_cb(u32 ctx, u32 frame_no, u32 buf, u32 len);   /* encoder output task context (0x2fb3fa)       */

/* ---- firmware v1.2 addresses used (see map/webcam.md) ---- */
#define UCAM_FW_CBTAB          0x0200d134u   /* WLV encoder callback block {ctx, start, stop, frame, frame2}     CERTAIN */
#define UCAM_FW_CB_FRAME_OFF   0x0cu         /* frame callback slot (called by 0x2fb3fa)                          CERTAIN */
#define UCAM_FW_CB_START_ORIG  0x002def05u   /* bx lr                                                             CERTAIN */
#define UCAM_FW_CB_STOP_ORIG   0x002def07u   /* bx lr                                                             CERTAIN */
#define UCAM_FW_CB_FRAME_ORIG  0x002defe5u   /* frame -> netmw (Wi-Fi)                                            CERTAIN */
#define UCAM_FW_ENC            0x01d7c910u   /* encoder state: +0 on, +4 running, +0xc/+0x10 w/h, +0x18 budget, +0x44 frames CERTAIN */
#define UCAM_FW_LVC            0x01d7c960u   /* LV client state: +4 inited, +0xc capture enable (rec mode), +0x10 running CERTAIN */
#define UCAM_FW_LV_INIT        0x002df15eu   /* one-time init: reserve 0x400, 640x480, budget, register cb table  CERTAIN */
#define UCAM_FW_LV_START       0x002df304u   /* app_net_if_start_rec_liveview                                     CERTAIN */
#define UCAM_FW_LV_STOP        0x002df332u   /* its stop counterpart (0x314cc8)                                   CERTAIN */
#define UCAM_FW_ENC_SIZE       0x002fb850u   /* (w, h)                                                            CERTAIN */
#define UCAM_FW_ENC_BUDGET     0x002fb866u   /* (bytes) target JPEG size; firmware: 0x7333 @640, 0x3999 @320      CERTAIN code, unit LIKELY */
#define UCAM_FW_DISPOBJ_PTR    0x01d766acu   /* LCD display object                                                CERTAIN */
#define UCAM_FW_MEMMODE        0x03c5b1f4u   /* memory mode, 0x18 = recording-mode live view                     LIKELY */
#define UCAM_FW_DCACHE_CLEAN_INV 0x00434028u /* ARM (no Thumb bit)                                                CERTAIN (lv_access.h) */
#define UCAM_JPEG_RESERVE      0x400u        /* JPEG starts at buf + [0x01d7c910+0x14] = 0x400                    LIKELY */

#define UCAM_STOP_MS     150u
#define UCAM_ARENA       0x0c000000u          /* R1 work area, free in memory mode 0x18 only (system-api §2.4)     LIKELY */
#define UCAM_RAW_W       640u
#define UCAM_RAW_H       480u
#define UCAM_RAW_STRIDE  896u
#define UCAM_RAW_BYTES   (UCAM_RAW_STRIDE * UCAM_RAW_H * 2u)   /* 0xd2000 */
#ifndef UCAM_JPEG_SLOT
#define UCAM_JPEG_SLOT   0xC000u              /* 48 KiB per JPEG slot (firmware budget at 640x480 is 0x7333)      */
#endif
#ifndef UCAM_JPEG_NSLOT
#define UCAM_JPEG_NSLOT  3u
#endif
