# -*- coding: utf-8 -*-
# Infrastructure Workbench - Views/ProfileTable.py
#
# TABLE view of a profile (Civil 3D "Profile Layout Parameters" / Topomatic
# table of vertical angle points). Two tabs:
#
#   PVI        one row per PVI - station, elevation and the vertical curve
#              (None / Parabola / Arc / Transition with length, radius,
#              transition length) are EDITABLE; grade in / out (per mille),
#              algebraic difference A (%), K, tangent length and the stations
#              where the curve begins and ends are computed. Add / insert /
#              delete / sort / move rows, "Grade by length..." builds a
#              profile row by row.
#   Elements   Tangent / Parabola / Curve / Spiral / Jump with stations,
#              elevations, length, grades, radius, K (read only).
#
# Stations are ABSOLUTE (the parent axis StartStation is added for display and
# removed again when writing). Nothing is written until Apply / OK.
# Data logic: InfraProfile/ProfileTable.py (pure, tested).

from InfraI18n import tr as _tr
from InfraI18n import combo as _combo
import json

import FreeCAD as App
from FreeCAD import Vector

from PySide2 import QtWidgets, QtGui
from PySide2.QtCore import Qt

from InfraProfile import ProfileTable as PT
from InfraProfile import ProfileGeometry as G
from InfraAlignment.AlignmentStyle import format_station
from Views.Widgets import NumberSpin, LengthSpin

PI_COLUMNS = ["#", _tr("Station"), _tr("Elevation"), _tr("Curve"), _tr("Length"), _tr("Radius"),
              _tr("Spiral"), _tr("Grade in"), _tr("Grade out"), "A %", "K", _tr("Tangent"),
              _tr("Curve start"), _tr("Curve end")]
_NUMERIC = {1: "s", 2: "z", 4: "length", 5: "radius", 6: "spiral"}
ELEMENT_COLUMNS = ["#", _tr("Type"), _tr("Start station"), _tr("End station"), _tr("Start z"),
                   _tr("End z"), _tr("Length"), _tr("Grade in"), _tr("Grade out"), _tr("Radius"), "K"]

_GREY = QtGui.QColor(238, 238, 238)
_WHITE = QtGui.QColor(255, 255, 255)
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
    return "" if v is None else "%.*f" % (nd, v)


def _pk(s):
    return "" if s is None else format_station("{pk}+{rest:06.3f}", s)


class _GradeDialog(QtWidgets.QDialog):
    """Length and grade of the next tangent."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(_tr("Grade by length"))
        form = QtWidgets.QFormLayout(self)
        self.length = LengthSpin()
        self.length.setRange(0.001, 1e7)
        self.length.setDecimals(3)
        self.length.setValue(100.0)
        self.length.setSuffix(_tr(" m"))
        form.addRow(_tr("Length (horizontal)"), self.length)
        self.grade = NumberSpin()
        self.grade.setRange(-2000.0, 2000.0)
        self.grade.setDecimals(3)
        self.grade.setSuffix(_tr(" per mille"))
        form.addRow(_tr("Grade"), self.grade)
        box = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        form.addRow(box)


class ProfileTableDialog(QtWidgets.QDialog):
    """The table view of one profile (non-modal window)."""

    def __init__(self, profile, profile_view=None, parent=None):
        super().__init__(parent)
        self._obj = profile
        self._view = profile_view
        self._rows = []
        self._computed = []
        self._dirty = False
        self._loading = False
        self._applying = False
        self._read_only = False
        self.setWindowTitle(_tr("Table view - %s") % profile.Label)
        self.resize(980, 560)
        self.setWindowFlag(Qt.Window, True)

        lay = QtWidgets.QVBoxLayout(self)
        head = QtWidgets.QHBoxLayout()
        head.addWidget(QtWidgets.QLabel("<b>%s</b>" % profile.Label))
        head.addSpacing(16)
        head.addWidget(QtWidgets.QLabel(_tr("Kind:")))
        self._kind = _combo()
        self._kind.addItems(list(G.KINDS))
        self._kind.currentTextChanged.connect(self._mark_dirty)
        head.addWidget(self._kind)
        self._info = QtWidgets.QLabel("")
        head.addWidget(self._info, 1)
        lay.addLayout(head)

        self._tabs = QtWidgets.QTabWidget()
        self._pvi = QtWidgets.QTableWidget(0, len(PI_COLUMNS))
        self._pvi.setHorizontalHeaderLabels(_headers(PI_COLUMNS, (1, 2, 4, 5, 6, 10, 11, 12, 13)))
        self._pvi.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self._pvi.itemChanged.connect(self._on_item_changed)
        self._pvi.itemSelectionChanged.connect(self._on_selected)
        self._pvi.horizontalHeader().setStretchLastSection(True)
        self._tabs.addTab(self._pvi, _tr("PVI"))
        self._el = QtWidgets.QTableWidget(0, len(ELEMENT_COLUMNS))
        self._el.setHorizontalHeaderLabels(_headers(ELEMENT_COLUMNS, (4, 5, 6, 9, 10)))
        self._el.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self._el.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self._el.horizontalHeader().setStretchLastSection(True)
        self._tabs.addTab(self._el, _tr("Elements"))
        lay.addWidget(self._tabs, 1)

        row = QtWidgets.QHBoxLayout()
        self._buttons = []
        for text, tip, slot in (
            (_tr("Add row"), _tr("Add a PVI after the selected row (or at the end)"), self.add_row),
            (_tr("Insert before"), _tr("Insert a PVI before the selected row"), self.insert_row),
            (_tr("Delete"), _tr("Delete the selected rows (Del)"), self.delete_rows),
            (_tr("Sort"), _tr("Sort by station (Function profiles)"), self.sort_rows),
            (_tr("Up"), _tr("Move the selected row up (Polyline)"), lambda: self.move_row(-1)),
            (_tr("Down"), _tr("Move the selected row down (Polyline)"), lambda: self.move_row(1)),
            (_tr("Grade by length..."), _tr("Append a tangent: length and grade"), self.grade_dialog),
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
        box.button(QtWidgets.QDialogButtonBox.Close).clicked.connect(self.close)
        lay.addWidget(box)

        sc = QtWidgets.QShortcut(QtGui.QKeySequence(Qt.Key_Delete), self._pvi)
        sc.setContext(Qt.WidgetShortcut)
        sc.activated.connect(self.delete_rows)

        from Views.ViewSyncBus import get_bus
        get_bus().subscribe("profile_changed", self._on_bus, self)
        self.load()

    # ------------------------------------------------------------------
    def _start(self):
        try:
            return float(self._obj.ParentAxis.StartStation)
        except Exception:
            return 0.0

    def _gaps(self):
        try:
            return json.loads(self._obj.PVIGaps) if self._obj.PVIGaps else []
        except Exception:
            return []

    def load(self, *_):
        """(Re)read the profile; drops unapplied edits."""
        obj = self._obj
        try:
            pts = [(float(p.x), float(p.y)) for p in obj.PVIPoints]
            curves = json.loads(obj.PVICurves) if obj.PVICurves else {}
        except Exception as e:
            App.Console.PrintWarning("[ProfileTable] %s" % str(e) + chr(10))
            return
        if obj.ProfileKind == G.KIND_FUNCTION:
            pts = G.normalize_points(pts, G.KIND_FUNCTION)
        self._rows = PT.rows_from_model(pts, curves)
        self._loading = True
        self._kind.setCurrentText(obj.ProfileKind)
        self._loading = False
        reason = _tr("The profile has breaks (deleted figures) - the table is read only.") \
            if self._gaps() else ""
        self._read_only = bool(reason)
        for b in self._buttons:
            b.setEnabled(not reason)
        self._kind.setEnabled(not reason)
        self._pvi.setEditTriggers(
            QtWidgets.QAbstractItemView.NoEditTriggers if reason else
            QtWidgets.QAbstractItemView.DoubleClicked
            | QtWidgets.QAbstractItemView.EditKeyPressed
            | QtWidgets.QAbstractItemView.AnyKeyPressed)
        self._refresh()
        self._set_dirty(False)
        self._status.setText(reason)
        self._status.setStyleSheet("color: #a00;" if reason else "")

    def _chain(self):
        try:
            return self._obj.Proxy.chain(self._obj)
        except Exception:
            return []

    def _refresh(self):
        """Computed columns (from the rows as they are in the table)."""
        self._computed = PT.computed_columns(self._rows)
        self._fill_pvi()
        chain = self._chain()
        self._fill_elements(chain)
        self._info.setText(_tr("   %d PVI   |   %d elements") % (len(self._rows), len(chain)))

    def _fill_pvi(self):
        self._loading = True
        t = self._pvi
        sel = self._selected_rows()
        start = self._start()
        n = len(self._rows)
        t.setRowCount(n)
        for i, r in enumerate(self._rows):
            c = self._computed[i]
            vals = [str(i), _len(r["s"] + start), _len(r["z"]), None,
                    _len(r["length"]) if r["length"] else "",
                    _len(r["radius"]) if r["radius"] else "",
                    _len(r["spiral"]) if r["spiral"] else "",
                    _fmt(c["grade_in"], 2), _fmt(c["grade_out"], 2), _fmt(c["a"], 3),
                    _len(c["k"], 2), _len(c["tangent"]),
                    _len(None if c["curve_start"] is None else c["curve_start"] + start),
                    _len(None if c["curve_end"] is None else c["curve_end"] + start)]
            end_pt = i in (0, n - 1)
            for col, text in enumerate(vals):
                if col == 3:
                    self._combo(i, r, end_pt)
                    continue
                item = t.item(i, col)
                if item is None:
                    item = QtWidgets.QTableWidgetItem()
                    t.setItem(i, col, item)
                item.setText(text)
                kind = r["curve"]
                editable = col in _NUMERIC
                if col == 4:
                    editable = (kind == "Parabola") and not end_pt
                elif col == 5:
                    editable = kind in ("Arc", "Transition") and not end_pt
                elif col == 6:
                    editable = kind == "Transition" and not end_pt
                flags = Qt.ItemIsSelectable | Qt.ItemIsEnabled
                if editable and not self._read_only:
                    flags |= Qt.ItemIsEditable
                item.setFlags(flags)
                item.setBackground(QtGui.QBrush(_WHITE if editable else _GREY))
                if col not in (0, 3):
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
        t.resizeColumnsToContents()
        for i in sel:
            if i < n:
                t.selectRow(i)
        self._loading = False

    def _combo(self, i, r, end_pt):
        t = self._pvi
        box = t.cellWidget(i, 3)
        if box is None:
            box = _combo()
            box.addItems(list(PT.CURVE_KINDS))
            box.currentTextChanged.connect(lambda _t, box=box: self._on_curve_changed(box, box.currentText()))
            t.setCellWidget(i, 3, box)
        box.blockSignals(True)
        box.setCurrentText(r["curve"])
        box.blockSignals(False)
        box.setEnabled(not end_pt and not self._read_only)

    def _on_curve_changed(self, box, text):
        if self._loading:
            return
        for i in range(self._pvi.rowCount()):
            if self._pvi.cellWidget(i, 3) is box:
                r = self._rows[i]
                r["curve"] = text
                chain_hint = {"Parabola": ("length", 50.0), "Arc": ("radius", 2000.0),
                              "Transition": ("radius", 2000.0)}
                if text in chain_hint:
                    key, default = chain_hint[text]
                    if not r[key]:
                        r[key] = default
                    if text == "Transition" and not r["spiral"]:
                        r["spiral"] = 30.0
                self._mark_dirty()
                self._refresh()
                return

    def _fill_elements(self, chain):
        t = self._el
        rows = PT.element_rows(chain, self._start())
        t.setRowCount(len(rows))
        for i, r in enumerate(rows):
            vals = [str(r["no"]), r["type"], _pk(r["s0"]), _pk(r["s1"]),
                    _len(r["z0"]), _len(r["z1"]), _len(r["length"]),
                    _fmt(r["grade_in"], 2), _fmt(r["grade_out"], 2),
                    _len(r["radius"]), _len(r["k"], 2)]
            for col, text in enumerate(vals):
                item = QtWidgets.QTableWidgetItem(text)
                if col >= 2:
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                t.setItem(i, col, item)
        t.resizeColumnsToContents()

    # ------------------------------------------------------------------
    def _set_dirty(self, on):
        self._dirty = bool(on)
        self.setWindowTitle(_tr("Table view - %s%s") % (self._obj.Label, " *" if on else ""))

    def _mark_dirty(self, *_):
        if not self._loading:
            self._set_dirty(True)
            self._status.setText(_tr("Edited - press Apply to rebuild the profile "
                                 "(the element list shows the last applied state)."))
            self._status.setStyleSheet("color: #666;")

    def _on_item_changed(self, item):
        if self._loading:
            return
        key = _NUMERIC.get(item.column())
        i = item.row()
        if key is None or i >= len(self._rows):
            return
        text = item.text().strip().replace(",", ".")
        try:
            value = float(text) if text else 0.0
            if key in ("s", "z") and not text:
                raise ValueError
        except ValueError:
            item.setBackground(QtGui.QBrush(_BAD))
            self._status.setText(_tr("Row %d: '%s' is not a number.") % (i, item.text()))
            self._status.setStyleSheet("color: #a00;")
            return
        import InfraUnits as U
        value = value / U.length_factor()          # typed in the document's unit
        if key == "s":
            value -= self._start()
        self._rows[i][key] = value
        self._mark_dirty()
        self._refresh()

    def _selected_rows(self):
        return sorted({ix.row() for ix in self._pvi.selectedIndexes()})

    def _reload_rows(self, select=None):
        self._refresh()
        if select is not None and 0 <= select < len(self._rows):
            self._pvi.selectRow(select)
        self._mark_dirty()

    def _new_row(self, at):
        rows = self._rows
        base = {"curve": "None", "length": 0.0, "radius": 0.0, "spiral": 0.0}
        if not rows:
            return dict(base, s=0.0, z=0.0)
        if 0 < at < len(rows):
            a, b = rows[at - 1], rows[at]
            return dict(base, s=(a["s"] + b["s"]) / 2.0, z=(a["z"] + b["z"]) / 2.0)
        last = rows[-1]
        g = 0.0
        if len(rows) >= 2 and last["s"] - rows[-2]["s"] > 1e-9:
            g = (last["z"] - rows[-2]["z"]) / (last["s"] - rows[-2]["s"])
        return dict(base, s=last["s"] + 100.0, z=last["z"] + g * 100.0)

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

    def delete_rows(self):
        sel = self._selected_rows()
        if not sel or self._read_only:
            return
        for i in reversed(sel):
            del self._rows[i]
        self._reload_rows(min(sel[0], len(self._rows) - 1))

    def sort_rows(self):
        self._rows = PT.sort_rows(self._rows)
        self._reload_rows()

    def move_row(self, delta):
        sel = self._selected_rows()
        if len(sel) != 1:
            return
        if self._kind.currentText() == G.KIND_FUNCTION:
            self._status.setText(_tr("A Function profile keeps its PVI in station order - "
                                 "switch to Polyline to reorder."))
            return
        i = sel[0]
        j = i + delta
        if 0 <= j < len(self._rows):
            self._rows[i], self._rows[j] = self._rows[j], self._rows[i]
            self._reload_rows(j)

    def grade_dialog(self):
        dlg = _GradeDialog(self)
        if dlg.exec_() != QtWidgets.QDialog.Accepted:
            return
        try:
            self._rows = PT.append_grade(self._rows, dlg.length.value(), dlg.grade.value())
        except ValueError as e:
            QtWidgets.QMessageBox.warning(self, _tr("Grade"), str(e))
            return
        self._reload_rows(len(self._rows) - 1)
        self.apply()

    # ------------------------------------------------------------------
    def apply(self, *_):
        if self._read_only:
            return False
        kind = self._kind.currentText()
        problems = PT.validate_rows(self._rows, kind)
        if problems:
            QtWidgets.QMessageBox.warning(self, _tr("Table view"), "\n".join(problems))
            return False
        pts, curves = PT.rows_to_model(self._rows)
        obj = self._obj
        self._applying = True
        try:
            obj.ProfileKind = kind
            obj.PVICurves = json.dumps(curves) if curves else ""
            obj.PVIPoints = [Vector(s, z, 0.0) for s, z in pts]
            obj.Document.recompute()
        finally:
            self._applying = False
        rows = list(self._rows)
        self.load()
        notes = PT.build_warnings(rows, self._chain())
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

    def _on_selected(self):
        rows = self._selected_rows()
        v = self._view
        em = getattr(v, "_edit_mode", None) if v is not None else None
        if rows and em is not None:
            try:
                em._sel_obj, em._sel_idx = self._obj, rows[0]
                em._refresh_handles()
            except Exception:
                pass

    def _on_bus(self, event):
        if self._applying or self._dirty:
            return
        if event.data.get("profile") is self._obj:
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
