# -*- coding: utf-8 -*-
# Infrastructure Workbench - CrossSection/SectionTools.py
#
# The document side of cross sections: properties added after the first
# version, lookups, and the CUT of the 3D model at ANY station of an alignment
# (no section object needed - this is what the section viewer previews).
# Stations here are LOCAL (distance from the first point) unless a name says
# "absolute" (= local + StartStation, what the user sees).

import math

import FreeCAD as App
import Part
from FreeCAD import Vector


def ensure_section_properties(obj):
    """Boundaries, content and style; idempotent. Old sections (HalfWidth /
    HalfHeight only) keep their size."""
    existing = set(obj.PropertiesList)
    if "WidthLeft" not in existing:
        hw = float(obj.HalfWidth) if "HalfWidth" in existing else 20.0
        hh = float(obj.HalfHeight) if "HalfHeight" in existing else 10.0
        obj.addProperty("App::PropertyFloat", "WidthLeft", "Section",
                        "Boundary of the section to the left of the axis, m")
        obj.addProperty("App::PropertyFloat", "WidthRight", "Section",
                        "Boundary of the section to the right of the axis, m")
        obj.addProperty("App::PropertyFloat", "ZMin", "Section",
                        "Lower boundary of the section, elevation m")
        obj.addProperty("App::PropertyFloat", "ZMax", "Section",
                        "Upper boundary of the section, elevation m")
        obj.WidthLeft, obj.WidthRight = hw, hw
        obj.ZMin, obj.ZMax = -hh, hh
    if "Content" not in existing:
        obj.addProperty("App::PropertyString", "Content", "Section",
                        "JSON: the figures drawn inside the section, in (n, z)")
        obj.Content = ""
    from CrossSection import SectionStyle
    SectionStyle.ensure_style_properties(obj)


def is_section(obj):
    return getattr(getattr(obj, "Proxy", None), "PROXY_TYPE", "") == "CrossSectionFeature"


def sections_of(alignment, doc=None):
    """The defined sections of an alignment, sorted by station."""
    doc = doc or getattr(alignment, "Document", None) or App.ActiveDocument
    out = []
    if doc is None or alignment is None:
        return out
    for o in doc.Objects:
        try:
            if is_section(o) and o.ParentAlignment is not None \
                    and o.ParentAlignment.Name == alignment.Name:
                out.append(o)
        except Exception:
            continue
    out.sort(key=lambda o: float(o.Station))
    return out


def start_station(alignment):
    try:
        return float(alignment.StartStation)
    except Exception:
        return 0.0


def total_length(alignment):
    try:
        return float(alignment.TotalLength)
    except Exception:
        return 0.0


def clamp_station(alignment, local):
    return max(0.0, min(total_length(alignment), float(local)))


def axis_elevation(alignment, station):
    """Elevation of the axis at a LOCAL station: the design profile when the
    alignment has one, else the Z of its vertices."""
    doc = getattr(alignment, "Document", None) or App.ActiveDocument
    try:
        from InfraProfile import ProfileGeometry as G
        for o in doc.Objects:
            if getattr(getattr(o, "Proxy", None), "PROXY_TYPE", "") == "ProfileFeature" \
                    and getattr(o, "ParentAxis", None) is alignment:
                chain = o.Proxy.chain(o)
                if chain:
                    return float(G.z_at(chain, float(station)))
    except Exception:
        pass
    try:
        from CoordinateManager.CoordinateManager import CoordinateManager
        return float(CoordinateManager(alignment).point_on_axis(float(station)).z)
    except Exception:
        return 0.0


def suggest_bounds(alignment, station, half_width=20.0, half_height=8.0):
    """(width_left, width_right, z_min, z_max) for a new section at a local
    station: symmetric around the axis, centred on its elevation."""
    z0 = axis_elevation(alignment, station)
    return half_width, half_width, z0 - half_height, z0 + half_height


def _rotate_z(v, angle_deg):
    rad = math.radians(angle_deg)
    c, s = math.cos(rad), math.sin(rad)
    return Vector(v.x * c - v.y * s, v.x * s + v.y * c, v.z)


def plane_frame(alignment, station, angle=0.0):
    """(base, across) of the cutting plane at a LOCAL station: the point of the
    axis at z = 0 and the horizontal unit vector towards + n (right)."""
    from CoordinateManager.CoordinateManager import CoordinateManager
    cm = CoordinateManager(alignment)
    origin = cm.point_on_axis(float(station))
    across = _rotate_z(cm.normal_at_station(float(station)), float(angle))
    return Vector(origin.x, origin.y, 0.0), across


def plane_face(alignment, station, angle=0.0, wl=20.0, wr=20.0, z0=-10.0, z1=10.0):
    """The cutting rectangle of a (possibly not yet created) section at a LOCAL
    station."""
    base, across = plane_frame(alignment, station, angle)
    up = Vector(0.0, 0.0, 1.0)
    p1 = base + across * (-wl) + up * z0
    p2 = base + across * wr + up * z0
    p3 = base + across * wr + up * z1
    p4 = base + across * (-wl) + up * z1
    return Part.Face(Part.makePolygon([p1, p2, p3, p4, p1]))


def _sample_edge(edge, steps=20):
    pts = []
    try:
        a, b = edge.FirstParameter, edge.LastParameter
        n = 1 if type(edge.Curve).__name__ == "Line" else steps
        for i in range(n + 1):
            pts.append(edge.valueAt(a + (b - a) * i / n))
    except Exception:
        try:
            pts = [Vector(v.X, v.Y, v.Z) for v in edge.Vertexes]
        except Exception:
            pts = []
    return pts


def _near(shape, box):
    """Only the solids / faces of a compound that reach the cutting rectangle:
    a section with a whole tunnel of thousands of rings takes half a minute."""
    if shape.ShapeType != "Compound":
        return shape
    kids = shape.childShapes()
    if len(kids) < 20:
        return shape
    near = [k for k in kids if k.BoundBox.intersect(box)]
    return Part.makeCompound(near) if near else None


def cut_items(alignment, station, angle=0.0, wl=20.0, wr=20.0, z0=-10.0, z1=10.0,
              doc=None, steps=20):
    """What the cutting plane at a LOCAL station meets in the visible model
    (`ModelObjects.is_model`): (polylines, points). n is measured IN the plane -
    projecting on the nearest station instead is wrong far from a curved axis. Objects with faces (solids, surfaces) give polylines
    [(n, z), ...]; objects that are only lines (other alignments, profiles, 3D
    polylines) cross the plane in a point: (n, z, label). n = offset, + right;
    z = elevation. The parent alignment itself is not reported (the section
    view draws its axis as a line). Works for any station - no section object
    is needed."""
    from CrossSection.ModelObjects import model_objects, world_shape
    doc = doc or getattr(alignment, "Document", None) or App.ActiveDocument
    lines, points = [], []
    if doc is None or alignment is None:
        return lines, points
    try:
        face = plane_face(alignment, station, angle, wl, wr, z0, z1)
        base, across = plane_frame(alignment, station, angle)
    except Exception:
        return lines, points
    box = face.BoundBox
    box.enlarge(0.5)
    for obj in model_objects(doc):
        if obj is alignment:
            continue
        try:
            shape = world_shape(obj)
            if shape.isNull():
                continue
            shape = _near(shape, box)
            if shape is None or (not shape.Edges and not shape.Faces):
                continue
            cut = shape.section(face)
            if cut.isNull():
                continue
            if shape.Faces:
                for edge in cut.Edges:
                    pts = _sample_edge(edge, steps)
                    if len(pts) < 2:
                        continue
                    lines.append([((pt - base).dot(across), pt.z) for pt in pts])
            else:
                seen = []
                for v in cut.Vertexes:
                    pt = Vector(v.X, v.Y, v.Z)
                    n_ = (pt - base).dot(across)
                    if any(abs(n_ - a_) < 1e-6 and abs(pt.z - b_) < 1e-6 for a_, b_ in seen):
                        continue
                    seen.append((n_, pt.z))
                    points.append((n_, pt.z, obj.Label))
        except Exception:
            continue
    return lines, points


def cut_polylines(alignment, station, angle=0.0, wl=20.0, wr=20.0, z0=-10.0, z1=10.0,
                  doc=None, steps=20):
    """The polylines of `cut_items` (kept for callers that want only these)."""
    return cut_items(alignment, station, angle, wl, wr, z0, z1, doc, steps)[0]


def make_section(alignment, station, angle=0.0, name="Section", bounds=None):
    """Create a DEFINED cross section at a LOCAL station (boundaries from
    `bounds` = (wl, wr, z0, z1), else suggested) and give it a view provider."""
    from CrossSection.CrossSectionFeature import make_cross_section
    from CrossSection.CrossSectionViewProvider import attach_view_provider
    station = clamp_station(alignment, station)
    obj = make_cross_section(alignment, station=station, angle=angle, name="CrossSection")
    ensure_section_properties(obj)
    wl, wr, z0, z1 = bounds or suggest_bounds(alignment, station)
    obj.WidthLeft, obj.WidthRight, obj.ZMin, obj.ZMax = wl, wr, z0, z1
    obj.Label = unique_label(alignment, name, exclude=obj)
    try:
        attach_view_provider(obj)
    except Exception:
        pass
    obj.Document.recompute()
    return obj


def unique_label(alignment, base="Section", exclude=None):
    taken = set(o.Label for o in sections_of(alignment) if o is not exclude)
    i = len(taken) + 1
    while "%s %d" % (base, i) in taken:
        i += 1
    return "%s %d" % (base, i)


def figure_solid_section(alignment, figure, station):
    """(n, dz) outline of a figure for an extrusion along a profile: dz is
    measured from the profile elevation at the (local) station."""
    from CrossSection import SectionModel as M
    return M.section_points(figure, axis_elevation(alignment, station))
