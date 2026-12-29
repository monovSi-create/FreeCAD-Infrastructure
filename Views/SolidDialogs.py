# -*- coding: utf-8 -*-
# Infrastructure Workbench - Views/SolidDialogs.py
#
# "Create body": the workflow that makes solids / shells / surfaces from the
# figures drawn in a cross section. The work itself is in InfraSolids/Body.py.
#
#   Step 1  CreateBodyDialog   pick the section figures and the OFFSET of the
#                              extrusion axis (typed with a sign, + = right, or
#                              clicked in the Section View: a translucent dashed
#                              vertical line follows the mouse). Figures the
#                              axis neither crosses nor touches are reported
#                              and make no object.
#   Step 2  BodyPanel          the body (an assembly, App::Part) exists with its
#                              axis; the Profile View of the axis opens showing
#                              the projected profiles (dashed) and the contours
#                              (vertical lines). The user either confirms a
#                              horizontal extrusion or draws / picks a profile,
#                              chooses the plane of the section (vertical or
#                              normal) and the ranges (each range = its own
#                              object), then presses Create.
#
# Nothing fails silently: every refusal is a sentence in the dialog.

from InfraI18n import tr as _tr
from InfraI18n import combo as _combo
from PySide2 import QtWidgets, QtCore
from PySide2.QtCore import Qt

from Views.Widgets import LengthSpin, DimSpin
from CrossSection import SectionModel as M
from CrossSection import SectionTools as T
from InfraSolids import Body as B

_OPEN = []


# ---------------------------------------------------------------- helpers

def find_view(cls):
    """An open view widget of class `cls` (searched in every open layout)."""
    try:
        from Views.ViewLayoutManager import ViewLayoutManager
        for w in ViewLayoutManager.instance().get_open_layouts().values():
            if isinstance(w, cls):
                return w
            for c in w.findChildren(cls):
                return c
    except Exception:
        pass
    return None


def open_profile_view(axis):
    """Open the Profile View on `axis` and return it (or None)."""
    from Views.ViewLayoutManager import ViewLayoutManager, LAYOUT_PROFILE
    from Views.ViewSyncBus import get_bus
    from Views.ProfileView import ProfileView
    ViewLayoutManager.instance().open_layout(LAYOUT_PROFILE)
    get_bus().set_active_alignment(axis)
    return find_view(ProfileView)


def _main_window():
    try:
        import FreeCADGui
        return FreeCADGui.getMainWindow()
    except Exception:
        return None


def show_in_3d(part, objects):
    """Make the body and its results visible, select the results and fit the
    real 3D view (the ACTIVE view is usually the Profile View here, so the 3D
    view is looked up by type)."""
    try:
        import FreeCADGui as Gui
    except Exception:
        return False
    try:
        for o in [part] + list(objects):
            if o.ViewObject is not None:
                o.ViewObject.Visibility = True
        Gui.Selection.clearSelection()
        for o in objects:
            Gui.Selection.addSelection(o)
        doc = Gui.getDocument(part.Document.Name)
        views = doc.mdiViewsOfType("Gui::View3DInventor")
        if not views:
            return False
        views[0].fitAll()
        return True
    except Exception:
        return False


def _keep(dlg):
    _OPEN.append(dlg)
    dlg.finished.connect(lambda _=0, d=dlg: _OPEN.remove(d) if d in _OPEN else None)
    dlg.show()
    return dlg


# ------------------------------------------------------------------ step 1

class CreateBodyDialog(QtWidgets.QDialog):
    """Figures + offset of the axis."""

    def __init__(self, alignment, section=None, figure_ids=None, section_view=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle(_tr("Create body"))
        self.setMinimumWidth(440)
        self._al = alignment
        self._ids = set(figure_ids or [])
        self._view = section_view
        self._section = section
        root = QtWidgets.QVBoxLayout(self)

        form = QtWidgets.QFormLayout()
        self.combo = _combo()
        for s in T.sections_of(alignment):
            self.combo.addItem(s.Label, s.Name)
        form.addRow(_tr("Section:"), self.combo)
        root.addLayout(form)

        root.addWidget(QtWidgets.QLabel(_tr("Figures to pull along the axis:")))
        self.figs = QtWidgets.QListWidget()
        self.figs.setMinimumHeight(110)
        root.addWidget(self.figs)

        row = QtWidgets.QHBoxLayout()
        row.addWidget(QtWidgets.QLabel(_tr("Offset of the axis (+ right, - left):")))
        self.offset = DimSpin()
        self.offset.setDecimals(3)
        self.offset.setRange(-1e5, 1e5)
        self.offset.setValue(0.0)
        row.addWidget(self.offset, 1)
        self.btn_pick = QtWidgets.QPushButton(_tr("Pick in section"))
        self.btn_pick.setToolTip(_tr("Click the offset in the Section View; a dashed line follows the mouse"))
        row.addWidget(self.btn_pick)
        root.addLayout(row)

        self.hint = QtWidgets.QLabel("")
        self.hint.setWordWrap(True)
        root.addWidget(self.hint)

        bb = QtWidgets.QDialogButtonBox()
        self.btn_next = bb.addButton(_tr("Next: axis and profile"), QtWidgets.QDialogButtonBox.AcceptRole)
        bb.addButton(QtWidgets.QDialogButtonBox.Cancel)
        bb.accepted.connect(self._next)
        bb.rejected.connect(self.reject)
        root.addWidget(bb)

        if section is not None:
            i = self.combo.findData(section.Name)
            if i >= 0:
                self.combo.setCurrentIndex(i)
        self.combo.currentIndexChanged.connect(self._fill)
        self.figs.itemChanged.connect(lambda _i: self._analyze())
        self.offset.valueChanged.connect(lambda _v=0: self._analyze())
        self.btn_pick.clicked.connect(self._pick)
        self._fill()

    # -- data
    def _sec(self):
        name = self.combo.currentData()
        return self._al.Document.getObject(name) if name else None

    def _figures(self):
        s = self._sec()
        return M.parse_content(s.Content) if s is not None else []

    def _fill(self):
        self.figs.blockSignals(True)
        self.figs.clear()
        figs = self._figures()
        preset = self._ids if (self._ids and self._sec() is self._section) else None
        for f in figs:
            it = QtWidgets.QListWidgetItem("%s  [%s]" % (f.get("name") or (_tr("Figure %d") % f["id"]), B.figure_kind(f)))
            it.setData(Qt.UserRole, f["id"])
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if (preset is None or f["id"] in preset) else Qt.Unchecked)
            self.figs.addItem(it)
        self.figs.blockSignals(False)
        self._analyze()

    def chosen(self):
        return [self.figs.item(i).data(Qt.UserRole) for i in range(self.figs.count())
                if self.figs.item(i).checkState() == Qt.Checked]

    def _analyze(self):
        figs = [f for f in self._figures() if f["id"] in set(self.chosen())]
        off = float(self.offset.value())
        if self._view is not None:
            self._view.show_offset_line(off)
        if not figs:
            self.hint.setText(_tr("<span style='color:#a33'>Tick at least one figure.</span>"))
            self.btn_next.setEnabled(False)
            return
        lines, ok = [], 0
        for r in B.analyze(figs, off):
            if r["ok"]:
                ok += 1
                lines.append("&#10003; %s: %s" % (r["name"], r["kind"].lower()))
            else:
                lines.append(_tr("<span style='color:#a33'>&#9888; %s: no object - %s</span>") % (r["name"], r["reason"]))
        self.hint.setText("<br>".join(lines))
        self.btn_next.setEnabled(ok > 0)

    # -- picking the offset in the section view
    def _pick(self):
        if self._view is None:
            from Views.SectionView import SectionView
            self._view = find_view(SectionView)
        if self._view is None:
            self.hint.setText(_tr("<span style='color:#a33'>Open the Section View to pick the offset "
                              "with the mouse, or type it.</span>"))
            return
        sec = self._sec()
        if sec is not None:
            try:
                self._view._set_section(sec, keep_mode=True)
            except Exception:
                pass
        self.hide()
        self._view.pick_offset(self._picked)

    def _picked(self, n):
        self.show()
        self.raise_()
        if n is not None:
            self.offset.setValue(round(float(n), 3))
        self._analyze()

    # -- go on
    def done(self, code):
        if self._view is not None:
            try:
                self._view.show_offset_line(None)
            except Exception:
                pass
        super().done(code)

    def _next(self):
        sec = self._sec()
        try:
            part, _report = B.begin_body(self._al, sec, self.chosen(), float(self.offset.value()))
        except ValueError as e:
            self.hint.setText("<span style='color:#a33'>%s</span>" % str(e).replace("\n", "<br>"))
            return
        axis_off = float(self.offset.value())
        self.accept()
        open_body_panel(part, axis_off)


# ------------------------------------------------------------------ step 2

class _RangeDialog(QtWidgets.QDialog):
    def __init__(self, lo, hi, parent=None):
        super().__init__(parent)
        self.setWindowTitle(_tr("Range of the object"))
        f = QtWidgets.QFormLayout(self)
        self.a = LengthSpin()
        self.b = LengthSpin()
        for w, v in ((self.a, lo), (self.b, hi)):
            w.setDecimals(2)
            w.setRange(lo - 1e5, hi + 1e5)
            w.setValue(v)
        f.addRow(_tr("From station:"), self.a)
        f.addRow(_tr("To station:"), self.b)
        bb = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        f.addRow(bb)


class BodyPanel(QtWidgets.QDialog):
    """Profile, plane, ranges and the Create button of one body (non-modal)."""

    def __init__(self, part, offset, parent=None):
        super().__init__(parent)
        self._part = part
        self._doc = part.Document
        info = B.body_info(part)
        self._axis = self._doc.getObject(info["axis"])
        self._ranges = []
        self.setWindowTitle(_tr("Body: %s") % part.Label)
        self.setMinimumWidth(460)
        root = QtWidgets.QVBoxLayout(self)

        self.info = QtWidgets.QLabel("")
        self.info.setWordWrap(True)
        root.addWidget(self.info)

        form = QtWidgets.QFormLayout()
        self.profile = _combo()
        form.addRow(_tr("Profile of the extrusion:"), self.profile)
        self.parallel = QtWidgets.QCheckBox(_tr("Parallel profiles (a copy for every figure, "
                                            "moved vertically to touch it)"))
        self.parallel.setChecked(True)
        form.addRow(self.parallel)
        self.orient = _combo()
        self.orient.addItem("Always vertical", "Vertical")
        self.orient.addItem("Normal to the profile", "Normal")
        form.addRow(_tr("Section plane:"), self.orient)
        self.step = LengthSpin()
        self.step.setDecimals(2)
        self.step.setRange(0.25, 1e4)
        self.step.setValue(5.0)
        form.addRow(_tr("Step along the axis:"), self.step)
        root.addLayout(form)

        rb = QtWidgets.QGroupBox(_tr("Where the objects are made"))
        rl = QtWidgets.QVBoxLayout(rb)
        self.rlist = QtWidgets.QListWidget()
        self.rlist.setMaximumHeight(70)
        rl.addWidget(self.rlist)
        rr = QtWidgets.QHBoxLayout()
        self.btn_radd = QtWidgets.QPushButton(_tr("Add range..."))
        self.btn_rdel = QtWidgets.QPushButton(_tr("Remove"))
        rr.addWidget(self.btn_radd)
        rr.addWidget(self.btn_rdel)
        rr.addStretch(1)
        rl.addLayout(rr)
        rl.addWidget(QtWidgets.QLabel(_tr("No range = the whole axis. Every range gives its own object.")))
        root.addWidget(rb)

        self.hint = QtWidgets.QLabel("")
        self.hint.setWordWrap(True)
        root.addWidget(self.hint)

        row = QtWidgets.QHBoxLayout()
        self.btn_view = QtWidgets.QPushButton(_tr("Open profile view"))
        self.btn_refresh = QtWidgets.QPushButton(_tr("Refresh profiles"))
        self.btn_create = QtWidgets.QPushButton(_tr("Create"))
        self.btn_create.setDefault(True)
        self.btn_iso = QtWidgets.QPushButton(_tr("Open body"))
        self.btn_iso.setToolTip(_tr("Work inside the body: everything else is hidden"))
        for b in (self.btn_view, self.btn_refresh, self.btn_iso, self.btn_create):
            row.addWidget(b)
        root.addLayout(row)

        self.btn_view.clicked.connect(self.show_profile_view)
        self.btn_refresh.clicked.connect(self.refresh)
        self.btn_create.clicked.connect(self.create)
        self.btn_iso.clicked.connect(self._toggle_isolation)
        self.btn_radd.clicked.connect(self._add_range)
        self.btn_rdel.clicked.connect(self._del_range)
        self.refresh()
        self._skipped_note(B.body_info(part).get("skipped", []))
        self._sub = None
        if B.opened_body(self._doc) is self._part:
            self.btn_iso.setText(_tr("Close body"))
        try:
            from Views.ViewSyncBus import get_bus
            get_bus().subscribe("profile_changed", self._on_profile_changed, subscriber=self)
        except Exception:
            pass

    # -- data
    def _on_profile_changed(self, _event=None):
        """Called from inside property changes / recomputes: never touch the
        document here (moving objects into the Part at that moment corrupts the
        heap); only refresh the combo once control is back in the event loop."""
        if getattr(self, "_busy", False) or getattr(self, "_refill_pending", False):
            return
        self._refill_pending = True
        QtCore.QTimer.singleShot(0, self._deferred_refill)

    def _deferred_refill(self):
        self._refill_pending = False
        if not getattr(self, "_busy", False):
            try:
                self._refill_profiles()
            except Exception:
                pass

    def _profiles(self):
        return [o for o in self._part.Group if B._proxy_type(o) == "ProfileFeature"
                and getattr(o, "ParentAxis", None) is self._axis and o.Name not in
                B.body_info(self._part).get("auto_profiles", [])]

    def _refill_profiles(self):
        cur = self.profile.currentData()
        self.profile.blockSignals(True)
        self.profile.clear()
        self.profile.addItem("Horizontal (default)", "")
        for p in self._profiles():
            self.profile.addItem(p.Label, p.Name)
        i = self.profile.findData(cur)
        self.profile.setCurrentIndex(max(0, i))
        self.profile.blockSignals(False)

    def refresh(self):
        B.adopt(self._part)
        info = B.body_info(self._part)
        self.info.setText(_tr("Axis: <b>%s</b> (offset %+.3f). Figures: %d.") % (
            self._axis.Label if self._axis is not None else "?", info.get("offset", 0.0),
            len(info.get("figures", []))))
        self._refill_profiles()

    def _skipped_note(self, skipped):
        if not skipped:
            self.hint.setText("")
            return
        self.hint.setText(_tr("<span style='color:#a33'>No object for: %s</span>") % "; ".join(
            "%s (%s)" % (s["name"], s["reason"]) for s in skipped))

    # -- views
    def show_profile_view(self):
        pv = open_profile_view(self._axis)
        if pv is not None:
            pv.set_body_overlay(B.overlay_data(self._part))
        else:
            self.hint.setText(_tr("<span style='color:#a33'>Could not open the Profile View.</span>"))

    def closeEvent(self, event):
        self._clear_overlay()
        try:
            from Views.ViewSyncBus import get_bus
            get_bus().unsubscribe_all(self)
        except Exception:
            pass
        super().closeEvent(event)

    def _clear_overlay(self):
        try:
            from Views.ProfileView import ProfileView
            pv = find_view(ProfileView)
            if pv is not None:
                pv.set_body_overlay(None)
        except Exception:
            pass

    # -- ranges
    def _lengths(self):
        lo = float(self._axis.StartStation)
        return lo, lo + float(self._axis.TotalLength)

    def _add_range(self):
        lo, hi = self._lengths()
        dlg = _RangeDialog(lo, hi, self)
        if dlg.exec_():
            a, b = float(dlg.a.value()), float(dlg.b.value())
            if b - a < 0.01:
                self.hint.setText(_tr("<span style='color:#a33'>The range is empty.</span>"))
                return
            self._ranges.append((min(a, b), max(a, b)))
            self._show_ranges()

    def _del_range(self):
        r = self.rlist.currentRow()
        if 0 <= r < len(self._ranges):
            self._ranges.pop(r)
            self._show_ranges()

    def _show_ranges(self):
        self.rlist.clear()
        for a, b in self._ranges:
            self.rlist.addItem("%s  ...  %s" % (_pk(self._axis, a), _pk(self._axis, b)))

    # -- the work
    def create(self):
        name = self.profile.currentData()
        prof = self._doc.getObject(name) if name else None
        self._busy = True
        try:
            res = B.build_body(self._part, profile=prof, parallel=self.parallel.isChecked(),
                               ranges=self._ranges or None,
                               orientation=self.orient.currentData(),
                               step=float(self.step.value()))
        except ValueError as e:
            self.hint.setText("<span style='color:#a33'>%s</span>" % str(e))
            return
        finally:
            self._busy = False
        made = res["objects"]
        text = _tr("Made %d object(s): %s.") % (len(made), ", ".join("%s [%s]" % (o.Label, o.BodyKind) for o in made)) \
            if made else _tr("Nothing was made.")
        if res["skipped"]:
            text += _tr("<br><span style='color:#a33'>No object for: %s</span>") % "; ".join(
                "%s (%s)" % (s["name"], s["reason"]) for s in res["skipped"])
        self.hint.setText(text)
        self._refill_profiles()
        if made and not show_in_3d(self._part, made):
            self.hint.setText(self.hint.text() + _tr("<br>Open a 3D view (Alt+4) to see the result."))

    def _toggle_isolation(self):
        if B.opened_body(self._doc) is self._part:
            B.close_body(self._doc)
            self.btn_iso.setText(_tr("Open body"))
        else:
            B.open_body(self._part)
            self.btn_iso.setText(_tr("Close body"))


def _pk(alignment, absolute):
    try:
        from InfraAlignment.AlignmentStyle import format_station
        return format_station("PK {pk}+{rest:05.2f}", absolute)
    except Exception:
        return "%.2f" % absolute


def open_body_panel(part, offset=0.0, parent=None):
    """Show the panel of an existing body and the Profile View of its axis."""
    dlg = BodyPanel(part, offset, parent or _main_window())
    _keep(dlg)
    dlg.show_profile_view()
    return dlg


def open_create_body(alignment, section=None, figure_ids=None, section_view=None, parent=None):
    """Step 1 of the workflow (non-modal)."""
    if alignment is None:
        return None
    if not T.sections_of(alignment):
        QtWidgets.QMessageBox.information(
            parent or _main_window(), _tr("Create body"),
            _tr("The alignment has no cross section. Create one and draw figures in it first."))
        return None
    return _keep(CreateBodyDialog(alignment, section, figure_ids, section_view,
                                  parent or _main_window()))
