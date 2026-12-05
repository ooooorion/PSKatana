/*
 * PSKatana - mesh submission
 *
 * Geometry is object space SVECTORs plus a flat triangle list with a colour per
 * face. This is the shape converted stage and character data will take: no
 * per-vertex normals, no lighting pass at runtime, colour baked at conversion
 * time.
 */

#pragma once

#include <stdint.h>
#include <psxgte.h>

typedef struct {
	uint16_t v[3];
	uint8_t  r, g, b;
	uint8_t  pad;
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
