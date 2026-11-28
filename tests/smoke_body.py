# -*- coding: utf-8 -*-
# smoke_body.py - bodies (App::Part assemblies): contact of the axis with the
# figures, Solid / Shell / Surface, horizontal and parallel profiles, ranges,
# a curved alignment, overlay data, isolation bookkeeping, save + reopen.
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import FreeCAD as App
from FreeCAD import Vector

fails = []


def check(cond, msg):
    if not cond:
        fails.append(msg)
        print("FAIL: " + msg)


def near(a, b, tol):
    return abs(a - b) <= tol


from InfraSolids import Body as B
from CrossSection import SectionModel as M
from CrossSection import SectionTools as T
from InfraAlignment.InfraAlignmentFeature import make_infra_alignment

print("[1] contact and kind (pure)")
rect = {"id": 1, "name": "R", "kind": "Rectangle", "closed": True, "fill": True,
        "pts": [[2, 0], [6, 0], [6, 2], [2, 2]]}
line = {"id": 2, "name": "L", "kind": "Polyline", "closed": False, "fill": False,
        "pts": [[-3, 1], [3, 4]]}
ring = {"id": 3, "name": "Ring", "kind": "Polygon", "closed": True, "fill": False,
        "pts": [[-1, 0], [1, 0], [0, 3]]}
check(B.figure_kind(rect) == "Solid" and B.figure_kind(line) == "Surface"
      and B.figure_kind(ring) == "Shell", "kinds")
check(B.touch_range(rect, 4.0) == (0.0, 2.0), "crosses a rectangle: %s" % (B.touch_range(rect, 4.0),))
check(B.touch_range(rect, 2.0) == (0.0, 2.0) and B.touch_range(rect, 6.0) == (0.0, 2.0), "touches the side")
check(B.touch_range(rect, 6.5) is None and B.touch_range(rect, 1.0) is None, "misses")
check(near(B.touch_range(line, 0.0)[0], 2.5, 1e-9), "an open line is crossed once")
check(B.touch_range(ring, 0.0) == (0.0, 3.0), "a vertex on the axis")
rep = B.analyze([rect, line, ring], 4.0)
check([r["ok"] for r in rep] == [True, False, False], "analyze: %s" % [r["ok"] for r in rep])
check("does not cross" in rep[1]["reason"], "reason text")

print("[2] body on a straight alignment")
doc = App.newDocument("body")
al = make_infra_alignment("A", "Alignment")
al.Points = [Vector(0, 0, 0), Vector(200, 0, 0)]
al.StartStation = 1000.0
doc.recompute()
sec = T.make_section(al, 100.0)
figs = []
figs, _ = M.add_figure(figs, "Rectangle", [[2, 3], [6, 5]], "Wall")       # n 2..6
figs, _ = M.add_figure(figs, "Polyline", [[-3, 1], [8, 4]], "Cable")      # open
figs, _ = M.add_figure(figs, "Polygon", [[3, 0], [5, 0], [4, 2]], "Tube")
figs[2]["fill"] = False
figs, _ = M.add_figure(figs, "Rectangle", [[-9, 0], [-7, 1]], "Far")
sec.Content = M.dump_content(figs)
doc.recompute()
ids = [f["id"] for f in figs]
part, rep = B.begin_body(al, sec, ids, 4.0)
check(B.is_body(part) and part.TypeId == "App::Part", "a Part with the body data")
check([r["ok"] for r in rep] == [True, True, True, False], "far figure reported: %s" % [r["ok"] for r in rep])
info = B.body_info(part)
axis = doc.getObject(info["axis"])
check(axis in part.Group and abs(float(axis.TotalLength) - 200.0) < 1e-6, "axis inside the part, length")
p0 = axis.Shape.Vertexes[0].Point
check(near(p0.y, -4.0, 1e-6), "offset +4 is to the RIGHT (y=-4 when going east): %.3f" % p0.y)
res = B.build_body(part)
kinds = sorted(o.BodyKind for o in res["objects"])
check(kinds == ["Shell", "Solid", "Surface"], "one result per figure: %s %s" % (kinds, res["skipped"]))
wall = [o for o in res["objects"] if o.Label == "Wall"][0]
check(near(abs(wall.Shape.Volume), 4 * 2 * 200, 1.0), "wall volume %.1f" % abs(wall.Shape.Volume))
bb = wall.Shape.BoundBox
check(near(bb.ZMin, 3.0, 1e-6) and near(bb.ZMax, 5.0, 1e-6), "wall stays at its elevation %.2f..%.2f" % (bb.ZMin, bb.ZMax))
check(near(bb.YMin, -6.0, 1e-6) and near(bb.YMax, -2.0, 1e-6), "lateral position y %.2f..%.2f" % (bb.YMin, bb.YMax))
tube = [o for o in res["objects"] if o.Label == "Tube"][0]
check(tube.BodyKind == "Shell" and len(tube.Shape.Solids) == 0 and tube.Shape.Area > 1.0, "shell: faces only")
cab = [o for o in res["objects"] if o.Label == "Cable"][0]
check(cab.BodyKind == "Surface" and len(cab.Shape.Faces) > 0, "surface")
check(all(o in part.Group for o in res["objects"]), "results are inside the part")
check(len(res["skipped"]) == 1 and res["skipped"][0]["name"] == "Far", "skipped list: %s" % res["skipped"])
profs = [o for o in part.Group if B._proxy_type(o) == "ProfileFeature"]
check(len(profs) == 3, "parallel: a profile per figure (%d)" % len(profs))

print("[3] user profile, parallel copy, non-parallel check")
from InfraProfile.ProfileFeature import make_profile
up = make_profile(axis, "UP")
B.adopt(part)
up.PVIPoints = [Vector(0, 4, 0), Vector(200, 4, 0)]
doc.recompute()
res = B.build_body(part, profile=up, parallel=True)
check(len(res["objects"]) == 3, "parallel with a profile: %d" % len(res["objects"]))
wall = [o for o in res["objects"] if o.Label == "Wall"][0]
check(near(wall.Shape.BoundBox.ZMin, 3.0, 1e-6), "copies are moved to touch, geometry unchanged")
res = B.build_body(part, profile=up, parallel=False)
names = sorted(o.Label for o in res["objects"])
check(names == ["Wall"], "z=4 touches the wall (3..5) only: %s" % names)
check(any("does not touch" in s["reason"] for s in res["skipped"]), "the tube is reported")

print("[4] ranges split into independent objects")
res = B.build_body(part, ranges=[(1020.0, 1060.0), (1100.0, 1140.0)])
check(len(res["objects"]) == 6, "2 ranges x 3 figures: %d" % len(res["objects"]))
w = [o for o in res["objects"] if o.Label.startswith("Wall")]
check(len(w) == 2 and all(near(abs(o.Shape.Volume), 8 * 40, 1.0) for o in w), "each 40 m long")
res = B.build_body(part, ranges=[(5000.0, 5100.0)])
check(len(res["objects"]) == 0 and len(res["skipped"]) >= 3, "a range outside the axis gives nothing and says so")

print("[5] overlay data and isolation")
B.build_body(part)
ov = B.overlay_data(part)
check(len(ov["contours"]) == 3 and near(ov["contours"][0]["s"], 100.0, 1e-3), "contours at the section station")
pm = make_profile(al, "Main")
pm.PVIPoints = [Vector(0, 10, 0), Vector(200, 20, 0)]
doc.recompute()
ov = B.overlay_data(part)
pr = [p for p in ov["projected"] if p["name"] == pm.Label]
check(pr and near(pr[0]["pts"][0][1], 10.0, 1e-6) and near(pr[0]["pts"][-1][1], 20.0, 1e-6), "main profile projected onto the axis")
check(B.opened_body(doc) is None and B.close_body(doc) is False, "isolation needs a GUI, nothing open")

print("[6] curved alignment: the axis is offset along the curve")
al2 = make_infra_alignment("C", "Alignment")
al2.Points = [Vector(0, 0, 0), Vector(100, 0, 0), Vector(100, 100, 0)]
al2.CurveParams = json.dumps({"1": {"type": "Arc", "radius": 40.0}})
doc.recompute()
s2 = T.make_section(al2, 60.0)
f2, _ = M.add_figure([], "Rectangle", [[3, 0], [5, 1]], "Curb")
s2.Content = M.dump_content(f2)
part2, rep2 = B.begin_body(al2, s2, [f2[0]["id"]], 4.0)
res2 = B.build_body(part2)
check(len(res2["objects"]) == 1 and abs(res2["objects"][0].Shape.Volume) > 10.0, "solid along a curved axis")

print("[7] save + reopen")
path = os.path.join(tempfile.gettempdir(), "smoke_body.FCStd")
doc.saveAs(path)
App.closeDocument(doc.Name)
d2 = App.openDocument(path)
bs = B.bodies(d2)
check(len(bs) == 2, "bodies survive: %d" % len(bs))
inf = B.body_info(bs[0])
check(inf["offset"] == 4.0 and bs[0].Group, "data and members kept")
r = B.build_body(bs[0])
check(len(r["objects"]) == 3, "a reopened body can be rebuilt: %d" % len(r["objects"]))

if fails:
    print("FAILURES: %d" % len(fails))
    sys.stdout.flush()
    sys.exit(1)
print("ALL CHECKS PASSED")
