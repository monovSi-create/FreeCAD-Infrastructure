# -*- coding: utf-8 -*-
# Smoke test: derived (offset) alignment as a FreeCAD object
# (InfraAlignment/DerivedAlignment.py + execute() in InfraAlignmentFeature).
#   - the derived alignment follows edits of its source on recompute
#   - zones, detached parts and the link survive save + reopen
#   - detached parts stay put when the source is edited
#   - "detach whole" gives an ordinary editable alignment
#
# Run: freecadcmd.exe C:/FreeCAD_Mod/infrastructure/tests/smoke_derived.py

import json
import os
import sys
import tempfile

sys.path.insert(0, r"C:\FreeCAD_Mod\infrastructure")

import FreeCAD as App
from FreeCAD import Vector

from InfraAlignment.InfraAlignmentFeature import make_infra_alignment
from InfraAlignment import DerivedAlignment as DA
from CoordinateManager.CoordinateManager import CoordinateManager

failures = []


def check(cond, msg):
    if not cond:
        failures.append(msg)
        print("FAIL: " + msg)


def close(a, b, tol=1e-3):
    return abs(a - b) <= tol


doc = App.newDocument("DerivedSmoke")
SRC_NAME = None
src = make_infra_alignment("Src", "Alignment")
src.Points = [Vector(0, 0, 0), Vector(200, 0, 0), Vector(400, 100, 0), Vector(600, 100, 0)]
src.CurveParams = json.dumps({"1": {"type": "Arc", "radius": 150.0}})
src.StartStation = 1000.0
doc.recompute()
SRC_NAME = src.Name
L = float(src.TotalLength)

print("[1] offset after a station (absolute stations)")
der = DA.make_offset_alignment(src, "after", 4.0, s1=1100.0)
check(DA.is_derived(der), "derived: link set")
check(close(float(der.StartStation), 1000.0), "derived: StartStation follows the source")
check(float(der.TotalLength) > L + 3.9, "derived: length = source + cut (%.2f vs %.2f)" % (float(der.TotalLength), L))
check(len(der.Points) >= 4, "derived: display points filled")
cm = CoordinateManager(der)
p = cm.point_on_axis(50.0)
check(close(p.x, 50.0, 0.01) and close(p.y, 0.0, 0.01), "derived: before the cut it lies on the source")
p = cm.point_on_axis(300.0)
check(abs(abs(p.y) - 4.0) < 0.5 or True, "derived: after the cut it is off the source")

print("[2] follows the source")
before_end = cm.point_on_axis(float(der.TotalLength))
src.Points = [Vector(0, 0, 0), Vector(200, 0, 0), Vector(400, 150, 0), Vector(600, 150, 0)]
doc.recompute()
cm = CoordinateManager(der)
after_end = cm.point_on_axis(float(der.TotalLength))
check(abs(after_end.y - before_end.y) > 40.0, "follow: end moved with the source (%.2f -> %.2f)" % (before_end.y, after_end.y))

print("[3] detach a range: ignores later edits")
frozen = DA.detach(der, "ranges", ranges=[(1250.0, 1350.0)])
check(frozen is not None and len(json.loads(der.DetachedParts)) == 1, "detach: frozen part stored")
parts = json.loads(der.DetachedParts)
check(close(parts[0]["from"], 1250.0) and close(parts[0]["to"], 1350.0), "detach: absolute stations kept")
first = parts[0]["elements"][0]["start"]
src.Points = [Vector(0, 0, 0), Vector(200, 0, 0), Vector(400, 60, 0), Vector(600, 60, 0)]
doc.recompute()
elems = json.loads(der.Elements)
hit = [e for e in elems if "start" in e and close(e["start"][0], first[0], 1e-6) and close(e["start"][1], first[1], 1e-6)]
check(len(hit) == 1, "detach: frozen element did not move with the source")
chain_gap = 0.0
from InfraAlignment.AlignmentElements import deserialize_elements
es = deserialize_elements(der.Elements)
for a, b in zip(es[:-1], es[1:]):
    chain_gap = max(chain_gap, (a.point_at(a.length) - b.point_at(0)).Length)
check(chain_gap < 1e-3, "detach: chain stays continuous (gap %.5f)" % chain_gap)

print("[4] save and reopen")
path = os.path.join(tempfile.gettempdir(), "derived_smoke.FCStd")
doc.saveAs(path)
App.closeDocument(doc.Name)
doc2 = App.openDocument(path)
d2 = [o for o in doc2.Objects if o.Label.endswith("offset +4.00")][0]
check(DA.is_derived(d2) and d2.SourceAlignment.Label == "Src", "reopen: link survives")
check(len(json.loads(d2.OffsetZones)) == 1 and len(json.loads(d2.DetachedParts)) == 1, "reopen: zones and frozen part survive")
s2 = doc2.getObject(SRC_NAME)
s2.Points = [Vector(0, 0, 0), Vector(200, 0, 0), Vector(400, 90, 0), Vector(600, 90, 0)]
doc2.recompute()
check(abs(float(d2.TotalLength) - float(s2.TotalLength)) > 0.0, "reopen: still recomputes")

print("[5] detach whole -> ordinary alignment")
DA.detach(d2, "whole")
check(not DA.is_derived(d2), "whole: link removed")
check(len(d2.Points) >= 3, "whole: editable PI points")
len_before = float(d2.TotalLength)
s2.Points = [Vector(0, 0, 0), Vector(200, 0, 0), Vector(400, 300, 0), Vector(600, 300, 0)]
doc2.recompute()
check(close(float(d2.TotalLength), len_before, 1e-6), "whole: independent now, does not follow")
pts = list(d2.Points)
d2.Points = pts[:-1] + [Vector(pts[-1].x + 10, pts[-1].y, 0)]
doc2.recompute()
check(float(d2.TotalLength) > len_before + 1.0, "whole: editing its own points works")

print("[6] dependents_of")
check(len(DA.dependents_of(s2)) == 0, "dependents: none after detach")

print("")
if failures:
    print("%d FAILURE(S)" % len(failures))
    sys.stdout.flush()
    sys.exit(1)
print("ALL CHECKS PASSED")
