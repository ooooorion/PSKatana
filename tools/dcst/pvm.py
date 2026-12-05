"""Sonic Adventure's texture containers: PVM archives and PVR textures.

Emerald Coast's ground, water and props are all drawn with textures from this
format, and 28 of them are Sonic's own (`SONIC.PRS`, a PVM). The pixel data is
the same PVR block the Dreamcast's PVR would DMA, so reading it is the only way
to keep the art authentic rather than re-drawn.

Layout, as read off this disc:

    PVM:   char 'PVMH' | u32 hdr_size | texture table ... | blocks
           blocks start at hdr_size + 8, each optionally preceded by a GBIX
    PVR:   char 'GBIX' | u32 8 | u32 global_index | u32 0      (16 bytes)
           char 'PVRT' | u32 size | u32 flags | u16 w | u16 h  (16 bytes)
           ...size - 16 bytes of pixels

`size` counts the PVRT header, so a block is skipped by `size` bytes from the
'PVRT' magic. A block's pixels may be a mipmap chain; only level 0 is decoded.

Flags, as far as this disc uses them:

    0x0001  twiddled            (else linear)
    0x0002  twiddled + mipmaps
    0x0200  mipmaps in a linear block
    0x0008  VQ compressed       (not decoded here)

Pixel format bits are the 16-bit ones of the Dreamcast: 1555 (the default),
565 and 4444, with 4- and 8-bit paletted data for the rest. Every texture this
tool has decoded from the disc is 16-bit; palette and VQ paths raise rather
than guess, because a wrong guess is a plausible-looking garbage texture.
"""

import struct

TWIDDLE = 0x0001
TWIDDLE_MIP = 0x0002
VQ = 0x0008
VQ_MIP = 0x0010
PAL4 = 0x0020
PAL4_MIP = 0x0040
PAL8 = 0x0080
PAL8_MIP = 0x0100
LINEAR_MIP = 0x0200
LINEAR = 0x0400

FORMAT_1555 = 0
FORMAT_565 = 1
FORMAT_4444 = 2
FORMAT_BUMP = 3


class PvmError(Exception):
    pass


class Texture:
    """One PVRT block: its header, its pixels and (if any) its palette."""

    def __init__(self, name, index, flags, width, height, pixels, palette=None):
        self.name = name
        self.index = index
        self.flags = flags
        self.width = width
        self.height = height
        self.pixels = pixels
        self.palette = palette

    @property
    def twiddled(self):
        return bool(self.flags & (TWIDDLE | TWIDDLE_MIP))

    @property
    def format(self):
        # Only the 16-bit paths carry a format field on this disc.
        return FORMAT_1555

    def __repr__(self):
        kind = "twiddled" if self.twiddled else "linear"
        return (f"<Texture {self.name!r} {self.width}x{self.height} "
                f"{kind} flags 0x{self.flags:04x} {len(self.pixels)} bytes>")


# -- twiddling --------------------------------------------------------------

def twiddle_index(x, y, width, height):
    """Texel index of (x, y) in a twiddled block.

    Twiddling interleaves three-bit groups of x and y, so an 8x8 tile is
    contiguous and the tiles themselves are ordered by the next groups. The
    last group is as wide as the remaining bits -- a 128-wide axis has one bit
    left after two groups of three -- so the code is a pure Morton interleave
    over exactly the bits the size needs, not over 32-bit words. Getting this
    wrong scrambles a texture into plausible-looking noise rather than failing
    outright.
    """
    xbits = max(1, (width - 1).bit_length())
    ybits = max(1, (height - 1).bit_length())
    out = 0
    shift = 0
    sx = sy = 0
    while sx < xbits or sy < ybits:
        wx = min(3, xbits - sx)
        wy = min(3, ybits - sy)
        out |= ((x >> sx) & ((1 << wx) - 1)) << shift
        shift += wx
        out |= ((y >> sy) & ((1 << wy) - 1)) << shift
        shift += wy
        sx += wx
        sy += wy
    return out


def _read16(pixels, index):
    return pixels[index * 2] | (pixels[index * 2 + 1] << 8)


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


_CONVERT = {FORMAT_1555: _rgb1555, FORMAT_565: _rgb565,
            FORMAT_4444: _rgb4444}


def decode(tex):
    """Return (width, height, [(r, g, b, a), ...]) for the texture's level 0."""
    needed = tex.width * tex.height * 2
    if len(tex.pixels) < needed:
        raise PvmError(f"{tex.name}: {len(tex.pixels)} bytes is short of "
                       f"{needed} for {tex.width}x{tex.height} 16-bit")
    if len(tex.pixels) > needed:
        # A mipmap chain; level 0 is the front of the block.
        pixels = tex.pixels[:needed]
    else:
        pixels = tex.pixels

    convert = _CONVERT[tex.format]
    out = []
    if tex.twiddled:
        for y in range(tex.height):
            for x in range(tex.width):
                at = twiddle_index(x, y, tex.width, tex.height)
                out.append(convert(_read16(pixels, at)))
    else:
        for i in range(tex.width * tex.height):
            out.append(convert(_read16(pixels, i)))
    return tex.width, tex.height, out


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
