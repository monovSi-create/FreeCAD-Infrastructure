# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraGeology/GeologyFeature.py
#
# FreeCAD objects of the geology module:
#
#   GeologyModel    (App::FeaturePython, no shape) - boreholes, soil layers and manual
#                   points as JSON in `Data`, plus the build settings. Everything
#                   below links to it, so one edit rebuilds the whole model.
#   GeoHorizon      (Part::FeaturePython) - the surface through the top of a layer
#                   (HorizonIndex k), the base, or the water table (-1).
#   GeoLayer        (Part::FeaturePython) - the solid of one soil layer, closed by the
#                   horizons above and below it.
#   GeoBoreholes    (Part::FeaturePython) - the borehole columns, coloured by layer.
#   GeoSection      (Part::FeaturePython) - a vertical section along a polyline, coloured
#                   faces of the layers (the same data the section editor draws).

import hashlib
import json

import FreeCAD as App
import Part
from FreeCAD import Vector

from InfraGeology import GeoData as GD
from InfraGeology import Horizons, SolidMesh as SM, SectionGeo as SG

METHODS = ["tps", "linear", "idw"]
AUTO_CELLS = 24        # cells across the area when the grid step is automatic

_CACHE = {}
_CACHE_MAX = 6


# ----------------------------------------------------------------------------
#  data access
# ----------------------------------------------------------------------------

def is_model(obj):
    return getattr(getattr(obj, "Proxy", None), "PROXY_TYPE", "") == "GeologyModelFeature"


def kind_of(obj):
    return getattr(getattr(obj, "Proxy", None), "PROXY_TYPE", "")


def load_data(model):
    return GD.from_json(model.Data)


_LISTENERS = []


def add_listener(fn):
    """fn(model) is called after every save_data (views redraw themselves)."""
    if fn not in _LISTENERS:
        _LISTENERS.append(fn)


def remove_listener(fn):
    if fn in _LISTENERS:
        _LISTENERS.remove(fn)


def notify(model):
    """Tell the open views that something of the model changed."""
    for fn in list(_LISTENERS):
        try:
            fn(model)
        except Exception:
            pass


def save_data(model, data):
    model.Data = GD.to_json(data)
    for fn in list(_LISTENERS):
        try:
            fn(model)
        except Exception:
            pass


def domain_of(model, data=None):
    data = data or load_data(model)
    if model.AutoDomain:
        return GD.extent(data, model.Margin if model.Margin > 0 else None)
    return (model.XMin, model.XMax, model.YMin, model.YMax)


class Computed:
    """Everything derived from the data: the surfaces and the height grids."""
    pass


def compute(model):
    """Surfaces and grids of a model, cached until its data or settings change."""
    data = load_data(model)
    dom = domain_of(model, data)
    step = model.GridStep if model.GridStep > 0 else SM.auto_step(dom, AUTO_CELLS)
    base = None if model.AutoBase else model.BaseElevation
    sig = hashlib.md5(json.dumps([model.Data, model.Method, model.Smoothing, dom,
                                  step, base], sort_keys=True).encode("utf-8")).hexdigest()
    key = (model.Document.Name, model.Name)
    hit = _CACHE.get(key)
    if hit is not None and hit.sig == sig:
        return hit
    c = Computed()
    c.sig = sig
    c.data = data
    c.domain = dom
    c.surf = Horizons.Surfaces(data, model.Method, model.Smoothing, base)
    c.xs, c.ys = SM.make_grid(dom, step)
    c.heights, c.gwl = c.surf.grid(c.xs, c.ys)
    if len(_CACHE) >= _CACHE_MAX and key not in _CACHE:
        _CACHE.pop(next(iter(_CACHE)))
    _CACHE[key] = c
    return c


def surfaces_of(model):
    return compute(model).surf


# ----------------------------------------------------------------------------
#  the model object
# ----------------------------------------------------------------------------

class GeologyModelFeature:
    PROXY_TYPE = "GeologyModelFeature"

    def __init__(self, obj):
        obj.Proxy = self
        ensure_model_properties(obj)

    def execute(self, obj):
        ensure_model_properties(obj)
        data = load_data(obj)
        problems = GD.validate(data)
        for k in range(len(data["layers"])):
            if not GD.horizon_points(data, k):
                problems.append("Top of '%s' has no data (layer is taken as absent)"
                                % data["layers"][k]["name"])
        txt = "; ".join(problems)
        if obj.Problems != txt:
            obj.Problems = txt
        info = "%d layers, %d boreholes" % (len(data["layers"]), len(data["boreholes"]))
        if obj.Summary != info:
            obj.Summary = info
        try:
            q = json.dumps(quantities(obj), sort_keys=True)
        except Exception:
            q = "{}"
        if obj.Quantities != q:
            obj.Quantities = q

    def onChanged(self, obj, prop):
        pass

    def __getstate__(self):
        return {"type": self.PROXY_TYPE}

    def __setstate__(self, state):
        return None


def ensure_model_properties(obj):
    def add(typ, name, group, tip, default):
        if name not in obj.PropertiesList:
            obj.addProperty(typ, name, group, tip)
            setattr(obj, name, default)

    add("App::PropertyString", "Data", "Data", "Boreholes, layers and manual points (JSON)",
        GD.to_json(GD.new_data()))
    add("App::PropertyFloat", "GridStep", "Build",
        "Size of a grid cell, m (0 = automatic, about 36 cells across)", 0.0)
    if "Method" not in obj.PropertiesList:
        obj.addProperty("App::PropertyEnumeration", "Method", "Build",
                        "How the horizon surfaces are interpolated between the boreholes")
        obj.Method = METHODS
        obj.Method = "tps"
    add("App::PropertyFloat", "Smoothing", "Build",
        "0 = surfaces pass exactly through the data; larger values relax them", 0.0)
    add("App::PropertyBool", "MergeFaces", "Build",
        "Join coplanar triangles of the solids into faces (slower, far fewer faces)", False)
    add("App::PropertyBool", "ShowOnPlan", "Display",
        "Draw the boreholes and the section lines in the Plan View", True)
    add("App::PropertyBool", "AutoDomain", "Area",
        "Model area from the boreholes and manual points", True)
    add("App::PropertyFloat", "Margin", "Area",
        "Margin around the boreholes for the automatic area, m (0 = automatic)", 0.0)
    add("App::PropertyFloat", "XMin", "Area", "Manual area", 0.0)
    add("App::PropertyFloat", "XMax", "Area", "Manual area", 100.0)
    add("App::PropertyFloat", "YMin", "Area", "Manual area", 0.0)
    add("App::PropertyFloat", "YMax", "Area", "Manual area", 100.0)
    add("App::PropertyBool", "AutoBase", "Area",
        "Flat bottom of the model below the deepest borehole", True)
    add("App::PropertyFloat", "BaseElevation", "Area", "Elevation of the bottom, m", 0.0)
    for name, tip in (("Problems", "Problems found in the data (read only)"),
                      ("Summary", "Short description (read only)"),
                      ("Quantities", "Volume and mass by soil, JSON (read only)")):
        if name not in obj.PropertiesList:
            obj.addProperty("App::PropertyString", name, "Info", tip)
            obj.setEditorMode(name, 1)
    if "Data" in obj.PropertiesList:
        obj.setEditorMode("Data", 2)        # a long JSON line: edit it in the tables


def make_model(doc=None, name="Geology"):
    doc = doc or App.ActiveDocument
    obj = doc.addObject("App::FeaturePython", "GeologyModel")
    GeologyModelFeature(obj)
    obj.Label = name
    attach_view_provider(obj)
    return obj


def models_in(doc):
    return [o for o in doc.Objects if is_model(o)]


def quantities(model):
    """{soil: {"volume": m3, "mass": t, "strata": n}} from the grid meshes (the
    same volumes as the solids). A soil that occurs in several strata is
    summed."""
    c = compute(model)
    out = {}
    for k, lay in enumerate(c.data["layers"]):
        mesh = SM.layer_mesh(c.xs, c.ys, c.heights[k], c.heights[k + 1])
        vol = SM.mesh_volume(SM.drop_degenerate(mesh)) if mesh else 0.0
        soil = lay.get("soil", lay["name"])
        e = out.setdefault(soil, {"volume": 0.0, "mass": 0.0, "strata": 0})
        e["volume"] += vol
        e["mass"] += vol * float(lay["props"].get("gamma", 18.0)) / 9.81
        e["strata"] += 1
    return out


# ----------------------------------------------------------------------------
#  export
# ----------------------------------------------------------------------------

def export_step(model, path, with_water=False):
    """STEP file with one solid per soil stratum (names = layer names) - what
    Midas GTS NX, Plaxis 3D and most FE pre-processors read. Returns the
    number of solids written."""
    import Import
    objs = [o for o in children(model, "GeoLayerFeature") if o.Shape and not o.Shape.isNull()
            and o.Shape.Solids]
    if not objs:
        raise ValueError("Build the model first: there are no layer solids")
    Import.export(objs, path)
    return len(objs)


def export_report_csv(model):
    """Layers with their soil parameters, volume and mass (text, ; separated)."""
    c = compute(model)
    head = ["stratum", "soil"] + [k for k, _l, _d in GD.SOIL_PROPS] + ["volume_m3", "mass_t"]
    rows = [";".join(head)]
    for k, lay in enumerate(c.data["layers"]):
        mesh = SM.layer_mesh(c.xs, c.ys, c.heights[k], c.heights[k + 1])
        vol = SM.mesh_volume(SM.drop_degenerate(mesh)) if mesh else 0.0
        gam = float(lay["props"].get("gamma", 18.0))
        rows.append(";".join([lay["name"], lay.get("soil", lay["name"])]
                             + ["%g" % lay["props"].get(key, d) for key, _l, d in GD.SOIL_PROPS]
                             + ["%.3f" % vol, "%.3f" % (vol * gam / 9.81)]))
    return "\n".join(rows)


# ----------------------------------------------------------------------------
#  shapes from meshes
# ----------------------------------------------------------------------------

def mesh_to_shape(mesh, tol=1e-6):
    sh = Part.Shape()
    sh.makeShapeFromMesh(([tuple(v) for v in mesh[0]], [tuple(t) for t in mesh[1]]), tol)
    return sh


def solid_from_mesh(mesh, merge=False):
    """Part.Solid from a closed mesh; None if OCC does not accept it. merge =
    join coplanar triangles into faces (3x slower, far fewer faces)."""
    mesh = SM.drop_degenerate(mesh)
    sh = mesh_to_shape(mesh)
    if not sh.Faces:
        return None
    shell = Part.Shell(sh.Faces)
    solid = Part.Solid(shell)
    if merge:
        try:
            solid = solid.removeSplitter()
        except Exception:
            pass
    if solid.ShapeType != "Solid":
        sols = solid.Solids
        solid = sols[0] if sols else None
    if solid is None:
        return None
    if solid.Volume < 0:
        solid.reverse()
    return solid


# ----------------------------------------------------------------------------
#  base for the child objects
# ----------------------------------------------------------------------------

class _Child:
    def onChanged(self, obj, prop):
        pass

    def __getstate__(self):
        return {"type": self.PROXY_TYPE}

    def __setstate__(self, state):
        return None


def _add(obj, typ, name, group, tip, default=None, ro=False):
    if name not in obj.PropertiesList:
        obj.addProperty(typ, name, group, tip)
        if default is not None:
            setattr(obj, name, default)
        if ro:
            obj.setEditorMode(name, 1)


def _color_tuple(c):
    return (float(c[0]), float(c[1]), float(c[2]))


# ----------------------------------------------------------------------------
#  horizon
# ----------------------------------------------------------------------------

class GeoHorizonFeature(_Child):
    """HorizonIndex k = surface at the top of layer k; k = number of layers =
    the base; -1 = the water table."""
    PROXY_TYPE = "GeoHorizonFeature"

    def __init__(self, obj):
        obj.Proxy = self
        _add(obj, "App::PropertyLink", "Model", "Geology", "Geology model")
        _add(obj, "App::PropertyInteger", "HorizonIndex", "Geology",
             "k = top of layer k, last = base, -1 = water table", 0)
        _add(obj, "App::PropertyColor", "Color", "Geology", "Colour of the layer below", (0.7, 0.7, 0.7))

    def execute(self, obj):
        model = obj.Model
        if model is None:
            obj.Shape = Part.Shape()
            return
        c = compute(model)
        k = obj.HorizonIndex
        n = c.surf.n
        if k == -1:
            if c.gwl is None:
                obj.Shape = Part.Shape()
                return
            mesh = SM.surface_mesh(c.xs, c.ys, c.gwl)
            obj.Color = (0.2, 0.45, 0.9)
        else:
            if k < 0 or k > n:
                obj.Shape = Part.Shape()
                return
            keep = None
            if 0 < k:
                above = c.heights[k - 1]
                here = c.heights[k]
                keep = lambda i, j: above[j][i] - here[j][i] > 0.0     # noqa: E731
            mesh = SM.surface_mesh(c.xs, c.ys, c.heights[k], keep)
            lay = c.data["layers"][min(k, n - 1)]
            obj.Color = _color_tuple(lay["color"])
        if mesh is None:
            obj.Shape = Part.Shape()
            return
        obj.Shape = mesh_to_shape(SM.drop_degenerate(mesh))


# ----------------------------------------------------------------------------
#  layer solid
# ----------------------------------------------------------------------------

class GeoLayerFeature(_Child):
    PROXY_TYPE = "GeoLayerFeature"

    def __init__(self, obj):
        obj.Proxy = self
        _add(obj, "App::PropertyLink", "Model", "Geology", "Geology model")
        _add(obj, "App::PropertyString", "LayerName", "Geology", "Soil layer", "")
        _add(obj, "App::PropertyColor", "Color", "Geology", "Colour of the layer", (0.7, 0.7, 0.7))
        _add(obj, "App::PropertyFloat", "Volume3D", "Geology", "Volume of the layer, m3", 0.0, ro=True)
        _add(obj, "App::PropertyFloat", "Mass", "Geology",
             "Mass from the unit weight of the layer, t", 0.0, ro=True)
        _add(obj, "App::PropertyString", "Problems", "Geology", "Build problems (read only)", "", ro=True)

    def execute(self, obj):
        model = obj.Model
        obj.Problems = ""
        if model is None:
            obj.Shape = Part.Shape()
            return
        c = compute(model)
        k = GD.layer_index(c.data, obj.LayerName)
        if k < 0:
            obj.Shape = Part.Shape()
            obj.Problems = "Layer '%s' no longer exists" % obj.LayerName
            return
        lay = c.data["layers"][k]
        obj.Color = _color_tuple(lay["color"])
        mesh = SM.layer_mesh(c.xs, c.ys, c.heights[k], c.heights[k + 1])
        if mesh is None:
            obj.Shape = Part.Shape()
            obj.Volume3D = 0.0
            obj.Mass = 0.0
            obj.Problems = "The layer is absent in the model area"
            return
        solid = solid_from_mesh(mesh, bool(model.MergeFaces))
        if solid is None:
            obj.Shape = Part.Shape()
            obj.Problems = "The solid could not be built"
            return
        obj.Shape = solid
        obj.Volume3D = float(solid.Volume)
        gamma = float(lay["props"].get("gamma", 18.0))
        obj.Mass = float(solid.Volume) * gamma / 9.81


# ----------------------------------------------------------------------------
#  boreholes
# ----------------------------------------------------------------------------

class GeoBoreholesFeature(_Child):
    PROXY_TYPE = "GeoBoreholesFeature"

    def __init__(self, obj):
        obj.Proxy = self
        _add(obj, "App::PropertyLink", "Model", "Geology", "Geology model")
        _add(obj, "App::PropertyFloat", "Radius", "Geology",
             "Radius of the drawn columns, m (0 = automatic)", 0.0)
        _add(obj, "App::PropertyString", "FaceColors", "Geology", "Colour of every face (JSON)", "[]", ro=True)

    def execute(self, obj):
        model = obj.Model
        if model is None:
            obj.Shape = Part.Shape()
            return
        data = load_data(model)
        dom = domain_of(model, data)
        r = obj.Radius if obj.Radius > 0 else max(0.1, max(dom[1] - dom[0], dom[3] - dom[2]) / 250.0)
        colors = dict((l["name"], _color_tuple(l["color"])) for l in data["layers"])
        solids, face_colors = [], []
        for bh in data["boreholes"]:
            z = float(bh["z"])
            ivs = bh["intervals"] or [{"layer": None, "from": 0.0, "to": GD.borehole_depth(bh) or 1.0}]
            for iv in ivs:
                h = iv["to"] - iv["from"]
                if h <= 1e-6:
                    continue
                cyl = Part.makeCylinder(r, h, Vector(bh["x"], bh["y"], z - iv["to"]), Vector(0, 0, 1))
                solids.append(cyl)
                col = colors.get(iv["layer"], (0.5, 0.5, 0.5))
                face_colors.extend([col] * len(cyl.Faces))
            if bh.get("gwl") is not None:
                disc = Part.makeCylinder(3.0 * r, r * 0.3,
                                         Vector(bh["x"], bh["y"], z - bh["gwl"] - r * 0.15), Vector(0, 0, 1))
                solids.append(disc)
                face_colors.extend([(0.2, 0.45, 0.95)] * len(disc.Faces))
        obj.Shape = Part.Compound(solids) if solids else Part.Shape()
        obj.FaceColors = json.dumps(face_colors)


# ----------------------------------------------------------------------------
#  section
# ----------------------------------------------------------------------------

def section_path(obj):
    return [(p.x, p.y) for p in obj.Path]


def default_offset(path):
    return max(5.0, 0.1 * SG.path_length(path))


class GeoSectionFeature(_Child):
    PROXY_TYPE = "GeoSectionFeature"

    def __init__(self, obj):
        obj.Proxy = self
        _add(obj, "App::PropertyLink", "Model", "Geology", "Geology model")
        _add(obj, "App::PropertyVectorList", "Path", "Geology", "Section line in plan (x, y)")
        _add(obj, "App::PropertyFloat", "Step", "Geology", "Sampling step along the section, m (0 = automatic)", 0.0)
        _add(obj, "App::PropertyFloat", "MaxOffset", "Geology",
             "Boreholes this close to the line are shown, m (0 = automatic)", 0.0)
        _add(obj, "App::PropertyString", "FaceColors", "Geology", "Colour of every face (JSON)", "[]", ro=True)
        _add(obj, "App::PropertyFloat", "Length", "Geology", "Length of the section, m", 0.0, ro=True)

    def execute(self, obj):
        model = obj.Model
        path = section_path(obj)
        if model is None or len(path) < 2:
            obj.Shape = Part.Shape()
            return
        c = compute(model)
        obj.Length = SG.path_length(path)
        step = obj.Step if obj.Step > 0 else None
        faces, colors, edges = [], [], []
        for a, b in zip(path[:-1], path[1:]):
            piece = [a, b]
            if SG.path_length(piece) < 1e-9:
                continue
            prof = SG.profile(c.surf, piece, step)
            for k, lay in enumerate(c.data["layers"]):
                col = _color_tuple(lay["color"])
                for poly in SG.layer_polygons(prof, k):
                    pts = [_to3d(piece, s, z) for s, z in poly]
                    pts = _dedupe(pts)
                    if len(pts) < 3:
                        continue
                    try:
                        f = Part.Face(Part.makePolygon(pts + [pts[0]]))
                    except Exception:
                        continue
                    faces.append(f)
                    colors.append(col)
            if prof["gwl"] is not None:
                pts = [_to3d(piece, s, z) for s, z in zip(prof["s"], prof["gwl"])]
                pts = _dedupe(pts)
                if len(pts) >= 2:
                    edges.append(Part.makePolygon(pts))
        shapes = faces + edges
        obj.Shape = Part.Compound(shapes) if shapes else Part.Shape()
        obj.FaceColors = json.dumps(colors)       # faces only (the water line is an edge)


def _to3d(piece, s, z):
    x, y, _a = SG.xy_at(piece, s)
    return Vector(x, y, z)


def _dedupe(pts):
    out = []
    for p in pts:
        if not out or (p - out[-1]).Length > 1e-9:
            out.append(p)
    if len(out) > 1 and (out[0] - out[-1]).Length < 1e-9:
        out.pop()
    return out


# ----------------------------------------------------------------------------
#  building the objects of a model
# ----------------------------------------------------------------------------

def children(model, kind=None):
    out = []
    for o in model.InList:
        k = kind_of(o)
        if k and k != "GeologyModelFeature" and (kind is None or k == kind):
            out.append(o)
    return out


def _group(model, title):
    """Sub-group of the model's own folder."""
    doc = model.Document
    top = None
    for o in model.InList:
        if o.isDerivedFrom("App::DocumentObjectGroup") and o.Label == "%s (geology)" % model.Label:
            top = o
    if top is None:
        top = doc.addObject("App::DocumentObjectGroup", "GeologyFolder")
        top.Label = "%s (geology)" % model.Label
        top.addObject(model)
    for o in top.Group:
        if o.isDerivedFrom("App::DocumentObjectGroup") and o.Label == title:
            return o
    sub = doc.addObject("App::DocumentObjectGroup", "Geo" + title.replace(" ", ""))
    sub.Label = title
    top.addObject(sub)
    return sub


def _make(model, cls, name, label, group_title):
    obj = model.Document.addObject("Part::FeaturePython", name)
    cls(obj)
    obj.Model = model
    obj.Label = label
    attach_view_provider(obj)
    _group(model, group_title).addObject(obj)
    return obj


def build_all(model, horizons=True, layers=True, boreholes=True, water=True):
    """Create the objects that are still missing and recompute the document.
    Returns the list of the objects that were made."""
    made = []
    data = load_data(model)
    n = len(data["layers"])
    if boreholes and not children(model, "GeoBoreholesFeature"):
        made.append(_make(model, GeoBoreholesFeature, "GeoBoreholes", "Boreholes", "Boreholes"))
    if horizons:
        have = dict((o.HorizonIndex, o) for o in children(model, "GeoHorizonFeature"))
        for k in range(n + 1):
            if k not in have:
                label = ("Base" if k == n else "Top of %s" % data["layers"][k]["name"])
                made.append(_make(model, GeoHorizonFeature, "GeoHorizon", label, "Horizons"))
                made[-1].HorizonIndex = k
        if water and GD.gwl_points(data) and -1 not in have:
            made.append(_make(model, GeoHorizonFeature, "GeoWater", "Water table", "Horizons"))
            made[-1].HorizonIndex = -1
        for o in children(model, "GeoHorizonFeature"):
            if o.HorizonIndex > n:
                model.Document.removeObject(o.Name)
    if layers:
        have = dict((o.LayerName, o) for o in children(model, "GeoLayerFeature"))
        for lay in data["layers"]:
            if lay["name"] not in have:
                made.append(_make(model, GeoLayerFeature, "GeoLayer", lay["name"], "Layers"))
                made[-1].LayerName = lay["name"]
        names = set(l["name"] for l in data["layers"])
        for nm, o in have.items():
            if nm not in names:
                model.Document.removeObject(o.Name)
    sync_labels(model)
    model.Document.recompute()
    return made


def sync_labels(model):
    data = load_data(model)
    n = len(data["layers"])
    for o in children(model, "GeoHorizonFeature"):
        k = o.HorizonIndex
        if k == -1:
            continue
        label = "Base" if k == n else ("Top of %s" % data["layers"][k]["name"] if k < n else None)
        if label and o.Label != label:
            o.Label = label


def rename_layer(model, old, new):
    """Rename a soil layer in the data and in the objects built from it."""
    data = load_data(model)
    if not GD.rename_layer(data, old, new):
        return False
    save_data(model, data)
    for o in children(model, "GeoLayerFeature"):
        if o.LayerName == old:
            o.LayerName = new
            o.Label = new
    sync_labels(model)
    return True


def make_section(model, path, name="Section"):
    """A GeoSection object along `path` [(x, y), ...]."""
    obj = _make(model, GeoSectionFeature, "GeoSection", name, "Sections")
    obj.Path = [Vector(p[0], p[1], 0) for p in path]
    notify(model)
    return obj


def sections_of(model):
    return children(model, "GeoSectionFeature")


def model_of(obj):
    if is_model(obj):
        return obj
    return getattr(obj, "Model", None)


# ----------------------------------------------------------------------------
#  view providers (GUI only)
# ----------------------------------------------------------------------------

def attach_view_provider(obj):
    if not App.GuiUp:
        return
    try:
        from InfraGeology.GeologyViewProvider import attach
        attach(obj)
    except Exception as e:
        App.Console.PrintWarning("[Geology] view provider: %s\n" % e)
