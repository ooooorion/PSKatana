# PSKatana

Bringing *Sonic Adventure* (Dreamcast, 1998) to the PlayStation.

The reference implementation is the matching decompilation of the Japanese
Dreamcast release ([reshaped/sonic-adventure](https://github.com/reshaped/sonic-adventure)),
which rebuilds 247 binaries — 5.8 MB of SH-4 code — from C. PSKatana does not
attempt to run that code as-is: the Dreamcast and the PlayStation are four
hardware generations of philosophy apart (see [docs/HARDWARE.md](docs/HARDWARE.md)).
Instead PSKatana takes the decompilation's *game logic* — its task system,
player state machine, collision rules and level data — and rebuilds the
*engine layer* underneath it for a 33 MHz MIPS R3000A with 2 MB of RAM.

What that means in practice, and the order it happens in, is in
[docs/PORT_PLAN.md](docs/PORT_PLAN.md).

## Status

| Milestone | State |
|---|---|
| M0 — PS1 toolchain, build, bootable disc image | **done** — builds a bootable `.bin`/`.cue` |
| M1 — PS1 renderer (GTE, OT, textured + lit polys, camera) | **done** — `src/ps1`, `src/game` |
| M2 — Player controller and collision on PS1 budgets | in progress — movement, jump, ground snap |
| M3 — Disc asset conversion pipeline (models/textures/PVL) | not started — design in [docs/ASSET_PIPELINE.md](docs/ASSET_PIPELINE.md) |
| M4 — One playable level end to end (Emerald Coast) | not started |
| M5 — Audio, menus, save blocks | not started |

The current build boots a PS1-native tech demo: a seamless procedurally
generated beach terrain streamed from an analytic height field, a low-poly
player rendered through the GTE, a chase camera and a HUD. It is the engine
skeleton the port is built on, not a piece of the game.

## Building

Requirements: Windows, CMake 3.21+, Ninja, and PSn00bSDK 0.24 (a prebuilt
Windows package including `mipsel-none-elf-gcc` is used here).

```sh
# 1. Fetch the SDK/toolchain into tools/ (not committed, ~72 MB)
curl -L -o sdk.zip https://github.com/Lameguy64/PSn00bSDK/releases/download/v0.24/PSn00bSDK-0.24-win32.zip
unzip sdk.zip -d tools && mv tools/PSn00bSDK-0.24-win32 tools/psn00bsdk

# 2. Build the game + bootable disc image
./build.sh
```

`build.sh` configures with PSn00bSDK's CMake toolchain file and produces:

- `build/pskatana.exe` — raw PS-X EXE, bootable on its own
- `build/pskatana.bin` + `build/pskatana.cue` — bootable disc image

Open `pskatana.cue` (not the `.bin`) in DuckStation with any US/Canada BIOS
(`SCPH5501`/`SCPH7001`), or paste the `.exe` into DuckStation's Start File dialog.

## Controls

| Input | Action |
|---|---|
| D-pad | Move (relative to the camera) |
| ✕ | Jump |
| L1 / R1 | Rotate camera |
| Start | Nothing yet |

## Layout

```
src/core/    fixed-point math, trig table
src/ps1/     PS1 backend: GPU/OT/sync, texture upload, pad driver
src/game/    GTE mesh submission, terrain, player, camera
docs/        hardware budgets, port plan, asset pipeline
```

## Legal

PSKatana ships **no Sega code or assets**. It is an independent PS1
reimplementation whose build reads the user's own legally obtained copy of
*Sonic Adventure* (Japanese Dreamcast release, HDR-0001 v1.007) at conversion
time. The disc image `sa1.chd` is git-ignored on purpose and must never be
committed. *Sonic Adventure* and all related trademarks are the property of
SEGA. This project is unaffiliated with and unendorsed by SEGA.

Engine code here is MIT licensed. PSn00bSDK is MPL-2.0.
