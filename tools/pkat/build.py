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
import struct
import sys

from . import (atlas, character as character_module, collision, dctex, land,
               level, mesh, pack, scenery, selfcheck, setpieces, tim)

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "dcst"))

import module as dcs_module  # noqa: E402  (path set up above)
import prs  # noqa: E402

STAGE_MESH = "LEVEL.GMD"
STAGE_COL = "LEVEL.COL"
GROUND_TIM = "GROUND.TIM"
LAND_PTX = "LAND.PTX"
CHARACTER_MESH = "SONIC.GMD"
BALL_MESH = "SONICBALL.GMD"
ARCHIVE = "pskatana.pka"

# The runtime loads the whole archive into one buffer, so keep it honest: this
# is the slice that sits resident, not the whole act, whose land alone is 15 771
# triangles. 320 KiB of the PS1's 2 MiB is a sixth of RAM for the entire stage
# and the player, and it is one CD read at load time.
ARCHIVE_LIMIT = 448 * 1024


# Where Emerald Coast begins: the decompilation's own start table, the
# `sonic_starts` array in src/stage/stage.c, which stage_place_player reads.
# Its STAGE_BEACH entries are the three acts, indexed the way the disc's files
# are (SET0100S is act 0, SET0101S is act 1). The act this build ships is act
# 1: its land is the 152-entry `beach_act1_land` in modules/stg01/land1.c, and
# its set file is SET0101S.BIN -- act 1's start point sits on that land's own
# corner (x -986 against the land's -983, z -2 856 against -2 897), which is
# what a correct pairing looks like. Act 0's start is near the origin and its
# set spans z -150..1 916, none of which is on act 1's land at all.
BEACH_ACTS = {
    0: (-9.0, 16.0, 4.0),
    1: (-986.5, 1145.0, -2856.0),
    2: (5815.0, 5.0, 1136.0),
}
BEACH_ACT = 1
# 0x4000, a quarter turn, in this build's 256 units to the circle.
BEACH_START_ANGLE = 64


def act_start(act=BEACH_ACT):
    """The act's start point, as the game itself places the player."""
    return BEACH_ACTS[act]


def land_assets(module_path, module_prs=False, pvm_paths=(), pvm_prs=False,
                table_address=None, budget=None, far=None, set_paths=(),
                props_pvm=None, prop_budget=600, prop_far=1200.0,
                props_verbose=False, character_path=None, camera_path=None,
                max_edge=0.0, prop_map=()):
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

    # Where the act begins: the start point the game's own table gives, not a
    # chunk's bounding centre and not a camera zone. The land slice is ranked
    # from it and the origin shift puts that point at the world origin, which
    # is where the player spawns.
    spawn = act_start()
    # `convert` splits the mesh for the affine texture mapping; the texel UVs
    # stay unresolved until the atlas has placed the pages (see `build_assets`).
    # Collision is left alone, so the ground is the same surface either way.
    converted = land.convert(module, table=table, pages=pages, budget=budget,
                             near=spawn, far=far, max_edge=max_edge)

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

    prop_first = []
    if set_paths and props_pvm:
        with open(props_pvm, "rb") as handle:
            prop_texs = dctex.load(handle.read(), pvm_prs)
        prop_names = []
        for tex in prop_texs:
            try:
                width, height, pixels = dctex.pvm.decode(tex)
            except dctex.pvm.PvmError:
                continue
            name = tex.name.lower()
            prop_names.append(name)
            pages.setdefault(name, (width, height, pixels))

        placed = []
        for path in set_paths:
            placed.extend(setpieces.load(path))
        kinds, _texlist = scenery.resolve(module, prop_names)
        if props_verbose:
            for kind in kinds:
                model = (f"{kind.object:#010x} {kind.triangles:4d} tris"
                         if kind.object else "--")
                print(f"  kind {kind.id:2d} {kind.name:<12} {model}")
        by_id = {kind.id: kind for kind in kinds}
        mapped_report = []
        for name, address in prop_map:
            kind = next((k for k in kinds if k.name == name), None)
            if kind is None:
                raise SystemExit(f"--props-map: no kind named {name!r}")
            triangles = scenery.triangles_of(module, address)
            if not triangles:
                raise SystemExit(f"--props-map: nothing at {address:#010x} "
                                 f"for {name!r}")
            kind.object = address
            kind.triangles = len(triangles)
            prop_first.append(kind.id)
            mapped_report.append(f"  {name} mapped to {address:#010x}, "
                                 f"{kind.triangles} triangles")
        props = scenery.convert(module, placed, by_id, converted, pages,
                                near=spawn, far=prop_far, budget=prop_budget,
                                first=prop_first)
        props_report = "\n" + "\n".join(mapped_report + [props.report()])

    # The player's own mesh shares the stage's page namespace and its .ptx, so
    # one upload covers the frame; merging here keeps the two from drifting
    # into different VRAM layouts.
    character = []
    if character_path:
        parts, char_pages, char_images, char_lines = character_module.build(
            character_path)
        base = len(converted.page_names)
        for name in char_pages:
            converted.page_names.append(name)
            converted.page_counts.append(0)
            pages[name] = char_images[name]
        for _asset, model in parts:
            model.tris = [tri[:6] + (tri[6] + base,) for tri in model.tris]
            for tri in model.tris:
                converted.page_counts[tri[6]] += 1
        character = parts
        props_report += "\n" + "\n".join(char_lines)

    shift = (-round(spawn[0]), 0.0, -round(spawn[2]))
    _shift(converted, shift)
    return converted, pages, spawn, candidates, props_report, character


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
                 budget=None, far=None, page_limit=64, set_paths=(),
                 props_pvm=None, prop_budget=600, prop_far=1200.0,
                 props_verbose=False, character_path=None, camera_path=None,
                 max_edge=0.0, prop_map=()):
    report = None
    tex = None
    texture_entry = GROUND_TIM
    character = []
    if module_path:
        (converted, pages, spawn, candidates, props_report,
         character) = land_assets(
            module_path, module_prs, pvm_paths, pvm_prs, table_address,
            budget, far, set_paths, props_pvm, prop_budget, prop_far,
            props_verbose, character_path, camera_path, max_edge, prop_map)
        stage = converted.mesh
        # 128 units is about 9 m in the act's own units, which is the scale the
        # queries are asked at now: a 1 m character does not want to sweep a
        # 38 m cell's worth of triangles every frame.
        world = collision.ColWorld(converted.collision, cell=128)
        texture_entry = LAND_PTX
        tim_bytes, page_lines = atlas.build(
            pages, converted, limit=page_limit,
            extras=[model for _name, model in character])
        # The atlas has placed every page, so now the UVs can be resolved:
        # the converter kept them in the texture's own texels for exactly this.
        land.fit_uvs(converted)
        report = (converted.report() + props_report
                  + "\n  " + "\n  ".join(page_lines)
                  + f"\n  land tables in the module: {candidates}"
                  + "\n  " + (f"act {BEACH_ACT} start from the game's start "
                              f"table at ({spawn[0]:.1f}, {spawn[1]:.1f}, "
                              f"{spawn[2]:.1f}), facing {BEACH_START_ANGLE}")
                  + f"\n  origin shifted by ({-spawn[0]:.0f}, {-spawn[2]:.0f}) "
                    f"so the player spawns at the act's start")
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

    slots = getattr(converted, "page_slots", None) if module_path else None
    entries = [
        (STAGE_MESH, mesh.write_gmd(stage, slots)),
        (STAGE_COL, collision.write_col(world)),
        (texture_entry, tim_bytes),
    ]
    for name, model in character:
        entries.append((name, mesh.write_gmd(model, slots)))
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


def parse_props_map(pairs):
    """`KIND=ADDR` arguments as `(name, address)`."""
    out = []
    for pair in pairs:
        name, _sep, address = pair.rpartition("=")
        if not name or not address:
            raise SystemExit(f"--props-map wants KIND=ADDR, got {pair!r}")
        out.append((name, int(address, 16)))
    return out


def scan_objects(module_path, module_prs=False, pvm_path=None,
                 pvm_prs=False, table_address=None):
    """Print the object trees the stage module holds and nothing draws yet.

    These are the set-piece kinds that resolve to no model (see
    `docs/EMERALD_COAST.md`): the module still holds their geometry, and the
    data carries no name for it, so the listing is what an identification has
    to work from -- triangles, size and the textures the materials index.
    """
    with open(module_path, "rb") as handle:
        data = handle.read()
    if module_prs:
        data = prs.decompress(data)
    module = dcs_module.Module(data)

    names = []
    if pvm_path:
        with open(pvm_path, "rb") as handle:
            raw = handle.read()
        for tex in dctex.load(raw, pvm_prs):
            names.append(tex.name.lower())

    module.find_land_table(table_address)
    found_kinds, _texlist = scenery.resolve(module, names)
    pool = scenery.unclaimed(module, found_kinds, names)
    resolved = sum(1 for kind in found_kinds if kind.object)
    print(f"kinds with a model: {resolved} of {len(found_kinds)}")
    print(f"object trees in the module that nothing draws: {len(pool)}, "
          f"{sum(entry[0] for entry in pool)} triangles")
    print(f"{'address':>12} {'tris':>5} {'size x,y,z':>18}  textures")
    for count, address, size, textures in pool[:20]:
        print(f"{address:#012x} {count:5d} {size[0]:6.0f},{size[1]:6.0f},"
              f"{size[2]:6.0f}  {', '.join(textures[:4])}")
    return 0


def verify(path):
    with open(path, "rb") as handle:
        data = handle.read()

    order, entries = pack.read_pka(data)
    print(f"archive {path}: {len(data)} bytes, {len(order)} entries")
    assert len(entries) in (3, 4, 5), f"unexpected asset count {len(entries)}"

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
        # And every UV corner has to land inside its own page's block: u
        # within the block's width, v within it once the page's VRAM row is
        # taken off. A corner past either samples a neighbouring page or
        # whatever else happens to be in VRAM there.
        block = pages[0]["repeat"] * pages[0]["size"][0]
        outside = 0
        for tri in tris:
            row = pages[tri[13]]["vram"][1] & 0xFF
            for k in range(3):
                if tri[7 + k * 2] >= block or (tri[8 + k * 2] - row) & 0xFF >= block:
                    outside += 1
        assert outside == 0, f"{outside} UV corners fall outside their page"
    else:
        summary = tim.read_tim_summary(entries[GROUND_TIM])
        blocks = summary["blocks"]
        print(f"  {GROUND_TIM:10s} mode {summary['mode']} bpp, "
              f"image {blocks['image']['w']}x{blocks['image']['h']} at "
              f"({blocks['image']['x']},{blocks['image']['y']}), "
              f"clut {blocks['clut']['w']}x{blocks['clut']['h']} at "
              f"({blocks['clut']['x']},{blocks['clut']['y']})")
        assert summary["mode"] == 0, "expected a 4-bit TIM"

    page_count = (len(atlas.read_ptx(entries[LAND_PTX]))
                  if LAND_PTX in entries else 1)
    if CHARACTER_MESH in entries:
        cverts, ctris = mesh.read_gmd(entries[CHARACTER_MESH])
        print(f"  {CHARACTER_MESH:10s} {len(cverts):6d} verts {len(ctris):6d} tris")
        assert len(ctris) > 0, "the character mesh has no triangles"
        # It is drawn in the player's own frame: stood on y = 0, and no taller
        # than the player's body, or it clips through the camera.
        low = min(v[1] for v in cverts)
        high = max(v[1] for v in cverts)
        assert low >= -4, f"the character's feet are {low} below its origin"
        assert 150 <= high <= 260, f"the character is {high} units tall"
        # Every triangle must name a page the .ptx kept, same as the stage.
        stray = sum(1 for tri in ctris if tri[13] >= page_count)
        assert stray == 0, (f"{stray} character triangles name a page that is "
                            f"not in the file")
        textured = sum(1 for tri in ctris if tri[13] != 0xFFFF)
        assert textured >= len(ctris) - 1, (
            f"{len(ctris) - textured} character triangles are untextured"
        )

    if BALL_MESH in entries:
        bverts, btris = mesh.read_gmd(entries[BALL_MESH])
        print(f"  {BALL_MESH:10s} {len(bverts):6d} verts {len(btris):6d} tris")
        assert len(btris) > 0, "the spin ball has no triangles"
        # The ball is drawn in the player's frame too: centred on the player's
        # own axis (so it spins about its middle) and sitting on y = 0, or it
        # floats or sinks while rolling.
        xs = [v[0] for v in bverts]
        ys = [v[1] for v in bverts]
        zs = [v[2] for v in bverts]
        assert abs(min(xs) + max(xs)) <= 6, (
            f"the ball is {min(xs)}..{max(xs)} in x, not centred")
        assert abs(min(zs) + max(zs)) <= 6, (
            f"the ball is {min(zs)}..{max(zs)} in z, not centred")
        assert -4 <= min(ys) <= 4, f"the ball's lowest point is y {min(ys)}"
        assert 60 <= max(ys) - min(ys) <= 200, (
            f"the ball is {max(ys) - min(ys)} units across")
        stray = sum(1 for tri in btris if tri[13] >= page_count)
        assert stray == 0, (f"{stray} ball triangles name a page that is "
                            f"not in the file")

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
    parser.add_argument("--out", help="output directory")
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
    parser.add_argument("--subdivide", type=float, default=64.0,
                        help="split land triangles with an edge longer "
                             "than this many units, for the affine "
                             "texture mapping (default 64)")
    parser.add_argument("--triangles", type=int, default=2400,
                        help="triangle budget for the converted land "
                             "(default 2400: one frame's draw)")
    parser.add_argument("--far", type=float,
                        help="drop chunks further than this from the start")
    parser.add_argument("--pages", type=int, default=64,
                        help="texture pages to keep in VRAM (default 64; the "
                             "layout has 88 slots)")
    parser.add_argument("--set", action="append", default=[], dest="set_files",
                        help="an act's set file (SET0100S.BIN) whose objects "
                             "are converted and placed (repeatable)")
    parser.add_argument("--props-pvm",
                        help="the PVM the set pieces' textures come from "
                             "(OBJ_BEACH.PRS); its pages are matched to the "
                             "module's texlist by name")
    parser.add_argument("--props", type=int, default=600,
                        help="triangle budget for the converted set pieces "
                             "(default 600: a handful of palms with the fences "
                             "and tufts that stand among them)")
    parser.add_argument("--props-map", action="append", default=[],
                        metavar="KIND=ADDR",
                        help="give a kind with no model in the disc's code the "
                             "object at ADDR (repeatable), for the objects "
                             "matched by hand out of --scan-objects")
    parser.add_argument("--props-report", action="store_true",
                        help="print every kind's model, object address and "
                             "triangle count")
    parser.add_argument("--props-far", type=float, default=1200.0,
                        help="place set pieces within this distance of the "
                             "start (default 2000 units)")
    parser.add_argument("--character",
                        help="a character OBJ to convert into SONIC.GMD "
                             "(models/championshipsonic/Sonic.obj)")
    parser.add_argument("--act", type=int, default=BEACH_ACT,
                        help="which Emerald Coast act's start point to build "
                             "from (default 1: beach_act1_land, SET0101S)")
    parser.add_argument("--obj", help="optional OBJ to use as the stage mesh")
    parser.add_argument("--ground-texture",
                        help="PVM/PVR to take the ground page from")
    parser.add_argument("--ground-page", type=int, default=0,
                        help="page index inside --ground-texture")
    parser.add_argument("--ground-prs", action="store_true",
                        help="--ground-texture is PRS compressed")
    parser.add_argument("--scan-objects", action="store_true",
                        help="list the object trees in the module that the "
                             "land and the resolved kinds do not draw, and "
                             "exit without converting")
    parser.add_argument("--verify", action="store_true", help="re-parse the output")
    args = parser.parse_args(argv)

    table_address = int(args.table, 16) if args.table else None
    if args.scan_objects:
        return scan_objects(args.module, args.module_prs,
                            args.props_pvm or (args.pvm[0] if args.pvm else None),
                            args.pvm_prs, table_address)
    if not args.out:
        parser.error("--out is required unless --scan-objects is given")
    info = build_assets(args.out, args.obj, args.ground_texture,
                        args.ground_page, args.ground_prs, args.module,
                        args.module_prs, args.pvm, args.pvm_prs,
                        table_address, args.triangles, args.far, args.pages,
                        args.set_files, args.props_pvm, args.props,
                        args.props_far, args.props_report, args.character,
                        None, args.subdivide,
                        prop_map=parse_props_map(args.props_map))
    print(f"{info['tris']} tris, {info['verts']} verts, "
          f"{info['col_tris']} collision tris, grid {info['grid'][0]}x{info['grid'][1]}")
    print(f"wrote {info['path']} ({info['size']} bytes)")

    if args.verify:
        verify(info["path"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
