"""Collision container and the .col writer.

A .col is the world's solid triangles, quantised to 16-bit coordinates and
bucketed into a uniform grid so the player only ever tests a handful of
triangles. Ground and wall queries both read from it.

Layout:
    u32 magic 'COL1'
    i32 origin_x, origin_z          world position of grid cell (0, 0)
    u32 cell                        world units per cell
    u32 cells_x, cells_z
    u32 tri_count, id_count
    cells:   u16 first, u16 count   into tri ids
    ids:     u16 * id_count         triangle indices per cell
    tris:    i16 x0,y0,z0, x1,y1,z1, x2,y2,z2   (relative to origin)
             u16 flags
"""

import struct

COL_MAGIC = b"COL1"

# Per-triangle behaviour, matching ground flags in the decompilation's world
# data closely enough to be translated later.
COL_SOLID = 1 << 0    # blocks movement
COL_GROUND = 1 << 1   # can be stood on
COL_WATER = 1 << 2
COL_DEATH = 1 << 3

GRID_CELL = 256


class ColWorld:
    def __init__(self, triangles, cell=GRID_CELL):
        """`triangles` is a list of ((x, y, z) * 3, flags)."""
        self.triangles = []
        for tri, flags in triangles:
            self.triangles.append(tuple(tri) + (flags,))
        self.cell = cell

        xs = [p[0] for tri in self.triangles for p in tri[:3]]
        zs = [p[2] for tri in self.triangles for p in tri[:3]]
        self.origin_x = int(min(xs)) if xs else 0
        self.origin_z = int(min(zs)) if zs else 0
        max_x = int(max(xs)) if xs else 0
        max_z = int(max(zs)) if zs else 0

        self.cells_x = max(1, (max_x - self.origin_x) // cell + 1)
        self.cells_z = max(1, (max_z - self.origin_z) // cell + 1)

        # Bucket each triangle into every cell its XZ bounding box touches.
        buckets = [[] for _ in range(self.cells_x * self.cells_z)]
        for index, tri in enumerate(self.triangles):
            min_cx, max_cx = self._cell_range([p[0] for p in tri[:3]],
                                              self.origin_x, self.cells_x)
            min_cz, max_cz = self._cell_range([p[2] for p in tri[:3]],
                                              self.origin_z, self.cells_z)
            for cz in range(min_cz, max_cz + 1):
                for cx in range(min_cx, max_cx + 1):
                    buckets[cz * self.cells_x + cx].append(index)

        self.cells = []
        self.ids = []
        for bucket in buckets:
            if len(bucket) > 0xFFFF:
                raise ValueError("too many triangles in one cell")
            self.cells.append((len(self.ids), len(bucket)))
            self.ids.extend(bucket)

    def _cell_range(self, values, origin, cells):
        """The cell indices a span of one axis touches.

        Each axis has its own origin: using the x origin for z only happened
        to work while the generated level was centred on the same value in
        both.
        """
        lo = int((min(values) - origin) // self.cell)
        hi = int((max(values) - origin) // self.cell)
        lo = max(0, min(lo, cells - 1))
        hi = max(0, min(hi, cells - 1))
        return lo, hi

    def __len__(self):
        return len(self.triangles)


def write_col(world):
    out = bytearray()
    out += COL_MAGIC
    out += struct.pack("<ii", world.origin_x, world.origin_z)
    out += struct.pack("<III", world.cell, world.cells_x, world.cells_z)
    out += struct.pack("<II", len(world.triangles), len(world.ids))

    for first, count in world.cells:
        out += struct.pack("<HH", first, count)
    for i in world.ids:
        out += struct.pack("<H", i)

    for tri in world.triangles:
        # Triangles arriving via ColWorld keep cell size only for bucketing;
        # vertices are stored relative to the origin so they fit in int16.
        # Round, as the mesh writer does: truncating instead would put the
        # collision up to a unit away from the face the player can see.
        v = [(int(round(p[0])) - world.origin_x, int(round(p[1])),
              int(round(p[2])) - world.origin_z)
             for p in tri[:3]]
        flat = []
        for point in v:
            for c in point:
                if not (-32768 <= c <= 32767):
                    raise ValueError(f"collision coordinate {c} does not fit in int16")
                flat.append(c)
        out += struct.pack("<9hH", *(flat + [tri[3]]))
    return bytes(out)


def read_col(data):
    """Parse a .col back for verification."""
    if data[:4] != COL_MAGIC:
        raise ValueError("bad COL magic")
    pos = 4
    (origin_x, origin_z) = struct.unpack("<ii", data[pos:pos + 8]); pos += 8
    (cell, cx, cz, tri_count, id_count) = struct.unpack("<IIIII", data[pos:pos + 20]); pos += 20
    cells = []
    for _ in range(cx * cz):
        cells.append(struct.unpack("<HH", data[pos:pos + 4]))
        pos += 4
    ids = list(struct.unpack(f"<{id_count}H", data[pos:pos + id_count * 2])); pos += id_count * 2
    tris = []
    for _ in range(tri_count):
        fields = struct.unpack("<9hH", data[pos:pos + 20])
        tris.append(fields)
        pos += 20
    if pos != len(data):
        raise ValueError(f"COL has {len(data) - pos} trailing bytes")
    return {
        "origin": (origin_x, origin_z),
        "cell": cell,
        "cells": (cx, cz),
        "grid": cells,
        "ids": ids,
        "tris": tris,
    }
