# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraAlignment/AlignmentTransform.py
#
# Changing where an alignment starts and which way it runs:
#   reverse_points_curves  - pure: reverse the PI list and its CurveParams
#   reverse_alignment      - reverse stationing direction of an alignment
#   extend_start_finish    - bookkeeping after points were added BEFORE the start
#   set_start              - start station / start point of an alignment
#
# Stations of what hangs on an alignment (cross sections, profiles) are LOCAL
# distances from the first point, so they have to move with the geometry:
# a prepended piece of length d shifts them by +d, reversing maps s -> L - s.
#
# Stations before the old start are negative: extending at the start keeps
# every existing station and lowers StartStation by the added length.

import json

import FreeCAD as App
from FreeCAD import Vector


def reverse_points_curves(points, curves):
    """Reverse a PI polyline. `curves` is the CurveParams dict (index as str);
    the entry and exit transitions of a curve swap places."""
    n = len(points)
    pts = list(reversed(points))
    out = {}
    for key, params in (curves or {}).items():
        try:
            idx = int(key)
        except ValueError:
            continue
        p = dict(params)
        if "spiral_in" in p or "spiral_out" in p:
            a, b = p.pop("spiral_in", None), p.pop("spiral_out", None)
            if b is not None:
                p["spiral_in"] = b
            if a is not None:
                p["spiral_out"] = a
        out[str(n - 1 - idx)] = p
    return pts, out


def _curves(obj):
    try:
        return json.loads(obj.CurveParams) if obj.CurveParams else {}
    except Exception:
        return {}


def _dependents(obj):
    """(sections, profiles) hanging on `obj`."""
    doc = obj.Document
    sections, profiles = [], []
    for o in doc.Objects:
        t = getattr(getattr(o, "Proxy", None), "PROXY_TYPE", "")
        if t == "CrossSectionFeature" and o.ParentAlignment is not None \
                and o.ParentAlignment.Name == obj.Name:
            sections.append(o)
        elif t == "ProfileFeature" and getattr(o, "ParentAxis", None) is not None \
                and o.ParentAxis.Name == obj.Name:
            profiles.append(o)
    return sections, profiles


def shift_dependents(obj, delta):
    """Move local stations of sections / profiles by +delta."""
    sections, profiles = _dependents(obj)
    for s in sections:
        s.Station = float(s.Station) + delta
    for p in profiles:
        p.PVIPoints = [Vector(v.x + delta, v.y, v.z) for v in p.PVIPoints]


def _write_reversed(obj):
    n = len(obj.Points)
    pts, curves = reverse_points_curves(list(obj.Points), _curves(obj))
    obj.CurveParams = json.dumps(curves) if curves else ""
    obj.Points = pts
    try:       # gaps: segment b becomes segment n - 2 - b
        g = json.loads(obj.Gaps) if getattr(obj, "Gaps", "") else []
        if g:
            obj.Gaps = json.dumps(sorted(n - 2 - int(b) for b in g))
    except Exception:
        pass


def reverse_data(obj):
    """Reverse Points / CurveParams only (no station bookkeeping)."""
    _write_reversed(obj)
    obj.Document.recompute()


def reverse_alignment(obj):
    """Reverse the stationing direction. The start station keeps its value
    (the numbering begins again at the new first point); sections and profile
    PVI are mirrored (s -> L - s)."""
    from InfraAlignment.DerivedAlignment import is_derived, dependents_of
    if is_derived(obj):
        raise ValueError("a derived alignment follows its parent; detach it "
                         "first")
    if dependents_of(obj):
        raise ValueError("offset alignments depend on this alignment; "
                         "detach or delete them before reversing it")
    length = float(obj.TotalLength)
    sections, profiles = _dependents(obj)
    _write_reversed(obj)
    for s in sections:
        s.Station = length - float(s.Station)
    for p in profiles:
        p.PVIPoints = sorted(
            [Vector(length - v.x, v.y, v.z) for v in p.PVIPoints],
            key=lambda v: v.x)
    obj.Document.recompute()


def extend_start_finish(obj, old_length, old_start_station):
    """Call after points were added at the START (data already reversed back):
    the added length d = TotalLength - old_length keeps all old stations, so
    StartStation drops by d and dependents move by +d."""
    added = float(obj.TotalLength) - float(old_length)
    if added > 1e-9:
        obj.StartStation = float(old_start_station) - added
        shift_dependents(obj, added)
    obj.Document.recompute()
    return added


def set_start(obj, start_station=None, start_point=None):
    """Set the start station value and / or move the first point."""
    if start_point is not None and len(obj.Points) >= 1:
        pts = list(obj.Points)
        pts[0] = Vector(start_point[0], start_point[1], pts[0].z)
        obj.Points = pts
    if start_station is not None:
        obj.StartStation = float(start_station)
    obj.Document.recompute()
