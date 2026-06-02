# -*- coding: utf-8 -*-
# Infrastructure Workbench - CoordinateManager/CoordinateManager.py
#
# Transforms coordinates between World CS (X,Y,Z) and Alignment CS (s,n,z):
#   s - distance along axis from start (station, meters)
#   n - lateral offset from axis (+ right, - left looking forward)
#   z - elevation (world Z)

import math
import FreeCAD as App
from FreeCAD import Vector


class CoordinateManager:
    """
    Coordinate manager for InfraAlignment axis.

    Usage:
        cm = CoordinateManager(alignment_obj)
        s, n, z = cm.world_to_station(Vector(100, 200, 10))
        pt      = cm.station_to_world(s=150.0, n=3.5, z=10.0)
        pt      = cm.point_on_axis(s=150.0)
        normal  = cm.normal_at_station(s=150.0)
    """

    def __init__(self, alignment_obj):
        if alignment_obj is None:
            raise ValueError("[CoordinateManager] alignment_obj is None")
        if not hasattr(alignment_obj, "Points"):
            raise ValueError(
                "[CoordinateManager] Object is not InfraAlignment (no Points)"
            )
        self._obj          = alignment_obj
        self._segments     = None
        self._total_length = None
        self._points_hash  = None

    # -------------------------------------------------------------------------
    #  Public methods
    # -------------------------------------------------------------------------

    def world_to_station(self, point):
        """
        Convert world point (X,Y,Z) to alignment coords (s, n, z).

        Returns tuple (s, n, z):
            s - station (meters from axis start)
            n - lateral offset (+ right, - left)
            z - elevation (world Z of input point)
        """
        segs = self._get_segments()
        if not segs:
            raise RuntimeError("[CoordinateManager] Axis has no segments")

        best_s    = 0.0
        best_n    = float("inf")
        best_sign = 1.0

        for p1, p2, seg_len, cumlen in segs:
            if seg_len < 1e-9:
                continue

            seg_vec = p2 - p1
            t = _dot_xy(point - p1, seg_vec) / (seg_len ** 2)
            t = max(0.0, min(1.0, t))

            proj = Vector(
                p1.x + seg_vec.x * t,
                p1.y + seg_vec.y * t,
                p1.z + seg_vec.z * t,
            )

            dist_xy = math.sqrt(
                (point.x - proj.x) ** 2 +
                (point.y - proj.y) ** 2
            )

            if dist_xy < abs(best_n):
                best_n    = dist_xy
                best_s    = cumlen + t * seg_len
                # right normal: tangent (tx,ty) -> normal (ty,-tx)
                nx =  seg_vec.y / seg_len
                ny = -seg_vec.x / seg_len
                diff_x = point.x - proj.x
                diff_y = point.y - proj.y
                best_sign = 1.0 if (diff_x * nx + diff_y * ny) >= 0 else -1.0

        return (best_s, best_sign * best_n, point.z)

    def station_to_world(self, s, n=0.0, z=None):
        """
        Convert alignment coords (s, n, z) to world point (X,Y,Z).

        Args:
            s - station (meters)
            n - lateral offset (+ right, - left), default 0
            z - elevation; if None uses axis Z at station
        """
        axis_pt = self.point_on_axis(s)
        normal  = self.normal_at_station(s)

        world_x = axis_pt.x + normal.x * n
        world_y = axis_pt.y + normal.y * n
        world_z = z if z is not None else axis_pt.z

        return Vector(world_x, world_y, world_z)

    def point_on_axis(self, s):
        """Return world point on axis at station s."""
        segs = self._get_segments()
        if not segs:
            raise RuntimeError("[CoordinateManager] Axis has no segments")

        s = max(0.0, min(s, self._total_length))

        for p1, p2, seg_len, cumlen in segs:
            if seg_len < 1e-9:
                continue
            if cumlen + seg_len >= s - 1e-9:
                t = (s - cumlen) / seg_len
                t = max(0.0, min(1.0, t))
                return Vector(
                    p1.x + (p2.x - p1.x) * t,
                    p1.y + (p2.y - p1.y) * t,
                    p1.z + (p2.z - p1.z) * t,
                )

        return Vector(segs[-1][1])

    def tangent_at_station(self, s):
        """Return unit tangent vector at station s (3D)."""
        segs = self._get_segments()
        if not segs:
            raise RuntimeError("[CoordinateManager] Axis has no segments")

        s = max(0.0, min(s, self._total_length))

        for p1, p2, seg_len, cumlen in segs:
            if seg_len < 1e-9:
                continue
            if cumlen + seg_len >= s - 1e-9:
                seg = p2 - p1
                return Vector(
                    seg.x / seg_len,
                    seg.y / seg_len,
                    seg.z / seg_len,
                )

        p1, p2, seg_len, _ = segs[-1]
        seg = p2 - p1
        return Vector(seg.x / seg_len, seg.y / seg_len, seg.z / seg_len)

    def normal_at_station(self, s):
        """
        Return unit right-hand normal to axis in XY plane at station s.
        'Right' = right side looking forward along axis. Z is always 0.
        """
        t = self.tangent_at_station(s)
        length = math.sqrt(t.x ** 2 + t.y ** 2)
        if length < 1e-9:
            return Vector(1.0, 0.0, 0.0)
        return Vector(t.y / length, -t.x / length, 0.0)

    def total_length(self):
        """Total axis length in meters."""
        self._get_segments()
        return self._total_length or 0.0

    def start_station(self):
        """Return start station value from alignment properties."""
        obj = self._obj
        if hasattr(obj, "AlignmentType"):
            if obj.AlignmentType == "Trassa":
                return float(getattr(obj, "StartStation", 0.0))
            else:
                return float(getattr(obj, "StationStart", 0.0))
        return 0.0

    def station_label(self, s):
        """
        Format station as string: 'PK 1+050.00'
        s - distance from axis start (StartStation is added automatically).
        """
        absolute_s = s + self.start_station()
        pk   = int(absolute_s // 100)
        rest = absolute_s - pk * 100
        return "PK %d+%.2f" % (pk, rest)

    def offset_point(self, s, offset, z=None):
        """
        Return world point for offset axis at station s.
        Equivalent to station_to_world(s, offset, z).
        """
        return self.station_to_world(s, offset, z)

    def build_offset_polyline(self, offset, step=1.0):
        """
        Build list of world points for a parallel offset axis.

        Args:
            offset - lateral offset from axis (meters)
            step   - discretization step (meters), default 1.0

        Returns:
            list of Vector - offset axis points in world CS

        Used for:
            - displaying offset axis in Plan View
            - building unfolded profile at offset
        """
        segs = self._get_segments()
        if not segs:
            return []

        points = []
        s = 0.0
        while s <= self._total_length + 1e-6:
            points.append(self.station_to_world(s, offset))
            s += step

        end_pt = self.station_to_world(self._total_length, offset)
        if not points or (end_pt - points[-1]).Length > 1e-3:
            points.append(end_pt)

        return points

    def invalidate_cache(self):
        """Force cache reset. Call after changing alignment Points."""
        self._segments     = None
        self._total_length = None
        self._points_hash  = None

    # -------------------------------------------------------------------------
    #  Private
    # -------------------------------------------------------------------------

    def _get_segments(self):
        """
        Build and cache segment list.
        Each item: (p1, p2, seg_len, cumlen_before_segment)
        Cache is invalidated when Points list changes.
        """
        pts = self._obj.Points
        current_hash = (id(pts), len(pts))

        if self._segments is not None and self._points_hash == current_hash:
            return self._segments

        self._points_hash  = current_hash
        self._segments     = []
        self._total_length = 0.0

        if not pts or len(pts) < 2:
            return self._segments

        for i in range(len(pts) - 1):
            p1 = Vector(pts[i])
            p2 = Vector(pts[i + 1])
            seg = p2 - p1
            seg_len = math.sqrt(seg.x**2 + seg.y**2 + seg.z**2)

            if seg_len < 1e-9:
                continue

            self._segments.append((p1, p2, seg_len, self._total_length))
            self._total_length += seg_len

        return self._segments


# -------------------------------------------------------------------------
#  Module-level helpers
# -------------------------------------------------------------------------

def _dot_xy(a, b):
    """Dot product in XY only (Z ignored)."""
    return a.x * b.x + a.y * b.y


def get_manager(alignment_obj):
    """
    Factory: create CoordinateManager for an alignment object.

    Example:
        cm = get_manager(App.ActiveDocument.InfraAlignment)
        pt = cm.station_to_world(150.0, 3.5, 10.0)
    """
    return CoordinateManager(alignment_obj)
