/*
 * PSKatana - chase camera
 *
 * Sonic Adventure's camera sits behind and above Sonic, follows his facing
 * with a lag, and lets the shoulder buttons orbit it. This is that behaviour
 * plus the part that matters in a level: it will not put the camera inside a
 * hill.
 */

#include <stdint.h>
#include <psxgte.h>
#include <psxpad.h>

#include "camera.h"
#include "player.h"
#include "collide.h"
#include "../core/fixed.h"

/* Lengths are the act's own, taken from the act's camera layout rather than
 * guessed: `distance` in CAM0100S (64 byte entries, the last field) ranges 18
 * to 204 with a median of 48, which is the disc's own chase distance and three
 * and a half body lengths behind a 13 unit Sonic. The old 1 000 in the 210
 * unit test world was 62 act units, five body lengths, and read as a view of
 * the level rather than a chase. At 48 with the field of view the Dreamcast
 * build uses, a body lands a quarter of the screen tall. */
#define CAM_DISTANCE SCALED(768)
/* The disc's collisions put the camera 15 above the point they look at, which
 * is 7.5 above the player's feet (camera_start_at_player's constant), and 15
 * over 50 back is 17 degrees of pitch -- 12 of this build's 256 to a turn. */
#define CAM_PITCH    12
#define CAM_LAG      3      /* of 8: how fast the yaw follows the player */
#define CAM_TARGET_Y SCALED(120)
#define CAM_MIN_Y    SCALED(90)   /* clearance to keep above the ground */

void camera_init(Camera *c) {
	c->yaw = 0;
	c->pitch = CAM_PITCH;
	c->pos.vx = 0;
	c->pos.vy = SCALED(300);
	c->pos.vz = -CAM_DISTANCE;
}

void camera_update(Camera *c, const Player *p, uint16_t buttons) {
	int32_t diff, target_y, ground;
	int32_t cy, sy, dist;
	int     step;

	target_y = p->pos.vy + CAM_TARGET_Y;

	/* Shortest signed difference around the 256 step circle. */
	diff = (int32_t)((p->yaw - c->yaw) & ANG_MASK);
	if (diff > 128)
		diff -= 256;

	c->yaw = (c->yaw + ((diff * CAM_LAG) >> 3)) & ANG_MASK;

	if (buttons & PAD_L1)
		c->yaw = (c->yaw + 4) & ANG_MASK;
	if (buttons & PAD_R1)
		c->yaw = (c->yaw - 4) & ANG_MASK;

	c->pitch = CAM_PITCH + (p->grounded ? 0 : 4);

	cy = ang_cos(c->yaw);
	sy = ang_sin(c->yaw);

	/* Pull the camera in until the segment from the player's head to it is
	 * clear of the ground. Sampling the column is enough for terrain and is
	 * far cheaper than a real ray/triangle intersection. */
	dist = CAM_DISTANCE;
	for (step = 8; step >= 2; step--) {
		int32_t d = CAM_DISTANCE * step / 8;
		int32_t x = p->pos.vx - fp_mul(sy, d);
		int32_t z = p->pos.vz - fp_mul(cy, d);
		int32_t y = target_y + fp_mul(ang_sin(c->pitch), d);

		if (collide_column(x, z, &ground) && y < ground + CAM_MIN_Y) {
			dist = d * 3 / 4;
			continue;
		}
		dist = d;
		break;
	}

	c->pos.vx = p->pos.vx - fp_mul(sy, dist);
	c->pos.vz = p->pos.vz - fp_mul(cy, dist);
	c->pos.vy = target_y + fp_mul(ang_sin(c->pitch), dist);

	if (collide_column(c->pos.vx, c->pos.vz, &ground) && c->pos.vy < ground + CAM_MIN_Y)
		c->pos.vy = ground + CAM_MIN_Y;
}
