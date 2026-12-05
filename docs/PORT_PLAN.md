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

### M2 — Controller and collision (done)
`src/game/player.c` follows the structure of the decompilation's
`player_accel_ground` + `player_apply_accel`: speed is decomposed into the
surface's own frame (forward, normal, lateral), gravity is resolved into it, and
acceleration, drag, resistance past the top speed and lateral grip all act on
those components. Slopes therefore accelerate the player without being special
cased, which is what the loop and half-pipe will need.

Collision (`src/game/collide.c`) is a uniform grid over quantised triangles:
ground by barycentric test plus plane evaluation, walls by closest-point
push-out with two relaxation passes, and a column query for the camera.

Implemented: ground/air/roll/spin-dash states, jump with hold, wall response,
landing, ground snapping, camera occlusion pull-in.

Still open: loops and ceilings (needs the normal-based attachment the original
uses), slope `level` modifiers beyond the flat/steep split, and the per-
character constant tables, which live in disc data rather than in the C.

### M3 — Asset pipeline (done)
`tools/pkat/` converts and packs; the game loads one archive from the disc.
- `.tim` — 4-bit 64x64 page + 16-colour CLUT, median-cut quantised
- `.gmd` — GTE-ready triangles, flat colour, per-corner UVs, 16-bit positions
- `.col` — quantised collision soup, bucketed into a 512-unit grid
- `.pka` — the archive: one CD read fills a resident buffer, no allocator
- `--verify` re-parses everything and cross-checks that collision describes
exactly the surface being drawn (currently 1.0 unit, the int16 rounding)

Still open (needs real files): the Dreamcast-side parsers. `.nj`/Ninja → `.gmd`,
`.pvm`/`.pvr` → `.tim`, PVL → `.col`, ADX → VAG. The output formats and the
runtime are settled, so those parsers are a contained job — but they need the
user's disc extracted with `chdman`/`dumpsxiso` first, which the build
deliberately does not do on its own.

### M4 — One level end to end (in progress)
A playable stage exists and loads from the disc, but its geometry is generated
by `tools/pkat/level.py` rather than converted. Success criteria for the real
thing: Emerald Coast converted, Sonic, the loop, one badnik, 30 fps minimum,
loads in under 15 s, complete start-to-goal run.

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
