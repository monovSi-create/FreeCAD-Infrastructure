# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraAlignment/SpiralGeometry.py
#
# Pure 2D geometry of a curve made of an optional entry clothoid, a circular
# arc and an optional exit clothoid ("spiral - arc - spiral") at a PI vertex.
# Imports nothing from FreeCAD / Qt, so it is testable anywhere.
#
# Model (matches CurveParams in AlignmentElements):
#   The PI vertex, the two tangent directions and the arc radius R are fixed.
#   A transition of length L1 (entry) and/or L2 (exit) is inserted; the arc is
#   then shorter and the whole curve starts/ends further from the PI:
#       TS --clothoid L1--> SC --arc--> CS --clothoid L2--> ST
#   TS and ST lie on the incoming / outgoing tangent lines.
#
# Conventions: points are (x, y), directions are unit (x, y). Angles are math
# angles (atan2). "left" turn = CCW = sigma +1, "right" = CW = sigma -1.
#
# A clothoid has curvature growing linearly with the length from 0 to 1/R, so
# its heading change is L / (2R). The position along it has no closed form;
# it is integrated numerically (Simpson), which is exact to ~1e-12 for the
# short, smooth spirals used here.

import math

# A spiral pair may use at most this share of the total deflection; the rest
# stays a circular arc (keeps the arc from degenerating to zero length).
MAX_SPIRAL_SHARE = 0.9
_FIT_EPS = 1e-9


# -------------------------------------------------------------------------
#  Vector helpers
# -------------------------------------------------------------------------

def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1])


def _add(a, b):
    return (a[0] + b[0], a[1] + b[1])


def _mul(a, k):
    return (a[0] * k, a[1] * k)


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1]


def _cross(a, b):
    return a[0] * b[1] - a[1] * b[0]


def _unit(a):
    n = math.hypot(a[0], a[1])
    if n < 1e-12:
        return None
    return (a[0] / n, a[1] / n)


# -------------------------------------------------------------------------
#  Elementary integrals
# -------------------------------------------------------------------------

def heading_at(h0, sigma, k0, k1, length, s):
    """Heading after arc length s on a curve whose curvature goes k0 -> k1."""
    if length <= 0:
        return h0
    return h0 + sigma * (k0 * s + (k1 - k0) * s * s / (2.0 * length))


def spiral_displacement(h0, sigma, k0, k1, length, upto=None, steps=32):
    """
    Displacement (dx, dy) along a linear-curvature curve of total `length`
    (curvature k0 -> k1), starting with heading h0, integrated over the first
    `upto` metres (default: the whole length). Simpson rule, `steps` even.
    """
    if length <= 0:
        return (0.0, 0.0)
    end = length if upto is None else max(0.0, min(upto, length))
    if end <= 0:
        return (0.0, 0.0)
    steps = max(2, steps + (steps % 2))
    h = end / steps
    sx = sy = 0.0
    for i in range(steps + 1):
        ang = heading_at(h0, sigma, k0, k1, length, i * h)
        w = 1 if i in (0, steps) else (4 if i % 2 else 2)
        sx += w * math.cos(ang)
        sy += w * math.sin(ang)
    return (sx * h / 3.0, sy * h / 3.0)


def arc_displacement(h_start, sigma, radius, sweep, upto_sweep=None):
    """
    Displacement along a circular arc of central angle `sweep`, starting with
    heading h_start (only the first `upto_sweep` radians if given).
    """
    a = sweep if upto_sweep is None else upto_sweep
    a1 = h_start - sigma * math.pi / 2.0
    a2 = a1 + sigma * a
    return (radius * (math.cos(a2) - math.cos(a1)),
            radius * (math.sin(a2) - math.sin(a1)))


# -------------------------------------------------------------------------
#  Spiral - arc - spiral
# -------------------------------------------------------------------------

def deflection(t_in, t_out):
    """Deflection angle (0..pi) and turn sign (+1 left, -1 right)."""
    cr = _cross(t_in, t_out)
    delta = math.atan2(abs(cr), _dot(t_in, t_out))
    return delta, (1.0 if cr > 0 else -1.0)


def spiral_arc_spiral(pi, t_in, t_out, radius, l_in, l_out):
    """
    Geometry of the curve at `pi` for radius `radius` and transition lengths
    l_in / l_out (0 = none). Returns a dict or None if it cannot exist
    (zero deflection, or the transitions use up the whole deflection).

    Keys: ts, sc, cs, st (points), ts1, ts2 (distance PI->TS and PI->ST),
    theta_in, theta_arc, theta_out (heading changes), sigma, delta, h0,
    radius, l_in, l_out, pi, t_in, t_out.
    """
    if radius <= 0:
        return None
    delta, sigma = deflection(t_in, t_out)
    if delta < 1e-6:
        return None
    th1 = l_in / (2.0 * radius)
    th2 = l_out / (2.0 * radius)
    thc = delta - th1 - th2
    if thc <= 1e-9:
        return None

    k = 1.0 / radius
    h0 = math.atan2(t_in[1], t_in[0])
    d1 = spiral_displacement(h0, sigma, 0.0, k, l_in)
    h1 = h0 + sigma * th1
    da = arc_displacement(h1, sigma, radius, thc)
    h2 = h1 + sigma * thc
    d2 = spiral_displacement(h2, sigma, k, 0.0, l_out)

    v = _add(_add(d1, da), d2)           # TS -> ST
    det = _cross(t_in, t_out)
    ts1 = _cross(v, t_out) / det         # v = ts1 * t_in + ts2 * t_out
    ts2 = _cross(t_in, v) / det

    ts = _sub(pi, _mul(t_in, ts1))
    sc = _add(ts, d1)
    cs = _add(sc, da)
    st = _add(cs, d2)
    return {
        "pi": pi, "t_in": t_in, "t_out": t_out,
        "radius": radius, "l_in": l_in, "l_out": l_out,
        "delta": delta, "sigma": sigma, "h0": h0,
        "theta_in": th1, "theta_arc": thc, "theta_out": th2,
        "ts": ts, "sc": sc, "cs": cs, "st": st,
        "ts1": ts1, "ts2": ts2,
    }


def _fits(geom, room_in, room_out):
    return (geom is not None
            and geom["ts1"] <= room_in + _FIT_EPS
            and geom["ts2"] <= room_out + _FIT_EPS)


def fit_spirals(pi, t_in, t_out, radius, l_in, l_out, room_in, room_out):
    """
    Largest curve not exceeding what was asked that fits the neighbouring
    straights (room_in / room_out = distance from the PI to the previous /
    next vertex or curve end):
      1. both transitions are scaled down together if they would use more
         than MAX_SPIRAL_SHARE of the deflection,
      2. then scaled down until TS and ST lie inside the room,
      3. if even the plain arc does not fit, the radius is reduced (the same
         rule the arc-only builder always had).
    Returns a spiral_arc_spiral() dict (its radius / l_in / l_out are the
    effective ones) or None for a degenerate corner.
    """
    delta, _ = deflection(t_in, t_out)
    if delta < 1e-6 or radius <= 0:
        return None

    scale = 1.0
    total = l_in + l_out
    if total > 0:
        limit = MAX_SPIRAL_SHARE * delta * 2.0 * radius
        if total > limit:
            scale = limit / total

    def geom(s, r=radius):
        return spiral_arc_spiral(pi, t_in, t_out, r, l_in * s, l_out * s)

    g = geom(scale)
    if _fits(g, room_in, room_out):
        return g

    if _fits(geom(0.0), room_in, room_out):
        lo, hi = 0.0, scale
        for _ in range(60):
            mid = 0.5 * (lo + hi)
            if _fits(geom(mid), room_in, room_out):
                lo = mid
            else:
                hi = mid
        return geom(lo)

    # Even the plain arc is too big: shrink the radius to the room available
    tl = min(room_in, room_out)
    r2 = tl / math.tan(delta / 2.0)
    return spiral_arc_spiral(pi, t_in, t_out, max(r2, 0.1), 0.0, 0.0)


def default_spiral_length(radius):
    """Transition length proposed when a clothoid is first inserted."""
    return max(5.0, radius / 4.0)


def max_spiral_length(pi, t_in, t_out, radius, l_other, side,
                      room_in, room_out):
    """
    Longest transition on `side` ("in" | "out") that still fits, the other
    transition being l_other long.
    """
    delta, _ = deflection(t_in, t_out)
    hi = MAX_SPIRAL_SHARE * delta * 2.0 * radius - l_other
    if hi <= 0:
        return 0.0

    def ok(length):
        a, b = (length, l_other) if side == "in" else (l_other, length)
        return _fits(spiral_arc_spiral(pi, t_in, t_out, radius, a, b),
                     room_in, room_out)

    if ok(hi):
        return hi
    if not ok(0.0):
        return 0.0
    lo = 0.0
    for _ in range(60):
        mid = 0.5 * (lo + hi)
        if ok(mid):
            lo = mid
        else:
            hi = mid
    return lo


def _bisect_target(metric, target, lo, hi):
    """Value in [lo, hi] where a monotone `metric` reaches `target`
    (clamped to the ends when the target is out of range)."""
    m_lo, m_hi = metric(lo), metric(hi)
    if abs(m_hi - m_lo) < 1e-12:
        return lo
    rising = m_hi > m_lo
    if rising:
        if target <= m_lo:
            return lo
        if target >= m_hi:
            return hi
    else:
        if target >= m_lo:
            return lo
        if target <= m_hi:
            return hi
    for _ in range(60):
        mid = 0.5 * (lo + hi)
        if (metric(mid) < target) == rising:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def solve_spiral_length(pi, t_in, t_out, radius, l_in, l_out, side, end,
                        cursor, room_in, room_out):
    """
    Transition length that puts the dragged end of the clothoid under the
    cursor.

    side: "in" (before the arc) or "out" (after it).
    end : "line" - the end on the straight (TS / ST), "arc" - the end on the
          circle (SC / CS).
    Radius, the PI and the other transition stay fixed. The result is capped
    by max_spiral_length(), so the curve always fits.
    """
    l_other = l_out if side == "in" else l_in
    hi = max_spiral_length(pi, t_in, t_out, radius, l_other, side,
                           room_in, room_out)
    if hi <= 0:
        return 0.0

    def geom(length):
        a, b = (length, l_other) if side == "in" else (l_other, length)
        return spiral_arc_spiral(pi, t_in, t_out, radius, a, b)

    if side == "in":
        if end == "line":
            target = _dot(_sub(pi, cursor), t_in)

            def metric(length):
                return geom(length)["ts1"]
        else:
            target = _dot(_sub(cursor, pi), t_in)

            def metric(length):
                return _dot(_sub(geom(length)["sc"], pi), t_in)
    else:
        target = _dot(_sub(cursor, pi), t_out)
        if end == "line":
            def metric(length):
                return geom(length)["ts2"]
        else:
            def metric(length):
                return _dot(_sub(geom(length)["cs"], pi), t_out)

    return _bisect_target(metric, target, 0.0, hi)


def arc_mid(geom):
    """Midpoint of the circular part of a spiral_arc_spiral() result."""
    d = arc_displacement(geom["h0"] + geom["sigma"] * geom["theta_in"],
                         geom["sigma"], geom["radius"], geom["theta_arc"],
                         upto_sweep=geom["theta_arc"] / 2.0)
    return _add(geom["sc"], d)


def radius_for_midpoint(pi, t_in, t_out, l_in, l_out, cursor,
                        room_in, room_out, r_start=None):
    """
    Radius that puts the arc midpoint under the cursor while the transitions
    keep their lengths. The cursor is measured along the bisector PI -> centre.
    Dragging toward the centre enlarges the radius (as for a plain arc).
    """
    delta, _ = deflection(t_in, t_out)
    u = _unit(_sub(t_out, t_in))
    if u is None:
        return None
    target = _dot(_sub(cursor, pi), u)

    total = l_in + l_out
    r_min = 0.1
    if total > 0:
        r_min = max(r_min, total / (2.0 * MAX_SPIRAL_SHARE * delta) * 1.0001)

    def feasible(r):
        return _fits(spiral_arc_spiral(pi, t_in, t_out, r, l_in, l_out),
                     room_in, room_out)

    if not feasible(r_min):
        return None
    hi = max(r_min * 2.0, 1.0)
    while feasible(hi) and hi < 1.0e6:
        hi *= 2.0
    lo = r_min
    if feasible(hi):
        top = hi
    else:
        a, b = lo, hi
        for _ in range(60):
            mid = 0.5 * (a + b)
            if feasible(mid):
                a = mid
            else:
                b = mid
        top = a

    def metric(r):
        g = spiral_arc_spiral(pi, t_in, t_out, r, l_in, l_out)
        return _dot(_sub(arc_mid(g), pi), u)

    return _bisect_target(metric, target, lo, top)


def sample_curve(geom, spiral_steps=12, arc_steps=None):
    """Polyline [(x, y), ...] of the whole curve from TS to ST."""
    sigma = geom["sigma"]
    k = 1.0 / geom["radius"]
    pts = [geom["ts"]]
    if geom["l_in"] > 0:
        for i in range(1, spiral_steps + 1):
            d = spiral_displacement(geom["h0"], sigma, 0.0, k, geom["l_in"],
                                    upto=geom["l_in"] * i / spiral_steps)
            pts.append(_add(geom["ts"], d))
    h1 = geom["h0"] + sigma * geom["theta_in"]
    if arc_steps is None:
        arc_steps = max(8, int(math.degrees(geom["theta_arc"])))
    for i in range(1, arc_steps + 1):
        d = arc_displacement(h1, sigma, geom["radius"], geom["theta_arc"],
                             upto_sweep=geom["theta_arc"] * i / arc_steps)
        pts.append(_add(geom["sc"], d))
    h2 = h1 + sigma * geom["theta_arc"]
    if geom["l_out"] > 0:
        for i in range(1, spiral_steps + 1):
            d = spiral_displacement(h2, sigma, k, 0.0, geom["l_out"],
                                    upto=geom["l_out"] * i / spiral_steps)
            pts.append(_add(geom["cs"], d))
    return pts
