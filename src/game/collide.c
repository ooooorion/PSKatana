/*
 * PSKatana - collision implementation
 *
 * All integer. Triangle/point tests use 64-bit intermediates for the cross
 * products, because a 16000 unit stage squared overflows 32 bits.
 */

#include <stdint.h>
#include <psxgte.h>

#include "collide.h"
#include "../core/fixed.h"

typedef struct {
	int32_t  origin_x, origin_z;
	uint32_t cell, cells_x, cells_z;
	uint32_t tri_count, id_count;
} ColHeader;

typedef struct {
	uint16_t first, count;
} ColCell;

typedef struct {
	int16_t  v[9];   /* x0,y0,z0, x1,y1,z1, x2,y2,z2 relative to the origin */
	uint16_t flags;
} ColTri;

static const ColHeader *g_head;
static const ColCell   *g_cells;
static const uint16_t  *g_ids;
static const ColTri    *g_tris;

int collide_ready(void) {
	return g_head != 0;
}

int collide_load(const void *data) {
	const uint8_t *p = (const uint8_t *)data;

	if (p[0] != 'C' || p[1] != 'O' || p[2] != 'L' || p[3] != '1')
		return -1;

	g_head  = (const ColHeader *)(p + 4);
	g_cells = (const ColCell *)(p + 4 + sizeof(ColHeader));
	g_ids   = (const uint16_t *)((const uint8_t *)g_cells +
	                             g_head->cells_x * g_head->cells_z * sizeof(ColCell));
	g_tris  = (const ColTri *)((const uint8_t *)g_ids + g_head->id_count * sizeof(uint16_t));

	return 0;
}

static inline void tri_vert(const ColTri *t, int i, int32_t *x, int32_t *y, int32_t *z) {
	*x = g_head->origin_x + t->v[i * 3 + 0];
	*y = t->v[i * 3 + 1];
	*z = g_head->origin_z + t->v[i * 3 + 2];
}

static const ColCell *cell_at(int32_t x, int32_t z) {
	int32_t cx = (x - g_head->origin_x) / (int32_t)g_head->cell;
	int32_t cz = (z - g_head->origin_z) / (int32_t)g_head->cell;

	if (cx < 0 || cz < 0 || cx >= (int32_t)g_head->cells_x || cz >= (int32_t)g_head->cells_z)
		return 0;
	return &g_cells[cz * g_head->cells_x + cx];
}

/* Inclusive point-in-triangle test on the XZ plane, so a player never falls
 * through a seam between two cells. */
static int inside_xz(const ColTri *t, int32_t px, int32_t pz) {
	int32_t x0, y0, z0, x1, y1, z1, x2, y2, z2;
	int64_t d, w0, w1, w2;

	tri_vert(t, 0, &x0, &y0, &z0);
	tri_vert(t, 1, &x1, &y1, &z1);
	tri_vert(t, 2, &x2, &y2, &z2);

	d = (int64_t)(z1 - z0) * (x2 - x0) - (int64_t)(x1 - x0) * (z2 - z0);
	if (d == 0)
		return 0;

	w0 = (int64_t)(z1 - z0) * (px - x0) - (int64_t)(x1 - x0) * (pz - z0);
	w1 = (int64_t)(z2 - z1) * (px - x1) - (int64_t)(x2 - x1) * (pz - z1);
	w2 = (int64_t)(z0 - z2) * (px - x2) - (int64_t)(x0 - x2) * (pz - z2);

	if (d < 0) {
		w0 = -w0;
		w1 = -w1;
		w2 = -w2;
	}
	return w0 >= 0 && w1 >= 0 && w2 >= 0;
}

/* Normalise (nx, ny, nz) of arbitrary magnitude into a Q12 unit SVECTOR. */
static void normalise_q12(int32_t nx, int32_t ny, int32_t nz, SVECTOR *out) {
	int32_t m, shift, sumsq, len;

	out->pad = 0;
	out->vx = out->vy = out->vz = 0;

	m = iabs(nx);
	if (iabs(ny) > m) m = iabs(ny);
	if (iabs(nz) > m) m = iabs(nz);
	if (m == 0)
		return;

	/* Bring the largest component near 1.0 in Q12 so the squares stay in 32
	 * bits, then remember nothing about the shift: the division below uses the
	 * integer length so the result is scale invariant. */
	shift = 0;
	while (m > (FP_ONE << 6)) {
		m >>= 1;
		shift++;
	}
	nx >>= shift;
	ny >>= shift;
	nz >>= shift;

	sumsq = ((nx * nx) >> FP_SHIFT) + ((ny * ny) >> FP_SHIFT) + ((nz * nz) >> FP_SHIFT);
	len = isqrt32(sumsq) << 6;   /* Q12 length */
	if (len <= 0)
		return;

	out->vx = (int16_t)(int32_t)(((int64_t)nx << FP_SHIFT) / len);
	out->vy = (int16_t)(int32_t)(((int64_t)ny << FP_SHIFT) / len);
	out->vz = (int16_t)(int32_t)(((int64_t)nz << FP_SHIFT) / len);
}

static void tri_normal(const ColTri *t, SVECTOR *out) {
	int32_t x0, y0, z0, x1, y1, z1, x2, y2, z2;
	int32_t ux, uy, uz, vx, vy, vz;

	tri_vert(t, 0, &x0, &y0, &z0);
	tri_vert(t, 1, &x1, &y1, &z1);
	tri_vert(t, 2, &x2, &y2, &z2);

	ux = x1 - x0; uy = y1 - y0; uz = z1 - z0;
	vx = x2 - x0; vy = y2 - y0; vz = z2 - z0;

	normalise_q12(uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx, out);
}

int collide_ground(int32_t x, int32_t z, int32_t y_hint, int32_t snap, GroundHit *out) {
	const ColCell *cell;
	int            i, best_count = -1, best_id = -1;
	int32_t        best_y = 0;
	int64_t        limit;
	int32_t        ceiling;

	if (!g_head)
		return 0;

	cell = cell_at(x, z);
	if (!cell)
		return 0;

	/* Saturate: callers pass a huge y_hint to mean "the highest surface
	 * anywhere", and adding the snap to that would wrap negative and reject
	 * every triangle. */
	limit = (int64_t)y_hint + snap;
	ceiling = (limit > 0x7fffffff) ? 0x7fffffff : (int32_t)limit;

	for (i = 0; i < cell->count; i++) {
		uint16_t      id = g_ids[cell->first + i];
		const ColTri *t = &g_tris[id];
		int32_t       x0, y0, z0, x1, y1, z1, x2, y2, z2, y;
		int64_t       nx, ny, nz;

		if (!(t->flags & COL_GROUND))
			continue;
		if (!inside_xz(t, x, z))
			continue;

		tri_vert(t, 0, &x0, &y0, &z0);
		tri_vert(t, 1, &x1, &y1, &z1);
		tri_vert(t, 2, &x2, &y2, &z2);

		nx = (int64_t)(y1 - y0) * (z2 - z0) - (int64_t)(z1 - z0) * (y2 - y0);
		ny = (int64_t)(z1 - z0) * (x2 - x0) - (int64_t)(x1 - x0) * (z2 - z0);
		nz = (int64_t)(x1 - x0) * (y2 - y0) - (int64_t)(y1 - y0) * (x2 - x0);

		if (ny <= 0)
			continue;   /* facing down or degenerate: not ground */

		/* y = y0 - (nx * dx + nz * dz) / ny */
		y = y0 - (int32_t)((nx * (int64_t)(x - x0) + nz * (int64_t)(z - z0)) / ny);

		if (y > ceiling)
			continue;
		if (best_count < 0 || y > best_y) {
			best_count = 0;
			best_id = id;
			best_y = y;
		}
	}

	if (best_count < 0)
		return 0;

	tri_normal(&g_tris[best_id], &out->normal);
	out->y = best_y;
	out->level = out->normal.vy;
	out->flags = g_tris[best_id].flags;
	return 1;
}

/* Squared distance from a point to a segment, on the XZ plane. */
static int64_t seg_dist2(int32_t px, int32_t pz, int32_t ax, int32_t az,
                         int32_t bx, int32_t bz) {
	int64_t dx = bx - ax, dz = bz - az;
	int64_t len2 = dx * dx + dz * dz;
	int64_t t, cx, cz, ex, ez;

	if (len2 == 0) {
		ex = px - ax;
		ez = pz - az;
		return ex * ex + ez * ez;
	}

	t = (int64_t)(px - ax) * dx + (int64_t)(pz - az) * dz;
	if (t < 0)
		t = 0;
	else if (t > len2)
		t = len2;

	cx = ax + dx * t / len2;
	cz = az + dz * t / len2;
	ex = px - cx;
	ez = pz - cz;
	return ex * ex + ez * ez;
}

int collide_wall(int32_t *x, int32_t *z, int32_t y, int32_t radius, int32_t height) {
	int32_t px = *x, pz = *z;
	int     contacts = 0, pass;

	if (!g_head)
		return 0;

	/* Two passes, so a corner formed by two walls resolves both instead of
	 * letting the second push the player back into the first. */
	for (pass = 0; pass < 2; pass++) {
		const ColCell *cell = cell_at(px, pz);
		int            i;

		if (!cell)
			break;

		for (i = 0; i < cell->count; i++) {
			const ColTri *t = &g_tris[g_ids[cell->first + i]];
			SVECTOR        n;
			int32_t        x0, y0, z0, x1, y1, z1, x2, y2, z2;
			int32_t        lo, hi, nx, nz, len, dist, push;
			int64_t        d2;

			if (!(t->flags & COL_SOLID))
				continue;

			tri_vert(t, 0, &x0, &y0, &z0);
			tri_vert(t, 1, &x1, &y1, &z1);
			tri_vert(t, 2, &x2, &y2, &z2);

			lo = y0 < y1 ? (y0 < y2 ? y0 : y2) : (y1 < y2 ? y1 : y2);
			hi = y0 > y1 ? (y0 > y2 ? y0 : y2) : (y1 > y2 ? y1 : y2);
			if (y + height < lo || y > hi)
				continue;   /* the player is above or below this wall */

			tri_normal(t, &n);
			if (iabs(n.vy) > 1600)
				continue;   /* a floor, not a wall */

			if (inside_xz(t, px, pz)) {
				d2 = 0;
			} else {
				int64_t a = seg_dist2(px, pz, x0, z0, x1, z1);
				int64_t b = seg_dist2(px, pz, x1, z1, x2, z2);
				int64_t c = seg_dist2(px, pz, x2, z2, x0, z0);

				d2 = a < b ? a : b;
				if (c < d2)
					d2 = c;
			}

			if (d2 > (int64_t)radius * radius)
				continue;

			/* Push out along the surface's horizontal normal, flipped to
			 * point away from the wall's centre of mass. */
			nx = n.vx;
			nz = n.vz;
			len = isqrt32(((nx * nx) >> FP_SHIFT) + ((nz * nz) >> FP_SHIFT)) << 6;
			if (len <= 0)
				continue;

			nx = (int32_t)(((int64_t)nx << FP_SHIFT) / len);
			nz = (int32_t)(((int64_t)nz << FP_SHIFT) / len);

			{
				int32_t cx = (x0 + x1 + x2) / 3;
				int32_t cz = (z0 + z1 + z2) / 3;
				int64_t facing = (int64_t)(px - cx) * nx + (int64_t)(pz - cz) * nz;

				if (facing < 0) {
					nx = -nx;
					nz = -nz;
				}
			}

			/* d2 is squared world distance; take the root for the push. */
			dist = isqrt32((int32_t)(d2 > 0x3fffffff ? 0x3fffffff : d2));
			push = radius - dist;
			if (push < 0)
				push = 1;
			if (push > radius)
				push = radius;

			px += fp_mul(nx, push);
			pz += fp_mul(nz, push);
			contacts++;
		}
	}

	*x = px;
	*z = pz;
	return contacts;
}

int collide_column(int32_t x, int32_t z, int32_t *y) {
	GroundHit hit;

	if (!collide_ground(x, z, 0x7fffffff, 0, &hit))
		return 0;
	*y = hit.y;
	return 1;
}
