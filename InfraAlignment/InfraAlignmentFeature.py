# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraAlignment/InfraAlignmentFeature.py
#
# Single axis class covering two types:
#   "Route"     - main alignment with stationing and offsets
#   "Structure" - structure axis tied to a parent alignment (station, offset)

import FreeCAD as App
import Part
from FreeCAD import Vector


class InfraAlignmentFeature:
    """
    FeaturePython object for Infrastructure axis.
    Stores geometry as Part.Wire (polyline in World CS).
    All coordinates are in World CS (X, Y, Z).
    Transformations to alignment CS are handled by CoordinateManager.
    """

    PROXY_TYPE = "InfraAlignmentFeature"

    # Human-readable type labels (used in UI combo box)
    TYPE_ROUTE     = "Route"
    TYPE_STRUCTURE = "Structure"

    def __init__(self, obj):
        obj.Proxy = self

        # -- Type -----------------------------------------------------------------
        obj.addProperty(
            "App::PropertyEnumeration",
            "AlignmentType",
            "InfraAlignment",
            "Axis type: Route or Structure"
        )
        obj.AlignmentType = [self.TYPE_ROUTE, self.TYPE_STRUCTURE]

        # -- Common properties ----------------------------------------------------
        obj.addProperty(
            "App::PropertyVectorList",
            "Points",
            "InfraAlignment",
            "Axis points in World CS (X, Y, Z)"
        )
        obj.Points = []

        obj.addProperty(
            "App::PropertyLength",
            "TotalLength",
            "InfraAlignment",
            "Total axis length"
        )
        obj.TotalLength = 0.0

        # -- Route properties -----------------------------------------------------
        obj.addProperty(
            "App::PropertyBool",
            "EnableStationing",
            "Route",
            "Enable stationing system"
        )
        obj.EnableStationing = True

        obj.addProperty(
            "App::PropertyFloat",
            "StartStation",
            "Route",
            "Start station value (meters)"
        )
        obj.StartStation = 0.0

        # -- Structure properties -------------------------------------------------
        obj.addProperty(
            "App::PropertyLink",
            "ParentAlignment",
            "Structure",
            "Parent route alignment"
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

    # -------------------------------------------------------------------------

    def execute(self, obj):
        """Rebuild Shape from Points list. Called by FreeCAD on recompute()."""
        points = obj.Points

        if not points or len(points) < 2:
            obj.Shape = Part.Shape()
            obj.TotalLength = 0.0
            return

        try:
            edges = []
            for i in range(len(points) - 1):
                p1 = Vector(points[i].x, points[i].y, 0.0)
                p2 = Vector(points[i + 1].x, points[i+1].y, 0.0)
                if (p2 - p1).Length > 1e-6:
                    edges.append(Part.makeLine(p1, p2))

            if not edges:
                obj.Shape = Part.Shape()
                obj.TotalLength = 0.0
                return

            wire = Part.Wire(edges)
            obj.Shape = wire
            obj.TotalLength = wire.Length

        except Exception as e:
            App.Console.PrintError(
                "[InfraAlignment] Geometry build error: %s\n" % str(e)
            )
            obj.Shape = Part.Shape()
            obj.TotalLength = 0.0

    # -------------------------------------------------------------------------
    #  Stationing methods (used internally by CoordinateManager)
    # -------------------------------------------------------------------------

    def get_point_at_station(self, obj, station):
        """Return world point on axis at given station (meters from start)."""
        points = obj.Points
        if not points or len(points) < 2:
            raise ValueError("Axis has no points")

        dist = 0.0
        for i in range(len(points) - 1):
            p1 = Vector(points[i])
            p2 = Vector(points[i + 1])
            seg_len = (p2 - p1).Length
            if seg_len < 1e-6:
                continue
            if dist + seg_len >= station:
                t = (station - dist) / seg_len
                return p1 + (p2 - p1) * t
            dist += seg_len

        return Vector(points[-1])

    def get_tangent_at_station(self, obj, station):
        """Return unit tangent vector at given station."""
        points = obj.Points
        if not points or len(points) < 2:
            raise ValueError("Axis has no points")

        dist = 0.0
        for i in range(len(points) - 1):
            p1 = Vector(points[i])
            p2 = Vector(points[i + 1])
            seg = p2 - p1
            seg_len = seg.Length
            if seg_len < 1e-6:
                continue
            if dist + seg_len >= station:
                return seg.normalize()
            dist += seg_len

        p1 = Vector(points[-2])
        p2 = Vector(points[-1])
        return (p2 - p1).normalize()

    def get_normal_at_station(self, obj, station):
        """Return unit right-hand normal (perpendicular in XY plane) at station."""
        tangent = self.get_tangent_at_station(obj, station)
        return Vector(-tangent.y, tangent.x, 0).normalize()

    def get_station_from_point(self, obj, point):
        """
        Find nearest point on axis and return (station, offset, z).
            station - projected distance along axis
            offset  - signed lateral distance (+ right, - left)
            z       - point elevation
        """
        points = obj.Points
        if not points or len(points) < 2:
            raise ValueError("Axis has no points")

        best_station = 0.0
        best_offset  = float("inf")
        best_sign    = 1.0
        cumulative   = 0.0

        for i in range(len(points) - 1):
            p1 = Vector(points[i])
            p2 = Vector(points[i + 1])
            seg = p2 - p1
            seg_len = seg.Length
            if seg_len < 1e-6:
                continue

            t = (point - p1).dot(seg) / (seg_len ** 2)
            t = max(0.0, min(1.0, t))
            proj = p1 + seg * t

            dist_xy = Vector(point.x - proj.x, point.y - proj.y, 0).Length

            if dist_xy < best_offset:
                best_offset  = dist_xy
                best_station = cumulative + t * seg_len
                normal = Vector(-seg.y, seg.x, 0).normalize()
                diff   = Vector(point.x - proj.x, point.y - proj.y, 0)
                best_sign = 1.0 if diff.dot(normal) >= 0 else -1.0

            cumulative += seg_len

        return (best_station, best_sign * best_offset, point.z)

    # -------------------------------------------------------------------------

    def __getstate__(self):
        return {"type": self.PROXY_TYPE}

    def __setstate__(self, state):
        pass


# -------------------------------------------------------------------------
#  Factory function
# -------------------------------------------------------------------------

def make_infra_alignment(name="InfraAlignment", alignment_type="Route"):
    """
    Create an InfraAlignment object in the active document.

    Args:
        name           - object name in FreeCAD tree
        alignment_type - "Route" or "Structure"

    Returns:
        FreeCAD object with InfraAlignmentFeature proxy

    Example:
        obj = make_infra_alignment("BridgeAxis", "Structure")
    """
    doc = App.ActiveDocument
    if not doc:
        doc = App.newDocument("Infrastructure")

    obj = doc.addObject("Part::FeaturePython", name)
    InfraAlignmentFeature(obj)
    obj.AlignmentType = alignment_type

    App.Console.PrintLog(
        "[InfraAlignment] Created '%s' type='%s'\n" % (name, alignment_type)
    )
    return obj
