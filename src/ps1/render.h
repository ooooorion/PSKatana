/*
 * PSKatana - PS1 renderer
 *
 * Double buffered 320x240 display with a reverse cleared ordering table and a
 * per-buffer packet arena. Primitives are allocated forward and sorted into the
 * OT by their GTE depth, so gameplay code never waits for the GPU.
 */

#pragma once

#include <stddef.h>
#include <stdint.h>
#include <psxgpu.h>

#define SCREEN_XRES 320
#define SCREEN_YRES 240

/* Depth granularity. 512 buckets is enough to separate the player from the
 * terrain without spending RAM: the OT is 2 KB per buffer. */
#define OT_LENGTH 512

/* Packet arena per buffer. Two of these is 96 KB of the 2 MB budget. */
#define PACKET_LENGTH 49152

/* 4-bit 64x64 ground texture and its 16 entry CLUT. Placed clear of both
 * framebuffers (which live at x 0..319) and of the debug font at (960, 0). */
#define TEX_VRAM_X 640
#define TEX_VRAM_Y 0
#define CLUT_VRAM_X 640
#define CLUT_VRAM_Y 480

typedef struct {
	DISPENV  disp;
	DRAWENV  draw;
	uint32_t ot[OT_LENGTH];
	uint8_t  packet[PACKET_LENGTH];
} RenderBuffer;

typedef struct {
	RenderBuffer buffers[2];
	uint8_t     *next;
	int          active;
	int          tris;
} RenderContext;

extern RenderContext g_rc;
extern uint16_t      g_tex_tpage;
extern uint16_t      g_tex_clut;

void render_init(int r, int g, int b);
void render_frame_begin(void);
void render_frame_end(void);

/* Arena allocation. Returns NULL when the frame's packet buffer is full; the
 * caller must skip the primitive rather than overflow it. */
void *render_alloc(size_t size);

/* Insert an already filled primitive at depth index z (0 = nearest). */
void render_add(int z, void *prim);

uint32_t *render_ot(void);
void      render_text(int x, int y, int z, const char *text);
void      render_count_tri(int n);
