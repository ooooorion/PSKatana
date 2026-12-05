/*
 * PSKatana - fixed point math and matrix helpers
 *
 * The PlayStation has no FPU. Every value that the Dreamcast computed with the
 * SH-4 FPU is 20.12 fixed point here: 4096 == 1.0.
 *
 * Angles use the PS1 convention of a 256-step circle (256 == 360 degrees), so
 * one step is 1.40625 degrees. Rotating by 64 is a quarter turn.
 */

#pragma once

#include <stdint.h>
#include <psxgte.h>

#include "trig_table.h"

#define FP_SHIFT 12
#define FP_ONE   (1 << FP_SHIFT)
#define ANG_MASK 255
#define ANG_QUARTER 64

/* Multiply two 20.12 values. */
static inline int32_t fp_mul(int32_t a, int32_t b) {
	return (int32_t)(((int64_t)a * (int64_t)b) >> FP_SHIFT);
}

/* Arithmetic shift that rounds toward zero instead of flooring, so negative
 * coordinates do not drift. */
static inline int32_t fp_half(int32_t a) {
	return (a >= 0) ? (a >> 1) : -((-a) >> 1);
}

static inline int32_t ang_sin(int32_t a) {
	return SIN_TABLE[(uint8_t)(a) & ANG_MASK];
}

static inline int32_t ang_cos(int32_t a) {
	return SIN_TABLE[(uint8_t)(a + ANG_QUARTER) & ANG_MASK];
}

static inline int32_t imin(int32_t a, int32_t b) { return a < b ? a : b; }
static inline int32_t imax(int32_t a, int32_t b) { return a > b ? a : b; }
static inline int32_t iabs(int32_t a) { return a < 0 ? -a : a; }
static inline int32_t iclamp(int32_t v, int32_t lo, int32_t hi) {
	return v < lo ? lo : (v > hi ? hi : v);
}

/* Integer square root. Used to normalise direction vectors and to refuse to
 * pull in a square root routine from the SDK for something this small. */
static inline int32_t isqrt32(int32_t v) {
	uint32_t rem = (v <= 0) ? 0 : (uint32_t)v;
	uint32_t root = 0, bit = 1u << 30;

	while (bit > rem)
		bit >>= 2;
	while (bit) {
		if (rem >= root + bit) {
			rem -= root + bit;
			root = (root >> 1) + bit;
		} else {
			root >>= 1;
		}
		bit >>= 2;
	}
	return (int32_t)root;
}

/* ---------------------------------------------------------------------------
 * Matrix helpers
 *
 * The SDK's RotMatrix() is not used: building the matrices here keeps the
 * angle convention explicit (256-step circle) and makes the view matrix a CPU
 * operation whose cost is visible, which matters once the camera gets a
 * collision pass.
 * ------------------------------------------------------------------------ */

static inline void mtx_identity(MATRIX *m) {
	int i, j;

	for (i = 0; i < 3; i++) {
		for (j = 0; j < 3; j++)
			m->m[i][j] = (int16_t)((i == j) ? FP_ONE : 0);
		m->t[i] = 0;
	}
}

/* World -> view. The camera sits at `pos` and looks along +z in view space
 * (which is what the GTE's perspective divide expects), rotated by yaw and
 * pitch. Positive pitch looks down.
 *
 * The world is Y-up with +z forward, but PS1 view space is Y-down: the GTE
 * adds OFY to (vy/vz)*H, so a positive view Y lands *below* the screen centre.
 * Row 1 therefore carries the negated world up vector (still unit length and
 * orthogonal to rows 0 and 2), which is what puts hills above the horizon. */
static inline void mtx_view(MATRIX *m, const VECTOR *pos, int32_t yaw, int32_t pitch) {
	int32_t cy = ang_cos(yaw), sy = ang_sin(yaw);
	int32_t cp = ang_cos(pitch), sp = ang_sin(pitch);

	/* View rotation is the transpose of the camera's own rotation
	 * R = Ry(yaw) * Rx(pitch). */
	m->m[0][0] = (int16_t)cy;
	m->m[0][1] = 0;
	m->m[0][2] = (int16_t)-sy;

	m->m[1][0] = (int16_t)-fp_mul(sy, sp);
	m->m[1][1] = (int16_t)-cp;
	m->m[1][2] = (int16_t)-fp_mul(cy, sp);

	m->m[2][0] = (int16_t)fp_mul(sy, cp);
	m->m[2][1] = (int16_t)-sp;
	m->m[2][2] = (int16_t)fp_mul(cy, cp);

	m->t[0] = -(fp_mul(m->m[0][0], pos->vx) + fp_mul(m->m[0][1], pos->vy) + fp_mul(m->m[0][2], pos->vz));
	m->t[1] = -(fp_mul(m->m[1][0], pos->vx) + fp_mul(m->m[1][1], pos->vy) + fp_mul(m->m[1][2], pos->vz));
	m->t[2] = -(fp_mul(m->m[2][0], pos->vx) + fp_mul(m->m[2][1], pos->vy) + fp_mul(m->m[2][2], pos->vz));
}

/* Object -> world: yaw about Y plus a translation. Local +z is forward. */
static inline void mtx_object_y(MATRIX *m, int32_t yaw, const VECTOR *pos) {
	int32_t c = ang_cos(yaw), s = ang_sin(yaw);

	m->m[0][0] = (int16_t)c;
	m->m[0][1] = 0;
	m->m[0][2] = (int16_t)s;

	m->m[1][0] = 0;
	m->m[1][1] = (int16_t)FP_ONE;
	m->m[1][2] = 0;

	m->m[2][0] = (int16_t)-s;
	m->m[2][1] = 0;
	m->m[2][2] = (int16_t)c;

	m->t[0] = pos->vx;
	m->t[1] = pos->vy;
	m->t[2] = pos->vz;
}

static inline void mtx_mul(MATRIX *out, const MATRIX *a, const MATRIX *b) {
	MATRIX tmp;
	int i, j, k;

	for (i = 0; i < 3; i++) {
		for (j = 0; j < 3; j++) {
			int32_t sum = 0;

			for (k = 0; k < 3; k++)
				sum += (int32_t)a->m[i][k] * (int32_t)b->m[k][j];
			tmp.m[i][j] = (int16_t)(sum >> FP_SHIFT);
		}

		tmp.t[i] = a->t[i];
		for (k = 0; k < 3; k++)
			tmp.t[i] += (int32_t)a->m[i][k] * b->t[k] >> FP_SHIFT;
	}

	*out = tmp;
}
