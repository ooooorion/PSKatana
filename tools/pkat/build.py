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

from . import collision, dctex, level, mesh, pack, selfcheck, tim

STAGE_MESH = "LEVEL.GMD"
STAGE_COL = "LEVEL.COL"
GROUND_TIM = "GROUND.TIM"
ARCHIVE = "pskatana.pka"

# The runtime loads the whole archive into one buffer, so keep it honest.
ARCHIVE_LIMIT = 192 * 1024


def build_assets(out_dir, obj_path=None, ground_texture=None, ground_page=0,
                 ground_prs=False):
    if obj_path:
        stage = mesh.load_obj(obj_path, colour=(150, 150, 150), scale=1.0)
        # Collision comes from the same triangles, so a level cannot be
        # visibly solid but walkable.
        col_tris = []
        for i0, i1, i2, colour, uv, flags in stage.tris:
            tri = (stage.verts[i0], stage.verts[i1], stage.verts[i2])
            col_tris.append((tri, collision.COL_SOLID | collision.COL_GROUND))
        world = collision.ColWorld(col_tris)
        tex = level.build_texture()
    else:
        stage, world, tim_bytes = level.build()
        tex = None

    if ground_texture:
        with open(ground_texture, "rb") as handle:
            pages = dctex.load(handle.read(), ground_prs)
        tim_bytes, _ = dctex.page_to_tim(pages[ground_page])
    elif tex is not None:
        tim_bytes = tim.build_4bit_tim(tex, tim.PAGE_SIZE, tim.PAGE_SIZE)

    entries = [
        (STAGE_MESH, mesh.write_gmd(stage)),
        (STAGE_COL, collision.write_col(world)),
        (GROUND_TIM, tim_bytes),
    ]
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
    parser.add_argument("--obj", help="optional OBJ to use as the stage mesh")
    parser.add_argument("--ground-texture",
                        help="PVM/PVR to take the ground page from")
    parser.add_argument("--ground-page", type=int, default=0,
                        help="page index inside --ground-texture")
    parser.add_argument("--ground-prs", action="store_true",
                        help="--ground-texture is PRS compressed")
    parser.add_argument("--verify", action="store_true", help="re-parse the output")
    args = parser.parse_args(argv)

    info = build_assets(args.out, args.obj, args.ground_texture,
                        args.ground_page, args.ground_prs)
    print(f"{info['tris']} tris, {info['verts']} verts, "
          f"{info['col_tris']} collision tris, grid {info['grid'][0]}x{info['grid'][1]}")
    print(f"wrote {info['path']} ({info['size']} bytes)")

    if args.verify:
        verify(info["path"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
