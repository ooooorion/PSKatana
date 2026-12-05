/*
 * PSKatana - mesh submission
 *
 * Geometry is object space SVECTORs plus a triangle list that is exactly a
 * .gmd triangle: three indices, a colour, three UVs and a texture page. Keeping
 * the in-memory struct byte-identical to the file means a converted mesh is
 * drawn straight out of the archive buffer, with no copy and no conversion.
 *
 * A triangle whose page is MESH_FLAT_PAGE carries no texture and draws with its
 * own colour -- that is the placeholder player and anything else the converter
 * decided cost more in VRAM than it was worth.
 */

#pragma once

#include <stdint.h>
#include <psxgte.h>

/* No texture: draw a solid triangle in r/g/b. */
#define MESH_FLAT_PAGE 0xFFFFu

typedef struct {
	uint16_t v[3];
	uint8_t  r, g, b;
	uint8_t  flags;
	uint8_t  u[3];       /* texel x per corner */
	uint8_t  uv[3];      /* texel y per corner */
	uint16_t page;       /* index into the stage's .ptx page table */
	uint16_t pad;
} MeshTri;

typedef struct {
	const SVECTOR  *verts;
	int             vert_count;
	const MeshTri  *tris;
	int             tri_count;
} Mesh;

/* Submit every triangle, sorted into the ordering table by GTE depth.
 * `mv` is the already composed view * object matrix. Returns the number of
 * triangles actually emitted (the packet arena may run out). */
int mesh_draw(const Mesh *m, const MATRIX *mv);

/* Build one axis-aligned box into a vertex/triangle array pair, advancing the
 * counters. Used to assemble the placeholder player model. */
void mesh_add_box(SVECTOR *verts, MeshTri *tris, int *vert_count, int *tri_count,
                  int32_t cx, int32_t cy, int32_t cz,
                  int32_t sx, int32_t sy, int32_t sz,
                  uint8_t r, uint8_t g, uint8_t b);
