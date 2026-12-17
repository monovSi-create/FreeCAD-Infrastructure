# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraProfile/ProfileSpace.py
#
# The DEVELOPMENT SPACE of an alignment: the vertical "sheet" along the axis
# whose coordinates are (s, z) - station and elevation. It is created with
# every alignment and is where
#   * profiles are drawn (each Profile links to it through `Space`), and
#   * the intersections of model objects with the sheet are shown
#     (`intersections()`, drawn by the Profile View).
#
# The object's shape is the sheet itself: the axis wire extruded vertically
# between ZMin and ZMax (hidden in 3D by default, translucent when shown).
# It depends on the alignment (link), so it follows every change of the axis.

import FreeCAD as App
import Part
from FreeCAD import Vector

DEFAULT_ZMIN = 0.0
DEFAULT_ZMAX = 100.0


class ProfileSpaceFeature:
    PROXY_TYPE = "ProfileSpaceFeature"

    def __init__(self, obj):
        obj.Proxy = self
        obj.addProperty("App::PropertyLink", "Alignment", "Space",
                        "Alignment whose development space this is")
        obj.addProperty("App::PropertyFloat", "ZMin", "Space",
                        "Bottom of the sheet (elevation, m)")
        obj.addProperty("App::PropertyFloat", "ZMax", "Space",
                        "Top of the sheet (elevation, m)")
        obj.ZMin, obj.ZMax = DEFAULT_ZMIN, DEFAULT_ZMAX
        obj.addProperty("App::PropertyBool", "ShowIntersections", "Space",
                        "Show intersections of model objects in the Profile View")
        obj.ShowIntersections = True
        obj.addProperty("App::PropertyLinkList", "Objects", "Space",
                        "Objects to intersect; empty = every solid / shell of "
                        "the document that is not part of the infrastructure")
        obj.addProperty("App::PropertyFloat", "Deflection", "Space",
                        "Accuracy of the drawn intersection curves (m)")
        obj.Deflection = 0.1

    def execute(self, obj):
        al = obj.Alignment
        try:
            wire = al.Shape
            if wire.isNull() or not wire.Edges:
                obj.Shape = Part.Shape()
                return
            h = float(obj.ZMax) - float(obj.ZMin)
            if h <= 1e-6:
                obj.Shape = Part.Shape()
                return
            base = wire.copy()
            base.translate(Vector(0, 0, float(obj.ZMin)))
            obj.Shape = base.extrude(Vector(0, 0, h))
        except Exception as e:
            App.Console.PrintWarning("[ProfileSpace] %s\n" % str(e))
            obj.Shape = Part.Shape()

    def __getstate__(self):
        return {"type": self.PROXY_TYPE}

    def __setstate__(self, state):
        return None


def find_space(alignment):
    doc = getattr(alignment, "Document", None)
    if doc is None:
        return None
    for o in doc.Objects:
        if getattr(getattr(o, "Proxy", None), "PROXY_TYPE", "") == "ProfileSpaceFeature" \
                and o.Alignment is not None and o.Alignment.Name == alignment.Name:
            return o
    return None


def ensure_profile_space(alignment):
    """The development space of `alignment`; created when missing (new
    alignments, and old documents the first time a profile view needs it)."""
    sp = find_space(alignment)
    if sp is not None:
        return sp
    doc = alignment.Document
    sp = doc.addObject("Part::FeaturePython", "ProfileSpace")
    ProfileSpaceFeature(sp)
    sp.Alignment = alignment
    sp.Label = "%s space" % alignment.Label
    try:
        vo = sp.ViewObject
        if vo is not None:
            vo.Visibility = False
            vo.Transparency = 85
            vo.ShapeColor = (0.2, 0.6, 1.0)
    except Exception:
        pass
    return sp


def _is_container(o):
    """App::Part / groups / origin planes: their Shape is a compound of what is
    inside (for a body that includes the sheet of its OWN axis - a section of
    the sheet with a copy of itself is coincident geometry and can eat all the
    memory)."""
    try:
        return str(o.TypeId).startswith("App::")
    except Exception:
        return False


def _own_product(space, o):
    """True for an object that was built ALONG this very axis (a body result
    pulled along a profile of the axis): its faces lie in or against the sheet
    of the axis, and the boolean section of such coincident geometry can eat all
    the memory. It is never meaningful to intersect it with its own sheet."""
    try:
        prof = getattr(o, "Profile", None)
        return prof is not None and getattr(prof, "ParentAxis", None) is space.Alignment
    except Exception:
        return False


def _candidates(space):
    doc = space.Document
    listed = list(space.Objects)
    if listed:
        return [o for o in listed if hasattr(o, "Shape") and not o.Shape.isNull()
                and not _own_product(space, o) and not _is_container(o)]
    from CrossSection.ModelObjects import model_objects
    out = []
    for o in model_objects(doc):
        if _own_product(space, o) or _is_container(o):
            continue
        t = getattr(getattr(o, "Proxy", None), "PROXY_TYPE", "")
        if t in ("InfraAlignmentFeature", "ProfileFeature", "ProfileSpaceFeature",
                 "CrossSectionFeature"):
            continue
        if not hasattr(o, "Shape") or o.Shape.isNull():
            continue
        if not (o.Shape.Solids or o.Shape.Shells or o.Shape.Faces):
            continue
        out.append(o)
    return out


_CACHE = {}


def _hash(shape):
    try:
        return int(shape.hashCode())
    except Exception:
        return id(shape)


def intersections(space):
    """Curves where model objects cut the sheet, in development coordinates:
    [{"object": name, "label": label, "polylines": [[(s, z), ...], ...]}]."""
    from CoordinateManager.CoordinateManager import CoordinateManager
    if space is None or space.Shape.isNull():
        return []
    cm = CoordinateManager(space.Alignment)
    sheet = space.Shape
    out = []
    sheet_key = _hash(sheet)
    for o in _candidates(space):
        # a boolean section is expensive: skip what cannot touch the sheet and
        # remember results until the object or the sheet changes
        try:
            if not sheet.BoundBox.intersect(o.Shape.BoundBox):
                continue
        except Exception:
            pass
        key = (space.Name, sheet_key, o.Name, _hash(o.Shape), float(space.Deflection))
        if key in _CACHE:
            if _CACHE[key]:
                out.append(_CACHE[key])
            continue
        try:
            sec = sheet.section(o.Shape)
        except Exception:
            continue
        lines = []
        for e in sec.Edges:
            try:
                pts = e.discretize(Deflection=max(float(space.Deflection), 0.001))
            except Exception:
                continue
            line = []
            for p in pts:
                s, _n, _z = cm.world_to_station(p)
                line.append((float(s), float(p.z)))
            if len(line) >= 2:
                lines.append(line)
        entry = {"object": o.Name, "label": o.Label, "polylines": lines} if lines else None
        if len(_CACHE) > 400:
            _CACHE.clear()
        _CACHE[key] = entry
        if entry:
            out.append(entry)
    return out
