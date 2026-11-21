/* NOVA features. Everything here changes RAM only (firmware image in RAM, never flash or EEPROM) and can be undone. */
#include "s9menu.h"                                 /* S9: */
#include "feat.h"
#include "gfx.h"
#include "menu.h"
#include "lut3d.h"
#include "lutc.h"
#include "grain.h"
#include "monograin.h"
#include "g9grain.h"                                                  /* G9G */
#include "lutgroups.h"
#include "g9menu.h"   /* G9P */
#include "boot.h"
#include "i18n.h"
config cfg;
const int nova_look_size = sizeof(look);       /* for the PC tools / emu.py */
static char status[80];
const char *feat_status(void) { return status; }
static void set_status(const char *s) { int i = 0; while (s[i] && i < 78) { status[i] = s[i]; i++; } status[i] = 0; }

/* ---------- tone curves ---------- */
static const u8 LAYOUT[28] = {6,6,7,7,7,7,7,7,7,7,7,7,7,7,8,8,8,8,8,8,9,9,9,9,10,11,12,12};
typedef struct { int x[29], y[29]; } knots;
static void rec_decode(const u8 *r, knots *k)
{
    k->x[0] = 0; k->y[0] = 0;
    for (int i = 0; i < 28; i++) { int n = (r[i / 2] >> (4 * (i & 1))) & 15; k->x[i + 1] = k->x[i] + (1 << n); k->y[i + 1] = k->y[i] + 32 * r[14 + i]; }
}
static int knots_at(const knots *k, int x)
{
    if (x <= 0) return 0;
    for (int i = 0; i < 28; i++) if (x <= k->x[i + 1]) return k->y[i] + (k->y[i + 1] - k->y[i]) * (x - k->x[i]) / (k->x[i + 1] - k->x[i]);
    return k->y[28];
}
static int g_tune; static int tune(int y);
static void rec_blend(const u8 *a, const u8 *b, int pct, u8 *out)      /* out = a*(100-pct) + b*pct, in the standard layout */
{
    if (!g_tune && (pct >= 100 || pct <= 0)) { const u8 *src = pct >= 100 ? b : a; for (int i = 0; i < 42; i++) out[i] = src[i]; return; }   /* pass the record through byte-exact:
                                                     re-encoding evaluated the last segment at x = 16384 although the layout ends at 16512 (one step lost at white) */
    knots ka, kb; rec_decode(a, &ka); rec_decode(b, &kb);
    for (int i = 0; i < 14; i++) out[i] = (u8)(LAYOUT[2 * i] | (LAYOUT[2 * i + 1] << 4));
    int x = 0, acc = 0;
    for (int i = 0; i < 28; i++) {
        x += 1 << LAYOUT[i]; int xe = x > 16384 ? 16384 : x;
        int y = (knots_at(&ka, xe) * (100 - pct) + knots_at(&kb, xe) * pct) / 100;
        if (g_tune) y = tune(y);
        int t = (y + 16) / 32, d = t - acc; if (d < 0) d = 0; if (d > 255) d = 255;
        out[14 + i] = (u8)d; acc += d;
    }
}
/* looks from the card: a:\LOOK01.GXL .. LOOK12.GXL made with tools/mklook.py ('GXL1', name[16], record[42], s16 saturation %) */
int n_user_looks; static look user_looks[MAX_USER_LOOKS]; static char user_names[MAX_USER_LOOKS][17]; static short user_sat[MAX_USER_LOOKS];
const look *look_get(int i) { return i <= n_looks ? &looks[i - 1] : &user_looks[i - 1 - n_looks]; }
int look_count(void) { return n_looks + n_user_looks; }
static void user_looks_scan(void)
{
    static char path[] = "a:\\LOOK00.GXL"; u8 b[64]; n_user_looks = 0;
    for (int i = 1; i <= MAX_USER_LOOKS; i++) {
        path[7] = (char)('0' + i / 10); path[8] = (char)('0' + i % 10);
        if (p_file_read(path, b, 64) != 64 || b[0] != 'G' || b[1] != 'X' || b[2] != 'L' || b[3] != '1') continue;
        look *L = &user_looks[n_user_looks]; char *nm = user_names[n_user_looks];
        for (int k = 0; k < 16; k++) nm[k] = (char)b[4 + k]; nm[16] = 0; if (!nm[0]) { nm[0] = 'L'; nm[1] = 'o'; nm[2] = 'o'; nm[3] = 'k'; nm[4] = 0; }
        L->name = nm; L->desc = "Look file from the card"; for (int k = 0; k < 42; k++) L->rec[k] = b[20 + k];
        L->has_fam = 0; L->family_src = -1; L->group = 255; L->mono = 0; user_sat[n_user_looks] = (short)(b[62] | b[63] << 8); n_user_looks++;
    }
}
int mixer_active(void) { const int *p = &cfg.cm_s0; for (int i = 0; i < 16; i++) if (p[i]) return 1; return 0; }
int tone_active(void) { return cfg.t_contrast || cfg.t_shadows || cfg.t_highlights || cfg.t_black || cfg.t_white || cfg.t_mid; }
/* output-referred grade in Q14 (16384 = white); every term keeps black and white anchored except the two level controls */
static int tune(int y)
{
    /* Q14 throughout; every product below stays inside 32 bits (no 64-bit division: there is no runtime library) */
    if (y < 0) y = 0; if (y > 16384) y = 16384;
    int n = 16384 - y;
    if (cfg.t_mid) y += ((y * n) >> 14) * cfg.t_mid * 6 / 250;                                   /* brightness: bends the middle */
    if (y < 0) y = 0; if (y > 16384) y = 16384; n = 16384 - y;
    if (cfg.t_contrast) { int s = ((((y - 7373) * y) >> 14) * n) >> 14; y += s * cfg.t_contrast * 2 / 50; }   /* pivot 0.45 */
    if (y < 0) y = 0; if (y > 16384) y = 16384; n = 16384 - y;
    if (cfg.t_shadows) { int s = ((((((y * n) >> 14) * n) >> 14) * n) >> 14); y += s * cfg.t_shadows * 3 / 50; }
    if (y < 0) y = 0; if (y > 16384) y = 16384; n = 16384 - y;
    if (cfg.t_highlights) { int s = ((((((y * y) >> 14) * y) >> 14) * n) >> 14); y += s * cfg.t_highlights * 3 / 50; }
    if (y < 0) y = 0; if (y > 16384) y = 16384;
    int lo = cfg.t_black * 164, hi = 16384 - cfg.t_white * 164;                                 /* each step = 1 % */
    return lo + (((hi - lo) * y) >> 14);
}
static int lutfilm_active(void); int feat_film_curve_y(const u8 *tab, int s, int x); static u8 film_tab[2187] FAR;
int look_curve_y(int look, int x)
{
    knots k; u8 tmp[42];
    if (look < 0) { rec_decode(rec_standard, &k); return knots_at(&k, x); }           /* -1: untouched camera curve */
    if (look > 0 && look == cfg.look && lutfilm_active()) return feat_film_curve_y(film_tab, cfg.look_strength, x);   /* LUT film: from its table */
    g_tune = tone_active();
    if (look == 0) rec_blend(rec_standard, rec_standard, 0, tmp); else rec_blend(rec_standard, look_get(look)->rec, cfg.look_strength, tmp);
    g_tune = 0; rec_decode(tmp, &k);
    return knots_at(&k, x);
}
/* Looks through pstyle.c (map/photo-style-apply.md): every tone row of every listed style gets the look (so the look
 * does not depend on the selected Photo Style), colour goes into every style's family record, the firmware is asked to
 * recompute at the next live frame, and switching off restores the factory tables compiled into pstyle.c. */
#include "pstyle.h"
static int look_on;
static void companion_lut(void);
#include "vlogluts.h"
static int lut_vbase(void);               /* 1 = the active Live LUT has the V-Log L base (Real Time LUT model) */
#define LOOK_STYLES 7                                    /* Standard .. Portrait (Custom resolves to one of them) */
static void family_edit_all(int nfam, void (*fn)(u32 base, void *ctx), void *ctx) { for (int f = 0; f < nfam; f++) fn(FW_FAMILY_TABLE + (u32)f * FW_FAMILY_SIZE, ctx); }
static void fam_from_look(u32 base, void *ctx)
{
    const look *L = (const look *)ctx; int idx = cfg.look;
    if (L->family_src >= 0 && L->family_src < PS_FAMILIES) { const u8 *src = pstyle_rom_family(L->family_src); for (int i = 0; i < FW_FAMILY_SIZE; i++) p_poke8(base + i, src[i]); }
    else if (idx > n_looks) { const u8 *src = pstyle_rom_family(0); int s = user_sat[idx - 1 - n_looks];
        for (int i = 0; i < FW_FAMILY_SIZE; i++) p_poke8(base + i, src[i]);
        for (int i = 0; i < 8; i++) { u32 a2 = base + 0x10 + 2 * i; int v = (src[0x10 + 2 * i] | src[0x11 + 2 * i] << 8) * s / 100; if (v > 255) v = 255; p_poke16(a2, (u16)v); } }
    else if (L->has_fam) { const u8 *src = pstyle_rom_family(0); for (int i = 0; i < FW_FAMILY_SIZE; i++) p_poke8(base + i, src[i]);
        for (int i = 0; i < 16; i++) p_poke8(base + 0x10 + i, L->fam[i]); for (int i = 0; i < 128; i++) p_poke8(base + 0x40 + i, L->fam[16 + i]); }
}
static void fam_sat(u32 base, void *ctx)
{
    (void)ctx; for (int i = 0; i < 8; i++) { u32 a2 = base + 0x10 + 2 * i; int v = p_peek16(a2) * (100 + cfg.look_sat) / 100; if (v > 255) v = 255; p_poke16(a2, (u16)v); }
}
static void fam_mixer(u32 base, void *ctx)
{
    static const signed char BAND[16] = {5, 6, 7, 0, 0, 1, 1, 2, 2, 3, 3, 4, 4, 5, 5, 5};   /* sector -> band */
    const int *ms = &cfg.cm_s0, *mh = &cfg.cm_h0; (void)ctx;
    for (int i = 0; i < 16; i++) { int b = BAND[i];
        for (int k = 0; k < 2; k++) {
            for (int t = 0; t < 2; t++) { u32 a2 = base + (t ? 0x60 : 0x40) + 2 * i + k; int v = p_peek8(a2) * (100 + ms[b]) / 100; if (v > 255) v = 255; if (v < 0) v = 0; p_poke8(a2, (u8)v); }
            for (int t = 0; t < 2; t++) { u32 a2 = base + (t ? 0xa0 : 0x80) + 2 * i + k; int v = (signed char)p_peek8(a2) + mh[b]; if (v > 127) v = 127; if (v < -128) v = -128; p_poke8(a2, (u8)v); }
        } }
}
static void grain_apply(void); static int film_load(int lk, int var);
void feat_apply_look(void)
{
    pstyle_restore_all_rows(); pstyle_restore_all_families();           /* always start from the factory data */
    look_on = 0;
    int have_look = cfg.look > 0 && cfg.look <= look_count(), vb = lut_vbase();
    if (vb) have_look = 0;
    const look *LK = have_look ? look_get(cfg.look) : 0;
    int lutfilm = LK && cfg.look <= n_looks && LK->lut >= 0;               /* build 2: base + LUT film */
    const u8 *lrec = vb ? vlog_rec : have_look ? LK->rec : 0;
    int lstr = vb || lutfilm ? 100 : cfg.look_strength;                     /* a V-Log-base LUT brings its own curve; a LUT film's base is exact, Strength goes to its LUT */
    if (lrec || tone_active()) {                                    /* tone: look blended over each row's own curve, then the tuner */
        g_tune = tone_active();
        for (int s = 0; s < LOOK_STYLES; s++) {
            int rows[8], n = pstyle_rows_of_style(s, rows, 8);
            for (int i = 0; i < n; i++) {
                u32 ptr[4]; u8 orig[42], out[42]; pstyle_row_ptrs(rows[i], ptr);
                if (!pstyle_row_is_rom(rows[i])) continue;               /* shared row already done for another style */
                for (int j = 0; j < 42; j++) orig[j] = p_peek8(ptr[0] + j);
                rec_blend(orig, lrec ? lrec : orig, lrec ? lstr : 0, out);
                pstyle_install_curve(rows[i], out, PS_A | PS_B | PS_C | PS_D);
            }
        }
        g_tune = 0;
    }
    if (!lrec && cfg.lmonod) mg_lmonod_install();                       /* camera's L.Monochrome rows -> Panasonic L.Monochrome D (G9 record) */
    if (have_look) { if (cfg.look_colour || lutfilm) family_edit_all(5, fam_from_look, (void *)LK); look_on = 1; }
    if (cfg.look_sat && !cfg.live) family_edit_all(5, fam_sat, 0);
    if (mixer_active()) family_edit_all(5, fam_mixer, 0);
    int film_missing = 0;
    if (lutfilm) { if (cfg.film_var < 0 || cfg.film_var > LK->nvar) cfg.film_var = 0; film_missing = !film_load(cfg.look, cfg.film_var); }
    companion_lut();
    feat_apply_engine();
    grain_apply();
    pstyle_refresh();                                                    /* the firmware recomputes the style at the next live frame */
    set_status(film_missing ? "Film LUT not found: copy the build-2 NOVALUTS.BIN to the card" : vb ? "V-Log L base for the Live LUT" : look_on ? "Film loaded" : (tone_active() ? "Tone tuner applied" : "Camera style restored"));
}
/* ---------- stills grain (firmware's Rough-Monochrome grain stage, grain.c / map/grain-stage.md) ----------
 * Effective level: the Grain setting (Film default / Off / Low / Standard / High); "Film default" = the loaded film's
 * stock default (looks.c), off without a film. Code patches in the still path: installed only after the user loaded a
 * film or touched Grain in this session (never at start-up from NOVA.CFG), removed when the level becomes Off. */
static int grain_session;
int feat_grain_level(void)
{
    if (cfg.grain > 0) return cfg.grain - 1;
    return cfg.look > 0 && cfg.look <= n_looks ? looks[cfg.look - 1].grain : 0;
}
static void grain_apply(void)
{
    int lv = feat_grain_level();
    if (!grain_session && lv) return;
    if (lv <= 0) { g9g_hook_off(); if (grain_state() & 0x100) grain_off(); return; }   /* G9G: Lumix hook out first */
    int lumix = cfg.grain_type == 0;                                    /* G9G: Lumix (G9) rides on the forced Rough path */
    int sz = GRAIN_SIZE_NATIVE;                                         /* slim: the "Grain size (test)" experiment is gone */
    if (grain_set(lv, sz) < 0) { cfg.grain = 1; g9g_hook_off(); grain_off(); set_status("Grain: firmware bytes differ, left off"); return; }
    if (!lumix) g9g_hook_off();                                         /* G9G */
    else if (g9g_hook_set(lv) < 0) set_status("Lumix grain: firmware bytes differ, Rough grain used");   /* G9G */
}
void feat_grain_changed(void) { grain_session = 1; grain_apply(); }
/* ---------- video ---------- */
/* 29:59: the predicate 0xbe23e is `push {r4,lr}; bl 0xbe22e; ...`. The patch replaces the bl at 0xbe240 with
 * `movs r0,#0; pop {r4,pc}` — four bytes inside one cache line (0xbe23e itself straddles two lines, so the function
 * start is not touched). */
static const u8 LIMIT_ORIG[4] = {0xff, 0xf7, 0xf5, 0xff}, LIMIT_OFF[4] = {0x00, 0x20, 0x10, 0xbd};
void feat_apply_rec_limit(void)
{
    u32 cur = p_peek32(0xbe240);
    if (cfg.rec_limit_off) { if (cur == 0xfff5f7ffu && p_peek16(0xbe23e) == 0xb510) p_code_patch(0xbe240, LIMIT_OFF, 4); else if (cur != 0xbd102000u) { cfg.rec_limit_off = 0; set_status("Limit check not as expected: left alone"); return; } }
    else if (cur == 0xbd102000u) p_code_patch(0xbe240, LIMIT_ORIG, 4);
    set_status(cfg.rec_limit_off ? "29:59 limit removed (takes effect at next recording)" : "29:59 limit restored");
}
/* The limit for MP4 below 50 Mbps is a separate check in the recording engine (postboot2 0xd32988) — only its RAM caps are touched here. */
/* video quality override: the UI's quality id for MP4 lives in the settings mirror; ids outside the menu select encoder
 * entries the firmware carries but does not list. The original id is put back when the override is switched off. */
#define S_BASE 0x01f600c8u
static const u8 VQ_ID[] = { 0, 0x2a, 0x2d, 0x34, 0x2b, 0x2e, 0x35, 0x2c, 0x2f, 0x14 };   /* C4K and 24.00p ids are left out: no matching sensor readout */
static int vq_saved = -1;
/* 4K bitrate [video-fix 32]: the slot copy of an encoder entry has its target w15 clamped to w17 x 48 Mbps (0x2d17d4;
 * w17 = 2 in every 4K entry, the speed percent 0x01d6d838 is 100) and every per-mode rate-control value is then scaled by
 * clamped/target (0x2d1816: 0x378-byte record, 0x2d1a82: 12-byte record). That is why 200/192 M gave 54 Mbps: the target
 * stayed 96 M and the rate-control values were halved. Fix: w17 = ceil(target / 48 M) and the bitrate-proportional values
 * of each mode's records (+0x1a0, +0x1f8 / words 0, 1; 2x in the 200 M FHD entry 37) scaled by target / 96 M.
 * Buffer w0 stays stock unless br_w0 is set (bytes; the largest table value is 0x4200000). */
#define ENC_TABLE 0x01d69b38u
static const u8 ENC_4K[] = { 9, 10, 24, 19, 21, 26, 13, 14 };   /* [video-fix 23] + 19 (4K 24.00p, mode 39), 21 / 26 (open gate key 0x94: 4:3 24.00 / 23.976) */
static const u8 MODE_4K[] = { 27, 28, 44, 39, 41, 46, 31, 32 }; /* engine mode of each entry (0x341302 is mode -> entry; checked at run time) */
static const u32 BR[] = { 0, 125000000u, 150000000u, 200000000u };
static const u16 BR_REC[] = { 0x1a0, 0x1f8 };                     /* 0x33c83a record words scaled with the bitrate */
static u32 br_orig[8][4], br_rec[8][4]; static u32 br_ra[8], br_rb[8]; static int br_saved;
volatile u32 br_w0;                                              /* 0 = stock stream buffer; else bytes (0x1000000..0x4200000) */
int br_dbg[4];
/* open gate and full-width 4K (opengate.c, map/open-gate.md): readout row of 4K Photo, engine key, "normal movie" file
 * marking, 4:3 aspect. The sensor window follows the camera's own Aspect Ratio setting, which must match. */
int og_state(void); int og_set(int mode); int og_is24(void);
int c24_set(int mode); int c24_state_get(void); void c24_poll(void); int c24_reason_get(void); int c24_fix_poll(void);   /* expo.c (map/expo-timing.md, map/video-fix.md) */
int sscan_set(u32 hz_x100); void sscan_off(void); void sscan_poll(void);
void ecm_set(int on, int autoiso_only); void ecm_poll(void);
static void gate_apply(void)
{
    /* [video-fix 23] one choice: 4:3 24p from the full-height sensor readout, 4128x3096 window (opengate.c) */
    static const char *const ERR[] = {"", "firmware bytes differ: not applied", "not while recording", "needs Rec Format MP4", "leave 4K Photo drive mode first",
        "", "set the camera's Aspect Ratio to 4:3 first", "set Rec Quality 4K 24p first", "", "switch 4K 24p off first", "disabled (og24_allow)", "window values invalid (og_fh_* / og_win_*)"};
    static char msg[80];
    int cur = og_state(); if (cur == (cfg.open_gate ? 1 : 0)) return;
    int r = og_set(cfg.open_gate ? 1 : 0);
    if (r < 0) { msg[0] = 0; char *q = s_cat(msg, tr("Open gate: ")); s_cat(q, ERR[-r <= 11 && ERR[-r][0] ? -r : 1]); cfg.open_gate = cur; set_status(msg); return; }
    extern int og_is24c(void);
    set_status(!cfg.open_gate ? "Open gate off" : og_is24c() ? "Open gate 4:3 24.00p on: re-enter movie mode" : "Open gate 4:3 23.98p on: re-enter movie mode");
}
/* 4K 24p (expo.c): 1 = 24.00p stock crop, 2 = 23.98p full width, 3 = 24.00p full width. Mutually exclusive with open gate
 * (the full-width modes re-point the same readout row id 0x0d) and with the hidden-quality override (both select qids). */
static void c24_apply(void)
{
    static const char *const OK[] = {"4K 24p off: camera quality back to 4K 23.98p", "4K 24.00p set: re-enter movie mode", "4K 23.98p full width set: re-enter movie mode", "4K 24.00p full width set: re-enter movie mode"};
    int cur = c24_state_get(); if (cur == cfg.c24) return;
    if (cfg.c24) {
        const char *why = og_state() > 0 ? "4K 24p: switch Open gate off first" : cfg.vq ? "4K 24p: set Hidden quality back to Camera menu first"
                        : p_peek8(S_BASE + 0x15c) != 5 ? "4K 24p needs Rec Format MP4" : p_recording() ? "4K 24p: not while recording" : 0;
        if (why) { cfg.c24 = cur; set_status(why); return; }
    }
    /* [video-fix] every refusal names its reason (c24_set codes in expo.c) */
    static const char *const ERR[] = {"", "4K 24p: not while recording", "4K 24p: engine key row 0x1037af4 (key 0x79) not stock: not applied",
        "4K 24p: mode-8 timing record not stock (0x6ba41e..): not applied", "4K 24p full width: readout tables not stock (0x280a00 / 0x6b5a28 / LVM 35 / 0x6ba8d0): not applied",
        "4K 24p: timing table end (0x6ba8dc) not stock: not applied", "4K 24p: camera UI task not reachable, quality not set: nothing applied",
        "4K 24p full width: set the camera's Aspect Ratio to 16:9 first", "4K 24p: set Rec Quality to 4K 24p in the camera menu first"};
    int r = c24_set(cfg.c24);
    if (r < 0) { cfg.c24 = c24_state_get(); set_status(ERR[-r <= 8 ? -r : 1]); return; }
    set_status(OK[cfg.c24 & 3]);
}
static void br_apply(void)
{
    u32 (*const mode_entry)(u32) = (u32 (*)(u32))(0x341302u | 1), (*const mode_rc)(u32) = (u32 (*)(u32))(0x33c83au | 1),
        (*const mode_r12)(u32) = (u32 (*)(u32))(0x33dca8u | 1);
    if (!br_saved) {
        for (int i = 0; i < 8; i++) {
            u32 e = ENC_TABLE + 0x68 * ENC_4K[i];
            br_orig[i][0] = p_peek32(e + 0x14); br_orig[i][1] = p_peek32(e + 0x3c); br_orig[i][2] = p_peek32(e + 0x44); br_orig[i][3] = p_peek32(e);
            br_ra[i] = br_rb[i] = 0;
            if (mode_entry(MODE_4K[i]) == e) { br_ra[i] = mode_rc(MODE_4K[i]); br_rb[i] = mode_r12(MODE_4K[i]); }
            if (br_ra[i]) { br_rec[i][0] = p_peek32(br_ra[i] + BR_REC[0]); br_rec[i][1] = p_peek32(br_ra[i] + BR_REC[1]); }
            if (br_rb[i]) { br_rec[i][2] = p_peek32(br_rb[i]); br_rec[i][3] = p_peek32(br_rb[i] + 4); }
        }
        br_saved = 1;
    }
    if (p_recording()) return;                                     /* never change the rate set-up under a running encoder */
    int n = 0;
    for (int i = 0; i < 8; i++) {
        u32 e = ENC_TABLE + 0x68 * ENC_4K[i];
        if (br_orig[i][0] != 100000000u || br_orig[i][1] != 96000000u || br_orig[i][2] != 2) continue;   /* not the table we expect */
        u32 pk = br_orig[i][0], tg = br_orig[i][1], cls = br_orig[i][2], w0 = br_orig[i][3], num = 1, den = 1;
        if (cfg.br4k > 0 && cfg.br4k < (int)(sizeof BR / sizeof BR[0])) {
            pk = BR[cfg.br4k]; tg = pk / 100 * 96; cls = (tg + 47999999u) / 48000000u;
            num = tg / 1000000u; den = br_orig[i][1] / 1000000u;     /* 120/96, 144/96, 192/96 */
            if (br_w0 >= 0x1000000u && br_w0 <= 0x4200000u) w0 = br_w0 & ~0xffffu;
        }
        p_poke32(e + 0x14, pk); p_poke32(e + 0x3c, tg); p_poke32(e + 0x44, cls); p_poke32(e, w0);
        if (br_ra[i]) { p_poke32(br_ra[i] + BR_REC[0], br_rec[i][0] * num / den); p_poke32(br_ra[i] + BR_REC[1], br_rec[i][1] * num / den); }
        if (br_rb[i]) { p_poke32(br_rb[i], br_rec[i][2] * num / den); p_poke32(br_rb[i] + 4, br_rec[i][3] * num / den); }
        n++;
    }
    br_dbg[0] = n; br_dbg[1] = cfg.br4k; br_dbg[2] = (int)br_ra[2]; br_dbg[3] = (int)br_rb[2];
}
void feat_apply_video(void)
{
    u32 q = S_BASE + 0x1db;
    gate_apply();
    c24_apply();
    if (cfg.vq > 0 && c24_state_get()) { cfg.vq = 0; set_status("Hidden quality: switch 4K 24p off first"); }
    if (cfg.vq > 0 && cfg.vq < (int)sizeof VQ_ID) {
        if (p_peek8(S_BASE + 0x15c) != 5) { set_status("Quality override needs Rec Format = MP4"); cfg.vq = 0; }
        else { if (vq_saved < 0) vq_saved = p_peek8(q); p_poke8(q, VQ_ID[cfg.vq]); set_status("Quality override set: re-enter movie mode to apply"); }
    }
    if (cfg.vq == 0 && vq_saved >= 0) { p_poke8(q, (u8)vq_saved); vq_saved = -1; set_status("Camera quality restored"); }
    br_apply();
}

/* Synchro Scan (expo.c): exposure 1/(hz) s in Creative Video mode while the camera's Tv stays at the value it had when
 * switched on (the camera keeps showing that standard Tv; NOVA's chip shows the frequency) */
void feat_apply_sscan(void)
{
    if (!cfg.sscan) { sscan_off(); set_status("Synchro Scan off"); return; }
    int r = sscan_set((u32)cfg.sscan_hz);
    if (r == -2) { cfg.sscan = 0; set_status("Synchro Scan works in Creative Video mode (M or S): switch the mode dial first"); return; }
    if (r == -3) { cfg.sscan = 0; set_status("Synchro Scan: set the Creative Video exposure mode to S or M"); return; }
    if (r < 0) { cfg.sscan = 0; set_status("Synchro Scan: frequency out of range"); return; }
    set_status("Synchro Scan on (Creative Video)");
}
int feat_sscan_text(char *b)                     /* "SS 50.00 Hz"; 0 = off */
{
    if (!cfg.sscan) { b[0] = 0; return 0; }
    char *p = s_cat(b, "SS "); p += fmt_int(p, cfg.sscan_hz / 100); *p++ = '.'; *p++ = (char)('0' + cfg.sscan_hz / 10 % 10); *p++ = (char)('0' + cfg.sscan_hz % 10); s_cat(p, " Hz");
    return 1;
}
void feat_apply_ecm(void) { ecm_set(cfg.ecm, 0); set_status(cfg.ecm ? "Exposure compensation in M: on (dial click as in P/A/S)" : "Exposure compensation in M: off"); }
/* USB webcam (usbcam.c, map/webcam.md): the firmware's Wi-Fi live-view JPEG pipeline without Wi-Fi, frames pulled by
 * live/gx80cam.py over USB. Exclusive with NOVA's live analysis (same capture service). */
#include "usbcam.h"
void feat_webcam_toggle(void)
{
    if (ucam_state() == UCAM_ST_RUN) { ucam_stop(); set_status("USB webcam stopping"); return; }
    if (ucam_state() == UCAM_ST_STOPPING) { set_status("USB webcam is stopping"); return; }
    int r = ucam_start_mjpeg(0, 0);
    static const char *const E[] = {"", "USB webcam: busy state", "USB webcam: Wi-Fi live view is running", "USB webcam: firmware callbacks differ, not started", "USB webcam: no live-view capture (recording mode needed)", "USB webcam: only in plain live view, not recording", "USB webcam: configuration refused"};
    set_status(r < 0 ? E[-r <= 6 ? -r : 1] : "USB webcam running: start live/gx80cam.py on the PC");
}
const char *feat_webcam_text(void)
{
    static char b[48]; char *p = b; b[0] = 0; int st = ucam_state();
    if (st == UCAM_ST_RUN) { p = s_cat(p, tr("Running  ")); p += fmt_int(p, (int)ucam_frames()); s_cat(p, tr(" frames")); }
    else if (st == UCAM_ST_STOPPING) s_cat(p, tr("Stopping"));
    else if (ucam_last_err()) { p = s_cat(p, tr("Off  (error ")); p += fmt_int(p, ucam_last_err()); s_cat(p, ")"); }
    else s_cat(p, tr("Off"));
    return b;
}
int feat_webcam_running(void) { return ucam_state() != UCAM_ST_OFF; }
/* ---------- audio: automatic level control (applies at record start) ---------- */
void feat_apply_assist(void)
{
    u8 alc = p_peek8(0x1d6fd78 + 0x1c); if (alc <= 1) p_poke8(0x1d6fd78 + 0x1c, cfg.alc_off ? 0 : 1);
    set_status(cfg.alc_off ? "Auto level control off" : "Auto level control on");
}
void feat_note(const char *m, u32 ms);
/* ---------- live image engine: edits applied to every register image right before the hardware gets it ----------
 * The hook runs in the firmware's two image-processing tasks, possibly at the same time on two cores, once per job.
 * It only reads a "plan": an immutable block published through one pointer. A new plan is built in the other block. */
typedef struct { u32 serial; u8 lut_on, lut_flags, tone_on, sat_on, texture; int sat; u8 rec[42]; u16 packed[LUT3D_PACKED_U16] __attribute__((aligned(4))); } plan;   /* packed is copied with word loads: keep it 4-byte aligned */
static plan plans[2]; static plan *volatile cur_plan; static int plan_idx; static u32 lut_serial = 0x4e560000u;
int n_luts; char lut_name[MAXLUT][20]; unsigned char lut_group[MAXLUT];
static u8 lut_tab[2187] FAR; static int lut_loaded = -1;            /* FAR: outside NOVA's image (plat.h) */
#include "cube.h"
#define MAXCUBE 32
static char cube_names[MAXCUBE][CUBE_NAME_LEN]; static int n_cubes, first_cube;   /* standard .cube files in a:\\LUTS (8.3 names) */
static int n_pack_luts; static u8 user_lut_no[16];         /* LUTs after the pack: the built-in V-Log tables, then a:\\LUTnn.GX3 (tools/cube2gx3.py) */
static int first_gx3;                                       /* index of the first .GX3 file (= n_pack_luts + N_VLOG_LUTS) */
void feat_ip_edit(u8 *image, u32 type)
{
    const plan *p = cur_plan; (void)type;
    if (!p) return;
    if (p->tone_on) tone_install(image, p->rec);
    if (p->sat_on) chroma_install(image, p->sat);
    if (p->lut_on) { lut3d_apply_packed(image, p->packed, p->serial); if (p->lut_flags != 5) lut3d_set_flags(image, p->lut_flags); }
    if (p->texture) mg_grain_edit(image, type, p->texture);             /* "Texture": sensor noise revealed (NR down, detail up) */
}
#define LUT_REC 2212
static const char LUT_PATH[] = "a:\\NOVALUTS.BIN";
static void luts_scan(void)                       /* names and groups of every LUT in the pack */
{
    static u8 rec[LUT_REC] FAR; u8 hd[8]; n_luts = 0;
    if (p_fopen(LUT_PATH)) return;
    if (p_fread(hd, 8) == 8 && hd[0] == 'N' && hd[1] == 'L' && hd[2] == 'U' && hd[3] == 'T' && (hd[6] | hd[7] << 8) == LUT_REC) {
        int n = hd[4] | hd[5] << 8; if (n > MAXLUT) n = MAXLUT;
        for (int i = 0; i < n; i++) { if (p_fread(rec, LUT_REC) != LUT_REC) break; for (int k = 0; k < 19; k++) lut_name[i][k] = (char)rec[k]; lut_name[i][19] = 0; lut_group[i] = rec[20]; n_luts++; }
    }
    p_fclose();
    n_pack_luts = n_luts;
    for (int i = 0; i < N_VLOG_LUTS && n_luts < MAXLUT; i++) { const char *q = vlog_lut_name[i]; int k = 0; for (; q[k] && k < 19; k++) lut_name[n_luts][k] = q[k]; lut_name[n_luts][k] = 0; lut_group[n_luts] = 0; n_luts++; }
    first_gx3 = n_luts;
    static char path[] = "a:\\LUT00.GX3"; static u8 hd2[16];
    for (int i = 1; i <= 16 && n_luts < MAXLUT; i++) {
        path[6] = (char)('0' + i / 10); path[7] = (char)('0' + i % 10);
        if (p_fopen(path)) continue;
        if (p_fread(hd2, 16) == 16 && hd2[0] == 'G' && hd2[1] == 'X' && hd2[2] == '3' && hd2[3] == 'L') {
            for (int k = 0; k < 10; k++) lut_name[n_luts][k] = (char)hd2[6 + k]; lut_name[n_luts][10] = 0; if (!lut_name[n_luts][0]) { lut_name[n_luts][0] = 'L'; lut_name[n_luts][1] = 'U'; lut_name[n_luts][2] = 'T'; lut_name[n_luts][3] = 0; }
            lut_group[n_luts] = LUT_GROUP_CARD; user_lut_no[n_luts - first_gx3] = (u8)i; n_luts++; }
        p_fclose();
    }
    u32 wl; void *cube_work = p_scratch(&wl);                           /* the renderer's band buffer: free between frames */
    first_cube = n_luts; n_cubes = cube_list(cube_names, MAXCUBE, cube_work, wl); if (n_cubes < 0) n_cubes = 0;
    for (int i = 0; i < n_cubes && n_luts < MAXLUT; i++) { cube_display_name(lut_name[n_luts], cube_names[i]); lut_group[n_luts] = LUT_GROUP_CARD; n_luts++; }
}
/* any LUT as a 9x9x9 table: pack, built-in, .GX3 file or .cube file (also used by the menu's preview) */
int feat_lut_table(int idx, u8 *dst)
{
    static u8 rec[LUT_REC] FAR; u8 hd[8]; int ok = 0;
    if (idx < 0 || idx >= n_luts) return 0;
    if (idx >= first_cube && idx - first_cube < n_cubes) {              /* a .cube file: parsed and resampled to 9x9x9 here */
        char path[24]; u32 wl; void *cube_work = p_scratch(&wl); cube_path(path, cube_names[idx - first_cube]);
        return cube_convert(path, dst, 0, cube_work, wl, 0) == CUBE_OK;
    }
    if (idx >= n_pack_luts && idx < first_gx3) { const u8 *t = vlog_lut[idx - n_pack_luts]; for (int i = 0; i < 2187; i++) dst[i] = t[i]; return 1; }
    if (idx >= first_gx3) {                                              /* a single .GX3 file */
        static char path[] = "a:\\LUT00.GX3"; int no = user_lut_no[idx - first_gx3]; path[6] = (char)('0' + no / 10); path[7] = (char)('0' + no % 10);
        if (p_fopen(path)) return 0;
        ok = p_fread(hd, 8) == 8 && p_fread(hd, 8) == 8 && p_fread(dst, 2187) == 2187; p_fclose();
        return ok;
    }
    if (p_fopen(LUT_PATH)) return 0;
    if (!p_fseek(8u + (u32)idx * LUT_REC + 24u)) { ok = p_fread(dst, 2187) == 2187; p_fclose(); return ok; }   /* build 2: one seek, one read */
    if (p_fread(hd, 8) == 8) { ok = 1; for (int i = 0; i <= idx; i++) if (p_fread(rec, LUT_REC) != LUT_REC) { ok = 0; break; }
        if (ok) for (int i = 0; i < 2187; i++) dst[i] = rec[24 + i]; }
    p_fclose(); return ok;
}
/* ---- LUT films (build 2): a shelf film = Standard-derived neutral base (Standard tone record on every style row,
 * Standard colour family) + a film-emulation 3D LUT from NOVALUTS.BIN (Rec.709 in, the camera's own processed output),
 * blended toward the identity by Strength. The camera has ONE 3D LUT, so a film and a user Live LUT with base "Camera
 * style" are composed into one table at load time: T = userLUT(film(x)) (the film is the look, the Real Time LUT goes
 * on top, as a Lumix user expects); a V-Log-base Live LUT replaces the film (unchanged). The pack index in looks.c is
 * checked against the record name; a different NOVALUTS.BIN is searched by name. */
static u8 film_tab[2187] FAR, comp_tab[2187] FAR;
static int film_key = -1, film_ok;                    /* film_key = look * 8 + variant of film_tab */
static int name19(const char *a, const char *b) { for (int i = 0; i < 19; i++) { if (a[i] != b[i]) return 0; if (!a[i]) return 1; } return 1; }
int feat_film_lut_index(int lk, int var)              /* pack index of film lk (variant var, 0 = canonical); -1 none, -2 missing */
{
    if (lk <= 0 || lk > n_looks) return -1;
    const look *L = &looks[lk - 1]; if (L->lut < 0) return -1;
    int idx = L->lut, shift = 0;
    if (!(idx < n_pack_luts && L->lutname && name19(lut_name[idx], L->lutname))) {
        idx = -2; for (int i = 0; L->lutname && i < n_pack_luts; i++) if (name19(lut_name[i], L->lutname)) { idx = i; break; }
        if (idx < 0) return -2;
        shift = 1;                                     /* another pack: variants unreliable */
    }
    if (var > 0 && var <= L->nvar && !shift && L->var[var - 1] >= 0 && L->var[var - 1] < n_pack_luts) idx = L->var[var - 1];
    return idx;
}
int feat_film_is_lut(int lk) { return lk > 0 && lk <= n_looks && looks[lk - 1].lut >= 0; }
int feat_film_nvar(int lk) { return lk > 0 && lk <= n_looks ? looks[lk - 1].nvar : 0; }
const char *feat_film_var_name(int lk, int var) { int i = feat_film_lut_index(lk, var); return i >= 0 ? lut_name[i] : "-"; }
/* the film's table (variant var) at 100 %: for the detail screen's previews too; 1 = ok */
int feat_film_table(int lk, int var, u8 *dst) { int i = feat_film_lut_index(lk, var); return i >= 0 && feat_lut_table(i, dst); }
static int film_load(int lk, int var)
{
    int key = lk * 8 + var; if (key == film_key) return film_ok;
    film_key = key; film_ok = feat_film_table(lk, var, film_tab); return film_ok;
}
static int lutfilm_active(void) { return cfg.look > 0 && cfg.look <= n_looks && looks[cfg.look - 1].lut >= 0 && film_ok && film_key == cfg.look * 8 + cfg.film_var; }
/* tone of a LUT film for the curve previews: LUT( tune( Standard(x) ) ), Q14 in and out; tab = the film's table, s = strength */
int feat_film_curve_y(const u8 *tab, int s, int x)
{
    knots k; rec_decode(rec_standard, &k); int y = knots_at(&k, x);
    if (tone_active()) y = tune(y);
    if (y < 0) y = 0; if (y > 16384) y = 16384;
    int c16 = y * 255 / 1024;                          /* 8-bit code in Q4 */
    int a = c16 >> 4, f = c16 & 15, l0 = lut9_luma_q4(tab, a), l1 = lut9_luma_q4(tab, a < 255 ? a + 1 : 255);
    int out16 = (l0 * (16 - f) + l1 * f) >> 4;         /* Q4 code */
    out16 = c16 + (out16 - c16) * s / 100;
    return out16 * 1024 / 255;
}
/* ---- Real Time LUT model (Lumix S5 II / S9): a Live LUT = LUT + BASE + OPACITY ----
 * Base "Camera style" (pack and built-in LUTs are Rec.709 LUTs): the table goes on top of whatever Photo Style or film is
 * selected. Base "V-Log L" (default for card LUTs, a:\LUTS\*.CUB and LUTnn.GX3, as on Lumix cameras; per file in
 * NOVA.CFG): NOVA installs the V-Log L record on every style row (pstyle) and sends the composition T(node) =
 * userLUT(lift(node)) to the hardware, because the record outputs V-Log without its 12.5 % black lift while the user's
 * LUT expects real V-Log code: lift = Y' = 32 + 0.875 Y, Cb/Cr' = 128 + 0.875 (Cb/Cr - 128) (8-bit units). Opacity
 * (ui_lut_strength) blends the composed table towards "base only": the plain lift table for V-Log, identity otherwise.
 * Loading a film while a V-Log-base LUT is on replaces the base (the LUT goes off, as on Lumix when the Photo Style
 * changes); switching the LUT off puts the previous film back. */
#define MAXBASE 32
static char base_name[MAXBASE][CUBE_NAME_LEN]; static u8 base_val[MAXBASE]; static int n_base;
static int look_stash, stash_on;
int feat_lut_is_card(int idx) { return idx >= first_gx3 && idx < n_luts; }
static void card_name(int idx, char *d)          /* file name as stored in NOVA.CFG */
{
    if (idx >= first_cube && idx - first_cube < n_cubes) { const char *q = cube_names[idx - first_cube]; int k = 0; for (; q[k] && k < CUBE_NAME_LEN - 1; k++) d[k] = q[k]; d[k] = 0; return; }
    int no = user_lut_no[idx - first_gx3]; d[0] = 'L'; d[1] = 'U'; d[2] = 'T'; d[3] = (char)('0' + no / 10); d[4] = (char)('0' + no % 10); d[5] = '.'; d[6] = 'G'; d[7] = 'X'; d[8] = '3'; d[9] = 0;
}
static int name_eq(const char *a, const char *b) { while (*a && (*a | 32) == (*b | 32)) a++, b++; return !*a && !*b; }
int feat_lut_base(int idx)                       /* 1 = V-Log L, 0 = camera style */
{
    if (!feat_lut_is_card(idx)) return 0;
    char n[CUBE_NAME_LEN]; card_name(idx, n);
    for (int i = 0; i < n_base; i++) if (name_eq(base_name[i], n)) return base_val[i];
    return 1;
}
static void base_store(const char *n, int v)
{
    int i = 0; while (i < n_base && !name_eq(base_name[i], n)) i++;
    if (i == n_base) { if (n_base >= MAXBASE) return; n_base++; }
    int k = 0; for (; n[k] && k < CUBE_NAME_LEN - 1; k++) base_name[i][k] = n[k]; base_name[i][k] = 0; base_val[i] = (u8)(v ? 1 : 0);
}
static int lut_vbase(void) { return cfg.lut > 0 && cfg.lut <= n_luts && feat_lut_base(cfg.lut - 1); }
/* bilinear-in-each-axis (trilinear) sample of a 9x9x9 table at 8-bit YCbCr (y, cb, cr) given in Q8 */
static int lat(int v8q, int *f)                  /* lattice cell of a Q8 8-bit value: nodes at 0,32,..,224,255 */
{
    if (v8q >= 224 << 8) { *f = ((v8q - (224 << 8)) * 256 / 31) >> 8; if (*f > 256) *f = 256; return 7; }
    if (v8q < 0) { *f = 0; return 0; }
    *f = (v8q & ((32 << 8) - 1)) >> 5; return v8q >> 13;
}
static void resample_lift(const u8 *src, u8 *dst)   /* dst(node) = src(lift(node)), integer trilinear */
{
    for (int iy = 0, i = 0; iy < 9; iy++) for (int ib = 0; ib < 9; ib++) for (int ir = 0; ir < 9; ir++, i += 3) {
        int y = iy * 32 > 255 ? 255 : iy * 32, cb = ib * 32 > 255 ? 255 : ib * 32, cr = ir * 32 > 255 ? 255 : ir * 32;
        int fy, fb, fr, ky = lat((32 << 8) + y * 224, &fy), kb = lat((128 << 8) + (cb - 128) * 224, &fb), kr = lat((128 << 8) + (cr - 128) * 224, &fr);
        for (int c = 0; c < 3; c++) { int acc = 0;
            for (int a = 0; a < 2; a++) for (int b = 0; b < 2; b++) for (int d = 0; d < 2; d++) {
                int w = (a ? fy : 256 - fy) * (b ? fb : 256 - fb) * (d ? fr : 256 - fr);                /* <= 2^24 */
                if (w) acc += w * src[(((ky + a) * 9 + kb + b) * 9 + kr + d) * 3 + c]; }                 /* <= 63 * 2^24 < 2^31 */
            dst[i + c] = (u8)((acc + (1 << 23)) >> 24); }
    }
}
/* the table that goes to the hardware for LUT idx before opacity: base applied (V-Log: composed with the lift) */
int feat_lut_hw_table(int idx, u8 *dst)
{
    int vb = feat_lut_base(idx);
    if (vb && idx >= first_cube && idx - first_cube < n_cubes) {          /* .cube: sampled at the lifted points directly */
        char path[24]; u32 wl; void *cube_work = p_scratch(&wl); cube_path(path, cube_names[idx - first_cube]);
        return cube_convert(path, dst, CUBE_VLOG_LIFT, cube_work, wl, 0) == CUBE_OK;
    }
    if (!vb) return feat_lut_table(idx, dst);
    u32 wl; u8 *raw = (u8 *)p_scratch(&wl);                              /* the band buffer: free between menu frames */
    if (!feat_lut_table(idx, raw)) return 0;
    resample_lift(raw, dst); return 1;
}
static int lut_loaded_base = -1;
static int lut_load(int idx)
{
    int vb = feat_lut_base(idx);
    if (idx == lut_loaded && vb == lut_loaded_base) return 1;
    int ok = feat_lut_hw_table(idx, lut_tab); lut_loaded = ok ? idx : -1; lut_loaded_base = vb; return ok;
}
/* Live LUT opacity (ui_lut_strength, 0..100, menu.h): blend the table towards "base only" before packing. With the flags
 * byte 0x07 the hardware outputs node values absolutely, so "camera style" is the absolute identity: node (iy, icb, icr)
 * = {8*iy, 8*icb, 8*icr} clipped to 63 (lut3d.h); "V-Log" is the plain lift table. Integer maths only. */
static u8 lut_mix[2187] FAR;
static void lut_blend(const u8 *src, u8 *dst, int s, int vbase)
{
    if (s < 0) s = 0; if (s > 100) s = 100;
    const u8 *lift = vlog_lut[VLOG_LIFT];
    for (int iy = 0, i = 0; iy < 9; iy++) for (int ib = 0; ib < 9; ib++) for (int ir = 0; ir < 9; ir++, i += 3) {
        int id[3] = { iy * 8 > 63 ? 63 : iy * 8, ib * 8 > 63 ? 63 : ib * 8, ir * 8 > 63 ? 63 : ir * 8 };
        for (int c = 0; c < 3; c++) { int t = vbase ? lift[i + c] : id[c], v = t + ((int)src[i + c] - t) * s / 100; dst[i + c] = (u8)(v < 0 ? 0 : v > 63 ? 63 : v); }
    }
}
/* the menu's preview: composed table at the current opacity (returns the base: the menu then feeds the chart through
 * the V-Log curve first) */
int feat_lut_preview(int idx, u8 *dst)
{
    if (!feat_lut_hw_table(idx, dst)) return -1;
    int vb = feat_lut_base(idx); lut_blend(dst, dst, ui_lut_strength, vb); return vb;   /* element-wise: in place is fine */
}
/* select a Live LUT (1-based, 0 = off) with the base rules above; also used for the base switch of a card LUT */
void feat_lut_select(int lut1)
{
    int was = lut_vbase();
    cfg.lut = lut1 < 0 || lut1 > n_luts ? 0 : lut1;
    int now = lut_vbase();
    if (now && !was) { look_stash = cfg.look; stash_on = 1; cfg.look = 0; }            /* the V-Log base replaces the film */
    if (!now && was && stash_on) { cfg.look = look_stash; stash_on = 0; }             /* LUT off: the previous film comes back */
    feat_apply_look();                                                                /* curve + colour, then the engine plan */
}
void feat_lut_set_base(int idx, int vlog)
{
    if (!feat_lut_is_card(idx)) return;
    int active = cfg.lut == idx + 1; char n[CUBE_NAME_LEN]; card_name(idx, n);
    if (active) feat_lut_select(0);
    base_store(n, vlog);
    if (active) feat_lut_select(idx + 1);
}
/* a film is about to be loaded from the shelf: a V-Log-base LUT goes off (the film replaces the base) */
const u8 *feat_vlog_preview(void) { return vlog_preview; }
void feat_film_loading(void) { if (lut_vbase()) { cfg.lut = 0; stash_on = 0; } grain_session = 1; cfg.film_var = 0; }
/* V-Log L films load their companion LUT automatically (built-in tables, vlogluts.h): "V-Log L" -> V-Gamut,
 * "V-Log L (709 colour)" -> black lift; look files from the card whose name starts with "VLogL" -> lift (V-Gamut if the
 * name contains "VG"). The user's own LUT choice is put back when a film without a companion is loaded. */
static int pfx(const char *s, const char *w) { while (*w) if (*s++ != *w++) return 0; return 1; }
static int has_sub(const char *s, const char *w) { for (; *s; s++) if (pfx(s, w)) return 1; return 0; }
int feat_vlog_companion(int lk)
{
    if (lk <= 0 || lk > look_count()) return -1;
    const char *n = look_get(lk)->name;
    if (lk <= n_looks) { if (pfx(n, "V-Log L (709")) return VLOG_LIFT; if (pfx(n, "V-Log L") && !n[7]) return VLOG_VGO; return -1; }
    if (pfx(n, "VLogL")) return has_sub(n, "VG") ? VLOG_VGO : VLOG_LIFT;
    return -1;
}
static int auto_look, auto_lut, lut_before;
static void companion_lut(void)
{
    int comp = feat_vlog_companion(cfg.look);
    if (comp >= 0) {
        if (auto_look != cfg.look) {                                     /* a V-Log film was just loaded */
            if (!auto_look) lut_before = cfg.lut;                        /* the user's own choice (kept across V-Log films) */
            cfg.lut = n_pack_luts + comp + 1; auto_lut = cfg.lut; auto_look = cfg.look;
        }                                                                /* same film again (tuning): leave the LUT as it is */
    } else if (auto_look) { if (cfg.lut == auto_lut) cfg.lut = lut_before; auto_look = 0; auto_lut = 0; }
}
void feat_apply_engine(void)
{
    int want_lut = cfg.lut > 0 && cfg.lut <= n_luts, have_look = cfg.look > 0 && cfg.look <= look_count();
    int want_tone = cfg.live && (have_look || tone_active()), want_sat = cfg.live && cfg.look_sat, want_tex = cfg.texture > 0 && cfg.texture <= 3;
    if (want_lut && !lut_load(cfg.lut - 1)) { want_lut = 0; cfg.lut = 0; set_status("Could not read that LUT (file missing or not a 3D .cube)"); }
    int want_film = lutfilm_active() && !lut_vbase();
    if (!want_lut && !want_film && !want_tone && !want_sat && !want_tex) { cur_plan = 0; p_ip_hook(0); return; }
    plan *p = &plans[plan_idx ^= 1];                                      /* the block the hook is not looking at */
    p->lut_on = (u8)(want_lut || want_film); p->lut_flags = 7;      /* absolute output: with 0x05 the camera applies only the chroma part (hardware result) */ p->tone_on = (u8)want_tone; p->sat_on = (u8)want_sat;
    p->texture = (u8)(want_tex ? cfg.texture : 0);
    p->sat = 100 + cfg.look_sat;
    if (want_tone) { g_tune = tone_active(); rec_blend(rec_standard, have_look ? look_get(cfg.look)->rec : rec_standard, have_look ? cfg.look_strength : 0, p->rec); g_tune = 0; }
    if (want_film) {                                                      /* film at its strength, then the user's camera-style LUT at its opacity on top */
        lut9_strength(film_tab, comp_tab, cfg.look_strength);
        if (want_lut) { lut_blend(lut_tab, lut_mix, ui_lut_strength, 0); lut9_compose(comp_tab, lut_mix, comp_tab); }
        lut3d_pack(p->packed, comp_tab); p->serial = ++lut_serial;
    } else if (want_lut) { lut_blend(lut_tab, lut_mix, ui_lut_strength, lut_vbase()); lut3d_pack(p->packed, lut_mix); p->serial = ++lut_serial; }
    cur_plan = p;                                                         /* single-word publish */
    if (!p_ip_hook(1)) { cur_plan = 0; set_status("Image-engine hook site not as expected: live features off"); }
}
/* the table the camera gets now (film + Live LUT composed), for previews and the tests; 1 = a table is active */
int feat_hw_table(u8 *dst)
{
    const plan *p = cur_plan; if (!p || !p->lut_on) return 0;
    if (lutfilm_active() && !lut_vbase()) { for (int i = 0; i < 2187; i++) dst[i] = comp_tab[i]; return 1; }
    for (int i = 0; i < 2187; i++) dst[i] = lut_mix[i]; return 1;
}
/* ---------- camera UI theme (theme.c): recolours the camera's own menus through its palette copies and re-points button
 * plates and tab icons to flat versions read from the card (THEME_UI.BIN). Data only, restored exactly when switched off. ---------- */
int p_theme(int on);
void feat_apply_camui(void)
{
    int r = p_theme(cfg.cam_accent);
    if (cfg.cam_accent && r < 0) { cfg.cam_accent = 0; set_status("Theme not applied (THEME2UI.BIN / THEMEDCW.BIN missing or firmware differs)"); }
    else set_status(cfg.cam_accent ? "Camera theme on: open a camera menu to see it" : "Camera theme off");
}
/* ---------- native integration ---------- */
void feat_apply_native(void)
{
    int r = p_cinelike(cfg.cinelike);
    if (cfg.cinelike && r < 0) { cfg.cinelike = 0; set_status("Could not add Cinelike to the camera menu"); }
    else { int nm = pstyle_names_enable(cfg.cinelike);                 /* the firmware's own "Cinelike D" / "Cinelike V" strings and icons */
        set_status(cfg.cinelike ? (nm < 0 ? "Cinelike D / V added to Photo Style (names not available)" : "Cinelike D / V added to Photo Style") : "Photo Style menu back to stock"); }
    if (p_touch_enable(cfg.touch) < 0) { cfg.touch = 0; set_status("Touch hook site not as expected"); }
}
/* ---------- HUD elements ----------
 * Every live-view overlay is a HUD element (hud.c, wired up in ovl.c): a small sprite that the present hook composites
 * into the firmware's frames in free areas only. The functions below draw one element's content with the gfx renderer
 * into the current target (g_target on the element's sprite), in LOCAL coordinates (0,0 = top left of the sprite);
 * ovl.c converts the result to the OSD word format. Also used by host/sim.c for previews. */
static char note_txt[80]; static u32 note_until;
void feat_note(const char *m, u32 ms) { int i = 0; while (m[i] && i < 78) { note_txt[i] = m[i]; i++; } note_txt[i] = 0; note_until = p_ticks() + (ms < 1200 ? 1200 : ms); if (!note_until) note_until = 1; }
/* ---------- start-up indicator (phase 3): cfg.splash 0 Off, 1 LED, 2 Screen, 3 LED + Screen (default) ----------
 * Screen: the HUD chip (the only way NOVA draws while the firmware owns the screen) shows "NOVA" with three progress dots
 * while NOVA brings itself up (HUD, settings, hooks, features), then a check mark "NOVA ready" for 2.5 s, then it fades out
 * (0.5 s) and is gone. LED: indicator_set 0x243c2e id 0 (which lamp that is on this body is NOT verified): short blinks
 * while NOVA initialises, on for 0.6 s when it is done, then the previous state is put back. Nothing is shown while NOVA
 * waits for the camera (its settings are not read yet, so "Off" could not be honoured) and nothing in a skipped start. */
#define BC_READY_MS 2500
#define BC_FADE_MS 500
static int bc_state, bc_steps; static u32 bc_t0;          /* 0 none, 1 progress, 2 ready (+ fade) */
static int led_on, led_prev = -1, led_phase; static u32 led_t0, led_until;
volatile u32 led_log[4];                                   /* calls, last state, restores, (emu) */
static void led_set(int on)
{
    if (led_prev < 0) { int pv = p_peek8(0x1d7ce21); led_prev = pv <= 5 ? pv : 0; }   /* the firmware's cached state of id 0 (0x243bd0) */
    p_call(0x243c2eu | 1, 0, on ? 1u : (u32)led_prev, 0, 0); led_on = on; led_log[0]++; led_log[1] = (u32)on;
}
static void led_restore(void) { if (led_prev >= 0) { p_call(0x243c2eu | 1, 0, (u32)led_prev, 0, 0); led_log[2]++; } led_on = 0; led_prev = -1; led_phase = 0; }
static int ind_led(void) { return cfg.splash == 1 || cfg.splash == 3; }
static int ind_screen(void) { return cfg.splash >= 2; }
void boot_led(int stage)
{
    u32 now = p_ticks();
    if (stage == NB_INIT) { bc_state = 1; bc_steps = 0; bc_t0 = now; return; }        /* settings are not loaded yet: the mode is decided at the first step */
    if (stage == NB_RUNNING) {
        bc_steps = 3; bc_state = 2; bc_t0 = now;
        if (ind_led()) { led_set(1); led_phase = 2; led_until = now + 600; }
        return;
    }
}
void boot_progress(int step)                               /* fw.c nova_bringup: 1 HUD + settings, 2 hooks, 3 features */
{
    bc_steps = step;
    if (step == 1 && ind_led()) { led_phase = 1; led_t0 = p_ticks(); }
}
void boot_led_tick(u32 now)
{
    if (led_phase == 1) { int on = ((now - led_t0) % 500) < 120; if (on != led_on) led_set(on); }   /* blink while initialising */
    else if (led_phase == 2 && (int)(now - led_until) >= 0) led_restore();
}
void feat_splash(u32 now) { (void)now; }                     /* the start-up chip is the indicator now (boot_led) */
int feat_boot_chip(int *kind, int *alpha)                  /* 0 = nothing; kind 5 progress (alpha = animation phase), 6 ready */
{
    if (!bc_state || !ind_screen()) return 0;
    u32 now = p_ticks(), el = now - bc_t0;
    if (bc_state == 1) { *kind = 5; *alpha = (int)((now / 120) % 6); return 1; }
    if (el >= BC_READY_MS + BC_FADE_MS) { bc_state = 0; return 0; }
    *kind = 6; *alpha = el <= BC_READY_MS ? 255 : 255 - (int)((el - BC_READY_MS) * 255 / BC_FADE_MS);
    *alpha &= ~15; return 1;                               /* 16 fade steps: each one redraws the chip once */
}
/* chip text: start-up message, then messages while the menu is closed, then the active look */
int feat_sscan_text(char *b);
int feat_chip_text(char *b)
{
    u32 now = p_ticks(); b[0] = 0;
    { int k, a; if (feat_boot_chip(&k, &a)) {
        if (k == 5) { s_cat(b, tr("NOVA")); b[4] = (char)('0' + bc_steps); b[5] = (char)('a' + a); b[6] = 0; return 5; }   /* hidden chars: redraw per step / frame */
        s_cat(b, tr("NOVA ready"));                        /* the HUD chip slot is 176 px wide: no room for a hint */
        return 6 | (a << 8); } }
    if (note_until && (int)(now - note_until) < 0) { s_cat(b, note_txt); return 3; }
    note_until = 0;
    if (cfg.hud && cfg.sscan) { feat_sscan_text(b); if (cfg.look) { s_cat(b, "  ·  "); s_cat(b, look_get(cfg.look)->name); } return 1; }   /* Synchro Scan first: the camera shows the standard Tv */
    if (cfg.hud && (cfg.look || (cfg.lut > 0 && cfg.lut <= n_luts) || tone_active() || cfg.rec_limit_off)) {
        s_cat(b, cfg.look ? look_get(cfg.look)->name : (tone_active() ? "Tone" : "")); if (cfg.look && tone_active()) s_cat(b, tr(" +tone"));
        if (cfg.lut > 0 && cfg.lut <= n_luts) { if (b[0]) s_cat(b, "  ·  "); s_cat(b, tr("LUT ")); s_cat(b, lut_name[cfg.lut - 1]); }
        if (cfg.rec_limit_off) s_cat(b, b[0] ? "  ·  no limit" : "No limit");
        return 1;
    }
    return 0;
}
static void chip_alpha(int w, int h, int a)               /* fade: scale the alpha of every pixel of the chip sprite */
{
    int y0, y1; g_clip(0, 0, w, h); if (!g_rows(&y0, &y1)) return;
    for (int y = y0; y < y1; y++) { u32 *r = g_row(y); for (int x = 0; x < w; x++) { u32 c = r[x], al = (c >> 24) * (u32)a / 255; r[x] = (c & 0xffffff) | al << 24; } }
}
void feat_draw_chip(int w, int h, const char *b, int kind)
{
    g_clear(0); g_clip(0, 0, w, h);
    int y = (h - 24) / 2, k = kind & 0xff;
    if (k == 5) {                                          /* NOVA  ● ● ○  starting */
        int steps = b[4] - '0', ph = b[5] - 'a', tx = 12;
        const char *st = tr("starting"); int sw = g_text_w(&F_XS, st), tw = 12 + g_textb_w(&F_SM, "NOVA", 48) + 10 + 3 * 13 + 6 + sw + 12;
        if (tw > w) { tw -= sw + 6; st = ""; }                 /* a long translation: the dots alone */
        g_rrect(0, y, tw, 24, 12, RGBA(16,16,19,235)); g_rframe(0, y, tw, 24, 12, 1, ALPHA(T.accent, 110));
        tx += g_textb(&F_SM, tx, y + 17, "NOVA", T.accent, 48) + 10;
        for (int i = 0; i < 3; i++) { int cx = (tx + 4 + i * 13) << 8, cy = (y + 12) << 8;
            if (i < steps) g_disc(cx, cy, 4 << 8, T.accent);
            else if (i == steps) { int pulse = ph < 3 ? ph : 6 - ph; g_disc(cx, cy, (3 << 8) + pulse * 48, ALPHA(T.accent, 110 + pulse * 45)); }
            else g_ring(cx, cy, 4 << 8, 1 << 8, T.dim); }
        tx += 3 * 13 + 6; g_text(&F_XS, tx, y + 4, st, T.dim);
        g_noclip(); return;
    }
    if (k == 6) {                                          /* ✓ NOVA ready · hold MENU, then fading out */
        int a = (kind >> 8) & 0xff, tw = 34 + g_text_w(&F_SMALL, b) + 12; if (tw > w) tw = w;
        g_rrect(0, y, tw, 24, 12, RGBA(16,16,19,235));
        g_disc(14 << 8, (y + 12) << 8, 8 << 8, T.ok);
        g_line8(10 << 8, (y + 12) << 8, 13 << 8, (y + 15) << 8, 2 << 8, RGB(10,30,16)); g_line8(13 << 8, (y + 15) << 8, 18 << 8, (y + 9) << 8, 2 << 8, RGB(10,30,16));
        g_textb_fit(&F_SMALL, 30, y + 18, b, T.text, 0, w - 30 - 8);
        if (a < 255) chip_alpha(w, h, a);
        g_noclip(); return;
    }
    int tw = g_text_w(&F_SMALL, b) + 36; if (tw > w) tw = w;
    g_rrect(0, y, tw, 24, 12, RGBA(16,16,19,kind == 2 ? 235 : 215));
    g_rrect(8, y + 8, 8, 8, 4, kind == 3 ? T.warn : T.accent);
    int tx = 24;
    g_textb_fit(&F_SMALL, tx, y + 18, b, T.text, 0, w - tx - 8);   /* cut with an ellipsis */
    g_noclip();
}
/* frame guides: aspect ratio as w:h (index cfg.guides) */
static const u32 GUIDE_COL[] = { RGB(255,255,255), RGB(255,196,0), RGB(255,60,60), RGB(60,220,120), RGB(60,200,255) };
static const struct { int w, h; } GUIDE[] = { {0,0}, {2390,1000}, {2000,1000}, {1850,1000}, {16,9}, {4,3}, {1,1}, {4,5}, {9,16} };
u32 feat_guide_colour(void) { return GUIDE_COL[cfg.guide_color < 0 || cfg.guide_color > 4 ? 0 : cfg.guide_color]; }
/* guide lines inside the picture rect (x0,y0)-(x1,y1): returns 1 = two horizontal lines at *a, *b (letterbox),
 * 2 = two vertical lines at x *a, *b (pillarbox), 0 = none */
int feat_guide_lines(int x0, int y0, int x1, int y1, int *a, int *b)
{
    if (cfg.guides <= 0 || cfg.guides > 8) return 0;
    int gw = GUIDE[cfg.guides].w, gh = GUIDE[cfg.guides].h, lw = x1 - x0, lh = y1 - y0, h = lw * gh / gw;
    if (h < lh - 2) { int y = y0 + (lh - h) / 2; *a = y; *b = y + h - 2; return 1; }
    int w = lh * gw / gh; if (w >= lw - 2) return 0;
    int x = x0 + (lw - w) / 2; *a = x; *b = x + w - 2; return 2;
}
/* ---------- tools ---------- */
#ifdef NOVA_TEST
void feat_screenshot(void)
{
    /* 24-bit BMP of the camera's OSD plane as currently shown (written by the platform layer on the camera) */
    extern int p_screenshot(void);
    int n = p_screenshot();
    static char b[40]; b[0] = 0; s_cat(b, n >= 0 ? "Saved NOVA" : "Screenshot failed"); if (n >= 0) { fmt_int(b + 10, n); s_cat(b, ".BMP"); }
    menu_toast(b, 1500);
}
#endif

/* ---------- settings: NOVA.CFG, saved automatically (slim phase 2) ----------
 * Every user setting of both menus is one "key=value" line (human readable; unknown keys are ignored; a value outside the
 * key's range falls back to that key's default; a damaged file means defaults). Written by NOVA's task only:
 *   - 2 s after the last change has settled (the serialised text is hashed every 500 ms; equal hash = no write),
 *   - never while a NOVA / S9 menu is open or a firmware screen is handed over, never while recording, never within 4 s
 *     of a half / full shutter press (the camera may still be writing the picture), only on the shooting screen (app 1),
 *     never in a skipped or safe start;
 *   - safely: the text goes to NOVA.NEW first and is read back, then NOVA.CFG is rewritten and read back, then NOVA.NEW is
 *     removed. A v2 file must end with the line "end": a cut-off file is rejected and NOVA.NEW (if valid) is used instead.
 * What is re-applied at start-up: feat_boot_apply() below. */
#define CFG_ITEMS(X) X(look,0,400) X(look_strength,0,100) X(look_sat,-100,60) X(look_colour,0,1) X(rec_limit_off,0,1) X(guides,0,8) X(guide_color,0,4) X(guide_dim,0,5) \
    X(safe,0,2) X(theme,0,3) X(opacity,60,100) X(open_combo,0,2) \
    X(t_contrast,-50,50) X(t_shadows,-50,50) X(t_highlights,-50,50) X(t_black,0,30) X(t_white,0,30) X(t_mid,-50,50) X(hud,0,1) X(splash,0,3) X(rec_frame2,0,1) \
    X(cm_s0,-100,100) X(cm_s1,-100,100) X(cm_s2,-100,100) X(cm_s3,-100,100) X(cm_s4,-100,100) X(cm_s5,-100,100) X(cm_s6,-100,100) X(cm_s7,-100,100) \
    X(film_var,0,4) X(grain,0,4) X(grain_type,0,1) X(lmonod,0,1) X(sscan_hz,2400,100000) X(cm_h0,-24,24) X(cm_h1,-24,24) X(cm_h2,-24,24) X(cm_h3,-24,24) X(cm_h4,-24,24) X(cm_h5,-24,24) X(cm_h6,-24,24) X(cm_h7,-24,24) \
    X(lut,0,MAXLUT) X(live,0,1) X(texture,0,3) X(cinelike,0,1) X(alc_off,0,1) X(ecm,0,1) X(cam_accent,0,5) \
    X(vq,0,9) X(br4k,0,3) X(open_gate,0,1) X(c24,0,3) X(sscan,0,1) X(lang,0,NOVA_LANG_MAX)
extern int og_uv; void og_uv_changed(void);
/* settings that are not fields of cfg: {key, variable, min, max, default} */
#define EXTRA_ITEMS(X) X(touch_ctl, menu_touch_on, 0, 1, 1) X(og_uv, og_uv, 0, 1, 0)
static config cfg_def;                                    /* the defaults, for out-of-range values */
void feat_defaults(void)
{
    p_memset(&cfg, 0, sizeof cfg);
    cfg.look_strength = 100; cfg.look_colour = 1; auto_look = auto_lut = 0; stash_on = 0; cfg.opacity = 100; cfg.guide_color = 0; cfg.guide_dim = 2; cfg.hud = 1; cfg.splash = 3; cfg.sscan_hz = 5000;
    cfg.touch = 1;    /* touch pass (night 4): the touch hook is installed by default (not stored in NOVA.CFG); Interface > Touch control (menu_touch_on) only makes the menus ignore taps, the hook stays so nothing leaks to the camera */
    g9p_defaults();   /* G9P */
    p_memcpy(&cfg_def, &cfg, sizeof cfg);
#define X(k, var, lo, hi, def) var = def;
    EXTRA_ITEMS(X)
#undef X
}
char nova_scratch[NOVA_SCRATCH] __attribute__((aligned(4)));
static const char CFG_PATH[] = "a:\\NOVA.CFG", NEW_PATH[] = "a:\\NOVA.NEW";
static const char CFG_HEAD[] = "# NOVA settings v2: written by NOVA automatically. One key per line; unknown keys are ignored; delete the file for defaults.\n";
static u32 fnv(const char *b, int n) { u32 h = 0x811c9dc5u; for (int i = 0; i < n; i++) h = (h ^ (u8)b[i]) * 0x01000193u; return h; }
static char *put_kv(char *p, const char *k, int v) { p = s_cat(p, k); *p++ = '='; p += fmt_int(p, v); *p++ = '\n'; *p = 0; return p; }
static int cfg_serialize(char *buf)
{
    char *p = buf; *p = 0; p = s_cat(p, CFG_HEAD);
#define X(n, lo, hi) p = put_kv(p, #n, cfg.n);
    CFG_ITEMS(X)
    G9P_CFG_ITEMS(X)   /* G9P */
#undef X
#define X(k, var, lo, hi, def) p = put_kv(p, #k, var);
    EXTRA_ITEMS(X)
#undef X
    if (cfg.lut > 0 && cfg.lut <= n_luts) { p = s_cat(p, "lutname="); p = s_cat(p, lut_name[cfg.lut - 1]); *p++ = '\n'; *p = 0; }   /* the LUT list depends on the card: found again by name */
    for (int i = 0; i < n_base && p < buf + NOVA_SCRATCH - 600; i++) { p = s_cat(p, "lutbase."); p = s_cat(p, base_name[i]); *p++ = '='; *p++ = (char)('0' + base_val[i]); *p++ = '\n'; *p = 0; }   /* card LUT bases */
    p = s9_cfg_save(p);                                                  /* S9: options + My Menu (< 256 bytes) */
    p = s_cat(p, "end\n");
    return (int)(p - buf);
}
static int file_hash(const char *path, u32 *h, int *len)                /* streamed: no second buffer */
{
    char b[128]; if (p_fopen(path)) return -1; u32 x = 0x811c9dc5u; int n = 0, k;
    while ((k = p_fread(b, sizeof b)) > 0) { for (int i = 0; i < k; i++) x = (x ^ (u8)b[i]) * 0x01000193u; n += k; if (k < (int)sizeof b) break; }
    p_fclose(); *h = x; *len = n; return 0;
}
static int write_verified(const char *path, const char *buf, int n)
{
    if (p_file_write(path, buf, (u32)n) != n) return -1;
    u32 h; int len; return file_hash(path, &h, &len) == 0 && len == n && h == fnv(buf, n) ? 0 : -2;
}
volatile u32 cfg_stats[6];                                              /* writes, write failures, skipped (equal), deferred (unsafe), loads ok, loads rejected */
static u32 as_seen, as_written, as_change_t, as_check_t, as_key_t; static int as_init, as_force;
static int cfg_write_now(void)
{
    char *buf = nova_scratch; int n = cfg_serialize(buf); u32 h = fnv(buf, n);
    int r = write_verified(NEW_PATH, buf, n);                            /* 1. the new text next to the old file */
    if (r == 0) r = write_verified(CFG_PATH, buf, n);                    /* 2. the file itself */
    if (r == 0) { p_file_remove(NEW_PATH); as_written = h; cfg_stats[0]++; return 0; }   /* 3. */
    cfg_stats[1]++; return r;
}
static int cfg_write_safe_now(int open)                                 /* the conditions of the comment above */
{
    if (open || s9_native_active() || p_recording() || p_peek32(0x01d6dbd4) != 1) return 0;
    if (as_key_t && p_ticks() - as_key_t < 4000) return 0;
    return 1;
}
void feat_autosave_tick(u32 now, int open)
{
    if (nova_raw_keys() & 0x03) as_key_t = now ? now : 1;               /* half / full press: the camera may write a file now */
    if (!nova_running() || now - as_check_t < 500) return;
    as_check_t = now;
    int n = cfg_serialize(nova_scratch); u32 h = fnv(nova_scratch, n);
    if (!as_init) { as_init = 1; as_seen = as_written = h; return; }      /* the state right after start-up counts as saved */
    if (h != as_seen) { as_seen = h; as_change_t = now; }
    if (h == as_written) { as_force = 0; return; }
    if (!as_force && now - as_change_t < 2000) return;                   /* debounce: 2 s after the last change */
    if (!cfg_write_safe_now(open)) { cfg_stats[3]++; return; }
    as_force = 0; cfg_write_now();
}
void feat_save(void)                                                    /* "Save now": at the next safe moment, no debounce */
{
    as_force = 1; as_change_t = 0;
    menu_toast(tr("Settings will be saved when the menu closes"), 1500);
}
const char *feat_cfg_state(void)
{
    if (!as_init) return tr("Not loaded yet");
    if (as_seen != as_written) return tr("Saving after the menu closes");
    return cfg_stats[0] ? tr("Saved") : tr("Up to date");
}
static int keyeq(const char *a, const char *b, int n) { for (int i = 0; i < n; i++) if (a[i] != b[i]) return 0; return b[n] == 0; }
static int cfg_valid(const char *buf, int n)                            /* v2: header and the closing "end" line; older files: accepted as they are */
{
    int v2 = n > 18 && buf[0] == '#' && buf[2] == 'N' && buf[3] == 'O' && buf[4] == 'V' && buf[5] == 'A' && buf[16] == 'v' && buf[17] == '2';
    if (!v2) return n > 0 && buf[0] != '#';
    return n >= 4 && buf[n - 4] == 'e' && buf[n - 3] == 'n' && buf[n - 2] == 'd' && buf[n - 1] == '\n' && (n == 4 || buf[n - 5] == '\n');
}
static void cfg_parse(char *buf)
{
    char lutname[24]; lutname[0] = 0;
    for (char *l = buf; *l;) {
        char *e = l; while (*e && *e != '=' && *e != '\n') e++;
        if (*e == '=' && *l != '#') { int v = 0, neg = 0, digits = 0; char *q = e + 1; if (*q == '-') { neg = 1; q++; } while (*q >= '0' && *q <= '9') { v = v * 10 + (*q++ - '0'); digits++; } if (neg) v = -v;
            int kl = (int)(e - l), bad = !digits || (*q && *q != '\n' && *q != '\r');
            s9_cfg_line(l, kl, e + 1);                                   /* S9: */
#define X(nm, lo, hi) if (keyeq(l, #nm, kl)) cfg.nm = (bad || v < (lo) || v > (hi)) ? cfg_def.nm : v;
            CFG_ITEMS(X)
            G9P_CFG_ITEMS(X)   /* G9P */
#undef X
#define X(k, var, lo, hi, def) if (keyeq(l, #k, kl)) var = (bad || v < (lo) || v > (hi)) ? (def) : v;
            EXTRA_ITEMS(X)
#undef X
            if (keyeq(l, "lutname", kl)) { int k = 0; for (const char *r = e + 1; *r && *r != '\n' && *r != '\r' && k < 19; r++) lutname[k++] = *r; lutname[k] = 0; }
            if (kl > 8 && kl < 8 + CUBE_NAME_LEN && l[0] == 'l' && l[1] == 'u' && l[2] == 't' && l[3] == 'b' && l[4] == 'a' && l[5] == 's' && l[6] == 'e' && l[7] == '.') {
                char nm[CUBE_NAME_LEN]; int k = 0; for (const char *r = l + 8; r < e; r++) nm[k++] = *r; nm[k] = 0; base_store(nm, v); }
        }
        while (*l && *l != '\n') l++; if (*l) l++;
    }
    if (cfg.look > look_count()) cfg.look = 0;
    if (cfg.lut > 0 && lutname[0]) {                                     /* same LUT as before, wherever it is in today's list */
        if (cfg.lut > n_luts || !name19(lut_name[cfg.lut - 1], lutname)) { int f = 0; for (int i = 0; i < n_luts && !f; i++) if (name19(lut_name[i], lutname)) f = i + 1; cfg.lut = f; }
    }
    if (cfg.lut > n_luts) cfg.lut = 0;
}
int cfg_load_result;                                                     /* 1 NOVA.CFG, 2 NOVA.NEW, 0 no file, -1 damaged (defaults) */
void feat_load(void)
{
    char *buf = nova_scratch; cfg_load_result = 0;
    for (int k = 0; k < 2; k++) {
        int n = p_file_read(k ? NEW_PATH : CFG_PATH, buf, NOVA_SCRATCH - 1);
        if (n <= 0) continue;
        if (n >= NOVA_SCRATCH - 1 || !cfg_valid(buf, n)) { cfg_load_result = -1; cfg_stats[5]++; continue; }
        buf[n] = 0; cfg_parse(buf); cfg_load_result = k + 1; cfg_stats[4]++; return;
    }
}
/* "Reset NOVA settings": everything back to the defaults and switched off, the file removed (the next change writes a new one) */
void feat_reset_all(void)
{
    p_file_remove(CFG_PATH); p_file_remove(NEW_PATH);
    feat_defaults(); s9_cfg_defaults();
    feat_apply_look(); feat_apply_rec_limit(); feat_apply_video(); feat_apply_sscan(); feat_apply_ecm(); feat_apply_assist(); feat_apply_native(); feat_apply_camui();
    feat_grain_changed(); og_uv_changed();
    as_seen = as_written = fnv(nova_scratch, cfg_serialize(nova_scratch)); as_force = 0;
    set_status("NOVA settings reset; NOVA.CFG removed");
}
/* Start-up: settings from NOVA.CFG are applied ONCE, in NOVA's task, after the camera is ready (fw.c), never in a start the
 * crash-loop breaker skipped. Through the same functions (and the same precondition checks) as a change in the menu:
 *   applied:  looks / films / Real Time LUT / instant mode / texture (image-engine hook), tone tuner, colour mixer,
 *             L.Monochrome D, 29:59 limit, overlays and interface options, S9 menu options and My Menu, Cinelike D / V in
 *             Photo Style, ALC off, EC in M, camera menu theme, G9 ports only if "Apply at start-up" is on (as before);
 *   video modes (open gate, 4K 24p, hidden quality, 4K bitrate, Synchro Scan, Ultraviolet): applied only if their own
 *             preconditions hold at that moment (Rec Format MP4, Rec Quality, Aspect Ratio, not recording, 4K Photo off,
 *             Creative Video mode for Synchro Scan); otherwise left off and a note says which ones;
 *   not applied: stills grain (its hooks still go in only after a film load or a Grain change by hand: the forced Rough
 *             path is untested on the camera); USB webcam (not a setting). */
static char boot_note[80];
const char *feat_boot_note(void) { return boot_note; }
void feat_boot_apply(void)
{
    feat_apply_look(); feat_apply_rec_limit();
    if (cfg.touch) p_touch_enable(1);
    if (cfg.cinelike) feat_apply_native();
    if (cfg.alc_off) feat_apply_assist();
    if (cfg.ecm) feat_apply_ecm();
    if (cfg.cam_accent) feat_apply_camui();
    int w_og = cfg.open_gate, w_c24 = cfg.c24, w_vq = cfg.vq, w_ss = cfg.sscan; boot_note[0] = 0;
    if ((w_og || w_c24 || w_vq || cfg.br4k) && !p_recording()) feat_apply_video();
    else if (w_og || w_c24 || w_vq) cfg.open_gate = cfg.c24 = cfg.vq = 0;
    if (w_ss) feat_apply_sscan();
    if (og_uv && cfg.open_gate) og_uv_changed();
    { char *p = boot_note; int n = 0;
      if (w_og && !cfg.open_gate) { p = s_cat(p, tr("Open gate")); n++; }
      if (w_c24 && !cfg.c24) { if (n++) p = s_cat(p, ", "); p = s_cat(p, tr("4K 24p")); }
      if (w_vq && !cfg.vq) { if (n++) p = s_cat(p, ", "); p = s_cat(p, tr("Hidden quality")); }
      if (w_ss && !cfg.sscan) { if (n++) p = s_cat(p, ", "); p = s_cat(p, tr("Synchro Scan")); }
      if (n) { s_cat(p, tr(": not restored (camera not set for it)")); feat_note(boot_note, 5000); } }
    if (cfg_load_result < 0) feat_note(tr("NOVA.CFG damaged: defaults used"), 4000);
}
void feat_init(void) { feat_defaults(); luts_scan(); user_looks_scan(); feat_load(); i18n_init(); ucam_init(); }
void feat_tick(u32 now, int open)
{
    g9p_tick(now, open);   /* G9P */
    feat_autosave_tick(now, open);
    { static u32 lt; if (nova_running() && now - lt >= 500) { lt = now; int l0 = i18n_lang(); i18n_tick(); if (i18n_lang() != l0) { extern void pages_lang_names(void); pages_lang_names(); } } }   /* phase 4: Auto follows the camera */
    static u32 slow; if (now - slow >= 150) { slow = now; c24_poll();
        if (!c24_state_get() && cfg.c24) {             /* [video-fix] say why it was undone */
            int why = c24_reason_get(); cfg.c24 = 0;
            set_status(why == 1 ? "4K 24p off: Rec Quality was changed" : why == 2 ? "4K 24p off: the camera did not keep Rec Quality 4K 24p (qid 0x28)"
                     : why == 3 ? "4K 24p off: the camera UI did not run the quality change (close the menu and retry)" : "4K 24p off");
            menu_toast(feat_status(), 2500);
        }
        /* [video-fix 3] 24p open gate re-points readout + encoder entry 13: undo if Rec Quality leaves 4K 24p */
        if (og_is24() && !p_recording() && p_peek8(S_BASE + 0x1db) != 0x28) { og_set(0); cfg.open_gate = 0; set_status("Open gate off: Rec Quality was changed"); menu_toast(feat_status(), 2500); }
        { int fx = c24_fix_poll();                      /* [video-fix 7] make our 24.00p file playable in camera */
          if (fx) { extern char c24_fix_path[], c24_fixed[]; const char *pp = fx > 0 ? c24_fixed : c24_fix_path; static char m[80]; m[0] = 0;
                    char *q = s_cat(m, fx > 0 ? "24.00p file marked playable: " : "24.00p playback mark FAILED: ");
                    s_cat(q, pp + (pp[0] ? 8 : 0)); set_status(m); menu_toast(feat_status(), 4000); } }
        { extern int og_fh_poll(void); if (og_fh_poll()) { cfg.open_gate = 0; set_status("Open gate off: 4K Photo selected (shares the sensor window)"); menu_toast(feat_status(), 2500); } }
        sscan_poll(); ecm_poll(); }
}
