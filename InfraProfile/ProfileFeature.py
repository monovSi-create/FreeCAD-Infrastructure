# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraProfile/ProfileFeature.py
#
# Profile - longitudinal profile geometry drawn in the (s, z) space of a
# parent horizontal axis (InfraAlignment). Stored as a follower: the profile
# keeps PVI points in alignment coordinates (s, z) and rebuilds its 3D wire
# from the parent axis on every recompute. While the parent axis exists the
# profile bends along it ("paper bent along the route"). When the parent axis
# is deleted, the profile is baked: its world XYZ points are frozen into
# BakedPoints, Baked is set True and ParentAxis is cleared, so the wire keeps
# its last shape independently.
#
# Geometry (v0.1): open 3D polyline through PVI points. Vertical curves (arcs
# between grades) are a future extension - PVIPoints will then feed an
# Elements table the same way the horizontal axis does.
#
# Coordinate convention:
#   PVIPoints store (s, z, 0): s = station along parent axis, z = elevation.
#   n is always 0 relative to the parent axis (a profile rides its own axis;
#   any lateral offset is encoded in the axis itself, e.g. an offset axis).

import json
import FreeCAD as App
import Part
from FreeCAD import Vector


class ProfileFeature:
    """
    Proxy for a longitudinal profile object.

    A profile belongs to one parent horizontal axis and lives in that axis'
    (s, z) space. The 3D shape is recomputed from the parent unless the
    profile has been baked (parent removed), in which case it is rebuilt
    from frozen world points.

    Primary user input:
        PVIPoints - list of (s, z, 0) points placed in the Profile View.

    Usage:
        obj = make_profile(parent_axis, name="DesignLine")
        obj.PVIPoints = [Vector(0, 12.0, 0), Vector(100, 13.5, 0)]
        App.ActiveDocument.recompute()
    """

    PROXY_TYPE = "ProfileFeature"

    def __init__(self, obj):
        obj.Proxy = self
        self._add_properties(obj)

    # -------------------------------------------------------------------------
    #  Properties
    # -------------------------------------------------------------------------

    def _add_properties(self, obj):
        # -- Link to the parent horizontal axis (None once baked) -------------
        obj.addProperty(
            "App::PropertyLink",
            "ParentAxis",
            "Profile",
            "Horizontal axis whose (s, z) space this profile lives in"
        )

        # -- PVI points in alignment coordinates (s, z, 0) - primary input ----
        obj.addProperty(
            "App::PropertyVectorList",
            "PVIPoints",
            "Profile",
            "Profile vertices in alignment coords: x=station s, y=elevation z"
        )

        # -- Baked state ------------------------------------------------------
        obj.addProperty(
            "App::PropertyBool",
            "Baked",
            "Profile",
            "True when the parent axis was deleted and geometry is frozen"
        )
        obj.Baked = False

        # -- Frozen world points used only when Baked is True -----------------
        obj.addProperty(
            "App::PropertyVectorList",
            "BakedPoints",
            "Profile",
            "Frozen world (X, Y, Z) points - valid only when Baked is True"
        )
        obj.setEditorMode("BakedPoints", 1)  # read-only in property panel

        # -- Read-only: 3D length of the profile polyline ---------------------
        obj.addProperty(
            "App::PropertyFloat",
            "Length3D",
            "Profile",
            "Total 3D length of the profile polyline (meters, read-only)"
        )
        obj.setEditorMode("Length3D", 1)
        obj.Length3D = 0.0

    # -------------------------------------------------------------------------
    #  Recompute
    # -------------------------------------------------------------------------

    def execute(self, obj):
        """
        Rebuild the 3D wire.

        Follower mode (Baked is False): map each PVI (s, z) to a world point
        via the parent axis CoordinateManager, then build an open polyline.

        Baked mode (Baked is True): build the polyline directly from the
        frozen BakedPoints, ignoring the (now missing) parent axis.
        """
        world_pts = self._world_points(obj)

        if len(world_pts) < 2:
            obj.Shape = Part.Shape()
            obj.Length3D = 0.0
            return

        try:
            wire = Part.makePolygon(world_pts)
            obj.Shape = wire
            obj.Length3D = float(wire.Length)
        except Exception as e:
            App.Console.PrintError(
                "[Profile] Geometry error: %s\n" % str(e)
            )
            obj.Shape = Part.Shape()
            obj.Length3D = 0.0

    def _world_points(self, obj):
        """Return the list of world Vectors for the polyline."""
        if obj.Baked:
            return list(obj.BakedPoints)

        parent = obj.ParentAxis
        if parent is None or not hasattr(parent, "Points"):
            return []

        try:
            from CoordinateManager.CoordinateManager import CoordinateManager
            cm = CoordinateManager(parent)
        except Exception as e:
            App.Console.PrintWarning(
                "[Profile] CoordinateManager error: %s\n" % str(e)
            )
            return []

        world_pts = []
        for pvi in obj.PVIPoints:
            s = float(pvi.x)
            z = float(pvi.y)
            try:
                # n = 0: profile rides its own axis; offset lives in the axis
                world_pts.append(cm.station_to_world(s, 0.0, z))
            except Exception:
                continue
        return world_pts

    # -------------------------------------------------------------------------
    #  Baking
    # -------------------------------------------------------------------------

    def bake(self, obj):
        """
        Freeze the current follower geometry into world coordinates.

        Called from the parent axis ViewProvider.onDelete BEFORE the axis is
        removed (while its geometry is still valid). After baking the profile
        is self-contained: Baked = True, BakedPoints filled, ParentAxis None.

        Safe to call more than once - a baked profile is left untouched.
        """
        if obj.Baked:
            return

        world_pts = self._world_points(obj)
        if len(world_pts) < 2:
            App.Console.PrintWarning(
                "[Profile] bake: profile '%s' has no valid geometry, "
                "baking empty\n" % obj.Label
            )

        obj.BakedPoints = world_pts
        obj.Baked = True
        obj.ParentAxis = None
        App.Console.PrintLog(
            "[Profile] Baked '%s' (%d points)\n"
            % (obj.Label, len(world_pts))
        )

    # -------------------------------------------------------------------------
    #  Change notification
    # -------------------------------------------------------------------------

    def onChanged(self, obj, prop):
        """Notify the view bus when geometry-affecting properties change."""
        if prop in ("PVIPoints", "ParentAxis", "Baked"):
            self._notify_bus(obj)

    def _notify_bus(self, obj):
        try:
            from Views.ViewSyncBus import get_bus, ViewEvent
            get_bus().publish(ViewEvent(
                "profile_changed", source=self, profile=obj
            ))
        except Exception:
            pass  # bus not available (e.g. during document load)

    # -------------------------------------------------------------------------
    #  Serialization
    # -------------------------------------------------------------------------

    def __getstate__(self):
        return {"type": self.PROXY_TYPE}

    def __setstate__(self, state):
        return None


# -------------------------------------------------------------------------
#  Factory
# -------------------------------------------------------------------------

def make_profile(parent_axis, name="Profile"):
    """
    Create a Profile object bound to a parent horizontal axis.

    Args:
        parent_axis - InfraAlignment object the profile lives on
        name        - internal object name

    Returns:
        the new FreeCAD object (call attach_view_provider on it next)
    """
    doc = App.ActiveDocument
    if doc is None:
        raise RuntimeError("[Profile] No active document")

    obj = doc.addObject("Part::FeaturePython", name)
    ProfileFeature(obj)
    obj.ParentAxis = parent_axis

    # attach_view_provider(obj) is called by the command layer after creation
    return obj


def is_profile(obj):
    """Return True if obj is a Profile feature."""
    return (
        hasattr(obj, "Proxy") and
        getattr(obj.Proxy, "PROXY_TYPE", "") == ProfileFeature.PROXY_TYPE
    )
