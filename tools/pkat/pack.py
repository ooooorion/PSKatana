"""The .pka archive.

One CD read at stage load fills a single buffer, so the whole archive is
resident and lookups are a linear scan over a small table. There is no
filesystem of our own to get wrong.

Layout:
    u32 magic 'PKA1'
    u32 count
    entries: char name[16] (NUL padded, uppercase, 8.3), u32 offset, u32 size
             offsets are from the start of the file
"""

import struct

PKA_MAGIC = b"PKA1"
NAME_LEN = 16
HEADER = 12  # magic, count, data_start
ENTRY = NAME_LEN + 8


def write_pka(entries):
    """entries: list of (name, bytes)."""
    count = len(entries)
    data_start = HEADER + ENTRY * count

    table = bytearray()
    body = bytearray()
    for name, payload in entries:
        if len(name) > NAME_LEN:
            raise ValueError(f"asset name {name!r} is longer than {NAME_LEN} characters")
        offset = data_start + len(body)
        table += name.encode("ascii").ljust(NAME_LEN, b"\0")
        table += struct.pack("<II", offset, len(payload))
        body += payload
        # 4-byte align each payload so the loader can hand out word-aligned
        # pointers, which every PS1 DMA path expects.
        while len(body) % 4:
            body += b"\0"

    out = bytearray()
    out += PKA_MAGIC
    out += struct.pack("<II", count, data_start)
    out += table
    out += body
    return bytes(out)


def read_pka(data):
    if data[:4] != PKA_MAGIC:
        raise ValueError("bad PKA magic")
    count, data_start = struct.unpack("<II", data[4:12])
    entries = {}
    order = []
    pos = 12
    for _ in range(count):
        raw = data[pos:pos + NAME_LEN]
        name = raw.split(b"\0")[0].decode("ascii")
        offset, size = struct.unpack("<II", data[pos + NAME_LEN:pos + NAME_LEN + 8])
        entries[name] = data[offset:offset + size]
        order.append(name)
        pos += ENTRY
    return order, entries
