/*
 * PSKatana - chase camera
 */

#pragma once

#include <stdint.h>
#include <psxgte.h>

#include "player.h"

typedef struct {
	VECTOR pos;
	int32_t yaw;
	int32_t pitch;
} Camera;

void camera_init(Camera *c);
void camera_update(Camera *c, const Player *p, uint16_t buttons);
