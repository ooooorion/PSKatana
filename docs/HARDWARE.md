# Hardware: what the PlayStation actually gives us

Every number below is a hard limit that shapes the port. Sources: Sony's
*PlayStation Hardware* developer reference, psx-spx, and the copetti.org
architecture writeup.

## The two machines

| | Dreamcast (1998) | PlayStation (1994) | Ratio |
|---|---|---|---|
| CPU | Hitachi SH-4, 200 MHz, 360 MIPS, 128-bit SIMD FPU | MIPS R3000A, 33.8688 MHz, ~30 MIPS, **no FPU** | 6x clock, ~12x throughput |
| Main RAM | 16 MB | 2 MB | 8x less |
| Video RAM | 8 MB (unified) | 1 MB (separate, GPU-only) | 8x less |
| Geometry | SH-4 FPU + PVR transform | GTE coprocessor, **fixed point** | — |
| Polygon rate | ~3M polys/s (opaque) | 90k/s textured + lit + Gouraud; 180k/s textured; 360k/s flat | ~30x less |
| Audio | ARM7 + AICA, 64 ADPCM channels, 2 MB | SPU, 24 ADPCM voices, 512 KB sound RAM | 2.6x fewer voices |
| Media | GD-ROM, 1 GB | CD-ROM, 660 MB, 2x, ~300 KB/s | 3x smaller, ~3x slower |

Sonic Adventure's code alone is 5.8 MB. **The game's code does not fit in the
PS1's RAM.** That single fact drives the entire architecture.

## Limits that matter, and what they cost

### CPU — 33.87 MHz, integer only
- No FPU. All float math in the decomp (SH-4 `fmov`/`fadd`/`fmac` pairs and the
  SH4ZAM math library) becomes 16.16 or 20.12 fixed point. `src/core/fixed.h`.
- 4 KB instruction cache, 1 KB data cache used as scratchpad. Hot loops must be
  small; the renderer and the collision inner loop are the only things allowed
  to be big.
- `muldiv` and the GTE are the fast paths. Anything per-pixel or per-vertex in
  C is too slow; that work is the GTE's or the GPU's.

### GTE — the geometry workhorse
- 16-bit rotation matrix (3.12 fixed), 32-bit translation.
- `RTPT` transforms three vertices per instruction; `RTPT`+`NCLIP`+`AVSZ3` is the
  standard per-triangle bill.
- Practical ceiling: **~1500–3000 textured, depth-sorted triangles per frame at
  30 fps**, ~half that at 60. Sonic Adventure's Dreamcast models therefore need
  a hard LOD pass: a stage mesh that is 8–15k triangles on DC has to become
  ~1200.

### VRAM — 1 MB, 1024x512 haflwords
Budget for a 320x240 double-buffered 16-bit display:

| Use | VRAM |
|---|---|
| Framebuffer A (320x240x16) | 150 KB |
| Framebuffer B | 150 KB |
| Font / debug | 8 KB |
| **Remaining for all textures** | **~716 KB** |

Textures are 4/8/16-bit palettised with a CLUT, max 256x256 per page. The
practical format for this port is **4-bit, 64x64 tiles with 16-entry CLUTs**:
a full stage texture set of 300 tiles is ~600 KB. Dreamcast PVMs must be
re-quantised and re-tiled per stage, not converted one-to-one.

### RAM — 2 MB
| Region | Size |
|---|---|
| Executable + engine | ~350 KB |
| Stage overlay (code) | ~120 KB |
| Collision (quantised, per stage) | ~180 KB |
| Geometry (per stage, resident) | ~300 KB |
| Actors, effects, camera, HUD | ~250 KB |
| Ordering tables + packet buffers (2x) | ~230 KB |
| Sound driver + sequences | ~60 KB |
| Heap / slack | ~500 KB |

Nothing about this resembles the Dreamcast layout, where a stage loads whole.
Every stage becomes a set of CD-streamed chunks with double-buffered LRU caches
for textures and geometry.

### Audio — 24 voices, 512 KB
Dreamcast ADX streams become SPU ADPCM (VAG) at 22.05 kHz. A stage's music
becomes a CD-DA or a streamed VAG; 24 voices is enough for SA1's sound effects
and ambience but not for its 64-channel AICA mixdown.

### Disc — 2x CD-ROM, ~300 KB/s
A Dreamcast stage is several MB. Loading one takes ~10–20 s of PS1 CD time, so
stage loads must be hidden behind a loading screen with a progress bar and
geometry streamed in during play.

## What this permits

The port is viable, but only as a **reimplementation**, not a recompile:

1. Game rules, character physics and collision logic port from the decomp's C
   almost directly (they are small, integer-friendly state machines).
2. Rendering, resources, audio and streaming are rewritten for the hardware.
3. Assets are regenerated at lower resolution, not transcoded.
