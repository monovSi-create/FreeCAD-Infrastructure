# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraGeology/SolidMesh.py
#
# Closed triangle meshes of the soil layers (pure geometry, no FreeCAD).
#
# The model area is a rectangular grid, every cell is split into two triangles.
# All horizons are piecewise linear on the SAME triangles, so
#   * two neighbouring layers share their common horizon exactly,
#   * the thickness of a layer is linear in a triangle and never negative, so a
#     pinch-out is a line along triangle edges (nodes of thickness 0 are shared
#     vertices of the top and the bottom mesh - no sliver, no extra clipping),
#   * the mesh of a layer is watertight: top + bottom + walls on the border.
# A mesh is (vertices, triangles) with outward facing, counter-clockwise faces.

import math


def make_grid(domain, step):
    """(xs, ys) node coordinates for the rectangle (x0, x1, y0, y1)."""
    x0, x1, y0, y1 = domain
    nx = max(1, int(math.ceil((x1 - x0) / step - 1e-9)))
    ny = max(1, int(math.ceil((y1 - y0) / step - 1e-9)))
    xs = [x0 + (x1 - x0) * i / nx for i in range(nx + 1)]
    ys = [y0 + (y1 - y0) * j / ny for j in range(ny + 1)]
    return xs, ys


def auto_step(domain, cells=24):
    x0, x1, y0, y1 = domain
    return max(1e-3, max(x1 - x0, y1 - y0) / cells)


def cell_triangles(nx, ny):
    """Triangles of the grid as node triples (i, j) counter-clockwise seen from
    above; the diagonal alternates so there is no preferred direction."""
    tris = []
    for j in range(ny):
        for i in range(nx):
            a, b, c, d = (i, j), (i + 1, j), (i + 1, j + 1), (i, j + 1)
            if (i + j) % 2 == 0:
                tris.append((a, b, c))
                tris.append((a, c, d))
            else:
                tris.append((a, b, d))
                tris.append((b, c, d))
    return tris


def layer_mesh(xs, ys, top, bottom):
    """Closed mesh of the layer between the height grids `top` and `bottom`
    (lists [j][i], bottom <= top, equal where the layer is absent). Returns
    (vertices, triangles) or None when the layer has no volume anywhere."""
    nx, ny = len(xs) - 1, len(ys) - 1
    vid = {}
    verts = []

    def vtop(i, j):
        key = (i, j, 1)
        if key not in vid:
            vid[key] = len(verts)
            verts.append((xs[i], ys[j], top[j][i]))
        return vid[key]

    def vbot(i, j):
        if top[j][i] - bottom[j][i] <= 0.0:
            return vtop(i, j)               # pinched node: one shared vertex
        key = (i, j, 0)
        if key not in vid:
            vid[key] = len(verts)
            verts.append((xs[i], ys[j], bottom[j][i]))
        return vid[key]

    def present(i, j):
        return top[j][i] - bottom[j][i] > 0.0

    tris = []
    for tri in cell_triangles(nx, ny):
        if not any(present(i, j) for i, j in tri):
            continue
        p, q, r = tri
        tris.append((vtop(*p), vtop(*q), vtop(*r)))
        tris.append((vbot(*r), vbot(*q), vbot(*p)))
    if not tris:
        return None
    # walls on the border, walking counter-clockwise (interior on the left)
    border = ([(i, 0) for i in range(nx)] + [(nx, j) for j in range(ny)]
              + [(i, ny) for i in range(nx, 0, -1)] + [(0, j) for j in range(ny, 0, -1)])
    for idx in range(len(border)):
        a = border[idx]
        b = border[(idx + 1) % len(border)]
        pa, pb = present(*a), present(*b)
        if not pa and not pb:
            continue
        ta, tb, ba, bb = vtop(*a), vtop(*b), vbot(*a), vbot(*b)
        if pa and pb:
            tris.append((ta, ba, bb))
            tris.append((ta, bb, tb))
        elif pa:
            tris.append((ta, ba, tb))       # b is pinched: bb == tb
        else:
            tris.append((ta, bb, tb))       # a is pinched: ba == ta
    return verts, tris


def surface_mesh(xs, ys, heights, keep=None):
    """Open mesh of one horizon, upward facing. keep(i, j) -> bool selects the
    nodes that count: a triangle is made when at least one of its nodes is kept."""
    nx, ny = len(xs) - 1, len(ys) - 1
    vid = {}
    verts = []
    tris = []

    def v(i, j):
        if (i, j) not in vid:
            vid[(i, j)] = len(verts)
            verts.append((xs[i], ys[j], heights[j][i]))
        return vid[(i, j)]

    for tri in cell_triangles(nx, ny):
        if keep is not None and not any(keep(i, j) for i, j in tri):
            continue
        tris.append(tuple(v(i, j) for i, j in tri))
    if not tris:
        return None
    return verts, tris


def mesh_volume(mesh):
    """Signed volume (divergence theorem); positive for outward faces."""
    verts, tris = mesh
    vol = 0.0
    for a, b, c in tris:
        p, q, r = verts[a], verts[b], verts[c]
        vol += (p[0] * (q[1] * r[2] - q[2] * r[1])
                - p[1] * (q[0] * r[2] - q[2] * r[0])
                + p[2] * (q[0] * r[1] - q[1] * r[0])) / 6.0
    return vol


def is_closed(mesh):
    """Every directed edge has exactly one opposite edge (a watertight and
    consistently oriented surface)."""
    count = {}
    for a, b, c in mesh[1]:
        for e in ((a, b), (b, c), (c, a)):
            count[e] = count.get(e, 0) + 1
    for (a, b), n in count.items():
        if n != 1 or count.get((b, a), 0) != 1:
            return False
    return True


def drop_degenerate(mesh, tol=1e-12):
    """Remove triangles of zero area (they cannot be made into faces)."""
    verts, tris = mesh
    keep = []
    for a, b, c in tris:
        p, q, r = verts[a], verts[b], verts[c]
        ux, uy, uz = q[0] - p[0], q[1] - p[1], q[2] - p[2]
        vx, vy, vz = r[0] - p[0], r[1] - p[1], r[2] - p[2]
        cx, cy, cz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
        if cx * cx + cy * cy + cz * cz > tol:
            keep.append((a, b, c))
    return verts, keep
