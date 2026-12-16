# -*- coding: utf-8 -*-
# Infrastructure Workbench - Views/StyleDialog.py
#
# "Display settings": the detailed look of the station ticks and texts of an
# alignment. Four tabs - major stations, intermediate stations, start, end -
# each with the TICK (show, length, colour, width, line type, side) and the
# TEXT (format, font, size, bold / italic / underline, colour, angle against
# the sheet or the axis, offset, side).
#
# What the basic style already has stays where it was (MajorTickLength,
# ShowLabels, LabelFormat, StartText ...): this dialog writes those
# properties, so the left panel of the Plan View and the property panel stay
# in step. Everything else goes to the JSON property StyleDetail
# (AlignmentStyle.parse_detail / detail_to_json).

from InfraI18n import tr as _tr
from InfraI18n import combo as _combo
import json

import FreeCAD as App

from PySide2 import QtWidgets, QtGui
from PySide2.QtCore import Qt

from InfraAlignment import AlignmentStyle as AS
from Views.Widgets import NumberSpin, LengthSpin


class _ColorField(QtWidgets.QWidget):
    """A colour button plus 'default' (colour taken from the basic style)."""

    def __init__(self, rgb, default_text, parent=None):
        super().__init__(parent)
        row = QtWidgets.QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        self._rgb = rgb
        self.button = QtWidgets.QPushButton()
        self.button.setFixedWidth(60)
        self.button.clicked.connect(self._pick)
        row.addWidget(self.button)
        self.auto = QtWidgets.QCheckBox(default_text)
        self.auto.setChecked(rgb is None)
        self.auto.toggled.connect(self._paint)
        row.addWidget(self.auto)
        row.addStretch(1)
        self._paint()

    def value(self):
        return None if self.auto.isChecked() else self._rgb

    def _paint(self, *_):
        c = self._rgb or (0.4, 0.4, 0.4)
        self.button.setEnabled(not self.auto.isChecked())
        self.button.setStyleSheet(
            "background-color: rgb(%d, %d, %d); border: 1px solid #555;"
            % tuple(int(round(v * 255)) for v in c))

    def _pick(self):
        c = self._rgb or (0.4, 0.4, 0.4)
        start = QtGui.QColor(*[int(round(v * 255)) for v in c])
        chosen = QtWidgets.QColorDialog.getColor(start, self, _tr("Colour"))
        if chosen.isValid():
            self._rgb = (chosen.redF(), chosen.greenF(), chosen.blueF())
            self.auto.setChecked(False)
            self._paint()


def _spin(lo, hi, value, decimals=2, suffix=""):
    sp = LengthSpin() if suffix.strip() == "m" else NumberSpin()
    sp.setRange(lo, hi)
    sp.setDecimals(decimals)
    sp.setValue(value)
    if suffix:
        sp.setSuffix(suffix)
    return sp


class _KindTab(QtWidgets.QWidget):
    """Tick + text settings of one kind of mark."""

    def __init__(self, kind, obj, style, parent=None):
        super().__init__(parent)
        self.kind = kind
        d = style["detail"][kind]
        lay = QtWidgets.QVBoxLayout(self)

        # ------------------------------------------------------- tick
        tick = QtWidgets.QGroupBox(_tr("Tick"))
        f = QtWidgets.QFormLayout(tick)
        self.tick_show = None
        if kind == "major":
            self.tick_show = QtWidgets.QCheckBox(_tr("Show ticks"))
            self.tick_show.setChecked(bool(style["ShowMajorTicks"]))
            f.addRow(self.tick_show)
        elif kind == "minor":
            self.tick_show = QtWidgets.QCheckBox(_tr("Show ticks"))
            self.tick_show.setChecked(bool(style["ShowMinorTicks"]))
            f.addRow(self.tick_show)
        else:
            self.tick_show = QtWidgets.QCheckBox(_tr("Show start / end marks"))
            self.tick_show.setChecked(bool(style["ShowEndMarks"]))
            f.addRow(self.tick_show)
        if kind == "major":
            length = style["MajorTickLength"]
        elif kind == "minor":
            length = style["MinorTickLength"]
        else:
            length = d["tick_length"] if d["tick_length"] is not None else \
                2.0 * max(style["MajorTickLength"], 4.0)
        self.length = _spin(0.1, 1000.0, length, 2, " m")
        f.addRow(_tr("Length"), self.length)
        self.tick_color = _ColorField(d["tick_color"], "line colour")
        f.addRow(_tr("Colour"), self.tick_color)
        self.width = _spin(0.1, 50.0, d["tick_width"], 1, " px")
        f.addRow(_tr("Width"), self.width)
        self.ttype = _combo()
        self.ttype.addItems(AS.LINE_STYLES)
        self.ttype.setCurrentText(d["tick_type"])
        f.addRow(_tr("Line type"), self.ttype)
        self.tside = _combo()
        self.tside.addItems(AS.TICK_SIDES)
        self.tside.setCurrentText(d["tick_side"])
        self.tside.setToolTip(_tr("Both: centred on the axis. Left / Right: the "
                              "whole length on that side"))
        f.addRow(_tr("Side"), self.tside)
        lay.addWidget(tick)

        # ------------------------------------------------------- text
        text = QtWidgets.QGroupBox(_tr("Text"))
        g = QtWidgets.QFormLayout(text)
        tip = (_tr("Template. Fields: {name} {pk} {rest} {s}") + chr(10) +
               _tr("Example: PK {pk}+{rest:05.2f}"))
        self.text_show = None
        if kind == "major":
            self.text_show = QtWidgets.QCheckBox(_tr("Show text"))
            self.text_show.setChecked(bool(style["ShowLabels"]
                                           if d["show_text"] is None else d["show_text"]))
            g.addRow(self.text_show)
            fmt = style["LabelFormat"] if d["text_format"] is None else d["text_format"]
        elif kind == "minor":
            self.text_show = QtWidgets.QCheckBox(_tr("Show text"))
            self.text_show.setChecked(bool(d["show_text"]))
            g.addRow(self.text_show)
            fmt = style["LabelFormat"] if d["text_format"] is None else d["text_format"]
        else:
            fmt = style["StartText" if kind == "start" else "EndText"]
        self.fmt = QtWidgets.QLineEdit(fmt)
        self.fmt.setToolTip(tip + (chr(10) + _tr("(empty text = nothing is drawn)")
                                   if kind in ("start", "end") else ""))
        g.addRow(_tr("Text"), self.fmt)
        self.every = None
        if kind == "major":
            self.every = QtWidgets.QSpinBox()
            self.every.setRange(1, 1000)
            self.every.setValue(d["text_every"])
            self.every.setToolTip(_tr("Label every N-th major tick"))
            g.addRow(_tr("Every N-th tick"), self.every)
        self.font = QtWidgets.QFontComboBox()
        self.font.setCurrentFont(QtGui.QFont(d["font"]))
        g.addRow(_tr("Font"), self.font)
        self.size = _spin(1.0, 200.0, d["font_size"], 1, " pt")
        g.addRow(_tr("Size"), self.size)
        style_row = QtWidgets.QHBoxLayout()
        self.bold = QtWidgets.QCheckBox(_tr("Bold"))
        self.bold.setChecked(d["bold"])
        self.italic = QtWidgets.QCheckBox(_tr("Italic"))
        self.italic.setChecked(d["italic"])
        self.underline = QtWidgets.QCheckBox(_tr("Underline"))
        self.underline.setChecked(d["underline"])
        for w in (self.bold, self.italic, self.underline):
            style_row.addWidget(w)
        g.addRow(_tr("Style"), style_row)
        self.text_color = _ColorField(d["text_color"], "default")
        g.addRow(_tr("Colour"), self.text_color)
        self.angle = _spin(-360.0, 360.0, d["angle"], 1, " deg")
        self.angle.setToolTip(_tr("Counter-clockwise"))
        g.addRow(_tr("Angle"), self.angle)
        self.ref = _combo()
        self.ref.addItems(AS.ANGLE_REFS)
        self.ref.setCurrentText(d["angle_ref"])
        self.ref.setToolTip(_tr("Sheet: the angle is measured against the screen "
                            "(0 = horizontal text).\nAlignment: against the "
                            "direction of the alignment (0 = along it, 90 = "
                            "across)."))
        g.addRow(_tr("Angle against"), self.ref)
        self.offset = _spin(0.0, 1000.0, d["text_offset"] or 0.0, 2, " m")
        self.offset.setSpecialValueText("auto")
        self.offset.setToolTip(_tr("Distance of the text from the axis (auto = "
                               "beside the tick)"))
        g.addRow(_tr("Offset"), self.offset)
        self.tx_side = _combo()
        self.tx_side.addItems(AS.TEXT_SIDES)
        self.tx_side.setCurrentText(d["text_side"])
        g.addRow(_tr("Side"), self.tx_side)
        lay.addWidget(text)
        lay.addStretch(1)

    # ------------------------------------------------------------------
    def detail(self):
        rec = {
            "tick_color": self.tick_color.value(),
            "tick_width": self.width.value(),
            "tick_type": self.ttype.currentText(),
            "tick_side": self.tside.currentText(),
            "font": self.font.currentFont().family(),
            "font_size": self.size.value(),
            "bold": self.bold.isChecked(),
            "italic": self.italic.isChecked(),
            "underline": self.underline.isChecked(),
            "text_color": self.text_color.value(),
            "angle": self.angle.value(),
            "angle_ref": self.ref.currentText(),
            "text_offset": self.offset.value() or None,
            "text_side": self.tx_side.currentText(),
        }
        if self.kind == "major":
            rec["text_every"] = self.every.value()
        if self.kind in ("start", "end"):
            rec["tick_length"] = self.length.value()
        if self.kind == "minor":
            rec["show_text"] = self.text_show.isChecked()
            rec["text_format"] = self.fmt.text()
        return rec


class StyleDialog(QtWidgets.QDialog):
    """Detailed display settings of one alignment."""

    def __init__(self, alignment, parent=None):
        super().__init__(parent)
        self.setWindowTitle(_tr("Display settings - %s") % alignment.Label)
        self._obj = alignment
        style = AS.read_style(alignment)
        lay = QtWidgets.QVBoxLayout(self)
        self._tabs = QtWidgets.QTabWidget()
        self._kinds = {}
        for kind, title in (("major", _tr("Major stations")),
                            ("minor", _tr("Intermediate")),
                            ("start", _tr("Start")), ("end", _tr("End"))):
            tab = _KindTab(kind, alignment, style)
            scroll = QtWidgets.QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setWidget(tab)
            self._tabs.addTab(scroll, title)
            self._kinds[kind] = tab
        lay.addWidget(self._tabs)
        # start and end share one switch
        a, b = self._kinds["start"].tick_show, self._kinds["end"].tick_show
        a.toggled.connect(lambda v: (b.blockSignals(True), b.setChecked(v), b.blockSignals(False)))
        b.toggled.connect(lambda v: (a.blockSignals(True), a.setChecked(v), a.blockSignals(False)))
        box = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Apply
            | QtWidgets.QDialogButtonBox.Cancel)
        box.accepted.connect(self._ok)
        box.rejected.connect(self.reject)
        box.button(QtWidgets.QDialogButtonBox.Apply).clicked.connect(self.apply)
        lay.addWidget(box)
        self.resize(460, 640)

    def _ok(self):
        self.apply()
        self.accept()

    def apply(self):
        """Write the settings: basic properties where they exist, the rest as
        StyleDetail."""
        obj = self._obj
        k = self._kinds
        try:
            detail = {kind: tab.detail() for kind, tab in k.items()}
            obj.ShowMajorTicks = bool(k["major"].tick_show.isChecked())
            obj.MajorTickLength = float(k["major"].length.value())
            obj.ShowLabels = bool(k["major"].text_show.isChecked())
            obj.LabelFormat = k["major"].fmt.text()
            obj.ShowMinorTicks = bool(k["minor"].tick_show.isChecked())
            obj.MinorTickLength = float(k["minor"].length.value())
            obj.ShowEndMarks = bool(k["start"].tick_show.isChecked())   # one switch for both ends
            obj.StartText = k["start"].fmt.text()
            obj.EndText = k["end"].fmt.text()
            obj.StyleDetail = AS.detail_to_json(AS.parse_detail(json.dumps(detail)))
            obj.Document.recompute()
        except Exception as e:
            App.Console.PrintError("[StyleDialog] %s" % str(e) + chr(10))
            QtWidgets.QMessageBox.warning(self, _tr("Display settings"), str(e))
