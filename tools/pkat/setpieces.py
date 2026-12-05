"""The act's set file: what is placed where, and of which kind.

`SET0100S.BIN` is uncompressed and is a 32-byte header -- `u32 count` then 28
bytes -- followed by `count` entries of `struct set_entry`
(`src/object/placement.h`):

    Uint16 id           kind index; bit 15 means the player-dependent set
    Sint16 ang_x, ang_y, ang_z      Ninja angles, 65536 to a turn
    NJS_POINT3 pos      world position, SA1 units
    NJS_POINT3 scl      per-axis scale

What the file does *not* carry is geometry. `id & 0x7FFF` indexes
`beach_object_kinds[84]` in `1ST_READ.BIN`, and every one of those kinds has a
NULL `param`, so the model is reached only through the kind's step function.
This module therefore reads placements, not models: it is what tells the next
step which kinds matter and where they stand.
"""

import struct

HEADER = 32
ENTRY = 32

SET_PLAYER = 0x8000
SET_KIND = 0x7FFF


class SetEntry:
    __slots__ = ("id", "angle", "pos", "scale")

    def __init__(self, raw):
        kind, ax, ay, az, px, py, pz, sx, sy, sz = struct.unpack("<H3h3f3f", raw)
        self.id = kind
        self.angle = (ax, ay, az)
        self.pos = (px, py, pz)
        self.scale = (sx, sy, sz)

    @property
    def kind(self):
        return self.id & SET_KIND

    @property
    def player_only(self):
        return bool(self.id & SET_PLAYER)


def load(path):
    """Every entry in a set file, in file order."""
    with open(path, "rb") as handle:
        data = handle.read()
    if len(data) < HEADER:
        raise ValueError(f"{path} is too short to be a set file")
    count = struct.unpack("<I", data[:4])[0]
    if HEADER + count * ENTRY > len(data):
        raise ValueError(f"{path} claims {count} entries but holds "
                         f"{(len(data) - HEADER) // ENTRY}")
    return [SetEntry(data[HEADER + i * ENTRY:HEADER + (i + 1) * ENTRY])
            for i in range(count)]


def summary(entries, near=None, radius=2000.0):
    """Lines for the build report: kind counts, and what stands near a point."""
    kinds = {}
    for entry in entries:
        kinds[entry.kind] = kinds.get(entry.kind, 0) + 1
    lines = [f"set: {len(entries)} placements, {len(kinds)} kinds used"]
    if near is not None:
        close = [e for e in entries
                 if (e.pos[0] - near[0]) ** 2 + (e.pos[2] - near[2]) ** 2
                 <= radius * radius]
        near_kinds = {}
        for entry in close:
            near_kinds[entry.kind] = near_kinds.get(entry.kind, 0) + 1
        lines.append(f"  {len(close)} within {radius:.0f} units of the start, "
                     f"kinds {sorted(near_kinds)}")
    lines.append("  kinds by count: "
                 + ", ".join(f"{k} x{n}"
                             for k, n in sorted(kinds.items(),
                                                key=lambda kv: -kv[1])[:8]))
    return lines


def main(argv=None):
    import argparse

    parser = argparse.ArgumentParser(description="Read an act's set file.")
    parser.add_argument("path")
    parser.add_argument("--near", help="x,y,z to list what stands near it")
    parser.add_argument("--radius", type=float, default=2000.0)
    args = parser.parse_args(argv)

    near = None
    if args.near:
        near = tuple(float(v) for v in args.near.split(","))
    entries = load(args.path)
    for line in summary(entries, near, args.radius):
        print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
