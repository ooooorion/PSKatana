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

The land now draws with the disc's own pages, one per material. The PS1 carries
`tpage` and `clut` in every polygon packet, so switching between them is free --
the only budget is VRAM. `tools/pkat/atlas.py` packs up to 88 pages of 64x64
4-bit (2 KB each) from x 320 rightwards, below the two framebuffers, and writes
a `.ptx` describing where each page and its 16 entry CLUT live; `src/game/level.c`
uploads them and picks per triangle.

Measured on the shipped slice: **22 pages, 46 208 bytes, 84 of 2 396 triangles
falling back to the shared page** (materials whose texture name no PVM has).
The stage's textures come from all three of its PVMs -- `BEACH01`, `BEACH02` and
`BEACH03` -- not just the first: 42 of the land's 86 texlist names live in the
other two, and leaving them out left 1 455 triangles on a stand-in page.

What is lost with textures on: fog. A textured polygon's RGB is ignored, so the
fog blend only applies to untextured primitives. Emerald Coast is a bright stage
with a 5 000 unit draw distance; the alternative is a per-distance CLUT, which is
what the Dreamcast build spends its palette space on and the PS1 does not have.

### Sonic's model -- what actually shipped

SA1's own model is not what is drawn: it is skinned, ~900 triangles of 10
rigid parts and 28 texture pages, and reaching it means scanning `1ST_READ.BIN`
for `NJS_MODEL` records on a 32-bit Dreamcast build. The two low-poly Sonics
in `models/` replace it, and what they turned out to be is worth recording
because only one of them is a standing character:

| Folder | What it is | Triangles |
|---|---|---|
| `models/jamsonic` | the Saturn model **curled into a spin ball** | 635, 264 of them the ball |
| `models/championshipsonic` | Sonic The Fighters, standing, assembled in world space | 5 838, 2 258 of them shipped |

So the character is the second one, and `tools/pkat/character.py` keeps the
parts the player sees: torso, `head_default`, one pair of fists, both shoes and
the limb segments (**1 298 triangles**, 704 welded vertices, 31 604 bytes), plus
the file's own spin ball (`ball`, **960 triangles**, 482 vertices, 23 068
bytes), which is what a roll draws -- and it is 338 triangles cheaper than
standing, so a roll costs less of the frame than a run.

What stays out is the five extra faces and four extra hand poses (3 580
triangles). They are not missing geometry: each one occupies the same space as
`head_default` or `hand_fist`, so they are alternative poses to swap in, not
parts to draw at the same time. Swapping one costs 338--460 bytes of texture
page, which the stage's VRAM cannot spare for a pose the player never sees.

Its textures collapse to **4 pages**: `Colors.PNG` (the flat-colour atlas over
the whole body and the ball), `Tex001` (shoes), `TexEye001` and `TexMouth001`.
The ball adds none: it is drawn entirely from the shared colour page. The Materials
whose `map_Kd` is missing share one 64x64 palette page of solid patches, so a
flat-coloured part costs colour space inside a page the character already needs
instead of a page of its own. The character's pages go into the stage's `.ptx`
and `tools/pkat/atlas.py` remaps both with one table, so the frame is still one
texture upload: **37 pages, 77 708 bytes**.

The model is already assembled in world space -- every node matrix in it is
identity except the root, which is a Z-up to Y-up swap that disagrees with the
mesh's own axes. It is right-handed, +y up and +z forward, and the player step
moves along `(sin yaw, cos yaw)`, so at yaw 0 that is +z: the conversion reads
the OBJ itself and leaves +z alone rather than going through `mesh.load_obj`,
which negates z.

`tools/pkat/build.py --character models/championshipsonic/Sonic.obj` adds
`SONIC.GMD` and `SONICBALL.GMD` to the archive and appends their pages to the
stage's; without the flag the archive is the stage alone and the 9 boxes in
`player.c` still stand in.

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

The unit question is settled, and it is the disc's own scale: the land, the set
pieces, the collision and the camera are all used at their Dreamcast
coordinates, which are about **7.4 cm to a unit**. The disc's own objects
answer it without a guess -- `O ASIATO` (the footprint decal) is 3.8 units long
for a 28 cm print, `O KASA` (the beach parasol) is 38 units across for a 2.8 m
umbrella, `O KOMOMO` (a palm) 181 units of trunk for 13 m. Sonic is therefore
**13 units** tall, Emerald Coast's beach strip is 8 100 units -- some 600 m --
long, and the land table's own 2 000-unit clip distance is 150 m of draw.

The step in `player.c` was written and tuned against a 210-unit body in the
generated test level, sixteen times too big. Scaling the world up instead is
not open to us: 8 100 units times sixteen does not fit the `.gmd`'s 16-bit
vertices. So every length the step and the camera use goes through
`SCALED()`/`WORLD_SCALE`, and the character mesh -- still converted 210 units
tall, which keeps its integer vertices fine-grained -- is drawn at 1/16 through
its object matrix. Angles, frame counts and fractions do not scale.

### Why Sonic was drawn too small: the GTE's divide saturates

The camera at the disc's own distance (40 units behind a 13 unit Sonic, about
three body lengths) still put a body on screen a fifth of the size it should be.
The geometry was right; the projection was not. The GTE's perspective divide
saturates, turning H/SZ into at most 2, so anything nearer than **H/2** is
projected as if it stood at H/2 and stops growing as it comes closer.

That was measured rather than reasoned. A 26 unit pillar drawn in world space
with the view matrix alone, standing on the player with SZ 44 and H 320 --
H/SZ 7.3 against a limit of 2 -- came out **49 pixels tall instead of the 189**
the formula gives, and the GTE's own SZX/SZY for its top and base read 84 and
133 against the 51 and 244 predicted. Raising H to 960 changed nothing (still
saturated); dropping it to 32 did, which is what pinned the limit at 2 and not
at some emulator quirk. Sonic, at 44 units, was drawn at 1.9 pixels per unit
while the far stage, past H/2, was projected correctly -- so the near field
looked small *and* the stage behind it looked normal, which is exactly what the
screenshots showed.

Scaling the world up does not help: magnification is pixels per world unit, so
a uniformly scaled scene keeps its proportions. What works is moving the near
field out of the saturated range. Every vertex the stage and the player submit
is now `(world - eye) * RENDER_SCALE` with the view matrix carrying no
translation, and H is `RENDER_H` (`src/ps1/render.h`). At 8 and 227 -- 227 being
the Dreamcast build's 70 degree PERSPECTIVE on a 4:3 screen -- the player sits
376 render units out with H/SZ 0.6, clear of the limit, and lands at 59 pixels:
**about a quarter of the screen**, which is what a chase camera at the disc's
distance should give.

Two things fell out of it. Triangles nearer than H/2 are now dropped per vertex
instead of per centroid (one vertex behind the eye smears a triangle across the
whole frame), and the player is nudged eight ordering-table buckets toward the
viewer, because the 64 unit land chunks he stands on sort into the same bucket
and, the stage being submitted after him, painted over him.

`docs/shots/act1-render-scale.png` is the spawn frame with all of that in place:
Sonic stands a quarter of the screen tall on the sand instead of a fifth of an
inch of blue, and the streak on the left is the 64 unit land chunk nearest the
eye, now magnified to its true size.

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

Textures: 37 pages, each a 64x64 4-bit tile that the loader repeats 2x2 in
VRAM, so a page is addressed with u,v 0..127 and can show two whole repeats of
its texture (8 KB of VRAM a page; the archive still holds one 2 KB copy).
Geometry: 20-byte triangles (positions, colour, six UV bytes, a page index and
padding) so each face names its page.

`tools/pkat/build.py --module ... --pvm ...` walks act 1's land table (152
chunks at `0x0C9DEB60`), converts each chunk's object graph with its transforms
into `.gmd`, copies the same triangles into `.col` with the ground flag set
from the quantised normal, and keeps the chunks nearest the start until the
triangle budget is met. Measured, act 1:

| | |
|---|---|
| chunks in the act | 152 |
| triangles in the act | 15 771 |
| triangles shipped | 7 576 drawn (3 400 land triangles from act 1's start, split at 80 units, plus 1 592 of set pieces) |
| archive | 442 780 bytes of `ARCHIVE_LIMIT` 448 * 1024 |
| collision | 3 502 triangles, 18x20 grid of 128-unit cells |
| sliver triangles | drawn, not collided (zero XZ footprint) |

`src/game/asset.c` sizes its resident buffer with the same 448 KiB limit, in
`sectors * 2048` because the drive reads whole sectors. A buffer smaller than
the archive makes `cd_load` return `-2`, which the game reports on screen as
`BOOT ERROR -2` with the placeholder player: the two limits must agree.

The three land tables in `STG01.PRS` are 152 (act 1, clip 2 000), 445 (clip
1 800) and 190 (clip 600); `--table 0x...` picks one, and the default is the
one drawn furthest, which is act 1's.

The act's start comes from the game's own table. `src/stage/stage.c` has
`static struct start_point sonic_starts[]`, which `stage_place_player` reads,
and its `STAGE_BEACH` act 1 entry is **(-986.5, 1145, -2856), ang_y 0x4000** --
a quarter turn, 64 in this build's 256 to the circle. Earlier builds took the
first zone of `CAM0100S.BIN` instead and mirrored its z to make it fit; that
was wrong twice over, and the data said so: act 1's start sits on the 152-entry
land's own corner (x -986 against -983, z -2 856 against -2 897), while that
camera zone is at (6 352, 358, +1 149).

The reason is act numbering. The disc's files are zero-based: `SET0100S` is
act 0's set and `CAM0100S` act 0's camera, and act 1's are `SET0101S` and
`CAM0101S`. The land table this build converts is act 1's -- the decompilation
agrees, `beach_act1_land` is 152 entries and is the table with clip 2 000 --
so pairing it with act 0's set and act 0's camera put two different parts of
the stage in one frame, which is why nothing lined up no matter how the axes
were flipped. Act 1's own set is the same shape as its land: 989 placements
spanning x -1 025..7 141 and z -2 986..0, and **915 of them stand on the
converted ground** (the rest are gulls, spray, water and markers, which are not
meant to). Act 0's set scores 0 of 788 against the same ground.

`--verify` re-parses the archive and cross-checks collision against the drawn
surface: every ground triangle's centre must lie on a drawn triangle at its own
height, every ground triangle must be reachable by the runtime's own cell
query, and that query must answer the highest ground at a point as a
brute-force search over all ground triangles does. It agrees to 0.00 units.
The check is stated collision-to-drawing rather than drawing-to-collision
because subdivision (below) means a drawn triangle need not have a collision
twin; the four ground triangles that are on no drawn face are collision-only
blockers the act uses to keep the player out of places it does not draw.

## Subdividing the large triangles

`--subdivide <units>` (default 80) splits any drawn land triangle whose longest
edge exceeds that into four, twice over, sharing midpoint vertices between
neighbours so the surface stays closed, with each midpoint's UV the integer mean
of its parents'. Collision is untouched, so the ground the player walks on is
the same surface before and after.

The 80 is a budget figure, not a shape one: the land's subdivision and the act's
set pieces draw from the same 448 KiB archive. Measured, at 3 400 land
triangles: splitting at 64 units gives 8 152 drawn triangles, which leaves no
room for scenery (1 600 set-piece triangles beside it come to 482 148 bytes,
over the limit), while at 80 units the same pairs come to 442 780 and 7 576.
Both matter to the look -- a finer split keeps more triangles' tiling exact, the
scenery is the act's own palms and bushes -- so the split gives way.

The reason was the one thing the UV work left standing: the PS1 interpolates
UVs affinely, so a triangle spanning tens of metres of sand samples its texture
along a straight line in UV space rather than through the perspective-correct
path the original renderers use. Splitting a 3 985-triangle slice into 8 152
quarters (`docs/shots/act1-subdivided.png`, against
`docs/shots/act1-white-vertex-colour.png` for the same view before) **did not
remove the smearing**, which ruled affine interpolation out as the cause.
Subdivision is kept because it is correct and costs only archive bytes, and the
budget is now 448 KiB to hold it.

## Texture tiling

Ninja's UVs are *texel* coordinates into a texture that repeats, and they are
signed: `STG01.PRS`'s `vertuv` pairs run u into the thousands and v below zero,
which `tools/dcst/module.py` was reading unsigned, turning every negative v into
65 000 texels of error. On the shipped slice the median triangle covers 1.5
texture widths, 76% cover four or fewer, and the tail reaches 388 (p99): the
beach is mostly fine-grained sand applied many times over.

The converter used to wrap each corner into the 64-texel page on its own
(`u % width`). That throws the repeat count away, and a triangle whose corners
land in different tiles then has its UVs interpolate *backwards* through the
texture between them -- which is exactly what the diagonal bands were. The
corners were never spanning atlas slots (they were all 0..63, and each page owns
its own `tpage` window), so there was no slot offset to apply or to miss.

Two changes fix it:

* **The tiling travels with the triangle.** UVs stay in the module's own texels
  through conversion and subdivision (a split's midpoint is the mean of its
  parents' texel coordinates, which is exact), and are resolved only once
  `atlas.build` has placed the pages. `land.fit_uvs` then scales each triangle
  to its page, shifts it by whole tiles so it keeps its place in the pattern
  (so neighbouring pieces of one patch still line up), and divides it by a
  whole factor only when it covers more than the page can address. 2 779 of
  the 7 576 triangles keep their tiling exactly; the rest draw it coarser, but
  continuously, instead of folding it back on itself.
* **A page repeats its tile.** One 64-texel tile per page can show exactly one
  tile per triangle, and the GPU's other two ways of repeating are closed off:
  a 4-bit `tpage` can only start at y 0 or 256, so a page cannot own a 256-line
  block of one texture, and a texture window would be global state that every
  polygon in the frame would have to be sequenced around. So the loader writes
  the archive's single tile four times (2x2) as it uploads, giving u,v 0..127
  with no extra render state. The tile's CLUT goes in the unused half of the
  page's own 64-halfword window.

That last point was also a bug on its own: the old layout put pages every 64
lines, and `getTPage` can only express a y base of 0 or 256, so the 27 pages
below the first row sampled whatever VRAM held at lines 0..63 instead of their
own art. Each page's row now travels in its v coordinates (`mesh.write_gmd`
adds it, `atlas.v_offset` gives it), and `--verify` checks every UV corner
against its page's 128-texel block so a corner that would read a neighbour
fails the build.

`docs/shots/act1-tiled.png` is the same view as the subdivided shot: the
diagonal bands are gone and the ground reads as grain at a consistent scale.

## Set pieces

`SET0101S.BIN` places 989 objects on act 1's land; `tools/pkat/scenery.py` keeps
the ones whose kind has a model in the stage module and which stand near the
start. The build ships **14 placements of 12 kinds**, 898 triangles: the palm
`YASI3`, the fence `O FENA`, the arch rock, boulders, bushes, grass tufts and the
waterfall (below). The archive is 447 896 bytes of its 448 KiB.

A 1 600-triangle budget was measured and dropped. It places 19 objects of 11
kinds (1 592 triangles), and measured against the spawn view with
`.tmp/props_view.py`:

| | |
|---|---|
| in the spawn frame (53 x 40 degree view) | **0 of 19** -- every one is 54 to 73 degrees off the camera's axis |
| reachable on foot (continuous ground from the spawn) | 11 of 19 |
| across land the slice does not ship | 8 of 19 -- 11 to 19 of their 24 ground samples find no ground |

That budget bought duplicates of near kinds -- second fences, third bushes --
rather than the one far placement that had been identified. So the budget stays
at 900 triangles and `--props-far` at 2 500, which is what reaches the waterfall,
and `--props-map` lifts a matched kind ahead of the near duplicates. The land
split stays at 64 units.

### The waterfall

`O TAKI` is one of the 42 kinds with no model, and the one object the pool
identifies beyond doubt: its six placements hang a 294 x 624 x 219 tree textured
`m128_fall1` on the cliff, and the only tree in the module with that texture is
`0x0CA8E15C` (144 triangles). `--props-map "O TAKI=0x0CA8E15C"` gives the kind
that object and the converter places it at the nearest entry, **1 020 units** from the
spawn and **44 degrees** off the camera's axis -- outside the frame that can be
captured, and up a face the player cannot walk to, but on ground this slice
ships. It is the first set piece placed on evidence instead of on the kinds
table, and that mechanism is what the other 333 placements need.

## The frame budget

30 fps, 320x240, one ordering table. Per frame:

| Item | Triangles | Cost |
|---|---|---|
| Land, nearest 2 chunks | 700 | GTE `RTPT` + `AVSZ3`, sorted |
| Set pieces in view | 250 | rigid, no skinning |
| Sonic | 1 298 standing, 960 rolling (one mesh, one matrix) | GTE `RTPT` + `AVSZ3`, sorted |
| Rings / badniks | 100 | -- |
| **Total** | **~1950** | ~3 000 GTE transforms |

`docs/HARDWARE.md` puts the ceiling at 1500--3000 textured, sorted triangles at
30 fps, so this fits with the top end unused. The packet arena is 112 KB per
buffer -- 2 200 `POLY_GT3` -- and three rules keep the frame inside it, because
what is drawn here is not what was planned: the act ships 2 974 land triangles
and most of them are within the 5 000-unit far plane.

1. Sonic is submitted first (`player_draw`), so his 1 298 triangles (960 in a
   roll) always fit; the stage cannot starve the player.
2. The land is stored nearest-chunk-first (`land.convert` ranks chunks by
   distance from the start), and `level_draw` stops when fewer than 8 KB are
   left for the HUD. The furthest chunks drop out first, which is the same
   result the fog and far plane are there for.
3. `render_text` refuses a line that does not fit. It used to write
   unconditionally, so a full arena put glyph packets past the end of the
   buffer and over the other buffer's `DISPENV`, and `PutDispEnv` then told the
   GPU to scan out a garbage framebuffer: a black screen on a running game.

Measured on this machine, in DuckStation (SCPH-1001 BIOS, 1x, hardware
renderer), the frame counter sits at **19.9 fps** with the emulator itself at
full speed: three vblanks a frame, where 30 fps is two. Two changes got it there
from 12 -- the draw distance came down from 5 000 units to the disc's own
2 000-unit clip, and the collision grid from 512-unit cells (38 m) to 128 (9 m).

Distance culling cannot be the answer, and the numbers say why. The converter
already ships only the triangles nearest the start, so of what is in the
archive almost all of it is inside *any* far plane the draw could pick: the
act's full 16 361 triangles thin out with distance (623 within 400 units,
1 665 within 900, 3 402 within 2 000), but the shipped 2 988 are the near ones
by construction.

The vblank that is still missing is the land draw and nothing else: with the
`level_draw` call removed the same build logs **29.9 fps**. It is *not*
triangle count -- a 900-unit far plane, a 1 400-unit one and the 2 000-unit one
all measure 19.9, drawing only five land triangles measures 28.9, and
transforming every candidate while building no packets at all still measures
19.9. What costs the vblank is the per-candidate GTE work (`ldv3`, `rtpt` and
the reads that wait on them) for every triangle the distance test lets through.
So the fix is to cull candidates *before* the coprocessor -- a per-chunk
bounding volume, or software-pipelining the transforms -- and not a smaller
far plane: adding three world-space multiplies per candidate to reject
off-screen land measured *slower*, because the multiplies cost more than the
rejected triangles saved.

Nothing here streams from the disc, for what it is worth: the act is one
271 320-byte read at boot into RAM and every frame draws from that. The look is
bounded by the one-page atlas compromise above and by the packet arena, not by
the drive.

On the VRAM side the atlas stops its page rows at x 944 rather than x 1008.
`FntLoad` puts the debug font's page at (960, 0) and it is 256 lines tall, so
an eleventh page window in a row erased the HUD's own glyphs.

## Order of work

Each step ends with something that can be seen in DuckStation, which is the
only acceptance test available on this machine.

1. ~~**Decode the `0x0400` pages.**~~ Done: they are VQ+mips, decoded by
   `tools/dcst/pvm.py`. What remains is per-chunk `tpage` switching.
2. **Set pieces.** Partly done: 14 placements ship, one of them matched by
   hand (`--scan-objects`, see *Object trees with no name*). `SET0100S.BIN` is uncompressed and is a 32-byte header plus
   `struct set_entry` records -- `u16 id, s16 ang_x/y/z, NJS_POINT3 pos,
   NJS_POINT3 scl` (788 in `SET0100S`, 989 in `SET0101S`). The positions and
   scales decode (a palm at (-522, 6, 200) scaled 4x), and
   `python -m pkat.setpieces ../.tmp/SET0101S.BIN --near 2762,0,-1229` reports
   989 placements over 48 kinds, 568 of them within 2 000 units of the start.
   The file carries no geometry: `id & 0x7FFF`
   indexes `beach_object_kinds[84]` in `1ST_READ.BIN`, and that table's `param`
   is NULL for every kind, so the model is reached only through each kind's
   `step` function. Converting set pieces needs an id to model map that the
   disc does not carry in data -- see *Object trees with no name*.
3. **The land.** Done for act 1's slice: the module needs no relocator
   (`STG01.PRS` is linked at `0x0C900000` and 10 970 of its 10 972
   pointer-like words land inside its own image), so `tools/dcst/module.py`
   reads `NJS_OBJECT`/`NJS_MODEL`/`NJS_MESHSET`/`NJS_MATERIAL` straight out of
   the flat block and `tools/pkat/land.py` emits `.gmd` + `.col` per chunk.
4. ~~**Sonic.**~~ Done with the Sonic The Fighters model rather than SA1's own:
   `tools/pkat/character.py` keeps 1 298 of its 5 838 triangles for the body and
   the 960-triangle `ball` group for a roll -- 2 258 in all, at 1 186 vertices
   and 54 672 bytes -- and `SONICBALL.GMD` is what `player_draw` picks in
   `PLAYER_ROLL`/`PLAYER_SPINDASH`. The 9 boxes in `player.c` remain as what
   stands in when `SONIC.GMD` is not in the archive. What is still open is
   animation: he stands and runs as one rigid mesh, with no limb movement.
5. **Animations.** Parse `S_MOT.PRS` into the keyframe format above, bring over
   the action table's play speeds, replace `build_model()`'s boxes. (~3 days)
6. **Physics.** The unit scale is derived and applied (see above), so what is
   left here is `PLAYER_TOP_SPEED` and the named constants, and loops and
   ceilings. (~2 days)

Steps 1, 2 and 4 are independent of the relocator; step 3 is what everything
else is tested against, so it is worth doing before 5.

## Object trees with no name

The stage's set-piece geometry is in `STG01.PRS` the same way the land is --
`NJS_OBJECT` trees with absolute pointers -- but nothing links a set entry's id
to one of them. The kinds table in `1ST_READ.BIN` stores `.param = NULL` for all
84, so each `step` reaches its model by an absolute address baked into the code.

**What the code says.** 42 of the 84 kinds resolve to a model by reading the
module's own code; the other 42 do not, and the reason is not a missing parser.
Their `step` pointers are P1-mirror addresses (`0x8C......` against the module's
`0x0C900000`), i.e. functions in the **main program**. Decoding
`.tmp/1ST_READ.BIN` at its load address `0x0C010000` gives 12 of the first 20 of
those functions ending in `rts`/`nop` with 13 to 83 literals each, while the
other candidate bases (`0x8C008000`, `0x8C00C000`, `0x8C000000`) decode to noise.
What those literals name is main-program data (`0x8C19F530`, `0x8C1B9744`, ...),
not the stage module, so the models for rings, springs, item boxes and common
grass are not in `STG01.PRS` at all. A handful of the 42 do have their `step` in
the module -- `O PARASOL`, `O PIER`, `O BIGROCK`, `O DOLPHIN`, `S BASS` -- and
their literals land on module data that is not an `NJS_OBJECT` (evalflags
`0x100080`, model pointer `0x0000F000`): a task or motion record, whose object
is reached some other way.

**The palm, unmatched.** The two 306-triangle trees textured `am_sea14_64` to
`am_sea17_128` are palms by size and shape (150 x 27 x 112, a crown), but no
kind needs them: the act's palm kind `YASI3` already has its own 38-triangle
model textured `am_sea23_64`/`am_sea19_32`, and no kind without a model places
anything on the beach that could be a tree. They are most likely the palm the
land chunks use at close range -- the module holds one palm per level of
detail -- so placing them under a made-up kind would be a guess dressed as a
match. Left unplaced.

**The 42 kinds, recounted.** 42 of 84 have no model, and only 22 of those 42
place anything: those 22 own **339 of act 1's 989 placements**. 50 are within
1 200 units of the start and 48 stand on ground the shipped slice covers; the
rest are across the act. The number to quote is 339 placements in 22 kinds, not
339 in 42 -- the other 20 name geometry no set entry uses.

**Ways forward:**

1. ~~Scan the module for unreachable `NJS_OBJECT` trees.~~ Done,
   `--scan-objects` (`--pvm-prs` for a compressed PVM); the pool is above.
2. Convert the main program's model data, which is where most of the nameless
   kinds actually point.
3. Match the rest of the pool by size and texture and hand them over with
   `--props-map`, as the waterfall is now.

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

## Looking at it

`tools/shot.ps1` captures a frame, because none of the numbers above say whether
the thing looks like Emerald Coast:

    powershell -NoProfile -ExecutionPolicy Bypass -File tools/shot.ps1 `
        -Game .tmp/build/pskatana.cue -Seconds 18 -Out .tmp/shot.png

It boots the emulator at 320x240 on the software renderer (a Vulkan or D3D11
surface comes back black from `PrintWindow`, and the software path is the honest
picture with no upscaling filter), waits, then copies the window's client area
into a PNG, trying `PrintWindow` with the DWM full-content flag, client-only and
plain before keeping whichever capture has the most distinct colours. The F10
screenshot key would be the obvious route and is not used: that means
synthesising keystrokes, and a window copy is not input.

The first frame it produced (`docs/shots/act1-first-frame.png`) is what turned
the last three sessions' guesswork into a list:

* `GND 0` under the player and `POS y` falling with the camera following it
  down: act 1 starts on the edge of its land, the shipped slice ended 48 units
  behind the start, and the player slid off that edge and fell under the
  terrain -- so the camera looked at culled backfaces and the screen was empty
  sky while 2 663 triangles were in the display list.
* The slice was far too thin to stand on: raising the land budget from 2 400 to
  3 400 triangles (322 684 bytes of 327 680) makes the ground solid past the
  start, and a step over a hole now puts the player back at the start.
* What is left is the look, and it is not the UVs. Decoding the built `.ptx`
  (`docs/shots/packed-pages.png`) shows the sand, grass, rock and water art
  reaching VRAM intact with its own CLUTs, 33 pages for 33 materials and no
  triangle left on a shared page; the UVs themselves are right too, with a
  median span of 47 of a page's 64 texels per triangle, so only 2% of triangles
  are sampling near a single texel. What was wrong was the *vertex colour*: each
  triangle still carried its texture's average colour, which made sense when one
  greyscale page stood in for all 46 and turned the beach grey-green once the
  real pages arrived, because it multiplied the art by a washed-out copy of
  itself. With white (`act1-white-vertex-colour.png`) the terrain comes up
  saturated, but the smearing survives -- so the rest is affine texture mapping
  over the handful of very large triangles that dominate the near view: 191 of
  3 985 have areas past 4 000 units squared (a 63-unit edge, up to 99), and the
  PS1 interpolates linearly across a triangle. Subdividing those at build time
  is the fix, and it is why the Dreamcast's denser mesh does not swim.
