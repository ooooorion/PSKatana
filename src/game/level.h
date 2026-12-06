/*
 * PSKatana - stage
 *
 * Draws the converted stage mesh and hands its collision to the collide
 * module. The geometry comes from a .gmd on the disc, produced by
 * tools/pkat: nothing about the stage is authored in C.
 */

#pragma once

#include <stdint.h>
#include <psxgte.h>

/* Load the archive and bind the stage. Returns 0 on success, or a negative
 * error code which main() reports on screen. */
int level_load(void);

/* Submit the visible part of the stage. `eye` is the camera in act units, which
 * every vertex is shifted by and scaled from into render space (see render.h);
 * (px, pz) are the player's, for the far plane. Returns triangles emitted. */
int level_draw(const MATRIX *view, const VECTOR *eye, int32_t px, int32_t pz);

int level_triangle_count(void);
int level_texture_ok(void);

/* The GPU addressing for page `index` of the stage's .ptx. Returns 0 when the
 * index is past the pages the file holds, which is how a mesh that names a
 * page the budget dropped falls back to a solid triangle. */
int level_page(int index, uint16_t *tpage, uint16_t *clut);
