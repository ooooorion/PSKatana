/*
 * PSKatana - CD file loading implementation
 */

#include <stddef.h>
#include <stdint.h>
#include <psxcd.h>

#include "cd.h"

int cd_init(void) {
	return CdInit();
}

int cd_load(const char *name, void *buf, int max) {
	CdlFILE  file;
	int      sectors, size;

	if (!CdSearchFile(&file, name))
		return -1;

	size = (int)file.size;
	if (size > max)
		return -2;

	sectors = (size + 2047) / 2048;

	if (CdRead(sectors, (uint32_t *)buf, CdlModeSpeed) < 0)
		return -3;

	/* 0 waits for the whole read to finish rather than one sector. */
	while (CdReadSync(0, NULL) > 0)
		;

	return size;
}
