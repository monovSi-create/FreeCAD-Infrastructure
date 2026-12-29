# -*- coding: utf-8 -*-
# Infrastructure Workbench - Views/AlignmentTools.py
#
# Dialogs of the two derived-alignment tools:
#   OffsetDialog  - copy an alignment with an offset ("Create offset alignment")
#   DetachDialog  - freeze parts of a derived alignment ("Detach from parent")
#
# Both choose the stations the same way (StationScopeWidget):
#   whole alignment | from a station to the end | from the start to a station
#   | between stations (any number of ranges, e.g. 124.569-352.075; 478-490.09)
# Stations can be typed or picked on the alignment in the Plan View
# (PlanView.pick_station). They are ABSOLUTE stations (StartStation included).
#
# The dialogs are modeless so that the plan stays usable for picking.

from InfraI18n import tr as _tr
from InfraI18n import combo as _combo
import FreeCAD as App

from PySide2 import QtWidgets, QtCore
from PySide2.QtCore import Qt
from Views.Widgets import NumberSpin, LengthSpin, DimSpin

MODE_WHOLE = "whole"
MODE_AFTER = "after"
MODE_BEFORE = "before"
MODE_RANGES = "ranges"


def _station_range(alignment):
    start = float(getattr(alignment, "StartStation", 0.0))
    return start, start + float(alignment.TotalLength)


def _label(alignment, s):
    try:
        from CoordinateManager.CoordinateManager import CoordinateManager
        cm = CoordinateManager(alignment)
        return cm.station_label(s - cm.start_station())
    except Exception:
        return ""


class StationScopeWidget(QtWidgets.QGroupBox):
    """Where along the alignment the action applies."""

    def __init__(self, source, plan_view, title, whole_text, parent=None):
        super().__init__(title, parent)
        self._source = source
        self._plan = plan_view
        self._lo, self._hi = _station_range(source)

        lay = QtWidgets.QVBoxLayout(self)
        self._radios = {}
        for mode, text in ((MODE_WHOLE, whole_text),
                           (MODE_AFTER, _tr("From a station to the end")),
                           (MODE_BEFORE, _tr("From the start to a station")),
                           (MODE_RANGES, _tr("Between stations (one or more ranges)"))):
            rb = QtWidgets.QRadioButton(text)
            lay.addWidget(rb)
            self._radios[mode] = rb

        # single station
        row = QtWidgets.QHBoxLayout()
        row.addWidget(QtWidgets.QLabel(_tr("Station, m:")))
        self._station = self._make_spin(self._lo)
        row.addWidget(self._station)
        self._station_lbl = QtWidgets.QLabel("")
        self._station.valueChanged.connect(self._refresh_label)
        row.addWidget(self._station_lbl, 1)
        self._pick_btn = QtWidgets.QPushButton(_tr("Pick on plan"))
        self._pick_btn.clicked.connect(self._pick_single)
        row.addWidget(self._pick_btn)
        lay.addLayout(row)

        # ranges table
        self._table = QtWidgets.QTableWidget(0, 2)
        self._table.setHorizontalHeaderLabels([_tr("From, m"), _tr("To, m")])
        self._table.horizontalHeader().setStretchLastSection(True)
        self._table.setMinimumHeight(110)
        lay.addWidget(self._table)
        btns = QtWidgets.QHBoxLayout()
        self._btn_add = QtWidgets.QPushButton(_tr("Add range"))
        self._btn_add.clicked.connect(lambda: self.add_range(self._lo, self._hi))
        self._btn_del = QtWidgets.QPushButton(_tr("Remove"))
        self._btn_del.clicked.connect(self._remove_row)
        self._btn_pick_range = QtWidgets.QPushButton(_tr("Pick range on plan"))
        self._btn_pick_range.clicked.connect(self._pick_range)
        for b in (self._btn_add, self._btn_del, self._btn_pick_range):
            btns.addWidget(b)
        lay.addLayout(btns)

        if plan_view is None:
            self._pick_btn.setEnabled(False)
            self._btn_pick_range.setEnabled(False)
        self._refresh_label()
        for rb in self._radios.values():
            rb.toggled.connect(self._update_enabled)
        self._radios[MODE_WHOLE].setChecked(True)
        self._update_enabled()

    # -- helpers -----------------------------------------------------------

    def _make_spin(self, value):
        sp = LengthSpin()
        sp.setDecimals(3)
        sp.setRange(self._lo, self._hi)
        sp.setValue(min(max(value, self._lo), self._hi))
        return sp

    def mode(self):
        for mode, rb in self._radios.items():
            if rb.isChecked():
                return mode
        return MODE_WHOLE

    def _update_enabled(self, *_):
        mode = self.mode()
        single = mode in (MODE_AFTER, MODE_BEFORE)
        ranges = mode == MODE_RANGES
        self._station.setEnabled(single)
        self._pick_btn.setEnabled(single and self._plan is not None)
        self._table.setEnabled(ranges)
        self._btn_add.setEnabled(ranges)
        self._btn_del.setEnabled(ranges)
        self._btn_pick_range.setEnabled(ranges and self._plan is not None)
        if ranges and self._table.rowCount() == 0:
            self.add_range(self._lo, self._hi)

    def _refresh_label(self, *_):
        self._station_lbl.setText(_label(self._source, self._station.value()))

    # -- ranges ------------------------------------------------------------

    def add_range(self, a, b):
        row = self._table.rowCount()
        self._table.insertRow(row)
        for col, v in enumerate((a, b)):
            sp = self._make_spin(v)
            self._table.setCellWidget(row, col, sp)

    def _remove_row(self):
        row = self._table.currentRow()
        if row >= 0:
            self._table.removeRow(row)

    def ranges(self):
        out = []
        for row in range(self._table.rowCount()):
            a = self._table.cellWidget(row, 0).value()
            b = self._table.cellWidget(row, 1).value()
            if abs(a - b) > 1e-6:
                out.append((min(a, b), max(a, b)))
        return out

    def station(self):
        return self._station.value()

    # -- picking on the plan -------------------------------------------------

    def _with_dialog_hidden(self, func):
        dlg = self.window()
        dlg.hide()

        def done(value, _dlg=dlg):
            _dlg.show()
            _dlg.raise_()
            func(value)
        return done

    def _pick_single(self):
        def got(value):
            if value is not None:
                self._station.setValue(value)
        self._plan.pick_station(self._source, self._with_dialog_hidden(got),
                                _tr("Pick the station"))

    def _pick_range(self):
        def first(a):
            if a is None:
                return

            def second(b):
                if b is not None:
                    self.add_range(min(a, b), max(a, b))
            self._plan.pick_station(self._source,
                                    self._with_dialog_hidden(second),
                                    _tr("Pick the END of the range"))
        self._plan.pick_station(self._source, self._with_dialog_hidden_chain(first),
                                _tr("Pick the START of the range"))

    def _with_dialog_hidden_chain(self, func):
        """Like _with_dialog_hidden but keeps the dialog hidden for the second
        pick when the first one succeeded."""
        dlg = self.window()
        dlg.hide()

        def done(value, _dlg=dlg):
            if value is None:
                _dlg.show()
                _dlg.raise_()
                return
            func(value)
        return done


# -------------------------------------------------------------------------
#  Offset dialog
# -------------------------------------------------------------------------

class OffsetDialog(QtWidgets.QDialog):
    """Create an alignment derived from `source` with an offset."""

    def __init__(self, source, plan_view=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle(_tr("Create offset alignment"))
        self.setWindowFlag(Qt.WindowStaysOnTopHint, True)
        self._source = source
        self.created = None

        lay = QtWidgets.QVBoxLayout(self)
        lay.addWidget(QtWidgets.QLabel(_tr("Source alignment: <b>%s</b>") % source.Label))

        form = QtWidgets.QFormLayout()
        self._side = _combo()
        self._side.addItems(["Right of the direction of travel",
                             "Left of the direction of travel"])
        form.addRow(_tr("Side"), self._side)
        self._dist = DimSpin()
        self._dist.setRange(0.0, 100000.0)
        self._dist.setDecimals(3)
        self._dist.setValue(5.0)
        self._dist.setSuffix(_tr(" m"))
        form.addRow(_tr("Offset"), self._dist)
        lay.addLayout(form)

        self._scope = StationScopeWidget(
            source, plan_view, _tr("Where the offset applies"),
            _tr("Whole alignment"))
        lay.addWidget(self._scope)

        note = QtWidgets.QLabel(
            _tr("Where the offset starts or stops the axis jumps sideways at 90 "
            "degrees to the parent (a cut). The new alignment follows its "
            "parent until it is detached."))
        note.setWordWrap(True)
        note.setStyleSheet("color: #666; font-size: 11px;")
        lay.addWidget(note)

        box = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        box.accepted.connect(self._accept)
        box.rejected.connect(self.reject)
        lay.addWidget(box)
        self.setAttribute(Qt.WA_DeleteOnClose, False)

    def offset(self):
        d = self._dist.value()
        return d if self._side.currentIndex() == 0 else -d

    def _accept(self):
        mode = self._scope.mode()
        if mode == MODE_RANGES and not self._scope.ranges():
            QtWidgets.QMessageBox.warning(self, _tr("Offset"), _tr("Add at least one range."))
            return
        if abs(self.offset()) < 1e-9:
            QtWidgets.QMessageBox.warning(self, _tr("Offset"), _tr("The offset is zero."))
            return
        try:
            from InfraAlignment.DerivedAlignment import make_offset_alignment
            self.created = make_offset_alignment(
                self._source, mode, self.offset(),
                s1=self._scope.station(), ranges=self._scope.ranges())
            from Views.ViewSyncBus import get_bus
            get_bus().notify_alignment_changed(self.created)
        except Exception as e:
            App.Console.PrintError("[OffsetDialog] %s\n" % str(e))
            QtWidgets.QMessageBox.critical(self, _tr("Offset"), str(e))
            return
        self.accept()


# -------------------------------------------------------------------------
#  Detach dialog
# -------------------------------------------------------------------------

class DetachDialog(QtWidgets.QDialog):
    """Detach parts of a derived alignment from its parent."""

    def __init__(self, alignment, plan_view=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle(_tr("Detach from parent"))
        self.setWindowFlag(Qt.WindowStaysOnTopHint, True)
        self._obj = alignment
        source = alignment.SourceAlignment

        lay = QtWidgets.QVBoxLayout(self)
        lay.addWidget(QtWidgets.QLabel(
            _tr("Alignment <b>%s</b> follows <b>%s</b>.") % (alignment.Label, source.Label)))

        # stations are those of the parent (what is drawn on the plan)
        self._scope = StationScopeWidget(
            source, plan_view, _tr("Part to detach"),
            _tr("Whole alignment (becomes independent)"))
        lay.addWidget(self._scope)

        note = QtWidgets.QLabel(
            _tr("A detached part keeps its present shape when the parent is "
            "edited; the rest still follows the parent and is joined to the "
            "frozen part by straight links. Detaching the whole alignment "
            "turns it into an ordinary alignment whose points you can edit."))
        note.setWordWrap(True)
        note.setStyleSheet("color: #666; font-size: 11px;")
        lay.addWidget(note)

        box = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        box.accepted.connect(self._accept)
        box.rejected.connect(self.reject)
        lay.addWidget(box)

    def _accept(self):
        mode = self._scope.mode()
        if mode == MODE_RANGES and not self._scope.ranges():
            QtWidgets.QMessageBox.warning(self, _tr("Detach"), _tr("Add at least one range."))
            return
        try:
            from InfraAlignment.DerivedAlignment import detach
            detach(self._obj, mode, s1=self._scope.station(),
                   ranges=self._scope.ranges())
            from Views.ViewSyncBus import get_bus
            get_bus().notify_alignment_changed(self._obj)
        except Exception as e:
            App.Console.PrintError("[DetachDialog] %s\n" % str(e))
            QtWidgets.QMessageBox.critical(self, _tr("Detach"), str(e))
            return
        self.accept()


# -------------------------------------------------------------------------
#  Start / direction dialog
# -------------------------------------------------------------------------

class StartDialog(QtWidgets.QDialog):
    """Start station, start point and stationing direction of an alignment."""

    def __init__(self, alignment, plan_view=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle(_tr("Alignment start and direction"))
        self.setWindowFlag(Qt.WindowStaysOnTopHint, True)
        self._obj = alignment
        self._plan = plan_view

        lay = QtWidgets.QVBoxLayout(self)
        lay.addWidget(QtWidgets.QLabel(_tr("Alignment: <b>%s</b>") % alignment.Label))
        form = QtWidgets.QFormLayout()

        self._station = LengthSpin()
        self._station.setRange(-1e9, 1e9)
        self._station.setDecimals(3)
        self._station.setValue(float(alignment.StartStation))
        self._station_lbl = QtWidgets.QLabel("")
        self._station.valueChanged.connect(self._refresh)
        form.addRow(_tr("Start station, m"), self._station)
        form.addRow("", self._station_lbl)

        p0 = alignment.Points[0] if len(alignment.Points) else None
        self._x = LengthSpin()
        self._y = LengthSpin()
        for sp, v in ((self._x, p0.x if p0 else 0.0), (self._y, p0.y if p0 else 0.0)):
            sp.setRange(-1e9, 1e9)
            sp.setDecimals(3)
            sp.setValue(v)
        form.addRow(_tr("Start point X"), self._x)
        form.addRow(_tr("Start point Y"), self._y)
        lay.addLayout(form)

        pick_row = QtWidgets.QHBoxLayout()
        b1 = QtWidgets.QPushButton(_tr("Pick start point on plan"))
        b1.setToolTip(_tr("Click where the alignment should start (moves the first point)"))
        b1.clicked.connect(self._pick_start_point)
        b2 = QtWidgets.QPushButton(_tr("Pick zero station on alignment"))
        b2.setToolTip(_tr("Click a point of the alignment: it becomes station 0, "
                      "everything before it is negative"))
        b2.clicked.connect(self._pick_zero)
        for b in (b1, b2):
            b.setEnabled(plan_view is not None)
            pick_row.addWidget(b)
        lay.addLayout(pick_row)

        self._reverse = QtWidgets.QPushButton(_tr("Reverse stationing direction"))
        self._reverse.setToolTip(
            _tr("The last point becomes the first. Sections and profile points "
            "are mirrored along with it."))
        self._reverse.clicked.connect(self._do_reverse)
        lay.addWidget(self._reverse)

        note = QtWidgets.QLabel(
            _tr("Stations before zero are negative (PK -0+50.00). Extending the "
            "alignment at its start keeps every existing station."))
        note.setWordWrap(True)
        note.setStyleSheet("color: #666; font-size: 11px;")
        lay.addWidget(note)

        box = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        box.accepted.connect(self._accept)
        box.rejected.connect(self.reject)
        lay.addWidget(box)
        self._refresh()

    def _refresh(self, *_):
        from InfraAlignment.AlignmentStyle import format_station
        self._station_lbl.setText(format_station(
            "PK {pk}+{rest:05.2f}", self._station.value()))

    def _notify(self):
        from Views.ViewSyncBus import get_bus
        get_bus().notify_alignment_changed(self._obj)

    def _hidden_pick(self, func):
        self.hide()

        def done(value):
            self.show()
            self.raise_()
            if value is not None:
                func(value)
        return done

    def _pick_start_point(self):
        def got(xy):
            self._x.setValue(xy[0])
            self._y.setValue(xy[1])
        self._plan.pick_point(self._hidden_pick(got), _tr("Pick the start point"))

    def _pick_zero(self):
        def got(station):
            # the picked point gets station 0: StartStation = -(local s)
            self._station.setValue(float(self._obj.StartStation) - station)
        self._plan.pick_station(self._obj, self._hidden_pick(got),
                                _tr("Pick the point that becomes station 0"))

    def _do_reverse(self):
        try:
            from InfraAlignment.AlignmentTransform import reverse_alignment
            reverse_alignment(self._obj)
            self._notify()
        except Exception as e:
            QtWidgets.QMessageBox.warning(self, _tr("Reverse"), str(e))
            return
        p0 = self._obj.Points[0]
        self._x.setValue(p0.x)
        self._y.setValue(p0.y)

    def _accept(self):
        try:
            from InfraAlignment.AlignmentTransform import set_start
            p0 = self._obj.Points[0] if len(self._obj.Points) else None
            moved = (p0 is not None and (abs(p0.x - self._x.value()) > 1e-9
                                         or abs(p0.y - self._y.value()) > 1e-9))
            set_start(self._obj, self._station.value(),
                      (self._x.value(), self._y.value()) if moved else None)
            self._notify()
        except Exception as e:
            App.Console.PrintError("[StartDialog] %s\n" % str(e))
            QtWidgets.QMessageBox.critical(self, _tr("Start"), str(e))
            return
        self.accept()
