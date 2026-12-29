# -*- coding: utf-8 -*-
# Infrastructure Workbench - Views/SectionDialogs.py
#
# Dialogs of a defined cross section:
#   BoundsDialog        station, skew angle and the four boundaries
#   SectionStyleDialog  how the section looks on the Plan and the Profile View
#                       (line, head symbols, label, extent) - like the section
#                       symbol of Revit
#   ExtrudeDialog       pull a figure of the section along the alignment

from InfraI18n import tr as _tr
from InfraI18n import combo as _combo
import FreeCAD as App

from PySide2 import QtWidgets, QtCore, QtGui
from PySide2.QtCore import Qt

from Views.Widgets import LengthSpin, NumberSpin, DimSpin
from CrossSection import SectionStyle as SS
from CrossSection import SectionModel as M
from CrossSection import SectionTools as T


class BoundsDialog(QtWidgets.QDialog):
    def __init__(self, section, parent=None):
        super().__init__(parent)
        self.setWindowTitle(_tr("Section boundaries"))
        self._sec = section
        form = QtWidgets.QFormLayout(self)
        al = section.ParentAlignment
        self._start = T.start_station(al)

        self.station = LengthSpin()
        self.station.setDecimals(3)
        self.station.setRange(-1e7, 1e8)
        self.station.setValue(float(section.Station) + self._start)
        form.addRow(_tr("Station (absolute):"), self.station)

        self.angle = NumberSpin()
        self.angle.setDecimals(2)
        self.angle.setRange(-89.0, 89.0)
        self.angle.setSuffix(_tr(" deg"))
        self.angle.setValue(float(section.Angle))
        self.angle.setToolTip(_tr("Skew from perpendicular to the axis"))
        form.addRow(_tr("Skew angle:"), self.angle)

        self.wl = DimSpin()
        self.wr = DimSpin()
        self.z0 = LengthSpin()
        self.z1 = LengthSpin()
        for w, v in ((self.wl, section.WidthLeft), (self.wr, section.WidthRight),
                     (self.z0, section.ZMin), (self.z1, section.ZMax)):
            w.setDecimals(3)
            w.setRange(-1e7, 1e7)
            w.setValue(float(v))
        self.wl.setRange(0.01, 1e5)
        self.wr.setRange(0.01, 1e5)
        form.addRow(_tr("Left boundary (from the axis):"), self.wl)
        form.addRow(_tr("Right boundary:"), self.wr)
        form.addRow(_tr("Lower boundary (elevation):"), self.z0)
        form.addRow(_tr("Upper boundary (elevation):"), self.z1)

        self.btn_fit = QtWidgets.QPushButton(_tr("Centre on the axis elevation"))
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
            QtWidgets.QMessageBox.warning(self, _tr("Boundaries"), _tr("The upper boundary must be above the lower one."))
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
        self.setWindowTitle(_tr("Section display settings - %s") % section.Label)
        self._sec = section
        st = SS.read_style(section)
        root = QtWidgets.QVBoxLayout(self)

        box = QtWidgets.QGroupBox(_tr("Line"))
        f = QtWidgets.QFormLayout(box)
        self.color = _ColorButton(st["LineColor"])
        f.addRow(_tr("Colour:"), self.color)
        self.width = NumberSpin()
        self.width.setDecimals(1)
        self.width.setRange(0.5, 12.0)
        self.width.setValue(st["LineWidth"])
        f.addRow(_tr("Width (px):"), self.width)
        self.ltype = _combo()
        self.ltype.addItems(SS.LINE_STYLES)
        self.ltype.setCurrentText(st["LineStyle"])
        f.addRow(_tr("Type:"), self.ltype)
        root.addWidget(box)

        box = QtWidgets.QGroupBox(_tr("Where and how long"))
        f = QtWidgets.QFormLayout(box)
        self.on_plan = QtWidgets.QCheckBox(_tr("Show on the Plan View"))
        self.on_plan.setChecked(bool(st["ShowOnPlan"]))
        f.addRow(self.on_plan)
        self.plan_ext = _combo()
        self.plan_ext.addItems(SS.EXTENTS)
        self.plan_ext.setCurrentText(st["PlanExtent"])
        self.plan_ext.setToolTip(_tr("Bounds: from the left to the right boundary.\nFixed: a line of the given length centred on the axis."))
        f.addRow(_tr("Plan extent:"), self.plan_ext)
        self.plan_len = LengthSpin()
        self.plan_len.setRange(1.0, 1e5)
        self.plan_len.setValue(st["PlanLength"])
        f.addRow(_tr("Plan length (fixed):"), self.plan_len)
        self.on_prof = QtWidgets.QCheckBox(_tr("Show on the Profile View"))
        self.on_prof.setChecked(bool(st["ShowOnProfile"]))
        f.addRow(self.on_prof)
        self.prof_ext = _combo()
        self.prof_ext.addItems(SS.EXTENTS)
        self.prof_ext.setCurrentText(st["ProfileExtent"])
        self.prof_ext.setToolTip(_tr("Bounds: from the lower to the upper boundary.\nFixed: a line of the given height."))
        f.addRow(_tr("Profile extent:"), self.prof_ext)
        self.prof_h = LengthSpin()
        self.prof_h.setRange(0.1, 1e5)
        self.prof_h.setValue(st["ProfileHeight"])
        f.addRow(_tr("Profile height (fixed):"), self.prof_h)
        root.addWidget(box)

        box = QtWidgets.QGroupBox(_tr("Head symbol"))
        f = QtWidgets.QFormLayout(box)
        self.head = _combo()
        self.head.addItems(SS.HEAD_STYLES)
        self.head.setCurrentText(st["HeadStyle"])
        f.addRow(_tr("Symbol at both ends:"), self.head)
        self.head_size = NumberSpin()
        self.head_size.setDecimals(1)
        self.head_size.setRange(3.0, 40.0)
        self.head_size.setValue(st["HeadSize"])
        f.addRow(_tr("Size (px):"), self.head_size)
        root.addWidget(box)

        box = QtWidgets.QGroupBox(_tr("Label"))
        f = QtWidgets.QFormLayout(box)
        self.show_label = QtWidgets.QCheckBox(_tr("Write the label"))
        self.show_label.setChecked(bool(st["ShowLabel"]))
        f.addRow(self.show_label)
        self.fmt = QtWidgets.QLineEdit(st["LabelFormat"])
        self.fmt.setToolTip(_tr("Fields: {name} {pk} {rest} {s}\nExample: {name}  PK {pk}+{rest:05.2f}"))
        f.addRow(_tr("Text:"), self.fmt)
        self.preview = QtWidgets.QLabel("")
        self.preview.setStyleSheet("color: #555;")
        f.addRow(_tr("Looks like:"), self.preview)
        self.fmt.textChanged.connect(self._update_preview)
        self.fsize = NumberSpin()
        self.fsize.setDecimals(1)
        self.fsize.setRange(4.0, 48.0)
        self.fsize.setValue(st["LabelFontSize"])
        f.addRow(_tr("Font size (pt):"), self.fsize)
        self.bold = QtWidgets.QCheckBox(_tr("Bold"))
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
        self.setWindowTitle(_tr("Extrude '%s' along the alignment") % figure["name"])
        self._al, self._sec, self._fig = alignment, section, figure
        form = QtWidgets.QFormLayout(self)
        self._profiles = _profiles_of(alignment)
        self.combo = _combo()
        for p in self._profiles:
            self.combo.addItem(p.Label, p.Name)
        form.addRow(_tr("Along profile:"), self.combo)
        self.step = LengthSpin()
        self.step.setRange(0.1, 1e4)
        self.step.setValue(5.0)
        self.step.setToolTip(_tr("Distance between the cross sections of the solid"))
        form.addRow(_tr("Step:"), self.step)
        self.name = QtWidgets.QLineEdit("%s solid" % figure["name"])
        form.addRow(_tr("Name:"), self.name)
        bb = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        form.addRow(bb)
        self.result_obj = None

    def _ok(self):
        doc = App.ActiveDocument
        prof = doc.getObject(self.combo.currentData()) if self.combo.count() else None
        if prof is None:
            QtWidgets.QMessageBox.warning(self, _tr("Extrude"), _tr("Choose a profile to extrude along."))
            return
        try:
            build = getattr(self, "_build", None)
            if build is not None:
                self.result_obj = build(prof)
                if self.result_obj is None:
                    return
            else:
                self.result_obj = extrude_figure(self._al, self._sec, self._fig, prof,
                                                 self.step.value(), self.name.text().strip())
        except Exception as e:
            QtWidgets.QMessageBox.warning(self, _tr("Extrude"), _tr("The solid could not be built:\n%s") % str(e))
            return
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


class AddSectionDialog(QtWidgets.QDialog):
    """The dialog of the command 'Add Cross Section': station (typed) or the
    position picked with the mouse on the Plan or on the Profile View, and the
    skew angle. Not modal: it hides while the user picks."""

    created = QtCore.Signal(object)

    def __init__(self, alignment, parent=None):
        super().__init__(parent)
        self.setWindowTitle(_tr("Add Cross Section"))
        self.setMinimumWidth(360)
        self._al = alignment
        self._start = T.start_station(alignment)
        total = T.total_length(alignment)
        form = QtWidgets.QFormLayout(self)

        self.station = LengthSpin()
        self.station.setDecimals(2)
        self.station.setRange(self._start, self._start + total)
        self.station.setValue(self._start)
        self.station.setToolTip(_tr("Station of the section (absolute)"))
        form.addRow(_tr("Station:"), self.station)
        self.lbl_pk = QtWidgets.QLabel("")
        form.addRow("", self.lbl_pk)
        self.station.valueChanged.connect(self._update_pk)

        row = QtWidgets.QHBoxLayout()
        self.btn_plan = QtWidgets.QPushButton(_tr("Specify position on plan"))
        self.btn_plan.setToolTip(_tr("Click the position on the Plan View (Esc = cancel)"))
        self.btn_plan.clicked.connect(self._pick_plan)
        self.btn_prof = QtWidgets.QPushButton(_tr("Specify position on profile"))
        self.btn_prof.setToolTip(_tr("Click the position on the Profile View (Esc = cancel)"))
        self.btn_prof.clicked.connect(self._pick_profile)
        row.addWidget(self.btn_plan)
        row.addWidget(self.btn_prof)
        form.addRow(row)

        self.angle = NumberSpin()
        self.angle.setDecimals(1)
        self.angle.setRange(-89.9, 89.9)
        self.angle.setSuffix(_tr(" deg"))
        form.addRow(_tr("Angle from perpendicular:"), self.angle)
        info = QtWidgets.QLabel(_tr("Alignment '%s', length %.2f m") % (alignment.Label, total))
        info.setStyleSheet("color: gray; font-size: 11px;")
        form.addRow(info)
        bb = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        form.addRow(bb)
        self._update_pk()
        self.result_obj = None

    def _update_pk(self, *_):
        try:
            from InfraAlignment.AlignmentStyle import format_station
            self.lbl_pk.setText(format_station("PK {pk}+{rest:05.2f}", self.station.value()))
        except Exception:
            self.lbl_pk.setText("")

    # -- picking ---------------------------------------------------------
    def _picked(self, value):
        """Callback of the plan / profile pick (absolute station or None)."""
        self.show()
        self.raise_()
        self.activateWindow()
        if value is not None:
            self.station.setValue(value)

    def _pick_plan(self):
        from Views.SectionMarks import find_view
        from Views.PlanView import PlanView
        plan = find_view(PlanView)
        if plan is None:
            try:
                from InfraAlignment.InfraAlignmentCommands import open_plan_for
                plan = open_plan_for(self._al)
            except Exception:
                plan = None
        if plan is None:
            return
        self.hide()
        plan.pick_station(self._al, self._picked, _tr("Pick the position of the section"))

    def _pick_profile(self):
        from Views.SectionMarks import find_view
        from Views.ProfileView import ProfileView
        prof = find_view(ProfileView, self._al)
        if prof is None:
            try:
                from Views.ViewSyncBus import get_bus
                from Views.ViewLayoutManager import ViewLayoutManager, LAYOUT_PROFILE
                get_bus().set_active_alignment(self._al)
                ViewLayoutManager.instance().open_layout(LAYOUT_PROFILE)
                prof = find_view(ProfileView, self._al)
            except Exception:
                prof = None
        if prof is None:
            return
        self.hide()
        prof.pick_station(self._al, self._picked, _tr("Pick the position of the section"))

    def _ok(self):
        local = T.clamp_station(self._al, self.station.value() - self._start)
        self.result_obj = T.make_section(self._al, local, self.angle.value())
        from Views.ViewSyncBus import get_bus
        get_bus().set_active_section(self.result_obj, source=None)
        self.created.emit(self.result_obj)
        self.accept()


def extrude_checked(alignment, section, figure, profile, step=5.0, name="", parent=None):
    """extrude_figure + a check of the result. The solid is made visible; if
    its shape is empty the user is told why and the empty object is removed.
    Returns the object or None."""
    obj = extrude_figure(alignment, section, figure, profile, step, name)
    shape_ok = False
    try:
        shape_ok = (not obj.Shape.isNull()) and abs(float(obj.Shape.Volume)) > 1e-9
    except Exception:
        shape_ok = False
    if not shape_ok:
        doc = obj.Document
        label = obj.Label
        doc.removeObject(obj.Name)
        QtWidgets.QMessageBox.warning(
            parent, _tr("Extrude"),
            _tr("'%s' came out empty, so it was removed.\n\nCheck that the profile "
            "'%s' covers the alignment (it must have at least two points) and that "
            "the figure is not degenerate.") % (label, profile.Label))
        return None
    try:
        obj.ViewObject.Visibility = True
    except Exception:
        pass
    try:
        import FreeCADGui as Gui
        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(obj)
        Gui.SendMsgToActiveView("ViewFit")
    except Exception:
        pass
    return obj


def flat_profile(alignment, section):
    """A flat profile on the alignment at the elevation of its axis at the
    section: the extrusion needs a profile to follow."""
    from InfraProfile.ProfileFeature import make_profile
    from InfraProfile.ProfileViewProvider import attach_view_provider
    from FreeCAD import Vector
    z = T.axis_elevation(alignment, float(section.Station))
    obj = make_profile(alignment, name="Profile")
    try:
        from Views.NewObjectDialogs import default_label, _is_profile
        obj.Label = default_label(alignment.Document, "Profile",
                                  lambda o: _is_profile(o) and o is not obj)
    except Exception:
        pass
    obj.PVIPoints = [Vector(0.0, z, 0.0), Vector(T.total_length(alignment), z, 0.0)]
    try:
        attach_view_provider(obj)
    except Exception:
        pass
    alignment.Document.recompute()
    return obj


def run_extrude(view, alignment, section, figure):
    """The 'Extrude along alignment' action of the Section View: every way it
    can fail tells the user why (nothing may fail silently)."""
    if figure is None:
        QtWidgets.QMessageBox.information(
            view, _tr("Extrude along alignment"),
            _tr("Select a figure first: click it in the section (no tool active) or "
            "pick it in the list of the panel.\n\nDraw one with the Polyline, "
            "Polygon or Rectangle tool if the section is empty."))
        return None
    if len(figure["pts"]) < 3:
        QtWidgets.QMessageBox.information(
            view, _tr("Extrude along alignment"),
            _tr("'%s' has only %d points. A solid needs a closed outline of at "
            "least three: draw a Polygon or a Rectangle (an open polyline is "
            "closed by a straight line between its ends).") % (figure["name"], len(figure["pts"])))
        return None
    if not _profiles_of(alignment):
        ans = QtWidgets.QMessageBox.question(
            view, _tr("Extrude along alignment"),
            _tr("The alignment has no profile, and the solid follows a profile.\n\n"
            "Create a flat profile at the elevation of the axis here?"),
            QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No, QtWidgets.QMessageBox.Yes)
        if ans != QtWidgets.QMessageBox.Yes:
            return None
        flat_profile(alignment, section)
    dlg = ExtrudeDialog(alignment, section, figure, view)
    # the dialog builds the solid itself; check the result afterwards
    dlg._build = lambda prof: extrude_checked(alignment, section, figure, prof,
                                              dlg.step.value(), dlg.name.text().strip(), dlg)
    if dlg.exec_() != QtWidgets.QDialog.Accepted:
        return None
    return dlg.result_obj
