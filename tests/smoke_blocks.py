# -*- coding: utf-8 -*-
# Smoke test: blocks (InfraBlocks/Blocks.py) - definitions from a PartDesign
# Body driven by a VarSet, from a Part primitive and from a spreadsheet;
# instances that share the definition, private copies made by an override
# (the definition stays as it is), tracking of the parameters that are not
# overridden, unit scaling and the insertion point, material and mass, reset,
# replacing the block, insertion from another document, update after a
# geometry edit of the definition, save + reopen, deletion.
# Run: freecadcmd.exe C:/FreeCAD_Mod/infrastructure/tests/smoke_blocks.py

import os
import sys
import tempfile

sys.path.insert(0, r"C:\FreeCAD_Mod\infrastructure")

import FreeCAD as App
from FreeCAD import Vector

from InfraBlocks import Blocks as B

failures = []


def check(cond, msg):
    if not cond:
        failures.append(msg)
        print("FAIL: " + msg)


def close(a, b, tol=1e-6):
    return abs(a - b) <= tol * max(1.0, abs(b))


def plate_body(doc, tag="", w=200.0, d=100.0, t=10.0):
    vs = doc.addObject("App::VarSet", "Prm" + tag)
    for n, v in (("Width", w), ("Depth", d), ("Thick", t)):
        vs.addProperty("App::PropertyLength", n, "Plate")
        setattr(vs, n, v)
    body = doc.addObject("PartDesign::Body", "Plate" + tag)
    box = doc.addObject("PartDesign::AdditiveBox", "Box" + tag)
    body.addObject(box)
    box.setExpression("Length", vs.Name + ".Width")
    box.setExpression("Width", vs.Name + ".Depth")
    box.setExpression("Height", vs.Name + ".Thick")
    doc.recompute()
    return vs, body


doc = App.newDocument("blocks_main")

print("[1] definition from a Body + VarSet")
vs, body = plate_body(doc)
cands = B.candidate_params(body)
keys = [c["key"] for c in cands if c["default"]]
check(sorted(keys) == sorted(["prop:Prm.Width", "prop:Prm.Depth", "prop:Prm.Thick"]),
      "VarSet properties chosen by default: %s" % keys)
check(not any(c["key"].startswith("prop:Box.") and c["default"] for c in cands),
      "box dimensions bound by expressions are not offered as defaults")
B.make_block(body, "Embedded plate", material="Steel-Generic", unit="mm",
             category="Embedded", insert=Vector(100, 0, 0))
check(B.is_block(body) and body in B.definitions(doc), "marked as a block")
check(len(B.block_params(body)) == 3, "three parameters")

print("[2] instance shares the definition, units and insertion point")
pl = App.Placement(Vector(10, 20, 3), App.Rotation())
a = B.make_instance(body, doc, placement=pl, name="Plate A")
doc.recompute()
check(a.Private is None, "no private copy while nothing is overridden")
bb = a.Shape.BoundBox
check(close(bb.XLength, 0.2) and close(bb.YLength, 0.1) and close(bb.ZLength, 0.01),
      "mm block scaled to metres: %s" % bb)
check(close(bb.XMin, 10 - 0.1) and close(bb.YMin, 20) and close(bb.ZMin, 3),
      "insertion point at the placement: %s" % bb)
check(close(a.Volume, 0.2 * 0.1 * 0.01), "volume in m^3: %s" % a.Volume)
check(a.Density > 7000 and close(a.Mass, a.Volume * a.Density), "steel density / mass: %s" % a.Density)
check(a.Label == "Plate A" and a.InstanceName == "Plate A", "instance name")
check({"Width", "Depth", "Thick"} <= set(a.PropertiesList), "mirrors")
check(close(float(a.Thick), 10.0), "mirror value")
try:
    check(a.ShapeMaterial.Name == "Steel-Generic", "ShapeMaterial set")
except Exception as e:
    check(False, "ShapeMaterial: %s" % e)

print("[3] override -> private copy, the definition stays")
a.Thick = 25.0
doc.recompute()
check(a.Private is not None, "private copy made")
check(close(float(vs.Thick), 10.0) and close(body.Shape.BoundBox.ZLength, 10.0),
      "definition unchanged")
check(close(a.Shape.BoundBox.ZLength, 0.025), "instance thicker: %s" % a.Shape.BoundBox.ZLength)
check(not B.is_block(a.Private), "the copy is not listed as a definition")
check("prop:Prm.Thick" in B.overrides(a), "override stored")
b = B.make_instance(body, doc, name="Plate B")
doc.recompute()
check(close(b.Shape.BoundBox.ZLength, 0.01), "another instance still shares")

print("[4] tracking: definition edit reaches overridden and shared instances")
vs.Width = 300.0
doc.recompute()
doc.recompute()
check(close(a.Shape.BoundBox.XLength, 0.3), "private copy follows Width: %s" % a.Shape.BoundBox.XLength)
check(close(a.Shape.BoundBox.ZLength, 0.025), "override kept")
check(close(float(a.Width), 300.0), "mirror shows the new definition value")
check(close(b.Shape.BoundBox.XLength, 0.3), "shared instance follows")

print("[5] material and mass")
a.Material = "Concrete-Generic"
doc.recompute()
check(close(a.Density, 2400.0, 1e-3), "concrete density %s" % a.Density)
check(close(a.Mass, a.Volume * 2400.0, 1e-3), "mass")

print("[6] reset")
priv_names = list(B._load(a.PrivateMap, {}).values())
B.reset_overrides(a)
doc.recompute()
check(a.Private is None and not B.overrides(a), "reset removes the copy")
check(all(doc.getObject(n) is None for n in priv_names), "copied objects removed")
check(close(a.Shape.BoundBox.ZLength, 0.01), "back to the definition")

print("[7] Part primitive and a spreadsheet as definitions")
box = doc.addObject("Part::Box", "Anchor")
box.Length, box.Width, box.Height = 0.05, 0.05, 0.6
doc.recompute()
cands = B.candidate_params(box)
check(sorted(c["key"] for c in cands if c["default"]) ==
      ["prop:Anchor.Height", "prop:Anchor.Length", "prop:Anchor.Width"],
      "own dimensions offered when there is no VarSet: %s" % [c["key"] for c in cands])
B.make_block(box, "Anchor", unit="m", material="Steel-Generic",
             insert=Vector(0.025, 0.025, 0.6))
anc = B.make_instance(box, doc, placement=App.Placement(Vector(5, 0, 0), App.Rotation()))
doc.recompute()
bb = anc.Shape.BoundBox
check(close(bb.ZMax, 0.0) and close(bb.XMin, 4.975),
      "metre block: insertion point kept (pure translation baked): %s" % bb)
B.delete_instance(anc)
sh = doc.addObject("Spreadsheet::Sheet", "Sheet")
sh.set("A1", "1.5")
sh.setAlias("A1", "Len")
cyl = doc.addObject("Part::Cylinder", "Pile")
cyl.setExpression("Height", "Sheet.Len")
cyl.Radius = 0.2
doc.recompute()
check([c["key"] for c in B.candidate_params(cyl) if c["default"]] == ["cell:Sheet.Len"],
      "spreadsheet alias offered")
B.make_block(cyl, "Pile", unit="m")
p = B.make_instance(cyl, doc, name="Pile 1", params={"Len": 3.0})
doc.recompute()
check(close(p.Shape.BoundBox.ZLength, 3.0), "spreadsheet override: %s" % p.Shape.BoundBox.ZLength)
check(close(cyl.Shape.BoundBox.ZLength, 1.5), "sheet definition unchanged")

print("[8] replace the block, placement / name / matching overrides stay")
a.Thick = 40.0
doc.recompute()
pl_before = App.Placement(a.Placement)
vs2, body2 = plate_body(doc, "2", w=500.0, d=50.0, t=5.0)
B.make_block(body2, "Big plate", material="Steel-Generic")
dropped = B.replace_block(a, body2)
doc.recompute()
check(a.Block is body2, "new definition")
check(a.Placement.isSame(pl_before, 1e-9), "placement kept")
check(a.InstanceName == "Plate A", "name kept")
check(close(a.Shape.BoundBox.XLength, 0.5), "geometry of the new block")
check(close(a.Shape.BoundBox.ZLength, 0.04), "matching override (Thick) kept: %s" % a.Shape.BoundBox.ZLength)
check(dropped == [], "nothing dropped: %s" % dropped)
check(a.Material == "Concrete-Generic", "material chosen by hand kept")
c = B.make_instance(box, doc, params={"Height": 0.9})
dropped = B.replace_block(c, body)
check(dropped == ["Height"], "override without a counterpart reported: %s" % dropped)

print("[9] insert from another document (library)")
lib = App.newDocument("blocks_lib")
lvs, lbody = plate_body(lib, "L", w=120.0, d=60.0, t=8.0)
B.make_block(lbody, "Lib plate", material="Steel-Generic")
i1 = B.make_instance(lbody, doc)
i2 = B.make_instance(lbody, doc)
doc.recompute()
check(i1.Block.Document is doc and i1.Block is i2.Block, "imported once into the document")
check(i1.Block.BlockSource.endswith("#PlateL"), "source remembered")
check(close(i1.Shape.BoundBox.XLength, 0.12), "imported geometry")
App.closeDocument(lib.Name)

print("[10] update after a geometry edit of the definition")
a2 = B.make_instance(body, doc, params={"Thick": 30.0})
doc.recompute()
pad = doc.addObject("PartDesign::AdditiveBox", "Rib")
body.addObject(pad)
pad.Length, pad.Width, pad.Height = 20, 20, 50
doc.recompute()
check(close(a2.Shape.BoundBox.ZLength, 0.03), "copy does not see the new feature yet")
B.update_from_definition(a2)
doc.recompute()
check(close(a2.Shape.BoundBox.ZLength, 0.05), "after update the rib is there: %s" % a2.Shape.BoundBox.ZLength)
check("prop:Prm.Thick" in B.overrides(a2), "override survives the update")

print("[11] save + reopen")
path = os.path.join(tempfile.gettempdir(), "smoke_blocks.FCStd")
a_name, p_name = a.Name, p.Name
doc.saveAs(path)
App.closeDocument(doc.Name)
doc = App.openDocument(path)
a = doc.getObject(a_name)
p = doc.getObject(p_name)
check(B.is_instance(a) and a.Block is not None, "instance restored")
check("prop:Prm2.Thick" in B.overrides(a), "overrides restored: %s" % a.Overrides)
doc.recompute()
check(close(a.Shape.BoundBox.ZLength, 0.04), "geometry after reopen")
a.Thick = 12.0
doc.recompute()
check(close(a.Shape.BoundBox.ZLength, 0.012), "override still works after reopen")
check(close(p.Shape.BoundBox.ZLength, 3.0), "sheet instance after reopen")

print("[12] delete")
names = list(B._load(a.PrivateMap, {}).values())
B.delete_instance(a)
check(doc.getObject(a_name) is None and all(doc.getObject(n) is None for n in names),
      "instance and its copy removed")
App.closeDocument(doc.Name)
try:
    os.remove(path)
except Exception:
    pass

print("[13] persistent palette (Library)")
from InfraBlocks import Library as L
saved_param = App.ParamGet(L.PARAM_PATH).GetString(L.PARAM_KEY, "")
App.ParamGet(L.PARAM_PATH).SetString(L.PARAM_KEY, "")
try:
    lib_path = os.path.join(tempfile.gettempdir(), "smoke_blocks_lib.FCStd")
    ldoc = App.newDocument("PalLib")
    _lv, lb = plate_body(ldoc, "L")
    B.make_block(lb, name="Lib plate", unit="mm", category="Plates")
    ldoc.recompute()
    unsaved = App.newDocument("PalUnsaved")
    _uv, ub = plate_body(unsaved, "U")
    B.make_block(ub, name="Unsaved plate")
    unsaved.recompute()
    try:
        L.add(ub)
        check(False, "a block of an unsaved document is refused")
    except ValueError:
        pass
    App.closeDocument(unsaved.Name)
    ldoc.saveAs(lib_path)
    lb_name = lb.Name
    App.closeDocument(ldoc.Name)

    work = App.newDocument("PalWork")
    App.setActiveDocument(work.Name)
    check(L.add_file(lib_path) == 1, "add_file adds the block of the file")
    check(L.add_file(lib_path) == 1 and len(L.load_entries()) == 1, "no duplicate entry")
    e = L.load_entries()[0]
    check(e["title"] == "Lib plate" and e["category"] == "Plates"
          and e["object"] == lb_name, "entry caches title / category")
    check(App.ActiveDocument is work, "opening the library keeps the active document")
    # the palette survives closing the file: the entry stays, resolve reopens it
    for d in list(App.listDocuments().values()):
        if d.FileName and os.path.normcase(d.FileName) == os.path.normcase(lib_path):
            App.closeDocument(d.Name)
    check(len(L.load_entries()) == 1, "entry kept after the file is closed")
    blk = L.resolve(L.load_entries()[0])
    check(blk is not None and B.is_block(blk) and blk.Document is not work,
          "resolve opens the file hidden and finds the block")
    check(App.ActiveDocument is work, "resolve keeps the active document")
    inst = B.make_instance(blk, work)
    work.recompute()
    check(inst.Block.Document is work and inst.Shape.Volume > 0,
          "instance from a palette entry (definition imported)")
    # title / category follow the definition
    blk.BlockCategory = "Embedded"
    L.sync_open_documents()
    check(L.load_entries()[0]["category"] == "Embedded", "category refreshed")
    check(L.remove(lib_path, lb_name) and not L.load_entries(), "remove entry")
    L.add(blk)
    App.closeDocument(blk.Document.Name)
    os.remove(lib_path)
    gone = L.prune()
    check(len(gone) == 1 and not L.load_entries(), "entry of a deleted file pruned")
    App.closeDocument(work.Name)
finally:
    App.ParamGet(L.PARAM_PATH).SetString(L.PARAM_KEY, saved_param)

print()
if failures:
    print("%d FAILURE(S)" % len(failures))
    sys.stdout.flush()
    sys.exit(1)
print("ALL CHECKS PASSED")
sys.stdout.flush()
