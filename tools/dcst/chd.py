"""Minimal CHD v5 reader.

chdman is not part of the build, and a 90 MB MAME download just to unpack one
file is a poor trade. The format is simple enough to read directly: a header, a
compressed hunk map, and hunks that are either stored or LZMA/zlib compressed.

Only what a CD image needs is implemented -- no parents, no CD-DA decoding. A
FLAC hunk (audio tracks) raises, which is correct: stage data never lives there.
"""

import lzma
import struct
import zlib

MAGIC = b"MComprHD"
HEADER_LEN = 124

MAP_COMPRESSED = 2


class ChdError(Exception):
    pass


def _be32(buf, off):
    return struct.unpack_from(">I", buf, off)[0]


def _be64(buf, off):
    return struct.unpack_from(">Q", buf, off)[0]


def _be24(buf, off):
    return (buf[off] << 16) | (buf[off + 1] << 8) | buf[off + 2]


class Chd:
    """A CHD v5 file opened for sequential hunk access."""

    def __init__(self, path):
        self.path = path
        self.f = open(path, "rb")
        header = self.f.read(HEADER_LEN)
        if header[:8] != MAGIC:
            raise ChdError(f"{path} is not a CHD file")
        if _be32(header, 12) != 5:
            raise ChdError(f"only CHD v5 is supported (this is v{_be32(header, 12)})")

        self.compressors = [header[16 + i * 4:20 + i * 4].decode("ascii", "replace")
                            for i in range(4)]
        self.logicalbytes = _be64(header, 32)
        self.mapoffset = _be64(header, 40)
        self.metaoffset = _be64(header, 48)
        self.hunkbytes = _be32(header, 56)
        self.unitbytes = _be32(header, 60)
        self.hunkcount = (self.logicalbytes + self.hunkbytes - 1) // self.hunkbytes

        self._load_map()

    # -- map ------------------------------------------------------------

    def _load_map(self):
        self.f.seek(self.mapoffset)
        raw = self.f.read(16)
        mapversion = _be32(raw, 4)
        maplength = _be32(raw, 8)
        if mapversion != MAP_COMPRESSED:
            raise ChdError(f"unsupported map version {mapversion}")

        hunkcount = _be32(raw, 12)
        self.f.seek(self.mapoffset + 16)
        packed = self.f.read(maplength - 16)

        # The map itself is compressed with whatever the header names first.
        if self.compressors[0] == "cdlz" or self.compressors[0] == "lzma":
            table = lzma.LZMADecompressor(format=lzma.FORMAT_ALONE).decompress(packed)
        elif self.compressors[0] == "cdzl" or self.compressors[0] == "zlib":
            table = zlib.decompress(packed)
        else:
            raise ChdError(f"map compression {self.compressors[0]!r} is not supported")

        # Each entry is a 32-bit offset into the file plus a 16-bit CRC.
        if len(table) < hunkcount * 6:
            raise ChdError("hunk map is truncated")
        self.hunkoffset = [struct.unpack_from(">I", table, i * 6)[0]
                           for i in range(hunkcount)]

    # -- hunks ----------------------------------------------------------

    def read_hunk(self, index):
        start = self.hunkoffset[index]
        if index + 1 < self.hunkcount:
            end = self.hunkoffset[index + 1]
        else:
            # The last hunk runs to the map, which follows all hunk data.
            end = self.mapoffset

        self.f.seek(start)
        blob = self.f.read(end - start)
        if not blob:
            raise ChdError(f"hunk {index} is missing")

        first = blob[0]
        if first == 0:
            # Stored raw, no header.
            return blob[:self.hunkbytes].ljust(self.hunkbytes, b"\0")

        total = _be24(blob, 1)
        body = blob[16:total] if total else blob[16:]
        codec = self.compressors[first & 0x03]

        if codec in ("cdlz", "lzma"):
            data = lzma.LZMADecompressor(format=lzma.FORMAT_ALONE).decompress(body)
        elif codec in ("cdzl", "zlib"):
            data = zlib.decompress(body)
        elif codec in ("cdfl", "flac"):
            raise ChdError(
                f"hunk {index} is FLAC compressed (audio track); "
                "only the data track is read by this tool"
            )
        else:
            raise ChdError(f"hunk {index} uses unsupported codec {codec!r}")

        if len(data) < self.hunkbytes:
            data = data + b"\0" * (self.hunkbytes - len(data))
        return data

    def hunks(self):
        for i in range(self.hunkcount):
            yield self.read_hunk(i)

    # -- metadata -------------------------------------------------------

    def metadata(self):
        """Yield (tag, payload) for every metadata entry."""
        pos = self.metaoffset
        while pos:
            self.f.seek(pos)
            head = self.f.read(16)
            if len(head) < 16:
                return
            tag = head[:4].decode("ascii", "replace").rstrip("\0")
            length = _be32(head, 4)
            nextpos = _be64(head, 8)
            payload = self.f.read(length)
            yield tag, payload
            pos = nextpos

    def tracks(self):
        """Track list from the CHTR/CHT2 metadata: (kind, frames, framesize)."""
        for tag, payload in self.metadata():
            if tag in ("CHTR", "CHT2"):
                out = []
                for i in range(0, len(payload) - 11, 12):
                    frames = _be32(payload, i)
                    kind = payload[i + 8]
                    framesize = payload[i + 10]
                    out.append((kind, frames, framesize))
                return out
        return []

    def close(self):
        self.f.close()
