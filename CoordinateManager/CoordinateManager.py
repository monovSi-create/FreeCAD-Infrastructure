# -*- coding: utf-8 -*-
# Infrastructure Workbench - CoordinateManager/CoordinateManager.py
#
# Transforms coordinates between World CS (X,Y,Z) and Alignment CS (s,n,z):
#   s - distance along axis from alignment start (station, meters)
#   n - lateral offset from axis (+ right, - left looking forward)
#   z - elevation (world Z)
#
# Uses AlignmentElement objects from InfraAlignment/AlignmentElements.py
# for geometry queries. Each element handles its own math (line, arc, etc.),
# so CoordinateManager stays clean when new element types are added.
#
# Cache strategy:
#   Elements are parsed once per unique (Elements JSON, len(Points)) hash.
#   Call invalidate_cache() after programmatically modifying Points.

import math
import FreeCAD as App
from FreeCAD import Vector


class CoordinateManager:
    """
    Coordinate manager for an InfraAlignment axis object.

    Usage:
        cm = CoordinateManager(alignment_obj)
        s, n, z = cm.world_to_station(Vector(100, 200, 10))
        pt      = cm.station_to_world(s=150.0, n=3.5, z=10.0)
        pt      = cm.point_on_axis(s=150.0)
        normal  = cm.normal_at_station(s=150.0)
        label   = cm.station_label(s=150.0)   # "PK 1+50.00"
    """

    def __init__(self, alignment_obj):
        if alignment_obj is None:
            raise ValueError("[CoordinateManager] alignment_obj is None")
        if not hasattr(alignment_obj, "Points"):
            raise ValueError(
                "[CoordinateManager] Object is not an alignment (no Points property)"
            )
        self._obj      = alignment_obj
        self._elements = None
        self._cache_key = None

    # -------------------------------------------------------------------------
    #  Public API
    # -------------------------------------------------------------------------

    def world_to_station(self, point):
        """
        Convert world point (X,Y,Z) to alignment coordinates (s, n, z).

        Returns (s, n, z):
            s - station in meters from axis start
            n - lateral offset: positive = right, negative = left
            z - elevation = point.z (world Z, axis Z is ignored here)
        """
        elements = self._get_elements()
        if not elements:
            raise RuntimeError("[CoordinateManager] Axis has no elements")

        best_s     = 0.0
        best_dist  = float("inf")
        best_sign  = 1.0

        for elem in elements:
            s_local, dist, sign = elem.project_point(point)
            if dist < best_dist:
                best_dist = dist
                best_s    = elem.station_start + s_local
                best_sign = sign

        return (best_s, best_sign * best_dist, point.z)

    def station_to_world(self, s, n=0.0, z=None):
        """
        Convert alignment coords (s, n) to world point.

        Args:
            s - station (meters)
            n - lateral offset (+ right), default 0
            z - elevation override; if None uses axis z at station
        """
        axis_pt = self.point_on_axis(s)
        normal  = self.normal_at_station(s)

        world_x = axis_pt.x + normal.x * n
        world_y = axis_pt.y + normal.y * n
        world_z = z if z is not None else axis_pt.z

        return Vector(world_x, world_y, world_z)

    def point_on_axis(self, s):
        """Return world point on axis at station s."""
        elements = self._get_elements()
        if not elements:
            raise RuntimeError("[CoordinateManager] Axis has no elements")

        total = elements[-1].station_end
        s = max(0.0, min(s, total))

        elem = self._element_at_station(s)
        s_local = s - elem.station_start
        return elem.point_at(s_local)

    def tangent_at_station(self, s):
        """Return unit tangent Vector at station s."""
        elements = self._get_elements()
        if not elements:
            raise RuntimeError("[CoordinateManager] Axis has no elements")

        s = max(0.0, min(s, elements[-1].station_end))
        elem = self._element_at_station(s)
        return elem.tangent_at(s - elem.station_start)

    def normal_at_station(self, s):
        """
        Return unit right-hand normal at station s.
        'Right' = right side looking forward. Z component is always 0.
        """
        t = self.tangent_at_station(s)
        # Right normal: tangent rotated 90 degrees CW in XY
        length_xy = math.sqrt(t.x*t.x + t.y*t.y)
        if length_xy < 1e-9:
            return Vector(1.0, 0.0, 0.0)
        return Vector(t.y / length_xy, -t.x / length_xy, 0.0)

    def bearing_at_station(self, s):
        """Return azimuth in degrees (0=North, CW positive) at station s."""
        elements = self._get_elements()
        if not elements:
            return 0.0
        s = max(0.0, min(s, elements[-1].station_end))
        elem = self._element_at_station(s)
        return elem.bearing_at(s - elem.station_start)

    def total_length(self):
        """Total axis length in meters."""
        elements = self._get_elements()
        if not elements:
            return 0.0
        return elements[-1].station_end

    def start_station(self):
        """Absolute start station from alignment properties (meters)."""
        obj = self._obj
        if hasattr(obj, "AlignmentType"):
            if obj.AlignmentType in ("Alignment", "Route"):  # "Route" = legacy
                return float(getattr(obj, "StartStation", 0.0))
            else:
                return float(getattr(obj, "StationStart", 0.0))
        return 0.0

    def station_label(self, s):
        """
        Format station as 'PK X+YY.YY' string.
        s - distance from axis start (StartStation is added automatically).
        """
        from InfraAlignment.AlignmentStyle import split_station
        absolute_s = s + self.start_station()
        pk, rest = split_station(absolute_s)
        return "PK %s+%05.2f" % (pk, rest)

    def offset_point(self, s, offset, z=None):
        """World point for offset axis at station s. Alias for station_to_world."""
        return self.station_to_world(s, offset, z)

    def build_offset_polyline(self, offset, step=1.0):
        """
        Build a list of world points for a parallel offset axis.

        Args:
            offset - lateral offset from axis (meters, + right)
            step   - discretization step (meters)

        Returns:
            list of Vector
        """
        total = self.total_length()
        if total < 1e-9:
            return []

        points = []
        s = 0.0
        while s <= total + 1e-6:
            points.append(self.station_to_world(s, offset))
            s += step

        end_pt = self.station_to_world(total, offset)
        if not points or (end_pt - points[-1]).Length > 1e-3:
            points.append(end_pt)

        return points

    def invalidate_cache(self):
        """Force element cache reset. Call after modifying alignment Points."""
        self._elements  = None
        self._cache_key = None

    # -------------------------------------------------------------------------
    #  Private
    # -------------------------------------------------------------------------

    def _get_elements(self):
        """
        Return cached list of AlignmentElement objects.

        Priority:
          1. Parse Elements JSON property (built by InfraAlignmentFeature.execute)
          2. Fall back to building LineElements directly from Points
             (handles the case where execute() has not been called yet)
        """
        cache_key = self._build_cache_key()
        if self._elements is not None and self._cache_key == cache_key:
            return self._elements

        self._cache_key = cache_key
        self._elements  = []

        # Try Elements JSON first
        if hasattr(self._obj, "Elements") and self._obj.Elements:
            try:
                from InfraAlignment.AlignmentElements import deserialize_elements
                elems = deserialize_elements(self._obj.Elements)
                if elems:
                    self._elements = elems
                    return self._elements
            except Exception as e:
                App.Console.PrintWarning(
                    "[CoordinateManager] Could not parse Elements JSON: %s\n" % str(e)
                )

        # Fallback: build from Points directly
        pts = self._obj.Points
        if pts and len(pts) >= 2:
            from InfraAlignment.AlignmentElements import build_elements_from_points
            self._elements = build_elements_from_points(pts)

        return self._elements

    def _build_cache_key(self):
        """Build a hashable key that changes when the alignment geometry changes."""
        elements_json = getattr(self._obj, "Elements", "")
        pts = self._obj.Points
        return (elements_json, len(pts))

    def _element_at_station(self, s):
        """
        Return the element that contains station s.
        Elements are sorted by station_start; uses linear search (fast for typical counts).
        """
        elements = self._elements
        # Walk backwards from end (common case: station near end)
        for elem in reversed(elements):
            if elem.station_start <= s + 1e-9:
                return elem
        return elements[0]


# -------------------------------------------------------------------------
#  Module-level convenience
# -------------------------------------------------------------------------

def get_manager(alignment_obj):
    """
    Create a CoordinateManager for an alignment object.

    Example:
        from CoordinateManager.CoordinateManager import get_manager
        cm = get_manager(App.ActiveDocument.InfraAlignment)
        pt = cm.station_to_world(150.0, 3.5, 10.0)
    """
    return CoordinateManager(alignment_obj)
