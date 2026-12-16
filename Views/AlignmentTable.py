# -*- coding: utf-8 -*-
# Infrastructure Workbench - Views/AlignmentTable.py
#
# TABLE view of an alignment (in the spirit of Civil 3D "Alignment Layout
# Parameters" and the Topomatic table of angle vertices). Two tabs:
#
#   Vertices (PI)   one row per vertex - X, Y, radius, entry / exit
#                   transition length are EDITABLE; the station of the PI, the
#                   deflection angle, the tangent length and the radius that
#                   was really built are computed. Add / insert / delete /
#                   move rows, and build an alignment row by row with
#                   "Straight by bearing..." and "Curve by radius...".
#   Elements        what the alignment is made of - Line / Curve / Spiral in /
#                   Spiral out with stations, length, radius, end points,
#                   bearings, deflection, tangent length, parameter A,
#                   direction (read only; select a row and the plan follows).
#
# Nothing is written to the document until Apply (or OK); the straights and
# curves added with the two builders are applied at once.
#
# The data logic is in InfraAlignment/LayoutTable.py (pure, tested).

from InfraI18n import tr as _tr
from InfraI18n import combo as _combo
import json
import math

import FreeCAD as App
from FreeCAD import Vector

from PySide2 import QtWidgets, QtGui, QtCore
from PySide2.QtCore import Qt

from InfraAlignment import LayoutTable as T
from InfraAlignment.AlignmentElements import deserialize_elements
from InfraAlignment.AlignmentStyle import format_station
from Views.Widgets import NumberSpin, LengthSpin

PI_COLUMNS = ["#", "X", "Y", _tr("Radius"), _tr("Spiral in"), _tr("Spiral out"),
              "PK of PI", _tr("Deflection"), _tr("Tangent"), _tr("Built R")]
_EDITABLE = {1: "x", 2: "y", 3: "radius", 4: "spiral_in", 5: "spiral_out"}

ELEMENT_COLUMNS = ["#", _tr("Type"), _tr("Start PK"), _tr("End PK"), _tr("Length"), _tr("Radius"),
                   _tr("Start X"), _tr("Start Y"), _tr("End X"), _tr("End Y"), _tr("Bearing in"),
                   _tr("Bearing out"), _tr("Delta"), _tr("Tangent"), "A", _tr("Turn")]

_GREY = QtGui.QColor(238, 238, 238)
_WARN = QtGui.QColor(255, 224, 170)
_BAD = QtGui.QColor(255, 190, 190)


def _len(v, nd=3):
    """A model length (metres) as text in the document's unit."""
    import InfraUnits as U
    return U.fmt_length(v, nd)


def _headers(columns, length_columns):
    import InfraUnits as U
    unit = U.length_unit()
    return [(c + " [" + unit + "]") if i in length_columns else c
            for i, c in enumerate(columns)]


def _fmt(v, nd=3):
    return "" if v is None else ("%.*f" % (nd, v))


def _pk(s):
    return format_station("{pk}+{rest:06.3f}", s) if s is not None else ""


def _dms(deg):
    d = int(deg)
    m = int((deg - d) * 60.0)
    s = ((deg - d) * 60.0 - m) * 60.0
    return "%d" % d + chr(176) + "%02d'%05.2f\"" % (m, s)


class _StraightDialog(QtWidgets.QDialog):
    """Bearing and length of the next straight."""

    def __init__(self, bearing, need_start, parent=None):
        super().__init__(parent)
        self.setWindowTitle(_tr("Straight by bearing and length"))
        form = QtWidgets.QFormLayout(self)
        self.x = self.y = None
        if need_start:
            self.x = LengthSpin()
            self.y = LengthSpin()
            for sp in (self.x, self.y):
                sp.setRange(-1e9, 1e9)
                sp.setDecimals(3)
            form.addRow(_tr("Start X"), self.x)
            form.addRow(_tr("Start Y"), self.y)
        self.bearing = NumberSpin()
        self.bearing.setRange(0.0, 360.0)
        self.bearing.setDecimals(4)
        self.bearing.setSuffix(_tr(" deg"))
        self.bearing.setValue(bearing if bearing is not None else 0.0)
        self.bearing.setToolTip(_tr("Azimuth: 0 = North, clockwise"))
        form.addRow(_tr("Bearing"), self.bearing)
        self.length = LengthSpin()
        self.length.setRange(0.001, 1e7)
        self.length.setDecimals(3)
        self.length.setValue(100.0)
        self.length.setSuffix(_tr(" m"))
        form.addRow(_tr("Length"), self.length)
        box = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        form.addRow(box)


class _CurveDialog(QtWidgets.QDialog):
    """Radius, size, side and transitions of the next curve."""

    def __init__(self, need_bearing, bearing, parent=None):
        super().__init__(parent)
        self.setWindowTitle(_tr("Curve by radius"))
        form = QtWidgets.QFormLayout(self)
        self.bearing = None
        if need_bearing:
            self.bearing = NumberSpin()
            self.bearing.setRange(0.0, 360.0)
            self.bearing.setDecimals(4)
            self.bearing.setSuffix(_tr(" deg"))
            self.bearing.setValue(bearing or 0.0)
            form.addRow(_tr("Start bearing"), self.bearing)
        self.radius = LengthSpin()
        self.radius.setRange(0.1, 1e7)
        self.radius.setDecimals(3)
        self.radius.setValue(200.0)
        self.radius.setSuffix(_tr(" m"))
        form.addRow(_tr("Radius"), self.radius)
        self.by = _combo()
        self.by.addItems(["Arc length", "Deflection angle"])
        self.size = NumberSpin()
        self.size.setRange(0.001, 1e7)
        self.size.setDecimals(3)
        self.size.setValue(100.0)
        self.by.currentIndexChanged.connect(self._by_changed)
        form.addRow(_tr("Given by"), self.by)
        form.addRow(_tr("Value"), self.size)
        self.side = _combo()
        self.side.addItems(["left", "right"])
        form.addRow(_tr("Turns to the"), self.side)
        self.s_in = LengthSpin()
        self.s_out = LengthSpin()
        for sp in (self.s_in, self.s_out):
            sp.setRange(0.0, 1e6)
            sp.setDecimals(3)
            sp.setSuffix(_tr(" m"))
        form.addRow(_tr("Spiral in"), self.s_in)
        form.addRow(_tr("Spiral out"), self.s_out)
        note = QtWidgets.QLabel(
            _tr("With transitions a short straight is added after the curve - "
            "they need room on the exit tangent."))
        note.setWordWrap(True)
        note.setStyleSheet("color: #666; font-size: 11px;")
        form.addRow(note)
        box = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        form.addRow(box)
        self._by_changed(0)

    def _by_changed(self, i):
        self.size.setSuffix(_tr(" m") if i == 0 else _tr(" deg"))
        if i == 1:
            self.size.setRange(0.001, 169.0)
            self.size.setValue(min(self.size.value(), 60.0))

    def arc_length(self):
        if self.by.currentIndex() == 0:
            return self.size.value()
        return math.radians(self.size.value()) * self.radius.value()


class AlignmentTableDialog(QtWidgets.QDialog):
    """The table view of one alignment (non-modal window)."""

    def __init__(self, alignment, plan_view=None, parent=None):
        super().__init__(parent)
        self._obj = alignment
        self._plan = plan_view
        self._rows = []
        self._computed = []
        self._dirty = False
        self._loading = False
        self._applying = False
        self.setWindowTitle(_tr("Table view - %s") % alignment.Label)
        self.resize(900, 560)
        self.setWindowFlag(Qt.Window, True)

        lay = QtWidgets.QVBoxLayout(self)
        head = QtWidgets.QHBoxLayout()
        self._title = QtWidgets.QLabel("<b>%s</b>" % alignment.Label)
        head.addWidget(self._title)
        head.addSpacing(16)
        head.addWidget(QtWidgets.QLabel(_tr("Start station:")))
        self._start = LengthSpin()
        self._start.setRange(-1e9, 1e9)
        self._start.setDecimals(3)
        self._start.setSuffix(_tr(" m"))
        self._start.valueChanged.connect(self._mark_dirty)
        head.addWidget(self._start)
        self._info = QtWidgets.QLabel("")
        head.addWidget(self._info, 1)
        lay.addLayout(head)

        self._tabs = QtWidgets.QTabWidget()
        self._pi = QtWidgets.QTableWidget(0, len(PI_COLUMNS))
        self._pi.setHorizontalHeaderLabels(_headers(PI_COLUMNS, (1, 2, 3, 4, 5, 8, 9)))
        self._pi.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self._pi.itemChanged.connect(self._on_item_changed)
        self._pi.itemSelectionChanged.connect(self._on_selected)
        self._pi.horizontalHeader().setStretchLastSection(True)
        self._tabs.addTab(self._pi, _tr("Vertices (PI)"))
        self._el = QtWidgets.QTableWidget(0, len(ELEMENT_COLUMNS))
        self._el.setHorizontalHeaderLabels(_headers(ELEMENT_COLUMNS, (4, 5, 6, 7, 8, 9, 13, 14)))
        self._el.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self._el.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self._el.horizontalHeader().setStretchLastSection(True)
        self._el.itemSelectionChanged.connect(self._on_element_selected)
        self._tabs.addTab(self._el, _tr("Elements"))
        lay.addWidget(self._tabs, 1)

        # -- buttons --------------------------------------------------------
        row = QtWidgets.QHBoxLayout()
        self._buttons = []
        for text, tip, slot in (
            (_tr("Add row"), _tr("Add a vertex after the selected row (or at the end)"), self.add_row),
            (_tr("Insert before"), _tr("Insert a vertex before the selected row"), self.insert_row),
            (_tr("Delete"), _tr("Delete the selected rows (Del)"), self.delete_rows),
            (_tr("Up"), _tr("Move the selected row up"), lambda: self.move_row(-1)),
            (_tr("Down"), _tr("Move the selected row down"), lambda: self.move_row(1)),
        ):
            b = QtWidgets.QPushButton(text)
            b.setToolTip(tip)
            b.clicked.connect(slot)
            row.addWidget(b)
            self._buttons.append(b)
        row.addSpacing(12)
        for text, tip, slot in (
            (_tr("Straight by bearing..."), _tr("Append a straight: bearing and length"), self.straight_dialog),
            (_tr("Curve by radius..."), _tr("Append a curve: radius, length or angle, side, transitions"), self.curve_dialog),
        ):
            b = QtWidgets.QPushButton(text)
            b.setToolTip(tip)
            b.clicked.connect(slot)
            row.addWidget(b)
            self._buttons.append(b)
        row.addStretch(1)
        lay.addLayout(row)

        self._status = QtWidgets.QLabel("")
        self._status.setWordWrap(True)
        lay.addWidget(self._status)

        box = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Apply
            | QtWidgets.QDialogButtonBox.Reset | QtWidgets.QDialogButtonBox.Close)
        box.button(QtWidgets.QDialogButtonBox.Reset).setText(_tr("Revert"))
        box.button(QtWidgets.QDialogButtonBox.Apply).clicked.connect(self.apply)
        box.button(QtWidgets.QDialogButtonBox.Reset).clicked.connect(self.load)
        box.accepted.connect(self._ok)
        box.rejected.connect(self.close)
        box.button(QtWidgets.QDialogButtonBox.Close).clicked.connect(self.close)
        lay.addWidget(box)

        sc = QtWidgets.QShortcut(QtGui.QKeySequence(Qt.Key_Delete), self._pi)
        sc.setContext(Qt.WidgetShortcut)
        sc.activated.connect(self.delete_rows)

        from Views.ViewSyncBus import get_bus
        get_bus().subscribe("alignment_changed", self._on_bus, self)
        self.load()

    # ------------------------------------------------------------------
    #  Loading / showing
    # ------------------------------------------------------------------

    def _read_only_reason(self):
        from InfraAlignment.DerivedAlignment import is_derived
        from InfraAlignment import AlignmentGaps as AG
        if is_derived(self._obj):
            return _tr("This alignment follows its parent - detach it to edit the table.")
        if AG.gaps(self._obj):
            return _tr("The alignment is in parts (a figure was deleted) - join them first.")
        return ""

    def load(self, *_):
        """(Re)read the alignment; drops unapplied edits."""
        obj = self._obj
        try:
            points = [(p.x, p.y, p.z) for p in obj.Points]
            curves = json.loads(obj.CurveParams) if obj.CurveParams else {}
            elements = deserialize_elements(obj.Elements)
        except Exception as e:
            App.Console.PrintWarning("[AlignmentTable] %s" % str(e) + chr(10))
            return
        self._elements = elements
        self._rows = T.rows_from_model(points, curves)
        self._loading = True
        self._start.setValue(float(obj.StartStation))
        self._loading = False
        self._refresh_computed()
        self._fill_elements()
        reason = self._read_only_reason()
        for b in self._buttons:
            b.setEnabled(not reason)
        self._start.setEnabled(not reason)
        self._pi.setEditTriggers(
            QtWidgets.QAbstractItemView.NoEditTriggers if reason else
            QtWidgets.QAbstractItemView.DoubleClicked
            | QtWidgets.QAbstractItemView.EditKeyPressed
            | QtWidgets.QAbstractItemView.AnyKeyPressed)
        self._read_only = bool(reason)
        self._set_dirty(False)
        self._status.setText(reason)
        self._status.setStyleSheet("color: #a00;" if reason else "")

    def _refresh_computed(self):
        self._computed = T.computed_columns(
            self._rows, self._elements, self._start.value())
        self._fill_pi()
        total = self._elements[-1].station_end if self._elements else 0.0
        self._info.setText(_tr("   Length %.3f m   |   %d vertices   |   %d elements")
                           % (total, len(self._rows), len(self._elements)))

    def _fill_pi(self):
        self._loading = True
        t = self._pi
        sel = self._selected_rows()
        t.setRowCount(len(self._rows))
        n = len(self._rows)
        warn = {}
        for note in T.build_warnings(self._rows, self._computed):
            try:
                warn[int(note.split()[1].rstrip(":"))] = note
            except Exception:
                pass
        for i, r in enumerate(self._rows):
            c = self._computed[i] if i < len(self._computed) else {}
            vals = [str(i), _len(r["x"]), _len(r["y"]),
                    _len(r["radius"]) if r["radius"] else "",
                    _len(r["spiral_in"]) if r["spiral_in"] else "",
                    _len(r["spiral_out"]) if r["spiral_out"] else "",
                    _pk(c.get("station")),
                    "" if c.get("deflection") is None else
                    "%s %s" % (_dms(abs(c["deflection"])), "L" if c["deflection"] > 0 else "R"),
                    _len(c.get("tangent")), _len(c.get("built_radius"))]
            for col, text in enumerate(vals):
                item = t.item(i, col)
                if item is None:
                    item = QtWidgets.QTableWidgetItem()
                    t.setItem(i, col, item)
                item.setText(text)
                flags = Qt.ItemIsSelectable | Qt.ItemIsEnabled
                end_point = i in (0, n - 1)
                editable = col in _EDITABLE and not (end_point and col >= 3)
                if editable and not getattr(self, "_read_only", False):
                    flags |= Qt.ItemIsEditable
                item.setFlags(flags)
                item.setBackground(QtGui.QBrush(
                    QtGui.QColor(255, 255, 255) if editable else _GREY))
                if i in warn and col in (3, 4, 5, 9):
                    item.setBackground(QtGui.QBrush(_WARN))
                    item.setToolTip(warn[i])
                if col in (1, 2, 3, 4, 5, 6, 8, 9):
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
        t.resizeColumnsToContents()
        for i in sel:
            if i < len(self._rows):
                t.selectRow(i)
        self._loading = False

    def _fill_elements(self):
        t = self._el
        rows = T.element_rows(self._elements, self._start.value())
        t.setRowCount(len(rows))
        for i, r in enumerate(rows):
            vals = [str(r["no"]), r["type"], _pk(r["start_station"]), _pk(r["end_station"]),
                    _len(r["length"]), _len(r["radius"]),
                    _len(r["start"][0]), _len(r["start"][1]), _len(r["end"][0]), _len(r["end"][1]),
                    _fmt(r["bearing_in"], 4), _fmt(r["bearing_out"], 4),
                    "" if r["delta"] is None else _dms(r["delta"]),
                    _len(r["tangent"]), _len(r["param_a"]), r["turn"]]
            for col, text in enumerate(vals):
                item = QtWidgets.QTableWidgetItem(text)
                if col >= 2 and col != 15:
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                if col in (10, 11):
                    item.setToolTip(_dms(float(text)) if text else "")
                t.setItem(i, col, item)
        t.resizeColumnsToContents()

    # ------------------------------------------------------------------
    #  Editing
    # ------------------------------------------------------------------

    def _set_dirty(self, on):
        self._dirty = bool(on)
        self.setWindowTitle(_tr("Table view - %s%s") % (self._obj.Label, " *" if on else ""))

    def _mark_dirty(self, *_):
        if not self._loading:
            self._set_dirty(True)
            self._elements_stale()

    def _elements_stale(self):
        self._status.setText(_tr("Edited - press Apply to rebuild the alignment "
                             "(computed columns show the last applied state)."))
        self._status.setStyleSheet("color: #666;")

    def _on_item_changed(self, item):
        if self._loading:
            return
        key = _EDITABLE.get(item.column())
        i = item.row()
        if key is None or i >= len(self._rows):
            return
        text = item.text().strip().replace(",", ".")
        try:
            value = float(text) if text else 0.0
            if key in ("x", "y") and not text:
                raise ValueError
        except ValueError:
            item.setBackground(QtGui.QBrush(_BAD))
            self._status.setText(_tr("Row %d: '%s' is not a number.") % (i, item.text()))
            self._status.setStyleSheet("color: #a00;")
            return
        import InfraUnits as U
        value = value / U.length_factor()          # typed in the document's unit
        self._rows[i][key] = value
        self._loading = True
        item.setText(_len(value) if (value or key in ("x", "y")) else "")
        item.setBackground(QtGui.QBrush(QtGui.QColor(255, 255, 255)))
        self._loading = False
        self._mark_dirty()

    def _selected_rows(self):
        return sorted({ix.row() for ix in self._pi.selectedIndexes()})

    def _reload_rows(self, select=None):
        """Refill after a structural change (rows list already changed)."""
        self._computed = [dict(station=None, deflection=None, tangent=None,
                               built_radius=None, built_in=None, built_out=None)
                          for _ in self._rows]
        self._loading = True
        self._fill_pi()
        self._loading = False
        if select is not None and 0 <= select < len(self._rows):
            self._pi.selectRow(select)
        self._mark_dirty()

    def add_row(self):
        sel = self._selected_rows()
        at = (sel[-1] + 1) if sel else len(self._rows)
        self._rows.insert(at, self._new_row(at))
        self._reload_rows(at)

    def insert_row(self):
        sel = self._selected_rows()
        at = sel[0] if sel else len(self._rows)
        self._rows.insert(at, self._new_row(at))
        self._reload_rows(at)

    def _new_row(self, at):
        """A sensible new vertex: between its neighbours, or 100 m beyond the end."""
        rows = self._rows
        if not rows:
            return {"x": 0.0, "y": 0.0, "z": 0.0, "radius": 0.0, "spiral_in": 0.0, "spiral_out": 0.0}
        if 0 < at < len(rows):
            a, b = rows[at - 1], rows[at]
            return {"x": (a["x"] + b["x"]) / 2.0, "y": (a["y"] + b["y"]) / 2.0,
                    "z": a["z"], "radius": 0.0, "spiral_in": 0.0, "spiral_out": 0.0}
        last = rows[-1]
        d = (100.0, 0.0)
        if len(rows) >= 2:
            dx, dy = last["x"] - rows[-2]["x"], last["y"] - rows[-2]["y"]
            n = math.hypot(dx, dy) or 1.0
            d = (dx / n * 100.0, dy / n * 100.0)
        return {"x": last["x"] + d[0], "y": last["y"] + d[1], "z": last["z"],
                "radius": 0.0, "spiral_in": 0.0, "spiral_out": 0.0}

    def delete_rows(self):
        sel = self._selected_rows()
        if not sel or getattr(self, "_read_only", False):
            return
        for i in reversed(sel):
            del self._rows[i]
        self._reload_rows(min(sel[0], len(self._rows) - 1))

    def move_row(self, delta):
        sel = self._selected_rows()
        if len(sel) != 1:
            return
        i = sel[0]
        j = i + delta
        if not (0 <= j < len(self._rows)):
            return
        self._rows[i], self._rows[j] = self._rows[j], self._rows[i]
        self._reload_rows(j)

    # -- builders ------------------------------------------------------------

    def _model(self):
        return T.rows_to_model(self._rows)

    def straight_dialog(self):
        pts, cur = self._model()
        dlg = _StraightDialog(T.end_bearing(pts), not pts, self)
        if dlg.exec_() != QtWidgets.QDialog.Accepted:
            return
        try:
            if not pts:
                pts = [(dlg.x.value(), dlg.y.value(), 0.0)]
            pts, cur = T.append_line(pts, cur, dlg.bearing.value(), dlg.length.value())
        except ValueError as e:
            QtWidgets.QMessageBox.warning(self, _tr("Straight"), str(e))
            return
        self._set_model(pts, cur)

    def curve_dialog(self):
        pts, cur = self._model()
        if not pts:
            QtWidgets.QMessageBox.information(self, _tr("Curve"), _tr("Add a straight or a vertex first."))
            return
        need_b = len(pts) < 2
        dlg = _CurveDialog(need_b, T.end_bearing(pts), self)
        if dlg.exec_() != QtWidgets.QDialog.Accepted:
            return
        try:
            pts, cur = T.append_curve(
                pts, cur, dlg.radius.value(), dlg.arc_length(), dlg.side.currentText(),
                bearing_deg=dlg.bearing.value() if need_b else None,
                spiral_in=dlg.s_in.value(), spiral_out=dlg.s_out.value())
        except ValueError as e:
            QtWidgets.QMessageBox.warning(self, _tr("Curve"), str(e))
            return
        self._set_model(pts, cur)

    def _set_model(self, pts, cur):
        """New rows from a builder, applied at once."""
        self._rows = T.rows_from_model(pts, cur)
        self._reload_rows(len(self._rows) - 1)
        self.apply()

    # ------------------------------------------------------------------
    #  Writing
    # ------------------------------------------------------------------

    def apply(self, *_):
        """Write the table to the alignment and rebuild."""
        if getattr(self, "_read_only", False):
            return False
        problems = T.validate_rows(self._rows)
        if problems:
            QtWidgets.QMessageBox.warning(self, _tr("Table view"), "\n".join(problems))
            return False
        pts, cur = self._model()
        obj = self._obj
        self._applying = True
        try:
            obj.CurveParams = json.dumps(cur) if cur else ""
            obj.Points = [Vector(x, y, z) for x, y, z in pts]
            obj.StartStation = float(self._start.value())
            obj.Document.recompute()
            from Views.ViewSyncBus import get_bus
            get_bus().notify_alignment_changed(obj)
        finally:
            self._applying = False
        self.load()
        notes = T.build_warnings(self._rows, self._computed)
        if notes:
            self._status.setText("\n".join(notes))
            self._status.setStyleSheet("color: #a60;")
        else:
            self._status.setText(_tr("Applied."))
            self._status.setStyleSheet("color: #070;")
        return True

    def _ok(self):
        if self._dirty and not self.apply():
            return
        self.close()

    # ------------------------------------------------------------------
    #  Linking with the plan, closing
    # ------------------------------------------------------------------

    def _on_selected(self):
        if self._plan is None:
            return
        rows = self._selected_rows()
        em = getattr(self._plan, "_edit_mode", None)
        if rows and em is not None and em.is_active() and em._obj is self._obj:
            try:
                em.select_point(rows[0])
            except Exception:
                pass

    def _on_element_selected(self):
        pass

    def _on_bus(self, event):
        if self._applying or self._dirty:
            return
        if event.data.get("alignment") is self._obj:
            try:
                self.load()
            except RuntimeError:
                pass

    def closeEvent(self, event):
        if self._dirty:
            ans = QtWidgets.QMessageBox.question(
                self, _tr("Table view"), _tr("Apply the changes to '%s'?") % self._obj.Label,
                QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No
                | QtWidgets.QMessageBox.Cancel, QtWidgets.QMessageBox.Yes)
            if ans == QtWidgets.QMessageBox.Cancel:
                event.ignore()
                return
            if ans == QtWidgets.QMessageBox.Yes and not self.apply():
                event.ignore()
                return
        from Views.ViewSyncBus import get_bus
        get_bus().unsubscribe_all(self)
        super().closeEvent(event)
