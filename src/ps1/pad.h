/*
 * PSKatana - controller input
 *
 * Uses the BIOS pad driver through PsxAPI's InitPAD/StartPAD, which is 50/60 Hz
 * polling at the vblank rate. Sufficient for now; the high speed SPI driver the
 * SDK ships as an example replaces this once the game needs more frequency.
 */

#pragma once

#include <stdint.h>

void     pad_init(void);
uint16_t pad_read(void);
