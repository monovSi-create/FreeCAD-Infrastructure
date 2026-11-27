# -*- coding: utf-8 -*-
# Infrastructure Workbench - Views/SolidDialogs.py
#
# "Create solid": the point tool that makes a solid from a drawn FIGURE.
#
#   Along the alignment   a figure of a cross section, pulled along a profile
#                         (ProfileSolid): range, breaks (gaps), step, plane
#   Across the alignment  a figure of the profile view (s, z), pulled across
#                         the alignment from offset N1 to N2 (AcrossSolid)
#   Loft between sections the figures of several sections joined into one solid
#                         (LoftSolid), following the alignment or direct
#
# The create_* functions are plain code (tests/smoke_extrude.py uses the
# solids directly; the GUI tests call these); they raise ValueError with a
# sentence for the user when something is wrong - nothing fails silently.

import json

import FreeCAD as App

from PySide2 import QtWidgets, QtCore, QtGui
from PySide2.QtCore import Qt

from Views.Widgets import LengthSpin, NumberSpin
from CrossSection import SectionModel as M
from CrossSection import SectionTools as T

MODE_ALONG = "along"
MODE_ACROSS = "across"
MODE_LOFT = "loft"
MODES = [(MODE_ALONG, "Along the alignment (figure of a section)"),
         (MODE_ACROSS, "Across the alignment (figure of the profile view)"),
         (MODE_LOFT, "Loft between sections")]


# -------------------------------------------------------------- the work

def profiles_of(alignment):
    out = []
    for o in alignment.Document.Objects:
        if getattr(getattr(o, "Proxy", None), "PROXY_TYPE", "") == "ProfileFeature" \
                and getattr(o, "ParentAxis", None) is alignment:
            out.append(o)
    return out


def _finish(obj, what):
    """Recompute and check; an empty result is removed and explained."""
    obj.Document.recompute()
    ok = False
    try:
        ok = (not obj.Shape.isNull()) and abs(float(obj.Shape.Volume)) > 1e-9
    except Exception:
        ok = False
    if not ok:
        label = obj.Label
        obj.Document.removeObject(obj.Name)
        raise ValueError("'%s' came out empty (%s)." % (label, what))
    try:
        obj.ViewObject.Visibility = True
    except Exception:
        pass
    return obj


def create_along(alignment, section, figure, profile, step=5.0, orientation="Vertical",
                 gaps=(), limit=None, name=""):
    """A figure of `section` pulled along `profile`. gaps = [(from, to)] and
    limit = (from, to) are ABSOLUTE stations."""
    from InfraProfile import ProfileGeometry as G
    from InfraSolids.SolidFeatures import make_profile_solid
    if figure is None or len(figure["pts"]) < 3:
        raise ValueError("The figure needs at least three points (a closed outline).")
    if profile is None:
        raise ValueError("Choose the profile to extrude along.")
    station = float(section.Station)
    chain = profile.Proxy.chain(profile)
    z_ref = float(G.z_at(chain, station)) if chain else T.axis_elevation(alignment, station)
    outline = M.section_points(figure, z_ref)
    obj = make_profile_solid(profile, outline, name=name or "ProfileSolid", step=step,
                             orientation=orientation)
    if name:
        obj.Label = name
    if gaps:
        obj.Gaps = json.dumps([[float(a), float(b)] for a, b in gaps])
    if limit is not None:
        obj.LimitRange = True
        obj.FromStation, obj.ToStation = float(limit[0]), float(limit[1])
    return _finish(obj, "check the profile covers the alignment and the range / gaps leave something")


def create_across(alignment, figure, n1, n2, step=2.0, name=""):
    """A figure of the profile view pulled across the alignment."""
    from InfraSolids.CrossSolids import make_across_solid
    if figure is None or len(figure["pts"]) < 3:
        raise ValueError("The figure needs at least three points (a closed outline).")
    if abs(float(n2) - float(n1)) < 1e-6:
        raise ValueError("The two offsets are equal: the solid would have no width.")
    obj = make_across_solid(alignment, [(p[0], p[1]) for p in figure["pts"]], n1, n2,
                            name=name or "AcrossSolid", step=step)
    if name:
        obj.Label = name
    return _finish(obj, "the outline may be degenerate")


def create_loft(alignment, pairs, path="Follow alignment", reference="Absolute",
                smooth=False, step=5.0, count=0, name=""):
    """pairs = [(section, figure id)]: at least two."""
    from InfraSolids.CrossSolids import make_loft_solid
    if len(pairs) < 2:
        raise ValueError("Pick at least two sections (and a figure in each) to loft between.")
    if len(set(float(s.Station) for s, _f in pairs)) < 2:
        raise ValueError("The sections are at the same station.")
    obj = make_loft_solid(alignment, pairs, name=name or "LoftSolid", path=path,
                          reference=reference, smooth=smooth, step=step, count=count)
    if name:
        obj.Label = name
    return _finish(obj, "check that every picked figure still exists in its section")


def flat_profile_for(alignment, section=None):
    from Views.SectionDialogs import flat_profile
    if section is None:
        secs = T.sections_of(alignment)
        section = secs[0] if secs else None
    if section is not None:
        return flat_profile(alignment, section)
    from InfraProfile.ProfileFeature import make_profile
    from InfraProfile.ProfileViewProvider import attach_view_provider
    from FreeCAD import Vector
    z = T.axis_elevation(alignment, 0.0)
    obj = make_profile(alignment, name="Profile")
    obj.PVIPoints = [Vector(0.0, z, 0.0), Vector(T.total_length(alignment), z, 0.0)]
    try:
        attach_view_provider(obj)
    except Exception:
        pass
    alignment.Document.recompute()
    return obj


# ---------------------------------------------------------------- dialog

class _GapDialog(QtWidgets.QDialog):
    def __init__(self, lo, hi, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Break in the solid")
        f = QtWidgets.QFormLayout(self)
        self.a = LengthSpin()
        self.b = LengthSpin()
        for w, v in ((self.a, lo), (self.b, lo + (hi - lo) * 0.1)):
            w.setDecimals(2)
            w.setRange(lo - 1e5, hi + 1e5)
            w.setValue(v)
        f.addRow("There is no solid from station:", self.a)
        f.addRow("to station:", self.b)
        bb = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        f.addRow(bb)


class CreateSolidDialog(QtWidgets.QDialog):
    """The dialog of the 'Create solid' tool (non-modal)."""

    created = QtCore.Signal(object)

    def __init__(self, alignment, mode=None, section=None, figure_id=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Create solid")
        self.setMinimumWidth(460)
        self._al = alignment
        self._start = T.start_station(alignment)
        self._total = T.total_length(alignment)
        self.result_obj = None
        root = QtWidgets.QVBoxLayout(self)

        self.mode = QtWidgets.QComboBox()
        for key, text in MODES:
            self.mode.addItem(text, key)
        root.addWidget(self.mode)
        self.stack = QtWidgets.QStackedWidget()
        root.addWidget(self.stack)
        self.stack.addWidget(self._page_along())
        self.stack.addWidget(self._page_across())
        self.stack.addWidget(self._page_loft())
        self.mode.currentIndexChanged.connect(self.stack.setCurrentIndex)

        self.name = QtWidgets.QLineEdit()
        f = QtWidgets.QFormLayout()
        f.addRow("Name:", self.name)
        root.addLayout(f)
        self.hint = QtWidgets.QLabel("")
        self.hint.setWordWrap(True)
        self.hint.setStyleSheet("color: #a33;")
        root.addWidget(self.hint)
        bb = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        root.addWidget(bb)

        if mode:
            i = self.mode.findData(mode)
            if i >= 0:
                self.mode.setCurrentIndex(i)
        if section is not None:
            i = self.sec_combo.findData(section.Name)
            if i >= 0:
                self.sec_combo.setCurrentIndex(i)
            if figure_id is not None:
                j = self.fig_combo.findData(int(figure_id))
                if j >= 0:
                    self.fig_combo.setCurrentIndex(j)
        self._refresh_name()
        self.mode.currentIndexChanged.connect(lambda _=0: self._refresh_name())

    # -- pages ---------------------------------------------------------
    def _page_along(self):
        w = QtWidgets.QWidget()
        f = QtWidgets.QFormLayout(w)
        self._sections = T.sections_of(self._al)
        self.sec_combo = QtWidgets.QComboBox()
        for s in self._sections:
            self.sec_combo.addItem(s.Label, s.Name)
        self.sec_combo.currentIndexChanged.connect(self._fill_figures)
        f.addRow("Section:", self.sec_combo)
        self.fig_combo = QtWidgets.QComboBox()
        f.addRow("Figure:", self.fig_combo)
        self.prof_combo = QtWidgets.QComboBox()
        for p in profiles_of(self._al):
            self.prof_combo.addItem(p.Label, p.Name)
        if self.prof_combo.count() == 0:
            self.prof_combo.addItem("(none: a flat profile will be made)", None)
        f.addRow("Along profile:", self.prof_combo)
        self.orient = QtWidgets.QComboBox()
        self.orient.addItems(["Vertical", "Normal"])
        self.orient.setToolTip("Vertical: the section stays in a vertical plane (road convention).\n"
                               "Normal: perpendicular to the sloped profile.")
        f.addRow("Section plane:", self.orient)
        self.step_a = LengthSpin()
        self.step_a.setRange(0.25, 1000.0)
        self.step_a.setValue(5.0)
        f.addRow("Step:", self.step_a)
        self.limit = QtWidgets.QCheckBox("Limit the range")
        self.lim_a, self.lim_b = LengthSpin(), LengthSpin()
        for w_, v in ((self.lim_a, self._start), (self.lim_b, self._start + self._total)):
            w_.setDecimals(2)
            w_.setRange(self._start - 1e5, self._start + self._total + 1e5)
            w_.setValue(v)
            w_.setEnabled(False)
        self.limit.toggled.connect(lambda on: (self.lim_a.setEnabled(on), self.lim_b.setEnabled(on)))
        f.addRow(self.limit)
        f.addRow("  from station:", self.lim_a)
        f.addRow("  to station:", self.lim_b)
        self.gap_list = QtWidgets.QListWidget()
        self.gap_list.setMaximumHeight(70)
        self.gap_list.setToolTip("Stretches where there is NO solid")
        f.addRow("Breaks (no solid):", self.gap_list)
        row = QtWidgets.QHBoxLayout()
        b1 = QtWidgets.QPushButton("Add break...")
        b1.clicked.connect(self._add_gap)
        b2 = QtWidgets.QPushButton("Remove")
        b2.clicked.connect(lambda: [self.gap_list.takeItem(self.gap_list.row(i)) for i in self.gap_list.selectedItems()])
        row.addWidget(b1)
        row.addWidget(b2)
        f.addRow(row)
        self._fill_figures()
        return w

    def _page_across(self):
        w = QtWidgets.QWidget()
        f = QtWidgets.QFormLayout(w)
        from Views.ProfileFigures import read_figures
        self._space_figs = read_figures(self._al)
        self.afig_combo = QtWidgets.QComboBox()
        for fg in self._space_figs:
            self.afig_combo.addItem("%s  (%s, %d pts)" % (fg["name"], fg["kind"], len(fg["pts"])), fg["id"])
        f.addRow("Figure of the profile view:", self.afig_combo)
        if not self._space_figs:
            f.addRow(QtWidgets.QLabel("Draw a figure in the Profile View first (toolbar: Figures)."))
        self.n1, self.n2 = LengthSpin(), LengthSpin()
        for w_, v in ((self.n1, -5.0), (self.n2, 5.0)):
            w_.setDecimals(3)
            w_.setRange(-1e5, 1e5)
            w_.setValue(v)
        f.addRow("From offset (+ right of the axis):", self.n1)
        f.addRow("To offset:", self.n2)
        self.step_c = LengthSpin()
        self.step_c.setRange(0.05, 100.0)
        self.step_c.setValue(2.0)
        self.step_c.setToolTip("Longest piece of the outline along the station: finer follows a curved alignment better")
        f.addRow("Step along the station:", self.step_c)
        return w

    def _page_loft(self):
        w = QtWidgets.QWidget()
        f = QtWidgets.QVBoxLayout(w)
        f.addWidget(QtWidgets.QLabel("Tick the sections to loft between and pick the figure of each:"))
        self.loft_rows = []
        box = QtWidgets.QWidget()
        g = QtWidgets.QGridLayout(box)
        for i, s in enumerate(self._sections):
            cb = QtWidgets.QCheckBox("%s  (%s)" % (s.Label, _pk(self._al, float(s.Station))))
            combo = QtWidgets.QComboBox()
            for fg in M.parse_content(s.Content):
                combo.addItem("%s  (%s)" % (fg["name"], fg["kind"]), fg["id"])
            cb.setEnabled(combo.count() > 0)
            if combo.count() == 0:
                combo.addItem("(no figures)", None)
            g.addWidget(cb, i, 0)
            g.addWidget(combo, i, 1)
            self.loft_rows.append((s, cb, combo))
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(box)
        scroll.setMaximumHeight(150)
        f.addWidget(scroll)
        form = QtWidgets.QFormLayout()
        self.path = QtWidgets.QComboBox()
        self.path.addItems(["Follow alignment", "Direct"])
        self.path.setToolTip("Follow alignment: the contours are interpolated along the axis.\n"
                             "Direct: the section contours are joined straight.")
        form.addRow("Path:", self.path)
        self.reference = QtWidgets.QComboBox()
        self.reference.addItems(["Absolute", "Profile"])
        self.reference.setToolTip("Absolute: elevations are kept.\nProfile: the figure moves with the profile.")
        form.addRow("Elevations:", self.reference)
        self.smooth = QtWidgets.QCheckBox("Smooth loft (not ruled)")
        form.addRow(self.smooth)
        self.step_l = LengthSpin()
        self.step_l.setRange(0.25, 1000.0)
        self.step_l.setValue(5.0)
        form.addRow("Step:", self.step_l)
        self.count = QtWidgets.QSpinBox()
        self.count.setRange(0, 500)
        self.count.setSpecialValueText("auto")
        self.count.setToolTip("Points of every contour; auto = the most any figure has")
        form.addRow("Points per contour:", self.count)
        f.addLayout(form)
        return w

    # -- helpers ---------------------------------------------------------
    def _fill_figures(self):
        self.fig_combo.clear()
        name = self.sec_combo.currentData()
        sec = App.ActiveDocument.getObject(name) if name else None
        if sec is not None:
            for fg in M.parse_content(sec.Content):
                self.fig_combo.addItem("%s  (%s, %d pts)" % (fg["name"], fg["kind"], len(fg["pts"])), fg["id"])

    def _refresh_name(self):
        key = self.mode.currentData()
        self.name.setText({"along": "Section solid", "across": "Across solid", "loft": "Loft solid"}[key])

    def _add_gap(self):
        dlg = _GapDialog(self._start, self._start + self._total, self)
        if dlg.exec_():
            a, b = sorted((dlg.a.value(), dlg.b.value()))
            if b - a > 1e-6:
                item = QtWidgets.QListWidgetItem("%.2f  -  %.2f" % (a, b))
                item.setData(Qt.UserRole, (a, b))
                self.gap_list.addItem(item)

    def gaps(self):
        return [self.gap_list.item(i).data(Qt.UserRole) for i in range(self.gap_list.count())]

    # -- OK --------------------------------------------------------------
    def build(self):
        """Create the solid for the current page (raises ValueError with a
        sentence for the user)."""
        key = self.mode.currentData()
        name = self.name.text().strip()
        doc = App.ActiveDocument
        if key == MODE_ALONG:
            sec = doc.getObject(self.sec_combo.currentData()) if self.sec_combo.count() else None
            if sec is None:
                raise ValueError("There is no cross section yet: create one in the Section View, draw a figure in it, then come back.")
            fid = self.fig_combo.currentData()
            fig = M.find(M.parse_content(sec.Content), fid) if fid is not None else None
            if fig is None:
                raise ValueError("The section '%s' has no figure to extrude: draw one in the Section View (Edit mode)." % sec.Label)
            prof = doc.getObject(self.prof_combo.currentData()) if self.prof_combo.currentData() else None
            if prof is None:
                if profiles_of(self._al):
                    raise ValueError("Choose a profile.")
                prof = flat_profile_for(self._al, sec)
            lim = (self.lim_a.value(), self.lim_b.value()) if self.limit.isChecked() else None
            return create_along(self._al, sec, fig, prof, self.step_a.value(), self.orient.currentText(),
                                self.gaps(), lim, name)
        if key == MODE_ACROSS:
            fid = self.afig_combo.currentData()
            fig = M.find(self._space_figs, fid) if fid is not None else None
            if fig is None:
                raise ValueError("There is no figure: draw one in the Profile View (toolbar: Figures).")
            return create_across(self._al, fig, self.n1.value(), self.n2.value(), self.step_c.value(), name)
        pairs = []
        for s, cb, combo in self.loft_rows:
            if cb.isChecked() and combo.currentData() is not None:
                pairs.append((s, combo.currentData()))
        return create_loft(self._al, pairs, self.path.currentText(), self.reference.currentText(),
                           self.smooth.isChecked(), self.step_l.value(), self.count.value(), name)

    def _ok(self):
        try:
            obj = self.build()
        except ValueError as e:
            self.hint.setText(str(e))
            return
        except Exception as e:
            self.hint.setText("The solid could not be built: %s" % str(e))
            return
        self.result_obj = obj
        try:
            import FreeCADGui as Gui
            Gui.Selection.clearSelection()
            Gui.Selection.addSelection(obj)
            Gui.SendMsgToActiveView("ViewFit")
        except Exception:
            pass
        self.created.emit(obj)
        self.accept()


def _pk(alignment, local):
    try:
        from InfraAlignment.AlignmentStyle import format_station
        return format_station("PK {pk}+{rest:05.2f}", local + T.start_station(alignment))
    except Exception:
        return "%.2f" % local


_OPEN = []


def open_create_solid(alignment, mode=None, section=None, figure_id=None, parent=None):
    """Show the (non-modal) dialog and return it."""
    if alignment is None:
        return None
    try:
        parent = parent or __import__("FreeCADGui").getMainWindow()
    except Exception:
        pass
    dlg = CreateSolidDialog(alignment, mode, section, figure_id, parent)
    _OPEN.append(dlg)
    dlg.finished.connect(lambda _=0, d=dlg: _OPEN.remove(d) if d in _OPEN else None)
    dlg.show()
    return dlg
