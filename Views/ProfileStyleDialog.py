# -*- coding: utf-8 -*-
# Infrastructure Workbench - Views/ProfileStyleDialog.py
#
# "Display settings" of a profile: the line and PVI marks, and the look of
# the four kinds of text - elevations, grades, stations, curve data (format,
# font, size, bold / italic / underline, colour, angle against the sheet or
# the profile line, offset, side). Everything is stored on the profile (see
# InfraProfile/ProfileStyle.py): the basic switches and formats as their own
# properties, the detailed look of the texts as the JSON StyleDetail.

from InfraI18n import tr as _tr
from InfraI18n import combo as _combo
import json

import FreeCAD as App

from PySide2 import QtWidgets, QtGui

from InfraProfile import ProfileStyle as PS
from Views.StyleDialog import _ColorField, _spin

_KINDS = (
    ("elevation", _tr("Elevations"), "ShowElevations", "ElevationFormat",
     _tr("Fields: {z} elevation, {s} local station, {pk} {rest}")),
    ("grade", _tr("Grades"), "ShowGrades", "GradeFormat",
     _tr("Fields: {g} per mille, {p} percent")),
    ("station", _tr("Stations"), "ShowStations", "StationFormat",
     _tr("Fields: {pk} {rest} {s}")),
    ("curve", _tr("Curves"), "ShowCurveData", "CurveFormat",
     _tr("Fields: {type} {info} {length} {radius} {k} {tangent} {a}")),
)


class _TextTab(QtWidgets.QWidget):
    def __init__(self, kind, show, fmt, tip, d, parent=None):
        super().__init__(parent)
        self.kind = kind
        form = QtWidgets.QFormLayout(self)
        self.show_cb = QtWidgets.QCheckBox(_tr("Show"))
        self.show_cb.setChecked(bool(show))
        form.addRow(self.show_cb)
        self.fmt = QtWidgets.QLineEdit(fmt)
        self.fmt.setToolTip(tip)
        form.addRow(_tr("Text"), self.fmt)
        form.addRow(QtWidgets.QLabel(tip))
        self.font = QtWidgets.QFontComboBox()
        self.font.setCurrentFont(QtGui.QFont(d["font"]))
        form.addRow(_tr("Font"), self.font)
        self.size = _spin(1.0, 200.0, d["font_size"], 1, " pt")
        form.addRow(_tr("Size"), self.size)
        row = QtWidgets.QHBoxLayout()
        self.bold = QtWidgets.QCheckBox(_tr("Bold"))
        self.bold.setChecked(d["bold"])
        self.italic = QtWidgets.QCheckBox(_tr("Italic"))
        self.italic.setChecked(d["italic"])
        self.underline = QtWidgets.QCheckBox(_tr("Underline"))
        self.underline.setChecked(d["underline"])
        for w in (self.bold, self.italic, self.underline):
            row.addWidget(w)
        form.addRow(_tr("Style"), row)
        self.color = _ColorField(d["text_color"], "default")
        form.addRow(_tr("Colour"), self.color)
        self.angle = _spin(-360.0, 360.0, d["angle"], 1, " deg")
        self.angle.setToolTip(_tr("Counter-clockwise"))
        form.addRow(_tr("Angle"), self.angle)
        self.ref = _combo()
        self.ref.addItems(list(PS.ANGLE_REFS))
        self.ref.setCurrentText(d["angle_ref"])
        self.ref.setToolTip(_tr("Sheet: against the screen (0 = horizontal).\n"
                            "Profile line: against the direction of the line "
                            "(0 = along it)."))
        form.addRow(_tr("Angle against"), self.ref)
        self.offset = _spin(0.0, 500.0, d["text_offset"], 1, " px")
        form.addRow(_tr("Offset"), self.offset)
        self.side = _combo()
        self.side.addItems(list(PS.TEXT_SIDES))
        self.side.setCurrentText(d["text_side"])
        form.addRow(_tr("Side"), self.side)

    def detail(self):
        return {"font": self.font.currentFont().family(), "font_size": self.size.value(),
                "bold": self.bold.isChecked(), "italic": self.italic.isChecked(),
                "underline": self.underline.isChecked(), "text_color": self.color.value(),
                "angle": self.angle.value(), "angle_ref": self.ref.currentText(),
                "text_offset": self.offset.value(), "text_side": self.side.currentText()}


class ProfileStyleDialog(QtWidgets.QDialog):
    def __init__(self, profile, parent=None):
        super().__init__(parent)
        self._obj = profile
        self.setWindowTitle(_tr("Display settings - %s") % profile.Label)
        style = PS.read_style(profile)
        lay = QtWidgets.QVBoxLayout(self)
        self._tabs = QtWidgets.QTabWidget()

        line = QtWidgets.QWidget()
        f = QtWidgets.QFormLayout(line)
        rgb = style["LineColor"]
        self.line_color = _ColorField(rgb, "")
        self.line_color.auto.hide()
        self.line_color.auto.setChecked(False)
        self.line_color._paint()
        f.addRow(_tr("Colour"), self.line_color)
        self.width = _spin(0.1, 50.0, style["LineWidth"], 1, " px")
        f.addRow(_tr("Width"), self.width)
        self.ltype = _combo()
        self.ltype.addItems(PS.LINE_STYLES)
        self.ltype.setCurrentText(style["LineStyle"])
        f.addRow(_tr("Line type"), self.ltype)
        self.show_pvi = QtWidgets.QCheckBox(_tr("Mark the PVI"))
        self.show_pvi.setChecked(bool(style["ShowPVI"]))
        f.addRow(self.show_pvi)
        self.pvi_size = _spin(1.0, 50.0, style["PVISize"], 1, " px")
        f.addRow(_tr("PVI mark size"), self.pvi_size)
        self._tabs.addTab(line, _tr("Line"))

        self._texts = {}
        for kind, title, show_key, fmt_key, tip in _KINDS:
            tab = _TextTab(kind, style[show_key], style[fmt_key], tip, style["detail"][kind])
            scroll = QtWidgets.QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setWidget(tab)
            self._tabs.addTab(scroll, title)
            self._texts[kind] = tab
        lay.addWidget(self._tabs)
        box = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Apply
            | QtWidgets.QDialogButtonBox.Cancel)
        box.accepted.connect(self._ok)
        box.rejected.connect(self.reject)
        box.button(QtWidgets.QDialogButtonBox.Apply).clicked.connect(self.apply)
        lay.addWidget(box)
        self.resize(440, 560)

    def _ok(self):
        self.apply()
        self.accept()

    def apply(self):
        obj = self._obj
        try:
            obj.LineColor = tuple(self.line_color.value() or PS.DEFAULTS["LineColor"])
            obj.LineWidth = float(self.width.value())
            obj.LineStyle = self.ltype.currentText()
            obj.ShowPVI = bool(self.show_pvi.isChecked())
            obj.PVISize = float(self.pvi_size.value())
            detail = {}
            for kind, title, show_key, fmt_key, tip in _KINDS:
                tab = self._texts[kind]
                setattr(obj, show_key, bool(tab.show_cb.isChecked()))
                setattr(obj, fmt_key, tab.fmt.text())
                detail[kind] = tab.detail()
            obj.StyleDetail = PS.detail_to_json(PS.parse_detail(json.dumps(detail)))
            obj.Document.recompute()
        except Exception as e:
            App.Console.PrintError("[ProfileStyleDialog] %s" % str(e) + chr(10))
            QtWidgets.QMessageBox.warning(self, _tr("Display settings"), str(e))
