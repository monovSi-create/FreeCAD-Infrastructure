# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraParts/Parts.py
#
# LINEAR PART (stage 2 of the parts / assemblies work): ONE material, one
# result shape, made of
#   - a BASE solid extruded along the path - normally a ProfileSolid built
#     from a section template (Template + AssemblyOverrides), owned by the
#     part and hidden; any other solid may be the base too;
#   - ELEMENTS ALONG THE PATH (PartArrayFeature): copies of a source (a block
#     instance, so they carry block parameters; or any solid) placed with a
#     spacing or at listed stations, at an INSERTION POINT of the section and
#     with a local rotation; each array has a ROLE:
#        Fuse      united with the base
#        Cut       subtracted from the base (holes for anchors ...)
#        Separate  kept as separate solids of the same part / material
#        Cutter    not in the part: kept for the assembly (stage 3) to cut
#                  OTHER bodies with
#
# Insertion point: (n, dz) in the section (n + right, dz + up, the template
# convention) measured from the profile point, or from a named POINT OF THE
# TEMPLATE (Anchor) evaluated at every station with the part's parameters -
# so an element follows the template when its width / height changes.
#
# Local axes of an element copy: X along the path, Y left, Z up (Vertical
# orientation: Z = world Z; Normal: tilted with the profile). The source is
# used in its own coordinates WITHOUT its placement (a block instance: the
# insertion point of the block at the origin, in metres). Rotation RotZ /
# RotY / RotX (yaw / pitch / roll, degrees) turns the copy about the
# insertion point.
#
# Parameters of the template are mirrored on the PART (group "Parameters");
# a change is an override of THIS part (base.AssemblyOverrides), the
# template stays as it is - the same rule as block instances.
#
# Stations (FromStation, ToStation, Stations) are ABSOLUTE.

import json
import math
import re

import FreeCAD as App
import Part
from FreeCAD import Vector

from InfraSolids import PathFrames as PF
from InfraSolids import SolidFeatures as SF
from InfraSolids import Assembly as AS

PART_TYPE = "InfraPartFeature"
ARRAY_TYPE = "InfraPartArray"
ROLES = ("Fuse", "Cut", "Separate", "Cutter")
DETAILS = ("Full", "Fast")
PLACINGS = ("Spacing", "Stations")
PARAM_GROUP = "Parameters"
MAX_COPIES = 5000

# rotation presets: where the block's own Z axis points -> (RotZ, RotY, RotX)
FACING = {
    "Up": (0.0, 0.0, 0.0),
    "Down": (0.0, 0.0, 180.0),
    "Left": (0.0, 0.0, -90.0),
    "Right": (0.0, 0.0, 90.0),
    "Along": (0.0, 90.0, 0.0),
    "Back": (0.0, -90.0, 0.0),
}

_BUSY = set()


def _ptype(obj):
    return getattr(getattr(obj, "Proxy", None), "PROXY_TYPE", "")


def is_part(obj):
    return _ptype(obj) == PART_TYPE


def is_array(obj):
    return _ptype(obj) == ARRAY_TYPE


def _load(text, default):
    try:
        v = json.loads(text) if text else default
        return v if isinstance(v, type(default)) else default
    except Exception:
        return default


def _ident(text):
    s = re.sub(r"[^A-Za-z0-9_]", "_", text or "")
    if not s or s[0].isdigit():
        s = "P_" + s
    return s


class _Busy:
    def __init__(self, obj):
        self.k = (obj.Document.Name, obj.Name)

    def __enter__(self):
        self.was = self.k in _BUSY
        _BUSY.add(self.k)

    def __exit__(self, *a):
        if not self.was:
            _BUSY.discard(self.k)


def _restoring(obj):
    try:
        return "Restore" in obj.State or obj.Document.Restoring
    except Exception:
        return False


def _hide(obj):
    try:
        obj.Visibility = False
    except Exception:
        pass
    try:
        if App.GuiUp and obj.ViewObject is not None:
            obj.ViewObject.Visibility = False
    except Exception:
        pass


def _start_of(path):
    if path is None:
        return 0.0
    if _ptype(path) == "ProfileFeature":
        try:
            return float(path.ParentAxis.StartStation)
        except Exception:
            return 0.0
    try:
        return float(path.StartStation)
    except Exception:
        return 0.0


def _length_of(path):
    axis = path.ParentAxis if _ptype(path) == "ProfileFeature" else path
    try:
        return float(axis.TotalLength)
    except Exception:
        return 0.0


def parse_stations(text):
    """'10; 25.5  40' -> [10.0, 25.5, 40.0] (absolute stations). Separators
    are ';' and spaces; a comma is a decimal mark ('25,5')."""
    out = []
    for tok in re.split(r"[;\s]+", text or ""):
        tok = tok.strip().replace(",", ".")
        if not tok:
            continue
        try:
            out.append(float(tok))
        except ValueError:
            pass
    return out


# -------------------------------------------------------------------------
#  Geometry of the elements
# -------------------------------------------------------------------------

def frame_placement(f, n=0.0, dz=0.0, rot=(0.0, 0.0, 0.0)):
    """Placement of an element copy: local X along the path (horizontal for
    a Vertical frame), Y left, Z up, origin at the section point (n, dz),
    then turned by rot = (RotZ, RotY, RotX) degrees about that point."""
    r, u = f.right, f.up
    x = u.cross(r)
    if x.Length < 1e-12:
        x = Vector(f.forward)
    x.normalize()
    left = Vector(-r.x, -r.y, -r.z)
    o = f.point(n, dz)
    m = App.Matrix(x.x, left.x, u.x, o.x,
                   x.y, left.y, u.y, o.y,
                   x.z, left.z, u.z, o.z,
                   0, 0, 0, 1)
    pl = App.Placement(m)
    return pl.multiply(App.Placement(Vector(), App.Rotation(rot[0], rot[1], rot[2])))


def local_shape(src):
    """The source's shape in its own coordinates (its Placement taken off;
    a location the shape has relative to the Placement stays)."""
    sh = getattr(src, "Shape", None)
    if sh is None or sh.isNull():
        return None
    sh = sh.copy()
    pl = getattr(src, "Placement", None)
    sh.Placement = pl.inverse().multiply(sh.Placement) if pl is not None else App.Placement()
    return sh


def anchor_points(host):
    """Names of the template points of a base solid (evaluated at its first
    station), [] when it has no template / assembly."""
    asm = SF.assembly_of(host) if host is not None else {}
    if not asm:
        return []
    ov = _load(getattr(host, "AssemblyOverrides", ""), {})
    try:
        r = AS.evaluate(asm, {"s": 0.0, "grade": 0.0, "z": 0.0}, ov)
    except Exception:
        return []
    return list(r.get("points", {}).keys())


def anchor_position(host, frame, name, prof=None):
    """(n, dz) of template point `name` at this frame (base offsets
    included), None when the point does not exist there."""
    asm = SF.assembly_of(host)
    if not asm:
        return None
    ov = _load(getattr(host, "AssemblyOverrides", ""), {})
    ctx = SF._frame_context(prof, frame) if prof is not None else \
        {"s": frame.s, "grade": 0.0, "z": frame.z}
    if prof is not None and "TargetData" in host.PropertiesList:
        ctx["targets"] = SF.target_sources(host).at(prof, frame, *SF.section_offset(host))
    r = AS.evaluate(asm, ctx, ov)
    p = r.get("points", {}).get(name)
    if p is None:
        return None
    on, oz = SF.section_offset(host)
    return (p[0] + on, p[1] + oz)


# -------------------------------------------------------------------------
#  Elements along the path
# -------------------------------------------------------------------------

def ensure_array_properties(obj):
    names = obj.PropertiesList
    add = obj.addProperty
    if "Source" not in names:
        add("App::PropertyLinkGlobal", "Source", "Element",
            "What is copied: a block instance (its parameters apply) or any solid")
    if "OwnsSource" not in names:
        add("App::PropertyBool", "OwnsSource", "Element",
            "The source was made for this array (deleted with it)")
        obj.setEditorMode("OwnsSource", 2)
    if "Host" not in names:
        add("App::PropertyLinkGlobal", "Host", "Element",
            "Base solid of the part: gives the path and the template points")
    if "Path" not in names:
        add("App::PropertyLinkGlobal", "Path", "Element",
            "Profile or alignment, used when the host has no profile")
    if "Role" not in names:
        add("App::PropertyEnumeration", "Role", "Element",
            "Fuse: united with the base. Cut: subtracted. Separate: own solids of "
            "the same part. Cutter: not in the part, cuts other bodies in an assembly")
        obj.Role = list(ROLES)
        obj.Role = "Fuse"
    if "Placing" not in names:
        add("App::PropertyEnumeration", "Placing", "Placing",
            "Spacing: every Spacing m from FromStation to ToStation. "
            "Stations: at the listed stations")
        obj.Placing = list(PLACINGS)
        obj.Placing = "Spacing"
    for p, doc, v in (("Spacing", "Distance between copies (m)", 5.0),
                      ("FromStation", "First station (absolute, m)", 0.0),
                      ("ToStation", "Last station (absolute, m)", 0.0),
                      ("OffsetS", "Shift of every copy along the path (m)", 0.0)):
        if p not in names:
            add("App::PropertyFloat", p, "Placing", doc)
            setattr(obj, p, v)
    if "Stations" not in names:
        add("App::PropertyString", "Stations", "Placing",
            "Absolute stations for Placing = Stations, e.g. '10; 25.5; 40'")
    if "Anchor" not in names:
        add("App::PropertyString", "Anchor", "Insertion",
            "Template point the copies hang on (empty = the profile point)")
    for p, doc in (("OffsetN", "Insertion offset across, + right (m)"),
                   ("OffsetZ", "Insertion offset up (m)"),
                   ("RotZ", "Turn about the vertical (yaw, degrees)"),
                   ("RotY", "Turn about the left axis (pitch, degrees)"),
                   ("RotX", "Turn about the path direction (roll, degrees)")):
        if p not in names:
            add("App::PropertyFloat", p, "Insertion", doc)
    if "Orientation" not in names:
        add("App::PropertyEnumeration", "Orientation", "Insertion",
            "Vertical: copies stay upright. Normal: they tilt with the profile")
        obj.Orientation = list(PF.ORIENTATIONS)
        obj.Orientation = PF.ORIENT_VERTICAL
    if "Level" not in names:
        add("App::PropertyEnumeration", "Level", "Insertion",
            "Which level to use at a vertical jump of a profile")
        obj.Level = ["below", "above"]
        obj.Level = "below"
    for p in ("CtxN", "CtxZ", "CtxS"):
        if p not in names:
            add("App::PropertyFloat", p, "Assembly",
                "Insertion of the assemblies this sits in (set by the assembly)")
            obj.setEditorMode(p, 1)
    if "Count" not in names:
        add("App::PropertyInteger", "Count", "Element", "Copies made (read only)")
        obj.setEditorMode("Count", 1)
    if "Problems" not in names:
        add("App::PropertyString", "Problems", "Element", "What went wrong (read only)")
        obj.setEditorMode("Problems", 1)


def array_path(obj):
    host = obj.Host
    prof = getattr(host, "Profile", None) if host is not None else None
    if prof is not None and _ptype(prof) == "ProfileFeature":
        return prof
    return obj.Path


def array_stations(obj):
    """Absolute stations of the copies (OffsetS applied)."""
    if obj.Placing == "Stations":
        st = parse_stations(obj.Stations)
    else:
        a, b, step = float(obj.FromStation), float(obj.ToStation), float(obj.Spacing)
        if step <= 1e-6:
            return []
        if b < a:
            a, b = b, a
        st = []
        k = 0
        while a + k * step <= b + 1e-9 and k < MAX_COPIES:
            st.append(a + k * step)
            k += 1
    shift = float(obj.OffsetS) + float(getattr(obj, "CtxS", 0.0))
    return [s + shift for s in st][:MAX_COPIES]


def array_frames(obj):
    path = array_path(obj)
    if path is None:
        return [], None
    start = _start_of(path)
    total = _length_of(path)
    local = [s - start for s in array_stations(obj)]
    local = [s for s in local if -1e-6 <= s <= total + 1e-6]
    local = [min(max(s, 0.0), total) for s in local]
    if _ptype(path) == "ProfileFeature":
        if path.ProfileKind == "Polyline":
            raise ValueError("elements by station need a Function profile")
        return PF.profile_frames_at(path, local, obj.Orientation, obj.Level), path
    from CoordinateManager.CoordinateManager import CoordinateManager
    cm = CoordinateManager(path)
    return [PF.alignment_frame(cm, s, 0.0, obj.Orientation) for s in local], None


def array_placements(obj):
    """Placements of the copies (in the order of the stations)."""
    frames, prof = array_frames(obj)
    rot = (float(obj.RotZ), float(obj.RotY), float(obj.RotX))
    out = []
    missing = 0
    for f in frames:
        n, dz = float(obj.OffsetN), float(obj.OffsetZ)
        if not (obj.Anchor and obj.Host is not None):
            # hung on a template point = follows that point (its solid's
            # offsets); otherwise the assembly insertion applies
            n += float(getattr(obj, "CtxN", 0.0))
            dz += float(getattr(obj, "CtxZ", 0.0))
        if obj.Anchor and obj.Host is not None:
            p = anchor_position(obj.Host, f, obj.Anchor, prof)
            if p is None:
                missing += 1
                continue
            n, dz = n + p[0], dz + p[1]
        out.append(frame_placement(f, n, dz, rot))
    return out, missing


class PartArrayFeature:
    PROXY_TYPE = ARRAY_TYPE

    def __init__(self, obj):
        obj.Proxy = self
        ensure_array_properties(obj)

    def execute(self, obj):
        ensure_array_properties(obj)
        problems = []
        sh = local_shape(obj.Source) if obj.Source is not None else None
        copies = []
        if sh is None:
            problems.append("no source")
        else:
            try:
                pls, missing = array_placements(obj)
                if missing:
                    problems.append("anchor %s missing at %d station(s)" % (obj.Anchor, missing))
                for pl in pls:
                    c = sh.copy()
                    c.Placement = pl
                    copies.append(c)
            except Exception as e:
                problems.append(str(e))
        obj.Count = len(copies)
        obj.Shape = Part.makeCompound(copies) if copies else Part.Shape()
        text = "; ".join(problems) if problems else "none"
        if obj.Problems != text:
            obj.Problems = text
        if problems and copies == [] and obj.Source is not None:
            App.Console.PrintWarning("[Part] %s: %s\n" % (obj.Label, text))

    def onDocumentRestored(self, obj):
        ensure_array_properties(obj)

    def __getstate__(self):
        return {"type": self.PROXY_TYPE}

    def __setstate__(self, state):
        return None


def make_array(part, source, role="Fuse", spacing=5.0, from_station=None,
               to_station=None, stations=None, anchor="", offset_n=0.0,
               offset_z=0.0, offset_s=0.0, rot=(0.0, 0.0, 0.0),
               owns_source=False, name=None, host=None):
    """Add elements along the path to a part. Default range = the base's.
    host = the solid giving the template points (default: the part's base,
    else the part's Host)."""
    doc = part.Document
    obj = doc.addObject("Part::FeaturePython", "PartElements")
    PartArrayFeature(obj)
    _attach_vp(obj, "array")
    obj.Source = source
    obj.OwnsSource = bool(owns_source)
    obj.Host = host or host_of(part)
    obj.Path = part.Path
    a, b = part_range(part)
    obj.Role = role
    h = obj.Host
    if getattr(h, "Orientation", None) in PF.ORIENTATIONS:
        obj.Orientation = h.Orientation
    obj.Spacing = float(spacing)
    obj.FromStation = a if from_station is None else float(from_station)
    obj.ToStation = b if to_station is None else float(to_station)
    if stations:
        obj.Placing = "Stations"
        obj.Stations = "; ".join("%g" % s for s in stations)
    obj.Anchor = anchor or ""
    obj.OffsetN, obj.OffsetZ, obj.OffsetS = float(offset_n), float(offset_z), float(offset_s)
    obj.RotZ, obj.RotY, obj.RotX = (float(v) for v in rot)
    obj.Label = name or ("%s (%s)" % (getattr(source, "Label", "Elements"), role))
    if source is not None:
        _hide(source)
        try:
            source.Placement = App.Placement()
        except Exception:
            pass
    _hide(obj)
    part.Features = list(part.Features) + [obj]
    return obj


# -------------------------------------------------------------------------
#  The part
# -------------------------------------------------------------------------

def ensure_part_properties(obj):
    names = obj.PropertiesList
    add = obj.addProperty
    with _Busy(obj):
        if "Base" not in names:
            add("App::PropertyLinkGlobal", "Base", "Part",
                "Base solid (a ProfileSolid from a section template, or any solid)")
        if "OwnsBase" not in names:
            add("App::PropertyBool", "OwnsBase", "Part",
                "The base was made for this part (deleted with it)")
            obj.setEditorMode("OwnsBase", 2)
        if "Path" not in names:
            add("App::PropertyLinkGlobal", "Path", "Part",
                "Profile / alignment for elements when the base has no profile")
        if "Host" not in names:
            add("App::PropertyLinkGlobal", "Host", "Part",
                "A part without a base: the solid whose template points and range "
                "its elements use (e.g. the concrete strip the plates sit on)")
        if "CutBy" not in names:
            add("App::PropertyLinkListGlobal", "CutBy", "Cuts",
                "Parts / assemblies that cut cavities into this part")
        if "CutModes" not in names:
            add("App::PropertyString", "CutModes", "Cuts",
                "JSON {object name: Cutters | Shape}: cut by the tool's Cutter "
                "elements (default) or by its whole shape")
            obj.CutModes = "{}"
        if "Features" not in names:
            add("App::PropertyLinkListGlobal", "Features", "Part",
                "Elements along the path (fuse / cut / separate / cutter)")
        if "PartName" not in names:
            add("App::PropertyString", "PartName", "Part",
                "Name of the element in the construction")
        if "Material" not in names:
            add("App::PropertyString", "Material", "Part",
                "Material of the whole part (FreeCAD material library name)")
        if "Detail" not in names:
            add("App::PropertyEnumeration", "Detail", "Part",
                "Full: booleans with the elements. Fast: the base and the fused / "
                "separate elements side by side, no booleans, no cuts")
            obj.Detail = list(DETAILS)
            obj.Detail = "Full"
        if "ParamMap" not in names:
            add("App::PropertyString", "ParamMap", "Part",
                "Mirror property -> template parameter (JSON)")
            obj.setEditorMode("ParamMap", 2)
        for p, doc in (("Volume", "Volume of the solids [m^3]"),
                       ("Density", "Density of the material [kg/m^3]"),
                       ("Mass", "Mass [kg]")):
            if p not in names:
                add("App::PropertyFloat", p, "Quantities", doc)
                obj.setEditorMode(p, 1)
        if "Problems" not in names:
            add("App::PropertyString", "Problems", "Part", "What went wrong (read only)")
            obj.setEditorMode("Problems", 1)


def part_range(part):
    """(from, to) absolute stations the base covers."""
    base = host_of(part)
    path = getattr(base, "Profile", None) if base is not None else None
    path = path or part.Path
    if path is None:
        return 0.0, 0.0
    start = _start_of(path)
    if base is not None and getattr(base, "LimitRange", False):
        return float(base.FromStation), float(base.ToStation)
    return start, start + _length_of(path)


def host_of(part):
    """The solid giving a part its range and template points."""
    return part.Base if part.Base is not None else getattr(part, "Host", None)


def template_params(base):
    """[(name, number)] of the base's template / assembly (numeric only)."""
    asm = SF.assembly_of(base) if base is not None else {}
    out = []
    for name, v in (asm.get("params") or {}).items():
        val = v.get("value") if isinstance(v, dict) else v
        if isinstance(val, bool):
            continue
        if isinstance(val, (int, float)):
            out.append((name, float(val)))
    return out


def base_overrides(part):
    return _load(getattr(part.Base, "AssemblyOverrides", "") if part.Base else "", {})


def param_map(part):
    return _load(getattr(part, "ParamMap", ""), {})


def _build_mirrors(part):
    pm = {}
    with _Busy(part):
        for m in list(param_map(part).keys()):
            if m in part.PropertiesList:
                try:
                    part.removeProperty(m)
                except Exception:
                    pass
        taken = set(part.PropertiesList)
        ov = base_overrides(part)
        for name, val in template_params(part.Base):
            m = _ident(name)
            if m in taken:
                m = "Param_" + m
            taken.add(m)
            part.addProperty("App::PropertyFloat", m, PARAM_GROUP,
                             "Template parameter %s (a change applies to this part only)" % name)
            setattr(part, m, float(ov.get(name, val)))
            pm[m] = name
        part.ParamMap = json.dumps(pm)
    return pm


def _sync_mirrors(part):
    names = [n for n, _v in template_params(part.Base)]
    pm = param_map(part)
    if sorted(pm.values()) != sorted(names):
        _build_mirrors(part)
        return
    vals = dict(template_params(part.Base))
    ov = base_overrides(part)
    with _Busy(part):
        for m, name in pm.items():
            if m not in part.PropertiesList:
                continue
            v = float(ov.get(name, vals.get(name, 0.0)))
            if abs(float(getattr(part, m)) - v) > 1e-12:
                setattr(part, m, v)


def set_param(part, mirror_or_name, value):
    """Override a template parameter for THIS part."""
    pm = param_map(part)
    name = pm.get(mirror_or_name, mirror_or_name)
    base = part.Base
    if base is None or "AssemblyOverrides" not in base.PropertiesList:
        raise ValueError("%s has no template base" % part.Label)
    ov = base_overrides(part)
    ov[name] = float(value)
    base.AssemblyOverrides = json.dumps(ov, sort_keys=True)
    m = next((k for k, v in pm.items() if v == name), None)
    if m is not None:
        with _Busy(part):
            setattr(part, m, float(value))
    part.touch()


def reset_params(part, names=None):
    """Give template parameters back to the template (all when None)."""
    base = part.Base
    if base is None or "AssemblyOverrides" not in base.PropertiesList:
        return
    pm = param_map(part)
    ov = base_overrides(part)
    for n in (list(ov.keys()) if names is None else [pm.get(x, x) for x in names]):
        ov.pop(n, None)
    base.AssemblyOverrides = json.dumps(ov, sort_keys=True) if ov else ""
    part.touch()


def _solids(shape):
    if shape is None or shape.isNull():
        return []
    return list(shape.Solids)


def _overlap(a, b):
    try:
        return a.BoundBox.intersect(b.BoundBox)
    except Exception:
        return True


class PartFeature:
    PROXY_TYPE = PART_TYPE

    def __init__(self, obj):
        obj.Proxy = self
        ensure_part_properties(obj)

    def execute(self, obj):
        ensure_part_properties(obj)
        problems = []
        base = obj.Base
        base_solids = _solids(base.Shape) if base is not None and hasattr(base, "Shape") else []
        if base is not None and not base_solids:
            problems.append("the base has no solid")
        fuse, cut, sep = [], [], []
        for f in obj.Features:
            if not hasattr(f, "Shape"):
                continue
            role = getattr(f, "Role", "Fuse")
            sol = _solids(f.Shape)
            if role == "Fuse":
                fuse += sol
            elif role == "Cut":
                cut += sol
            elif role == "Separate":
                sep += sol
        result = base_solids
        if obj.Detail == "Full" and base_solids:
            try:
                result = self._booleans(base_solids, fuse, cut)
            except Exception as e:
                problems.append("boolean failed (%s): shown without booleans" % e)
                result = base_solids + fuse
        else:
            result = base_solids + fuse
        result = list(result) + sep
        if obj.Detail == "Full" and obj.CutBy and result:
            tools = []
            for t in obj.CutBy:
                tools += tool_shapes(t, cut_mode(obj, t))
            if tools:
                try:
                    cut_res = []
                    for s in result:
                        tt = [t for t in tools if _overlap(s, t)]
                        cut_res += _solids(s.cut(tt)) if tt else [s]
                    result = cut_res
                except Exception as e:
                    problems.append("cut by other bodies failed (%s)" % e)
        shape = Part.makeCompound(result) if result else Part.Shape()
        obj.Shape = shape
        vol = 0.0
        try:
            vol = sum(abs(s.Volume) for s in shape.Solids)
        except Exception:
            pass
        from InfraBlocks import Blocks as B
        dens = B.density(obj.Material)
        with _Busy(obj):
            obj.Volume = vol
            obj.Density = dens
            obj.Mass = vol * dens
            text = "; ".join(problems) if problems else "none"
            if obj.Problems != text:
                obj.Problems = text
        mat = B.find_material(obj.Material)
        if mat is not None and "ShapeMaterial" in obj.PropertiesList:
            try:
                if obj.ShapeMaterial.Name != mat.Name:
                    obj.ShapeMaterial = mat
            except Exception:
                pass
        _sync_mirrors(obj)

    @staticmethod
    def _booleans(base_solids, fuse, cut):
        out = []
        for b in base_solids:
            cur = b
            tools = [t for t in fuse if _overlap(cur, t)]
            if tools:
                cur = cur.fuse(tools)
                try:
                    cur = cur.removeSplitter()
                except Exception:
                    pass
            tools = [t for t in cut if _overlap(cur, t)]
            if tools:
                cur = cur.cut(tools)
            out += _solids(cur)
        # fused elements that touch no base solid stay as they are
        rest = [t for t in fuse if not any(_overlap(b, t) for b in base_solids)]
        return out + rest

    def onChanged(self, obj, prop):
        if (obj.Document.Name, obj.Name) in _BUSY or _restoring(obj):
            return
        pm = param_map(obj)
        if prop in pm:
            set_param(obj, prop, getattr(obj, prop))
        elif prop == "PartName" and obj.PartName:
            obj.Label = obj.PartName

    def onDocumentRestored(self, obj):
        ensure_part_properties(obj)

    def __getstate__(self):
        return {"type": self.PROXY_TYPE}

    def __setstate__(self, state):
        return None


def _attach_vp(obj, kind):
    if not App.GuiUp:
        return
    try:
        from InfraParts.PartViewProvider import PartViewProvider, ArrayViewProvider
        (PartViewProvider if kind == "part" else ArrayViewProvider)(obj.ViewObject)
    except Exception as e:
        App.Console.PrintWarning("[Part] view provider: %s\n" % e)


def make_part(base=None, name="Part", material="", path=None, owns_base=False,
              host=None, doc=None):
    """A part. Without a base it holds only elements; `host` then gives
    their range and template points."""
    doc = doc or (base or host or path).Document
    obj = doc.addObject("Part::FeaturePython", "InfraPart")
    PartFeature(obj)
    _attach_vp(obj, "part")
    with _Busy(obj):
        obj.Base = base
        obj.OwnsBase = bool(owns_base)
        obj.Path = path
        obj.PartName = name
        obj.Label = name
        obj.Material = material or ""
        obj.Host = host
        if path is None and host is not None and getattr(host, "Profile", None) is None:
            obj.Path = getattr(host, "Path", None)
    _build_mirrors(obj)
    if base is not None:
        _hide(base)
    return obj


def make_template_part(profile, template, name="Part", material="", overrides=None,
                       step=5.0, orientation=PF.ORIENT_VERTICAL, from_station=None,
                       to_station=None):
    """A part whose base is a ProfileSolid built from a section template
    along `profile` (owned by the part)."""
    base = SF.make_profile_solid(profile, [], name="PartBase", step=step,
                                 orientation=orientation)
    base.Template = template
    base.AssemblyOverrides = json.dumps(overrides) if overrides else ""
    if from_station is not None and to_station is not None:
        base.LimitRange = True
        base.FromStation, base.ToStation = float(from_station), float(to_station)
    base.Label = "%s base" % name
    return make_part(base, name, material, owns_base=True)


def parts(doc):
    return [o for o in (doc.Objects if doc else []) if is_part(o)]


def part_of(array):
    for o in array.InList:
        if is_part(o) and array in o.Features:
            return o
    return None


def remove_array(part, array):
    """Take an array out of its part and delete it with an owned source."""
    doc = array.Document
    if part is not None:
        part.Features = [f for f in part.Features if f is not array]
    src = array.Source if array.OwnsSource else None
    doc.removeObject(array.Name)
    if src is not None and not src.InList:
        _remove_source(src)


def release_array(array):
    """Before the GUI deletes an array: unlink it from its part and delete
    its owned source (the array itself is deleted by the caller)."""
    part = part_of(array)
    if part is not None:
        part.Features = [f for f in part.Features if f is not array]
    src = array.Source if array.OwnsSource else None
    if src is not None:
        array.Source = None
        if not src.InList:
            _remove_source(src)


def _remove_source(src):
    doc = src.Document
    try:
        from InfraBlocks import Blocks as B
        if B.is_instance(src):
            B.delete_instance(src)
            return
    except Exception:
        pass
    doc.removeObject(src.Name)


def delete_part(part):
    """Remove the part with what it owns (base, arrays, their sources)."""
    doc = part.Document
    name = part.Name
    base = release_part(part)
    doc.removeObject(name)
    if base is not None and doc.getObject(base.Name) is not None and not base.InList:
        doc.removeObject(base.Name)


def release_part(part):
    """Delete the arrays of a part (with their owned sources) and return the
    owned base, still in the document; unlinked so the caller can remove it
    after the part."""
    for a in list(part.Features):
        remove_array(part, a)
    base = part.Base if part.OwnsBase else None
    return base


CUT_MODES = ("Cutters", "Shape")


def cut_mode(part, tool):
    m = _load(getattr(part, "CutModes", ""), {}).get(tool.Name, "Cutters")
    return m if m in CUT_MODES else "Cutters"


def tool_shapes(tool, mode="Cutters"):
    """Solids that cut with `tool`: a part's Cutter elements (mode Cutters)
    or its whole shape (Shape); for an assembly those of all its parts."""
    if is_part(tool):
        if mode == "Shape":
            return _solids(tool.Shape)
        return cutter_shapes(tool)
    out = []
    for m in getattr(tool, "Members", []) or []:
        out += tool_shapes(m, mode)
    return out


def add_cut(part, tool, mode="Cutters"):
    """`tool` (part or assembly) cuts a cavity into `part`. Refused when it
    would make a dependency loop (the tool already depends on the part)."""
    if tool is part or part in tool.OutListRecursive:
        raise ValueError("%s depends on %s: it cannot cut it" % (tool.Label, part.Label))
    if not is_part(part):
        raise ValueError("only a part can be cut")
    modes = _load(part.CutModes, {})
    modes[tool.Name] = mode if mode in CUT_MODES else "Cutters"
    with _Busy(part):
        part.CutModes = json.dumps(modes, sort_keys=True)
    if tool not in part.CutBy:
        part.CutBy = list(part.CutBy) + [tool]
    part.touch()


def remove_cut(part, tool):
    modes = _load(part.CutModes, {})
    modes.pop(tool.Name, None)
    with _Busy(part):
        part.CutModes = json.dumps(modes, sort_keys=True)
    part.CutBy = [t for t in part.CutBy if t is not tool]


def cutter_shapes(part):
    """Solids of the Cutter arrays (for the assembly, stage 3)."""
    out = []
    for f in part.Features:
        if getattr(f, "Role", "") == "Cutter" and hasattr(f, "Shape"):
            out += _solids(f.Shape)
    return out
