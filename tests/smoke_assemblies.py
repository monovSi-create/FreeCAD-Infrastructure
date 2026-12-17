# -*- coding: utf-8 -*-
# Smoke test: assemblies (InfraParts/Assemblies.py) on the noise-barrier
# footing example: a concrete strip from a section template, steel embedded
# plates and anchor bolts hung on the strip's template point, bolts cutting
# the concrete (by their shape or by prepared cutter sleeves), quantities by
# material; a construction made of two COPIES of the footing assembly placed
# left / right (independent parameters, cuts and hosts remapped), insertion
# offsets propagated through nested assemblies, a single point element with
# a rotation that stays in place, replacing a template / a block / a whole
# member keeping the insertion, copy from another document, save + reopen,
# deletion, dependency loops refused.
# Run: freecadcmd.exe C:/FreeCAD_Mod/infrastructure/tests/smoke_assemblies.py

import json
import os
import sys
import tempfile

sys.path.insert(0, r"C:\FreeCAD_Mod\infrastructure")

import FreeCAD as App
from FreeCAD import Vector

from InfraAlignment.InfraAlignmentFeature import make_infra_alignment
from InfraProfile.ProfileFeature import make_profile
from InfraSolids import SectionTemplate as ST
from InfraBlocks import Blocks as B
from InfraParts import Parts as P
from InfraParts import Assemblies as A

failures = []


def check(cond, msg):
    if not cond:
        failures.append(msg)
        print("FAIL: " + msg)


def close(a, b, tol=1e-6):
    return abs(a - b) <= tol * max(1.0, abs(b))


STRIP = {"params": {"b": 0.6, "h": 1.2},
         "steps": [{"point": "TL", "at": ["-b/2", 0]}, {"point": "TR", "at": ["b/2", 0]},
                   {"point": "BR", "from": "TR", "dz": "-h"},
                   {"point": "BL", "from": "TL", "dz": "-h"},
                   {"point": "TC", "at": [0, 0]},
                   {"shape": "Strip", "points": ["TL", "TR", "BR", "BL"]}]}


def setup(doc, tag=""):
    ax = make_infra_alignment("Ax" + tag, "Alignment")
    ax.Points = [Vector(0, 0, 0), Vector(200, 0, 0)]
    doc.recompute()
    prof = make_profile(ax, "P" + tag)
    prof.PVIPoints = [Vector(0, 10, 0), Vector(200, 10, 0)]
    doc.recompute()
    tpl = ST.make_template(doc, "Strip" + tag, STRIP, "Strip footing")
    # embedded plate 200 x 100 x 10 mm, insertion at the bottom centre
    vs = doc.addObject("App::VarSet", "PlatePrm" + tag)
    for n, v in (("Width", 200.0), ("Depth", 100.0), ("Thick", 10.0)):
        vs.addProperty("App::PropertyLength", n, "Plate")
        setattr(vs, n, v)
    body = doc.addObject("PartDesign::Body", "Plate" + tag)
    box = doc.addObject("PartDesign::AdditiveBox", "PlateBox" + tag)
    body.addObject(box)
    box.setExpression("Length", vs.Name + ".Width")
    box.setExpression("Width", vs.Name + ".Depth")
    box.setExpression("Height", vs.Name + ".Thick")
    # anchor bolt 50 x 50 x 500 (m), hanging from its top centre
    bolt = doc.addObject("Part::Box", "Bolt" + tag)
    bolt.Length, bolt.Width, bolt.Height = 0.05, 0.05, 0.5
    # cutter sleeve 100 x 100 x 500
    sleeve = doc.addObject("Part::Box", "Sleeve" + tag)
    sleeve.Length, sleeve.Width, sleeve.Height = 0.1, 0.1, 0.5
    doc.recompute()
    B.make_block(body, "Embedded plate", unit="mm", material="Steel-Generic",
                 insert=Vector(100, 50, 0))
    B.make_block(bolt, "Anchor bolt", unit="m", material="Steel-Generic",
                 insert=Vector(0.025, 0.025, 0.5))
    B.make_block(sleeve, "Bolt sleeve", unit="m", insert=Vector(0.05, 0.05, 0.5))
    return ax, prof, tpl, body, bolt, sleeve


def footing(doc, prof, tpl, body, bolt, sleeve, name="Footing"):
    F = A.make_assembly(doc, name, prof)
    strip = A.add_part(F, tpl, "Strip", "Concrete-Generic", from_station=20.0,
                       to_station=120.0, step=10.0)
    plates = A.add_elements(F, body, host=strip, name="Plates", anchor="TC",
                            spacing=20.0, from_station=30.0, to_station=110.0)
    bolts = A.add_elements(F, bolt, host=strip, name="Bolts", anchor="TC",
                           spacing=10.0, from_station=25.0, to_station=115.0)
    # the sleeves are modelled with the bolts in advance: Cutter role
    P.make_array(bolts, B.make_instance(sleeve, doc), role="Cutter", owns_source=True,
                 anchor="TC", spacing=10.0, from_station=25.0, to_station=115.0,
                 host=P.host_of(bolts))
    P.add_cut(strip, bolts, "Shape")
    return F, strip, plates, bolts


VB = 0.05 * 0.05 * 0.5
VS = 0.1 * 0.1 * 0.5
VP = 0.2 * 0.1 * 0.01
VC = 0.6 * 1.2 * 100

doc = App.newDocument("asm_main")
ax, prof, tpl, body, bolt, sleeve = setup(doc)

print("[1] footing assembly: concrete + steel, bolts cut the concrete")
F, strip, plates, bolts = footing(doc, prof, tpl, body, bolt, sleeve)
doc.recompute()
check(A.is_assembly(F) and len(F.Members) == 3, "three members")
check(plates.Features[0].Count == 5 and bolts.Features[0].Count == 10, "element counts")
check(close(strip.Volume, VC - 10 * VB, 1e-6), "concrete cut by the bolt shapes: %.6f" % strip.Volume)
check(close(bolts.Volume, 10 * VB, 1e-6), "bolts keep their volume (cutter sleeves not in it)")
check(close(plates.Volume, 5 * VP, 1e-6), "plates")
q = {r["material"]: r for r in json.loads(F.Quantities)}
check(set(q) == {"Concrete-Generic", "Steel-Generic"}, "materials %s" % list(q))
check(close(q["Steel-Generic"]["volume"], 10 * VB + 5 * VP, 1e-6) and q["Steel-Generic"]["bodies"] == 2,
      "steel quantities %s" % q["Steel-Generic"])
check(close(F.Mass, q["Concrete-Generic"]["mass"] + q["Steel-Generic"]["mass"], 1e-9), "total mass")
check(close(plates.Shape.BoundBox.ZMin, 10.0) and close(bolts.Features[0].Shape.BoundBox.ZMin, 9.5),
      "plates on top, bolts hang into the strip")

print("[2] cut by the prepared cutter sleeves instead")
P.add_cut(strip, bolts, "Cutters")
doc.recompute()
check(close(strip.Volume, VC - 10 * VS, 1e-6), "concrete cut by the sleeves: %.6f" % strip.Volume)
check(len(strip.CutBy) == 1, "one cut relation")
try:
    P.add_cut(bolts, strip)
    check(False, "loop not refused")
except ValueError:
    pass
try:
    P.add_cut(strip, strip)
    check(False, "self cut not refused")
except ValueError:
    pass

print("[3] member parameters: the strip is wider, elements on TC stay centred")
strip.b = 1.0
doc.recompute()
check(close(strip.Volume, 1.0 * 1.2 * 100 - 10 * VS, 1e-6), "wider strip")
check(ST.read_assembly(tpl)["params"]["b"] == 0.6, "template unchanged")
bolts.Features[0].Anchor = "TR"
bolts.Features[0].OffsetN = -0.1
bolts.Features[1].Anchor = "TR"
bolts.Features[1].OffsetN = -0.1
doc.recompute()
check(close(bolts.Features[0].Shape.BoundBox.Center.y, -0.4), "bolts follow TR: %s" % bolts.Features[0].Shape.BoundBox.Center)
strip.b = 0.6
doc.recompute()
check(close(bolts.Features[0].Shape.BoundBox.Center.y, -0.2), "and move back with b")
check(close(strip.Volume, VC - 10 * VS, 1e-6), "sleeves still inside: %.6f" % strip.Volume)

print("[4] construction of two COPIES left / right")
C = A.make_assembly(doc, "Barrier", prof)
L = A.copy_member(F, C)
R = A.copy_member(F, C)
A.set_member_offsets(L, -3.0, 0.0)
A.set_member_offsets(R, 3.0, -0.5)
doc.recompute()
check(len(C.Members) == 2 and A.parent_of(L) is C, "two copies in the construction")
ls = next(m for m in L.Members if m.Label.startswith("Strip"))
rs = next(m for m in R.Members if m.Label.startswith("Strip"))
lb = next(m for m in L.Members if m.Label.startswith("Bolts"))
check(ls is not strip and ls.Base is not strip.Base, "own objects")
check(lb.Features[0].Host is ls.Base, "host remapped to the copy's strip")
check(ls.CutBy == [lb], "cut remapped to the copy's bolts")
check(close(ls.Shape.BoundBox.Center.y, 3.0) and close(rs.Shape.BoundBox.Center.y, -3.0),
      "left (+y) / right (-y): %s %s" % (ls.Shape.BoundBox.Center, rs.Shape.BoundBox.Center))
check(close(rs.Shape.BoundBox.ZMax, 9.5), "right copy lowered")
check(close(lb.Features[0].Shape.BoundBox.Center.y, 3.0 - 0.2), "copied bolts follow the copy's TR")
check(close(ls.Volume, VC - 10 * VS, 1e-6), "copy cut by its own sleeves")
ls.h = 2.0
doc.recompute()
check(close(ls.Volume, 0.6 * 2.0 * 100 - 10 * VS, 1e-6) and close(strip.Volume, VC - 10 * VS, 1e-6)
      and close(rs.Volume, VC - 10 * VS, 1e-6), "copies are independent")
q = {r["material"]: r for r in json.loads(C.Quantities)}
check(q["Steel-Generic"]["bodies"] == 4 and q["Concrete-Generic"]["bodies"] == 2, "construction quantities")

print("[5] insertion of the construction moves everything")
C.InsertN = 1.0
doc.recompute()
check(close(ls.Shape.BoundBox.Center.y, 2.0) and close(rs.Shape.BoundBox.Center.y, -4.0),
      "nested insertion summed")
check(close(lb.Features[0].Shape.BoundBox.Center.y, 2.0 - 0.2), "hung elements follow their host")
C.InsertN = 0.0
doc.recompute()

print("[6] a single point element with a rotation stays in place")
post = A.add_elements(C, bolt, name="Post", stations=[50.0], offset_n=5.0, offset_z=1.0,
                      rot=P.FACING["Right"])
doc.recompute()
pb = post.Features[0].Shape.BoundBox
check(post.Features[0].Count == 1 and close(pb.XMin, 49.975), "one element at station 50")
check(close(pb.YLength, 0.5) and close(pb.ZLength, 0.05), "turned: %s" % pb)
n, z, s, rot = A.member_offsets(post)
check((n, z, rot) == (5.0, 1.0, P.FACING["Right"]), "offsets remembered")
A.set_member_offsets(post, 5.0, 1.0, 2.0, (90.0, 0.0, 0.0))
doc.recompute()
check(close(post.Features[0].Shape.BoundBox.Center.x, 52.0), "shift along")
ls.b = 0.9
doc.recompute()
check(close(post.Features[0].Shape.BoundBox.Center.x, 52.0), "unaffected by a member edit")

print("[7] replace a template / a block / a whole member")
asm2 = json.loads(json.dumps(STRIP))
asm2["params"]["b"] = 0.8
asm2["steps"] = [st for st in asm2["steps"] if st.get("point") != "TR"] + []
asm2["steps"].insert(1, {"point": "TR", "at": ["b/2", 0.1]})
tpl2 = ST.make_template(doc, "Strip2", asm2, "Strip v2")
dropped, lost = A.replace_template(rs, tpl2)
doc.recompute()
check(dropped == [] and lost == [], "replace template: %s %s" % (dropped, lost))
# b = 0.6 is an explicit override of this strip (set back in [3]): it
# stays; the new TR (raised 0.1) shows the new template, at the same place
check(close(rs.Shape.BoundBox.Center.y, -3.0) and close(rs.Shape.BoundBox.YLength, 0.6)
      and close(rs.Shape.BoundBox.ZMax, 9.6),
      "new template at the same insertion, override kept: %s" % rs.Shape.BoundBox)
lp = next(m for m in L.Members if m.Label.startswith("Plates"))
A.replace_block(lp, bolt)
doc.recompute()
check(close(lp.Features[0].Shape.BoundBox.ZLength, 0.5), "plates became bolts")
idx = list(C.Members).index(R)
r_name = R.Name
R2 = A.replace_member(C, R, F)
doc.recompute()
check(list(C.Members).index(R2) == idx and doc.getObject(r_name) is None, "replaced in place")
check(A.member_offsets(R2)[:2] == (3.0, -0.5), "insertion kept")
rs2 = next(m for m in R2.Members if m.Label.startswith("Strip"))
check(close(rs2.Shape.BoundBox.Center.y, -3.0) and close(rs2.Shape.BoundBox.ZMax, 9.5),
      "new member at the old place")

print("[8] copy from another document (library)")
lib = App.newDocument("asm_lib")
lax, lprof, ltpl, lbody, lbolt, lsleeve = setup(lib, "L")
LF, lstrip, _lp, _lb = footing(lib, lprof, ltpl, lbody, lbolt, lsleeve, "Lib footing")
lib.recompute()
X = A.copy_member(LF, C)
A.set_member_offsets(X, 8.0, 0.0)
doc.recompute()
xs = next(m for m in X.Members if m.Label.startswith("Strip"))
check(xs.Base.Profile is prof and xs.Base.Template.Document is doc, "path rebound, template imported")
check(all(f.Source.Block.Document is doc for m in X.Members for f in m.Features),
      "blocks imported")
check(close(xs.Volume, VC - 10 * VB, 1e-6), "library copy built: %.6f" % xs.Volume)
check(close(xs.Shape.BoundBox.Center.y, -8.0), "inserted")
App.closeDocument(lib.Name)
doc.recompute()
check(close(xs.Volume, VC - 10 * VB, 1e-6), "independent of the closed library")

print("[9] save + reopen")
path = os.path.join(tempfile.gettempdir(), "smoke_assemblies.FCStd")
names = (C.Name, ls.Name, L.Name)
f_name = F.Name
vol = C.Volume
doc.saveAs(path)
App.closeDocument(doc.Name)
doc = App.openDocument(path)
C, ls, L = (doc.getObject(n) for n in names)
doc.recompute()
check(A.is_assembly(C) and close(C.Volume, vol, 1e-6), "volume after reopen %.6f / %.6f" % (C.Volume, vol))
L.InsertN = -1.0
doc.recompute()
check(close(ls.Shape.BoundBox.Center.y, 1.0), "insertion works after reopen: %s" % ls.Shape.BoundBox.Center)

print("[10] delete")
owned = [o.Name for o in A.owned_objects(C)]
A.delete_assembly(C)
left = [n for n in owned if doc.getObject(n) is not None]
check(not left, "everything owned removed: %s" % left)
check(doc.getObject("Bolt") is not None and doc.getObject("Strip") is not None, "definitions stay")
F2 = doc.getObject(f_name)
check(F2 is not None and A.is_assembly(F2), "the original footing stays")
App.closeDocument(doc.Name)
try:
    os.remove(path)
except Exception:
    pass

print()
if failures:
    print("%d FAILURE(S)" % len(failures))
    sys.stdout.flush()
    sys.exit(1)
print("ALL CHECKS PASSED")
sys.stdout.flush()
