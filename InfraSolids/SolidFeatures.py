# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraSolids/SolidFeatures.py
#
# Parametric objects built on alignments and profiles:
#
#   ProfileSolidFeature  a closed cross-section extruded ALONG A PROFILE: the
#                        section (n, dz) is placed in a frame at every sample
#                        of the profile (so the solid follows the profile in
#                        space, both in plan and in elevation) and the frames
#                        are joined by a ruled loft. A vertical jump of the
#                        profile gives separate solids.
#   PathArrayFeature     copies of an object placed along an alignment (plan
#                        only, the elevation of the source is kept) or along
#                        a profile (elevation and pitch follow the profile).
#
# Both recompute when the alignment / profile changes (links give the
# dependency) and carry BIMProperties, a JSON dict of free properties that
# describes the model (material, class, ...). The cross-section designer will
# fill the same dict.
#
# Station properties (FromStation / ToStation) are ABSOLUTE stations as shown
# to the user; profile stations s are local, so StartStation is subtracted.

import json
import math

import FreeCAD as App
import Part
from FreeCAD import Vector

from InfraSolids import PathFrames as PF
from InfraSolids import Assembly as AS
from InfraSolids import Elements as EL
from InfraSolids import Layout
from InfraSolids import TargetSources as TS

MAX_SECTIONS = 2000
MAX_COPIES = 5000


def ensure_bim_properties(obj):
    if "BIMProperties" not in obj.PropertiesList:
        obj.addProperty("App::PropertyString", "BIMProperties", "BIM",
                        "JSON dict of model properties (material, class, ...)")
        obj.BIMProperties = "{}"


def ensure_assembly_properties(obj):
    names = obj.PropertiesList
    if "AssemblyData" not in names:
        obj.addProperty("App::PropertyString", "AssemblyData", "Assembly",
                        "JSON parametric section (see InfraSolids/Assembly.py); "
                        "when set it replaces SectionPoints")
        obj.AssemblyData = ""
    if "AssemblyOverrides" not in names:
        obj.addProperty("App::PropertyString", "AssemblyOverrides", "Assembly",
                        "JSON dict replacing assembly parameters")
        obj.AssemblyOverrides = ""
    if "ShapeInfo" not in names:
        obj.addProperty("App::PropertyString", "ShapeInfo", "Assembly",
                        "JSON list describing the solids made from the "
                        "assembly (name, fill, properties, volume), read-only")
        obj.ShapeInfo = "[]"
        obj.setEditorMode("ShapeInfo", 1)
    if "Template" not in names:
        # global: a solid moved into a body (App::Part) keeps its template
        obj.addProperty("App::PropertyLinkGlobal", "Template", "Assembly",
                        "Section template (made in the template designer); "
                        "when set its assembly replaces AssemblyData")


def assembly_of(obj):
    """The assembly a solid is built from: its template's, else its own."""
    tpl = getattr(obj, "Template", None)
    if tpl is not None and "AssemblyData" in getattr(tpl, "PropertiesList", []):
        return _json(tpl.AssemblyData, {})
    return _json(getattr(obj, "AssemblyData", ""), {})


def ensure_target_properties(obj):
    if "TargetData" not in obj.PropertiesList:
        obj.addProperty("App::PropertyString", "TargetData", "Targets",
                        "JSON {template target: {obj, sub}}")
        obj.TargetData = "{}"
        obj.addProperty("App::PropertyLinkListGlobal", "TargetLinks", "Targets",
                        "Objects assigned to the targets (recompute dependency)")
        obj.addProperty("App::PropertyStringList", "BuildProblems", "Targets",
                        "Problems met while building (read-only)")
        obj.setEditorMode("BuildProblems", 1)


def target_assignments(obj):
    """{target: (object, sub)} of a solid; deleted objects are left out."""
    out = {}
    if "TargetData" not in getattr(obj, "PropertiesList", []):
        return out
    for name, rec in _json(obj.TargetData, {}).items():
        o = obj.Document.getObject(rec.get("obj", "")) if isinstance(rec, dict) else None
        if o is not None:
            out[name] = (o, rec.get("sub", ""))
    return out


def set_targets(obj, assignments):
    """assignments {target: (object, sub) or None}; replaces them all.
    An object built from this solid is refused (dependency loop)."""
    ensure_target_properties(obj)
    data, links = {}, []
    for name, got in assignments.items():
        if not got or got[0] is None:
            continue
        o, sub = got
        if o == obj or obj in o.OutListRecursive:
            raise ValueError("%s depends on this solid and cannot be its target" % o.Label)
        data[name] = {"obj": o.Name, "sub": sub or ""}
        if o not in links:
            links.append(o)
    obj.TargetLinks = links
    obj.TargetData = json.dumps(data)


def target_sources(obj):
    decls = assembly_of(obj).get("targets") or {}
    return TS.Sources(target_assignments(obj), decls)


def ensure_gap_property(obj):
    if "Gaps" not in obj.PropertiesList:
        obj.addProperty("App::PropertyString", "Gaps", "Extrusion",
                        "JSON list of [from, to] ABSOLUTE stations where there is "
                        "NO solid (breaks), e.g. [[1200, 1260]]")
        obj.Gaps = "[]"


def ensure_excluded_property(obj):
    if "Excluded" not in obj.PropertiesList:
        obj.addProperty("App::PropertyString", "Excluded", "Extrusion",
                        "JSON list of pieces taken out of this solid and made independent: "
                        '[{"name": ..., "piece": k, "object": ...}]')
        obj.Excluded = "[]"


def excluded_pieces(obj):
    out = _json(obj.Excluded, []) if "Excluded" in obj.PropertiesList else []
    return [e for e in out if isinstance(e, dict)]


BODY_KINDS = ("Solid", "Shell", "Surface")


def ensure_kind_property(obj):
    """BodyKind: Solid (closed + filled outline), Shell (closed outline, no
    fill: only the faces) or Surface (open outline)."""
    if "BodyKind" not in obj.PropertiesList:
        obj.addProperty("App::PropertyEnumeration", "BodyKind", "Extrusion",
                        "Solid: closed filled outline. Shell: closed outline, "
                        "faces only. Surface: open outline")
        obj.BodyKind = list(BODY_KINDS)
        obj.BodyKind = "Solid"


def default_view(obj):
    """Give a Part::FeaturePython the standard Part view provider. Without
    `ViewObject.Proxy = 0` the display modes are never attached in the GUI: the
    eye is on, the shape is valid, yet nothing is drawn in the 3D view."""
    try:
        vo = obj.ViewObject
        if vo is not None:
            vo.Proxy = 0
    except Exception:
        pass


def _json(text, default):
    try:
        v = json.loads(text) if text else default
        return v if isinstance(v, type(default)) else default
    except Exception:
        return default


def bim_properties(obj):
    try:
        d = json.loads(obj.BIMProperties) if obj.BIMProperties else {}
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def section_offset(obj):
    """(n, dz) shift of a solid's section: its own OffsetN / OffsetZ plus
    CtxN / CtxZ, the insertion of the assemblies it sits in (written by
    InfraParts/Assemblies.propagate; absent outside assemblies)."""
    return (float(getattr(obj, "OffsetN", 0.0)) + float(getattr(obj, "CtxN", 0.0)),
            float(getattr(obj, "OffsetZ", 0.0)) + float(getattr(obj, "CtxZ", 0.0)))


def _start(profile):
    try:
        return float(profile.ParentAxis.StartStation)
    except Exception:
        return 0.0


# -------------------------------------------------------------------------
#  Extrusion along a profile
# -------------------------------------------------------------------------

class ProfileSolidFeature:
    PROXY_TYPE = "ProfileSolidFeature"

    def __init__(self, obj):
        obj.Proxy = self
        obj.addProperty("App::PropertyLink", "Profile", "Extrusion",
                        "Profile that is the axis of the extrusion")
        obj.addProperty("App::PropertyVectorList", "SectionPoints", "Extrusion",
                        "Closed section polygon: x = offset n (+ right), "
                        "y = dz (+ up), relative to the profile point")
        obj.SectionPoints = []
        obj.addProperty("App::PropertyEnumeration", "Orientation", "Extrusion",
                        "Vertical: section in a vertical plane. "
                        "Normal: perpendicular to the sloped profile")
        obj.Orientation = list(PF.ORIENTATIONS)
        obj.Orientation = PF.ORIENT_VERTICAL
        obj.addProperty("App::PropertyFloat", "Step", "Extrusion",
                        "Distance between sections along the profile (m)")
        obj.Step = 5.0
        obj.addProperty("App::PropertyBool", "LimitRange", "Extrusion",
                        "Build only between FromStation and ToStation")
        obj.LimitRange = False
        obj.addProperty("App::PropertyFloat", "FromStation", "Extrusion",
                        "Start station (absolute, m)")
        obj.addProperty("App::PropertyFloat", "ToStation", "Extrusion",
                        "End station (absolute, m)")
        obj.addProperty("App::PropertyFloat", "OffsetN", "Extrusion",
                        "Extra lateral shift of the whole section (m)")
        obj.addProperty("App::PropertyFloat", "OffsetZ", "Extrusion",
                        "Extra vertical shift of the whole section (m)")
        obj.OffsetN = 0.0
        obj.OffsetZ = 0.0
        obj.addProperty("App::PropertyFloat", "Volume3D", "Extrusion",
                        "Volume of the solid (m3, read-only)")
        obj.setEditorMode("Volume3D", 1)
        ensure_bim_properties(obj)
        ensure_assembly_properties(obj)
        ensure_gap_property(obj)
        ensure_kind_property(obj)
        ensure_target_properties(obj)

    def execute(self, obj):
        ensure_target_properties(obj)
        ensure_kind_property(obj)
        ensure_bim_properties(obj)
        ensure_assembly_properties(obj)
        ensure_gap_property(obj)
        ensure_excluded_property(obj)
        prof = obj.Profile
        pts = [(v.x, v.y) for v in obj.SectionPoints]
        assembly = assembly_of(obj)
        if prof is None or (len(pts) < (2 if obj.BodyKind == "Surface" else 3) and not assembly):
            obj.Shape = Part.Shape()
            obj.Volume3D = 0.0
            obj.ShapeInfo = "[]"
            return
        try:
            shape = self.build(obj, prof, pts, assembly)
        except Exception as e:
            App.Console.PrintError("[ProfileSolid] %s\n" % str(e))
            obj.BuildProblems = ["Not built: %s" % str(e)]
            obj.ShapeInfo = "[]"
            shape = Part.Shape()
        obj.Shape = shape
        try:
            if shape.isNull():
                obj.Volume3D = 0.0
            elif assembly:
                # only the solids: open surfaces of the template add nothing
                obj.Volume3D = sum(abs(float(x.Volume)) for x in shape.Solids)
            else:
                obj.Volume3D = abs(float(shape.Volume)) if obj.BodyKind == "Solid" else 0.0
        except Exception:
            obj.Volume3D = 0.0

    @staticmethod
    def build(obj, prof, pts, assembly=None):
        s_from = s_to = None
        st = _start(prof)
        if obj.LimitRange:
            s_from, s_to = obj.FromStation - st, obj.ToStation - st
        step = max(float(obj.Step), 0.25)
        gaps = _json(obj.Gaps, []) if "Gaps" in obj.PropertiesList else []
        if gaps and prof.ProfileKind == "Function":
            # breaks: build every stretch between the gaps on its own
            from InfraSolids import Contours as CT
            lo = 0.0 if s_from is None else s_from
            try:
                hi = float(prof.ParentAxis.TotalLength) if s_to is None else s_to
            except Exception:
                hi = s_to if s_to is not None else 0.0
            local = [[float(g[0]) - st, float(g[1]) - st] for g in gaps if len(g) >= 2]
            pieces = []
            for a, b in CT.segments_without_gaps(lo, hi, local):
                pieces += PF.profile_pieces(prof, step, obj.Orientation, a, b)
        else:
            pieces = PF.profile_pieces(prof, step, obj.Orientation, s_from, s_to)
        if assembly:
            return _build_assembly(obj, prof, assembly, pieces)
        obj.ShapeInfo = "[]"
        solids = []
        kind = obj.BodyKind
        on, oz = section_offset(obj)
        for frames in pieces:
            frames = _thin(frames, MAX_SECTIONS)
            wires = []
            for f in frames:
                ring = [f.point(n + on, dz + oz) for n, dz in pts]
                wires.append(Part.makePolygon(ring if kind == "Surface" else ring + [ring[0]]))
            if len(wires) < 2:
                continue
            solid = Part.makeLoft(wires, kind == "Solid", True)
            try:
                if kind == "Solid" and solid.Volume < 0:
                    solid.reverse()
            except Exception:
                pass
            solids.append(solid)
        if not solids:
            return Part.Shape()
        return solids[0] if len(solids) == 1 else Part.makeCompound(solids)

    def onChanged(self, obj, prop):
        # a solid depends on the block definitions its template places
        if prop in ("Template", "AssemblyData") and "Restore" not in obj.State:
            EL.sync_block_links(obj)

    def __getstate__(self):
        return {"type": self.PROXY_TYPE}

    def __setstate__(self, state):
        return None


def _frame_context(prof, f):
    h = math.hypot(f.forward.x, f.forward.y)
    return {"s": f.s + _start(prof), "grade": (f.forward.z / h) if h > 1e-12 else 0.0,
            "z": f.z}


MAX_COPIES = 3000       # rigid copies are cheap to make, but heavy to draw
MAX_SOLIDS = 600        # one loft takes ~15 ms; thousands of pieces freeze FreeCAD


def _build_assembly(obj, prof, assembly, pieces):
    """One solid per run of frames in which a shape keeps its vertex count
    (a rule that changes the topology - an `if`, a loop count - starts a new
    solid). ShapeInfo lists them with fill and properties."""
    overrides = _json(obj.AssemblyOverrides, {})
    on, oz = section_offset(obj)
    solids, info = [], []
    sources = target_sources(obj)
    problems = []
    n_copies = [0]

    def evaluate(f):
        context = _frame_context(prof, f)
        context["targets"] = sources.at(prof, f, on, oz)
        r = AS.evaluate(assembly, context, overrides)
        for e in r["errors"]:
            if e not in problems and len(problems) < 30:
                problems.append(e)
        return r
    st = _start(prof)
    ends = [f.s for frames in pieces for f in (frames[0], frames[-1])]
    lo, hi = (min(ends), max(ends)) if ends else (0.0, 0.0)

    def loft(name, run, piece=None):
        """run: [(frame, shape dict, points)] of one solid."""
        if len(solids) - n_copies[0] >= MAX_SOLIDS:
            note = ("Stopped at %d solids: the range is too long for this template "
                    "(rings / pieces). Use 'Limit range' or a longer piece step." % MAX_SOLIDS)
            if note not in problems:
                problems.append(note)
            return
        if len(run) < 2:
            return
        first = run[0][1]
        kind = first.get("kind", "Solid")

        def lofted(loops):
            wires = []
            for (f, _sh, _pts, _holes), pts in zip(run, loops):
                ring = [f.point(n + on, dz + oz) for n, dz in pts]
                wires.append(Part.makePolygon(ring if kind == "Surface" else ring + [ring[0]]))
            shape = Part.makeLoft(wires, kind == "Solid", True)
            try:
                if kind == "Solid" and shape.Volume < 0:
                    shape.reverse()
            except Exception:
                pass
            return shape

        solid = lofted([item[2] for item in run])
        inner = [lofted([item[3][i] for item in run]) for i in range(len(run[0][3]))]
        if inner:           # openings of a drawn figure
            if kind == "Solid":
                solid = solid.cut(Part.makeCompound(inner))
                if len(solid.Solids) == 1:
                    solid = solid.Solids[0]
            else:
                solid = Part.makeShell(solid.Faces + [x for h in inner for x in h.Faces])
        solids.append(solid)
        try:
            measure = abs(float(solid.Volume)) if kind == "Solid" else 0.0
            area = float(solid.Area) if kind != "Solid" else 0.0
        except Exception:
            measure = area = 0.0
        item = {"name": name, "kind": kind, "fill": first["fill"],
                "properties": first["properties"],
                "from_s": run[0][0].s + st, "to_s": run[-1][0].s + st,
                "volume": measure, "area": area}
        if piece is not None:
            item["piece"] = piece
        info.append(item)

    def build_run(name, pairs, piece=None, angle=0.0, pivot=(0.0, 0.0)):
        """pairs: [(frame, result)]; a change of the vertex count or a frame
        without the shape ends the solid."""
        run = []
        for f, r in pairs:
            sh = next((x for x in r["shapes"] if x["name"] == name), None)
            if sh is None or (run and (_sizes(sh) != _sizes(run[-1][1])
                                       or sh.get("kind") != run[-1][1].get("kind"))):
                loft(name, run, piece)
                run = []
            if sh is not None:
                run.append((f, sh, Layout.rotate(sh["points"], angle, pivot),
                            [Layout.rotate(h, angle, pivot) for h in sh.get("holes") or []]))
        loft(name, run, piece)

    skip = set((e.get("name"), e.get("piece")) for e in excluded_pieces(obj))
    cache = {}                      # template solids of identical pieces
    at_mid = {}                     # station -> (frame, evaluation)

    def copies(name, layout, frames, results):
        """Pieces as rigid copies of one built piece."""
        a0, b0 = frames[0].s, frames[-1].s
        for k, a, b in Layout.spans(layout, lo, hi):
            a, b = max(a, a0), min(b, b0)
            if b - a <= Layout.EPS or (name, k) in skip:
                continue
            if n_copies[0] >= MAX_COPIES:
                note = ("Stopped at %d pieces: use 'Limit range' or a longer piece step."
                        % MAX_COPIES)
                if note not in problems:
                    problems.append(note)
                return
            mid = round((a + b) / 2.0, 6)
            if mid not in at_mid:       # the segments of one ring share the evaluation
                f = PF.profile_frames_at(prof, [mid], obj.Orientation)[0]
                at_mid[mid] = (f, evaluate(f))
            f, res = at_mid[mid]
            sh = next((x for x in res["shapes"] if x["name"] == name), None)
            if sh is None or not sh["points"]:
                continue
            kind = sh.get("kind", "Solid")
            roll, pivot = Layout.roll_angle(layout, k, a + st), layout.get("pivot") or (0.0, 0.0)
            loops = [[(n + on, dz + oz) for n, dz in Layout.rotate(lp, roll, pivot)]
                     for lp in [sh["points"]] + list(sh.get("holes") or [])]
            pts = loops[0]
            key = (name, kind, round(b - a, 6),
                   tuple(tuple((round(n, 6), round(z, 6)) for n, z in lp) for lp in loops))
            tmpl = cache.get(key)
            if tmpl is None:
                try:
                    tmpl = _rigid_piece(kind, pts, b - a, loops[1:])
                except Exception as e:
                    problems.append("piece %s %d: %s" % (name, k, e))
                    tmpl = False
                cache[key] = tmpl
            if not tmpl:
                continue
            solids.append(tmpl[0].transformed(_rigid_matrix(f), False))
            n_copies[0] += 1
            info.append({"name": name, "kind": kind, "fill": sh["fill"],
                         "properties": sh["properties"], "from_s": a + st, "to_s": b + st,
                         "volume": tmpl[1], "area": tmpl[2], "piece": k})

    elements = {}                   # block element name -> its layout
    used = []                       # the thinned pieces of the path
    for frames in pieces:
        frames = _thin(frames, MAX_SECTIONS)
        used.append(frames)
        results = [evaluate(f) for f in frames]
        for r in results:
            for el in r.get("elements", []):
                elements.setdefault(el["name"], el["layout"])
        names = {}                    # name -> layout of its first contour
        for r in results:
            for sh in r["shapes"]:
                if sh["name"] not in names:
                    names[sh["name"]] = sh.get("layout")
        for name, layout in names.items():
            if not layout:
                build_run(name, list(zip(frames, results)))
                continue
            if prof.ProfileKind != "Function":
                raise ValueError("pieces along the axis need a Function profile")
            if layout.get("copies"):
                copies(name, layout, frames, results)
                continue
            a0, b0 = frames[0].s, frames[-1].s
            for k, a, b in Layout.spans(layout, lo, hi):
                if (name, k) in skip:
                    continue
                if len(solids) - n_copies[0] >= MAX_SOLIDS:
                    loft(name, [])
                    break
                a, b = max(a, a0), min(b, b0)
                if b - a <= Layout.EPS:
                    continue
                # the ends of the piece, and every sample of the path between
                ends_of = []
                for s, own in ((a, frames[0]), (b, frames[-1])):
                    if abs(s - own.s) < 1e-9:
                        ends_of.append((own, results[0 if own is frames[0] else -1]))
                    else:
                        f = PF.profile_frames_at(prof, [s], obj.Orientation)[0]
                        ends_of.append((f, evaluate(f)))
                inside = [(f, r) for f, r in zip(frames, results)
                          if a + 1e-6 < f.s < b - 1e-6]
                build_run(name, [ends_of[0]] + inside + [ends_of[1]], piece=k,
                          angle=Layout.roll_angle(layout, k, a + st),
                          pivot=layout.get("pivot") or (0.0, 0.0))
    copies = EL.build(obj, prof, elements, evaluate, lo, hi, used, st, on, oz, problems)
    tools = [c for c, role, _i in copies if role in ("Cut", "Both")]
    if tools:
        EL.cut(solids, info, tools, problems)
    for copy, role, item in copies:
        if role in ("Separate", "Both"):
            solids.append(copy)
            info.append(item)
    obj.ShapeInfo = json.dumps(info)
    obj.BuildProblems = problems
    if problems:
        App.Console.PrintWarning("[ProfileSolid] %s: %s\n" % (obj.Label, "; ".join(problems[:5])))
    if not solids:
        return Part.Shape()
    return solids[0] if len(solids) == 1 else Part.makeCompound(solids)


def _rigid_matrix(f):
    """Matrix taking a piece modelled about the origin (X forward, Y left,
    Z up) to the frame f; orthonormal, so a copy is a pure move."""
    fw = Vector(f.forward)
    fw.normalize()
    up = Vector(f.up) - fw * (Vector(f.up).dot(fw))
    if up.Length < 1e-9:
        up = Vector(0, 0, 1)
    up.normalize()
    left = up.cross(fw)
    o = f.origin
    return App.Matrix(fw.x, left.x, up.x, o.x,
                      fw.y, left.y, up.y, o.y,
                      fw.z, left.z, up.z, o.z, 0, 0, 0, 1)


def _sizes(shape):
    """What must stay equal along one loft."""
    return [len(shape["points"])] + [len(h) for h in shape.get("holes") or []]


def _rigid_piece(kind, pts, length, holes=()):
    """(shape, volume, area) of one piece, centred on the origin and running
    along X; section points (n, dz), n + to the right (= -Y)."""
    half = length / 2.0
    ring = [Vector(-half, -n, dz) for n, dz in pts]
    if kind == "Surface":
        w1 = Part.makePolygon(ring)
        w2 = Part.makePolygon([Vector(half, v.y, v.z) for v in ring])
        shape = Part.makeLoft([w1, w2], False, True)
        return shape, 0.0, float(shape.Area)
    face = Part.Face(Part.makePolygon(ring + [ring[0]]))
    for h in holes:
        inner = [Vector(-half, -n, dz) for n, dz in h]
        face = face.cut(Part.Face(Part.makePolygon(inner + [inner[0]]))).Faces[0]
    solid = face.extrude(Vector(length, 0, 0))
    if kind == "Solid":
        if solid.Volume < 0:
            solid.reverse()
        return solid, abs(float(solid.Volume)), 0.0
    shell = solid.Shells[0] if len(solid.Shells) == 1 else \
        Part.makeShell(solid.Faces)
    return shell, 0.0, float(shell.Area)


def _thin(frames, limit):
    if len(frames) <= limit:
        return frames
    k = int(math.ceil(len(frames) / float(limit)))
    out = frames[::k]
    if out[-1] is not frames[-1]:
        out.append(frames[-1])
    return out


def make_profile_solid(profile, section_points, name="ProfileSolid", step=5.0,
                       orientation=PF.ORIENT_VERTICAL, kind="Solid"):
    """Create a ProfileSolid on `profile` with a section polygon [(n, dz)...]."""
    doc = profile.Document
    obj = doc.addObject("Part::FeaturePython", name)
    default_view(obj)
    ProfileSolidFeature(obj)
    obj.Profile = profile
    obj.SectionPoints = [Vector(n, dz, 0.0) for n, dz in section_points]
    obj.Step = float(step)
    obj.Orientation = orientation
    obj.BodyKind = kind
    return obj


def section_from_shape(shape, profile, station, orientation=PF.ORIENT_VERTICAL):
    """(n, dz) polygon from a planar wire / face placed in space at `station`
    (absolute) of the profile: its vertices are expressed in the frame of the
    profile at that station."""
    from InfraProfile import ProfileGeometry as G
    s_local = station - _start(profile)
    frame = PF.profile_frames_at(profile, [s_local], orientation)[0]
    pts = []
    wires = shape.Wires if shape.Wires else []
    if not wires:
        raise ValueError("the section shape has no closed wire")
    w = max(wires, key=lambda x: x.BoundBox.DiagonalLength)
    for v in w.OrderedVertexes:
        d = v.Point - frame.origin
        pts.append((d.dot(frame.right), d.dot(frame.up)))
    if len(pts) >= 2 and abs(pts[0][0] - pts[-1][0]) < 1e-9 and abs(pts[0][1] - pts[-1][1]) < 1e-9:
        pts.pop()
    if len(pts) < 3:
        raise ValueError("the section needs at least 3 vertices")
    return pts


# -------------------------------------------------------------------------
#  Array along an alignment or a profile
# -------------------------------------------------------------------------

class PathArrayFeature:
    PROXY_TYPE = "PathArrayFeature"

    def __init__(self, obj):
        obj.Proxy = self
        obj.addProperty("App::PropertyLink", "Source", "Array",
                        "Object to copy (modelled at the origin: X = along "
                        "the path, Y = left, Z = up)")
        obj.addProperty("App::PropertyLink", "Path", "Array",
                        "Alignment (plan only) or Profile (plan and elevation)")
        obj.addProperty("App::PropertyFloat", "Spacing", "Array",
                        "Distance between copies (m): along the station for "
                        "an alignment / Function profile, along the profile "
                        "line for a Polyline profile")
        obj.Spacing = 10.0
        obj.addProperty("App::PropertyFloat", "FromStation", "Array",
                        "First station (absolute, m)")
        obj.addProperty("App::PropertyFloat", "ToStation", "Array",
                        "Last station (absolute, m); ignored for a Polyline profile")
        obj.addProperty("App::PropertyFloat", "OffsetN", "Array",
                        "Lateral shift from the path (m, + right)")
        obj.addProperty("App::PropertyFloat", "OffsetZ", "Array",
                        "Vertical shift (m)")
        obj.OffsetN = 0.0
        obj.OffsetZ = 0.0
        obj.addProperty("App::PropertyBool", "Rotate", "Array",
                        "Turn the copies to the path direction")
        obj.Rotate = True
        obj.addProperty("App::PropertyEnumeration", "Orientation", "Array",
                        "Vertical: copies stay upright. Normal: they also tilt "
                        "with the slope of a profile")
        obj.Orientation = list(PF.ORIENTATIONS)
        obj.Orientation = PF.ORIENT_VERTICAL
        obj.addProperty("App::PropertyEnumeration", "Level", "Array",
                        "Which level to use at a vertical jump of a profile")
        obj.Level = ["below", "above"]
        obj.Level = "below"
        obj.addProperty("App::PropertyInteger", "Count", "Array",
                        "Number of copies made (read-only)")
        obj.setEditorMode("Count", 1)
        ensure_bim_properties(obj)

    def execute(self, obj):
        ensure_bim_properties(obj)
        src, path = obj.Source, obj.Path
        if src is None or path is None or not hasattr(src, "Shape") \
                or src.Shape.isNull() or obj.Spacing <= 1e-6:
            obj.Shape = Part.Shape()
            obj.Count = 0
            return
        try:
            frames = self.frames(obj)
        except Exception as e:
            App.Console.PrintError("[PathArray] %s\n" % str(e))
            frames = []
        copies = []
        for f in frames[:MAX_COPIES]:
            sh = src.Shape.copy()
            if obj.Rotate:
                pl = f.placement()
            else:
                pl = App.Placement(f.origin, App.Rotation())
            # lateral / vertical shift in the frame
            shift = f.right * obj.OffsetN + Vector(0, 0, obj.OffsetZ)
            pl.Base = pl.Base + shift
            sh.Placement = pl.multiply(sh.Placement)
            copies.append(sh)
        obj.Count = len(copies)
        obj.Shape = Part.makeCompound(copies) if copies else Part.Shape()

    @staticmethod
    def frames(obj):
        path = obj.Path
        orient = obj.Orientation
        proxy_type = getattr(getattr(path, "Proxy", None), "PROXY_TYPE", "")
        if proxy_type == "ProfileFeature":
            start = _start(path)
            if path.ProfileKind == "Polyline":
                return PF.profile_frames_by_length(path, obj.Spacing, 0.0, orient)
            stations = _range(obj.FromStation - start, obj.ToStation - start,
                              obj.Spacing)
            return PF.profile_frames_at(path, stations, orient, obj.Level)
        # alignment: plan only, elevation 0 (the source keeps its own z)
        from CoordinateManager.CoordinateManager import CoordinateManager
        cm = CoordinateManager(path)
        start = cm.start_station()
        stations = _range(obj.FromStation - start, obj.ToStation - start,
                          obj.Spacing, cm.total_length())
        return [PF.alignment_frame(cm, s, 0.0, orient) for s in stations]

    def __getstate__(self):
        return {"type": self.PROXY_TYPE}

    def __setstate__(self, state):
        return None


def _range(a, b, step, limit=None):
    if b < a:
        a, b = b, a
    if limit is not None:
        a, b = max(a, 0.0), min(b, limit)
    out = []
    n = 0
    while a + n * step <= b + 1e-9 and n < MAX_COPIES:
        out.append(a + n * step)
        n += 1
    return out


def make_path_array(source, path, spacing, from_station, to_station,
                    name="PathArray"):
    doc = source.Document
    obj = doc.addObject("Part::FeaturePython", name)
    default_view(obj)
    PathArrayFeature(obj)
    obj.Source = source
    obj.Path = path
    obj.Spacing = float(spacing)
    obj.FromStation = float(from_station)
    obj.ToStation = float(to_station)
    return obj
