# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraBlocks/Blocks.py
#
# BLOCKS (stage 1 of the parts / assemblies work).
#
# A BLOCK DEFINITION is any object with a Shape (a PartDesign Body, a Part
# primitive, our own parametric object ...) marked by the properties of group
# "InfraBlock" (make_block): name, category, default material, the unit it is
# drawn in (mm / cm / m - the workbench world is in metres), the insertion
# point and the list of its PARAMETERS.
#
# A parameter is a property of an object the definition depends on: a VarSet
# property, a Spreadsheet alias, or a plain numeric property (Box.Length).
# Keys: "prop:<ObjName>.<Prop>" and "cell:<SheetName>.<Alias>".
#
# A BLOCK INSTANCE (BlockInstanceFeature, Part::FeaturePython) is a placed
# use of a definition. It mirrors every parameter as its own property (group
# "Parameters"). While nothing is overridden it SHARES the definition's shape.
# The first changed parameter makes a PRIVATE COPY of the definition with all
# its dependencies (doc.copyObject on the list, links are remapped); the
# changed values are written into the copy, every other parameter of the copy
# is bound by an expression to the definition, so editing the definition's
# parameters still reaches the instance (tracking). Geometry edits of the
# definition itself (a new pocket ...) reach a copy only through
# update_from_definition().
#
# Why not App::Link + LinkCopyOnChange: checked on FreeCAD 1.0.2 - a link to
# a Body does not expose the CopyOnChange properties of the Body's VarSet,
# and parameters put on the Body itself make a cyclic dependency.
#
# Trap: a property named like a unit (T, m, s, h, Pa ...) cannot be written in
# an expression. Such a parameter is copied by value, without tracking.

import json
import re

import FreeCAD as App

INSTANCE_TYPE = "InfraBlockInstance"
UNITS = ["mm", "cm", "m"]
UNIT_FACTOR = {"mm": 0.001, "cm": 0.01, "m": 1.0}
DEF_GROUP = "InfraBlock"
PARAM_GROUP = "Parameters"
DEFS_FOLDER = "InfraBlocks"
COPIES_FOLDER = "InfraBlockCopies"
DEF_PROPS = ("InfraBlockName", "BlockCategory", "BlockMaterial", "BlockUnit",
             "BlockInsert", "BlockDescription", "BlockParams", "BlockSource")

# property types a parameter may have -> the type of its mirror
_MIRROR = {
    "App::PropertyLength": "App::PropertyLength",
    "App::PropertyDistance": "App::PropertyDistance",
    "App::PropertyAngle": "App::PropertyAngle",
    "App::PropertyFloat": "App::PropertyFloat",
    "App::PropertyFloatConstraint": "App::PropertyFloat",
    "App::PropertyInteger": "App::PropertyInteger",
    "App::PropertyIntegerConstraint": "App::PropertyInteger",
    "App::PropertyPercent": "App::PropertyInteger",
    "App::PropertyQuantity": "App::PropertyQuantity",
    "App::PropertyArea": "App::PropertyArea",
    "App::PropertyVolume": "App::PropertyVolume",
    "App::PropertyBool": "App::PropertyBool",
    "App::PropertyString": "App::PropertyString",
}
# types offered for plain objects (not VarSets): only dimensions
_GEOM_TYPES = ("App::PropertyLength", "App::PropertyDistance",
               "App::PropertyAngle", "App::PropertyFloat",
               "App::PropertyFloatConstraint", "App::PropertyInteger",
               "App::PropertyIntegerConstraint")
_SKIP_GROUPS = ("Base", "Attachment", "Placement", "Instance", "Quantities",
                PARAM_GROUP, DEF_GROUP)
_SKIP_TYPES = ("App::Origin", "App::Line", "App::Plane", "App::Point")

# objects whose onChanged must ignore our own writes: (doc name, obj name)
_BUSY = set()


# -------------------------------------------------------------------------
#  small helpers
# -------------------------------------------------------------------------

def _jsonv(v):
    """Property value -> JSON-safe value (Quantity -> its internal number)."""
    if hasattr(v, "Value") and hasattr(v, "Unit"):
        return float(v.Value)
    if isinstance(v, (bool, int, float, str)):
        return v
    try:
        return float(v)
    except Exception:
        return str(v)


def _same(a, b):
    a, b = _jsonv(a), _jsonv(b)
    if isinstance(a, float) or isinstance(b, float):
        try:
            return abs(float(a) - float(b)) <= 1e-9 * max(1.0, abs(float(a)))
        except Exception:
            return False
    return a == b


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


def _is_dynamic(obj, prop):
    try:
        st = obj.getPropertyStatus(prop)
    except Exception:
        return False
    return 21 in st or "Dynamic" in st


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


def _folder(doc, name, label):
    g = doc.getObject(name)
    if g is None:
        g = doc.addObject("App::DocumentObjectGroup", name)
        g.Label = label
    return g


def _top_level(objs):
    """Copies that are not owned by a container among them (Body, Part ...)."""
    out = []
    for o in objs:
        if o.TypeId in _SKIP_TYPES:
            continue
        try:
            if o.getParentGeoFeatureGroup() is not None:
                continue
        except Exception:
            pass
        try:
            if o.getParentGroup() is not None:
                continue
        except Exception:
            pass
        out.append(o)
    return out


# -------------------------------------------------------------------------
#  materials
# -------------------------------------------------------------------------

_MATS = None
_BY_UUID = {}


def _own_density(m):
    try:
        q = m.getPhysicalValue("Density")
        return float(q.getValueAs("kg/m^3")) if q is not None else 0.0
    except Exception:
        return 0.0


def _materials():
    """Library materials by name; of several with one name the one that
    has a density wins."""
    global _MATS
    if _MATS is None:
        _MATS = {}
        try:
            import Materials
            for m in Materials.MaterialManager().Materials.values():
                _BY_UUID[m.UUID] = m
                old = _MATS.get(m.Name)
                if old is None or (not _own_density(old) and _own_density(m)):
                    _MATS[m.Name] = m
        except Exception as e:
            App.Console.PrintWarning("[Blocks] material library not read: %s\n" % e)
    return _MATS


def material_names():
    return sorted(_materials().keys(), key=lambda s: s.lower())


def find_material(name):
    return _materials().get(name) if name else None


def density(name):
    """kg/m^3 of a library material (or of its parent), 0 when unknown."""
    m = find_material(name)
    seen = set()
    while m is not None and m.UUID not in seen:
        seen.add(m.UUID)
        d = _own_density(m)
        if d:
            return d
        m = _BY_UUID.get(getattr(m, "Parent", "") or "")
    return 0.0


# -------------------------------------------------------------------------
#  definitions
# -------------------------------------------------------------------------

def is_block(obj):
    try:
        return "InfraBlockName" in obj.PropertiesList and not is_instance(obj)
    except Exception:
        return False


def is_instance(obj):
    return getattr(getattr(obj, "Proxy", None), "PROXY_TYPE", "") == INSTANCE_TYPE


def definitions(doc):
    return [o for o in (doc.Objects if doc else []) if is_block(o)]


def definition_objects(blk):
    """The definition and everything it depends on, in its own document."""
    out = [blk]
    seen = {blk.Name}
    for o in blk.OutListRecursive:
        if o.Document is blk.Document and o.Name not in seen:
            seen.add(o.Name)
            out.append(o)
    return out


def block_title(blk):
    return (getattr(blk, "InfraBlockName", "") or blk.Label) if blk is not None else ""


def block_unit(blk):
    u = getattr(blk, "BlockUnit", "mm")
    return u if u in UNIT_FACTOR else "mm"


def make_block(obj, name=None, material="", unit="mm", category="",
               description="", params=None, insert=None):
    """Mark obj as a block definition. params = list of keys (None = the
    default choice of candidate_params)."""
    if not hasattr(obj, "Shape"):
        raise ValueError("%s has no shape and cannot be a block" % obj.Label)
    names = obj.PropertiesList
    if "InfraBlockName" not in names:
        obj.addProperty("App::PropertyString", "InfraBlockName", DEF_GROUP,
                        "Name of the block in the palette")
    if "BlockCategory" not in names:
        obj.addProperty("App::PropertyString", "BlockCategory", DEF_GROUP,
                        "Palette folder of the block")
    if "BlockMaterial" not in names:
        obj.addProperty("App::PropertyString", "BlockMaterial", DEF_GROUP,
                        "Default material of an inserted block (library name)")
    if "BlockUnit" not in names:
        obj.addProperty("App::PropertyEnumeration", "BlockUnit", DEF_GROUP,
                        "Unit the block is drawn in (the world is in metres)")
        obj.BlockUnit = UNITS
    if "BlockInsert" not in names:
        obj.addProperty("App::PropertyVector", "BlockInsert", DEF_GROUP,
                        "Insertion point in the block's own coordinates")
    if "BlockDescription" not in names:
        obj.addProperty("App::PropertyString", "BlockDescription", DEF_GROUP,
                        "What the block is")
    if "BlockParams" not in names:
        obj.addProperty("App::PropertyString", "BlockParams", DEF_GROUP,
                        "JSON list of parameter keys exposed by instances")
    if "BlockSource" not in names:
        obj.addProperty("App::PropertyString", "BlockSource", DEF_GROUP,
                        "Where an imported definition came from")
        obj.setEditorMode("BlockSource", 1)
    obj.InfraBlockName = name or obj.Label
    obj.BlockCategory = category or ""
    obj.BlockMaterial = material or ""
    obj.BlockUnit = unit if unit in UNITS else "mm"
    obj.BlockDescription = description or ""
    if insert is not None:
        obj.BlockInsert = insert
    if params is None:
        params = [c["key"] for c in candidate_params(obj) if c["default"]]
    obj.BlockParams = json.dumps(list(params))
    return obj


def unmake_block(obj):
    for p in DEF_PROPS:
        if p in obj.PropertiesList:
            try:
                obj.removeProperty(p)
            except Exception:
                pass


def _sheet_aliases(sheet):
    out = []
    try:
        cells = sheet.getUsedCells()
    except Exception:
        cells = []
    for c in cells:
        try:
            a = sheet.getAlias(c)
        except Exception:
            a = None
        if a:
            out.append((a, c))
    return out


def candidate_params(blk):
    """Everything that may be a parameter of the definition:
    [{key, kind, holder, prop, label, type, default}]. VarSet properties and
    spreadsheet aliases are chosen by default; plain dimensions of the other
    objects only when there is no VarSet / alias at all (then those of the
    definition itself)."""
    out = []
    plain = []
    for o in definition_objects(blk):
        if o.TypeId in _SKIP_TYPES:
            continue
        if o.TypeId == "App::VarSet":
            for p in o.PropertiesList:
                t = o.getTypeIdOfProperty(p)
                if _is_dynamic(o, p) and t in _MIRROR:
                    out.append({"key": "prop:%s.%s" % (o.Name, p), "kind": "prop",
                                "holder": o.Name, "prop": p, "type": t,
                                "label": "%s.%s" % (o.Label, p), "default": True})
            continue
        if o.TypeId.startswith("Spreadsheet::Sheet"):
            for a, _c in _sheet_aliases(o):
                out.append({"key": "cell:%s.%s" % (o.Name, a), "kind": "cell",
                            "holder": o.Name, "prop": a, "type": "App::PropertyFloat",
                            "label": "%s.%s" % (o.Label, a), "default": True})
            continue
        bound = {e[0] for e in getattr(o, "ExpressionEngine", [])}
        for p in o.PropertiesList:
            if p in bound or p in DEF_PROPS:
                continue
            t = o.getTypeIdOfProperty(p)
            if t not in _GEOM_TYPES:
                continue
            try:
                if o.getGroupOfProperty(p) in _SKIP_GROUPS:
                    continue
                if o.getEditorMode(p):
                    continue
            except Exception:
                pass
            plain.append({"key": "prop:%s.%s" % (o.Name, p), "kind": "prop",
                          "holder": o.Name, "prop": p, "type": t,
                          "label": "%s.%s" % (o.Label, p),
                          "default": False, "own": o is blk})
    if not out:
        for c in plain:
            c["default"] = bool(c.get("own"))
    for c in plain:
        c.pop("own", None)
    return out + plain


def parse_key(key):
    kind, _, rest = key.partition(":")
    holder, _, prop = rest.partition(".")
    return kind, holder, prop


def block_params(blk):
    """The parameters the definition exposes, resolved: [{key, kind, holder,
    prop, type, value}]; keys whose object / property is gone are skipped."""
    out = []
    doc = blk.Document
    for key in _load(getattr(blk, "BlockParams", ""), []):
        kind, holder, prop = parse_key(key)
        o = doc.getObject(holder)
        if o is None:
            continue
        if kind == "cell":
            if not any(a == prop for a, _c in _sheet_aliases(o)):
                continue
            t = "App::PropertyFloat"
        else:
            if prop not in o.PropertiesList:
                continue
            t = o.getTypeIdOfProperty(prop)
            if t not in _MIRROR:
                continue
        out.append({"key": key, "kind": kind, "holder": holder, "prop": prop,
                    "type": t, "value": read_value(o, kind, prop)})
    return out


def read_value(holder, kind, prop):
    if kind == "cell":
        try:
            v = holder.get(prop)
        except Exception:
            return 0.0
        return _jsonv(v)
    return _jsonv(getattr(holder, prop))


def write_value(holder, kind, prop, value):
    if kind == "cell":
        cell = holder.getCellFromAlias(prop)
        holder.set(cell, repr(float(value)) if not isinstance(value, str) else value)
        return
    try:
        holder.setExpression(prop, None)
    except Exception:
        pass
    setattr(holder, prop, value)


def track_value(holder, kind, prop, source):
    """Bind holder.prop to source.prop by an expression; False when FreeCAD
    refuses the expression (then the value is copied)."""
    if kind == "cell":
        cell = holder.getCellFromAlias(prop)
        try:
            holder.set(cell, "=%s.%s" % (source.Name, prop))
            return True
        except Exception:
            write_value(holder, kind, prop, read_value(source, kind, prop))
            return False
    try:
        holder.setExpression(prop, "%s.%s" % (source.Name, prop))
        return True
    except Exception:
        write_value(holder, kind, prop, getattr(source, prop))
        return False


def all_definitions():
    """[(doc, [definitions])] for every open document."""
    out = []
    for doc in App.listDocuments().values():
        defs = definitions(doc)
        if defs:
            out.append((doc, defs))
    return out


def import_definition(blk, doc):
    """Copy a definition (with its dependencies) from another document into
    doc, once: a later import of the same source returns the first copy."""
    if blk.Document is doc:
        return blk
    src = "%s#%s" % (blk.Document.FileName or blk.Document.Name, blk.Name)
    for d in definitions(doc):
        if getattr(d, "BlockSource", "") == src:
            return d
    objs = definition_objects(blk)
    copies = doc.copyObject(objs, False)
    if not isinstance(copies, (list, tuple)):
        copies = [copies]
    new = copies[0]
    new.BlockSource = src
    folder = _folder(doc, DEFS_FOLDER, "Block definitions")
    for c in _top_level(copies):
        try:
            folder.addObject(c)
        except Exception:
            pass
    for c in copies:
        _hide(c)
    return new


# -------------------------------------------------------------------------
#  instances
# -------------------------------------------------------------------------

def _busy_key(obj):
    return (obj.Document.Name, obj.Name)


class _Busy:
    def __init__(self, obj):
        self.k = _busy_key(obj)

    def __enter__(self):
        self.was = self.k in _BUSY
        _BUSY.add(self.k)

    def __exit__(self, *a):
        if not self.was:
            _BUSY.discard(self.k)


def ensure_instance_properties(obj):
    names = obj.PropertiesList
    with _Busy(obj):
        if "Block" not in names:
            obj.addProperty("App::PropertyLinkGlobal", "Block", "Instance",
                            "Block definition this is an instance of")
        if "InstanceName" not in names:
            obj.addProperty("App::PropertyString", "InstanceName", "Instance",
                            "Name of the element in the construction")
        if "Material" not in names:
            obj.addProperty("App::PropertyString", "Material", "Instance",
                            "Material (name from the FreeCAD material library)")
        if "Overrides" not in names:
            obj.addProperty("App::PropertyString", "Overrides", "Instance",
                            "Parameters changed in this instance (JSON)")
            obj.setEditorMode("Overrides", 1)
        if "Private" not in names:
            obj.addProperty("App::PropertyLinkGlobal", "Private", "Instance",
                            "Own copy of the definition (made by the first override)")
            obj.setEditorMode("Private", 1)
        if "PrivateMap" not in names:
            obj.addProperty("App::PropertyString", "PrivateMap", "Instance",
                            "Definition object -> its copy (JSON)")
            obj.setEditorMode("PrivateMap", 2)
        if "ParamMap" not in names:
            obj.addProperty("App::PropertyString", "ParamMap", "Instance",
                            "Mirror property -> parameter key (JSON)")
            obj.setEditorMode("ParamMap", 2)
        for p, doc in (("Volume", "Volume of the solids [m^3]"),
                       ("Density", "Density of the material [kg/m^3]"),
                       ("Mass", "Mass [kg]")):
            if p not in names:
                obj.addProperty("App::PropertyFloat", p, "Quantities", doc)
                obj.setEditorMode(p, 1)


def param_map(obj):
    return _load(getattr(obj, "ParamMap", ""), {})


def overrides(obj):
    return _load(getattr(obj, "Overrides", ""), {})


def _local_shape(src, blk):
    """Shape of src in the definition's own frame, moved so the insertion
    point is the origin, scaled to metres, with an identity placement."""
    import Part
    sh = getattr(src, "Shape", None)
    if sh is None or sh.isNull():
        return Part.Shape()
    m = App.Matrix()
    f = UNIT_FACTOR[block_unit(blk)]
    m.scale(f, f, f)
    ins = getattr(blk, "BlockInsert", App.Vector())
    t = App.Matrix()
    t.move(App.Vector(-ins.x, -ins.y, -ins.z))
    m = m.multiply(t)
    pl = getattr(src, "Placement", None)
    if pl is not None:
        m = m.multiply(pl.inverse().toMatrix())
    # copy=True BAKES the transform into the geometry; with copy=False a pure
    # translation (a block in metres) only goes into the shape's location,
    # which the Part feature replaces by its Placement - the insertion
    # point was lost
    return sh.transformed(m, True, True)


class BlockInstanceFeature:
    PROXY_TYPE = INSTANCE_TYPE

    def __init__(self, obj):
        obj.Proxy = self
        ensure_instance_properties(obj)

    def execute(self, obj):
        import Part
        ensure_instance_properties(obj)
        blk = obj.Block
        if blk is None:
            obj.Shape = Part.Shape()
            return
        src = obj.Private or blk
        sh = _local_shape(src, blk)
        try:                    # locked to an axis: follow it
            from InfraBlocks import Insertion
            Insertion.refresh(obj)
        except Exception as e:
            App.Console.PrintWarning("[Blocks] insertion: %s\n" % e)
        pl = App.Placement(obj.Placement)
        obj.Shape = sh
        obj.Placement = pl
        _sync_mirrors(obj)
        vol = 0.0
        try:
            vol = sum(s.Volume for s in sh.Solids)
        except Exception:
            pass
        dens = density(obj.Material)
        with _Busy(obj):
            obj.Volume = vol
            obj.Density = dens
            obj.Mass = vol * dens
        mat = find_material(obj.Material)
        if mat is not None and "ShapeMaterial" in obj.PropertiesList:
            try:
                if obj.ShapeMaterial.Name != mat.Name:
                    obj.ShapeMaterial = mat
            except Exception:
                pass

    def onChanged(self, obj, prop):
        if _busy_key(obj) in _BUSY:
            return
        try:
            if "Restore" in obj.State or obj.Document.Restoring:
                return
        except Exception:
            pass
        if prop == "Placement" and "InsertData" in obj.PropertiesList and obj.InsertData:
            from InfraBlocks import Insertion
            if Insertion.data_of(obj) and not obj.Placement.isSame(
                    Insertion.expected(obj) or obj.Placement, 1e-6):
                Insertion.unbind(obj)       # moved by hand: the lock is released
        if prop in param_map(obj):
            set_override(obj, prop, getattr(obj, prop))
        elif prop == "InstanceName":
            if obj.InstanceName:
                obj.Label = obj.InstanceName

    def onDocumentRestored(self, obj):
        ensure_instance_properties(obj)

    def __getstate__(self):
        return {"type": self.PROXY_TYPE}

    def __setstate__(self, state):
        return None


def _sync_mirrors(obj):
    """Mirrors of parameters that are not overridden show the definition's
    value (called from execute)."""
    blk = obj.Block
    if blk is None:
        return
    ov = overrides(obj)
    doc = blk.Document
    with _Busy(obj):
        for mirror, key in param_map(obj).items():
            if key in ov or mirror not in obj.PropertiesList:
                continue
            kind, holder, prop = parse_key(key)
            h = doc.getObject(holder)
            if h is None:
                continue
            try:
                v = read_value(h, kind, prop)
                if not _same(getattr(obj, mirror), v):
                    setattr(obj, mirror, v)
            except Exception:
                pass


def _mirror_name(obj, p, taken):
    n = _ident(p["prop"])
    if n in taken:
        n = _ident("%s_%s" % (p["holder"], p["prop"]))
    k = 2
    base = n
    while n in taken:
        n = "%s%d" % (base, k)
        k += 1
    return n


def _build_mirrors(obj):
    blk = obj.Block
    pm = {}
    with _Busy(obj):
        for name in list(param_map(obj).keys()):
            if name in obj.PropertiesList:
                try:
                    obj.removeProperty(name)
                except Exception:
                    pass
        if blk is not None:
            taken = set(obj.PropertiesList)
            for p in block_params(blk):
                n = _mirror_name(obj, p, taken)
                taken.add(n)
                obj.addProperty(_MIRROR[p["type"]], n, PARAM_GROUP,
                                "Parameter %s of the block" % p["key"].split(":", 1)[1])
                try:
                    setattr(obj, n, p["value"])
                except Exception:
                    pass
                pm[n] = p["key"]
        obj.ParamMap = json.dumps(pm)
    return pm


def _ensure_private(obj):
    if obj.Private is not None:
        return obj.Private
    blk = obj.Block
    doc = obj.Document
    objs = definition_objects(blk)
    copies = doc.copyObject(objs, False)
    if not isinstance(copies, (list, tuple)):
        copies = [copies]
    mapping = {o.Name: c.Name for o, c in zip(objs, copies)}
    priv = copies[0]
    unmake_block(priv)
    try:
        priv.Label = "%s (%s)" % (blk.Label, obj.Label)
    except Exception:
        pass
    folder = _folder(doc, COPIES_FOLDER, "Block copies")
    for c in _top_level(copies):
        try:
            folder.addObject(c)
        except Exception:
            pass
    for c in copies:
        _hide(c)
    _hide(folder)
    with _Busy(obj):
        obj.PrivateMap = json.dumps(mapping)
        obj.Private = priv
    ov = overrides(obj)
    for key in set(param_map(obj).values()):
        _apply_key(obj, key, ov)
    return priv


def _apply_key(obj, key, ov):
    """Write one parameter into the private copy: the override, or a tracking
    expression to the definition."""
    mapping = _load(obj.PrivateMap, {})
    kind, holder, prop = parse_key(key)
    doc = obj.Document
    dst = doc.getObject(mapping.get(holder, ""))
    src = obj.Block.Document.getObject(holder) if obj.Block else None
    if dst is None or src is None:
        return
    if key in ov:
        write_value(dst, kind, prop, ov[key])
    else:
        if not track_value(dst, kind, prop, src):
            App.Console.PrintWarning(
                "[Blocks] %s: parameter %s is copied, not tracked (its name "
                "cannot be used in an expression)\n" % (obj.Label, prop))


def delete_private(obj):
    mapping = _load(getattr(obj, "PrivateMap", ""), {})
    doc = obj.Document
    with _Busy(obj):
        obj.Private = None
        obj.PrivateMap = "{}"
    names = list(mapping.values())
    # containers first (a Body removes its Origin with it)
    order = sorted(names, key=lambda n: 0 if (doc.getObject(n) is not None and
                                               hasattr(doc.getObject(n), "Group")) else 1)
    for n in order:
        o = doc.getObject(n)
        if o is None:
            continue
        try:
            doc.removeObject(n)
        except Exception:
            pass


def set_override(obj, mirror, value):
    """Change a parameter of one instance (the definition stays as it is)."""
    pm = param_map(obj)
    key = pm.get(mirror)
    if key is None:
        raise KeyError("%s has no parameter %s" % (obj.Label, mirror))
    ov = overrides(obj)
    ov[key] = _jsonv(value)
    with _Busy(obj):
        obj.Overrides = json.dumps(ov, sort_keys=True)
        if not _same(getattr(obj, mirror), value):
            setattr(obj, mirror, value)
    if obj.Private is None:
        _ensure_private(obj)
    else:
        _apply_key(obj, key, ov)
    obj.touch()


def reset_overrides(obj, mirrors=None):
    """Give parameters back to the definition (all when mirrors is None);
    with nothing overridden left the private copy is removed."""
    pm = param_map(obj)
    ov = overrides(obj)
    keys = set(pm.values()) if mirrors is None else {pm[m] for m in mirrors if m in pm}
    for k in keys:
        ov.pop(k, None)
    with _Busy(obj):
        obj.Overrides = json.dumps(ov, sort_keys=True)
    if not ov:
        delete_private(obj)
    else:
        for k in keys:
            _apply_key(obj, k, ov)
    obj.touch()


def replace_block(obj, new_blk):
    """Use another definition. Placement, name and a material chosen by hand
    stay; overrides go over by parameter (mirror) name. Returns the names of
    overrides the new block has no parameter for."""
    if new_blk.Document is not obj.Document:
        new_blk = import_definition(new_blk, obj.Document)
    old_blk = obj.Block
    pm = param_map(obj)
    ov = overrides(obj)
    by_name = {m: ov[k] for m, k in pm.items() if k in ov}
    own_mat = old_blk is not None and obj.Material and \
        obj.Material != getattr(old_blk, "BlockMaterial", "")
    delete_private(obj)
    with _Busy(obj):
        obj.Overrides = "{}"
        obj.Block = new_blk
    new_pm = _build_mirrors(obj)
    if not own_mat:
        with _Busy(obj):
            obj.Material = getattr(new_blk, "BlockMaterial", "") or ""
    dropped = []
    for m, v in by_name.items():
        if m in new_pm:
            set_override(obj, m, v)
        else:
            dropped.append(m)
    obj.touch()
    return dropped


def update_from_definition(obj):
    """Re-read the definition: new / removed parameters and the geometry of
    the definition reach a private copy (it is made again)."""
    return replace_block(obj, obj.Block)


def make_instance(blk, doc=None, placement=None, name=None, material=None,
                  params=None):
    """Insert a block. params = overrides {mirror name or parameter key:
    value}."""
    doc = doc or App.ActiveDocument
    if blk.Document is not doc:
        blk = import_definition(blk, doc)
    obj = doc.addObject("Part::FeaturePython", "BlockInstance")
    BlockInstanceFeature(obj)
    if App.GuiUp:
        try:
            from InfraBlocks.BlockViewProvider import BlockInstanceViewProvider
            BlockInstanceViewProvider(obj.ViewObject)
        except Exception as e:
            App.Console.PrintWarning("[Blocks] view provider: %s\n" % e)
    with _Busy(obj):
        obj.Block = blk
        obj.InstanceName = name or getattr(blk, "InfraBlockName", "") or blk.Label
        obj.Label = obj.InstanceName
        obj.Material = material if material is not None else \
            (getattr(blk, "BlockMaterial", "") or "")
        if placement is not None:
            obj.Placement = placement
    pm = _build_mirrors(obj)
    by_key = {k: m for m, k in pm.items()}
    for m, v in (params or {}).items():
        set_override(obj, by_key.get(m, m), v)
    return obj


def instances_of(blk):
    return [o for o in blk.InList if is_instance(o) and o.Block is blk]


def instances(doc):
    return [o for o in (doc.Objects if doc else []) if is_instance(o)]


def delete_instance(obj):
    doc = obj.Document
    delete_private(obj)
    doc.removeObject(obj.Name)
