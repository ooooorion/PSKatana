/*
 * PSKatana - mesh submission implementation
 */

#include <stdint.h>
#include <psxgpu.h>
#include <psxgte.h>
#include <inline_c.h>

#include "mesh.h"
#include "level.h"
#include "../ps1/render.h"
#include "../core/fixed.h"

/* Buckets the mesh is nudged toward the viewer before it goes into the ordering
 * table. The land is sorted as 64 unit chunks by triangle centroid, so the
 * sand under the player's feet and the player himself land in the same bucket
 * and, the stage being submitted after him, the sand paints over him. Eight
 * buckets is a couple of metres at these draw distances: enough to win that
 * tie, not enough to draw him through a hill that is really in front of him. */
#define OT_BIAS 8

int mesh_draw(const Mesh *m, const MATRIX *mv) {
	int i, emitted = 0;

	gte_SetRotMatrix(mv);
	gte_SetTransMatrix(mv);

	for (i = 0; i < m->tri_count; i++) {
		const MeshTri *t = &m->tris[i];
		uint16_t       tpage, clut;
		int            otz, z;

		gte_ldv3(&m->verts[t->v[0]], &m->verts[t->v[1]], &m->verts[t->v[2]]);
		gte_rtpt();

		/* TODO(m2): backface rejection with NCLIP once the model winding has
		 * been checked on hardware. Both faces are submitted for now and the
		 * ordering table sorts them, which cannot hide a model behind its own
		 * winding but costs fill rate. */

		/* Depth for the ordering table. */
		gte_avsz3();
		gte_stotz(&otz);
		z = (otz >> 3) - OT_BIAS;
		z = iclamp(z, 0, OT_LENGTH - 1);
		if (z <= 0)
			continue;            /* behind the eye: nothing to draw */

		/* A page index the .ptx did not keep falls back to a solid triangle
		 * rather than reading whatever VRAM happens to be at that offset. */
		if (t->page != MESH_FLAT_PAGE && level_page(t->page, &tpage, &clut)) {
			POLY_GT3 *poly = (POLY_GT3 *)render_alloc(sizeof(POLY_GT3));

			if (!poly)
				break;

			setPolyGT3(poly);
			gte_stsxy0(&poly->x0);
			gte_stsxy1(&poly->x1);
			gte_stsxy2(&poly->x2);

			setRGB0(poly, t->r, t->g, t->b);
			setRGB1(poly, t->r, t->g, t->b);
			setRGB2(poly, t->r, t->g, t->b);

			poly->u0 = t->u[0];
			poly->v0 = t->uv[0];
			poly->u1 = t->u[1];
			poly->v1 = t->uv[1];
			poly->u2 = t->u[2];
			poly->v2 = t->uv[2];
			poly->tpage = tpage;
			poly->clut  = clut;

			addPrim(&render_ot()[z], poly);
		} else {
			POLY_G3 *poly = (POLY_G3 *)render_alloc(sizeof(POLY_G3));

			if (!poly)
				break;

			setPolyG3(poly);
			gte_stsxy0(&poly->x0);
			gte_stsxy1(&poly->x1);
			gte_stsxy2(&poly->x2);

			setRGB0(poly, t->r, t->g, t->b);
			setRGB1(poly, t->r, t->g, t->b);
			setRGB2(poly, t->r, t->g, t->b);

			addPrim(&render_ot()[z], poly);
		}
		emitted++;
	}

	return emitted;
}

void mesh_add_box(SVECTOR *verts, MeshTri *tris, int *vert_count, int *tri_count,
                  int32_t cx, int32_t cy, int32_t cz,
                  int32_t sx, int32_t sy, int32_t sz,
                  uint8_t r, uint8_t g, uint8_t b) {
	/* Corner index bit 0 = +x, bit 1 = +y, bit 2 = +z. */
	static const int8_t corner[8][3] = {
		{ -1, -1, -1 }, { 1, -1, -1 }, { -1, 1, -1 }, { 1, 1, -1 },
		{ -1, -1, 1 },  { 1, -1, 1 },  { -1, 1, 1 },  { 1, 1, 1 }
	};
	/* Winding is counter-clockwise seen from outside each face. */
	static const uint8_t face[12][3] = {
		{ 0, 1, 2 }, { 1, 3, 2 },  /* -z */
		{ 5, 4, 7 }, { 4, 6, 7 },  /* +z */
		{ 4, 0, 6 }, { 0, 2, 6 },  /* -x */
		{ 1, 5, 3 }, { 5, 7, 3 },  /* +x */
		{ 4, 5, 0 }, { 5, 1, 0 },  /* -y */
		{ 2, 3, 6 }, { 3, 7, 6 }   /* +y */
	};
	int base = *vert_count;
	int i;

	for (i = 0; i < 8; i++) {
		verts[base + i].vx = (int16_t)(cx + corner[i][0] * sx);
		verts[base + i].vy = (int16_t)(cy + corner[i][1] * sy);
		verts[base + i].vz = (int16_t)(cz + corner[i][2] * sz);
		verts[base + i].pad = 0;
	}
	*vert_count += 8;

	for (i = 0; i < 12; i++) {
		MeshTri *t = &tris[*tri_count];

		t->v[0] = (uint16_t)(base + face[i][0]);
		t->v[1] = (uint16_t)(base + face[i][1]);
		t->v[2] = (uint16_t)(base + face[i][2]);
		t->r = r;
		t->g = g;
		t->b = b;
		t->flags = 0;
		t->u[0] = t->u[1] = t->u[2] = 0;
		t->uv[0] = t->uv[1] = t->uv[2] = 0;
		t->page = MESH_FLAT_PAGE;
		t->pad = 0;
		(*tri_count)++;
	}
}
