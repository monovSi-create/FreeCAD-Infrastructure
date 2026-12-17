# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraSolids/Targets.py
#
# Pure geometry of template TARGETS (no FreeCAD): the elevation of a
# triangulated surface under a plan point, the offset at which a line across
# the axis meets another axis, and where a slope meets the ground.
#
# A template declares targets by name only:
#   "targets": {"ground": {"type": "surface", "default": -2.0, "desc": ""}}
# types: surface (elevation at any offset), elevation (a profile: one level),
# offset (another axis: a distance to the side). Values are relative to the
# section origin; "default" is used while no object is assigned.

import math

TYPES = ("surface", "elevation", "offset")
MAX_CELLS = 400             # per side of the grid index


class TriangleSurface:
    """Triangles with a plan grid index; z_at = the highest one above (x, y)."""

    def __init__(self, points, triangles):
        self.tris = []
        for i, j, k in triangles:
            a, b, c = points[i], points[j], points[k]
            den = (b[1] - c[1]) * (a[0] - c[0]) + (c[0] - b[0]) * (a[1] - c[1])
            if abs(den) < 1e-12:
                continue            # vertical or degenerate in plan
            self.tris.append((a, b, c, den))
        self.cells = {}
        if not self.tris:
            return
        xs = [p[0] for t in self.tris for p in t[:3]]
        ys = [p[1] for t in self.tris for p in t[:3]]
        self.x0, self.y0 = min(xs), min(ys)
        span = max(max(xs) - self.x0, max(ys) - self.y0, 1e-6)
        n = min(MAX_CELLS, max(1, int(math.sqrt(len(self.tris)))))
        self.size = span / n
        for t in self.tris:
            tx = [p[0] for p in t[:3]]
            ty = [p[1] for p in t[:3]]
            for cx in range(self._cell(min(tx), self.x0), self._cell(max(tx), self.x0) + 1):
                for cy in range(self._cell(min(ty), self.y0), self._cell(max(ty), self.y0) + 1):
                    self.cells.setdefault((cx, cy), []).append(t)

    def _cell(self, v, origin):
        return int(math.floor((v - origin) / self.size))

    def z_at(self, x, y):
        """Elevation at plan point (x, y), None outside the surface."""
        if not self.cells:
            return None
        best = None
        for a, b, c, den in self.cells.get((self._cell(x, self.x0), self._cell(y, self.y0)), ()):
            u = ((b[1] - c[1]) * (x - c[0]) + (c[0] - b[0]) * (y - c[1])) / den
            v = ((c[1] - a[1]) * (x - c[0]) + (a[0] - c[0]) * (y - c[1])) / den
            w = 1.0 - u - v
            if u >= -1e-9 and v >= -1e-9 and w >= -1e-9:
                z = u * a[2] + v * b[2] + w * c[2]
                if best is None or z > best:
                    best = z
        return best


def line_offset(origin, right, polyline):
    """n of the nearest crossing of the line origin + n * right (plan) with a
    polyline [(x, y)], None when they do not cross."""
    ox, oy = origin
    rx, ry = right
    best = None
    for (ax, ay), (bx, by) in zip(polyline, polyline[1:]):
        dx, dy = bx - ax, by - ay
        den = rx * dy - ry * dx
        if abs(den) < 1e-12:
            continue
        n = ((ax - ox) * dy - (ay - oy) * dx) / den
        t = ((ax - ox) * ry - (ay - oy) * rx) / den
        if -1e-9 <= t <= 1.0 + 1e-9 and (best is None or abs(n) < abs(best)):
            best = n
    return best


def daylight(ground, n0, z0, side, cut, fill, max_dist=100.0, step=0.25):
    """(n, z) where a slope leaving (n0, z0) towards `side` (+1 right, -1
    left) meets the ground. Below the ground it rises at `cut` (height per
    metre out), above it falls at `fill`. ground(n) -> elevation or None.
    None when the ground is not met."""
    g = ground(n0)
    if g is None:
        return None
    if abs(g - z0) < 1e-9:
        return (n0, z0)
    up = 1.0 if g > z0 else -1.0
    slope = abs(cut if up > 0 else fill)
    side = 1.0 if side >= 0 else -1.0

    def gap(t):
        g2 = ground(n0 + side * t)
        return None if g2 is None else up * (z0 + up * slope * t - g2)
    prev, t = 0.0, 0.0
    while t < max_dist:
        t = min(t + step, max_dist)
        v = gap(t)
        if v is None:
            return None
        if v >= 0.0:
            lo, hi = prev, t
            for _i in range(40):
                mid = 0.5 * (lo + hi)
                m = gap(mid)
                if m is None or m >= 0.0:
                    hi = mid
                else:
                    lo = mid
            return (n0 + side * hi, z0 + up * slope * hi)
        prev = t
    return None
