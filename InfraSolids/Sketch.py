# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraSolids/Sketch.py
#
# The drawing of a section template: points, figures, constraints and
# dimensions (numbers or expressions of the parameters), boolean operations.
# Pure data and maths; OCC is imported only when a boolean is really applied.
#
# Sketch (stored as asm["sketch"]):
#   points      {id: {"n", "z", "name"?, "fixed"?}}   "O" = the section origin
#   figures     [{"name", "type": "polygon", "points": [ids], "closed",
#                 "arcs": {"segment index": middle point id}, ...}
#                {"name", "type": "circle", "center": id, "radius", ...}]
#               common: kind, fill, desc, build, dn, dz, angle, mirror
#   constraints [{"id", "type", "refs": [...], "value"?, "name"?}]
#   booleans    [{"op", "target": figure, "tools": [figures]}]

import ast
import copy
import json
import math

from InfraSolids import Assembly as AS

ORIGIN = "O"
ARC_STEP = 5.0              # degrees per chord of arcs and circles
TOL = 1e-6                  # m: a constraint is met
KINDS = ("Solid", "Shell", "Surface")
OPS = ("subtract", "union", "exclude", "intersect")

# type: (number of point references, has a value)
CONSTRAINTS = {
    "horizontal": (2, False), "vertical": (2, False), "distance": (2, True),
    "dist_n": (2, True), "dist_z": (2, True), "angle": (2, True), "slope": (2, True),
    "radius": (None, True), "parallel": (4, False), "perpendicular": (4, False),
    "equal": (4, False), "on_line": (3, False), "midpoint": (3, False),
    "symmetric": (2, False), "on_target": (1, True),
    # a line [a, b] with "circle": name, or a line and an arc [a, b, p, m, q]
    "tangent": (None, False),
    "arc_mid": (3, False),          # keeps the middle point of an arc [p, m, q]
}

FIGURE_DEFAULTS = {"kind": "Solid", "fill": "", "desc": "", "build": True,
                   "dn": "0", "dz": "0", "angle": "0", "mirror": False}


class SketchError(Exception):
    pass


def empty():
    return {"points": {}, "figures": [], "constraints": [], "booleans": []}


def normalized(sk):
    out = copy.deepcopy(sk) if isinstance(sk, dict) else {}
    for key, value in empty().items():
        out.setdefault(key, value)
    return out


def is_empty(sk):
    return not sk or (not sk.get("figures") and not sk.get("points"))


# -- look-ups ----------------------------------------------------------------

def figure(sk, name):
    for f in sk["figures"]:
        if f["name"] == name:
            return f
    raise SketchError("no figure '%s'" % name)


def prop(fig, key):
    return fig.get(key, FIGURE_DEFAULTS.get(key))


def point_xy(sk, pid, pos=None):
    if pid == ORIGIN:
        return (0.0, 0.0)
    if pos is not None and pid in pos:
        return pos[pid]
    p = sk["points"].get(pid)
    if p is None:
        raise SketchError("no point '%s'" % pid)
    return (p["n"], p["z"])


def figure_points(fig):
    """Ids of the points a figure is made of (arc middles included)."""
    if fig["type"] == "circle":
        return [fig["center"]]
    return list(fig["points"]) + list((fig.get("arcs") or {}).values())


def constraint_points(con):
    if con["type"] == "radius" and len(con["refs"]) == 1:
        return []
    return list(con["refs"])


def _free_id(taken, prefix):
    k = 1
    while "%s%d" % (prefix, k) in taken:
        k += 1
    return "%s%d" % (prefix, k)


def figure_names(sk):
    return [f["name"] for f in sk["figures"]]


def point_names(sk):
    return [p["name"] for p in sk["points"].values() if p.get("name")]


def free_name(sk, base):
    taken = set(figure_names(sk)) | set(point_names(sk))
    if base not in taken:
        return base
    k = 2
    while "%s_%d" % (base, k) in taken:
        k += 1
    return "%s_%d" % (base, k)


# -- values ------------------------------------------------------------------

def value_of(con, env, overrides=None):
    if overrides and con.get("name") in overrides:
        return float(overrides[con["name"]])
    try:
        return float(AS.eval_expr(con.get("value", 0.0), env or {}))
    except AS.ExprError as e:
        raise SketchError("dimension %s: %s" % (con.get("name") or con["id"], e))


def values(sk, env, overrides=None):
    out = {}
    for con in sk["constraints"]:
        if CONSTRAINTS.get(con["type"], (0, False))[1] and con["type"] != "on_target":
            out[con["id"]] = value_of(con, env, overrides)
    return out


# -- the solver --------------------------------------------------------------

def _residuals(con, value, P, radii, targets, centres=None):
    """P = function id -> (n, z). Lengths in metres; directions as
    sines, so all have a comparable size."""
    t, r = con["type"], con["refs"]
    if t == "radius":
        if len(r) == 1:
            return [radii[r[0]] - value]
        arc = circle_through(P(r[0]), P(r[1]), P(r[2]))
        return [(arc[2] if arc else 1e6) - value]
    if t == "tangent":
        return _tangent(con, P, radii, centres or {})
    if t == "arc_mid":
        p, m, q = P(r[0]), P(r[1]), P(r[2])
        return [math.hypot(m[0] - p[0], m[1] - p[1]) - math.hypot(m[0] - q[0], m[1] - q[1])]
    if t == "on_target":
        fn, kind = targets.get(con.get("value"), (None, None))
        if fn is None:
            return []
        n, z = P(r[0])
        if kind == "offset":
            got = fn(0.0)
            return [] if got is None else [n - got]
        got = fn(n)
        return [] if got is None else [z - got]
    a, b = P(r[0]), P(r[1])
    dn, dz = b[0] - a[0], b[1] - a[1]
    if t == "horizontal":
        return [dz]
    if t == "vertical":
        return [dn]
    if t == "symmetric":            # mirrored about the axis of the section
        return [a[0] + b[0], a[1] - b[1]]
    if t == "distance":
        return [math.hypot(dn, dz) - value]
    if t == "dist_n":
        return [dn - value]
    if t == "dist_z":
        return [dz - value]
    if t == "angle":
        u = (math.cos(math.radians(value)), math.sin(math.radians(value)))
        back = min(0.0, dn * u[0] + dz * u[1])      # not the opposite direction
        return [dz * u[0] - dn * u[1], back]
    if t == "slope":
        return [(dz - value * dn) / math.hypot(1.0, value)]
    if t in ("on_line", "midpoint"):
        # refs = point, line start, line end
        p, a, b = a, b, P(r[2])
        if t == "midpoint":
            return [p[0] - 0.5 * (a[0] + b[0]), p[1] - 0.5 * (a[1] + b[1])]
        ln = math.hypot(b[0] - a[0], b[1] - a[1]) or 1e-12
        return [((b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])) / ln]
    c, d = P(r[2]), P(r[3])
    en, ez = d[0] - c[0], d[1] - c[1]
    l1, l2 = math.hypot(dn, dz), math.hypot(en, ez)
    if t == "equal":
        return [l1 - l2]
    scale = (l1 * l2) or 1e-12
    mean = 0.5 * (l1 + l2)
    if t == "parallel":
        return [mean * (dn * ez - dz * en) / scale]
    if t == "perpendicular":
        return [mean * (dn * en + dz * ez) / scale]
    raise SketchError("unknown constraint '%s'" % t)


def _tangent(con, P, radii, centres):
    r = con["refs"]
    a, b = P(r[0]), P(r[1])
    dn, dz = b[0] - a[0], b[1] - a[1]
    length = math.hypot(dn, dz) or 1e-12
    name = con.get("circle")
    if name is not None:
        c, radius = P(centres[name]), radii[name]
    else:
        arc = circle_through(P(r[2]), P(r[3]), P(r[4]))
        if arc is None:
            return [1e3]
        c, radius = (arc[0], arc[1]), arc[2]
        shared = [x for x in (r[0], r[1]) if x in (r[2], r[4])]
        if shared:      # smooth joint: the radius there is square to the line
            s = P(shared[0])
            return [((c[0] - s[0]) * dn + (c[1] - s[1]) * dz) / length]
    return [abs(dn * (c[1] - a[1]) - dz * (c[0] - a[0])) / length - radius]


def _centres(sk):
    return {f["name"]: f["center"] for f in sk["figures"] if f["type"] == "circle"}


def _solve_linear(A, b):
    n = len(b)
    M = [row + [b[i]] for i, row in enumerate(A)]
    for col in range(n):
        piv = max(range(col, n), key=lambda i: abs(M[i][col]))
        if abs(M[piv][col]) < 1e-30:
            continue
        M[col], M[piv] = M[piv], M[col]
        head = M[col]
        for i in range(col + 1, n):
            row = M[i]
            f = row[col] / head[col]
            if f:
                for k in range(col, n + 1):
                    row[k] -= f * head[k]
    x = [0.0] * n
    for i in range(n - 1, -1, -1):
        row = M[i]
        if abs(row[i]) < 1e-30:
            continue
        x[i] = (row[n] - sum(row[k] * x[k] for k in range(i + 1, n))) / row[i]
    return x


def _rank(rows, n):
    rank = 0
    rows = [r[:] for r in rows]
    for col in range(n):
        piv = None
        for i in range(rank, len(rows)):
            if abs(rows[i][col]) > 1e-6 and (piv is None or abs(rows[i][col]) > abs(rows[piv][col])):
                piv = i
        if piv is None:
            continue
        rows[rank], rows[piv] = rows[piv], rows[rank]
        head = rows[rank]
        for i in range(rank + 1, len(rows)):
            f = rows[i][col] / head[col]
            if f:
                rows[i] = [a - f * b for a, b in zip(rows[i], head)]
        rank += 1
    return rank


_solved = {}


class Solution:
    def __init__(self, pos, radii, bad, dof):
        self.pos, self.radii, self.bad, self.dof = pos, radii, bad, dof


def solve(sk, env=None, overrides=None, targets=None, drag=None, want_dof=False):
    """Positions that meet the constraints, as near to the drawn ones as
    possible. targets = {name: (fn(n), type)}; drag = {point id: (n, z)}
    pulled there as far as the constraints let it."""
    vals = values(sk, env, overrides)
    targets = targets or {}
    drag = drag or {}
    key = None
    if not drag and not want_dof and not any(c["type"] == "on_target" for c in sk["constraints"]):
        key = (signature(sk), tuple(sorted(vals.items())))
        if key in _solved:
            return _solved[key]
    pos = {pid: (float(p["n"]), float(p["z"])) for pid, p in sk["points"].items()}
    for pid, at in drag.items():
        if pid in pos:
            pos[pid] = (float(at[0]), float(at[1]))
    radii = {f["name"]: float(f["radius"]) for f in sk["figures"] if f["type"] == "circle"}
    variables = []
    for pid, p in sk["points"].items():
        if not p.get("fixed"):
            variables += [("p", pid, 0), ("p", pid, 1)]
    centres = _centres(sk)
    for con in sk["constraints"]:
        name = con["refs"][0] if con["type"] == "radius" and len(con["refs"]) == 1 \
            else con.get("circle")
        if name in radii and ("r", name, 0) not in variables:
            variables.append(("r", name, 0))
    index = {v: i for i, v in enumerate(variables)}
    # a point put on a target moves along the target's direction only: a level
    # or a surface takes its z, an offset takes its n
    stiff = [1.0] * len(variables)
    for con in sk["constraints"]:
        if con["type"] == "on_target":
            kind = targets.get(con.get("value"), (None, None))[1]
            i = index.get(("p", con["refs"][0], 1 if kind == "offset" else 0))
            if i is not None:
                stiff[i] = 1e6

    def get(var):
        return radii[var[1]] if var[0] == "r" else pos[var[1]][var[2]]

    def put(var, x):
        if var[0] == "r":
            radii[var[1]] = x
        else:
            p = list(pos[var[1]])
            p[var[2]] = x
            pos[var[1]] = (p[0], p[1])

    def P(pid):
        if pid == ORIGIN:
            return (0.0, 0.0)
        try:
            return pos[pid]
        except KeyError:
            raise SketchError("no point '%s'" % pid)

    cons = sk["constraints"]

    def of(con):
        return _residuals(con, vals.get(con["id"]), P, radii, targets, centres)

    def all_res():
        return [x for con in cons for x in of(con)]

    def own(con):
        out = []
        ids = constraint_points(con)
        if con.get("circle") in centres:
            ids = ids + [centres[con["circle"]]]
            out.append(index.get(("r", con["circle"], 0)))
        for pid in ids:
            out += [index[v] for v in (("p", pid, 0), ("p", pid, 1)) if v in index]
        if con["type"] == "radius" and len(con["refs"]) == 1:
            out.append(index.get(("r", con["refs"][0], 0)))
        return sorted({i for i in out if i is not None})

    def jacobian():
        rows, res = [], []
        for con in cons:
            base = of(con)
            if not base:
                continue
            block = [[0.0] * len(variables) for _ in base]
            for i in own(con):
                var = variables[i]
                x = get(var)
                put(var, x + 1e-7)
                moved = of(con)
                put(var, x)
                for k, (a, b) in enumerate(zip(base, moved)):
                    block[k][i] = (b - a) / 1e-7
            rows += block
            res += base
        return rows, res

    def iterate(pull):
        lam = 1e-6
        n = len(variables)
        for _it in range(60):
            rows, res = jacobian()
            for pid, at in pull.items():
                for axis in (0, 1):
                    i = index.get(("p", pid, axis))
                    if i is not None:
                        row = [0.0] * n
                        row[i] = 0.01
                        rows.append(row)
                        res.append(0.01 * (pos[pid][axis] - at[axis]))
            cost = sum(x * x for x in res)
            if cost < 1e-18 or not n:
                return
            A = [[0.0] * n for _ in range(n)]
            g = [0.0] * n
            for row, rv in zip(rows, res):
                nz = [(i, v) for i, v in enumerate(row) if v]
                for i, v in nz:
                    g[i] -= v * rv
                    Ai = A[i]
                    for j, w in nz:
                        Ai[j] += v * w
            old = [get(v) for v in variables]
            while True:
                M = [r[:] for r in A]
                for i in range(n):
                    M[i][i] += lam * stiff[i]
                dx = _solve_linear(M, g)
                for var, x, d in zip(variables, old, dx):
                    put(var, x + d)
                new = sum(x * x for x in all_res())
                new += sum((0.01 * (pos[pid][a] - at[a])) ** 2
                           for pid, at in pull.items() for a in (0, 1) if pid in pos)
                if new < cost:
                    lam = max(lam * 0.3, 1e-9)
                    break
                for var, x in zip(variables, old):
                    put(var, x)
                lam *= 10.0
                if lam > 1e8:
                    return
            if max(abs(d) for d in dx) < 1e-10:
                return

    if drag:
        iterate(drag)
    iterate({})
    bad = [con["id"] for con in cons if any(abs(x) > TOL * 10 for x in of(con))]
    dof = None
    if want_dof:
        rows, _res = jacobian()
        dof = len(variables) - _rank(rows, len(variables))
    result = Solution(pos, radii, bad, dof)
    if key is not None:
        if len(_solved) > 200:
            _solved.clear()
        _solved[key] = result
    return result


# -- outlines ----------------------------------------------------------------

def circle_through(a, m, b):
    """(cn, cz, r) of the circle through three points, None on a line."""
    d = 2.0 * (a[0] * (m[1] - b[1]) + m[0] * (b[1] - a[1]) + b[0] * (a[1] - m[1]))
    if abs(d) < 1e-9:
        return None
    sq = [p[0] * p[0] + p[1] * p[1] for p in (a, m, b)]
    cn = (sq[0] * (m[1] - b[1]) + sq[1] * (b[1] - a[1]) + sq[2] * (a[1] - m[1])) / d
    cz = (sq[0] * (b[0] - m[0]) + sq[1] * (a[0] - b[0]) + sq[2] * (m[0] - a[0])) / d
    return cn, cz, math.hypot(a[0] - cn, a[1] - cz)


def arc_points(a, m, b):
    """Chords from a to b through m, both ends included."""
    c = circle_through(a, m, b)
    if c is None:
        return [a, b]
    cn, cz, r = c
    a0, am, a1 = (math.atan2(p[1] - cz, p[0] - cn) for p in (a, m, b))
    turn = 2.0 * math.pi
    sweep = (a1 - a0) % turn
    if (am - a0) % turn > sweep:            # the other way round passes m
        sweep -= turn
    count = max(2, int(math.ceil(abs(math.degrees(sweep)) / ARC_STEP - 1e-9)))
    mid = [(cn + r * math.cos(a0 + sweep * k / count), cz + r * math.sin(a0 + sweep * k / count))
           for k in range(1, count)]
    return [a] + mid + [b]


def outline(sk, fig, pos=None, radius=None):
    """([(n, z)], [point name or ""]) of a figure, before its placement."""
    if fig["type"] == "circle":
        cn, cz = point_xy(sk, fig["center"], pos)
        r = fig["radius"] if radius is None else radius
        if r <= 0:
            raise SketchError("%s: the radius must be over 0" % fig["name"])
        count = int(round(360.0 / ARC_STEP))
        pts = [(cn + r * math.cos(2 * math.pi * k / count),
                cz + r * math.sin(2 * math.pi * k / count)) for k in range(count)]
        return pts, [""] * count
    ids = fig["points"]
    arcs = fig.get("arcs") or {}
    closed = fig.get("closed", True)
    pts, names = [], []
    count = len(ids) if closed else len(ids) - 1
    for i in range(count):
        a, b = ids[i], ids[(i + 1) % len(ids)]
        seg = [point_xy(sk, a, pos), point_xy(sk, b, pos)]
        if str(i) in arcs:
            seg = arc_points(seg[0], point_xy(sk, arcs[str(i)], pos), seg[1])
        label = (sk["points"].get(a) or {}).get("name", "")
        pts += seg[:-1]
        names += [label] + [""] * (len(seg) - 2)
    if not closed and ids:
        pts.append(point_xy(sk, ids[-1], pos))
        names.append((sk["points"].get(ids[-1]) or {}).get("name", ""))
    return pts, names


def centre(pts):
    ns, zs = [p[0] for p in pts], [p[1] for p in pts]
    return 0.5 * (min(ns) + max(ns)), 0.5 * (min(zs) + max(zs))


def placed(fig, pts, env):
    """Mirror, rotate (about the middle of the figure) and shift."""
    try:
        dn, dz, angle = (float(AS.eval_expr(prop(fig, k), env or {})) for k in ("dn", "dz", "angle"))
    except AS.ExprError as e:
        raise SketchError("%s: %s" % (fig["name"], e))
    mirror = prop(fig, "mirror")
    if not (dn or dz or angle or mirror):
        return pts
    if mirror:
        pts = [(-n, z) for n, z in pts]
    if angle and pts:
        cn, cz = centre(pts)
        c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
        pts = [(cn + (n - cn) * c - (z - cz) * s, cz + (n - cn) * s + (z - cz) * c)
               for n, z in pts]
    return [(n + dn, z + dz) for n, z in pts]


# -- boolean operations ------------------------------------------------------

def _face(loop):
    import FreeCAD
    import Part
    vs = [FreeCAD.Vector(n, z, 0.0) for n, z in loop]
    return Part.Face(Part.makePolygon(vs + [vs[0]]))


def _region(outer, holes):
    face = _face(outer)
    for h in holes:
        face = face.cut(_face(h))
    return face


def _loop(wire, order):
    """Vertices of a wire, counter-clockwise, starting at the vertex that was
    drawn first - the same start at every station, so lofts do not twist."""
    pts = [(v.Point.x, v.Point.y) for v in wire.OrderedVertexes]
    if AS.polygon_area(pts) < 0:
        pts.reverse()

    def key(i):
        n, z = pts[i]
        return (order.get((round(n, 6), round(z, 6)), len(order)), round(n + 1e-3 * z, 6))
    k = min(range(len(pts)), key=key)
    return pts[k:] + pts[:k]


def combine(op, base, tools):
    """[(outer, holes)] of `op` applied to regions given the same way."""
    if op not in OPS:
        raise SketchError("unknown operation '%s'" % op)
    order = {}
    for outer, holes in base + tools:
        for loop in [outer] + holes:
            for n, z in loop:
                order.setdefault((round(n, 6), round(z, 6)), len(order))
    shape = _region(*base[0])
    for r in base[1:]:
        shape = shape.fuse(_region(*r))
    for r in tools:
        other = _region(*r)
        if op == "subtract":
            shape = shape.cut(other)
        elif op == "union":
            shape = shape.fuse(other)
        elif op == "intersect":
            shape = shape.common(other)
        else:
            shape = shape.fuse(other).cut(shape.common(other))
    try:
        shape = shape.removeSplitter()
    except Exception:
        pass
    out = []
    for face in shape.Faces:
        if face.Area < 1e-9:
            continue
        outer = face.OuterWire
        holes = [_loop(w, order) for w in face.Wires if not w.isSame(outer)]
        holes.sort(key=centre)
        out.append((_loop(outer, order), holes))
    out.sort(key=lambda r: centre(r[0]))
    return out


# -- the result --------------------------------------------------------------

def shapes(sk, env=None, overrides=None, targets=None, solution=None):
    """(solution, [{"name", "kind", "fill", "desc", "points", "point_names",
    "holes"}], {point name: (n, z)}) - what the drawing makes."""
    sol = solution or solve(sk, env, overrides, targets)
    regions, names_of = {}, {}
    for fig in sk["figures"]:
        pts, names = outline(sk, fig, sol.pos, sol.radii.get(fig["name"]))
        regions[fig["name"]] = [(placed(fig, pts, env), [])]
        names_of[fig["name"]] = names
    consumed, changed = set(), set()
    for b in sk["booleans"]:
        target = figure(sk, b["target"])
        tools = []
        for t in b["tools"]:
            tool = figure(sk, t)
            if not _closed(tool) or not _closed(target):
                raise SketchError("only closed figures can be combined")
            tools += regions[t]
            consumed.add(t)
        if regions[b["target"]] and tools:
            regions[b["target"]] = combine(b["op"], regions[b["target"]], tools)
            changed.add(b["target"])
    out = []
    for fig in sk["figures"]:
        name = fig["name"]
        if name in consumed:
            continue
        kind = prop(fig, "kind") if _closed(fig) else "Surface"
        for k, (outer, holes) in enumerate(regions[name]):
            out.append({"name": name if not k else "%s_%d" % (name, k + 1), "figure": name,
                        "kind": kind, "fill": prop(fig, "fill"), "desc": prop(fig, "desc"),
                        "build": bool(prop(fig, "build")), "points": outer,
                        "point_names": [] if name in changed else names_of[name],
                        "holes": holes if kind != "Surface" else []})
    named = {p["name"]: sol.pos[pid] for pid, p in sk["points"].items() if p.get("name")}
    return sol, out, named


def _closed(fig):
    return fig["type"] == "circle" or bool(fig.get("closed", True))


# -- editing (every operation returns a new sketch) --------------------------

def add_point(sk, n, z, name="", fixed=False):
    """(sketch, id)."""
    s = normalized(sk)
    pid = _free_id(s["points"], "p")
    p = {"n": round(float(n), 6), "z": round(float(z), 6)}
    if name:
        p["name"] = free_name(s, name)
    if fixed:
        p["fixed"] = True
    s["points"][pid] = p
    return s, pid


def add_polygon(sk, ids, closed=True, name="", kind="Solid"):
    """(sketch, figure name) through existing points."""
    s = normalized(sk)
    ids = [i for k, i in enumerate(ids) if not k or i != ids[k - 1]]
    if len(ids) < (3 if closed else 2):
        raise SketchError("a figure needs at least %d points" % (3 if closed else 2))
    for i in ids:
        if i != ORIGIN and i not in s["points"]:
            raise SketchError("no point '%s'" % i)
    fig = {"name": free_name(s, name or ("Body" if closed else "Line")), "type": "polygon",
           "points": ids, "closed": bool(closed), "arcs": {},
           "kind": kind if closed else "Surface"}
    s["figures"].append(fig)
    return s, fig["name"]


def add_circle(sk, center, radius, name="", kind="Solid"):
    s = normalized(sk)
    if radius <= 0:
        raise SketchError("the radius must be over 0")
    fig = {"name": free_name(s, name or "Round"), "type": "circle", "center": center,
           "radius": round(float(radius), 6), "kind": kind}
    s["figures"].append(fig)
    return s, fig["name"]


def set_arc(sk, name, segment, mid=None):
    """Make a segment an arc through `mid` (n, z); None = straight again."""
    s = normalized(sk)
    fig = figure(s, name)
    if fig["type"] != "polygon":
        raise SketchError("only a segment of a polygon can be an arc")
    arcs = fig.setdefault("arcs", {})
    key = str(int(segment))
    if mid is None:
        arcs.pop(key, None)
    elif key in arcs:
        p = s["points"][arcs[key]]
        p["n"], p["z"] = round(mid[0], 6), round(mid[1], 6)
    else:
        s, pid = add_point(s, mid[0], mid[1])
        figure(s, name).setdefault("arcs", {})[key] = pid
    return _prune(s)


def _used_points(s):
    used = set()
    for f in s["figures"]:
        used.update(figure_points(f))
    for c in s["constraints"]:
        used.update(constraint_points(c))
    return used


def _prune(s, candidates=None):
    """Drop unnamed points nothing uses (only among `candidates` if given)."""
    used = _used_points(s)
    for pid in list(s["points"]):
        if pid not in used and not s["points"][pid].get("name") and \
                (candidates is None or pid in candidates):
            del s["points"][pid]
    return s


def _drop_constraints(s):
    """Constraints of points / circles that are gone."""
    circles = {f["name"] for f in s["figures"] if f["type"] == "circle"}

    def alive(c):
        if c.get("circle") is not None and c["circle"] not in circles:
            return False
        if c["type"] == "radius" and len(c["refs"]) == 1:
            return c["refs"][0] in circles
        return all(r == ORIGIN or r in s["points"] for r in c["refs"])
    s["constraints"] = [c for c in s["constraints"] if alive(c)]
    return s


def delete(sk, points=(), figures=(), constraints=()):
    s = normalized(sk)
    s["constraints"] = [c for c in s["constraints"] if c["id"] not in set(constraints)]
    gone = set(figures)
    points = set(points) - {ORIGIN}
    keep = []
    for f in s["figures"]:
        if f["name"] in gone:
            continue
        if f["type"] == "circle":
            if f["center"] not in points:
                keep.append(f)
            continue
        arcs = f.get("arcs") or {}
        ids = f["points"]
        new_arcs, kept = {}, []
        for i, pid in enumerate(ids):
            if pid in points:
                continue
            nxt = ids[(i + 1) % len(ids)]
            if str(i) in arcs and nxt not in points and arcs[str(i)] not in points:
                new_arcs[str(len(kept))] = arcs[str(i)]
            kept.append(pid)
        if len(kept) < 2:
            continue
        f["points"], f["arcs"] = kept, new_arcs
        if len(kept) < 3:
            f["closed"], f["kind"] = False, "Surface"
        keep.append(f)
    s["figures"] = keep
    names = {f["name"] for f in keep}
    ops = []
    for b in s["booleans"]:
        tools = [t for t in b["tools"] if t in names]
        if b["target"] in names and tools:
            ops.append(dict(b, tools=tools))
    s["booleans"] = ops
    for pid in points:
        s["points"].pop(pid, None)
    _drop_constraints(s)
    for f in s["figures"]:          # arc middles that were deleted or lost
        if f["type"] == "polygon":
            f["arcs"] = {k: v for k, v in (f.get("arcs") or {}).items() if v in s["points"]}
    _prune(s)
    return _drop_constraints(s)


def merge_points(sk, keep, other):
    """Make two points one (coincidence)."""
    s = normalized(sk)
    if other == ORIGIN:
        keep, other = other, keep
    if keep == other or other not in s["points"]:
        raise SketchError("choose two different points")
    swap = {other: keep}
    for f in s["figures"]:
        if f["type"] == "circle":
            f["center"] = swap.get(f["center"], f["center"])
            continue
        ids = [swap.get(i, i) for i in f["points"]]
        if len(set(ids)) != len(ids):
            raise SketchError("%s would pass twice through one point" % f["name"])
        f["points"] = ids
        f["arcs"] = {k: swap.get(v, v) for k, v in (f.get("arcs") or {}).items()}
    for c in s["constraints"]:
        if not (c["type"] == "radius" and len(c["refs"]) == 1):
            c["refs"] = [swap.get(r, r) for r in c["refs"]]
    s["constraints"] = [c for c in s["constraints"] if len(c["refs"]) < 2
                        or c["type"] not in ("horizontal", "vertical", "distance", "dist_n",
                                             "dist_z", "angle", "slope", "symmetric")
                        or c["refs"][0] != c["refs"][1]]
    old = s["points"].pop(other)
    if keep != ORIGIN and old.get("name") and not s["points"][keep].get("name"):
        s["points"][keep]["name"] = old["name"]
    return s


def apply_solution(sk, sol):
    s = normalized(sk)
    for pid, (n, z) in sol.pos.items():
        if pid in s["points"]:
            s["points"][pid]["n"], s["points"][pid]["z"] = round(n, 6), round(z, 6)
    for f in s["figures"]:
        if f["type"] == "circle" and f["name"] in sol.radii:
            f["radius"] = round(sol.radii[f["name"]], 6)
    return s


def current_value(sk, ctype, refs):
    """The measure the drawing has now - the start value of a new dimension."""
    def P(pid):
        return point_xy(sk, pid)
    if ctype == "radius":
        if len(refs) == 1:
            return round(figure(sk, refs[0])["radius"], 3)
        c = circle_through(P(refs[0]), P(refs[1]), P(refs[2]))
        return round(c[2], 3) if c else 1.0
    a, b = P(refs[0]), P(refs[1])
    dn, dz = b[0] - a[0], b[1] - a[1]
    if ctype == "distance":
        return round(math.hypot(dn, dz), 3)
    if ctype == "dist_n":
        return round(dn, 3)
    if ctype == "dist_z":
        return round(dz, 3)
    if ctype == "angle":
        return round(math.degrees(math.atan2(dz, dn)), 3)
    if ctype == "slope":
        return round(dz / dn, 4) if abs(dn) > 1e-9 else 0.0
    return 0.0


def _ref_count_ok(con):
    count = len(con["refs"])
    if con["type"] == "tangent":
        return count == (2 if con.get("circle") is not None else 5)
    want = CONSTRAINTS[con["type"]][0]
    return count == want if want is not None else count in (1, 3)


def add_constraint(sk, ctype, refs, value=None, name="", env=None, targets=None, circle=None):
    """(sketch moved to meet it, id). A constraint that contradicts the ones
    already there is refused."""
    s = normalized(sk)
    if ctype not in CONSTRAINTS:
        raise SketchError("unknown constraint '%s'" % ctype)
    has_value = CONSTRAINTS[ctype][1]
    refs = list(refs)
    cid = _free_id({c["id"] for c in s["constraints"]}, "c")
    con = {"id": cid, "type": ctype, "refs": refs}
    if circle is not None:
        con["circle"] = circle
    if not _ref_count_ok(con):
        raise SketchError("%s: wrong number of points" % ctype)
    if has_value:
        con["value"] = current_value(s, ctype, refs) if value is None else value
    if name:
        con["name"] = name
    s["constraints"].append(con)
    sol = solve(s, env, targets=targets)
    if sol.bad:
        raise SketchError("it contradicts the constraints already set")
    return apply_solution(s, sol), cid


def set_value(sk, cid, value, name=None, env=None, targets=None):
    s = normalized(sk)
    con = next((c for c in s["constraints"] if c["id"] == cid), None)
    if con is None:
        raise SketchError("no constraint '%s'" % cid)
    con["value"] = value
    if name is not None:
        if name:
            con["name"] = name
        else:
            con.pop("name", None)
    sol = solve(s, env, targets=targets)
    if sol.bad:
        raise SketchError("with this value the constraints contradict each other")
    return apply_solution(s, sol)


def move_points(sk, moves, env=None, targets=None):
    """Drag points to {id: (n, z)}; the constraints keep holding."""
    s = normalized(sk)
    moves = {k: v for k, v in moves.items()
             if k in s["points"] and not s["points"][k].get("fixed")}
    if not moves:
        return s
    return apply_solution(s, solve(s, env, targets=targets, drag=moves))


def set_point(sk, pid, n=None, z=None, name=None, fixed=None, env=None, targets=None):
    s = normalized(sk)
    p = s["points"].get(pid)
    if p is None:
        raise SketchError("no point '%s'" % pid)
    if name is not None and name != p.get("name", ""):
        p.pop("name", None)
        if name:
            p["name"] = free_name(s, name)
    if fixed is not None:
        p.pop("fixed", None)
    if n is not None or z is not None:
        at = (p["n"] if n is None else float(n), p["z"] if z is None else float(z))
        was_fixed = bool(p.get("fixed"))
        p["n"], p["z"] = float(at[0]), float(at[1])
        if not was_fixed:       # typed values of a free point obey the constraints
            s = move_points(s, {pid: at}, env, targets)
            p = s["points"][pid]
    if fixed:
        p["fixed"] = True
    return s


def set_figure(sk, name, key, value):
    s = normalized(sk)
    fig = figure(s, name)
    if key == "name":
        new = str(value).strip()
        if not new or new == name:
            return s
        if new in figure_names(s) or new in point_names(s):
            raise SketchError("the name '%s' is taken" % new)
        fig["name"] = new
        for b in s["booleans"]:
            b["target"] = new if b["target"] == name else b["target"]
            b["tools"] = [new if t == name else t for t in b["tools"]]
        for c in s["constraints"]:
            if c["type"] == "radius" and c["refs"] == [name]:
                c["refs"] = [new]
            if c.get("circle") == name:
                c["circle"] = new
        return s
    if key == "kind" and value not in KINDS:
        raise SketchError("unknown kind '%s'" % value)
    if key in ("dn", "dz", "angle"):
        value = str(value).strip() or "0"
    if key == "radius":
        value = float(value)
        if value <= 0:
            raise SketchError("the radius must be over 0")
        if any(c["type"] == "radius" and c["refs"] == [name] for c in s["constraints"]):
            raise SketchError("the radius has a dimension: change the dimension")
    fig[key] = value
    return s


def transform(sk, figures=(), points=(), dn=0.0, dz=0.0, angle=0.0, mirror=False,
              about=None):
    """Move / rotate / mirror drawn geometry (turns go about `about`, else the
    centre of what moves). A quarter turn swaps horizontal and vertical;
    constraints the change still breaks are dropped: (sketch, dropped count)."""
    s = normalized(sk)
    ids = set(points)
    for name in figures:
        ids.update(figure_points(figure(s, name)))
    ids &= set(s["points"])
    if not ids:
        raise SketchError("nothing is selected")
    cn, cz = about if about is not None else \
        centre([(s["points"][i]["n"], s["points"][i]["z"]) for i in ids])
    if abs(angle % 180.0 - 90.0) < 1e-9:
        swap = {"horizontal": "vertical", "vertical": "horizontal"}
        for con in s["constraints"]:
            if con["type"] in swap and set(con["refs"]) <= ids:
                con["type"] = swap[con["type"]]
    c, sn = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    for i in ids:
        p = s["points"][i]
        n, z = p["n"] - cn, p["z"] - cz
        if mirror:
            n = -n
        n, z = n * c - z * sn, n * sn + z * c
        p["n"], p["z"] = round(cn + n + dn, 6), round(cz + z + dz, 6)
    dropped = 0
    if angle or mirror or dn or dz:
        keep = []
        for con in s["constraints"]:
            value = _safe_value(con)
            broken = False
            if value is not False and ids & set(constraint_points(con)):
                radii = {f["name"]: f.get("radius", 0.0) for f in s["figures"]}
                res = _residuals(con, value, lambda q: point_xy(s, q), radii, {}, _centres(s))
                broken = any(abs(x) > 1e-4 for x in res)
            if broken:
                dropped += 1
            else:
                keep.append(con)
        s["constraints"] = keep
    return s, dropped


def _safe_value(con):
    """The value of a plain number; False for an expression (kept: the solver
    will bring the geometry back to it)."""
    if not CONSTRAINTS.get(con["type"], (0, False))[1] or con["type"] == "on_target":
        return None
    try:
        return float(con.get("value", 0.0))
    except (TypeError, ValueError):
        return False


def duplicate(sk, names, dn=0.5, dz=0.5):
    """(sketch, new figure names): copies of figures with their own points."""
    s = normalized(sk)
    made = []
    for name in names:
        fig = copy.deepcopy(figure(s, name))
        swap = {}
        for pid in figure_points(fig):
            if pid not in swap:
                x, z = point_xy(s, pid)
                s, swap[pid] = add_point(s, x + dn, z + dz)
        if fig["type"] == "circle":
            fig["center"] = swap[fig["center"]]
        else:
            fig["points"] = [swap[i] for i in fig["points"]]
            fig["arcs"] = {k: swap[v] for k, v in (fig.get("arcs") or {}).items()}
        fig["name"] = free_name(s, name)
        s["figures"].append(fig)
        made.append(fig["name"])
    return s, made


def add_boolean(sk, op, target, tools):
    s = normalized(sk)
    if op not in OPS:
        raise SketchError("unknown operation '%s'" % op)
    tools = [t for t in tools if t != target]
    if not tools:
        raise SketchError("choose two or more closed figures")
    used = {t for b in s["booleans"] for t in b["tools"]}
    for name in [target] + tools:
        if not _closed(figure(s, name)):
            raise SketchError("only closed figures can be combined")
        if name in used:
            raise SketchError("%s is already a part of another figure" % name)
    s["booleans"].append({"op": op, "target": target, "tools": tools})
    return s


def remove_boolean(sk, index):
    s = normalized(sk)
    if 0 <= index < len(s["booleans"]):
        del s["booleans"][index]
    return s


# -- the drawing as Python text ----------------------------------------------
# The text is DATA: it is read with the parser only, nothing is ever executed,
# so a template from somebody else cannot run code through it.

def to_python(sk, unit="metres"):
    s = normalized(sk)
    lines = ["# the drawing of the section: s = sketch (n to the right, z up, %s)" % unit]

    def call(fn, args, kw):
        parts = [repr(a) for a in args] + ["%s=%r" % (k, v) for k, v in kw]
        lines.append("s.%s(%s)" % (fn, ", ".join(parts)))
    for pid, p in s["points"].items():
        call("point", [pid, p["n"], p["z"]], [(k, p[k]) for k in ("name", "fixed") if p.get(k)])
    for f in s["figures"]:
        extra = [(k, f[k]) for k in FIGURE_DEFAULTS if k in f and f[k] != FIGURE_DEFAULTS[k]]
        if f["type"] == "circle":
            call("circle", [f["name"], f["center"], f["radius"]], extra)
        else:
            if f.get("arcs"):
                extra.append(("arcs", f["arcs"]))
            call("polygon", [f["name"], f["points"]], [("closed", bool(f.get("closed", True)))] + extra)
    for c in s["constraints"]:
        call("constraint", [c["type"], c["refs"]],
             [(k, c[k]) for k in ("value", "name", "circle") if k in c])
    for b in s["booleans"]:
        call("boolean", [b["op"], b["target"], b["tools"]], [])
    return "\n".join(lines) + "\n"


def from_python(text):
    if len(text) > 200000:
        raise SketchError("the text is too long")
    try:
        tree = ast.parse(text)
    except SyntaxError as e:
        raise SketchError("line %s: %s" % (e.lineno, e.msg))
    sk = empty()
    for node in tree.body:
        call = node.value if isinstance(node, ast.Expr) else None
        ok = isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) \
            and isinstance(call.func.value, ast.Name) and call.func.value.id == "s"
        if not ok:
            raise SketchError("line %d: only s.point / s.polygon / s.circle / s.constraint / "
                              "s.boolean calls with plain values" % node.lineno)
        try:
            args = [ast.literal_eval(a) for a in call.args]
            kw = {k.arg: ast.literal_eval(k.value) for k in call.keywords}
            _read_call(sk, call.func.attr, args, kw)
        except SketchError as e:
            raise SketchError("line %d: %s" % (node.lineno, e))
        except (ValueError, TypeError, KeyError, IndexError, SyntaxError):
            raise SketchError("line %d: wrong arguments of s.%s" % (node.lineno, call.func.attr))
    _check(sk)
    return sk


def _read_call(sk, fn, args, kw):
    if fn == "point":
        pid, n, z = args
        p = {"n": float(n), "z": float(z)}
        if kw.get("name"):
            p["name"] = str(kw["name"])
        if kw.get("fixed"):
            p["fixed"] = True
        sk["points"][str(pid)] = p
    elif fn in ("polygon", "circle"):
        if fn == "circle":
            name, center, radius = args
            fig = {"name": str(name), "type": "circle", "center": str(center),
                   "radius": float(radius)}
        else:
            name, ids = args
            fig = {"name": str(name), "type": "polygon", "points": [str(i) for i in ids],
                   "closed": bool(kw.pop("closed", True)),
                   "arcs": {str(int(k)): str(v) for k, v in (kw.pop("arcs", None) or {}).items()}}
        for k, v in kw.items():
            if k not in FIGURE_DEFAULTS:
                raise SketchError("unknown setting '%s'" % k)
            fig[k] = v
        sk["figures"].append(fig)
    elif fn == "constraint":
        ctype, refs = args
        if ctype not in CONSTRAINTS:
            raise SketchError("unknown constraint '%s'" % ctype)
        con = {"id": "c%d" % (len(sk["constraints"]) + 1), "type": ctype,
               "refs": [str(r) for r in refs]}
        if "circle" in kw:
            con["circle"] = str(kw["circle"])
        if not _ref_count_ok(con):
            raise SketchError("wrong number of references for %s" % ctype)
        for k in ("value", "name"):
            if k in kw:
                con[k] = kw[k]
        sk["constraints"].append(con)
    elif fn == "boolean":
        op, target, tools = args
        if op not in OPS:
            raise SketchError("unknown operation '%s'" % op)
        sk["booleans"].append({"op": op, "target": str(target), "tools": [str(t) for t in tools]})
    else:
        raise SketchError("unknown call s.%s" % fn)


def _check(sk):
    names = figure_names(sk) + point_names(sk)
    if len(set(names)) != len(names):
        raise SketchError("figure and point names must be different")
    known = set(sk["points"]) | {ORIGIN}
    for f in sk["figures"]:
        if prop(f, "kind") not in KINDS:
            raise SketchError("%s: unknown kind" % f["name"])
        for pid in figure_points(f):
            if pid not in known:
                raise SketchError("%s: no point '%s'" % (f["name"], pid))
    circles = {f["name"] for f in sk["figures"] if f["type"] == "circle"}
    for c in sk["constraints"]:
        if c.get("circle") is not None and c["circle"] not in circles:
            raise SketchError("%s: no circle '%s'" % (c["type"], c["circle"]))
        if c["type"] == "radius" and len(c["refs"]) == 1:
            if c["refs"][0] not in circles:
                raise SketchError("radius: no circle '%s'" % c["refs"][0])
        elif not set(c["refs"]) <= known:
            raise SketchError("%s: unknown point" % c["type"])
    for b in sk["booleans"]:
        for name in [b["target"]] + b["tools"]:
            if name not in figure_names(sk):
                raise SketchError("boolean: no figure '%s'" % name)


def signature(sk):
    return json.dumps(sk, sort_keys=True)
