/* usbcam.c — see usbcam.h. GX80 firmware v1.2, pass eveCAM. NOT RUN ON HARDWARE.
 * Status tags in usbcam.h / map/webcam.md refer to the firmware behaviour relied upon. */
#include "usbcam.h"

#ifdef UCAM_HOST                                   /* PC / emulator build of the pure logic: no uncached alias   */
#define UNC(a) ((u32)(a))
static inline void dmb(void) {}
#else
#define UNC(a) ((u32)(a) | 0x10000000u)          /* group-A DRAM uncached alias (loader3 MMU table)   CERTAIN */
static inline void dmb(void) { __asm__ volatile("dmb" ::: "memory"); }
#endif
#define NONE 0xffffffffu

/* The header and the JPEG ring live in NOVA's bss (group A, < 0x10000000). They are only ever accessed through the
 * uncached alias, so the USB DMA (which reads DRAM, not the CPU caches) always sees what was written. ucam_init()
 * cleans+invalidates their cached lines once, so that no dirty line left by NOVA's bss clearing can be written back
 * over a frame later. */
static ucam_hdr hdr_mem __attribute__((aligned(512)));
/* NOVA build 2: the MJPEG ring (3 x 48 KiB) is no longer in NOVA's image: it lives in the R1 work area at
 * UCAM_JPEG_RING, which is free only in memory mode 0x18 (recording-mode live view, map/system-api.md 2.4). The mode is
 * checked at start and before every frame copy; when the camera takes the memory back the frame is dropped and
 * ucam_poll() stops the stream (hdr.last_err = UCAM_E_MEM). The header stays in NOVA's bss (the host scans for it). */
#define UCAM_JPEG_RING (UCAM_ARENA + 0x400000u)
static volatile u32 mem_lost;
static int arena_ok(void) { return p_peek32(UCAM_FW_MEMMODE) == 0x18u; }
#define H ((volatile ucam_hdr *)UNC(&hdr_mem))

static u32 stop_tick, prev_latest = NONE;
static int inited;

/* ------------------------------------------------------------------ helpers */
static void copy_bytes(u32 dst, u32 src, u32 n)          /* no unaligned word access: word loop only if both aligned */
{
    if (((dst | src) & 3u) == 0) {
        volatile u32 *d = (volatile u32 *)dst; const volatile u32 *s = (const volatile u32 *)src;
        u32 w = n >> 2;
        while (w >= 4) { u32 a = s[0], b = s[1], c = s[2], e = s[3]; d[0] = a; d[1] = b; d[2] = c; d[3] = e; d += 4; s += 4; w -= 4; }
        while (w--) *d++ = *s++;
        dst = (u32)d; src = (u32)s; n &= 3u;
    }
    volatile u8 *d8 = (volatile u8 *)dst; const volatile u8 *s8 = (const volatile u8 *)src;
    while (n--) *d8++ = *s8++;
}
static u32 next_seq(void) { u32 s = H->seq + 1u; return s ? s : 1u; }
/* slot to write next: never the newest published one nor (if there are >= 4 slots) the one before it */
static u32 pick_slot(void)
{
    u32 n = H->nslots, l = H->latest, i = (l == NONE) ? n - 1u : l;
    for (u32 k = 0; k < n; k++) {
        i = (i + 1u >= n) ? 0 : i + 1u;
        if (i == l) continue;
        if (n >= 4 && i == prev_latest) continue;
        return i;
    }
    return (l == 0 && n > 1) ? 1u : 0u;
}
static void publish(u32 i, u32 len)
{
    volatile ucam_slot *s = &H->slot[i];
    u32 q = next_seq();
    s->len = len; s->tick = p_ticks();
    dmb(); s->seq = q; dmb();
    prev_latest = H->latest;
    H->latest = i; H->seq = q; H->produced++; H->tick = s->tick;
}
static void reset_ring(u32 fmt, u32 w, u32 h, u32 stride, u32 n, u32 base, u32 size)
{
    H->format = fmt; H->width = (u16)w; H->height = (u16)h; H->stride = stride; H->nslots = n; H->slot_size = size;
    H->latest = NONE; H->produced = 0; H->dropped = 0; H->too_big = 0; H->fw_frames = 0;
    prev_latest = NONE;
    for (u32 i = 0; i < UCAM_NSLOT_MAX; i++) {
        H->slot[i].seq = 0; H->slot[i].len = 0; H->slot[i].tick = 0;
        H->slot[i].addr = i < n ? base + i * size : 0;
    }
}
static int fail(int e) { H->last_err = (u32)e; return e; }

/* ------------------------------------------------------------------ init */
int ucam_init(void)
{
    if (inited) return 0;
#ifndef UCAM_HOST
    p_call(UCAM_FW_DCACHE_CLEAN_INV, (u32)&hdr_mem, sizeof hdr_mem, 0, 0);
#endif
    volatile u32 *w = (volatile u32 *)H;
    for (u32 i = 0; i < UCAM_HDR_SIZE / 4; i++) w[i] = 0;
    H->version = UCAM_VERSION; H->hdr_size = UCAM_HDR_SIZE; H->state = UCAM_ST_OFF; H->latest = NONE;
    dmb(); H->magic = UCAM_MAGIC;                  /* magic last: the host may scan for it */
    inited = 1;
    return 0;
}
u32 ucam_hdr_addr(void) { return (u32)&hdr_mem; }
int ucam_state(void) { return inited ? (int)H->state : UCAM_ST_OFF; }

/* ------------------------------------------------------------------ MJPEG source: the firmware's Wi-Fi LV encoder */
/* Called by the encoder's second worker (0x2fb3fa) as frame(ctx=[0x0200d134], frame_no, buf, len) with
 * buf = CPU (uncached) address of the output buffer object and len = 0x400 reserve + JPEG bytes. The buffer is
 * released right after we return (0x2fb410), and only one frame is in flight at a time ([0x01d7c910+0x24]),
 * so: copy, publish, return quickly. (CERTAIN for the call and the release; JPEG offset 0x400 LIKELY.) */
void ucam_jpeg_cb(u32 ctx, u32 frame_no, u32 buf, u32 len)
{
    (void)ctx;
    if (!inited || H->state != UCAM_ST_RUN || H->format != UCAM_FMT_MJPEG) return;
    H->fw_frames = frame_no;
    if (!arena_ok()) { H->dropped++; mem_lost = 1; return; }     /* the camera re-laid its work memory: ring gone */
    if (!buf || len <= UCAM_JPEG_RESERVE + 4u) { H->dropped++; return; }
    u32 src = buf + UCAM_JPEG_RESERVE, n = len - UCAM_JPEG_RESERVE;
    const volatile u8 *p = (const volatile u8 *)src;
    if (p[0] != 0xff || p[1] != 0xd8) { H->dropped++; return; }
    if (n > H->slot_size) { H->too_big++; return; }
    u32 i = pick_slot();
    H->slot[i].seq = 0; dmb();                     /* invalidate before writing (host-side torn-read check) */
    copy_bytes(UNC(H->slot[i].addr), src, n);
    dmb();
    publish(i, n);
}

int ucam_start_mjpeg(int size, u32 budget)
{
    if (!inited) ucam_init();
    if (H->state != UCAM_ST_OFF) return fail(UCAM_E_STATE);
    if (p_peek32(UCAM_FW_ENC) != 0 || p_peek32(UCAM_FW_LVC + 0x10) != 0) return fail(UCAM_E_BUSY);  /* Wi-Fi LV on */
    u32 tab = UCAM_FW_CBTAB;
    if (p_peek32(tab + 4) == 0 && p_peek32(tab + UCAM_FW_CB_FRAME_OFF) == 0)
        p_call(UCAM_FW_LV_INIT | 1u, 0, 0, 0, 0);  /* not registered yet: firmware's own one-time init */
    if (p_peek32(tab + 4) != UCAM_FW_CB_START_ORIG || p_peek32(tab + 8) != UCAM_FW_CB_STOP_ORIG ||
        p_peek32(tab + UCAM_FW_CB_FRAME_OFF) != UCAM_FW_CB_FRAME_ORIG) return fail(UCAM_E_ORIG);
    if (p_peek32(UCAM_FW_LVC + 0xc) != 1) return fail(UCAM_E_NOOBJ);  /* capture enable: set on recording-mode entry */
    if (!arena_ok() || p_recording()) return fail(UCAM_E_MEM);       /* ring in the R1 work area: plain live view only */
#ifndef UCAM_HOST
    p_call(UCAM_FW_DCACHE_CLEAN_INV, UCAM_JPEG_RING, UCAM_JPEG_NSLOT * UCAM_JPEG_SLOT, 0, 0);
#endif
    mem_lost = 0;
    u32 w = size ? 320u : 640u, h = size ? 240u : 480u;
    u32 b = budget ? budget : (size ? 0x3999u : 0x7333u);
    if (b > 0x1f000u) b = 0x1f000u;                 /* output buffer = 0x400 + 4*b must fit allocator 11 (0x80000) */
    p_call(UCAM_FW_ENC_SIZE | 1u, w, h, 0, 0);
    p_call(UCAM_FW_ENC_BUDGET | 1u, b, 0, 0, 0);
    H->budget = b;
    reset_ring(UCAM_FMT_MJPEG, w, h, 0, UCAM_JPEG_NSLOT, UCAM_JPEG_RING, UCAM_JPEG_SLOT);
    H->state = UCAM_ST_RUN; dmb();
    p_poke32(tab + UCAM_FW_CB_FRAME_OFF, (u32)ucam_jpeg_cb);   /* Thumb function: address already has bit 0 */
    p_call(UCAM_FW_LV_START | 1u, 0, 0, 0, 0);
    return 0;
}

/* ------------------------------------------------------------------ NV16 source: MONW capture into ring slots */
typedef struct ubuf ubuf;
typedef struct { int (*addref)(ubuf *); int (*release)(ubuf *); int (*u8_)(ubuf *); int (*getinfo)(ubuf *, u32 *);
                 int (*u10)(ubuf *); int (*map)(ubuf *); } ubuf_vt;
struct ubuf { const ubuf_vt *vt; u32 refs, handle, size, idx; };
typedef struct ualloc ualloc;
typedef struct { int (*addref)(ualloc *); int (*release)(ualloc *); int (*u8_)(ualloc *); ubuf *(*alloc)(ualloc *, u32); } ualloc_vt;
struct ualloc { const ualloc_vt *vt; };

static int b_ref(ubuf *b) { return (int)++b->refs; }
static int b_unref(ubuf *b) { if (b->refs) b->refs--; return 0; }
static int b_nop(ubuf *b) { (void)b; return 0; }
static int b_info(ubuf *b, u32 *o) { o[0] = 0; o[1] = b->handle; o[2] = b->size; return 0; }  /* type 0: no page enabling */
static const ubuf_vt UB_VT = { b_ref, b_unref, b_nop, b_info, b_nop, b_nop };
static int a_ref(ualloc *a) { (void)a; return 1; }
static int a_nop(ualloc *a) { (void)a; return 0; }
static ubuf rbuf[UCAM_NSLOT_MAX];
static ubuf *a_alloc(ualloc *a, u32 size)            /* AVIO task, before every MonwDump; must never return 0 */
{
    (void)a;
    u32 i = pick_slot();
    if (size > rbuf[i].size) H->dropped++;          /* cannot happen with clip = 0 and a fixed rectangle */
    H->slot[i].seq = 0; dmb();                     /* the hardware is about to overwrite this slot */
    return &rbuf[i];
}
static const ualloc_vt UA_VT = { a_ref, a_nop, a_nop, a_alloc };
static ualloc ualloc_obj = { &UA_VT };
/* listener(arg, obj, status, ci): AVIO task with the display object's mutex held -> never call cap_* here.
 * ci+0x08 = Y handle of the completed buffer.                                                        CERTAIN */
static void raw_listener(void *arg, void *obj, int status, const u32 *ci)
{
    (void)arg; (void)obj;
    if (!inited || H->state != UCAM_ST_RUN || H->format != UCAM_FMT_NV16) return;
    H->fw_frames++;
    if (status != 0) { H->dropped++; return; }
    for (u32 i = 0; i < H->nslots; i++)
        if (rbuf[i].handle == ci[2]) { publish(i, UCAM_RAW_BYTES); return; }
    H->dropped++;
}
typedef struct { ualloc *alloc; void *arg; void *fn; u32 u0c, format; short x, y; u16 w, h; u8 clip, pad[3]; } ucap_cfg;
static inline u32 vtfn(u32 obj, u32 off) { return p_peek32(p_peek32(obj) + off); }

int ucam_start_raw(void)
{
    if (!inited) ucam_init();
    if (H->state != UCAM_ST_OFF) return fail(UCAM_E_STATE);
    if (p_peek32(UCAM_FW_MEMMODE) != 0x18 || !p_arena_free()) return fail(UCAM_E_MEM);
    u32 obj = p_peek32(UCAM_FW_DISPOBJ_PTR);
    if (!obj) return fail(UCAM_E_NOOBJ);
    reset_ring(UCAM_FMT_NV16, UCAM_RAW_W, UCAM_RAW_H, UCAM_RAW_STRIDE, 4, UCAM_ARENA, UCAM_RAW_BYTES);
    for (u32 i = 0; i < 4; i++) {
        rbuf[i].vt = &UB_VT; rbuf[i].refs = 0; rbuf[i].idx = i; rbuf[i].size = UCAM_RAW_BYTES;
        rbuf[i].handle = (UCAM_ARENA + i * UCAM_RAW_BYTES) | 0x10000000u;     /* bus handle of group-A DRAM LIKELY */
    }
    ucap_cfg cfg;
    for (u32 i = 0; i < sizeof cfg; i++) ((u8 *)&cfg)[i] = 0;
    u32 d = obj + 0x20;                                                     /* layer 0 descriptor */
    cfg.alloc = &ualloc_obj; cfg.fn = (void *)raw_listener; cfg.u0c = 30; cfg.format = 1;
    cfg.x = (short)p_peek16(d + 0x20); cfg.y = (short)p_peek16(d + 0x22);
    cfg.w = UCAM_RAW_W; cfg.h = UCAM_RAW_H; cfg.clip = 0;
    H->state = UCAM_ST_RUN; dmb();
    int rc = (int)p_call(vtfn(obj, 0x5c), obj, (u32)&cfg, 0, 0);           /* cap_config: -6 = service busy */
    if (rc == 0) rc = (int)p_call(vtfn(obj, 0x60), obj, 0, 0, 0);          /* cap_start */
    if (rc) { H->state = UCAM_ST_OFF; return fail(rc == -6 ? UCAM_E_BUSY : UCAM_E_CFG); }
    return 0;
}

/* ------------------------------------------------------------------ stop / poll */
int ucam_stop(void)
{
    if (!inited || H->state != UCAM_ST_RUN) return fail(UCAM_E_STATE);
    if (H->format == UCAM_FMT_MJPEG) p_call(UCAM_FW_LV_STOP | 1u, 0, 0, 0, 0);
    else { u32 obj = p_peek32(UCAM_FW_DISPOBJ_PTR); if (obj) p_call(vtfn(obj, 0x64), obj, 0, 0, 0); }
    H->state = UCAM_ST_STOPPING; stop_tick = p_ticks();
    return 0;
}
static void finish_stop(void)
{
    if (H->format == UCAM_FMT_MJPEG) {
        u32 a = UCAM_FW_CBTAB + UCAM_FW_CB_FRAME_OFF;
        if (p_peek32(a) == (u32)ucam_jpeg_cb) p_poke32(a, UCAM_FW_CB_FRAME_ORIG);
        if (p_peek32(UCAM_FW_ENC) == 0) {           /* back to the firmware defaults for a later Wi-Fi session */
            p_call(UCAM_FW_ENC_SIZE | 1u, 640, 480, 0, 0); p_call(UCAM_FW_ENC_BUDGET | 1u, 0x7333, 0, 0, 0);
        }
    }
    H->state = UCAM_ST_OFF;
}
void ucam_poll(void)
{
    if (!inited) return;
    H->heartbeat++;
    if (H->state == UCAM_ST_STOPPING && p_ticks() - stop_tick >= UCAM_STOP_MS) finish_stop();
    if (H->format == UCAM_FMT_MJPEG && H->state == UCAM_ST_RUN) H->fw_frames = p_peek32(UCAM_FW_ENC + 0x44);
    if (H->state == UCAM_ST_RUN && (mem_lost || ((H->format == UCAM_FMT_MJPEG) && (!arena_ok() || p_recording())))) { mem_lost = 0; ucam_stop(); H->last_err = (u32)UCAM_E_MEM; }
    u32 q = H->cmd_seq;
    if (q != H->cmd_ack) {
        int r = UCAM_E_CFG; u32 arg = H->cmd_arg;
        switch (H->cmd) {
        case UCAM_CMD_START_MJPEG: r = ucam_start_mjpeg((int)(arg & 0xfu), arg >> 8); break;
        case UCAM_CMD_START_RAW:   r = ucam_start_raw(); break;
        case UCAM_CMD_STOP:        r = ucam_stop(); break;
        }
        H->cmd_ret = (u32)r; dmb(); H->cmd_ack = q;
    }
}
/* NOVA menu: produced frames (host-visible counter) and the last error */
u32 ucam_frames(void) { return inited ? H->produced : 0; }
int ucam_last_err(void) { return inited ? (int)H->last_err : 0; }
