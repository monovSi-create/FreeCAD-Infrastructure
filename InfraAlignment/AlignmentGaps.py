# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraAlignment/AlignmentGaps.py
#
# Document operations for deleted figures of an alignment (see Gaps.py for the
# model): delete a figure, find the gaps for drawing, close a gap with a
# straight, and split the alignment into one alignment per part.
#
# An alignment with gaps is a state of EDITING. The plan view asks the user to
# join the parts; whatever stays open is split by split_at_gaps() when the
# editing ends - each new alignment has its own stationing (starts at 0).

import json

import FreeCAD as App
from FreeCAD import Vector

from InfraAlignment import Gaps as GP
from InfraAlignment.AlignmentElements import deserialize_elements


def gaps(obj):
    try:
        v = json.loads(obj.Gaps) if obj.Gaps else []
        return GP.valid_gaps([int(b) for b in v], len(obj.Points))
    except Exception:
        return []


def set_gaps(obj, g):
    obj.Gaps = json.dumps(sorted(g)) if g else ""


def _curves(obj):
    try:
        return json.loads(obj.CurveParams) if obj.CurveParams else {}
    except Exception:
        return {}


def part_count(obj):
    return len(GP.split_parts([(p.x, p.y) for p in obj.Points], _curves(obj), gaps(obj)))


def delete_figure(obj, element_index):
    """Delete a figure (chain element; a curve deletes its spirals and arc
    together). Returns True when something was deleted."""
    elements = deserialize_elements(obj.Elements)
    if not (0 <= element_index < len(elements)):
        return False
    pts = [(p.x, p.y) for p in obj.Points]
    res = GP.delete_figure(elements, element_index, pts, _curves(obj), gaps(obj))
    if res is None:
        return False
    new_pts, curves, g = res
    obj.CurveParams = json.dumps(curves) if curves else ""
    obj.Points = [Vector(x, y, 0.0) for x, y in new_pts]
    set_gaps(obj, g)
    obj.Document.recompute()
    return True


def gap_links(obj):
    """[(p_from, p_to, gap_index_or_None)] - where the parts of the alignment
    are open, for drawing the dashed gap lines."""
    if not gaps(obj):
        return []
    elements = deserialize_elements(obj.Elements)
    pieces = GP.chain_pieces(elements)
    pts = [(p.x, p.y) for p in obj.Points]
    g = gaps(obj)
    out = []
    for a, b in zip(pieces[:-1], pieces[1:]):
        e1, e0 = a[-1].point_at(a[-1].length), b[0].point_at(0.0)
        mid = ((e1.x + e0.x) / 2.0, (e1.y + e0.y) / 2.0)
        idx = None
        for k in g:
            if GP._on_segment(mid, pts[k], pts[k + 1]):
                idx = k
                break
        out.append(((e1.x, e1.y), (e0.x, e0.y), idx))
    return out


def close_gap(obj, b):
    """Join the parts again with a straight between vertices b and b+1."""
    set_gaps(obj, GP.close_gap(gaps(obj), b))
    obj.Document.recompute()


def shift_for_insert(obj, pos):
    g = gaps(obj)
    if g:
        set_gaps(obj, GP.gaps_after_insert(g, pos))


def shift_for_delete(obj, idx):
    """Call AFTER the point was removed from obj.Points."""
    g = gaps(obj)
    if g:
        set_gaps(obj, GP.gaps_after_delete(g, idx, len(obj.Points) + 1))


def clear(obj):
    """Delete the whole geometry (points, curves, gaps). The start station
    stays; stationing is rebuilt from whatever is drawn next."""
    obj.CurveParams = ""
    obj.Gaps = ""
    obj.Points = []
    obj.Document.recompute()


def split_at_gaps(obj):
    """Split into one alignment per part. The first part stays in `obj`; the
    others become new alignments (style copied, own stationing from 0).
    Cross sections move to the part they lie on. Returns the new alignments.

    Profiles stay with `obj`: a profile spans one development space, only
    what lies on the first part keeps meaning.
    """
    from InfraAlignment.InfraAlignmentFeature import make_infra_alignment
    from InfraAlignment.InfraAlignmentViewProvider import attach_view_provider
    from InfraAlignment.AlignmentStyle import STYLE_PROP_NAMES
    from CoordinateManager.CoordinateManager import CoordinateManager

    pts = [(p.x, p.y) for p in obj.Points]
    parts = GP.split_parts(pts, _curves(obj), gaps(obj))
    if len(parts) <= 1:
        set_gaps(obj, [])
        return []

    doc = obj.Document
    # where the sections are, before the geometry changes
    cm_old = CoordinateManager(obj)
    sections = []
    for o in doc.Objects:
        if getattr(getattr(o, "Proxy", None), "PROXY_TYPE", "") == "CrossSectionFeature" \
                and o.ParentAlignment is not None and o.ParentAlignment.Name == obj.Name:
            try:
                sections.append((o, cm_old.point_on_axis(float(o.Station))))
            except Exception:
                pass

    first_pts, first_curves = parts[0]
    obj.CurveParams = json.dumps(first_curves) if first_curves else ""
    obj.Points = [Vector(x, y, 0.0) for x, y in first_pts]
    set_gaps(obj, [])

    created = []
    for k, (ppts, pcur) in enumerate(parts[1:], 2):
        new = make_infra_alignment(name="InfraAlignment", alignment_type=obj.AlignmentType)
        attach_view_provider(new)
        new.Label = "%s (%d)" % (obj.Label, k)
        for name in STYLE_PROP_NAMES:
            try:
                setattr(new, name, getattr(obj, name))
            except Exception:
                pass
        new.CurveParams = json.dumps(pcur) if pcur else ""
        new.Points = [Vector(x, y, 0.0) for x, y in ppts]
        new.StartStation = 0.0
        created.append(new)
    doc.recompute()

    # re-home the sections
    for sec, world in sections:
        for cand in [obj] + created:
            try:
                cm = CoordinateManager(cand)
                s, n, _z = cm.world_to_station(world)
                if abs(n) < 0.01 and 0.0 <= s <= float(cand.TotalLength) + 1e-6:
                    if cand is not obj:
                        sec.ParentAlignment = cand
                    sec.Station = s
                    break
            except Exception:
                continue
    doc.recompute()
    return created
