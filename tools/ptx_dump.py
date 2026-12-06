"""Decode a built .ptx back into an image, to see what the GPU will sample.

The .ptx is what the runtime uploads: per page, 4-bit texels and a 16-entry
BGR555 CLUT, at the VRAM position and CLUT slot the polygon packets name. If
the art is intact here, then anything wrong on screen is UV or format, not
missing texture data.
"""

import struct
import sys

from PIL import Image

HEADER = 8
DIRECTORY = 20


def bgr555(value):
    r = (value & 0x1F) << 3
    g = ((value >> 5) & 0x1F) << 3
    b = ((value >> 10) & 0x1F) << 3
    return r, g, b


def pages_of(data):
    count = struct.unpack_from('<H', data, 4)[0]
    base = HEADER + DIRECTORY * count
    out = []
    for i in range(count):
        at = HEADER + i * DIRECTORY
        vx, vy, cx, cy, w, h, data_off, clut_off = struct.unpack_from(
            '<HHHHHHII', data, at)
        texels = data[base + data_off: base + data_off + w * h // 2]
        clut = [bgr555(v) for v in struct.unpack_from('<16H', data, base + clut_off)]
        out.append({'index': i, 'vram': (vx, vy), 'clut_at': (cx, cy),
                    'size': (w, h), 'texels': texels, 'clut': clut})
    return out


def image_of(page, low_nibble_first=True):
    w, h = page['size']
    img = Image.new('RGB', (w, h))
    px = img.load()
    for y in range(h):
        row = y * (w // 2)
        for x in range(w):
            byte = page['texels'][row + x // 2]
            nib = (byte & 0x0F) if (x % 2 == 0) == low_nibble_first else (byte >> 4)
            px[x, y] = page['clut'][nib & 0x0F]
    return img


def main(path, out, limit=12, order=True):
    data = open(path, 'rb').read()
    pages = pages_of(data)
    print(f'{len(pages)} pages, {len(data)} bytes')
    cols = 6
    shown = pages[:limit]
    scale = 3
    tile = 64 * scale
    sheet = Image.new('RGB', (cols * tile, ((len(shown) + cols - 1) // cols) * tile))
    for n, page in enumerate(shown):
        img = image_of(page, order).resize((tile, tile), Image.NEAREST)
        sheet.paste(img, ((n % cols) * tile, (n // cols) * tile))
        distinct = len(set(img.getdata()))
        print(f"  page {page['index']:2d} vram {page['vram']} clut {page['clut_at']} "
              f"distinct colours {distinct}")
    sheet.save(out)
    print('wrote', out)


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 12)
