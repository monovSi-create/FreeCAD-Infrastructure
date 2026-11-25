# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraAlignment/OffsetGeometry.py
#
# Pure geometry of a DERIVED (offset) alignment. No FreeCAD document, no Qt.
# Tested by tests/smoke_offset.py.
#
# A derived alignment is rebuilt from the element table of its source alignment:
#
#   * the offset d(s) is piecewise constant: a base value plus zones
#     {"from": a, "to": b, "offset": d} (None = open end); where zones overlap
#     the later one wins; + is to the right of the direction of travel;
#   * where d changes, the axis jumps sideways along the NORMAL at that station
#     (a perpendicular "cut" of length |d2 - d1|) and continues parallel;
#   * parts can be DETACHED: their geometry is frozen (world coordinates) and
#     no longer follows the source. Gaps between a frozen part and the live
#     part next to it are closed with a straight link.
#
# All stations here are LOCAL to the source element table (start = 0). The
# FreeCAD feature converts from/to absolute stations (adds/subtracts
# StartStation).
#
# Offset of an element:  Line -> Line,  Arc -> concentric Arc (R +- d),
# Clothoid -> polyline of short Lines (the offset of a clothoid is not one).

import math

from FreeCAD import Vector

from InfraAlignment.AlignmentElements import (
    AlignmentElement, LineElement, ArcElement,
)

EPS = 1e-6
MIN_RADIUS = 0.05


# -------------------------------------------------------------------------
#  Offset function
# -------------------------------------------------------------------------

def offset_at(zones, base, s):
    """d(s): base offset, overridden by the last zone containing s."""
    d = float(base)
    for z in zones or []:
        lo, hi = z.get("from"), z.get("to")
        if (lo is None or s >= lo - EPS) and (hi is None or s <= hi + EPS):
            d = float(z["offset"])
    return d


def zones_from_spec(mode, offset, s1=None, s2=None, ranges=None):
    """Build (base, zones) from the dialog choices.

    mode "whole":   offset along the whole alignment
    mode "after":   offset from station s1 to the end
    mode "before":  offset from the start to station s1
    mode "ranges":  offset inside each (a, b) of `ranges`
    """
    if mode == "whole":
        return float(offset), []
    if mode == "after":
        return 0.0, [{"from": float(s1), "to": None, "offset": float(offset)}]
    if mode == "before":
        return 0.0, [{"from": None, "to": float(s1), "offset": float(offset)}]
    if mode == "ranges":
        zones = []
        for a, b in ranges or []:
            a, b = float(a), float(b)
            if a > b:
                a, b = b, a
            zones.append({"from": a, "to": b, "offset": float(offset)})
        return 0.0, zones
    raise ValueError("unknown offset mode: %s" % mode)


# -------------------------------------------------------------------------
#  Offsetting one element (clipped to a local station range)
# -------------------------------------------------------------------------

def _normal(elem, s_local):
    n = elem.normal_at(s_local)
    return Vector(n.x, n.y, 0.0)


def _offset_piece(elem, l0, l1, d, step):
    """Elements that follow `elem` between local stations l0..l1 at offset d."""
    if l1 - l0 < EPS:
        return []
    if abs(d) < EPS:
        # Same geometry; cut the original so lengths stay consistent
        return _clone_range(elem, l0, l1)

    if isinstance(elem, LineElement):
        n = _normal(elem, 0.0)
        p0 = elem.point_at(l0) + n * d
        p1 = elem.point_at(l1) + n * d
        return [LineElement(0.0, p0, p1)]

    if isinstance(elem, ArcElement):
        R = elem._radius
        r2 = R + d if elem._direction == "left" else R - d
        if r2 > MIN_RADIUS:
            n = _normal(elem, l0)
            p0 = elem.point_at(l0) + n * d
            length = (l1 - l0) * r2 / R
            return [ArcElement(0.0, p0, elem.bearing_at(l0), r2, length,
                               elem._direction)]
        # The offset has run through the centre: fall through to a polyline

    # Clothoid (and degenerate arcs): short chords
    count = max(2, int(math.ceil((l1 - l0) / max(step, 0.1))))
    pts = []
    for k in range(count + 1):
        s = l0 + (l1 - l0) * k / count
        pts.append(elem.point_at(s) + _normal(elem, s) * d)
    out = []
    for i in range(count):
        if (pts[i + 1] - pts[i]).Length > EPS:
            out.append(LineElement(0.0, pts[i], pts[i + 1]))
    return out


def _clone_range(elem, l0, l1):
    """Copy of elem restricted to l0..l1 (zero offset)."""
    if l0 <= EPS and l1 >= elem.length - EPS:
        return [AlignmentElement.from_dict(elem.to_dict())]
    if isinstance(elem, LineElement):
        return [LineElement(0.0, elem.point_at(l0), elem.point_at(l1))]
    if isinstance(elem, ArcElement):
        return [ArcElement(0.0, elem.point_at(l0), elem.bearing_at(l0),
                           elem._radius, l1 - l0, elem._direction)]
    count = max(2, int(math.ceil((l1 - l0) / 1.0)))
    pts = [elem.point_at(l0 + (l1 - l0) * k / count) for k in range(count + 1)]
    return [LineElement(0.0, pts[i], pts[i + 1]) for i in range(count)
            if (pts[i + 1] - pts[i]).Length > EPS]


def _miter(elems, d):
    """Close the gaps at kinks between two offset straights by extending /
    trimming both to their intersection (limited, otherwise the caller draws a
    straight link instead - a bevel)."""
    limit = 20.0 * max(abs(d), 1.0)
    out = list(elems)
    for i in range(len(out) - 1):
        a, b = out[i], out[i + 1]
        if not (isinstance(a, LineElement) and isinstance(b, LineElement)):
            continue
        if (a.end_pt - b.start_pt).Length < 1e-4:
            continue
        ta, tb = a._tangent, b._tangent
        den = ta.x * tb.y - ta.y * tb.x
        if abs(den) < 1e-9:
            continue
        dx, dy = b.start_pt.x - a.start_pt.x, b.start_pt.y - a.start_pt.y
        u = (dx * tb.y - dy * tb.x) / den
        x = Vector(a.start_pt.x + ta.x * u, a.start_pt.y + ta.y * u, a.end_pt.z)
        if u < 1e-6:
            continue
        if (x - a.end_pt).Length > limit or (x - b.start_pt).Length > limit:
            continue
        if (b.end_pt - x).dot(tb) < 1e-6:
            continue
        out[i] = LineElement(0.0, a.start_pt, x)
        out[i + 1] = LineElement(0.0, Vector(x.x, x.y, b.start_pt.z), b.end_pt)
    return out


def _end_point(elem):
    return elem.point_at(elem.length)


# -------------------------------------------------------------------------
#  Composition
# -------------------------------------------------------------------------

def _breakpoints(total, zones, frozen, extra):
    pts = []
    for z in zones or []:
        for key in ("from", "to"):
            if z.get(key) is not None:
                pts.append(float(z[key]))
    for f in frozen or []:
        pts.append(float(f["from"]))
        pts.append(float(f["to"]))
    pts.extend(float(x) for x in (extra or []))
    pts = sorted(p for p in pts if EPS < p < total - EPS)
    out = [0.0]
    for p in pts:
        if p - out[-1] > 1e-5:
            out.append(p)
    if total - out[-1] > 1e-5:
        out.append(total)
    else:
        out[-1] = total
    return out


def _frozen_index(frozen, s):
    for i, f in enumerate(frozen or []):
        if float(f["from"]) - EPS <= s <= float(f["to"]) + EPS:
            return i
    return None


def compose(source, zones, base, frozen=None, step=1.0, extra_breaks=None):
    """Build the derived chain.

    Returns a list of segments in order:
        {"kind": "live",   "a": a, "b": b, "d": d, "elements": [...]}
        {"kind": "frozen", "a": a, "b": b, "index": i, "elements": [...]}
        {"kind": "link",   "elements": [LineElement]}   (cut / gap closer)
    """
    if not source:
        return []
    total = source[-1].station_end
    br = _breakpoints(total, zones, frozen, extra_breaks)

    # intervals, then merge neighbours that share kind and offset
    ivs = []
    for a, b in zip(br[:-1], br[1:]):
        mid = 0.5 * (a + b)
        fi = _frozen_index(frozen, mid)
        if fi is not None:
            key = ("frozen", fi)
        else:
            key = ("live", round(offset_at(zones, base, mid), 9))
        forced = any(abs(a - float(x)) < 1e-5 for x in (extra_breaks or []))
        if ivs and ivs[-1][2] == key and not forced:
            ivs[-1][1] = b
        else:
            ivs.append([a, b, key])

    segs = []
    last_end = None
    for a, b, key in ivs:
        if key[0] == "frozen":
            elems = [AlignmentElement.from_dict(d)
                     for d in frozen[key[1]]["elements"]]
            seg = {"kind": "frozen", "a": a, "b": b, "index": key[1],
                   "elements": elems}
        else:
            d = key[1]
            elems = []
            for e in source:
                l0 = max(a, e.station_start) - e.station_start
                l1 = min(b, e.station_end) - e.station_start
                elems.extend(_offset_piece(e, l0, l1, d, step))
            elems = _miter(elems, d)
            seg = {"kind": "live", "a": a, "b": b, "d": d, "elements": elems}
        if not seg["elements"]:
            continue
        first_pt = seg["elements"][0].point_at(0.0)
        if last_end is not None and (first_pt - last_end).Length > 1e-4:
            segs.append({"kind": "link",
                         "elements": [LineElement(0.0, last_end, first_pt)]})
        segs.append(seg)
        last_end = _end_point(seg["elements"][-1])
    return segs


def flatten(segs, start_station=0.0):
    """Concatenate segment elements and restamp stations from start_station."""
    out = []
    s = float(start_station)
    for seg in segs:
        for e in seg["elements"]:
            e.station_start = s
            s += e.length
            out.append(e)
    return out


def build_offset_elements(source, zones, base, frozen=None, step=1.0,
                          start_station=0.0):
    """Derived element table (stations restamped from start_station)."""
    return flatten(compose(source, zones, base, frozen, step), start_station)


# -------------------------------------------------------------------------
#  Detaching
# -------------------------------------------------------------------------

def detach_ranges(source, zones, base, frozen, ranges, step=1.0):
    """Freeze the given local station ranges [(a, b), ...].

    Returns the new `frozen` list (existing entries kept). The geometry that
    is frozen is exactly what the derived alignment currently looks like.
    """
    frozen = list(frozen or [])
    if not source:
        return frozen
    total = source[-1].station_end
    wanted = []
    for a, b in (ranges or []):
        a, b = max(0.0, min(a, b)), min(total, max(a, b))
        if b - a > 1e-5:
            wanted.append((a, b))
    ranges = wanted
    if not ranges:
        return frozen

    extra = [x for r in ranges for x in r]
    segs = compose(source, zones, base, frozen, step, extra_breaks=extra)

    def in_new(seg):
        mid = 0.5 * (seg["a"] + seg["b"])
        return any(a - EPS <= mid <= b + EPS for a, b in ranges)

    runs, cur, pending_link = [], None, []
    for seg in segs:
        if seg["kind"] == "link":
            pending_link = seg["elements"]
            continue
        if seg["kind"] == "live" and in_new(seg):
            if cur is None:
                cur = {"from": seg["a"], "to": seg["b"], "elements": []}
                runs.append(cur)
            elif pending_link:
                cur["elements"].extend(pending_link)
            cur["elements"].extend(seg["elements"])
            cur["to"] = seg["b"]
        else:
            cur = None
        pending_link = []

    # A new run touching an old frozen one stays a separate entry; compose
    # draws the closing link, which is a zero-length no-op when they meet.
    for run in runs:
        frozen.append({
            "from": run["from"], "to": run["to"],
            "elements": [e.to_dict() for e in run["elements"]],
        })
    frozen.sort(key=lambda f: f["from"])
    return frozen


def merge_ranges(ranges):
    """Merge overlapping (a, b) station ranges."""
    rs = sorted((min(a, b), max(a, b)) for a, b in ranges)
    out = []
    for a, b in rs:
        if out and a <= out[-1][1] + EPS:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def detach_spec(mode, total, s1=None, ranges=None):
    """Local ranges for the 'detach' dialog: whole / after / before / ranges."""
    if mode == "whole":
        return [(0.0, total)]
    if mode == "after":
        return [(float(s1), total)]
    if mode == "before":
        return [(0.0, float(s1))]
    if mode == "ranges":
        return merge_ranges(ranges or [])
    raise ValueError("unknown detach mode: %s" % mode)


# -------------------------------------------------------------------------
#  Elements -> editable PI polyline (for a fully detached alignment)
# -------------------------------------------------------------------------

def elements_to_points_curves(elements, max_delta_deg=150.0):
    """Turn Line/Arc/Clothoid elements into (points, curve_params) of the
    PI model: arcs become a PI vertex with a radius, clothoids become short
    chords. Returns ([Vector...], {"idx": {"type": "Arc", "radius": R}}).
    """
    pts = []
    curves = {}

    def add(p):
        if not pts or (p - pts[-1]).Length > 1e-6:
            pts.append(Vector(p.x, p.y, p.z))

    for e in elements:
        if isinstance(e, LineElement):
            add(e.start_pt)
            add(e.end_pt)
        elif isinstance(e, ArcElement):
            for part in _split_arc(e, math.radians(max_delta_deg)):
                p0 = part.point_at(0.0)
                p1 = part.point_at(part.length)
                add(p0)
                pi = _tangent_intersection(p0, part.bearing_at(0.0),
                                           p1, part.bearing_at(part.length))
                if pi is None:
                    add(p1)
                else:
                    add(pi)
                    curves[str(len(pts) - 1)] = {"type": "Arc",
                                                 "radius": part._radius}
                    add(p1)
        else:
            count = max(2, int(math.ceil(e.length / 1.0)))
            for k in range(count + 1):
                add(e.point_at(e.length * k / count))
    return pts, curves


def _split_arc(arc, max_delta):
    if arc._delta_angle <= max_delta:
        return [arc]
    n = int(math.ceil(arc._delta_angle / max_delta))
    out = []
    seg = arc.length / n
    for k in range(n):
        s0 = seg * k
        out.append(ArcElement(0.0, arc.point_at(s0), arc.bearing_at(s0),
                              arc._radius, seg, arc._direction))
    return out


def _tangent_intersection(p0, bearing0, p1, bearing1):
    """Intersection of the tangent lines; None when (almost) parallel."""
    t0 = (math.sin(math.radians(bearing0)), math.cos(math.radians(bearing0)))
    t1 = (math.sin(math.radians(bearing1)), math.cos(math.radians(bearing1)))
    den = t0[0] * t1[1] - t0[1] * t1[0]
    if abs(den) < 1e-6:
        return None
    dx, dy = p1.x - p0.x, p1.y - p0.y
    k = (dx * t1[1] - dy * t1[0]) / den
    return Vector(p0.x + t0[0] * k, p0.y + t0[1] * k, p0.z)
