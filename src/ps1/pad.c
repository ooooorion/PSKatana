/*
 * PSKatana - controller input implementation
 */

#include <stdint.h>
#include <psxapi.h>
#include <psxpad.h>

#include "pad.h"

/* BIOS pad buffers: status, type id, then the button bits (active low). */
static uint8_t pad_buf[2][34];

void pad_init(void) {
	InitPAD(pad_buf[0], 34, pad_buf[1], 34);
	StartPAD();
	ChangeClearPAD(0);
}

uint16_t pad_read(void) {
	uint16_t raw = *(volatile uint16_t *)&pad_buf[0][2];

	/* Active-low on the wire, active-high to the game, matching PAD_* bits. */
	return (uint16_t)~raw;
}
