# -*- coding: utf-8 -*-
# Smoke test: linear parts (InfraParts/Parts.py) - a part from a section
# template along a profile, template parameters mirrored on the part
# (override = this part only), elements along the path from blocks: Cut
# (anchor holes), Fuse (embedded plates), Separate, Cutter, anchors on
# template points that follow the parameters, insertion offsets and
# rotations, stations list, Fast detail, block parameters of the elements,
# sloped profile (copies stay upright), save + reopen, deletion.
# Run: freecadcmd.exe C:/FreeCAD_Mod/infrastructure/tests/smoke_parts.py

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

failures = []


def check(cond, msg):
    if not cond:
        failures.append(msg)
        print("FAIL: " + msg)


def close(a, b, tol=1e-6):
    return abs(a - b) <= tol * max(1.0, abs(b))


doc = App.newDocument("parts_main")
ax = make_infra_alignment("Ax", "Alignment")
ax.Points = [Vector(0, 0, 0), Vector(200, 0, 0)]
doc.recompute()
prof = make_profile(ax, "P")
prof.PVIPoints = [Vector(0, 10, 0), Vector(200, 10, 0)]
doc.recompute()

# strip foundation: width b, height h, top at the profile
asm = {"params": {"b": {"value": 0.6, "min": 0.3, "max": 2.0}, "h": 1.2},
       "steps": [{"point": "TL", "at": ["-b/2", 0]}, {"point": "TR", "at": ["b/2", 0]},
                 {"point": "BR", "from": "TR", "dz": "-h"},
                 {"point": "BL", "from": "TL", "dz": "-h"},
                 {"point": "TC", "at": [0, 0]},
                 {"shape": "Strip", "points": ["TL", "TR", "BR", "BL"], "fill": "Concrete"}]}
tpl = ST.make_template(doc, "Strip", asm, "Strip footing")

print("[1] part from a template, parameters mirrored")
part = P.make_template_part(prof, tpl, name="Footing", material="Concrete-Generic",
                            step=10.0, from_station=20.0, to_station=120.0)
doc.recompute()
check(P.is_part(part) and part.OwnsBase, "part made")
check(close(part.Volume, 0.6 * 1.2 * 100, 1e-4), "base volume %.4f" % part.Volume)
check(close(part.Density, 2400.0, 1e-3) and close(part.Mass, part.Volume * 2400.0, 1e-3), "mass")
check({"b", "h"} <= set(part.PropertiesList), "mirrors %s" % P.param_map(part))
check(close(part.b, 0.6) and close(part.h, 1.2), "mirror values")
check(P.part_range(part) == (20.0, 120.0), "range %s" % (P.part_range(part),))
check(set(P.anchor_points(part.Base)) >= {"TL", "TR", "TC"}, "anchor points")

print("[2] override on the part, the template stays")
part.h = 1.5
doc.recompute()
check(close(part.Volume, 0.6 * 1.5 * 100, 1e-4), "overridden height %.4f" % part.Volume)
check(ST.read_assembly(tpl)["params"]["h"] == 1.2, "template unchanged")
check(P.base_overrides(part) == {"h": 1.5}, "override stored on the base")
P.reset_params(part)
doc.recompute()
check(close(part.h, 1.2) and close(part.Volume, 72.0, 1e-4), "reset")

print("[3] Cut: anchor holes hanging from the top centre")
bolt = doc.addObject("Part::Box", "Bolt")
bolt.Length, bolt.Width, bolt.Height = 0.05, 0.05, 0.5
doc.recompute()
B.make_block(bolt, "Anchor hole", unit="m", insert=Vector(0.025, 0.025, 0.5))
hole = B.make_instance(bolt, doc)
holes = P.make_array(part, hole, role="Cut", spacing=10.0, from_station=25.0,
                     to_station=115.0, anchor="TC", owns_source=True)
doc.recompute()
check(holes.Count == 10, "10 holes: %d" % holes.Count)
vh = 0.05 * 0.05 * 0.5
check(close(part.Volume, 72.0 - 10 * vh, 1e-6), "holes cut: %.6f" % part.Volume)
bb = holes.Shape.BoundBox
check(close(bb.ZMax, 10.0) and close(bb.ZMin, 9.5), "holes hang from the top: %s" % bb)
check(close(bb.XMin, 25.0 - 0.025) and close(bb.XMax, 115.0 + 0.025), "stations")
check(len(part.Shape.Solids) == 1, "still one solid")

print("[4] Fuse: embedded plates from a Body + VarSet block (mm)")
vs = doc.addObject("App::VarSet", "PlatePrm")
for n, v in (("Width", 200.0), ("Depth", 100.0), ("Thick", 10.0)):
    vs.addProperty("App::PropertyLength", n, "Plate")
    setattr(vs, n, v)
body = doc.addObject("PartDesign::Body", "Plate")
pbox = doc.addObject("PartDesign::AdditiveBox", "PlateBox")
body.addObject(pbox)
pbox.setExpression("Length", "PlatePrm.Width")
pbox.setExpression("Width", "PlatePrm.Depth")
pbox.setExpression("Height", "PlatePrm.Thick")
doc.recompute()
B.make_block(body, "Embedded plate", unit="mm", insert=Vector(100, 50, 0))
pinst = B.make_instance(body, doc)
plates = P.make_array(part, pinst, role="Fuse", spacing=20.0, from_station=30.0,
                      to_station=110.0, anchor="TC", owns_source=True)
doc.recompute()
vp = 0.2 * 0.1 * 0.01
check(plates.Count == 5, "5 plates")
check(close(part.Volume, 72.0 - 10 * vh + 5 * vp, 1e-6), "plates fused: %.6f" % part.Volume)
check(len(part.Shape.Solids) == 1, "fused into one solid")
check(close(plates.Shape.BoundBox.ZMin, 10.0), "plates on the top")

print("[5] block parameters of the elements")
B.set_override(pinst, "Thick", 20.0)
doc.recompute()
check(close(part.Volume, 72.0 - 10 * vh + 5 * 2 * vp, 1e-6), "thicker plates: %.6f" % part.Volume)
check(close(float(vs.Thick), 10.0), "plate definition unchanged")

print("[6] anchors follow the template parameters; offsets; Separate")
marks = P.make_array(part, B.make_instance(bolt, doc), role="Separate",
                     stations=[50.0, 70.5], anchor="TR", offset_n=0.1, owns_source=True)
doc.recompute()
pls, missing = P.array_placements(marks)
check(len(pls) == 2 and missing == 0, "two marks by stations")
check(close(pls[0].Base.y, -(0.3 + 0.1)) and close(pls[1].Base.x, 70.5), "at TR + 0.1: %s" % pls[0].Base)
check(len(part.Shape.Solids) == 3, "separate solids kept: %d" % len(part.Shape.Solids))
part.b = 1.0
doc.recompute()
pls, _m = P.array_placements(marks)
check(close(pls[0].Base.y, -(0.5 + 0.1)), "anchor followed b: %s" % pls[0].Base)
check(ST.read_assembly(tpl)["params"]["b"]["value"] == 0.6, "template unchanged")
check(close(part.b, 1.0), "mirror")
check(P.parse_stations("10; 25,5  40") == [10.0, 25.5, 40.0], "parse stations")

print("[7] rotation presets")
marks.RotZ, marks.RotY, marks.RotX = P.FACING["Right"]
doc.recompute()
bb = marks.Shape.Solids[0].BoundBox
check(close(bb.YLength, 0.5) and close(bb.ZLength, 0.05), "block Z points right: %s" % bb)
# the bolt hangs below its insertion point (-Z), so with Z to the right
# its body lies to the LEFT of the anchor (y from -0.6 to -0.1)
check(close(bb.YMin, -0.6) and close(bb.YMax, -0.1), "body opposite to Z: %s" % bb)

print("[8] Cutter is not in the part, Fast detail")
v_before = part.Volume
cutter = P.make_array(part, B.make_instance(bolt, doc), role="Cutter", spacing=50.0,
                      anchor="TC", owns_source=True)
doc.recompute()
check(close(part.Volume, v_before, 1e-9), "cutter does not change the part")
check(len(P.cutter_shapes(part)) == cutter.Count > 0, "cutter shapes for the assembly")
part.Detail = "Fast"
doc.recompute()
check(part.Volume > v_before, "fast: no cuts")
part.Detail = "Full"
doc.recompute()

print("[9] sloped profile: copies stay upright, Normal tilts")
prof2 = make_profile(ax, "P2")
prof2.PVIPoints = [Vector(0, 10, 0), Vector(200, 30, 0)]
doc.recompute()
part2 = P.make_template_part(prof2, tpl, name="Sloped")
arr = P.make_array(part2, B.make_instance(bolt, doc), spacing=50.0, anchor="TC",
                   owns_source=True)
doc.recompute()
pl = P.array_placements(arr)[0][0]
z = pl.Rotation.multVec(Vector(0, 0, 1))
check(close(z.z, 1.0), "vertical copy: %s" % z)
x = pl.Rotation.multVec(Vector(1, 0, 0))
check(abs(x.z) < 1e-9 and close(x.x, 1.0), "local X horizontal: %s" % x)
arr.Orientation = "Normal"
doc.recompute()
pl = P.array_placements(arr)[0][1]      # station 50 (the end grade is averaged)
check(pl.Rotation.multVec(Vector(1, 0, 0)).z > 0.09, "Normal: tilted with the grade")

print("[10] save + reopen")
path = os.path.join(tempfile.gettempdir(), "smoke_parts.FCStd")
pn, vol = part.Name, part.Volume
doc.saveAs(path)
App.closeDocument(doc.Name)
doc = App.openDocument(path)
part = doc.getObject(pn)
check(P.is_part(part) and len(part.Features) == 4, "part restored")
doc.recompute()
check(close(part.Volume, vol, 1e-6), "same volume after reopen: %.6f / %.6f" % (part.Volume, vol))
part.b = 0.8
doc.recompute()
check(close(P.base_overrides(part)["b"], 0.8), "mirrors work after reopen")

print("[11] delete")
owned = [part.Base.Name] + [f.Name for f in part.Features] + \
    [f.Source.Name for f in part.Features]
P.delete_part(part)
check(doc.getObject(pn) is None and all(doc.getObject(n) is None for n in owned),
      "part, base, arrays and their sources removed")
check(doc.getObject("Bolt") is not None, "block definitions stay")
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
