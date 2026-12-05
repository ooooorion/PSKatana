/*
 * PSKatana - player
 */

#pragma once

#include <stdint.h>
#include <psxgte.h>

typedef struct {
	VECTOR  pos;      /* world position, 20.12 fixed */
	VECTOR  vel;      /* units per frame */
	int32_t yaw;      /* facing, 0..255 */
	int32_t grounded;
	int32_t anim;     /* run cycle phase */
	int32_t jump_hold;
} Player;

void player_init(Player *p, int32_t x, int32_t z);
void player_update(Player *p, uint16_t buttons, int32_t cam_yaw);
int  player_draw(const Player *p, const MATRIX *view);
