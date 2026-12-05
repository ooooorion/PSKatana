/*
 * PSKatana - CD file loading
 *
 * Wraps PSn00bSDK's ISO9660 driver: find the file, read it in one go, wait for
 * the drive. Stage loads are one read each, so there is nothing to schedule.
 */

#pragma once

#include <stdint.h>

int cd_init(void);

/* Load `name` (e.g. "\\PSKATANA.PKA;1") into `buf`, up to `max` bytes.
 * Returns the file size, or a negative value on error. */
int cd_load(const char *name, void *buf, int max);
