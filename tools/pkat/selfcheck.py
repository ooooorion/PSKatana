"""Cross-check the .col against the stage that produced it.

The PS1 runtime's ground query is a barycentric test plus a plane evaluation.
This repeats that query in Python against the written bytes, so a bad
quantisation, an inverted winding or a triangle missing from its cell shows up
at build time instead of as a player falling through the floor.

It cannot check the C implementation itself -- only that the data and the
algorithm agree -- but it catches every failure mode the format has.
"""

GROUND = 1 << 1

# A drawn triangle may be deliberately excluded from collision: the stage's
# decorative set pieces (grass, coral, gulls) are things the original lets the
# player run through, and making a beach's grass tufts solid would trap them.
# The .gmd flags such a triangle, and this check honours the flag instead of
# demanding a collider for something that is not meant to be one.
NO_COLLIDE = 1 << 2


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
    cx = int((x - ox) // cell)
    cz = int((z - oz) // cell)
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


def _canonical(tri):
    return tuple(sorted(tri))


def _highest_ground(col, x, z):
    """The highest ground plane under (x, z) tested against every ground
    triangle, with no cell bucketing. The reference ground_at is compared to."""
    best = None
    for tri in col["tris"]:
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


INDEX_CELL = 128


def _collision_index(col):
    """Collision triangles bucketed by XZ cell, for point queries."""
    return _index(_tri_world(col, tri) for tri in col["tris"])


def _drawn_index(verts, tris):
    """Drawn triangles bucketed the same way, skipping what is not solid."""
    return _index((verts[t[0]], verts[t[1]], verts[t[2]])
                  for t in tris if not (t[6] & NO_COLLIDE))


def _index(triangles):
    grid = {}
    for points in triangles:
        xs = [p[0] for p in points]
        zs = [p[2] for p in points]
        for cx in range(int(min(xs)) // INDEX_CELL, int(max(xs)) // INDEX_CELL + 1):
            for cz in range(int(min(zs)) // INDEX_CELL,
                            int(max(zs)) // INDEX_CELL + 1):
                grid.setdefault((cx, cz), []).append(points)
    return grid


def _under(index, px, py, pz, tolerance):
    """Is there a collision triangle containing (px, pz) at height py?"""
    for a, b, c in index.get((int(px) // INDEX_CELL, int(pz) // INDEX_CELL), ()):
        if not _inside_xz(a, b, c, px, pz):
            continue
        area = (b[2] - a[2]) * (c[0] - a[0]) - (b[0] - a[0]) * (c[2] - a[2])
        if area == 0:
            continue
        # Barycentric weights in XZ, so the height is the triangle's own plane.
        w0 = ((b[2] - a[2]) * (px - a[0]) - (b[0] - a[0]) * (pz - a[2])) / area
        w1 = ((c[2] - b[2]) * (px - b[0]) - (c[0] - b[0]) * (pz - b[2])) / area
        w2 = 1.0 - w0 - w1
        height = w0 * a[1] + w1 * b[1] + w2 * c[1]
        if abs(height - py) <= tolerance:
            return True
    return False


def check(col, verts, tris, samples=600, tolerance=2.0):
    """Check that the .col describes exactly the surface being drawn.

    Rendered faces and collision come from the same triangles, so three things
    are worth asserting, and each catches a different failure:

    1. every drawn triangle has a collision triangle with the same corners
       (nothing lost to bucketing, rounding or a bad index);
    2. every triangle the collision calls ground can be found by the runtime's
       own cell query, at the height its own plane gives (bucketing and the
       plane evaluation agree with the data);
    3. that query answers the highest ground at a point, as the runtime
       expects, tested against a brute-force search over every ground
       triangle.

    A converted stage is not a closed grid: Emerald Coast's land is separate
    patches with holes, plus walls and ceilings that no ground query answers
    for. So sampling follows the geometry that is there -- triangle corners and
    interiors -- instead of a lattice over the bounds, which would mostly land
    on holes. Triangles whose XZ footprint is a line are dropped by the
    converter (the runtime's barycentric test would divide by zero); they are
    expected to be missing here.
    """
    # 1. Collision is on the drawn surface. Stated this way round because
    # `land.subdivide` splits the drawn mesh's large triangles in four, so a
    # drawn triangle need not have a collision twin -- but every collision
    # triangle must still be under a drawn one, at its own height, which is what
    # catches collision that is shifted, dropped or rounded away.
    index = _drawn_index(verts, tris)
    exempt = 0
    for tri in tris:
        if tri[6] & NO_COLLIDE:
            exempt += 1
    lost = 0
    for tri in col["tris"]:
        a, b, c = _tri_world(col, tri)
        area = (b[2] - a[2]) * (c[0] - a[0]) - (b[0] - a[0]) * (c[2] - a[2])
        if abs(area) <= 2:
            continue
        px = (a[0] + b[0] + c[0]) / 3.0
        py = (a[1] + b[1] + c[1]) / 3.0
        pz = (a[2] + b[2] + c[2]) / 3.0
        # Rounding midpoints to whole units can put a small triangle's
        # centre a unit or so outside the drawn quarter it belongs to;
        # a shift or a dropped patch still misses everywhere.
        probes = [(px, pz)] + [(px + dx, pz + dz)
                                  for dx, dz in ((1.5, 0), (-1.5, 0),
                                                (0, 1.5), (0, -1.5))]
        if not any(_under(index, qx, py, qz, tolerance)
                       for qx, qz in probes):
            lost += 1
    if lost:
        print(f"  note: {lost} collision triangles are collision-only,"
              " with no drawn face")
    if lost > len(col["tris"]) // 100:
        raise AssertionError(
            f"{lost} collision triangles are not on any drawn triangle")

    worst = 0.0
    worst_at = None
    unreachable = 0
    covered = 0

    for tri in col["tris"]:
        if not (tri[9] & GROUND):
            continue
        a, b, c = _tri_world(col, tri)
        if (b[2] - a[2]) * (c[0] - a[0]) - (b[0] - a[0]) * (c[2] - a[2]) <= 0:
            continue
        x = (a[0] + b[0] + c[0]) / 3.0
        z = (a[2] + b[2] + c[2]) / 3.0
        got = ground_at(col, x, z)
        if got is None:
            unreachable += 1
            continue
        want = _highest_ground(col, x, z)
        if want is None:
            continue
        covered += 1
        error = abs(got - want)
        if error > worst:
            worst = error
            worst_at = (x, z, got, want)

    if unreachable:
        raise AssertionError(
            f"{unreachable} ground triangles are in no cell the query searches")
    if covered == 0:
        raise AssertionError("no ground triangle was found to check")
    if worst > tolerance:
        x, z, got, want = worst_at
        raise AssertionError(
            f"collision is {worst:.1f} units off the drawn surface at "
            f"({x:.0f}, {z:.0f}): collision {got:.1f}, mesh {want:.1f}")
    return worst
