"""The first playable stage.

This is a stand-in for a converted stage: it is generated here so the pipeline
(mesh, collision, texture, archive, CD load, render, physics) can be exercised
end to end before the Dreamcast stage parsers exist. The shape of the data is
exactly what a converter will emit, which is the point.

Terrain: rolling dunes with a beach at the low end, a smooth mound to run over,
and a rock rim so the player cannot leave the level.
"""

import math

from . import collision, mesh, tim

# 32 cells of 500 units: a 16000 unit stage, which fits collision in int16
# after the origin offset, keeps the mesh under 2048 triangles, and still
# leaves room to build up speed.
CELLS = 32
CELL = 500
HALF = CELLS * CELL // 2  # 8000

TEXEL = 64  # world units per texel: a 64x64 page repeats every 4096 units

SAND = (206, 196, 150)
SAND_WET = (168, 158, 122)
GRASS = (74, 138, 66)
GRASS_HIGH = (96, 158, 74)
ROCK = (118, 116, 110)


def height(x, z):
    """Analytic height field, in world units."""
    h = 46.0 * math.sin(x / 8192.0 * math.tau)
    h += 32.0 * math.sin(z / 4096.0 * math.tau + 0.3)
    h += 18.0 * math.sin((x + z) / 8192.0 * math.tau + 1.1)
    # A 700 unit mound to run up and over, offset from the spawn point.
    dx, dz = x - 2200.0, z - 1400.0
    r2 = dx * dx + dz * dz
    if r2 < 2400.0 * 2400.0:
        h += 700.0 * (1.0 - r2 / (2400.0 * 2400.0)) ** 1.5
    # A shallow bowl that reads as a beach pool.
    dx, dz = x + 2600.0, z + 2200.0
    r2 = dx * dx + dz * dz
    if r2 < 1500.0 * 1500.0:
        h -= 180.0 * (1.0 - r2 / (1500.0 * 1500.0))
    return h


def face_colour(y, slope):
    """Pick a surface colour from height and steepness."""
    if slope > 0.55:
        return ROCK
    if y < -30.0:
        return SAND_WET
    if y < 20.0:
        t = (y + 30.0) / 50.0
        return _mix(SAND_WET, SAND, t)
    t = min(1.0, (y - 20.0) / 220.0)
    return _mix(SAND, GRASS if t < 0.6 else GRASS_HIGH, t)


def _mix(a, b, t):
    t = max(0.0, min(1.0, t))
    return tuple(int(round(a[i] + (b[i] - a[i]) * t)) for i in range(3))


def _uv(x, z):
    """Texel coordinates scaled into the GTE's 0..255 u range for a 4-bit page."""
    u = (int(x) // TEXEL) % 64
    v = (int(z) // TEXEL) % 64
    return (u * 4, v)


def _normal(a, b, c):
    ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
    vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
    nx = uy * vz - uz * vy
    ny = uz * vx - ux * vz
    nz = ux * vy - uy * vx
    length = math.sqrt(nx * nx + ny * ny + nz * nz) or 1.0
    return (nx / length, ny / length, nz / length)


def build():
    """Return (mesh, col_world, tim_bytes)."""
    m = mesh.Mesh()
    col_tris = []

    # --- terrain -----------------------------------------------------------
    stride = CELLS + 1
    index = {}
    for i in range(stride):
        for j in range(stride):
            x = -HALF + i * CELL
            z = -HALF + j * CELL
            index[(i, j)] = m.vertex(x, height(x, z), z)

    def vpos(i, j):
        x = -HALF + i * CELL
        z = -HALF + j * CELL
        return (x, height(x, z), z)

    for i in range(CELLS):
        for j in range(CELLS):
            a, b = (i, j), (i + 1, j)
            c, d = (i, j + 1), (i + 1, j + 1)

            # Same winding as the PS1 renderer's own grid: both triangles end
            # up facing +y so normals and collision agree with the visuals.
            for tri in ((a, c, b), (c, d, b)):
                pa, pb, pc = (vpos(*t) for t in tri)
                n = _normal(pa, pb, pc)
                colour = face_colour(sum(p[1] for p in (pa, pb, pc)) / 3.0, 1.0 - abs(n[1]))
                m.tri(index[tri[0]], index[tri[1]], index[tri[2]], colour,
                      tuple(_uv(p[0], p[2]) for p in (pa, pb, pc)))
                col_tris.append(((pa, pb, pc), collision.COL_SOLID | collision.COL_GROUND))

    # --- rock rim ----------------------------------------------------------
    # A skirt of quads around the stage so the player cannot run off the edge.
    rim_top = 1400.0
    for side in range(4):
        for k in range(CELLS):
            if side == 0:  # -z edge
                x0, z0 = -HALF + k * CELL, -HALF
                x1, z1 = -HALF + (k + 1) * CELL, -HALF
            elif side == 1:  # +z edge
                x0, z0 = -HALF + (k + 1) * CELL, HALF
                x1, z1 = -HALF + k * CELL, HALF
            elif side == 2:  # -x edge
                x0, z0 = -HALF, -HALF + (k + 1) * CELL
                x1, z1 = -HALF, -HALF + k * CELL
            else:  # +x edge
                x0, z0 = HALF, -HALF + k * CELL
                x1, z1 = HALF, -HALF + (k + 1) * CELL

            y0 = height(x0, z0)
            y1 = height(x1, z1)
            bottom = [m.vertex(x0, y0 - 400.0, z0), m.vertex(x1, y1 - 400.0, z1)]
            top = [m.vertex(x1, y1 + rim_top, z1), m.vertex(x0, y0 + rim_top, z0)]

            m.quad(bottom[0], bottom[1], top[0], top[1], ROCK,
                   ((0, 0), (0, 0), (0, 0), (0, 0)))
            for tri in ((bottom[0], bottom[1], top[0]),
                        (bottom[0], top[0], top[1])):
                pa = m.verts[tri[0]]
                pb = m.verts[tri[1]]
                pc = m.verts[tri[2]]
                col_tris.append(((pa, pb, pc), collision.COL_SOLID))

    world = collision.ColWorld(col_tris, cell=512)

    tex = build_texture()
    tim_bytes = tim.build_4bit_tim(tex, tim.PAGE_SIZE, tim.PAGE_SIZE)

    return m, world, tim_bytes


def build_texture():
    """A 64x64 greyscale detail map.

    Achromatic on purpose: the stage's per-face colour modulates it, so one
    page covers sand, grass and rock without a palette per surface type.
    """
    pixels = []
    for y in range(64):
        for x in range(64):
            # Two noise octaves plus a faint grid, so the ground does not look
            # like flat fill when the camera is low.
            n = (math.sin(x * 12.9898 + y * 78.233) * 43758.5453) % 1.0
            g = 128 + int((n - 0.5) * 46)
            g += int(12 * math.sin(x * 0.7)) + int(9 * math.sin(y * 0.9))
            if (x % 16 == 0) or (y % 16 == 0):
                g -= 14
            g = max(40, min(220, g))
            pixels.append((g, g, g))
    return pixels
