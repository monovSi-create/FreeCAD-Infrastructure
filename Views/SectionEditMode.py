# -*- coding: utf-8 -*-
# Infrastructure Workbench - Views/SectionEditMode.py
#
# Drawing and editing of the figures INSIDE a defined cross section (Edit mode
# of the Section View), the counterpart of ProfileEditMode / AlignmentEditMode.
#
# Scene: x = n (offset, + right), y = -(z * vexag). Figures live in
# SectionModel (a list of dicts) and are written to the section's Content by
# the owner (SectionView.set_figures).
#
# Tools (SectionToolPanel): polyline / polygon (click points, RMB or Esc ends,
# Shift = horizontal / vertical segments), rectangle (two corners), delete.
# With no tool, or on a vertex while drawing has not begun: click selects a
# vertex, a second click drags it; a click on a figure selects the figure; the
# Delete / X key removes the selected vertex or figure.

from InfraI18n import tr as _tr
import InfraUnits as U
import FreeCAD as App

from PySide2 import QtWidgets, QtCore, QtGui
from PySide2.QtCore import Qt, QPointF
from PySide2.QtGui import QPen, QBrush, QColor

from CrossSection import SectionModel as M

IDLE = "idle"
DRAWING = "drawing"        # polyline / polygon under way
RECT = "rect"              # rectangle: first corner placed
DRAG = "drag"              # dragging a vertex
BOUND = "bound"            # dragging a boundary handle of the section
MIN_SIZE = 0.5             # smallest width / height of a section, m
COLOR_BOUND = QColor(210, 50, 50)

COLOR_PREVIEW = QColor(30, 120, 220)
COLOR_HANDLE = QColor(255, 255, 255)
COLOR_HANDLE_SEL = QColor(255, 160, 0)
COLOR_HANDLE_EDGE = QColor(30, 60, 160)

_PX = 8.0       # hit tolerance, pixels


class SectionEditMode:
    def __init__(self, scene, gview, owner):
        self._scene = scene
        self._gview = gview
        self._owner = owner
        self.enabled = False
        self._state = IDLE
        self._pts = []             # points of the figure being drawn [(n, z)]
        self._anchor = None        # first corner of a rectangle
        self._sel = (None, None)   # (figure id, vertex index or None)
        self._drag_figs = None
        self._bound = None         # which boundary is dragged: left right top bottom
        self._items = []           # preview / handle items

    # ------------------------------------------------------------------ state
    def tool(self):
        return self._owner._panel.tool()

    def selected(self):
        return self._sel

    def select_figure(self, fid):
        self._sel = (fid, None)
        self.rebuild_overlay()
        self._owner._sync_figure_list()

    def reset(self):
        self._state = IDLE
        self._pts = []
        self._anchor = None
        self._sel = (None, None)
        self._drag_figs = None
        self._items = []

    def before_rebuild(self):
        """The scene is about to be cleared: forget the items."""
        self._items = []

    def active(self):
        return self.enabled and self._owner._section is not None

    # -------------------------------------------------------------- geometry
    def _vexag(self):
        return max(float(self._owner._vexag()), 1e-9)

    def to_model(self, sx, sy):
        return sx, -sy / self._vexag()

    def _tol(self, px=_PX):
        t = self._gview.transform()
        return px / max(abs(t.m11()), 1e-12), px / max(abs(t.m22()), 1e-12) / self._vexag()

    def _figures(self):
        return self._drag_figs if self._drag_figs is not None else self._owner.figures()

    def _snap(self, n, z, last=None):
        """Snap to a vertex of any figure or of the cut within the tolerance;
        Shift: horizontal / vertical from the previous point."""
        tn, tz = self._tol()
        hit = M.nearest_vertex(self._figures(), n, z, tn, tz)
        if hit is not None:
            f = M.find(self._figures(), hit[0])
            n, z = f["pts"][hit[1]]
        if last is not None and (QtWidgets.QApplication.keyboardModifiers() & Qt.ShiftModifier):
            t = self._gview.transform()
            dx = abs((n - last[0]) * t.m11())
            dy = abs((z - last[1]) * t.m22() * self._vexag())
            if dx >= dy:
                z = last[1]
            else:
                n = last[0]
        return float(n), float(z)

    # ----------------------------------------------------------------- items
    def _clear_items(self):
        for it in self._items:
            try:
                if it.scene() is self._scene:
                    self._scene.removeItem(it)
            except RuntimeError:
                pass
        self._items = []

    def _line(self, a, b, pen):
        e = self._vexag()
        it = self._scene.addLine(a[0], -a[1] * e, b[0], -b[1] * e, pen)
        it.setZValue(40)
        self._items.append(it)
        return it

    def _handle(self, n, z, selected=False):
        e = self._vexag()
        r = 3.5
        it = self._scene.addRect(-r, -r, 2 * r, 2 * r,
                                 QPen(COLOR_HANDLE_EDGE, 1.2),
                                 QBrush(COLOR_HANDLE_SEL if selected else COLOR_HANDLE))
        it.setFlag(QtWidgets.QGraphicsItem.ItemIgnoresTransformations, True)
        it.setPos(n, -z * e)
        it.setZValue(45)
        self._items.append(it)

    def rebuild_overlay(self):
        """Handles of every figure (+ the selection) and the preview."""
        self._clear_items()
        if not self.active():
            return
        self._bound_handles()
        sel_id, sel_idx = self._sel
        for f in self._figures():
            for i, p in enumerate(f["pts"]):
                self._handle(p[0], p[1], f["id"] == sel_id and (sel_idx is None or sel_idx == i))
        if sel_id is not None:
            f = M.find(self._figures(), sel_id)
            if f is not None:
                pen = QPen(COLOR_HANDLE_SEL, 2.4)
                pen.setCosmetic(True)
                pts = f["pts"]
                for a, b in zip(pts, pts[1:] + ([pts[0]] if f["closed"] else [])):
                    self._line(a, b, pen)

    # ------------------------------------------------------ boundary handles
    def _bound_points(self):
        """{'left': (n, z), ...}: the handles at the middles of the edges."""
        wl, wr, z0, z1 = self._owner._bounds()
        nm, zm = (wr - wl) / 2.0, (z0 + z1) / 2.0
        return {"left": (-wl, zm), "right": (wr, zm), "top": (nm, z1), "bottom": (nm, z0)}

    def _bound_handles(self):
        if not getattr(self._owner, "show_bounds", True):
            return
        e = self._vexag()
        for name, (n, z) in self._bound_points().items():
            r = 5.0
            path = QtGui.QPainterPath()
            path.moveTo(0, -r)
            path.lineTo(r, 0)
            path.lineTo(0, r)
            path.lineTo(-r, 0)
            path.closeSubpath()
            it = self._scene.addPath(path, QPen(COLOR_BOUND, 1.4), QBrush(QColor(255, 220, 220)))
            it.setFlag(QtWidgets.QGraphicsItem.ItemIgnoresTransformations, True)
            it.setPos(n, -z * e)
            it.setZValue(46)
            self._items.append(it)

    def _bound_at(self, n, z):
        if not getattr(self._owner, "show_bounds", True):
            return None
        tn, tz = self._tol(10.0)
        for name, (bn, bz) in self._bound_points().items():
            if abs(bn - n) <= tn and abs(bz - z) <= tz:
                return name
        return None

    def _preview(self, n, z):
        """Rubber band while drawing."""
        self.rebuild_overlay()
        pen = QPen(COLOR_PREVIEW, 2.0)
        pen.setCosmetic(True)
        pen.setStyle(Qt.DashLine)
        tool = self.tool()
        if self._state == DRAWING and self._pts:
            pts = self._pts + [(n, z)]
            for a, b in zip(pts, pts[1:]):
                self._line(a, b, pen)
            if tool == "polygon" and len(pts) >= 3:
                self._line(pts[-1], pts[0], pen)
            for p in self._pts:
                self._handle(p[0], p[1], True)
        elif self._state == RECT and self._anchor is not None:
            a = self._anchor
            c = M.rect_points(a[0], a[1], n, z)
            for i in range(4):
                self._line(c[i], c[(i + 1) % 4], pen)
        self._handle(n, z, False)

    # ----------------------------------------------------------------- events
    def handle_press(self, event, sx, sy):
        """LMB / RMB press. Returns True if the event was used."""
        if not self.active():
            return False
        if event.button() == Qt.RightButton:
            return self._finish_or_off()
        if event.button() != Qt.LeftButton:
            return False
        n, z = self.to_model(sx, sy)
        tool = self.tool()
        figs = self._owner.figures()

        if tool == "delete":
            fid = M.figure_at(figs, n, z, self._tol()[0])
            if fid is not None:
                self._owner.set_figures(M.delete_figure(figs, fid))
                self._sel = (None, None)
                self.rebuild_overlay()
            return True

        # a boundary handle: drag it (not while drawing)
        if self._state == IDLE:
            b = self._bound_at(n, z)
            if b is not None:
                self._state = BOUND
                self._bound = b
                self._owner._status.setText(_tr("Boundary '%s': drag, release to apply") % b)
                return True

        # a vertex under the cursor: select, then drag (not while drawing)
        if self._state == IDLE:
            tn, tz = self._tol()
            hit = M.nearest_vertex(figs, n, z, tn, tz)
            if hit is not None:
                if self._sel == (hit[0], hit[1]):
                    self._state = DRAG
                    self._drag_figs = [dict(f, pts=[list(p) for p in f["pts"]]) for f in figs]
                else:
                    self._sel = (hit[0], hit[1])
                    self.rebuild_overlay()
                    self._owner._sync_figure_list()
                    self._owner._status.setText(
                        _tr("Vertex selected. Click it again to drag, Del = delete it"))
                return True

        if tool in ("polyline", "polygon"):
            last = self._pts[-1] if self._pts else None
            n, z = self._snap(n, z, last)
            self._pts.append((n, z))
            self._state = DRAWING
            self._sel = (None, None)
            self._preview(n, z)
            self._owner._status.setText(
                _tr("%s: %d point(s). Click = add, RMB / Esc = finish") % (tool.capitalize(), len(self._pts)))
            return True
        if tool == "rect":
            n, z = self._snap(n, z)
            if self._state != RECT:
                self._state = RECT
                self._anchor = (n, z)
                self._preview(n, z)
            else:
                a = self._anchor
                if abs(a[0] - n) > 1e-6 and abs(a[1] - z) > 1e-6:
                    figs2, fid = M.add_figure(figs, "Rectangle", [list(a), [n, z]])
                    self._owner.set_figures(figs2)
                    self._sel = (fid, None)
                self._state = IDLE
                self._anchor = None
                self.rebuild_overlay()
            return True

        # no tool: select a figure or deselect
        fid = M.figure_at(figs, n, z, self._tol()[0])
        self._sel = (fid, None)
        self.rebuild_overlay()
        self._owner._sync_figure_list()
        return fid is not None

    def handle_move(self, event, sx, sy):
        if not self.active():
            return False
        n, z = self.to_model(sx, sy)
        if self._state == BOUND:
            wl, wr, z0, z1 = self._owner._bounds()
            b = self._bound
            if b == "left":
                wl = max(-n, MIN_SIZE / 2.0)
            elif b == "right":
                wr = max(n, MIN_SIZE / 2.0)
            elif b == "top":
                z1 = max(z, z0 + MIN_SIZE)
            else:
                z0 = min(z, z1 - MIN_SIZE)
            self._owner.set_bounds_live((wl, wr, z0, z1))
            self.rebuild_overlay()
            self._owner._status.setText(_tr("Left %s  Right %s  z %.2f .. %.2f") % (U.fmt_dim(wl, suffix=True), U.fmt_dim(wr, suffix=True), z0, z1))
            return True
        if self._state == DRAG and self._sel[0] is not None:
            n, z = self._snap_drag(n, z)
            self._drag_figs = M.move_point(self._owner.figures(), self._sel[0], self._sel[1], n, z)
            self._owner.redraw(self._drag_figs)
            self.rebuild_overlay()
            self._owner._status.setText(_tr("n=%s  z=%.3f") % (U.fmt_dim(n, suffix=True), z))
            return True
        if self._state in (DRAWING, RECT):
            last = self._pts[-1] if (self._state == DRAWING and self._pts) else None
            n, z = self._snap(n, z, last)
            self._preview(n, z)
            return True
        return False

    def _snap_drag(self, n, z):
        figs = [f for f in self._owner.figures() if f["id"] != self._sel[0]]
        tn, tz = self._tol()
        hit = M.nearest_vertex(figs, n, z, tn, tz)
        if hit is not None:
            f = M.find(figs, hit[0])
            return tuple(f["pts"][hit[1]])
        return n, z

    def handle_release(self, event, sx, sy):
        if self._state == BOUND:
            self._state = IDLE
            self._bound = None
            self._owner.commit_bounds()
            self.rebuild_overlay()
            return True
        if self._state == DRAG:
            figs = self._drag_figs
            self._drag_figs = None
            self._state = IDLE
            if figs is not None:
                self._owner.set_figures(figs)
            self.rebuild_overlay()
            return True
        return False

    def _finish_or_off(self):
        """RMB / Esc: finish a figure, else cancel, else switch the tool off."""
        tool = self.tool()
        if self._state == DRAWING:
            need = 3 if tool == "polygon" else 2
            if len(self._pts) >= need:
                kind = "Polygon" if tool == "polygon" else "Polyline"
                figs, fid = M.add_figure(self._owner.figures(), kind, [list(p) for p in self._pts])
                self._owner.set_figures(figs)
                self._sel = (fid, None)
            self._pts = []
            self._state = IDLE
            self.rebuild_overlay()
            return True
        if self._state == RECT:
            self._state = IDLE
            self._anchor = None
            self.rebuild_overlay()
            return True
        if self._sel != (None, None):
            self._sel = (None, None)
            self.rebuild_overlay()
            self._owner._sync_figure_list()
            return True
        if tool != "none":
            self._owner._panel.set_tool("none")
            return True
        return False

    def handle_key(self, event):
        if not self.active():
            return False
        key = event.key()
        if key == Qt.Key_Escape:
            if self._state == BOUND:
                self._state = IDLE
                self._bound = None
                self._owner.set_bounds_live(None)
                self.rebuild_overlay()
                return True
            if self._state == DRAG:
                self._drag_figs = None
                self._state = IDLE
                self._owner.redraw(None)
                self.rebuild_overlay()
                return True
            return self._finish_or_off()
        if key in (Qt.Key_Delete, Qt.Key_X):
            return self.delete_selected()
        return False

    def delete_selected(self):
        fid, idx = self._sel
        if fid is None:
            return False
        figs = self._owner.figures()
        if idx is not None:
            figs = M.delete_point(figs, fid, idx)
            f = M.find(figs, fid)
            self._sel = (fid, None) if f is not None else (None, None)
        else:
            figs = M.delete_figure(figs, fid)
            self._sel = (None, None)
        self._owner.set_figures(figs)
        self.rebuild_overlay()
        return True
