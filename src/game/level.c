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
	uint16_t page;
	uint16_t pad;
} GmdTri;

/* One page out of the .ptx: where its texels and its CLUT are in VRAM, and
 * what the GPU needs to address them. See tools/pkat/atlas.py for the layout
 * and why every page starts at a 64 halfword boundary. */
typedef struct {
	uint16_t vx, vy, cx, cy, w, h;
	uint32_t data, clut;
} PtxPage;

#define MAX_PAGES 88

static uint16_t g_page_tpage[MAX_PAGES];
static uint16_t g_page_clut[MAX_PAGES];
static int      g_page_count;

/* Draw distance, in the act's own units. This is the clip distance the land
 * table gives (2 000), which is what the Dreamcast build drew at and about
 * 150 m at the act's 7.4 cm unit; 5 000 units pulled in the whole 8 100 unit
 * strip at once and cost the frame for scenery that had already fogged out. */
#define FAR_PLANE 2000

/* Room the HUD's four lines need after the land. The mesh is stored
 * nearest-chunk-first, so the arena filling up drops the furthest chunks
 * first, which is the cull that keeps this stage to one frame. */
#define HUD_RESERVE 8192
#define FAR_SQ    (FAR_PLANE * FAR_PLANE)

/* View-space z of a world point, in render units (see ps1/render.h). */
static int32_t render_z(const MATRIX *view, const VECTOR *eye,
                        int32_t x, int32_t y, int32_t z) {
	int32_t rx = (x - eye->vx) * RENDER_SCALE;
	int32_t ry = (y - eye->vy) * RENDER_SCALE;
	int32_t rz = (z - eye->vz) * RENDER_SCALE;

	return ((int32_t)view->m[2][0] * rx + (int32_t)view->m[2][1] * ry +
	        (int32_t)view->m[2][2] * rz) >> FP_SHIFT;
}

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

int level_page(int index, uint16_t *tpage, uint16_t *clut) {
	if (index < 0 || index >= g_page_count)
		return 0;
	*tpage = g_page_tpage[index];
	*clut  = g_page_clut[index];
	return 1;
}

/* Upload the stage's texture pages. A converted stage brings a .ptx with one
 * page per texture it uses; the generated test level has a single TIM. */
static int level_textures(void) {
	const uint8_t *ptx;
	int            size = 0, i;

	ptx = (const uint8_t *)asset_get("LAND.PTX", &size);
	if (ptx && size > 8 && ptx[0] == 'P' && ptx[1] == 'T' && ptx[2] == 'X' &&
	    ptx[3] == '2') {
		const uint8_t *base;
		int            count = ptx[4] | (ptx[5] << 8);
		int            repeat = ptx[6] | (ptx[7] << 8);

		if (count <= 0 || count > MAX_PAGES)
			return -1;
		if (repeat < 1 || repeat > 4)
			repeat = 1;
		if (8 + count * (int)sizeof(PtxPage) > size)
			return -1;

		base = ptx + 8 + count * sizeof(PtxPage);
		for (i = 0; i < count; i++) {
			const PtxPage *page = (const PtxPage *)(ptx + 8) + i;
			RECT           rect, crect;
			int            tx, ty;

			if ((const uint8_t *)page + sizeof(PtxPage) > base)
				return -1;
			if ((uint32_t)(base - ptx) + page->data + (uint32_t)page->w * page->h / 2 > (uint32_t)size)
				return -1;
			if ((int)page->vy + repeat * (int)page->h > 512)
				return -1;

			setRECT(&crect, page->cx, page->cy, 16, 1);
			LoadImage(&crect, (uint32_t *)(base + page->clut));
			/* The archive holds one tile; the page repeats it `repeat` times
			 * both ways so a polygon's 8-bit u,v can address several repeats
			 * of the texture (see tools/pkat/atlas.py). Image width is in VRAM
			 * halfwords: four 4-bit texels share one. */
			for (ty = 0; ty < repeat; ty++) {
				for (tx = 0; tx < repeat; tx++) {
					setRECT(&rect, page->vx + tx * (page->w / 4),
					        page->vy + ty * page->h, page->w / 4, page->h);
					LoadImage(&rect, (uint32_t *)(base + page->data));
				}
			}

			g_page_tpage[i] = getTPage(0, 1, page->vx, page->vy);
			g_page_clut[i] = getClut(page->cx, page->cy);
		}
		g_page_count = count;
		/* The uploads go through the DMA channel; the first frame must not
		 * draw from VRAM before they land. */
		DrawSync(0);
		return count;
	}

	{
		const void *tim = asset_get("GROUND.TIM", &size);

		if (!tim)
			return -1;
		if (asset_upload_tim(tim, &g_tex_tpage, &g_tex_clut) != 0)
			return -1;
		g_page_tpage[0] = g_tex_tpage;
		g_page_clut[0] = g_tex_clut;
		g_page_count = 1;
	}
	return 1;
}

int level_load(void) {
	int         gmd_size = 0, col_size = 0;
	const void *gmd, *col;
	const uint8_t *p;

	gmd = asset_get("LEVEL.GMD", &gmd_size);
	col = asset_get("LEVEL.COL", &col_size);

	if (!gmd || gmd_size < 12 || col == 0)
		return -20;

	p = (const uint8_t *)gmd;
	if (p[0] != 'G' || p[1] != 'M' || p[2] != 'D' || p[3] != '2')
		return -21;

	g_tri_count = (int)*(const uint32_t *)(p + 8);
	g_verts = (const GmdVert *)(p + 12);
	g_tris  = (const GmdTri *)(p + 12 + (int)*(const uint32_t *)(p + 4) * (int)sizeof(GmdVert));

	if (collide_load(col) != 0)
		return -22;

	g_texture_ok = (level_textures() > 0);
	if (!g_texture_ok)
		return -23;

	return 0;
}

int level_draw(const MATRIX *view, const VECTOR *eye, int32_t px, int32_t pz) {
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
		int32_t  t255, shade;
		POLY_GT3 *poly;
		SVECTOR  sv0, sv1, sv2;
		int      otz, z;

		if (dist2 > FAR_SQ)
			continue;
		if (render_free() < HUD_RESERVE)
			break;

		/* View-space Z of the centroid, as RTPT would compute it: the rotation
		 * row is Q12 and has to come back down before the translation is added.
		 * Without that shift the two scales mixed and the test meant nothing,
		 * so triangles behind the camera went to the GTE anyway.
		 *
		 * The products are 32-bit on purpose. fp_mul promotes to 64 bits, and
		 * three of those per candidate was most of the land draw's cost; a
		 * matrix entry is at most 4096 and a coordinate at most 8 245 in this
		 * act, so the largest product here is 33.8 million and 32 bits hold
		 * it with room to spare. */
		/* Every vertex has to be past the GTE's own limit, not just the
		 * centroid: one vertex behind the eye makes the divide blow up and the
		 * triangle smear across the frame, which is exactly what a 64 unit land
		 * chunk at arm's length does. There is no clipper on this path, so a
		 * triangle that straddles the limit is dropped and leaves its hole. */
		{
			int32_t z0 = render_z(view, eye, v0->x, v0->y, v0->z);
			int32_t z1 = render_z(view, eye, v1->x, v1->y, v1->z);
			int32_t z2 = render_z(view, eye, v2->x, v2->y, v2->z);

			if (z0 < RENDER_H / 2 || z1 < RENDER_H / 2 || z2 < RENDER_H / 2)
				continue;
		}

		/* Act units to render space: shift to the eye, then scale (see
		 * render.h for why the GTE needs the near field pushed out). The far
		 * plane above has already culled to 2 000 act units, so 2 000 times
		 * RENDER_SCALE still fits the SVECTOR's int16. */
		sv0.vx = (int16_t)(((int32_t)v0->x - eye->vx) * RENDER_SCALE);
		sv0.vy = (int16_t)(((int32_t)v0->y - eye->vy) * RENDER_SCALE);
		sv0.vz = (int16_t)(((int32_t)v0->z - eye->vz) * RENDER_SCALE);
		sv0.pad = 0;
		sv1.vx = (int16_t)(((int32_t)v1->x - eye->vx) * RENDER_SCALE);
		sv1.vy = (int16_t)(((int32_t)v1->y - eye->vy) * RENDER_SCALE);
		sv1.vz = (int16_t)(((int32_t)v1->z - eye->vz) * RENDER_SCALE);
		sv1.pad = 0;
		sv2.vx = (int16_t)(((int32_t)v2->x - eye->vx) * RENDER_SCALE);
		sv2.vy = (int16_t)(((int32_t)v2->y - eye->vy) * RENDER_SCALE);
		sv2.vz = (int16_t)(((int32_t)v2->z - eye->vz) * RENDER_SCALE);
		sv2.pad = 0;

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
		 * the near field keeps its colour. This is a 32-bit divide by a
		 * constant; writing it as `((int64_t)dist2 << 8) / FAR_SQ` made the
		 * compiler emit a call to libgcc's __divdi3 for every drawn triangle,
		 * which alone held the frame to 12 fps. 256/FAR_SQ, rounded down, is
		 * the same curve to within one 256th of its range. */
		t255 = dist2 / (FAR_SQ / 256);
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
		/* Each triangle names its own page; the PS1 carries tpage and clut in
		 * every polygon packet, so switching between them costs nothing and
		 * the land keeps 22 pages of the disc's own art. */
		if (t->page < g_page_count) {
			poly->tpage = g_page_tpage[t->page];
			poly->clut  = g_page_clut[t->page];
		} else {
			poly->tpage = g_page_tpage[0];
			poly->clut  = g_page_clut[0];
		}

		addPrim(&render_ot()[z], poly);
		drawn++;
	}

	return drawn;
}
