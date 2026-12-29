# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraSolids/Layout.py
#
# The LONGITUDINAL LAYOUT of a contour: how it is repeated along the axis
# (precast segments and rings, spans with joints, piers). A contour without a
# layout runs continuously over the whole range. Pure Python (no FreeCAD).
#
#   {"length": L,   length of one piece; 0 = up to the next piece (or, with
#                   step 0, to the end of the range)
#    "step": T,     distance from piece to piece; 0 = a single piece
#    "first": f,    start of the first piece from the start of the range
#                   (negative = the first piece begins before it and is cut)
#    "count": n,    number of pieces; 0 = as many as fit
#    "roll": expr,  rotation of a piece about the axis direction, degrees,
#                   counter-clockwise in the section view; uses k (piece
#                   number from 0), s (station of the piece) and parameters
#    "copies": bool, every piece is a RIGID copy of one built piece (precast
#                   rings, beams): built once, placed by a transform - fast
#    "pivot": (n, dz), "env": {name: number}}

import math

from InfraSolids import Assembly as AS
import InfraUnits as U

MAX_PIECES = 3000
EPS = 1e-6


def spans(layout, lo, hi):
    """[(k, from, to)] of the pieces inside [lo, hi] (cut at its ends)."""
    if not layout:
        return [(0, lo, hi)]
    length = float(layout.get("length") or 0.0)
    step = float(layout.get("step") or 0.0)
    first = float(layout.get("first") or 0.0)
    count = int(layout.get("count") or 0)
    raw = []
    if step <= EPS:
        a = lo + first
        raw.append((0, a, a + length if length > EPS else hi))
    else:
        size = length if length > EPS else step
        k = 0
        # pieces that end before the range are skipped, but keep their number
        if first + size < 0:
            k = max(0, int(math.floor((-first - size) / step)))
        while len(raw) < MAX_PIECES and (count <= 0 or k < count):
            a = lo + first + k * step
            if a >= hi - EPS:
                break
            raw.append((k, a, a + size))
            k += 1
    out = []
    for k, a, b in raw:
        a, b = max(a, lo), min(b, hi)
        if b - a > EPS:
            out.append((k, a, b))
    return out


def positions(layout, lo, hi):
    """[(k, station)] where an element stands: the middle of every piece
    (length 0: exactly at first + k * step), inside [lo, hi]. Without a layout
    one element at the start."""
    if not layout:
        return [(0, lo)]
    length = float(layout.get("length") or 0.0)
    step = float(layout.get("step") or 0.0)
    first = float(layout.get("first") or 0.0) + length / 2.0
    count = int(layout.get("count") or 0)
    if step <= EPS:
        return [(0, lo + first)] if lo - EPS <= lo + first <= hi + EPS else []
    out = []
    k = max(0, int(math.ceil((-first - EPS) / step)))
    while len(out) < MAX_PIECES and (count <= 0 or k < count):
        s = lo + first + k * step
        if s > hi + EPS:
            break
        out.append((k, s))
        k += 1
    return out


def piece_at(layout, s, lo, hi):
    """(k, from, to) of the piece that covers station s, or None (a joint)."""
    for k, a, b in spans(layout, lo, hi):
        if a - EPS <= s <= b + EPS:
            return (k, a, b)
    return None


def roll_angle(layout, k, s=0.0):
    if not layout:
        return 0.0
    env = dict(layout.get("env") or {})
    env["k"], env["s"] = k, s
    return float(AS.eval_expr(layout.get("roll") or 0, env))


def rotate(points, degrees, pivot=(0.0, 0.0)):
    """[(n, dz)] turned counter-clockwise about pivot."""
    if abs(degrees) < 1e-12:
        return list(points)
    c, s = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
    pn, pz = pivot
    return [(pn + (n - pn) * c - (z - pz) * s, pz + (n - pn) * s + (z - pz) * c)
            for n, z in points]


def placed(shape, k, s=0.0):
    """Points of a shape as piece k of its layout has them."""
    lay = shape.get("layout")
    if not lay:
        return list(shape["points"])
    return rotate(shape["points"], roll_angle(lay, k, s), lay.get("pivot") or (0.0, 0.0))


def describe(layout):
    if not layout:
        return "continuous"
    length, step = layout.get("length") or 0.0, layout.get("step") or 0.0
    if step <= EPS:
        return "one piece" + (" " + U.fmt_dim(length, suffix=True) if length > EPS else "")
    return "%s every %s" % (U.fmt_dim(length if length > EPS else step, suffix=True),
                            U.fmt_dim(step, suffix=True))
