# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraSolids/CrossSolids.py
#
# Two more point tools that make solids from DRAWN FIGURES (the third one,
# extruding a section figure along a profile, is ProfileSolid):
#
#   AcrossSolidFeature  a figure drawn in the PROFILE view (s, z) is pulled
#                       ACROSS the alignment, from offset N1 to offset N2. Every
#                       point of the outline is placed with
#                       station_to_world(s, n, z), so the solid follows a curved
#                       alignment; between N1 and N2 it is straight (the normal
#                       to the axis is a straight line), so a ruled loft of the
#                       two outlines is exact.
#   LoftSolidFeature    a loft between the figures of several defined cross
#                       sections. The contours are matched (same number of
#                       points, orientation, start) and either
#                         Follow alignment - contours are interpolated at every
#                         step between two sections, so the solid follows the
#                         axis (and, with Reference = Profile, the profile), or
#                         Direct - the section contours are joined directly.
#
# Stations of the sections are LOCAL stations (CrossSection.Station).

import json

import FreeCAD as App
import Part
from FreeCAD import Vector

from InfraSolids import Contours as C
from InfraSolids.SolidFeatures import ensure_bim_properties

MAX_STATIONS = 1500


def _cm(alignment):
    from CoordinateManager.CoordinateManager import CoordinateManager
    return CoordinateManager(alignment)


# -------------------------------------------------------------------------
#  Figure of the profile view, pulled across the alignment
# -------------------------------------------------------------------------

class AcrossSolidFeature:
    PROXY_TYPE = "AcrossSolidFeature"

    def __init__(self, obj):
        obj.Proxy = self
        obj.addProperty("App::PropertyLink", "Alignment", "Extrusion",
                        "Alignment the solid follows")
        obj.addProperty("App::PropertyVectorList", "Outline", "Extrusion",
                        "Closed outline in the profile view: x = LOCAL station s, "
                        "y = elevation z")
        obj.Outline = []
        obj.addProperty("App::PropertyFloat", "N1", "Extrusion",
                        "Offset where the solid starts (m, + right of the axis)")
        obj.addProperty("App::PropertyFloat", "N2", "Extrusion",
                        "Offset where the solid ends (m)")
        obj.N1, obj.N2 = -5.0, 5.0
        obj.addProperty("App::PropertyFloat", "Step", "Extrusion",
                        "Longest edge of the outline along the station (m); finer "
                        "follows a curved alignment better")
        obj.Step = 2.0
        obj.addProperty("App::PropertyFloat", "Volume3D", "Extrusion",
                        "Volume of the solid (m3, read-only)")
        obj.setEditorMode("Volume3D", 1)
        ensure_bim_properties(obj)

    def execute(self, obj):
        ensure_bim_properties(obj)
        al = obj.Alignment
        pts = [(v.x, v.y) for v in obj.Outline]
        if al is None or len(pts) < 3 or abs(float(obj.N2) - float(obj.N1)) < 1e-6:
            obj.Shape = Part.Shape()
            obj.Volume3D = 0.0
            return
        try:
            shape = self.build(al, pts, float(obj.N1), float(obj.N2), float(obj.Step))
        except Exception as e:
            App.Console.PrintError("[AcrossSolid] %s\n" % str(e))
            shape = Part.Shape()
        obj.Shape = shape
        try:
            obj.Volume3D = abs(float(shape.Volume)) if not shape.isNull() else 0.0
        except Exception:
            obj.Volume3D = 0.0

    @staticmethod
    def build(alignment, pts, n1, n2, step):
        """The outline is cut into trapezoids between vertical lines. At each
        offset the end sheet is made of PLANAR vertical quads (a chord of the
        offset curve), the top and bottom are ruled between the two offsets
        (two triangles per piece), so the solid is valid on a curved alignment
        too (a single loft would need non-planar end caps)."""
        cm = _cm(alignment)
        dens = C.densify(pts, max(step, 0.05), True, axis=0)
        traps, verticals = C.decompose(dens)
        if not traps:
            return Part.Shape()
        lo_n, hi_n = min(n1, n2), max(n1, n2)

        def W(s, z, n):
            return cm.station_to_world(s, n, z)

        def face(*pp):
            pp = list(pp)
            # drop repeated points (degenerate trapezoids are triangles)
            q = [pp[0]]
            for v in pp[1:]:
                if (v - q[-1]).Length > 1e-9:
                    q.append(v)
            if len(q) > 1 and (q[0] - q[-1]).Length <= 1e-9:
                q.pop()
            if len(q) < 3:
                return None
            f = Part.Face(Part.makePolygon(q + [q[0]]))
            return f if f.Area > 1e-9 else None

        faces = []

        def add(f):
            if f is not None:
                faces.append(f)

        for (s0, s1, zl0, zl1, zu0, zu1) in traps:
            for n in (lo_n, hi_n):
                add(face(W(s0, zl0, n), W(s1, zl1, n), W(s1, zu1, n), W(s0, zu0, n)))
            for (za, zb) in ((zl0, zl1), (zu0, zu1)):
                a1, b1, a2, b2 = W(s0, za, lo_n), W(s1, zb, lo_n), W(s0, za, hi_n), W(s1, zb, hi_n)
                add(face(a1, b1, b2))
                add(face(a1, b2, a2))
        for (sv, z0, z1) in verticals:
            a1, b1, a2, b2 = W(sv, z0, lo_n), W(sv, z1, lo_n), W(sv, z0, hi_n), W(sv, z1, hi_n)
            add(face(a1, b1, b2, a2))
        shell = Part.Shell(faces)
        try:
            shell.sewShape()
        except Exception:
            pass
        solid = Part.Solid(shell)
        try:
            if solid.Volume < 0:
                solid.reverse()
        except Exception:
            pass
        return solid

    def __getstate__(self):
        return {"type": self.PROXY_TYPE}

    def __setstate__(self, state):
        return None


def make_across_solid(alignment, outline, n1, n2, name="AcrossSolid", step=2.0):
    """`outline` = [(s_local, z), ...] (a figure of the profile view)."""
    doc = alignment.Document
    obj = doc.addObject("Part::FeaturePython", name)
    from InfraSolids.SolidFeatures import default_view
    default_view(obj)
    AcrossSolidFeature(obj)
    obj.Alignment = alignment
    obj.Outline = [Vector(s, z, 0.0) for s, z in outline]
    obj.N1, obj.N2 = float(n1), float(n2)
    obj.Step = float(step)
    return obj


# -------------------------------------------------------------------------
#  Loft between the figures of several sections
# -------------------------------------------------------------------------

PATHS = ["Follow alignment", "Direct"]
REFERENCES = ["Absolute", "Profile"]


class LoftSolidFeature:
    PROXY_TYPE = "LoftSolidFeature"

    def __init__(self, obj):
        obj.Proxy = self
        obj.addProperty("App::PropertyLink", "Alignment", "Loft", "Alignment the sections belong to")
        obj.addProperty("App::PropertyLinkList", "Sections", "Loft",
                        "Cross sections whose figures are lofted (any order)")
        obj.addProperty("App::PropertyString", "FigureIds", "Loft",
                        "JSON list of figure ids, one per section of `Sections`")
        obj.FigureIds = "[]"
        obj.addProperty("App::PropertyEnumeration", "Path", "Loft",
                        "Follow alignment: contours are interpolated along the axis. "
                        "Direct: the section contours are joined straight")
        obj.Path = PATHS
        obj.Path = PATHS[0]
        obj.addProperty("App::PropertyEnumeration", "Reference", "Loft",
                        "Absolute: elevations are kept. Profile: the contour moves "
                        "with the profile (dz from the profile is interpolated)")
        obj.Reference = REFERENCES
        obj.Reference = REFERENCES[0]
        obj.addProperty("App::PropertyBool", "Smooth", "Loft",
                        "Smooth loft instead of ruled")
        obj.Smooth = False
        obj.addProperty("App::PropertyFloat", "Step", "Loft",
                        "Distance between interpolated contours (m)")
        obj.Step = 5.0
        obj.addProperty("App::PropertyInteger", "Count", "Loft",
                        "Points of every contour (0 = the most any figure has)")
        obj.Count = 0
        obj.addProperty("App::PropertyFloat", "Volume3D", "Loft",
                        "Volume of the solid (m3, read-only)")
        obj.setEditorMode("Volume3D", 1)
        ensure_bim_properties(obj)

    # -- data --------------------------------------------------------------
    @staticmethod
    def sources(obj):
        """[(section, figure dict)] sorted by station; broken references are
        skipped."""
        from CrossSection import SectionModel as M
        try:
            ids = json.loads(obj.FigureIds) if obj.FigureIds else []
        except Exception:
            ids = []
        out = []
        for sec, fid in zip(obj.Sections, ids):
            try:
                fig = M.find(M.parse_content(sec.Content), int(fid))
            except Exception:
                fig = None
            if fig is not None and len(fig["pts"]) >= 3:
                out.append((sec, fig))
        out.sort(key=lambda sf: float(sf[0].Station))
        return out

    def execute(self, obj):
        ensure_bim_properties(obj)
        al = obj.Alignment
        src = self.sources(obj)
        if al is None or len(src) < 2:
            obj.Shape = Part.Shape()
            obj.Volume3D = 0.0
            return
        try:
            shape = self.build(al, src, obj.Path, obj.Reference, bool(obj.Smooth),
                               float(obj.Step), int(obj.Count))
        except Exception as e:
            App.Console.PrintError("[LoftSolid] %s\n" % str(e))
            shape = Part.Shape()
        obj.Shape = shape
        try:
            obj.Volume3D = abs(float(shape.Volume)) if not shape.isNull() else 0.0
        except Exception:
            obj.Volume3D = 0.0

    @staticmethod
    def build(alignment, src, path, reference, smooth, step, count=0):
        from CrossSection import SectionTools as T
        cm = _cm(alignment)
        stations = [float(sec.Station) for sec, _f in src]
        use_profile = (reference == "Profile")
        contours = []
        for (sec, fig), st in zip(src, stations):
            zr = T.axis_elevation(alignment, st) if use_profile else 0.0
            contours.append([(p[0], p[1] - zr) for p in fig["pts"]])
        contours = C.match_contours(contours, count if count >= 3 else None)

        def world(s, ring):
            zr = T.axis_elevation(alignment, s) if use_profile else 0.0
            return [cm.station_to_world(s, n, dz + zr) for n, dz in ring]

        wires = []
        if path == "Direct":
            for st, ring in zip(stations, contours):
                pts = world(st, ring)
                wires.append(Part.makePolygon(pts + [pts[0]]))
        else:
            for i in range(len(stations) - 1):
                s0, s1 = stations[i], stations[i + 1]
                if s1 - s0 < 1e-9:
                    continue
                for s in C.stations_between(s0, s1, max(step, 0.25)):
                    if wires and i > 0 and abs(s - s0) < 1e-9:
                        continue          # the shared station is already there
                    t = (s - s0) / (s1 - s0)
                    pts = world(s, C.lerp_contours(contours[i], contours[i + 1], t))
                    wires.append(Part.makePolygon(pts + [pts[0]]))
        if len(wires) > MAX_STATIONS:
            wires = wires[::max(1, len(wires) // MAX_STATIONS)]
        if len(wires) < 2:
            return Part.Shape()
        solid = Part.makeLoft(wires, True, not smooth)
        try:
            if solid.Volume < 0:
                solid.reverse()
        except Exception:
            pass
        return solid

    def __getstate__(self):
        return {"type": self.PROXY_TYPE}

    def __setstate__(self, state):
        return None


def make_loft_solid(alignment, pairs, name="LoftSolid", path="Follow alignment",
                    reference="Absolute", smooth=False, step=5.0, count=0):
    """`pairs` = [(section object, figure id), ...]."""
    doc = alignment.Document
    obj = doc.addObject("Part::FeaturePython", name)
    from InfraSolids.SolidFeatures import default_view
    default_view(obj)
    LoftSolidFeature(obj)
    obj.Alignment = alignment
    obj.Sections = [p[0] for p in pairs]
    obj.FigureIds = json.dumps([int(p[1]) for p in pairs])
    obj.Path = path
    obj.Reference = reference
    obj.Smooth = bool(smooth)
    obj.Step = float(step)
    obj.Count = int(count)
    return obj
