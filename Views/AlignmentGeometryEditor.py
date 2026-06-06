# -*- coding: utf-8 -*-
# Infrastructure Workbench - Views/AlignmentGeometryEditor.py
#
# AlignmentGeometryEditor - tabular dialog for editing alignment PI geometry.
#
# Shows each PI point as a table row with columns:
#   Index | X | Y | Z | Type (Line/Arc) | Radius
#
# The "Type" column applies to the PI vertex: setting "Arc" inserts a
# circular curve at that vertex (tangential to incoming and outgoing segments).
# The first and last PI rows cannot have Arc type (no curve there).
#
# On Accept: writes new Points and CurveParams back to the FreeCAD object.

import json

from PySide2 import QtWidgets, QtCore, QtGui
from PySide2.QtCore import Qt
from PySide2.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QTableWidget, QTableWidgetItem,
    QPushButton, QDialogButtonBox, QMessageBox, QComboBox, QLabel
)


class AlignmentGeometryEditor(QDialog):
    """
    Tabular PI geometry editor for an InfraAlignment object.

    Usage:
        dlg = AlignmentGeometryEditor(alignment_obj, parent)
        if dlg.exec_() == QDialog.Accepted:
            App.ActiveDocument.recompute()
    """

    def __init__(self, alignment_obj, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Alignment Geometry Editor - %s" % alignment_obj.Label)
        self.setMinimumSize(640, 420)
        self._obj = alignment_obj
        self._build_ui()
        self._populate()

    # -------------------------------------------------------------------------
    #  UI construction
    # -------------------------------------------------------------------------

    def _build_ui(self):
        layout = QVBoxLayout(self)

        # Info label
        info = QLabel(
            "Edit PI point coordinates and geometry type.\n"
            "Type 'Arc' + Radius inserts a circular curve at that PI.\n"
            "First and last PI cannot have arcs (no incoming/outgoing tangent)."
        )
        info.setStyleSheet("color: #555; font-size: 11px; padding: 4px;")
        layout.addWidget(info)

        # Table
        self._table = QTableWidget()
        self._table.setColumnCount(6)
        self._table.setHorizontalHeaderLabels(["#", "X (m)", "Y (m)", "Z (m)", "Type", "Radius (m)"])
        self._table.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.Interactive)
        self._table.horizontalHeader().setStretchLastSection(True)
        self._table.setSelectionBehavior(QTableWidget.SelectRows)
        self._table.setAlternatingRowColors(True)
        layout.addWidget(self._table)

        # Row buttons
        row_btns = QHBoxLayout()
        btn_add = QPushButton("Add Row")
        btn_ins = QPushButton("Insert Above")
        btn_del = QPushButton("Delete Row")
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

            self._set_row(i, pt.x, pt.y, pt.z, geom_type, radius)

        self._table.blockSignals(False)
        self._update_index_column()
        self._refresh_arc_constraints()

    def _set_row(self, row, x, y, z, geom_type, radius):
        # Index (read-only)
        idx_item = QTableWidgetItem(str(row))
        idx_item.setFlags(Qt.ItemIsEnabled)
        idx_item.setBackground(QtGui.QColor(240, 240, 240))
        self._table.setItem(row, 0, idx_item)

        # Coordinates
        self._table.setItem(row, 1, QTableWidgetItem("%.4f" % x))
        self._table.setItem(row, 2, QTableWidgetItem("%.4f" % y))
        self._table.setItem(row, 3, QTableWidgetItem("%.4f" % z))

        # Geometry type via ComboBox
        combo = QComboBox()
        combo.addItems(["Line", "Arc"])
        combo.setCurrentText(geom_type if geom_type in ("Line", "Arc") else "Line")
        combo.currentTextChanged.connect(lambda _: self._refresh_arc_constraints())
        self._table.setCellWidget(row, 4, combo)

        # Radius
        r_item = QTableWidgetItem("%.2f" % radius if radius > 0 else "")
        self._table.setItem(row, 5, r_item)

    # -------------------------------------------------------------------------
    #  Row operations
    # -------------------------------------------------------------------------

    def _add_row(self):
        row = self._table.rowCount()
        self._table.insertRow(row)

        # Default coords: last row + some offset
        if row > 0:
            try:
                px = float(self._table.item(row - 1, 1).text()) + 100.0
                py = float(self._table.item(row - 1, 2).text())
                pz = float(self._table.item(row - 1, 3).text())
            except (ValueError, AttributeError):
                px, py, pz = 0.0, 0.0, 0.0
        else:
            px, py, pz = 0.0, 0.0, 0.0

        self._set_row(row, px, py, pz, "Line", 0.0)
        self._update_index_column()
        self._refresh_arc_constraints()

    def _insert_row(self):
        row = self._table.currentRow()
        if row < 0:
            row = 0
        self._table.insertRow(row)
        self._set_row(row, 0.0, 0.0, 0.0, "Line", 0.0)
        self._update_index_column()
        self._refresh_arc_constraints()

    def _delete_row(self):
        row = self._table.currentRow()
        if row < 0:
            return
        if self._table.rowCount() <= 2:
            QMessageBox.warning(self, "Cannot Delete", "Alignment needs at least 2 PI points.")
            return
        self._table.removeRow(row)
        self._update_index_column()
        self._refresh_arc_constraints()

    def _update_index_column(self):
        for i in range(self._table.rowCount()):
            item = self._table.item(i, 0)
            if item is None:
                item = QTableWidgetItem(str(i))
                item.setFlags(Qt.ItemIsEnabled)
                item.setBackground(QtGui.QColor(240, 240, 240))
                self._table.setItem(i, 0, item)
            else:
                item.setText(str(i))

    def _refresh_arc_constraints(self):
        """First and last rows cannot have Arc type."""
        n = self._table.rowCount()
        for i in range(n):
            combo = self._table.cellWidget(i, 4)
            r_item = self._table.item(i, 5)
            if combo is None:
                continue

            is_endpoint = (i == 0 or i == n - 1)
            combo.setEnabled(not is_endpoint)

            if is_endpoint:
                combo.setCurrentText("Line")

            # Grey out radius if type is Line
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

        n = self._table.rowCount()
        for i in range(n):
            try:
                x = float(self._table.item(i, 1).text())
                y = float(self._table.item(i, 2).text())
                z_item = self._table.item(i, 3)
                z = float(z_item.text()) if z_item else 0.0
                pts.append(Vector(x, y, z))
            except (ValueError, AttributeError) as e:
                errors.append("Row %d: invalid coordinate (%s)" % (i, str(e)))
                continue

            combo = self._table.cellWidget(i, 4)
            if combo and combo.currentText() == "Arc":
                r_item = self._table.item(i, 5)
                if r_item and r_item.text().strip():
                    try:
                        r = float(r_item.text().strip())
                        if r > 0.1:
                            curve_params[str(i)] = {"type": "Arc", "radius": r}
                        else:
                            errors.append("Row %d: arc radius must be > 0.1 m" % i)
                    except ValueError:
                        errors.append("Row %d: invalid arc radius" % i)
                else:
                    errors.append("Row %d: Arc type requires a radius" % i)

        if errors:
            QMessageBox.warning(
                self, "Input Errors",
                "Fix these issues before applying:\n\n" + "\n".join(errors)
            )
            return

        if len(pts) < 2:
            QMessageBox.warning(self, "Error", "Need at least 2 PI points.")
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
