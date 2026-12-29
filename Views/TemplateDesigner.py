# -*- coding: utf-8 -*-
# Infrastructure Workbench - Views/TemplateDesigner.py
#
# The SECTION TEMPLATE DESIGNER (stage B): a window where a parametric cross
# section is drawn from primitives with dependencies and checked for its
# behaviour. It edits the assembly JSON of a SectionTemplate object
# (InfraSolids/SectionTemplate.py); all the editing logic is the pure module
# InfraSolids/TemplateEdit.py, this file is only the window.
#
# Layout: mode tabs Build / Check on top (Tab on the canvas switches them),
# a toolbar, then three columns:
#   left    Parameters (name, value, min, max, description) and either the
#           Situation (s, grade, z the preview is evaluated at; Build) or the
#           Cases of the behaviour check (Check)
#   centre  the canvas: x = n (+ right of the axis), y = dz above the
#           profile point; grid, rulers and the axis come from
#           SectionGraphicsView
#   right   the rule tree, the editor of the selected rule, the problems
#
# Build mode tools:
#   Select   click a point = select it, click it AGAIN and drag = move it (the
#            numbers of its rule change; fields that are expressions are
#            dependencies and stay - the status line says which); click a
#            shape = select it
#   Point    click on empty space = a new point; it HANGS ON the selected
#            point (dn / dz from it) or is absolute when nothing is selected;
#            the new point becomes the selection, so clicks make a chain;
#            Shift = horizontal / vertical from the anchor; Esc = no anchor
#   Solid / Shell / Surface   click points in order (empty space makes a new
#            point); a click on the first point closes a Solid / Shell,
#            Enter or the right button finishes; Esc cancels
# Del deletes the selected rule (asks when other rules use it), Ctrl+Z /
# Ctrl+Y undo / redo, Ctrl+S saves to the template object.
#
# Check mode: every case (situation + parameter overrides) is evaluated and
# drawn over the others; the selected case is bold, failing cases are red and
# their problems are listed.

from InfraI18n import tr as _tr
from InfraI18n import combo as _combo
import json
import math

import FreeCAD as App

from PySide2 import QtWidgets, QtCore, QtGui
from PySide2.QtCore import Qt, QPointF
from PySide2.QtGui import QPen, QBrush, QColor, QFont

from InfraSolids import Assembly as AS
from InfraSolids import TemplateEdit as TE
from Views.SectionView import SectionGraphicsView
from Views.Widgets import NumberSpin

TOOL_SELECT = "select"
TOOL_POINT = "point"
TOOL_SOLID = "shape"
TOOL_SHELL = "shell"
TOOL_SURFACE = "surface"
SHAPE_TOOLS = {TOOL_SOLID: "Solid", TOOL_SHELL: "Shell", TOOL_SURFACE: "Surface"}

MODE_BUILD = "build"
MODE_CHECK = "check"

_PX = 9.0            # hit tolerance, pixels
_GRID = 0.01         # clicked coordinates are rounded to 1 cm
_DRAG_PX = 3

COLOR_POINT = QColor(30, 100, 210)
COLOR_POINT_LOOP = QColor(120, 140, 170)
COLOR_POINT_SEL = QColor(220, 40, 40)
COLOR_ANCHOR = QColor(255, 150, 0)
COLOR_LINK = QColor(120, 120, 120)
COLOR_SURFACE = QColor(40, 150, 60)
COLOR_PICK = QColor(230, 120, 0)
COLOR_FAIL = QColor(220, 30, 30)
CASE_COLORS = [QColor(30, 100, 210), QColor(40, 150, 60), QColor(150, 60, 170),
               QColor(200, 130, 0), QColor(0, 150, 160), QColor(120, 90, 40)]

_open = {}     # (doc name, object name) -> designer


def _fill_color(fill, alpha=90):
    """A stable light colour for a fill (material) name."""
    if not fill:
        return QColor(150, 150, 150, alpha)
    h = 0
    for ch in str(fill):
        h = (h * 31 + ord(ch)) & 0xffffff
    c = QColor.fromHsv(h % 360, 110, 200)
    c.setAlpha(alpha)
    return c


def _round(v, step=_GRID):
    return round(round(v / step) * step, 6)


def _fmt(v):
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return ("%d" % v) if float(v).is_integer() else ("%g" % v)
    return "" if v is None else str(v)


def _parse(text):
    """Text of a field -> number when it is one (',' accepted as the decimal
    mark), else the expression text; None when empty."""
    t = (text or "").strip()
    if not t:
        return None
    tn = t.replace(",", ".")
    return float(tn) if TE.is_number(tn) else t


# -------------------------------------------------------------------------
#  Canvas
# -------------------------------------------------------------------------

class _Input:
    """Adapter: SectionGraphicsView sends mouse / keys to `_edit()`."""

    def __init__(self, designer):
        self.d = designer

    def active(self):
        return True

    def handle_press(self, event, x, y):
        return self.d._on_press(event, x, y)

    def handle_move(self, event, x, y):
        self.d._on_move(event, x, y)

    def handle_release(self, event, x, y):
        return self.d._on_release(event, x, y)

    def handle_key(self, event):
        return self.d._on_key(event)


class TemplateCanvas(SectionGraphicsView):
    mm_template = False         # the node designer: dz is a dimension too

    def _factors(self):
        k_n, k_z = super()._factors()
        return k_n, k_n if self.mm_template else k_z

    def _units(self):
        u_n, u_z = super()._units()
        return u_n, u_n if self.mm_template else u_z

    def __init__(self, scene, designer):
        super().__init__(scene, designer)
        self._designer = designer
        self._input = _Input(designer)
        self.show_offset_labels = True
        self.show_elevation_labels = True

    def _edit(self):
        return self._input

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MiddleButton:
            self._designer.fit()
            event.accept()
            return
        QtWidgets.QGraphicsView.mouseDoubleClickEvent(self, event)

    def focusInEvent(self, event):
        QtWidgets.QGraphicsView.focusInEvent(self, event)

    def _wheel_zoom(self, factor):
        self.scale(factor, factor)

    def event(self, ev):
        # Tab switches Build / Check instead of moving the focus
        if ev.type() == QtCore.QEvent.KeyPress and ev.key() == Qt.Key_Tab:
            self._designer.toggle_mode()
            return True
        return super().event(ev)


class _Scene(QtWidgets.QGraphicsScene):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._vexag = 1.0
        self.setSceneRect(-1e5, -1e5, 2e5, 2e5)


# -------------------------------------------------------------------------
#  The designer window
# -------------------------------------------------------------------------

class TemplateDesigner(QtWidgets.QWidget):
    def __init__(self, template, parent=None):
        super().__init__(parent)
        from Views.Widgets import guard_delete_keys
        guard_delete_keys(self)
        from InfraSolids import SectionTemplate as ST
        self.template = template
        self.asm = TE.normalized(ST.read_assembly(template))
        self._saved = json.dumps(self.asm, sort_keys=True)
        self._undo, self._redo = [], []
        self.dirty = False
        self.mode = MODE_BUILD
        self.tool = TOOL_SELECT
        self.context = {"s": 0.0, "grade": 0.0, "z": 0.0}
        self.result = {"points": {}, "shapes": [], "errors": [], "sources": {}, "links": {}, "env": {}}
        self.problems = []
        self.case_results = []
        self.selected_path = None      # path of the selected rule / list
        self.sel_point = None          # evaluated name of the selected point
        self.sel_shape = None          # index into result["shapes"]
        self.sel_case = 0
        self._picks = []               # points of the shape being drawn
        self._press = None             # (n, dz, hit, screen pos) of a pending click
        self._drag = None              # {"name", "result", "asm"} while dragging
        self._cursor = None
        self._filling = False
        self.setWindowTitle(_tr("Template: %s") % template.Label)
        self._build_ui()
        self.refresh(fit=True)

    # ================================================================ UI
    def _build_ui(self):
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(2, 2, 2, 2)
        lay.setSpacing(2)

        top = QtWidgets.QHBoxLayout()
        self._tabs = QtWidgets.QTabBar()
        self._tabs.addTab(_tr("Build"))
        self._tabs.addTab(_tr("Check behaviour"))
        self._tabs.setToolTip(_tr("Tab on the canvas switches the mode"))
        self._tabs.currentChanged.connect(lambda i: self.set_mode(MODE_CHECK if i == 1 else MODE_BUILD))
        top.addWidget(self._tabs)
        self._caption = QtWidgets.QLabel()
        self._caption.setStyleSheet("color: #555; padding-left: 10px;")
        top.addWidget(self._caption, 1)
        self._btn_save = QtWidgets.QPushButton(_tr("Save"))
        self._btn_save.setToolTip(_tr("Write the template to the document (Ctrl+S); "
                                  "solids built from it are rebuilt"))
        self._btn_save.clicked.connect(self.save)
        top.addWidget(self._btn_save)
        lay.addLayout(top)

        tb = QtWidgets.QToolBar()
        tb.setIconSize(QtCore.QSize(16, 16))
        self._tool_group = QtWidgets.QActionGroup(self)
        self._tool_actions = {}
        for key, text, tip in (
                (TOOL_SELECT, _tr("Select"), _tr("Click a point to select it, click it again and drag to move it")),
                (TOOL_POINT, _tr("Point"), _tr("Click on empty space: a new point hanging on the selected one "
                                      "(absolute when nothing is selected). Shift = horizontal / vertical")),
                (TOOL_SOLID, _tr("Solid"), _tr("Click points in order; click the first one to close")),
                (TOOL_SHELL, _tr("Shell"), _tr("Closed outline without fill: click points, click the first one to close")),
                (TOOL_SURFACE, _tr("Surface"), _tr("Open chain (a surface along the road): click points, "
                                          "Enter or right button finishes"))):
            act = tb.addAction(text)
            act.setCheckable(True)
            act.setToolTip(tip)
            act.triggered.connect(lambda _c=False, k=key: self.set_tool(k))
            self._tool_group.addAction(act)
            self._tool_actions[key] = act
        self._tool_actions[TOOL_SELECT].setChecked(True)
        tb.addSeparator()
        self._act_undo = tb.addAction(_tr("Undo"), self.undo)
        self._act_redo = tb.addAction(_tr("Redo"), self.redo)
        tb.addSeparator()
        tb.addAction(_tr("Fit"), self.fit)
        tb.addAction(_tr("Import figures..."), self.import_figures_dialog).setToolTip(
            _tr("Copy the figures drawn in a cross section into the template "
            "(dz measured from the axis elevation at the section)"))
        tb.addSeparator()
        tb.addWidget(QtWidgets.QLabel(_tr(" V.Exag ")))
        self._vex = NumberSpin()
        self._vex.setRange(0.1, 50.0)
        self._vex.setDecimals(1)
        self._vex.setValue(1.0)
        self._vex.setKeyboardTracking(False)
        self._vex.valueChanged.connect(self._on_vexag)
        tb.addWidget(self._vex)
        self._toolbar = tb
        lay.addWidget(tb)

        split = QtWidgets.QSplitter(Qt.Horizontal)
        split.addWidget(self._build_left())
        self._scene = _Scene(self)
        self.canvas = TemplateCanvas(self._scene, self)
        self.canvas.coord_changed.connect(self._on_cursor)
        split.addWidget(self.canvas)
        split.addWidget(self._build_right())
        split.setStretchFactor(0, 0)
        split.setStretchFactor(1, 1)
        split.setStretchFactor(2, 0)
        split.setCollapsible(1, False)
        self._split = split
        self._sized = False
        lay.addWidget(split, 1)

        self._status = QtWidgets.QLabel()
        self._status.setStyleSheet("padding: 2px 6px;")
        lay.addWidget(self._status)

        for seq, fn in ((QtGui.QKeySequence.Undo, self.undo), (QtGui.QKeySequence.Redo, self.redo),
                        ("Ctrl+Y", self.redo), (QtGui.QKeySequence.Save, self.save)):
            sc = QtWidgets.QShortcut(QtGui.QKeySequence(seq), self)
            sc.setContext(Qt.WidgetWithChildrenShortcut)
            sc.activated.connect(fn)

    def _build_left(self):
        w = QtWidgets.QWidget()
        w.setMinimumWidth(180)
        v = QtWidgets.QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)

        gp = QtWidgets.QGroupBox(_tr("Parameters"))
        gl = QtWidgets.QVBoxLayout(gp)
        self._params = QtWidgets.QTableWidget(0, 5)
        self._params.setHorizontalHeaderLabels([_tr("Name"), _tr("Value"), _tr("Min"), _tr("Max"), _tr("Description")])
        self._params.verticalHeader().setVisible(False)
        self._params.horizontalHeader().setStretchLastSection(True)
        self._params.setToolTip(_tr("Value may be a number or an expression of other parameters.\n"
                                "Min / max are checked by the evaluation and give the cases "
                                "of the behaviour check."))
        self._params.itemChanged.connect(self._on_param_edited)
        self._params.itemSelectionChanged.connect(self._on_param_selected)
        gl.addWidget(self._params)
        row = QtWidgets.QHBoxLayout()
        b = QtWidgets.QPushButton(_tr("Add"))
        b.clicked.connect(self.add_param)
        row.addWidget(b)
        b = QtWidgets.QPushButton(_tr("Delete"))
        b.clicked.connect(self.delete_param)
        row.addWidget(b)
        row.addStretch(1)
        gl.addLayout(row)
        self._param_users = QtWidgets.QLabel()
        self._param_users.setWordWrap(True)
        self._param_users.setStyleSheet("color: #666;")
        gl.addWidget(self._param_users)
        v.addWidget(gp, 1)

        # Situation (Build)
        self._sit = QtWidgets.QGroupBox(_tr("Situation of the preview"))
        f = QtWidgets.QFormLayout(self._sit)
        self._sit_spins = {}
        for key, label, lo, hi, dec in (("s", _tr("Station s, m"), -1e7, 1e7, 2),
                                        ("grade", _tr("Grade, %"), -100.0, 100.0, 2),
                                        ("z", _tr("Elevation z, m"), -1e5, 1e5, 2)):
            sp = NumberSpin()
            sp.setRange(lo, hi)
            sp.setDecimals(dec)
            sp.setKeyboardTracking(False)
            sp.valueChanged.connect(self._on_situation)
            f.addRow(label, sp)
            self._sit_spins[key] = sp
        hint = QtWidgets.QLabel(_tr("Expressions can read s, grade (0.02 = 2 %) and z."))
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #666;")
        f.addRow(hint)
        v.addWidget(self._sit)

        # Cases (Check)
        self._cases_box = QtWidgets.QGroupBox(_tr("Cases of the behaviour check"))
        cl = QtWidgets.QVBoxLayout(self._cases_box)
        self._cases = QtWidgets.QTableWidget(0, 5)
        self._cases.setHorizontalHeaderLabels([_tr("Case"), "s", _tr("Grade %"), "z", _tr("Parameters")])
        self._cases.verticalHeader().setVisible(False)
        self._cases.horizontalHeader().setStretchLastSection(True)
        self._cases.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self._cases.setToolTip(_tr("Parameters: overrides like  w=3.0; t=0.4"))
        self._cases.itemChanged.connect(self._on_case_edited)
        self._cases.itemSelectionChanged.connect(self._on_case_selected)
        cl.addWidget(self._cases)
        row = QtWidgets.QHBoxLayout()
        for text, fn in ((_tr("Add"), self.add_case), (_tr("Delete"), self.delete_case),
                         (_tr("Defaults"), self.default_cases)):
            b = QtWidgets.QPushButton(text)
            b.clicked.connect(fn)
            row.addWidget(b)
        row.addStretch(1)
        cl.addLayout(row)
        self._cases_box.setVisible(False)
        v.addWidget(self._cases_box, 1)
        return w

    def _build_right(self):
        w = QtWidgets.QWidget()
        w.setMinimumWidth(200)
        v = QtWidgets.QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)

        gr = QtWidgets.QGroupBox(_tr("Rules"))
        gl = QtWidgets.QVBoxLayout(gr)
        self._tree = QtWidgets.QTreeWidget()
        self._tree.setHeaderHidden(True)
        self._tree.itemSelectionChanged.connect(self._on_tree_selected)
        gl.addWidget(self._tree, 1)
        grid = QtWidgets.QGridLayout()
        btns = ((_tr("Up"), lambda: self.move_rule(-1)), (_tr("Down"), lambda: self.move_rule(1)),
                (_tr("Delete"), self.delete_selected),
                (_tr("Into loop..."), lambda: self.wrap_selected("repeat")),
                (_tr("Into condition..."), lambda: self.wrap_selected("if")),
                (_tr("Unwrap"), self.unwrap_selected))
        for k, (text, fn) in enumerate(btns):
            b = QtWidgets.QPushButton(text)
            b.clicked.connect(fn)
            grid.addWidget(b, k // 3, k % 3)
        gl.addLayout(grid)
        v.addWidget(gr, 3)

        self._editor_box = QtWidgets.QGroupBox(_tr("Selected rule"))
        el = QtWidgets.QVBoxLayout(self._editor_box)
        self._stack = QtWidgets.QStackedWidget()
        self._stack.addWidget(QtWidgets.QLabel(_tr("Select a rule or a point.")))
        self._stack.addWidget(self._point_form())
        self._stack.addWidget(self._shape_form())
        self._stack.addWidget(self._repeat_form())
        self._stack.addWidget(self._if_form())
        el.addWidget(self._stack)
        self._btn_apply = QtWidgets.QPushButton(_tr("Apply"))
        self._btn_apply.clicked.connect(self.apply_editor)
        el.addWidget(self._btn_apply)
        v.addWidget(self._editor_box, 0)

        gpr = QtWidgets.QGroupBox(_tr("Problems"))
        pl = QtWidgets.QVBoxLayout(gpr)
        self._problems = QtWidgets.QListWidget()
        pl.addWidget(self._problems)
        v.addWidget(gpr, 1)
        return w

    def _line(self, tip=""):
        e = QtWidgets.QLineEdit()
        e.setToolTip(tip)
        e.returnPressed.connect(self.apply_editor)
        return e

    def _point_form(self):
        w = QtWidgets.QWidget()
        f = QtWidgets.QFormLayout(w)
        self._pf_name = self._line(_tr("Name; {expr} fields work inside loops, e.g. R{i+1}"))
        f.addRow(_tr("Name"), self._pf_name)
        self._pf_mode = _combo()
        self._pf_mode.addItems(["From a point", "Absolute"])
        self._pf_mode.currentIndexChanged.connect(self._pf_mode_changed)
        f.addRow(_tr("Placed"), self._pf_mode)
        self._pf_from = _combo()
        self._pf_from.setEditable(True)
        self._pf_from.setToolTip(_tr("Point it hangs on (empty = the origin: the profile point)"))
        f.addRow(_tr("From"), self._pf_from)
        tip = _tr("Number or expression of parameters, s, grade, z, loop variables")
        self._pf_dn = self._line(tip)
        self._pf_dz = self._line(tip)
        self._pf_slope = self._line(_tr("Adds slope * dn to dz (e.g. -cross)"))
        f.addRow(_tr("dn (+ right)"), self._pf_dn)
        f.addRow(_tr("dz (+ up)"), self._pf_dz)
        f.addRow(_tr("slope"), self._pf_slope)
        self._pf_n = self._line(tip)
        self._pf_z = self._line(tip)
        f.addRow("n", self._pf_n)
        f.addRow("dz", self._pf_z)
        self._pf_rows = f
        return w

    def _pf_mode_changed(self, _i=None):
        absolute = self._pf_mode.currentIndex() == 1
        for wdg in (self._pf_from, self._pf_dn, self._pf_dz, self._pf_slope):
            wdg.setEnabled(not absolute)
        for wdg in (self._pf_n, self._pf_z):
            wdg.setEnabled(absolute)

    def _shape_form(self):
        w = QtWidgets.QWidget()
        f = QtWidgets.QFormLayout(w)
        self._sf_name = self._line()
        f.addRow(_tr("Name"), self._sf_name)
        self._sf_kind = _combo()
        self._sf_kind.addItems(list(AS.SHAPE_KINDS))
        f.addRow(_tr("Kind"), self._sf_kind)
        self._sf_points = self._line(_tr("Point names in order, separated by commas"))
        f.addRow(_tr("Points"), self._sf_points)
        self._sf_fill = self._line(_tr("Material / fill name (e.g. Asphalt)"))
        f.addRow(_tr("Fill"), self._sf_fill)
        self._sf_props = self._line(_tr('JSON, e.g. {"Layer": "Base course"}'))
        f.addRow(_tr("Properties"), self._sf_props)
        return w

    def _repeat_form(self):
        w = QtWidgets.QWidget()
        f = QtWidgets.QFormLayout(w)
        self._rf_count = self._line(_tr("How many times (number or expression)"))
        f.addRow(_tr("Repeat"), self._rf_count)
        self._rf_var = self._line(_tr("Loop variable: 0, 1, ... inside the loop"))
        f.addRow(_tr("Variable"), self._rf_var)
        return w

    def _if_form(self):
        w = QtWidgets.QWidget()
        f = QtWidgets.QFormLayout(w)
        self._if_cond = self._line("e.g. grade > 0.04 or lanes >= 3")
        f.addRow(_tr("Condition"), self._if_cond)
        return w

    def showEvent(self, event):
        super().showEvent(event)
        if not self._sized:
            # the side panels would take their (large) size hints otherwise
            self._sized = True
            w = max(self.width(), 900)
            side_l, side_r = 280, 330
            self._split.setSizes([side_l, max(w - side_l - side_r, 300), side_r])

    # ============================================================ history
    def push(self, new_asm, message=""):
        """Make `new_asm` current, keep the old one for Undo."""
        self._undo.append(json.dumps(self.asm))
        if len(self._undo) > 200:
            self._undo.pop(0)
        self._redo = []
        self.asm = TE.normalized(new_asm)
        self._touch()
        self.refresh()
        if message:
            self.set_status(message)

    def undo(self):
        if not self._undo:
            return
        self._redo.append(json.dumps(self.asm))
        self.asm = json.loads(self._undo.pop())
        self._after_history()

    def redo(self):
        if not self._redo:
            return
        self._undo.append(json.dumps(self.asm))
        self.asm = json.loads(self._redo.pop())
        self._after_history()

    def _after_history(self):
        self._touch()
        self._picks = []
        if self.selected_path is not None:
            try:
                TE.get(self.asm, self.selected_path)
            except (KeyError, IndexError, TypeError):
                self.selected_path = None
        self.refresh()

    def _touch(self):
        self.dirty = json.dumps(self.asm, sort_keys=True) != self._saved
        self._update_caption()

    # ============================================================ evaluate
    def refresh(self, fit=False):
        self.result, self.problems = TE.problems_of(self.asm, self.context)
        if self.sel_point is not None and self.sel_point not in self.result["points"]:
            self.sel_point = None
        if self.mode == MODE_CHECK:
            cases = TE.get_cases(self.asm)
            self.case_results = TE.run_cases(self.asm, cases)
            self.sel_case = max(0, min(self.sel_case, len(cases) - 1))
        self._fill_params()
        self._fill_cases()
        self._fill_tree()
        self._fill_problems()
        self._fill_editor()
        self.redraw()
        self._update_caption()
        if fit:
            QtCore.QTimer.singleShot(0, self.fit)

    def _update_caption(self):
        mode = _tr("Build") if self.mode == MODE_BUILD else _tr("Check behaviour")
        self._caption.setText("%s  -  %s%s" % (self.template.Label, mode,
                                               _tr("  (not saved)") if self.dirty else ""))
        self._act_undo.setEnabled(bool(self._undo))
        self._act_redo.setEnabled(bool(self._redo))

    def set_status(self, text):
        self._status.setText(text)

    # ============================================================ modes
    def set_mode(self, mode):
        if mode == self.mode:
            return
        self.mode = mode
        self._cancel_interaction()
        self._tabs.blockSignals(True)
        self._tabs.setCurrentIndex(1 if mode == MODE_CHECK else 0)
        self._tabs.blockSignals(False)
        self._sit.setVisible(mode == MODE_BUILD)
        self._cases_box.setVisible(mode == MODE_CHECK)
        for act in self._tool_actions.values():
            act.setEnabled(mode == MODE_BUILD)
        self.refresh()
        if mode == MODE_CHECK:
            bad = sum(1 for c in self.case_results if c["problems"])
            self.set_status(_tr("%d case(s), %d with problems. Tab = back to Build.")
                            % (len(self.case_results), bad))
        else:
            self.set_status(_tr("Build. Tab = check the behaviour."))

    def toggle_mode(self):
        self.set_mode(MODE_BUILD if self.mode == MODE_CHECK else MODE_CHECK)

    def set_tool(self, tool):
        self._cancel_interaction()
        self.tool = tool
        act = self._tool_actions.get(tool)
        if act is not None:
            act.setChecked(True)
        hints = {
            TOOL_SELECT: _tr("Click a point to select it, click again and drag to move it."),
            TOOL_POINT: _tr("Click on empty space to add a point (it hangs on the selected point)."),
        }
        self.set_status(hints.get(tool, "Click the points of the %s in order; click the first one "
                                         "to close, Enter / right button finishes." % SHAPE_TOOLS.get(tool, "")))
        self.redraw()

    def _cancel_interaction(self):
        self._picks = []
        self._press = None
        self._drag = None

    # ============================================================ selection
    def select_point(self, name):
        self.sel_point = name
        self.sel_shape = None
        src = self.result["sources"].get(name)
        self.selected_path = list(src["path"]) if src else None
        self._sync_tree_selection()
        self._fill_editor()
        self.redraw()
        if src and src.get("loop"):
            self.set_status(_tr("%s is made by a loop: edit the rule in the tree.") % name)
        elif name in self.result["points"]:
            n, dz = self.result["points"][name]
            self.set_status(_tr("%s: n = %.3f, dz = %.3f%s") % (
                name, n, dz, (_tr("  (hangs on %s)") % self.result["links"][name])
                if name in self.result["links"] else ""))

    def select_path(self, path):
        self.selected_path = list(path) if path is not None else None
        self.sel_point = None
        self.sel_shape = None
        if path is not None and not isinstance(path[-1], str):
            st = TE.get(self.asm, path)
            kind = TE.rule_kind(st)
            if kind == "point":
                for nm, src in self.result["sources"].items():
                    if src["path"] == list(path):
                        self.sel_point = nm
                        break
            elif kind == "shape":
                for k, sh in enumerate(self.result["shapes"]):
                    if sh.get("path") == list(path):
                        self.sel_shape = k
                        break
        self._sync_tree_selection()
        self._fill_editor()
        self.redraw()

    def clear_selection(self):
        self.select_path(None)

    # ============================================================ editing ops
    def add_point_at(self, n, dz, ortho=False):
        anchor = self.sel_point if self.sel_point in self.result["points"] else None
        apos = self.result["points"].get(anchor) if anchor else None
        if ortho and apos is not None:
            if abs(n - apos[0]) >= abs(dz - apos[1]):
                dz = apos[1]
            else:
                n = apos[0]
        name = TE.unique_name(list(self.result["points"]) + TE.point_names(self.asm))
        where = self.selected_path
        if anchor is not None and self.result["sources"].get(anchor, {}).get("loop"):
            where = None
        step = TE.point_step(name, _round(n), _round(dz), anchor, apos)
        new, path = TE.add_rule(self.asm, step, where)
        self.selected_path = path
        self.sel_point = name
        self.push(new, _tr("Point %s%s") % (name, (_tr(" hangs on %s") % anchor) if anchor else " (absolute)"))
        return name

    def drag_point(self, name, n, dz):
        """Move a point to (n, dz) and keep it (one Undo step)."""
        try:
            new, locked = TE.move_point(self.asm, self.result, name, _round(n), _round(dz))
        except TE.EditError as e:
            self.set_status(str(e))
            return
        self.push(new, self._locked_text(name, locked))

    @staticmethod
    def _locked_text(name, locked):
        if not locked:
            return "%s moved." % name
        return _tr("%s moved; %s %s an expression and stayed.") % (
            name, " and ".join(locked), "is" if len(locked) == 1 else "are")

    def finish_shape(self):
        kind = SHAPE_TOOLS.get(self.tool, "Solid")
        need = 2 if kind == "Surface" else 3
        if len(self._picks) < need:
            self.set_status(_tr("A %s needs at least %d points.") % (kind.lower(), need))
            return False
        base = {"Solid": "Body", "Shell": "Shell", "Surface": "Surface"}[kind]
        name = TE.unique_name(TE.shape_names(self.asm), base)
        step = {"shape": name, "points": list(self._picks), "fill": ""}
        if kind != "Solid":
            step["kind"] = kind
        self._picks = []
        new, path = TE.add_rule(self.asm, step, None)
        self.selected_path = path
        self.sel_point = None
        self.push(new, "%s %s made." % (kind, name))
        self.select_path(path)
        return True

    def delete_selected(self, confirm=True):
        path = self.selected_path
        if path is None or isinstance(path[-1], str):
            self.set_status(_tr("Select a rule to delete."))
            return
        st = TE.get(self.asm, path)
        if TE.rule_kind(st) == "point":
            deps = TE.dependents(self.asm, st["point"])
            if deps and confirm:
                text = "\n".join(TE.step_label(s) for _p, s in deps[:12])
                ans = QtWidgets.QMessageBox.question(
                    self, _tr("Delete point"),
                    _tr("These rules use %s and will report errors:\n\n%s\n\nDelete anyway?") % (st["point"], text))
                if ans != QtWidgets.QMessageBox.Yes:
                    return
        new = TE.delete_rule(self.asm, path)
        self.selected_path = None
        self.sel_point = None
        self.sel_shape = None
        self.push(new, _tr("Deleted: %s") % TE.step_label(st))

    def move_rule(self, delta):
        path = self.selected_path
        if path is None or isinstance(path[-1], str):
            return
        new, np_ = TE.move_rule(self.asm, path, delta)
        self.selected_path = np_
        self.push(new, _tr("Order changed (rules are evaluated top to bottom)."))

    def wrap_selected(self, kind, expr=None):
        path = self.selected_path
        if path is None or isinstance(path[-1], str):
            self.set_status(_tr("Select a rule first."))
            return
        if expr is None:
            label = _tr("How many times (number or expression):") if kind == "repeat" else \
                _tr("Condition (e.g. grade > 0.04):")
            expr, ok = QtWidgets.QInputDialog.getText(self, _tr("Into loop") if kind == "repeat" else _tr("Into condition"),
                                                      label, text="2" if kind == "repeat" else "grade > 0")
            if not ok or not expr.strip():
                return
            expr = _parse(expr)
        new, cp = TE.wrap(self.asm, path, kind, expr)
        self.selected_path = cp
        self.push(new, _tr("Wrapped."))

    def unwrap_selected(self):
        path = self.selected_path
        if path is None or isinstance(path[-1], str):
            return
        try:
            new = TE.unwrap(self.asm, path)
        except TE.EditError as e:
            self.set_status(str(e))
            return
        self.selected_path = None
        self.push(new, _tr("Unwrapped."))

    # ============================================================ parameters
    def _fill_params(self):
        self._filling = True
        try:
            params = self.asm.get("params") or {}
            sel = self._current_param()
            self._params.setRowCount(len(params))
            for r, name in enumerate(params):
                spec = TE.param_spec(self.asm, name)
                vals = [name, _fmt(spec["value"]), _fmt(spec["min"]), _fmt(spec["max"]), spec["desc"] or ""]
                for c, text in enumerate(vals):
                    it = QtWidgets.QTableWidgetItem(text)
                    it.setData(Qt.UserRole, name)
                    if c == 1 and not TE.is_number(spec["value"]):
                        val = self.result.get("env", {}).get(name)
                        if isinstance(val, (int, float)):
                            it.setToolTip("= %g" % val)
                    self._params.setItem(r, c, it)
                if name == sel:
                    self._params.selectRow(r)
        finally:
            self._filling = False

    def _current_param(self):
        it = self._params.currentItem() if hasattr(self, "_params") else None
        return it.data(Qt.UserRole) if it is not None else None

    def _on_param_selected(self):
        name = self._current_param()
        if not name:
            self._param_users.setText("")
            return
        users = TE.param_users(self.asm, name)
        if users:
            labels = [TE.step_label(TE.get(self.asm, p)) for p in users[:6]]
            self._param_users.setText(_tr("Used by: ") + "; ".join(labels))
        else:
            self._param_users.setText(_tr("Not used by any rule yet."))

    def _on_param_edited(self, item):
        if self._filling:
            return
        name = item.data(Qt.UserRole)
        col = item.column()
        text = item.text().strip()
        try:
            if col == 0:
                new = TE.rename_param(self.asm, name, text)
            elif col == 1:
                new = TE.set_param(self.asm, name, value=_parse(text) if text else 0.0)
            elif col in (2, 3):
                spec = TE.param_spec(self.asm, name)
                v = _parse(text)
                if v is not None and not isinstance(v, float):
                    raise TE.EditError("min / max must be numbers")
                lo = v if col == 2 else spec["min"]
                hi = v if col == 3 else spec["max"]
                new = TE.set_param(self.asm, name, spec["value"], lo, hi, spec["desc"], keep=False)
            else:
                new = TE.set_param(self.asm, name, desc=text)
        except TE.EditError as e:
            self.set_status(str(e))
            QtCore.QTimer.singleShot(0, self._fill_params)
            return
        self.push(new, _tr("Parameter %s changed.") % name)

    def add_param(self, name=None, value=1.0):
        name = name or TE.unique_name((self.asm.get("params") or {}).keys(), "p")
        try:
            new = TE.set_param(self.asm, name, value)
        except TE.EditError as e:
            self.set_status(str(e))
            return
        self.push(new, _tr("Parameter %s added: use it in dn / dz / slope / at of the rules.") % name)

    def delete_param(self):
        name = self._current_param()
        if not name:
            return
        users = TE.param_users(self.asm, name)
        if users:
            ans = QtWidgets.QMessageBox.question(
                self, _tr("Delete parameter"),
                _tr("%d rule(s) use %s and will report errors. Delete anyway?") % (len(users), name))
            if ans != QtWidgets.QMessageBox.Yes:
                return
        self.push(TE.delete_param(self.asm, name), _tr("Parameter %s deleted.") % name)

    # ============================================================ situation / cases
    def _on_situation(self, _v=None):
        self.context = {"s": self._sit_spins["s"].value(),
                        "grade": self._sit_spins["grade"].value() / 100.0,
                        "z": self._sit_spins["z"].value()}
        self.refresh()

    def _fill_cases(self):
        self._filling = True
        try:
            cases = TE.get_cases(self.asm)
            self._cases.setRowCount(len(cases))
            for r, c in enumerate(cases):
                ctx = c.get("context") or {}
                ov = c.get("overrides") or {}
                vals = [c.get("label", ""), _fmt(ctx.get("s", 0.0)),
                        _fmt(round(100.0 * ctx.get("grade", 0.0), 6)), _fmt(ctx.get("z", 0.0)),
                        "; ".join("%s=%s" % (k, _fmt(v)) for k, v in ov.items())]
                bad = r < len(self.case_results) and self.case_results[r]["problems"]
                for col, text in enumerate(vals):
                    it = QtWidgets.QTableWidgetItem(text)
                    if bad:
                        it.setForeground(QBrush(COLOR_FAIL))
                        it.setToolTip("\n".join(self.case_results[r]["problems"]))
                    self._cases.setItem(r, col, it)
            if cases:
                self._cases.selectRow(self.sel_case)
        finally:
            self._filling = False

    def _on_case_selected(self):
        if self._filling:
            return
        r = self._cases.currentRow()
        if r >= 0:
            self.sel_case = r
            self._fill_problems()
            self.redraw()

    def _on_case_edited(self, item):
        if self._filling:
            return
        cases = TE.get_cases(self.asm)
        r, col = item.row(), item.column()
        if r >= len(cases):
            return
        c = cases[r]
        text = item.text().strip()
        try:
            if col == 0:
                c["label"] = text
            elif col in (1, 2, 3):
                key = {1: "s", 2: "grade", 3: "z"}[col]
                v = float(text.replace(",", ".")) if text else 0.0
                c.setdefault("context", {})[key] = v / 100.0 if key == "grade" else v
            else:
                ov = {}
                for part in text.replace(",", ";").split(";"):
                    if not part.strip():
                        continue
                    k, _sep, v = part.partition("=")
                    k = k.strip()
                    if k not in (self.asm.get("params") or {}):
                        raise ValueError("no parameter %s" % k)
                    ov[k] = float(v.strip())
                c["overrides"] = ov
        except ValueError as e:
            self.set_status(_tr("Case: %s") % e)
            QtCore.QTimer.singleShot(0, self._fill_cases)
            return
        self.push(TE.set_cases(self.asm, cases), _tr("Case changed."))

    def add_case(self):
        cases = TE.get_cases(self.asm)
        cases.append({"label": "case %d" % (len(cases) + 1),
                      "context": dict(self.context), "overrides": {}})
        self.sel_case = len(cases) - 1
        self.push(TE.set_cases(self.asm, cases), _tr("Case added."))

    def delete_case(self):
        cases = TE.get_cases(self.asm)
        r = self._cases.currentRow()
        if 0 <= r < len(cases):
            del cases[r]
            self.push(TE.set_cases(self.asm, cases), _tr("Case deleted."))

    def default_cases(self):
        self.push(TE.set_cases(self.asm, []), _tr("Default cases: grades -6 / 0 / +6 %, every parameter range."))

    # ============================================================ tree
    def _fill_tree(self):
        self._filling = True
        try:
            self._tree.clear()
            built = {json.dumps(s["path"]) for s in self.result["sources"].values()}
            built |= {json.dumps(sh.get("path")) for sh in self.result["shapes"]}

            def add(parent, steps, base):
                for i, st in enumerate(steps or []):
                    path = base + [i]
                    it = QtWidgets.QTreeWidgetItem([TE.step_label(st)])
                    it.setData(0, Qt.UserRole, json.dumps(path))
                    kind = TE.rule_kind(st)
                    if kind in ("point", "shape") and json.dumps(path) not in built:
                        it.setForeground(0, QBrush(QColor(150, 150, 150)))
                        it.setToolTip(0, _tr("Not built in this situation (condition off or an error)"))
                    (parent.addChild(it) if parent is not None else self._tree.addTopLevelItem(it))
                    if kind == "repeat":
                        add(it, st.get("steps", []), path + ["steps"])
                        it.setExpanded(True)
                    elif kind == "if":
                        for br in ("then", "else"):
                            bi = QtWidgets.QTreeWidgetItem(["then" if br == "then" else "else"])
                            bi.setData(0, Qt.UserRole, json.dumps(path + [br]))
                            f = bi.font(0)
                            f.setItalic(True)
                            bi.setFont(0, f)
                            it.addChild(bi)
                            add(bi, st.get(br, []), path + [br])
                            bi.setExpanded(True)
                        it.setExpanded(True)
            add(None, self.asm.get("steps", []), ["steps"])
        finally:
            self._filling = False
        self._sync_tree_selection()

    def _sync_tree_selection(self):
        target = json.dumps(self.selected_path) if self.selected_path is not None else None
        self._filling = True
        try:
            self._tree.clearSelection()
            it = QtWidgets.QTreeWidgetItemIterator(self._tree)
            while it.value():
                item = it.value()
                if target is not None and item.data(0, Qt.UserRole) == target:
                    item.setSelected(True)
                    self._tree.scrollToItem(item)
                    break
                it += 1
        finally:
            self._filling = False

    def _on_tree_selected(self):
        if self._filling:
            return
        items = self._tree.selectedItems()
        if not items:
            return
        self.select_path(json.loads(items[0].data(0, Qt.UserRole)))

    # ============================================================ rule editor
    def _fill_editor(self):
        path = self.selected_path
        if path is None or isinstance(path[-1], str):
            self._stack.setCurrentIndex(0)
            self._btn_apply.setEnabled(False)
            return
        try:
            st = TE.get(self.asm, path)
        except (KeyError, IndexError, TypeError):
            self._stack.setCurrentIndex(0)
            return
        kind = TE.rule_kind(st)
        self._btn_apply.setEnabled(True)
        if kind == "point":
            self._stack.setCurrentIndex(1)
            self._pf_name.setText(st["point"])
            absolute = "at" in st
            self._pf_mode.setCurrentIndex(1 if absolute else 0)
            self._pf_from.clear()
            self._pf_from.addItems([""] + [n for n in self.result["points"] if n != st["point"]])
            self._pf_from.setEditText(st.get("from") or "")
            self._pf_dn.setText(_fmt(st.get("dn", "")))
            self._pf_dz.setText(_fmt(st.get("dz", "")))
            self._pf_slope.setText(_fmt(st.get("slope", "")))
            at = st.get("at") or ["", ""]
            self._pf_n.setText(_fmt(at[0]))
            self._pf_z.setText(_fmt(at[1]))
            self._pf_mode_changed()
        elif kind == "shape":
            self._stack.setCurrentIndex(2)
            self._sf_name.setText(st["shape"])
            self._sf_kind.setCurrentText(st.get("kind", "Solid"))
            self._sf_points.setText(", ".join(st.get("points") or []))
            self._sf_fill.setText(st.get("fill", ""))
            props = st.get("properties") or {}
            self._sf_props.setText(json.dumps(props) if props else "")
        elif kind == "repeat":
            self._stack.setCurrentIndex(3)
            self._rf_count.setText(_fmt(st.get("repeat")))
            self._rf_var.setText(st.get("var", "i"))
        elif kind == "if":
            self._stack.setCurrentIndex(4)
            self._if_cond.setText(_fmt(st.get("if")))
        else:
            self._stack.setCurrentIndex(0)

    def apply_editor(self):
        path = self.selected_path
        if path is None or isinstance(path[-1], str):
            return
        st = dict(TE.get(self.asm, path))
        kind = TE.rule_kind(st)
        asm = self.asm
        try:
            if kind == "point":
                name = self._pf_name.text().strip()
                if name != st["point"]:
                    asm = TE.rename_point(asm, path, name)
                new = {"point": name}
                if self._pf_mode.currentIndex() == 1:
                    n, z = _parse(self._pf_n.text()), _parse(self._pf_z.text())
                    new["at"] = [0.0 if n is None else n, 0.0 if z is None else z]
                else:
                    frm = self._pf_from.currentText().strip()
                    if frm:
                        if frm == name:
                            raise TE.EditError("a point cannot hang on itself")
                        new["from"] = frm
                    for key, wdg in (("dn", self._pf_dn), ("dz", self._pf_dz), ("slope", self._pf_slope)):
                        v = _parse(wdg.text())
                        if v is not None:
                            new[key] = v
            elif kind == "shape":
                new = {"shape": self._sf_name.text().strip() or st["shape"],
                       "points": [p.strip() for p in self._sf_points.text().split(",") if p.strip()],
                       "fill": self._sf_fill.text().strip()}
                if self._sf_kind.currentText() != "Solid":
                    new["kind"] = self._sf_kind.currentText()
                props = self._sf_props.text().strip()
                if props:
                    try:
                        pv = json.loads(props)
                    except ValueError:
                        raise TE.EditError("properties are not valid JSON")
                    if not isinstance(pv, dict):
                        raise TE.EditError("properties must be a JSON object {...}")
                    new["properties"] = pv
            elif kind == "repeat":
                new = dict(st)
                new["repeat"] = _parse(self._rf_count.text()) or 0
                new["var"] = self._rf_var.text().strip() or "i"
            elif kind == "if":
                new = dict(st)
                new["if"] = _parse(self._if_cond.text()) or "True"
            else:
                return
            for key in ("dn", "dz", "slope", "repeat", "if"):
                if isinstance(new.get(key), str):
                    import ast
                    try:
                        ast.parse(new[key], mode="eval")
                    except SyntaxError:
                        raise TE.EditError("syntax error in %s: %s" % (key, new[key]))
            asm = TE.set_rule(asm, path, new)
        except TE.EditError as e:
            self.set_status(str(e))
            return
        self.push(asm, _tr("Rule changed."))

    # ============================================================ problems
    def _fill_problems(self):
        self._problems.clear()
        if self.mode == MODE_CHECK:
            for k, c in enumerate(self.case_results):
                for p in c["problems"]:
                    it = QtWidgets.QListWidgetItem("%s: %s" % (c["case"].get("label", "case %d" % (k + 1)), p))
                    it.setForeground(QBrush(COLOR_FAIL))
                    self._problems.addItem(it)
            if not self._problems.count():
                self._problems.addItem(_tr("All %d cases build without problems.") % len(self.case_results))
            return
        for p in self.problems:
            it = QtWidgets.QListWidgetItem(p)
            it.setForeground(QBrush(COLOR_FAIL))
            self._problems.addItem(it)
        if not self.problems:
            self._problems.addItem(_tr("No problems."))

    # ============================================================ drawing
    def _vexag(self):
        return float(self._scene._vexag)

    def _xy(self, n, dz):
        return QPointF(n, -dz * self._vexag())

    def _nz(self, x, y):
        return x, -y / self._vexag()

    def _on_vexag(self, v):
        self._scene._vexag = max(0.1, float(v))
        self.redraw()
        self.canvas.viewport().update()

    def _px(self):
        """Metres per pixel along n."""
        k = abs(self.canvas.transform().m11()) or 1.0
        return 1.0 / k

    def redraw(self, result=None):
        sc = self._scene
        sc.clear()
        if self.mode == MODE_CHECK:
            self._draw_cases()
            return
        r = result or self.result
        self._draw_shapes(r, emphasis=True)
        self._draw_links(r)
        self._draw_points(r)
        self._draw_picks(r)

    def _poly(self, pts, closed):
        path = QtGui.QPainterPath()
        if not pts:
            return path
        path.moveTo(self._xy(*pts[0]))
        for p in pts[1:]:
            path.lineTo(self._xy(*p))
        if closed:
            path.closeSubpath()
        return path

    def _draw_shapes(self, r, emphasis=True, color=None, width=1.5, alpha=90, dashed=False):
        for k, sh in enumerate(r["shapes"]):
            kind = sh.get("kind", "Solid")
            sel = emphasis and k == self.sel_shape
            c = QColor(color) if color is not None else (COLOR_SURFACE if kind == "Surface" else QColor(60, 60, 60))
            pen = QPen(COLOR_POINT_SEL if sel else c, width + (1.5 if sel else 0.0))
            pen.setCosmetic(True)
            if dashed:
                pen.setStyle(Qt.DashLine)
            item = self._scene.addPath(self._poly(sh["points"], kind != "Surface"), pen)
            if kind == "Solid":
                item.setBrush(QBrush(_fill_color(sh.get("fill"), alpha) if color is None else
                                     QColor(color.red(), color.green(), color.blue(), 35)))
            if emphasis and sh["points"]:
                ns = [p[0] for p in sh["points"]]
                zs = [p[1] for p in sh["points"]]
                t = self._scene.addSimpleText(sh["name"])
                t.setBrush(QBrush(QColor(80, 80, 80)))
                t.setFlag(QtWidgets.QGraphicsItem.ItemIgnoresTransformations, True)
                t.setPos(self._xy(sum(ns) / len(ns), sum(zs) / len(zs)))

    def _draw_links(self, r):
        pen = QPen(COLOR_LINK, 1.0)
        pen.setCosmetic(True)
        pen.setStyle(Qt.DotLine)
        for name, ref in r["links"].items():
            if name in r["points"] and ref in r["points"]:
                self._scene.addLine(QtCore.QLineF(self._xy(*r["points"][ref]), self._xy(*r["points"][name])), pen)
        # the selected point: its dn / dz legs with the expressions
        name = self.sel_point
        if name in r["points"] and name in r["links"] and r["links"][name] in r["points"]:
            src = r["sources"].get(name)
            try:
                st = TE.get(self.asm, src["path"]) if src else {}
            except (KeyError, IndexError, TypeError):
                st = {}
            (n0, z0), (n1, z1) = r["points"][r["links"][name]], r["points"][name]
            leg = QPen(COLOR_ANCHOR, 1.2)
            leg.setCosmetic(True)
            leg.setStyle(Qt.DashLine)
            self._scene.addLine(QtCore.QLineF(self._xy(n0, z0), self._xy(n1, z0)), leg)
            self._scene.addLine(QtCore.QLineF(self._xy(n1, z0), self._xy(n1, z1)), leg)
            for text, pos in (("dn = %s" % _fmt(st.get("dn", 0)), self._xy((n0 + n1) / 2, z0)),
                              ("dz = %s%s" % (_fmt(st.get("dz", 0)),
                                              ("  slope %s" % _fmt(st["slope"])) if "slope" in st else ""),
                               self._xy(n1, (z0 + z1) / 2))):
                t = self._scene.addSimpleText(text)
                t.setBrush(QBrush(COLOR_ANCHOR.darker(130)))
                t.setFlag(QtWidgets.QGraphicsItem.ItemIgnoresTransformations, True)
                t.setPos(pos)

    def _draw_points(self, r):
        for name, (n, dz) in r["points"].items():
            src = r["sources"].get(name) or {}
            if name == self.sel_point:
                color = COLOR_POINT_SEL
            elif src.get("loop"):
                color = COLOR_POINT_LOOP
            else:
                color = COLOR_POINT
            rad = 4.5 if name == self.sel_point else 3.5
            dot = QtWidgets.QGraphicsEllipseItem(-rad, -rad, 2 * rad, 2 * rad)
            dot.setBrush(QBrush(color))
            dot.setPen(QPen(Qt.white, 1.0))
            dot.setFlag(QtWidgets.QGraphicsItem.ItemIgnoresTransformations, True)
            dot.setPos(self._xy(n, dz))
            dot.setZValue(10)
            self._scene.addItem(dot)
            t = self._scene.addSimpleText(name)
            t.setBrush(QBrush(color.darker(120)))
            t.setFlag(QtWidgets.QGraphicsItem.ItemIgnoresTransformations, True)
            t.setPos(self._xy(n, dz))
            t.setTransform(QtGui.QTransform.fromTranslate(5, -16))
            t.setZValue(11)
        if self.tool == TOOL_POINT and self.sel_point in r["points"]:
            ring = QtWidgets.QGraphicsEllipseItem(-8, -8, 16, 16)
            pen = QPen(COLOR_ANCHOR, 2.0)
            ring.setPen(pen)
            ring.setFlag(QtWidgets.QGraphicsItem.ItemIgnoresTransformations, True)
            ring.setPos(self._xy(*r["points"][self.sel_point]))
            ring.setZValue(9)
            self._scene.addItem(ring)

    def _draw_picks(self, r):
        if not self._picks:
            return
        pts = [r["points"][p] for p in self._picks if p in r["points"]]
        if self._cursor is not None:
            pts = pts + [self._cursor]
        pen = QPen(COLOR_PICK, 2.0)
        pen.setCosmetic(True)
        pen.setStyle(Qt.DashLine)
        self._scene.addPath(self._poly(pts, False), pen)

    def _draw_cases(self):
        for k, c in enumerate(self.case_results):
            if k == self.sel_case:
                continue
            col = COLOR_FAIL if c["problems"] else CASE_COLORS[k % len(CASE_COLORS)]
            self._draw_shapes(c["result"], emphasis=False, color=col, width=1.0, dashed=True)
        if 0 <= self.sel_case < len(self.case_results):
            c = self.case_results[self.sel_case]
            col = COLOR_FAIL if c["problems"] else QColor(20, 20, 20)
            self._draw_shapes(c["result"], emphasis=True, color=col, width=2.0)
            self._draw_points(c["result"])

    def fit(self):
        r = self.case_results[self.sel_case]["result"] if (
            self.mode == MODE_CHECK and self.case_results) else self.result
        b = TE.bounds(r)
        if b is None:
            b = (-5.0, -2.0, 5.0, 2.0)
        n0, z0, n1, z1 = b
        n0, n1 = min(n0, 0.0), max(n1, 0.0)
        w = max(n1 - n0, 1.0)
        h = max((z1 - z0) * self._vexag(), 0.5)
        vp = self.canvas.viewport()
        k = min(max(vp.width() - 120, 50) / w, max(vp.height() - 100, 50) / h)
        k = max(1e-3, min(k, 5000.0))
        self.canvas.setTransform(QtGui.QTransform.fromScale(k, k))
        self.canvas.centerOn(self._xy((n0 + n1) / 2.0, (z0 + z1) / 2.0))

    # ============================================================ mouse
    def _hit_point(self, n, dz, result=None):
        r = result or self.result
        tol = _PX * self._px()
        best, bd = None, tol
        for name, (pn, pz) in r["points"].items():
            d = math.hypot(pn - n, (pz - dz) * self._vexag())
            if d <= bd:
                best, bd = name, d
        return best

    def _hit_shape(self, n, dz):
        tol = _PX * self._px()
        for k in range(len(self.result["shapes"]) - 1, -1, -1):
            sh = self.result["shapes"][k]
            pts = [(p[0], p[1] * self._vexag()) for p in sh["points"]]
            q = (n, dz * self._vexag())
            closed = sh.get("kind", "Solid") != "Surface"
            if closed and sh.get("kind", "Solid") == "Solid" and _inside(pts, q):
                return k
            segs = list(zip(pts, pts[1:] + (pts[:1] if closed else [])))
            if any(_seg_dist(q, a, b) <= tol for a, b in segs):
                return k
        return None

    def canvas_click(self, n, dz, shift=False):
        """A left click at (n, dz) (also the testable entry point)."""
        if self.mode != MODE_BUILD:
            return
        hit = self._hit_point(n, dz)
        if self.tool in SHAPE_TOOLS:
            self._shape_click(n, dz, hit, shift)
            return
        if hit is not None:
            self.select_point(hit)
            return
        if self.tool == TOOL_POINT:
            self.add_point_at(n, dz, ortho=shift)
            return
        k = self._hit_shape(n, dz)
        if k is not None:
            self.select_path(self.result["shapes"][k].get("path"))
            self.set_status("%s %s" % (self.result["shapes"][k].get("kind", "Solid"),
                                       self.result["shapes"][k]["name"]))
        else:
            self.clear_selection()
            self.set_status("")

    def _shape_click(self, n, dz, hit, shift):
        kind = SHAPE_TOOLS[self.tool]
        if hit is not None:
            if self._picks and hit == self._picks[0] and kind != "Surface" and len(self._picks) >= 3:
                self.finish_shape()
                return
            if hit in self._picks:
                self.set_status(_tr("%s is already in the outline.") % hit)
                return
            self._picks.append(hit)
        else:
            # a new point, hanging on the previous pick
            prev = self._picks[-1] if self._picks else None
            self.sel_point = prev
            self.selected_path = None
            name = self.add_point_at(n, dz, ortho=shift)
            self._picks.append(name)
        self.set_status(_tr("%s: %s  (click the first point to close, Enter / right button finishes, "
                        "Esc cancels)") % (kind, ", ".join(self._picks)))
        self.redraw()

    def _on_press(self, event, x, y):
        if self.mode != MODE_BUILD:
            return False
        n, dz = self._nz(x, y)
        if event.button() == Qt.RightButton:
            if self._picks:
                self.finish_shape()
                return True
            return False
        hit = self._hit_point(n, dz)
        if (hit is not None and hit == self.sel_point and self.tool in (TOOL_SELECT, TOOL_POINT)):
            src = self.result["sources"].get(hit) or {}
            if src.get("loop"):
                self.set_status(_tr("%s is made by a loop: edit its rule in the tree.") % hit)
                return True
            self._drag = {"name": hit, "result": self.result, "asm": self.asm,
                          "pos": event.pos(), "moved": False, "new": None}
            return True
        self._press = (n, dz, event.pos())
        return True

    def _on_move(self, event, x, y):
        n, dz = self._nz(x, y)
        self._cursor = (n, dz)
        if self._drag is not None and (event.buttons() & Qt.LeftButton):
            d = self._drag
            if not d["moved"] and (event.pos() - d["pos"]).manhattanLength() < _DRAG_PX:
                return
            d["moved"] = True
            other = self._hit_point(n, dz, d["result"])
            if other is not None and other != d["name"]:
                n, dz = d["result"]["points"][other]          # snap to a point
            elif event.modifiers() & Qt.ShiftModifier:
                ref = d["result"]["links"].get(d["name"])
                if ref in d["result"]["points"]:
                    rn, rz = d["result"]["points"][ref]
                    if abs(n - rn) >= abs(dz - rz):
                        dz = rz
                    else:
                        n = rn
            try:
                new, locked = TE.move_point(d["asm"], d["result"], d["name"], _round(n), _round(dz))
            except TE.EditError as e:
                self.set_status(str(e))
                return
            d["new"], d["locked"] = new, locked
            self.redraw(AS.evaluate(new, self.context))
            self.set_status(_tr("%s -> n %.2f, dz %.2f%s") % (
                d["name"], n, dz, (_tr("   (%s fixed by an expression)") % ", ".join(locked)) if locked else ""))
            return
        if self._picks:
            self.redraw()

    def _on_release(self, event, x, y):
        if self._drag is not None:
            d, self._drag = self._drag, None
            if d["moved"] and d.get("new") is not None:
                self.push(d["new"], self._locked_text(d["name"], d.get("locked", [])))
                self.select_point(d["name"])
            return True
        if self._press is not None:
            n, dz, _pos = self._press
            self._press = None
            self.canvas_click(n, dz, shift=bool(event.modifiers() & Qt.ShiftModifier))
            return True
        return False

    def _on_key(self, event):
        key = event.key()
        if key == Qt.Key_Escape:
            if self._drag is not None:
                self._drag = None
                self.redraw()
            elif self._picks:
                self._picks = []
                self.redraw()
                self.set_status(_tr("Outline cancelled."))
            elif self.sel_point is not None or self.selected_path is not None:
                self.clear_selection()
                self.set_status(_tr("Nothing selected: the next point is absolute."))
            elif self.tool != TOOL_SELECT:
                self.set_tool(TOOL_SELECT)
            return True
        if key in (Qt.Key_Return, Qt.Key_Enter) and self._picks:
            self.finish_shape()
            return True
        if key in (Qt.Key_Delete, Qt.Key_Backspace):
            self.delete_selected()
            return True
        return False

    def _on_cursor(self, x, y):
        self._cursor = self._nz(x, y)

    # ============================================================ import
    def import_figures_dialog(self):
        doc = self.template.Document
        from CrossSection import SectionModel as M
        secs = [o for o in doc.Objects if "Content" in getattr(o, "PropertiesList", [])
                and M.parse_content(o.Content)]
        if not secs:
            QtWidgets.QMessageBox.information(self, _tr("Import figures"),
                                              _tr("No cross section of the document has figures drawn in it."))
            return
        dlg = QtWidgets.QDialog(self)
        dlg.setWindowTitle(_tr("Import figures from a cross section"))
        v = QtWidgets.QVBoxLayout(dlg)
        combo = _combo()
        for s in secs:
            combo.addItem(s.Label)
        v.addWidget(combo)
        lst = QtWidgets.QListWidget()
        v.addWidget(lst)
        note = QtWidgets.QLabel(_tr("dz is measured from the axis elevation at the section; "
                                "n from the axis. The points are absolute - make them "
                                "hang on each other and use parameters afterwards."))
        note.setWordWrap(True)
        v.addWidget(note)

        def fill(_i=0):
            lst.clear()
            for f in M.parse_content(secs[combo.currentIndex()].Content):
                it = QtWidgets.QListWidgetItem("%s (%s, %d points)" % (f["name"] or _tr("Figure %d") % f["id"],
                                                                     f["kind"], len(f["pts"])))
                it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
                it.setCheckState(Qt.Checked)
                it.setData(Qt.UserRole, f["id"])
                lst.addItem(it)
        combo.currentIndexChanged.connect(fill)
        fill()
        box = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        box.accepted.connect(dlg.accept)
        box.rejected.connect(dlg.reject)
        v.addWidget(box)
        if dlg.exec_() != QtWidgets.QDialog.Accepted:
            return
        sec = secs[combo.currentIndex()]
        ids = {lst.item(k).data(Qt.UserRole) for k in range(lst.count())
               if lst.item(k).checkState() == Qt.Checked}
        figs = [f for f in M.parse_content(sec.Content) if f["id"] in ids]
        z_ref = 0.0
        try:
            from CrossSection import SectionTools
            z_ref = float(SectionTools.axis_elevation(sec.ParentAlignment, float(sec.Station)))
        except Exception:
            pass
        self.push(TE.import_figures(self.asm, figs, z_ref=z_ref),
                  "%d figure(s) imported (dz from %.3f)." % (len(figs), z_ref))
        self.fit()

    # ============================================================ save / close
    def save(self):
        doc = self.template.Document
        doc.openTransaction("Edit section template")
        try:
            self.template.AssemblyData = json.dumps(self.asm)
            doc.recompute()
        finally:
            doc.commitTransaction()
        self._saved = json.dumps(self.asm, sort_keys=True)
        self._touch()
        from InfraSolids import SectionTemplate as ST
        n = len(ST.users(self.template))
        self.set_status(_tr("Saved.%s") % ((_tr(" %d solid(s) rebuilt.") % n) if n else ""))

    def closeEvent(self, event):
        if self.dirty:
            ans = QtWidgets.QMessageBox.question(
                self, _tr("Template designer"), _tr("Save the changes of %s?") % self.template.Label,
                QtWidgets.QMessageBox.Save | QtWidgets.QMessageBox.Discard | QtWidgets.QMessageBox.Cancel)
            if ans == QtWidgets.QMessageBox.Cancel:
                event.ignore()
                return
            if ans == QtWidgets.QMessageBox.Save:
                self.save()
        try:
            _open.pop((self.template.Document.Name, self.template.Name), None)
        except Exception:
            pass
        super().closeEvent(event)


# -------------------------------------------------------------------------
#  Helpers
# -------------------------------------------------------------------------

def _seg_dist(p, a, b):
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    L2 = dx * dx + dy * dy
    if L2 < 1e-18:
        return math.hypot(p[0] - ax, p[1] - ay)
    t = max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / L2))
    return math.hypot(p[0] - ax - t * dx, p[1] - ay - t * dy)


def _inside(pts, q):
    x, y = q
    inside = False
    n = len(pts)
    for i in range(n):
        (x1, y1), (x2, y2) = pts[i], pts[(i + 1) % n]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / ((y2 - y1) or 1e-18) + x1:
            inside = not inside
    return inside


def open_designer(template):
    """Open (or raise) the designer of a template inside FreeCAD's MDI area."""
    key = (template.Document.Name, template.Name)
    w = _open.get(key)
    if w is not None:
        try:
            from Views import Mdi
            sub = Mdi.subwindow_of(w)
            if sub is not None:
                Mdi.activate(sub)
            else:
                w.show()
                w.raise_()
            return w
        except RuntimeError:
            _open.pop(key, None)
    w = TemplateDesigner(template)
    _open[key] = w
    from Views.ViewLayoutManager import _get_mdi_area
    mdi = _get_mdi_area()
    if mdi is not None:
        from Views import Mdi
        sub = Mdi.add(w)
        sub.setAttribute(Qt.WA_DeleteOnClose, True)
        sub.setWindowTitle(_tr("Template: %s") % template.Label)
        sub.show()
        w.show()
        mdi.setActiveSubWindow(sub)
    else:
        w.resize(1300, 800)
        w.show()
    QtCore.QTimer.singleShot(50, w.fit)
    w.canvas.setFocus()
    return w
