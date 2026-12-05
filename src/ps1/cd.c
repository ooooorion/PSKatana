/*
 * PSKatana - CD file loading implementation
 */

#include <stddef.h>
#include <stdint.h>
#include <psxcd.h>

#include "cd.h"

/* A read that fails is almost always transient (the drive has not finished a
 * seek, or a sector came back with a bad EDC), so retry before giving up. */
#define CD_TRIES 4

int cd_last_status;
int cd_last_error;

int cd_init(void) {
	return CdInit();
}

int cd_load(const char *name, void *buf, int max) {
	CdlFILE  file;
	uint8_t  status;
	int      sectors, size, tries, pending;

	cd_last_status = 0;
	cd_last_error = 0;

	if (!CdSearchFile(&file, name))
		return -1;

	size = (int)file.size;
	if (size <= 0)
		return -1;

	/* The drive reads whole sectors, so the buffer must hold the rounded-up
	 * size, not the file size: a file one byte over a sector boundary would
	 * otherwise overrun it by up to 2 047 bytes. */
	sectors = (size + 2047) / 2048;
	if (sectors * 2048 > max)
		return -2;

	for (tries = 0; tries < CD_TRIES; tries++) {
		/* CdSearchFile only reports where the file is; the drive must be
		 * pointed at it before a read means anything. Without this the read
		 * succeeds at whatever sector the drive already sat on, which is how
		 * a perfectly good archive turned into "bad magic" at boot. */
		if (!CdControl(CdlSetloc, &file.pos, NULL))
			continue;

		status = 0;
		if (CdRead(sectors, (uint32_t *)buf, CdlModeSpeed) < 0)
			continue;

		pending = CdReadSync(0, &status);
		cd_last_status = status;

		if (pending == 0)
			return size;

		cd_last_error = pending;
	}

	return -4;
}
