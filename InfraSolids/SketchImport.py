# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraSolids/SketchImport.py
#
# One-off import of a FreeCAD Sketcher sketch into the drawing of a section
# template. Sketch X = n (to the right), sketch Y = z (up), the sketch origin =
# the section origin. The geometry is copied; the constraints the drawing also
# has are carried over, named dimensions become template parameters.

import math
import re

import Part

from InfraSolids import Sketch as SK

MM, METRES = 0.001, 1.0     # length of one sketch unit in metres
JOIN = 1e-5                 # m: ends closer than this are one point
RESERVED = {"s", "z", "grade", "i", "n"}


def sketches(doc):
    return [o for o in doc.Objects if o.isDerivedFrom("Sketcher::SketchObject")]


def _geometry(obj):
    """[(geometry index, "line" | "arc" | "circle", data)] without
    construction geometry; skipped = number of other curves."""
    out, skipped = [], 0
    for i, g in enumerate(obj.Geometry):
        if obj.getConstruction(i):
            continue
        if isinstance(g, Part.LineSegment):
            out.append((i, "line", (g.StartPoint, g.EndPoint, None)))
        elif isinstance(g, Part.ArcOfCircle):
            mid = g.value(0.5 * (g.FirstParameter + g.LastParameter))
            out.append((i, "arc", (g.StartPoint, g.EndPoint, mid)))
        elif isinstance(g, Part.Circle):
            out.append((i, "circle", (g.Center, g.Radius)))
        elif not isinstance(g, Part.Point):
            skipped += 1
    return out, skipped


def _inside(p, pts):
    inside = False
    for (x1, y1), (x2, y2) in zip(pts, pts[1:] + pts[:1]):
        if (y1 > p[1]) != (y2 > p[1]) and p[0] < x1 + (p[1] - y1) * (x2 - x1) / (y2 - y1):
            inside = not inside
    return inside


def _openings(s, names):
    """As in the Sketcher: a closed outline inside another is its opening
    (one inside an opening is a body again)."""
    loops = {}
    for name in names:
        fig = SK.figure(s, name)
        if fig["type"] == "circle" or fig.get("closed", True):
            loops[name] = SK.outline(s, fig)[0]
    around = {n: [m for m, big in loops.items()
                  if m != n and all(_inside(p, big) for p in loops[n])] for n in loops}
    tools = {}
    for n, outer in around.items():
        if len(outer) % 2:
            host = max(outer, key=lambda m: len(around[m]))     # the nearest one
            tools.setdefault(host, []).append(n)
    for host, inner in tools.items():
        s = SK.add_boolean(s, "subtract", host, inner)
    return s


def read(obj, sk, params, unit=MM, env=None):
    """(sketch with the geometry of `obj` added, params, report). report =
    {"figures", "constraints", "dropped", "skipped", "params"}."""
    s = SK.normalized(sk)
    params = dict(params or {})
    geo, skipped = _geometry(obj)
    if not geo:
        raise SK.SketchError("the sketch has no lines, arcs or circles")

    def xy(v):
        return (round(v.x * unit, 6), round(v.y * unit, 6))

    at = {}             # point ids by place, only among the imported points

    def point(p):
        if math.hypot(*p) < JOIN:
            return SK.ORIGIN
        for q, pid in at.items():
            if math.hypot(p[0] - q[0], p[1] - q[1]) < JOIN:
                return pid
        new, pid = SK.add_point(s, *p)
        s.update(new)
        at[p] = pid
        return pid

    ends = {}           # (geometry, pos) -> point id; pos 1 start, 2 end, 3 centre
    curves = []         # [(geometry, start, end, middle id or None)]
    circles = {}        # geometry -> figure name
    made = []
    for i, kind, data in geo:
        if kind == "circle":
            c = point(xy(data[0]))
            new, name = SK.add_circle(s, c, data[1] * unit)
            s.update(new)
            circles[i] = name
            made.append(name)
            ends[(i, 3)] = c
            continue
        a, b = point(xy(data[0])), point(xy(data[1]))
        mid = None
        if kind == "arc":
            new, mid = SK.add_point(s, *xy(data[2]))
            s.update(new)
        ends[(i, 1)], ends[(i, 2)] = a, b
        curves.append((i, a, b, mid))

    # chain the sides end to end into figures
    sides_of = {}       # geometry -> (start, end, middle)
    free = list(curves)
    while free:
        degree = {}
        for _i, a, b, _m in free:
            degree[a] = degree.get(a, 0) + 1
            degree[b] = degree.get(b, 0) + 1
        # an open chain starts at a loose end
        k = next((k for k, c in enumerate(free) if degree[c[1]] == 1 or degree[c[2]] == 1), 0)
        i, a, b, m = free.pop(k)
        if degree[a] != 1 and degree[b] == 1:
            a, b = b, a
        sides_of[i] = (ends[(i, 1)], ends[(i, 2)], m)
        ids, arcs = [a, b], ({"0": m} if m else {})
        while ids[-1] != ids[0]:
            k = next((k for k, c in enumerate(free) if ids[-1] in (c[1], c[2])), None)
            if k is None:
                break
            i, a, b, m = free.pop(k)
            sides_of[i] = (ends[(i, 1)], ends[(i, 2)], m)
            if m:
                arcs[str(len(ids) - 1)] = m
            ids.append(b if a == ids[-1] else a)
        closed = ids[0] == ids[-1] and len(ids) > 2
        if closed:
            ids = ids[:-1]
        name = SK.free_name(s, obj.Label if closed else obj.Label + "_line")
        s["figures"].append({"name": name, "type": "polygon", "points": ids, "closed": closed,
                             "arcs": arcs, "kind": "Solid" if closed else "Surface"})
        made.append(name)

    report = {"figures": made, "constraints": 0, "dropped": 0, "skipped": skipped, "params": []}
    wanted = []         # (type, refs, value, name, circle)

    def pt(geo_id, pos):
        if geo_id == -1 and pos == 1:
            return SK.ORIGIN
        return ends.get((geo_id, pos))

    def line(geo_id):
        side = sides_of.get(geo_id)
        return [side[0], side[1]] if side and side[2] is None else None

    def arc(geo_id):
        side = sides_of.get(geo_id)
        return [side[0], side[2], side[1]] if side and side[2] is not None else None

    for side in sides_of.values():
        if side[2] is not None:
            wanted.append(("arc_mid", [side[0], side[2], side[1]], None, "", None))

    for c in obj.Constraints:
        t, g1, p1, g2, p2 = c.Type, c.First, c.FirstPos, c.Second, c.SecondPos
        second = g2 != -2000
        if not getattr(c, "Driving", True) or t in ("Coincident", "InternalAlignment"):
            continue
        refs, value, circle, ctype = None, None, None, None
        if t in ("Horizontal", "Vertical"):
            ctype = t.lower()
            refs = line(g1) if not second else [pt(g1, p1), pt(g2, p2)]
        elif t in ("Distance", "DistanceX", "DistanceY"):
            ctype = {"Distance": "distance", "DistanceX": "dist_n", "DistanceY": "dist_z"}[t]
            value = c.Value * unit
            if second and p1 and p2:
                refs = [pt(g1, p1), pt(g2, p2)]
            elif not second and not p1:
                refs = line(g1)
            elif not second and t != "Distance":
                refs = [SK.ORIGIN, pt(g1, p1)]
        elif t in ("Radius", "Diameter"):
            ctype, value = "radius", c.Value * unit * (0.5 if t == "Diameter" else 1.0)
            refs = [circles[g1]] if g1 in circles else arc(g1)
        elif t in ("Parallel", "Perpendicular", "Equal") and line(g1) and line(g2):
            ctype, refs = t.lower(), line(g1) + line(g2)
        elif t == "Tangent" and second:
            for a, b in ((g1, g2), (g2, g1)):
                if line(a) and b in circles:
                    ctype, refs, circle = "tangent", line(a), circles[b]
                elif line(a) and arc(b):
                    ctype, refs = "tangent", line(a) + arc(b)
        elif t == "Symmetric" and g2 != -2000 and c.Third == -2 and c.ThirdPos == 0:
            ctype, refs = "symmetric", [pt(g1, p1), pt(g2, p2)]
        elif t == "PointOnObject" and line(g2):
            ctype, refs = "on_line", [pt(g1, p1)] + line(g2)
        if ctype is None or not refs or any(r is None for r in refs):
            report["dropped"] += 1
            continue
        name = c.Name if value is not None else ""
        if value is not None:
            value = round(value, 6)
        wanted.append((ctype, refs, value, name, circle))

    for ctype, refs, value, name, circle in wanted:
        param = ""
        if name:
            param = re.sub(r"[^A-Za-z0-9_]", "_", name)
            if not re.match(r"^[A-Za-z_]", param) or param in RESERVED:
                param = "d_" + param
            base, k = param, 2
            while param in params:
                param, k = "%s_%d" % (base, k), k + 1
        local = dict(env or {})
        if param:
            local[param] = value
        try:
            new, _cid = SK.add_constraint(s, ctype, refs, param or value, name=param,
                                          env=local, circle=circle)
        except SK.SketchError:
            report["dropped"] += 1
            continue
        s = new
        if ctype != "arc_mid":
            report["constraints"] += 1
        if param:
            params[param] = value
            if env is not None:
                env[param] = value
            report["params"].append(param)
    return _openings(s, made), params, report
