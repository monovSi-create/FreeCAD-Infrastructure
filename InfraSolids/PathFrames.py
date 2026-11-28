# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraSolids/PathFrames.py
#
# Local frames along an alignment or a profile - what extrusions and arrays
# need to put geometry in space.
#
# A frame has:
#   origin   world point on the path
#   forward  unit direction of travel (3D; horizontal on an alignment)
#   right    horizontal unit vector to the right of the plan tangent
#   up       "vertical" orientation: world Z (a section stays in a vertical
#            plane, dz is measured vertically - the road convention)
#            "normal" orientation: right x forward (section perpendicular to
#            the sloped path)
#
# Section / object local coordinates:   p = origin + right * n + up * dz
# For arrays the shape's local axes are  X = forward, Y = left, Z = up.
#
# A profile is followed through its planar chain, so vertical jumps split the
# path into pieces and a Function profile gives one z per station (side
# "below" / "above" picks a level at a jump).

import math

import FreeCAD as App
from FreeCAD import Vector

ORIENT_VERTICAL = "Vertical"
ORIENT_NORMAL = "Normal"
ORIENTATIONS = (ORIENT_VERTICAL, ORIENT_NORMAL)


class Frame:
    __slots__ = ("s", "z", "origin", "forward", "right", "up")

    def __init__(self, s, z, origin, forward, right, up):
        self.s, self.z = s, z
        self.origin, self.forward, self.right, self.up = origin, forward, right, up

    def point(self, n=0.0, dz=0.0):
        return self.origin + self.right * n + self.up * dz

    def placement(self):
        """Placement taking a shape modelled at the origin (X forward, Y left,
        Z up) onto this frame."""
        f, r, u = self.forward, self.right, self.up
        left = Vector(-r.x, -r.y, -r.z)
        m = App.Matrix(f.x, left.x, u.x, self.origin.x,
                       f.y, left.y, u.y, self.origin.y,
                       f.z, left.z, u.z, self.origin.z,
                       0, 0, 0, 1)
        return App.Placement(m)


def _unit(v, fallback):
    if v.Length < 1e-12:
        return Vector(fallback)
    n = Vector(v)
    n.normalize()
    return n


def _make_frame(cm, s, z, forward, orientation):
    origin = cm.station_to_world(s, 0.0, z)
    nrm = cm.normal_at_station(s)
    right = _unit(Vector(nrm.x, nrm.y, 0.0), Vector(0, -1, 0))
    fwd = _unit(forward, Vector(1, 0, 0))
    if orientation == ORIENT_NORMAL:
        up = _unit(right.cross(fwd), Vector(0, 0, 1))
    else:
        up = Vector(0, 0, 1)
    return Frame(s, z, origin, fwd, right, up)


def alignment_frame(cm, s, z=0.0, orientation=ORIENT_VERTICAL):
    """Frame on the horizontal alignment at local station s, elevation z."""
    t = cm.tangent_at_station(s)
    return _make_frame(cm, s, z, Vector(t.x, t.y, 0.0), orientation)


def profile_pieces(profile, step=5.0, orientation=ORIENT_VERTICAL,
                   s_from=None, s_to=None):
    """Frames along a profile as a list of pieces (lists of Frame). A vertical
    jump of the profile ends one piece and starts the next. s_from / s_to
    (local stations) limit a Function profile to a range."""
    got = profile.Proxy.dense_pieces(profile, step=1.0, extra_step=step)
    if got is None:
        return []
    cm, raw = got

    # split at vertical jumps (a deleted figure already ends a raw piece)
    pieces = []
    for dense in raw:
        cur = [dense[0]]
        for a, b in zip(dense[:-1], dense[1:]):
            if abs(b[0] - a[0]) < 1e-9 and abs(b[1] - a[1]) > 1e-9:
                if len(cur) >= 2:
                    pieces.append(cur)
                cur = [b]
            elif abs(b[0] - a[0]) < 1e-9 and abs(b[1] - a[1]) <= 1e-9:
                continue            # a repeated point (element boundary)
            else:
                cur.append(b)
        if len(cur) >= 2:
            pieces.append(cur)

    is_function = profile.ProfileKind == "Function"
    out = []
    for piece in pieces:
        if is_function and (s_from is not None or s_to is not None):
            piece = _clip(piece, s_from, s_to)
            if len(piece) < 2:
                continue
        world = [cm.station_to_world(s, 0.0, z) for s, z in piece]
        frames = []
        for i, (s, z) in enumerate(piece):
            j0, j1 = max(0, i - 1), min(len(piece) - 1, i + 1)
            fwd = world[j1] - world[j0]
            frames.append(_make_frame(cm, s, z, fwd, orientation))
        out.append(frames)
    return out


def _clip(piece, s_from, s_to):
    """Cut a monotone (s, z) polyline to [s_from, s_to]."""
    lo = -1e18 if s_from is None else s_from
    hi = 1e18 if s_to is None else s_to
    out = []
    for a, b in zip(piece[:-1], piece[1:]):
        if b[0] <= lo + 1e-9 or a[0] >= hi - 1e-9:
            continue
        pa, pb = a, b
        if a[0] < lo < b[0]:
            t = (lo - a[0]) / (b[0] - a[0])
            pa = (lo, a[1] + t * (b[1] - a[1]))
        if a[0] < hi < b[0]:
            t = (hi - a[0]) / (b[0] - a[0])
            pb = (hi, a[1] + t * (b[1] - a[1]))
        if not out:
            out.append(pa)
        out.append(pb)
    return out


def profile_frames_at(profile, stations, orientation=ORIENT_VERTICAL, side="below"):
    """Frames at the given local stations of a Function profile (z and slope
    from the profile chain). Polyline profiles are not addressed by station;
    use profile_frames_by_length for them."""
    from InfraProfile import ProfileGeometry as G
    cm = _cm(profile)
    chain = profile.Proxy.chain(profile)
    frames = []
    for s in stations:
        z = G.z_at(chain, s, side)
        g = G.grade_at(chain, s)
        t = cm.tangent_at_station(s)
        h = Vector(t.x, t.y, 0.0)
        h.normalize()
        fwd = Vector(h.x, h.y, g)       # per unit of horizontal advance
        frames.append(_make_frame(cm, s, z, fwd, orientation))
    return frames


def profile_frames_by_length(profile, spacing, start=0.0, orientation=ORIENT_VERTICAL):
    """Frames every `spacing` metres of PROFILE path length (Polyline kind)."""
    cm = _cm(profile)
    chain = profile.Proxy.chain(profile)
    total = sum(e.length for e in chain)
    frames = []
    l = max(0.0, start)
    while l <= total + 1e-9:
        e, loc = _element_at(chain, l)
        p = e.point_at(loc)
        t = e.tangent_at(loc)
        h = cm.tangent_at_station(p.x)
        hh = Vector(h.x, h.y, 0.0)
        hh.normalize()
        fwd = Vector(hh.x * t.x, hh.y * t.x, t.y)
        frames.append(_make_frame(cm, p.x, p.y, fwd, orientation))
        l += spacing
    return frames


def _element_at(chain, l):
    for e in chain:
        if l <= e.station_start + e.length + 1e-9:
            return e, max(0.0, min(l - e.station_start, e.length))
    e = chain[-1]
    return e, e.length


def _cm(profile):
    from CoordinateManager.CoordinateManager import CoordinateManager
    return CoordinateManager(profile.ParentAxis)
