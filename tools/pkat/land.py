"""Emerald Coast's land, converted to what the PS1 can draw.

The module's land is 152 bounding-sphere chunks, each an object tree whose
models carry triangle strips, per-material texture ids and per-point UVs
(`tools/dcst/module.py` reads them). This turns that into the two files the
runtime already knows: `LEVEL.GMD` (positions, per-triangle colour, per-corner
UV) and `LEVEL.COL` (the same triangles, for collision).

Two compromises, both forced by hardware and both visible in the numbers the
converter prints:

* **Per-material pages, 33 of them.** A meshset's material names a texture id
  and the land uses 46 of them; `pkat.atlas` packs the 33 best-backed ones into
  their own VRAM windows and the renderer switches `tpage` per primitive, which
  costs nothing because every packet carries `tpage` and `clut` anyway. Each
  triangle's vertex colour is white so the page's own art shows through -- it
  used to carry its texture's average colour, from when a single greyscale page
  stood in for all 46, and that tinted the whole beach grey-green.
* **Texture ids resolve by name.** The module's texlist holds the artists'
  names (`m128_sand001`, `m128_cos006`, ...), so a page is found in the PVM by
  the name the module gives it. A name that no page matches falls back to the
  material's diffuse colour instead of guessing.

Coordinates are used at the module's own scale: SA1 units, the same order the
PSKatana world already uses (Emerald Coast's first stretch is 8 600 units
wide, and the current level is 16 000). Deriving the true unit scale from
Sonic's height is the physics step; this one does not guess it.
"""

import math
import os
import struct

from . import collision, mesh

# The module lives beside the tools when it is extracted by hand; the build
# takes an explicit path, so this is only the CLI's default.
DEFAULT_MODULE = os.path.join("data", "raw", "STG01.PRS")

MESHSET_3 = 0x0000
MESHSET_4 = 0x4000
MESHSET_N = 0x8000
MESHSET_TRIMESH = 0xC000

TEXNAME_SIZE = 12


def _matrix(node):
    """The 3x3 rotation and scale, then the translation, an NJS_OBJECT applies.

    Ninja turns a node in XYZ order unless `NJD_EVAL_ZXY_ANG` asks for ZXY, and
    leaves out of the matrix whichever parts the node marks as unit.
    """
    if node.evalflags & 0x02:  # NJD_EVAL_UNIT_ANG
        rot = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
    else:
        rot = _rotation(node.ang, node.evalflags & 0x20)
    if node.evalflags & 0x04:  # NJD_EVAL_UNIT_SCL
        scl = (1.0, 1.0, 1.0)
    else:
        scl = node.scl
    linear = [[rot[i][j] * scl[j] for j in range(3)] for i in range(3)]
    pos = (0.0, 0.0, 0.0) if node.evalflags & 0x01 else node.pos
    return linear, pos


def _rotation(angles, zxy):
    """A rotation matrix from Ninja angles, 65536 to a full turn."""
    x, y, z = (a * math.tau / 65536.0 for a in angles)
    cx, sx = math.cos(x), math.sin(x)
    cy, sy = math.cos(y), math.sin(y)
    cz, sz = math.cos(z), math.sin(z)

    def mul(a, b):
        return [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)]
                for i in range(3)]

    rx = [[1, 0, 0], [0, cx, -sx], [0, sx, cx]]
    ry = [[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]]
    rz = [[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]]
    return mul(mul(rz, ry), rx) if zxy else mul(mul(rx, ry), rz)


def _apply(linear, pos, point):
    x, y, z = point
    return (linear[0][0] * x + linear[0][1] * y + linear[0][2] * z + pos[0],
            linear[1][0] * x + linear[1][1] * y + linear[1][2] * z + pos[1],
            linear[2][0] * x + linear[2][1] * y + linear[2][2] * z + pos[2])


def _mul(a, b):
    """Compose two (linear, pos) transforms: a after b."""
    al, ap = a
    bl, bp = b
    linear = [[sum(al[i][k] * bl[k][j] for k in range(3)) for j in range(3)]
              for i in range(3)]
    pos = tuple(sum(al[i][k] * bp[k] for k in range(3)) + ap[i] for i in range(3))
    return linear, pos


IDENTITY = ([[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]], (0.0, 0.0, 0.0))


def texture_names(module, table):
    """The land's texlist, as the artists' names, in texture-id order."""
    names = []
    if not table.texlist:
        return names
    textures = module.u32(table.texlist)
    count = module.u32(table.texlist + 4)
    if count > 4096:
        return names
    for i in range(count):
        at = textures + i * TEXNAME_SIZE
        try:
            pointer = module.u32(at)
            names.append(module.string(pointer) if pointer else "")
        except Exception:
            break
    return names


def _average_colour(pixels):
    total = [0, 0, 0]
    count = 0
    for r, g, b, a in pixels:
        if a < 128:
            continue
        total[0] += r
        total[1] += g
        total[2] += b
        count += 1
    if count == 0:
        return (128, 128, 128)
    return tuple(channel // count for channel in total)


class Land:
    """The converted land: a mesh, its collision triangles and its report."""

    def __init__(self):
        self.mesh = mesh.Mesh()
        self.collision = []      # ((p0, p1, p2), flags)
        self.chunks = 0
        self.source_chunks = 0
        self.models = 0
        self.strips = 0
        self.points = 0
        self.dropped = 0
        self.slivers = 0
        self.texture_usage = {}  # name -> triangles
        self.page_names = []     # texture name per page index
        self.page_counts = []    # triangles per page index
        self.page_sizes = []     # (width, height) of each page's source art
        self.uv_exact = 0        # triangles that keep their tiling exactly
        self.uv_scaled = 0       # triangles drawn at a lower repeat
        self.uv_worst = 1        # the largest such reduction
        self.bounds = None

    def page_index(self, name, size=(128, 128)):
        """The page this texture draws with, adding it if it is new."""
        try:
            return self.page_names.index(name)
        except ValueError:
            self.page_names.append(name)
            self.page_counts.append(0)
            self.page_sizes.append(size)
            return len(self.page_names) - 1

    def report(self):
        lines = [
            f"land: {self.chunks} of {self.source_chunks} chunks, "
            f"{self.models} models, {self.strips} strips, "
            f"{len(self.mesh)} triangles",
            f"  bounds {self.bounds[0]} .. {self.bounds[1]}",
        ]
        if self.dropped:
            lines.append(f"  {self.dropped} triangles dropped with a null meshset")
        if self.slivers:
            lines.append(f"  {self.slivers} sliver triangles drawn but not collided")
        top = sorted(self.texture_usage.items(), key=lambda kv: -kv[1])[:6]
        if top:
            lines.append("  textures by triangle: "
                         + ", ".join(f"{name} {count}" for name, count in top))
        if self.page_names:
            lines.append(f"  {len(self.page_names)} texture pages")
        if self.uv_exact or self.uv_scaled:
            lines.append(
                f"  tiling: {self.uv_exact} triangles keep it exactly, "
                f"{self.uv_scaled} draw it coarser (up to 1/{self.uv_worst} "
                f"of its repeat)")
        return "\n".join(lines)


def subdivide(mesh, max_edge, passes=2):
    """Split triangles longer than `max_edge` in four, UVs meant at the mids.

    The PS1 interpolates texture coordinates linearly across a triangle -- no
    perspective correction -- so a triangle that is large on screen visibly
    swims, which on this beach reads as smeared bands rather than sand. Cutting
    it in four halves the error in both directions and changes nothing else: an
    edge's midpoint lies on the edge, and the mean of the two corners' UVs is
    exactly where an affine map sends that point, so the texture is preserved
    and only the perspective error shrinks. Midpoints are shared between
    neighbouring triangles, so the vertex count grows by about one per edge
    rather than three per triangle.

    Only the drawn mesh is split; the collision stays as it was, since a
    subdivided triangle covers the same surface to stand on.
    """
    if max_edge <= 0:
        return 0
    split = 0
    for _ in range(max(1, passes)):
        mids = {}

        def midpoint(i, j, uv_i, uv_j):
            key = (i, j) if i < j else (j, i)
            if key not in mids:
                a, b = mesh.verts[i], mesh.verts[j]
                index = mesh.vertex((a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0,
                                    (a[2] + b[2]) / 2.0)
                mids[key] = (index, ((uv_i[0] + uv_j[0]) // 2,
                                     (uv_i[1] + uv_j[1]) // 2))
            return mids[key]

        out = []
        again = 0
        for i0, i1, i2, colour, uv, flags, page in mesh.tris:
            edges = (_edge2(mesh, i0, i1), _edge2(mesh, i1, i2),
                     _edge2(mesh, i2, i0))
            if max(edges) <= max_edge * max_edge:
                out.append((i0, i1, i2, colour, uv, flags, page))
                continue
            again += 1
            split += 1
            (m01, uv01), (m12, uv12), (m20, uv20) = (
                midpoint(i0, i1, uv[0], uv[1]),
                midpoint(i1, i2, uv[1], uv[2]),
                midpoint(i2, i0, uv[2], uv[0]))
            out.extend([
                (i0, m01, m20, colour, (uv[0], uv01, uv20), flags, page),
                (m01, i1, m12, colour, (uv01, uv[1], uv12), flags, page),
                (m20, m12, i2, colour, (uv20, uv12, uv[2]), flags, page),
                (m01, m12, m20, colour, (uv01, uv12, uv20), flags, page),
            ])
        mesh.tris = out
        if not again:
            break
    return split


def _edge2(mesh, i, j):
    a, b = mesh.verts[i], mesh.verts[j]
    return (a[0] - b[0]) ** 2 + (a[2] - b[2]) ** 2


def convert(module, table=None, pages=None, drop_alpha=128,
            budget=None, near=None, far=None, max_edge=0):
    """Convert a module's land to a `Land`.

    `pages` maps a texture name to `(width, height, pixels)`, as
    `tools/pkat/dctex.py` decodes a PVM; without it every triangle takes its
    material's diffuse colour and UVs assume a 128-wide page.

    An act's land is 12 000 to 27 000 triangles, which neither fits the PS1's
    archive budget nor one frame's draw. `budget` keeps the chunks nearest
    `near` up to that many triangles, and `far` drops chunks past that
    distance; the caller gets the chunk count it used and the count the act
    has. Selection is by whole chunk, so no chunk is left half-drawn.
    """
    if table is None:
        table = module.find_land_table()
    names = texture_names(module, table)
    colours = {}
    sizes = {}
    if pages:
        for name, page in pages.items():
            if page:
                # White, because the page itself now carries the material's
                # colour: the atlas keeps 33 of the land's pages, each with its
                # own art and CLUT, so a GT3's vertex colour is a *modulator*
                # there. Tinting each triangle with its texture's average was
                # the right answer when one greyscale page stood in for all
                # 46 -- and is what turned the beach grey-green once the real
                # pages arrived, because it multiplied the art by a washed-out
                # version of itself.
                colours[name] = (255, 255, 255)
                sizes[name] = (page[0], page[1])

    chunks = []
    for index in range(table.count):
        entry = module.entry(table.entries + index * 36)
        if not entry.object:
            continue
        part = Land()
        part.chunks = 1
        walk = [(entry.object, IDENTITY, True)]
        seen = set()
        while walk:
            address, parent, top = walk.pop()
            if address in seen:
                continue
            seen.add(address)
            try:
                node = module.object(address)
            except Exception:
                continue
            transform = _mul(parent, _matrix(node))
            if node.model:
                _emit(module, node.model, transform, part, names, colours,
                      sizes, drop_alpha)
            # A child hangs off this node's transform; a sibling shares the
            # parent's.
            if node.child:
                walk.append((node.child, transform, False))
            if node.sibling:
                walk.append((node.sibling, parent, top))
        chunks.append((entry, part))

    total_chunks = len(chunks)
    if budget or far is not None:
        origin = near or chunks[0][0].center
        ranked = sorted(chunks, key=lambda item: _distance(item[0].center, origin))
        chosen = []
        used = 0
        for entry, part in ranked:
            if far is not None and _distance(entry.center, origin) > far:
                continue
            if budget is not None and used + len(part.mesh) > budget:
                continue
            chosen.append(part)
            used += len(part.mesh)
    else:
        chosen = [part for _entry, part in chunks]

    land = Land()
    land.source_chunks = total_chunks
    for part in chosen:
        _merge(land, part)

    _merge_pages(land)
    # The mesh is built; now make the triangles the PS1 can interpolate
    # honestly. The UVs stay in the texture's own texels until the atlas has
    # chosen the pages, since a split's midpoint is only the right texel
    # coordinate while nothing has been rescaled (`fit_uvs` does that last).
    if max_edge:
        subdivide(land.mesh, max_edge)
    land.bounds = land.mesh.bounds() if land.mesh.verts else ((0, 0, 0), (0, 0, 0))
    return land


def _merge_pages(land):
    """Fold page entries that name the same texture.

    Each chunk numbers its own pages from zero, so the merged land names the
    same texture once per chunk that uses it. Left alone, `sand` would claim a
    dozen VRAM slots and the atlas would upload the same 2 KB a dozen times.
    """
    index = {}
    names, counts, sizes = [], [], []
    remap = []
    for i, name in enumerate(land.page_names):
        if name not in index:
            index[name] = len(names)
            names.append(name)
            counts.append(0)
            sizes.append(land.page_sizes[i] if i < len(land.page_sizes)
                         else (128, 128))
        counts[index[name]] += land.page_counts[i]
        remap.append(index[name])

    for i, tri in enumerate(land.mesh.tris):
        page = tri[6]
        land.mesh.tris[i] = tri[:6] + ((remap[page] if page < len(remap) else 255),)
    land.page_names = names
    land.page_counts = counts
    land.page_sizes = sizes


def _distance(centre, origin):
    dx = centre[0] - origin[0]
    dz = centre[2] - origin[2]
    return (dx * dx + dz * dz) ** 0.5


def _merge(target, part):
    """Append one chunk's mesh, collision and counters to the whole."""
    offset = len(target.mesh.verts)
    target.mesh.verts.extend(part.mesh.verts)
    page_base = len(target.page_names)
    target.page_names.extend(part.page_names)
    target.page_counts.extend(part.page_counts)
    target.page_sizes.extend(part.page_sizes)
    for i0, i1, i2, colour, uv, flags, page in part.mesh.tris:
        target.mesh.tri(i0 + offset, i1 + offset, i2 + offset, colour, uv,
                        flags, page + page_base)
    target.collision.extend(part.collision)
    target.chunks += part.chunks
    target.models += part.models
    target.strips += part.strips
    target.points += part.points
    target.dropped += part.dropped
    target.slivers += part.slivers
    for name, count in part.texture_usage.items():
        target.texture_usage[name] = target.texture_usage.get(name, 0) + count


def _emit(module, model_address, transform, land, names, colours, sizes,
          drop_alpha):
    model = module.model(model_address)
    if not model.points or not model.meshsets or model.nb_point > 65535:
        return
    land.models += 1
    land.points += model.nb_point

    points = [module.point(model.points, i) for i in range(model.nb_point)]
    points = [_apply(transform[0], transform[1], p) for p in points]

    # One vertex per point: strips and polygon lists index the same array, so
    # sharing vertices keeps the draw's cache behaviour and the file small.
    base = len(land.mesh.verts)
    for x, y, z in points:
        land.mesh.vertex(x, y, z)

    for m in range(model.nb_meshset):
        try:
            meshset = module.meshset(model.meshsets + m * 24)
        except Exception:
            continue
        material = None
        if model.mats and meshset.material < model.nb_mat:
            material = module.material(model.mats + meshset.material * 20)

        name = ""
        if material and material.texture < len(names):
            name = names[material.texture]
        # The page carries the colour now, so the triangle keeps only the
        # material's own shade: that is what a fogged, untextured fallback
        # needs, and textured primitives ignore it anyway.
        colour = _diffuse(material)
        page = (land.page_index(name, sizes.get(name, (128, 128)))
                if name in colours else 255)
        flags = mesh.TRI_FLAGS_DOUBLE_SIDED

        triangles = []
        if meshset.type == MESHSET_TRIMESH:
            for indices, reverse in module.strips(meshset):
                land.strips += 1
                for k in range(len(indices) - 2):
                    tri = (indices[k], indices[k + 1], indices[k + 2])
                    if (k & 1) ^ reverse:
                        tri = (tri[1], tri[0], tri[2])
                    triangles.append(tri)
        elif meshset.type in (MESHSET_3, MESHSET_4, MESHSET_N):
            for polygon in module.polygons(meshset):
                for k in range(1, len(polygon) - 1):
                    triangles.append((polygon[0], polygon[k], polygon[k + 1]))
        else:
            continue

        for tri in triangles:
            if max(tri) >= model.nb_point:
                land.dropped += 1
                continue
            # Kept as the module's own signed texel coordinates: they are
            # what the tiling means, and fit_uvs turns them into page texels
            # once the geometry has stopped changing.
            uv = [module.uv(meshset.vertuv, index) if meshset.vertuv
                  else (0, 0) for index in tri]
            land.mesh.tri(base + tri[0], base + tri[1], base + tri[2],
                          colour, tuple(uv), flags, page)
            world = tuple(_quantise(points[i]) for i in tri)
            if _xz_area(world) == 0:
                # A sliver with no footprint cannot be stood on or hit; the
                # runtime's barycentric test would divide by zero. Draw it, do
                # not collide with it.
                land.slivers += 1
                continue
            ground = collision.COL_GROUND if _ny(world) > 0 else 0
            land.collision.append(
                (world, collision.COL_SOLID | ground))
        land.texture_usage[name or "<none>"] = (
            land.texture_usage.get(name or "<none>", 0)
            + len(triangles))
        if page != 255:
            land.page_counts[page] += len(triangles)



def _quantise(point):
    """A world point as the int16 files will store it."""
    return (int(round(point[0])), int(round(point[1])), int(round(point[2])))


def _xz_area(triangle):
    a, b, c = triangle
    return (b[2] - a[2]) * (c[0] - a[0]) - (b[0] - a[0]) * (c[2] - a[2])


def _ny(triangle):
    """The signed height of the triangle's XZ footprint, as collide.c tests."""
    return _xz_area(triangle)


def _diffuse(material):
    """A material's diffuse colour as RGB, or grey when there is no material."""
    if material is None:
        return (150, 150, 150)
    value = material.diffuse
    b = value & 0xFF
    g = (value >> 8) & 0xFF
    r = (value >> 16) & 0xFF
    return (r, g, b)


def fit_uvs(land, tile=64):
    """Bring each triangle's texel UVs into its page, keeping the tiling.

    The module's UVs are texel coordinates into a texture that repeats: u runs
    well past the texture's width, and v is often negative. Wrapping each
    corner into the page on its own -- which is what the converter used to do
    -- throws the repeat count away, and a triangle whose corners land in
    different tiles then interpolates backwards across the page between them.
    That is the diagonal banding the beach showed.

    The fit is done per triangle instead. The corners are scaled from the
    texture's own texels to the page's and shifted by whole tiles, so a
    triangle that covers less than the page's repeats keeps its place in the
    pattern and its neighbours in that patch still line up. A triangle that
    covers more than a page can address is divided by the smallest whole factor
    that makes it fit: it draws the texture coarser, but continuously, instead
    of folding it back on itself.

    The page's own capacity comes from `atlas.build`, which has already chosen
    the slots by the time this runs; the four repeats a 2x2 page holds are what
    `land.page_slots` reports.
    """
    if not land.mesh.tris:
        return 0
    slots = getattr(land, "page_slots", None) or []
    worst = 1
    for i, (i0, i1, i2, colour, uv, flags, index) in enumerate(land.mesh.tris):
        if 0 <= index < len(land.page_sizes):
            width, height = land.page_sizes[index]
        else:
            width, height = 128, 128
        if index < len(slots):
            cap_u, cap_v = slots[index][0], slots[index][1]
        else:
            cap_u = cap_v = tile - 1
        corners, step = _page_corners(uv, width, height, tile, cap_u, cap_v)
        land.mesh.tris[i] = (i0, i1, i2, colour, corners, flags, index)
        if step == 1:
            land.uv_exact += 1
        else:
            land.uv_scaled += 1
            if step > worst:
                worst = step
    land.uv_worst = worst
    return len(land.mesh.tris)


def _page_corners(uv, width, height, tile, cap_u, cap_v):
    """Three texel corners as page texels, plus the factor they were cut by."""
    scale_x = tile / float(width if width > 0 else 128)
    scale_y = tile / float(height if height > 0 else 128)
    xs = [corner[0] * scale_x for corner in uv]
    ys = [corner[1] * scale_y for corner in uv]
    span_x = max(xs) - min(xs)
    span_y = max(ys) - min(ys)
    step = 1
    if span_x > cap_u or span_y > cap_v:
        step = max(int(math.ceil(span_x / float(cap_u))),
                   int(math.ceil(span_y / float(cap_v))))
    if step == 1:
        # Whole tiles only: the corners keep their phase in the texture.
        shift_x = tile * math.floor(min(xs) / tile)
        shift_y = tile * math.floor(min(ys) / tile)
        if max(xs) - shift_x > cap_u or max(ys) - shift_y > cap_v:
            # The nearest tile boundary leaves the far corner past what the
            # page addresses; stay inside the page and lose the phase instead.
            shift_x, shift_y = min(xs), min(ys)
    else:
        shift_x, shift_y = min(xs), min(ys)
    corners = []
    for x, y in zip(xs, ys):
        u = int(round((x - shift_x) / step))
        v = int(round((y - shift_y) / step))
        corners.append((min(cap_u, max(0, u)), min(cap_v, max(0, v))))
    return tuple(corners), step


def detail_page(pages, land, size=64):
    """A greyscale page from the land's most used texture.

    One page has to stand in for 46, so it is used for its *structure*: the
    per-triangle colours already carry each material's colour from its own
    texture, and this page is normalised to grey so the two do not tint each
    other twice.
    """
    if not pages:
        return None
    ranked = sorted(land.texture_usage.items(), key=lambda kv: -kv[1])
    for name, _count in ranked:
        page = pages.get(name)
        if not page:
            continue
        width, height, pixels = page
        grey = []
        for r, g, b, a in pixels:
            value = (r * 30 + g * 59 + b * 11) // 100
            grey.append((value, value, value, a))
        if (width, height) != (size, size):
            from . import dctex
            grey = dctex.resize_box(grey, width, height, size, size)
        return grey
    return None
