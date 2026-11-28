# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraAlignment/DerivedAlignment.py
#
# FreeCAD glue for derived (offset) alignments. The geometry itself lives in
# OffsetGeometry.py (pure); this module owns the document properties:
#
#   SourceAlignment  link to the parent alignment (None = independent)
#   BaseOffset       offset applied everywhere outside the zones (m, + right)
#   OffsetZones      JSON [{"from": s|null, "to": s|null, "offset": d}]
#   DetachedParts    JSON [{"from": s, "to": s, "elements": [...]}] frozen parts
#
# Stations stored in OffsetZones / DetachedParts are ABSOLUTE (they include the
# source StartStation), because that is what the user sees on the plan. They
# are converted to local stations only while building geometry.

import json

import FreeCAD as App

from InfraAlignment.AlignmentElements import deserialize_elements
from InfraAlignment import OffsetGeometry as OG

GROUP = "Derived"


def ensure_derived_properties(obj):
    """Idempotent: add the derived-alignment properties if missing."""
    names = obj.PropertiesList
    if "SourceAlignment" not in names:
        obj.addProperty("App::PropertyLinkGlobal", "SourceAlignment", GROUP,
                        "Parent alignment this one is derived from")
    if "BaseOffset" not in names:
        obj.addProperty("App::PropertyFloat", "BaseOffset", GROUP,
                        "Offset outside the zones (m, + right)")
        obj.BaseOffset = 0.0
    if "OffsetZones" not in names:
        obj.addProperty("App::PropertyString", "OffsetZones", GROUP,
                        "JSON list of offset zones (absolute stations)")
        obj.OffsetZones = "[]"
    if "DetachedParts" not in names:
        obj.addProperty("App::PropertyString", "DetachedParts", GROUP,
                        "JSON list of frozen (detached) parts")
        obj.DetachedParts = "[]"
        obj.setEditorMode("DetachedParts", 1)


def is_derived(obj):
    return ("SourceAlignment" in obj.PropertiesList
            and obj.SourceAlignment is not None)


def _load(text, default):
    try:
        value = json.loads(text) if text else default
        return value if isinstance(value, type(default)) else default
    except Exception:
        return default


def source_start(source):
    try:
        return float(source.StartStation)
    except Exception:
        return 0.0


def _local_zones(zones, start):
    out = []
    for z in zones:
        out.append({
            "from": None if z.get("from") is None else float(z["from"]) - start,
            "to":   None if z.get("to") is None else float(z["to"]) - start,
            "offset": float(z["offset"]),
        })
    return out


def _local_frozen(frozen, start):
    return [{"from": float(f["from"]) - start, "to": float(f["to"]) - start,
             "elements": f["elements"]} for f in frozen]


def build_derived_elements(obj):
    """Element table of a derived alignment, or None when obj is independent."""
    if not is_derived(obj):
        return None
    source = obj.SourceAlignment
    src_elems = deserialize_elements(getattr(source, "Elements", "") or "")
    if not src_elems:
        return []
    start = source_start(source)
    zones = _local_zones(_load(obj.OffsetZones, []), start)
    frozen = _local_frozen(_load(obj.DetachedParts, []), start)
    return OG.build_offset_elements(src_elems, zones, float(obj.BaseOffset),
                                    frozen, start_station=0.0)


# -------------------------------------------------------------------------
#  Commands (document operations)
# -------------------------------------------------------------------------

def make_offset_alignment(source, mode, offset, s1=None, ranges=None,
                          name=None):
    """Create a derived alignment next to `source`.

    mode: "whole" | "after" | "before" | "ranges" (see OffsetGeometry);
    s1 / ranges are ABSOLUTE stations (what the user types or picks).
    """
    from InfraAlignment.InfraAlignmentFeature import make_infra_alignment
    from InfraAlignment.InfraAlignmentViewProvider import attach_view_provider

    base, zones = OG.zones_from_spec(mode, offset, s1=s1, ranges=ranges)
    label = name or ("%s offset %+.2f" % (source.Label, float(offset)))
    obj = make_infra_alignment(name="InfraAlignment",
                               alignment_type=source.AlignmentType
                               if source.AlignmentType in ("Alignment", "Structure")
                               else "Alignment")
    attach_view_provider(obj)
    obj.Label = label
    ensure_derived_properties(obj)
    obj.BaseOffset = float(base)
    obj.OffsetZones = json.dumps(zones)
    obj.StartStation = source_start(source)
    obj.SourceAlignment = source
    # style: same family as the source, but drawn dashed so it reads as derived
    try:
        obj.LineColor = tuple(source.LineColor)
        obj.LineStyle = "Dash"
    except Exception:
        pass
    obj.Document.recompute()
    return obj


def detach(obj, mode, s1=None, ranges=None):
    """Freeze parts of a derived alignment (absolute stations).

    mode: "whole" | "after" | "before" | "ranges".
    "whole" turns it into an ordinary, independent alignment with editable
    PI points. Returns the list of frozen local ranges (or None for "whole").
    """
    if not is_derived(obj):
        raise ValueError("alignment is not derived from another one")
    source = obj.SourceAlignment
    src_elems = deserialize_elements(source.Elements or "")
    start = source_start(source)
    total = src_elems[-1].station_end if src_elems else 0.0

    if mode == "whole":
        make_independent(obj)
        return None

    abs_ranges = ranges
    if mode in ("after", "before"):
        s1 = float(s1) - start
    else:
        abs_ranges = [(a - start, b - start) for a, b in (ranges or [])]
    wanted = OG.detach_spec(mode, total, s1=s1, ranges=abs_ranges)

    zones = _local_zones(_load(obj.OffsetZones, []), start)
    frozen = _local_frozen(_load(obj.DetachedParts, []), start)
    new = OG.detach_ranges(src_elems, zones, float(obj.BaseOffset), frozen,
                           wanted)
    if len(wanted) == 1 and wanted[0][0] <= 1e-6 and wanted[0][1] >= total - 1e-6:
        make_independent(obj)
        return None
    absolute = [{"from": f["from"] + start, "to": f["to"] + start,
                 "elements": f["elements"]} for f in new]
    obj.DetachedParts = json.dumps(absolute)
    obj.Document.recompute()
    return wanted


def make_independent(obj):
    """Cut the link: the current geometry becomes ordinary PI points."""
    from FreeCAD import Vector
    elems = build_derived_elements(obj) or []
    pts, curves = OG.elements_to_points_curves(elems)
    obj.SourceAlignment = None
    obj.OffsetZones = "[]"
    obj.DetachedParts = "[]"
    obj.BaseOffset = 0.0
    obj.Points = [Vector(p.x, p.y, p.z) for p in pts]
    obj.CurveParams = json.dumps(curves) if curves else ""
    try:
        obj.LineStyle = "Solid"
    except Exception:
        pass
    obj.Document.recompute()


def dependents_of(alignment):
    """Derived alignments whose source is `alignment`."""
    doc = getattr(alignment, "Document", None)
    if doc is None:
        return []
    return [o for o in doc.Objects
            if "SourceAlignment" in getattr(o, "PropertiesList", [])
            and o.SourceAlignment is not None
            and o.SourceAlignment.Name == alignment.Name]
