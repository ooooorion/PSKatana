/*
 * PSKatana - chase camera
 *
 * Sonic Adventure's camera sits behind and above Sonic, follows his facing
 * with a lag, and lets the shoulder buttons orbit it. This is that behaviour,
 * minus the collision pass (which needs the stage collision from M3 to be
 * meaningful): for now the camera is only clamped above the terrain.
 */

#include <stdint.h>
#include <psxgte.h>
#include <psxpad.h>

#include "camera.h"
#include "player.h"
#include "world.h"
#include "../core/fixed.h"

#define CAM_DISTANCE 1000
#define CAM_HEIGHT   300
#define CAM_PITCH    14
#define CAM_LAG      3   /* of 8: how fast the yaw follows the player */
#define CAM_TARGET_Y 140

void camera_init(Camera *c) {
	c->yaw = 0;
	c->pitch = CAM_PITCH;
	c->pos.vx = 0;
	c->pos.vy = CAM_HEIGHT;
	c->pos.vz = -CAM_DISTANCE;
}

void camera_update(Camera *c, const Player *p, uint16_t buttons) {
	int32_t diff, ground, cy, sy;
	int32_t target_y = p->pos.vy + CAM_TARGET_Y;

	/* Shortest signed difference around the 256 step circle. */
	diff = (int32_t)((p->yaw - c->yaw) & ANG_MASK);
	if (diff > 128)
		diff -= 256;

	c->yaw = (c->yaw + ((diff * CAM_LAG) >> 3)) & ANG_MASK;

	if (buttons & PAD_L1)
		c->yaw = (c->yaw + 4) & ANG_MASK;
	if (buttons & PAD_R1)
		c->yaw = (c->yaw - 4) & ANG_MASK;

	c->pitch = CAM_PITCH + ((p->grounded ? 0 : 4));

	cy = ang_cos(c->yaw);
	sy = ang_sin(c->yaw);

	/* Forward is (sin, cos), so the camera sits behind along -forward. */
	c->pos.vx = p->pos.vx - fp_mul(sy, CAM_DISTANCE);
	c->pos.vz = p->pos.vz - fp_mul(cy, CAM_DISTANCE);
	c->pos.vy = target_y + fp_mul(ang_sin(c->pitch), CAM_DISTANCE);

	/* Keep the camera out of the ground. */
	ground = world_height(c->pos.vx, c->pos.vz) + CAM_HEIGHT / 2;
	if (c->pos.vy < ground)
		c->pos.vy = ground;

	(void)CAM_HEIGHT;
}
