/*
 * PSKatana - player
 *
 * The controller is a port of the structure Sonic Adventure itself uses
 * (`player_accel_ground` and `player_apply_accel` in the decompilation): speed
 * lives in the ground's own frame -- forward along the surface, up along its
 * normal, lateral across it -- so slopes, and later loops and half-pipes, come
 * out of the maths instead of being special-cased.
 *
 * See src/player/player.c in reshaped/sonic-adventure for the original.
 */

#pragma once

#include <stdint.h>
#include <psxgte.h>
#include "../core/fixed.h"

/* The world is in the act's own units, which are about 7.4 cm: the disc's own
 * objects pin it down (O ASIATO is a 3.8 unit footprint, O KASA a 38 unit
 * parasol), so Sonic is 13 units tall and the act's beach strip is 8 100 units
 * -- some 600 m -- long. The player step and the camera were tuned in a 210
 * unit world, the size of the empty test level, so every length they use is
 * divided by WORLD_SCALE. Angles, frame counts and fractions do not scale. */
#define WORLD_SCALE 16
#define SCALED(v)   ((v) / WORLD_SCALE)

/* The heading the act starts the player at. The decompilation's start table
 * (src/stage/stage.c's sonic_starts) gives STAGE_BEACH act 1 an ang_y of
 * 0x4000 -- a quarter turn, which is 64 in this build's 256 to the circle. */
#define ACT_START_YAW 64

/* Player states. These follow the decomposition's submodes closely enough to
 * be transliterated when the rest of the character logic is brought over. */
enum PlayerState {
	PLAYER_GROUND = 0,
	PLAYER_AIR,
	PLAYER_ROLL,
	PLAYER_SPINDASH,
	PLAYER_STAND
};

#define PLAYER_STATE_COUNT 5

typedef struct {
	VECTOR  pos;          /* world position, whole units */
	VECTOR  vel;          /* world velocity, Q12 units per frame */
	int32_t yaw;          /* facing, 0..255 */
	int32_t grounded;
	SVECTOR normal;       /* ground normal, Q12 */
	int32_t level;        /* normal.y, 0..4096 */
	uint8_t state;
	int32_t anim;
	int32_t jump_held;
	int32_t spindash;
	int32_t air_frames;
	int32_t impacts;      /* wall contacts this frame, for the HUD */
} Player;

void player_init(Player *p, int32_t x, int32_t z);
void player_update(Player *p, uint16_t buttons, int32_t cam_yaw);
/* `eye` is the camera in act units: the mesh is placed and scaled into render
 * space from it (see ps1/render.h). */
int  player_draw(const Player *p, const MATRIX *view, const VECTOR *eye);

/* Bind the character mesh from the archive. Returns 0 and leaves the box
 * placeholder in use when SONIC.GMD is not there. */
int  player_model_load(void);
int  player_model_count(void);
/* Triangles in the spin ball, drawn in place of the standing mesh while
 * rolling. Zero when the archive did not carry one. */
int  player_ball_count(void);

const char *player_state_name(const Player *p);
