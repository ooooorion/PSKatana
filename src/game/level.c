/*
 * PSKatana - stage implementation
 *
 * The whole stage is resident, so drawing is "walk the triangle list and skip
 * what cannot be seen". Distance culling and a view-space Z test do the work;
 * a real stage adds per-chunk bounding boxes on top of this.
 */

#include <stdint.h>
#include <psxgpu.h>
#include <psxgte.h>
#include <inline_c.h>

#include "level.h"
#include "asset.h"
#include "collide.h"
#include "../ps1/render.h"
#include "../core/fixed.h"

typedef struct {
	int16_t x, y, z, pad;
} GmdVert;

typedef struct {
	uint16_t v[3];
	uint8_t  r, g, b, flags;
	uint8_t  u[3];
	uint8_t  uv[3];
} GmdTri;

/* Draw distance. 5000 units keeps the triangle count inside one frame's
 * packet arena at the stage's 500 unit cell size. */
#define FAR_PLANE 5000
#define FAR_SQ    (FAR_PLANE * FAR_PLANE)

/* Fog blends distant geometry toward the background colour so the draw
 * distance does not read as a hard edge. */
#define FOG_R 24
#define FOG_G 48
#define FOG_B 84

static const GmdVert *g_verts;
static const GmdTri  *g_tris;
static int            g_tri_count;
static int            g_texture_ok;

int level_triangle_count(void) {
	return g_tri_count;
}

int level_texture_ok(void) {
	return g_texture_ok;
}

int level_load(void) {
	int         gmd_size = 0, tim_size = 0, col_size = 0;
	const void *gmd, *col, *tim;
	const uint8_t *p;

	gmd = asset_get("LEVEL.GMD", &gmd_size);
	col = asset_get("LEVEL.COL", &col_size);
	tim = asset_get("GROUND.TIM", &tim_size);

	if (!gmd || gmd_size < 12 || col == 0 || tim == 0)
		return -20;

	p = (const uint8_t *)gmd;
	if (p[0] != 'G' || p[1] != 'M' || p[2] != 'D' || p[3] != '1')
		return -21;

	g_tri_count = (int)*(const uint32_t *)(p + 8);
	g_verts = (const GmdVert *)(p + 12);
	g_tris  = (const GmdTri *)(p + 12 + (int)*(const uint32_t *)(p + 4) * (int)sizeof(GmdVert));

	if (collide_load(col) != 0)
		return -22;

	g_texture_ok = (asset_upload_tim(tim, &g_tex_tpage, &g_tex_clut) == 0);
	if (!g_texture_ok)
		return -23;

	return 0;
}

int level_draw(const MATRIX *view, int32_t px, int32_t pz) {
	int i, drawn = 0;

	gte_SetRotMatrix(view);
	gte_SetTransMatrix(view);

	for (i = 0; i < g_tri_count; i++) {
		const GmdTri *t = &g_tris[i];
		const GmdVert *v0 = &g_verts[t->v[0]];
		const GmdVert *v1 = &g_verts[t->v[1]];
		const GmdVert *v2 = &g_verts[t->v[2]];
		int32_t cx = ((int32_t)v0->x + v1->x + v2->x) / 3;
		int32_t cz = ((int32_t)v0->z + v1->z + v2->z) / 3;
		int32_t dx = cx - px, dz = cz - pz;
		int32_t dist2 = dx * dx + dz * dz;
		int32_t  vz, t255, shade;
		POLY_GT3 *poly;
		SVECTOR  sv0, sv1, sv2;
		int      otz, z;

		if (dist2 > FAR_SQ)
			continue;

		/* View-space Z of the centroid: anything at or behind the camera is
		 * skipped before the GTE sees it. */
		vz = fp_mul(view->m[2][0], cx) + fp_mul(view->m[2][1], v0->y) +
		     fp_mul(view->m[2][2], cz) + view->t[2];
		if (vz < 64)
			continue;

		sv0.vx = v0->x; sv0.vy = v0->y; sv0.vz = v0->z; sv0.pad = 0;
		sv1.vx = v1->x; sv1.vy = v1->y; sv1.vz = v1->z; sv1.pad = 0;
		sv2.vx = v2->x; sv2.vy = v2->y; sv2.vz = v2->z; sv2.pad = 0;

		gte_ldv3(&sv0, &sv1, &sv2);
		gte_rtpt();
		gte_avsz3();
		gte_stotz(&otz);
		z = iclamp(otz >> 3, 0, OT_LENGTH - 1);

		poly = (POLY_GT3 *)render_alloc(sizeof(POLY_GT3));
		if (!poly)
			break;

		setPolyGT3(poly);
		gte_stsxy0(&poly->x0);
		gte_stsxy1(&poly->x1);
		gte_stsxy2(&poly->x2);

		/* Fog: blend toward the background with the square of distance so
		 * the near field keeps its colour. */
		t255 = (int32_t)(((int64_t)dist2 << 8) / FAR_SQ);
		shade = 256 - (t255 > 200 ? 200 : t255);

		setRGB0(poly,
		        (uint8_t)(((int32_t)t->r * shade + FOG_R * (256 - shade)) >> 8),
		        (uint8_t)(((int32_t)t->g * shade + FOG_G * (256 - shade)) >> 8),
		        (uint8_t)(((int32_t)t->b * shade + FOG_B * (256 - shade)) >> 8));
		setRGB1(poly,
		        (uint8_t)(((int32_t)t->r * shade + FOG_R * (256 - shade)) >> 8),
		        (uint8_t)(((int32_t)t->g * shade + FOG_G * (256 - shade)) >> 8),
		        (uint8_t)(((int32_t)t->b * shade + FOG_B * (256 - shade)) >> 8));
		setRGB2(poly,
		        (uint8_t)(((int32_t)t->r * shade + FOG_R * (256 - shade)) >> 8),
		        (uint8_t)(((int32_t)t->g * shade + FOG_G * (256 - shade)) >> 8),
		        (uint8_t)(((int32_t)t->b * shade + FOG_B * (256 - shade)) >> 8));

		setUV3(poly, t->u[0], t->uv[0], t->u[1], t->uv[1], t->u[2], t->uv[2]);
		poly->clut  = g_tex_clut;
		poly->tpage = g_tex_tpage;

		addPrim(&render_ot()[z], poly);
		drawn++;
	}

	return drawn;
}
