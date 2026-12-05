/*
 * PSKatana - terrain
 *
 * The demo world is an analytic height field sampled into a grid that follows
 * the player, snapped to cell boundaries so it never visibly slides. A real
 * stage replaces this with the quantised PVL collision from
 * docs/ASSET_PIPELINE.md; the interface (world_height) stays the same so the
 * player code does not change when that lands.
 */

#pragma once

#include <stdint.h>
#include <psxgte.h>

void    world_init(void);
int32_t world_height(int32_t x, int32_t z);

/* Submit the grid around (px, pz) through the view matrix. Returns triangles
 * emitted. */
int world_draw(const MATRIX *view, int32_t px, int32_t pz);
