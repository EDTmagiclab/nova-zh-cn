/* cube.c - see cube.h. Pass dayFS, 19 Nov 2026.
 *
 * Conversion = tools/cube2gx3.py build_table() in fixed point:
 *   node (iy,icb,icr) -> YCbCr8 = min(255, 32n) -> RGB8 (BT.601 full range, unclipped) -> clip 0..255
 *   -> trilinear lookup in the cube (domain-mapped) -> delta (default) or clip mode -> YCbCr8 -> floor(v/4+0.5) 0..63.
 * Streaming: the cube arrives with R fastest, then G, then B. Two B-planes are kept (ring of 2, i16 Q14 values);
 * when plane b is complete every output node whose lower B index b0 == b-1 is evaluated. Each node needs exactly
 * the planes b0 and b0+1, so the whole file is read once and memory is 12*N^2 bytes + 3 KB.
 * Fixed point: 8-bit-unit colour values in Q16 (int32), cube values Q14 (int16, range -2..+2), positions Q16.
 */
#include "cube.h"

typedef long long s64; typedef unsigned long long u64;

#define LINE_MAX  256
#define CHUNK     2048
#define NODES     729

/* ---------------- small helpers (no libc) ---------------- */
static u32 udiv64_32(u64 n, u32 d)               /* floor(n/d), quotient must fit 32 bits; shift-subtract */
{
    u64 r = 0; u32 q = 0;
    for (int i = 63; i >= 0; i--) {
        r = (r << 1) | ((n >> i) & 1);
        if (r >= d) { r -= d; if (i < 32) q |= 1u << i; }
    }
    return q;
}
static int upc(int c) { return (c >= 'a' && c <= 'z') ? c - 32 : c; }
static int is_sp(int c) { return c == ' ' || c == '\t' || c == '\r' || c == '\f' || c == '\v'; }
static int kw_is(const char *s, const char *kw)  /* keyword match, case-insensitive, followed by space/end */
{
    while (*kw) { if (upc((u8)*s) != *kw) return 0; s++; kw++; }
    return *s == 0 || is_sp((u8)*s);
}

/* parse a decimal number (sign, digits, '.', digits, e/E exponent) -> value * 2^q, saturated to +-2^31.
 * *ok = 0 if no digits. Advances *pp. */
static int parse_num(const char **pp, int q, int *ok)
{
    static const u32 p10[10] = { 1, 10, 100, 1000, 10000, 100000, 1000000, 10000000, 100000000, 1000000000 };
    const char *p = *pp; int neg = 0, exp10 = 0, nd = 0, sig = 0; u32 mant = 0;
    while (is_sp((u8)*p)) p++;
    if (*p == '+' || *p == '-') neg = *p++ == '-';
    while (*p >= '0' && *p <= '9') { nd++; if (sig < 9) { if (mant || *p != '0') { mant = mant * 10 + (u32)(*p - '0'); sig++; } } else exp10++; p++; }
    if (*p == '.') { p++; while (*p >= '0' && *p <= '9') { nd++; if (sig < 9) { if (mant || *p != '0') { mant = mant * 10 + (u32)(*p - '0'); sig++; } exp10--; } p++; } }
    *ok = nd > 0;
    if (nd && (*p == 'e' || *p == 'E')) {
        const char *s = p + 1; int en = 0, e = 0, ed = 0;
        if (*s == '+' || *s == '-') en = *s++ == '-';
        while (*s >= '0' && *s <= '9') { if (e < 1000) e = e * 10 + (*s - '0'); ed++; s++; }
        if (ed) { exp10 += en ? -e : e; p = s; }
    }
    while (*p && !is_sp((u8)*p)) p++;              /* rest of a malformed token */
    *pp = p;
    u32 lim = 0x7fffffffu >> q, ip, v;             /* integer-part limit before the shift */
    if (!mant) return 0;
    if (exp10 >= 0) {
        while (exp10-- > 0) { if (mant > lim / 10) { mant = lim + 1; break; } mant *= 10; }
        v = mant > lim ? 0x7fffffffu : mant << q;
    } else {
        int k = -exp10;
        while (k > 9 && mant) { mant /= 10; k--; }
        if (!mant) return 0;
        u32 d = p10[k], r; ip = mant / d; r = mant % d;
        if (ip > lim) v = 0x7fffffffu;
        else {
            u32 f = 0;                             /* q+1 fraction bits by binary long division, then round */
            for (int i = 0; i <= q; i++) { r <<= 1; f <<= 1; if (r >= d) { r -= d; f |= 1; } }
            f = (f + 1) >> 1;
            v = (ip << q) + f; if (v > 0x7fffffffu) v = 0x7fffffffu;
        }
    }
    return neg ? -(int)v : (int)v;
}

/* ---------------- node geometry ---------------- */
typedef struct {
    int n;                                         /* LUT_3D_SIZE */
    int dmin[3], dmax[3];                          /* domain, Q16 */
    u32 den[3];                                    /* 255*(dmax-dmin) in Q16 */
} geo;

/* rgb (Q16 8-bit units, unclipped) of output node i, as ycc_to_rgb() */
static int g_lift;                                 /* CUBE_VLOG_LIFT: sample the cube at the lifted (real V-Log) point */
static void node_rgb(int i, int rgb[3])
{
    int icr = i % 9, icb = (i / 9) % 9, iy = i / 81;
    int y = iy * 32 > 255 ? 255 : iy * 32, cb = (icb * 32 > 255 ? 255 : icb * 32) - 128, cr = (icr * 32 > 255 ? 255 : icr * 32) - 128;
    int yq = y << 16, cbq = cb << 16, crq = cr << 16;          /* Q16 8-bit units */
    if (g_lift) { yq = (32 << 16) + y * 57344; cbq = cb * 57344; crq = cr * 57344; }   /* v = 32/255 + 0.875 y, chroma x 0.875 */
    rgb[0] = yq + (int)(((s64)crq * 91881) >> 16);                                       /* 1.402    */
    rgb[1] = yq - (int)(((s64)cbq * 22553) >> 16) - (int)(((s64)crq * 46802) >> 16);    /* 0.344136, 0.714136 */
    rgb[2] = yq + (int)(((s64)cbq * 116130) >> 16);                                      /* 1.772    */
}
/* cube position (Q16, 0..(n-1)<<16) of clipped value c (Q16, 0..255<<16) on channel ch */
static u32 node_pos(const geo *g, int c, int ch)
{
    s64 num = (s64)c * 1 - (s64)g->dmin[ch] * 255;         /* (c/255 - dmin) scaled by 255 (Q16) */
    if (num <= 0) return 0;
    if ((u64)num >= g->den[ch]) return (u32)(g->n - 1) << 16;
    return udiv64_32(((u64)num * (u32)(g->n - 1)) << 16, g->den[ch]);
}
static int clip255(int v) { return v < 0 ? 0 : v > (255 << 16) ? 255 << 16 : v; }
static void node_cell(const geo *g, const int rgbc[3], int i0[3], u32 f[3])
{
    for (int c = 0; c < 3; c++) {
        u32 p = node_pos(g, rgbc[c], c); int k = (int)(p >> 16);
        if (k > g->n - 2) k = g->n - 2;
        i0[c] = k; f[c] = p - ((u32)k << 16);             /* 0..65536 */
    }
}
static int lerp(int a, int b, u32 f) { return a + (int)(((s64)(b - a) * (s64)f) >> 16); }

/* evaluate node i with planes lo (b0) and hi (b0+1) -> 3 table bytes */
static void node_eval(const geo *g, int i, const i16 *lo, const i16 *hi, int clip, u8 *out)
{
    int rgb[3], rgbc[3], i0[3], o[3]; u32 f[3]; int n = g->n;
    node_rgb(i, rgb); for (int c = 0; c < 3; c++) rgbc[c] = clip255(rgb[c]);
    node_cell(g, rgbc, i0, f);
    int e00 = (i0[1] * n + i0[0]) * 3, e01 = e00 + 3, e10 = e00 + n * 3, e11 = e10 + 3;  /* (g,r) corners */
    for (int c = 0; c < 3; c++) {
        int c00 = lerp(lo[e00 + c], lo[e01 + c], f[0]), c01 = lerp(lo[e10 + c], lo[e11 + c], f[0]);
        int c10 = lerp(hi[e00 + c], hi[e01 + c], f[0]), c11 = lerp(hi[e10 + c], hi[e11 + c], f[0]);
        int v = lerp(lerp(c00, c01, f[1]), lerp(c10, c11, f[1]), f[2]);   /* Q14, 0..1 nominal */
        int v8 = v * 1020;                                                 /* *255, Q14 -> Q16 */
        o[c] = clip ? v8 : rgb[c] + (v8 - rgbc[c]);
    }
    int y  = (int)(((s64)o[0] * 19595 + (s64)o[1] * 38470 + (s64)o[2] * 7471) >> 16);
    int cb = (128 << 16) + (int)(((s64)(o[2] - y) * 36984) >> 16);       /* 1/1.772 */
    int cr = (128 << 16) + (int)(((s64)(o[0] - y) * 46745) >> 16);       /* 1/1.402 */
    int t[3] = { y, cb, cr };
    for (int c = 0; c < 3; c++) { int v = (t[c] + (2 << 16)) >> 18; out[c] = (u8)(v < 0 ? 0 : v > 63 ? 63 : v); }
}

/* ---------------- streaming parser ---------------- */
int cube_convert(const char *path, u8 *table, int clip, void *work, u32 work_len, char *title)
{
    g_lift = (clip & CUBE_VLOG_LIFT) != 0; clip &= 1;
    u8 *w = (u8 *)work; char *line = (char *)w; u8 *chunk = w + LINE_MAX; u8 *b0 = chunk + CHUNK;
    i16 *planes = (i16 *)(void *)(b0 + 732);       /* 256+2048+732 = 3036, 4-aligned */
    geo g; int ll = 0, rc = CUBE_OK, ri = 0, gi = 0, bi = 0, started = 0, ok;
    u32 count = 0, total = 0, plane_vals = 0;
    if (title) title[0] = 0;
    if (work_len < CUBE_WORK_NEED(2)) return CUBE_E_WORK;
    g.n = 0; for (int c = 0; c < 3; c++) { g.dmin[c] = 0; g.dmax[c] = 1 << 16; }
    if (p_fopen(path)) return CUBE_E_OPEN;
    for (int eof = 0; !eof && rc == CUBE_OK; ) {
        int got = p_fread(chunk, CHUNK);
        if (got < 0) { rc = CUBE_E_READ; break; }
        if (got == 0) { eof = 1; chunk[0] = '\n'; got = 1; }            /* flush a last line without newline */
        for (int k = 0; k < got && rc == CUBE_OK; k++) {
            int ch = chunk[k];
            if (ch != '\n' && ch != '\r') { if (ll < LINE_MAX - 1) line[ll++] = (char)ch; continue; }
            line[ll] = 0; ll = 0;
            const char *s = line; while (is_sp((u8)*s)) s++;
            if (!*s || *s == '#') continue;
            if ((*s >= '0' && *s <= '9') || *s == '-' || *s == '+' || *s == '.') {          /* data line */
                int v[3];
                for (int c = 0; c < 3; c++) { v[c] = parse_num(&s, 14, &ok); if (!ok) break; }
                if (!ok) continue;                                     /* cube2gx3.py skips unparsable lines */
                if (!started) {
                    if (!g.n) { rc = CUBE_E_NOSIZE; break; }
                    if (work_len < CUBE_WORK_NEED(g.n)) { rc = CUBE_E_WORK; break; }
                    for (int c = 0; c < 3; c++) { if (g.dmax[c] <= g.dmin[c]) rc = CUBE_E_DOMAIN; g.den[c] = (u32)(g.dmax[c] - g.dmin[c]) * 255u; }
                    if (rc) break;
                    for (int i = 0; i < NODES; i++) {                  /* lower B index of every output node */
                        int rgb[3], rgbc[3], i0[3]; u32 f[3]; node_rgb(i, rgb);
                        for (int c = 0; c < 3; c++) rgbc[c] = clip255(rgb[c]);
                        node_cell(&g, rgbc, i0, f); b0[i] = (u8)i0[2];
                    }
                    plane_vals = (u32)g.n * (u32)g.n * 3u; total = (u32)g.n * (u32)g.n * (u32)g.n; started = 1;
                }
                if (count >= total) { rc = CUBE_E_COUNT; break; }
                i16 *pl = planes + (bi & 1) * plane_vals + ((u32)gi * (u32)g.n + (u32)ri) * 3u;
                for (int c = 0; c < 3; c++) pl[c] = (i16)(v[c] > 32767 ? 32767 : v[c] < -32768 ? -32768 : v[c]);
                count++;
                if (++ri == g.n) { ri = 0; if (++gi == g.n) { gi = 0;
                    if (bi >= 1) {                                     /* planes bi-1 and bi complete */
                        const i16 *lo = planes + ((bi - 1) & 1) * plane_vals, *hi = planes + (bi & 1) * plane_vals;
                        for (int i = 0; i < NODES; i++) if (b0[i] == bi - 1) node_eval(&g, i, lo, hi, clip, table + i * 3);
                    }
                    bi++; } }
                continue;
            }
            if (started) continue;                                     /* keywords after the data: ignore */
            if (kw_is(s, "LUT_3D_SIZE")) { s += 11; int n = parse_num(&s, 0, &ok); if (!ok || n < 2 || n > 65) rc = CUBE_E_SIZE; else g.n = n; }
            else if (kw_is(s, "LUT_1D_SIZE")) rc = CUBE_E_1D;
            else if (kw_is(s, "DOMAIN_MIN") || kw_is(s, "DOMAIN_MAX")) {
                int *d = s[8] == 'I' || s[8] == 'i' ? g.dmin : g.dmax; s += 10; int t[3];
                for (int c = 0; c < 3; c++) { t[c] = parse_num(&s, 16, &ok); if (!ok) break; }
                if (ok) for (int c = 0; c < 3; c++) d[c] = t[c];
            }
            else if (kw_is(s, "LUT_3D_INPUT_RANGE")) {
                s += 18; int lo = parse_num(&s, 16, &ok), hi = ok ? parse_num(&s, 16, &ok) : 0;
                if (ok) for (int c = 0; c < 3; c++) { g.dmin[c] = lo; g.dmax[c] = hi; }
            }
            else if (kw_is(s, "TITLE") && title) {
                s += 5; while (is_sp((u8)*s)) s++; if (*s == '"') s++;
                int j = 0; while (*s && *s != '"' && j < 31) title[j++] = *s++;
                while (j > 0 && is_sp((u8)title[j - 1])) j--; title[j] = 0;
            }
        }
    }
    p_fclose();
    if (rc == CUBE_OK && (!started || count != total)) rc = started ? CUBE_E_COUNT : CUBE_E_NOSIZE;
    return rc;
}

/* ---------------- directory listing (fs-directory.md §2) ---------------- */
typedef struct { const char *path; u16 flags, max; u32 zero; void *cb; u32 user; } fs_find_spec;
#define FS_ENT_SIZE 0x80u
#ifdef CUBE_HOST
int fs_get_volume(int drive, void **vol);
int fs_find(void *vol, fs_find_spec *spec, int *h, void *array, int *found, u32 scan_limit, int *h2);
int fs_find_close(int h, int h2);
#else
static int (* const fs_get_volume)(int, void **) = (int (*)(int, void **))(0x2baf3au | 1);
static int (* const fs_find)(void *, fs_find_spec *, int *, void *, int *, u32, int *) =
    (int (*)(void *, fs_find_spec *, int *, void *, int *, u32, int *))(0x2baaeau | 1);
static int (* const fs_find_close)(int, int) = (int (*)(int, int))(0x2bac64u | 1);
#endif

int cube_list(char names[][CUBE_NAME_LEN], int max, void *work, u32 work_len)
{
    static const char pat[] = "\\LUTS\\*.CUB";
    void *vol = 0; int h = 0, h2 = 0, found = 0, n = 0;
    if ((u32)max > work_len / FS_ENT_SIZE) max = (int)(work_len / FS_ENT_SIZE);
    if (max > 0xffff) max = 0xffff;
    if (max <= 0) return 0;
    if (fs_get_volume(0, &vol) || !vol) return CUBE_E_FS;
    fs_find_spec s; s.path = pat; s.flags = 3; s.max = (u16)max; s.zero = 0; s.cb = 0; s.user = 0;
    int rc = fs_find(vol, &s, &h, work, &found, 0, &h2);
    fs_find_close(h, h2);                                  /* always: releases the directory semaphore */
    if (rc == 0xa508) return 0;                            /* no match (or no \LUTS folder) */
    if (rc) return CUBE_E_FS;
    if (found > max) found = max;
    for (int i = 0; i < found; i++) {
        const u8 *e = (const u8 *)work + (u32)i * FS_ENT_SIZE;
        u32 attr = (u32)e[0x58] | (u32)e[0x59] << 8;
        if (attr & 0x18) continue;                         /* directory / volume label */
        int j = 0; while (j < 12 && e[j]) { names[n][j] = (char)e[j]; j++; }
        names[n][j] = 0; if (j) n++;
    }
    return n;
}

void cube_path(char *dst, const char *name)
{
    const char *d = CUBE_DIR; while (*d) *dst++ = *d++;
    for (int j = 0; j < 12 && name[j]; j++) *dst++ = name[j];
    *dst = 0;
}

void cube_display_name(char *dst, const char *name)
{
    int j = 0; while (j < 8 && name[j] && name[j] != '.') { dst[j] = name[j]; j++; }
    dst[j] = 0;
}
