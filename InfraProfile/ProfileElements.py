# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraProfile/ProfileElements.py
#
# Vertical geometry elements of a longitudinal profile, living in the 1D
# station-elevation space (s, z) of a parent alignment. This is the vertical
# twin of InfraAlignment/AlignmentElements.py:
#
#   AlignmentElements (plan)     ProfileElements (profile)
#   ------------------------     -------------------------
#   Points  (X, Y) PI            PVIPoints (s, z) PVI
#   LineElement / ArcElement     GradeElement / VerticalCurveElement
#   geometry in XY plane         geometry as function z(s)
#
# A profile element is one-dimensional: it maps a station s to an elevation z.
# There is no direction vector or bearing here - only s and z.
#
# Element table (Elements JSON on the Profile object) stores one record per
# element. Currently only GradeElement (straight grade) is implemented.
# VerticalCurveElement (parabola, and optionally circular) is a future
# extension; the from_dict registry below is the single place to add it.
#
# Grade units:
#   Internally a grade is stored DIMENSIONLESS (dz/ds, e.g. 0.025).
#   The human-facing interface is per-mille (promille, e.g. 25.0):
#   GradeElement.grade_promille (read/write) and GradeElement.from_promille().
#   This mirrors how bearings are stored in degrees but computed in radians.

import json


# Conversion: 1.0 dimensionless grade == 1000 promille
PROMILLE = 1000.0

# Two PVI closer than this in station are treated as coincident (skip).
_MIN_LENGTH = 1e-6


# =============================================================================
#  Unit helpers
# =============================================================================

def grade_to_promille(grade):
    """Dimensionless grade (dz/ds) -> promille."""
    return float(grade) * PROMILLE


def promille_to_grade(promille):
    """Promille -> dimensionless grade (dz/ds)."""
    return float(promille) / PROMILLE


# =============================================================================
#  Base element
# =============================================================================

class ProfileElement:
    """
    Abstract base for one vertical element of a profile.

    Every element knows its own z(s) behaviour and can evaluate:
      - elevation z at any local distance s_local from the element start
      - grade (dz/ds) at any local distance

    Subclasses must implement: z_at, grade_at, to_dict, from_dict.

    Stationing convention:
      station_start - station s at the element start
      length        - element length along s
      station_end   - computed, station_start + length
      s_local       - distance measured from the element start (0..length)
    """

    element_type = "Base"

    def __init__(self, station_start, length):
        self.station_start = float(station_start)
        self.length        = float(length)

    @property
    def station_end(self):
        return self.station_start + self.length

    def z_at(self, s_local):
        """Elevation at local distance s_local from the element start."""
        raise NotImplementedError

    def grade_at(self, s_local):
        """Grade (dz/ds, dimensionless) at local distance s_local."""
        raise NotImplementedError

    # -- station-based convenience (s is an absolute station) -----------------

    def contains_station(self, s, tol=1e-9):
        """True if absolute station s falls within this element."""
        return (self.station_start - tol) <= s <= (self.station_end + tol)

    def z_at_station(self, s):
        """Elevation at absolute station s."""
        return self.z_at(s - self.station_start)

    def grade_at_station(self, s):
        """Grade at absolute station s."""
        return self.grade_at(s - self.station_start)

    # -- serialization --------------------------------------------------------

    def to_dict(self):
        """Serialize element to a JSON-compatible dict."""
        raise NotImplementedError

    @staticmethod
    def from_dict(data):
        """
        Reconstruct an element from its dict using the type registry.
        Dispatches on data["type"] to the matching subclass from_dict.
        """
        etype = data.get("type")
        cls = _ELEMENT_REGISTRY.get(etype)
        if cls is None:
            raise ValueError("Unknown profile element type: %r" % etype)
        return cls.from_dict(data)


# =============================================================================
#  Grade (straight) element
# =============================================================================

class GradeElement(ProfileElement):
    """
    A straight grade: elevation changes linearly with station.

        z(s_local) = z_start + grade * s_local

    Stored data:
        station_start, length  - span along s
        z_start                - elevation at the element start
        grade                  - dz/ds, dimensionless (see grade_promille)
    """

    element_type = "Grade"

    def __init__(self, station_start, length, z_start, grade):
        super().__init__(station_start, length)
        self.z_start = float(z_start)
        self.grade   = float(grade)

    # -- promille interface ---------------------------------------------------

    @property
    def grade_promille(self):
        """Grade expressed in promille (for UI and drawings)."""
        return grade_to_promille(self.grade)

    @grade_promille.setter
    def grade_promille(self, value):
        self.grade = promille_to_grade(value)

    @classmethod
    def from_promille(cls, station_start, length, z_start, grade_promille):
        """Build a GradeElement from a grade given in promille."""
        return cls(station_start, length, z_start,
                   promille_to_grade(grade_promille))

    # -- computed -------------------------------------------------------------

    @property
    def z_end(self):
        return self.z_start + self.grade * self.length

    def z_at(self, s_local):
        return self.z_start + self.grade * float(s_local)

    def grade_at(self, s_local):
        return self.grade  # constant along a straight grade

    # -- serialization --------------------------------------------------------

    def to_dict(self):
        return {
            "type":          self.element_type,
            "station_start": self.station_start,
            "length":        self.length,
            "z_start":       self.z_start,
            "grade":         self.grade,
        }

    @classmethod
    def from_dict(cls, data):
        return cls(
            data["station_start"],
            data["length"],
            data["z_start"],
            data["grade"],
        )


# =============================================================================
#  Type registry (single place to register new element types)
# =============================================================================

_ELEMENT_REGISTRY = {
    GradeElement.element_type: GradeElement,
    # "VerticalCurve": VerticalCurveElement,   # future: parabola
}


# =============================================================================
#  Build elements from PVI
# =============================================================================

def _sz(point):
    """Read (s, z) from a FreeCAD Vector (x, y) or a plain (s, z) pair."""
    if hasattr(point, "x"):
        return float(point.x), float(point.y)
    return float(point[0]), float(point[1])


def build_grade_elements(pvi):
    """
    Build a list of GradeElement from PVI points.

    Args:
        pvi - iterable of PVI, each either a FreeCAD Vector (x=s, y=z)
              or a (s, z) pair. Order does not matter; sorted internally.

    Returns:
        list of GradeElement, one straight grade between consecutive PVI.
        Coincident PVI (equal station) are skipped.

    Example (6 PVI -> 5 grades):
        elements = build_grade_elements(obj.PVIPoints)
    """
    pts = sorted((_sz(p) for p in pvi), key=lambda sz: sz[0])
    if len(pts) < 2:
        return []

    elements = []
    for i in range(len(pts) - 1):
        s0, z0 = pts[i]
        s1, z1 = pts[i + 1]
        length = s1 - s0
        if length <= _MIN_LENGTH:
            continue  # coincident stations - no grade between them
        grade = (z1 - z0) / length
        elements.append(GradeElement(s0, length, z0, grade))
    return elements


# =============================================================================
#  Serialize / deserialize the element table
# =============================================================================

def serialize_elements(elements):
    """Element list -> JSON string for the Profile.Elements property."""
    return json.dumps([e.to_dict() for e in elements])


def deserialize_elements(text):
    """JSON string -> list of ProfileElement objects."""
    if not text:
        return []
    try:
        raw = json.loads(text)
    except Exception:
        return []
    out = []
    for d in raw:
        try:
            out.append(ProfileElement.from_dict(d))
        except Exception:
            continue
    return out


# =============================================================================
#  Evaluate the assembled profile
# =============================================================================

def evaluate_z(elements, station):
    """
    Elevation z at an absolute station, given the element table.
    Clamped at the ends: before the first element returns its z_start,
    after the last returns its z_end.
    """
    if not elements:
        return 0.0
    if station <= elements[0].station_start:
        return elements[0].z_at(0.0)
    last = elements[-1]
    if station >= last.station_end:
        return last.z_at(last.length)
    for el in elements:
        if el.contains_station(station):
            return el.z_at_station(station)
    return last.z_at(last.length)


def evaluate_grade(elements, station):
    """
    Grade (dz/ds, dimensionless) at an absolute station. Clamped at the ends.
    Use grade_to_promille() on the result for display.
    """
    if not elements:
        return 0.0
    if station <= elements[0].station_start:
        return elements[0].grade_at(0.0)
    last = elements[-1]
    if station >= last.station_end:
        return last.grade_at(last.length)
    for el in elements:
        if el.contains_station(station):
            return el.grade_at_station(station)
    return last.grade_at(last.length)
