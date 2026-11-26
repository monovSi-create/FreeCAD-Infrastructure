# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraProfile/ProfileEdit.py
#
# Pure editing operations on a profile's PVI list and its curve table
# (no FreeCAD document, no Qt; tested by tests/smoke_vprofile.py).
#
# `points` is a list of (s, z); `curves` the PVICurves dict keyed by PVI index
# as a string. Every function returns NEW values and keeps the curve keys
# attached to the PVI they belong to when points are inserted or deleted.

import copy

from InfraProfile.ProfileGeometry import KIND_FUNCTION, KIND_POLYLINE

CURVE_PARABOLA = "Parabola"
CURVE_ARC = "Arc"
CURVE_TRANSITION = "Transition"      # arc with clothoids on both sides


def _shift(curves, from_idx, delta):
    out = {}
    for k, v in curves.items():
        i = int(k)
        out[str(i + delta if i >= from_idx else i)] = copy.deepcopy(v)
    return out


def insertion_index(points, s, kind, after=None):
    """Where a new point goes. Function: keeps the list sorted by station, a
    point at an existing station goes after it (that makes a vertical jump).
    Polyline: after `after` (the selected PVI) or at the end."""
    if kind == KIND_POLYLINE:
        return len(points) if after is None else min(after + 1, len(points))
    pos = len(points)
    for i, p in enumerate(points):
        if p[0] > s + 1e-9:
            pos = i
            break
    return pos


def insert_pvi(points, curves, kind, s, z, after=None):
    """-> (points, curves, index)"""
    pos = insertion_index(points, s, kind, after)
    pts = list(points)
    pts.insert(pos, (float(s), float(z)))
    return pts, _shift(curves, pos, 1), pos


def delete_pvi(points, curves, idx):
    """-> (points, curves). The curve of the deleted PVI goes with it."""
    pts = list(points)
    pts.pop(idx)
    cur = {k: v for k, v in curves.items() if int(k) != idx}
    return pts, _shift(cur, idx + 1, -1)


def move_bounds(points, idx, kind, s_min=None, s_max=None):
    """Allowed station range for dragging PVI idx. A Function profile keeps
    its order: the PVI may reach, but not pass, a neighbour (reaching it makes
    a vertical jump). A polyline is free."""
    if kind == KIND_POLYLINE:
        return (s_min if s_min is not None else -1e18,
                s_max if s_max is not None else 1e18)
    lo = s_min if s_min is not None else -1e18
    hi = s_max if s_max is not None else 1e18
    if idx > 0:
        lo = max(lo, points[idx - 1][0])
    if idx < len(points) - 1:
        hi = min(hi, points[idx + 1][0])
    return (lo, max(lo, hi))


def set_curve(curves, idx, kind, **params):
    """Put a vertical curve on PVI idx.

    kind Parabola:   length (horizontal extent)
    kind Arc:        radius
    kind Transition: radius, spiral (length of both clothoids)
    """
    cur = copy.deepcopy(curves)
    if kind == CURVE_PARABOLA:
        cur[str(idx)] = {"type": "Parabola", "length": float(params["length"])}
    elif kind == CURVE_ARC:
        cur[str(idx)] = {"type": "Arc", "radius": float(params["radius"])}
    elif kind == CURVE_TRANSITION:
        sp = float(params["spiral"])
        cur[str(idx)] = {"type": "Arc", "radius": float(params["radius"]),
                         "spiral_in": sp, "spiral_out": sp}
    else:
        raise ValueError("unknown curve kind: %s" % kind)
    return cur


def remove_curve(curves, idx):
    cur = copy.deepcopy(curves)
    cur.pop(str(idx), None)
    return cur


def curve_kind(curves, idx):
    c = curves.get(str(idx))
    if not c:
        return None
    if c.get("type") == "Parabola":
        return CURVE_PARABOLA
    if c.get("spiral_in") or c.get("spiral_out"):
        return CURVE_TRANSITION
    return CURVE_ARC


def suggest_curve(points, idx, kind):
    """Sensible default parameters for a curve at PVI idx (dict for set_curve)."""
    if idx <= 0 or idx >= len(points) - 1:
        return None
    a, b, c = points[idx - 1], points[idx], points[idx + 1]
    da, dc = b[0] - a[0], c[0] - b[0]
    if da <= 1e-9 or dc <= 1e-9:
        return None
    g1, g2 = (b[1] - a[1]) / da, (c[1] - b[1]) / dc
    room = min(da, dc)
    if kind == CURVE_PARABOLA:
        return {"length": round(max(10.0, min(room, 100.0 * abs(g2 - g1) * 20.0)), 1)}
    # arc: tangent length ~ a third of the room
    delta = abs(g2 - g1) or 0.01
    radius = round(max(50.0, (room / 3.0) / (delta / 2.0)), 0)
    if kind == CURVE_ARC:
        return {"radius": radius}
    return {"radius": radius, "spiral": round(max(5.0, min(room / 6.0, radius / 4.0)), 1)}


# -------------------------------------------------------------------------
#  Curve handles: the value a cursor position means
# -------------------------------------------------------------------------

import math

from InfraAlignment import AlignmentConstruction as _C


def _grades(points, idx):
    a, b, c = points[idx - 1], points[idx], points[idx + 1]
    da, dc = b[0] - a[0], c[0] - b[0]
    if da <= 1e-9 or dc <= 1e-9:
        return None
    return (b[1] - a[1]) / da, (c[1] - b[1]) / dc, min(da, dc)


def curve_param_from_cursor(points, idx, kind, z_cursor):
    """Dragging the handle at the middle of a curve: the vertical distance of
    the handle from the PVI fixes the curve. Returns {"length": L} for a
    parabola or {"radius": R} for an arc / transition (clamped so the curve
    fits between the neighbouring PVI), or None when the grades do not turn."""
    g = _grades(points, idx)
    if g is None:
        return None
    g1, g2, room = g
    e = abs(z_cursor - points[idx][1])
    if kind == CURVE_PARABOLA:
        dg = abs(g2 - g1)
        if dg < 1e-9:
            return None
        return {"length": round(min(max(8.0 * e / dg, 1.0), room), 3)}
    delta = abs(math.atan(g2) - math.atan(g1))
    if delta < 1e-9:
        return None
    sec = 1.0 / math.cos(delta / 2.0) - 1.0
    r = e / sec if sec > 1e-12 else 1e9
    r = min(max(r, 1.0), room / math.tan(delta / 2.0))
    return {"radius": round(r, 3)}


# -------------------------------------------------------------------------
#  Drawing a curve by a click (tangent to the last grade, like in the plan)
# -------------------------------------------------------------------------

def construct_curve(points, curves, kind, tool, s, z):
    """Add a curve figure that starts at the last PVI tangent to the last
    grade and ends at the clicked point. tool: "arc" | "transition" |
    "parabola". Returns (points, curves) with (s, z) pairs. ValueError with a
    readable message when it cannot be drawn."""
    pts = [(float(p[0]), float(p[1])) for p in points]
    cur = copy.deepcopy(curves)
    if len(pts) < 2:
        raise ValueError("Draw a straight first - a curve starts tangent to the last grade.")
    p0, prev = pts[-1], pts[-2]
    dx, dz = p0[0] - prev[0], p0[1] - prev[1]
    if tool == "parabola":
        if kind != KIND_FUNCTION:
            raise ValueError("A parabola needs a Function profile.")
        if abs(dx) < 1e-9:
            raise ValueError("The last figure is a vertical jump; draw a grade first.")
        x = s - p0[0]
        if x <= 1e-6:
            raise ValueError("Curves are drawn forward from the last point.")
        g1 = dz / dx
        pvi = (p0[0] + x / 2.0, p0[1] + g1 * x / 2.0)
        pts.append(pvi)
        cur[str(len(pts) - 1)] = {"type": "Parabola", "length": round(x, 6)}
        pts.append((float(s), float(z)))
        return pts, cur
    if kind == KIND_FUNCTION and s <= p0[0] + 1e-6:
        raise ValueError("Curves are drawn forward from the last point.")
    n = math.hypot(dx, dz)
    if n < 1e-9:
        raise ValueError("The last segment has no direction.")
    t = (dx / n, dz / n)
    info = _C.tangent_arc(p0, t, (float(s), float(z)))
    if info is None:
        raise ValueError("That point cannot be reached by a curve tangent to the last grade.")
    if info == "straight":
        pts.append((float(s), float(z)))
        return pts, cur
    pi_index = len(pts)
    pts.append((info["pi"][0], info["pi"][1]))
    pts.append((info["end"][0], info["end"][1]))
    entry = {"type": "Arc", "radius": float(info["radius"])}
    if tool == "transition":
        sp = round(max(5.0, min(info["radius"] / 4.0, info["tl"] * 0.8)), 1)
        entry["spiral_in"] = sp
        entry["spiral_out"] = sp
        t_out = info["t_out"]
        pts.append((pts[-1][0] + t_out[0] * sp, pts[-1][1] + t_out[1] * sp))
    cur[str(pi_index)] = entry
    return pts, cur
