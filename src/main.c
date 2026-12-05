/*
 * PSKatana - entry point
 *
 * M1/M2 target build: the engine skeleton of the port. It boots from a disc,
 * renders a GTE lit and textured world through an ordering table, drives a
 * camera and a player controller on PS1 budgets, and reports what it costs.
 */

#include <stdint.h>
#include <stdio.h>
#include <psxgpu.h>
#include <psxgte.h>
#include <psxpad.h>
#include <inline_c.h>

#include "ps1/render.h"
#include "ps1/pad.h"
#include "core/fixed.h"
#include "game/world.h"
#include "game/player.h"
#include "game/camera.h"

static Player g_player;
static Camera g_cam;
static MATRIX g_view;
static char   g_hud[2][64];

/* Frames counter, only used to alternate the HUD line so a stale value is
 * never misread as a current one. */
static int g_frame;

static void update_hud(int tris) {
	/* Positions are 20.12; print them in whole world units. */
	int px = g_player.pos.vx / FP_ONE;
	int py = g_player.pos.vy / FP_ONE;
	int pz = g_player.pos.vz / FP_ONE;

	sprintf(g_hud[0], "PSKATANA  PS1 TARGET BUILD");
	(void)py;
	sprintf(g_hud[1], "TRIS %d  POS %d %d  SPD %d", tris, px, pz,
	        isqrt32(g_player.vel.vx * g_player.vel.vx +
	                g_player.vel.vz * g_player.vel.vz) / 16);
}

int main(void) {
	int tris;

	render_init(24, 48, 84);
	pad_init();
	world_init();
	player_init(&g_player, 0, 0);
	camera_init(&g_cam);

	for (;;) {
		uint16_t buttons = pad_read();

		player_update(&g_player, buttons, g_cam.yaw);
		camera_update(&g_cam, &g_player, buttons);

		mtx_view(&g_view, &g_cam.pos, g_cam.yaw, g_cam.pitch);

		render_frame_begin();

		tris = world_draw(&g_view, g_player.pos.vx, g_player.pos.vz);
		tris += player_draw(&g_player, &g_view);

		update_hud(tris);
		render_text(8, 8, 0, g_hud[0]);
		render_text(8, 18, 0, g_hud[1]);

		render_frame_end();

		g_frame++;
	}

	return 0;
}
