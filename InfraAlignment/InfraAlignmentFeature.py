# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraAlignment/InfraAlignmentFeature.py
#
# Alignment axis object: parametric road/structure centerline.
#
# Architecture (mirrors Civil 3D / Topomatic Robur approach):
#   - User input:  Points (VectorList) - PI points clicked by the user
#   - Geometry:    Elements (JSON PropertyString) - segment table built from Points
#   - Shape:       Part.Wire - discretized polyline for 3D display
#
# Element table (Elements property) stores one record per geometry element:
#   Line, Arc, Clothoid - see InfraAlignment/AlignmentElements.py
#
# Currently only LineElements are built from Points.
# Arc/Clothoid support requires additional PI curve parameters (future UI).
#
# Two alignment subtypes:
#   "Alignment" - main road axis with independent stationing (StartStation)
#   "Structure" - secondary axis tied to a parent Alignment by station range + offset
#
# Migration: old documents saved with AlignmentType="Route" are silently
# upgraded to "Alignment" on first execute().

import json
import FreeCAD as App
import Part
from FreeCAD import Vector

from InfraAlignment.AlignmentElements import (
    build_elements_from_points,
    build_elements_with_curves,
    serialize_elements,
    deserialize_elements,
)
from InfraAlignment.AlignmentStyle import ensure_style_properties
from InfraAlignment import Gaps as GP
from InfraAlignment.DerivedAlignment import (
    ensure_derived_properties, build_derived_elements, is_derived,
    source_start,
)


class InfraAlignmentFeature:
    """
    FeaturePython proxy for an alignment axis object.

    Geometry is defined by a list of PI points (Points property).
    execute() builds the AlignmentElement table and stores it in Elements (JSON).
    All coordinate math is delegated to CoordinateManager / AlignmentElements.
    """

    PROXY_TYPE = "InfraAlignmentFeature"

    TYPE_ALIGNMENT = "Alignment"
    TYPE_STRUCTURE = "Structure"

    def __init__(self, obj):
        obj.Proxy = self

        # -- Subtype ----------------------------------------------------------
        obj.addProperty(
            "App::PropertyEnumeration",
            "AlignmentType",
            "InfraAlignment",
            "Axis subtype: Alignment (main road axis) or Structure"
        )
        obj.AlignmentType = [self.TYPE_ALIGNMENT, self.TYPE_STRUCTURE]

        # -- PI points (primary user input) -----------------------------------
        obj.addProperty(
            "App::PropertyVectorList",
            "Points",
            "InfraAlignment",
            "PI points in World CS (click-placed by user)"
        )
        obj.Points = []

        # -- Computed geometry (read-only) ------------------------------------
        obj.addProperty(
            "App::PropertyLength",
            "TotalLength",
            "InfraAlignment",
            "Total axis length (sum of all elements)"
        )
        obj.TotalLength = 0.0
        obj.setEditorMode("TotalLength", 1)  # read-only in panel

        obj.addProperty(
            "App::PropertyString",
            "Elements",
            "InfraAlignment",
            "JSON element table: Lines, Arcs, Clothoids (computed, do not edit)"
        )
        obj.Elements = "[]"
        obj.setEditorMode("Elements", 1)

        obj.addProperty(
            "App::PropertyString",
            "CurveParams",
            "InfraAlignment",
            "JSON arc/curve parameters per PI index: {pi_idx: {type, radius}}"
        )
        obj.CurveParams = ""

        # -- Alignment-specific properties ------------------------------------
        obj.addProperty(
            "App::PropertyBool",
            "EnableStationing",
            "Alignment",
            "Enable stationing system (PK labels)"
        )
        obj.EnableStationing = True

        obj.addProperty(
            "App::PropertyFloat",
            "StartStation",
            "Alignment",
            "Start station value (meters from project origin, default 0)"
        )
        obj.StartStation = 0.0

        # -- Structure-specific properties ------------------------------------
        obj.addProperty(
            "App::PropertyLink",
            "ParentAlignment",
            "Structure",
            "Parent Alignment axis this structure is referenced to"
        )
        obj.ParentAlignment = None

        obj.addProperty(
            "App::PropertyFloat",
            "StationStart",
            "Structure",
            "Start station on parent alignment (meters)"
        )
        obj.StationStart = 0.0

        obj.addProperty(
            "App::PropertyFloat",
            "StationEnd",
            "Structure",
            "End station on parent alignment (meters)"
        )
        obj.StationEnd = 0.0

        obj.addProperty(
            "App::PropertyFloat",
            "Offset",
            "Structure",
            "Lateral offset from parent axis (meters, + right, - left)"
        )
        obj.Offset = 0.0

        # -- Display style (saved with the document) --------------------------
        ensure_style_properties(obj)

        # -- Derived (offset) alignment: link to the parent + zones -----------
        ensure_derived_properties(obj)
        ensure_gap_property(obj)

    # -------------------------------------------------------------------------
    #  FreeCAD recompute
    # -------------------------------------------------------------------------

    def execute(self, obj):
        """
        Rebuild geometry from Points list.
        Called by FreeCAD on every recompute().

        Steps:
          1. Build AlignmentElement list from Points
          2. Store serialized elements in Elements property
          3. Build Part.Wire from element end-points for 3D Shape
          4. Update TotalLength
        """
        # Migration: old documents may still have "Route" enum value
        _migrate_alignment_type(obj)

        # Migration: documents saved before the style existed get its properties
        try:
            ensure_style_properties(obj)
        except Exception as e:
            App.Console.PrintWarning(
                "[InfraAlignment] Style properties not added: %s\n" % str(e)
            )

        # Documents saved before derived alignments existed
        try:
            ensure_derived_properties(obj)
        except Exception as e:
            App.Console.PrintWarning(
                "[InfraAlignment] Derived properties not added: %s\n" % str(e)
            )

        ensure_gap_property(obj)
        if is_derived(obj):
            self._execute_derived(obj)
            return

        points = obj.Points
        if not points or len(points) < 2:
            obj.Shape      = Part.Shape()
            obj.TotalLength = 0.0
            obj.Elements   = "[]"
            return

        try:
            # Parse curve params if available
            curve_params = {}
            if hasattr(obj, "CurveParams") and obj.CurveParams:
                try:
                    curve_params = json.loads(obj.CurveParams)
                except Exception:
                    pass

            if curve_params:
                elements = build_elements_with_curves(points, curve_params)
                arc_count = sum(1 for e in elements if e.element_type == "Arc")
                App.Console.PrintMessage(
                    "[InfraAlignment] %d elements built (%d arcs)\n" % (len(elements), arc_count)
                )
            else:
                elements = build_elements_from_points(points)

            # Deleted figures (gaps): drop the straights on the gap segments
            gaps = gaps_of(obj)
            if gaps:
                elements = GP.drop_gap_lines(
                    elements, [(p.x, p.y) for p in points], gaps)

            if not elements:
                obj.Shape       = Part.Shape()
                obj.TotalLength  = 0.0
                obj.Elements    = "[]"
                return

            # Serialize element table
            obj.Elements = serialize_elements(elements)

            # Build Part.Wire(s) from element start/end points - one wire per
            # connected piece (a gap ends a piece).
            # For Line elements this is exact; for arcs a discretized polyline is used
            wires = []
            for piece in GP.chain_pieces(elements):
                wire_pts = _collect_wire_points(piece)
                edges = []
                for i in range(len(wire_pts) - 1):
                    p1 = wire_pts[i]
                    p2 = wire_pts[i + 1]
                    if (Vector(p2) - Vector(p1)).Length > 1e-6:
                        edges.append(Part.makeLine(
                            Vector(p1.x, p1.y, 0.0),
                            Vector(p2.x, p2.y, 0.0),
                        ))
                if edges:
                    wires.append(Part.Wire(edges))

            if not wires:
                obj.Shape = Part.Shape()
            elif len(wires) == 1:
                obj.Shape = wires[0]
            else:
                obj.Shape = Part.makeCompound(wires)

            obj.TotalLength = elements[-1].station_end

        except Exception as e:
            App.Console.PrintError(
                "[InfraAlignment] Geometry build error: %s\n" % str(e)
            )
            obj.Shape       = Part.Shape()
            obj.TotalLength  = 0.0
            obj.Elements    = "[]"

    def _execute_derived(self, obj):
        """Rebuild an offset alignment from its source (see DerivedAlignment)."""
        try:
            elements = build_derived_elements(obj)
            if not elements:
                obj.Shape = Part.Shape()
                obj.TotalLength = 0.0
                obj.Elements = "[]"
                return
            src_start = source_start(obj.SourceAlignment)
            if abs(float(obj.StartStation) - src_start) > 1e-9:
                obj.StartStation = src_start
            obj.Elements = serialize_elements(elements)

            wire_pts = _collect_wire_points(elements)
            edges = []
            for i in range(len(wire_pts) - 1):
                p1, p2 = wire_pts[i], wire_pts[i + 1]
                if (Vector(p2) - Vector(p1)).Length > 1e-6:
                    edges.append(Part.makeLine(Vector(p1.x, p1.y, 0.0),
                                               Vector(p2.x, p2.y, 0.0)))
            obj.Shape = Part.Wire(edges) if edges else Part.Shape()
            obj.TotalLength = elements[-1].station_end

            # Points of a derived alignment are display-only (vertices of the
            # element chain): the plan draws and measures from them.
            shown = [Vector(wire_pts[0].x, wire_pts[0].y, 0.0)]
            for e in elements:
                q = e.point_at(e.length)
                shown.append(Vector(q.x, q.y, 0.0))
            old = list(obj.Points)
            if (len(old) != len(shown) or
                    any((a - b).Length > 1e-9 for a, b in zip(old, shown))):
                obj.Points = shown
        except Exception as e:
            App.Console.PrintError(
                "[InfraAlignment] Derived geometry error: %s\n" % str(e)
            )
            obj.Shape = Part.Shape()
            obj.TotalLength = 0.0
            obj.Elements = "[]"

    # -------------------------------------------------------------------------
    #  Serialization
    # -------------------------------------------------------------------------

    def __getstate__(self):
        return {"type": self.PROXY_TYPE}

    def __setstate__(self, state):
        pass


# -------------------------------------------------------------------------
#  Private helpers
# -------------------------------------------------------------------------

def ensure_gap_property(obj):
    """Gaps: JSON list of segment indices whose figure was deleted (an
    alignment with gaps is being edited; see InfraAlignment/Gaps.py)."""
    if "Gaps" not in obj.PropertiesList:
        obj.addProperty("App::PropertyString", "Gaps", "InfraAlignment",
                        "JSON list of segment indices whose figure was deleted")
        obj.Gaps = ""


def gaps_of(obj):
    try:
        v = json.loads(obj.Gaps) if obj.Gaps else []
        return GP.valid_gaps([int(b) for b in v], len(obj.Points))
    except Exception:
        return []


def _migrate_alignment_type(obj):
    """
    Upgrade AlignmentType="Route" (pre-0.2 documents) to "Alignment".
    Safe to call on every execute() - no-op if already migrated.
    """
    try:
        if obj.AlignmentType == "Route":
            # Re-set enum list to include both values during migration
            obj.AlignmentType = ["Alignment", "Structure", "Route"]
            obj.AlignmentType = "Alignment"
            obj.AlignmentType = ["Alignment", "Structure"]
            App.Console.PrintLog(
                "[InfraAlignment] Migrated AlignmentType Route -> Alignment "
                "for '%s'\n" % obj.Label
            )
    except Exception:
        pass


def _collect_wire_points(elements):
    """
    Collect ordered world points from elements for Part.Wire construction.
    LineElements: just start + end.
    ArcElements:  discretized into short chords (1 degree steps).
    """
    pts = []
    for elem in elements:
        from InfraAlignment.AlignmentElements import LineElement, ArcElement
        if isinstance(elem, LineElement):
            if not pts:
                pts.append(elem.start_pt)
            pts.append(elem.end_pt)
        elif isinstance(elem, ArcElement):
            # Discretize arc at ~1 degree steps (min 2 points)
            steps = max(2, int(math.degrees(elem._delta_angle)))
            if not pts:
                pts.append(elem.point_at(0.0))
            for k in range(1, steps + 1):
                s_local = elem.length * k / steps
                pts.append(elem.point_at(s_local))
        elif elem.element_type == "Clothoid":
            samples = elem.sample()
            if not pts:
                pts.append(samples[0])
            pts.extend(samples[1:])
        else:
            # For unknown elements: just use start point
            if not pts:
                pts.append(elem.point_at(0.0))
    return pts


import math


# -------------------------------------------------------------------------
#  Factory function
# -------------------------------------------------------------------------

def make_infra_alignment(name="InfraAlignment", alignment_type="Alignment"):
    """
    Create an InfraAlignment object in the active document.

    Args:
        name           - object name in FreeCAD tree
        alignment_type - "Alignment" (main axis) or "Structure"

    Returns:
        FreeCAD object with InfraAlignmentFeature proxy

    Example:
        obj = make_infra_alignment("MainRoad", "Alignment")
        obj = make_infra_alignment("BridgeAxis", "Structure")
    """
    doc = App.ActiveDocument
    if not doc:
        doc = App.newDocument("Infrastructure")

    obj = doc.addObject("Part::FeaturePython", name)
    InfraAlignmentFeature(obj)
    obj.AlignmentType = alignment_type
    if alignment_type == InfraAlignmentFeature.TYPE_STRUCTURE:
        from InfraAlignment.AlignmentStyle import STRUCTURE_COLOR
        obj.LineColor = STRUCTURE_COLOR

    # every alignment gets its development space (s, z): where profiles are
    # drawn and intersections with objects are shown
    try:
        from InfraProfile.ProfileSpace import ensure_profile_space
        ensure_profile_space(obj)
    except Exception as e:
        App.Console.PrintWarning("[InfraAlignment] development space not "
                                 "created: %s\n" % str(e))

    App.Console.PrintLog(
        "[InfraAlignment] Created '%s' type='%s'\n" % (name, alignment_type)
    )
    return obj
