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

/* Submit the visible part of the stage. Returns triangles emitted. */
int level_draw(const MATRIX *view, int32_t px, int32_t pz);

int level_triangle_count(void);
int level_texture_ok(void);
