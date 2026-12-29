# -*- coding: utf-8 -*-
# Infrastructure Workbench - Views/SketchEditor.py
#
# The "Drawing" tab of the node designer: a sketcher for the section. Points,
# lines, rectangles, circles and arcs are drawn with the mouse; constraints and
# dimensions are set on the selection; figures are combined by boolean
# operations. The model is InfraSolids/Sketch.py, stored in asm["sketch"];
# every change goes through the designer's undo history.

import math
import re

from PySide2 import QtWidgets, QtCore, QtGui
from PySide2.QtCore import Qt
from PySide2.QtGui import QPen, QBrush, QColor, QFont

import FreeCAD as App

from InfraI18n import tr as _tr
from InfraI18n import combo as _combo
from InfraSolids import Assembly as AS
from InfraSolids import GraphEdit as GE
from InfraSolids import Sketch as SK
from InfraSolids import SketchTools as SKT
from InfraSolids import DimUI as DU
import InfraUnits as IU
from Views.TemplateDesigner import _fill_color, _fmt

_PX = 9.0
LINE = QColor(30, 80, 170)
SEL = QColor(240, 140, 0)
BAD = QColor(200, 30, 30)
DIM = QColor(120, 40, 140)
OTHER = QColor(150, 150, 150)

TOOLS = (("select", "Select"), ("point", "Point"), ("line", "Line"), ("rect", "Rectangle"),
         ("circle", "Circle"), ("arc", "Arc"), ("trim", "Trim"), ("move", "Move"),
         ("rotate", "Rotate"))
EDIT_TOOLS = ("move", "rotate")
# (target type, button) of the "link a point" commands
LINKS = (("offset", "To offset"), ("elevation", "To level"))

HINTS = {
    "select": "Click = select (again = unselect), empty space = clear; drag a point or a line.",
    "point": "Click = a named point (an anchor other elements can be hung on).",
    "line": "Click the points; click the first one to close; Enter / right button = open line. "
            "Shift = horizontal / vertical.",
    "rect": "Click two opposite corners.",
    "circle": "Click the centre, then a point of the circle.",
    "arc": "Click a straight side, then where the arc passes.",
    "trim": "Click the piece to remove: it is cut off at the nearest crossings.",
    "move": "Move (M): pick what to move, then a base point, then where it goes.",
    "rotate": "Rotate (R): pick what to turn, then the centre, a direction and the new direction.",
    "link": "Click a point, a centre, the middle of a line or a line: it follows the target. "
            "Right button = done.",
}
STEPS = {
    "select": "Click the objects; Enter / right button = done.",
    "base": "Click the base point.",
    "centre": "Click the centre of the turn.",
    "dest": "Click the new place, or type the distance (or: dn; dz). Shift = horizontal / vertical.",
    "ref": "Click the direction to turn from, or type the angle (degrees).",
    "angle": "Click the new direction, or type the angle (degrees). Shift = steps of 15.",
}

# constraint button: (type, label, tooltip)
CONSTRAINTS = (
    ("horizontal", "Horizontal", "Lines, or two points, on one level"),
    ("vertical", "Vertical", "Lines, or two points, one above the other"),
    ("coincide", "Coincide", "Make two points one"),
    ("fix", "Fix", "Lock the selected points where they are"),
    ("distance", "Length", "Length of a line or distance of two points"),
    ("dist_n", "Width", "Horizontal distance of two points"),
    ("dist_z", "Height", "Vertical distance of two points"),
    ("angle", "Angle", "Direction of a line, degrees from the horizontal"),
    ("slope", "Slope", "Rise over run of a line (0.02 = 2 %)"),
    ("radius", "Radius", "Radius of a circle or of an arc"),
    ("parallel", "Parallel", "Two lines stay parallel"),
    ("perpendicular", "Perpendicular", "Two lines stay at a right angle"),
    ("equal", "Equal", "Two lines of equal length"),
    ("tangent", "Tangent", "A line and a circle or an arc join smoothly"),
    ("on_line", "On line", "A point stays on a line"),
    ("midpoint", "Midpoint", "A point stays in the middle of a line"),
    ("symmetric", "Symmetric", "Two points mirrored about the axis of the section"),
    ("on_target", "On target", "A point follows a target: a level, a surface or an offset"),
)

BOOLEANS = (("union", "Union"), ("subtract", "Subtract"), ("exclude", "Exclude"),
            ("intersect", "Intersect"))

GLYPH = {"horizontal": "H", "vertical": "V", "parallel": "//", "perpendicular": "_|_",
         "equal": "=", "tangent": "T", "on_line": "on", "midpoint": "mid", "symmetric": "sym"}
PREFIX = {"distance": "", "dist_n": "w ", "dist_z": "h ", "angle": "a ", "slope": "i ",
          "radius": "R ", "on_target": "> "}
CON_NAMES = dict((t, label) for t, label, _tip in CONSTRAINTS)


class _ValueEdit(QtWidgets.QLineEdit):
    """The field a double click on a dimension opens over the drawing."""

    def __init__(self, parent, text):
        super().__init__(text, parent)
        self.setFixedWidth(max(90, self.fontMetrics().horizontalAdvance(text) + 24))
        self.selectAll()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.close()
            event.accept()
            return
        super().keyPressEvent(event)
        event.accept()

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        self.close()


class SketchEditor(QtCore.QObject):
    def __init__(self, designer):
        super().__init__(designer)
        self.d = designer
        self.tool = "select"
        self.sel = []               # ("p", id) ("s", figure, i) ("f", figure) ("c", id)
        self.chain = []             # points of the line being drawn
        self.first = None           # first click of a rectangle / circle
        self.arc_of = None          # (figure, segment) waiting for its arc
        self.drag = None            # (press pixel, start (n, z), point ids, circle)
        self.live = None            # the sketch while dragging
        self.shown = SK.empty()     # the sketch as solved and drawn
        self.sol = None
        self.made = []              # resulting figures (after booleans)
        self.problem = ""
        self._labels = []           # (constraint id, scene point)
        self._rubber = None
        self._mark = None
        self.snaps = True           # middles, crossings, points of lines
        self.found = None           # the snap of the last click / move
        self.dimensions = True      # sizes of all sides and circles on screen
        self.editor = None          # the value field on the drawing
        self._locks = []            # (dimension, scene point, pixel box)
        self._values = []           # the same for the value texts
        self._readout = None        # size of what is being drawn
        self.op = None              # the running Move / Rotate
        self.copy_mode = False      # Move / Rotate leave the originals
        self.link_target = None     # the target the "link" tool puts points on

    # ================================================================ model
    def env(self):
        if self.d._timer.isActive():     # a parameter was just changed
            self.d.evaluate()
        r = self.d.result
        return dict(r["env"]) if r else {}

    def targets(self):
        out = {}
        for name, decl in (self.d.asm.get("targets") or {}).items():
            fn = self.d._fns.get(name)
            if fn is None:
                try:
                    value = float(AS.eval_expr(decl.get("default", 0.0), self.env()))
                except AS.ExprError:
                    value = 0.0
                fn = lambda _n, v=value: v
            out[name] = (fn, decl.get("type", "surface"))
        return out

    def solve(self):
        sk = SK.normalized(self.d.asm.get("sketch"))
        self.problem, self.made = "", []
        try:
            self.sol = SK.solve(sk, self.env(), targets=self.targets(), want_dof=True)
            self.shown = SK.apply_solution(sk, self.sol)
            self.made = SK.shapes(sk, self.env(), solution=self.sol)[1]
            if self.sol.bad:
                self.problem = _tr("The constraints contradict each other (red).")
        except SK.SketchError as e:
            self.sol, self.shown, self.problem = None, sk, str(e)
        self._drop_stale()

    def _drop_stale(self):
        sk = self.shown
        figs = {f["name"]: f for f in sk["figures"]}
        cons = {c["id"] for c in sk["constraints"]}

        def alive(item):
            if item[0] == "p":
                return item[1] == SK.ORIGIN or item[1] in sk["points"]
            if item[0] == "c":
                return item[1] in cons
            f = figs.get(item[1])
            if f is None:
                return False
            return item[0] == "f" or item[2] < self._segments(f)
        self.sel = [i for i in self.sel if alive(i)]
        self.chain = [p for p in self.chain if p == SK.ORIGIN or p in sk["points"]]

    def commit(self, sk, message="", params=None, targets=None):
        a = dict(self.d.asm)
        a["sketch"] = sk
        if targets is not None:
            a["targets"] = targets
        if params is not None:
            a["params"] = params
        a = GE.normalized(a)
        GE.sync_sketch_node(a)
        self.d.push(a, message)
        self.d.evaluate()
        self.solve()

    def attempt(self, fn, message=""):
        """commit(fn()), a refused operation is told in the status line."""
        try:
            sk = fn()
        except (SK.SketchError, GE.EditError, ValueError, KeyError) as e:
            self.d.set_status(str(e))
            self.d.refresh_later()
            return False
        self.commit(sk, message)
        return True

    def cancel(self):
        """Drop whatever is half done."""
        sk = self.shown
        loose = [p for p in self.chain if p != SK.ORIGIN]
        self.chain, self.first, self.arc_of, self.drag, self.live = [], None, None, None, None
        self.op = None
        self._set_rubber(None)
        self._set_mark(None)
        self._set_readout(None)
        self.close_editor()
        if loose:
            trimmed = SK._prune(SK.normalized(sk), set(loose))
            if len(trimmed["points"]) != len(sk["points"]):
                self.commit(trimmed)

    def set_tool(self, tool):
        self.cancel()
        self.tool = tool
        if tool not in EDIT_TOOLS:
            self.sel = []
        for name, act in getattr(self, "_tool_actions", {}).items():
            act.setChecked(name == tool)
        self.d.set_status(_tr(HINTS[tool]))
        if tool in EDIT_TOOLS:
            self.op = {"stage": "select", "base": None, "ref": None, "at": None}
            if self.moving_ids():
                self._stage("base" if tool == "move" else "centre")
            else:
                self.sel = []
                self._stage("select")
        self.d.refresh_later()

    # ================================================================ toolbar
    def toolbar(self):
        box = QtWidgets.QWidget()
        v = QtWidgets.QVBoxLayout(box)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        tb = QtWidgets.QToolBar()
        group = QtWidgets.QActionGroup(tb)
        self._tool_actions = {}
        for name, label in TOOLS:
            act = tb.addAction(_tr(label))
            act.setCheckable(True)
            act.setToolTip(_tr(HINTS[name]))
            act.triggered.connect(lambda _c=False, n=name: self.set_tool(n))
            group.addAction(act)
            self._tool_actions[name] = act
        self._tool_actions["select"].setChecked(True)
        act = tb.addAction(_tr("Copy"))
        act.setCheckable(True)
        act.setToolTip(_tr("Move / Rotate make copies of the figures and keep the originals "
                           "(or hold Ctrl on the last click)"))
        act.toggled.connect(lambda on: setattr(self, "copy_mode", on))
        tb.addSeparator()
        for op, label in BOOLEANS:
            act = tb.addAction(_tr(label), lambda op=op: self.boolean(op))
            act.setToolTip(_tr("Select two or more figures: the first one is changed by the others"))
        tb.addSeparator()
        act = tb.addAction(_tr("Fillet"), lambda: self.fillet())
        act.setToolTip(_tr("Round the selected corner"))
        act = tb.addAction(_tr("Chamfer"), lambda: self.chamfer())
        act.setToolTip(_tr("Cut off the selected corner"))
        tb.addAction(_tr("Delete"), self.delete_selection)
        tb.addSeparator()
        act = tb.addAction(_tr("Snaps"))
        act.setCheckable(True)
        act.setChecked(self.snaps)
        act.setToolTip(_tr("Catch middles, crossings and points of lines while drawing"))
        act.toggled.connect(lambda on: setattr(self, "snaps", on))
        act = tb.addAction(_tr("Dimensions"))
        act.setCheckable(True)
        act.setChecked(self.dimensions)
        act.setToolTip(_tr("Show the size of every side and circle; double click = type a value, "
                           "padlock = fix it"))
        act.toggled.connect(self.show_dimensions)
        act = tb.addAction(_tr("From sketch..."), lambda: self.import_dialog())
        act.setToolTip(_tr("Copy the geometry of a Sketcher sketch into the drawing"))
        v.addWidget(tb)
        tb = QtWidgets.QToolBar()
        for ctype, label, tip in CONSTRAINTS:
            act = tb.addAction(_tr(label), lambda t=ctype: self.constrain(t))
            act.setToolTip(_tr(tip))
        tb.addSeparator()
        for kind, label in LINKS:
            button = QtWidgets.QToolButton()
            button.setText(_tr(label))
            button.setPopupMode(QtWidgets.QToolButton.InstantPopup)
            button.setToolTip(_tr("Put points on a target: they follow it at every station"))
            menu = QtWidgets.QMenu(button)
            menu.aboutToShow.connect(lambda m=menu, k=kind: self._fill_link_menu(m, k))
            button.setMenu(menu)
            tb.addWidget(button)
        v.addWidget(tb)
        return box

    # ================================================================ geometry
    @staticmethod
    def _segments(fig):
        if fig["type"] != "polygon":
            return 0
        return len(fig["points"]) if fig.get("closed", True) else len(fig["points"]) - 1

    def _fig(self, name):
        return SK.figure(self.shown, name)

    def segment_ids(self, name, i):
        ids = self._fig(name)["points"]
        return ids[i], ids[(i + 1) % len(ids)]

    def segment_path(self, sk, fig, i):
        ids = fig["points"]
        a, b = SK.point_xy(sk, ids[i]), SK.point_xy(sk, ids[(i + 1) % len(ids)])
        mid = (fig.get("arcs") or {}).get(str(i))
        return SK.arc_points(a, SK.point_xy(sk, mid), b) if mid else [a, b]

    def _tol(self):
        return _PX / (abs(self.d.canvas.transform().m11()) or 1.0)

    def hit_point(self, n, z, skip=()):
        best, dist = None, self._tol()
        pts = [(SK.ORIGIN, (0.0, 0.0))] + [(i, (p["n"], p["z"]))
                                           for i, p in self.shown["points"].items()]
        for pid, (pn, pz) in pts:
            d = math.hypot(pn - n, pz - z)
            if d <= dist and pid not in skip:
                best, dist = pid, d
        return best

    def hit_segment(self, n, z):
        best, dist = None, self._tol()
        for f in self.shown["figures"]:
            if f["type"] == "circle":
                cn, cz = SK.point_xy(self.shown, f["center"])
                d = abs(math.hypot(n - cn, z - cz) - f["radius"])
                if d <= dist:
                    best, dist = ("f", f["name"]), d
                continue
            for i in range(self._segments(f)):
                path = self.segment_path(self.shown, f, i)
                for a, b in zip(path, path[1:]):
                    d = _distance((n, z), a, b)
                    if d <= dist:
                        best, dist = ("s", f["name"], i), d
        return best

    def hit_label(self, pos):
        for cid, at, box in self._labels:
            p = self.d.canvas.mapFromScene(at)
            if box.contains(pos.x() - p.x(), pos.y() - p.y()):
                return cid
        return None

    def hit_figure(self, n, z):
        """A figure whose inside was clicked (the smallest one)."""
        best, area = None, None
        for f in self.shown["figures"]:
            if f["type"] == "polygon" and not f.get("closed", True):
                continue
            try:
                pts = SK.outline(self.shown, f)[0]
            except SK.SketchError:
                continue
            if _inside((n, z), pts):
                a = abs(AS.polygon_area(pts))
                if area is None or a < area:
                    best, area = ("f", f["name"]), a
        return best

    def snap(self, n, z, shift=False):
        """(point id or None, n, z) for a click while drawing."""
        self.found = None
        pid = self.hit_point(n, z)
        if pid is not None:
            return (pid,) + SK.point_xy(self.shown, pid)
        if self.snaps and not shift:
            self.found = SKT.snap(self.shown, n, z, self._tol())
            if self.found is not None:
                return None, round(self.found[1][0], 6), round(self.found[1][1], 6)
        if shift and self.chain:
            pn, pz = SK.point_xy(self.shown, self.chain[-1])
            if abs(n - pn) > abs(z - pz):
                z = pz
            else:
                n = pn
        return None, round(n, 2), round(z, 2)

    def _held(self, sk, pid, found):
        """Keep a point made by a snap where it was caught."""
        return SKT.hold_snap(sk, pid, found) if found else sk

    # ================================================================ drawing tools
    def add_point(self, n, z):
        """The Point tool: a named point."""
        k = 1
        while "P%d" % k in SK.point_names(self.shown) + SK.figure_names(self.shown):
            k += 1

        found = self.found

        def fn():
            sk, pid = SK.add_point(self.shown, n, z, name="P%d" % k)
            sk = self._held(sk, pid, found)
            self.sel = [("p", pid)]
            return sk
        return self.attempt(fn, _tr("Point added."))

    def line_click(self, n, z, shift=False):
        pid, n, z = self.snap(n, z, shift)
        if self.chain and pid == self.chain[0] and len(self.chain) >= 3:
            return self.finish_line(True)
        if pid is not None and pid in self.chain:
            return False
        flat = None
        if pid is None:
            if shift and self.chain:
                pn, pz = SK.point_xy(self.shown, self.chain[-1])
                flat = "horizontal" if z == pz else "vertical"
            sk, pid = SK.add_point(self.shown, n, z)
            if flat:
                sk["constraints"].append({"id": _next_con(sk), "type": flat,
                                          "refs": [self.chain[-1], pid]})
            sk = self._held(sk, pid, self.found)
            self.chain.append(pid)
            self.commit(sk)
        else:
            self.chain.append(pid)
            self.d.redraw()
        self.d.set_status(_tr(HINTS["line"]))
        return True

    def finish_line(self, closed):
        chain, self.chain = self.chain, []
        self._set_rubber(None)
        if len(chain) < (3 if closed else 2):
            self.chain = chain
            self.cancel()
            return False

        def fn():
            sk, name = SK.add_polygon(self.shown, chain, closed=closed)
            self.sel = [("f", name)]
            return sk
        return self.attempt(fn, _tr("Figure added."))

    def rectangle(self, a, b, held=(None, None)):
        (ida, an, az), (idb, bn, bz) = a, b
        if abs(an - bn) < 1e-6 or abs(az - bz) < 1e-6:
            self.d.set_status(_tr("A rectangle needs a width and a height."))
            return False

        def fn():
            sk, ids = self.shown, []
            for pid, n, z in ((ida, an, az), (None, bn, az), (idb, bn, bz), (None, an, bz)):
                if pid is None:
                    sk, pid = SK.add_point(sk, n, z)
                ids.append(pid)
            sk, name = SK.add_polygon(sk, ids)
            for pid, was, found in ((ids[0], ida, held[0]), (ids[2], idb, held[1])):
                if was is None:
                    sk = self._held(sk, pid, found)
            for k in range(4):
                sk["constraints"].append({"id": _next_con(sk),
                                          "type": "vertical" if k % 2 else "horizontal",
                                          "refs": [ids[k], ids[(k + 1) % 4]]})
            self.sel = [("f", name)]
            return sk
        return self.attempt(fn, _tr("Figure added."))

    def circle(self, center, radius, held=None):
        pid, n, z = center

        def fn():
            sk, c = self.shown, pid
            if c is None:
                sk, c = SK.add_point(sk, n, z)
                sk = self._held(sk, c, held)
            sk, name = SK.add_circle(sk, c, round(radius, 3))
            self.sel = [("f", name)]
            return sk
        return self.attempt(fn, _tr("Figure added."))

    def arc_click(self, n, z):
        if self.arc_of is None:
            hit = self.hit_segment(n, z)
            if hit is None or hit[0] != "s":
                self.d.set_status(_tr(HINTS["arc"]))
                return False
            self.arc_of = hit[1:]
            self.sel = [hit]
            self.d.redraw()
            return True
        name, i = self.arc_of
        self.arc_of = None
        self._set_rubber(None)
        return self.attempt(lambda: SK.set_arc(self.shown, name, i, (round(n, 3), round(z, 3))),
                            _tr("Arc added."))

    # ================================================================ selection
    def toggle(self, item):
        if item in self.sel:
            self.sel.remove(item)
        else:
            self.sel.append(item)
        self.d.refresh_later()
        self.d.redraw()

    def select(self, items):
        self.sel = list(items)
        self.d.refresh_later()
        self.d.redraw()

    def _picked(self):
        """(point ids, segments as point pairs, figure names, constraint ids)."""
        points = [i[1] for i in self.sel if i[0] == "p"]
        segs = [self.segment_ids(i[1], i[2]) for i in self.sel if i[0] == "s"]
        figs = [i[1] for i in self.sel if i[0] == "f"]
        cons = [i[1] for i in self.sel if i[0] == "c"]
        return points, segs, figs, cons

    def selected_figures(self):
        out = []
        for i in self.sel:
            if i[0] in ("f", "s") and i[1] not in out:
                out.append(i[1])
        return out

    # ================================================================ constraints
    def constraint_refs(self, ctype):
        """The reference lists `ctype` can be made from the selection."""
        points, segs, figs, _cons = self._picked()
        if ctype in ("horizontal", "vertical", "distance", "dist_n", "dist_z", "angle", "slope"):
            if segs and not points:
                return [list(s) for s in segs]
            if len(points) == 2 and not segs:
                return [points]
        elif ctype == "symmetric" and len(points) == 2:
            return [points]
        elif ctype in ("parallel", "perpendicular", "equal") and len(segs) >= 2:
            return [list(segs[0]) + list(s) for s in segs[1:]]
        elif ctype in ("on_line", "midpoint") and len(points) == 1 and len(segs) == 1:
            return [points + list(segs[0])]
        elif ctype == "on_target" and points:
            return [[p] for p in points if p != SK.ORIGIN]
        elif ctype == "radius":
            out = [[f] for f in figs if self._fig(f)["type"] == "circle"]
            for item in self.sel:
                if item[0] == "s":
                    mid = (self._fig(item[1]).get("arcs") or {}).get(str(item[2]))
                    if mid:
                        a, b = self.segment_ids(item[1], item[2])
                        out.append([a, mid, b])
            return out
        return []

    def tangent_refs(self):
        """[(points, circle name or None)] from a straight side and a circle
        or an arc."""
        lines, arcs, circles = [], [], []
        for item in self.sel:
            if item[0] == "s":
                mid = (self._fig(item[1]).get("arcs") or {}).get(str(item[2]))
                a, b = self.segment_ids(item[1], item[2])
                if mid:
                    arcs.append([a, mid, b])
                else:
                    lines.append([a, b])
            elif item[0] == "f" and self._fig(item[1])["type"] == "circle":
                circles.append(item[1])
        if len(lines) == 1 and len(circles) + len(arcs) == 1:
            return [(lines[0], circles[0])] if circles else [(lines[0] + arcs[0], None)]
        return []

    def fillet(self, radius=None):
        points = [p for p in self._picked()[0] if p != SK.ORIGIN]
        if len(points) != 1:
            self.d.set_status(_tr("Select one corner point."))
            return False
        if radius is None:
            radius, ok = QtWidgets.QInputDialog.getText(
                self.d, _tr("Fillet"), _tr("Radius, %s (number or parameter):") % DU.unit(),
                text=IU.fmt_dim(0.2))
            if not ok:
                return False
            radius = self._stored(radius)
        text = str(radius).strip()
        try:
            value = float(text.replace(",", "."))
        except ValueError:
            value = text

        def fn():
            sk = SKT.fillet(self.shown, points[0], value, self.env(), self.targets())
            self.sel = []
            return sk
        return self.attempt(fn, _tr("Corner rounded."))

    def chamfer(self, size=None):
        """Chamfer the selected corner. size: "d" or "d1; d2" (metres or
        expressions) - d1 along the side before the corner."""
        points = [p for p in self._picked()[0] if p != SK.ORIGIN]
        if len(points) != 1:
            self.d.set_status(_tr("Select one corner point."))
            return False
        if size is None:
            text, ok = QtWidgets.QInputDialog.getText(
                self.d, _tr("Chamfer"),
                _tr("Distance from the corner, %s (or two: d1; d2):") % DU.unit(),
                text=IU.fmt_dim(0.2))
            if not ok:
                return False
            parts = [self._stored(t) for t in text.split(";") if t.strip()]
        else:
            parts = [t.strip() for t in str(size).split(";") if t.strip()]
        values = []
        for part in parts:
            try:
                values.append(float(str(part).replace(",", ".")))
            except ValueError:
                values.append(part)
        if len(values) not in (1, 2):
            self.d.set_status(_tr("A number is expected."))
            return False

        def fn():
            sk = SKT.chamfer(self.shown, points[0], *values, env=self.env(),
                             targets=self.targets())
            self.sel = []
            return sk
        return self.attempt(fn, _tr("Corner cut off."))

    def trim_click(self, n, z):
        hit = self.hit_segment(n, z)
        self._set_rubber(None)
        if hit is None:
            self.d.set_status(_tr(HINTS["trim"]))
            return False
        seg = hit[2] if hit[0] == "s" else None
        return self.attempt(lambda: SKT.trim(self.shown, hit[1], seg, (n, z)), _tr("Trimmed."))

    def import_dialog(self):
        from InfraSolids import SketchImport as SI
        found = [(o, d) for d in App.listDocuments().values() for o in SI.sketches(d)]
        if not found:
            self.d.set_status(_tr("No sketch in the open documents: make one in the Sketcher "
                                  "workbench."))
            return False
        dlg = QtWidgets.QDialog(self.d)
        dlg.setWindowTitle(_tr("From sketch..."))
        form = QtWidgets.QFormLayout(dlg)
        which = QtWidgets.QListWidget()
        for o, doc in found:
            which.addItem("%s  (%s)" % (o.Label, doc.Label))
        which.setCurrentRow(0)
        form.addRow(which)
        units = _combo()
        units.addItem(_tr("real size: 1000 mm = 1 m"), SI.MM)
        units.addItem(_tr("1 mm of the sketch = 1 m"), SI.METRES)
        form.addRow(_tr("Scale"), units)
        buttons = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Ok
                                             | QtWidgets.QDialogButtonBox.Cancel)
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        form.addRow(buttons)
        if dlg.exec_() != QtWidgets.QDialog.Accepted:
            return False
        return self.import_sketch(found[which.currentRow()][0],
                                  units.itemData(units.currentIndex()))

    def import_sketch(self, obj, unit):
        from InfraSolids import SketchImport as SI
        self.cancel()
        try:
            sk, params, rep = SI.read(obj, self.shown, self.d.asm.get("params") or {}, unit,
                                      self.env())
        except SK.SketchError as e:
            self.d.set_status(str(e))
            return False
        self.sel = []
        text = _tr("Imported: %d figures, %d constraints, %d parameters; %d constraints were "
                   "not carried over.") % (len(rep["figures"]), rep["constraints"],
                                           len(rep["params"]), rep["dropped"])
        if rep["skipped"]:
            text += " " + _tr("%d curves of other kinds were skipped.") % rep["skipped"]
        self.commit(sk, text, params)
        self.d.fit()
        return True

    def constrain(self, ctype, value=None):
        points = self._picked()[0]
        if ctype == "coincide":
            if len(points) != 2:
                self.d.set_status(_tr("Select two points."))
                return False
            keep, other = points

            def fn():
                sk = SK.merge_points(self.shown, keep, other)
                self.sel = []
                return sk
            return self.attempt(fn, _tr("Points joined."))
        if ctype == "fix":
            pids = [p for p in points if p != SK.ORIGIN]
            if not pids:
                self.d.set_status(_tr("Select points."))
                return False
            sk = SK.normalized(self.shown)
            lock = not all(sk["points"][p].get("fixed") for p in pids)
            for p in pids:
                if lock:
                    sk["points"][p]["fixed"] = True
                else:
                    sk["points"][p].pop("fixed", None)
            self.commit(sk, _tr("Fixed.") if lock else _tr("Released."))
            return True
        circles = []
        if ctype == "tangent":
            pairs = self.tangent_refs()
            refs, circles = [p[0] for p in pairs], [p[1] for p in pairs]
        else:
            refs = self.constraint_refs(ctype)
        if not refs:
            tip = next(t for c, _l, t in CONSTRAINTS if c == ctype)
            self.d.set_status(_tr("Select first: %s") % _tr(tip))
            return False
        if ctype == "on_target" and value is None:
            value = self._ask_target()
            if value is None:
                return False
        made = []

        def fn():
            sk = self.shown
            for k, r in enumerate(refs):
                sk, cid = SK.add_constraint(sk, ctype, r, value, env=self.env(),
                                            targets=self.targets(),
                                            circle=circles[k] if circles else None)
                made.append(cid)
            return sk
        if not self.attempt(fn, _tr("Constraint added.")):
            return False
        if SK.CONSTRAINTS[ctype][1]:        # type its value right away
            self.select([("c", made[-1])])
        return True

    def _ask_target(self):
        names = list(self.d.asm.get("targets") or {})
        if not names:
            self.d.set_status(_tr("Add a target first (the table on the left)."))
            return None
        name, ok = QtWidgets.QInputDialog.getItem(
            self.d, _tr("On target"), _tr("Target:"), names, 0, False)
        return name if ok else None

    # -- millimetres: the drawing is stored in metres, read and typed in mm --
    def _show(self, value, kind=DU.LEN):
        if value is None or value == "" or kind != DU.LEN:
            return value
        return DU.show(self.d.asm, value, kind)

    def _stored(self, text, kind=DU.LEN):
        """A typed text as the drawing keeps it: a number or an expression."""
        text = str(text).strip()
        try:
            value = float(text.replace(",", "."))
        except ValueError:
            value = text
        if not text or kind != DU.LEN:
            return value
        return DU.read(self.d.asm, value, kind)

    def set_value(self, cid, text, name=None):
        text = str(text).strip()
        try:
            value = float(text.replace(",", "."))
        except ValueError:
            value = text
        return self.attempt(lambda: SK.set_value(self.shown, cid, value, name, env=self.env(),
                                                 targets=self.targets()))

    # ================================================================ dimensions
    def show_dimensions(self, on):
        self.dimensions = bool(on)
        self.d.redraw()

    def free_dimensions(self, sk):
        """[(type, refs, value)] of the sizes nothing fixes yet."""
        done = set()
        for c in sk["constraints"]:
            if c["type"] in ("distance", "dist_n", "dist_z"):
                done.add(frozenset(c["refs"]))
            elif c["type"] == "radius":
                done.add(frozenset(c["refs"]))
        out = []
        for f in sk["figures"]:
            if f["type"] == "circle":
                if frozenset([f["name"]]) not in done:
                    out.append(("radius", [f["name"]], f["radius"]))
                continue
            for i in range(self._segments(f)):
                ids = f["points"]
                a, b = ids[i], ids[(i + 1) % len(ids)]
                mid = (f.get("arcs") or {}).get(str(i))
                if mid:
                    if frozenset([a, mid, b]) in done:
                        continue
                    c = SK.circle_through(*(SK.point_xy(sk, p) for p in (a, mid, b)))
                    if c:
                        out.append(("radius", [a, mid, b], c[2]))
                elif frozenset([a, b]) not in done:
                    p, q = SK.point_xy(sk, a), SK.point_xy(sk, b)
                    out.append(("distance", [a, b], math.hypot(q[0] - p[0], q[1] - p[1])))
        return out

    def _hit_box(self, boxes, pos):
        for key, at, box in reversed(boxes):
            p = self.d.canvas.mapFromScene(at)
            if box.contains(pos.x() - p.x(), pos.y() - p.y()):
                return key
        return None

    def _constraint(self, cid):
        return next(c for c in self.shown["constraints"] if c["id"] == cid)

    def toggle_lock(self, key):
        """Padlock of a dimension: fix the size it has, or free it."""
        if key[0] == "c":
            return self.attempt(lambda: SK.delete(self.shown, constraints=[key[1]]),
                                _tr("The size is free."))
        _kind, ctype, refs = key
        return self.attempt(lambda: SK.add_constraint(
            self.shown, ctype, list(refs), env=self.env(), targets=self.targets())[0],
            _tr("The size is fixed."))

    def type_value(self, key, text):
        """A value typed on a dimension: it is set and fixed."""
        text = str(text).strip()
        if not text:
            return False
        try:
            value = float(text.replace(",", "."))
        except ValueError:
            value = text
        if key[0] == "c":
            con = self._constraint(key[1])
            if con["type"] in ("dist_n", "dist_z") and isinstance(value, float) \
                    and SK.current_value(self.shown, con["type"], con["refs"]) < 0:
                value = -abs(value)     # the typed size keeps the side it is on
            return self.set_value(key[1], value)
        _kind, ctype, refs = key
        return self.attempt(lambda: SK.add_constraint(
            self.shown, ctype, list(refs), value, env=self.env(), targets=self.targets())[0],
            _tr("The size is fixed."))

    def double_click(self, pos):
        """Open the value field of the dimension at a viewport position."""
        key = self._hit_box(self._values, pos)
        if key is None:
            return False
        if key[0] == "c":
            value = self._constraint(key[1]).get("value")
            if isinstance(value, float):
                value = round(abs(value) if self._constraint(key[1])["type"] in
                              ("dist_n", "dist_z") else value, 4)
            ctype = self._constraint(key[1])["type"]
            text = _fmt(self._show(value, DU.kind_of_constraint(ctype)))
        else:
            current = dict((tuple(r), v) for _t, r, v in self.free_dimensions(self.shown))
            ctype = key[1]
            text = IU.fmt_dim(current.get(tuple(key[2]), 0.0))
        self.close_editor()
        edit = _ValueEdit(self.d.canvas.viewport(), text)
        edit.move(pos.x() - edit.width() // 2, pos.y() - 12)

        def done(e=edit, k=key):
            con = self._constraint(k[1]) if k[0] == "c" else None
            value = self._stored(e.text(), DU.kind_of_constraint(con["type"] if con else k[1]))
            e.close()
            self.editor = None
            QtCore.QTimer.singleShot(0, lambda: self.type_value(k, value))
        edit.returnPressed.connect(done)
        edit.show()
        edit.setFocus()
        self.editor = edit
        return True

    def close_editor(self):
        try:
            if self.editor is not None:
                self.editor.close()
        except RuntimeError:
            pass
        self.editor = None

    # ================================================================ operations
    def boolean(self, op):
        figs = self.selected_figures()
        if len(figs) < 2:
            self.d.set_status(_tr("Select two or more figures: the first one is changed by the "
                                  "others."))
            return False

        def fn():
            sk = SK.add_boolean(self.shown, op, figs[0], figs[1:])
            SK.shapes(sk, self.env())       # refuse what cannot be built
            self.sel = [("f", figs[0])]
            return sk
        return self.attempt(fn, _tr("Figures combined."))

    def remove_boolean(self, index):
        return self.attempt(lambda: SK.remove_boolean(self.shown, index))

    def delete_selection(self):
        points, _segs, figs, cons = self._picked()
        arcs = []
        for item in self.sel:
            if item[0] == "s":
                if str(item[2]) in (self._fig(item[1]).get("arcs") or {}):
                    arcs.append(item[1:])       # an arc becomes straight
                else:
                    figs.append(item[1])
        if not (points or figs or cons or arcs):
            return False

        def fn():
            sk = self.shown
            for name, i in arcs:
                sk = SK.set_arc(sk, name, i)
            sk = SK.delete(sk, points, figs, cons)
            self.sel = []
            return sk
        return self.attempt(fn, _tr("Deleted."))

    def set_figure(self, name, key, value):
        def fn():
            sk = SK.set_figure(self.shown, name, key, value)
            if key == "name":
                new = str(value).strip() or name
                self.sel = [("f", new)]
            SK.shapes(sk, self.env())
            return sk
        return self.attempt(fn)

    def set_point(self, pid, **kw):
        return self.attempt(lambda: SK.set_point(self.shown, pid, env=self.env(),
                                                 targets=self.targets(), **kw))

    def transform(self, dn=0.0, dz=0.0, angle=0.0, mirror=False):
        points = [p for p in self._picked()[0] if p != SK.ORIGIN]
        for a, b in self._picked()[1]:
            points += [a, b]
        figs = self._picked()[2]
        dropped = [0]

        def fn():
            sk, dropped[0] = SK.transform(self.shown, figs, points, dn, dz, angle, mirror)
            return SK.apply_solution(sk, SK.solve(sk, self.env(), targets=self.targets()))
        ok = self.attempt(fn)
        if ok and dropped[0]:
            self.d.set_status(_tr("%d constraints that the change breaks were removed.")
                              % dropped[0])
        return ok

    def duplicate(self):
        figs = self.selected_figures()

        def fn():
            sk, made = SK.duplicate(self.shown, figs)
            self.sel = [("f", n) for n in made]
            return sk
        return bool(figs) and self.attempt(fn, _tr("Copied."))

    # ================================================================ move / rotate
    def _stage(self, stage):
        self.op["stage"] = stage
        self.d.set_status(_tr(STEPS[stage]))

    def moving_ids(self):
        """Ids of the points the selection moves."""
        points, segs, figs, _cons = self._picked()
        ids = set(points)
        for a, b in segs:
            ids.update((a, b))
        for name in figs:
            ids.update(SK.figure_points(self._fig(name)))
        for item in self.sel:           # an arc side takes its middle along
            if item[0] == "s":
                mid = (self._fig(item[1]).get("arcs") or {}).get(str(item[2]))
                if mid:
                    ids.add(mid)
        ids.discard(SK.ORIGIN)
        return ids

    def cad_snap(self, n, z, shift=False, base=None):
        """(n, z, kind of snap or None): points and centres, crossings,
        middles, points of lines; Shift = level / upright from `base`."""
        pid = self.hit_point(n, z)
        if pid is not None:
            return SK.point_xy(self.shown, pid) + ("end",)
        found = SKT.snap(self.shown, n, z, self._tol()) if self.snaps else None
        if found is not None:
            return found[1][0], found[1][1], found[0]
        if shift and base is not None:
            if abs(n - base[0]) > abs(z - base[1]):
                z = base[1]
            else:
                n = base[0]
        return round(n, 3), round(z, 3), None

    def _motion(self, n, z, shift=False):
        """(dn, dz, angle) of the running command with the cursor at (n, z)."""
        base = self.op["base"]
        if self.tool == "move":
            return n - base[0], z - base[1], 0.0
        ref = self.op["ref"]
        angle = math.degrees(math.atan2(z - base[1], n - base[0])
                             - math.atan2(ref[1] - base[1], ref[0] - base[0]))
        angle = (angle + 180.0) % 360.0 - 180.0
        if shift:
            angle = 15.0 * round(angle / 15.0)
        return 0.0, 0.0, angle

    def ghost(self, dn, dz, angle):
        """Outlines of what moves, where it would go."""
        ids = self.moving_ids()
        sk = SK.normalized(self.shown)
        base = self.op["base"]
        c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
        for pid in ids:
            p = sk["points"][pid]
            x, y = p["n"] - base[0], p["z"] - base[1]
            p["n"] = base[0] + x * c - y * s + dn
            p["z"] = base[1] + x * s + y * c + dz
        paths = []
        for f in sk["figures"]:
            if not ids & set(SK.figure_points(f)):
                continue
            if f["type"] == "circle":
                pts = SK.outline(sk, f)[0]
                paths.append(pts + pts[:1])
                continue
            for i in range(self._segments(f)):
                paths.append(self.segment_path(sk, f, i))
        for pid in ids:             # a lone point shows as a small cross
            x, y = sk["points"][pid]["n"], sk["points"][pid]["z"]
            r = 0.5 * self._tol()
            paths.append([(x - r, y), (x + r, y)])
            paths.append([(x, y - r), (x, y + r)])
        return paths

    def apply_motion(self, dn=0.0, dz=0.0, angle=0.0, copy=False):
        """Move / turn the selection (about the base point of the command)."""
        if self.op is None or self.op["base"] is None:
            return False
        about = self.op["base"]
        ids, figs = self.moving_ids(), self.selected_figures()
        if copy and not figs:
            self.d.set_status(_tr("Copying takes whole figures: select a figure."))
            return False
        dropped = [0]

        def fn():
            sk, names, points = self.shown, [], ids
            if copy:
                sk, names = SK.duplicate(sk, figs, 0.0, 0.0)
                points = set()
            sk, dropped[0] = SK.transform(sk, names, points, dn, dz, angle, about=about)
            sk = SK.apply_solution(sk, SK.solve(sk, self.env(), targets=self.targets()))
            if not copy:
                self.sel = list(self.sel)
            return sk
        keep, op = list(self.sel), dict(self.op)
        if not self.attempt(fn, _tr("Copied.") if copy else
                            _tr("Turned.") if self.tool == "rotate" else _tr("Moved.")):
            return False
        lost = dropped[0]
        if copy:                        # the command goes on: another copy
            self.sel, self.op = keep, op
        else:
            self.set_tool("select")
            self.sel = keep
        if lost:
            self.d.set_status(_tr("%d constraints that the change breaks were removed.") % lost)
        self.d.refresh_later()
        return True

    def _edit_press(self, n, z, shift, copy):
        op = self.op
        stage = op["stage"]
        if stage == "select":
            pid = self.hit_point(n, z)
            hit = ("p", pid) if pid is not None else self.hit_segment(n, z)
            hit = hit or self.hit_figure(n, z)
            if hit is not None:
                self.toggle(hit)
            return
        sn, sz, _kind = self.cad_snap(n, z, shift, op["base"] if stage == "dest" else None)
        if stage in ("base", "centre"):
            op["base"] = (sn, sz)
            self._stage("dest" if self.tool == "move" else "ref")
        elif stage == "ref":
            if math.hypot(sn - op["base"][0], sz - op["base"][1]) > 1e-6:
                op["ref"] = (sn, sz)
                self._stage("angle")
        else:
            self.apply_motion(*self._motion(sn, sz, shift), copy=copy or self.copy_mode)

    def _edit_move(self, n, z, shift):
        op = self.op
        self._set_mark(None)
        self._set_readout(None)
        self._set_rubber(None)
        if op is None or op["stage"] == "select":
            return
        sn, sz, kind = self.cad_snap(n, z, shift, op["base"] if op["stage"] == "dest" else None)
        op["at"] = (sn, sz)
        if kind is not None:
            self._set_mark((kind, (sn, sz)))
        if op["stage"] == "ref":
            self._set_rubber([op["base"], (sn, sz)])
        if op["stage"] not in ("dest", "angle"):
            return
        dn, dz, angle = self._motion(sn, sz, shift)
        self._set_ghost([[op["base"], (sn, sz)]] + self.ghost(dn, dz, angle))
        self._set_readout(IU.fmt_dim(math.hypot(dn, dz)) if self.tool == "move"
                          else "%.1f" % angle + chr(176), (sn, sz))

    def type_motion(self, text):
        """What was typed during Move / Rotate: a distance toward the cursor,
        "dn; dz" (mm), or an angle in degrees."""
        op = self.op
        if op is None or op["base"] is None:
            return False
        try:
            parts = [float(t.replace(",", ".")) for t in re.split(r"[;\s]+", text.strip()) if t]
        except ValueError:
            parts = []
        if not parts or len(parts) > (2 if self.tool == "move" else 1):
            self.d.set_status(_tr("A number is expected."))
            return False
        if self.tool == "rotate":
            return self.apply_motion(angle=parts[0], copy=self.copy_mode)
        if len(parts) == 2:
            return self.apply_motion(IU.from_dim(parts[0]), IU.from_dim(parts[1]),
                                     copy=self.copy_mode)
        at, base = op["at"], op["base"]
        dn, dz = (at[0] - base[0], at[1] - base[1]) if at else (1.0, 0.0)
        length = math.hypot(dn, dz)
        if length < 1e-9:
            dn, dz, length = 1.0, 0.0, 1.0
        k = IU.from_dim(parts[0]) / length
        return self.apply_motion(dn * k, dz * k, copy=self.copy_mode)

    def _motion_field(self, first):
        """The value field opened by typing during Move / Rotate."""
        at = self.op["at"] or self.op["base"]
        pos = self.d.canvas.mapFromScene(self.d._xy(*at))
        self.close_editor()
        edit = _ValueEdit(self.d.canvas.viewport(), first)
        edit.deselect()
        edit.move(pos.x() + 14, pos.y() + 14)

        def done(e=edit):
            text = e.text()
            e.close()
            self.editor = None
            QtCore.QTimer.singleShot(0, lambda: self.type_motion(text))
        edit.returnPressed.connect(done)
        edit.show()
        edit.setFocus()
        self.editor = edit

    # ================================================================ link to targets
    def _fill_link_menu(self, menu, kind):
        menu.clear()
        for name, decl in (self.d.asm.get("targets") or {}).items():
            if decl.get("type") == kind:
                menu.addAction(name, lambda n=name: self.start_link(kind, n))
        menu.addAction(_tr("New target..."), lambda: self.start_link(kind, None))

    def start_link(self, kind, name=None):
        """Put points on a target. name=None: a new target, made at the first
        point so that nothing jumps. Selected points are linked at once."""
        points = [p for p in self._picked()[0] if p != SK.ORIGIN]
        self.set_tool("select")
        self.tool = "link"
        for act in getattr(self, "_tool_actions", {}).values():
            act.setChecked(False)
        self.link_target = (kind, name)
        self.d.set_status(_tr(HINTS["link"]))
        ok = True
        for pid in points:
            ok = self.link_point(pid) and ok
        if points and ok:
            self.set_tool("select")
        return ok

    def link_point(self, pid=None, found=None):
        """Link a point (or the place a snap found on a line) to the target."""
        kind, name = self.link_target
        sk = SK.normalized(self.shown)
        if pid is None:
            lines = [c for c in found[2] if c.circle is None] if found else []
            if not lines:
                self.d.set_status(_tr(HINTS["link"]))
                return False
        at = SK.point_xy(sk, pid) if pid is not None else found[1]
        targets = dict(self.d.asm.get("targets") or {})
        if name is None:
            base = "offset" if kind == "offset" else "level"
            name, k = base, 1
            while name in targets:
                k += 1
                name = "%s%d" % (base, k)
            targets[name] = {"type": kind, "desc": "",
                             "default": round(at[0] if kind == "offset" else at[1], 6)}
        known = self.targets()
        if name not in known:
            value = targets[name]["default"]
            known[name] = (lambda _n, v=value: v, kind)
        try:
            if pid is None:
                sk, pid = SK.add_point(sk, at[0], at[1])
                sk = SKT.hold_snap(sk, pid, found)
            # one offset and one level per point: a new one replaces the old
            sk["constraints"] = [
                c for c in sk["constraints"]
                if not (c["type"] == "on_target" and c["refs"] == [pid]
                        and (known.get(c.get("value"), (None, ""))[1] == "offset")
                        == (kind == "offset"))]
            sk, _cid = SK.add_constraint(sk, "on_target", [pid], name, env=self.env(),
                                         targets=known)
        except SK.SketchError as e:
            self.d.set_status(str(e))
            return False
        self.link_target = (kind, name)
        self.commit(sk, _tr("The point follows the target %s.") % name, targets=targets)
        return True

    def _link_press(self, n, z):
        pid = self.hit_point(n, z)
        if pid == SK.ORIGIN:
            self.d.set_status(_tr("The origin of the section cannot be moved."))
            return
        found = None if pid is not None else SKT.snap(self.shown, n, z, self._tol())
        if pid is None and found is None:
            self.d.set_status(_tr(HINTS["link"]))
            return
        self.link_point(pid, found)

    # ================================================================ mouse
    def press(self, event, n, z):
        shift = bool(event.modifiers() & Qt.ShiftModifier)
        if event.button() == Qt.RightButton:
            if self.tool in EDIT_TOOLS and self.op and self.op["stage"] == "select" \
                    and self.moving_ids():
                self._stage("base" if self.tool == "move" else "centre")
            elif self.tool == "line" and self.chain:
                self.finish_line(False)
            elif self.first or self.arc_of:
                self.cancel()
                self.d.redraw()
            else:
                self.set_tool("select")
            return True
        if event.button() != Qt.LeftButton:
            return False
        self.close_editor()
        if self.tool in EDIT_TOOLS:
            if self.op is None:
                self.set_tool(self.tool)
            self._edit_press(n, z, shift, bool(event.modifiers() & Qt.ControlModifier))
            return True
        if self.tool == "link":
            self._link_press(n, z)
            return True
        if not (self.chain or self.first or self.arc_of):
            lock = self._hit_box(self._locks, event.pos())
            if lock is not None:
                self.toggle_lock(lock)
                return True
            value = self._hit_box(self._values, event.pos())
            if value is not None:
                if value[0] == "c":
                    self.toggle(value)
                return True
        if self.tool == "point":
            pid, n, z = self.snap(n, z)
            if pid is None:
                self.add_point(n, z)
        elif self.tool == "line":
            self.line_click(n, z, shift)
        elif self.tool in ("rect", "circle"):
            at = self.snap(n, z)
            if self.first is None:
                self.first, self._first_found = at, self.found
            else:
                first, self.first = self.first, None
                self._set_rubber(None)
                if self.tool == "rect":
                    self.rectangle(first, at, (self._first_found, self.found))
                else:
                    self.circle(first, math.hypot(at[1] - first[1], at[2] - first[2]),
                                self._first_found)
        elif self.tool == "arc":
            self.arc_click(n, z)
        elif self.tool == "trim":
            self.trim_click(n, z)
        else:
            self._press_select(event.pos(), n, z)
        return True

    def _press_select(self, pos, n, z):
        cid = self.hit_label(pos)
        if cid is not None:
            self.toggle(("c", cid))
            return
        pid = self.hit_point(n, z)
        hit = ("p", pid) if pid is not None else self.hit_segment(n, z)
        if hit is None:
            hit = self.hit_figure(n, z)
        if hit is None:
            self.select([])
            return
        if hit[0] == "p":
            moving = [] if pid == SK.ORIGIN else [pid]
        elif hit[0] == "s":
            fig = self._fig(hit[1])
            moving = [i for i in self.segment_ids(hit[1], hit[2]) if i != SK.ORIGIN]
            mid = (fig.get("arcs") or {}).get(str(hit[2]))
            if mid:
                moving = [mid]
        else:
            moving = [i for i in SK.figure_points(self._fig(hit[1])) if i != SK.ORIGIN]
        circle = None
        if hit[0] == "f" and self._fig(hit[1])["type"] == "circle":
            cn, cz = SK.point_xy(self.shown, self._fig(hit[1])["center"])
            if abs(math.hypot(n - cn, z - cz) - self._fig(hit[1])["radius"]) <= self._tol():
                circle = (hit[1], cn, cz)
        self.drag = (pos, (n, z), hit, moving, circle)

    def _dragged(self, n, z):
        _pos, (sn, sz), _hit, moving, circle = self.drag
        if circle is not None:
            name, cn, cz = circle
            sk = SK.normalized(self.shown)
            if any(c["type"] == "radius" and c["refs"] == [name] for c in sk["constraints"]):
                return sk
            SK.figure(sk, name)["radius"] = round(max(math.hypot(n - cn, z - cz), 0.01), 3)
            return sk
        moves = {}
        for pid in moving:
            p = self.shown["points"][pid]
            moves[pid] = (round(p["n"] + n - sn, 3), round(p["z"] + z - sz, 3))
        return SK.move_points(self.shown, moves, self.env(), self.targets())

    def move(self, event, n, z):
        if self.drag is not None:
            if (event.pos() - self.drag[0]).manhattanLength() <= 3 and self.live is None:
                return
            try:
                self.live = self._dragged(n, z)
            except SK.SketchError:
                return
            self.d.redraw()
            return
        shift = bool(event.modifiers() & Qt.ShiftModifier)
        if self.tool in EDIT_TOOLS:
            self._edit_move(n, z, shift)
            return
        if self.tool == "link":
            mark = None
            pid = self.hit_point(n, z)
            if pid is not None:
                mark = ("end", SK.point_xy(self.shown, pid))
            else:
                found = SKT.snap(self.shown, n, z, self._tol())
                if found is not None:
                    mark = (found[0], found[1])
            self._set_mark(mark)
            return
        path = None
        mark = None
        self._set_readout(None)
        if self.tool == "trim":
            hit = self.hit_segment(n, z)
            if hit is not None:
                try:
                    path = SKT.piece(self.shown, hit[1], hit[2] if hit[0] == "s" else None, (n, z))
                except SK.SketchError:
                    pass
            self._set_rubber(path, BAD, 4.0)
            return
        if self.tool in ("point", "line", "rect", "circle"):
            _pid, sn, sz = self.snap(n, z, shift)
            if self.found is not None:
                mark = (self.found[0], (sn, sz))
        self._set_mark(mark)
        if self.tool == "line" and self.chain:
            _pid, n, z = self.snap(n, z, shift)
            path = [SK.point_xy(self.shown, self.chain[-1]), (n, z)]
            self._set_readout(IU.fmt_dim(math.hypot(n - path[0][0], z - path[0][1])), (n, z))
        elif self.first is not None:
            _pid, fn, fz = self.first
            if self.tool == "rect":
                path = [(fn, fz), (n, fz), (n, z), (fn, z), (fn, fz)]
                self._set_readout("%s x %s" % (IU.fmt_dim(abs(n - fn)), IU.fmt_dim(abs(z - fz))), (n, z))
            else:
                r = math.hypot(n - fn, z - fz)
                self._set_readout("R %s" % IU.fmt_dim(r), (n, z))
                path = [(fn + r * math.cos(k * math.pi / 36), fz + r * math.sin(k * math.pi / 36))
                        for k in range(73)]
        elif self.arc_of is not None:
            name, i = self.arc_of
            a, b = (SK.point_xy(self.shown, p) for p in self.segment_ids(name, i))
            path = SK.arc_points(a, (n, z), b)
        self._set_rubber(path)

    def release(self, event, n, z):
        if self.drag is None:
            return False
        drag, live = self.drag, self.live
        self.drag, self.live = None, None
        if live is None:
            self.toggle(drag[2])
        elif SK.signature(live) != SK.signature(self.shown):
            self.commit(live)
        else:
            self.d.redraw()
        return True

    def key(self, event):
        k = event.key()
        if not event.modifiers() & (Qt.ControlModifier | Qt.AltModifier):
            # native key codes: the letters work in any keyboard layout
            vk = event.nativeVirtualKey()
            if k == Qt.Key_M or vk == 0x4D:
                self.set_tool("move")
                return True
            if k == Qt.Key_R or vk == 0x52:
                self.set_tool("rotate")
                return True
        if self.tool in EDIT_TOOLS and self.op is not None:
            stage = self.op["stage"]
            if k in (Qt.Key_Return, Qt.Key_Enter) and stage == "select" and self.moving_ids():
                self._stage("base" if self.tool == "move" else "centre")
                return True
            text = event.text()
            if text and text in "0123456789-.," and stage in ("dest", "ref", "angle"):
                self._motion_field(text)
                return True
        if k == Qt.Key_Escape:
            if self.chain or self.first or self.arc_of:
                self.cancel()
                self.d.redraw()
            elif self.tool in EDIT_TOOLS or self.tool == "link":
                self.set_tool("select")
            elif self.sel:
                self.select([])
            else:
                self.set_tool("select")
            return True
        if k in (Qt.Key_Return, Qt.Key_Enter) and self.chain:
            self.finish_line(False)
            return True
        if k in (Qt.Key_Delete, Qt.Key_Backspace):
            self.delete_selection()
            return True
        return False

    # ================================================================ painting
    def _set_readout(self, text, at=None):
        try:
            if self._readout is not None:
                self.d._scene.removeItem(self._readout)
        except RuntimeError:
            pass
        self._readout = None
        if text:
            self._readout = self._text(self.d._scene, self.d._xy(*at), text, SEL, 12, 8, 9)

    def _set_mark(self, mark):
        """A sign at the snap under the cursor: triangle = middle, cross =
        crossing, square = a point of a line."""
        try:
            if self._mark is not None:
                self.d._scene.removeItem(self._mark)
        except RuntimeError:
            pass
        self._mark = None
        if mark is None:
            return
        kind, at = mark
        p = QtGui.QPainterPath()
        shapes = {"end": [(0, -6), (6, 0), (0, 6), (-6, 0), (0, -6)],
                  "middle": [(-6, 5), (0, -6), (6, 5), (-6, 5)],
                  "crossing": [(-5, -5), (5, 5), (0, 0), (5, -5), (-5, 5)],
                  "on": [(-5, -5), (5, -5), (5, 5), (-5, 5), (-5, -5)]}[kind]
        p.moveTo(*shapes[0])
        for x, y in shapes[1:]:
            p.lineTo(x, y)
        self._mark = self.d._scene.addPath(p, _pen(SEL, 1.8))
        self._mark.setPos(self.d._xy(*at))
        self._mark.setFlag(QtWidgets.QGraphicsItem.ItemIgnoresTransformations)
        self._mark.setZValue(9)

    def _set_rubber(self, path, color=SEL, width=1.4):
        try:
            if self._rubber is not None:
                self.d._scene.removeItem(self._rubber)
        except RuntimeError:
            pass
        self._rubber = None
        if not path:
            return
        p = QtGui.QPainterPath()
        p.moveTo(self.d._xy(*path[0]))
        for pt in path[1:]:
            p.lineTo(self.d._xy(*pt))
        self._rubber = self.d._scene.addPath(p, _pen(color, width, Qt.DashLine))
        self._rubber.setZValue(8)

    def _set_ghost(self, paths):
        """Several dashed polylines as the one preview item."""
        self._set_rubber(None)
        p = QtGui.QPainterPath()
        for path in paths:
            if len(path) < 2:
                continue
            p.moveTo(self.d._xy(*path[0]))
            for pt in path[1:]:
                p.lineTo(self.d._xy(*pt))
        self._rubber = self.d._scene.addPath(p, _pen(SEL, 1.3, Qt.DashLine))
        self._rubber.setZValue(8)

    def _text(self, sc, at, text, color, dx=5, dy=-14, size=8):
        t = sc.addSimpleText(text, QFont("Arial", size))
        t.setBrush(QBrush(color))
        t.setPos(at)
        t.setTransform(QtGui.QTransform().translate(dx, dy))
        t.setFlag(QtWidgets.QGraphicsItem.ItemIgnoresTransformations)
        t.setZValue(7)
        return t

    def _lock(self, sc, at, x, y, closed, color):
        """A small padlock at (x, y) pixels from the scene point `at`."""
        p = QtGui.QPainterPath()
        p.addRect(x, y + 5, 9, 7)
        if closed:
            p.moveTo(x + 2, y + 5)
            p.arcTo(x + 2, y + 1, 5, 7, 180, -180)
        else:
            p.moveTo(x + 7, y + 5)
            p.lineTo(x + 7, y + 3)
            p.arcTo(x + 7, y, 5, 7, 180, -180)
        item = sc.addPath(p, _pen(color, 1.2))
        if closed:
            body = sc.addRect(x, y + 5, 9, 7, QPen(Qt.NoPen), QBrush(color))
            body.setPos(at)
            body.setFlag(QtWidgets.QGraphicsItem.ItemIgnoresTransformations)
            body.setZValue(7)
        item.setPos(at)
        item.setFlag(QtWidgets.QGraphicsItem.ItemIgnoresTransformations)
        item.setZValue(7)

    def _dimension(self, sc, key, at, offset, text, color, locked):
        """Value text centred `offset` pixels from `at`, with its padlock."""
        width = QtGui.QFontMetrics(QFont("Arial", 8)).horizontalAdvance(text) + 6
        x, y = offset[0] - (width + 13) / 2.0, offset[1] - 7
        point = self.d._xy(*at)
        back = sc.addRect(x - 2, y, width + 16, 14, QPen(Qt.NoPen), QBrush(QColor(255, 255, 255, 215)))
        back.setPos(point)
        back.setFlag(QtWidgets.QGraphicsItem.ItemIgnoresTransformations)
        back.setZValue(6.5)
        self._text(sc, point, text, color, x, y)
        self._lock(sc, point, x + width, y, locked, color if locked else OTHER)
        self._values.append((key, point, QtCore.QRectF(x - 2, y, width, 14)))
        self._locks.append((key, point, QtCore.QRectF(x + width - 2, y, 15, 14)))

    @staticmethod
    def _outward(a, b, centre, distance=16):
        """Pixel offset square to the side a-b, away from `centre`."""
        dn, dz = b[0] - a[0], b[1] - a[1]
        length = math.hypot(dn, dz) or 1.0
        nx, ny = dz / length, dn / length           # screen y points down
        mid = (0.5 * (a[0] + b[0]), 0.5 * (a[1] + b[1]))
        if nx * (mid[0] - centre[0]) - ny * (mid[1] - centre[1]) < -1e-9:
            nx, ny = -nx, -ny
        # a steep side needs room for the whole width of the text
        return nx * (distance + 22 * abs(nx)), ny * distance

    def _centre_of(self, sk, refs):
        """Middle of the figure the two points belong to."""
        for f in sk["figures"]:
            if f["type"] == "polygon" and all(r in f["points"] for r in refs):
                return SK.centre([SK.point_xy(sk, p) for p in f["points"]])
        return (0.0, 0.0)

    def draw(self, sc):
        """Paint the drawing into the (already cleared) scene."""
        self._rubber = self._mark = self._readout = None
        sk = self.live if self.live is not None else self.shown
        xy = self.d._xy
        r = self.d.result
        own = {n["id"] for n in self.d.asm["graph"]["nodes"] if n["type"] == "sketch"}
        for sh in (r["shapes"] if r else []):       # made by other nodes
            if sh.get("node") not in own:
                sc.addPath(_path(xy, [sh["points"]], sh["kind"] != "Surface"), _pen(OTHER, 1.0))
        o = xy(0.0, 0.0)
        for a, b in (((-9, 0), (9, 0)), ((0, -9), (0, 9))):
            line = sc.addLine(a[0], a[1], b[0], b[1], _pen(BAD, 1.4))
            line.setPos(o)
            line.setFlag(QtWidgets.QGraphicsItem.ItemIgnoresTransformations)

        made = self.made
        if self.live is not None:
            try:
                made = SK.shapes(sk, self.env(), targets=self.targets())[1]
            except SK.SketchError:
                made = []
        for sh in made:
            color = _fill_color(sh.get("fill"), 110 if sh["build"] else 40)
            closed = sh["kind"] != "Surface"
            brush = QBrush(color) if sh["kind"] == "Solid" else QBrush(Qt.NoBrush)
            sc.addPath(_path(xy, [sh["points"]] + sh["holes"], closed),
                       _pen(color.darker(170), 1.0 if sh["build"] else 0.6), brush)

        marked = set(self.sel)
        used_by_op = {t for b in sk["booleans"] for t in b["tools"]}
        for f in sk["figures"]:
            name = f["name"]
            dashed = name in used_by_op or not SK.prop(f, "build")
            style = Qt.DashLine if dashed else Qt.SolidLine
            if f["type"] == "circle":
                pts = SK.outline(sk, f)[0]
                on = ("f", name) in marked
                sc.addPath(_path(xy, [pts], True), _pen(SEL if on else LINE, 3 if on else 1.6, style))
                continue
            for i in range(self._segments(f)):
                on = ("f", name) in marked or ("s", name, i) in marked
                sc.addPath(_path(xy, [self.segment_path(sk, f, i)], False),
                           _pen(SEL if on else LINE, 3 if on else 1.6, style))

        self._labels, self._values, self._locks = [], [], []
        bad = set(self.sol.bad) if self.sol else set()
        stack = {}
        for c in sk["constraints"]:
            refs = c["refs"]
            if c["type"] == "arc_mid":
                continue
            color = BAD if c["id"] in bad else SEL if ("c", c["id"]) in marked else DIM
            if c["type"] in PREFIX and c["type"] != "on_target":
                value = c.get("value")
                if c["type"] in ("dist_n", "dist_z") and isinstance(value, float):
                    value = abs(value)
                if DU.kind_of_constraint(c["type"]) == DU.LEN:
                    value = IU.fmt_dim(value) if isinstance(value, float) else self._show(value)
                elif isinstance(value, float):
                    value = "%g" % round(value, 4)
                text = PREFIX[c["type"]] + str(value)
                if c.get("name"):
                    text = "%s: %s" % (c["name"], text)
                offset = (0, -16)
                if c["type"] == "radius" and len(refs) == 1:
                    f = SK.figure(sk, refs[0])
                    cn, cz = SK.point_xy(sk, f["center"])
                    at = (cn + f["radius"] * 0.707, cz + f["radius"] * 0.707)
                    offset = (20, -10)
                elif c["type"] == "radius":
                    at = SK.point_xy(sk, refs[1])
                else:
                    p, q = SK.point_xy(sk, refs[0]), SK.point_xy(sk, refs[1])
                    ends = [p, (q[0], p[1])] if c["type"] == "dist_n" else \
                        [p, (p[0], q[1])] if c["type"] == "dist_z" else [p, q]
                    if c["type"] in ("dist_n", "dist_z"):
                        sc.addPath(_path(xy, [ends], False), _pen(color, 0.8, Qt.DotLine))
                    at = (0.5 * (ends[0][0] + ends[1][0]), 0.5 * (ends[0][1] + ends[1][1]))
                    offset = self._outward(ends[0], ends[1], self._centre_of(sk, refs))
                self._dimension(sc, ("c", c["id"]), at, offset, text, color, True)
                continue
            if c["type"] == "radius":
                continue
            pair = refs[:2] if c["type"] == "tangent" else refs[-2:]
            pts = [SK.point_xy(sk, p) for p in pair]
            k_along = 0.25 if len(pts) == 2 else 0.0
            at = (pts[0][0] + (pts[-1][0] - pts[0][0]) * k_along,
                  pts[0][1] + (pts[-1][1] - pts[0][1]) * k_along)
            text = GLYPH.get(c["type"], c["type"])
            if c["type"] == "on_target":
                text = PREFIX[c["type"]] + str(c.get("value"))
            key = (round(at[0], 3), round(at[1], 3))
            k = stack.get(key, 0)
            stack[key] = k + 1
            point = xy(*at)
            # beside and above the anchor, so that it does not cover the line
            dy = -18 - 13 * k
            self._text(sc, point, text, color, 5, dy)
            width = QtGui.QFontMetrics(QFont("Arial", 8)).horizontalAdvance(text)
            self._labels.append((c["id"], point, QtCore.QRectF(4, dy, max(width, 10) + 4, 13)))

        if self.dimensions:
            for ctype, refs, value in self.free_dimensions(sk):
                text = ("R " if ctype == "radius" else "") + IU.fmt_dim(value)
                offset = (0, -14)
                if ctype == "distance":
                    p, q = SK.point_xy(sk, refs[0]), SK.point_xy(sk, refs[1])
                    at = (0.5 * (p[0] + q[0]), 0.5 * (p[1] + q[1]))
                    offset = self._outward(p, q, self._centre_of(sk, refs))
                elif len(refs) == 1:
                    f = SK.figure(sk, refs[0])
                    cn, cz = SK.point_xy(sk, f["center"])
                    at = (cn + value * 0.707, cz + value * 0.707)
                    offset = (20, -10)
                else:
                    at = SK.point_xy(sk, refs[1])
                self._dimension(sc, ("free", ctype, tuple(refs)), at, offset, text,
                                QColor(100, 100, 100), False)

        pts = list(sk["points"].items())
        if ("p", SK.ORIGIN) in marked:
            pts.append((SK.ORIGIN, {"n": 0.0, "z": 0.0}))
        for pid, p in pts:
            on = ("p", pid) in marked or pid in self.chain
            color = SEL if on else LINE
            half = 4.5 if on else 3.5
            shape = sc.addRect if p.get("fixed") else sc.addEllipse
            dot = shape(-half, -half, 2 * half, 2 * half, QPen(Qt.NoPen), QBrush(color))
            dot.setPos(xy(p["n"], p["z"]))
            dot.setFlag(QtWidgets.QGraphicsItem.ItemIgnoresTransformations)
            dot.setZValue(6)
            if p.get("name"):
                self._text(sc, xy(p["n"], p["z"]), p["name"], color, 5, 2)

    def bounds_points(self):
        out = []
        for f in self.shown["figures"]:
            try:
                out += SK.outline(self.shown, f)[0]
            except SK.SketchError:
                pass
        return out + [(p["n"], p["z"]) for p in self.shown["points"].values()]

    def state_text(self):
        if self.problem:
            return self.problem
        if not self.sol or not self.shown["points"]:
            return _tr("Draw the section: the cross is its origin (the point on the profile).")
        if self.sol.dof:
            return _tr("Free movements left: %d") % self.sol.dof
        return _tr("The drawing is fully defined.")

    # ================================================================ properties
    def panel(self, v):
        """Fill the properties column."""
        head = QtWidgets.QLabel(self.state_text())
        head.setWordWrap(True)
        v.addWidget(head)
        items = [i for i in self.sel]
        if len(items) == 1:
            item = items[0]
            if item[0] == "p":
                self._point_form(v, item[1])
            elif item[0] == "c":
                self._constraint_form(v, item[1])
            else:
                if item[0] == "s":
                    a, b = (SK.point_xy(self.shown, p)
                            for p in self.segment_ids(item[1], item[2]))
                    v.addWidget(QtWidgets.QLabel(_tr("Side: length %s") % IU.fmt_dim(
                        math.hypot(b[0] - a[0], b[1] - a[1]), suffix=True)))
                self._figure_form(v, item[1])
        elif items:
            v.addWidget(QtWidgets.QLabel(_tr("%d elements selected") % len(items)))
        self._lists(v)
        if any(i[0] != "c" for i in items):
            self._transform_box(v)

    def _edit_line(self, value, fn):
        e = QtWidgets.QLineEdit("" if value is None else _fmt(value))
        e.setMinimumWidth(50)

        def done():
            if e.isModified():
                e.setModified(False)
                text = e.text().strip()
                QtCore.QTimer.singleShot(0, lambda: fn(text))
        e.editingFinished.connect(done)
        return e

    def _check(self, value, fn):
        c = QtWidgets.QCheckBox()
        c.setChecked(bool(value))
        c.clicked.connect(lambda on: QtCore.QTimer.singleShot(0, lambda: fn(on)))
        return c

    def _point_form(self, v, pid):
        if pid == SK.ORIGIN:
            v.addWidget(QtWidgets.QLabel(_tr("The origin of the section.")))
            return
        p = self.shown["points"][pid]
        f = QtWidgets.QFormLayout()
        v.addLayout(f)

        def number(key):
            def fn(text):
                try:
                    self.set_point(pid, **{key: IU.from_dim(float(text.replace(",", ".")))})
                except ValueError:
                    self.d.set_status(_tr("A number is expected."))
            return fn
        f.addRow(_tr("Name"), self._edit_line(p.get("name", ""),
                                              lambda t: self.set_point(pid, name=t)))
        f.addRow("n, %s" % DU.unit(), self._edit_line(IU.fmt_dim(p["n"]), number("n")))
        f.addRow("z, %s" % DU.unit(), self._edit_line(IU.fmt_dim(p["z"]), number("z")))
        f.addRow(_tr("fixed"), self._check(p.get("fixed"),
                                           lambda on: self.set_point(pid, fixed=on)))

    def _figure_form(self, v, name):
        fig = self._fig(name)
        f = QtWidgets.QFormLayout()
        v.addLayout(f)

        def setter(key):
            return lambda value: self.set_figure(name, key, value)
        f.addRow(_tr("Name"), self._edit_line(name, setter("name")))
        f.addRow(_tr("Description"), self._edit_line(SK.prop(fig, "desc"), setter("desc")))
        if fig["type"] == "circle" or fig.get("closed", True):
            c = _combo()
            c.addItems(list(SK.KINDS))
            c.setCurrentText(SK.prop(fig, "kind"))
            c.activated.connect(lambda _i, c=c: QtCore.QTimer.singleShot(
                0, lambda: self.set_figure(name, "kind", c.currentText())))
            f.addRow(_tr("Kind"), c)
        f.addRow(_tr("Material"), self._edit_line(SK.prop(fig, "fill"), setter("fill")))
        f.addRow(_tr("build"), self._check(SK.prop(fig, "build"), setter("build")))
        if fig["type"] == "circle":
            def radius(text):
                try:
                    self.set_figure(name, "radius", IU.from_dim(float(text.replace(",", "."))))
                except ValueError:
                    self.d.set_status(_tr("A number is expected."))
            f.addRow(DU.label(_tr("Radius"), DU.LEN),
                     self._edit_line(IU.fmt_dim(fig["radius"]), radius))
        place = QtWidgets.QGroupBox(_tr("Placement"))
        place.setToolTip(_tr("Numbers or expressions of the parameters"))
        g = QtWidgets.QFormLayout(place)
        def placed(key):
            return lambda text: self.set_figure(name, key, str(self._stored(text or "0")))
        g.addRow(DU.label(_tr("shift n"), DU.LEN),
                 self._edit_line(self._show(SK.prop(fig, "dn")), placed("dn")))
        g.addRow(DU.label(_tr("shift z"), DU.LEN),
                 self._edit_line(self._show(SK.prop(fig, "dz")), placed("dz")))
        g.addRow(_tr("rotation, deg"), self._edit_line(SK.prop(fig, "angle"), setter("angle")))
        g.addRow(_tr("mirror"), self._check(SK.prop(fig, "mirror"), setter("mirror")))
        v.addWidget(place)

    def _constraint_form(self, v, cid):
        c = next(c for c in self.shown["constraints"] if c["id"] == cid)
        v.addWidget(QtWidgets.QLabel("<b>%s</b>" % _tr(CON_NAMES.get(c["type"], c["type"]))))
        if not SK.CONSTRAINTS[c["type"]][1]:
            return
        f = QtWidgets.QFormLayout()
        v.addLayout(f)
        if c["type"] == "on_target":
            box = _combo()
            for n in self.d.asm.get("targets") or {}:
                box.addItem(n, n)
            box.setCurrentIndex(box.findData(c.get("value")))
            box.activated[int].connect(lambda i, b=box: QtCore.QTimer.singleShot(
                0, lambda: self.set_value(cid, b.itemData(i))))
            f.addRow(_tr("Target"), box)
            return
        kind = DU.kind_of_constraint(c["type"])
        value = self._edit_line(self._show(c.get("value"), kind),
                                lambda t: self.set_value(cid, str(self._stored(t, kind))))
        value.setToolTip(_tr("A number or an expression of the parameters, e.g. width / 2"))
        f.addRow(DU.label(_tr("Value"), kind), value)
        name = self._edit_line(c.get("name", ""), lambda t: self.set_value(cid, c.get("value"), t))
        name.setToolTip(_tr("A named dimension is an input of the Drawing node"))
        f.addRow(_tr("Name"), name)

    def _transform_box(self, v):
        box = QtWidgets.QGroupBox(_tr("Move / turn / copy"))
        f = QtWidgets.QFormLayout(box)
        spins = []
        from Views.Widgets import NumberSpin, DimSpin
        for label in ("n", "z", "deg"):
            s = NumberSpin() if label == "deg" else DimSpin()
            s.setDecimals(3)
            s.setRange(-1e5, 1e5)
            s.setValue(0.0)
            f.addRow(_tr("rotation, deg") if label == "deg" else _tr("shift %s") % label, s)
            spins.append(s)
        for s in spins:
            s.setMinimumWidth(50)
        apply_row = QtWidgets.QHBoxLayout()
        row = QtWidgets.QHBoxLayout()
        for text, fn in ((_tr("Apply"), lambda: self.transform(
                              spins[0].value(), spins[1].value(), spins[2].value())),
                         (_tr("Mirror"), lambda: self.transform(mirror=True)),
                         (_tr("Copy"), self.duplicate)):
            b = QtWidgets.QPushButton(text)
            b.clicked.connect(lambda _c=False, fn=fn: QtCore.QTimer.singleShot(0, fn))
            (row if row.count() or apply_row.count() else apply_row).addWidget(b)
        f.addRow(apply_row)
        f.addRow(row)
        v.addWidget(box)

    def _list(self, v, title, rows, fn):
        """rows: [(text, data, selected)]."""
        if not rows:
            return None
        v.addWidget(QtWidgets.QLabel("<b>%s</b>" % title))
        w = QtWidgets.QListWidget()
        w.setMaximumHeight(min(22 * len(rows) + 8, 150))
        for text, data, on in rows:
            it = QtWidgets.QListWidgetItem(text)
            it.setData(Qt.UserRole, data)
            w.addItem(it)
            if on:
                it.setBackground(QBrush(QColor(255, 220, 160)))
        w.itemClicked.connect(lambda it: QtCore.QTimer.singleShot(
            0, lambda d=it.data(Qt.UserRole): fn(d)))
        v.addWidget(w)
        return w

    def _lists(self, v):
        sk = self.shown
        self._list(v, _tr("Figures"), [
            ("%s  (%s)" % (f["name"], _tr(SK.prop(f, "kind"))), f["name"], ("f", f["name"]) in self.sel)
            for f in sk["figures"]], lambda name: self.toggle(("f", name)))
        rows = []
        for c in sk["constraints"]:
            if c["type"] == "arc_mid":
                continue
            text = _tr(CON_NAMES.get(c["type"], c["type"]))
            if "value" in c:
                text += " = %s" % _fmt(self._show(c["value"], DU.kind_of_constraint(c["type"])))
            if c.get("name"):
                text = "%s: %s" % (c["name"], text)
            rows.append((text, c["id"], ("c", c["id"]) in self.sel))
        self._list(v, _tr("Constraints and dimensions"), rows,
                   lambda cid: self.select([("c", cid)]))
        labels = dict(BOOLEANS)
        ops = [("%s: %s <- %s" % (_tr(labels[b["op"]]), b["target"], ", ".join(b["tools"])), i, False)
               for i, b in enumerate(sk["booleans"])]
        self._list(v, _tr("Operations (click = undo it)"), ops, self.remove_boolean)


def _next_con(sk):
    used = {c["id"] for c in sk["constraints"]}
    k = 1
    while "c%d" % k in used:
        k += 1
    return "c%d" % k


def _pen(color, width, style=Qt.SolidLine):
    pen = QPen(color, width)
    pen.setCosmetic(True)
    pen.setStyle(style)
    return pen


def _path(xy, loops, closed):
    path = QtGui.QPainterPath()
    for pts in loops:
        if not pts:
            continue
        path.moveTo(xy(*pts[0]))
        for p in pts[1:]:
            path.lineTo(xy(*p))
        if closed:
            path.closeSubpath()
    return path


def _distance(p, a, b):
    dn, dz = b[0] - a[0], b[1] - a[1]
    l2 = dn * dn + dz * dz
    t = 0.0 if l2 < 1e-18 else max(0.0, min(1.0, ((p[0] - a[0]) * dn + (p[1] - a[1]) * dz) / l2))
    return math.hypot(p[0] - a[0] - t * dn, p[1] - a[1] - t * dz)


def _inside(p, pts):
    inside = False
    for (x1, y1), (x2, y2) in zip(pts, pts[1:] + pts[:1]):
        if (y1 > p[1]) != (y2 > p[1]) and p[0] < x1 + (p[1] - y1) * (x2 - x1) / (y2 - y1):
            inside = not inside
    return inside
