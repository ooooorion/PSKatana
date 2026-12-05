# Emerald Coast, at the accuracy the hardware can pay for

This is the plan for the stage, Sonic, his animations and his physics: where
each piece of the original actually lives, what the PS1 can afford to keep, and
what has to give. The numbers marked *(measured)* were read off the user's own
disc today with the tools in `tools/dcst/`; everything else is a budget.

The short version: the art survives better than expected -- all 277 of Emerald
Coast's texture pages fit in VRAM at 4-bit -- the land is the expensive part,
and Sonic costs more in *animation* than in geometry.

## What is on the disc

`chdman` + `tools/dcst/iso.py` + `tools/dcst/prs.py` reach everything below.
All figures *(measured)*.

| File | Compressed | On load | What it is |
|---|---|---|---|
| `1ST_READ.BIN` | 6 735 488 | -- | the game itself, including the models the decomp declares as `extern NJS_MODEL` |
| `STG01.PRS` | 1 300 946 | 1 954 056 | Emerald Coast's *program*: land geometry, collision, object code, relocations |
| `BEACH01.PRS` | 1 091 951 | 1 409 152 | PVM, 97 texture pages |
| `BEACH02.PRS` | 1 404 065 | 1 676 224 | PVM, 86 pages |
| `BEACH03.PRS` | 1 130 766 | 1 413 216 | PVM, 94 pages |
| `SONIC.PRS` | 36 861 | 108 000 | PVM, Sonic's 28 body textures |
| `S_MOT.PRS` | 214 890 | 488 608 | Sonic's NJS_MOTION bank |
| `SET0100S/E`, `SET0101S/M`, `SET0102S/B` | 25 248 / 19 328 / 31 680 / 31 040 / 64 / 13 952 | same | the stage's set pieces, uncompressed |
| `CAM0100S/E`, `CAM0101S`, `CAM0102S/B` | 6 272 / 6 016 / 8 576 / 128 / 256 | same | camera rails and their events |

Two facts from that table drive everything else:

1. **The stage's land is not a model file.** `STG01.PRS` decompresses to an
   SH-4 module: a header, code, data and a relocation table, with no symbol
   names. The decompilation only ships `land1.c` (5 680 bytes) and
   `land1_textures.c` (4 046 bytes), which *declare* the geometry; they do not
   contain it. Getting the ground out means running the module's relocations
   and walking the resulting `NJS_OBJECT` graph -- the job
   `docs/DISC_EXTRACTION.md` already scope.
2. **The textures are ordinary PVMs**, and `tools/dcst/pvm.py` now reads them.
   `SONIC.PRS` parses to exactly 28 pages, matching `sonic_textures[28]` in
   the decomp; `BEACH01` to exactly the 97 its header claims. Names are the
   artists' own: `m128_sand001..015`, `m128_wave001..015`, `m128_cos*`,
   `sea1_11`, `sea1_27`.

## The fidelity ladder

For each asset class: what accuracy is available, what it costs, and where the
line is drawn.

### Textures -- keep them, re-quantise

Measured: Emerald Coast's three PVMs are 277 pages, 561 KiB if every one
becomes a 64x64 4-bit page with a 16-entry CLUT. Available VRAM after two
320x240 framebuffers is about 716 KiB, so **the whole stage's texture set fits
with ~155 KiB to spare**. That is the single most encouraging number in this
document: the art does not need to be re-drawn or streamed.

The conversion (`tools/pkat/dctex.py`, built on `tools/pkat/tim.py`):

| Page | Source | 16 colour error |
|---|---|---|
| `m128_cos019` (rock/sand) | 128x128 ARGB1555 | 12.9 mean, 110 worst *(measured)* |
| `s_anakage1` (Sonic's shoe sole) | 32x32 | 21.2 / 132 *(measured)* |
| `sea1_11` (water) | 64x64 | 35.6 / 165 *(measured)* |

So 16 colours is comfortable for the flat sand and rock pages and not enough
for the noisy water pages. The budget therefore has two tiers:

* **4-bit** (2 080 bytes/page) for everything structural -- sand, rock,
  foliage, set pieces, Sonic. ~250 pages, ~520 KiB.
* **8-bit** (4 160 bytes/page) for the handful of pages whose quantise error is
  worse than ~20 levels: the wave pages. ~20 pages, ~83 KiB.

Total ~603 KiB, leaving ~110 KiB for effects and the HUD. Pages are packed
into the archive by `id` so identical pages share one VRAM slot.

33 of BEACH01's 97 pages (and similar counts in 02/03) carry flag `0x0400` and
7 528 bytes for a 128x128 page. That is not an unknown: `engine/pc/pvr.cpp`
reads the flag as two bytes -- format, then layout -- so `0x0400` is ARGB1555
**VQ with mipmaps**, a 256-entry codebook of 8-byte vectors plus one index byte
per 2x2 block per mip level. They are `m128_sand*`/`m128_wave*`, the pages worth
having, and `tools/dcst/pvm.py` decodes them: the sand page comes out as a
clean shoreline gradient and the `m128_cos*` pages as coherent rock, which a
wrong decode could not produce.

One page is resident at a time for now. Every triangle takes the average
colour of its own material's page and the archive holds one greyscale copy of
the most-used page, so the land is shaded, not textured: `tpage` switching per
chunk is the next step, not a data problem.

### Sonic's model -- 3 LODs, baked light

The decomp names the parts (`sonic_head_model`, `sonic_toe_plus_z_model`,
`sonic_head_sway_model`, ...) but holds them as `extern NJS_MODEL`, so the
geometry is static data in `1ST_READ.BIN` *(measured: 6.7 MB, containing two
embedded PVMs and eight PVR blocks)*. Locating it is a scan for `NJS_MODEL`-
shaped records -- 42 bytes on this 32-bit build, with a point array, a normal
array, a centre and radius, mesh sets and materials (`sdk/include/njtypes.h`)
-- not a new format. That offset is the one unknown on Sonic's path.

Once located, conversion is mechanical because the target format already
exists: `tools/pkat/mesh.py`'s `.gmd` is exactly points + triangles + per-corner
UV + baked colour.

* **Skinning:** the PS1 has no vertex shader, so a skeleton costs *CPU*: each
  bone multiplies its own matrix and re-transforms its vertices in fixed point.
  At 24 bones and ~900 triangles that is affordable only because the model is
  small. The split is by body part, not by vertex: head, torso, two arms, two
  legs, two shoes, ball form -- 10 draw calls, each rigid. SA1's model is
  already built this way (each part has its own `NJS_MODEL` and its own
  texture), so a rigid hierarchy is faithful, not a shortcut.
* **LOD:** three levels, authored from the source by quadric-ish collapse at
  load time in the pipeline: 900 / 450 / 200 triangles. The gameplay model is
  the 900 one; the other two exist for the title screen and cutscenes later.
* **Lighting:** `NCCS` on every vertex does not fit. Vertex normals are baked
  into a per-vertex colour at conversion time against a fixed key light, which
  is what the PS1's `POLY_GT3` wants anyway.
* **Textures:** 28 pages, 56 KiB at 4-bit *(measured)*. Sonic's texture set is
  small enough that all of it is resident.

### Animations -- the expensive part

`S_MOT.PRS` is 488 608 bytes for Sonic's whole action set; the decomp's
`sonic_actions[]` has roughly 190 rows, each with its own play speed and blend
timing (`src/player/sonic.c`). That does not fit and does not need to.

The Ninja motion format is known exactly (`sdk/include/njtypes.h`):

```
NJS_MOTION    void *mdata; u32 nbFrame; u16 type; u16 inp_fn;   12 bytes
NJS_MDATA2/3  void *p[n]; u32 nb[n]                            per node
NJS_MKEY_A    u32 keyframe; s16 key[3];                        10 bytes
```

Angles are already 16-bit -- the PS1's own angle unit -- so the only real
conversion is positions and scales (float -> s16) and the *rate*.

Budget: 26 nodes, 3 factors (position, angle, scale), 60 Hz source. Store one
key per 3 frames (20 Hz), delta-coded per node, angles as s16 and positions as
s8 deltas where they fit:

* 26 nodes x (3 angles x 2) = 156 bytes per keyed frame
* a 40-frame action -> 14 keys -> ~2.2 KB
* the 40 actions the stage actually uses -> ~90 KB, of which ~24 KB is resident
  per character state and the rest is in the archive

The interpolation matters more than the key count: linear interpolation
between 20 Hz keys is visible on a 60 Hz run cycle, so the player uses the
decomp's `PLAYER_ANIM_LOOP_PACE` idea -- playback rate proportional to ground
speed -- and interpolates angles spherically-ish by normalising the blended
sine/cosine, which is cheap in fixed point.

Blending two actions (skid over run, landing over fall) is a 16-bit lerp per
node; the decomp's `NJS_MOTION_LINK` is exactly this, so the state machine
carries over unchanged.

### Physics -- copy the numbers, keep the shape

`src/game/player.c` already follows the decomp's structure
(`player_accel_ground` + `player_apply_accel`): speed in the ground's frame,
gravity resolved into it, acceleration, drag, resistance and lateral grip. Its
constants are PSKatana's own, because SA1's per-character tables live in disc
data. The decomp does expose the named ones, and they should replace the
retuned values:

| Constant | Source | PSKatana today |
|---|---|---|
| `LIGHT_DASH_SPEED` | 16.0 | -- |
| `HOMING_SPEED` / `SUPER_HOMING_SPEED` | 5.0 / 10.0 | -- |
| `ATTACK_SPEED` | 10.0 | -- |
| `CHARGED_TOP_SPEED` | 0.5 | -- |
| `HANG_SPEED` / `DANGLE_CLIMB_SPEED` | 0.375 / 0.3 | -- |
| `HARD_LANDING_SPEED` | -5.0 | -- |
| top run speed | `PLAYER_TOP_SPEED` in `src/player/player.h` | `TOP_SPEED` 34 |

The unit conversion is a single scale factor: SA1's units per frame -> PSKatana
world units per frame (Q12). It has to be *derived* by matching Sonic's height
in the converted model (PSKatana's `BODY_HEIGHT` is 210 units for a 1.7 m
character) and then checked against a distance the two builds share -- the
first ramp of Emerald Coast -- so that the run takes the same time in both.
Guessing the factor is how a port ends up feeling wrong while every constant
looks right.

What is still missing from the controller, in the order it matters:

1. **Loops and ceilings.** The ground query only accepts `ny > 0` triangles, so
   the loop's underside is invisible to it. The original keeps the player
   attached by the surface normal, not by gravity: `player_accel_ground`
   projects the speed onto the plane and applies a normal force. Doing the same
   needs a triangle test without the `ny > 0` filter plus a signed
   "inside the surface" test -- about 60 lines in `collide.c`.
2. **Per-surface friction.** `level` exists (`normal.y`) but the multiplier
   ladder (`sandy`, `rocky`, `no_friction`) lives in the stage's collision
   flags, which arrive with the converted PVL.
3. **Slope launch.** At the top of a ramp the player should leave the surface
   with the speed they had along it. With the frame decomposition this is
   already implicit; it needs the wall/edge case of `collide.c` to not eat the
   velocity when the ground query misses by one frame.

## What the converter produces today

`tools/pkat/build.py --module ... --pvm ...` walks act 1's land table (152
chunks at `0x0C9DEB60`), converts each chunk's object graph with its transforms
into `.gmd`, copies the same triangles into `.col` with the ground flag set
from the quantised normal, and keeps the chunks nearest the start until the
triangle budget is met. Measured, act 1:

| | |
|---|---|
| chunks in the act | 152 |
| triangles in the act | 15 771 |
| triangles shipped | 2 396 (26 chunks) |
| archive | 104 232 bytes of `ARCHIVE_LIMIT` 196 608 |
| collision | 2 278 triangles, 5x4 grid of 512-unit cells |
| sliver triangles | 118 drawn, not collided (zero XZ footprint) |

The three land tables in `STG01.PRS` are 152 (act 1, clip 2 000), 445 (clip
1 800) and 190 (clip 600); `--table 0x...` picks one, and the default is the
one drawn furthest, which is act 1's.

`--verify` re-parses the archive and cross-checks collision against the drawn
surface: every drawn triangle must have a collision twin with the same
corners, every ground triangle must be reachable by the runtime's own cell
query, and that query must answer the highest ground at a point as a
brute-force search over all ground triangles does. It agrees to 0.00 units.

## The frame budget

30 fps, 320x240, one ordering table. Per frame:

| Item | Triangles | Cost |
|---|---|---|
| Land, nearest 2 chunks | 700 | GTE `RTPT` + `AVSZ3`, sorted |
| Set pieces in view | 250 | rigid, no skinning |
| Sonic | 900 (10 rigid parts) | plus 10 matrix multiplies |
| Rings / badniks | 100 | -- |
| **Total** | **~1950** | ~3 000 GTE transforms |

`docs/HARDWARE.md` puts the ceiling at 1500--3000 textured, sorted triangles at
30 fps, so this fits with the top end unused. Drawing the land in ~900-unit
chunks, nearest two first and stopping when the packet arena is 80% full, is
what keeps a long straight stretch from blowing the budget: the far chunks are
already fogged out at 5000 units.

## Order of work

Each step ends with something that can be seen in DuckStation, which is the
only acceptance test available on this machine.

1. ~~**Decode the `0x0400` pages.**~~ Done: they are VQ+mips, decoded by
   `tools/dcst/pvm.py`. What remains is per-chunk `tpage` switching.
2. **Set pieces.** `SET0100S.BIN` is uncompressed and is a 32-byte header plus
   32-byte records (788 in `SET0100S`); parse it into `.gmd` and place it with
   the positions from the module. (~2 days)
3. **The land.** Done for act 1's slice: the module needs no relocator
   (`STG01.PRS` is linked at `0x0C900000` and 10 970 of its 10 972
   pointer-like words land inside its own image), so `tools/dcst/module.py`
   reads `NJS_OBJECT`/`NJS_MODEL`/`NJS_MESHSET`/`NJS_MATERIAL` straight out of
   the flat block and `tools/pkat/land.py` emits `.gmd` + `.col` per chunk.
4. **Sonic.** Find the model in `1ST_READ.BIN`, split into 10 rigid parts, three
   LODs, bake lighting, convert the 28 pages. Draw him over the stage before
   any animation. (~2 days)
5. **Animations.** Parse `S_MOT.PRS` into the keyframe format above, bring over
   the action table's play speeds, replace `build_model()`'s boxes. (~3 days)
6. **Physics.** Derive the unit scale, port `PLAYER_TOP_SPEED` and the named
   constants, add loops. (~2 days)

Steps 1, 2 and 4 are independent of the relocator; step 3 is what everything
else is tested against, so it is worth doing before 5.

## What this plan deliberately does not do

* It does not transcode the Dreamcast's 16-bit textures at full size. 128x128
  at 16-bit is 32 KiB a page; 277 of those is 8.6 MB against 1 MB of VRAM.
* It does not port SA1's terrain streaming yet, and it cannot skip it: act 1's
  land is 15 771 triangles, act 0's is 27 132, and the whole set is ~1.1 MB of
  collision plus ~0.5 MB of geometry. What ships today is the slice around the
  start -- 2 396 triangles, 104 KB -- with chunks selected by distance to a
  triangle budget (`--triangles`). Streaming is the next stage of the work, not
  an optional extra.
* It does not claim any of this is verified. There is no PS1 emulator on this
  machine: the texture decode is checked against the real bytes (page counts,
  names, mip-chain lengths, quantise error) and the rest is arithmetic.
