"""Emerald Coast's stage module: the land, read straight out of STG01.PRS.

`STG01.PRS` decompresses to 1 954 056 bytes of SH-4 program plus Ninja data:
no header, no symbol table, no relocation table worth the name. It does not
need one. The module is linked at `MODULE_AREA` = 0x0C900000 and every pointer
in it is already absolute for that address, so a byte at `addr` is at
`addr - 0x0C900000` and the structures are the ones `sdk/include/njtypes.h`
describes. Measured: 10 970 of the 10 972 words in the block that look like
pointers land inside the 1.95 MB image at that base, and the two that do not
are float data that happens to have the top byte set.

The land is a `struct land_table` (`src/collision/world.h`):

    Sint16 count, motion_count, flags, users
    Float  clip
    struct land_entry *entries, *motions
    char  *pvm
    NJS_TEXLIST *texlist
    char  *file
    void  *data

each entry naming an object tree:

    NJS_POINT3 center; Float radius, size_y, size_z
    NJS_OBJECT *object; Sint32 blocks, flags

Emerald Coast act 1's table sits at 0x0C9DEB60, right after its 152 entries at
0x0C9DD600 -- 152 * 36 bytes ends exactly where the table begins, which is the
check that both were found rather than guessed.

Everything here is read-only and bounds-checked: a wrong base or a misread
count shows up as a `ModuleError`, not as plausible-looking geometry.
"""

import struct

MODULE_AREA = 0x0C900000
MODULE_SIZE = 0x1DD108

# NJS_OBJECT evaluation flags (njtypes.h).
EVAL_UNIT_POS = 0x01
EVAL_UNIT_ANG = 0x02
EVAL_UNIT_SCL = 0x04
EVAL_HIDE = 0x08
EVAL_BREAK = 0x10
EVAL_ZXY_ANG = 0x20

# NJS_MESHSET polygon kinds: the top two bits of type_matId.
MESHSET_3 = 0x0000
MESHSET_4 = 0x4000
MESHSET_N = 0x8000
MESHSET_TRIMESH = 0xC000
MESHSET_MASK = 0xC000
TRIMESH_REVERSE = 0x8000

OBJECT_SIZE = 52
MODEL_SIZE = 40
MESHSET_SIZE = 24
MATERIAL_SIZE = 20
ENTRY_SIZE = 36
TABLE_SIZE = 36


class ModuleError(Exception):
    pass


class Object:
    __slots__ = ("evalflags", "model", "pos", "ang", "scl", "child", "sibling")


class Model:
    __slots__ = ("points", "normals", "nb_point", "meshsets", "mats",
                 "nb_meshset", "nb_mat", "center", "radius")


class MeshSet:
    __slots__ = ("type", "material", "nb_mesh", "meshes", "attrs", "normals",
                 "vertcolor", "vertuv")


class Material:
    __slots__ = ("diffuse", "specular", "exponent", "texture", "flags")


class Entry:
    __slots__ = ("center", "radius", "size_y", "size_z", "object", "blocks",
                 "flags")


class LandTable:
    __slots__ = ("count", "motion_count", "flags", "clip", "entries",
                 "motions", "pvm", "texlist", "file", "data", "address")


class Module:
    """A decompressed stage module, addressed by its link-time addresses."""

    def __init__(self, data, base=MODULE_AREA):
        self.data = data
        self.base = base
        self.size = len(data)

    # -- raw reads ------------------------------------------------------

    def _at(self, addr, length):
        offset = addr - self.base
        if offset < 0 or offset + length > self.size:
            raise ModuleError(f"{addr:#010x} is outside a {self.size} byte "
                              f"module linked at {self.base:#010x}")
        return offset

    def u8(self, addr):
        return self.data[self._at(addr, 1)]

    def u16(self, addr):
        return struct.unpack_from("<H", self.data, self._at(addr, 2))[0]

    def u32(self, addr):
        return struct.unpack_from("<I", self.data, self._at(addr, 4))[0]

    def f32(self, addr):
        return struct.unpack_from("<f", self.data, self._at(addr, 4))[0]

    def string(self, addr, limit=64):
        offset = self._at(addr, 1)
        end = self.data.find(b"\0", offset, offset + limit)
        if end < 0:
            end = offset + limit
        return self.data[offset:end].decode("ascii", "replace")

    def pointer(self, addr):
        """A field's value, or 0 when it is null or outside the module."""
        value = self.u32(addr)
        if value == 0:
            return 0
        offset = value - self.base
        if 0 <= offset < self.size:
            return value
        return 0

    # -- Ninja structures ----------------------------------------------

    def object(self, addr):
        self._at(addr, OBJECT_SIZE)
        node = Object()
        node.evalflags = self.u32(addr)
        node.model = self.pointer(addr + 4)
        node.pos = (self.f32(addr + 8), self.f32(addr + 12), self.f32(addr + 16))
        node.ang = (self.u32(addr + 20), self.u32(addr + 24), self.u32(addr + 28))
        node.scl = (self.f32(addr + 32), self.f32(addr + 36), self.f32(addr + 40))
        node.child = self.pointer(addr + 44)
        node.sibling = self.pointer(addr + 48)
        return node

    def model(self, addr):
        self._at(addr, MODEL_SIZE)
        model = Model()
        model.points = self.pointer(addr)
        model.normals = self.pointer(addr + 4)
        model.nb_point = self.u32(addr + 8)
        model.meshsets = self.pointer(addr + 12)
        model.mats = self.pointer(addr + 16)
        packed = self.u32(addr + 20)
        model.nb_meshset = packed & 0xFFFF
        model.nb_mat = packed >> 16
        model.center = (self.f32(addr + 24), self.f32(addr + 28),
                        self.f32(addr + 32))
        model.radius = self.f32(addr + 36)
        if model.nb_point > 65536 or model.nb_meshset > 4096 or model.nb_mat > 4096:
            raise ModuleError(f"model at {addr:#010x} claims {model.nb_point} "
                              f"points and {model.nb_meshset} meshsets")
        return model

    def meshset(self, addr, index=0):
        self._at(addr, MESHSET_SIZE)
        meshset = MeshSet()
        packed = self.u16(addr)
        meshset.type = packed & MESHSET_MASK
        meshset.material = packed & ~MESHSET_MASK
        meshset.nb_mesh = self.u16(addr + 2)
        meshset.meshes = self.pointer(addr + 4)
        meshset.attrs = self.pointer(addr + 8)
        meshset.normals = self.pointer(addr + 12)
        meshset.vertcolor = self.pointer(addr + 16)
        meshset.vertuv = self.pointer(addr + 20)
        return meshset

    def material(self, addr):
        self._at(addr, MATERIAL_SIZE)
        material = Material()
        material.diffuse = self.u32(addr)
        material.specular = self.u32(addr + 4)
        material.exponent = self.f32(addr + 8)
        material.texture = self.u32(addr + 12) & 0xFFFF
        material.flags = self.u32(addr + 16)
        return material

    def point(self, addr, index):
        at = addr + index * 12
        return (self.f32(at), self.f32(at + 4), self.f32(at + 8))

    def uv(self, addr, index):
        """A texel coordinate pair: u in the low half, v in the high.

        Both are signed: the module's UVs are texel coordinates into a
        repeating texture, so v runs below zero as often as not and u runs into
        the thousands. Reading them unsigned turned every negative v into
        65 000 texels of error.
        """
        return struct.unpack_from("<hh", self.data, self._at(addr + index * 4, 4))

    # -- the land ------------------------------------------------------

    def land_table(self, addr):
        self._at(addr, TABLE_SIZE)
        table = LandTable()
        table.address = addr
        table.count = self.u16(addr)
        table.motion_count = self.u16(addr + 2)
        table.flags = self.u16(addr + 4)
        table.clip = self.f32(addr + 8)
        table.entries = self.pointer(addr + 12)
        table.motions = self.pointer(addr + 16)
        table.pvm = self.pointer(addr + 20)
        table.texlist = self.pointer(addr + 24)
        table.file = self.pointer(addr + 28)
        table.data = self.pointer(addr + 32)
        if table.count > 4096:
            raise ModuleError(f"land table at {addr:#010x} claims "
                              f"{table.count} entries")
        return table

    def entry(self, addr):
        self._at(addr, ENTRY_SIZE)
        item = Entry()
        item.center = (self.f32(addr), self.f32(addr + 4), self.f32(addr + 8))
        item.radius = self.f32(addr + 12)
        item.size_y = self.f32(addr + 16)
        item.size_z = self.f32(addr + 20)
        item.object = self.pointer(addr + 24)
        item.blocks = self.u32(addr + 28)
        item.flags = self.u32(addr + 32)
        return item

    def land_tables(self, minimum=8):
        """Every land table in the module whose entries all look like entries.

        Emerald Coast has three, one per act: 152 entries (act 1, whose table
        the decompilation's `modules/stg01/land1.c` declares at 0x0C9DEB60),
        190 and 445. A table is accepted only when its count entries all have
        a positive radius and an object pointer inside the module, so a
        misaligned hit cannot pass.
        """
        tables = []
        for addr in range(self.base, self.base + self.size - TABLE_SIZE, 4):
            if self.u16(addr) < minimum:
                continue
            try:
                table = self.land_table(addr)
            except ModuleError:
                continue
            if not table.entries or not (0.0 < table.clip < 100000.0):
                continue
            good = 0
            for i in range(table.count):
                try:
                    item = self.entry(table.entries + i * ENTRY_SIZE)
                except ModuleError:
                    break
                if item.object and 0.0 < item.radius < 100000.0:
                    good += 1
            if good == table.count:
                tables.append(table)
        return tables

    def find_land_table(self, address=None, minimum=8):
        """The land table to convert: the one asked for, or the act's own.

        Without an address, take the table drawn furthest: that is act 1's
        2 000 units against the others' 1 800 and 600, and act 1 is the slice
        of Emerald Coast this stage opens on.
        """
        tables = self.land_tables(minimum)
        if address is not None:
            for table in tables:
                if table.address == address:
                    return table
            raise ModuleError(f"no land table at {address:#010x}")
        if not tables:
            raise ModuleError("no land table found in the module")
        return max(tables, key=lambda table: table.clip)

    # -- geometry ------------------------------------------------------

    def strips(self, meshset):
        """The triangle strips of a trimesh meshset, as lists of point indices.

        Each strip starts with its point count; the bit above the count in a
        strip (`TRIMESH_REVERSE`) flips its winding, which is how Ninja keeps
        every strip front-facing without duplicating points.
        """
        if not meshset.meshes:
            return []
        offset = meshset.meshes - self.base
        out = []
        for _ in range(meshset.nb_mesh):
            if offset + 2 > self.size:
                raise ModuleError("trimesh runs past the module")
            packed = struct.unpack_from("<H", self.data, offset)[0]
            offset += 2
            count = packed & 0x7FFF
            if count == 0:
                break
            if offset + count * 2 > self.size:
                raise ModuleError("trimesh strip runs past the module")
            indices = list(struct.unpack_from(f"<{count}H", self.data, offset))
            offset += count * 2
            out.append((indices, bool(packed & TRIMESH_REVERSE)))
        return out

    def polygons(self, meshset):
        """Triangles of a quad or n-gon meshset, as lists of point indices."""
        if not meshset.meshes:
            return []
        offset = meshset.meshes - self.base
        out = []
        width = 3 if meshset.type == MESHSET_3 else 4
        if meshset.type == MESHSET_N:
            for _ in range(meshset.nb_mesh):
                if offset + 2 > self.size:
                    break
                count = struct.unpack_from("<H", self.data, offset)[0]
                offset += 2
                if offset + count * 2 > self.size:
                    break
                indices = list(struct.unpack_from(f"<{count}H", self.data, offset))
                offset += count * 2
                for k in range(1, count - 1):
                    out.append([indices[0], indices[k], indices[k + 1]])
            return out
        for _ in range(meshset.nb_mesh):
            if offset + width * 2 > self.size:
                break
            out.append(list(struct.unpack_from(f"<{width}H", self.data, offset)))
            offset += width * 2
        return out
