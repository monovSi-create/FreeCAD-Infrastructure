# -*- coding: utf-8 -*-
# Infrastructure Workbench - Views/SectionDialogs.py
#
# Dialogs of a defined cross section:
#   BoundsDialog        station, skew angle and the four boundaries
#   SectionStyleDialog  how the section looks on the Plan and the Profile View
#                       (line, head symbols, label, extent) - like the section
#                       symbol of Revit
#   ExtrudeDialog       pull a figure of the section along the alignment

import FreeCAD as App

from PySide2 import QtWidgets, QtCore, QtGui
from PySide2.QtCore import Qt

from Views.Widgets import LengthSpin, NumberSpin
from CrossSection import SectionStyle as SS
from CrossSection import SectionModel as M
from CrossSection import SectionTools as T


class BoundsDialog(QtWidgets.QDialog):
    def __init__(self, section, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Section boundaries")
        self._sec = section
        form = QtWidgets.QFormLayout(self)
        al = section.ParentAlignment
        self._start = T.start_station(al)

        self.station = LengthSpin()
        self.station.setDecimals(3)
        self.station.setRange(-1e7, 1e8)
        self.station.setValue(float(section.Station) + self._start)
        form.addRow("Station (absolute):", self.station)

        self.angle = NumberSpin()
        self.angle.setDecimals(2)
        self.angle.setRange(-89.0, 89.0)
        self.angle.setSuffix(" deg")
        self.angle.setValue(float(section.Angle))
        self.angle.setToolTip("Skew from perpendicular to the axis")
        form.addRow("Skew angle:", self.angle)

        self.wl = LengthSpin()
        self.wr = LengthSpin()
        self.z0 = LengthSpin()
        self.z1 = LengthSpin()
        for w, v in ((self.wl, section.WidthLeft), (self.wr, section.WidthRight),
                     (self.z0, section.ZMin), (self.z1, section.ZMax)):
            w.setDecimals(3)
            w.setRange(-1e7, 1e7)
            w.setValue(float(v))
        self.wl.setRange(0.01, 1e5)
        self.wr.setRange(0.01, 1e5)
        form.addRow("Left boundary (m from the axis):", self.wl)
        form.addRow("Right boundary:", self.wr)
        form.addRow("Lower boundary (elevation):", self.z0)
        form.addRow("Upper boundary (elevation):", self.z1)

        self.btn_fit = QtWidgets.QPushButton("Centre on the axis elevation")
        self.btn_fit.clicked.connect(self._centre)
        form.addRow(self.btn_fit)

        bb = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        form.addRow(bb)

    def _centre(self):
        al = self._sec.ParentAlignment
        st = T.clamp_station(al, self.station.value() - self._start)
        h = (self.z1.value() - self.z0.value()) / 2.0
        z = T.axis_elevation(al, st)
        self.z0.setValue(z - h)
        self.z1.setValue(z + h)

    def _ok(self):
        if self.z1.value() <= self.z0.value():
            QtWidgets.QMessageBox.warning(self, "Boundaries", "The upper boundary must be above the lower one.")
            return
        s = self._sec
        al = s.ParentAlignment
        s.Station = T.clamp_station(al, self.station.value() - self._start)
        s.Angle = self.angle.value()
        s.WidthLeft, s.WidthRight = self.wl.value(), self.wr.value()
        s.ZMin, s.ZMax = self.z0.value(), self.z1.value()
        s.Document.recompute()
        self.accept()


class _ColorButton(QtWidgets.QPushButton):
    def __init__(self, rgb, parent=None):
        super().__init__(parent)
        self._rgb = tuple(rgb)
        self.setFixedWidth(70)
        self.clicked.connect(self._pick)
        self._paint()

    def rgb(self):
        return self._rgb

    def _paint(self):
        c = QtGui.QColor(int(self._rgb[0] * 255), int(self._rgb[1] * 255), int(self._rgb[2] * 255))
        self.setStyleSheet("background: %s;" % c.name())

    def _pick(self):
        c = QtWidgets.QColorDialog.getColor(
            QtGui.QColor(int(self._rgb[0] * 255), int(self._rgb[1] * 255), int(self._rgb[2] * 255)), self)
        if c.isValid():
            self._rgb = (c.red() / 255.0, c.green() / 255.0, c.blue() / 255.0)
            self._paint()


class SectionStyleDialog(QtWidgets.QDialog):
    """Display settings of a section (plan / profile symbol)."""

    def __init__(self, section, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Section display settings - %s" % section.Label)
        self._sec = section
        st = SS.read_style(section)
        root = QtWidgets.QVBoxLayout(self)

        box = QtWidgets.QGroupBox("Line")
        f = QtWidgets.QFormLayout(box)
        self.color = _ColorButton(st["LineColor"])
        f.addRow("Colour:", self.color)
        self.width = NumberSpin()
        self.width.setDecimals(1)
        self.width.setRange(0.5, 12.0)
        self.width.setValue(st["LineWidth"])
        f.addRow("Width (px):", self.width)
        self.ltype = QtWidgets.QComboBox()
        self.ltype.addItems(SS.LINE_STYLES)
        self.ltype.setCurrentText(st["LineStyle"])
        f.addRow("Type:", self.ltype)
        root.addWidget(box)

        box = QtWidgets.QGroupBox("Where and how long")
        f = QtWidgets.QFormLayout(box)
        self.on_plan = QtWidgets.QCheckBox("Show on the Plan View")
        self.on_plan.setChecked(bool(st["ShowOnPlan"]))
        f.addRow(self.on_plan)
        self.plan_ext = QtWidgets.QComboBox()
        self.plan_ext.addItems(SS.EXTENTS)
        self.plan_ext.setCurrentText(st["PlanExtent"])
        self.plan_ext.setToolTip("Bounds: from the left to the right boundary.\nFixed: a line of the given length centred on the axis.")
        f.addRow("Plan extent:", self.plan_ext)
        self.plan_len = LengthSpin()
        self.plan_len.setRange(1.0, 1e5)
        self.plan_len.setValue(st["PlanLength"])
        f.addRow("Plan length (fixed):", self.plan_len)
        self.on_prof = QtWidgets.QCheckBox("Show on the Profile View")
        self.on_prof.setChecked(bool(st["ShowOnProfile"]))
        f.addRow(self.on_prof)
        self.prof_ext = QtWidgets.QComboBox()
        self.prof_ext.addItems(SS.EXTENTS)
        self.prof_ext.setCurrentText(st["ProfileExtent"])
        self.prof_ext.setToolTip("Bounds: from the lower to the upper boundary.\nFixed: a line of the given height.")
        f.addRow("Profile extent:", self.prof_ext)
        self.prof_h = LengthSpin()
        self.prof_h.setRange(0.1, 1e5)
        self.prof_h.setValue(st["ProfileHeight"])
        f.addRow("Profile height (fixed):", self.prof_h)
        root.addWidget(box)

        box = QtWidgets.QGroupBox("Head symbol")
        f = QtWidgets.QFormLayout(box)
        self.head = QtWidgets.QComboBox()
        self.head.addItems(SS.HEAD_STYLES)
        self.head.setCurrentText(st["HeadStyle"])
        f.addRow("Symbol at both ends:", self.head)
        self.head_size = NumberSpin()
        self.head_size.setDecimals(1)
        self.head_size.setRange(3.0, 40.0)
        self.head_size.setValue(st["HeadSize"])
        f.addRow("Size (px):", self.head_size)
        root.addWidget(box)

        box = QtWidgets.QGroupBox("Label")
        f = QtWidgets.QFormLayout(box)
        self.show_label = QtWidgets.QCheckBox("Write the label")
        self.show_label.setChecked(bool(st["ShowLabel"]))
        f.addRow(self.show_label)
        self.fmt = QtWidgets.QLineEdit(st["LabelFormat"])
        self.fmt.setToolTip("Fields: {name} {pk} {rest} {s}\nExample: {name}  PK {pk}+{rest:05.2f}")
        f.addRow("Text:", self.fmt)
        self.preview = QtWidgets.QLabel("")
        self.preview.setStyleSheet("color: #555;")
        f.addRow("Looks like:", self.preview)
        self.fmt.textChanged.connect(self._update_preview)
        self.fsize = NumberSpin()
        self.fsize.setDecimals(1)
        self.fsize.setRange(4.0, 48.0)
        self.fsize.setValue(st["LabelFontSize"])
        f.addRow("Font size (pt):", self.fsize)
        self.bold = QtWidgets.QCheckBox("Bold")
        self.bold.setChecked(bool(st["LabelBold"]))
        f.addRow(self.bold)
        root.addWidget(box)

        bb = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Apply
                                        | QtWidgets.QDialogButtonBox.Cancel)
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        bb.button(QtWidgets.QDialogButtonBox.Apply).clicked.connect(self.apply)
        root.addWidget(bb)
        self._update_preview()

    def _update_preview(self):
        st = dict(SS.read_style(self._sec), LabelFormat=self.fmt.text())
        s = float(self._sec.Station) + T.start_station(self._sec.ParentAlignment)
        self.preview.setText(SS.label_text(st, self._sec.Label, s))

    def apply(self):
        s = self._sec
        c = self.color.rgb()
        s.LineColor = (c[0], c[1], c[2])
        s.LineWidth = self.width.value()
        s.LineStyle = self.ltype.currentText()
        s.ShowOnPlan = self.on_plan.isChecked()
        s.ShowOnProfile = self.on_prof.isChecked()
        s.PlanExtent = self.plan_ext.currentText()
        s.PlanLength = self.plan_len.value()
        s.ProfileExtent = self.prof_ext.currentText()
        s.ProfileHeight = self.prof_h.value()
        s.HeadStyle = self.head.currentText()
        s.HeadSize = self.head_size.value()
        s.ShowLabel = self.show_label.isChecked()
        s.LabelFormat = self.fmt.text()
        s.LabelFontSize = self.fsize.value()
        s.LabelBold = self.bold.isChecked()

    def _ok(self):
        self.apply()
        self.accept()


class ExtrudeDialog(QtWidgets.QDialog):
    """Pull a figure of the section along the alignment and its profile."""

    def __init__(self, alignment, section, figure, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Extrude '%s' along the alignment" % figure["name"])
        self._al, self._sec, self._fig = alignment, section, figure
        form = QtWidgets.QFormLayout(self)
        self._profiles = _profiles_of(alignment)
        self.combo = QtWidgets.QComboBox()
        for p in self._profiles:
            self.combo.addItem(p.Label, p.Name)
        form.addRow("Along profile:", self.combo)
        if not self._profiles:
            form.addRow(QtWidgets.QLabel("The alignment has no profile: create one first."))
        self.step = LengthSpin()
        self.step.setRange(0.1, 1e4)
        self.step.setValue(5.0)
        self.step.setToolTip("Distance between the cross sections of the solid")
        form.addRow("Step:", self.step)
        self.name = QtWidgets.QLineEdit("%s solid" % figure["name"])
        form.addRow("Name:", self.name)
        bb = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        form.addRow(bb)
        self.result_obj = None

    def _ok(self):
        if not self._profiles:
            self.reject()
            return
        doc = App.ActiveDocument
        prof = doc.getObject(self.combo.currentData())
        self.result_obj = extrude_figure(self._al, self._sec, self._fig, prof,
                                         self.step.value(), self.name.text().strip())
        self.accept()


def _profiles_of(alignment):
    doc = alignment.Document
    out = []
    for o in doc.Objects:
        if getattr(getattr(o, "Proxy", None), "PROXY_TYPE", "") == "ProfileFeature" \
                and getattr(o, "ParentAxis", None) is alignment:
            out.append(o)
    return out


def extrude_figure(alignment, section, figure, profile, step=5.0, name=""):
    """A ProfileSolid made from a figure of the section: the outline is
    measured from the profile elevation at the section's station, so the solid
    follows the profile."""
    from InfraProfile import ProfileGeometry as G
    from InfraSolids.SolidFeatures import make_profile_solid
    station = float(section.Station)
    chain = profile.Proxy.chain(profile)
    z_ref = float(G.z_at(chain, station)) if chain else T.axis_elevation(alignment, station)
    outline = M.section_points(figure, z_ref)
    obj = make_profile_solid(profile, outline, name=name or "ProfileSolid", step=step)
    if name:
        obj.Label = name
    try:
        obj.Document.recompute()
    except Exception:
        pass
    return obj
