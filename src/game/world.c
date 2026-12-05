/*
 * PSKatana - terrain implementation
 */

#include <stdint.h>
#include <psxgpu.h>
#include <psxgte.h>
#include <inline_c.h>

#include "world.h"
#include "mesh.h"
#include "../ps1/render.h"
#include "../core/fixed.h"

/* 12x12 cells of 512 units: a 6144 unit view square, 288 triangles. At the
 * demo camera distance this reads as continuous ground rather than a patch. */
#define GRID 12
#define CELL 512
#define GROUND_VERTS ((GRID + 1) * (GRID + 1))
#define GROUND_TRIS  (GRID * GRID * 2)

static SVECTOR  g_verts[GROUND_VERTS];
static uint8_t  g_u[GROUND_VERTS];
static uint8_t  g_v[GROUND_VERTS];
static uint8_t  g_cr[GROUND_VERTS];
static uint8_t  g_cg[GROUND_VERTS];
static uint8_t  g_cb[GROUND_VERTS];
static MeshTri  g_tris[GROUND_TRIS];

/* One texel per 64 world units, so a full 64x64 page repeats every 4096 units. */
#define TEXEL_SHIFT 6

void world_init(void) {
	int i, j, t = 0;

	for (i = 0; i <= GRID; i++) {
		for (j = 0; j <= GRID; j++) {
			int idx = i * (GRID + 1) + j;

			g_u[idx] = 0;
			g_v[idx] = 0;
			g_cr[idx] = 128;
			g_cg[idx] = 128;
			g_cb[idx] = 128;
		}
	}

	for (i = 0; i < GRID; i++) {
		for (j = 0; j < GRID; j++) {
			int a = i * (GRID + 1) + j;
			int b = (i + 1) * (GRID + 1) + j;

			g_tris[t].v[0] = (uint16_t)a;
			g_tris[t].v[1] = (uint16_t)(a + 1);
			g_tris[t].v[2] = (uint16_t)b;
			t++;

			g_tris[t].v[0] = (uint16_t)(a + 1);
			g_tris[t].v[1] = (uint16_t)(b + 1);
			g_tris[t].v[2] = (uint16_t)b;
			t++;
		}
	}
}

int32_t world_height(int32_t x, int32_t z) {
	int32_t h;

	/* Three sine bands at different wavelengths: wide dunes, a cross swell and
	 * a small ripple. Kept in fixed point so it is identical on every run. */
	h  = (ang_sin((x >> 5)) * 46) >> FP_SHIFT;
	h += (ang_sin((z >> 4) + 64) * 32) >> FP_SHIFT;
	h += (ang_sin(((x + z) >> 5) + 160) * 18) >> FP_SHIFT;

	return h;
}

static void vertex_shade(int32_t y, uint8_t *r, uint8_t *g, uint8_t *b) {
	if (y < -8) {
		/* Beach: wet sand at the very bottom, dry sand above it. */
		int t = iclamp((y + 96) * 60 / 96, 0, 60);

		*r = (uint8_t)(200 + t / 2);
		*g = (uint8_t)(188 + t / 2);
		*b = (uint8_t)(142 + t / 2);
	} else {
		/* Grass, brighter on the hilltops. */
		int t = iclamp(y + 48, 0, 130);

		*r = (uint8_t)(54 + t / 8);
		*g = (uint8_t)(118 + t / 3);
		*b = (uint8_t)(54 + t / 8);
	}
}

int world_draw(const MATRIX *view, int32_t px, int32_t pz) {
	int32_t base_x, base_z;
	int     i, j, t, drawn = 0;

	/* Snap the grid origin to whole cells so vertices land on the same world
	 * coordinates every frame: no shimmer, and heights never pop. */
	base_x = ((px - (GRID / 2) * CELL) / CELL) * CELL;
	base_z = ((pz - (GRID / 2) * CELL) / CELL) * CELL;

	for (i = 0; i <= GRID; i++) {
		int32_t wx = base_x + i * CELL;

		for (j = 0; j <= GRID; j++) {
			int32_t wz = base_z + j * CELL;
			int     idx = i * (GRID + 1) + j;
			int32_t h = world_height(wx, wz);

			g_verts[idx].vx = (int16_t)wx;
			g_verts[idx].vy = (int16_t)h;
			g_verts[idx].vz = (int16_t)wz;
			g_verts[idx].pad = 0;

			/* 4-bit pages map u over 0..255 onto 64 texels. */
			g_u[idx] = (uint8_t)(((wx >> TEXEL_SHIFT) & 63) * 4);
			g_v[idx] = (uint8_t)((wz >> TEXEL_SHIFT) & 63);

			vertex_shade(h, &g_cr[idx], &g_cg[idx], &g_cb[idx]);
		}
	}

	gte_SetRotMatrix(view);
	gte_SetTransMatrix(view);

	for (t = 0; t < GROUND_TRIS; t++) {
		const MeshTri *tri = &g_tris[t];
		POLY_GT3      *poly;
		int            otz, z;
		int            a = tri->v[0], b = tri->v[1], c = tri->v[2];

		gte_ldv3(&g_verts[a], &g_verts[b], &g_verts[c]);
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

		setRGB0(poly, g_cr[a], g_cg[a], g_cb[a]);
		setRGB1(poly, g_cr[b], g_cg[b], g_cb[b]);
		setRGB2(poly, g_cr[c], g_cg[c], g_cb[c]);

		setUV3(poly, g_u[a], g_v[a], g_u[b], g_v[b], g_u[c], g_v[c]);
		poly->clut  = g_tex_clut;
		poly->tpage = g_tex_tpage;

		addPrim(&render_ot()[z], poly);
		drawn++;
	}

	return drawn;
}
