# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraAlignment/AlignmentElements.py
#
# Geometry elements that compose an alignment (horizontal axis).
# Each element is a self-contained parametric curve segment that can
# evaluate position, tangent, bearing and lateral offset at any station.
#
# Element hierarchy:
#   AlignmentElement  (abstract base)
#   |- LineElement    (straight line)       - IMPLEMENTED
#   |- ArcElement     (circular arc)        - IMPLEMENTED
#   |- ClothoidElement (transition curve)   - IMPLEMENTED (numeric integration)
#
# Coordinate conventions:
#   World CS: X east, Y north, Z up
#   Bearing: azimuth from North (Y+), clockwise positive, degrees [0, 360)
#   Normal: unit vector 90 degrees CW from tangent (right of direction of travel)
#
# Storage:
#   Elements are serialized to JSON for storage in FreeCAD's
#   PropertyString. Use serialize_elements() / deserialize_elements().

import math
import json
from FreeCAD import Vector

from InfraAlignment.SpiralGeometry import fit_spirals, heading_at


# -------------------------------------------------------------------------
#  Base class
# -------------------------------------------------------------------------

class AlignmentElement:
    """
    Abstract base for a single geometric segment of an alignment.

    Every element knows its own geometry and can evaluate:
      - world position at any local distance (s_local)
      - unit tangent and right-hand normal at any local distance
      - bearing (azimuth) at any local distance
      - projection of an arbitrary world point onto itself

    Subclasses must implement:
      point_at(s_local), tangent_at(s_local), to_dict(), from_dict()
    """

    element_type = "Base"

    def __init__(self, station_start, length):
        self.station_start = float(station_start)
        self.length        = float(length)
        # Index of the PI vertex this element was cut out of (arcs and
        # clothoids made by build_elements_with_curves); None otherwise.
        self.pi_index      = None

    @property
    def station_end(self):
        return self.station_start + self.length

    def point_at(self, s_local):
        """World point at local distance s_local from element start."""
        raise NotImplementedError

    def tangent_at(self, s_local):
        """Unit tangent Vector at local distance s_local."""
        raise NotImplementedError

    def normal_at(self, s_local):
        """Unit right-hand normal in XY at local distance s_local."""
        t = self.tangent_at(s_local)
        return Vector(t.y, -t.x, 0.0)

    def bearing_at(self, s_local):
        """Azimuth in degrees [0, 360) at local distance s_local."""
        t = self.tangent_at(s_local)
        b = math.degrees(math.atan2(t.x, t.y)) % 360.0
        return b

    def project_point(self, point):
        """
        Project a world point onto this element.

        Returns (s_local, lateral_dist, lateral_sign):
            s_local      - distance from element start to nearest point
            lateral_dist - unsigned distance from axis to point in XY
            lateral_sign - +1 right of axis, -1 left
        """
        raise NotImplementedError

    def to_dict(self):
        """Serialize element to a JSON-compatible dict."""
        raise NotImplementedError

    @staticmethod
    def from_dict(d):
        """Deserialize element from dict. Dispatches by 'type' key."""
        t = d.get("type")
        if t == "Line":
            return LineElement.from_dict(d)
        if t == "Arc":
            return ArcElement.from_dict(d)
        if t == "Clothoid":
            return ClothoidElement.from_dict(d)
        if t == "Parabola":      # vertical curve of a profile (planar chain)
            from InfraProfile.ProfileGeometry import ParabolaElement
            return ParabolaElement.from_dict(d)
        raise ValueError("[AlignmentElements] Unknown element type: %s" % t)


# -------------------------------------------------------------------------
#  Line element
# -------------------------------------------------------------------------

class LineElement(AlignmentElement):
    """
    Straight line segment between two points.
    The simplest element - constant bearing, zero curvature.
    """

    element_type = "Line"

    def __init__(self, station_start, start_pt, end_pt):
        dx = end_pt.x - start_pt.x
        dy = end_pt.y - start_pt.y
        dz = end_pt.z - start_pt.z
        length = math.sqrt(dx*dx + dy*dy + dz*dz)
        super().__init__(station_start, length)

        self.start_pt = Vector(start_pt)
        self.end_pt   = Vector(end_pt)

        if length > 1e-9:
            self._tangent = Vector(dx/length, dy/length, dz/length)
            self._normal  = Vector(dy/length, -dx/length, 0.0)
            self._bearing = math.degrees(math.atan2(dx, dy)) % 360.0
        else:
            self._tangent = Vector(1.0, 0.0, 0.0)
            self._normal  = Vector(0.0, -1.0, 0.0)
            self._bearing = 0.0

    def point_at(self, s_local):
        s_local = max(0.0, min(s_local, self.length))
        if self.length < 1e-9:
            return Vector(self.start_pt)
        t = s_local / self.length
        return Vector(
            self.start_pt.x + (self.end_pt.x - self.start_pt.x) * t,
            self.start_pt.y + (self.end_pt.y - self.start_pt.y) * t,
            self.start_pt.z + (self.end_pt.z - self.start_pt.z) * t,
        )

    def tangent_at(self, s_local):
        return Vector(self._tangent)

    def normal_at(self, s_local):
        return Vector(self._normal)

    def bearing_at(self, s_local):
        return self._bearing

    def project_point(self, point):
        if self.length < 1e-9:
            dx = point.x - self.start_pt.x
            dy = point.y - self.start_pt.y
            return (0.0, math.sqrt(dx*dx + dy*dy), 1.0)

        # Project onto line in XY
        ex = self.end_pt.x - self.start_pt.x
        ey = self.end_pt.y - self.start_pt.y
        px = point.x - self.start_pt.x
        py = point.y - self.start_pt.y

        dot = px * ex + py * ey
        len2 = ex*ex + ey*ey
        t = max(0.0, min(1.0, dot / len2))

        proj_x = self.start_pt.x + ex * t
        proj_y = self.start_pt.y + ey * t

        diff_x = point.x - proj_x
        diff_y = point.y - proj_y
        dist   = math.sqrt(diff_x*diff_x + diff_y*diff_y)

        # Right-hand sign: positive if point is to the right of travel
        sign = 1.0 if (diff_x * self._normal.x + diff_y * self._normal.y) >= 0 else -1.0

        return (t * self.length, dist, sign)

    def to_dict(self):
        return {
            "type":          "Line",
            "station_start": self.station_start,
            "length":        self.length,
            "bearing":       self._bearing,
            "start":  [self.start_pt.x, self.start_pt.y, self.start_pt.z],
            "end":    [self.end_pt.x,   self.end_pt.y,   self.end_pt.z],
        }

    @staticmethod
    def from_dict(d):
        sp = d["start"]
        ep = d["end"]
        return LineElement(
            d["station_start"],
            Vector(sp[0], sp[1], sp[2]),
            Vector(ep[0], ep[1], ep[2]),
        )


# -------------------------------------------------------------------------
#  Arc element (circular arc)
# -------------------------------------------------------------------------

class ArcElement(AlignmentElement):
    """
    Circular arc segment with constant radius.

    Defined by:
      start_pt      - world position of arc start
      bearing_start - tangent azimuth at start (degrees, 0=North CW)
      radius        - curve radius (meters, always positive)
      length        - arc length (meters)
      direction     - "right" (CW turn) or "left" (CCW turn)

    Center is computed from start_pt and bearing_start:
      right turn: center is 90 deg CW from tangent, at distance = radius
      left  turn: center is 90 deg CCW from tangent, at distance = radius
    """

    element_type = "Arc"

    def __init__(self, station_start, start_pt, bearing_start_deg, radius, length, direction):
        super().__init__(station_start, length)

        self.start_pt     = Vector(start_pt)
        self._bearing_start = float(bearing_start_deg) % 360.0
        self._radius      = float(radius)
        self._direction   = direction  # "right" | "left"

        # Tangent unit vector at start (azimuth convention: 0=North)
        b_rad = math.radians(self._bearing_start)
        tx = math.sin(b_rad)   # x component (East)
        ty = math.cos(b_rad)   # y component (North)

        # Center: perpendicular to tangent at radius distance
        # right turn -> center is to the right (+90 deg CW from tangent)
        # left  turn -> center is to the left  (-90 deg CCW from tangent)
        if direction == "right":
            cx = start_pt.x + ty * radius    # normal right = (ty, -tx)
            cy = start_pt.y - tx * radius
        else:
            cx = start_pt.x - ty * radius    # normal left = (-ty, tx)
            cy = start_pt.y + tx * radius

        self._cx = cx
        self._cy = cy

        # Angle from center to start point in standard math coords (atan2(y,x))
        self._a0 = math.atan2(start_pt.y - cy, start_pt.x - cx)

        # Total central angle (always positive, applied in correct direction)
        self._delta_angle = length / radius   # radians

        # Bearing change over the arc
        bearing_change = math.degrees(self._delta_angle)
        if direction == "right":
            self._bearing_end = (self._bearing_start + bearing_change) % 360.0
        else:
            self._bearing_end = (self._bearing_start - bearing_change) % 360.0

    def point_at(self, s_local):
        s_local = max(0.0, min(s_local, self.length))
        angle   = self._angle_at(s_local)
        return Vector(
            self._cx + self._radius * math.cos(angle),
            self._cy + self._radius * math.sin(angle),
            self.start_pt.z,   # flat arc (elevation handled by vertical alignment)
        )

    def tangent_at(self, s_local):
        # Direction of travel = d/ds of the point (cx + R cos a, cy + R sin a),
        # with a decreasing for "right" (CW) and increasing for "left" (CCW).
        # (The signs used to be swapped, which made every arc tangent point
        # backwards: bearing_at was 180 deg off and normals were flipped.)
        angle = self._angle_at(s_local)
        if self._direction == "right":
            tx =  math.sin(angle)
            ty = -math.cos(angle)
        else:
            tx = -math.sin(angle)
            ty =  math.cos(angle)
        length = math.sqrt(tx*tx + ty*ty)
        if length < 1e-9:
            return Vector(1.0, 0.0, 0.0)
        return Vector(tx/length, ty/length, 0.0)

    def bearing_at(self, s_local):
        t = self.tangent_at(s_local)
        return math.degrees(math.atan2(t.x, t.y)) % 360.0

    def project_point(self, point):
        """Project point onto arc analytically."""
        dx = point.x - self._cx
        dy = point.y - self._cy
        dist_from_center = math.sqrt(dx*dx + dy*dy)

        # Angle from center to input point
        angle_pt = math.atan2(dy, dx)

        # Find nearest angle within arc range
        angle_clamped = _clamp_angle_to_arc(
            angle_pt, self._a0, self._delta_angle, self._direction
        )

        # Convert clamped angle to s_local
        if self._direction == "right":
            s_local = (self._a0 - angle_clamped) * self._radius
        else:
            s_local = (angle_clamped - self._a0) * self._radius
        s_local = max(0.0, min(s_local, self.length))

        # Nearest point on arc
        proj_x = self._cx + self._radius * math.cos(angle_clamped)
        proj_y = self._cy + self._radius * math.sin(angle_clamped)

        # Lateral distance
        dist = abs(dist_from_center - self._radius)

        # Sign: positive if point is to the right of travel
        t = self.tangent_at(s_local)
        diff_x = point.x - proj_x
        diff_y = point.y - proj_y
        nx, ny = t.y, -t.x   # right normal
        sign = 1.0 if (diff_x * nx + diff_y * ny) >= 0 else -1.0

        return (s_local, dist, sign)

    def to_dict(self):
        d = {
            "type":           "Arc",
            "station_start":  self.station_start,
            "length":         self.length,
            "radius":         self._radius,
            "direction":      self._direction,
            "bearing_start":  self._bearing_start,
            "bearing_end":    self._bearing_end,
            "start": [self.start_pt.x, self.start_pt.y, self.start_pt.z],
            "center": [self._cx, self._cy],
        }
        if self.pi_index is not None:
            d["pi_index"] = self.pi_index
        return d

    @staticmethod
    def from_dict(d):
        sp = d["start"]
        elem = ArcElement(
            station_start    = d["station_start"],
            start_pt         = Vector(sp[0], sp[1], sp[2]),
            bearing_start_deg= d["bearing_start"],
            radius           = d["radius"],
            length           = d["length"],
            direction        = d["direction"],
        )
        elem.pi_index = d.get("pi_index")
        return elem

    def _angle_at(self, s_local):
        """Standard math angle (atan2) from center to point at s_local."""
        if self._direction == "right":
            return self._a0 - s_local / self._radius
        else:
            return self._a0 + s_local / self._radius


# -------------------------------------------------------------------------
#  Clothoid (Euler spiral / transition curve)
# -------------------------------------------------------------------------

class ClothoidElement(AlignmentElement):
    """
    Euler spiral (clothoid) transition curve. The curvature varies linearly
    with the length from 1/radius_start to 1/radius_end.

    Used to connect:
      - straight to arc:  radius_start = inf, radius_end = R
      - arc to straight:  radius_start = R,   radius_end = inf
      - arc to arc:       radius_start = R1,  radius_end = R2

    Parameter A: clothoid constant, A^2 = R * L
    (R is the finite radius, L the total clothoid length).

    The position has no closed form, so it is integrated numerically once
    into a table of nodes; point_at() interpolates it with cubic Hermite
    segments (error far below a millimetre for the spirals used here).
    """

    element_type = "Clothoid"
    _NODES = 48          # table segments

    def __init__(self, station_start, start_pt, bearing_start_deg,
                 radius_start, radius_end, length, direction):
        super().__init__(station_start, length)
        self.start_pt       = Vector(start_pt)
        self.bearing_start  = float(bearing_start_deg)
        self.radius_start   = float(radius_start)   # use float('inf') for straight
        self.radius_end     = float(radius_end)
        self.direction      = direction

        # Parameter A: A^2 = R_finite * L
        r_finite = radius_start if math.isfinite(radius_start) else radius_end
        self.radius = float(r_finite) if math.isfinite(r_finite) else 0.0
        self._param_A = math.sqrt(r_finite * length) if r_finite > 0 else 0.0

        self._sigma = 1.0 if direction == "left" else -1.0
        self._k0 = 1.0 / radius_start if math.isfinite(radius_start) and radius_start > 0 else 0.0
        self._k1 = 1.0 / radius_end if math.isfinite(radius_end) and radius_end > 0 else 0.0
        # math heading at the start (bearing: 0 = North, clockwise)
        self._h0 = math.pi / 2.0 - math.radians(self.bearing_start)
        self._table = None

    # -- numeric core ---------------------------------------------------

    def _heading(self, s):
        return heading_at(self._h0, self._sigma, self._k0, self._k1, self.length, s)

    def _nodes(self):
        """[(x, y)] at s = length * i / _NODES, built once."""
        if self._table is None:
            n = self._NODES
            pts = [(self.start_pt.x, self.start_pt.y)]
            x, y = pts[0]
            for i in range(n):
                s0 = self.length * i / n
                s1 = self.length * (i + 1) / n
                # Simpson over [s0, s1] (4 sub-steps) on the heading function
                h = (s1 - s0) / 4.0
                sx = sy = 0.0
                for j in range(5):
                    ang = self._heading(s0 + j * h)
                    w = 1 if j in (0, 4) else (4 if j % 2 else 2)
                    sx += w * math.cos(ang)
                    sy += w * math.sin(ang)
                x += sx * h / 3.0
                y += sy * h / 3.0
                pts.append((x, y))
            self._table = pts
        return self._table

    def point_at(self, s_local):
        if self.length <= 1e-12:
            return Vector(self.start_pt)
        s = max(0.0, min(s_local, self.length))
        nodes = self._nodes()
        n = self._NODES
        seg = self.length / n
        i = min(int(s / seg), n - 1)
        u = (s - i * seg) / seg
        p0, p1 = nodes[i], nodes[i + 1]
        a0 = self._heading(i * seg)
        a1 = self._heading((i + 1) * seg)
        m0 = (math.cos(a0) * seg, math.sin(a0) * seg)
        m1 = (math.cos(a1) * seg, math.sin(a1) * seg)
        u2, u3 = u * u, u * u * u
        h00, h10 = 2 * u3 - 3 * u2 + 1, u3 - 2 * u2 + u
        h01, h11 = -2 * u3 + 3 * u2, u3 - u2
        return Vector(
            h00 * p0[0] + h10 * m0[0] + h01 * p1[0] + h11 * m1[0],
            h00 * p0[1] + h10 * m0[1] + h01 * p1[1] + h11 * m1[1],
            self.start_pt.z,
        )

    def tangent_at(self, s_local):
        s = max(0.0, min(s_local, self.length))
        ang = self._heading(s)
        return Vector(math.cos(ang), math.sin(ang), 0.0)

    def sample(self, n=None):
        """List of Vectors along the clothoid (both ends included)."""
        if n is None:
            n = max(8, int(self.length / 2.0))
        return [self.point_at(self.length * k / n) for k in range(n + 1)]

    def project_point(self, point):
        """Nearest point on the clothoid: coarse node search + golden section."""
        if self.length <= 1e-12:
            d = math.hypot(point.x - self.start_pt.x, point.y - self.start_pt.y)
            return (0.0, d, 1.0)
        nodes = self._nodes()
        n = self._NODES
        best_i, best_d = 0, float("inf")
        for i, (x, y) in enumerate(nodes):
            d = (point.x - x) ** 2 + (point.y - y) ** 2
            if d < best_d:
                best_i, best_d = i, d
        seg = self.length / n
        lo = max(0.0, (best_i - 1) * seg)
        hi = min(self.length, (best_i + 1) * seg)

        def dist2(s):
            p = self.point_at(s)
            return (point.x - p.x) ** 2 + (point.y - p.y) ** 2

        g = (math.sqrt(5.0) - 1.0) / 2.0
        c = hi - g * (hi - lo)
        d_ = lo + g * (hi - lo)
        fc, fd = dist2(c), dist2(d_)
        for _ in range(40):
            if fc < fd:
                hi, d_, fd = d_, c, fc
                c = hi - g * (hi - lo)
                fc = dist2(c)
            else:
                lo, c, fc = c, d_, fd
                d_ = lo + g * (hi - lo)
                fd = dist2(d_)
        s_local = max(0.0, min(0.5 * (lo + hi), self.length))

        proj = self.point_at(s_local)
        t = self.tangent_at(s_local)
        dx, dy = point.x - proj.x, point.y - proj.y
        sign = 1.0 if (dx * t.y - dy * t.x) >= 0 else -1.0   # right of travel
        return (s_local, math.hypot(dx, dy), sign)

    def to_dict(self):
        d = {
            "type":           "Clothoid",
            "station_start":  self.station_start,
            "length":         self.length,
            "bearing_start":  self.bearing_start,
            "radius_start":   self.radius_start if math.isfinite(self.radius_start) else None,
            "radius_end":     self.radius_end   if math.isfinite(self.radius_end)   else None,
            # finite radius (same key as an Arc, for consumers that sample by radius)
            "radius":         self.radius,
            "param_A":        self._param_A,
            "direction":      self.direction,
            "start": [self.start_pt.x, self.start_pt.y, self.start_pt.z],
        }
        if self.pi_index is not None:
            d["pi_index"] = self.pi_index
        return d

    @staticmethod
    def from_dict(d):
        sp = d["start"]
        r_start = d["radius_start"] if d["radius_start"] is not None else float("inf")
        r_end   = d["radius_end"]   if d["radius_end"]   is not None else float("inf")
        elem = ClothoidElement(
            station_start     = d["station_start"],
            start_pt          = Vector(sp[0], sp[1], sp[2]),
            bearing_start_deg = d["bearing_start"],
            radius_start      = r_start,
            radius_end        = r_end,
            length            = d["length"],
            direction         = d["direction"],
        )
        elem.pi_index = d.get("pi_index")
        return elem


# -------------------------------------------------------------------------
#  Factory: build elements from PI point list (all line segments)
# -------------------------------------------------------------------------

def build_elements_from_points(points):
    """
    Build a list of LineElements from a list of PI (Point of Intersection) points.

    This is the current default geometry builder: straight lines only.
    Future: accept a curve_params argument to insert arcs/clothoids at PIs.

    Args:
        points - list of FreeCAD.Vector (world coords)

    Returns:
        list of AlignmentElement (LineElement instances for now)
    """
    elements   = []
    cumulative = 0.0

    for i in range(len(points) - 1):
        p1 = Vector(points[i])
        p2 = Vector(points[i + 1])

        dx = p2.x - p1.x
        dy = p2.y - p1.y
        dz = p2.z - p1.z
        seg_len = math.sqrt(dx*dx + dy*dy + dz*dz)

        if seg_len < 1e-9:
            continue

        elem = LineElement(cumulative, p1, p2)
        elements.append(elem)
        cumulative += seg_len

    return elements


# -------------------------------------------------------------------------
#  Factory: build elements from PI points + curve parameters
# -------------------------------------------------------------------------

def build_elements_with_curves(points, curve_params):
    """
    Build element list from PI points with optional arc curves at PI vertices.

    curve_params: dict {pi_index_str: {"type": "Arc", "radius": float}}
      Key is the PI point index (as string) where an arc is inserted.
      PI index 0 or N-1 (endpoints) cannot have curves.

    The algorithm uses an "effective_start" pointer so back-to-back arcs
    work correctly - each arc's end point becomes the start of the next segment.

    Returns: list of AlignmentElement in station order.
    """
    if not points or len(points) < 2:
        return []

    # Normalize keys to int
    curves = {}
    for k, v in curve_params.items():
        try:
            curves[int(k)] = v
        except (ValueError, TypeError):
            pass

    if not curves:
        return build_elements_from_points(points)

    n = len(points)
    elements = []
    cumulative = 0.0
    effective_start = Vector(points[0])
    i = 0

    while i < n - 1:
        p_candidate = Vector(points[i + 1])
        # Check if the next PI vertex has a curve (must not be last point)
        curve = curves.get(i + 1) if (i + 1 < n - 1) else None

        if curve:
            p_pi = p_candidate
            p_after = Vector(points[i + 2])
            radius = float(curve.get("radius", 100.0))

            # Incoming and outgoing tangent unit vectors
            t_in_x = p_pi.x - effective_start.x
            t_in_y = p_pi.y - effective_start.y
            len_in = math.sqrt(t_in_x*t_in_x + t_in_y*t_in_y)

            t_out_x = p_after.x - p_pi.x
            t_out_y = p_after.y - p_pi.y
            len_out = math.sqrt(t_out_x*t_out_x + t_out_y*t_out_y)

            if len_in < 1e-9 or len_out < 1e-9 or radius < 0.1:
                # Degenerate segment: add a plain line
                if len_in > 1e-9:
                    elem = LineElement(cumulative, effective_start, p_pi)
                    elements.append(elem)
                    cumulative += elem.length
                effective_start = p_pi
                i += 1
                continue

            t_in_x /= len_in
            t_in_y /= len_in
            t_out_x /= len_out
            t_out_y /= len_out

            cos_delta = max(-1.0, min(1.0, t_in_x*t_out_x + t_in_y*t_out_y))
            delta = math.acos(cos_delta)   # deflection angle [0, pi]

            if delta < 0.005:
                # Nearly straight: no arc
                elem = LineElement(cumulative, effective_start, p_pi)
                elements.append(elem)
                cumulative += elem.length
                effective_start = p_pi
                i += 1
                continue

            # Transition curves (clothoids) requested at this PI
            l_in = float(curve.get("spiral_in", 0.0) or 0.0)
            l_out = float(curve.get("spiral_out", 0.0) or 0.0)
            if l_in > 0.0 or l_out > 0.0:
                # A transition may reach back / ahead over collinear vertices:
                # the straight is the whole run of collinear points without a
                # curve, not just the segment next to the PI.
                es, cum, popped = effective_start, cumulative, []
                while (elements and isinstance(elements[-1], LineElement)
                       and (es - elements[-1].end_pt).Length < 1e-6
                       and _collinear(elements[-1].start_pt, es, p_pi)):
                    ln = elements.pop()
                    popped.append(ln)
                    es = ln.start_pt
                    cum -= ln.length
                j = i + 2                       # last vertex of the outgoing run
                while (j + 1 < n and curves.get(j) is None
                       and _collinear(points[j - 1], points[j], points[j + 1])):
                    j += 1
                room_in = (p_pi - es).Length
                room_out = (Vector(points[j]) - p_pi).Length

                new_elems, end_pt, new_cum = _spiral_curve_elements(
                    es, p_pi, (t_in_x, t_in_y), (t_out_x, t_out_y),
                    radius, l_in, l_out, room_in, room_out, cum, i + 1
                )
                if new_elems:
                    elements.extend(new_elems)
                    cumulative = new_cum
                    effective_start = end_pt
                    # vertices of the outgoing run the curve end has passed
                    reach = (end_pt - p_pi).Length + 1e-9
                    skipped = 0
                    while (i + 2 + skipped <= j
                           and (Vector(points[i + 2 + skipped]) - p_pi).Length <= reach):
                        skipped += 1
                    i += 1 + skipped
                    continue
                elements.extend(reversed(popped))   # curve impossible: undo

            # Tangent length: TL = R * tan(delta/2)
            TL = radius * math.tan(delta / 2.0)

            # Clamp TL so arc fits within both adjacent segments
            # The arc may use the WHOLE adjacent segment (a tangent arc built
            # by the Plan view starts/ends exactly on the neighbouring points).
            max_TL = min(len_in, len_out)
            if TL > max_TL:
                TL = max_TL
                radius = TL / math.tan(delta / 2.0)

            arc_start = Vector(
                p_pi.x - t_in_x * TL,
                p_pi.y - t_in_y * TL,
                p_pi.z
            )
            arc_end = Vector(
                p_pi.x + t_out_x * TL,
                p_pi.y + t_out_y * TL,
                p_pi.z
            )

            # Turn direction from cross product of tangents
            cross_z = t_in_x * t_out_y - t_in_y * t_out_x
            direction = "left" if cross_z > 0 else "right"

            bearing_start = math.degrees(math.atan2(t_in_x, t_in_y)) % 360.0
            arc_length = radius * delta

            # 1. Shortened incoming line: effective_start -> arc_start
            if (arc_start - effective_start).Length > 1e-6:
                line1 = LineElement(cumulative, effective_start, arc_start)
                elements.append(line1)
                cumulative += line1.length

            # 2. Arc
            arc = ArcElement(cumulative, arc_start, bearing_start, radius, arc_length, direction)
            arc.pi_index = i + 1
            elements.append(arc)
            cumulative += arc_length

            # Next iteration: start from arc_end, advance one PI
            effective_start = arc_end
            i += 1  # consumed PI at i+1; next iteration starts from i+1

        else:
            # Plain line segment: effective_start -> p_candidate
            if (p_candidate - effective_start).Length > 1e-9:
                elem = LineElement(cumulative, effective_start, p_candidate)
                elements.append(elem)
                cumulative += elem.length
            effective_start = p_candidate
            i += 1

    return elements


def _collinear(a, b, c, tol=1e-7):
    """True if a -> b -> c runs straight on (same direction, no corner)."""
    ux, uy = b.x - a.x, b.y - a.y
    vx, vy = c.x - b.x, c.y - b.y
    lu, lv = math.hypot(ux, uy), math.hypot(vx, vy)
    if lu < 1e-9 or lv < 1e-9:
        return False
    return abs(ux * vy - uy * vx) / (lu * lv) < tol and (ux * vx + uy * vy) > 0.0


def _bearing_from_heading(h):
    """Math heading (radians, CCW from +X) -> azimuth degrees (0 = North, CW)."""
    return math.degrees(math.pi / 2.0 - h) % 360.0


def _spiral_curve_elements(effective_start, p_pi, t_in, t_out, radius,
                           l_in, l_out, len_in, len_out, cumulative, pi_index):
    """
    Elements of "[line] clothoid arc clothoid" at one PI vertex.

    Returns (elements, end_point, cumulative). The line runs from
    effective_start to the clothoid start (omitted when it has no length).
    The result is fitted to the room in the neighbouring straights, so the
    effective lengths can be shorter than requested (see fit_spirals).
    elements is empty if the corner is degenerate (caller falls back).
    """
    geom = fit_spirals((p_pi.x, p_pi.y), t_in, t_out, radius, l_in, l_out,
                       len_in, len_out)
    if geom is None:
        return [], effective_start, cumulative

    z = p_pi.z
    direction = "left" if geom["sigma"] > 0 else "right"
    r_eff = geom["radius"]
    out = []

    ts = Vector(geom["ts"][0], geom["ts"][1], z)
    if (ts - effective_start).Length > 1e-6:
        line = LineElement(cumulative, effective_start, ts)
        out.append(line)
        cumulative += line.length

    h0 = geom["h0"]
    sigma = geom["sigma"]
    h1 = h0 + sigma * geom["theta_in"]
    h2 = h1 + sigma * geom["theta_arc"]

    if geom["l_in"] > 1e-6:
        cl = ClothoidElement(cumulative, ts, _bearing_from_heading(h0),
                             float("inf"), r_eff, geom["l_in"], direction)
        cl.pi_index = pi_index
        out.append(cl)
        cumulative += cl.length

    sc = Vector(geom["sc"][0], geom["sc"][1], z)
    arc_len = r_eff * geom["theta_arc"]
    arc = ArcElement(cumulative, sc, _bearing_from_heading(h1), r_eff,
                     arc_len, direction)
    arc.pi_index = pi_index
    out.append(arc)
    cumulative += arc_len

    if geom["l_out"] > 1e-6:
        cs = Vector(geom["cs"][0], geom["cs"][1], z)
        cl = ClothoidElement(cumulative, cs, _bearing_from_heading(h2),
                             r_eff, float("inf"), geom["l_out"], direction)
        cl.pi_index = pi_index
        out.append(cl)
        cumulative += cl.length

    end_pt = Vector(geom["st"][0], geom["st"][1], z)
    return out, end_pt, cumulative


# -------------------------------------------------------------------------
#  Serialization
# -------------------------------------------------------------------------

def serialize_elements(elements):
    """Serialize list of AlignmentElement to JSON string."""
    return json.dumps([e.to_dict() for e in elements], separators=(",", ":"))


def deserialize_elements(json_str):
    """Deserialize JSON string to list of AlignmentElement."""
    if not json_str:
        return []
    data = json.loads(json_str)
    return [AlignmentElement.from_dict(d) for d in data]


# -------------------------------------------------------------------------
#  Private helpers
# -------------------------------------------------------------------------

def _clamp_angle_to_arc(angle_pt, a0, delta_angle, direction):
    """
    Find the nearest angle within an arc to the given standard-math angle.

    Args:
        angle_pt    - angle of projection point from arc center (atan2)
        a0          - angle at arc start from center (atan2)
        delta_angle - arc total angle in radians (positive)
        direction   - "right" (CW, angle decreases) or "left" (CCW, angle increases)

    Returns:
        clamped angle within the arc range
    """
    if direction == "right":
        # Arc spans [a0 - delta_angle, a0]
        arc_end = a0 - delta_angle
        rel = angle_pt - a0
        # Normalize rel to (-pi, pi]
        rel = (rel + math.pi) % (2.0 * math.pi) - math.pi
        # Clamp to [-delta_angle, 0]
        rel = max(-delta_angle, min(0.0, rel))
    else:
        # Arc spans [a0, a0 + delta_angle]
        arc_end = a0 + delta_angle
        rel = angle_pt - a0
        rel = (rel + math.pi) % (2.0 * math.pi) - math.pi
        rel = max(0.0, min(delta_angle, rel))

    return a0 + rel
