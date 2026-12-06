"""Packing the land's texture pages for VRAM, and the .ptx that describes them.

Emerald Coast's land names 46 textures. A single page had to stand in for all
of them, which cost the stage its own art. The PS1 can draw a different page per
primitive for free -- `tpage` and `clut` live in every polygon packet -- so the
only real constraints are VRAM and the archive budget, and both are cheap at
64x64 4-bit: 2 KB a page.

Layout (`.ptx`):

    u32 magic 'PTX2'
    u16 page_count
    u16 repeat          how many times each page repeats its tile, each way
    per page, 20 bytes:
        u16 vx, vy          VRAM position of the page, in halfwords and lines
        u16 cx, cy          VRAM position of its 16 entry CLUT
        u16 w, h            size of the page's *tile* in texels (64 x 64)
        u32 data_off        bytes from the end of the directory to the texels
        u32 clut_off        bytes from the end of the directory to the CLUT

VRAM plan. Two 320x240 framebuffers cover x 0..319 for the whole height, so
pages start at x 320. A 4-bit tile is 16 halfwords wide but the GPU addresses a
page through a 64 halfword window, so each page gets its own window at a
multiple of 64 halfwords: 10 per row. A page is `repeat` tiles tall, which is
2 here, so there are four page rows and 40 slots. The row stops at x 944
because the debug font is uploaded to (960, 0) by FntLoad and is 256 lines
tall; an 11th window put the stage's art on top of the HUD's glyphs.

A page's art is 128 texels wide, which is half of its 256 texel window, so its
CLUT goes in the half of the window it does not use: 16 entries at a multiple
of 16 halfwords, on the page's first line. Nothing else lives there, and it
leaves the strip below the framebuffers alone.

Why a page repeats its tile. Ninja stores a triangle's UVs as texel coordinates
into a *repeating* texture -- u runs to the thousands on this beach -- while a
PS1 polygon carries 8-bit u,v and interpolates them once, across the triangle.
One 64 texel tile per page therefore shows exactly one tile per triangle, and a
triangle that straddles the tile's edge has corners on opposite sides of it:
the interpolation runs backwards through the texture, which is what drew the
beach as diagonal bands.

The GPU can tpage only at y 0 or 256, so a page cannot simply own a 256 line
block of one texture; and a texture window, which would let one tile repeat in
hardware, is global state that every polygon in the frame would have to be
sequenced around. Replicating the tile 2x2 in VRAM as it is uploaded has
neither problem: the archive still holds one 2 KB copy, the loader writes it
four times, and u,v 0..127 address two whole repeats with no extra state. The
cost is 8 KB of VRAM a page instead of 2, which 40 pages fit easily.
"""

import struct

from . import tim

PTX_MAGIC = b"PTX2"
PAGE = 64                          # texel size of one tile
REPEAT = 2                         # tiles per page, each way
BLOCK = PAGE * REPEAT              # texels a page addresses, u,v 0..BLOCK-1

PAGE_X0 = 320                      # right of both framebuffers
PAGE_WINDOW = 64                   # halfwords per tpage window
FONT_X0 = 960                      # FntLoad(960, 0): the debug font's page
PER_ROW = (FONT_X0 - PAGE_X0) // PAGE_WINDOW   # 10, ending at x 944
ROWS = 512 // BLOCK                # 4
SLOTS = PER_ROW * ROWS             # 40

CLUT_GAP = BLOCK // 4              # halfwords the page's art leaves free

HEADER = 8
DIRECTORY = 20


def slot(index):
    """VRAM position of page `index`: (halfword x, line y)."""
    if index >= SLOTS:
        raise ValueError(f"page {index} is past the {SLOTS} slots VRAM has")
    return (PAGE_X0 + (index % PER_ROW) * PAGE_WINDOW,
            (index // PER_ROW) * BLOCK)


def v_offset(index):
    """The lines a page's own row adds to its v, given the tpage's y base.

    `getTPage` can only put a page at y 0 or 256, so a page in a lower row has
    to carry the offset in its own v coordinates; the loader and `write_gmd`
    apply it so every UV still starts at 0 for the artist's art.
    """
    return slot(index)[1] & 0xFF


def clut_slot(index):
    """VRAM position of page `index`'s CLUT: 16 entries, 16 aligned.

    It sits beside the page's own art, in the unused half of its window, so a
    page's palette travels with it and no strip of VRAM has to be reserved.
    """
    vx, vy = slot(index)
    return (vx + CLUT_GAP, vy)


def choose(land, limit):
    """The pages to keep: the ones the most triangles use, as (index, count)."""
    ranked = sorted(range(len(land.page_names)),
                    key=lambda i: (-land.page_counts[i], land.page_names[i]))
    return [(i, land.page_counts[i]) for i in ranked[:limit]]


def build(pages, land, limit=32, size=PAGE, extras=()):
    """Build a .ptx from the land's pages and remap its triangles.

    Pages that no decoded PVM page backs -- or that fall past `limit` -- are
    folded into the most used page, which is what a hardware budget does: the
    stage keeps one texture per surface it can afford and reuses the nearest
    one for the rest. Returns (bytes, report lines).

    `extras` are further meshes whose page indices already live in the land's
    page namespace (the player model, whose pages were appended to it). They
    are remapped by the same table, so one .ptx serves the whole frame.
    """
    source = {name: pixels for name, pixels in pages.items() if pixels}
    usable = [entry for entry in choose(land, len(land.page_names))
              if land.page_names[entry[0]] in source]
    if not usable:
        raise ValueError("no texture page for any of the land's materials")

    kept = usable[:min(limit, SLOTS)]
    remap = {old: new for new, (old, _count) in enumerate(kept)}
    fallback = kept[0][1]

    body = bytearray()
    directory = bytearray()
    for new, (old, _count) in enumerate(kept):
        name = land.page_names[old]
        width, height, pixels = source[name]
        if (width, height) != (size, size):
            from . import dctex
            pixels = dctex.resize_box(pixels, width, height, size, size)
        pixels = [(r, g, b, a) for r, g, b, a in pixels]
        texels, clut, _palette = tim.page_bytes(pixels, size)

        vx, vy = slot(new)
        cx, cy = clut_slot(new)
        data_off = len(body)
        body += texels
        clut_off = len(body)
        body += clut
        directory += struct.pack("<HHHHHHII", vx, vy, cx, cy, size, size,
                                 data_off, clut_off)

    # What each page can address: u,v 0..BLOCK-1, with the page's row already
    # taken off v. The converter fits every triangle's texel UVs to this.
    land.page_slots = [(BLOCK - 1, BLOCK - 1, v_offset(new))
                       for new in range(len(kept))]

    dropped = 0
    shared = remap.get(fallback, 0)
    for target_mesh in [land.mesh, *extras]:
        for index, tri in enumerate(target_mesh.tris):
            target = remap.get(tri[6])
            if target is None:
                target = shared
                dropped += 1
            target_mesh.tris[index] = tri[:6] + (target,)

    out = bytearray()
    out += PTX_MAGIC
    out += struct.pack("<HH", len(kept), REPEAT)
    out += directory
    out += body

    lines = [f"textures: {len(kept)} of {len(land.page_names)} pages kept, "
             f"{len(out)} bytes, {dropped} triangles on the shared page",
             f"  pages are {REPEAT}x{REPEAT} tiles of {size}, so u,v reach "
             f"{BLOCK}"]
    for (old, count) in kept[:6]:
        lines.append(f"  {land.page_names[old]:14s} {count:5d} triangles")
    return bytes(out), lines


def read_ptx(data):
    """Parse a .ptx back, for the build's verification step."""
    if data[:4] != PTX_MAGIC:
        raise ValueError("bad PTX magic")
    count, repeat = struct.unpack("<HH", data[4:8])
    if count == 0 or count > SLOTS:
        raise ValueError(f"{count} pages is not a page count")
    if repeat < 1 or repeat > 4:
        raise ValueError(f"{repeat} tiles a page is not a page layout")
    base = HEADER + DIRECTORY * count
    pages = []
    for i in range(count):
        at = HEADER + i * DIRECTORY
        vx, vy, cx, cy, width, height, data_off, clut_off = struct.unpack(
            "<HHHHHHII", data[at:at + DIRECTORY])
        if vx % PAGE_WINDOW:
            raise ValueError(f"page {i} starts mid-window at x {vx}")
        if vy % (height * repeat):
            raise ValueError(f"page {i} starts between page rows at y {vy}")
        if cx % 16:
            raise ValueError(f"page {i}'s CLUT starts mid-entry at x {cx}")
        if vy + height * repeat > 512:
            raise ValueError(f"page {i} runs past the bottom of VRAM")
        for offset, length, what in ((data_off, width * height // 2, "texels"),
                                     (clut_off, 32, "clut")):
            if base + offset + length > len(data):
                raise ValueError(f"page {i}'s {what} run past the file")
        pages.append({"vram": (vx, vy), "clut": (cx, cy),
                      "size": (width, height), "repeat": repeat})
    return pages
