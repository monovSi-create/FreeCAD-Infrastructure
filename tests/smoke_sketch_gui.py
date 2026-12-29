# -*- coding: utf-8 -*-
# The Drawing tab of the node designer and target creation in the test, headless.
#   QT_QPA_PLATFORM=offscreen freecadcmd tests/smoke_sketch_gui.py
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import FreeCAD as App
from PySide2 import QtWidgets, QtCore
from PySide2.QtCore import Qt

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

from InfraSolids import GraphEdit as GE
from InfraSolids import SectionTemplate as ST
from InfraSolids import Sketch as SK
from Views.NodeDesigner import NodeDesigner, MODE_DRAW, MODE_NODES, MODE_TEST

FAILS = []


def check(ok, what):
    if not ok:
        FAILS.append(what)
        print("FAIL: " + what)
        sys.stdout.flush()


def settle():
    for _i in range(10):
        time.sleep(0.02)
        app.processEvents()


class Ev:
    def __init__(self, d, n, z, button=Qt.LeftButton, mods=Qt.NoModifier):
        self._b, self._m = button, mods
        self._pos = d.canvas.mapFromScene(d._xy(n, z))

    def button(self):
        return self._b

    def modifiers(self):
        return self._m

    def pos(self):
        return self._pos


def click(n, z, button=Qt.LeftButton, mods=Qt.NoModifier):
    e = Ev(d, n, z, button, mods)
    d._on_press(e, n, -z)
    d._on_release(e, n, -z)


def drag(a, b):
    d._on_press(Ev(d, *a), a[0], -a[1])
    d._on_move(Ev(d, *b), b[0], -b[1])
    d._on_release(Ev(d, *b), b[0], -b[1])


def xy(pid):
    return SK.point_xy(sk.shown, pid)


doc = App.newDocument("SketchUI")
tpl = ST.make_template(doc, label="Draw")
d = NodeDesigner(tpl)
d.resize(1500, 850)
d.show()
settle()
sk = d.sketch

print("[1] a new template opens in Drawing")
check(d.mode == MODE_DRAW and d.nodes.isHidden() and not d._sketch_bar.isHidden(), "drawing mode")

print("[2] drawing tools")
sk.set_tool("rect")
click(0.0, 0.0)
d._on_move(Ev(d, 2.0, 1.0), 2.0, -1.0)
click(3.0, 1.5)
settle()
check(SK.figure_names(sk.shown) == ["Body"], "rectangle drawn %s" % SK.figure_names(sk.shown))
check(len(sk.shown["constraints"]) == 4, "with horizontal and vertical sides")
check([n["type"] for n in d.asm["graph"]["nodes"]] == ["sketch"], "the Drawing node appeared")
check(len(d.result["shapes"]) == 1, "and builds the contour")
ids = sk.shown["figures"][0]["points"]
check(ids[0] == "O", "the first corner snapped to the origin")

sk.set_tool("circle")
click(1.5, 0.75)
click(1.9, 0.75)
settle()
check(len(sk.shown["figures"]) == 2, "circle drawn")
hole = sk.shown["figures"][1]["name"]
sk.set_tool("select")
sk.select([("f", "Body"), ("f", hole)])
check(sk.boolean("subtract"), "subtract")
settle()
check(d.result["shapes"][0]["holes"] and len(d.result["shapes"]) == 1, "the body has an opening")
d.undo()
settle()
check(len(d.result["shapes"]) == 2, "undo of the operation")
d.redo()
settle()

sk.set_tool("line")
for n, z in ((5.0, 0.0), (6.0, 0.0), (6.0, 1.0)):
    click(n, z)
click(5.0, 0.0)
settle()
check(len(sk.shown["figures"]) == 3 and sk.shown["figures"][2]["closed"], "a closed polygon")
click(8.0, 0.0)
click(9.0, 0.02, mods=Qt.ShiftModifier)
click(9.0, 0.0, Qt.RightButton)
settle()
line = sk.shown["figures"][3]
check(not line["closed"] and line["kind"] == "Surface", "an open line is a surface")
check(xy(line["points"][0])[1] == xy(line["points"][1])[1], "Shift made it horizontal")
sk.set_tool("point")
click(-1.0, -0.5)
settle()
check("P1" in d.result["points"], "a named point is in the result")
sk.set_tool("arc")
click(8.5, 0.0)
click(8.5, 0.4)
settle()
check(sk.shown["figures"][3]["arcs"], "arc through a clicked point")

print("[3] selection, dimensions, dragging")
sk.set_tool("select")
a, b = ids[0], ids[1]
click(1.5, 0.0)
check(sk.sel == [("s", "Body", 0)], "a side is selected %s" % sk.sel)
d.add_param("width", 3.0)
check(sk.constrain("distance"), "dimension of the side")
settle()
cid = sk.sel[0][1]
check(sk.set_value(cid, "width", "w"), "typed as an expression with a name")
settle()
d.add_param("height", 2.0)
sk.select([("s", "Body", 1)])
check(sk.constrain("distance", "height"), "dimension of the height")
settle()
check(abs(xy(ids[2])[0] - 3.0) < 1e-6 and abs(xy(ids[2])[1] - 2.0) < 1e-6,
      "the rectangle took the sizes %s" % (xy(ids[2]),))
sk.select([("s", "Body", 0)])
check(not sk.constrain("distance", 99.0) and "contradicts" in d._status.text(), "conflict refused")
sk.select([])
before = xy(ids[2])
drag(before, (4.0, 3.0))
settle()
check(abs(xy(ids[2])[0] - 3.0) < 1e-6, "dragging does not break the dimensions")
circle = sk.shown["figures"][1]
drag(xy(circle["center"]), (1.0, 0.75))
settle()
check(abs(xy(circle["center"])[0] - 1.0) < 0.05, "a free centre is dragged %s" % (xy(circle["center"]),))
sk.select([("f", hole)])
check(sk.set_figure(hole, "dn", "width / 10"), "placement from the properties")
settle()
sk.select([("f", "Body")])
check(sk.set_figure("Body", "fill", "Concrete") and sk.set_figure("Body", "desc", "footing"),
      "material and description")
settle()
sk.select([("f", "Body_2" if "Body_2" in SK.figure_names(sk.shown) else
            SK.figure_names(sk.shown)[2])])
n_before = len(sk.shown["figures"])
check(sk.duplicate(), "copy")
settle()
check(len(sk.shown["figures"]) == n_before + 1, "one more figure")
check(sk.transform(angle=45.0), "turn it")
check(sk.delete_selection(), "delete it")
settle()
check(len(sk.shown["figures"]) == n_before, "deleted")

print("[4] the Drawing node in the Nodes tab")
d.set_mode(MODE_NODES)
settle()
nid = next(n["id"] for n in d.asm["graph"]["nodes"] if n["type"] == "sketch")
d.selected = [nid]
d.refresh()
settle()
check(nid in d.nodes.nodes, "the node is on the canvas")
edit = d._props_scroll.widget().findChild(QtWidgets.QPlainTextEdit)
check(edit is not None and "s.polygon('Body'" in edit.toPlainText(), "it shows the Python text")
check(d.apply_sketch_text(edit.toPlainText().replace("'footing'", "'plinth'")), "text applied")
check(d.sketch.shown["figures"][0]["desc"] == "plinth", "the drawing follows the text")
check(not d.apply_sketch_text("import os"), "other code is refused")
d.on_delete([nid], [])
settle()
check(any(n["type"] == "sketch" for n in d.asm["graph"]["nodes"]), "the Drawing node stays")

print("[5] targets made in the test")
d.set_mode(MODE_DRAW)
settle()
sk.set_tool("point")
click(5.0, 3.0)
settle()
d.set_mode(MODE_TEST)
settle()
ground = d.create_target("surface")
level = d.create_target("elevation")
off = d.create_target("offset")
settle()
check(set(d.asm["targets"]) == {ground, level, off}, "three targets created")
d.draw_ground(ground)
click(-10.0, -1.0)
click(10.0, -3.0)
click(0.0, 0.0, Qt.RightButton)
settle()
check(d.ground_draw is None and abs(d._fns[ground](0.0) + 2.0) < 1e-6, "drawn ground")
drag((0.0, -1.0), (0.0, -1.5))
settle()
check(abs(d.target_values.get(level, 0.0) + 1.5) < 0.05, "level line dragged %s" % d.target_values)
d.set_test_value("width", 4.0)
settle()
check(abs(max(p[0] for p in d.result["shapes"][0]["points"]) - 4.0) < 1e-6,
      "the test changes a drawn dimension")
d.toggle_mode()
settle()
check(d.mode == MODE_DRAW, "Tab returns to the drawing")

p2 = d.sketch.shown
name_pt = next(i for i, p in p2["points"].items() if p.get("name") == "P2")
sk.set_tool("select")
sk.select([("p", name_pt)])
check(sk.constrain("on_target", level), "a point put on a target")
settle()
d.set_mode(MODE_TEST)
settle()
d.set_target_value(level, -0.8)
settle()
check(abs(d.result["points"]["P2"][1] + 0.8) < 1e-4, "the point follows the level %s"
      % (d.result["points"]["P2"],))
d.remove_target(ground)
settle()
check(ground not in d.asm["targets"], "target deleted")

print("[7] fillet, tangent, trim, snaps, import")
import Part
import Sketcher

d.set_mode(MODE_DRAW)
settle()
tpl2 = ST.make_template(doc, label="Tools")
d3 = NodeDesigner(tpl2)
d3.resize(1500, 850)
d3.show()
settle()
keep, d, sk = d, d3, d3.sketch
sk.set_tool("rect")
click(0.0, 0.0)
click(3.0, 2.0)
settle()
ids = sk.shown["figures"][0]["points"]
sk.set_tool("select")
sk.select([("p", ids[2])])
check(sk.fillet("0.5"), "fillet of a corner: %s" % d._status.text())
settle()
check(len(d.result["shapes"][0]["points"]) > 10, "the corner is round")
sk.set_tool("line")
d._on_move(Ev(d, 1.51, 0.02), 1.51, -0.02)
check(sk.found and sk.found[0] == "middle" and sk._mark is not None, "the middle is caught")
click(1.51, 0.02)
click(1.5, -1.0)
click(1.5, -1.0, Qt.RightButton)
settle()
line = sk.shown["figures"][-1]
check(abs(xy(line["points"][0])[0] - 1.5) < 1e-6 and
      any(c["type"] == "midpoint" for c in sk.shown["constraints"]), "drawn from the middle")
sk.set_tool("circle")
click(5.0, 1.0)
click(5.5, 1.0)
settle()
ring = sk.shown["figures"][-1]["name"]
sk.set_tool("line")
click(4.0, 0.3)
click(6.0, 0.35)
click(6.0, 0.35, Qt.RightButton)
settle()
tline = sk.shown["figures"][-1]["name"]
sk.set_tool("select")
sk.select([("s", tline, 0), ("f", ring)])
check(sk.constrain("tangent"), "tangent: %s" % d._status.text())
settle()
sk.set_tool("trim")
n_fig = len(sk.shown["figures"])
cn, cz = xy(SK.figure(sk.shown, ring)["center"])
d._on_move(Ev(d, cn, cz + 0.5), cn, -(cz + 0.5))
check(sk._rubber is not None, "the piece to cut is shown")
click(1.5, -0.5)
settle()
check(len(sk.shown["figures"]) == n_fig - 1, "a single line is trimmed away")

other = App.newDocument("WithSketch")
obj = other.addObject("Sketcher::SketchObject", "Cap")
pts = [App.Vector(0, 2500, 0), App.Vector(2000, 2500, 0), App.Vector(2000, 3000, 0),
       App.Vector(0, 3000, 0)]
for i in range(4):
    obj.addGeometry(Part.LineSegment(pts[i], pts[(i + 1) % 4]), False)
w = obj.addConstraint(Sketcher.Constraint("DistanceX", 0, 1, 0, 2, 2000))
obj.renameConstraint(w, "cap")
other.recompute()
before = len(sk.shown["figures"])
check(sk.import_sketch(obj, 0.001), "import: %s" % d._status.text())
settle()
check(len(sk.shown["figures"]) == before + 1 and abs(d.asm["params"]["cap"] - 2.0) < 1e-9,
      "figure and parameter from the sketch %s" % d.asm["params"])
check(any(s_["name"] == "Cap" for s_ in d.result["shapes"]), "it is built")
d.undo()
settle()
check("cap" not in d.asm["params"] and len(sk.shown["figures"]) == before, "one undo takes it back")
if "--shot" in os.environ.get("SKETCH_ARGS", ""):
    d.redo()
    d.refresh()
    d.fit()
    settle()
    d.grab().save(os.environ["SKETCH_SHOT"])
d.dirty = False
d.close()
d, sk = keep, keep.sketch

print("[8] dimensions on the drawing: padlock and double click")
tpl4 = ST.make_template(doc, label="Dims")
d4 = NodeDesigner(tpl4)
d4.resize(1500, 850)
d4.show()
settle()
keep, d, sk = d, d4, d4.sketch
sk.set_tool("rect")
click(0.0, 0.0)
d._on_move(Ev(d, 2.0, 1.0), 2.0, -1.0)
check(sk._readout is not None and "2000 x 1000" in sk._readout.text(), "size while drawing")
click(3.0, 2.0)
settle()
check(len(sk._locks) == 4 and len(sk.shown["constraints"]) == 4, "four free sizes %d" % len(sk._locks))


def centre_of(box):
    key, at, rect = box
    return d.canvas.mapFromScene(at) + rect.center().toPoint()


class Press(Ev):
    def __init__(self, pos):
        self._b, self._m, self._pos = Qt.LeftButton, Qt.NoModifier, pos


def pick(boxes, n, z):
    """The box nearest to a point of the drawing."""
    at = d.canvas.mapFromScene(d._xy(n, z))
    return min(boxes, key=lambda b: (centre_of(b) - at).manhattanLength())


sk.set_tool("select")
lock = pick(sk._locks, 1.5, 0.0)
d._on_press(Press(centre_of(lock)), 0.0, 0.0)
settle()
fixed = [c for c in sk.shown["constraints"] if c["type"] == "distance"]
check(len(fixed) == 1 and abs(fixed[0]["value"] - 3.0) < 1e-9, "the padlock fixes the size")
d._on_press(Press(centre_of(pick(sk._locks, 1.5, 0.0))), 0.0, 0.0)
settle()
check(not [c for c in sk.shown["constraints"] if c["type"] == "distance"], "and frees it again")
check(sk.double_click(centre_of(pick(sk._values, 3.0, 1.0))), "double click opens the field")
check(sk.editor is not None and sk.editor.text() == "2000", "with the size in it in mm")
sk.editor.setText("1250")
sk.editor.returnPressed.emit()
settle()
pts = sk.shown["figures"][0]["points"]
height = abs(SK.point_xy(sk.shown, pts[2])[1] - SK.point_xy(sk.shown, pts[1])[1])
check(abs(height - 1.25) < 1e-6, "the typed value is set and fixed %s" % height)
d.add_param("b", 4.0)
settle()
check(sk.double_click(centre_of(pick(sk._values, 1.5, -0.1))), "another side")
sk.editor.setText("b")
sk.editor.returnPressed.emit()
settle()
width = max(SK.point_xy(sk.shown, p)[0] for p in pts) - min(SK.point_xy(sk.shown, p)[0] for p in pts)
check(abs(width - 4.0) < 1e-6, "a parameter typed on the drawing %s" % width)
sk.set_tool("circle")
click(6.0, 1.0)
click(6.5, 1.0)
settle()
free = [k for k, _a, _r in sk._locks if k[0] == "free" and k[1] == "radius"]
check(len(free) == 1, "a circle shows its radius")
check(sk.toggle_lock(free[0]), "radius fixed")
settle()
if "--shot" in os.environ.get("SKETCH_ARGS", ""):
    d.fit()
    settle()
    d.grab().save(os.environ["SKETCH_SHOT"])
d.dirty = False
d.close()
d, sk = keep, keep.sketch

print("[9] move, rotate, link to targets, Tab")
tpl5 = ST.make_template(doc, label="Edit")
d5 = NodeDesigner(tpl5)
d5.resize(1500, 850)
d5.show()
settle()
keep, d, sk = d, d5, d5.sketch
sk.set_tool("rect")
click(1.0, 1.0)
click(3.0, 2.0)
settle()


def corners():
    pts = [SK.point_xy(sk.shown, p) for p in sk.shown["figures"][0]["points"]]
    return (round(min(p[0] for p in pts), 3), round(min(p[1] for p in pts), 3),
            round(max(p[0] for p in pts), 3), round(max(p[1] for p in pts), 3))


sk.select([("f", sk.shown["figures"][0]["name"])])
sk.set_tool("move")
check(sk.op["stage"] == "base", "the selection is taken into Move")
click(1.0, 1.0)                                  # a corner: end snap
d._on_move(Ev(d, 4.0, 1.0), 4.0, -1.0)
click(4.0, 1.0)
settle()
check(corners() == (4.0, 1.0, 6.0, 2.0) and sk.tool == "select", "moved %s" % (corners(),))
sk.set_tool("move")
click(4.0, 1.0)
d._on_move(Ev(d, 4.0, 3.0), 4.0, -3.0)
check(sk.type_motion("500"), "typed distance toward the cursor")
settle()
check(corners() == (4.0, 1.5, 6.0, 2.5), "moved by 500 mm up %s" % (corners(),))
sk.set_tool("rotate")
click(4.0, 1.5)
click(6.0, 1.5)
click(4.0, 3.5)
settle()
check(corners() == (3.0, 1.5, 4.0, 3.5), "quarter turn about a corner %s" % (corners(),))
check(len(sk.shown["constraints"]) == 4, "horizontal and vertical swapped, not lost")
sk.copy_mode = True
sk.set_tool("move")
click(3.0, 1.5)
check(sk.type_motion("2000; 0"), "dn; dz")
settle()
check(len(sk.shown["figures"]) == 2 and corners() == (3.0, 1.5, 4.0, 3.5), "a copy is made")
sk.copy_mode = False
sk.set_tool("select")
# link the middle of a side to a new level, a corner to a new offset
sk.start_link("elevation")
click(3.5, 1.5)
settle()
links = [c for c in sk.shown["constraints"] if c["type"] == "on_target"]
check(len(links) == 1 and "level" in d.asm["targets"], "the middle of a side on a level %s" % links)
check(any(c["type"] == "midpoint" for c in sk.shown["constraints"]), "held in the middle")
sk.set_tool("select")
sk.start_link("offset")
click(3.0, 3.5)
settle()
check("offset" in d.asm["targets"] and abs(d.asm["targets"]["offset"]["default"] - 3.0) < 1e-6,
      "a corner on an offset")
from InfraSolids import GraphEdit as GE
d.push(GE.set_target(d.asm, "level", default=1.0), "level lowered")
d.refresh()
settle()
check(abs(corners()[1] - 1.0) < 1e-6, "the side follows the level %s" % (corners(),))
for start in (MODE_DRAW, MODE_NODES):
    d.set_mode(start)
    d._tab_shortcut.activated.emit()
    check(d.mode == MODE_TEST, "Tab opens the test from " + start)
    d._tab_shortcut.activated.emit()
    check(d.mode == start, "and back to " + start)
d.dirty = False
d.close()
d, sk = keep, keep.sketch

print("[6] save and open again")
d.save()
saved = SK.signature(d.asm["sketch"])
d.close()
d2 = NodeDesigner(tpl)
d2.resize(1500, 850)
d2.show()
settle()
check(d2.mode == MODE_DRAW and SK.signature(d2.asm["sketch"]) == saved, "the drawing is kept")
check(not d2.dirty, "nothing changed by opening")

if "--shot" in os.environ.get("SKETCH_ARGS", ""):
    d2.sketch.select([("f", "Body")])
    d2.refresh()
    d2.fit()
    settle()
    d2.grab().save(os.environ["SKETCH_SHOT"])
d2.close()

if FAILS:
    print("FAILURES: %d" % len(FAILS))
    sys.stdout.flush()
    sys.exit(1)
print("ALL CHECKS PASSED")
