"""Pipeline driver.

    python -m pkat.build --out build/data
    python -m pkat.build --obj art/level.obj --out build/data
    python -m pkat.build --out build/data --verify

    # a real page out of the disc's PVM, for the ground
    python -m pkat.build --out build/data \\
        --ground-texture data/raw/BEACH01.PRS --ground-prs --ground-page 0

Produces <out>/pskatana.pka, an archive the PS1 build copies to the disc.
`--verify` re-parses every asset it just wrote and prints a summary, which is
the only check the converters get: there is no emulator on the build machine.
"""

import argparse
import os
import sys

from . import atlas, collision, dctex, land, level, mesh, pack, selfcheck, tim

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "dcst"))

import module as dcs_module  # noqa: E402  (path set up above)
import prs  # noqa: E402

STAGE_MESH = "LEVEL.GMD"
STAGE_COL = "LEVEL.COL"
GROUND_TIM = "GROUND.TIM"
LAND_PTX = "LAND.PTX"
ARCHIVE = "pskatana.pka"

# The runtime loads the whole archive into one buffer, so keep it honest.
ARCHIVE_LIMIT = 192 * 1024


def land_assets(module_path, module_prs=False, pvm_paths=(), pvm_prs=False,
                table_address=None, budget=None, far=None):
    """Convert Emerald Coast's module into (land, pages, spawn, tables)."""
    with open(module_path, "rb") as handle:
        data = handle.read()
    if module_prs:
        data = prs.decompress(data)
    module = dcs_module.Module(data)

    pages = {}
    if pvm_paths:
        for path in pvm_paths:
            with open(path, "rb") as handle:
                raw = handle.read()
            for tex in dctex.load(raw, pvm_prs):
                try:
                    width, height, pixels = dctex.pvm.decode(tex)
                except dctex.pvm.PvmError:
                    continue
                name = tex.name.lower()
                if name and name not in pages:
                    pages[name] = (width, height, pixels)

    table = module.find_land_table(table_address)
    candidates = ", ".join(
        f"{c.count} entries at {c.address:#010x} (clip {c.clip:.0f})"
        for c in module.land_tables())

    # A chunk's centre is where the act starts; moving it to the origin is a
    # build-time origin shift, so the player's existing spawn lands on sand.
    spawn = module.entry(table.entries).center
    converted = land.convert(module, table=table, pages=pages, budget=budget,
                             near=spawn, far=far)

    # The chunk's centre is a bounding-sphere centre, not necessarily over a
    # triangle. Spawn on the real ground nearest it instead, so the player's
    # first frame has something under it.
    if converted.collision:
        best = None
        for tri, _flags in converted.collision:
            cx = sum(p[0] for p in tri) / 3.0
            cy = sum(p[1] for p in tri) / 3.0
            cz = sum(p[2] for p in tri) / 3.0
            d = (cx - spawn[0]) ** 2 + (cz - spawn[2]) ** 2
            if best is None or d < best[0]:
                best = (d, (cx, cy, cz))
        if best is not None:
            spawn = best[1]

    shift = (-round(spawn[0]), 0.0, -round(spawn[2]))
    _shift(converted, shift)
    return converted, pages, spawn, candidates


def _shift(converted, offset):
    ox, oy, oz = offset
    converted.mesh.verts = [(x + ox, y + oy, z + oz)
                            for x, y, z in converted.mesh.verts]
    converted.collision = [
        (tuple((p[0] + ox, p[1] + oy, p[2] + oz) for p in tri), flags)
        for tri, flags in converted.collision]
    if converted.mesh.verts:
        converted.bounds = converted.mesh.bounds()


def build_assets(out_dir, obj_path=None, ground_texture=None, ground_page=0,
                 ground_prs=False, module_path=None, module_prs=False,
                 pvm_paths=(), pvm_prs=False, table_address=None,
                 budget=None, far=None, page_limit=32):
    report = None
    tex = None
    texture_entry = GROUND_TIM
    if module_path:
        converted, pages, spawn, candidates = land_assets(
            module_path, module_prs, pvm_paths, pvm_prs, table_address,
            budget, far)
        stage = converted.mesh
        world = collision.ColWorld(converted.collision, cell=512)
        texture_entry = LAND_PTX
        tim_bytes, page_lines = atlas.build(pages, converted, limit=page_limit)
        report = (converted.report()
                  + "\n  " + "\n  ".join(page_lines)
                  + f"\n  land tables in the module: {candidates}"
                  + f"\n  origin shifted by ({-spawn[0]:.0f}, {-spawn[2]:.0f}) "
                    f"so the spawn lands on the first chunk")
    elif obj_path:
        stage = mesh.load_obj(obj_path, colour=(150, 150, 150), scale=1.0)
        # Collision comes from the same triangles, so a level cannot be
        # visibly solid but walkable.
        col_tris = []
        for i0, i1, i2, colour, uv, flags, _page in stage.tris:
            tri = (stage.verts[i0], stage.verts[i1], stage.verts[i2])
            col_tris.append((tri, collision.COL_SOLID | collision.COL_GROUND))
        world = collision.ColWorld(col_tris)
        tex = level.build_texture()
    else:
        stage, world, tim_bytes = level.build()
        tex = None

    if ground_texture:
        # An explicit page always wins: for a converted stage it replaces the
        # greyscale stand-in page with the artist's own art.
        with open(ground_texture, "rb") as handle:
            pages = dctex.load(handle.read(), ground_prs)
        tim_bytes, _ = dctex.page_to_tim(pages[ground_page])
    elif tex is not None:
        tim_bytes = tim.build_4bit_tim(tex, tim.PAGE_SIZE, tim.PAGE_SIZE)

    entries = [
        (STAGE_MESH, mesh.write_gmd(stage)),
        (STAGE_COL, collision.write_col(world)),
        (texture_entry, tim_bytes),
    ]
    if report:
        print(report)
    archive = pack.write_pka(entries)

    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, ARCHIVE)
    with open(path, "wb") as handle:
        handle.write(archive)

    return {
        "path": path,
        "size": len(archive),
        "tris": len(stage),
        "verts": len(stage.verts),
        "col_tris": len(world),
        "grid": (world.cells_x, world.cells_z),
        "entries": [(name, len(data)) for name, data in entries],
    }


def verify(path):
    with open(path, "rb") as handle:
        data = handle.read()

    order, entries = pack.read_pka(data)
    print(f"archive {path}: {len(data)} bytes, {len(order)} entries")
    assert len(entries) == 3, f"expected 3 assets, found {len(entries)}"

    verts, tris = mesh.read_gmd(entries[STAGE_MESH])
    print(f"  {STAGE_MESH:10s} {len(verts):6d} verts {len(tris):6d} tris")
    assert len(tris) > 0

    world = collision.read_col(entries[STAGE_COL])
    print(f"  {STAGE_COL:10s} {len(world['tris']):6d} tris "
          f"grid {world['cells'][0]}x{world['cells'][1]} cell {world['cell']}")
    assert len(world["tris"]) > 0

    # Every triangle must be reachable from some cell, or the player will fall
    # through it silently.
    reachable = set(world["ids"])
    assert reachable == set(range(len(world["tris"]))), (
        f"{len(set(range(len(world['tris']))) - reachable)} triangles are not in any cell"
    )

    if LAND_PTX in entries:
        pages = atlas.read_ptx(entries[LAND_PTX])
        print(f"  {LAND_PTX:10s} {len(pages)} pages of {pages[0]['size'][0]}"
              f"x{pages[0]['size'][1]}, first at {pages[0]['vram']}")
        # Every triangle must name a page the file actually holds, or the GPU
        # reads whatever VRAM happens to be at that index.
        stray = sum(1 for tri in tris if tri[13] >= len(pages))
        assert stray == 0, f"{stray} triangles name a page that is not in the file"
    else:
        summary = tim.read_tim_summary(entries[GROUND_TIM])
        blocks = summary["blocks"]
        print(f"  {GROUND_TIM:10s} mode {summary['mode']} bpp, "
              f"image {blocks['image']['w']}x{blocks['image']['h']} at "
              f"({blocks['image']['x']},{blocks['image']['y']}), "
              f"clut {blocks['clut']['w']}x{blocks['clut']['h']} at "
              f"({blocks['clut']['x']},{blocks['clut']['y']})")
        assert summary["mode"] == 0, "expected a 4-bit TIM"

    assert len(data) <= ARCHIVE_LIMIT, (
        f"archive is {len(data)} bytes, over the {ARCHIVE_LIMIT} byte RAM budget"
    )

    # The player spawns at the world origin; if that column has no ground it
    # starts falling before the first frame.
    assert selfcheck.ground_at(world, 0, 0) is not None, "spawn point has no ground"

    # The stage's collision must describe the same surface as its geometry, or
    # the player falls through the floor at build time instead of run time.
    worst = selfcheck.check(world, verts, tris)
    print(f"  collision matches the drawn surface to {worst:.2f} units")

    print("  verify ok")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Build PSKatana assets.")
    parser.add_argument("--out", required=True, help="output directory")
    parser.add_argument("--module",
                        help="a decompressed stage module (STG01.PRS) to "
                             "convert instead of the generated level")
    parser.add_argument("--module-prs", action="store_true",
                        help="--module is PRS compressed")
    parser.add_argument("--pvm", action="append", default=[],
                        help="a PVM the land's textures come from (repeatable)")
    parser.add_argument("--pvm-prs", action="store_true",
                        help="every --pvm is PRS compressed")
    parser.add_argument("--table",
                        help="land table address in the module, as hex")
    parser.add_argument("--triangles", type=int, default=2400,
                        help="triangle budget for the converted land "
                             "(default 2400: one frame's draw)")
    parser.add_argument("--far", type=float,
                        help="drop chunks further than this from the start")
    parser.add_argument("--pages", type=int, default=32,
                        help="texture pages to keep in VRAM (default 32; the "
                             "layout has 88 slots)")
    parser.add_argument("--obj", help="optional OBJ to use as the stage mesh")
    parser.add_argument("--ground-texture",
                        help="PVM/PVR to take the ground page from")
    parser.add_argument("--ground-page", type=int, default=0,
                        help="page index inside --ground-texture")
    parser.add_argument("--ground-prs", action="store_true",
                        help="--ground-texture is PRS compressed")
    parser.add_argument("--verify", action="store_true", help="re-parse the output")
    args = parser.parse_args(argv)

    table_address = int(args.table, 16) if args.table else None
    info = build_assets(args.out, args.obj, args.ground_texture,
                        args.ground_page, args.ground_prs, args.module,
                        args.module_prs, args.pvm, args.pvm_prs,
                        table_address, args.triangles, args.far, args.pages)
    print(f"{info['tris']} tris, {info['verts']} verts, "
          f"{info['col_tris']} collision tris, grid {info['grid'][0]}x{info['grid'][1]}")
    print(f"wrote {info['path']} ({info['size']} bytes)")

    if args.verify:
        verify(info["path"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
