# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraProfile/ProfileGeometry.py
#
# Geometry of a longitudinal profile as a PLANAR CHAIN in the development
# plane of the parent alignment: x = station s, y = elevation z. The chain is
# made of the same elements as a plan alignment (LineElement, ArcElement,
# ClothoidElement from AlignmentElements - so the construction rules, the
# transition curves and the editing tools are shared) plus a ParabolaElement,
# the usual vertical curve of road design.
#
# Two kinds of profile (Profile.ProfileKind):
#
#   "Polyline"  any layout in the plane: the chain may go back in s, overlap
#               or loop over itself.
#   "Function"  z is a function of s: the chain never goes back in s. A
#               vertical break is allowed - two points with the same station
#               and different elevations give a vertical Line ("jump"), the
#               profile then goes on at another level at the same station.
#
# Input is the PVI list (s, z) plus `curves`, the same JSON-shaped dict as the
# plan CurveParams, keyed by PVI index (as a string):
#     {"1": {"type": "Parabola", "length": 60.0}}
#     {"2": {"type": "Arc", "radius": 2000.0, "spiral_in": 40, "spiral_out": 40}}
# Parabola `length` is the horizontal extent (VPC .. VPT) centred on the PVI.
# A curve next to a vertical jump is ignored (the tangent is vertical there).
#
# Pure geometry: no FreeCAD document, no Qt (tested by tests/smoke_vprofile.py).
# Stations of the chain are PATH lengths along the curve, not s; use
# `z_at` / `s_range` for function-style queries.

import math

from FreeCAD import Vector

from InfraAlignment.AlignmentElements import (
    AlignmentElement, LineElement, ArcElement, ClothoidElement,
    build_elements_with_curves,
)
from InfraAlignment import Gaps as GP

KIND_FUNCTION = "Function"
KIND_POLYLINE = "Polyline"
KINDS = (KIND_FUNCTION, KIND_POLYLINE)

_EPS = 1e-9
_S_TOL = 1e-6


# -------------------------------------------------------------------------
#  Parabolic vertical curve
# -------------------------------------------------------------------------

class ParabolaElement(AlignmentElement):
    """z = z0 + g1*x + (g2 - g1) / (2 L) * x^2, x = s - s0, 0 <= x <= L.

    The curve between the VPC (s0, z0) and the VPT (s0 + L, ...) joining the
    grades g1 and g2 tangentially. Path length is integrated once into a
    table so point_at(path length) is available like for every element."""

    element_type = "Parabola"
    _N = 160

    def __init__(self, station_start, s0, z0, span, g1, g2):
        self.s0 = float(s0)
        self.z0 = float(z0)
        self.span = float(span)
        self.g1 = float(g1)
        self.g2 = float(g2)
        self._xs, self._cum = self._table()
        super().__init__(station_start, self._cum[-1])
        self.pi_index = None

    def _z(self, x):
        k = (self.g2 - self.g1) / (2.0 * self.span) if self.span > _EPS else 0.0
        return self.z0 + self.g1 * x + k * x * x

    def _slope(self, x):
        k = (self.g2 - self.g1) / self.span if self.span > _EPS else 0.0
        return self.g1 + k * x

    def _table(self):
        n = self._N
        xs = [self.span * i / n for i in range(n + 1)]
        cum = [0.0]
        for i in range(n):
            xm = 0.5 * (xs[i] + xs[i + 1])
            dx = xs[i + 1] - xs[i]
            cum.append(cum[-1] + dx * math.sqrt(1.0 + self._slope(xm) ** 2))
        return xs, cum

    def _x_at_path(self, l):
        l = max(0.0, min(l, self._cum[-1]))
        lo, hi = 0, len(self._cum) - 1
        while hi - lo > 1:
            mid = (lo + hi) // 2
            if self._cum[mid] <= l:
                lo = mid
            else:
                hi = mid
        span = self._cum[hi] - self._cum[lo]
        t = 0.0 if span < _EPS else (l - self._cum[lo]) / span
        return self._xs[lo] + t * (self._xs[hi] - self._xs[lo])

    # -- element interface ------------------------------------------------

    def point_at(self, s_local):
        x = self._x_at_path(s_local)
        return Vector(self.s0 + x, self._z(x), 0.0)

    def tangent_at(self, s_local):
        g = self._slope(self._x_at_path(s_local))
        n = math.sqrt(1.0 + g * g)
        return Vector(1.0 / n, g / n, 0.0)

    def z_at_s(self, s):
        return self._z(max(0.0, min(s - self.s0, self.span)))

    def project_point(self, point):
        best = (0.0, float("inf"), 1.0)
        n = 64
        for i in range(n + 1):
            l = self.length * i / n
            p = self.point_at(l)
            d = math.hypot(point.x - p.x, point.y - p.y)
            if d < best[1]:
                sign = 1.0 if (point.y - p.y) < 0 else -1.0
                best = (l, d, sign)
        return best

    def to_dict(self):
        d = {"type": "Parabola", "station_start": self.station_start,
             "length": self.length, "s0": self.s0, "z0": self.z0,
             "span": self.span, "g1": self.g1, "g2": self.g2,
             "start": [self.s0, self.z0, 0.0]}
        if self.pi_index is not None:
            d["pi_index"] = self.pi_index
        return d

    @staticmethod
    def from_dict(d):
        e = ParabolaElement(d["station_start"], d["s0"], d["z0"], d["span"],
                            d["g1"], d["g2"])
        e.pi_index = d.get("pi_index")
        return e


# -------------------------------------------------------------------------
#  Building the chain
# -------------------------------------------------------------------------

def _sz(p):
    if hasattr(p, "x"):
        return float(p.x), float(p.y)
    return float(p[0]), float(p[1])


def normalize_points(points, kind):
    """[(s, z)] in the order used for the chain. Function profiles are sorted
    by station (stable, so a jump keeps its upper / lower order); a polyline
    keeps the user's order."""
    pts = [_sz(p) for p in points]
    if kind == KIND_FUNCTION:
        pts = sorted(pts, key=lambda p: p[0])
    return pts


def build_profile_chain(points, curves=None, kind=KIND_FUNCTION, gaps=None):
    """Planar chain (list of AlignmentElement) for the PVI list. `gaps` are
    segment indices whose straight was deleted (the chain then has breaks;
    see InfraAlignment/Gaps.py)."""
    pts = normalize_points(points, kind)
    # drop exact duplicates
    clean = []
    for p in pts:
        if not clean or abs(p[0] - clean[-1][0]) > _EPS or abs(p[1] - clean[-1][1]) > _EPS:
            clean.append(p)
    pts = clean
    if len(pts) < 2:
        return []
    n = len(pts)

    curves = {int(k): dict(v) for k, v in (curves or {}).items()
              if str(k).lstrip("-").isdigit() and 0 < int(k) < n - 1}

    # tangents next to a vertical jump are vertical: no curve there
    def vertical(i, j):
        return abs(pts[i][0] - pts[j][0]) <= _S_TOL

    for i in list(curves):
        if vertical(i - 1, i) or vertical(i, i + 1):
            del curves[i]

    # Expand parabolas into VPC / VPT points, remap arc indices
    new_pts, arc_curves, parabolas, orig = [], {}, [], []
    for i, (s, z) in enumerate(pts):
        c = curves.get(i)
        if c and c.get("type") == "Parabola":
            s_prev, z_prev = pts[i - 1]
            s_next, z_next = pts[i + 1]
            g1 = (z - z_prev) / (s - s_prev)
            g2 = (z_next - z) / (s_next - s)
            half = 0.5 * float(c.get("length", 0.0))
            # a neighbour with a curve of its own keeps half of the segment
            cap_prev = (s - s_prev) * (0.5 if (i - 1) in curves else 1.0)
            cap_next = (s_next - s) * (0.5 if (i + 1) in curves else 1.0)
            half = min(half, cap_prev, cap_next)
            if half < 1e-3 or abs(g2 - g1) < 1e-12:
                new_pts.append((s, z))
                continue
            vpc = (s - half, z - g1 * half)
            vpt = (s + half, z + g2 * half)
            parabolas.append((len(new_pts), g1, g2, i))
            new_pts.append(vpc)
            new_pts.append(vpt)
            orig.extend([i, i])
        else:
            if c:
                arc_curves[str(len(new_pts))] = c
            new_pts.append((s, z))
            orig.append(i)

    vecs = [Vector(s, z, 0.0) for s, z in new_pts]
    chain = build_elements_with_curves(vecs, arc_curves)

    # swap the VPC -> VPT chord for the parabola
    for first, g1, g2, pi in parabolas:
        a, b = vecs[first], vecs[first + 1]
        for k, e in enumerate(chain):
            if (isinstance(e, LineElement)
                    and (e.start_pt - a).Length < 1e-6
                    and (e.end_pt - b).Length < 1e-6):
                par = ParabolaElement(e.station_start, a.x, a.y, b.x - a.x, g1, g2)
                par.pi_index = pi
                chain[k] = par
                break

    # arcs / clothoids report the index in the expanded list: map it back
    for e in chain:
        pi = getattr(e, "pi_index", None)
        if pi is not None and not isinstance(e, ParabolaElement) and 0 <= pi < len(orig):
            e.pi_index = orig[pi]

    if gaps:
        chain = GP.drop_gap_lines(chain, pts, GP.valid_gaps(gaps, len(pts)))

    # restamp path stations
    s_acc = 0.0
    for e in chain:
        e.station_start = s_acc
        s_acc += e.length
    return chain


# -------------------------------------------------------------------------
#  Queries
# -------------------------------------------------------------------------

def sample_path(chain, max_step=1.0):
    """[(s, z)] along the chain, densest on curves, both ends included."""
    out = []
    for e in chain:
        n = 1 if isinstance(e, LineElement) else max(4, int(math.ceil(e.length / max_step)))
        for k in range(n + 1):
            if out and k == 0:
                continue
            p = e.point_at(e.length * k / n)
            out.append((p.x, p.y))
    return out


def sample_pieces(chain, max_step=1.0):
    """[[(s, z), ...], ...] - one polyline per connected run of the chain."""
    return [sample_path(piece, max_step) for piece in GP.chain_pieces(chain)]


def s_range(chain):
    pts = sample_path(chain, 5.0)
    if not pts:
        return (0.0, 0.0)
    xs = [p[0] for p in pts]
    return (min(xs), max(xs))


def check_function(chain, tol=1e-4):
    """Problems of a chain that is meant to be a function of s (empty list =
    fine): the path must never go back in s."""
    problems = []
    prev = None
    for p in sample_path(chain, 2.0):
        if prev is not None and p[0] < prev[0] - tol:
            problems.append("goes back in station near s=%.3f" % p[0])
            break
        prev = p
    return problems


def _element_z_at_s(e, s):
    """z values of one element at station s (list, usually 0 or 1 value; a
    vertical line gives its two ends)."""
    if isinstance(e, ParabolaElement):
        if e.s0 - _S_TOL <= s <= e.s0 + e.span + _S_TOL:
            return [e.z_at_s(s)]
        return []
    if isinstance(e, LineElement):
        a, b = e.start_pt, e.end_pt
        lo, hi = min(a.x, b.x), max(a.x, b.x)
        if hi - lo <= _S_TOL:
            return [a.y, b.y] if abs(s - a.x) <= _S_TOL else []
        if lo - _S_TOL <= s <= hi + _S_TOL:
            t = (s - a.x) / (b.x - a.x)
            return [a.y + t * (b.y - a.y)]
        return []
    # Arc / Clothoid: x is monotone along the element (deflection < 90 deg)
    a, b = e.point_at(0.0), e.point_at(e.length)
    lo, hi = min(a.x, b.x), max(a.x, b.x)
    if not (lo - _S_TOL <= s <= hi + _S_TOL):
        return []
    forward = b.x >= a.x
    l0, l1 = 0.0, e.length
    for _ in range(60):
        mid = 0.5 * (l0 + l1)
        x = e.point_at(mid).x
        if (x < s) == forward:
            l0 = mid
        else:
            l1 = mid
    return [e.point_at(0.5 * (l0 + l1)).y]


def z_at(chain, s, side="below"):
    """Elevation of a Function profile at station s.

    At a vertical jump there are two levels: side="below" gives the lower,
    "above" the upper, "first" / "last" the level before / after in drawing
    order. Outside the profile the end elevations are returned."""
    vals = []
    for e in chain:
        for z in _element_z_at_s(e, s):
            vals.append(z)
    if not vals:
        lo, hi = s_range(chain)
        p = chain[0].point_at(0.0) if s <= lo else chain[-1].point_at(chain[-1].length)
        return p.y
    if side == "above":
        return max(vals)
    if side == "first":
        return vals[0]
    if side == "last":
        return vals[-1]
    return min(vals)


def grade_at(chain, s, ds=0.05):
    """dz/ds of a Function profile (central difference, one-sided at jumps)."""
    z1 = z_at(chain, s + ds, "last")
    z0 = z_at(chain, s - ds, "first")
    return (z1 - z0) / (2.0 * ds)


def jumps(chain):
    """[(s, z_from, z_to)] vertical breaks of the chain."""
    out = []
    for e in chain:
        if isinstance(e, LineElement) and abs(e.start_pt.x - e.end_pt.x) <= _S_TOL \
                and abs(e.start_pt.y - e.end_pt.y) > _S_TOL:
            out.append((e.start_pt.x, e.start_pt.y, e.end_pt.y))
    return out
