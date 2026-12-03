# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraParts/Assemblies.py
#
# ASSEMBLY (stage 3): a construction of NOT united bodies, each with its own
# material - the SolidWorks assembly, but laid along the alignment.
#
# An assembly (AssemblyFeature, App::FeaturePython, no shape) owns its
# MEMBERS:
#   - parts (Parts.PartFeature): a body from a section template along the
#     profile (inserted at an offset n / dz of the section), with its own
#     elements; or a part WITHOUT a base holding only elements (embedded
#     plates, anchor bolts ...) whose elements hang on the template points
#     of another member (its Host);
#   - other assemblies (assemblies of assemblies).
#
# INSERTION. A member part with a base sits at Base.OffsetN / OffsetZ; an
# elements member at the offsets / rotation of its arrays; a sub-assembly at
# InsertN / InsertZ (across / up) and InsertS (along). The insertions of the
# enclosing assemblies are summed and written into every descendant as
# CtxN / CtxZ / CtxS (propagate) - a solid adds them to its own offsets, so
# a sub-assembly moves as a whole and stays exact on a curved alignment (the
# section is offset, the body is not moved rigidly). Elements hung on a
# template point follow that point instead.
#
# CAVITIES. A member part may be CUT by another member (Parts.add_cut): by
# that member's Cutter elements (prepared when the part was modelled, e.g.
# sleeves for anchor bolts) or by its whole shape.
#
# TEMPLATE SEMANTICS. Sections are classes (SectionTemplate), point objects
# are classes (blocks); parts and assemblies are compositions: inserting one
# into another assembly makes a COPY (copy_member) whose parameters can be
# changed without touching the original; the copy still follows its section
# templates and block definitions. replace_* swap a template / a block / a
# whole member keeping the insertion point and the rotation.

import json

import FreeCAD as App

from InfraParts import Parts as P

ASM_TYPE = "InfraAssemblyFeature"
_BUSY = set()


def _ptype(obj):
    return getattr(getattr(obj, "Proxy", None), "PROXY_TYPE", "")


def is_assembly(obj):
    return _ptype(obj) == ASM_TYPE


def _load(text, default):
    try:
        v = json.loads(text) if text else default
        return v if isinstance(v, type(default)) else default
    except Exception:
        return default


class _Busy:
    def __init__(self, obj):
        self.k = (obj.Document.Name, obj.Name)

    def __enter__(self):
        self.was = self.k in _BUSY
        _BUSY.add(self.k)

    def __exit__(self, *a):
        if not self.was:
            _BUSY.discard(self.k)


def ensure_assembly_properties(obj):
    names = obj.PropertiesList
    add = obj.addProperty
    with _Busy(obj):
        if "AssemblyName" not in names:
            add("App::PropertyString", "AssemblyName", "Assembly",
                "Name of the assembly in the construction")
        if "Path" not in names:
            add("App::PropertyLinkGlobal", "Path", "Assembly",
                "Profile (or alignment) the members are built along")
        if "Members" not in names:
            add("App::PropertyLinkListGlobal", "Members", "Assembly",
                "Parts and assemblies of this assembly (owned)")
        for p, doc in (("InsertN", "Insertion across, + right (m), moves every member"),
                       ("InsertZ", "Insertion up (m)"),
                       ("InsertS", "Insertion along the path (m): shifts the elements")):
            if p not in names:
                add("App::PropertyFloat", p, "Insertion", doc)
        for p, doc in (("Volume", "Volume of all bodies [m^3]"),
                       ("Mass", "Mass of all bodies [kg]")):
            if p not in names:
                add("App::PropertyFloat", p, "Quantities", doc)
                obj.setEditorMode(p, 1)
        if "Quantities" not in names:
            add("App::PropertyString", "Quantities", "Quantities",
                "JSON list per material: volume, mass, bodies (read only)")
            obj.setEditorMode("Quantities", 1)


class AssemblyFeature:
    PROXY_TYPE = ASM_TYPE

    def __init__(self, obj):
        obj.Proxy = self
        ensure_assembly_properties(obj)

    def execute(self, obj):
        ensure_assembly_properties(obj)
        rows = quantities(obj)
        with _Busy(obj):
            obj.Quantities = json.dumps(rows)
            obj.Volume = sum(r["volume"] for r in rows)
            obj.Mass = sum(r["mass"] for r in rows)

    def onChanged(self, obj, prop):
        if (obj.Document.Name, obj.Name) in _BUSY:
            return
        try:
            if "Restore" in obj.State or obj.Document.Restoring:
                return
        except Exception:
            pass
        if prop in ("InsertN", "InsertZ", "InsertS"):
            propagate(obj)
        elif prop == "AssemblyName" and obj.AssemblyName:
            obj.Label = obj.AssemblyName

    def onDocumentRestored(self, obj):
        ensure_assembly_properties(obj)

    def __getstate__(self):
        return {"type": self.PROXY_TYPE}

    def __setstate__(self, state):
        return None


def _attach_vp(obj):
    if not App.GuiUp:
        return
    try:
        from InfraParts.PartViewProvider import AssemblyViewProvider
        AssemblyViewProvider(obj.ViewObject)
    except Exception as e:
        App.Console.PrintWarning("[Assembly] view provider: %s\n" % e)


def make_assembly(doc=None, name="Assembly", path=None):
    doc = doc or (path.Document if path is not None else App.ActiveDocument)
    obj = doc.addObject("App::FeaturePython", "InfraAssembly")
    AssemblyFeature(obj)
    _attach_vp(obj)
    with _Busy(obj):
        obj.AssemblyName = name
        obj.Label = name
        obj.Path = path
    return obj


def assemblies(doc):
    return [o for o in (doc.Objects if doc else []) if is_assembly(o)]


def top_assemblies(doc):
    return [a for a in assemblies(doc) if parent_of(a) is None]


def parent_of(obj):
    for o in obj.InList:
        if is_assembly(o) and obj in o.Members:
            return o
    return None


def ancestors(obj):
    out = []
    p = parent_of(obj)
    while p is not None and p not in out:
        out.append(p)
        p = parent_of(p)
    return out


# -------------------------------------------------------------------------
#  Insertion offsets
# -------------------------------------------------------------------------

def ctx_of(asm):
    """Summed insertion (n, z, s) of asm and the assemblies above it."""
    n = z = s = 0.0
    for a in [asm] + ancestors(asm):
        n += float(a.InsertN)
        z += float(a.InsertZ)
        s += float(a.InsertS)
    return n, z, s


def _ensure_ctx(obj):
    for p in ("CtxN", "CtxZ", "CtxS"):
        if p not in obj.PropertiesList:
            obj.addProperty("App::PropertyFloat", p, "Assembly",
                            "Insertion of the assemblies this sits in (set by the assembly)")
            obj.setEditorMode(p, 1)


def _set_ctx(obj, ctx, with_s=True):
    _ensure_ctx(obj)
    names = ("CtxN", "CtxZ", "CtxS") if with_s else ("CtxN", "CtxZ")
    for p, v in zip(names, ctx):
        if abs(float(getattr(obj, p)) - v) > 1e-12:
            setattr(obj, p, v)


def _apply_ctx(member, ctx):
    if P.is_part(member):
        if member.Base is not None and member.OwnsBase:
            _set_ctx(member.Base, ctx[:2], with_s=False)
        for a in member.Features:
            _set_ctx(a, ctx)
    elif is_assembly(member):
        sub = (ctx[0] + float(member.InsertN), ctx[1] + float(member.InsertZ),
               ctx[2] + float(member.InsertS))
        for m in member.Members:
            _apply_ctx(m, sub)


def propagate(asm):
    """Write the summed insertion into every descendant (after a change of
    an insertion or of the members)."""
    ctx = ctx_of(asm)
    for m in asm.Members:
        _apply_ctx(m, ctx)


def member_offsets(member):
    """(across, up, along, (RotZ, RotY, RotX)) of a member's insertion."""
    if is_assembly(member):
        return float(member.InsertN), float(member.InsertZ), float(member.InsertS), (0.0, 0.0, 0.0)
    if P.is_part(member):
        if member.Base is not None and member.OwnsBase and "OffsetN" in member.Base.PropertiesList:
            return float(member.Base.OffsetN), float(member.Base.OffsetZ), 0.0, (0.0, 0.0, 0.0)
        if member.Features:
            a = member.Features[0]
            return (float(a.OffsetN), float(a.OffsetZ), float(a.OffsetS),
                    (float(a.RotZ), float(a.RotY), float(a.RotX)))
    return 0.0, 0.0, 0.0, (0.0, 0.0, 0.0)


def set_member_offsets(member, n, z, s=0.0, rot=None):
    """Move a member in the section (and along / turn, where it has a
    meaning). Remembered: rebuilding the member keeps it in place."""
    if is_assembly(member):
        member.InsertN, member.InsertZ, member.InsertS = float(n), float(z), float(s)
        return
    if not P.is_part(member):
        return
    if member.Base is not None and member.OwnsBase and "OffsetN" in member.Base.PropertiesList:
        member.Base.OffsetN, member.Base.OffsetZ = float(n), float(z)
        return
    for a in member.Features:
        a.OffsetN, a.OffsetZ, a.OffsetS = float(n), float(z), float(s)
        if rot is not None:
            a.RotZ, a.RotY, a.RotX = (float(v) for v in rot)


# -------------------------------------------------------------------------
#  Members
# -------------------------------------------------------------------------

def add_member(asm, obj):
    """Put a part / assembly into asm (taken out of its previous assembly)."""
    if obj is asm or (is_assembly(obj) and asm in [obj] + _descendants(obj)):
        raise ValueError("%s cannot contain itself" % asm.Label)
    old = parent_of(obj)
    if old is not None and old is not asm:
        old.Members = [m for m in old.Members if m is not obj]
    if obj not in asm.Members:
        asm.Members = list(asm.Members) + [obj]
    _apply_ctx(obj, ctx_of(asm))
    return obj


def _descendants(asm):
    out = []
    for m in asm.Members:
        out.append(m)
        if is_assembly(m):
            out += _descendants(m)
    return out


def descendants(asm):
    return _descendants(asm)


def parts_of(asm):
    return [m for m in _descendants(asm) if P.is_part(m)]


def add_part(asm, template, name="Part", material="", overrides=None, offset_n=0.0,
             offset_z=0.0, from_station=None, to_station=None, step=5.0,
             orientation=None, profile=None):
    """A body from a section template along the assembly's profile, inserted
    at (offset_n, offset_z) of the section."""
    prof = profile or asm.Path
    if P._ptype(prof) != "ProfileFeature":
        raise ValueError("a part from a template needs a profile (the assembly's Path)")
    from InfraSolids import PathFrames as PF
    part = P.make_template_part(prof, template, name=name, material=material,
                                overrides=overrides, step=step,
                                orientation=orientation or PF.ORIENT_VERTICAL,
                                from_station=from_station, to_station=to_station)
    part.Base.OffsetN, part.Base.OffsetZ = float(offset_n), float(offset_z)
    return add_member(asm, part)


def add_elements(asm, block, host=None, name=None, material=None, params=None,
                 role="Separate", **array_kw):
    """A body of its own material made of block copies along the path (or
    at stations: stations=[s] for a single element). host = the member part
    whose template points the elements hang on."""
    from InfraBlocks import Blocks as B
    doc = asm.Document
    host_solid = P.host_of(host) if (host is not None and P.is_part(host)) else host
    mat = material if material is not None else (getattr(block, "BlockMaterial", "") or "")
    part = P.make_part(None, name or B.block_title(block), mat, path=asm.Path,
                       host=host_solid, doc=doc)
    inst = B.make_instance(block, doc, params=params,
                           name="%s (element)" % B.block_title(block))
    P.make_array(part, inst, role=role, owns_source=True,
                 name="%s (%s)" % (B.block_title(block), role), **array_kw)
    return add_member(asm, part)


def remove_member(asm, member, delete=True):
    asm.Members = [m for m in asm.Members if m is not member]
    for p in P.parts(asm.Document):
        if member in p.CutBy:
            P.remove_cut(p, member)
    if delete:
        delete_member(member)


def delete_member(member):
    if P.is_part(member):
        P.delete_part(member)
    elif is_assembly(member):
        delete_assembly(member)


def delete_assembly(asm):
    doc = asm.Document
    name = asm.Name
    owned = release_assembly(asm)
    if doc.getObject(name) is not None:
        doc.removeObject(name)
    _purge(doc, owned)


def release_assembly(asm):
    """Before the GUI deletes an assembly: delete its members. Returns the
    names of everything it owned (some solids may outlive their part while
    elements of a sibling still hang on them - _purge removes those)."""
    doc = asm.Document
    owned = [o.Name for o in owned_objects(asm) if o is not asm]
    for m in list(asm.Members):
        remove_member(asm, m, delete=True)
    _purge(doc, owned)
    return owned


def _purge(doc, names):
    """Remove the listed objects that are still there and used by nobody."""
    left = [n for n in names if doc.getObject(n) is not None]
    changed = True
    while left and changed:
        changed = False
        for n in list(left):
            o = doc.getObject(n)
            if o is None:
                left.remove(n)
                continue
            if not o.InList:
                doc.removeObject(n)
                left.remove(n)
                changed = True


# -------------------------------------------------------------------------
#  Quantities
# -------------------------------------------------------------------------

def quantities(asm):
    """[{material, volume, mass, bodies}] of all parts in the assembly."""
    rows = {}
    for p in parts_of(asm):
        key = p.Material or "(no material)"
        r = rows.setdefault(key, {"material": key, "volume": 0.0, "mass": 0.0, "bodies": 0})
        r["volume"] += float(p.Volume)
        r["mass"] += float(p.Mass)
        r["bodies"] += 1
    return sorted(rows.values(), key=lambda r: r["material"].lower())


# -------------------------------------------------------------------------
#  Copies (insert a part / assembly as a template)
# -------------------------------------------------------------------------

def owned_objects(member):
    """The member and everything it owns (copied / deleted with it)."""
    out = [member]
    if P.is_part(member):
        if member.Base is not None and member.OwnsBase:
            out.append(member.Base)
        for a in member.Features:
            out.append(a)
            if a.Source is not None and a.OwnsSource:
                out.append(a.Source)
    elif is_assembly(member):
        for m in member.Members:
            out += owned_objects(m)
    return out


def import_template(tpl, doc):
    """A section template in doc for tpl (the same one in its own document,
    else a template with the same label and data, else a copy)."""
    if tpl is None or tpl.Document is doc:
        return tpl
    from InfraSolids import SectionTemplate as ST
    for t in ST.templates(doc):
        if t.Label == tpl.Label and t.AssemblyData == tpl.AssemblyData:
            return t
    t = ST.make_template(doc, "SectionTemplate", ST.read_assembly(tpl), tpl.Label)
    t.Description = getattr(tpl, "Description", "")
    return t


def copy_member(member, asm, path=None):
    """Insert a COPY of a part / assembly (of this or another document) into
    asm. Its own objects are copied; the path becomes asm's (or `path`),
    section templates and block definitions stay shared (imported once from
    another document), block instances get their own private copies.
    Returns the copy."""
    from InfraBlocks import Blocks as B
    doc = asm.Document
    path = path or asm.Path
    objs = owned_objects(member)
    copies = doc.copyObject(objs, False)
    if not isinstance(copies, (list, tuple)):
        copies = [copies]
    pairs = list(zip(objs, copies))
    remap = {o.Name: c for o, c in pairs}
    same_doc = member.Document is doc
    for o, c in pairs:
        if B.is_instance(o):
            with B._Busy(c):
                c.Private = None
                c.PrivateMap = "{}"
                c.Block = B.import_definition(o.Block, doc) if o.Block is not None else None
            if B.overrides(c):
                B._ensure_private(c)
        elif P.is_array(o):
            c.Host = remap.get(o.Host.Name) if (o.Host is not None and o.Host.Name in remap) \
                else (o.Host if same_doc else None)
            c.Source = remap.get(o.Source.Name, o.Source if same_doc else None) \
                if o.Source is not None else None
            c.Path = path if P._ptype(path) else None
        elif P.is_part(o):
            c.Base = remap.get(o.Base.Name) if o.Base is not None and o.Base.Name in remap \
                else (o.Base if same_doc else None)
            c.Features = [remap[f.Name] for f in o.Features if f.Name in remap]
            c.Host = remap.get(o.Host.Name) if (o.Host is not None and o.Host.Name in remap) \
                else (o.Host if same_doc else None)
            kept = [remap[t.Name] for t in o.CutBy if t.Name in remap]
            modes = _load(o.CutModes, {})
            c.CutModes = json.dumps({remap[k].Name: v for k, v in modes.items() if k in remap})
            c.CutBy = kept
            c.Path = path
        elif is_assembly(o):
            c.Members = [remap[m.Name] for m in o.Members if m.Name in remap]
            c.Path = path
        elif "Template" in o.PropertiesList and "Profile" in o.PropertiesList:
            # the base solid of a part
            if P._ptype(path) == "ProfileFeature":
                c.Profile = path
            c.Template = import_template(o.Template, doc)
    top = copies[0]
    add_member(asm, top)
    propagate(asm)
    return top


# -------------------------------------------------------------------------
#  Replace
# -------------------------------------------------------------------------

def replace_template(part, template):
    """The part's base takes another section template; overrides of
    parameters the new template has stay. Returns (dropped overrides,
    anchors the new template lacks)."""
    from InfraSolids import SectionTemplate as ST
    base = part.Base
    if base is None or "Template" not in base.PropertiesList:
        raise ValueError("%s has no template base" % part.Label)
    template = import_template(template, part.Document)
    new_params = set((ST.read_assembly(template).get("params") or {}).keys())
    ov = P.base_overrides(part)
    dropped = sorted(k for k in ov if k not in new_params)
    base.Template = template
    base.AssemblyOverrides = json.dumps({k: v for k, v in ov.items() if k in new_params}) \
        if any(k in new_params for k in ov) else ""
    P._build_mirrors(part)
    points = set(P.anchor_points(base))
    lost = sorted({a.Anchor for a in _hanging_on(base) if a.Anchor and a.Anchor not in points})
    part.touch()
    return dropped, lost


def _hanging_on(solid):
    return [o for o in solid.InList if P.is_array(o) and o.Host is solid]


def replace_block(member, block):
    """Every element of a part takes another block (insertion, rotation and
    matching parameters stay). Returns the dropped overrides."""
    from InfraBlocks import Blocks as B
    dropped = []
    for a in member.Features if P.is_part(member) else []:
        src = a.Source
        if src is not None and B.is_instance(src):
            dropped += B.replace_block(src, block)
            if a.OwnsSource:
                a.Label = "%s (%s)" % (B.block_title(block), a.Role)
    return sorted(set(dropped))


def replace_member(asm, old, new_source):
    """Replace a member by a COPY of another part / assembly, keeping the
    insertion (across, up, along), the rotation, the place in the list and
    the cuts. Returns the new member."""
    n, z, s, rot = member_offsets(old)
    idx = list(asm.Members).index(old)
    new = copy_member(new_source, asm)
    set_member_offsets(new, n, z, s, rot)
    # cuts: who cut the old one cuts the new one, the old one's tools stay
    doc = asm.Document
    for p in P.parts(doc):
        if old in p.CutBy and p is not new:
            mode = P.cut_mode(p, old)
            P.remove_cut(p, old)
            try:
                P.add_cut(p, new, mode)
            except ValueError:
                pass
    if P.is_part(old) and P.is_part(new):
        for t in old.CutBy:
            try:
                P.add_cut(new, t, P.cut_mode(old, t))
            except ValueError:
                pass
    members = [m for m in asm.Members if m is not new and m is not old]
    members.insert(min(idx, len(members)), new)
    remove_member(asm, old, delete=True)
    asm.Members = members
    propagate(asm)
    return new
