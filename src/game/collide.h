/*
 * PSKatana - collision
 *
 * Reads the .col produced by tools/pkat: solid triangles, quantised to 16 bits
 * and bucketed into a uniform grid. Queries only ever touch one cell, which is
 * what keeps the cost flat as stages grow.
 */

#pragma once

#include <stdint.h>
#include <psxgte.h>
#include "../core/fixed.h"

#define COL_SOLID   (1 << 0)
#define COL_GROUND  (1 << 1)
#define COL_WATER   (1 << 2)
#define COL_DEATH   (1 << 3)

typedef struct {
	int32_t  y;        /* surface height at the query point */
	SVECTOR  normal;   /* surface normal, Q12 */
	int32_t  level;    /* normal.y * 4096: 1.0 is flat */
	uint16_t flags;
} GroundHit;

/* Point the collision system at a loaded .col blob. Returns 0 on success. */
int  collide_load(const void *data);

/* Highest ground triangle under (x, z) whose surface is no higher than
 * y_hint + snap. Returns 1 on a hit. */
int  collide_ground(int32_t x, int32_t z, int32_t y_hint, int32_t snap, GroundHit *out);

/* Push (x, z) out of any solid wall it has entered, for a player of the given
 * radius and height. Returns the number of contacts resolved. */
int  collide_wall(int32_t *x, int32_t *z, int32_t y, int32_t radius, int32_t height);

/* Height of the world along a column, used by the camera to avoid clipping
 * into terrain. Returns 0 when nothing is under it. */
int  collide_column(int32_t x, int32_t z, int32_t *y);

int  collide_ready(void);
