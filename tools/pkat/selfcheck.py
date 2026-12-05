"""Cross-check the .col against the stage that produced it.

The PS1 runtime's ground query is a barycentric test plus a plane evaluation.
This repeats that query in Python against the written bytes, so a bad
quantisation, an inverted winding or a triangle missing from its cell shows up
at build time instead of as a player falling through the floor.

It cannot check the C implementation itself -- only that the data and the
algorithm agree -- but it catches every failure mode the format has.
"""

GROUND = 1 << 1


def _tri_world(col, tri):
    ox, oz = col["origin"]
    v = tri[:9]
    return ((ox + v[0], v[1], oz + v[2]),
            (ox + v[3], v[4], oz + v[5]),
            (ox + v[6], v[7], oz + v[8]))


def _inside_xz(a, b, c, px, pz):
    """Same inclusive barycentric test as src/game/collide.c."""
    d = (b[2] - a[2]) * (c[0] - a[0]) - (b[0] - a[0]) * (c[2] - a[2])
    if d == 0:
        return False
    w0 = (b[2] - a[2]) * (px - a[0]) - (b[0] - a[0]) * (pz - a[2])
    w1 = (c[2] - b[2]) * (px - b[0]) - (c[0] - b[0]) * (pz - b[2])
    w2 = (a[2] - c[2]) * (px - c[0]) - (a[0] - c[0]) * (pz - c[2])
    if d < 0:
        w0, w1, w2 = -w0, -w1, -w2
    return w0 >= 0 and w1 >= 0 and w2 >= 0


def ground_at(col, x, z):
    """Highest ground surface under (x, z), or None."""
    ox, oz = col["origin"]
    cell = col["cell"]
    cx = (x - ox) // cell
    cz = (z - oz) // cell
    cells_x, cells_z = col["cells"]
    if cx < 0 or cz < 0 or cx >= cells_x or cz >= cells_z:
        return None

    first, count = col["grid"][cz * cells_x + cx]
    best = None
    for k in range(count):
        index = col["ids"][first + k]
        tri = col["tris"][index]
        if not (tri[9] & GROUND):
            continue
        a, b, c = _tri_world(col, tri)
        if not _inside_xz(a, b, c, x, z):
            continue

        ny = (b[2] - a[2]) * (c[0] - a[0]) - (b[0] - a[0]) * (c[2] - a[2])
        if ny <= 0:
            continue
        nx = (b[1] - a[1]) * (c[2] - a[2]) - (b[2] - a[2]) * (c[1] - a[1])
        nz = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
        y = a[1] - (nx * (x - a[0]) + nz * (z - a[2])) / ny
        if best is None or y > best:
            best = y
    return best


def mesh_height(verts, tris, x, z):
    """Highest upward facing mesh triangle under (x, z), by the same plane
    evaluation the runtime uses. This is the surface the player can see."""
    best = None
    for t in tris:
        a, b, c = verts[t[0]], verts[t[1]], verts[t[2]]
        if not _inside_xz(a, b, c, x, z):
            continue
        ny = (b[2] - a[2]) * (c[0] - a[0]) - (b[0] - a[0]) * (c[2] - a[2])
        if ny <= 0:
            continue
        nx = (b[1] - a[1]) * (c[2] - a[2]) - (b[2] - a[2]) * (c[1] - a[1])
        nz = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
        y = a[1] - (nx * (x - a[0]) + nz * (z - a[2])) / ny
        if best is None or y > best:
            best = y
    return best


def check(col, verts, tris, samples=600, tolerance=2.0):
    """Check that collision describes exactly the surface being drawn.

    Rendered faces and collision come from the same triangles, so any
    difference is a bug in quantisation, winding or cell bucketing. Comparing
    against the drawn mesh rather than the analytic height field is what makes
    this a real check: the mesh itself is a 500 unit triangulation and is
    allowed to differ from the smooth function it samples.
    """
    ox, oz = col["origin"]
    cell = col["cell"]
    # Sample inside the actual geometry, not the padded grid: the last cell is
    # usually partially empty and its far corner has no triangles at all.
    span_x = max(v[0] for v in verts) - ox
    span_z = max(v[2] for v in verts) - oz

    worst = 0.0
    worst_at = None
    missing = 0

    # A deterministic lattice plus a stride offset, so the sample set covers
    # cell interiors as well as shared edges.
    step = max(1, int((span_x * span_z / samples) ** 0.5))
    for iz in range(step // 2, span_z, step):
        for ix in range(step // 2, span_x, step):
            x = ox + ix
            z = oz + iz
            got = ground_at(col, x, z)
            want = mesh_height(verts, tris, x, z)
            if got is None or want is None:
                missing += 1
                continue
            error = abs(got - want)
            if error > worst:
                worst = error
                worst_at = (x, z, got, want)

    if missing:
        raise AssertionError(f"{missing} sample points have no ground under them")
    if worst > tolerance:
        x, z, got, want = worst_at
        raise AssertionError(
            f"collision is {worst:.1f} units off the drawn surface at ({x}, {z}): "
            f"collision {got:.1f}, mesh {want:.1f}"
        )
    return worst
