"""PlayStation TIM writer and a median cut quantiser.

The PS1 loads textures as TIM files; 4-bit pages with a 16 entry CLUT are what
the port targets, because 1 MB of VRAM has to hold the framebuffers first.

A 4-bit TIM page is 256 texels wide in the GTE's UV space (u 0..255) but only
64 texels of actual image, since four texels share each VRAM halfword. That is
why the converter emits 64x64 pages: u and v then map onto the page exactly
with u = texel * 4.
"""

import struct

# TIM header constants
TIM_MAGIC = 0x00000010
MODE_4BIT = 0
MODE_8BIT = 1
MODE_16BIT = 2
MODE_24BIT = 3

PAGE_SIZE = 64  # texels per side for the 4-bit pages this pipeline emits


def quantise(pixels, colours=16):
    """Median cut over an iterable of (r, g, b).

    Returns a list of (r, g, b) of at most `colours` entries.
    """
    pixels = [tuple(p[:3]) for p in pixels]
    if not pixels:
        return [(0, 0, 0)]

    boxes = [pixels]
    while len(boxes) < colours:
        # Split the box with the widest channel spread; stop when nothing can
        # be split any further.
        best_i, best_axis, best_spread = -1, 0, -1
        for i, box in enumerate(boxes):
            if len(box) < 2:
                continue
            for axis in range(3):
                values = [p[axis] for p in box]
                spread = max(values) - min(values)
                if spread > best_spread:
                    best_i, best_axis, best_spread = i, axis, spread
        if best_i < 0 or best_spread <= 0:
            break

        box = sorted(boxes[best_i], key=lambda p: p[best_axis])
        mid = len(box) // 2
        boxes[best_i:best_i + 1] = [box[:mid], box[mid:]]

    palette = []
    for box in boxes:
        n = len(box)
        palette.append(tuple(sum(p[c] for p in box) // n for c in range(3)))
    return palette


def nearest(palette, colour):
    """Index of the closest palette entry, weighted for human luminance."""
    r, g, b = colour[:3]
    best, best_d = 0, 1 << 30
    for i, (pr, pg, pb) in enumerate(palette):
        # Weights approximate the eye's response; plain Euclidean distance
        # picks badly on a grey ramp.
        d = (r - pr) ** 2 * 2 + (g - pg) ** 2 * 4 + (b - pb) ** 2 * 3
        if d < best_d:
            best, best_d = i, d
    return best


def index_image(pixels, palette):
    """Map a flat list of (r, g, b) to palette indices."""
    return [nearest(palette, p) for p in pixels]


def pack_4bit(indices, width, height):
    """Pack palette indices two per byte, low nibble first."""
    if width % 2:
        raise ValueError("4-bit rows must be even width")
    out = bytearray()
    for y in range(height):
        row = indices[y * width:(y + 1) * width]
        for x in range(0, width, 2):
            out.append((row[x] & 0x0F) | ((row[x + 1] & 0x0F) << 4))
    return bytes(out)


def bgr555(colour, opaque=False):
    r, g, b = colour[:3]
    value = ((b >> 3) << 10) | ((g >> 3) << 5) | (r >> 3)
    if opaque:
        value |= 0x8000
    return value


def page_bytes(pixels, size=64):
    """One 4-bit page as (texel bytes, CLUT halfwords, palette).

    `texel_bytes` is `size * size / 2` bytes: two 4-bit indices per byte, four
    per VRAM halfword. That also fixes the width a TIM's image block reports:
    four texels share a halfword, so a 64 texel page is 16 halfwords wide.
    """
    palette = quantise(pixels, 16)
    if len(palette) < 16:
        palette += [palette[-1]] * (16 - len(palette))
    indices = index_image(pixels, palette)
    texels = pack_4bit(indices, size, size)
    clut = b"".join(struct.pack("<H", bgr555(c)) for c in palette)
    return texels, clut, palette


def build_4bit_tim(pixels, width=None, height=None, vram=(640, 0),
                   clut_vram=(640, 480), palette=None):
    """Build a complete TIM file from a flat (r, g, b) pixel list.

    `palette` lets a caller choose the colours -- a texture with transparent
    border texels, say, wants its palette built from what is visible while the
    whole page still has to be indexed.
    """
    width = width or PAGE_SIZE
    height = height or PAGE_SIZE
    if len(pixels) != width * height:
        raise ValueError(f"expected {width * height} pixels, got {len(pixels)}")

    if palette is None:
        palette = quantise(pixels, 16)
    if len(palette) < 16:
        # Pad the palette with the last colour so CLUT uploads stay a fixed
        # size and index 0 is always valid.
        palette += [palette[-1]] * (16 - len(palette))

    indices = index_image(pixels, palette)
    texels = pack_4bit(indices, width, height)

    clut = b"".join(struct.pack("<H", bgr555(c)) for c in palette)

    out = bytearray()
    out += struct.pack("<I", TIM_MAGIC)
    out += struct.pack("<I", MODE_4BIT)  # version 0, mode 0

    # CLUT block
    out += struct.pack("<IHHHH", 12 + len(clut), clut_vram[0], clut_vram[1], 16, 1)
    out += clut

    # Image block. Width is in VRAM halfwords, not texels: a 4-bit page packs
    # four texels into each one, so a 64 texel page is 16 halfwords wide.
    # `LoadImage` copies exactly width * height halfwords, so reporting 64
    # here would read three quarters of the block past its end.
    out += struct.pack("<IHHHH", 12 + len(texels), vram[0], vram[1],
                       width // 4, height)
    out += texels

    return bytes(out)


def read_tim_summary(data):
    """Minimal sanity parser used by the build script's verification step."""
    magic, flags = struct.unpack("<II", data[:8])
    if magic != TIM_MAGIC:
        raise ValueError(f"bad TIM magic 0x{magic:08x}")
    mode = flags & 7
    pos = 8
    blocks = {}
    for name in ("clut", "image"):
        size, x, y, w, h = struct.unpack("<IHHHH", data[pos:pos + 12])
        blocks[name] = {"x": x, "y": y, "w": w, "h": h, "size": size}
        pos += size
    if pos != len(data):
        raise ValueError(f"TIM has {len(data) - pos} trailing bytes")
    return {"mode": mode, "blocks": blocks}
