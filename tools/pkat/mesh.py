"""Mesh containers and the .gmd writer.

.gmd is deliberately the shape the PS1 renderer wants, not the shape art tools
produce: 16-bit positions, a flat colour per triangle, UVs per corner. Anything
the converter can do offline (lighting into vertex colour, triangulating strips,
building LODs) is done offline, because the console has neither the cycles nor
the RAM to do it at runtime.

Layout:
    u32 magic 'GMD2'
    u32 vert_count
    u32 tri_count
    verts: int16 x, y, z, pad                      (8 bytes)
    tris:  u16 v0, v1, v2
           u8  r, g, b, flags
           u8  u0, v0, u1, v1, u2, v2
           u16 page, u16 pad                       (20 bytes)

`page` indexes the texture page the triangle draws with, as the .ptx packs
it. Growth from GMD1 is that field, which used to be padding, so the magic
changed: an old archive now fails to load instead of drawing its triangles
with whatever page index the old padding happened to hold.
"""

import struct

GMD_MAGIC = b"GMD2"
TRI_FLAGS_NONE = 0
TRI_FLAGS_DOUBLE_SIDED = 1 << 0
TRI_FLAGS_UNLIT = 1 << 1
# Drawn but deliberately not collidable: the stage's decorative set pieces --
# grass, coral, gulls -- are things the original lets the player pass through.
TRI_FLAGS_NO_COLLIDE = 1 << 2


class Mesh:
    """Triangle soup with 16-bit positions, built in world units."""

    def __init__(self):
        self.verts = []  # list of (x, y, z)
        # (i0, i1, i2, (r, g, b), (uv0, uv1, uv2), flags, page)
        self.tris = []

    def vertex(self, x, y, z):
        self.verts.append((int(round(x)), int(round(y)), int(round(z))))
        return len(self.verts) - 1

    def tri(self, i0, i1, i2, colour=(128, 128, 128), uv=((0, 0), (0, 0), (0, 0)),
            flags=TRI_FLAGS_NONE, page=0):
        self.tris.append((i0, i1, i2, colour, uv, flags, page))

    def quad(self, i0, i1, i2, i3, colour=(128, 128, 128), uv=None,
             flags=TRI_FLAGS_NONE, page=0):
        """Two triangles from a quad wound (i0, i1, i2, i3)."""
        if uv is None:
            uv = ((0, 0), (0, 0), (0, 0), (0, 0))
        self.tri(i0, i1, i2, colour, (uv[0], uv[1], uv[2]), flags, page)
        self.tri(i0, i2, i3, colour, (uv[0], uv[2], uv[3]), flags, page)

    def bounds(self):
        xs = [v[0] for v in self.verts]
        ys = [v[1] for v in self.verts]
        zs = [v[2] for v in self.verts]
        return (min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs))

    def __len__(self):
        return len(self.tris)


def write_gmd(mesh, page_slots=None):
    """Write a mesh; `page_slots` adds each page's VRAM row to the v of its UVs.

    A 4-bit page can start only at y 0 or 256, so a page in a lower VRAM row
    carries the rest of its row in v (see `tools/pkat/atlas.py`). Every mesh
    drawn through the stage's .ptx gets that offset here, in one place, so the
    converter never has to know where its page ended up.
    """
    out = bytearray()
    out += GMD_MAGIC
    out += struct.pack("<II", len(mesh.verts), len(mesh.tris))

    for x, y, z in mesh.verts:
        out += struct.pack("<hhhH", _check16(x), _check16(y), _check16(z), 0)

    for i0, i1, i2, colour, uv, flags, page in mesh.tris:
        r, g, b = colour
        v0 = 0
        if page_slots and 0 <= page < len(page_slots):
            v0 = page_slots[page][2]
        out += struct.pack(
            "<3H10BHH",
            i0, i1, i2,
            r & 0xFF, g & 0xFF, b & 0xFF, flags,
            uv[0][0] & 0xFF, (uv[0][1] + v0) & 0xFF,
            uv[1][0] & 0xFF, (uv[1][1] + v0) & 0xFF,
            uv[2][0] & 0xFF, (uv[2][1] + v0) & 0xFF,
            page & 0xFFFF,
            0,
        )
    return bytes(out)


def _check16(value):
    if not (-32768 <= value <= 32767):
        raise ValueError(f"coordinate {value} does not fit in GTE 16-bit range")
    return int(value)


def read_gmd(data):
    """Parse a .gmd back for verification."""
    if data[:4] != GMD_MAGIC:
        raise ValueError("bad GMD magic")
    vc, tc = struct.unpack("<II", data[4:12])
    pos = 12
    verts = []
    for _ in range(vc):
        x, y, z, _pad = struct.unpack("<hhhH", data[pos:pos + 8])
        verts.append((x, y, z))
        pos += 8
    tris = []
    for _ in range(tc):
        fields = struct.unpack("<3H10BHH", data[pos:pos + 20])
        tris.append(fields)
        pos += 20
    if pos != len(data):
        raise ValueError(f"GMD has {len(data) - pos} trailing bytes")
    return verts, tris


def load_obj(path, colour=(150, 150, 150), scale=1.0):
    """Load a Wavefront OBJ into a Mesh.

    This is the artist-facing entry point: author the LOD you can afford, then
    let the converter quantise it. OBJ carries no colour, so a single colour is
    applied to every face.
    """
    verts = []
    mesh = Mesh()
    index_of = {}
    faces = []

    with open(path, "r", encoding="utf-8", errors="replace") as handle:
        for line in handle:
            parts = line.split()
            if not parts:
                continue
            if parts[0] == "v":
                x, y, z = (float(v) * scale for v in parts[1:4])
                # OBJ is right handed with +y up; PS1 view space is +z forward,
                # so z is negated to keep the mesh facing the same way.
                verts.append((x, y, -z))
            elif parts[0] == "f":
                idx = []
                for token in parts[1:]:
                    key = token.split("/")[0]
                    idx.append(int(key) - 1 if int(key) > 0 else len(verts) + int(key))
                faces.append(idx)

    for idx in faces:
        remap = []
        for i in idx:
            if i not in index_of:
                x, y, z = verts[i]
                index_of[i] = mesh.vertex(x, y, z)
            remap.append(index_of[i])
        for k in range(1, len(remap) - 1):
            mesh.tri(remap[0], remap[k], remap[k + 1], colour)

    return mesh
