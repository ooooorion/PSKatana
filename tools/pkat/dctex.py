"""Dreamcast textures to PlayStation TIM pages.

A Dreamcast texture cannot be copied into VRAM: it is 16-bit ARGB1555 at 128
or 64 square, and the PS1 has 1 MB of VRAM with two framebuffers already in it.
This tool takes one page out of a PVM and produces what the renderer actually
uploads: a 64x64, 4-bit, 16-colour TIM.

What is lost, and why it is the right thing to lose:

* **Depth** -- 4 bits per texel is 1/4 of the source. At 320x240 with the
  camera 500 units back, the texels that matter are magnified, and a 16-colour
  ramp reproduces a sand or wave pattern closely enough that the difference is
  not visible at that magnification. The palette is median-cut over the page,
  which keeps the darkest and lightest bands instead of flattening them.
* **Resolution** -- 128 -> 64 is a box filter, not a nearest-neighbour drop,
  because the PS1's bilinear-free filtering makes aliasing on a dropped page
  read as crawling noise when the camera moves.
* **Transparency** -- the PS1 has no alpha test on untextured fills without
  semi-transparency, so alpha becomes a 0/1 decision at the palette entry.

The source art's *layout* is what matters most: the sand and wave patterns are
authored as 128x128 tiles designed to repeat over Emerald Coast's beach, and
keeping that layout is what makes the stage recognisable.
"""

import argparse
import os
import sys

from . import tim

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "dcst"))

import pvm  # noqa: E402  (path set up above)
import prs  # noqa: E402


def load(data, is_prs=False):
    """Textures in a PVM/PVR byte string, decompressing it first if asked."""
    if is_prs:
        data = prs.decompress(data)
    if data[:4] == b"PVMH":
        return pvm.read_pvm(data)
    return [pvm.read_pvr(data)]


def resize_box(pixels, width, height, out_width, out_height):
    """Box filter down to the TIM page size.

    Sums rather than samples, so a 128x128 page halved does not drop the thin
    dark lines the wave pattern is made of.
    """
    out = []
    for y in range(out_height):
        y0 = y * height // out_height
        y1 = max(y0 + 1, (y + 1) * height // out_height)
        for x in range(out_width):
            x0 = x * width // out_width
            x1 = max(x0 + 1, (x + 1) * width // out_width)
            r = g = b = a = n = 0
            for sy in range(y0, y1):
                row = sy * width
                for sx in range(x0, x1):
                    p = pixels[row + sx]
                    r += p[0]
                    g += p[1]
                    b += p[2]
                    a += p[3]
                    n += 1
            out.append((r // n, g // n, b // n, 255 if a * 2 > n * 255 else 0))
    return out


def page_to_tim(tex):
    """One texture, as a TIM the PS1 renderer can upload.

    A PS1 CLUT entry has no alpha: bit 15 only marks a colour as transparent
    for the GPU's semi-transparency modes, which this renderer does not use on
    the stage. Alpha-0 texels therefore become opaque, so the palette is built
    from the texels that are actually visible and the padding takes whatever
    colour it lands nearest to.
    """
    width, height, pixels = pvm.decode(tex)

    if (width, height) != (tim.PAGE_SIZE, tim.PAGE_SIZE):
        pixels = resize_box(pixels, width, height, tim.PAGE_SIZE, tim.PAGE_SIZE)
        width = height = tim.PAGE_SIZE

    visible = [p for p in pixels if p[3] >= 128]
    palette = palette_of(visible or pixels)
    return tim.build_4bit_tim(pixels, width, height, palette=palette), palette


def palette_of(pixels):
    palette = tim.quantise(pixels, 16)
    if len(palette) < 16:
        palette += [palette[-1]] * (16 - len(palette))
    return palette


def fidelity(tex):
    """Mean and worst per-channel error of the 16-colour page, in 0..255.

    This is the number that says whether the conversion is worth shipping: a
    sand page that quantises within a few levels reads as the same art at
    320x240, while one that loses the dark lines of the wave pattern does not.
    """
    width, height, pixels = pvm.decode(tex)
    if (width, height) != (tim.PAGE_SIZE, tim.PAGE_SIZE):
        pixels = resize_box(pixels, width, height, tim.PAGE_SIZE, tim.PAGE_SIZE)

    palette = palette_of([p for p in pixels if p[3] >= 128] or pixels)
    indices = tim.index_image(pixels, palette)
    total = worst = 0
    count = 0
    for pixel, index in zip(pixels, indices):
        entry = palette[index]
        for channel in range(3):
            delta = abs(pixel[channel] - entry[channel])
            total += delta
            worst = max(worst, delta)
            count += 1
    return total / count, worst


def vram_pages(count):
    """VRAM in bytes for `count` 4-bit pages with their CLUTs."""
    return count * (tim.PAGE_SIZE * tim.PAGE_SIZE // 2 + 32)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Convert a PVM page to a PS1 TIM.")
    parser.add_argument("--in", dest="source", required=True,
                        help="PVM or PVR file (.PRS with --prs)")
    parser.add_argument("--prs", action="store_true",
                        help="the input is PRS compressed")
    parser.add_argument("--list", action="store_true",
                        help="list the pages and stop")
    parser.add_argument("--page", type=int, default=0,
                        help="index of the page to convert")
    parser.add_argument("--out", help="write the TIM here")
    args = parser.parse_args(argv)

    with open(args.source, "rb") as handle:
        textures = load(handle.read(), args.prs)

    if args.list:
        for i, tex in enumerate(textures):
            state = "16-bit" if not (tex.flags & 0x400) else "packed (unsupported)"
            print(f"{i:3d}  {tex.name:18s} {tex.width:3d}x{tex.height:<3d} "
                  f"{state:20s} {len(tex.pixels):7d} bytes")
        print(f"{len(textures)} pages, "
              f"{vram_pages(len(textures))} bytes if all became 64x64 pages")
        return 0

    if not 0 <= args.page < len(textures):
        print(f"page {args.page} is out of range", file=sys.stderr)
        return 2

    tex = textures[args.page]
    if tex.flags & 0x400:
        print(f"{tex.name}: packed format 0x{tex.flags:04x} ({len(tex.pixels)} "
              f"bytes for {tex.width}x{tex.height}) is not decoded yet",
              file=sys.stderr)
        return 3

    data, palette = page_to_tim(tex)
    summary = tim.read_tim_summary(data)
    mean, worst = fidelity(tex)
    print(f"{tex.name} {tex.width}x{tex.height} -> {len(data)} byte TIM, "
          f"mode {summary['mode']}, {len(palette)} colours, "
          f"quantise error {mean:.1f} mean / {worst} worst of 255")

    if args.out:
        with open(args.out, "wb") as handle:
            handle.write(data)
        print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
