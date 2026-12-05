"""PRS decompression -- the LZ77 variant Sonic Adventure packs its files with.

Spec taken from the decompilation's prskit: control bits are read from the low
end of a control byte, a new control byte is read whenever the bits run out, and
the items are

    1 b        literal
    00 x y b   copy 2x+y+2 bytes from 256-b back
    01 w       copy (w&7)+2 bytes from 8192-(w>>3) back; w == 0 ends the stream
    01 w n     when w&7 is 0, copy n+1 bytes instead

Copies may overlap the bytes they write, so a run of one byte is a copy from one
byte back.
"""


class PrsError(Exception):
    pass


def decompress(src, limit=1 << 24):
    out = bytearray()
    pos = 0
    control = 0
    left = 0
    n = len(src)

    def next_bit():
        nonlocal pos, control, left
        if left == 0:
            if pos >= n:
                return None
            control = src[pos]
            pos += 1
            left = 8
        bit = control & 1
        control >>= 1
        left -= 1
        return bit

    while True:
        if next_bit():
            if pos >= n:
                raise PrsError("stream ends inside a literal")
            out.append(src[pos])
            pos += 1
            if len(out) > limit:
                raise PrsError("output exceeds limit")
            continue

        second = next_bit()
        if second == 0:
            length = (next_bit() << 1) + next_bit() + 2
            if pos >= n:
                raise PrsError("stream ends inside a short copy")
            distance = 256 - src[pos]
            pos += 1
        else:
            if pos + 1 >= n:
                raise PrsError("stream ends inside a long copy")
            word = src[pos] | (src[pos + 1] << 8)
            pos += 2
            if word == 0:
                return bytes(out)
            distance = 8192 - (word >> 3)
            length = word & 7
            if length:
                length += 2
            else:
                if pos >= n:
                    raise PrsError("stream ends inside an extended copy")
                length = src[pos] + 1
                pos += 1

        if distance > len(out):
            raise PrsError(f"copy reaches {distance} back, before the start")
        start = len(out) - distance
        for i in range(length):
            out.append(out[start + i])
        if len(out) > limit:
            raise PrsError("output exceeds limit")
