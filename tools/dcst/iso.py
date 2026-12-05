"""ISO9660 reader for a raw Dreamcast data track.

chdman gives back 2352-byte sectors (sync + header + 2048 user bytes + EDC),
so every read has to be strided. Reading directly from the raw track avoids
materialising another gigabyte of ISO.
"""

import struct

SECTOR = 2352
USER_OFF = 16
USER_LEN = 2048


class ISOError(Exception):
    pass


class Track:
    """A raw 2352-byte/sector data track."""

    def __init__(self, path):
        self.f = open(path, "rb")
        self.f.seek(0, 2)
        self.sectors = self.f.tell() // SECTOR

    def sector(self, lba):
        self.f.seek(lba * SECTOR + USER_OFF)
        return self.f.read(USER_LEN)


def _both32(b, off):
    """Both-endian 32-bit field: little-endian copy is the real value."""
    return struct.unpack_from("<I", b, off)[0]


def _clean(raw):
    name = raw.split(b";")[0]
    if name.endswith(b"."):
        name = name[:-1]
    # Rock Ridge / plain ISO: keep the trailing dot-separated extension.
    return name.decode("ascii", "replace")


class Entry:
    def __init__(self, name, lba, size, is_dir):
        self.name = name
        self.lba = lba
        self.size = size
        self.is_dir = is_dir
        self.children = []

    def __repr__(self):
        kind = "dir" if self.is_dir else "file"
        return f"<{kind} {self.name} lba={self.lba} size={self.size}>"


class ISO:
    def __init__(self, path, base_lba=0):
        self.track = Track(path)
        # GD-ROM filesystems address sectors by absolute frame address, so the
        # extent fields inside directory records are 45000-based on the high
        # density track. Everything below converts back to a file frame.
        self.base = base_lba
        pvd = self.sector(self.base + 16)
        if pvd[1:6] != b"CD001":
            raise ISOError(f"{path} does not look like an ISO9660 data track")
        self.volume = pvd[40:72].decode("ascii", "replace").strip()
        root = self._record(pvd, 156)
        self.root = self._walk(root)

    def sector(self, fad):
        return self.track.sector(fad - self.base)

    # -- parsing --------------------------------------------------------

    def _record(self, buf, off):
        length = buf[off]
        if length < 34:
            return None
        lba = _both32(buf, off + 2)
        size = _both32(buf, off + 10)
        flags = buf[off + 25]
        name_len = buf[off + 32]
        raw_name = buf[off + 33:off + 33 + name_len]
        if raw_name in (b"\0", b"\1"):
            name = "." if raw_name == b"\0" else ".."
        else:
            name = _clean(raw_name)
        return Entry(name, lba, size, bool(flags & 2))

    def _walk(self, entry):
        if not entry.is_dir:
            return entry

        data = b""
        remaining = entry.size
        lba = entry.lba
        while remaining > 0:
            block = self.sector(lba)
            take = min(USER_LEN, remaining)
            data += block[:take]
            remaining -= take
            lba += 1

        off = 0
        while off < len(data):
            if data[off] == 0:
                # Records never span sectors; skip to the next one.
                off = (off // USER_LEN + 1) * USER_LEN
                continue
            rec = self._record(data, off)
            if rec is None:
                break
            off += data[off]
            if rec.name in (".", ".."):
                continue
            rec = self._walk(rec)
            entry.children.append(rec)
        return entry

    # -- access ---------------------------------------------------------

    def find(self, path):
        node = self.root
        for part in [p for p in path.replace("\\", "/").split("/") if p]:
            match = None
            for child in node.children:
                if child.name.upper() == part.upper():
                    match = child
                    break
            if match is None:
                return None
            node = match
        return node

    def read(self, entry, limit=None):
        if entry.is_dir:
            raise ISOError(f"{entry.name} is a directory")
        size = entry.size if limit is None else min(entry.size, limit)
        out = bytearray()
        lba = entry.lba
        while len(out) < size:
            block = self.sector(lba)
            out += block[:size - len(out)]
            lba += 1
        return bytes(out)

    def walk(self, entry=None, prefix=""):
        node = entry or self.root
        for child in node.children:
            path = f"{prefix}{child.name}"
            yield path, child
            if child.is_dir:
                yield from self.walk(child, path + "/")
