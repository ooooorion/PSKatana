/*
 * PSKatana - asset archive implementation
 */

#include <stdint.h>
#include <string.h>
#include <psxgpu.h>

#include "asset.h"
#include "../ps1/cd.h"

/* 320 KB holds the stage mesh, its collision, its textures and the player's
 * mesh. This must be the same number as ARCHIVE_LIMIT in tools/pkat/build.py,
 * which refuses to write a bigger archive: a smaller buffer here made cd_load
 * return -2 on an archive the build considered fine. */
#define ARCHIVE_MAX (448 * 1024)
#define NAME_LEN    16

static uint32_t g_archive[ARCHIVE_MAX / 4];
static int      g_archive_size;
static int      g_count;
static int      g_data_start;

static const uint8_t *archive(void) {
	return (const uint8_t *)g_archive;
}

int asset_init(void) {
	int size;

	cd_init();
	size = cd_load("\\PSKATANA.PKA;1", g_archive, ARCHIVE_MAX);
	if (size <= 0)
		return size;

	if (memcmp(g_archive, "PKA1", 4) != 0)
		return -10;

	g_archive_size = size;
	g_count = (int)*(uint32_t *)(archive() + 4);
	g_data_start = (int)*(uint32_t *)(archive() + 8);

	if (g_count < 0 || g_count > 64)
		return -11;
	if (g_data_start < 12 || g_data_start > size)
		return -12;

	return 0;
}

int asset_count(void) {
	return g_count;
}

int asset_bytes_used(void) {
	return g_archive_size;
}

const char *asset_name(int index) {
	if (index < 0 || index >= g_count)
		return 0;
	return (const char *)(archive() + 12 + index * (NAME_LEN + 8));
}

const void *asset_get(const char *name, int *size) {
	int i;

	for (i = 0; i < g_count; i++) {
		const uint8_t *entry = archive() + 12 + i * (NAME_LEN + 8);
		const char    *entry_name = (const char *)entry;
		int            match = 1, k;

		for (k = 0; k < NAME_LEN; k++) {
			char a = entry_name[k];
			char b = name[k];

			if (a == 0 || b == 0) {
				if (a != b)
					match = 0;
				break;
			}
			if (a != b) {
				match = 0;
				break;
			}
		}
		if (!match)
			continue;

		{
			uint32_t offset = *(uint32_t *)(entry + NAME_LEN);
			uint32_t length = *(uint32_t *)(entry + NAME_LEN + 4);

			if (offset + length > (uint32_t)g_archive_size)
				return 0;
			if (size)
				*size = (int)length;
			return archive() + offset;
		}
	}

	return 0;
}

int asset_upload_tim(const void *tim, uint16_t *tpage, uint16_t *clut) {
	const uint32_t *p = (const uint32_t *)tim;
	TIM_IMAGE       info;

	/* Check the magic ourselves: GetTimInfo's return value is not documented as
	 * an error code and the SDK's own examples ignore it. */
	if ((p[0] & 0xffff) != 0x10)
		return -1;

	GetTimInfo(p, &info);

	/* 8-bit flag in the CLUT block header reports whether a CLUT exists. */
	if (info.caddr)
		LoadImage(info.crect, info.caddr);
	if (info.paddr)
		LoadImage(info.prect, info.paddr);

	if (tpage)
		*tpage = getTPage(info.mode & 3, 1, info.prect->x, info.prect->y);
	if (clut)
		*clut = getClut(info.crect->x, info.crect->y);

	return 0;
}
