/*
 * PSKatana - asset archive
 *
 * One .pka on the disc, read once into a resident buffer. Lookups are a scan
 * over a small table, so there is no allocator and no fragmentation to reason
 * about -- which matters when the whole machine has 2 MB.
 */

#pragma once

#include <stdint.h>

/* Loads \PSKATANA.PKA from the disc. Returns 0 on success. */
int asset_init(void);

/* Pointer to a packed asset, or NULL. `size` may be NULL. */
const void *asset_get(const char *name, int *size);

/* Upload a TIM to VRAM and return the primitive tpage/clut values for it.
 * Returns 0 on success. */
int asset_upload_tim(const void *tim, uint16_t *tpage, uint16_t *clut);

int asset_count(void);
const char *asset_name(int index);
int asset_bytes_used(void);
