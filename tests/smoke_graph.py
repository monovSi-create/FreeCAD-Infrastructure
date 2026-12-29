# -*- coding: utf-8 -*-
# Node graph templates (InfraSolids/Graph.py, GraphEdit.py): evaluation, custom
# nodes with repeat and carry, editing operations, library, conversion of rule
# templates, and a solid built from a graph template.
import copy
import json
import math
import os
import shutil
import sys
import tempfile

sys.path.insert(0, r"C:\FreeCAD_Mod\infrastructure")

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import FreeCAD as App

from InfraSolids import Assembly as AS
from InfraSolids import Graph as G
from InfraSolids import GraphEdit as GE
from InfraSolids import TemplateEdit as TE

failures = []


def check(cond, msg):
    if not cond:
        failures.append(msg)
        print("  FAIL: " + msg)


def close(a, b, tol=1e-6):
    return abs(a - b) <= tol


def pt(r, name, n, z):
    p = r["points"].get(name)
    check(p is not None and close(p[0], n) and close(p[1], z),
          "point %s = %s, expected (%s, %s)" % (name, p, n, z))


def area(sh):
    return abs(AS.polygon_area(sh["points"]))


print("[1] nodes, wires, expressions")
a = GE.new_template()
a["params"] = {"w": 2.0}
a, p0 = GE.add_node(a, None, "point", fields={"name": "A"})
a, p1 = GE.add_node(a, None, "point", values={"dn": "w"}, fields={"name": "B"})
a = GE.connect(a, None, p0, "p", p1, "from")
a, m = GE.add_node(a, None, "math", fields={"expr": "a * 2"})
a, pw = GE.add_node(a, None, "param")
a = GE.connect(a, None, pw, "v", m, "a")
a, p2 = GE.add_node(a, None, "point", values={"dn": 0.0}, fields={"name": "C"})
a = GE.connect(a, None, p1, "p", p2, "from")
a = GE.connect(a, None, m, "v", p2, "dz")
a, sh = GE.add_node(a, None, "shape", fields={"fill": "Concrete"})
for k, p in enumerate((p0, p1, p2)):
    a = GE.connect(a, None, p, "p", sh, "p%d" % (k + 1))
r = AS.evaluate(a, {"s": 0.0, "grade": 0.0, "z": 0.0})
check(not r["errors"], "no errors: %s" % r["errors"])
pt(r, "B", 2, 0)
pt(r, "C", 2, 4)
check(len(r["shapes"]) == 1 and close(area(r["shapes"][0]), 4.0), "triangle area 4")
check(r["shapes"][0]["point_names"] == ["A", "B", "C"], "contour knows its points")
check(r["links"].get("B") == "A" and r["sources"]["B"]["node"] == p1, "links and sources")
pt(AS.evaluate(a, {}, {"w": 3.0}), "C", 3, 6)

print("[2] type and loop checks, broken inputs")
for args, what in (((pw, "v", p1, "from"), "number into a point"),
                   ((p2, "p", p0, "from"), "a loop")):
    try:
        GE.connect(a, None, *args)
        check(False, what + " is refused")
    except GE.EditError:
        pass
bad = GE.set_value(a, None, p1, "dn", "nothing + 1")
r = AS.evaluate(bad, {})
check(len(r["errors"]) == 1 and "nothing" in r["errors"][0], "one root error: %s" % r["errors"])
check("A" in r["points"] and "B" not in r["points"] and not r["shapes"],
      "what depends on the error is skipped")
check(p1 in r["node_errors"], "the failing node is named")

print("[3] example wall: custom node repeated with carry")
w = GE.example_mse_wall()
r = AS.evaluate(w, {"s": 0.0, "grade": 0.0, "z": 0.0})
check(not r["errors"], "no errors: %s" % r["errors"])
names = [s["name"] for s in r["shapes"]]
check(sorted(n for n in names if n.startswith("Backfill")) ==
      ["Backfill%d" % k for k in range(1, 6)], "five layers %s" % names)
check(sorted(n for n in names if n.startswith("Drain")) == ["Drain1", "Drain2", "Drain3"],
      "drain only in the three lower layers")
pt(r, "Next1", 0.1, 0.6)
pt(r, "Next5", 0.5, 3.0)
by = {s["name"]: s for s in r["shapes"]}
check(close(area(by["Backfill1"]), (4.0 - 0.5) * 0.6), "layer with a drain")
check(close(area(by["Backfill5"]), 4.0 * 0.6), "layer without a drain")
check(close(area(by["Drain2"]), 0.5 * 0.6), "drain area")
check(by["Grid4"]["kind"] == "Surface" and len(by["Grid4"]["points"]) == 2, "geogrid surface")
r8 = AS.evaluate(w, {}, {"layers": 8, "drain_layers": 0})
check(len([s for s in r8["shapes"] if s["name"].startswith("Backfill")]) == 8
      and not [s for s in r8["shapes"] if s["name"].startswith("Drain")], "overrides")
check(not AS.check_result(r), "shapes are valid")
r1 = AS.evaluate(w, {}, {"layers": 1})
check("Backfill" in [s["name"] for s in r1["shapes"]], "a single pass keeps the name")
check(AS.evaluate(w, {}, {"layers": 0})["shapes"] == [], "zero passes")

print("[4] editing: group, ports, carry, delete")
b = GE.new_template()
b, q0 = GE.add_node(b, None, "point", fields={"name": "O"})
b, q1 = GE.add_node(b, None, "point", values={"dz": 1.0}, fields={"name": "U"})
b = GE.connect(b, None, q0, "p", q1, "from")
b, q2 = GE.add_node(b, None, "point", values={"dn": 1.0}, fields={"name": "V"})
b = GE.connect(b, None, q1, "p", q2, "from")
b, host = GE.make_group(b, None, [q1], "Step")
g = b["groups"]["G1"]
check([i["name"] for i in g["inputs"]] == ["O"] and [o["name"] for o in g["outputs"]] == ["U"],
      "crossing wires became ports")
pt(AS.evaluate(b, {}), "V", 1, 1)
b = GE.set_value(b, None, host, "count", 3)
b = GE.set_carry(b, None, host, "O", "U")
r = AS.evaluate(b, {})
pt(r, "U3", 0, 3)
pt(r, "V", 1, 3)
try:
    GE.set_carry(b, None, host, "count", "U")
    GE.set_carry(b, None, host, "O", "nothing")
    check(False, "bad carry refused")
except GE.EditError:
    pass
b = GE.add_port(b, "G1", "inputs", "rise", G.NUM)
inner = [n for n in b["groups"]["G1"]["nodes"] if n["type"] == "point"][0]
gin = [n for n in b["groups"]["G1"]["nodes"] if n["type"] == "group_in"][0]
b = GE.connect(b, "G1", gin["id"], "rise", inner["id"], "dz")
b = GE.set_value(b, None, host, "rise", 0.5)
pt(AS.evaluate(b, {}), "U3", 0, 1.5)
b = GE.delete_port(b, "G1", "inputs", "rise")
pt(AS.evaluate(b, {}), "U3", 0, 3)
c = GE.delete_nodes(b, "G1", [gin["id"]])
check(len(c["groups"]["G1"]["nodes"]) == len(b["groups"]["G1"]["nodes"]),
      "the Inputs node cannot be deleted")
c = GE.delete_nodes(b, None, [host])
check(len(c["graph"]["nodes"]) == 2 and not [w_ for w_ in c["graph"]["wires"] if host in w_],
      "delete removes wires")

print("[5] library")
folder = os.path.join(tempfile.gettempdir(), "smoke_graph_lib")
shutil.rmtree(folder, ignore_errors=True)
GE.save_to_library(folder, w, "G1")
lib = GE.library(folder)
check(len(lib) == 1 and lib[0][0] == "Backfill layer", "library lists the node")
t, gname = GE.import_group(GE.new_template(), lib[0][1])
check(gname == "G1" and len(t["groups"]) == 1, "imported")
t2, gname2 = GE.import_group(t, lib[0][1])
check(gname2 == gname and len(t2["groups"]) == 1, "the same node is not copied twice")
t3 = GE.set_title(t, "G1", "Other")
t3, gname3 = GE.import_group(t3, lib[0][1])
check(gname3 != "G1" and len(t3["groups"]) == 2, "a changed one gets a new name")
ids = [n["id"] for g_ in t3["groups"].values() for n in g_["nodes"]]
check(len(ids) == len(set(ids)), "node ids stay unique")
shutil.rmtree(folder, ignore_errors=True)

print("[6] parameters and dragging")
a2 = GE.rename_param(a, "w", "width")
check(not AS.evaluate(a2, {})["errors"], "rename follows expressions")
pt(AS.evaluate(a2, {}), "C", 2, 4)
check(GE.param_users(a2, "width") == 2, "users of a parameter")
r = AS.evaluate(a, {})
moved, kept = GE.move_point(a, r, "C", 2.5, 9.0)
pt(AS.evaluate(moved, {}), "C", 2.5, 4)
check(kept == ["dz"], "a wired input stays")

print("[7] rule templates become graphs")
rules = {"params": {"w": 3.0},
         "steps": [{"point": "CL"},
                   {"point": "E", "from": "CL", "dn": "w", "slope": "-0.02"},
                   {"point": "F", "from": "E", "dz": -0.5},
                   {"point": "H", "at": [0, -0.5]},
                   {"shape": "Road", "points": ["CL", "E", "F", "H"], "fill": "Asphalt",
                    "properties": {"Layer": "top"}}]}
g1 = GE.from_rules(rules)
ra, rb = AS.evaluate(rules, {}), AS.evaluate(g1, {})
check(not rb["errors"] and ra["points"] == rb["points"], "same points")
check(rb["shapes"][0]["points"] == ra["shapes"][0]["points"]
      and rb["shapes"][0]["properties"] == {"Layer": "top"}, "same contour")
check(len(g1["graph"]["nodes"]) == 5, "one node per rule")
loop = {"params": {}, "steps": [
    {"point": "R0"},
    {"repeat": 3, "var": "i", "steps": [{"point": "R{i+1}", "from": "R{i}", "dn": 1.0}]},
    {"shape": "S", "kind": "Surface", "points": ["R0", "R3"]}]}
g2 = GE.normalized(loop)
ra, rb = AS.evaluate(loop, {}), AS.evaluate(g2, {})
check(len(g2["graph"]["nodes"]) == 1 and g2["graph"]["nodes"][0]["type"] == "rules", "rule block")
check(ra["points"] == rb["points"] and len(rb["shapes"]) == 1, "loops keep working")

print("[8] solid from a graph template, save + reopen")
from InfraAlignment.InfraAlignmentFeature import make_infra_alignment
from InfraProfile.ProfileFeature import make_profile
from InfraSolids import SectionTemplate as ST
from InfraSolids import SolidFeatures as SF
from FreeCAD import Vector

doc = App.newDocument("smoke_graph")
axis = make_infra_alignment(name="InfraAlignment")
axis.Points = [Vector(0, 0, 0), Vector(20, 0, 0)]
doc.recompute()
prof = make_profile(axis, name="Profile")
prof.PVIPoints = [Vector(0, 0, 0), Vector(20, 0, 0)]
doc.recompute()
tpl = ST.make_template(doc, assembly=w, label="Wall")
solid = SF.make_profile_solid(prof, [], step=5.0)
solid.Template = tpl
doc.recompute()
check(tpl.Problems == "none", "template problems: %s" % tpl.Problems)
info = json.loads(solid.ShapeInfo)
vol = {i["name"]: i["volume"] for i in info}
check(close(vol.get("Backfill5", 0), 4.0 * 0.6 * 20, 1e-3)
      and close(vol.get("Drain1", 0), 0.5 * 0.6 * 20, 1e-3), "volumes %s" % vol)
data = json.loads(tpl.AssemblyData)
data["params"]["layers"]["value"] = 3
tpl.AssemblyData = json.dumps(data)
doc.recompute()
check(len([i for i in json.loads(solid.ShapeInfo) if i["name"].startswith("Backfill")]) == 3,
      "the solid follows the template")
path = os.path.join(tempfile.gettempdir(), "smoke_graph.FCStd")
doc.saveAs(path)
sname = solid.Name
App.closeDocument(doc.Name)
doc = App.openDocument(path)
doc.recompute()
check(len(json.loads(doc.getObject(sname).ShapeInfo)) > 0, "after reopen")
App.closeDocument(doc.Name)
try:
    os.remove(path)
except OSError:
    pass

print("[9] node designer window (headless)")
import time
from PySide2 import QtWidgets, QtCore
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
from Views.NodeDesigner import NodeDesigner, MODE_TEST, MODE_NODES
from InfraSolids import SectionTemplate as STW
doc = App.newDocument("GraphUI")
tpl = STW.make_template(doc, label="Ui")
d = NodeDesigner(tpl)
d.set_mode(MODE_NODES)
a = d.add_node("point")
b = d.add_node("point")
d.on_connect(a, "p", b, "from")
d.add_param("w", 2.0)
d.set_input(b, "dn", "w")
c = d.add_node("point")
d.on_connect(b, "p", c, "from")
d.set_input(c, "dz", "1.5")
sh = d.add_node("shape")
for k, n in enumerate((a, b, c)):
    d.on_connect(n, "p", sh, "p%d" % (k + 1))
d.refresh()
check(len(d.result["shapes"]) == 1 and not d.result["errors"], "a contour built by nodes")
check(len(d.nodes.nodes) == 4 and len(d.nodes.wires) == 5, "canvas shows nodes and wires")
d.on_connect(a, "p", a, "from")
check("loop" in d._status.text(), "a loop is refused with a message")
d.on_delete([sh], [])
d.refresh()
check(not d.result["shapes"], "delete node")
d.undo()
d.refresh()
check(len(d.result["shapes"]) == 1, "undo")
d.set_draw(True)
check(d.nodes.isHidden(), "draw mode hides the nodes")
d.draw_point(3.0, 2.0)
check(d.result["points"].get(d.sel_point) == (3.0, 2.0), "a drawn point")
d.drag_point(d.sel_point, 3.5, 2.5)
d.refresh()
check(d.result["points"].get(d.sel_point) == (3.5, 2.5), "dragging it")
d.set_draw(False)
d.toggle_mode()
check(d.mode == MODE_TEST and d.nodes.isHidden(), "Tab -> test mode")
d.set_test_value("w", 4.0)
d.refresh()
check(d.result["points"]["P2"][0] == 4.0, "test value changes the section")
check(d.asm["params"]["w"] == 2.0 or d.asm["params"]["w"]["value"] == 2.0,
      "test value does not change the template")
d.toggle_mode()
check(d.mode == MODE_NODES and not d.nodes.isHidden(), "Tab -> nodes")
def settle():
    # the initial fit of the window is deferred: let its timers fire first
    for i in range(10):
        time.sleep(0.02)
        app.processEvents()
d.resize(1400, 800)
d.show()
d.push(GE.example_mse_wall())
settle()
d.toggle_mode()
settle()
d.canvas.scale(2.0, 2.0)
d.canvas.centerOn(1.0, -1.0)
def view_state():
    c = d.canvas.mapToScene(d.canvas.viewport().rect().center())
    return (round(d.canvas.transform().m11(), 6), round(c.x(), 3), round(c.y(), 3))
before = view_state()
d.toggle_mode()
app.processEvents()
check(view_state() == before, "nodes mode keeps the view of the test mode")
d.toggle_mode()
app.processEvents()
check(view_state() == before, "and back")
d.toggle_mode()

def marked(scope_nodes):
    d.selected = scope_nodes
    d.refresh()
    pts, shapes = d._highlighted()
    return pts, sorted(d.result["shapes"][k]["name"] for k in shapes)
d.enter_group("G1")
for node in d.asm["groups"]["G1"]["nodes"]:
    if node["type"] == "shape":
        pts, names = marked([node["id"]])
        base = node["fields"]["name"]
        check(names and all(n.startswith(base) for n in names) and pts,
              "a contour node inside a custom node highlights its %s" % base)
d.leave_group()
pts, names = marked(["n21"])
check(len(names) == len(d.result["shapes"]) and "Toe" in d.result["points"] and pts,
      "the custom node highlights everything it makes")
check(marked(["n20"]) == ({"Toe"}, []), "a point node highlights its point only")
d.selected = ["n21"]
d.refresh()
d.enter_group("G1")
check(len(d.nodes.nodes) > 5 and d.scope_name == "G1", "inside the custom node")
d.leave_group()
d.selected = ["n20"]
d.make_custom("Toe point")
d.refresh()
check(len(d.asm["groups"]) == 2 and not d.result["errors"], "make a custom node")
d.save()
check(not d.dirty and "Toe point" in tpl.AssemblyData, "save")
d.close()
App.closeDocument(doc.Name)

print("[10] longitudinal layout: pieces, roll, ring segments, solids")
from InfraSolids import Layout as L
lay = {"length": 1.4, "step": 1.5, "first": 0.0, "count": 0, "roll": "30 if k % 2 else 0",
       "pivot": (0.0, 0.0), "env": {}}
got = L.spans(lay, 0.0, 4.0)
check([g[0] for g in got] == [0, 1, 2] and abs(got[2][2] - 4.0) < 1e-9, "pieces cut at the end")
check(L.piece_at(lay, 1.45, 0.0, 4.0) is None and L.piece_at(lay, 1.6, 0.0, 4.0)[0] == 1,
      "a joint has no piece")
check(L.spans(None, 2.0, 5.0) == [(0, 2.0, 5.0)], "no layout = continuous")
half = dict(lay, length=1.0, step=10.0, first=-0.5)
check([(round(a, 2), round(b, 2)) for _k, a, b in L.spans(half, 0.0, 20.0)]
      == [(0.0, 0.5), (9.5, 10.5), (19.5, 20.0)], "pieces centred on the joints")
check(L.roll_angle(lay, 0) == 0.0 and L.roll_angle(lay, 1) == 30.0, "roll by piece number")
p = L.rotate([(1.0, 0.0)], 90.0)[0]
check(abs(p[0]) < 1e-9 and abs(p[1] - 1.0) < 1e-9, "rotation is counter-clockwise")
a = GE.new_template()
a, rid = GE.add_node(a, None, "ring", values={"r_in": 2.0, "r_out": 3.0, "a2": 90.0})
r = AS.evaluate(a, {"s": 0.0, "grade": 0.0, "z": 0.0})
area = abs(AS.polygon_area(r["shapes"][0]["points"]))
check(abs(area - math.pi * 5 / 4) < 0.02, "a ring segment has the area of a quarter ring")
a, rid = GE.add_node(a, None, "ring", values={"r_in": 3.0, "r_out": 2.0})
check(AS.evaluate(a, {})["node_errors"], "wrong radii are reported")
a = GE.new_template()
a, nid = GE.add_node(a, None, "point", values={"dn": "sqrt(-1)"})
check(AS.evaluate(a, {})["errors"], "a math error is a message, not a crash")

for builder in (GE.example_tunnel, GE.example_bridge):
    ex = builder()
    r = AS.evaluate(ex, {"s": 0.0, "grade": 0.0, "z": 0.0})
    check(not AS.check_result(r), "%s builds" % builder.__name__)
    bad = [c for c in TE.run_cases(ex, TE.get_cases(ex)) if c["problems"]]
    check(not bad, "%s at the parameter limits" % builder.__name__)

from InfraAlignment.InfraAlignmentFeature import make_infra_alignment
from InfraProfile.ProfileFeature import make_profile
from InfraSolids.SolidFeatures import make_profile_solid
doc = App.newDocument("Layouts")
ax = make_infra_alignment("A")
ax.Points = [App.Vector(0, 0, 0), App.Vector(100, 0, 0)]
ax.StartStation = 100.0
doc.recompute()
prof = make_profile(ax, "P")
prof.PVIPoints = [App.Vector(0, 0, 0), App.Vector(100, 0, 0)]
doc.recompute()


def built(assembly, to):
    tpl = STW.make_template(doc, assembly=assembly, label="X")
    so = make_profile_solid(prof, [])
    so.Template = tpl
    so.LimitRange, so.FromStation, so.ToStation = True, 100.0, 100.0 + to
    doc.recompute()
    return so, json.loads(so.ShapeInfo)


so, info = built(GE.example_bridge(), 72.0)
names = [i["name"] for i in info]
check(names.count("Deck") == 3 and names.count("Girder2") == 3 and names.count("Pier") == 4,
      "bridge: 3 spans, a pier at every joint")
deck = [i for i in info if i["name"] == "Deck"]
check(all(abs(i["volume"] - 10 * 0.25 * 23.96) < 0.01 for i in deck), "deck slab volume")
piers = [i for i in info if i["name"] == "Pier"]
check(abs(piers[0]["volume"] - 24.0 * 0.6) < 0.01 and abs(piers[1]["volume"] - 24.0 * 1.2) < 0.01,
      "end piers are cut by the range")
check(all(s.isValid() for s in so.Shape.Solids), "bridge solids are valid")

so, info = built(GE.example_tunnel(), 6.0)
segs = [i for i in info if i["name"] == "Segment1"]
check(len(segs) == 4 and [i["piece"] for i in segs] == [0, 1, 2, 3], "tunnel: 4 rings")
check(len(so.Shape.Solids) == 4 * 6 + 1, "segments and the slab")


def centre_of(name, piece):
    k = [i for i, x in enumerate(info) if x["name"] == name and x.get("piece") == piece][0]
    c = so.Shape.Solids[k].CenterOfMass
    return math.degrees(math.atan2(c.z - 1.8, -c.y))


turn = (centre_of("Segment1", 1) - centre_of("Segment1", 0)) % 360.0
check(abs(turn - 30.0) < 0.1, "every other ring is turned by 30 degrees (%.2f)" % turn)
check(abs(centre_of("Segment1", 2) - centre_of("Segment1", 0)) < 0.1, "the third ring is not")
App.closeDocument(doc.Name)

doc = App.newDocument("LayoutUI")
d = NodeDesigner(STW.make_template(doc, label="Ring"))
d.set_mode(MODE_NODES)
d.resize(1400, 800)
d.show()
d.push(GE.example_tunnel())
d.selected = ["n21"]
d.refresh()
check(len(d._highlighted()[1]) == 6, "the layout node highlights the segments it lays out")
check(d.strip.isHidden(), "no strip in the nodes mode")
d.toggle_mode()
settle()
check(not d.strip.isHidden() and len(d.strip.rows) == 2, "test mode: strip of the layouts")
d.set_station(1.495)
d.refresh()
present = [ok for sh, _p, ok in d.placed_shapes() if sh["name"].startswith("Segment")]
check(present and not any(present), "in a joint the segments are absent")
d.set_station(1.6)
d.refresh()
seg = [(sh["points"], p) for sh, p, ok in d.placed_shapes() if sh["name"] == "Segment1" and ok]
check(seg and abs(seg[0][0][0][0] - seg[0][1][0][0]) > 0.5, "ring 1 is shown turned")
d.dirty = False             # or closing asks "save?" and nobody answers
d.close()
App.closeDocument(doc.Name)

print("[11] targets: ground mesh / face, profile and alignment, slopes to ground")
import Mesh
import Part
from InfraSolids import Targets as TG
from InfraSolids import TargetSources as TS
from InfraSolids.SolidFeatures import set_targets, target_assignments

surf = TG.TriangleSurface([(0, 0, 1), (10, 0, 2), (10, 10, 2), (0, 10, 1)], [(0, 1, 2), (0, 2, 3)])
check(abs(surf.z_at(5, 5) - 1.5) < 1e-9 and surf.z_at(20, 5) is None, "surface elevation")
check(TG.line_offset((0, 0), (0, -1), [(-5, -3), (5, -3)]) == 3.0, "offset to a line")
got = TG.daylight(lambda n: -2.0, 4.0, 0.0, 1, 1.0, 0.5)
check(abs(got[0] - 8.0) < 1e-6 and abs(got[1] + 2.0) < 1e-6, "fill slope meets the ground")
got = TG.daylight(lambda n: 3.0, -4.0, 0.0, -1, 1.0, 0.5)
check(abs(got[0] + 7.0) < 1e-6, "cut slope meets the ground")
check(TG.daylight(lambda n: None, 0, 0, 1, 1, 1) is None, "no ground, no point")

a = GE.new_template()
a = GE.set_target(a, "g", "surface", -3.0)
a, tid = GE.add_node(a, None, "target", values={"dn": 2.0})
r = AS.evaluate(a, {"s": 0.0})
check(r["points"]["G1"] == (2.0, -3.0), "unassigned target = its default")
r = AS.evaluate(a, {"s": 0.0, "targets": {"g": lambda n: n * 2}})
check(r["points"]["G1"] == (2.0, 4.0) and "targets" not in r["env"], "assigned target")
r = AS.evaluate(a, {"s": 0.0, "targets": {"g": lambda n: None}})
check(r["errors"] and not r["points"], "nothing under the point is reported")
a = GE.rename_target(a, "g", "ground")
check(AS.evaluate(a, {})["points"]["G1"] == (2.0, -3.0), "rename keeps the nodes connected")
a = GE.delete_target(a, "ground")
check(AS.evaluate(a, {})["errors"], "deleted target is reported")

for builder in (GE.example_road, GE.example_bridge):
    bad = [c for c in TE.run_cases(builder(), TE.get_cases(builder())) if c["problems"]]
    check(not bad, "%s at the parameter limits" % builder.__name__)

doc = App.newDocument("Targets")
ax = make_infra_alignment("A")
ax.Points = [App.Vector(0, 0, 0), App.Vector(100, 0, 0)]
doc.recompute()
prof = make_profile(ax, "P")
prof.PVIPoints = [App.Vector(0, 0, 0), App.Vector(100, 0, 0)]
doc.recompute()


def ground_mesh(z0, z1, name):
    """z0 at x = 0, z1 at x = 100, wide in y."""
    q = [(-10, -50, z0 - 0.1 * (z1 - z0)), (110, -50, z1 + 0.1 * (z1 - z0)),
         (110, 50, z1 + 0.1 * (z1 - z0)), (-10, 50, z0 - 0.1 * (z1 - z0))]
    q = [App.Vector(*p) for p in q]
    m = doc.addObject("Mesh::Feature", name)
    m.Mesh = Mesh.Mesh([q[0], q[1], q[2], q[0], q[2], q[3]])
    return m


mesh = ground_mesh(-9.0, -14.0, "Ground")       # falls 5 m per 100 m
check(TS.candidates(doc, "surface") == [mesh], "surface candidates")
check(TS.candidates(doc, "elevation") == [prof] and TS.candidates(doc, "offset") == [ax],
      "profile and alignment candidates")

tpl = STW.make_template(doc, assembly=GE.example_bridge(), label="Bridge")
so = make_profile_solid(prof, [])
so.Template = tpl
so.LimitRange, so.FromStation, so.ToStation = True, 0.0, 72.0
set_targets(so, {"ground": (mesh, "")})
doc.recompute()


def pier_bottoms():
    info = json.loads(so.ShapeInfo)
    return [round(so.Shape.Solids[k].BoundBox.ZMin, 2)
            for k, i in enumerate(info) if i["name"] == "Pier"]


# pier centres at x = 0.3, 24, 48, 71.7; the lowest corner = downhill end - bury
want = [round(-9.0 - 0.05 * x - 0.5, 2) for x in (0.6, 24.6, 48.6, 72.0)]
check(pier_bottoms() == want, "piers reach the sloping ground %s %s" % (pier_bottoms(), want))
check(not so.BuildProblems and all(s.isValid() for s in so.Shape.Solids), "valid solids")
mesh2 = ground_mesh(-20.0, -20.0, "Deep")
mesh.Mesh = mesh2.Mesh
doc.recompute()
check(pier_bottoms() == [-20.5] * 4, "a changed surface rebuilds the solid")

plane = doc.addObject("Part::Feature", "Face")
plane.Shape = Part.makePlane(200, 100, App.Vector(-50, -50, -12.0))
set_targets(so, {"ground": (plane, "Face1")})
doc.recompute()
check(pier_bottoms() == [-12.5] * 4, "a face of a solid as the surface")
try:
    set_targets(so, {"ground": (so, "")})
    check(False, "the solid cannot target itself")
except ValueError:
    check(True, "the solid cannot target itself")

sname = so.Name
path = os.path.join(tempfile.mkdtemp(), "targets.FCStd")
doc.saveAs(path)
App.closeDocument(doc.Name)
doc = App.openDocument(path)
so = doc.getObject(sname)
so.touch()
doc.recompute()
check(target_assignments(so)["ground"][0].Name == "Face" and pier_bottoms() == [-12.5] * 4,
      "save + reopen keeps the targets")
doc.removeObject("Face")
so.touch()
doc.recompute()
check(pier_bottoms() == [-8.35] * 4, "deleted target object = default again")
prof = so.Profile
ax = prof.ParentAxis

# a road on a terrain: slopes follow the mesh
mesh = ground_mesh(-2.0, -4.0, "Terrain")
road = make_profile_solid(prof, [])
road.Template = STW.make_template(doc, assembly=GE.example_road(), label="Road")
road.Step = 25.0
set_targets(road, {"ground": (mesh, "")})
doc.recompute()
info = json.loads(road.ShapeInfo)
box = [road.Shape.childShapes()[k].BoundBox for k, i in enumerate(info) if i["name"] == "Slopes"][0]
check(abs(box.ZMin + 4.0) < 0.05 and box.YMax > 9.0, "fill slopes follow the ground (%.2f %.2f)"
      % (box.ZMin, box.YMax))

# a profile and an alignment as targets
low = make_profile(ax, "Low")
low.PVIPoints = [App.Vector(0, -5, 0), App.Vector(100, -7, 0)]
side = make_infra_alignment("Side")
side.Points = [App.Vector(0, -6, 0), App.Vector(100, -6, 0)]     # 6 m to the right
doc.recompute()
t = GE.new_template()
t = GE.set_target(t, "bottom", "elevation", -1.0)
t = GE.set_target(t, "edge", "offset", 3.0)
t, c = GE.add_node(t, None, "point")
t, e = GE.add_node(t, None, "target", fields={"target": "edge"})
t, b = GE.add_node(t, None, "target", values={"dn": 0.0}, fields={"target": "bottom"})
t, sh = GE.add_node(t, None, "shape")
for k, n in enumerate((c, e, b)):
    t = GE.connect(t, None, n, "p", sh, "p%d" % (k + 1))
wall = make_profile_solid(prof, [])
wall.Template = STW.make_template(doc, assembly=t, label="Tri")
set_targets(wall, {"bottom": (low, ""), "edge": (side, "")})
doc.recompute()
bb = wall.Shape.BoundBox
check(abs(bb.ZMin + 7.0) < 0.01 and abs(bb.YMin + 6.0) < 0.01,
      "follows the profile and the alignment (%.2f %.2f)" % (bb.ZMin, bb.YMin))

mesh = ground_mesh(-2.0, -12.0, "Slope")
d = NodeDesigner(STW.make_template(doc, label="UiT"))
d.set_mode(MODE_NODES)
d.resize(1400, 800)
d.show()
d.push(GE.example_road())
d.refresh()
d.toggle_mode()
d.set_target_value("ground", -4.0)
d.refresh()
check(abs(d.result["points"]["TL"][1] + 4.0) < 1e-6, "test value of a target")
d.set_along(prof.Name)
d.assign_target("ground", mesh.Name)
d.set_station(10.0)
d.refresh()
near = d.result["points"]["TL"][1]
d.set_station(80.0)
d.refresh()
check(d.result["points"]["TL"][1] < near - 6.0, "the section follows the ground along the axis")
check(d.preview_length() == 100.0 and set(d._target_combos) == {"ground"},
      "length of the profile; a combo per target")
d.toggle_mode()
d.refresh()
check(d.result["points"]["TL"][1] < near - 6.0, "nodes mode shows the same section")
check(d._targets.rowCount() == 1, "targets table")
d.add_target("extra", "offset", 3.0)
d.refresh()
check(d._targets.rowCount() == 2 and d.asm["targets"]["extra"]["type"] == "offset",
      "add a target")
d.delete_target("extra")
d.toggle_mode()
d.reset_test()
check(abs(d.result["points"]["TL"][1] + 2.0) < 1e-6, "reset: back to the defaults")
d.dirty = False
d.close()
App.closeDocument(doc.Name)

print("[12] lists")


def ev(a, **ctx):
    return AS.evaluate(a, dict(s=0.0, grade=0.0, z=0.0, **ctx))


def chain(nodes, wires=()):
    a = GE.new_template()
    ids = []
    for ntype, values, fields in nodes:
        a, nid = GE.add_node(a, None, ntype, values=values, fields=fields)
        ids.append(nid)
    for i, o, j, p in wires:
        a = GE.connect(a, None, ids[i], o, ids[j], p)
    return a, ids


a, ids = chain([("series", {"start": 1, "step": 2, "count": 4}, None),
                ("map", {}, {"expr": "x * x"}),
                ("points_xy", {"dz": 3}, None),
                ("count", {}, None),
                ("item", {"index": -1}, None),
                ("shape", {}, {"name": "Poly", "kind": "Surface"})],
               [(0, "list", 1, "list"), (1, "list", 2, "dn"), (2, "list", 3, "list"),
                (2, "list", 4, "list"), (2, "list", 5, "p1")])
r = ev(a)
check(not r["errors"], "list nodes evaluate %s" % r["errors"])
check(r["shapes"][0]["points"] == [(1.0, 3.0), (9.0, 3.0), (25.0, 3.0), (49.0, 3.0)],
      "series -> formula -> points -> contour")
check(r["shapes"][0]["point_names"][0] in r["points"], "list points are named points")
a, ids = chain([("points_arc", {"r": 2.0, "a1": 0, "a2": 360, "count": 4}, None),
                ("points_row", {"dn": 1.0, "count": 3}, None),
                ("join", {}, None),
                ("move", {"dn": 10.0}, {"mirror": "yes"}),
                ("points_formula", {"count": 3}, {"fdn": "i", "fdz": "i * i"})],
               [(0, "list", 2, "p1"), (1, "list", 2, "p2"), (2, "list", 3, "list")])
r = ev(a)
pts = [v for k, v in r["points"].items() if k.startswith("V")]
check(len(pts) == 7 and abs(pts[0][0] - 8.0) < 1e-9, "circle + row joined, mirrored and moved")
check([v for k, v in r["points"].items() if k.startswith("F")] == [(0, 0), (1, 1), (2, 4)],
      "points by formula")
a, ids = chain([("points_row", {"count": 100000}, None)])
check(ev(a)["errors"], "a runaway list is refused")
a, ids = chain([("point", {}, None), ("points_row", {}, None)])
try:
    GE.connect(a, None, ids[1], "list", ids[0], "from")
    check(False, "a list cannot feed a single point")
except GE.EditError:
    check(True, "a list cannot feed a single point")
ex = GE.example_mse_wall()
ex, sid = GE.add_node(ex, None, "shape", fields={"name": "Face", "kind": "Surface"})
ex = GE.connect(ex, None, "n21", "top_all", sid, "p1")
r = ev(ex)
face = [s for s in r["shapes"] if s["name"] == "Face"]
check(face and len(face[0]["points"]) == 5, "a repeated node gives the list of all passes")

print("[13] block elements")
from InfraBlocks import Blocks as B
from InfraSolids import Elements as EL
ex = GE.example_anchors("Bolt")
r = ev(ex)
check(not r["errors"] and len(r["elements"]) == 1 and len(r["elements"][0]["points"]) == 4,
      "a row of 4 bolts")
check([p[1] for p in L.positions(r["elements"][0]["layout"], 0.0, 8.0)] == [1, 3, 5, 7],
      "rows every 2 m")

doc = App.newDocument("Elements")
ax = make_infra_alignment("A")
ax.Points = [App.Vector(0, 0, 0), App.Vector(100, 0, 0)]
doc.recompute()
prof = make_profile(ax, "P")
prof.PVIPoints = [App.Vector(0, 0, 0), App.Vector(100, 0, 0)]
doc.recompute()
cyl = doc.addObject("Part::Cylinder", "Cyl")
cyl.Radius, cyl.Height = 50.0, 600.0            # mm, stands up from the insertion point
B.make_block(cyl, "Bolt", material="Steel-Generic", unit="mm")
doc.recompute()
so = make_profile_solid(prof, [])
so.Template = STW.make_template(doc, assembly=ex, label="Footing")
so.LimitRange, so.FromStation, so.ToStation = True, 0.0, 8.0
doc.recompute()
info = json.loads(so.ShapeInfo)
bolts = [i for i in info if i["kind"] == "Element"]
one = math.pi * 0.05 ** 2 * 0.6
foot = [i for i in info if i["name"] == "Footing"][0]
check(len(bolts) == 16 and abs(bolts[0]["volume"] - one) < 1e-6, "4 bolts x 4 rows")
# each bolt is 0.4 below the top, 0.2 above it
inside = math.pi * 0.05 ** 2 * 0.4
check(abs(foot["volume"] - (1.6 * 1.0 * 8.0 - 16 * inside)) < 1e-4,
      "the bolts cut their holes (%.5f)" % foot["volume"])
check([o.Name for o in so.BlockLinks] == ["Cyl"] and not so.BuildProblems,
      "the solid depends on the block")


def bolt_boxes():
    return [so.Shape.childShapes()[k].BoundBox for k, i in enumerate(json.loads(so.ShapeInfo))
            if i["kind"] == "Element"]


b = bolt_boxes()[0]
check(abs(b.ZMin + 0.4) < 1e-6 and abs(b.ZMax - 0.2) < 1e-6 and abs(b.Center.x - 1.0) < 1e-6,
      "a bolt stands at its point and station")
cyl.Height = 900.0
doc.recompute()
check(abs(bolt_boxes()[0].ZMax - 0.5) < 1e-6, "editing the block rebuilds the solid")

turned = GE.example_anchors("Bolt")
node = [n for n in turned["graph"]["nodes"] if n["type"] == "element"][0]
node["values"]["angle"] = -90.0            # lay them down, to the right
node["fields"]["role"] = "Separate"
so.Template.AssemblyData = json.dumps(turned)
doc.recompute()
b = bolt_boxes()[0]
check(abs(b.YLength - 0.9) < 1e-6 and abs(b.ZLength - 0.1) < 1e-6 and b.YMin < b.YMax
      and abs(b.YMax - 0.55) < 1e-6,
      "turned clockwise in the view: points to the right (%.3f %.3f)" % (b.YMin, b.YMax))
foot = [i for i in json.loads(so.ShapeInfo) if i["name"] == "Footing"][0]
check(abs(foot["volume"] - 12.8) < 1e-6, "role Separate cuts nothing")

missing = GE.example_anchors("No such block")
so.Template.AssemblyData = json.dumps(missing)
doc.recompute()
check(any("No such block" in p for p in so.BuildProblems) and len(so.Shape.Solids) >= 1,
      "a missing block is reported, the rest is built")

so.Template.AssemblyData = json.dumps(ex)
doc.recompute()
sname = so.Name
path = os.path.join(tempfile.mkdtemp(), "elements.FCStd")
doc.saveAs(path)
App.closeDocument(doc.Name)
doc = App.openDocument(path)
so = doc.getObject(sname)
so.touch()
doc.recompute()
check(len([i for i in json.loads(so.ShapeInfo) if i["kind"] == "Element"]) == 16,
      "save + reopen")

d = NodeDesigner(STW.make_template(doc, label="UiE"))
d.set_mode(MODE_NODES)
d.resize(1400, 800)
d.show()
d.load_example("example_anchors")
settle()
node = [n for n in d.asm["graph"]["nodes"] if n["type"] == "element"][0]
check(EL.find_block(doc, "Demo bolt") is not None and len(d.placed_elements()) == 4,
      "the example makes its demo block")
d.selected = [node["id"]]
d.refresh()
check(d._marked_elements() == {"Bolts"}, "the element node highlights its blocks")
check("Bolt" in [c[1] for c in d.block_choices()], "blocks of the document are offered")
d.choose_block(node["id"], "Bolt")
d.refresh()
check(d.result["elements"][0]["block"] == "Bolt" and d._problems.item(0).text() == "No problems.",
      "another block chosen")
d.toggle_mode()
d.set_station(3.0)
d.refresh()
check(all(e[4] for e in d.placed_elements()) and "Bolts" in [r[0] for r in d.strip.rows],
      "bolts are at station 3")
d.set_station(2.0)
d.refresh()
check(not any(e[4] for e in d.placed_elements()), "and not between the rows")
d.dirty = False
d.close()
App.closeDocument(doc.Name)

print("[14] logic nodes")


def value_of(ntype, values, fields=None):
    """Evaluate one node with a number output v through a point's dn."""
    a, ids = chain([(ntype, values, fields), ("point", {}, {"name": "R"})],
                   [(0, "v", 1, "dn")])
    r = ev(a)
    return r["points"]["R"][0] if "R" in r["points"] else r["errors"]


table = (("<", 1, 2, 1), ("<", 2, 2, 0), ("<=", 2, 2, 1), ("=", 0.1 + 0.2, 0.3, 1),
         ("!=", 1, 2, 1), (">=", 1, 2, 0), (">", 3, 2, 1))
check(all(value_of("compare", {"a": x, "b": y}, {"op": op}) == w for op, x, y, w in table),
      "compare: all six operations, with a tolerance for =")
for op, want in (("AND", [0, 0, 0, 1]), ("OR", [0, 1, 1, 1]), ("XOR", [0, 1, 1, 0]),
                 ("NAND", [1, 1, 1, 0]), ("NOR", [1, 0, 0, 0])):
    got = [value_of("logic", {"a": x, "b": y}, {"op": op}) for x in (0, 1) for y in (0, 1)]
    check(got == want, "truth table of %s" % op)
check(value_of("not", {"a": 0}) == 1 and value_of("not", {"a": 5}) == 0, "not")
check(value_of("in_range", {"x": 3, "min": 1, "max": 3}) == 1
      and value_of("in_range", {"x": 4, "min": 1, "max": 3}) == 0, "in range, ends included")
check(value_of("select", {"index": 2, "v0": 10, "v1": 11, "v2": 12, "v3": "1 / 0"}) == 12,
      "choose by number evaluates only the chosen input")
check(isinstance(value_of("select", {"index": 7}), list), "an index out of range is an error")

print("[15] loop nodes")


def numbers(ntype, values, fields=None):
    a, ids = chain([(ntype, values, fields), ("points_xy", {}, {"name": "R"})],
                   [(0, "list", 1, "dn")])
    r = ev(a)
    return [v[0] for k, v in r["points"].items() if k.startswith("R")]


check(numbers("loop_range", {"from": 2, "to": 10, "step": 2}) == [2, 4, 6, 8, 10], "for 2..10 step 2")
check(numbers("loop_range", {"from": 3, "to": 1, "step": -1}) == [3, 2, 1], "for downwards")
for bad, text in (({"step": 0}, "a zero step"), ({"step": -1}, "a step leading away"),
                  ({"to": 1e9}, "a runaway range")):
    a, ids = chain([("loop_range", bad, None)])
    check(ev(a)["errors"], "%s is refused" % text)
check(numbers("loop_while", {"start": 1}, {"expr": "x < 20", "fnext": "x * 2"}) == [1, 2, 4, 8, 16],
      "while x < 20: x * 2")
a, ids = chain([("loop_while", {"start": 1}, {"expr": "1", "fnext": "x"})])
check(any("still true" in e for e in ev(a)["errors"]), "an endless while is stopped")


def fed(ntype, fields, values=None, out="list"):
    a, ids = chain([("loop_range", {"from": -2, "to": 3}, None), (ntype, values or {}, fields),
                    ("points_xy", {}, {"name": "R"})], [(0, "list", 1, "list"), (1, out, 2, "dn")])
    r = ev(a)
    return [v[0] for k, v in r["points"].items() if k.startswith("R")]


check(fed("filter", {"expr": "x > 0"}) == [1, 2, 3], "filter numbers")
check(fed("reduce", {"expr": "acc + x"}, {"start": 100}, out="v") == [103], "accumulate a sum")
a, ids = chain([("points_row", {"dn": 1.0, "count": 5}, {"name": "Q"}),
                ("filter_points", {}, {"expr": "pn >= 2"}),
                ("shape", {}, {"name": "S", "kind": "Surface"}),
                ("loop_points", {"a": 10}, {"name": "L", "fdn": "pn + a", "fdz": "i"})],
               [(0, "list", 1, "list"), (1, "list", 2, "p1"), (1, "list", 3, "list")])
r = ev(a)
check(r["shapes"][0]["point_names"] == ["Q_3", "Q_4", "Q_5"], "filtered points keep their names")
check([v for k, v in r["points"].items() if k.startswith("L")] == [(12, 0), (13, 1), (14, 2)],
      "for each point: a formula of pn, pz, i")

for lone in ("map", "filter", "reduce", "filter_points", "loop_points"):
    a, ids = chain([(lone, {}, None), ("points_xy", {}, {"name": "R"})])
    r = ev(a)
    check(lone in ("reduce",) or any("not connected" in e for e in r["errors"]),
          "%s with nothing wired is a message, not a crash" % lone)

print("[16] loops of a custom node")


def custom(inputs, outputs, nodes, wires, outer_values=None):
    a = GE.new_template()
    ns = [{"id": "n90", "type": "group_in", "pos": [0, 0], "values": {}, "fields": {}},
          {"id": "n91", "type": "group_out", "pos": [0, 0], "values": {}, "fields": {}}] + nodes
    a["groups"]["G1"] = {"title": "Body", "inputs": inputs, "outputs": outputs,
                         "nodes": ns, "wires": wires}
    a["graph"]["nodes"].append({"id": "n1", "type": "group", "pos": [0, 0],
                                "values": outer_values or {}, "fields": {"group": "G1"}})
    return a


def rec(nid, ntype, values, **fields):
    return {"id": nid, "type": ntype, "pos": [0, 0], "values": values, "fields": fields}


a = custom([{"name": "x", "type": "num"}], [{"name": "p", "type": "point"}],
           [rec("n92", "point", {"dn": "x", "dz": "i"}, name="E")], [["n92", "p", "n91", "p"]])
a = GE.set_loop(a, None, "n1", "each", each="x")
ins, outs = G.ports(a, G.node_by_id(a["graph"], "n1"))
check([p[:2] for p in ins] == [("x", "nums")] and ("p_all", "points") in outs,
      "for each: the walked input takes a list, every pass is collected")
a, sid = GE.add_node(a, None, "loop_range", values={"from": 5, "to": 7})
a = GE.connect(a, None, sid, "list", "n1", "x")
a, cid = GE.add_node(a, None, "shape", fields={"name": "S", "kind": "Surface"})
a = GE.connect(a, None, "n1", "p_all", cid, "p1")
r = ev(a)
check(not r["errors"] and r["shapes"][0]["points"] == [(5, 0), (6, 1), (7, 2)],
      "for each number of a list %s" % r["errors"])
back = GE.set_loop(a, None, "n1", "count")
check(not any("n1" in (w[0], w[2]) for w in back["graph"]["wires"]),
      "leaving for-each drops the wires that no longer fit")

b = custom([{"name": "q", "type": "point"}], [{"name": "p", "type": "point"}],
           [rec("n92", "point", {"dz": 1.0}, name="U")],
           [["n90", "q", "n92", "from"], ["n92", "p", "n91", "p"]])
b = GE.set_loop(b, None, "n1", "each")
b, sid = GE.add_node(b, None, "points_row", values={"dn": 2.0, "count": 3}, fields={"name": "Q"})
b = GE.connect(b, None, sid, "list", "n1", "q")
r = ev(b)
ups = sorted(v for k, v in r["points"].items() if k.startswith("U"))
check(not r["errors"] and ups == [(0, 1), (2, 1), (4, 1)], "for each point of a list %s" % r["errors"])
check(sorted(r["links"].values()) == ["Q_1", "Q_2", "Q_3"], "each pass hangs on its own point")

w = custom([{"name": "h", "type": "num"}],
           [{"name": "h2", "type": "num"}, {"name": "go", "type": "num"}],
           [rec("n92", "math", {}, expr="a + 1.5"), rec("n93", "compare", {"b": 6.0}, op="<"),
            rec("n94", "point", {"dz": "h"}, name="W")],
           [["n90", "h", "n92", "a"], ["n92", "v", "n91", "h2"], ["n92", "v", "n93", "a"],
            ["n93", "v", "n91", "go"]], {"h": 0.0})
w = GE.set_loop(w, None, "n1", "while", cond="go")
w = GE.set_carry(w, None, "n1", "h", "h2")
r = ev(w)
check(not r["errors"] and sorted(v[1] for v in r["points"].values()) == [0, 1.5, 3, 4.5],
      "repeat while the height is under 6 %s" % r["errors"])
w2 = GE.set_value(w, None, "n1", "count", 2)
check(any("still true after 2" in e for e in ev(w2)["errors"]), "count is the safety limit of a while")
try:
    GE.set_loop(b, None, "n1", "while")
    check(False, "a while needs a number output")
except GE.EditError:
    check(True, "a while needs a number output")

print("[17] Python nodes")
from InfraSolids import PyNode as PY
PY.TRUST_FILE = os.path.join(tempfile.mkdtemp(), "trusted.txt")
marker = os.path.join(tempfile.mkdtemp(), "ran.txt").replace("\\", "/")
code = ("open(%r, 'w').close()\n"
        "pts = [(k * w, math.sin(k)) for k in range(4)]\n"
        "top = (0, s + 1)\n" % marker)
a, ids = chain([("python", {"w": 2.0}, None), ("shape", {}, {"name": "S", "kind": "Surface"})])
a = GE.set_python(a, None, ids[0], code, "w:num", "pts:points, top:point")
a = GE.connect(a, None, ids[0], "pts", ids[1], "p1")
r = ev(a)
check(any("not been allowed" in e for e in r["errors"]) and not os.path.exists(marker),
      "code from a template does not run before it is allowed")
PY.allow(code)
r = ev(a)
check(not r["errors"] and os.path.exists(marker), "allowed code runs %s" % r["errors"])
check([round(p[0], 6) for p in r["shapes"][0]["points"]] == [0, 2, 4, 6], "a list of points from code")
check(r["shapes"][0]["point_names"][0] in r["points"] and (0.0, 1.0) in r["points"].values(),
      "points made by code are named section points; code sees s")
changed = GE.set_python(a, None, ids[0], code + "extra = 1\n", "w:num", "pts:points, top:point")
check(any("not been allowed" in e for e in ev(changed)["errors"]), "changed code needs a new permission")
less = GE.set_python(a, None, ids[0], code, "w:num", "top:point")
check(less["graph"]["wires"] == [], "removing an output drops its wire")


def py_errors(src, outputs="v:num"):
    t, i_ = chain([("python", {}, None)])
    t = GE.set_python(t, None, i_[0], src, "", outputs)
    PY.allow(src)
    return " | ".join(ev(t)["errors"])


check("line 2: ZeroDivisionError" in py_errors("x = 1\nv = x / 0\n"), "an exception names its line")
check("does not set the output" in py_errors("w = 1\n"), "a missing output is reported")
check("number is expected" in py_errors("v = 'abc'\n"), "a wrong type is reported")
check("finite" in py_errors("v = float('nan')\n"), "nan is refused")
check("pair" in py_errors("v = 5\n", "v:point"), "a bad point is reported")
check("SystemExit" in py_errors("raise SystemExit\n"), "exit() does not leave FreeCAD")
keep = PY.TIME_LIMIT
PY.TIME_LIMIT = 0.3
before = sys.gettrace()
check("ran longer" in py_errors("v = 0\nwhile True:\n    v += 1\n"), "an endless loop is stopped")
check(sys.gettrace() is before, "the tracer is restored")
PY.TIME_LIMIT = keep
for bad in (("v = (", "", "v:num"), ("v = 1", "2bad:num", "v:num"), ("v = 1", "", "v:matrix"),
            ("v = 1", "", "")):
    t, i_ = chain([("python", {}, None)])
    try:
        GE.set_python(t, None, i_[0], *bad)
        check(False, "refused on apply: %s" % (bad,))
    except GE.EditError:
        check(True, "refused on apply: %s" % (bad,))
t, i_ = chain([("python", {"a": 2, "b": 3}, None), ("point", {}, {"name": "R"})],
              [(0, "v", 1, "dn")])
check(ev(t)["points"]["R"][0] == 5, "a new Python node works as it is added")

print("[18] the designer: logic, loops, Python")
from Views import NodeDesigner as NDM
doc = App.newDocument("UiLoops")
d = NDM.NodeDesigner(STW.make_template(doc, label="UiL"))
d.set_mode(MODE_NODES)
d.resize(1400, 800)
d.show()
settle()
listed = [t_ for _g, sections in NDM.ADD_MENU for _s, types in sections for t_ in types]
listed += list(NDM.EXTRA_MENU)
menu_types = []
for t_ in listed:
    fam = GE.family_of(t_)
    menu_types += [m for m, _l in fam[1]] if fam else [t_]
hidden = {"group", "group_in", "group_out", "rules", "sketch"}
check(set(G.NODE_TYPES) - hidden == set(menu_types),
      "every node is in the Add menu %s" % sorted(set(G.NODE_TYPES) - hidden - set(menu_types)))
new_types = ["compare", "logic", "not", "in_range", "select", "loop_range", "loop_while",
             "loop_points", "filter", "filter_points", "reduce", "python"]
check(all(t_ in menu_types for t_ in new_types), "the new nodes are in the Add menu")
for t_ in new_types:
    nid = d.add_node(t_)
    d.selected = [nid]
    d.refresh()
    check(nid is not None, "%s: added, its form opens" % t_)
src = "open(%r, 'a').close()\nv = 42\n" % marker
os.remove(marker)
pid = [n["id"] for n in d.asm["graph"]["nodes"] if n["type"] == "python"][0]
d.push(GE.set_python(d.asm, None, pid, src, "", "v:num"))
d.selected = [pid]
d.refresh()
check(not os.path.exists(marker) and not PY.is_allowed(src),
      "showing and selecting a Python node does not run its code")
dlg = NDM.PythonDialog(d, G.node_by_id(d.asm["graph"], pid))
check(dlg.code.toPlainText() == src, "the editor shows the code")
dlg.reject()
check(not PY.is_allowed(src), "Cancel does not allow the code")
dlg.outputs.setText("v:matrix")
dlg.apply()
check(dlg.message.text() and not PY.is_allowed(src), "a refused Apply does not allow the code")
dlg.outputs.setText("v:num")
dlg.apply()
d.refresh()
check(PY.is_allowed(src) and os.path.exists(marker), "Allow and apply runs it")
d.asm = custom([{"name": "x", "type": "num"}], [{"name": "go", "type": "num"}], [], [])
for mode in ("each", "while", "count"):
    d.push(GE.set_loop(d.asm, None, "n1", mode))
    d.selected = ["n1"]
    d.refresh()
    check(G.loop_of(G.node_by_id(d.asm["graph"], "n1")) == mode, "loop form: %s" % mode)
d.dirty = False
d.close()
App.closeDocument(doc.Name)

print("[19] tooltips of nodes and ports")
from Views import NodeHelp as NH
missing = []
for t_, spec in G.NODE_TYPES.items():
    if t_ != "group" and not NH.data()["nodes"].get(t_, {}).get("text"):
        missing.append(t_)
    missing += ["%s.%s" % (t_, p[0]) for p in spec[1] if not NH.port_text(t_, p[0], False)]
    missing += ["%s.%s" % (t_, p[0]) for p in spec[2] if not NH.port_text(t_, p[0], True)]
missing += ["%s.p1" % t_ for t_ in ("shape", "join") if not NH.port_text(t_, "p1", False)]
check(not missing, "every node, input and output has a description %s" % missing)

doc = App.newDocument("UiTips")
d = NDM.NodeDesigner(STW.make_template(doc, label="UiT"))
d.set_mode(MODE_NODES)
d.resize(1400, 800)
d.show()
settle()
a, ids = chain([("number", {}, None), ("point", {"dz": 2.5}, {"name": "A"})], [(0, "v", 1, "dn")])
a["graph"]["nodes"][0]["pos"] = [0, 0]
a["graph"]["nodes"][1]["pos"] = [300, 0]
d.push(a)
settle()
d.refresh()
nv = d.nodes
nv.fit()
settle()


def tip(nid, x, y):
    item = nv.nodes[nid]
    return nv.tip_at(nv.mapFromScene(item.mapToScene(QtCore.QPointF(x, y))))


from PySide2 import QtCore
from Views import NodeCanvas as NC
pt = nv.nodes[ids[1]]
node_tip = tip(ids[1], NC.WIDTH / 2, NC.HEAD / 2)
check(NH.data()["nodes"]["point"]["text"] in node_tip, "over the header: the node's tooltip")
dz = tip(ids[1], 40, pt.top + NC.ROW * 2.5)
check(NH.port_text("point", "dz", False) in dz and "2.5" in dz, "over an input's label: that input, with its value")
dn = tip(ids[1], 40, pt.top + NC.ROW * 1.5)
check(NH.port_text("point", "dn", False) in dn and NH.data()["labels"]["from"] in dn,
      "a wired input says where it is connected from")
p_out = tip(ids[1], NC.WIDTH - 15, pt.top + NC.ROW * 0.5)
check(NH.port_text("point", "p", True) in p_out, "over an output's label: that output")
check(nv.tip_at(QtCore.QPoint(2, 2)) == "", "empty canvas: no tooltip")
check("QToolTip" in nv.styleSheet() and "QGraphicsView { background: transparent" in nv.styleSheet(),
      "the transparent background does not reach the tooltips")
bad = NH.node_tip(a, a["graph"]["nodes"][1], None, "A <x>", "boom <b>")
check("boom &lt;b&gt;" in bad and "A &lt;x&gt;" in bad, "names and errors are escaped")
d.dirty = False
d.close()
App.closeDocument(doc.Name)

print("[20] modes of a node, rectangle and circle, the built wall")
size = lambda sh: abs(AS.polygon_area(sh["points"]))
m = GE.new_template()
m, o = GE.add_node(m, None, "point", fields={"name": "O"})
m, q = GE.add_node(m, None, "point", values={"dn": 2.0})
m = GE.connect(m, None, o, "p", q, "from")
m = GE.set_mode(m, None, q, "polar")
node = G.node_by_id(m["graph"], q)
check(node["type"] == "polar" and node["fields"]["name"] != "O" and
      G.wire_into(m["graph"], q, "from") is not None, "offset -> angle keeps the wire and name")
m = GE.set_mode(m, None, q, "between")
check(G.wire_into(m["graph"], q, "from") is None, "a wire that no longer fits is dropped")
try:
    GE.set_mode(m, None, q, "math")
    check(False, "a mode of another family")
except GE.EditError:
    check(True, "a mode of another family is refused")
m = GE.new_template()
m, _r = GE.add_node(m, None, "rect", values={"width": 2.0, "height": 1.0},
                    fields={"name": "R", "anchor": "bottom right"})
m, _c = GE.add_node(m, None, "circle", values={"r": 1.0}, fields={"name": "C", "kind": "Shell"})
r = AS.evaluate(m, {"s": 0.0, "grade": 0.0, "z": 0.0})
by = {x["name"]: x for x in r["shapes"]}
check(not r["errors"] and close(size(by["R"]), 2.0) and
      close(min(p_[0] for p_ in by["R"]["points"]), -2.0), "rectangle %s" % r["errors"])
check(by["C"]["kind"] == "Shell" and close(size(by["C"]), 3.14159, 0.02), "circle")

wall = GE.example_wall()
r = AS.evaluate(wall, {"s": 0.0, "grade": 0.0, "z": 0.0})
check(not r["errors"] and not AS.check_result(r), "wall: %s %s" % (r["errors"], AS.check_result(r)))
by = {x["name"]: x for x in r["shapes"]}
for n_ in ("Facing1", "Facing5", "Backfill5", "Grid5", "Drain3", "Pad", "Coping", "Pipe", "Retained"):
    check(n_ in by, "wall has " + n_)
# ground at the wall top, 1:1 cut: from (4, 0) to (7, 3); staircase back face 4.0 .. 4.4
check(close(size(by["Retained"]), 0.5 * 3.0 * 3.0 - 0.6 * (0.1 + 0.2 + 0.3 + 0.4), 1e-3),
      "retained fill %s" % size(by["Retained"]))
check(not AS.evaluate(wall, {}, {"layers": 1, "drain_layers": 0})["errors"], "one course")

doc = App.newDocument("wall_built")
axis = make_infra_alignment("WallAxis")
axis.Points = [Vector(0, 0, 0), Vector(20, 0, 0)]
doc.recompute()
prof = make_profile(axis, name="WallProfile")
prof.PVIPoints = [Vector(0, 0, 0), Vector(20, 0, 0)]
doc.recompute()
tpl2 = ST.make_template(doc, assembly=wall, label="Wall2")
solid2 = SF.make_profile_solid(prof, [], step=5.0)
solid2.Template = tpl2
doc.recompute()
check(tpl2.Problems == "none" and not solid2.BuildProblems, "build: %s %s"
      % (tpl2.Problems, solid2.BuildProblems))
info = json.loads(solid2.ShapeInfo)
print("   solids:", sorted({i["name"] for i in info}))
face = [i for i in info if i["name"] == "Facing1"]
check(face and abs(sum(i["volume"] for i in face) - 0.2 * 0.6 * 20 * (1.49 / 1.5)) < 0.05,
      "facing volume %s (%d pieces)" % (sum(i["volume"] for i in face), len(face)))
check(solid2.Shape.isValid(), "valid shape")

print()
if failures:
    print("%d FAILURE(S)" % len(failures))
    sys.stdout.flush()
    sys.exit(1)
print("ALL CHECKS PASSED")
sys.stdout.flush()
