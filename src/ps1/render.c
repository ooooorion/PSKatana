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

/* Set when a TIM is uploaded; the stage renderer reads these. */
uint16_t g_tex_tpage;
uint16_t g_tex_clut;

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
	gte_SetGeomScreen(RENDER_H);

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

size_t render_free(void) {
	RenderBuffer *buf = &g_rc.buffers[g_rc.active];
	ptrdiff_t     used = g_rc.next - buf->packet;

	if (used < 0 || used >= (ptrdiff_t)PACKET_LENGTH)
		return 0;
	return (size_t)PACKET_LENGTH - (size_t)used;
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
	uint32_t  *ot = render_ot();
	size_t     glyphs;

	/* One SPRT per character, plus the glyph buffer FntSort trims. There is no
	 * room check inside FntSort: without this, a full arena turns a HUD line
	 * into an overwrite of whatever follows the packet buffer. */
	for (glyphs = 0; text[glyphs]; glyphs++) {}
	if (render_free() < glyphs * 32 + 64)
		return;

	g_rc.next = (uint8_t *)FntSort(&ot[z < 0 ? 0 : (z > OT_LENGTH - 1 ? OT_LENGTH - 1 : z)],
	                               g_rc.next, x, y, text);
}

void render_count_tri(int n) {
	g_rc.tris += n;
}
