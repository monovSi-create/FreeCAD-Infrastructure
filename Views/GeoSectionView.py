# -*- coding: utf-8 -*-
# Infrastructure Workbench - Views/GeoSectionView.py
#
# Editor of a geological section: the layers between two boreholes (or along any
# polyline), drawn in (distance, elevation). The user corrects complex shapes -
# lenses, pinch-outs, folds - by moving / adding manual points on the horizons;
# every change rebuilds the surfaces and the solids of the whole model.
#
#   LMB on a handle      drag (all moves are live in this view)
#   double click         new point on the active horizon
#   RMB                  menu: delete a point, set its elevation, lens here
#   Del                  delete the selected point
#   wheel / middle drag  zoom / pan          Ctrl+Z / Ctrl+Y  undo / redo

from InfraI18n import tr as _tr
from InfraI18n import combo as _combo
import math

import FreeCAD as App

from PySide2 import QtWidgets, QtCore, QtGui

from InfraGeology import GeoData as GD
from InfraGeology import GeologyFeature as GF
from InfraGeology import Horizons, SectionGeo as SG

_VIEWS = {}


def _qc(rgb, a=255):
    return QtGui.QColor(int(rgb[0] * 255), int(rgb[1] * 255), int(rgb[2] * 255), a)


def _nice(step):
    e = 10 ** math.floor(math.log10(step))
    for m in (1, 2, 5, 10):
        if m * e >= step:
            return m * e
    return 10 * e


class _Canvas(QtWidgets.QGraphicsView):
    def __init__(self, owner):
        super().__init__(owner.scene)
        self.owner = owner
        self.setRenderHint(QtGui.QPainter.Antialiasing)
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)
        self.setTransformationAnchor(QtWidgets.QGraphicsView.NoAnchor)
        self.setResizeAnchor(QtWidgets.QGraphicsView.NoAnchor)
        self.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        self.setViewportUpdateMode(QtWidgets.QGraphicsView.FullViewportUpdate)
        self.setFocusPolicy(QtCore.Qt.StrongFocus)
        self.setBackgroundBrush(QtGui.QColor(250, 250, 250))
        self._pan = None

    # zoom around the cursor
    def wheelEvent(self, ev):
        f = 1.2 if ev.angleDelta().y() > 0 else 1 / 1.2
        p = self.mapToScene(ev.pos())
        self.scale(f, f)
        q = self.mapToScene(ev.pos())
        self.translate(q.x() - p.x(), q.y() - p.y())

    def mousePressEvent(self, ev):
        self.setFocus()
        if ev.button() == QtCore.Qt.MiddleButton:
            self._pan = ev.pos()
            self.setCursor(QtCore.Qt.ClosedHandCursor)
            return
        self.owner.on_press(ev)

    def mouseMoveEvent(self, ev):
        if self._pan is not None:
            d = ev.pos() - self._pan
            self._pan = ev.pos()
            s = self.transform().m11()
            self.translate(d.x() / s, d.y() / self.transform().m22())
            return
        self.owner.on_move(ev)

    def mouseReleaseEvent(self, ev):
        if self._pan is not None and ev.button() == QtCore.Qt.MiddleButton:
            self._pan = None
            self.unsetCursor()
            return
        self.owner.on_release(ev)

    def mouseDoubleClickEvent(self, ev):
        self.owner.on_double(ev)

    def keyPressEvent(self, ev):
        if not self.owner.on_key(ev):
            super().keyPressEvent(ev)

    def contextMenuEvent(self, ev):
        self.owner.on_menu(ev)

    # grid and labels in screen space
    def drawForeground(self, painter, rect):
        painter.save()
        painter.resetTransform()
        w, h = self.viewport().width(), self.viewport().height()
        tr = self.transform()
        sx, sy = tr.m11(), tr.m22()
        ve = self.owner.vexag
        font = QtGui.QFont()
        font.setPointSize(8)
        painter.setFont(font)
        painter.setPen(QtGui.QColor(110, 110, 110))
        # distance ruler (bottom)
        step = _nice(60.0 / max(sx, 1e-9))
        a = self.mapToScene(0, 0)
        b = self.mapToScene(w, h)
        x = math.ceil(a.x() / step) * step
        while x < b.x():
            px = self.mapFromScene(QtCore.QPointF(x, 0)).x()
            painter.drawLine(px, h - 8, px, h)
            painter.drawText(px + 2, h - 10, "%g" % round(x, 6))
            x += step
        # elevation ruler (left)
        zstep = _nice(40.0 / max(abs(sy) / ve, 1e-9))
        z0, z1 = -b.y() / ve, -a.y() / ve
        z = math.ceil(z0 / zstep) * zstep
        while z < z1:
            py = self.mapFromScene(QtCore.QPointF(0, -z * ve)).y()
            painter.drawLine(0, py, 8, py)
            painter.drawText(10, py + 4, "%g" % round(z, 6))
            z += zstep
        painter.restore()

    def drawBackground(self, painter, rect):
        super().drawBackground(painter, rect)
        ve = self.owner.vexag
        sx = self.transform().m11()
        step = _nice(60.0 / max(sx, 1e-9))
        pen = QtGui.QPen(QtGui.QColor(228, 228, 228))
        pen.setCosmetic(True)
        painter.setPen(pen)
        x = math.floor(rect.left() / step) * step
        while x < rect.right():
            painter.drawLine(QtCore.QPointF(x, rect.top()), QtCore.QPointF(x, rect.bottom()))
            x += step
        zstep = _nice(40.0 / max(abs(self.transform().m22()) / ve, 1e-9))
        z = math.floor(-rect.bottom() / ve / zstep) * zstep
        while z * ve < -rect.top():
            painter.drawLine(QtCore.QPointF(rect.left(), -z * ve), QtCore.QPointF(rect.right(), -z * ve))
            z += zstep


class GeoSectionView(QtWidgets.QWidget):
    HANDLE_PX = 7

    def __init__(self, model, section=None, parent=None):
        super().__init__(parent)
        self.model = model
        self.section = section
        self.vexag = 2.0
        self.live = True
        self.active = 1            # horizon being edited: int k, or "gwl"
        self.tool = "edit"
        self.sel = None            # (key, cid) of the selected manual point
        self._drag = None
        self._undo, self._redo = [], []
        self._busy = False
        self.scene = QtWidgets.QGraphicsScene(self)
        self.canvas = _Canvas(self)
        self._build_ui()
        self.setWindowTitle(_tr("Geology section"))
        GF.add_listener(self._model_changed)
        self.reload()
        self.fit()

    # -- ui ------------------------------------------------------------------
    def _build_ui(self):
        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(2, 2, 2, 2)
        bar = QtWidgets.QHBoxLayout()
        v.addLayout(bar)
        bar.addWidget(QtWidgets.QLabel(_tr("Section:")))
        self.c_section = _combo()
        self.c_section.currentIndexChanged.connect(self._pick_section)
        bar.addWidget(self.c_section)
        bar.addWidget(QtWidgets.QLabel(_tr("Horizon:")))
        self.c_hor = _combo()
        self.c_hor.currentIndexChanged.connect(self._pick_horizon)
        bar.addWidget(self.c_hor)
        self.tool_btns = {}
        for key, text, tip in (("edit", _tr("Edit"), _tr("Drag points; double click adds a point to the active horizon")),
                               ("point", _tr("Add point"), _tr("Each click adds a point to the active horizon")),
                               ("lens", _tr("Lens..."), _tr("Click where a layer must have a given thickness"))):
            b = QtWidgets.QToolButton()
            b.setText(text)
            b.setToolTip(tip)
            b.setCheckable(True)
            b.clicked.connect(lambda _=False, k=key: self.set_tool(k))
            bar.addWidget(b)
            self.tool_btns[key] = b
        self.tool_btns["edit"].setChecked(True)
        bar.addWidget(QtWidgets.QLabel(_tr("V.Exag")))
        self.s_exag = QtWidgets.QDoubleSpinBox()
        self.s_exag.setRange(0.1, 100)
        self.s_exag.setValue(self.vexag)
        self.s_exag.setSingleStep(0.5)
        self.s_exag.valueChanged.connect(self._set_exag)
        bar.addWidget(self.s_exag)
        b = QtWidgets.QToolButton()
        b.setText(_tr("Fit"))
        b.clicked.connect(self.fit)
        bar.addWidget(b)
        self.chk_live = QtWidgets.QCheckBox(_tr("Rebuild 3D on every change"))
        self.chk_live.setChecked(True)
        self.chk_live.toggled.connect(lambda on: setattr(self, "live", on))
        bar.addWidget(self.chk_live)
        b = QtWidgets.QToolButton()
        b.setText(_tr("Rebuild 3D"))
        b.clicked.connect(self.rebuild_3d)
        bar.addWidget(b)
        bar.addStretch(1)
        v.addWidget(self.canvas, 1)
        self.status = QtWidgets.QLabel("")
        v.addWidget(self.status)

    def set_tool(self, key):
        self.tool = key
        for k, b in self.tool_btns.items():
            b.setChecked(k == key)
        self.canvas.setCursor(QtCore.Qt.CrossCursor if key != "edit" else QtCore.Qt.ArrowCursor)

    # -- data ----------------------------------------------------------------
    def reload(self):
        self.data = GF.load_data(self.model)
        secs = GF.sections_of(self.model)
        self._busy = True
        self.c_section.clear()
        for s in secs:
            self.c_section.addItem(s.Label, s.Name)
        if self.section is None and secs:
            self.section = secs[0]
        if self.section is not None:
            i = self.c_section.findData(self.section.Name)
            self.c_section.setCurrentIndex(max(0, i))
        self.path = GF.section_path(self.section) if self.section is not None else []
        self._fill_horizons()
        self._busy = False
        self._resurf()
        self.redraw()

    def _fill_horizons(self):
        cur = self.active
        self.c_hor.clear()
        for k, lay in enumerate(self.data["layers"]):
            self.c_hor.addItem(_tr("Top of %s") % lay["name"] if k else _tr("Ground surface (top of %s)") % lay["name"], k)
        self.c_hor.addItem(_tr("Water table"), "gwl")
        i = self.c_hor.findData(cur)
        self.c_hor.setCurrentIndex(i if i >= 0 else min(1, self.c_hor.count() - 1))
        self.active = self.c_hor.currentData()

    def _pick_section(self, i):
        if self._busy or i < 0:
            return
        name = self.c_section.itemData(i)
        self.section = self.model.Document.getObject(name)
        self.path = GF.section_path(self.section)
        self.sel = None
        self._resurf()
        self.redraw()
        self.fit()

    def _pick_horizon(self, i):
        if self._busy or i < 0:
            return
        self.active = self.c_hor.itemData(i)
        self.redraw()

    def _set_exag(self, v):
        c = self.canvas.mapToScene(self.canvas.viewport().rect().center())
        z = -c.y() / self.vexag
        self.vexag = v
        self.redraw()
        self.canvas.centerOn(c.x(), -z * v)

    def _model_changed(self, model):
        if model is self.model and not self._busy:
            self.reload()

    def _resurf(self):
        m = self.model
        base = None if m.AutoBase else m.BaseElevation
        self.surf = Horizons.Surfaces(self.data, m.Method, m.Smoothing, base)

    # -- drawing -------------------------------------------------------------
    def _offset_tol(self):
        if self.section is not None and self.section.MaxOffset > 0:
            return self.section.MaxOffset
        return GF.default_offset(self.path) if len(self.path) > 1 else 5.0

    def redraw(self):
        sc = self.scene
        sc.clear()
        if len(self.path) < 2:
            sc.addText(_tr("The section has no line. Make a section first."))
            return
        ve = self.vexag
        total = SG.path_length(self.path)
        step = self.section.Step if self.section is not None and self.section.Step > 0 else max(total / 200.0, 0.2)
        self.prof = SG.profile(self.surf, self.path, step)
        prof = self.prof
        n = self.surf.n
        # layers
        for k, lay in enumerate(self.data["layers"]):
            for poly in SG.layer_polygons(prof, k):
                qp = QtGui.QPolygonF([QtCore.QPointF(s, -z * ve) for s, z in poly])
                it = sc.addPolygon(qp, QtGui.QPen(QtCore.Qt.NoPen), QtGui.QBrush(_qc(lay["color"], 235)))
                it.setZValue(1)
        # horizon lines (where they separate something)
        for k in range(n + 1):
            pen = QtGui.QPen(QtGui.QColor(70, 70, 70) if k != self.active else QtGui.QColor(200, 30, 30))
            pen.setCosmetic(True)
            pen.setWidthF(1.0 if k != self.active else 2.0)
            if k in range(n + 1):
                self._line(prof, k, pen)
        # water table
        if prof["gwl"] is not None:
            pen = QtGui.QPen(QtGui.QColor(30, 90, 220) if self.active != "gwl" else QtGui.QColor(200, 30, 30))
            pen.setCosmetic(True)
            pen.setStyle(QtCore.Qt.DashLine)
            pen.setWidthF(2.0 if self.active == "gwl" else 1.4)
            path = QtGui.QPainterPath()
            for i, (s, z) in enumerate(zip(prof["s"], prof["gwl"])):
                (path.moveTo if i == 0 else path.lineTo)(s, -z * ve)
            it = sc.addPath(path, pen)
            it.setZValue(6)
        # boreholes
        tol = self._offset_tol()
        w = total * 0.006
        for b in SG.project_boreholes(self.data, self.path, tol):
            colors = dict((l["name"], l["color"]) for l in self.data["layers"])
            for iv in b["intervals"]:
                r = QtCore.QRectF(b["s"] - w, -(b["z"] - iv["from"]) * ve, 2 * w, (iv["to"] - iv["from"]) * ve)
                it = sc.addRect(r, QtGui.QPen(QtGui.QColor(20, 20, 20), 0), QtGui.QBrush(_qc(colors.get(iv["layer"], (.5, .5, .5)))))
                it.setZValue(8)
            if not b["intervals"]:
                it = sc.addRect(QtCore.QRectF(b["s"] - w, -b["z"] * ve, 2 * w, b["depth"] * ve),
                                QtGui.QPen(QtGui.QColor(20, 20, 20), 0))
                it.setZValue(8)
            txt = sc.addSimpleText("%s%s" % (b["name"], "" if abs(b["offset"]) < 0.01 else " (%+.1f m)" % b["offset"]))
            txt.setFlag(QtWidgets.QGraphicsItem.ItemIgnoresTransformations, True)
            txt.setPos(b["s"], -b["z"] * ve - 4)
            txt.setBrush(QtGui.QBrush(QtGui.QColor(20, 20, 20)))
            txt.setZValue(12)
            # measured contacts: locked diamonds
            for k, zz in b["known"].items():
                d = self._marker(b["s"], zz, "diamond")
                d.setData(0, "bh")
        # manual points
        for key in list(range(n)) + ["gwl"]:
            for c in SG.control_on_path(self.data, key, self.path, tol):
                h = self._marker(c["s"], c["z"], "circle")
                h.setData(0, "ctl")
                h.setData(1, key)
                h.setData(2, c["id"])
                if self.sel == (key, c["id"]):
                    h.setBrush(QtGui.QBrush(QtGui.QColor(255, 210, 0)))
                elif key == self.active:
                    h.setBrush(QtGui.QBrush(QtGui.QColor(230, 40, 40)))
                else:
                    h.setBrush(QtGui.QBrush(QtGui.QColor(255, 255, 255)))
        r = sc.itemsBoundingRect()
        sc.setSceneRect(r.adjusted(-total, -total, total, total))
        self._status("")

    def _line(self, prof, k, pen):
        ve = self.vexag
        sc = self.scene
        path = QtGui.QPainterPath()
        pen_on = False
        s, z = prof["s"], prof["z"]
        n = self.surf.n
        for i in range(len(s)):
            # the top of layer k is a real contact where layer k-1 exists above or k is the ground / base
            real = (k == 0) or (k == n) or (z[i][k - 1] - z[i][k] > 1e-3) or (z[i][k] - z[i][k + 1] > 1e-3 if k < n else True)
            if real:
                (path.lineTo if pen_on else path.moveTo)(s[i], -z[i][k] * ve)
                pen_on = True
            else:
                pen_on = False
        it = sc.addPath(path, pen)
        it.setZValue(5)

    def _marker(self, s, z, shape):
        sc = self.scene
        r = self.HANDLE_PX
        pen = QtGui.QPen(QtGui.QColor(20, 20, 20))
        pen.setCosmetic(True)
        if shape == "circle":
            it = sc.addEllipse(-r, -r, 2 * r, 2 * r, pen, QtGui.QBrush(QtCore.Qt.white))
        else:
            poly = QtGui.QPolygonF([QtCore.QPointF(0, -r), QtCore.QPointF(r, 0), QtCore.QPointF(0, r), QtCore.QPointF(-r, 0)])
            it = sc.addPolygon(poly, pen, QtGui.QBrush(QtGui.QColor(30, 30, 30)))
            r = r * 0.75
            it.setScale(0.75)
        it.setFlag(QtWidgets.QGraphicsItem.ItemIgnoresTransformations, True)
        it.setPos(s, -z * self.vexag)
        it.setZValue(10 if shape == "circle" else 9)
        return it

    def fit(self):
        if len(self.path) < 2:
            return
        r = self.scene.itemsBoundingRect()
        if r.isEmpty():
            return
        self.canvas.fitInView(r.adjusted(-r.width() * 0.05, -r.height() * 0.1, r.width() * 0.05, r.height() * 0.1),
                              QtCore.Qt.KeepAspectRatio)

    def _status(self, text):
        self.status.setText(text)

    # -- mouse ---------------------------------------------------------------
    def _scene_pos(self, ev):
        p = self.canvas.mapToScene(ev.pos())
        return p.x(), -p.y() / self.vexag

    def _handle_at(self, ev):
        r = self.HANDLE_PX + 3
        rect = QtCore.QRect(ev.pos().x() - r, ev.pos().y() - r, 2 * r, 2 * r)
        for it in self.canvas.items(rect):
            if it.data(0) == "ctl":
                return it
        return None

    def on_press(self, ev):
        if ev.button() == QtCore.Qt.RightButton:
            return
        s, z = self._scene_pos(ev)
        h = self._handle_at(ev)
        if self.tool == "edit":
            if h is not None:
                key, cid = h.data(1), h.data(2)
                self.sel = (key, cid)
                self._set_active(key)
                self._snapshot()
                self._drag = {"key": key, "cid": cid, "moved": False}
                self.redraw()
            else:
                self.sel = None
                self.redraw()
        elif self.tool == "point":
            self._add_point(s, z)
        elif self.tool == "lens":
            self._lens_dialog(s)

    def on_move(self, ev):
        s, z = self._scene_pos(ev)
        if self._drag is not None:
            d = self._drag
            d["moved"] = True
            if SG.move_point(self.data, d["key"], d["cid"], self.path, max(0.0, min(SG.path_length(self.path), s)), z):
                self._resurf()
                self.redraw()
        x, y, _a = SG.xy_at(self.path, max(0.0, s)) if len(self.path) > 1 else (0, 0, 0)
        lay = self.surf.layer_at(x, y, z) if len(self.path) > 1 else -1
        name = self.data["layers"][lay]["name"] if lay >= 0 else "-"
        self._status("s = %.2f   z = %.2f   X = %.2f   Y = %.2f   layer: %s" % (s, z, x, y, name))

    def on_release(self, ev):
        if self._drag is not None:
            moved = self._drag["moved"]
            self._drag = None
            if moved:
                self._commit("Move geology point")
            else:
                self._undo.pop() if self._undo else None

    def on_double(self, ev):
        if self.tool != "edit" or self._handle_at(ev) is not None:
            return
        s, z = self._scene_pos(ev)
        self._add_point(s, z)

    def on_key(self, ev):
        if ev.key() in (QtCore.Qt.Key_Delete, QtCore.Qt.Key_X) and self.sel is not None:
            self._delete_selected()
            return True
        if ev.key() == QtCore.Qt.Key_Escape:
            if self._drag is not None:
                self._cancel_drag()
            else:
                self.set_tool("edit")
            return True
        if ev.matches(QtGui.QKeySequence.Undo):
            self.undo()
            return True
        if ev.matches(QtGui.QKeySequence.Redo):
            self.redo()
            return True
        return False

    def on_menu(self, ev):
        h = self._handle_at(ev)
        s, z = self._scene_pos(ev)
        menu = QtWidgets.QMenu(self)
        if h is not None:
            key, cid = h.data(1), h.data(2)
            self.sel = (key, cid)
            a1 = menu.addAction(_tr("Set elevation..."))
            a2 = menu.addAction(_tr("Delete point"))
            act = menu.exec_(ev.globalPos())
            if act is a1:
                c = GD.find_control_point(self.data, key, cid)
                v, ok = QtWidgets.QInputDialog.getDouble(self, _tr("Elevation"), _tr("Elevation, m:"), c["z"], -1e6, 1e6, 3)
                if ok:
                    self._snapshot()
                    SG.move_point(self.data, key, cid, self.path, SG.project(self.path, c["x"], c["y"])[0], v)
                    self._after_edit("Set geology point elevation")
            elif act is a2:
                self._delete_selected()
            return
        a1 = menu.addAction(_tr("Add point to the active horizon here"))
        a2 = menu.addAction(_tr("Lens of a layer here..."))
        act = menu.exec_(ev.globalPos())
        if act is a1:
            self._add_point(s, z)
        elif act is a2:
            self._lens_dialog(s)

    # -- edits ---------------------------------------------------------------
    def _set_active(self, key):
        i = self.c_hor.findData(key)
        if i >= 0 and key != self.active:
            self._busy = True
            self.c_hor.setCurrentIndex(i)
            self._busy = False
            self.active = key

    def _add_point(self, s, z):
        s = max(0.0, min(SG.path_length(self.path), s))
        self._snapshot()
        pt = SG.add_point(self.data, self.active, self.path, s, z)
        if pt is None:
            self._undo.pop()
            self._status(_tr("A point cannot be put on a borehole or on another point"))
            return
        self.sel = (self.active, pt["id"])
        self._after_edit("Add geology point")

    def _lens_dialog(self, s):
        if not self.data["layers"]:
            return
        dlg = QtWidgets.QDialog(self)
        dlg.setWindowTitle(_tr("Lens"))
        f = QtWidgets.QFormLayout(dlg)
        cb = _combo()
        cb.addItems(GD.layer_names(self.data))
        i = self.active if isinstance(self.active, int) and self.active > 0 else 0
        cb.setCurrentIndex(max(0, min(cb.count() - 1, (self.active - 1) if isinstance(self.active, int) and self.active > 0 else 0)))
        sp = QtWidgets.QDoubleSpinBox()
        sp.setRange(0, 1000)
        sp.setDecimals(2)
        sp.setValue(2.0)
        sp.setSuffix(_tr(" m"))
        f.addRow(_tr("Layer"), cb)
        f.addRow(_tr("Thickness here (0 = pinch-out)"), sp)
        bb = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        f.addRow(bb)
        if dlg.exec_() != QtWidgets.QDialog.Accepted:
            return
        k = cb.currentIndex()
        self._snapshot()
        pt = SG.lens(self.data, self.surf, k, self.path, max(0.0, min(SG.path_length(self.path), s)), sp.value())
        if pt is None:
            self._undo.pop()
            self._status(_tr("A point cannot be put here"))
            return
        self._set_active(k + 1)
        self.sel = (k + 1, pt["id"])
        self._after_edit("Geology lens")

    def _delete_selected(self):
        if self.sel is None:
            return
        key, cid = self.sel
        self._snapshot()
        GD.remove_control_point(self.data, key, cid)
        self.sel = None
        self._after_edit("Delete geology point")

    def _cancel_drag(self):
        self._drag = None
        if self._undo:
            self.data = GD.from_json(self._undo.pop())
        self._resurf()
        self.redraw()

    # -- history and writing -------------------------------------------------
    def _snapshot(self):
        self._undo.append(GD.to_json(self.data))
        self._redo = []
        del self._undo[:-50]

    def undo(self):
        if self._undo:
            self._redo.append(GD.to_json(self.data))
            self.data = GD.from_json(self._undo.pop())
            self._after_edit("Undo geology edit", snapshot=False)

    def redo(self):
        if self._redo:
            self._undo.append(GD.to_json(self.data))
            self.data = GD.from_json(self._redo.pop())
            self._after_edit("Redo geology edit", snapshot=False)

    def _after_edit(self, label, snapshot=True):
        self._resurf()
        self.redraw()
        self._commit(label)

    def _commit(self, label):
        """Write the working copy into the model; with 'Rebuild 3D' also
        recompute the surfaces, the solids and the sections."""
        doc = self.model.Document
        self._busy = True
        try:
            QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
            doc.openTransaction(label)
            GF.save_data(self.model, self.data)
            if self.live:
                doc.recompute()
            doc.commitTransaction()
        finally:
            self._busy = False
            QtWidgets.QApplication.restoreOverrideCursor()

    def rebuild_3d(self):
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            self.model.touch()
            self.model.Document.recompute()
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()

    # -- life ----------------------------------------------------------------
    def closeEvent(self, ev):
        GF.remove_listener(self._model_changed)
        _VIEWS.pop((self.model.Document.Name, self.model.Name), None)
        super().closeEvent(ev)


def open_section(section):
    """Open (or raise) the section editor of the model the section belongs to."""
    model = GF.model_of(section)
    if model is None:
        return None
    key = (model.Document.Name, model.Name)
    view = _VIEWS.get(key)
    if view is not None:
        try:
            view.section = section
            view.reload()
            view.fit()
            view.show()
            view.raise_()
            return view
        except RuntimeError:
            _VIEWS.pop(key, None)
    view = GeoSectionView(model, section)
    _VIEWS[key] = view
    try:
        import FreeCADGui as Gui
        mdi = Gui.getMainWindow().findChild(QtWidgets.QMdiArea)
    except Exception:
        mdi = None
    view.setWindowTitle(_tr("Geology section - %s") % model.Label)
    if mdi is not None:
        sub = mdi.addSubWindow(view)
        sub.setAttribute(QtCore.Qt.WA_DeleteOnClose)
        sub.show()
    else:
        view.resize(1000, 600)
        view.show()
    view.fit()
    return view
