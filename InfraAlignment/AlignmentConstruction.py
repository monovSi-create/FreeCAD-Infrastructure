# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraAlignment/AlignmentConstruction.py
#
# Pure 2D geometry for interactive alignment construction in the Plan view.
# Imports nothing from FreeCAD / Qt, so it is testable anywhere.
#
# Data model reminder: an alignment is a list of PI points plus CurveParams
# {pi_index: {"type": "Arc", "radius": R}}. An arc is therefore stored as
#   ... start, PI, end ...    with a curve of radius R at the PI,
# where PI is the intersection of the two tangents. Every function here
# produces such an "arc info" dict, and append_arc() turns it into points.
#
# Points are (x, y) tuples, directions are unit (x, y) tuples.
#
# arc info dict:
#   start, end    - arc end points
#   pi            - tangent intersection (vertex of the angle)
#   radius, delta - radius (m) and deflection angle (rad, 0 < delta < pi)
#   tl            - tangent length  R * tan(delta / 2)
#   direction     - "left" (CCW) | "right" (CW)
#   t_in, t_out   - unit tangent at start / at end

import math

# Largest deflection a single PI vertex can represent (tangents must meet)
MAX_DELTA = math.radians(170.0)
# End point must lie in front of the start tangent (cos of the angle to it)
MIN_FORWARD_COS = 0.05
_EPS = 1e-9


# -------------------------------------------------------------------------
#  Small vector helpers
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


def _len(a):
    return math.hypot(a[0], a[1])


def _unit(a):
    n = _len(a)
    if n < _EPS:
        return None
    return (a[0] / n, a[1] / n)


def _normal(t, direction):
    """Unit normal pointing to the centre side of a turn."""
    if direction == "left":
        return (-t[1], t[0])
    return (t[1], -t[0])


def last_segment_direction(points):
    """Unit direction of the last polyline segment, or None."""
    if len(points) < 2:
        return None
    return _unit(_sub(tuple(points[-1][:2]), tuple(points[-2][:2])))


# -------------------------------------------------------------------------
#  Arc constructions
# -------------------------------------------------------------------------

def _make_info(start, end, pi, radius, delta, direction, t_in):
    t_out = _unit(_sub(end, pi))
    if t_out is None:
        return None
    return {
        "start": start, "end": end, "pi": pi,
        "radius": radius, "delta": delta,
        "tl": radius * math.tan(delta / 2.0),
        "direction": direction,
        "t_in": t_in, "t_out": t_out,
    }


def tangent_arc(p0, t, p1):
    """
    Arc that starts at p0 tangent to unit direction t and ends at p1.

    Returns an arc info dict, "straight" if p1 lies on the tangent line
    (no arc needed), or None if p1 is not in front of the start tangent
    or the arc would turn too far for one PI vertex.
    """
    c = _sub(p1, p0)
    chord = _len(c)
    if chord < 1e-6:
        return None
    cos_a = _dot(t, c) / chord
    sin_a = _cross(t, c) / chord
    if cos_a <= MIN_FORWARD_COS:
        return None
    if abs(sin_a) < 1e-7:
        return "straight"
    theta = abs(math.atan2(sin_a, cos_a))
    delta = 2.0 * theta
    if delta > MAX_DELTA:
        return None
    direction = "left" if sin_a > 0 else "right"
    radius = chord / (2.0 * math.sin(theta))
    tl = radius * math.tan(theta)
    pi = _add(p0, _mul(t, tl))
    return _make_info(p0, p1, pi, radius, delta, direction, t)


def tangent_arc_fixed_radius(p0, t, radius, cursor):
    """
    Tangent arc of a given radius that starts at p0 along t.
    The cursor chooses the turn side and how far the arc goes: the end is
    the point of the circle seen from the centre in the cursor direction.
    Returns an arc info dict (or None / "straight").
    """
    if radius < 0.1:
        return None
    side = _cross(t, _sub(cursor, p0))
    if abs(side) < 1e-9:
        return "straight"
    direction = "left" if side > 0 else "right"
    centre = _add(p0, _mul(_normal(t, direction), radius))
    v = _sub(cursor, centre)
    if _len(v) < _EPS:
        return None
    a0 = math.atan2(p0[1] - centre[1], p0[0] - centre[0])
    a1 = math.atan2(v[1], v[0])
    sweep = (a1 - a0) % (2 * math.pi) if direction == "left" \
        else (a0 - a1) % (2 * math.pi)
    if sweep < 1e-4:
        return None
    sweep = min(sweep, MAX_DELTA - 1e-3)
    ang = a0 + sweep if direction == "left" else a0 - sweep
    end = (centre[0] + radius * math.cos(ang),
           centre[1] + radius * math.sin(ang))
    return tangent_arc(p0, t, end)


def three_point_arc(a, m, b):
    """
    Arc through start a, a point m on the arc, and end b.
    Returns an arc info dict, or None if the points are collinear or the
    arc turns too far for one PI vertex.
    """
    d = 2.0 * (a[0] * (m[1] - b[1]) + m[0] * (b[1] - a[1])
               + b[0] * (a[1] - m[1]))
    if abs(d) < 1e-9:
        return None
    a2 = a[0] ** 2 + a[1] ** 2
    m2 = m[0] ** 2 + m[1] ** 2
    b2 = b[0] ** 2 + b[1] ** 2
    cx = (a2 * (m[1] - b[1]) + m2 * (b[1] - a[1]) + b2 * (a[1] - m[1])) / d
    cy = (a2 * (b[0] - m[0]) + m2 * (a[0] - b[0]) + b2 * (m[0] - a[0])) / d
    centre = (cx, cy)
    radius = _len(_sub(a, centre))
    if radius < 0.1:
        return None

    direction = "left" if _cross(_sub(m, a), _sub(b, m)) > 0 else "right"
    ang_a = math.atan2(a[1] - cy, a[0] - cx)
    ang_b = math.atan2(b[1] - cy, b[0] - cx)
    delta = (ang_b - ang_a) % (2 * math.pi) if direction == "left" \
        else (ang_a - ang_b) % (2 * math.pi)
    if delta < 1e-4 or delta > MAX_DELTA:
        return None

    ra = _sub(a, centre)
    t_in = _unit((-ra[1], ra[0]) if direction == "left" else (ra[1], -ra[0]))
    tl = radius * math.tan(delta / 2.0)
    pi = _add(a, _mul(t_in, tl))
    return _make_info(a, b, pi, radius, delta, direction, t_in)


# -------------------------------------------------------------------------
#  Sampling / constraints
# -------------------------------------------------------------------------

def arc_polyline(info, steps=None):
    """Points (x, y) along the arc of `info`, from start to end."""
    r = info["radius"]
    delta = info["delta"]
    centre = _add(info["start"], _mul(_normal(info["t_in"], info["direction"]), r))
    a0 = math.atan2(info["start"][1] - centre[1], info["start"][0] - centre[0])
    if steps is None:
        steps = max(8, int(math.degrees(delta)))
    sign = 1.0 if info["direction"] == "left" else -1.0
    pts = []
    for k in range(steps + 1):
        ang = a0 + sign * delta * k / steps
        pts.append((centre[0] + r * math.cos(ang), centre[1] + r * math.sin(ang)))
    return pts


def project_on_ray(p0, t, cursor, min_dist=0.01):
    """Cursor projected on the ray p0 + t*s; None if it is behind p0."""
    s = _dot(_sub(cursor, p0), t)
    if s < min_dist:
        return None
    return _add(p0, _mul(t, s))


def arc_midpoint(info):
    """Point in the middle of the arc (position of the radius handle)."""
    pts = arc_polyline(info, steps=2)
    return pts[1]


def radius_from_handle(pi, centre, delta, cursor, tl_max=None):
    """
    Radius that puts the arc midpoint under the cursor.

    The arc midpoint lies on the line PI -> centre at distance
    R * (1/cos(delta/2) - 1) from the PI, so dragging the handle TOWARD the
    centre (into the arc) enlarges the radius, dragging it AWAY from the
    centre (out of the arc, toward the PI) shrinks it.

    tl_max limits the tangent length (room left in the adjacent segments).
    Returns the radius in metres (never below 0.1).
    """
    u = _unit(_sub(centre, pi))
    if u is None:
        return None
    d = _dot(_sub(cursor, pi), u)
    k = 1.0 / math.cos(delta / 2.0) - 1.0
    if k < 1e-9:
        return None
    radius = max(d, 0.0) / k
    tan_half = math.tan(delta / 2.0)
    if tl_max is not None and radius * tan_half > tl_max:
        radius = tl_max / tan_half
    return max(radius, 0.1)


# -------------------------------------------------------------------------
#  Turning an arc into PI points
# -------------------------------------------------------------------------

def append_arc(points, curves, info):
    """
    Append `info` to a PI list.

    points - list of (x, y, z); the arc starts at points[-1].
    curves - CurveParams dict (copied, not modified in place).
    Returns (new_points, new_curves): PI and end point are appended and the
    PI (index len(points)) gets an Arc curve of info["radius"].
    """
    z = points[-1][2] if len(points[-1]) > 2 else 0.0
    pts = [tuple(p) for p in points]
    pi_index = len(pts)
    pts.append((info["pi"][0], info["pi"][1], z))
    pts.append((info["end"][0], info["end"][1], z))
    new_curves = dict(curves)
    new_curves[str(pi_index)] = {"type": "Arc", "radius": info["radius"]}
    return pts, new_curves
