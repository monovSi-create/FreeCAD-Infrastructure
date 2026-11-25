# -*- coding: utf-8 -*-
# Smoke test: solids built on profiles (InfraSolids/)
#   - extrusion of a section along a profile (volume, position, jump, save/reopen)
#   - arrays along an alignment (plan only) and along a profile (with elevation)
#
# Run: freecadcmd.exe C:/FreeCAD_Mod/infrastructure/tests/smoke_solids.py

import json
import math
import os
import sys
import tempfile
import time

sys.path.insert(0, r"C:\FreeCAD_Mod\infrastructure")

import FreeCAD as App
import Part
from FreeCAD import Vector

from InfraAlignment.InfraAlignmentFeature import make_infra_alignment
from InfraProfile.ProfileFeature import make_profile
from InfraSolids.SolidFeatures import (
    make_profile_solid, make_path_array, section_from_shape, bim_properties)

failures = []


def check(cond, msg):
    if not cond:
        failures.append(msg)
        print("FAIL: " + msg)


def close(a, b, tol=1e-3):
    return abs(a - b) <= tol


doc = App.newDocument("SolidSmoke")
ax = make_infra_alignment("Ax", "Alignment")
ax.Points = [Vector(0, 0, 0), Vector(500, 0, 0)]
ax.StartStation = 1000.0
doc.recompute()
prof = make_profile(ax, "Prof")
prof.PVIPoints = [Vector(0, 10, 0), Vector(200, 14, 0), Vector(500, 14, 0)]
doc.recompute()

print("[1] extrusion along a profile")
sec = [(-4.0, 0.0), (4.0, 0.0), (4.0, 1.0), (-4.0, 1.0)]        # 8 x 1 m
t0 = time.time()
sol = make_profile_solid(prof, sec, step=10.0)
doc.recompute()
print("   built in %.2f s" % (time.time() - t0))
sh = sol.Shape
check(not sh.isNull() and sh.isValid() and len(sh.Solids) == 1, "one valid solid")
# volume ~ 8 x 1 x horizontal length 500 (vertical orientation: section area stays 8)
check(abs(sh.Volume - 8.0 * 500.0) < 8.0 * 500.0 * 0.01, "volume ~ 4000 m3 (%.1f)" % sh.Volume)
bb = sh.BoundBox
check(close(bb.XMin, 0.0, 0.01) and close(bb.XMax, 500.0, 0.01), "spans the axis length")
check(close(bb.YMin, -4.0, 0.01) and close(bb.YMax, 4.0, 0.01), "section width in plan")
check(close(bb.ZMin, 10.0, 0.01) and close(bb.ZMax, 15.0, 0.01), "follows the profile in elevation (z %s..%s)" % (bb.ZMin, bb.ZMax))
check(close(float(sol.Volume3D), sh.Volume, 1e-6), "Volume3D property")

print("[2] sectional properties")
sol.OffsetN = 2.0
sol.OffsetZ = -1.0
doc.recompute()
bb = sol.Shape.BoundBox
check(close(bb.YMax, 2.0, 0.01) and close(bb.YMin, -6.0, 0.01) and close(bb.ZMin, 9.0, 0.01), "offsets move the section (+n is to the right = -y)")
sol.OffsetN = 0.0
sol.OffsetZ = 0.0
sol.LimitRange = True
sol.FromStation = 1100.0
sol.ToStation = 1300.0
doc.recompute()
bb = sol.Shape.BoundBox
check(close(bb.XMin, 100.0, 0.01) and close(bb.XMax, 300.0, 0.01), "station range (abs 1100..1300) -> x 100..300: %s %s" % (bb.XMin, bb.XMax))
sol.LimitRange = False
doc.recompute()

print("[3] vertical jump splits the solid")
prof2 = make_profile(ax, "Jump")
prof2.PVIPoints = [Vector(0, 10, 0), Vector(250, 10, 0), Vector(250, 13, 0), Vector(500, 13, 0)]
doc.recompute()
sol2 = make_profile_solid(prof2, sec, step=10.0)
doc.recompute()
check(len(sol2.Shape.Solids) == 2, "two solids at a vertical jump (%d)" % len(sol2.Shape.Solids))
check(abs(sol2.Shape.Volume - 8.0 * 500.0) < 8.0 * 500.0 * 0.01, "total volume %.1f" % sol2.Shape.Volume)

print("[4] section from a shape placed at a station")
rect = Part.makePolygon([Vector(250, -3, 11), Vector(250, 3, 11), Vector(250, 3, 12.5), Vector(250, -3, 12.5), Vector(250, -3, 11)])
pts = section_from_shape(rect, prof2, 1000.0 + 100.0)
# at station 1100 the profile elevation is 10 -> dz = 1..2.5
check(len(pts) == 4, "4 vertices")
ns = sorted(p[0] for p in pts)
dz = sorted(p[1] for p in pts)
check(close(ns[0], -3.0) and close(ns[-1], 3.0), "n from the shape: %s" % ns)
check(close(dz[0], 1.0) and close(dz[-1], 2.5), "dz relative to the profile at that station: %s" % dz)

print("[5] arrays")
post = doc.addObject("Part::Feature", "Post")
post.Shape = Part.makeBox(0.4, 0.4, 2.0, Vector(-0.2, -0.2, 0))
arr = make_path_array(post, ax, 50.0, 1000.0, 1500.0)
doc.recompute()
check(int(arr.Count) == 11, "alignment array: 11 copies (%s)" % arr.Count)
zs = sorted(set(round(s.BoundBox.ZMin, 3) for s in arr.Shape.Solids))
check(zs == [0.0], "alignment array keeps the source elevation %s" % zs)
arr_p = make_path_array(post, prof, 50.0, 1000.0, 1500.0)
doc.recompute()
check(int(arr_p.Count) == 11, "profile array: 11 copies")
zs = sorted(round(s.BoundBox.ZMin, 2) for s in arr_p.Shape.Solids)
check(close(zs[0], 10.0, 0.01) and close(zs[-1], 14.0, 0.01), "profile array follows elevation %s" % zs)
# copy at station 1100 (x=100): z = 10 + 100*0.02 = 12
c = [s for s in arr_p.Shape.Solids if abs(s.BoundBox.Center.x - 100.0) < 0.5][0]
check(close(c.BoundBox.ZMin, 12.0, 0.01), "z at x=100 is 12 (%.3f)" % c.BoundBox.ZMin)
# a copy turns with a curved axis
ax2 = make_infra_alignment("Ax2", "Alignment")
ax2.Points = [Vector(0, 0, 0), Vector(100, 0, 0), Vector(100, 100, 0)]
ax2.CurveParams = json.dumps({"1": {"type": "Arc", "radius": 30.0}})
doc.recompute()
beam = doc.addObject("Part::Feature", "Beam")
beam.Shape = Part.makeBox(4.0, 1.0, 1.0, Vector(-2.0, -0.5, 0))
arr2 = make_path_array(beam, ax2, 10.0, 0.0, 160.0)
doc.recompute()
last = arr2.Shape.Solids[-1]
check(last.BoundBox.YLength > last.BoundBox.XLength, "copies at the end of the curve are turned to the path (north): %s x %s" % (last.BoundBox.XLength, last.BoundBox.YLength))
arr2.Rotate = False
doc.recompute()
last = arr2.Shape.Solids[-1]
check(close(last.BoundBox.XLength, 4.0, 1e-3), "Rotate off keeps the orientation")

print("[6] BIM properties and save / reopen")
sol.BIMProperties = json.dumps({"Material": "Asphalt", "Class": "Pavement"})
path = os.path.join(tempfile.gettempdir(), "solids_smoke.FCStd")
doc.saveAs(path)
names = (sol.Name, arr.Name)
App.closeDocument(doc.Name)
doc = App.openDocument(path)
s2, a2 = doc.getObject(names[0]), doc.getObject(names[1])
doc.recompute()
check(bim_properties(s2).get("Material") == "Asphalt", "BIM properties survive")
check(abs(s2.Shape.Volume - 4000.0) < 40.0 and int(a2.Count) == 11, "geometry recomputed after reopen")

print("")
if failures:
    print("%d FAILURE(S)" % len(failures))
    sys.stdout.flush()
    sys.exit(1)
print("ALL CHECKS PASSED")
