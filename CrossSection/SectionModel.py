# -*- coding: utf-8 -*-
# Infrastructure Workbench - CrossSection/SectionModel.py
#
# Pure data of a DEFINED cross section (no FreeCAD, no Qt; tests/smoke_sections.py):
# the figures drawn INSIDE the section, in (n, z): n = lateral offset
# (+ right of the travel direction), z = elevation.
#
# A figure record:
#   {"id": 3, "name": "Pavement", "kind": "Polygon" | "Polyline" | "Rectangle",
#    "pts": [[n, z], ...], "closed": bool, "fill": bool}
# A Rectangle keeps its corners as 4 points (n0,z0) (n1,z0) (n1,z1) (n0,z1), so
# every figure is just a point list and the point editing is the same.

import json
import math

KINDS = ("Polyline", "Polygon", "Rectangle")
MIN_POINTS = {"Polyline": 2, "Polygon": 3, "Rectangle": 4}


def parse_content(text):
    """JSON text -> list of figure dicts; bad records are dropped, never raises."""
    try:
        data = json.loads(text) if text else []
    except Exception:
        return []
    out = []
    if not isinstance(data, list):
        return out
    for rec in data:
        f = _clean(rec)
        if f is not None:
            out.append(f)
    return out


def _clean(rec):
    try:
        kind = rec.get("kind", "Polyline")
        if kind not in KINDS:
            return None
        pts = [[float(p[0]), float(p[1])] for p in rec["pts"]]
        if len(pts) < MIN_POINTS[kind]:
            return None
        closed = kind in ("Polygon", "Rectangle") or bool(rec.get("closed", False))
        fill = bool(rec.get("fill", kind != "Polyline")) and closed
        return {"id": int(rec.get("id", 0)), "name": str(rec.get("name", "")),
                "kind": kind, "pts": pts, "closed": closed, "fill": fill}
    except Exception:
        return None


def dump_content(figures):
    return json.dumps(figures, separators=(",", ":"))


def _copy(figures):
    return [dict(f, pts=[list(p) for p in f["pts"]]) for f in figures]


def next_id(figures):
    return max([f["id"] for f in figures] + [0]) + 1


def rect_points(n0, z0, n1, z1):
    return [[n0, z0], [n1, z0], [n1, z1], [n0, z1]]


def add_figure(figures, kind, pts, name=""):
    """(new list, id of the new figure or None); the original is not touched."""
    fid = next_id(figures)
    if kind == "Rectangle" and len(pts) == 2:
        pts = rect_points(pts[0][0], pts[0][1], pts[1][0], pts[1][1])
    rec = _clean({"id": fid, "name": name or ("%s %d" % (kind, fid)),
                  "kind": kind, "pts": pts})
    if rec is None:
        return _copy(figures), None
    return _copy(figures) + [rec], fid


def find(figures, fid):
    for f in figures:
        if f["id"] == fid:
            return f
    return None


def delete_figure(figures, fid):
    return [f for f in _copy(figures) if f["id"] != fid]


def _rect_with_corner(p, idx, n, z):
    """Corners in order: 0 (n0,z0) 1 (n1,z0) 2 (n1,z1) 3 (n0,z1). Move corner
    `idx` to (n, z) keeping the opposite corner."""
    b = p[(idx + 2) % 4]
    if idx == 0:
        return rect_points(n, z, b[0], b[1])
    if idx == 2:
        return rect_points(b[0], b[1], n, z)
    if idx == 1:
        return rect_points(b[0], z, n, b[1])
    return rect_points(n, b[1], b[0], z)


def move_point(figures, fid, idx, n, z):
    """Move a vertex. A Rectangle stays a rectangle (the opposite corner stays)."""
    out = _copy(figures)
    f = find(out, fid)
    if f is None or not (0 <= idx < len(f["pts"])):
        return out
    if f["kind"] == "Rectangle":
        f["pts"] = _rect_with_corner(f["pts"], idx, float(n), float(z))
    else:
        f["pts"][idx] = [float(n), float(z)]
    return out


def insert_point(figures, fid, idx, n, z):
    """Insert a vertex before index `idx` (not for rectangles)."""
    out = _copy(figures)
    f = find(out, fid)
    if f is None or f["kind"] == "Rectangle":
        return out
    f["pts"].insert(max(0, min(idx, len(f["pts"]))), [float(n), float(z)])
    return out


def delete_point(figures, fid, idx):
    """Remove a vertex; the figure disappears if it would have too few."""
    out = _copy(figures)
    f = find(out, fid)
    if f is None or f["kind"] == "Rectangle":
        return out
    if len(f["pts"]) - 1 < MIN_POINTS[f["kind"]]:
        return delete_figure(out, fid)
    del f["pts"][idx]
    return out


def move_figure(figures, fid, dn, dz):
    out = _copy(figures)
    f = find(out, fid)
    if f is not None:
        f["pts"] = [[p[0] + dn, p[1] + dz] for p in f["pts"]]
    return out


def bounds(figures):
    """(n_min, z_min, n_max, z_max) of all figures, or None."""
    pts = [p for f in figures for p in f["pts"]]
    if not pts:
        return None
    return (min(p[0] for p in pts), min(p[1] for p in pts),
            max(p[0] for p in pts), max(p[1] for p in pts))


def polygon_area(pts):
    a = 0.0
    for i in range(len(pts)):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % len(pts)]
        a += x1 * y2 - x2 * y1
    return a / 2.0


def section_points(figure, z_ref=0.0):
    """The outline of a figure as [(n, dz)] for an extrusion along a profile:
    dz = z - z_ref (the elevation of the profile at the section)."""
    return [(p[0], p[1] - z_ref) for p in figure["pts"]]


def nearest_vertex(figures, n, z, tol_n, tol_z):
    """(figure id, index) of the vertex nearest to (n, z) within the
    tolerances (in n and z units), or None."""
    best = None
    for f in figures:
        for i, p in enumerate(f["pts"]):
            dn = (p[0] - n) / max(tol_n, 1e-9)
            dz = (p[1] - z) / max(tol_z, 1e-9)
            d = dn * dn + dz * dz
            if d <= 1.0 and (best is None or d < best[0]):
                best = (d, f["id"], i)
    return None if best is None else (best[1], best[2])


def figure_at(figures, n, z, tol):
    """Id of the figure under (n, z): inside a closed one, or within `tol` of
    an outline; the smallest wins."""
    hit = None
    for f in figures:
        d = _distance(f, n, z)
        inside = f["closed"] and _inside(f["pts"], n, z)
        if inside or d <= tol:
            area = abs(polygon_area(f["pts"])) if f["closed"] else 0.0
            if hit is None or area < hit[0]:
                hit = (area, f["id"])
    return None if hit is None else hit[1]


def _distance(f, n, z):
    pts = f["pts"]
    segs = list(zip(pts, pts[1:]))
    if f["closed"]:
        segs.append((pts[-1], pts[0]))
    return min(_seg_dist(n, z, a, b) for a, b in segs)


def _seg_dist(px, py, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    L2 = dx * dx + dy * dy
    t = 0.0 if L2 < 1e-18 else max(0.0, min(1.0, ((px - a[0]) * dx + (py - a[1]) * dy) / L2))
    return math.hypot(px - (a[0] + t * dx), py - (a[1] + t * dy))


def _inside(pts, x, y):
    c = False
    j = len(pts) - 1
    for i in range(len(pts)):
        xi, yi = pts[i]
        xj, yj = pts[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi + 1e-300) + xi:
            c = not c
        j = i
    return c
