# -*- coding: utf-8 -*-
# Infrastructure Workbench - CrossSection/CrossSectionFeature.py
#
# CrossSection - a cutting plane perpendicular (or angled) to an alignment axis.
#
# Each section is defined by:
#   ParentAlignment - the InfraAlignment object it belongs to
#   Station         - distance along axis (meters)
#   Angle           - rotation from perpendicular (degrees, default 0 = orthogonal)
#   Width           - half-width left and right for visualization (meters)
#
# The section plane is computed by CoordinateManager:
#   origin = point on axis at station
#   normal = rotated normal vector (accounts for Angle)
#
# Geometry (Shape) is a flat rectangle representing the cut plane,
# useful for visualization and intersection with 3D model.

import math
import FreeCAD as App
import Part
from FreeCAD import Vector

from CrossSection.SectionTools import ensure_section_properties


class CrossSectionFeature:
    """
    FeaturePython object representing a cross-section cut plane.
    Orthogonal to axis by default; Angle property allows skewed sections.
    """

    PROXY_TYPE = "CrossSectionFeature"

    def __init__(self, obj):
        obj.Proxy = self

        # -- Parent alignment -----------------------------------------------------
        obj.addProperty(
            "App::PropertyLink",
            "ParentAlignment",
            "CrossSection",
            "InfraAlignment axis this section belongs to"
        )
        obj.ParentAlignment = None

        # -- Station on axis ------------------------------------------------------
        obj.addProperty(
            "App::PropertyFloat",
            "Station",
            "CrossSection",
            "Station along alignment axis (meters)"
        )
        obj.Station = 0.0

        # -- Angle from perpendicular ---------------------------------------------
        # 0 degrees = strictly orthogonal to axis (default)
        # Positive = rotated clockwise looking from above
        obj.addProperty(
            "App::PropertyAngle",
            "Angle",
            "CrossSection",
            "Rotation from perpendicular (degrees). 0 = orthogonal to axis."
        )
        obj.Angle = 0.0

        # -- Visualization width --------------------------------------------------
        obj.addProperty(
            "App::PropertyFloat",
            "HalfWidth",
            "CrossSection",
            "Half-width of section plane for visualization (meters)"
        )
        obj.HalfWidth = 20.0

        # -- Visualization height -------------------------------------------------
        obj.addProperty(
            "App::PropertyFloat",
            "HalfHeight",
            "CrossSection",
            "Half-height of section plane for visualization (meters)"
        )
        obj.HalfHeight = 10.0

        # -- Read-only: station label ---------------------------------------------
        obj.addProperty(
            "App::PropertyString",
            "StationLabel",
            "CrossSection",
            "Formatted station label (read-only)"
        )
        obj.setEditorMode("StationLabel", 1)  # 1 = read-only in property panel
        obj.StationLabel = "PK 0+00.00"

        ensure_section_properties(obj)

    # -------------------------------------------------------------------------

    def execute(self, obj):
        """
        Rebuild section plane geometry.
        Called by FreeCAD on recompute().

        Builds a rectangular Face representing the cut plane.
        Rectangle is centered at axis point, oriented by section normal.
        """
        parent = obj.ParentAlignment

        if parent is None:
            obj.Shape = Part.Shape()
            return

        if not hasattr(parent, "Points") or len(parent.Points) < 2:
            obj.Shape = Part.Shape()
            return

        try:
            from CoordinateManager.CoordinateManager import CoordinateManager
            cm = CoordinateManager(parent)

            ensure_section_properties(obj)
            station    = float(obj.Station)
            angle_deg  = float(obj.Angle)

            # Update station label
            obj.StationLabel = cm.station_label(station)

            # Origin: point on axis at this station
            origin = cm.point_on_axis(station)

            # Section normal = axis normal rotated by Angle around Z axis
            base_normal = cm.normal_at_station(station)
            normal = _rotate_vector_z(base_normal, angle_deg)

            # The section line lies ACROSS the road: the right-hand normal
            # (turned by the skew angle); n > 0 is to the right
            across = normal

            # Up direction
            up = Vector(0.0, 0.0, 1.0)

            # The rectangle of the section: boundaries left / right and ZMin..ZMax
            wl, wr = float(obj.WidthLeft), float(obj.WidthRight)
            z0, z1 = float(obj.ZMin), float(obj.ZMax)
            p1 = origin + across * (-wl) + up * z0 - Vector(0, 0, origin.z)
            p2 = origin + across * ( wr) + up * z0 - Vector(0, 0, origin.z)
            p3 = origin + across * ( wr) + up * z1 - Vector(0, 0, origin.z)
            p4 = origin + across * (-wl) + up * z1 - Vector(0, 0, origin.z)

            # Build face from wire
            wire = Part.makePolygon([p1, p2, p3, p4, p1])
            face = Part.Face(wire)
            obj.Shape = face

        except Exception as e:
            App.Console.PrintError(
                "[CrossSection] Geometry error at station %.2f: %s\n"
                % (obj.Station, str(e))
            )
            obj.Shape = Part.Shape()

    # -------------------------------------------------------------------------
    #  Geometry query methods
    # -------------------------------------------------------------------------

    def get_plane(self, obj):
        """
        Return the section plane as (origin, normal) tuple.

        Returns:
            (origin: Vector, normal: Vector) in World CS
            Both are unit-length / position vectors.
            Returns (None, None) if parent alignment is not set.
        """
        parent = obj.ParentAlignment
        if parent is None or len(parent.Points) < 2:
            return (None, None)

        try:
            from CoordinateManager.CoordinateManager import CoordinateManager
            cm = CoordinateManager(parent)

            origin     = cm.point_on_axis(float(obj.Station))
            base_norm  = cm.normal_at_station(float(obj.Station))
            normal     = _rotate_vector_z(base_norm, float(obj.Angle))
            return (origin, normal)

        except Exception as e:
            App.Console.PrintError(
                "[CrossSection] get_plane error: %s\n" % str(e)
            )
            return (None, None)

    def get_cut_wire(self, obj, shape):
        """
        Intersect the section plane with a given Part.Shape.

        Parameters:
            obj   - this CrossSection FreeCAD object
            shape - Part.Shape to cut (e.g. terrain surface, structure body)

        Returns:
            Part.Shape (compound of edges) or None if no intersection.

        Usage:
            wire = cs_feature.get_cut_wire(cs_obj, bridge_obj.Shape)
        """
        origin, normal = self.get_plane(obj)
        if origin is None:
            return None

        try:
            # FreeCAD Part section: shape.section(plane_face)
            plane_face = obj.Shape
            if plane_face.isNull():
                return None

            result = shape.section(plane_face)
            if result.isNull():
                return None

            return result

        except Exception as e:
            App.Console.PrintError(
                "[CrossSection] get_cut_wire error: %s\n" % str(e)
            )
            return None

    def get_station_label(self, obj):
        """Return formatted station label string."""
        parent = obj.ParentAlignment
        if parent is None or len(parent.Points) < 2:
            return "PK -"
        try:
            from CoordinateManager.CoordinateManager import CoordinateManager
            cm = CoordinateManager(parent)
            return cm.station_label(float(obj.Station))
        except Exception:
            return "PK ?"

    # -------------------------------------------------------------------------

    def onChanged(self, obj, prop):
        """
        Called when any property changes.
        Update StationLabel when Station changes.
        """
        if prop in ("Station", "ParentAlignment"):
            try:
                parent = obj.ParentAlignment
                if parent and len(parent.Points) >= 2:
                    from CoordinateManager.CoordinateManager import CoordinateManager
                    cm = CoordinateManager(parent)
                    obj.StationLabel = cm.station_label(float(obj.Station))
            except Exception:
                pass

    def __getstate__(self):
        return {"type": self.PROXY_TYPE}

    def __setstate__(self, state):
        pass


# -------------------------------------------------------------------------
#  Private helpers
# -------------------------------------------------------------------------

def _rotate_vector_z(v, angle_deg):
    """
    Rotate vector v around Z axis by angle_deg degrees.
    Used to apply section Angle to the base normal.
    """
    rad = math.radians(angle_deg)
    cos_a = math.cos(rad)
    sin_a = math.sin(rad)
    return Vector(
        v.x * cos_a - v.y * sin_a,
        v.x * sin_a + v.y * cos_a,
        v.z
    )


# -------------------------------------------------------------------------
#  Factory function
# -------------------------------------------------------------------------

def make_cross_section(
    parent_alignment,
    station=0.0,
    angle=0.0,
    name="CrossSection"
):
    """
    Create a CrossSection object attached to an InfraAlignment.

    Args:
        parent_alignment - InfraAlignment FreeCAD object
        station          - station along axis (meters)
        angle            - skew angle from perpendicular (degrees), default 0
        name             - object name in FreeCAD tree

    Returns:
        FreeCAD object with CrossSectionFeature proxy

    Example:
        cs = make_cross_section(alignment_obj, station=150.0)
        cs = make_cross_section(alignment_obj, station=300.0, angle=15.0)
    """
    doc = App.ActiveDocument
    if not doc:
        raise RuntimeError("[CrossSection] No active document")

    obj = doc.addObject("Part::FeaturePython", name)
    CrossSectionFeature(obj)

    obj.ParentAlignment = parent_alignment
    obj.Station         = station
    obj.Angle           = angle

    App.Console.PrintLog(
        "[CrossSection] Created '%s' station=%.2f angle=%.1f\n"
        % (name, station, angle)
    )
    return obj
