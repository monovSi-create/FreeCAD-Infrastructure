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
import math

# Sampling: number of fine-grid steps across the profile span (for arcs).
_ARC_STEP_DEG = 2.0
_MIN_STEP   = 0.5  # meters

from InfraProfile.ProfileGeometry import (
    build_profile_chain, sample_pieces, KINDS, KIND_FUNCTION,
)
from InfraAlignment.AlignmentElements import serialize_elements


def ensure_profile_properties(obj):
    """Idempotent; upgrades profiles saved before kinds and vertical curves."""
    names = obj.PropertiesList
    if "ProfileKind" not in names:
        obj.addProperty(
            "App::PropertyEnumeration", "ProfileKind", "Profile",
            "Function: z = f(s), vertical jumps allowed. "
            "Polyline: any layout in the development plane")
        obj.ProfileKind = list(KINDS)
        obj.ProfileKind = KIND_FUNCTION
    try:
        from InfraProfile.ProfileStyle import ensure_style_properties
        ensure_style_properties(obj)
    except Exception as e:
        App.Console.PrintWarning("[Profile] style properties not added: %s" % str(e) + chr(10))
    if "Space" not in names:
        obj.addProperty("App::PropertyLink", "Space", "Profile",
                        "Development space (s, z) of the parent alignment")
    if "PVIGaps" not in names:
        obj.addProperty(
            "App::PropertyString", "PVIGaps", "Profile",
            "JSON list of segment indices whose figure was deleted "
            "(the profile is broken there)")
        obj.PVIGaps = ""
    if "PVICurves" not in names:
        obj.addProperty(
            "App::PropertyString", "PVICurves", "Profile",
            "JSON vertical curves per PVI index: {idx: {type, length|radius, "
            "spiral_in, spiral_out}}")
        obj.PVICurves = ""
    if "Elements" not in names:
        obj.addProperty(
            "App::PropertyString", "Elements", "Profile",
            "JSON planar element table (x = s, y = z), computed")
        obj.Elements = "[]"
        obj.setEditorMode("Elements", 1)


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

        ensure_profile_properties(obj)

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
        ensure_profile_properties(obj)
        pieces = self._world_pieces(obj)
        pieces = [p for p in pieces if len(p) >= 2]

        if not pieces:
            obj.Shape = Part.Shape()
            obj.Length3D = 0.0
            return

        try:
            wires = [Part.makePolygon(p) for p in pieces]
            shape = wires[0] if len(wires) == 1 else Part.makeCompound(wires)
            obj.Shape = shape
            obj.Length3D = float(sum(w.Length for w in wires))
        except Exception as e:
            App.Console.PrintError(
                "[Profile] Geometry error: %s\n" % str(e)
            )
            obj.Shape = Part.Shape()
            obj.Length3D = 0.0

    def _world_pieces(self, obj):
        """World polylines of the profile: one list of points per connected
        piece (a deleted figure leaves a break)."""
        if obj.Baked:
            return [list(obj.BakedPoints)]
        got = self.dense_pieces(obj)
        if got is None:
            return []
        cm, pieces = got
        out = []
        for dense in pieces:
            pts = []
            for s, z in dense:
                try:
                    # n = 0: profile rides its own axis; offset lives in the axis
                    pts.append(cm.station_to_world(s, 0.0, z))
                except Exception:
                    continue
            out.append(pts)
        return out

    def _world_points(self, obj):
        """All world points of the profile in order (pieces concatenated)."""
        return [p for piece in self._world_pieces(obj) for p in piece]

    def dense_path(self, obj, step=1.0, extra_step=None):
        """(CoordinateManager, [(s, z)]) of the first... see dense_pieces;
        pieces concatenated (kept for callers that ignore breaks)."""
        got = self.dense_pieces(obj, step, extra_step)
        if got is None:
            return None
        cm, pieces = got
        return cm, [p for piece in pieces for p in piece]

    def dense_pieces(self, obj, step=1.0, extra_step=None):
        """(CoordinateManager, [[(s, z), ...], ...]) - the profile sampled for
        3D use, one list per connected piece, or None. Between two path points
        that advance in s the list gets extra stations along curved parts of
        the axis (so the wire bends with the plan) and, with extra_step, a
        regular grid of that spacing."""
        parent = obj.ParentAxis
        if parent is None or not hasattr(parent, "Points"):
            return None
        pvi = list(obj.PVIPoints)
        if len(pvi) < 2:
            return None
        try:
            from CoordinateManager.CoordinateManager import CoordinateManager
            cm = CoordinateManager(parent)
        except Exception as e:
            App.Console.PrintWarning(
                "[Profile] CoordinateManager error: %s\n" % str(e)
            )
            return None

        chain = self.chain(obj)
        obj.Elements = serialize_elements(chain)
        paths = [p for p in sample_pieces(chain, step) if len(p) >= 2]
        if not paths:
            return None

        lo = min(p[0] for path in paths for p in path)
        hi = max(p[0] for path in paths for p in path)
        grid = []
        if hi > lo:
            span = [Vector(lo, 0, 0), Vector(hi, 0, 0)]
            grid = self._sample_stations(cm, parent, span)
            if extra_step and extra_step > 0:
                k = math.ceil(lo / extra_step)
                while k * extra_step < hi:
                    grid.append(k * extra_step)
                    k += 1
                grid = sorted(set(grid))

        pieces = []
        for path in paths:
            dense = [path[0]]
            for a, b in zip(path[:-1], path[1:]):
                if b[0] > a[0] + 1e-9:
                    for g in grid:
                        if a[0] + 1e-9 < g < b[0] - 1e-9:
                            t = (g - a[0]) / (b[0] - a[0])
                            dense.append((g, a[1] + t * (b[1] - a[1])))
                dense.append(b)
            pieces.append(dense)
        return cm, pieces

    @staticmethod
    def chain(obj):
        """Planar element chain (x = s, y = z) of the profile."""
        try:
            curves = json.loads(obj.PVICurves) if obj.PVICurves else {}
        except Exception:
            curves = {}
        try:
            gaps = json.loads(obj.PVIGaps) if obj.PVIGaps else []
        except Exception:
            gaps = []
        return build_profile_chain(list(obj.PVIPoints), curves, obj.ProfileKind,
                                   gaps)

    # -------------------------------------------------------------------------
    #  Sampling and interpolation
    # -------------------------------------------------------------------------

    def _sample_stations(self, cm, axis, pvi_sorted):
        """
        Build the sorted list of stations at which to sample the 3D wire:
        PVI stations + axis vertex stations + a fine grid (for arcs).
        """
        s0 = pvi_sorted[0].x
        s1 = pvi_sorted[-1].x
        if s1 <= s0:
            return [s0]

        stations = set()
        stations.add(s0)
        stations.add(s1)

        # PVI stations inside the span
        for p in pvi_sorted:
            if s0 <= p.x <= s1:
                stations.add(float(p.x))

        # Separate elements by type. Only stations strictly inside the profile
        # span are added - s0/s1 are already in the set, and a station outside
        # [s0, s1] would extend the wire past the PVI range.
        try:
            elements = json.loads(getattr(axis, "Elements", "") or "[]")
        except Exception:
            elements = []

        for el in elements:
            s_start = float(el["station_start"])
            length = float(el["length"])
            s_end = s_start + length

            if el["type"] == "Line":
                # Line is straight in plan: only its boundaries matter
                for s in (s_start, s_end):
                    if s0 < s < s1:
                        stations.add(s)

            elif el["type"] in ("Arc", "Clothoid"):
                # Fine grid for curved axis segments (a clothoid carries its
                # finite radius under the same "radius" key as an arc)
                radius = float(el.get("radius") or 0.0)
                if radius <= 0.0:
                    radius = 100.0
                step_angle = math.radians(_ARC_STEP_DEG) # angle per segment in radians
                step = max(_MIN_STEP, radius * step_angle)
                s = s_start
                while s < s_end:
                    if s0 < s < s1:
                        stations.add(s)
                    s += step
                if s0 < s_end < s1:
                    stations.add(s_end)

        return sorted(stations)

    def _profile_z_at(self, pvi_sorted, s):
        """Piecewise-linear elevation z at station s, clamped at the ends."""
        if not pvi_sorted:
            return 0.0
        if s <= pvi_sorted[0].x:
            return pvi_sorted[0].y
        if s >= pvi_sorted[-1].x:
            return pvi_sorted[-1].y
        for i in range(len(pvi_sorted) - 1):
            a = pvi_sorted[i]
            b = pvi_sorted[i + 1]
            if a.x <= s <= b.x:
                if b.x == a.x:
                    return b.y
                t = (s - a.x) / (b.x - a.x)
                return a.y + t * (b.y - a.y)
        return pvi_sorted[-1].y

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
        from InfraProfile.ProfileStyle import STYLE_PROP_NAMES
        if prop in ("PVIPoints", "ParentAxis", "Baked", "PVICurves",
                    "ProfileKind", "PVIGaps") or prop in STYLE_PROP_NAMES:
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
    try:
        from InfraProfile.ProfileSpace import ensure_profile_space
        obj.Space = ensure_profile_space(parent_axis)
    except Exception as e:
        App.Console.PrintWarning("[Profile] space not linked: %s\n" % str(e))

    # attach_view_provider(obj) is called by the command layer after creation
    return obj


def is_profile(obj):
    """Return True if obj is a Profile feature."""
    return (
        hasattr(obj, "Proxy") and
        getattr(obj.Proxy, "PROXY_TYPE", "") == ProfileFeature.PROXY_TYPE
    )
