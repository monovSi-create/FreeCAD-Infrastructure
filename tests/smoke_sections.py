# -*- coding: utf-8 -*-
# smoke_sections.py - defined cross sections: the figure model (pure), the style,
# the cut of the 3D model at ANY station, the section object (boundaries,
# content, style), save + reopen.
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import FreeCAD as App
import Part
from FreeCAD import Vector

fails = []


def check(cond, msg):
    if not cond:
        fails.append(msg)
        print("FAIL: " + msg)


from CrossSection import SectionModel as M
from CrossSection import SectionStyle as SS

print("[1] figures")
f, a = M.add_figure([], "Polygon", [[0, 0], [4, 0], [4, 2], [0, 2]], "Slab")
check(a == 1 and len(f) == 1 and f[0]["closed"] and f[0]["fill"], "polygon added, closed and filled")
f, b = M.add_figure(f, "Rectangle", [[10, 0], [12, 3]])
check(b == 2 and f[1]["pts"] == [[10, 0], [12, 0], [12, 3], [10, 3]], "rectangle from two corners: %s" % f[1]["pts"])
f, c = M.add_figure(f, "Polyline", [[-5, 0], [-2, 1], [0, 1.5]])
check(c == 3 and not f[2]["closed"] and not f[2]["fill"], "polyline is open")
f2, bad = M.add_figure(f, "Polygon", [[0, 0], [1, 1]])
check(bad is None and len(f2) == 3, "a polygon of two points is refused")
text = M.dump_content(f)
check(M.parse_content(text) == f, "JSON round trip")
check(M.parse_content("not json") == [] and M.parse_content("[{\"kind\": \"x\"}]") == [], "bad content is dropped")
g = M.move_point(f, 2, 2, 14, 5)
check(g[1]["pts"] == [[10, 0], [14, 0], [14, 5], [10, 5]] and f[1]["pts"][2] == [12, 3], "moving a rectangle corner keeps a rectangle; the original is untouched")
g = M.move_point(f, 2, 0, 9, -1)
check(g[1]["pts"] == [[9, -1], [12, -1], [12, 3], [9, 3]], "corner 0")
g = M.move_point(f, 3, 1, -2, 4)
check(g[2]["pts"][1] == [-2, 4], "polyline vertex moved")
g = M.insert_point(f, 3, 1, -3, 0.5)
check(len(g[2]["pts"]) == 4 and g[2]["pts"][1] == [-3, 0.5], "vertex inserted")
g = M.delete_point(f, 3, 0)
check(len(g[2]["pts"]) == 2, "vertex deleted")
g = M.delete_point(g, 3, 0)
check(M.find(g, 3) is None, "a figure with too few points disappears")
g = M.delete_point(f, 2, 0)
check(len(M.find(g, 2)["pts"]) == 4, "rectangle vertices cannot be deleted")
check(M.bounds(f) == (-5, 0, 12, 3), "bounds: %s" % (M.bounds(f),))
check(M.figure_at(f, 2, 1, 0.1) == 1 and M.figure_at(f, 11, 1, 0.1) == 2, "figure under the cursor (inside)")
check(M.figure_at(f, 6, 1, 0.1) is None and M.figure_at(f, -3.5, 0.5, 0.1) == 3, "outline of a polyline within the tolerance")
check(M.nearest_vertex(f, 4.05, 2.02, 0.2, 0.2) == (1, 2) and M.nearest_vertex(f, 7, 7, 0.2, 0.2) is None, "nearest vertex")
check(M.section_points(f[0], 100.0)[0] == (0, -100.0), "extrusion outline is relative to the profile elevation")
check(len(M.delete_figure(f, 2)) == 2, "delete figure")
check(M.next_id(M.delete_figure(f, 3)) == 3, "ids keep counting")

print("[2] style maths")
st = SS.read_style(None)
check(st["LineStyle"] == "Dash" and st["HeadStyle"] == "Arrow", "defaults")
check(SS.plan_extent(st, 12, 8) == (12, 8), "plan extent by bounds")
st2 = dict(st, PlanExtent="Fixed", PlanLength=60.0)
check(SS.plan_extent(st2, 12, 8) == (30.0, 30.0), "fixed plan length is 60 m")
check(SS.profile_extent(st, 98, 112) == (98, 112), "profile extent by bounds")
check(SS.profile_extent(dict(st, ProfileExtent="Fixed", ProfileHeight=10.0), 98, 112) == (100.0, 110.0), "fixed profile height")
check(SS.label_text(st, "Sec 1", 1234.5) == "Sec 1  PK 12+34.50", "label: %s" % SS.label_text(st, "Sec 1", 1234.5))
check(SS.label_text(dict(st, LabelFormat="{bad"), "x", 150.0).startswith("PK"), "a broken template falls back")

print("[3] the document: cut at any station, section object")
from InfraAlignment.InfraAlignmentFeature import make_infra_alignment
from CrossSection import SectionTools as T

doc = App.newDocument("sec")
al = make_infra_alignment("A", "Alignment")
al.Points = [Vector(0, 0, 0), Vector(100, 0, 0)]
al.StartStation = 500.0
doc.recompute()
box = doc.addObject("Part::Feature", "Box")
box.Shape = Part.makeBox(20, 20, 6, Vector(40, -5, 98))      # x 40..60, y -5..15, z 98..104
doc.recompute()

for sta in (45.0, 33.3):
    lines = T.cut_polylines(al, sta, 0.0, 20, 20, 90, 110)
    if sta == 45.0:
        check(len(lines) >= 4, "the box is cut at an arbitrary station: %d edges" % len(lines))
        ns = [p[0] for l in lines for p in l]
        zs = [p[1] for l in lines for p in l]
        check(abs(min(ns) + 15.0) < 1e-6 and abs(max(ns) - 5.0) < 1e-6, "n runs -15..5 (right = -y): %.2f .. %.2f" % (min(ns), max(ns)))
        check(abs(min(zs) - 98.0) < 1e-6 and abs(max(zs) - 104.0) < 1e-6, "z 98..104")
    else:
        check(len(lines) == 0, "no cut where there is nothing (33.3)")

sec = T.make_section(al, 45.0)
check(sec.Station == 45.0 and sec.Label == "Section 1", "a defined section: %s %s" % (sec.Station, sec.Label))
check(abs(sec.WidthLeft - 20) < 1e-9 and abs(sec.ZMax - sec.ZMin - 16.0) < 1e-6, "suggested boundaries")
face = sec.Shape
bb = face.BoundBox
check(abs(bb.XLength) < 1e-6 and abs(bb.YLength - 40.0) < 1e-6, "the plane lies ACROSS the road (x=%.3f, y=%.3f)" % (bb.XLength, bb.YLength))
check(abs(bb.XMin - 45.0) < 1e-6, "at x = 45")
check(abs(T.axis_elevation(al, 10.0)) < 1e-9, "axis elevation without a profile")
sec.Content = M.dump_content(f)
sec.LineColor = (0.1, 0.2, 0.3)
sec.LabelFormat = "{name} !"
sec2 = T.make_section(al, 70.0)
check(sec2.Label == "Section 2", "unique labels")
check([o.Name for o in T.sections_of(al)] == [sec.Name, sec2.Name], "sections sorted by station")
check(T.clamp_station(al, 1000.0) == 100.0 and T.clamp_station(al, -5.0) == 0.0, "stations are clamped to the alignment")
sec.ZMin, sec.ZMax = 90.0, 110.0
lines = T.cut_polylines(al, 45.0, 0.0, sec.WidthLeft, sec.WidthRight, sec.ZMin, sec.ZMax)
check(len(lines) >= 4, "the same cut with the section boundaries")

print("[4] save and reopen; upgrade of an old section")
path = os.path.join(tempfile.gettempdir(), "smoke_sections.FCStd")
doc.saveAs(path)
App.closeDocument(doc.Name)
d2 = App.openDocument(path)
s2 = [o for o in d2.Objects if T.is_section(o)]
check(len(s2) == 2, "both sections reopened")
a_ = [o for o in s2 if o.Label == "Section 1"][0]
check(M.parse_content(a_.Content) == f, "the figures drawn in the section are remembered")
check(all(abs(c - e) < 0.01 for c, e in zip(a_.LineColor[:3], (0.1, 0.2, 0.3))) and a_.LabelFormat == "{name} !", "style survives: %s %s" % (a_.LineColor, a_.LabelFormat))
check(SS.read_style(a_)["LineStyle"] == "Dash", "enumeration survives")
# an old section: only HalfWidth / HalfHeight
old = d2.addObject("Part::FeaturePython", "Old")
from CrossSection.CrossSectionFeature import CrossSectionFeature
CrossSectionFeature(old)
check(hasattr(old, "WidthLeft") and abs(old.WidthLeft - 20.0) < 1e-9, "new sections carry the new properties")
App.closeDocument(d2.Name)

print("[5] only the visible model is cut; n is measured in the cutting plane")
from CrossSection import ModelObjects as MO
d3 = App.newDocument("secmodel")
hp = make_infra_alignment("H", "Alignment")          # a hairpin: two legs 10 m apart
hp.Points = [Vector(0, 0, 0), Vector(100, 0, 0), Vector(100, 10, 0), Vector(0, 10, 0)]
d3.recompute()
far = d3.addObject("Part::Feature", "Far")
far.Shape = Part.makeBox(10, 4, 3, Vector(45, 20, 0))    # nearer to the other leg
d3.recompute()
ns = [p[0] for l in T.cut_polylines(hp, 50.0, 0.0, 40, 40, -5, 10) for p in l]
check(ns and abs(min(ns) + 24.0) < 1e-6 and abs(max(ns) + 20.0) < 1e-6,
      "n of an object beside another leg: -24..-20, got %s" % (((min(ns), max(ns)) if ns else None),))
far.Visibility = False
check(T.cut_polylines(hp, 50.0, 0.0, 40, 40, -5, 10) == [], "a hidden object is not cut")
far.Visibility = True
grp = d3.addObject("App::Part", "Folder")
grp.addObject(far)
grp.Placement.Base = Vector(0, 0, 2)
d3.recompute()
zs = [p[1] for l in T.cut_polylines(hp, 50.0, 0.0, 40, 40, -5, 10) for p in l]
check(zs and abs(min(zs) - 2.0) < 1e-6 and abs(max(zs) - 5.0) < 1e-6, "the placement of an App::Part is applied")
grp.Visibility = False
check(not MO.is_model(far), "an object in a hidden App::Part is not model")
grp.Visibility = True
far.addProperty("App::PropertyString", "InfraBlockName")
check(not MO.is_model(far), "a block definition is not model")
body = d3.addObject("PartDesign::Body", "Body")
check(not any(MO.is_model(o) for o in body.Origin.OriginFeatures), "origin planes and axes are not model")
App.closeDocument(d3.Name)

print("[6] plan view range")
from Views import PlanModel as PM


def kinds(**kw):
    out = {}
    for it in PM.shape_items(shp, dict(PM.DEFAULTS, **kw)):
        out.setdefault(it["kind"], []).append(round(it["z"], 6))
    return dict((k, sorted(v)) for k, v in out.items())


low_ = Part.makeBox(10, 10, 2, Vector(0, 0, 0))       # 0..2, below the cut
mid_ = Part.makeBox(10, 10, 6, Vector(20, 0, 2))      # 2..8, crossed by z = 5
high_ = Part.makeBox(10, 10, 2, Vector(40, 0, 6))     # 6..8, above the cut
shp = Part.makeCompound([low_, mid_, high_])
check(kinds() == {"below": [2, 8, 8]}, "no cut plane: every top face, from above: %s" % kinds())
check(kinds(cut_on=True, cut=5.0) == {"below": [2], "cut": [5]}, "cut at 5: %s" % kinds(cut_on=True, cut=5.0))
check(kinds(cut_on=True, cut=5.0, depth=2.0) == {"cut": [5]}, "depth 2 hides the low box: %s" % kinds(cut_on=True, cut=5.0, depth=2.0))
ab = kinds(cut_on=True, cut=5.0, above=4.0)
check(ab.get("above") == [8, 8], "above 4 adds two dashed outlines: %s" % ab)
s_ = dict(PM.DEFAULTS, cut_on=True, cut=3.5, depth=1.0)
d4 = App.newDocument("planrange")
PM.save(d4, s_)
check(PM.load(d4) == s_, "the view range is stored in the document")
App.closeDocument(d4.Name)

# heavy shapes on the plan, and the MDI wrapper trap (Views/Mdi.py)
import io as _io
from Views import PlanModel as _PM
boxes = [Part.makeBox(1, 1, 1, Vector(2 * i, 0, 0)) for i in range(_PM.HEAVY_SOLIDS + 50)]
items = _PM.shape_items(Part.makeCompound(boxes), dict(_PM.DEFAULTS))
check(len(items) == len(boxes) and all(it["tris"] is None for it in items),
      "a shape of very many solids is drawn by one outline per solid")

root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
bad = []
for folder, dirs, files in os.walk(root):
    dirs[:] = [d for d in dirs if d not in (".claude", "tests", "stubs", ".git")]
    for name in files:
        if name.endswith(".py") and name != "Mdi.py":
            text = _io.open(os.path.join(folder, name), encoding="utf-8", errors="replace").read()
            for word in ("QMdiArea)", ".addSubWindow(", ".mdiArea()", ".subWindowList()",
                         ".activeSubWindow()"):
                if word in text:
                    bad.append("%s: %s" % (name, word))
check(not bad, "FreeCAD's MDI wrappers are taken only through Views/Mdi.py %s" % bad)

print("")
if fails:
    print("%d FAILURE(S)" % len(fails))
    sys.stdout.flush()
    sys.exit(1)
print("ALL CHECKS PASSED")
