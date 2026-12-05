/*
 * PSKatana - entry point
 *
 * M1/M2/M3 target build: a stage whose geometry, collision and texture are all
 * converted assets loaded from the disc, driven by a controller ported from
 * Sonic Adventure's own player step.
 */

#include <stdint.h>
#include <stdio.h>
#include <psxgpu.h>
#include <psxgte.h>
#include <psxpad.h>
#include <inline_c.h>

#include "ps1/render.h"
#include "ps1/pad.h"
#include "ps1/cd.h"
#include "core/fixed.h"
#include "game/asset.h"
#include "game/level.h"
#include "game/collide.h"
#include "game/player.h"
#include "game/camera.h"

static Player g_player;
static Camera g_cam;
static MATRIX g_view;
static char   g_hud[4][64];
static int    g_boot_error;

static void format_hud(int tris) {
	int32_t speed = g_player.vel.vx >> FP_SHIFT;

	sprintf(g_hud[0], "PSKATANA  M3  STAGE FROM DISC");

	if (g_boot_error) {
		sprintf(g_hud[1], "BOOT ERROR %d", g_boot_error);
		sprintf(g_hud[2], "ASSETS %d BYTES %d", asset_count(), asset_bytes_used());
		g_hud[3][0] = 0;
		return;
	}

	(void)speed;
	sprintf(g_hud[1], "%s TRIS %d/%d", player_state_name(&g_player), tris,
	        level_triangle_count());
	sprintf(g_hud[2], "POS %d %d %d", g_player.pos.vx, g_player.pos.vy, g_player.pos.vz);
	sprintf(g_hud[3], "STAGE %dB SONIC %d BALL %d", asset_bytes_used(),
	        player_model_count(), player_ball_count());
}

static void draw_hud(void) {
	int i;

	for (i = 0; i < 4; i++) {
		if (g_hud[i][0])
			render_text(8, 8 + i * 10, 0, g_hud[i]);
	}
}

int main(void) {
	int tris;

	render_init(24, 48, 84);
	pad_init();

	g_boot_error = asset_init();
	if (!g_boot_error)
		g_boot_error = level_load();
	if (!g_boot_error)
		player_model_load();

	if (!g_boot_error) {
		player_init(&g_player, 0, 0);
		camera_init(&g_cam);
	} else {
		g_player.pos.vx = 0;
		g_player.pos.vy = 0;
		g_player.pos.vz = 0;
		g_player.yaw = 0;
		g_player.state = PLAYER_STAND;
		camera_init(&g_cam);
	}

	for (;;) {
		uint16_t buttons = pad_read();

		player_update(&g_player, buttons, g_cam.yaw);
		camera_update(&g_cam, &g_player, buttons);

		mtx_view(&g_view, &g_cam.pos, g_cam.yaw, g_cam.pitch);

		render_frame_begin();

		/* Sonic goes in first so his mesh always fits the frame's packet arena;
		 * the stage draws until the arena is nearly full. Both are sorted into
		 * the ordering table by depth, so the order they are submitted in has no
		 * effect on what is visible. Submitting the stage first let it fill the
		 * arena, which silently dropped the player and overflowed the HUD. */
		tris = 0;
		tris += player_draw(&g_player, &g_view);
		if (!g_boot_error)
			tris += level_draw(&g_view, g_player.pos.vx, g_player.pos.vz);

		format_hud(tris);
		draw_hud();

		render_frame_end();
	}

	return 0;
}
