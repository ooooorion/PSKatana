/*
 * PSKatana - player implementation
 *
 * Structure, per step:
 *
 *   1. read the ground under the player and build its frame (forward along the
 *      surface, normal, lateral)
 *   2. decompose the velocity into that frame
 *   3. accumulate acceleration in the frame: gravity, the stick, drag,
 *      resistance past the top speed, lateral grip
 *   4. recompose the velocity and integrate
 *   5. resolve walls, then re-snap to the ground or fall
 *
 * That is the shape of `player_accel_ground` + `player_apply_accel` in the
 * decompilation. The constants are PSKatana's own: Sonic Adventure keeps its
 * per-character tables in disc data, so they are retuned here rather than
 * copied.
 */

#include <stdint.h>
#include <psxgpu.h>
#include <psxgte.h>
#include <psxpad.h>
#include <inline_c.h>

#include "player.h"
#include "mesh.h"
#include "asset.h"
#include "level.h"
#include "collide.h"
#include "camera.h"
#include "../ps1/render.h"
#include "../core/fixed.h"

/* Speeds are Q12: FP_ONE is one world unit per frame, i.e. 60 units/s. The
 * lengths are the step's own -- tuned against a 210 unit body in the generated
 * test level -- and SCALED() puts them into the act's units (see player.h). */
#define TOP_SPEED     SCALED(34 * FP_ONE)
#define RUNNING_SPEED SCALED(26 * FP_ONE)
#define TROT_SPEED    SCALED(14 * FP_ONE)

#define GROUND_ACCEL  SCALED(4800)
#define AIR_ACCEL     SCALED(3200)
#define GROUND_DRAG   SCALED(-2600)
#define AIR_BRAKE     SCALED(-1800)
#define RESIST_SHIFT  3      /* fraction of the excess over TOP_SPEED shed */

#define GRAVITY       SCALED(8192)   /* 2 units per frame squared */
#define JUMP_SPEED    SCALED(30 * FP_ONE)
#define JUMP_HOLD_MAX 12
#define JUMP_HOLD_ADD SCALED(900)

#define SNAP          SCALED(64)   /* how far the ground pulls the player down */
#define WALL_RADIUS   SCALED(34)
#define BODY_HEIGHT   SCALED(210)
#define TURN_RATE     14     /* 256ths of a turn per frame */

#define ROLL_UNCURL   SCALED(8 * FP_ONE)
#define SPINDASH_MAX  8

/* Friction, which is what keeps a standing Sonic standing. Gravity is resolved
 * into the surface's own axes, so on a slope it always has a component along
 * the surface -- and a beach slopes every way at once. The drag and grip below
 * are dampers that only ever slow motion that is already there, so nothing
 * opposed that component and a player left alone crept sideways down the sand
 * about two units a second until he walked off the shipped slice and the stage
 * put him back at the start. Above this normal.y (about 44 degrees) the sand
 * does not hold him and sliding is the right answer. */
#define STAND_LEVEL   3000
#define STAND_SPEED   SCALED(2 * FP_ONE)
#define FALL_LIMIT    SCALED(24 * FP_ONE)

/* The character's own space: the mesh is converted 210 units tall, sixteen
 * times the world's body height, and drawn at 1/WORLD_SCALE through the object
 * matrix. Keeping the mesh in the fine space is what gives a 1 m character
 * sub-unit detail: its integer vertices would quantise to 7 cm in world units. */
#define CHARACTER_HEIGHT (210)

/* Nine boxes again, but rebuilt each frame so the limbs can swing. */
#define MODEL_BOXES 9
#define MODEL_VERTS (MODEL_BOXES * 8)
#define MODEL_TRIS  (MODEL_BOXES * 12)

static SVECTOR model_verts[MODEL_VERTS];
static MeshTri model_tris[MODEL_TRIS];
static Mesh    model;

/* The character: SONIC.GMD and SONICBALL.GMD, converted from the Sonic The
 * Fighters model by tools/pkat/character.py. Their vertices and triangles are
 * already SVECTORs and MeshTris, so they are drawn straight out of the archive
 * buffer with no copy. The boxes above are only what stands in if it is
 * missing. The ball is the model file's own curled-up group, and it is 338
 * triangles cheaper than the standing mesh, so a roll costs less than running. */
static Mesh    sonic;
static int     sonic_loaded;
static Mesh    sonic_ball;
static int     ball_loaded;

/* --- ground frame ------------------------------------------------------- */

typedef struct {
	int32_t f[3];   /* forward, along the surface */
	int32_t n[3];   /* surface normal */
	int32_t l[3];   /* lateral */
} GroundFrame;

static void normalise3(int32_t *x, int32_t *y, int32_t *z) {
	int32_t sumsq = ((*x * *x) >> FP_SHIFT) + ((*y * *y) >> FP_SHIFT) + ((*z * *z) >> FP_SHIFT);
	int32_t len = isqrt32(sumsq) << 6;

	if (len <= 0)
		return;
	*x = (int32_t)(((int64_t)*x << FP_SHIFT) / len);
	*y = (int32_t)(((int64_t)*y << FP_SHIFT) / len);
	*z = (int32_t)(((int64_t)*z << FP_SHIFT) / len);
}

static void frame_build(GroundFrame *fr, int32_t yaw, const SVECTOR *normal) {
	int32_t nx = normal->vx, ny = normal->vy, nz = normal->vz;
	int32_t fx = ang_sin(yaw), fy = 0, fz = ang_cos(yaw);
	int32_t dot;

	fr->n[0] = nx;
	fr->n[1] = ny;
	fr->n[2] = nz;

	/* Project the facing onto the surface, then normalise. */
	dot = fp_mul(nx, fx) + fp_mul(ny, fy) + fp_mul(nz, fz);
	fx -= fp_mul(nx, dot);
	fy -= fp_mul(ny, dot);
	fz -= fp_mul(nz, dot);
	normalise3(&fx, &fy, &fz);

	fr->f[0] = fx;
	fr->f[1] = fy;
	fr->f[2] = fz;

	/* l = n x f */
	fr->l[0] = fp_mul(ny, fz) - fp_mul(nz, fy);
	fr->l[1] = fp_mul(nz, fx) - fp_mul(nx, fz);
	fr->l[2] = fp_mul(nx, fy) - fp_mul(ny, fx);
}

static int32_t frame_dot(const int32_t *a, const VECTOR *v) {
	return fp_mul(a[0], v->vx) + fp_mul(a[1], v->vy) + fp_mul(a[2], v->vz);
}

static void frame_compose(GroundFrame *fr, int32_t sf, int32_t sn, int32_t sl, VECTOR *out) {
	out->vx = fp_mul(fr->f[0], sf) + fp_mul(fr->n[0], sn) + fp_mul(fr->l[0], sl);
	out->vy = fp_mul(fr->f[1], sf) + fp_mul(fr->n[1], sn) + fp_mul(fr->l[1], sl);
	out->vz = fp_mul(fr->f[2], sf) + fp_mul(fr->n[2], sn) + fp_mul(fr->l[2], sl);
}

/* --- helpers ------------------------------------------------------------ */

static int32_t turn_toward(int32_t current, int32_t target, int32_t rate) {
	int32_t diff = (int32_t)((target - current) & ANG_MASK);

	if (diff > 128)
		diff -= 256;
	if (diff > rate)
		diff = rate;
	if (diff < -rate)
		diff = -rate;
	return (current + diff) & ANG_MASK;
}

/* Yaw of a direction by direct search over the angle table. */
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

static int32_t speed_of(const VECTOR *v) {
	int32_t sq = ((v->vx * v->vx) >> FP_SHIFT) + ((v->vz * v->vz) >> FP_SHIFT);

	return isqrt32(sq) << 6;
}

/* --- model -------------------------------------------------------------- */

static void build_model(int32_t anim, int32_t speed, int32_t airborne) {
	int vc = 0, tc = 0;
	int32_t swing = fp_mul(ang_sin(anim), 26);
	int32_t lift = (iabs(fp_mul(ang_sin(anim), 26))) / 3;
	int32_t arm = fp_mul(ang_sin(anim + 128), 18);

	if (airborne) {
		/* Tucked in the air: legs forward, arms back. */
		swing = 16;
		arm = -14;
		lift = 8;
	} else if (speed < TROT_SPEED) {
		swing = 0;
		arm = 0;
		lift = 0;
	}

	(void)speed;

	mesh_add_box(model_verts, model_tris, &vc, &tc,    0, 112,   0, 34, 46, 28,  28,  78, 208);
	mesh_add_box(model_verts, model_tris, &vc, &tc,    0, 196,   0, 46, 40, 40,  34,  86, 214);
	mesh_add_box(model_verts, model_tris, &vc, &tc,    0, 182, -34, 22, 16, 14, 226, 200, 150);
	mesh_add_box(model_verts, model_tris, &vc, &tc,  -40, 240,   0, 15, 26, 10,  34,  86, 214);
	mesh_add_box(model_verts, model_tris, &vc, &tc,   40, 240,   0, 15, 26, 10,  34,  86, 214);
	mesh_add_box(model_verts, model_tris, &vc, &tc,  -46,  86, arm, 14, 14, 14, 236, 236, 236);
	mesh_add_box(model_verts, model_tris, &vc, &tc,   46,  86, -arm, 14, 14, 14, 236, 236, 236);
	mesh_add_box(model_verts, model_tris, &vc, &tc,  -26, 14 + lift, -6 + swing, 24, 14, 40, 214, 30, 30);
	mesh_add_box(model_verts, model_tris, &vc, &tc,   26, 14, -6 - swing, 24, 14, 40, 214, 30, 30);

	model.verts = model_verts;
	model.vert_count = vc;
	model.tris = model_tris;
	model.tri_count = tc;
}

/* --- the character mesh -------------------------------------------------- */

/* Bind one .gmd out of the archive as a mesh, in place. */
static int load_mesh(const char *name, Mesh *out) {
	const uint8_t *data = (const uint8_t *)asset_get(name, 0);
	uint32_t verts, tris;

	if (!data)
		return 0;
	if (data[0] != 'G' || data[1] != 'M' || data[2] != 'D' || data[3] != '2')
		return 0;

	verts = (uint32_t)data[4] | ((uint32_t)data[5] << 8) |
	        ((uint32_t)data[6] << 16) | ((uint32_t)data[7] << 24);
	tris  = (uint32_t)data[8] | ((uint32_t)data[9] << 8) |
	        ((uint32_t)data[10] << 16) | ((uint32_t)data[11] << 24);
	if (!verts || !tris)
		return 0;

	out->verts = (const SVECTOR *)(data + 12);
	out->vert_count = (int)verts;
	out->tris = (const MeshTri *)(data + 12 + verts * 8);
	out->tri_count = (int)tris;
	return 1;
}

int player_model_load(void) {
	sonic_loaded = load_mesh("SONIC.GMD", &sonic);
	ball_loaded  = load_mesh("SONICBALL.GMD", &sonic_ball);
	return sonic_loaded;
}

int player_model_count(void) {
	return sonic_loaded ? sonic.tri_count : 0;
}

int player_ball_count(void) {
	return ball_loaded ? sonic_ball.tri_count : 0;
}

/* --- lifecycle ---------------------------------------------------------- */

void player_init(Player *p, int32_t x, int32_t z) {
	GroundHit hit;

	p->pos.vx = x;
	p->pos.vz = z;
	p->pos.vy = 0;
	if (collide_ground(x, z, 0x7fffffff, 0, &hit)) {
		p->pos.vy = hit.y;
		p->normal = hit.normal;
		p->level = hit.level;
	}

	p->vel.vx = 0;
	p->vel.vy = 0;
	p->vel.vz = 0;
	p->yaw = ACT_START_YAW;
	p->grounded = 1;
	p->normal.vx = 0;
	p->normal.vy = (int16_t)FP_ONE;
	p->normal.vz = 0;
	p->normal.pad = 0;
	p->level = FP_ONE;
	p->state = PLAYER_STAND;
	p->anim = 0;
	p->jump_held = 0;
	p->spindash = 0;
	p->air_frames = 0;
	p->impacts = 0;
}

const char *player_state_name(const Player *p) {
	switch (p->state) {
	case PLAYER_GROUND:   return "GROUND";
	case PLAYER_AIR:      return "AIR";
	case PLAYER_ROLL:     return "ROLL";
	case PLAYER_SPINDASH: return "SPINDASH";
	default:              return "STAND";
	}
}

/* --- step --------------------------------------------------------------- */

void player_update(Player *p, uint16_t buttons, int32_t cam_yaw) {
	GroundFrame fr;
	GroundHit   hit;
	int32_t     sf = 0, sn = 0, sl = 0;
	int32_t     acc_f = 0, acc_n = 0, acc_l = 0;
	int32_t     stick_fx = 0, stick_fz = 0;
	int         stick = 0;
	int32_t     ground_y;
	int         on_ground;

	on_ground = collide_ground(p->pos.vx, p->pos.vz, p->pos.vy, SNAP, &hit);
	if (on_ground && p->grounded) {
		p->normal = hit.normal;
		p->level = hit.level;
		p->pos.vy = hit.y;
	} else if (on_ground && !p->grounded && p->vel.vy <= 0) {
		/* Landed. */
		p->normal = hit.normal;
		p->level = hit.level;
		p->pos.vy = hit.y;
		p->grounded = 1;
		p->state = (buttons & PAD_DOWN) ? PLAYER_ROLL : PLAYER_GROUND;
		p->air_frames = 0;
		/* Kill the component of velocity into the surface so the player does
		 * not bounce or stick. */
		{
			GroundFrame land;
			int32_t     vn;

			frame_build(&land, p->yaw, &p->normal);
			vn = frame_dot(land.n, &p->vel);
			if (vn < 0) {
				p->vel.vx -= fp_mul(land.n[0], vn);
				p->vel.vy -= fp_mul(land.n[1], vn);
				p->vel.vz -= fp_mul(land.n[2], vn);
			}
		}
	}

	ground_y = on_ground ? hit.y : p->pos.vy;

	frame_build(&fr, p->yaw, &p->normal);

	/* Stick direction, relative to the camera. */
	if (buttons & PAD_UP)    stick_fz += FP_ONE;
	if (buttons & PAD_DOWN)  stick_fz -= FP_ONE;
	if (buttons & PAD_LEFT)  stick_fx -= FP_ONE;
	if (buttons & PAD_RIGHT) stick_fx += FP_ONE;
	stick = (stick_fx || stick_fz);

	if (stick) {
		int32_t ix = fp_mul(ang_sin(cam_yaw), stick_fz) + fp_mul(ang_cos(cam_yaw), stick_fx);
		int32_t iz = fp_mul(ang_cos(cam_yaw), stick_fz) - fp_mul(ang_sin(cam_yaw), stick_fx);
		int32_t target = yaw_from_dir(ix, iz);

		/* Holding back on the ground brakes instead of turning round at
		 * speed; that is what keeps the run readable. */
		p->yaw = turn_toward(p->yaw, target, TURN_RATE);
	}

	/* --- ground --- */
	if (p->grounded && p->state != PLAYER_SPINDASH) {
		int32_t gf, gn, gl;

		sf = frame_dot(fr.f, &p->vel);
		sn = frame_dot(fr.n, &p->vel);
		sl = frame_dot(fr.l, &p->vel);

		/* Gravity, resolved into the surface's own axes. A slope with the
		 * normal tilted forward therefore accelerates the player. */
		gf = -fp_mul(GRAVITY, fr.f[1]);
		gn = -fp_mul(GRAVITY, fr.n[1]);
		gl = -fp_mul(GRAVITY, fr.l[1]);

		/* Friction holds a player who is not driving anything: his own
		 * tangential gravity is cancelled while he stands on sand the sand can
		 * keep him on. */
		if (!stick && p->state != PLAYER_ROLL && p->level > STAND_LEVEL &&
		    iabs(sf) < STAND_SPEED && iabs(sl) < STAND_SPEED) {
			gf = 0;
			gl = 0;
		}

		acc_f += gf;
		acc_n += gn;
		acc_l += gl;

		if (p->state == PLAYER_ROLL) {
			/* Rolling: the stick is out of the loop and gravity does the work,
			 * with only a light drag against the direction of travel. */
			acc_l -= sl >> 2;
			acc_f += (sf > 0) ? -900 : 900;
			if (iabs(sf) < ROLL_UNCURL)
				p->state = PLAYER_GROUND;
		} else {
			if (stick) {
				/* Full acceleration on flat ground, less on steep surfaces,
				 * which is the `level` ladder in the original. */
				if (p->level > 2000)
					acc_f += fp_mul(GROUND_ACCEL, FP_ONE);
				else
					acc_f += fp_mul(GROUND_ACCEL, FP_ONE) / 2;
			} else if (sf > 0) {
				/* Rolling to a stop: drag opposes the motion and is clamped to
				 * it, so it can never reverse the player. Applying the drag
				 * unconditionally used to accelerate a standing player
				 * backwards off the stage. */
				acc_f -= imin(-GROUND_DRAG, sf);
			} else if (sf < 0) {
				acc_f += imin(-GROUND_DRAG, -sf);
			}

			/* Lateral grip. */
			acc_l -= sl >> 2;

			/* Resistance past the top speed, so momentum decays rather than
			 * being clamped. */
			if (sf > TOP_SPEED)
				acc_f -= (sf - TOP_SPEED) >> RESIST_SHIFT;
		}

		sf += acc_f;
		sn += acc_n;
		sl += acc_l;

		/* Stop creep so the player comes to rest instead of sliding forever. */
		if (!stick && iabs(sf) < (FP_ONE / 2))
			sf = 0;
		if (iabs(sl) < (FP_ONE / 4))
			sl = 0;

		if (sf > TOP_SPEED * 2)
			sf = TOP_SPEED * 2;

		/* Crouch to roll while running, and spin-dash from standing. */
		if ((buttons & PAD_DOWN) && !stick && p->state == PLAYER_GROUND &&
		    iabs(sf) > RUNNING_SPEED) {
			p->state = PLAYER_ROLL;
		}
		/* Spin dash: crouch (down) and rev (cross) to charge, let go of cross
		 * to fire. Requiring both buttons is what stops a plain crouch from
		 * launching the player instantly. */
		if ((buttons & PAD_DOWN) && (buttons & PAD_CROSS) &&
		    iabs(sf) < (FP_ONE * 2) && p->state == PLAYER_GROUND) {
			p->state = PLAYER_SPINDASH;
			p->spindash = 1;
		}

		if ((buttons & PAD_CROSS) && p->state != PLAYER_SPINDASH) {
			sn = JUMP_SPEED;
			p->grounded = 0;
			p->state = PLAYER_AIR;
			p->jump_held = JUMP_HOLD_MAX;
			p->air_frames = 0;
		}

		frame_compose(&fr, sf, sn, sl, &p->vel);

		/* Standing still holds the ground outright. Cancelling gravity's
		 * tangential component above stops the creep being driven; this stops
		 * whatever is left of it from moving him, so a player who touches
		 * nothing stays exactly where he is. */
		if (!stick && p->state == PLAYER_STAND && p->level > STAND_LEVEL) {
			p->vel.vx = 0;
			p->vel.vz = 0;
		}
	} else if (!p->grounded) {
		/* --- air --- */
		p->air_frames++;

		if (stick) {
			int32_t ix = fp_mul(ang_sin(cam_yaw), stick_fz) + fp_mul(ang_cos(cam_yaw), stick_fx);
			int32_t iz = fp_mul(ang_cos(cam_yaw), stick_fz) - fp_mul(ang_sin(cam_yaw), stick_fx);
			int32_t len = isqrt32(((ix * ix) >> FP_SHIFT) + ((iz * iz) >> FP_SHIFT)) << 6;

			if (len > 0) {
				ix = (int32_t)(((int64_t)ix << FP_SHIFT) / len);
				iz = (int32_t)(((int64_t)iz << FP_SHIFT) / len);
			}
			p->vel.vx += fp_mul(ix, AIR_ACCEL);
			p->vel.vz += fp_mul(iz, AIR_ACCEL);
			p->yaw = turn_toward(p->yaw, yaw_from_dir(ix, iz), TURN_RATE);
		} else {
			/* Air drag opposes the motion and is clamped to it, so letting go
			 * of the stick coasts to a stop instead of accelerating. */
			int32_t drag = -AIR_BRAKE / 6;

			if (p->vel.vx > 0)
				p->vel.vx -= imin(drag, p->vel.vx);
			else
				p->vel.vx += imin(drag, -p->vel.vx);
			if (p->vel.vz > 0)
				p->vel.vz -= imin(drag, p->vel.vz);
			else
				p->vel.vz += imin(drag, -p->vel.vz);
		}

		/* Holding jump keeps the rise going, like the original's jump hold. */
		if (p->jump_held > 0) {
			if (buttons & PAD_CROSS) {
				p->vel.vy += JUMP_HOLD_ADD;
				p->jump_held--;
			} else {
				p->jump_held = 0;
			}
		}

		p->vel.vy -= GRAVITY;

		/* Terminal downward speed, so a long fall stays on screen. */
		if (p->vel.vy < -FALL_LIMIT)
			p->vel.vy = -FALL_LIMIT;
	}

	/* --- spindash --- */
	if (p->state == PLAYER_SPINDASH) {
		if (buttons & PAD_CROSS) {
			if (p->spindash < SPINDASH_MAX)
				p->spindash++;
		} else {
			int32_t launch = SCALED((18 + p->spindash * 3) * FP_ONE);

			frame_compose(&fr, launch, 0, 0, &p->vel);
			p->state = PLAYER_ROLL;
			p->spindash = 0;
		}
	}

	/* --- integrate --- */
	p->pos.vx += p->vel.vx >> FP_SHIFT;
	p->pos.vy += p->vel.vy >> FP_SHIFT;
	p->pos.vz += p->vel.vz >> FP_SHIFT;

	/* --- walls --- */
	{
		int32_t wx = p->pos.vx, wz = p->pos.vz;
		int     contacts = collide_wall(&wx, &wz, p->pos.vy, WALL_RADIUS, BODY_HEIGHT);

		if (contacts) {
			/* Cancel the velocity into the wall rather than letting it
			 * accumulate frame after frame. */
			int32_t dx = wx - p->pos.vx;
			int32_t dz = wz - p->pos.vz;

			p->pos.vx = wx;
			p->pos.vz = wz;
			if ((dx > 0) != (p->vel.vx > 0) && dx != 0)
				p->vel.vx = 0;
			if ((dz > 0) != (p->vel.vz > 0) && dz != 0)
				p->vel.vz = 0;
		}
		p->impacts = contacts;
	}

	/* --- ground / air resolution --- */
	if (p->grounded) {
		if (collide_ground(p->pos.vx, p->pos.vz, p->pos.vy + SNAP / 2, SNAP, &hit)) {
			p->pos.vy = hit.y;
			p->normal = hit.normal;
			p->level = hit.level;
			if (p->vel.vy < 0)
				p->vel.vy = 0;
		} else {
			p->grounded = 0;
			p->state = PLAYER_AIR;
			p->air_frames = 0;
		}
	}

	/* --- animation --- */
	if (p->grounded) {
		int32_t speed = speed_of(&p->vel);

		p->anim = (p->anim + 1 + (speed >> (FP_SHIFT + 4))) & ANG_MASK;
		if (p->state == PLAYER_STAND && speed > TROT_SPEED)
			p->state = PLAYER_GROUND;
		if (p->state == PLAYER_GROUND && speed < (FP_ONE * 2) && !stick)
			p->state = PLAYER_STAND;
	}

	(void)ground_y;
}

int player_draw(const Player *p, const MATRIX *view, const VECTOR *eye) {
	MATRIX object, mv;
	VECTOR origin;
	const Mesh *m;

	/* Into render space: shifted to the eye and scaled, like the stage. */
	origin.vx = (p->pos.vx - eye->vx) * RENDER_SCALE;
	origin.vy = (p->pos.vy - eye->vy) * RENDER_SCALE;
	origin.vz = (p->pos.vz - eye->vz) * RENDER_SCALE;

	/* The model faces +z and stands on y = 0, which is the same frame the
	 * player step and the collision work in: no pivot correction needed. */
	if (ball_loaded && (p->state == PLAYER_ROLL || p->state == PLAYER_SPINDASH)) {
		m = &sonic_ball;
	} else if (sonic_loaded) {
		m = &sonic;
	} else {
		build_model(p->anim, speed_of(&p->vel), !p->grounded);
		m = &model;
	}

	mtx_object_y(&object, p->yaw, &origin);

	/* Draw the 210-unit mesh at the world's scale, times the render scale, so
	 * it is the same body the collision sees: 210 / WORLD_SCALE * RENDER_SCALE
	 * render units tall. MATRIX is 12-bit fixed, so dividing the rotation by
	 * WORLD_SCALE/RENDER_SCALE is that scale with no rounding that matters. */
	{
		int i, j;

		for (i = 0; i < 3; i++)
			for (j = 0; j < 3; j++)
				object.m[i][j] = (short)(object.m[i][j] / (WORLD_SCALE / RENDER_SCALE));
	}

	mtx_mul(&mv, view, &object);

	return mesh_draw(m, &mv);
}
