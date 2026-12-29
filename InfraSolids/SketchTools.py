# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraSolids/SketchTools.py
#
# Editing tools of the section drawing (pure maths on the Sketch model):
# rounding a corner (fillet), trimming a piece between intersections and the
# snap points (middles, intersections, points of lines and circles).

import math

from InfraSolids import Sketch as SK

EPS = 1e-6
TURN = 2.0 * math.pi


# -- sides as curves ---------------------------------------------------------

class Curve:
    """A side of a figure or a whole circle, parametrised by t in [0, 1]."""

    def __init__(self, sk, fig, seg=None):
        self.figure, self.seg = fig["name"], seg
        if fig["type"] == "circle":
            self.circle = SK.point_xy(sk, fig["center"]) + (fig["radius"],)
            self.a0, self.sweep, self.closed, self.ids = 0.0, TURN, True, None
            return
        ids = fig["points"]
        self.ids = (ids[seg], ids[(seg + 1) % len(ids)])
        self.a, self.b = SK.point_xy(sk, self.ids[0]), SK.point_xy(sk, self.ids[1])
        self.mid = (fig.get("arcs") or {}).get(str(seg))
        self.circle, self.closed = None, False
        if self.mid is None:
            return
        m = SK.point_xy(sk, self.mid)
        c = SK.circle_through(self.a, m, self.b)
        if c is None:
            return
        a0, am, a1 = (math.atan2(p[1] - c[1], p[0] - c[0]) for p in (self.a, m, self.b))
        sweep = (a1 - a0) % TURN
        if (am - a0) % TURN > sweep:
            sweep -= TURN
        self.circle, self.a0, self.sweep = c, a0, sweep

    def at(self, t):
        if self.circle is None:
            return (self.a[0] + t * (self.b[0] - self.a[0]),
                    self.a[1] + t * (self.b[1] - self.a[1]))
        cn, cz, r = self.circle
        a = self.a0 + self.sweep * t
        return (cn + r * math.cos(a), cz + r * math.sin(a))

    def param(self, p):
        """t of the point of the curve nearest to p."""
        if self.circle is None:
            dn, dz = self.b[0] - self.a[0], self.b[1] - self.a[1]
            l2 = dn * dn + dz * dz
            if l2 < 1e-18:
                return 0.0
            return max(0.0, min(1.0, ((p[0] - self.a[0]) * dn + (p[1] - self.a[1]) * dz) / l2))
        cn, cz, _r = self.circle
        a = math.atan2(p[1] - cz, p[0] - cn)
        turned = ((a - self.a0) if self.sweep > 0 else (self.a0 - a)) % TURN
        t = turned / abs(self.sweep)
        if t > 1.0:     # outside the arc: the nearer end
            t = 1.0 if turned - abs(self.sweep) < TURN - turned else 0.0
        return t

    def holds(self, p):
        q = self.at(self.param(p))
        return math.hypot(q[0] - p[0], q[1] - p[1]) < 1e-5

    def middle(self):
        return None if self.closed else self.at(0.5)


def curves(sk):
    out = []
    for f in sk["figures"]:
        if f["type"] == "circle":
            out.append(Curve(sk, f))
            continue
        count = len(f["points"]) - (0 if f.get("closed", True) else 1)
        out += [Curve(sk, f, i) for i in range(count)]
    return out


def intersections(c1, c2):
    """Points common to two curves."""
    if c1.circle is None and c2.circle is None:
        r = (c1.b[0] - c1.a[0], c1.b[1] - c1.a[1])
        s = (c2.b[0] - c2.a[0], c2.b[1] - c2.a[1])
        den = r[0] * s[1] - r[1] * s[0]
        if abs(den) < 1e-12:
            return []
        t = ((c2.a[0] - c1.a[0]) * s[1] - (c2.a[1] - c1.a[1]) * s[0]) / den
        found = [(c1.a[0] + t * r[0], c1.a[1] + t * r[1])]
    elif c1.circle is None or c2.circle is None:
        line, arc = (c1, c2) if c1.circle is None else (c2, c1)
        cn, cz, rad = arc.circle
        dn, dz = line.b[0] - line.a[0], line.b[1] - line.a[1]
        fn, fz = line.a[0] - cn, line.a[1] - cz
        a, b, c = dn * dn + dz * dz, 2 * (fn * dn + fz * dz), fn * fn + fz * fz - rad * rad
        disc = b * b - 4 * a * c
        if a < 1e-18 or disc < -1e-9:
            return []
        root = math.sqrt(max(disc, 0.0))
        found = [(line.a[0] + t * dn, line.a[1] + t * dz)
                 for t in {(-b - root) / (2 * a), (-b + root) / (2 * a)}]
    else:
        (x1, y1, r1), (x2, y2, r2) = c1.circle, c2.circle
        d = math.hypot(x2 - x1, y2 - y1)
        if d < 1e-9 or d > r1 + r2 + 1e-9 or d < abs(r1 - r2) - 1e-9:
            return []
        a = (r1 * r1 - r2 * r2 + d * d) / (2 * d)
        h = math.sqrt(max(r1 * r1 - a * a, 0.0))
        mx, my = x1 + a * (x2 - x1) / d, y1 + a * (y2 - y1) / d
        ox, oy = -(y2 - y1) * h / d, (x2 - x1) * h / d
        found = [(mx + ox, my + oy), (mx - ox, my - oy)] if h > 1e-7 else [(mx, my)]
    return [p for p in found if c1.holds(p) and c2.holds(p)]


# -- snapping ----------------------------------------------------------------

def snap(sk, n, z, tol):
    """(kind, (n, z), [curves]) of the best snap near the cursor, or None.
    kind: "middle", "crossing", "on"."""
    found = curves(sk)
    near = [c for c in found
            if math.hypot(c.at(c.param((n, z)))[0] - n, c.at(c.param((n, z)))[1] - z) <= tol]
    best = None
    for i, c1 in enumerate(near):
        for c2 in near[i + 1:]:
            for p in intersections(c1, c2):
                d = math.hypot(p[0] - n, p[1] - z)
                if d <= tol and (best is None or d < best[0]):
                    best = (d, "crossing", p, [c1, c2])
    if best is None:
        for c in near:
            p = c.middle()
            if p is not None:
                d = math.hypot(p[0] - n, p[1] - z)
                if d <= tol and (best is None or d < best[0]):
                    best = (d, "middle", p, [c])
    if best is None and near:
        def dist(c):
            p = c.at(c.param((n, z)))
            return math.hypot(p[0] - n, p[1] - z)
        c = min(near, key=dist)
        best = (dist(c), "on", c.at(c.param((n, z))), [c])
    return None if best is None else best[1:]


def hold_snap(sk, pid, found):
    """Constraints that keep a new point where it was snapped (lines only)."""
    kind, _at, on = found
    lines = [c for c in on if c.circle is None and pid not in c.ids]
    if kind == "middle":
        ctype = "midpoint"
    else:
        ctype = "on_line"
    for c in lines:
        cid = "c%d" % (1 + max([int(x["id"][1:]) for x in sk["constraints"]
                                if x["id"][1:].isdigit()] or [0]))
        sk["constraints"].append({"id": cid, "type": ctype, "refs": [pid, c.ids[0], c.ids[1]]})
    return sk


# -- fillet ------------------------------------------------------------------

def _corner(s, pid):
    """(figure, index, previous id, next id, the corner, unit vectors along
    both sides, their lengths) of a corner between two straight sides."""
    for fig in s["figures"]:
        if fig["type"] != "polygon" or pid not in fig["points"]:
            continue
        ids, i = fig["points"], fig["points"].index(pid)
        closed, n = fig.get("closed", True), len(fig["points"])
        if closed or 0 < i < n - 1:
            break
    else:
        raise SK.SketchError("select a corner between two straight sides")
    arcs = fig.get("arcs") or {}
    before = (i - 1) % n
    if str(before) in arcs or str(i) in arcs:
        raise SK.SketchError("both sides of the corner must be straight")
    prev_id, next_id = ids[before], ids[(i + 1) % n]
    v, a, b = (SK.point_xy(s, k) for k in (pid, prev_id, next_id))
    u1 = (a[0] - v[0], a[1] - v[1])
    u2 = (b[0] - v[0], b[1] - v[1])
    l1, l2 = math.hypot(*u1), math.hypot(*u2)
    if l1 < EPS or l2 < EPS:
        raise SK.SketchError("a side has no length")
    u1, u2 = (u1[0] / l1, u1[1] / l1), (u2[0] / l2, u2[1] / l2)
    return fig, i, prev_id, next_id, v, u1, u2, l1, l2


def _insert_side(fig, i, t1, t2):
    """The corner at index i replaced by t1, t2; arcs further on move up."""
    ids = fig["points"]
    arcs = {str(int(k) if int(k) < i else int(k) + 1): m
            for k, m in (fig.get("arcs") or {}).items()}
    fig["points"] = ids[:i] + [t1, t2] + ids[i + 1:]
    fig["arcs"] = arcs


def fillet(sk, pid, value, env=None, targets=None):
    """Round the corner at point `pid` with radius `value` (number or
    expression). The sharp corner stays as a helper point on both sides, so the
    dimensions and constraints of the sides keep their meaning."""
    s = SK.normalized(sk)
    radius = SK.value_of({"id": "fillet", "value": value}, env)
    if radius <= 0:
        raise SK.SketchError("the radius must be over 0")
    fig, i, prev_id, next_id, v, u1, u2, l1, l2 = _corner(s, pid)
    half = math.acos(max(-1.0, min(1.0, u1[0] * u2[0] + u1[1] * u2[1]))) / 2.0
    if half < 1e-3 or half > math.pi / 2 - 1e-3:
        raise SK.SketchError("the sides are in one line")
    d = radius / math.tan(half)
    if d >= l1 - EPS or d >= l2 - EPS:
        raise SK.SketchError("the radius does not fit: the sides are too short")
    bis = (u1[0] + u2[0], u1[1] + u2[1])
    lb = math.hypot(*bis)
    far = radius / math.sin(half) - radius
    mid = (v[0] + bis[0] / lb * far, v[1] + bis[1] / lb * far)
    s, t1 = SK.add_point(s, v[0] + u1[0] * d, v[1] + u1[1] * d)
    s, pm = SK.add_point(s, *mid)
    s, t2 = SK.add_point(s, v[0] + u2[0] * d, v[1] + u2[1] * d)
    fig = SK.figure(s, fig["name"])
    _insert_side(fig, i, t1, t2)
    fig["arcs"][str(i)] = pm
    for ctype, refs, val in (("on_line", [t1, prev_id, pid], None),
                             ("on_line", [t2, pid, next_id], None),
                             ("tangent", [prev_id, t1, t1, pm, t2], None),
                             ("tangent", [t2, next_id, t1, pm, t2], None),
                             ("arc_mid", [t1, pm, t2], None),
                             ("radius", [t1, pm, t2], value)):
        s, _cid = SK.add_constraint(s, ctype, refs, val, env=env, targets=targets)
    return s


# -- chamfer -----------------------------------------------------------------

def chamfer(sk, pid, first, second=None, env=None, targets=None):
    """Cut the corner at point `pid`: `first` / `second` (numbers or
    expressions; second = first) are the distances from the corner along the
    side before it and the side after it. The sharp corner stays as a helper
    point, the distances are ordinary dimensions of the drawing."""
    s = SK.normalized(sk)
    second = first if second is None else second
    d1, d2 = (SK.value_of({"id": "chamfer", "value": v}, env) for v in (first, second))
    if d1 <= 0 or d2 <= 0:
        raise SK.SketchError("the chamfer must be over 0")
    fig, i, prev_id, next_id, v, u1, u2, l1, l2 = _corner(s, pid)
    if abs(u1[0] * u2[1] - u1[1] * u2[0]) < 1e-3:
        raise SK.SketchError("the sides are in one line")
    if d1 >= l1 - EPS or d2 >= l2 - EPS:
        raise SK.SketchError("the chamfer does not fit: the sides are too short")
    s, t1 = SK.add_point(s, v[0] + u1[0] * d1, v[1] + u1[1] * d1)
    s, t2 = SK.add_point(s, v[0] + u2[0] * d2, v[1] + u2[1] * d2)
    _insert_side(SK.figure(s, fig["name"]), i, t1, t2)
    for ctype, refs, val in (("on_line", [t1, prev_id, pid], None),
                             ("on_line", [t2, pid, next_id], None),
                             ("distance", [pid, t1], first),
                             ("distance", [pid, t2], second)):
        s, _cid = SK.add_constraint(s, ctype, refs, val, env=env, targets=targets)
    return s


# -- trim --------------------------------------------------------------------

def _point_at(s, p):
    """An existing point there, else a new one."""
    if math.hypot(p[0], p[1]) < 1e-5:
        return s, SK.ORIGIN
    for pid, q in s["points"].items():
        if math.hypot(q["n"] - p[0], q["z"] - p[1]) < 1e-5:
            return s, pid
    return SK.add_point(s, p[0], p[1])


def _cuts(s, curve):
    """Sorted parameters where other curves cross this one."""
    out = []
    for other in curves(s):
        if other.figure == curve.figure and other.seg == curve.seg:
            continue
        for p in intersections(curve, other):
            t = curve.param(p)
            if curve.closed or EPS < t < 1.0 - EPS:
                out.append(t % 1.0 if curve.closed else t)
    out.sort()
    return [t for k, t in enumerate(out) if not k or t - out[k - 1] > 1e-6]


def _sides(s, fig):
    """[(start id, end id, arc middle id or None)] of a polygon."""
    ids, arcs = fig["points"], fig.get("arcs") or {}
    count = len(ids) - (0 if fig.get("closed", True) else 1)
    return [(ids[i], ids[(i + 1) % len(ids)], arcs.get(str(i))) for i in range(count)]


def _chain(fig, sides, name, closed):
    ids = [x[0] for x in sides] + ([] if closed else [sides[-1][1]])
    out = {k: v for k, v in fig.items() if k not in ("points", "arcs", "name", "closed", "kind")}
    out.update(name=name, type="polygon", points=ids, closed=closed,
               arcs={str(i): x[2] for i, x in enumerate(sides) if x[2]},
               kind=(fig.get("kind", "Solid") if closed else "Surface"))
    if closed and out["kind"] == "Surface":
        out["kind"] = "Solid"
    return out


def _join(s):
    """Open chains that meet end to end become one; a chain that bites its
    tail becomes a closed figure."""
    changed = True
    while changed:
        changed = False
        chains = [f for f in s["figures"] if f["type"] == "polygon" and not f.get("closed", True)]
        for f in chains:
            if len(f["points"]) > 3 and f["points"][0] == f["points"][-1]:
                sides = _sides(s, f)
                new = _chain(f, sides, f["name"], True)
                s["figures"][s["figures"].index(f)] = new
                changed = True
                break
            ends = (f["points"][0], f["points"][-1])
            other = next((g for g in chains if g is not f
                          and (g["points"][0] in ends or g["points"][-1] in ends)), None)
            if other is None:
                continue
            a, b = _sides(s, f), _sides(s, other)
            back = lambda x: [(q, p, m) for p, q, m in reversed(x)]
            if other["points"][0] == f["points"][-1]:
                sides = a + b
            elif other["points"][-1] == f["points"][-1]:
                sides = a + back(b)
            elif other["points"][-1] == f["points"][0]:
                sides = b + a
            else:
                sides = back(b) + a
            s["figures"][s["figures"].index(f)] = _chain(f, sides, f["name"], False)
            s["figures"].remove(other)
            changed = True
            break
    return s


def piece(sk, name, segment, at):
    """The polyline `trim` would remove (for the preview)."""
    s = SK.normalized(sk)
    curve = Curve(s, SK.figure(s, name), segment)
    cuts = _cuts(s, curve)
    t = curve.param(at)
    if curve.closed:
        if len(cuts) < 2:
            lo, hi = 0.0, 1.0
        else:
            lo = next((x for x in reversed(cuts) if x <= t), cuts[-1] - 1.0)
            hi = next((x for x in cuts if x > t), cuts[0] + 1.0)
    else:
        lo = max([x for x in cuts if x < t], default=0.0)
        hi = min([x for x in cuts if x > t], default=1.0)
    return [curve.at(lo + (hi - lo) * k / 48.0) for k in range(49)]


def trim(sk, name, segment, at):
    """Remove the piece of side `segment` of figure `name` (None = a circle)
    that holds the point `at`, between the nearest crossings."""
    s = SK.normalized(sk)
    fig = SK.figure(s, name)
    curve = Curve(s, fig, segment)
    cuts = _cuts(s, curve)
    t = curve.param(at)
    used = set(SK.figure_names(s))

    def middle(a, b):
        nonlocal s
        s, pm = SK.add_point(s, *curve.at((a + b) / 2.0))
        return pm

    if fig["type"] == "circle":
        if len(cuts) < 2:
            return SK.delete(s, figures=[name])
        hi = next((x for x in cuts if x > t), cuts[0])
        lo = next((x for x in reversed(cuts) if x <= t), cuts[-1])
        keep_to = lo if lo > hi else lo + 1.0      # from hi round to lo
        s, p = _point_at(s, curve.at(hi))
        s, q = _point_at(s, curve.at(lo))
        new = _chain(fig, [(p, q, middle(hi, keep_to))], name, False)
        for key in ("center", "radius"):
            new.pop(key, None)
        s["figures"][[f["name"] for f in s["figures"]].index(name)] = new
    else:
        sides = _sides(s, fig)
        start, end, mid = sides[segment]
        lo = max([x for x in cuts if x < t], default=None)
        hi = min([x for x in cuts if x > t], default=None)
        head, tail = [], []             # what stays of the trimmed side
        if lo is not None:
            s, p = _point_at(s, curve.at(lo))
            head = [(start, p, middle(0.0, lo) if mid else None)]
        if hi is not None:
            s, q = _point_at(s, curve.at(hi))
            tail = [(q, end, middle(hi, 1.0) if mid else None)]
        closed = fig.get("closed", True)
        if closed:
            chains = [tail + sides[segment + 1:] + sides[:segment] + head]
        else:
            chains = [sides[:segment] + head, tail + sides[segment + 1:]]
        chains = [c for c in chains if c]
        made = []
        for k, chain in enumerate(chains):
            label = name
            if k:
                label = SK.free_name(s, name)
                while label in used:
                    label += "_"
                used.add(label)
            made.append(_chain(fig, chain, label, False))
        at_index = [f["name"] for f in s["figures"]].index(name)
        s["figures"][at_index:at_index + 1] = made
        # the constraints of the side now hold what is left of it
        kept = []
        for c in s["constraints"]:
            if set(c["refs"][:2]) == {start, end} and c.get("circle") is None \
                    and len(c["refs"]) == 2:
                if c["type"] in ("horizontal", "vertical"):
                    for piece in head + tail:
                        kept.append(dict(c, id="%s_%d" % (c["id"], len(kept)),
                                         refs=[piece[0], piece[1]]))
                continue
            kept.append(c)
        for k, c in enumerate(kept):
            c["id"] = "c%d" % (k + 1)
        s["constraints"] = kept
    _join(s)
    closed_names = {f["name"] for f in s["figures"]
                    if f["type"] == "circle" or f.get("closed", True)}
    s["booleans"] = [b for b in s["booleans"]
                     if b["target"] in closed_names and set(b["tools"]) <= closed_names]
    in_figures = set()
    for f in s["figures"]:
        in_figures.update(SK.figure_points(f))
    loose = {p for p, v in s["points"].items() if p not in in_figures and not v.get("name")}
    s["constraints"] = [c for c in s["constraints"] if not loose & set(c["refs"])]
    SK._prune(s)
    return SK._drop_constraints(s)
