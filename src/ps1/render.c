/*
 * PSKatana - PS1 renderer implementation
 */

#include <stddef.h>
#include <stdint.h>
#include <psxgpu.h>
#include <psxgte.h>
#include <inline_c.h>

#include "render.h"

RenderContext g_rc;
uint16_t      g_tex_tpage;
uint16_t      g_tex_clut;

/* A 64x64 4-bit page is 2048 bytes; the CLUT is 16 BGR555 entries. */
static uint32_t g_tex_data[512];
static uint32_t g_tex_clut_data[8];

/* ------------------------------------------------------------------------- */

static void upload_ground_texture(void) {
	uint8_t *texel = (uint8_t *)g_tex_data;
	uint16_t *clut = (uint16_t *)g_tex_clut_data;
	int x, y, i;

	/* Palette: a grey ramp. Keeping the texture achromatic means the terrain's
	 * per-vertex colour (sand vs grass) modulates it instead of fighting it. */
	for (i = 0; i < 16; i++) {
		int v = 60 + i * 8;

		if (v > 255)
			v = 255;
		clut[i] = (uint16_t)((v >> 3) | ((v >> 3) << 5) | ((v >> 3) << 10));
		if (i == 0)
			clut[i] = 0; /* index 0 transparent by convention; unused here */

		if (i > 0)
			clut[i] = (uint16_t)((v >> 3) | ((v >> 3) << 5) | ((v >> 3) << 10));
	}

	/* Two texels per byte, low nibble is the left texel. */
	for (y = 0; y < 64; y++) {
		for (x = 0; x < 64; x += 2) {
			int a = 8 + (((x * 3 + y * 5 + ((x ^ y) >> 2)) & 7) - 4);
			int b = 8 + ((((x + 1) * 3 + y * 5 + (((x + 1) ^ y) >> 2)) & 7) - 4);

			if (a < 1) a = 1;
			if (b < 1) b = 1;
			texel[(y * 64 + x) >> 1] = (uint8_t)((a & 0x0f) | ((b & 0x0f) << 4));
		}
	}

	LoadImage(&(RECT){ TEX_VRAM_X, TEX_VRAM_Y, 64, 64 }, g_tex_data);
	LoadImage(&(RECT){ CLUT_VRAM_X, CLUT_VRAM_Y, 16, 1 }, g_tex_clut_data);

	/* Mode 0 == 4 bits per texel. */
	g_tex_tpage = getTPage(0, 1, TEX_VRAM_X, TEX_VRAM_Y);
	g_tex_clut  = getClut(CLUT_VRAM_X, CLUT_VRAM_Y);
}

/* ------------------------------------------------------------------------- */

void render_init(int r, int g, int b) {
	RenderBuffer *b0 = &g_rc.buffers[0];
	RenderBuffer *b1 = &g_rc.buffers[1];

	ResetGraph(0);

	SetDefDispEnv(&b0->disp, 0, 0, SCREEN_XRES, SCREEN_YRES);
	SetDefDrawEnv(&b0->draw, 0, 0, SCREEN_XRES, SCREEN_YRES);
	setRGB0(&b0->draw, r, g, b);
	b0->draw.isbg = 1;
	b0->draw.dtd  = 1;

	SetDefDispEnv(&b1->disp, 0, SCREEN_YRES, SCREEN_XRES, SCREEN_YRES);
	SetDefDrawEnv(&b1->draw, 0, SCREEN_YRES, SCREEN_XRES, SCREEN_YRES);
	setRGB0(&b1->draw, r, g, b);
	b1->draw.isbg = 1;
	b1->draw.dtd  = 1;

	PutDrawEnv(&b0->draw);

	g_rc.active = 0;
	g_rc.next   = b0->packet;
	g_rc.tris   = 0;

	ClearOTagR(b0->ot, OT_LENGTH);
	ClearOTagR(b1->ot, OT_LENGTH);

	FntLoad(960, 0);

	InitGeom();
	gte_SetGeomOffset(SCREEN_XRES / 2, SCREEN_YRES / 2);
	/* Screen distance: 320 gives roughly a 53 degree horizontal field of view,
	 * close to the Dreamcast build's default camera. */
	gte_SetGeomScreen(320);
	/* No GTE lighting pass: stage colour is baked at conversion time and
	 * modulated by the texture, which is what the shape of the port needs. */

	upload_ground_texture();

	SetDispMask(1);
}

uint32_t *render_ot(void) {
	return g_rc.buffers[g_rc.active].ot;
}

void render_frame_begin(void) {
	RenderBuffer *buf = &g_rc.buffers[g_rc.active];

	g_rc.next = buf->packet;
	g_rc.tris = 0;
	ClearOTagR(buf->ot, OT_LENGTH);
}

void render_frame_end(void) {
	RenderBuffer *draw = &g_rc.buffers[g_rc.active];
	RenderBuffer *disp = &g_rc.buffers[g_rc.active ^ 1];

	/* Wait for the GPU to finish the previous list, then start rendering the
	 * one just built while the *other* framebuffer stays on screen. Drawing
	 * into the visible buffer would tear, so the display deliberately lags one
	 * frame behind. */
	DrawSync(0);
	VSync(0);

	PutDispEnv(&disp->disp);
	DrawOTagEnv(&draw->ot[OT_LENGTH - 1], &draw->draw);

	g_rc.active ^= 1;
	g_rc.next = g_rc.buffers[g_rc.active].packet;
}

void *render_alloc(size_t size) {
	RenderBuffer *buf = &g_rc.buffers[g_rc.active];
	uint8_t      *start = g_rc.next;
	size_t        aligned = (size + 3) & ~(size_t)3;

	if ((start + aligned) > (buf->packet + PACKET_LENGTH))
		return NULL;

	/* Keep the primitive 4-byte aligned for the GPU's DMA. */
	g_rc.next = start + aligned;
	return start;
}

void render_add(int z, void *prim) {
	uint32_t *ot = render_ot();

	if (z < 0) z = 0;
	if (z > OT_LENGTH - 1) z = OT_LENGTH - 1;
	addPrim(&ot[z], prim);
}

void render_text(int x, int y, int z, const char *text) {
	uint32_t *ot = render_ot();

	g_rc.next = (uint8_t *)FntSort(&ot[z < 0 ? 0 : (z > OT_LENGTH - 1 ? OT_LENGTH - 1 : z)],
	                               g_rc.next, x, y, text);
}

void render_count_tri(int n) {
	g_rc.tris += n;
}
