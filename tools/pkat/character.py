"""Sonic, from the Sonic The Fighters model in `models/championshipsonic`.

The two low-poly Sonics in `models/` are different things:

* `models/jamsonic/Sonic.dae` is the Saturn model **curled into a spin ball** --
  a 264-triangle sphere with quills. It is not a standing character, so it
  cannot be the thing the player sees walking around.
* `models/championshipsonic/Sonic.obj` is the full standing character, already
  assembled in world space (feet at y = 0, facing +z), split into named groups.

This takes the standing model and keeps the parts the player needs: torso, one
head, one pair of fists, shoes and the limb segments (1 298 triangles), plus the
file's own spin ball (960), which is what a roll draws. The five extra facial
expressions and four extra hand poses stay out: they sit in the same place as
the default head and fists, so they are alternative poses, not extra geometry,
and drawing one of each is all the frame can show. Together the two meshes are
2 258 of the file's 5 838 triangles.

Two details are worth stating because they are not obvious from the file:

* The model is right-handed, +y up, +z forward. `mesh.load_obj` negates z for
  the tool's own convention, so this reads the OBJ itself and leaves +z alone:
  the player step moves along (sin yaw, cos yaw), and at yaw 0 that is +z.
* Materials whose texture is a single flat colour would each cost a 2 KB VRAM
  page. Instead they all share one 64x64 palette page holding sixteen solid
  patches, and each such triangle's UVs point at its own patch. One page, every
  colour, and every triangle on the character ends up textured.
"""

import os

from . import mesh

DEFAULT_OBJ = os.path.join("models", "championshipsonic", "Sonic.obj")

# src/game/player.c's BODY_HEIGHT: the height the world is built around.
BODY_HEIGHT = 210.0

# A triangle with this page index is drawn with its colour and no texture.
FLAT_PAGE = 0xFFFF

PAGE = 64

# The asset names inside the archive. player.c looks these up by name.
CHARACTER_NAME = "SONIC.GMD"
BALL_NAME = "SONICBALL.GMD"

# The parts of the file that make a standing Sonic.
GROUPS = (
    "torso",
    "head_default",
    "hand_fist_L", "hand_fist_R",
    "arm_upper_L", "arm_upper_R",
    "arm_lower_L", "arm_lower_R",
    "leg_upper_L", "leg_upper_R",
    "leg_lower_L", "leg_lower_R",
    "foot_L", "foot_R",
)

# The curled ball the player rolls as. It is a separate group in the same file;
# replacing the standing mesh with it costs 338 fewer triangles in a roll.
BALL_GROUP = "ball"

PALETTE_PAGE = "sonic-palette"
PALETTE_GRID = 4                      # 4x4 patches of 16x16 texels


class ObjError(Exception):
    pass


# -- reading the model -----------------------------------------------------

def _materials(mtl_path):
    """material name -> map_Kd path."""
    out = {}
    current = None
    if not os.path.exists(mtl_path):
        return out
    with open(mtl_path, "r", encoding="utf-8", errors="replace") as handle:
        for line in handle:
            parts = line.split()
            if not parts:
                continue
            if parts[0] == "newmtl" and len(parts) > 1:
                current = parts[1]
            elif parts[0] == "map_Kd" and current:
                out[current] = " ".join(parts[1:])
    return out


def load(path=DEFAULT_OBJ, groups=GROUPS):
    """Yield (points, uvs, material) for every triangle in the wanted groups."""
    verts = []
    texcoords = []
    wanted = {name.lower() for name in groups}
    keep_all = not wanted
    triangles = []
    current = ""
    material = ""

    with open(path, "r", encoding="utf-8", errors="replace") as handle:
        for line in handle:
            parts = line.split()
            if not parts:
                continue
            head = parts[0]
            if head == "v":
                verts.append((float(parts[1]), float(parts[2]), float(parts[3])))
            elif head == "vt":
                texcoords.append((float(parts[1]), float(parts[2])))
            elif head in ("g", "o"):
                current = " ".join(parts[1:])
            elif head == "usemtl":
                material = parts[1] if len(parts) > 1 else ""
            elif head == "f":
                if not keep_all and current.lower() not in wanted:
                    continue
                corners = []
                for token in parts[1:]:
                    bits = token.split("/")
                    vi = int(bits[0])
                    ti = int(bits[1]) if len(bits) > 1 and bits[1] else 0
                    vi = vi - 1 if vi > 0 else len(verts) + vi
                    ti = ti - 1 if ti > 0 else 0
                    corners.append((vi, ti))
                for k in range(1, len(corners) - 1):
                    ring = (corners[0], corners[k], corners[k + 1])
                    triangles.append((
                        tuple(verts[i] for i, _t in ring),
                        tuple(texcoords[t] if t < len(texcoords) else (0.0, 0.0)
                              for _i, t in ring),
                        material,
                    ))
    if not triangles:
        raise ObjError(f"{path} has no triangles in the groups {sorted(wanted)}")
    return triangles


def _normalise(triangles, height=BODY_HEIGHT, scale=None):
    """Centre in x/z, drop the feet onto y = 0, and scale to the body height.

    `scale` overrides the scale derived from `height`, which is how the ball
    keeps the body's proportions instead of being stretched on its own.
    """
    ys = [p[1] for tri, _uv, _m in triangles for p in tri]
    xs = [p[0] for tri, _uv, _m in triangles for p in tri]
    zs = [p[2] for tri, _uv, _m in triangles for p in tri]
    span = max(ys) - min(ys)
    if span <= 0:
        raise ObjError("the model has no height")
    if scale is None:
        scale = height / span
    cx = (min(xs) + max(xs)) / 2.0
    cz = (min(zs) + max(zs)) / 2.0
    lo = min(ys)
    out = []
    for tri, uv, material in triangles:
        points = tuple(((p[0] - cx) * scale, (p[1] - lo) * scale,
                        (p[2] - cz) * scale) for p in tri)
        out.append((points, uv, material))
    return out, scale


# -- texture pages ---------------------------------------------------------

def _page_pixels(path):
    from PIL import Image

    with Image.open(path) as handle:
        rgba = handle.convert("RGBA")
        width, height = rgba.size
        return width, height, list(rgba.getdata())


def _palette_pixels(colours):
    """One 64x64 page of solid patches, one per colour."""
    pixels = [(0, 0, 0, 0)] * (PAGE * PAGE)
    patch = PAGE // PALETTE_GRID
    for index, colour in enumerate(colours):
        px = (index % PALETTE_GRID) * patch
        py = (index // PALETTE_GRID) * patch
        for y in range(py, py + patch):
            for x in range(px, px + patch):
                pixels[y * PAGE + x] = (colour[0], colour[1], colour[2], 255)
    return pixels


def _patch_uv(index):
    patch = PAGE // PALETTE_GRID
    return ((index % PALETTE_GRID) * patch + patch // 2,
            (index // PALETTE_GRID) * patch + patch // 2)


# -- conversion ------------------------------------------------------------

def build(path=DEFAULT_OBJ, height=BODY_HEIGHT):
    """Convert to (parts, page names, page images, report lines).

    `parts` is [(asset name, Mesh)]: the standing body first, then the ball if
    the file has one. Page indices in each mesh are relative to the returned
    name list; the caller appends those names to the stage's own page namespace
    and offsets the triangles, so the character and the stage share one .ptx.
    """
    body = load(path)
    body, scale = _normalise(body, height)

    parts_in = [(CHARACTER_NAME, body)]
    try:
        ball, _ = _normalise(load(path, groups=(BALL_GROUP,)), height,
                             scale=scale)
    except ObjError:
        pass
    else:
        parts_in.append((BALL_NAME, ball))

    directory = os.path.dirname(os.path.abspath(path))
    materials = _materials(os.path.splitext(path)[0] + ".mtl")

    page_names = []
    page_images = {}
    flat_colours = []
    flat_index = {}
    flat_pages = {}

    def lookup(material):
        """(page index or FLAT_PAGE, texture path or None) for a material."""
        target = materials.get(material)
        if target:
            full = os.path.join(directory, target.replace("/", os.sep))
            if os.path.exists(full):
                return None, full
        return FLAT_PAGE, None

    def register(material):
        if material in flat_pages:
            return flat_pages[material]
        page, full = lookup(material)
        if page == FLAT_PAGE:
            if material not in flat_index:
                flat_index[material] = len(flat_colours)
                flat_colours.append((120, 120, 120))
            flat_pages[material] = FLAT_PAGE
            return FLAT_PAGE
        name = os.path.splitext(os.path.basename(full))[0]
        if name not in page_images:
            width, height_, pixels = _page_pixels(full)
            page_images[name] = (width, height_, pixels)
            page_names.append(name)
        flat_pages[material] = name
        return name

    def convert(triangles):
        """One mesh: weld its own vertices, resolve page *names*."""
        verts = []
        index_of = {}
        built = []
        for points, uvs, material in triangles:
            page_name = register(material)
            if page_name == FLAT_PAGE:
                uv = tuple(_patch_uv(flat_index[material]) for _ in range(3))
            else:
                uv = tuple((min(PAGE - 1, max(0, int(round(u * PAGE)))),
                            min(PAGE - 1, max(0, int(round((1.0 - v) * PAGE)))))
                           for u, v in uvs)
            corners = []
            for point in points:
                key = (round(point[0], 3), round(point[1], 3),
                       round(point[2], 3))
                if key not in index_of:
                    index_of[key] = len(verts)
                    verts.append((int(round(point[0])), int(round(point[1])),
                                  int(round(point[2]))))
                corners.append(index_of[key])
            built.append((corners, uv, page_name))
        return verts, built

    converted = [(name, *convert(triangles)) for name, triangles in parts_in]

    if flat_colours:
        page_images[PALETTE_PAGE] = (PAGE, PAGE, _palette_pixels(flat_colours))
        page_names.append(PALETTE_PAGE)
    else:
        page_names = [name for name in page_names if name in page_images]
    order = {name: index for index, name in enumerate(page_names)}

    parts = []
    lines = []
    for name, verts, built in converted:
        model = mesh.Mesh()
        model.verts = verts
        for corners, uv, page_name in built:
            model.tri(corners[0], corners[1], corners[2], (255, 255, 255), uv,
                      mesh.TRI_FLAGS_NONE, order[page_name])
        parts.append((name, model))

        if len(parts) == 1:
            lines.append(
                f"Sonic: {len(model)} triangles, {len(model.verts)} vertices, "
                f"{len(mesh.write_gmd(model))} bytes, "
                f"scaled x{scale:.1f} to {height:.0f} units tall, facing +z")
        else:
            low = min(v[1] for v in model.verts)
            high = max(v[1] for v in model.verts)
            lines.append(
                f"  ball {name}: {len(model)} triangles, "
                f"{len(mesh.write_gmd(model))} bytes, "
                f"{high - low} units across, sits on y = {low}")

    lines.append(
        f"  {len(page_names)} pages: {', '.join(page_names)}"
        + (f", {len(flat_colours)} solid materials share {PALETTE_PAGE}"
           if flat_colours else ""))

    pages = {name: page_images[name] for name in page_names}
    return parts, page_names, pages, lines
