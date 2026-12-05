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

/* Lengths are the camera's own, in the 210 unit world the step was tuned in;
 * SCALED() puts them into the act's units (see player.h). */
#define CAM_DISTANCE SCALED(1000)
#define CAM_PITCH    14
#define CAM_LAG      3      /* of 8: how fast the yaw follows the player */
#define CAM_TARGET_Y SCALED(140)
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
