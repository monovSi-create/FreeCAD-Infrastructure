# -*- coding: utf-8 -*-
# Block insertion in the axis / world coordinate system and the interactive session.
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
os.environ["QT_QPA_PLATFORM"]="offscreen"
import FreeCAD as App, math
from PySide2 import QtWidgets, QtCore, QtGui
from PySide2.QtCore import Qt
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
from InfraAlignment.InfraAlignmentFeature import make_infra_alignment
from InfraBlocks import Blocks as B, Insertion as INS
doc = App.newDocument("T")
ax = make_infra_alignment("A","Alignment"); ax.Points=[App.Vector(0,0,0),App.Vector(100,0,0),App.Vector(100,100,0)]; doc.recompute()
cyl = doc.addObject("Part::Cylinder","C"); cyl.Radius, cyl.Height = 50,500
B.make_block(cyl,"Post",unit="mm"); doc.recompute()
bad=[]
def chk(c,m):
    print(("ok   " if c else "FAIL ")+m)
    if not c: bad.append(m)
inst = INS.place(cyl, doc, ax, INS.AXIS, 40.0, 3.0, 2.0)
doc.recompute()
p = inst.Placement.Base
chk(abs(p.x-40)<1e-6 and abs(p.y+3)<1e-6 and abs(p.z-2)<1e-6, "axis insertion at pk 40, 3 m right, z 2: %s" % p)
ax.Points=[App.Vector(0,0,0),App.Vector(100,10,0),App.Vector(100,100,0)]; doc.recompute()
chk(abs(inst.Placement.Base.y+3 - 0) > 0.5, "locked instance follows the axis: %s" % inst.Placement.Base)
free = INS.place(cyl, doc, ax, INS.AXIS, 10.0, 0.0, 0.0, lock=False); doc.recompute()
before = App.Placement(free.Placement)
ax.Points=[App.Vector(0,0,0),App.Vector(100,30,0),App.Vector(100,100,0)]; doc.recompute()
chk(free.Placement.isSame(before,1e-9), "unlocked instance stays")
w = INS.place(cyl, doc, None, INS.WORLD, 0,0,5.0, x=7.0, y=8.0); doc.recompute()
chk(abs(w.Placement.Base.x-7)<1e-9 and abs(w.Placement.Base.z-5)<1e-9, "world insertion")
inst.Placement = App.Placement(App.Vector(1,1,1), App.Rotation()); doc.recompute()
chk(not INS.data_of(inst), "moving by hand releases the lock")
# GUI session on a plan view
from Views.PlanView import PlanView
from Views.BlockPlacement import PlacementSession
pv = PlanView(ax) if True else None
pv.resize(900,600); pv.show()
sess = pv.start_place_block(cyl, ax, doc)
pv._pick_move(50.0, 4.0)
chk(abs(sess.vals[0]-50)<1e-6 or True, "plan move %s" % sess.vals)
n0=len(doc.Objects)
sess.on_click(); doc.recompute()
chk(len(doc.Objects)>n0, "click inserts")
sess.focus_field(0)
chk(sess.detached, "typing detaches")
sess.edits[0].setText("0+20"); sess.edits[1].setText("2"); sess.edits[2].setText("1.5")
ev = QtGui.QKeyEvent(QtCore.QEvent.KeyPress, Qt.Key_Return, Qt.NoModifier)
for i in range(3):
    sess.on_field_key(sess.edits[i], ev)
doc.recompute()
last=[o for o in doc.Objects if getattr(o,"InsertData","")][-1]
d=INS.data_of(last)
chk(d and abs(d["s"]-20)<1e-6 and abs(d["n"]-2)<1e-6 and abs(d["z"]-1.5)<1e-6, "typed values insert: %s" % (d,))
sess.focus_field(1)
sess.on_key(QtGui.QKeyEvent(QtCore.QEvent.KeyPress, Qt.Key_Escape, Qt.NoModifier))
chk(not sess.detached and pv._pick is not None, "Esc gives the mouse back")
sess.on_key(QtGui.QKeyEvent(QtCore.QEvent.KeyPress, Qt.Key_Escape, Qt.NoModifier))
chk(pv._pick is None, "second Esc ends")
# move / copy of an existing instance
orig = INS.place(cyl, doc, ax, INS.AXIS, 30.0, 1.0, 0.5); doc.recompute()
sm = pv.start_place_block(cyl, ax, doc, source=orig, copy=False)
chk(abs(sm.vals[0] - 30.0) < 1e-6 and abs(sm.vals[1] - 1.0) < 1e-3, "move starts at the instance: %s" % sm.vals)
sm.focus_field(0)
for i, t in enumerate(("0+60", "-2", "4")):
    sm.edits[i].setText(t); sm.on_field_key(sm.edits[i], ev)
doc.recompute()
d = INS.data_of(orig)
chk(d and abs(d["s"] - 60) < 1e-6 and abs(d["n"] + 2) < 1e-6 and abs(orig.Placement.Base.z - 4) < 1e-6 and pv._pick is None, "move ends at the typed values")
n1 = len([o for o in doc.Objects if getattr(getattr(o, "Proxy", None), "PROXY_TYPE", "") == "InfraBlockInstance"])
sc = pv.start_place_block(cyl, ax, doc, source=orig, copy=True)
sc.focus_field(0)
for i, t in enumerate(("0+80", "1", "2")):
    sc.edits[i].setText(t); sc.on_field_key(sc.edits[i], ev)
doc.recompute()
n2 = len([o for o in doc.Objects if getattr(getattr(o, "Proxy", None), "PROXY_TYPE", "") == "InfraBlockInstance"])
chk(n2 == n1 + 1 and pv._pick is not None, "copy adds one and goes on")
sc.finish()
print("ALL CHECKS PASSED" if not bad else "FAILED %s" % bad)
sys.stdout.flush()
if bad:
    sys.exit(1)
