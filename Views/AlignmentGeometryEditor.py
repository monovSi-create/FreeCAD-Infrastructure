# -*- coding: utf-8 -*-
# Infrastructure Workbench - Views/AlignmentGeometryEditor.py
#
# AlignmentGeometryEditor - tabular dialog for editing alignment PI geometry.
#
# Shows each PI point as a table row with columns:
#   Index | X | Y | Type (Line/Arc) | Radius
#
# Z coordinate is not editable - alignment objects are flat (Z=0).
#
# The "Type" column applies to the PI vertex: setting "Arc" inserts a
# circular curve at that vertex (tangential to incoming and outgoing segments).
# The first and last PI rows cannot have Arc type (no curve there).
#
# On Accept: writes new Points and CurveParams back to the FreeCAD object.

from InfraI18n import tr as _tr
from InfraI18n import combo as _combo
import json

from PySide2 import QtWidgets, QtCore, QtGui
from PySide2.QtCore import Qt
from PySide2.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QTableWidget, QTableWidgetItem,
    QPushButton, QDialogButtonBox, QMessageBox, QComboBox, QLabel
)

# Column indices
COL_IDX    = 0
COL_X      = 1
COL_Y      = 2
COL_TYPE   = 3
COL_RADIUS = 4


class AlignmentGeometryEditor(QDialog):
    """
    Tabular PI geometry editor for an InfraAlignment object.

    Usage:
        dlg = AlignmentGeometryEditor(alignment_obj, parent, on_row_selected=callback)
        if dlg.exec_() == QDialog.Accepted:
            App.ActiveDocument.recompute()

    on_row_selected(row_idx): called when user selects a table row,
        so the caller can highlight the corresponding PI on the plan view.
        row_idx == -1 means no selection.
    """

    def __init__(self, alignment_obj, parent=None, on_row_selected=None):
        super().__init__(parent)
        self.setWindowTitle(_tr("Alignment Geometry Editor - %s") % alignment_obj.Label)
        self.setMinimumSize(560, 420)
        self._obj = alignment_obj
        self._on_row_selected = on_row_selected
        self._build_ui()
        self._populate()

    # -------------------------------------------------------------------------
    #  UI construction
    # -------------------------------------------------------------------------

    def _build_ui(self):
        layout = QVBoxLayout(self)

        # Info label
        info = QLabel(
            _tr("Edit PI point coordinates and geometry type.\n"
            "Type 'Arc' + Radius inserts a circular curve at that PI.\n"
            "First and last PI cannot have arcs (no incoming/outgoing tangent).")
        )
        info.setStyleSheet("color: #555; font-size: 11px; padding: 4px;")
        layout.addWidget(info)

        # Table
        self._table = QTableWidget()
        self._table.setColumnCount(5)
        self._table.setHorizontalHeaderLabels(["#", _tr("X (m)"), _tr("Y (m)"), _tr("Type"), _tr("Radius (m)")])
        self._table.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.Interactive)
        self._table.horizontalHeader().setStretchLastSection(True)
        self._table.setSelectionBehavior(QTableWidget.SelectRows)
        self._table.setAlternatingRowColors(True)
        self._table.currentItemChanged.connect(self._on_current_item_changed)
        layout.addWidget(self._table)

        # Row buttons
        row_btns = QHBoxLayout()
        btn_add = QPushButton(_tr("Add Row"))
        btn_ins = QPushButton(_tr("Insert Above"))
        btn_del = QPushButton(_tr("Delete Row"))
        btn_add.clicked.connect(self._add_row)
        btn_ins.clicked.connect(self._insert_row)
        btn_del.clicked.connect(self._delete_row)
        row_btns.addWidget(btn_add)
        row_btns.addWidget(btn_ins)
        row_btns.addWidget(btn_del)
        row_btns.addStretch()
        layout.addLayout(row_btns)

        # OK / Cancel
        btn_box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btn_box.accepted.connect(self._on_accept)
        btn_box.rejected.connect(self.reject)
        layout.addWidget(btn_box)

    # -------------------------------------------------------------------------
    #  Row selection -> plan view highlight
    # -------------------------------------------------------------------------

    def _on_current_item_changed(self, current, previous):
        if self._on_row_selected is None:
            return
        if current is None:
            self._on_row_selected(-1)
        else:
            self._on_row_selected(self._table.row(current))

    # -------------------------------------------------------------------------
    #  Table population
    # -------------------------------------------------------------------------

    def _populate(self):
        pts = self._obj.Points
        curve_params = self._read_curve_params()

        self._table.blockSignals(True)
        self._table.setRowCount(len(pts))

        for i, pt in enumerate(pts):
            cp = curve_params.get(str(i), {})
            geom_type = cp.get("type", "Line")
            radius    = cp.get("radius", 0.0)
            self._set_row(i, pt.x, pt.y, geom_type, radius)

        self._table.blockSignals(False)
        self._update_index_column()
        self._refresh_arc_constraints()

    def _set_row(self, row, x, y, geom_type, radius):
        # Index (read-only)
        idx_item = QTableWidgetItem(str(row))
        idx_item.setFlags(Qt.ItemIsEnabled)
        idx_item.setBackground(QtGui.QColor(240, 240, 240))
        self._table.setItem(row, COL_IDX, idx_item)

        # Coordinates
        self._table.setItem(row, COL_X, QTableWidgetItem("%.4f" % x))
        self._table.setItem(row, COL_Y, QTableWidgetItem("%.4f" % y))

        # Geometry type via ComboBox
        combo = _combo()
        combo.addItems(["Line", "Arc"])
        combo.setCurrentText(geom_type if geom_type in ("Line", "Arc") else "Line")
        combo.currentTextChanged.connect(lambda _: self._refresh_arc_constraints())
        self._table.setCellWidget(row, COL_TYPE, combo)

        # Radius
        r_item = QTableWidgetItem("%.2f" % radius if radius > 0 else "")
        self._table.setItem(row, COL_RADIUS, r_item)

    # -------------------------------------------------------------------------
    #  Row operations
    # -------------------------------------------------------------------------

    def _add_row(self):
        row = self._table.rowCount()
        self._table.insertRow(row)

        if row > 0:
            try:
                px = float(self._table.item(row - 1, COL_X).text()) + 100.0
                py = float(self._table.item(row - 1, COL_Y).text())
            except (ValueError, AttributeError):
                px, py = 0.0, 0.0
        else:
            px, py = 0.0, 0.0

        self._set_row(row, px, py, "Line", 0.0)
        self._update_index_column()
        self._refresh_arc_constraints()

    def _insert_row(self):
        row = self._table.currentRow()
        if row < 0:
            row = 0
        self._table.insertRow(row)
        self._set_row(row, 0.0, 0.0, "Line", 0.0)
        self._update_index_column()
        self._refresh_arc_constraints()

    def _delete_row(self):
        row = self._table.currentRow()
        if row < 0:
            return
        if self._table.rowCount() <= 2:
            QMessageBox.warning(self, _tr("Cannot Delete"), _tr("Alignment needs at least 2 PI points."))
            return
        self._table.removeRow(row)
        self._update_index_column()
        self._refresh_arc_constraints()

    def _update_index_column(self):
        for i in range(self._table.rowCount()):
            item = self._table.item(i, COL_IDX)
            if item is None:
                item = QTableWidgetItem(str(i))
                item.setFlags(Qt.ItemIsEnabled)
                item.setBackground(QtGui.QColor(240, 240, 240))
                self._table.setItem(i, COL_IDX, item)
            else:
                item.setText(str(i))

    def _refresh_arc_constraints(self):
        """First and last rows cannot have Arc type."""
        n = self._table.rowCount()
        for i in range(n):
            combo  = self._table.cellWidget(i, COL_TYPE)
            r_item = self._table.item(i, COL_RADIUS)
            if combo is None:
                continue

            is_endpoint = (i == 0 or i == n - 1)
            combo.setEnabled(not is_endpoint)

            if is_endpoint:
                combo.setCurrentText("Line")

            # Grey out radius field when type is Line
            is_arc = (combo.currentText() == "Arc")
            if r_item:
                r_item.setFlags(
                    Qt.ItemIsEnabled | Qt.ItemIsEditable if is_arc else Qt.ItemIsEnabled
                )
                if not is_arc:
                    r_item.setBackground(QtGui.QColor(240, 240, 240))
                else:
                    r_item.setBackground(QtGui.QColor(255, 255, 255))

    # -------------------------------------------------------------------------
    #  Accept
    # -------------------------------------------------------------------------

    def _on_accept(self):
        from FreeCAD import Vector

        pts = []
        curve_params = {}
        errors = []
        old_params = self._read_curve_params()

        n = self._table.rowCount()
        for i in range(n):
            try:
                x = float(self._table.item(i, COL_X).text())
                y = float(self._table.item(i, COL_Y).text())
                pts.append(Vector(x, y, 0.0))
            except (ValueError, AttributeError) as e:
                errors.append(_tr("Row %d: invalid coordinate (%s)") % (i, str(e)))
                continue

            combo = self._table.cellWidget(i, COL_TYPE)
            if combo and combo.currentText() == "Arc":
                r_item = self._table.item(i, COL_RADIUS)
                if r_item and r_item.text().strip():
                    try:
                        r = float(r_item.text().strip())
                        if r > 0.1:
                            entry = {"type": "Arc", "radius": r}
                            # The table has no transition columns: keep the
                            # clothoid lengths already stored for this PI.
                            old = old_params.get(str(i), {})
                            for key in ("spiral_in", "spiral_out"):
                                if old.get(key):
                                    entry[key] = old[key]
                            curve_params[str(i)] = entry
                        else:
                            errors.append(_tr("Row %d: arc radius must be > 0.1 m") % i)
                    except ValueError:
                        errors.append(_tr("Row %d: invalid arc radius") % i)
                else:
                    errors.append(_tr("Row %d: Arc type requires a radius") % i)

        if errors:
            QMessageBox.warning(
                self, _tr("Input Errors"),
                _tr("Fix these issues before applying:\n\n") + "\n".join(errors)
            )
            return

        if len(pts) < 2:
            QMessageBox.warning(self, _tr("Error"), _tr("Need at least 2 PI points."))
            return

        self._obj.Points = pts

        if hasattr(self._obj, "CurveParams"):
            self._obj.CurveParams = json.dumps(curve_params) if curve_params else ""

        self.accept()

    # -------------------------------------------------------------------------
    #  Helpers
    # -------------------------------------------------------------------------

    def _read_curve_params(self):
        if not hasattr(self._obj, "CurveParams") or not self._obj.CurveParams:
            return {}
        try:
            return json.loads(self._obj.CurveParams)
        except Exception:
            return {}
