# Getting Dreamcast data out of the disc

Everything here runs against the user's own `sa1.chd`. Nothing extracted is
committed: `.tmp/` and `data/dc/` are ignored, and the build works without them.

## 1. CHD → GDI

`tools/dcst/chd.py` can read CHD v5 directly, but the v5 hunk map is a Huffman
bitstream, so walking the hunks sequentially is guesswork. Use chdman:

```sh
chdman extractcd -i sa1.chd -o sa1.gdi -ob 'track%t.bin'
```

Sonic Adventure is a GD-ROM: the GDI we get back is

```
1 0 4 2352 track1.bin 0        low density data
2 14714 0 2352 track2.raw      audio
3 45000 4 2352 track3.bin 0    high density data (the game)
```

Sectors are raw 2352-byte mode 1, so the user data of a frame is bytes 16..2063.

## 2. ISO9660 on a GD-ROM track

Dreamcast filesystems address sectors by **absolute frame address**, not by an
LBA relative to the track. The high density track starts at frame 45000, and
every extent in a directory record is 45000 + the frame inside the track. Read
`track3.bin` at `fad - 45000`.

`tools/dcst/iso.py` handles this (`ISO(path, base_lba=45000)`). Verified against
the real disc: volume `SONIC_ADV`, 2832 files under `SONICADV/`.

## 3. PRS

Most files on the disc are PRS compressed. `tools/dcst/prs.py` implements the
decoder as specified by the decompilation's `prskit`:

    1 b        literal
    00 x y b   copy 2x+y+2 bytes from 256-b back
    01 w       copy (w&7)+2 bytes from 8192-(w>>3) back; w == 0 ends the stream
    01 w n     when w&7 is 0, copy n+1 bytes

Control bits come from the low end of a control byte; a new control byte is
read whenever the bits run out. Verified: `STG01.PRS` 1 300 946 → 1 954 056
bytes.

## 4. What is actually inside a stage PRS

`STG01.PRS` is **not** an archive of Ninja models, PVM textures and PVL
collision. It is a relocatable SH-4 code module. The decompressed image starts
with a small header and reaches a function prologue at `0x2C`:

```
00000000  48 55 50 60 00 88 09 89 01 88 09 89 02 88 0b 89
0000002c  4f 22 2f e6 7f fc 43 6e 42 2f e8 5e e3 85 ff 70
             ^^^^^ ^^^^^ sts.l pr,@-r15 / mov.l r14,@-r15
```

and its tail is a table of absolute addresses (`0c ad cd 44`, ...), which is
what a module's relocations look like. That is why the decompilation ships each
stage as *compiled C* (`modules/stg01/land1.c`, `land1_textures.c`, ...) rather
than as a binary asset: the geometry, textures and collision of Emerald Coast
are data inside the module's image, reachable only after applying its
relocations, and with no symbol table to say which `NJS_OBJECT` is the land.

So "parse `.nj` / `.pvm` / `.pvl` out of STG01.PRS" is not a format-parsing job,
it is a module-loading job:

1. parse the module header and its relocation table,
2. apply relocations to a flat image at its link address,
3. walk `NJS_OBJECT` / `NJS_MODEL` / `NJS_MESHSET` graphs (layouts are public,
   see the decomp's `sdk/ninja/`),
4. find the `land_table` and its `land_entry` list, and the texture block the
   materials point at (`PVM`/`PVR`, layouts below),
5. convert the PVL polygons, which are 16-bit and share the land's flag word
   (`WORLD_SOLID`, `WORLD_WATER`, ... in `src/collision/world.h`).

Step 4 is the hard one and is exactly what the decompilation already published
as C.

## 5. Standalone textures do exist

The disc has 442 `.PVR` files, which are the same pixel container a `.PVM`
holds. Header observed on this disc:

```
 0  'GBIX'  u32 8  u32 globalindex  (+4 bytes pad)   16 bytes
16  'PVRT'  u32 (size - 24)
24  u32 texture flags        e.g. 0x0201, 0x0400, 0x0102
28  u16 width
30  u16 height
32  pixel data
```

`SONICADV/SEA.PVR` (43 724 bytes) is 128x128 ARGB1555 with a full mipmap chain:
data 43 692 bytes against 21 845 texels x 2 = 43 690. `0GDTEX.PVR` is
256x256 at the same layout. A PVM's header section ends at its `u32` size
field + 8, and the `PVRT` block's own size field counts its 16-byte header.

**The flag word is not a bitfield.** The decompilation's PC backend reads it
as two bytes (`engine/pc/pvr.cpp`): the low byte is the pixel format --
0 ARGB1555, 1 RGB565, 2 ARGB4444, 3 YUV422 -- and the second byte is the
layout -- 0x01 twiddled, 0x02 twiddled with mipmaps, 0x03 VQ, 0x04 VQ with
mipmaps, 0x09 rectangle, 0x0B stride, 0x0D twiddled rectangle, 0x10/0x11
small VQ. So `0x0201` is ARGB1555 twiddled with mipmaps, `0x0102` is RGB565
twiddled, and `0x0400` is **ARGB1555 VQ with mipmaps** -- which is why a
128x128 page is 7 528 bytes rather than 32 KiB.

`tools/dcst/pvm.py` reads both containers and decodes 16-bit pages; it was
validated against the disc rather than assumed:

* `SONIC.PRS` parses to exactly 28 pages, the count `sonic_textures[28]` in the
decomp declares, with the artists' names (`stx_head`, `s_anakage1`, ...).
* `BEACH01.PRS` parses to exactly the 97 pages its header's count field names,
  including `m128_sand001..015` and `m128_wave001..015`.
* Every 16-bit block's length equals a mip-chain sum for its size (64x64 ->
  10 920 bytes, 128x128 -> 43 688), which is what a mis-walked block table
  would not do.
* Twiddling is a Morton interleave over exactly the bits the page size needs,
  and **y takes the low bit of each pair**, as PowerVR's `TwiddleUV` does
  (`x` and `y` swapped relative to the obvious reading). Decoded that way, a
  32x32 page's horizontally adjacent texels differ by 24 levels on average
  against 149 for texels half a page apart; decoded linearly the ratio is much
  weaker.
* Mip levels follow level 0 in the block, largest first, down to 2x2; there is
  no 1x1.

VQ pages (`0x0400`) are decoded too. A VQ block is a 256-entry codebook of 8
byte vectors, then the mip levels' index grids, then level 0's: a 128x128 page
has its level-0 indices at offset 3 414 and 7 528 bytes of payload. 33 of
BEACH01's 97 pages are VQ, and they are the ones that matter most -- sand and
wave. Decoded, `m128_sand*` gives a clean white-sand-to-turquoise shoreline
gradient and `m128_cos*` a coherent rock and coral texture, which is what
settles the format: a wrong decode of VQ data is noise, not a gradient.

With `tools/pkat/dctex.py` a page becomes a PS1 TIM:

```sh
python -m pkat.dctex --in BEACH01.PRS --prs --list
python -m pkat.dctex --in BEACH01.PRS --prs --page 4 --out sand.tim
```
