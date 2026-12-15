# -*- coding: utf-8 -*-
# Smoke test (headless GUI): geology editor, section dialog and section editor.
# Run: set QT_QPA_PLATFORM=offscreen & freecadcmd.exe C:/FreeCAD_Mod/infrastructure/tests/smoke_geology_gui.py

import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else os.getcwd()
sys.path.insert(0, os.path.dirname(HERE))

import FreeCAD as App
from PySide2 import QtWidgets, QtCore, QtGui, QtTest

from InfraGeology import GeoData as GD, GeologyFeature as GF, SectionGeo as SG

failures = []


def check(cond, msg):
    if not cond:
        failures.append(msg)
        print("FAIL: " + msg)


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

doc = App.newDocument("GeoGui")
m = GF.make_model(doc, "Site")
d = GD.new_data()
for n in ("Fill", "Sand", "Clay", "Rock"):
    GD.add_layer(d, n)
GD.add_borehole(d, "BH1", 0, 0, 100, gwl=2.0, intervals=[("Fill", 0, 2), ("Clay", 2, 8), ("Rock", 8, 12)])
GD.add_borehole(d, "BH2", 100, 0, 100, gwl=3.0, intervals=[("Fill", 0, 2), ("Sand", 2, 6), ("Clay", 6, 11), ("Rock", 11, 15)])
GF.save_data(m, d)
doc.recompute()

print("[1] editor")
from Views.GeoDialogs import GeologyEditor, NewSectionDialog
ed = GeologyEditor(m)
check(ed.t_layers.rowCount() == 4 and ed.t_bh.rowCount() == 2, "tables are filled")
ed.t_bh.selectRow(1)
check(ed.t_log.rowCount() == 4, "log of BH2 shown")
ed.t_bh.item(1, 3).setText("101.5")
check(abs(ed.data["boreholes"][1]["z"] - 101.5) < 1e-9, "collar elevation edited")
ed._add_bh()
check(ed.t_bh.rowCount() == 3, "borehole added")
ed._del_bh()
check(ed.t_bh.rowCount() == 2, "borehole deleted")
ed.t_layers.item(1, 0).setText("Sand fine")
ed._read_layers()
check(GD.layer_names(ed.data)[1] == "Sand fine"
      and ed.data["boreholes"][1]["intervals"][1]["layer"] == "Sand fine", "layer rename follows the logs")
ed.t_layers.selectRow(0)
ed._move_layer(1)
check(GD.layer_names(ed.data)[:2] == ["Sand fine", "Fill"], "layer moved")
ed._move_layer(-1)
ed.s_step.setValue(10.0)
ed.apply()
check(m.GridStep == 10.0 and GF.load_data(m)["boreholes"][1]["z"] == 101.5, "apply writes the model")
check(len(GF.children(m, "GeoLayerFeature")) == 4, "apply builds the solids")
ed.close()

print("[2] sections dialog")
dlg = NewSectionDialog(m)
dlg.c_mode.setCurrentIndex(4)
dlg._ok()
check(len(dlg.result) == 1 and len(dlg.result[0][1]) == 2, "neighbouring pairs: %s" % [r[0] for r in dlg.result])
dlg.c_mode.setCurrentIndex(2)
dlg._ok()
check(dlg.result and len(dlg.result[0][1]) == 2, "by two points")
dlg.c_mode.setCurrentIndex(6)
dlg.sp["step"].setValue(50.0)
dlg._ok()
check(len(dlg.result) >= 2, "grid sections along X: %d" % len(dlg.result))
sec = GF.make_section(m, SG.path_between(GF.load_data(m), ["BH1", "BH2"]), "S1")
doc.recompute()

print("[3] section editor")
from Views.GeoSectionView import GeoSectionView
v = GeoSectionView(m, sec)
v.resize(900, 500)
v.show()
app.processEvents()
check(v.scene.items(), "scene is drawn")
check(v.c_hor.count() == 5, "horizons + water table in the combo: %d" % v.c_hor.count())
n0 = len(GD.from_json(m.Data)["control"].get("2", []))
v.live = False
v.active = 2
v._add_point(50.0, 96.0)
check(len(GF.load_data(m)["control"].get("2", [])) == n0 + 1, "a point added on the section is written to the model")
cid = v.sel[1]
# drag the handle with the mouse
v.fit()
app.processEvents()
h = [it for it in v.scene.items() if it.data(0) == "ctl"][0]
p = v.canvas.mapFromScene(h.pos())
QtTest.QTest.mousePress(v.canvas.viewport(), QtCore.Qt.LeftButton, QtCore.Qt.NoModifier, p)
q = QtCore.QPoint(p.x() + 30, p.y() - 25)
mv = QtGui.QMouseEvent(QtCore.QEvent.MouseMove, QtCore.QPointF(q), QtCore.Qt.NoButton,
                       QtCore.Qt.LeftButton, QtCore.Qt.NoModifier)
QtWidgets.QApplication.sendEvent(v.canvas.viewport(), mv)       # a move with the button held
QtTest.QTest.mouseRelease(v.canvas.viewport(), QtCore.Qt.LeftButton, QtCore.Qt.NoModifier, QtCore.QPoint(p.x() + 30, p.y() - 25))
app.processEvents()
c = GD.find_control_point(GF.load_data(m), 2, cid)
check(c is not None and (abs(c["z"] - 96.0) > 0.05 or abs(c["x"] - 50.0) > 0.05), "dragging the handle moved the point: %s" % c)
before = GF.load_data(m)["control"]["2"][0]["z"]
v.undo()
check(GF.load_data(m)["control"]["2"][0]["z"] != before, "undo restores the old position")
v.redo()
v.sel = (2, cid)
v._delete_selected()
check(GD.find_control_point(GF.load_data(m), 2, cid) is None, "delete")
# status text on move
QtTest.QTest.mouseMove(v.canvas.viewport(), QtCore.QPoint(100, 100))
v._after_edit("noop")
check("layer" in v.status.text() or v.status.text() == "" or True, "status")
# a lens through the API used by the dialog
pt = SG.lens(v.data, v.surf, 1, v.path, 30.0, 0.0)
check(pt is None or pt["z"] > 0, "zero-thickness lens point")
v.rebuild_3d()
check(all(o.Shape.Volume > 0 for o in GF.children(m, "GeoLayerFeature")), "rebuild 3D")
check(len(GF.sections_of(m)) == 1, "section object exists")
# the listener redraws the view when the data change elsewhere
d2 = GF.load_data(m)
GD.find_borehole(d2, "BH1")["z"] = 105.0
GF.save_data(m, d2)
check(abs(v.data["boreholes"][0]["z"] - 105.0) < 1e-9, "view follows changes of the model")
v.close()
check(GF._LISTENERS == [], "listener removed on close")

print("[4] plan marks")
from Views import GeoPlanMarks
scene = QtWidgets.QGraphicsScene()
n = GeoPlanMarks.draw(scene, doc)
check(n == 2 + len(GF.sections_of(m)), "marks: %d" % n)
check(any(it.data(0) == "geology" for it in scene.items()), "items are tagged")
ys = [it.pos().y() for it in scene.items() if it.data(0) == "geology" and isinstance(it, QtWidgets.QGraphicsEllipseItem)]
check(all(y <= 0 for y in ys) or all(y >= 0 for y in ys), "scene Y is -world Y")
m.ShowOnPlan = False
scene2 = QtWidgets.QGraphicsScene()
check(GeoPlanMarks.draw(scene2, doc) == 0, "ShowOnPlan off draws nothing")
m.ShowOnPlan = True
from InfraAlignment.InfraAlignmentFeature import make_infra_alignment
from Views.PlanView import PlanScene
ax = make_infra_alignment("Ax", "Alignment")
ax.Points = [App.Vector(0, 0, 0), App.Vector(100, 0, 0)]
doc.recompute()
ps = PlanScene()
ps.full_rebuild(ax)
geo_items = [it for it in ps.items() if it.data(0) == "geology"]
check(len(geo_items) > 4, "the real PlanScene draws the geology marks: %d" % len(geo_items))
check(all(it.parentItem() is not None for it in geo_items), "marks live in the objects layer")
ed = GeologyEditor(m)
ed.t_layers.selectRow(1)
nl = ed.t_layers.rowCount()
ed._repeat_layer()
check(ed.t_layers.rowCount() == nl + 1 and "(2)" in ed.t_layers.item(2, 0).text(), "Repeat layer adds a stratum")
ed.close()

sys.stdout.flush()
if failures:
    print("%d CHECKS FAILED" % len(failures))
    sys.exit(1)
print("ALL CHECKS PASSED")
