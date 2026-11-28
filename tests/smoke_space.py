# -*- coding: utf-8 -*-
# Smoke test: development space of an alignment (InfraProfile/ProfileSpace.py)
# Run: freecadcmd.exe C:/FreeCAD_Mod/infrastructure/tests/smoke_space.py

import os
import sys
import tempfile

sys.path.insert(0, r"C:\FreeCAD_Mod\infrastructure")

import FreeCAD as App
import Part
from FreeCAD import Vector

from InfraAlignment.InfraAlignmentFeature import make_infra_alignment
from InfraProfile.ProfileFeature import make_profile
from InfraProfile.ProfileSpace import find_space, ensure_profile_space, intersections

failures = []


def check(cond, msg):
    if not cond:
        failures.append(msg)
        print("FAIL: " + msg)


doc = App.newDocument("SpaceSmoke")
ax = make_infra_alignment("Ax", "Alignment")
ax.Points = [Vector(0, 0, 0), Vector(200, 0, 0)]
doc.recompute()

print("[1] created with the alignment")
sp = find_space(ax)
check(sp is not None, "space exists right after creating the alignment")
check(ensure_profile_space(ax) is sp, "ensure is idempotent")
check(sp.Shape.Faces and abs(sp.Shape.BoundBox.XLength - 200.0) < 1e-6, "sheet follows the axis")
check(abs(sp.Shape.BoundBox.ZMax - 100.0) < 1e-6 and abs(sp.Shape.BoundBox.ZMin) < 1e-6, "sheet height ZMin..ZMax")
ax.Points = [Vector(0, 0, 0), Vector(300, 0, 0)]
doc.recompute()
check(abs(sp.Shape.BoundBox.XLength - 300.0) < 1e-6, "sheet follows a change of the axis")

print("[2] profiles belong to the space")
prof = make_profile(ax, "P")
check(prof.Space is sp, "profile linked to the space")

print("[3] intersections")
box = doc.addObject("Part::Feature", "Box")
box.Shape = Part.makeBox(20, 10, 5, Vector(100, -5, 10))      # straddles the axis
away = doc.addObject("Part::Feature", "Away")
away.Shape = Part.makeBox(20, 10, 5, Vector(100, 50, 10))     # far from it
doc.recompute()
res = intersections(sp)
check([r["object"] for r in res] == ["Box"], "only the object that cuts the sheet: %s" % [r["object"] for r in res])
pts = [p for line in res[0]["polylines"] for p in line]
check(min(p[0] for p in pts) > 99.5 and max(p[0] for p in pts) < 120.5, "s range 100..120")
check(min(p[1] for p in pts) > 9.5 and max(p[1] for p in pts) < 15.5, "z range 10..15")
sp.Objects = [away]
check(intersections(sp) == [], "explicit object list is respected")
sp.Objects = []

print("[4] old document without a space; save / reopen")
doc.removeObject(sp.Name)
check(find_space(ax) is None, "space removed")
sp2 = ensure_profile_space(ax)
doc.recompute()
check(sp2 is not None and find_space(ax) is sp2, "recreated on demand")
path = os.path.join(tempfile.gettempdir(), "space_smoke.FCStd")
doc.saveAs(path)
name = ax.Name
App.closeDocument(doc.Name)
d2 = App.openDocument(path)
d2.recompute()
a2 = d2.getObject(name)
s2 = find_space(a2)
check(s2 is not None and s2.Shape.Faces, "space survives save / reopen")

print("")
if failures:
    print("%d FAILURE(S)" % len(failures))
    sys.stdout.flush()
    sys.exit(1)
print("ALL CHECKS PASSED")
