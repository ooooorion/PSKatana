# Port plan

## Why this is a port and not a recompile

The decompilation already contains the right seam. Its `ENGINE.md` describes
the game as *tasks, collision, camera, animation and rules* sitting on top of an
*engine* that supplies input, storage, sound, resources and rendering, with the
Dreamcast backend implemented by the Katana SDK, a native PC backend, and a PSP
backend planned.

PSKatana adds a **PS1 backend** to that seam. The game half stays in C and keeps
its behaviour; the engine half is new, because every resource the engine touches
(RAM, VRAM, CD bandwidth, geometry throughput) is an order of magnitude tighter.

Concretely, from the decompilation:

| Layer | Reused? |
|---|---|
| `src/` task system, player state machine, collision, camera, rules | **Yes**, ported to fixed point |
| `modules/`, `events/` stage and event scripts | Partly — logic yes, data no |
| Katana SDK (`sdk/`), PVR rendering, AICA audio, GFS file system | **No** — replaced |
| Stage geometry, textures, PVL/PVM/PVP assets | **No** — regenerated at PS1 budgets |
| SH-4 assembly (2.3% of the tree) and SH4ZAM | **No** — reimplemented in fixed point |

## Milestones

### M0 — Toolchain and boot (done)
PSn00bSDK 0.24 + `mipsel-none-elf-gcc`, CMake/Ninja, `mkpsxiso`, a bootable
disc that DuckStation accepts with a US BIOS. `build.sh` produces both a raw
PS-X EXE and a `.bin`/`.cue`.

### M1 — Renderer (done)
The engine pieces every later milestone depends on:
- double-buffered 320x240 with an ordering table and packet arena
- GTE transform with backface culling (`NCLIP`) and depth sorting (`AVSZ3`)
- mesh submission from object space through a composed view matrix
- runtime 4-bit texture + CLUT upload, so assets need no special-case path
- chase camera with a fixed-point view matrix built on the CPU, not the SDK

### M2 — Controller and collision (in progress)
Player movement, jump and ground snapping against the analytic height field.
Next: replace the analytic field with quantised stage collision (see below),
and port SA1's actual player state machine (grounded / slope / air / roll /
spindash) with its constants converted to per-frame units.

### M3 — Asset pipeline
Disc → PS1. Documented in [ASSET_PIPELINE.md](ASSET_PIPELINE.md).
- `dumpsxiso`/`chdman` the user's own disc into `data/raw/` (never committed)
- `.nj` / Ninja model → packed, quantised, GTE-ready geometry
- `.pvm`/`.pvr` textures → 4-bit 64x64 tiles + 16-colour CLUT, re-quantised
- PVL collision → 16-bit quantised triangle soup with a per-cell grid
- ADX → VAG (SPU ADPCM) or CD-DA

### M4 — One level end to end
Emerald Coast: a playable slice with Sonic, the loop, the beach geometry and one
badnik. Success criteria: boots from the disc, 30 fps minimum, loads in under
15 s, complete start-to-goal run.

### M5 — Systems around the level
Title screen, save blocks on a memory card, stage select, audio driver, and the
ADX music pipeline.

## The four hard problems

1. **Memory.** The executable plus a stage cannot exceed 2 MB. Stages become
   chunk-streamed with a double-buffered LRU cache; the level's collision is
   quantised to 16-bit and clipped to a grid.
2. **Geometry.** SA1's stages are 8–15k triangles on DC. The PS1 gets ~1200
   visible. Model LODs must be authored, not derived, and the draw distance cut
   with fog to hide it.
3. **Fixed point.** Every float in the game's C becomes fixed point. This is
   mechanical but touches the entire player and collision code, and it is where
   most subtle behaviour regressions will come from.
4. **Streaming.** 300 KB/s means a stage is a loading screen plus continuous
   streaming. The task system's resource requests must become asynchronous CD
   reads with priority.

## Repository conventions

- `src/ps1/` may only contain hardware-specific code (GPU, GTE, SPU, CD, pad).
- `src/game/` is hardware-agnostic gameplay and must stay free of raw register
  access, so it can be unit-tested on a host later.
- `src/core/` is shared fixed-point math.
- Converted assets live in `data/converted/` and are not committed.
