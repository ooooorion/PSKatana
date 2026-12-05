/*
 * PSKatana - player
 *
 * Constants are per frame at 60 Hz and are hand converted from Sonic
 * Adventure's own values (acceleration, friction, top speed, jump force,
 * gravity). They are deliberately not the Dreamcast numbers scaled by time:
 * the PS1 build runs a fixed 60 Hz step and the feel is retuned against that.
 *
 * The model is a placeholder assembled from boxes. It exists to prove the
 * character pipeline and to give the camera something to chase; the real model
 * comes out of the M3 converter.
 */

#include <stdint.h>
#include <psxgpu.h>
#include <psxgte.h>
#include <psxpad.h>
#include <inline_c.h>

#include "player.h"
#include "mesh.h"
#include "world.h"
#include "camera.h"
#include "../ps1/render.h"
#include "../core/fixed.h"

#define ACCEL        3   /* units/frame^2 */
#define FRICTION     4
#define AIR_ACCEL    2
#define MAX_SPEED   34   /* ~2040 units/second */
#define JUMP_FORCE  30
#define GRAVITY      2

#define WORLD_LIMIT 20000

/* Nine boxes: torso, head, muzzle, two ears, two gloves, two shoes. */
#define MODEL_BOXES 9
#define MODEL_VERTS (MODEL_BOXES * 8)
#define MODEL_TRIS  (MODEL_BOXES * 12)

static SVECTOR model_verts[MODEL_VERTS];
static MeshTri model_tris[MODEL_TRIS];
static Mesh    model;

/* Yaw of a direction vector, by direct search over the angle table. Cheap at
 * 256 lookups per frame and impossible to get a quadrant wrong; replaced by a
 * proper atan2 when the camera starts needing it every frame. */
static int32_t yaw_from_dir(int32_t x, int32_t z) {
	int32_t a, best = 0, best_dot = -0x7fffffff;

	for (a = 0; a < 256; a++) {
		int32_t d = fp_mul(ang_sin(a), x) + fp_mul(ang_cos(a), z);

		if (d > best_dot) {
			best_dot = d;
			best = a;
		}
	}
	return best;
}

void player_init(Player *p, int32_t x, int32_t z) {
	int vc = 0, tc = 0;

	p->pos.vx = x;
	p->pos.vy = world_height(x, z);
	p->pos.vz = z;
	p->vel.vx = 0;
	p->vel.vy = 0;
	p->vel.vz = 0;
	p->yaw = 0;
	p->grounded = 1;
	p->anim = 0;
	p->jump_hold = 0;

	/* Blue body and head, white gloves, red shoes, tan muzzle. Proportions are
	 * Sonic Adventure's, roughly: head nearly as large as the torso. */
	mesh_add_box(model_verts, model_tris, &vc, &tc,    0, 112,   0, 34, 46, 28,  28,  78, 208);
	mesh_add_box(model_verts, model_tris, &vc, &tc,    0, 196,   0, 46, 40, 40,  34,  86, 214);
	mesh_add_box(model_verts, model_tris, &vc, &tc,    0, 182, -34, 22, 16, 14, 226, 200, 150);
	mesh_add_box(model_verts, model_tris, &vc, &tc,  -40, 240,   0, 15, 26, 10,  34,  86, 214);
	mesh_add_box(model_verts, model_tris, &vc, &tc,   40, 240,   0, 15, 26, 10,  34,  86, 214);
	mesh_add_box(model_verts, model_tris, &vc, &tc,  -46,  86,   0, 14, 14, 14, 236, 236, 236);
	mesh_add_box(model_verts, model_tris, &vc, &tc,   46,  86,   0, 14, 14, 14, 236, 236, 236);

	/* Shoes: the second visible pair, low and forward. */
	mesh_add_box(model_verts, model_tris, &vc, &tc,  -26,  14,  -6, 24, 14, 40, 214,  30,  30);
	mesh_add_box(model_verts, model_tris, &vc, &tc,   26,  14,  -6, 24, 14, 40, 214,  30,  30);

	model.verts = model_verts;
	model.vert_count = vc;
	model.tris = model_tris;
	model.tri_count = tc;
}

void player_update(Player *p, uint16_t buttons, int32_t cam_yaw) {
	int32_t ix = 0, iz = 0;
	int32_t ax, az;

	if (buttons & PAD_UP)    iz += FP_ONE;
	if (buttons & PAD_DOWN)  iz -= FP_ONE;
	if (buttons & PAD_LEFT)  ix -= FP_ONE;
	if (buttons & PAD_RIGHT) ix += FP_ONE;

	/* Camera relative: forward is (sin, cos) of the camera yaw, right is
	 * (cos, -sin). */
	if (ix || iz) {
		int32_t dx = fp_mul(ang_sin(cam_yaw), iz) + fp_mul(ang_cos(cam_yaw), ix);
		int32_t dz = fp_mul(ang_cos(cam_yaw), iz) - fp_mul(ang_sin(cam_yaw), ix);
		int32_t len = isqrt32(fp_mul(dx, dx) + fp_mul(dz, dz));
		int32_t acc = p->grounded ? ACCEL : AIR_ACCEL;

		if (len > 0) {
			dx = (int32_t)(((int64_t)dx << FP_SHIFT) / len);
			dz = (int32_t)(((int64_t)dz << FP_SHIFT) / len);
		}
		p->vel.vx += fp_mul(dx, acc);
		p->vel.vz += fp_mul(dz, acc);

		if (p->grounded)
			p->yaw = yaw_from_dir(dx, dz);
	} else if (p->grounded) {
		/* Friction, applied so it can never reverse the velocity. */
		ax = iabs(p->vel.vx);
		az = iabs(p->vel.vz);

		if (ax <= FRICTION) p->vel.vx = 0;
		else p->vel.vx -= (p->vel.vx > 0) ? FRICTION : -FRICTION;

		if (az <= FRICTION) p->vel.vz = 0;
		else p->vel.vz -= (p->vel.vz > 0) ? FRICTION : -FRICTION;
	}

	/* Speed cap, applied to the horizontal magnitude. */
	{
		int32_t mag = isqrt32(p->vel.vx * p->vel.vx + p->vel.vz * p->vel.vz);

		if (mag > MAX_SPEED) {
			p->vel.vx = (int32_t)(((int64_t)p->vel.vx * MAX_SPEED) / mag);
			p->vel.vz = (int32_t)(((int64_t)p->vel.vz * MAX_SPEED) / mag);
		}
	}

	if ((buttons & PAD_CROSS) && p->grounded) {
		p->vel.vy = JUMP_FORCE;
		p->grounded = 0;
	}

	p->vel.vy -= GRAVITY;

	p->pos.vx = iclamp(p->pos.vx + p->vel.vx, -WORLD_LIMIT, WORLD_LIMIT);
	p->pos.vz = iclamp(p->pos.vz + p->vel.vz, -WORLD_LIMIT, WORLD_LIMIT);
	p->pos.vy += p->vel.vy;

	{
		int32_t ground = world_height(p->pos.vx, p->pos.vz);

		if (p->pos.vy <= ground) {
			p->pos.vy = ground;
			if (p->vel.vy < 0)
				p->vel.vy = 0;
			p->grounded = 1;
		} else {
			p->grounded = 0;
		}
	}

	/* Run cycle phase advances with horizontal speed. */
	if (p->grounded) {
		int32_t speed = isqrt32(p->vel.vx * p->vel.vx + p->vel.vz * p->vel.vz);

		p->anim = (p->anim + 1 + (speed >> 4)) & 255;
	}
}

int player_draw(const Player *p, const MATRIX *view) {
	MATRIX object, mv;
	VECTOR origin;
	int32_t bob = 0;

	/* A small bob so the placeholder reads as alive while it runs. */
	if (p->grounded)
		bob = fp_mul(ang_sin(p->anim * 2), 6);

	origin.vx = p->pos.vx;
	origin.vy = p->pos.vy + bob;
	origin.vz = p->pos.vz;

	mtx_object_y(&object, p->yaw, &origin);
	mtx_mul(&mv, view, &object);

	return mesh_draw(&model, &mv);
}
