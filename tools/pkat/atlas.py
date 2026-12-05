"""Packing the land's texture pages for VRAM, and the .ptx that describes them.

Emerald Coast's land names 46 textures. A single page had to stand in for all
of them, which cost the stage its own art. The PS1 can draw a different page per
primitive for free -- `tpage` and `clut` live in every polygon packet -- so the
only real constraints are VRAM and the archive budget, and both are cheap at
64x64 4-bit: 2 KB a page.

Layout (`.ptx`):

    u32 magic 'PTX1'
    u16 page_count
    u16 reserved
    per page, 20 bytes:
        u16 vx, vy          VRAM position of the page, in halfwords and lines
        u16 cx, cy          VRAM position of its 16 entry CLUT
        u16 w, h            size in texels (64 x 64)
        u32 data_off        bytes from the end of the directory to the texels
        u32 clut_off        bytes from the end of the directory to the CLUT

VRAM plan. Two 320x240 framebuffers cover x 0..319 for the whole height, so
pages start at x 320. A 4-bit page is 16 halfwords wide but the GPU addresses
it through a 64 halfword window (u 0..255, four texels a halfword), so each page
gets its own window at a multiple of 64: 10 per row, 8 rows, 80 pages, and u
starts at 0 for every one of them. The row stops at x 944 because the debug
font is uploaded to (960, 0) by FntLoad and is 256 lines tall; an 11th window
put the stage's art on top of the HUD's glyphs. CLUTs go in the strip below the
framebuffers, 16 entries at a time.

Keeping the pages sparse is deliberate. Several pages could share a window with
u offset by 64 per page, which would fit four times as many, but then every UV
carries an offset the converter has to add and a mistake in it reads a
neighbouring texture. 80 slots is more than the stage uses.
"""

import struct

from . import tim

PTX_MAGIC = b"PTX1"
PAGE = 64

PAGE_X0 = 320                     # right of both framebuffers
PAGE_WINDOW = 64                  # halfwords per tpage window
FONT_X0 = 960                     # FntLoad(960, 0): the debug font's page
PER_ROW = (FONT_X0 - PAGE_X0) // PAGE_WINDOW   # 10, ending at x 944
ROWS = 512 // PAGE       # 8
SLOTS = PER_ROW * ROWS    # 80

CLUT_Y0 = 480                     # free strip below the framebuffers
CLUTS_PER_ROW = 1024 // 16        # 64

HEADER = 8
DIRECTORY = 20


def slot(index):
    """VRAM position of page `index`: (halfword x, line y)."""
    if index >= SLOTS:
        raise ValueError(f"page {index} is past the {SLOTS} slots VRAM has")
    return (PAGE_X0 + (index % PER_ROW) * PAGE_WINDOW,
            (index // PER_ROW) * PAGE)


def clut_slot(index):
    """VRAM position of page `index`'s CLUT: 16 entries, 16 aligned."""
    return ((index % CLUTS_PER_ROW) * 16, CLUT_Y0 + index // CLUTS_PER_ROW)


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

    kept = usable[:limit]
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
    out += struct.pack("<HH", len(kept), 0)
    out += directory
    out += body

    lines = [f"textures: {len(kept)} of {len(land.page_names)} pages kept, "
             f"{len(out)} bytes, {dropped} triangles on the shared page"]
    for (old, count) in kept[:6]:
        lines.append(f"  {land.page_names[old]:14s} {count:5d} triangles")
    return bytes(out), lines


def read_ptx(data):
    """Parse a .ptx back, for the build's verification step."""
    if data[:4] != PTX_MAGIC:
        raise ValueError("bad PTX magic")
    count, _reserved = struct.unpack("<HH", data[4:8])
    if count == 0 or count > SLOTS:
        raise ValueError(f"{count} pages is not a page count")
    base = HEADER + DIRECTORY * count
    pages = []
    for i in range(count):
        at = HEADER + i * DIRECTORY
        vx, vy, cx, cy, width, height, data_off, clut_off = struct.unpack(
            "<HHHHHHII", data[at:at + DIRECTORY])
        if vx % PAGE_WINDOW:
            raise ValueError(f"page {i} starts mid-window at x {vx}")
        if cx % 16:
            raise ValueError(f"page {i}'s CLUT starts mid-entry at x {cx}")
        for offset, length, what in ((data_off, width * height // 2, "texels"),
                                     (clut_off, 32, "clut")):
            if base + offset + length > len(data):
                raise ValueError(f"page {i}'s {what} run past the file")
        pages.append({"vram": (vx, vy), "clut": (cx, cy),
                      "size": (width, height)})
    return pages
