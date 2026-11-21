/* Film canisters for the film shelf: a port of the M-Film film OS canister (ml-dev/filmos/fos_film.c) to NOVA's 32-bit
 * band renderer. A canister is a lit cylinder with steel caps, a printed label (procedural, per brand; see
 * gen/mkfilms.py), the felt lip with the film leader coming out of it and a reflection in the floor. */
#pragma once
#include "gfx.h"
typedef struct {
    int cx8;            /* centre x, 1/256 px */
    int floor_y;        /* where it stands */
    int scale;          /* 256 = full size (106 x 216 px) */
    int rot;            /* turn, 65536 = full turn (+ = label moves left) */
    int light;          /* 0..256 */
    int leader;         /* 256 = the usual tongue, more = pulled out further, 0 = none */
    int fast;           /* moving quickly: no texture filtering */
    int reflect;        /* 0..64: mirrored in the floor */
} can_pose;
int  can_width(int scale);
int  can_height(int scale);
u32  can_ramp(int ramp, int level8);              /* the M-Film palette ramps (GRAY, METAL, AMBER, ...): colour at level 0..255 */
void can_init(void);
void can_frame(void);                              /* start of a frame: forget which labels were asked for */
int  can_want(int film);                           /* film = look index (1-based, 0 = camera style): paint its label now if needed; 0 = no room this frame */
void can_draw(int film, const can_pose *p);        /* draws the parts of the canister in the current band (labels must be wanted first) */
void can_shadow(int cx, int y, int rx, int ry, int strength);     /* soft contact shadow under a canister */
void can_stage(int floor_y, int spot_y);          /* the shelf stage: backdrop with a spotlight, floor with a pool of light (current band) */
void can_backdrop(void);                           /* the plain dark backdrop with a little light from above (current band) */
void can_lease(int on);                            /* build 2: label slots 1..4 from the firmware's pool 3 while the menu is open */
int  can_slots(void);                              /* label slots available now (1 without the lease) */
void can_lease_forget(void);
extern int can_ms;                                 /* time spent painting labels (statistics) */
#include "filmdb.h"
const filmspec *can_spec(int film);               /* the shelf text and label of a film (look index; 0 = camera style) */
