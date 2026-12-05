# Asset pipeline

The PS1 side of this document is **implemented** in `tools/pkat` and the
`src/game/asset.c` / `src/game/level.c` / `src/game/collide.c` loaders: TIM,
GTE mesh, quantised collision and the archive all exist, and the build
cross-checks that collision describes the same surface as the drawn geometry.
What is *not* implemented is the left-hand side — the Dreamcast format parsers
(`.nj`, `.pvm`, PVL, ADX) — because those need the user's disc extracted first.

The pipeline runs against **the user's own disc**. `sa1.chd` is git-ignored;
extracted data lands in `data/raw/` and is never committed.

```
sa1.chd ──chdman/dumpsxiso──► data/raw/  (1ST_READ.BIN + stage files)
                                    │
              ┌─────────────────────┼─────────────────────┐
              ▼                     ▼                     ▼
        models (.nj)         textures (.pvm/.pvr)    collision (PVL)
              │                     │                     │
              ▼                     ▼                     ▼
      data/converted/*.gmd   data/converted/*.tim   data/converted/*.col
```

## Models

Dreamcast geometry is Ninja format: float vec3 positions, float uv, u8 colours,
strips, per-object materials. PS1 needs GTE-shaped data:

- positions as `SVECTOR` (int16, 3.12 fixed), scaled so a stage cell is ~512 units
- pre-transformed lighting baked into vertex colours (the PS1 budget does not
  spare GTE cycles for `NCCS` on every vertex)
- triangles, not strips: `POLY_GT3` with per-vertex colour and shared UVs
- LOD levels authored per object at ~1/4 and ~1/16 of the original triangle count
- output packed into a single archive per stage with a 4-byte-aligned header

Tool: `tools/gmd/` (planned, C or Python). Input loader reuses the decompilation's
Ninja structures so format knowledge is not duplicated.

## Textures

`tools/dcst/pvm.py` reads the Dreamcast side (PVM/PVR blocks, twiddled 16-bit
pages) and `tools/pkat/dctex.py` turns one page into a 64x64 4-bit TIM, with the
quantise error reported so a page that loses too much can be given an 8-bit
slot. Both are validated against the user's disc; see
[EMERALD_COAST.md](EMERALD_COAST.md) for what the stage's own art costs.

The PS1 pass, for reference:

1. decode to RGB
2. build a 16-colour palette per tile (median cut), ordered so that dithering
   does not produce visible bands
3. re-tile to 64x64 4-bit pages, packing two texels per byte (low nibble first)
4. emit a PS1 `.tim` with CLUT at a fixed VRAM column
5. deduplicate identical tiles stage-wide; report the VRAM total

VRAM budget per stage: 716 KB, i.e. ~350 64x64 4-bit pages. Stages that exceed
it stream texture pages during play.

## Collision

PVL (Sonic Adventure's collision format) contains float vertices, quads with
per-quad flags and attribute tables. It becomes:

- 16-bit quantised vertices (grid-snapped, so the player never falls between
  triangles on a slope)
- a uniform grid of 256x256 world-unit cells holding triangle indices
- a per-cell AABB for broad-phase rejection

Tool: `tools/col/` (planned). The runtime consumer lands in `src/game/collide.c`.

## Audio

ADX (Dreamcast, CRI) → SPU ADPCM (VAG) at 22.05 kHz for effects, and CD-DA
tracks for music where a streamed VAG would not fit in the 512 KB sound RAM.
