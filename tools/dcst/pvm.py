"""Sonic Adventure's texture containers: PVM archives and PVR textures.

Emerald Coast's ground, water and props are all drawn with textures from this
format, and 28 of them are Sonic's own (`SONIC.PRS`, a PVM). The pixel data is
the same PVR block the Dreamcast's PVR hardware decodes, so reading it is the
only way to keep the art authentic rather than re-drawn.

Layout, as read off this disc:

    PVM:   char 'PVMH' | u32 hdr_size | texture table ... | blocks
           blocks start at hdr_size + 8, each optionally preceded by a GBIX
    PVR:   char 'GBIX' | u32 8 | u32 global_index | u32 0      (16 bytes)
           char 'PVRT' | u32 size | u32 flags | u16 w | u16 h  (16 bytes)
           ...size - 16 bytes of texels

`size` counts the PVRT header, so a block is skipped by `size` bytes from the
'PVRT' magic. That is why a VQ block is 7 528 bytes for a 128x128 page: its
texels are a codebook, not one 16-bit word each.

The flags word is not a bitfield of independent switches. Its two low bytes
say what the texels are, and this module follows the decompilation's own PC
backend (`engine/pc/pvr.cpp`) for both:

    byte 0  0 ARGB1555, 1 RGB565, 2 ARGB4444, 3 YUV422
    byte 1  0x01 twiddled        0x02 twiddled + mipmaps
            0x03 VQ              0x04 VQ + mipmaps
            0x09 rectangle       0x0b rectangle with stride
            0x0d twiddled rectangle
            0x10 small VQ        0x11 small VQ + mipmaps

The rest of the word is not read by any loader on this disc.

Twiddling is Morton order with **y's bit first**: the PVR hardware's own
`TwiddleUV` (PowerVR's PVRTDecompress) and `pvr.cpp`'s `twiddle` agree on that
bit order, and decoding with x first shears the image into diagonal blocks.
A non-square twiddled texture is squares of its shorter side, laid along its
longer one.

Mipmaps lie **after** level 0 for every block this disc was checked against:
level 0 first, then each smaller level, down to 2x2 (the 1x1 level is not
stored). `decode` reads level 0 and ignores the rest.

VQ is a 256-entry codebook of 8-byte codes, each code four texels of a 2x2
block, followed by one index byte per 2x2 block, twiddled. With mipmaps the
codebook comes first, then the smaller levels' bytes, then level 0's grid -
which is why VQ's level 0 sits near the end of the block rather than at its
front.
"""

import struct

# Pixel formats: the flags word's low byte.
ARGB1555 = 0
RGB565 = 1
ARGB4444 = 2
YUV422 = 3

# Data layouts: the flags word's second byte.
TWIDDLED = 0x01
TWIDDLED_MIPS = 0x02
VQ = 0x03
VQ_MIPS = 0x04
RECTANGLE = 0x09
STRIDE = 0x0B
TWIDDLED_RECTANGLE = 0x0D
SMALL_VQ = 0x10
SMALL_VQ_MIPS = 0x11
TWIDDLED_MIPS_ALT = 0x12

VQ_LAYOUTS = (VQ, VQ_MIPS, SMALL_VQ, SMALL_VQ_MIPS)
MIP_LAYOUTS = (TWIDDLED_MIPS, TWIDDLED_MIPS_ALT, VQ_MIPS, SMALL_VQ_MIPS)
STRIDED_LAYOUTS = (RECTANGLE, STRIDE)


class PvmError(Exception):
    pass


class Texture:
    """One PVRT block: its header, its texels and (if any) its palette."""

    def __init__(self, name, index, flags, width, height, pixels, palette=None):
        self.name = name
        self.index = index
        self.flags = flags
        self.width = width
        self.height = height
        self.pixels = pixels
        self.palette = palette

    @property
    def pixel_format(self):
        return self.flags & 0xFF

    @property
    def layout(self):
        return (self.flags >> 8) & 0xFF

    @property
    def vq(self):
        return self.layout in VQ_LAYOUTS

    @property
    def mips(self):
        return self.layout in MIP_LAYOUTS

    @property
    def strided(self):
        return self.layout in STRIDED_LAYOUTS

    def __repr__(self):
        return (f"<Texture {self.name!r} {self.width}x{self.height} "
                f"format {self.pixel_format} layout 0x{self.layout:02x} "
                f"{len(self.pixels)} bytes>")


# -- twiddling --------------------------------------------------------------

def twiddle(x, y, side):
    """Morton index of (x, y) in a twiddled square. y's bit goes first."""
    at = 0
    bit = 0
    mask = 1
    while mask < side:
        if y & mask:
            at |= 1 << bit
        bit += 1
        if x & mask:
            at |= 1 << bit
        bit += 1
        mask <<= 1
    return at


def twiddle_index(x, y, width, height):
    """Texel index of (x, y) in a twiddled block of any shape.

    A rectangle is stored as squares of its shorter side, in a row along its
    longer one, which is what the PVR's own decoder does.
    """
    side = min(width, height)
    square = y // side if height > width else x // side
    return square * side * side + twiddle(x % side, y % side, side)


# -- texel conversion -------------------------------------------------------

def _rgb1555(value):
    r = (value >> 10) & 0x1F
    g = (value >> 5) & 0x1F
    b = value & 0x1F
    a = (value >> 15) & 1
    return ((r << 3) | (r >> 2), (g << 3) | (g >> 2), (b << 3) | (b >> 2),
            0xFF if a else 0x00)


def _rgb565(value):
    r = (value >> 11) & 0x1F
    g = (value >> 5) & 0x3F
    b = value & 0x1F
    return ((r << 3) | (r >> 2), (g << 2) | (g >> 4), (b << 3) | (b >> 2), 0xFF)


def _rgb4444(value):
    r = (value >> 8) & 0x0F
    g = (value >> 4) & 0x0F
    b = value & 0x0F
    a = (value >> 12) & 0x0F
    return (r * 17, g * 17, b * 17, a * 17)


def _yuv422(w0, w1):
    """Two texels from a pair of words: U and Y0, then V and Y1."""
    u = (w0 & 0xFF) - 128
    v = (w1 & 0xFF) - 128
    out = []
    for y in (w0 >> 8, w1 >> 8):
        out.append((_clamp(y + 1.402 * v), _clamp(y - 0.344 * u - 0.714 * v),
                    _clamp(y + 1.772 * u), 0xFF))
    return out


def _clamp(value):
    return max(0, min(255, int(value)))


_CONVERT = {ARGB1555: _rgb1555, RGB565: _rgb565, ARGB4444: _rgb4444}


def _read16(pixels, index):
    return pixels[index * 2] | (pixels[index * 2 + 1] << 8)


def _codebook_size(tex):
    """How many codes a VQ block's codebook holds."""
    if tex.layout in (SMALL_VQ, SMALL_VQ_MIPS):
        if tex.width <= 16:
            return 16
        if tex.width == 32:
            return 64 if tex.mips else 32
        if tex.width == 64 and not tex.mips:
            return 128
    return 256


def _level_offset(tex):
    """Bytes between the block's texels and its largest level.

    For a plain texture that is 0: level 0 is at the front. A VQ block holds
    its codebook (and, with mipmaps, the smaller levels' index bytes) first.
    """
    if not tex.vq:
        return 0
    offset = _codebook_size(tex) * 8
    if tex.mips:
        offset += 1
        side = 2
        while side < tex.width:
            offset += (side // 2) * (side // 2)
            side <<= 1
    return offset


def decode(tex):
    """Return (width, height, [(r, g, b, a), ...]) for the texture's level 0."""
    width, height = tex.width, tex.height
    if width < 1 or height < 1:
        raise PvmError(f"{tex.name}: {width}x{height} is not a texture")
    offset = _level_offset(tex)

    if tex.vq:
        codes = _codebook_size(tex)
        need = offset + (width // 2) * (height // 2)
        if len(tex.pixels) < need:
            raise PvmError(f"{tex.name}: {len(tex.pixels)} bytes is short of "
                           f"{need} for {width}x{height} VQ")
        if width % 2 or height % 2:
            raise PvmError(f"{tex.name}: a VQ texture cannot be odd-sized")
        pixel = tex.pixel_format
        if pixel == YUV422:
            convert = None
        elif pixel in _CONVERT:
            convert = _CONVERT[pixel]
        else:
            raise PvmError(f"{tex.name}: pixel format {pixel} is not decoded")
        grid = tex.pixels[offset:]
        out = [None] * (width * height)
        for y in range(0, height, 2):
            for x in range(0, width, 2):
                code = grid[twiddle_index(x // 2, y // 2, width // 2, height // 2)]
                at = (code % codes) * 8
                entry = tex.pixels[at:at + 8]
                if len(entry) < 8:
                    raise PvmError(f"{tex.name}: code {code} is past the codebook")
                words = struct.unpack("<4H", entry)
                if convert is None:
                    top, bottom = _yuv422(words[0], words[2])
                    low_top, low_bottom = _yuv422(words[1], words[3])
                    quads = (top, low_top, bottom, low_bottom)
                else:
                    quads = tuple(convert(word) for word in words)
                out[y * width + x] = quads[0]
                out[y * width + x + 1] = quads[2]
                out[(y + 1) * width + x] = quads[1]
                out[(y + 1) * width + x + 1] = quads[3]
        return width, height, out

    needed = width * height * 2
    if len(tex.pixels) < needed:
        raise PvmError(f"{tex.name}: {len(tex.pixels)} bytes is short of "
                       f"{needed} for {width}x{height} 16-bit")
    pixels = tex.pixels[:needed]

    pixel = tex.pixel_format
    if pixel == YUV422:
        convert = None
    elif pixel in _CONVERT:
        convert = _CONVERT[pixel]
    else:
        raise PvmError(f"{tex.name}: pixel format {pixel} is not decoded")

    twiddled = tex.layout in (TWIDDLED, TWIDDLED_MIPS, TWIDDLED_MIPS_ALT,
                              TWIDDLED_RECTANGLE)
    out = []
    if convert is not None:
        for y in range(height):
            for x in range(width):
                at = twiddle_index(x, y, width, height) if twiddled else y * width + x
                out.append(convert(_read16(pixels, at)))
        return width, height, out

    # YUV422: one U/V pair covers two texels.
    for y in range(height):
        for x in range(width):
            at = twiddle_index(x, y, width, height) if twiddled else y * width + x
            if x & 1:
                out.append(out[-1])
                continue
            other = (twiddle_index(x + 1, y, width, height) if twiddled
                     else at + 1)
            pair = _yuv422(_read16(pixels, at), _read16(pixels, other))
            out.append(pair[0])
    return width, height, out


# -- containers -------------------------------------------------------------

def _names(header):
    """The texture names in a PVM's header section, in table order.

    The table is fixed-width records with a NUL-padded name each. Rather than
    hardcode the record size for every PVM on the disc, take every printable
    run -- the names are the only strings in the section.
    """
    out = []
    run = bytearray()
    for byte in header:
        if 32 <= byte < 127:
            run.append(byte)
        else:
            if len(run) >= 3:
                out.append(run.decode("ascii"))
            run.clear()
    if len(run) >= 3:
        out.append(run.decode("ascii"))
    return out


def read_blocks(data, names=None):
    """Walk GBIX/PVRT/PVP blocks from `data` and return the textures."""
    textures = []
    pos = 0
    index = None
    palette = None

    while pos + 8 <= len(data):
        magic = data[pos:pos + 4]

        if magic == b"GBIX":
            index = struct.unpack_from("<I", data, pos + 8)[0]
            pos += 16
            continue

        if magic == b"PVRT":
            if pos + 16 > len(data):
                raise PvmError(f"truncated PVRT header at {pos}")
            size = struct.unpack_from("<I", data, pos + 4)[0]
            flags, width, height = struct.unpack_from("<IHH", data, pos + 8)
            if size < 16 or pos + size > len(data):
                raise PvmError(f"PVRT at {pos} claims {size} bytes, "
                               f"past the end of {len(data)}")
            name = names[len(textures)] if names and len(names) > len(textures) else ""
            textures.append(Texture(name, index, flags, width, height,
                                    data[pos + 16:pos + size], palette))
            pos += size
            continue

        if magic == b"PVPL" or magic == b"PVP ":
            # A palette block: a GBIX index, then the colours as 16-bit words.
            size = struct.unpack_from("<I", data, pos + 4)[0]
            palette = data[pos + 12:pos + size] if size > 12 else None
            pos += max(size, 12)
            continue

        # Anything else: skip a word at a time until the next block. The
        # section is word aligned, and a stray 0x00000000 is normal padding.
        pos += 4

    return textures


def read_pvm(data):
    """Parse a whole PVM. Returns its textures in archive order."""
    if data[:4] != b"PVMH":
        raise PvmError("not a PVM (no PVMH magic)")
    hdr_size = struct.unpack_from("<I", data, 4)[0]
    if hdr_size < 8 or hdr_size > len(data):
        raise PvmError(f"PVM header section is {hdr_size} bytes")
    names = _names(data[12:hdr_size])
    return read_blocks(data[hdr_size:], names)


def read_pvr(data):
    """Parse a single PVR (one GBIX/PVRT pair)."""
    textures = read_blocks(data)
    if not textures:
        raise PvmError("no PVRT block found")
    return textures[0]
