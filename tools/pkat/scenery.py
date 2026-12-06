"""Emerald Coast's set pieces: which kind draws which model, and where.

The stage's set files (`SET0100S.BIN` ...) carry placement only -- a kind id, an
angle, a position and a scale. The geometry is in the stage module
(`STG01.PRS`), as `NJS_OBJECT` trees, and nothing in the data links the two:
every one of `beach_object_kinds[84]`'s `.param` is NULL, so a kind reaches its
model only through its `step` function.

This module closes that gap by reading the code, which is exact and needs no
decompilation of the stage:

1. **The kinds table.** `struct object_list { Sint16 count; object_kind* kinds; }`
   is one 8-byte record in the module, found by scanning for a count that is
   plausible and a pointer whose 84 records all pass `_kind_ok`. Emerald Coast's
   is the only one that does, and its names are the artists' own -- `YASI0`,
   `O BUNGA`, `O IWA`, `O FENCE A` -- so a wrong table cannot pass unnoticed.

2. **The model per kind.** A kind's `step` is a function in the module. Walking
   its instructions until the SH-4 `rts`/`nop` that ends it and resolving every
   `MOV.L @(disp,PC)` gives the addresses that function uses; the ones that
   point at an `NJS_OBJECT` (or at an `NJS_ACTION`, whose first field is the
   object) are the kind's models. Where a kind holds several -- a bungalow and
   its fence, a palm and its fronds -- the largest is the one to draw.

3. **The textures.** Every set-piece material indexes `obj_beach_texlist`, which
   is the module's 90-entry texlist whose names are `am_sea*`; those pages are
   `OBJ_BEACH.PRS`, not any of the three PVMs the land uses. The texlist is
   matched to the PVM by name, so a mismatched pair cannot be packed.

The result is baked into the stage mesh with each placement's transform applied
offline: the PS1 has no instancing worth the RAM (a palm is ~300 triangles, and
989 placements would need a matrix and a distance test each), and baking keeps
`src/game/level.c` unchanged -- it already draws whatever triangles the .gmd
holds, page by page.
"""

import struct

from . import collision, mesh
from .land import IDENTITY, _apply, _matrix, _mul

KIND_SIZE = 20
TEXNAME_SIZE = 12
OBJECT_SIZE = 52
MODEL_SIZE = 40
MESHSET_SIZE = 24
MATERIAL_SIZE = 20

MESHSET_3 = 0x0000
MESHSET_4 = 0x4000
MESHSET_N = 0x8000
MESHSET_TRIMESH = 0xC000

# A placement's scale is sometimes 0, which would collapse the model to
# nothing; the original reads it as "unscaled". Negative scales mirror, which
# the PS1 path would have to unwind per triangle, so the magnitude is used.
SCALE_MAX = 12.0

# Kinds whose model is a solid the player can stand on or bump into. Everything
# else -- grass, coral, gulls, footprints, umbrellas -- is drawn only: making a
# beach's grass tufts solid would trap the player in it.
SOLID_NAMES = {
    "O BUNGA", "O BFLOOT", "O BGIRO", "O IWA", "O IWAPO", "O ROCK", "O Rock2",
    "O FENA", "O FENB", "O FENC", "O FEND", "O SEKITYU", "O PIER", "O BIGROCK",
    "O ARCHROCK", "O BED", "O K2", "O JUMP",
}


class Kind:
    __slots__ = ("id", "name", "step", "create", "attr", "object", "texlist",
                 "names", "triangles")

    def __init__(self, index, name, step, create, attr):
        self.id = index
        self.name = name
        self.step = step
        self.create = create
        self.attr = attr
        self.object = 0
        self.texlist = 0
        self.names = []       # the texlist's page names, in texture-id order
        self.triangles = 0


class Props:
    """The converted set pieces: how many, of which kinds, and how to report."""

    def __init__(self):
        self.instances = 0
        self.triangles = 0
        self.kinds = {}          # kind name -> placements drawn
        self.skipped = []        # (kind name, why)
        self.decorative = []     # drawn triangle indices with no collision twin
        self.pages = 0           # distinct texture pages claimed

    def report(self):
        lines = [f"set pieces: {self.instances} placements, {self.triangles} "
                 f"triangles, {len(self.kinds)} kinds, {self.pages} pages"]
        top = sorted(self.kinds.items(), key=lambda kv: -kv[1])[:8]
        if top:
            lines.append("  by count: "
                         + ", ".join(f"{name} x{count}" for name, count in top))
        if self.skipped:
            missing = sorted({name for name, _why in self.skipped})
            lines.append(f"  {len(missing)} kinds have no model "
                         f"({len(self.skipped)} placements): "
                         + ", ".join(missing))
        return "\n".join(lines)


# -- the kinds table -------------------------------------------------------


def _kind_ok(module, addr):
    """Whether `addr` reads as a struct object_kind, or None."""
    try:
        raw = module._at(addr, KIND_SIZE)
    except Exception:
        return None
    create, level, attr = struct.unpack_from("<BBh", module.data, raw)
    rng, param, step, name = struct.unpack_from("<IIII", module.data, raw + 4)
    if param or create & ~0x3F or level > 8 or attr & ~0x0FFF:
        return None
    rng_value = struct.unpack("<f", struct.pack("<I", rng))[0]
    if rng_value != 0.0 and not (0.0 < rng_value < 1e12):
        return None
    # A kind's step is in the stage module when the behaviour is the stage's
    # own (palms, piers, rocks) and in the main binary when it is the game's
    # (rings, springs, badniks). `1ST_READ.BIN` links at 0x8C010000, so an
    # address in that window is a plausible step even though this tool never
    # opens that file -- the 84-record run is what makes the table unique.
    if not (_inside(module, step, 2) or 0x8C000000 <= step < 0x8D000000):
        return None
    if not _inside(module, name, 1):
        return None
    return create, attr, step, name


def _inside(module, addr, length=1):
    offset = addr - module.base
    return 0 <= offset and offset + length <= module.size


def find_object_list(module, minimum=20, maximum=512):
    """`(count, kinds_address)` of the module's object list.

    A candidate is accepted only when *every* record it names reads as an
    object_kind, which is a strong enough test that a stray pointer cannot
    pass: 84 records of 20 bytes agree on six fields at once.
    """
    found = []
    data = module.data
    for offset in range(0, module.size - 8, 4):
        count = struct.unpack_from("<H", data, offset)[0]
        if count < minimum or count > maximum:
            continue
        kinds = struct.unpack_from("<I", data, offset + 4)[0]
        if not _inside(module, kinds, count * KIND_SIZE):
            continue
        for i in range(count):
            if _kind_ok(module, kinds + i * KIND_SIZE) is None:
                break
        else:
            found.append((count, kinds, module.base + offset))
    if not found:
        raise ValueError("no object list in this module")
    if len(found) > 1:
        raise ValueError(f"{len(found)} object lists in this module: "
                         + ", ".join(f"{c} at {k:#010x}" for c, k, _ in found))
    count, kinds, _list_addr = found[0]
    return count, kinds


def _string(module, addr, limit=48):
    try:
        return module.string(addr, limit)
    except Exception:
        return ""


def kinds(module):
    """The module's object kinds, with their steps; models are resolved later."""
    count, address = find_object_list(module)
    out = []
    for i in range(count):
        create, attr, step, name = _kind_ok(module, address + i * KIND_SIZE)
        out.append(Kind(i, _string(module, name).strip(), step, create, attr))
    return out


# -- texlists --------------------------------------------------------------


def texlist(module, addr):
    """The names in an `NJS_TEXLIST` at `addr`, or None if it is not one."""
    if not _inside(module, addr, 8):
        return None
    textures = module.u32(addr)
    count = module.u32(addr + 4)
    if not (1 <= count <= 1024) or not _inside(module, textures,
                                               count * TEXNAME_SIZE):
        return None
    names = []
    for i in range(count):
        pointer = module.u32(textures + i * TEXNAME_SIZE)
        if not _inside(module, pointer, 1):
            return None
        name = _string(module, pointer)
        if not name or any(not (32 <= ord(c) < 127) for c in name):
            return None
        names.append(name)
    return names


def find_texlist(module, names):
    """The module texlist whose names are exactly `names`, or None.

    Matching on the PVM's own page names is what keeps a texlist and a page
    archive from being paired when they do not belong together: a wrong pair
    would sample the right UV out of the wrong art and look like a texture bug.
    """
    wanted = [n.lower() for n in names]
    if not wanted:
        return None
    count = len(wanted)
    data = module.data
    for offset in range(0, module.size - 8, 4):
        # cheap reject before the array walk: the count must match, and the
        # texname array it points at must be inside the module
        if struct.unpack_from("<I", data, offset + 4)[0] != count:
            continue
        addr = module.base + offset
        textures = struct.unpack_from("<I", data, offset)[0]
        if not _inside(module, textures, count * TEXNAME_SIZE):
            continue
        got = texlist(module, addr)
        if got and [n.lower() for n in got] == wanted:
            return addr
    return None





# -- models ----------------------------------------------------------------


def _model_ok(module, addr):
    if not _inside(module, addr, MODEL_SIZE):
        return None
    points = module.u32(addr)
    nb_point = module.u32(addr + 8)
    meshsets = module.u32(addr + 12)
    mats = module.u32(addr + 16)
    packed = module.u32(addr + 20)
    nb_meshset = packed & 0xFFFF
    nb_mat = packed >> 16
    if not (1 <= nb_point <= 65535 and 1 <= nb_meshset <= 512
            and 1 <= nb_mat <= 512):
        return None
    if not (_inside(module, points, nb_point * 12)
            and _inside(module, meshsets, nb_meshset * MESHSET_SIZE)
            and _inside(module, mats, nb_mat * MATERIAL_SIZE)):
        return None
    radius = module.f32(addr + 36)
    if not (0.0 < radius < 100000.0):
        return None
    return nb_point, nb_meshset, nb_mat


def object_ok(module, addr):
    """Whether `addr` is an `NJS_OBJECT` whose model resolves."""
    if not _inside(module, addr, OBJECT_SIZE):
        return False
    if module.u32(addr) & ~0x3F:
        return False
    model = module.u32(addr + 4)
    if not _inside(module, model) or not _model_ok(module, model):
        return False
    pos = [module.f32(addr + 8 + 4 * i) for i in range(3)]
    scl = [module.f32(addr + 32 + 4 * i) for i in range(3)]
    if any(abs(v) > 100000.0 for v in pos):
        return False
    if any(not (0.0001 <= abs(v) <= 1000.0) for v in scl):
        return False
    for field in (44, 48):
        pointer = module.u32(addr + field)
        if pointer and not _inside(module, pointer):
            return False
    return True


def action_object(module, addr):
    """The object of an `NJS_ACTION` at `addr`, or 0.

    `NJS_ACTION { NJS_OBJECT* object; NJS_MOTION* motion; }` -- the palms and
    the waterfall are animated, so the kind's code names the action rather than
    the object, and the object is the first word of it.
    """
    if not _inside(module, addr, 8):
        return 0
    obj = module.u32(addr)
    motion = module.u32(addr + 4)
    if not object_ok(module, obj):
        return 0
    if not _inside(module, motion, 12):
        return 0
    frames = module.u32(motion + 4)
    if not (1 <= frames <= 100000):
        return 0
    return obj


def _objects_at(module, literal):
    """The objects a literal can name, in the order worth trying.

    Most kinds load the `NJS_OBJECT` itself, but three other shapes appear and
    each is a real one rather than noise:

    * an `NJS_ACTION`, whose first field is the object (the palms sway);
    * a literal four bytes into the object, naming its model field -- the
      rock's code loads `&obj.model`;
    * an array of object pointers, one per variant (the parasol has four).

    A kind takes the largest of whatever it names, so a table that also lists
    small parts does not hide the body.
    """
    out = []
    if object_ok(module, literal):
        out.append((0, literal))
    action = action_object(module, literal)
    if action:
        out.append((1, action))
    if _inside(module, literal - 4, 4) and object_ok(module, literal - 4):
        out.append((2, literal - 4))
    # an array of object pointers, one per variant
    if not out:
        for i in range(8):
            at = literal + i * 4
            if not _inside(module, at, 4):
                break
            pointer = module.u32(at)
            if not _inside(module, pointer) or not object_ok(module, pointer):
                break
            out.append((3, pointer))
    # a structure inside the object's block: the palm's code names a word
    # 0x28 bytes before the object itself, so the nearest object to the
    # literal, nearest first, is the one it means
    if not out:
        for back in range(4, 0x44, 4):
            for at in (literal - back, literal + back):
                if _inside(module, at, OBJECT_SIZE) and object_ok(module, at):
                    out.append((4, at))
                    break
            if out:
                break
    return out


def function_literals(module, start):
    """(instruction address, literal) for a function body starting at `start`.

    The body ends at the SH-4 `rts` / `nop` pair that returns from it; past
    that is the literal pool, whose words are data and would otherwise read as
    more `MOV.L` instructions. That matters: a pool holds dozens of pointers,
    and counting them as code is what makes a small function look like it uses
    every model in its translation unit.
    """
    data = module.data
    out = []
    if not _inside(module, start, 2):
        return out
    addr = start
    while _inside(module, addr, 4):
        word, following = struct.unpack_from("<HH", data, addr - module.base)
        if (word & 0xF000) == 0xD000:
            target = ((addr + 4) & ~3) + (word & 0x0FF) * 4
            if _inside(module, target, 4):
                out.append((addr, module.u32(target)))
        if word == 0x000B and following == 0x0009:   # rts; nop
            break
        addr += 2
    return out


def triangles_of(module, root):
    """Every triangle of an object tree, in the object's own space."""
    return _tree(module, root)[0]


def _tree(module, root):
    """(triangles, node addresses) of an object tree.

    The addresses matter when picking a kind's model: a palm's fronds are
    objects of their own, so the palm reached through an animation holds them,
    and the tree that contains another candidate is the one to draw.
    """
    tris = []
    nodes = set()
    walk = [(root, IDENTITY)]
    seen = set()
    while walk:
        addr, parent = walk.pop()
        if addr in seen or not object_ok(module, addr):
            continue
        seen.add(addr)
        nodes.add(addr)
        node = module.object(addr)
        here = _mul(parent, _matrix(node))
        if node.model:
            _model_triangles(module, node.model, here, tris)
        if node.child:
            walk.append((node.child, here))
        if node.sibling:
            walk.append((node.sibling, parent))
    return tris, nodes


def _model_triangles(module, addr, transform, out):
    model = module.model(addr)
    if not model.points or not model.meshsets:
        return
    points = [_apply(transform[0], transform[1], module.point(model.points, i))
              for i in range(model.nb_point)]
    for m in range(model.nb_meshset):
        try:
            meshset = module.meshset(model.meshsets + m * MESHSET_SIZE)
        except Exception:
            continue
        texture = -1
        if model.mats and meshset.material < model.nb_mat:
            try:
                texture = module.material(
                    model.mats + meshset.material * MATERIAL_SIZE).texture
            except Exception:
                texture = -1
        polygons = []
        if meshset.type == MESHSET_TRIMESH:
            for indices, reverse in module.strips(meshset):
                for k in range(len(indices) - 2):
                    tri = [indices[k], indices[k + 1], indices[k + 2]]
                    if (k & 1) ^ reverse:
                        tri = [tri[1], tri[0], tri[2]]
                    polygons.append(tri)
        elif meshset.type in (MESHSET_3, MESHSET_4, MESHSET_N):
            for polygon in module.polygons(meshset):
                for k in range(1, len(polygon) - 1):
                    polygons.append([polygon[0], polygon[k], polygon[k + 1]])
        for tri in polygons:
            if max(tri) >= len(points):
                continue
            uv = []
            for index in tri:
                if meshset.vertuv:
                    uv.append(module.uv(meshset.vertuv, index))
                else:
                    uv.append((0, 0))
            out.append((points[tri[0]], points[tri[1]], points[tri[2]],
                        tuple(uv), texture))


def resolve(module, page_names=()):
    """Fill in each kind's object and texlist. Returns the kinds."""
    entries = kinds(module)
    scenery_texlist = find_texlist(module, page_names) if page_names else 0

    claimed = set()
    for kind in entries:
        if not _inside(module, kind.step, 2):
            continue
        candidates = []
        seen = set()
        texlists = []
        for _pc, literal in function_literals(module, kind.step):
            if not _inside(module, literal):
                continue
            for rank, candidate in _objects_at(module, literal):
                if candidate in seen:
                    continue
                seen.add(candidate)
                candidates.append((rank, candidate))
            if not texlists and texlist(module, literal):
                texlists.append(literal)
        # Every set piece draws through the stage's one object texlist, so the
        # PVM match wins when it is there; a function's own literal is the
        # fallback for a module built without one.
        kind.texlist = scenery_texlist or (texlists[0] if texlists else 0)
        kind.names = (texlist(module, kind.texlist) if kind.texlist else None) or []
        if not candidates:
            continue

        # A direct object literal beats an object reached the three indirect
        # ways, which are used only when a kind has nothing direct. Among equals
        # the first the function loads wins, and an object another kind already
        # names is skipped: a shared literal pool lists every prop in its
        # translation unit, and without this a kind that names nothing of its
        # own would inherit its neighbour's building.
        # Direct and near-miss literals compete in load order; the ancestor
        # rule below then lifts the choice from a part to the whole.
        direct = [item for item in candidates if item[0] <= 4]
        pool = direct or candidates
        chosen = None
        for _rank, candidate in pool:
            if candidate not in claimed:
                chosen = candidate
                break
        if chosen is None:
            chosen = pool[0][1]

        # If another candidate is an ancestor of the chosen one, that is the
        # kind's model: a palm's fronds are objects of their own, and drawing
        # the fronds alone leaves the trunk behind. Repeat, because the tree is
        # walked as siblings as well as children.
        trees = {candidate: _tree(module, candidate)[1]
                 for _rank, candidate in pool}
        changed = True
        while changed:
            changed = False
            for candidate, nodes in trees.items():
                if candidate != chosen and chosen in nodes \
                        and candidate not in claimed:
                    chosen = candidate
                    changed = True

        kind.object = chosen
        kind.triangles = len(triangles_of(module, chosen))
        claimed.add(chosen)

    return entries, scenery_texlist


# -- the scenery pool ------------------------------------------------------


def unclaimed(module, found_kinds, page_names=()):
    """Object trees in the module that neither the land nor a kind draws.

    The set files place 84 kinds and half of them resolve to no model: their
    `step` lives in the main program, whose literals name data outside this
    module (see `docs/EMERALD_COAST.md`). What the module still holds is the
    stage's own scenery pool, and this is it -- every `NJS_OBJECT` the module
    contains, less the trees the land tables reach and the models the resolved
    kinds already draw.

    No name comes with any of them: the kinds table's `param` is NULL for all
    84, so identification has to work from what is here -- triangle count,
    extent in the model's own units, and the textures its materials index. A
    300-triangle tree 150 units across is a palm; the 144-triangle tree
    textured `m128_fall1` is the waterfall.

    Returns `[(triangles, address, size, textures)]`, largest first.
    """
    used = set()
    for table in module.land_tables():
        for index in range(table.count):
            entry = module.entry(table.entries + index * 36)
            if entry.object:
                used.update(_tree(module, entry.object)[1])
    used.update(kind.object for kind in found_kinds if kind.object)

    pool = []
    for address in range(module.base,
                         module.base + len(module.data) - OBJECT_SIZE, 4):
        if address in used or not object_ok(module, address):
            continue
        triangles = triangles_of(module, address)
        if not triangles:
            continue
        pool.append((len(triangles), address, _extent(triangles),
                     _texture_names(module, address, page_names)))
    pool.sort(reverse=True)
    return pool


def _extent(triangles):
    """x, y, z size of a tree, in its own units."""
    points = [point for corners in triangles for point in corners[:3]]
    return tuple(max(p[i] for p in points) - min(p[i] for p in points)
                 for i in range(3))


def _texture_names(module, root, page_names):
    """The texlist names a tree's materials index, in order, without repeats."""
    indices = []
    for node in _tree(module, root)[1]:
        if not object_ok(module, node):
            continue
        model = module.u32(node + 4)
        count = module.u32(model + 20) >> 16
        materials = module.u32(model + 16)
        for i in range(count):
            index = module.material(materials + i * MATERIAL_SIZE).texture
            if index not in indices:
                indices.append(index)
    return tuple(page_names[i] if i < len(page_names) else f"#{i}"
                 for i in indices)


# -- placement -------------------------------------------------------------


def _placement(entry):
    """The transform a set entry applies to its kind's model."""
    linear, _pos = _matrix(_Pseudo(entry))
    return linear, entry.pos


class _Pseudo:
    """An NJS_OBJECT-shaped view of a set entry, for `land._matrix`."""

    __slots__ = ("evalflags", "ang", "scl", "pos")

    def __init__(self, entry):
        self.evalflags = 0
        self.ang = tuple(a & 0xFFFF for a in entry.angle)
        self.pos = entry.pos
        self.scl = tuple(
            min(SCALE_MAX, abs(v)) if v else 1.0 for v in entry.scale)


def _distance(a, b):
    dx = a[0] - b[0]
    dz = a[2] - b[2]
    return (dx * dx + dz * dz) ** 0.5


def convert(module, entries, kinds_by_id, stage, pages, near=(0.0, 0.0, 0.0),
            far=2000.0, budget=1400, page_width=64, first=()):
    """Bake the set pieces near `near` into the stage mesh.

    `stage` is the converted land (`land.Land`): the triangles are appended to
    its mesh and its page table, so the .ptx packs the props' own art and the
    runtime continues to draw one mesh, one page at a time.

    Only placements within `far` of the start are converted, nearest first,
    until `budget` triangles are used. Kinds whose id is in `first` jump that
    queue: they are the ones a human matched by hand (`--props-map`), which
    exist because the set data names no model for them, and a far placement
    that was identified deliberately outranks a nearer one the budget would
    otherwise spend on duplicates. A stage's set files carry thousands of
    placements across the whole act, and neither the archive budget nor one
    frame's draw can hold them: the act streams them in as the player moves,
    which is the next stage of this port, not this one.
    """
    props = Props()
    chosen = []
    for entry in entries:
        kind = kinds_by_id.get(entry.kind)
        if kind is None or not kind.object:
            if kind is not None:
                props.skipped.append((kind.name, "no model"))
            continue
        if kind.triangles == 0:
            props.skipped.append((kind.name, "no triangles"))
            continue
        distance = _distance(entry.pos, near)
        if far is not None and distance > far:
            continue
        chosen.append((distance, entry, kind))

    chosen.sort(key=lambda item: (item[2].id not in first, item[0]))
    used = 0
    taken = set()

    def place(item):
        nonlocal used
        _distance_value, entry, kind = item
        if used + kind.triangles > budget:
            return False
        if not _place(module, kind, entry, stage, pages, props, page_width):
            return False
        used += kind.triangles
        props.instances += 1
        props.kinds[kind.name] = props.kinds.get(kind.name, 0) + 1
        return True

    # Nearest first, but one of each kind before a second of any: a beach with
    # eight fence posts and no palm is worse than one with a palm, and the
    # budget is what decides how many placements fit at all.
    for item in chosen:
        if item[2].id in taken:
            continue
        if place(item):
            taken.add(item[2].id)
    # then fill the rest of the budget with duplicates, nearest first
    for item in chosen:
        place(item)

    props.triangles = used
    props.pages = len({name for name in stage.page_names if name})
    return props


def _place(module, kind, entry, stage, pages, props, page_width):
    """One placement: transform the kind's triangles and append them."""
    tris = triangles_of(module, kind.object)
    if not tris:
        return False
    linear, pos = _placement(entry)
    base = len(stage.mesh.verts)
    solid = kind.name.upper() in SOLID_NAMES

    emitted = 0
    for a, b, c, uv, texture in tris:
        points = tuple(_apply(linear, pos, p) for p in (a, b, c))
        quantised = tuple((int(round(p[0])), int(round(p[1])), int(round(p[2])))
                          for p in points)
        name = ""
        if 0 <= texture < len(kind.names):
            name = kind.names[texture]
        size = ((pages.get(name) or (page_width, page_width))[:2]
                if pages else (page_width, page_width))
        page = stage.page_index(name, size) if name in (pages or {}) else 255
        # Left in the texture's own texels: `land.fit_uvs` resolves them
        # against the page the atlas gives this texture, exactly as it does
        # the land's own triangles.
        corner_uv = tuple(uv)

        for p in points:
            stage.mesh.vertex(p[0], p[1], p[2])
        index = len(stage.mesh.verts) - 3
        flags = mesh.TRI_FLAGS_DOUBLE_SIDED
        if not solid:
            flags |= mesh.TRI_FLAGS_NO_COLLIDE
        stage.mesh.tri(index, index + 1, index + 2, (150, 150, 150),
                       corner_uv, flags, page)
        if page != 255:
            stage.page_counts[page] += 1

        if solid:
            ground = collision.COL_GROUND if _upward(quantised) else 0
            stage.collision.append(
                (quantised, collision.COL_SOLID | ground))
        else:
            props.decorative.append(len(stage.mesh.tris) - 1)
        emitted += 1
    del base
    return emitted > 0


def _upward(triangle):
    a, b, c = triangle
    return ((b[2] - a[2]) * (c[0] - a[0])
            - (b[0] - a[0]) * (c[2] - a[2])) > 0
