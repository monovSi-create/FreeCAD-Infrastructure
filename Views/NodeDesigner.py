# -*- coding: utf-8 -*-
# Infrastructure Workbench - Views/NodeDesigner.py
#
# The NODE DESIGNER of section templates (visual programming). Two modes,
# switched by Tab:
#   Nodes  the graph (Views/NodeCanvas.py, transparent) lies over the section
#          it builds, drawn in shades of grey and updated after every change;
#          the selected nodes highlight what they make
#   Test   the nodes are hidden: the section in colour, parameters (spin boxes
#          and sliders), the situation at a station and the behaviour check;
#          nothing typed here changes the template
# The template logic is pure (InfraSolids/Graph.py, GraphEdit.py); a rule
# template is converted to a graph on opening and written only on Save.
#
# Nodes mode: double click / right click on the empty canvas = add a node;
# drag from a port to a port = wire (drag off a wired input = unwire); double
# click an input = type its value; Del = delete; select several nodes and
# "Make custom node"; double click a custom node = edit it inside; middle
# button pans, wheel zooms the nodes, Ctrl+wheel zooms the section.
# "Draw points" hides the nodes so that points can be clicked and dragged on
# the section (each becomes a Point node).

from InfraI18n import tr as _tr
from InfraI18n import combo as _combo
import json
import os

import FreeCAD as App

from PySide2 import QtWidgets, QtCore, QtGui
from PySide2.QtCore import Qt, QPointF, QRectF
from PySide2.QtGui import QPen, QBrush, QColor, QFont

from InfraSolids import Assembly as AS
from InfraSolids import Graph as G
from InfraSolids import GraphEdit as GE
from InfraSolids import Layout
from InfraSolids import Targets as TG
from InfraSolids import TemplateEdit as TE
from Views.NodeCanvas import NodeView
from InfraSolids import PyNode as PY
from Views.TemplateDesigner import TemplateCanvas, _Scene, _fill_color, _fmt, _parse
from InfraSolids import DimUI as DU
import InfraUnits as IU
from Views.Widgets import NumberSpin, guard_delete_keys, DimSpin
from Views.SketchEditor import SketchEditor
from InfraSolids import Sketch as SK

MODE_DRAW, MODE_NODES, MODE_TEST = "draw", "nodes", "test"
TABS = (MODE_DRAW, MODE_NODES, MODE_TEST)
_PX = 9.0
_open = {}

# The Add menu: three groups, each split by what it works with. A node of a
# family (GraphEdit.FAMILIES) stands for all its modes.
ADD_MENU = (
    ("Creation", (
        ("Values", ("number", "param", "series", "context", "target")),
        ("Points", ("point", "meet", "to_surface", "points_row", "points_formula")),
        ("Figures", ("shape", "rect", "circle", "ring")),
        ("Along the axis", ("layout", "element")),
    )),
    ("Editing", (
        ("Points", ("move",)),
        ("Values and lists", ("math", "compare", "switch", "join", "filter")),
    )),
    ("Get information", (
        ("Points", ("coords",)),
        ("Lists", ("item", "count", "reduce")),
        ("Repeat", ("index",)),
    )),
)
EXTRA_MENU = ("python",)        # for advanced users, below the groups
DEMO_BLOCK = "Demo bolt"

# tooltips of the formula fields, by node type
FORMULA_TIPS = {
    "loop_while": "Condition on x (the current value), i (step number), a, b, parameters",
    "filter": "An item stays when this is true. x = the number, i = its index, a, b, parameters",
    "filter_points": "A point stays when this is true. pn, pz = its offset and height, i, a, b",
    "reduce": "New value of acc for every item. acc = the result so far, x = the number, i, a, b",
    "map": "New value of every item. x = the number, i = its index, a, b, parameters",
}
LOOP_TITLES = (("Repeat N times", "count"), ("For each item of a list", "each"),
               ("Repeat while an output is true", "while"))
EXAMPLES = (("Reinforced soil wall", "example_wall"),
            ("Tunnel with segmental lining", "example_tunnel"),
            ("Concrete girder bridge", "example_bridge"),
            ("Road on terrain", "example_road"),
            ("Footing with anchor bolts", "example_anchors"))
PREVIEW_LENGTH = 30.0
GREY_FILL = QColor(120, 120, 120, 55)
GREY_LINE = QColor(95, 95, 95)
GREY_POINT = QColor(130, 130, 130)
MARK = QColor(240, 140, 0)
GROUND = QColor(150, 100, 40)
NONE_TEXT = "(value)"


class PythonDialog(QtWidgets.QDialog):
    """Code and ports of a Python node. Applying the code is also the user's
    permission to run it on this computer."""

    def __init__(self, designer, node):
        super().__init__(designer)
        self.designer, self.nid = designer, node["id"]
        self.setWindowTitle(_tr("Python node"))
        self.resize(720, 520)
        v = QtWidgets.QVBoxLayout(self)
        f = QtWidgets.QFormLayout()
        v.addLayout(f)
        self.inputs = QtWidgets.QLineEdit(str(G.field(node, "inputs")))
        self.outputs = QtWidgets.QLineEdit(str(G.field(node, "outputs")))
        f.addRow(_tr("Inputs"), self.inputs)
        f.addRow(_tr("Outputs"), self.outputs)
        help_ = QtWidgets.QLabel(
            _tr("Ports are written as name:type, types: num, point, nums, points.\n"
            "In the code an input is a variable; a point is a pair (n, z), lists are lists.\n"
            "Assign every output to a variable of its name. Also available: math, the "
            "parameters of the template, s, grade, z.\n"
            "Example:  inputs  r:num, count:num   outputs  pts:points\n"
            "    pts = [(r * math.cos(k), r * math.sin(k)) for k in range(int(count))]"))
        help_.setStyleSheet("color: #555;")
        v.addWidget(help_)
        self.code = QtWidgets.QPlainTextEdit(str(G.field(node, "code") or ""))
        font = QFont("Consolas")
        font.setStyleHint(QFont.Monospace)
        font.setPointSize(10)
        self.code.setFont(font)
        self.code.setLineWrapMode(QtWidgets.QPlainTextEdit.NoWrap)
        self.code.setTabStopDistance(4 * QtGui.QFontMetricsF(font).horizontalAdvance(" "))
        v.addWidget(self.code, 1)
        warn = QtWidgets.QLabel(
            _tr("Python code has full access to this computer: files, programs, network. "
            "If the template came from somebody else, read the code first and allow it "
            "only if you understand it and trust the author."))
        warn.setWordWrap(True)
        warn.setStyleSheet("color: #a03000;")
        v.addWidget(warn)
        self.message = QtWidgets.QLabel("")
        self.message.setWordWrap(True)
        self.message.setStyleSheet("color: #c00000;")
        v.addWidget(self.message)
        bb = QtWidgets.QDialogButtonBox()
        ok = bb.addButton(_tr("Allow and apply"), QtWidgets.QDialogButtonBox.AcceptRole)
        ok.setAutoDefault(False)
        cancel = bb.addButton(QtWidgets.QDialogButtonBox.Cancel)
        cancel.setDefault(True)         # Enter in a port field must not allow code
        bb.accepted.connect(self.apply)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)

    def apply(self):
        error = self.designer.apply_python(self.nid, self.code.toPlainText(),
                                           self.inputs.text().strip(), self.outputs.text().strip())
        if error:
            self.message.setText(error)
        else:
            self.accept()


def library_folder():
    return os.path.join(App.getUserAppDataDir(), "InfraNodes")


class GeometryCanvas(TemplateCanvas):
    mm_template = True

    def mouseDoubleClickEvent(self, event):
        d = self._designer
        if event.button() == Qt.LeftButton and d.mode == MODE_DRAW \
                and d.sketch.double_click(event.pos()):
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


class LayoutStrip(QtWidgets.QWidget):
    """Test mode: what lies where along the axis, one row per layout; a click
    moves the station."""

    ROW = 15
    LEFT = 110

    def __init__(self, designer, parent=None):
        super().__init__(parent)
        self.designer = designer
        self.rows = []              # [(label, [(k, from, to)], continuous)]
        self.bands, self.boxes = [], []
        self._zrange = (-1.0, 1.0)
        self.length = PREVIEW_LENGTH
        self.station = 0.0
        self.setCursor(Qt.PointingHandCursor)

    def set_data(self, shapes, elements, length, station):
        groups = {}
        for item, is_element in [(sh, False) for sh in shapes] + [(e, True) for e in elements]:
            lay = item.get("layout")
            key = json.dumps([lay.get(k) for k in ("length", "step", "first", "count")]
                             + [is_element]) if lay else json.dumps(is_element)
            groups.setdefault(key, (lay, [], is_element))[1].append(item["name"])
        self.length, self.station = max(length, 0.1), station
        self.rows = []
        for lay, names, is_element in groups.values():
            label = names[0] if len(names) == 1 else "%s +%d" % (names[0], len(names) - 1)
            if is_element:          # ticks where the blocks stand
                half = self.length * 0.004
                spans = [(k, s - half, s + half)
                         for k, s in Layout.positions(lay, 0.0, self.length)]
            else:
                spans = Layout.spans(lay, 0.0, self.length)
            self.rows.append((label, spans, not lay and not is_element))
        self.update()

    SIDE = 120                      # height of the longitudinal view

    def set_side(self, bands, boxes):
        """Longitudinal view along the axis. bands = [(name, index, [runs])],
        a run = [(s, z_low, z_high)]; boxes = [(name, s, z_low, z_high, half_length)]."""
        self.bands, self.boxes = bands, boxes

    def wanted_height(self):
        return self.ROW * len(self.rows) + 18 + (self.SIDE if self.bands or self.boxes else 0)

    def _zy(self, z, top, height):
        lo, hi = self._zrange
        return top + height - (z - lo) / max(hi - lo, 1e-9) * height

    def _x(self, s):
        return self.LEFT + (self.width() - self.LEFT - 10) * s / self.length

    def paintEvent(self, event):
        p = QtGui.QPainter(self)
        p.fillRect(self.rect(), QColor(255, 255, 255, 232))
        p.setPen(QColor(150, 150, 150))
        p.drawRect(self.rect().adjusted(0, 0, -1, -1))
        p.setFont(QFont("Arial", 8))
        top0 = 0
        if self.bands or self.boxes:
            top0 = self.SIDE
            self._paint_side(p, 6, self.SIDE - 14)
        for row, (label, spans, continuous) in enumerate(self.rows):
            y = top0 + 3 + row * self.ROW
            p.setPen(QColor(40, 40, 40))
            p.drawText(QRectF(6, y, self.LEFT - 10, self.ROW), Qt.AlignVCenter,
                       p.fontMetrics().elidedText(label, Qt.ElideRight, self.LEFT - 10))
            color = QColor(120, 150, 190) if continuous else QColor(190, 120, 60)
            for k, a, b in spans:
                r = QRectF(self._x(a), y + 2, max(self._x(b) - self._x(a) - 1, 1.0), self.ROW - 4)
                p.fillRect(r, color.darker(112) if k % 2 else color)
        y = top0 + 3 + len(self.rows) * self.ROW
        p.setPen(QColor(90, 90, 90))
        p.drawText(QRectF(self.LEFT, y, 60, 14), Qt.AlignLeft, "0")
        p.drawText(QRectF(self.width() - 90, y, 80, 14), Qt.AlignRight, "%g m" % self.length)
        p.setPen(QPen(QColor(220, 30, 30), 1.5))
        x = self._x(min(max(self.station, 0.0), self.length))
        p.drawLine(QPointF(x, 1), QPointF(x, y))
        p.end()

    PALETTE = (QColor(150, 120, 190), QColor(120, 160, 120), QColor(190, 150, 90),
               QColor(110, 150, 190), QColor(190, 110, 130))

    def _paint_side(self, p, top, height):
        zs = [z for _n, _i, runs in self.bands for run in runs for _s, a, b in run for z in (a, b)]
        zs += [z for _n, _s, a, b, _h in self.boxes for z in (a, b)]
        lo, hi = (min(zs), max(zs)) if zs else (-1.0, 1.0)
        pad = max(hi - lo, 0.2) * 0.08
        self._zrange = (lo - pad, hi + pad)
        p.setPen(QColor(200, 200, 200))
        p.drawLine(QPointF(self.LEFT, self._zy(0.0, top, height)),
                   QPointF(self.width() - 10, self._zy(0.0, top, height)))
        p.setPen(QColor(40, 40, 40))
        p.drawText(QRectF(6, top, self.LEFT - 10, 14), Qt.AlignVCenter, "Along the axis")
        p.drawText(QRectF(6, top + 14, self.LEFT - 10, 14), Qt.AlignVCenter,
                   "z %.2f..%.2f" % (lo, hi))
        for name, idx, runs in self.bands:
            color = self.PALETTE[idx % len(self.PALETTE)]
            for run in runs:
                if len(run) < 2:
                    continue
                poly = [QPointF(self._x(s), self._zy(b, top, height)) for s, a, b in run]
                poly += [QPointF(self._x(s), self._zy(a, top, height)) for s, a, b in reversed(run)]
                p.setPen(QPen(color.darker(140), 1))
                p.setBrush(color)
                p.drawPolygon(QtGui.QPolygonF(poly))
        p.setBrush(Qt.NoBrush)
        for name, s, a, b, half in self.boxes:
            p.setPen(QPen(QColor(30, 110, 110), 1.5))
            x0, x1 = self._x(s - half), self._x(s + half)
            p.setBrush(QColor(30, 110, 110, 110))
            p.drawRect(QRectF(x0, self._zy(b, top, height), max(x1 - x0, 2.0),
                              max(self._zy(a, top, height) - self._zy(b, top, height), 2.0)))
        p.setBrush(Qt.NoBrush)

    def _pick(self, event):
        span = self.width() - self.LEFT - 10
        if span > 0:
            s = (event.pos().x() - self.LEFT) * self.length / span
            self.designer.set_station(round(min(max(s, 0.0), self.length), 2))

    def mousePressEvent(self, event):
        self._pick(event)

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.LeftButton:
            self._pick(event)


class _Stage(QtWidgets.QWidget):
    """The section with the node canvas over it (same rectangle)."""

    def __init__(self, canvas, nodes, strip):
        super().__init__()
        canvas.setParent(self)
        nodes.setParent(self)
        strip.setParent(self)
        self.canvas, self.nodes, self.strip = canvas, nodes, strip
        nodes.raise_()
        strip.raise_()
        strip.hide()

    def place_strip(self):
        # over the canvas, so that the section view keeps its size
        h = self.strip.wanted_height()
        self.strip.setGeometry(40, self.height() - h - 26, self.width() - 80, h)

    def resizeEvent(self, event):
        self.canvas.setGeometry(self.rect())
        self.nodes.setGeometry(self.rect())
        self.place_strip()
        super().resizeEvent(event)


class NodeDesigner(QtWidgets.QWidget):
    def __init__(self, template, parent=None):
        super().__init__(parent)
        guard_delete_keys(self)
        from InfraSolids import SectionTemplate as ST
        self.template = template
        raw = ST.read_assembly(template)
        converted = raw.get("graph") is None and bool(raw.get("steps"))
        self.asm = GE.normalized(raw)
        self._saved = json.dumps(self.asm, sort_keys=True)
        self._undo, self._redo = [], []
        self.dirty = False
        self.mode = MODE_NODES
        self._back = MODE_NODES         # where Tab returns to from the test
        self.sketch = SketchEditor(self)
        self.target_lines = {}          # test: target -> drawn ground [(n, z)]
        self.ground_draw = None         # test: target whose line is being drawn
        self._target_drag = None
        self.scope = []                 # stack of group names being edited
        self.draw_points = False
        self.selected = []              # node ids
        self.sel_point = None
        self.overrides = {}             # test mode parameter values
        self.context = {"s": 0.0, "grade": 0.0, "z": 0.0}
        self.result = None
        self.test_length = None         # test mode: length shown along the axis
        self._s_spin = None
        self.along = None               # name of the profile to test along
        self.assigned = {}              # target -> (object name, sub)
        self.target_values = {}         # target -> test value
        self._sources = None
        self._fns = {}                  # target -> fn(n) of the last evaluation
        self._blocks = {}               # block name -> local shape or None
        self._drag = None
        self._press = None
        self._filling = False
        self._timer = QtCore.QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.refresh)
        self.setWindowTitle(_tr("Template: %s") % template.Label)
        self._build_ui()
        self._tabs.setCurrentIndex(TABS.index(self.mode))
        self.refresh()
        # drawing is the main way: a new or a drawn template opens there
        if not SK.is_empty(self.asm.get("sketch")) or not self.asm["graph"]["nodes"]:
            self.set_mode(MODE_DRAW)
        else:
            self._sketch_bar.setVisible(False)
        QtCore.QTimer.singleShot(60, self.fit_all)
        if converted:
            self.set_status(_tr("This rule template is shown as nodes. It is rewritten only when you press Save."))

    @property
    def scope_name(self):
        return self.scope[-1] if self.scope else None

    # ================================================================ UI
    def _build_ui(self):
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(2, 2, 2, 2)
        lay.setSpacing(2)

        top = QtWidgets.QHBoxLayout()
        self._tabs = QtWidgets.QTabBar()
        self._tabs.addTab(_tr("Drawing"))
        self._tabs.addTab(_tr("Nodes"))
        self._tabs.addTab(_tr("Test"))
        self._tabs.setToolTip(_tr("Tab on the canvas switches the mode"))
        self._tabs.currentChanged.connect(lambda i: self.set_mode(TABS[i]))
        top.addWidget(self._tabs)
        self._up = QtWidgets.QPushButton(_tr("Back"))
        self._up.setToolTip(_tr("Leave the custom node"))
        self._up.clicked.connect(self.leave_group)
        top.addWidget(self._up)
        self._crumb = QtWidgets.QLabel()
        self._crumb.setStyleSheet("color: #555; padding-left: 8px;")
        top.addWidget(self._crumb, 1)
        b = QtWidgets.QPushButton(_tr("Save"))
        b.setToolTip(_tr("Write the template to the document (Ctrl+S); solids built from it are rebuilt"))
        b.clicked.connect(self.save)
        top.addWidget(b)
        lay.addLayout(top)

        tb = QtWidgets.QToolBar()
        self._add_button = QtWidgets.QToolButton()
        self._add_button.setText(_tr("Add node"))
        self._add_button.setPopupMode(QtWidgets.QToolButton.InstantPopup)
        menu = QtWidgets.QMenu(self)
        menu.aboutToShow.connect(lambda m=menu: self._fill_add_menu(m, None))
        self._add_button.setMenu(menu)
        self._add_action = tb.addWidget(self._add_button)
        self._act_group = tb.addAction(_tr("Make custom node"), lambda: self.make_custom())
        self._act_group.setToolTip(_tr("Collapse the selected nodes into one node that can be "
                                   "repeated and saved to the library"))
        self._act_draw = tb.addAction(_tr("Draw points"))
        self._act_draw.setCheckable(True)
        self._act_draw.setToolTip(_tr("Hide the nodes and click points on the section"))
        self._act_draw.toggled.connect(self.set_draw)
        tb.addSeparator()
        self._act_undo = tb.addAction(_tr("Undo"), self.undo)
        self._act_redo = tb.addAction(_tr("Redo"), self.redo)
        tb.addSeparator()
        tb.addAction(_tr("Fit section"), self.fit)
        self._act_fit_nodes = tb.addAction(_tr("Fit nodes"), lambda: self.nodes.fit())
        lay.addWidget(tb)
        self._sketch_bar = self.sketch.toolbar()
        lay.addWidget(self._sketch_bar)

        split = QtWidgets.QSplitter(Qt.Horizontal)
        self._left = QtWidgets.QStackedWidget()
        self._left.addWidget(self._build_params())
        self._test_scroll = QtWidgets.QScrollArea()
        self._test_scroll.setWidgetResizable(True)
        self._left.addWidget(self._test_scroll)
        split.addWidget(self._left)
        self._scene = _Scene(self)
        self.canvas = GeometryCanvas(self._scene, self)
        self.nodes = NodeView(self)
        self.strip = LayoutStrip(self)
        self._stage = _Stage(self.canvas, self.nodes, self.strip)
        split.addWidget(self._stage)
        right = QtWidgets.QWidget()
        rv = QtWidgets.QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)
        self._props_scroll = QtWidgets.QScrollArea()
        self._props_scroll.setWidgetResizable(True)
        rv.addWidget(self._props_scroll, 3)
        gp = QtWidgets.QGroupBox(_tr("Problems"))
        pl = QtWidgets.QVBoxLayout(gp)
        self._problems = QtWidgets.QListWidget()
        self._problems.setWordWrap(True)
        self._problems.itemClicked.connect(self._on_problem)
        pl.addWidget(self._problems)
        rv.addWidget(gp, 1)
        split.addWidget(right)
        split.setStretchFactor(1, 1)
        split.setCollapsible(1, False)
        self._split = split
        self._sized = False
        # Tab anywhere in the window: the test and back to the tab used before
        sc = QtWidgets.QShortcut(QtGui.QKeySequence(Qt.Key_Tab), self)
        sc.setContext(Qt.WidgetWithChildrenShortcut)
        sc.activated.connect(self._tab_pressed)
        self._tab_shortcut = sc
        lay.addWidget(split, 1)
        self._status = QtWidgets.QLabel()
        self._status.setStyleSheet("padding: 2px 6px;")
        lay.addWidget(self._status)

    def _build_params(self):
        w = QtWidgets.QWidget()
        v = QtWidgets.QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        gp = QtWidgets.QGroupBox(_tr("Parameters"))
        gl = QtWidgets.QVBoxLayout(gp)
        self._params = QtWidgets.QTableWidget(0, 6)
        self._params.setHorizontalHeaderLabels([_tr("Name"), _tr("Value"), _tr("Min"), _tr("Max"),
                                                _tr("Description"), DU.unit()])
        self._params.verticalHeader().setVisible(False)
        self._params.horizontalHeader().setStretchLastSection(False)
        for c, width in ((0, 80), (1, 60), (2, 46), (3, 46), (4, 90), (5, 30)):
            self._params.setColumnWidth(c, width)
        self._params.itemChanged.connect(self._on_param_edited)
        gl.addWidget(self._params)
        row = QtWidgets.QHBoxLayout()
        for text, fn in ((_tr("Add"), lambda: self.add_param()), (_tr("Delete"), lambda: self.delete_param())):
            b = QtWidgets.QPushButton(text)
            b.clicked.connect(fn)
            row.addWidget(b)
        row.addStretch(1)
        gl.addLayout(row)
        v.addWidget(gp, 3)
        gp = QtWidgets.QGroupBox(_tr("Targets (objects are chosen per solid)"))
        gl = QtWidgets.QVBoxLayout(gp)
        self._targets = QtWidgets.QTableWidget(0, 4)
        self._targets.setHorizontalHeaderLabels([_tr("Name"), _tr("Type"), _tr("Default"), _tr("Description")])
        self._targets.verticalHeader().setVisible(False)
        self._targets.horizontalHeader().setStretchLastSection(True)
        for c, width in enumerate((72, 90, 52)):
            self._targets.setColumnWidth(c, width)
        self._targets.itemChanged.connect(self._on_target_edited)
        gl.addWidget(self._targets)
        row = QtWidgets.QHBoxLayout()
        for text, fn in ((_tr("Add"), lambda: self.add_target()),
                         (_tr("Delete"), lambda: self.delete_target())):
            b = QtWidgets.QPushButton(text)
            b.clicked.connect(fn)
            row.addWidget(b)
        row.addStretch(1)
        gl.addLayout(row)
        v.addWidget(gp, 2)
        return w

    def showEvent(self, event):
        super().showEvent(event)
        if not self._sized:
            self._sized = True
            w = max(self.width(), 900)
            self._split.setSizes([310, max(w - 310 - 310, 300), 310])
            QtCore.QTimer.singleShot(80, self.fit_all)

    # ============================================================ history
    def push(self, new_asm, message=""):
        self._undo.append(json.dumps(self.asm))
        if len(self._undo) > 200:
            self._undo.pop(0)
        self._redo = []
        self.asm = new_asm
        self._after_change()
        if message:
            self.set_status(message)

    def _edit(self, fn, message=""):
        """push(fn()) reporting a refused operation in the status line."""
        try:
            new = fn()
        except (GE.EditError, TE.EditError, KeyError, ValueError) as e:
            self.set_status(str(e))
            self.refresh_later()
            return False
        self.push(new, message)
        return True

    def undo(self):
        if self._undo:
            self._redo.append(json.dumps(self.asm))
            self.asm = json.loads(self._undo.pop())
            self._after_change()

    def redo(self):
        if self._redo:
            self._undo.append(json.dumps(self.asm))
            self.asm = json.loads(self._redo.pop())
            self._after_change()

    def _after_change(self):
        self.scope = [g for g in self.scope if g in self.asm.get("groups", {})]
        ids = {n["id"] for n in G.scope_of(self.asm, self.scope_name)["nodes"]}
        self.selected = [i for i in self.selected if i in ids]
        self.dirty = json.dumps(self.asm, sort_keys=True) != self._saved
        self.refresh_later()

    def refresh_later(self):
        # widgets and graphics items must not be rebuilt inside their own events
        self._timer.start(0)

    # ============================================================ evaluate
    def evaluate(self):
        over = self.overrides if self.mode == MODE_TEST else None
        self.result = AS.evaluate(self.asm, self.full_context(), over)
        return self.result

    def base_profile(self):
        try:
            o = self.template.Document.getObject(self.along) if self.along else None
            return o if o is not None and o.ParentAxis is not None else None
        except (AttributeError, RuntimeError, ReferenceError):
            return None

    def station_shift(self):
        base = self.base_profile()
        return float(getattr(base.ParentAxis, "StartStation", 0.0)) if base else 0.0

    def full_context(self):
        """The situation at the station, plus the target functions."""
        ctx = dict(self.context)
        fns = {}
        decls = self.asm.get("targets") or {}
        base = self.base_profile()
        if base is not None:
            from InfraSolids import PathFrames as PF
            from InfraSolids import SolidFeatures as SF
            from InfraSolids import TargetSources as TS
            try:
                frame = PF.profile_frames_at(base, [self.context["s"]])[0]
                ctx = SF._frame_context(base, frame)
                if self._sources is None:
                    doc = self.template.Document
                    got = {n: (doc.getObject(o), sub) for n, (o, sub) in self.assigned.items()}
                    self._sources = TS.Sources(got, decls)
                self._sources.decls = decls
                fns = self._sources.at(base, frame)
            except Exception as e:
                self.set_status(_tr("Profile / target: %s") % e)
        if self.mode == MODE_TEST:
            for name, line in self.target_lines.items():
                if len(line) > 1 and name in decls and name not in self.assigned:
                    fns[name] = lambda n, pts=sorted(line): _along(pts, n)
        for name, value in self.target_values.items():
            if name in decls and name not in fns:
                fns[name] = lambda _n, v=value: v
        self._fns = fns
        ctx["targets"] = fns
        return ctx

    def set_along(self, name):
        self.along = name or None
        self.test_length = None
        self._sources = None
        base = self.base_profile()
        if base is not None:
            self.context["s"] = min(self.context["s"], float(base.ParentAxis.TotalLength))
        self._build_test()
        self.refresh()

    def assign_target(self, name, obj_name, sub=""):
        if obj_name:
            self.assigned[name] = (obj_name, sub)
        else:
            self.assigned.pop(name, None)
        self._sources = None
        self.refresh_later()

    def set_target_value(self, name, value):
        self.target_values[name] = value
        self.refresh_later()

    def refresh(self):
        self._timer.stop()
        r = self.evaluate()
        if self.sel_point not in r["points"]:
            self.sel_point = None
        self._filling = True
        try:
            if self.mode == MODE_DRAW:
                self.sketch.solve()
                self._fill_params()
                self._fill_targets()
                self._fill_sketch_props()
            elif self.mode == MODE_NODES:
                self._fill_params()
                self._fill_targets()
                self._fill_props()
                self.nodes.show_graph(self.asm, self.scope_name, r.get("node_errors", {}),
                                      self.selected)
            else:
                self._fill_results()
        finally:
            self._filling = False
        self._fill_problems()
        self._update_strip()
        self._update_bar()
        self.redraw()

    def preview_length(self):
        if self.test_length:
            return self.test_length
        base = self.base_profile()
        if base is not None:
            return float(base.ParentAxis.TotalLength)
        try:
            return float((self.asm.get("view") or {}).get("length")) or PREVIEW_LENGTH
        except (TypeError, ValueError):
            return PREVIEW_LENGTH

    def placed_shapes(self):
        """[(shape, points at the current station, present there)]."""
        out = []
        s = self.context["s"]
        for sh in self.result["shapes"]:
            lay = sh.get("layout")
            if not lay:
                out.append((sh, sh["points"], True))
                continue
            piece = Layout.piece_at(lay, s, 0.0, self.preview_length())
            try:
                pts = Layout.placed(sh, piece[0] if piece else 0,
                                    (piece[1] if piece else s) + self.station_shift())
            except AS.ExprError:
                pts = sh["points"]
            out.append((sh, pts, piece is not None))
        return out

    def laid_out(self):
        r = self.result or {}
        return any(x.get("layout") for x in r.get("shapes", []) + r.get("elements", []))

    def block_shape(self, name):
        if name not in self._blocks:
            from InfraSolids import Elements as EL
            blk = EL.find_block(self.template.Document, name)
            self._blocks[name] = None if blk is None else EL.block_shape(blk)
        return self._blocks[name]

    def placed_elements(self):
        """[(element, n, dz, angle, present at this station)]."""
        out = []
        s = self.context["s"]
        for el in self.result.get("elements", []):
            lay = el.get("layout")
            k, here, present = 0, s, True
            if lay:
                got = Layout.positions(lay, 0.0, self.preview_length())
                reach = max(float(lay.get("length") or 0.0) / 2.0, 0.25)
                near = min(got, key=lambda p: abs(p[1] - s)) if got else None
                present = near is not None and abs(near[1] - s) <= reach + 1e-9
                if near is not None:
                    k, here = near
            try:
                roll = Layout.roll_angle(lay, k, here + self.station_shift()) if lay else 0.0
            except AS.ExprError:
                roll = 0.0
            pivot = (lay.get("pivot") if lay else None) or (0.0, 0.0)
            for (n, dz), angle in zip(Layout.rotate(el["points"], roll, pivot), el["angles"]):
                out.append((el, n, dz, angle + roll, present))
        return out

    def block_choices(self):
        """[(label, name, palette entry or None)]: blocks of the document, then
        the palette blocks that are not in it yet."""
        from InfraBlocks import Blocks as B
        from InfraBlocks import Library as L
        out = [(B.block_title(d), B.block_title(d), None)
               for d in B.definitions(self.template.Document)]
        have = {c[1] for c in out}
        for e in L.load_entries():
            title = e.get("title") or e.get("object")
            if title not in have:
                out.append(("%s  (palette)" % title, title, e))
        return out

    def choose_block(self, nid, name, entry=None):
        """Put a block into a node; a palette block is copied into the document."""
        if entry is not None:
            from InfraBlocks import Blocks as B
            from InfraBlocks import Library as L
            doc = self.template.Document
            try:
                blk = L.resolve(entry)
                if blk is None:
                    raise ValueError("the palette file no longer has this block")
                doc.openTransaction("Import block")
                name = B.block_title(B.import_definition(blk, doc))
                doc.commitTransaction()
            except Exception as e:
                self.set_status(_tr("Block: %s") % e)
                return False
        self._blocks = {}
        return self.set_field(nid, "block", name)

    def demo_block(self):
        """A bolt for the example: a 40 mm rod standing 600 mm up."""
        from InfraSolids import Elements as EL
        from InfraBlocks import Blocks as B
        doc = self.template.Document
        if EL.find_block(doc, DEMO_BLOCK) is None:
            doc.openTransaction("Demo block")
            rod = doc.addObject("Part::Cylinder", "DemoBolt")
            rod.Radius, rod.Height = 20.0, 600.0
            rod.Label = DEMO_BLOCK
            B.make_block(rod, DEMO_BLOCK, material="Steel-Generic", unit="mm")
            doc.recompute()
            try:
                rod.ViewObject.Visibility = False
            except Exception:
                pass
            doc.commitTransaction()
        self._blocks = {}

    SIDE_SAMPLES = 60

    def side_data(self):
        """The construction along the axis: for every contour the vertical
        extent at sampled stations (runs split at joints), and the blocks."""
        length = self.preview_length()
        n = self.SIDE_SAMPLES
        stations = sorted({round(length * i / n, 4) for i in range(n + 1)})
        for sh in self.result["shapes"]:
            lay = sh.get("layout")
            if lay:
                for _k, a, b in Layout.spans(lay, 0.0, length):
                    stations += [a, b - 1e-4] if b - a > 2e-4 else [a]
        stations = sorted(set(round(x, 4) for x in stations if 0.0 <= x <= length))
        runs, names = {}, []
        for s in stations:
            ctx = dict(self.context)
            ctx["s"] = s + self.station_shift()
            try:
                r = AS.evaluate(self.asm, ctx, self.overrides if self.mode == MODE_TEST else None)
            except Exception:
                continue
            seen = set()
            for sh in r["shapes"]:
                lay = sh.get("layout")
                piece = Layout.piece_at(lay, s, 0.0, length) if lay else (0, 0.0, length)
                if piece is None or not sh["points"]:
                    continue
                if sh["name"] not in names:
                    names.append(sh["name"])
                try:
                    pts = Layout.placed(sh, piece[0], piece[1] + self.station_shift()) if lay \
                        else sh["points"]
                except AS.ExprError:
                    pts = sh["points"]
                zs = [p[1] for p in pts]
                cur = runs.setdefault(sh["name"], [])
                if not cur or cur[-1][2] != piece[0]:
                    cur.append([[], None, piece[0]])
                cur[-1][0].append((s, min(zs), max(zs)))
                seen.add(sh["name"])
        bands = [(nm, names.index(nm), [r[0] for r in runs[nm]]) for nm in names]
        boxes = []
        for el in self.result.get("elements", []):
            shape = self.block_shape(el["block"])
            if shape is None or shape.isNull():
                continue
            from InfraSolids import Elements as EL
            for _k, s in Layout.positions(el.get("layout"), 0.0, length):
                for (nn, dz), ang in zip(el["points"], el["angles"]):
                    box = shape.BoundBox
                    out = EL.section_outline(shape, ang, el["yaw"], el["facing"])
                    zz = [dz + q[1] for q in out] or [dz]
                    boxes.append((el["name"], s, min(zz), max(zz),
                                  max(box.XLength, box.YLength) / 2.0))
        return bands, boxes

    def _update_strip(self):
        shapes = self.result["shapes"]
        show = self.mode == MODE_TEST and (self.laid_out() or bool(shapes))
        if show:
            self.strip.set_side(*self.side_data())
            self.strip.set_data(shapes, self.result.get("elements", []),
                                self.preview_length(), self.context["s"])
            self._stage.place_strip()
        self.strip.setVisible(show)

    def set_station(self, s):
        if self._s_spin is not None:
            self._s_spin.setValue(s)

    def _update_bar(self):
        groups = self.asm.get("groups", {})
        path = [self.template.Label] + [groups[g].get("title", g) for g in self.scope]
        text = "  >  ".join(path) + (_tr("   (not saved)") if self.dirty else "")
        if self.laid_out():
            # dashed contours are the ones that have no piece at this station
            text += _tr("      section at station %g m") % self.context["s"]
        self._crumb.setText(text)
        nodes_mode = self.mode == MODE_NODES
        self._up.setVisible(nodes_mode and bool(self.scope))
        self._add_button.setEnabled(nodes_mode and not self.draw_points)
        self._act_group.setEnabled(nodes_mode and not self.draw_points and bool(self.selected))
        self._act_draw.setEnabled(nodes_mode)
        for act in (self._act_group, self._act_draw, self._act_fit_nodes):
            act.setVisible(nodes_mode)
        self._add_action.setVisible(nodes_mode)
        self._act_fit_nodes.setEnabled(nodes_mode and not self.draw_points)
        self._act_undo.setEnabled(bool(self._undo))
        self._act_redo.setEnabled(bool(self._redo))

    def set_status(self, text):
        self._status.setText(text)

    # ============================================================ modes
    def set_mode(self, mode):
        if mode == self.mode:
            return
        if self.draw_points:
            self._act_draw.setChecked(False)
        if self.mode == MODE_DRAW:
            self.sketch.cancel()
        if mode == MODE_TEST:
            self._back = self.mode
        self.ground_draw = None
        self.mode = mode
        self._sources = None            # surfaces may have been edited meanwhile
        self._tabs.blockSignals(True)
        self._tabs.setCurrentIndex(TABS.index(mode))
        self._tabs.blockSignals(False)
        self._left.setCurrentIndex(1 if mode == MODE_TEST else 0)
        self.nodes.setVisible(mode == MODE_NODES)
        self._sketch_bar.setVisible(mode == MODE_DRAW)
        if mode == MODE_DRAW:
            self.scope = []
            self.selected = []
        if mode == MODE_TEST:
            self._build_test()
        # the section keeps its pan and zoom: all modes show one view
        self.refresh()
        (self.nodes if mode == MODE_NODES else self.canvas).setFocus()
        self.set_status({
            MODE_DRAW: _tr("Drawing: draw the section, then fix its sizes. Tab = test."),
            MODE_NODES: _tr("Nodes. Tab = test the construction."),
            MODE_TEST: _tr("Test: values here do not change the template. Tab = back."),
        }[mode])

    def toggle_mode(self):
        self.set_mode(self._back if self.mode == MODE_TEST else MODE_TEST)

    def set_draw(self, on):
        on = bool(on) and self.mode == MODE_NODES
        self.draw_points = on
        if on:
            self.scope = []
            self.selected = []
        self.nodes.setVisible(self.mode == MODE_NODES and not on)
        self.refresh()
        if on:
            self.canvas.setFocus()
            self.set_status(_tr("Draw points: click = a point on the selected one (Esc = from the "
                            "origin), drag = move it. Press 'Draw points' again for the nodes."))

    # ============================================================ node events
    def on_selection(self, ids):
        if ids == self.selected:
            return
        self.selected = ids
        self.refresh_later()

    def on_connect(self, src, out, dst, inp):
        self._edit(lambda: GE.connect(self.asm, self.scope_name, src, out, dst, inp))

    def on_disconnect(self, dst, inp):
        self._edit(lambda: GE.disconnect(self.asm, self.scope_name, dst, inp))

    def on_nodes_moved(self, positions):
        self.push(GE.move_nodes(self.asm, self.scope_name, positions))

    def on_delete(self, ids, wires):
        if not ids and not wires:
            return

        def fn():
            a = self.asm
            for w in wires:
                a = GE.disconnect(a, self.scope_name, w[2], w[3])
            return GE.delete_nodes(a, self.scope_name, ids)
        self._edit(fn, _tr("Deleted."))

    def on_node_double(self, nid):
        node = G.node_by_id(G.scope_of(self.asm, self.scope_name), nid)
        if node is not None and node["type"] == "group":
            self.enter_group(node["fields"].get("group"))
        elif node is not None and node["type"] == "python":
            QtCore.QTimer.singleShot(0, lambda: self.edit_python(nid))

    def on_input_double(self, nid, port):
        graph = G.scope_of(self.asm, self.scope_name)
        node = G.node_by_id(graph, nid)
        ins, _outs = G.ports(self.asm, node, self.scope_name)
        spec = next((p for p in ins if p[0] == port), None)
        if spec is None or spec[1] != G.NUM or G.wire_into(graph, nid, port):
            return
        text, ok = QtWidgets.QInputDialog.getText(
            self, _tr("Input %s") % port, _tr("Number or expression (empty = default):"),
            text=str(self._shown(node.get("values", {}).get(port, ""),
                                 DU.port_kind(self.asm, self.scope_name, node, port))))
        if ok:
            self.type_input(nid, port, text)

    def _shown(self, value, kind):
        """A stored value as the designer shows it (lengths in mm)."""
        if value is None or value == "" or kind != DU.LEN:
            return value
        return DU.show(self.asm, value, kind)

    def _stored(self, text, kind):
        """A typed text as the template keeps it (lengths in metres)."""
        value = _parse(text)
        if value is None or kind != DU.LEN:
            return value
        return DU.read(self.asm, value, kind)

    def type_input(self, nid, port, text):
        """set_input for a text typed by the user (mm)."""
        node = G.node_by_id(G.scope_of(self.asm, self.scope_name), nid)
        value = self._stored(text, DU.port_kind(self.asm, self.scope_name, node, port))
        return self.set_input(nid, port, "" if value is None else str(value))

    def type_field(self, nid, name, text):
        node = G.node_by_id(G.scope_of(self.asm, self.scope_name), nid)
        value = self._stored(text, DU.field_kind(self.asm, self.scope_name, node, name))
        return "" if value is None else value

    def set_input(self, nid, port, text):
        return self._edit(lambda: GE.set_value(self.asm, self.scope_name, nid, port, _parse(text)))

    def set_field(self, nid, name, value):
        return self._edit(lambda: GE.set_field(self.asm, self.scope_name, nid, name, value))

    def edit_python(self, nid):
        node = G.node_by_id(G.scope_of(self.asm, self.scope_name), nid)
        if node is not None and node["type"] == "python":
            PythonDialog(self, node).exec_()

    def apply_python(self, nid, code, inputs, outputs):
        """Put code into a Python node and allow it here. '' or the problem."""
        try:
            new = GE.set_python(self.asm, self.scope_name, nid, code, inputs, outputs)
            PY.allow(code)
        except (GE.EditError, PY.PyNodeError, OSError) as e:
            return str(e)
        self.push(new, _tr("The code is applied and allowed on this computer."))
        # solids of the saved template may have been waiting for the permission
        from InfraSolids import SectionTemplate as ST
        users = ST.users(self.template)
        if users:
            for o in users:
                o.touch()
            self.template.Document.recompute()
        return ""

    def enter_group(self, gname):
        if gname in self.asm.get("groups", {}):
            self.scope.append(gname)
            self.selected = []
            self.refresh()
            self.nodes.fit()

    def leave_group(self):
        if self.scope:
            self.scope.pop()
            self.selected = []
            self.refresh()
            self.nodes.fit()

    def add_node(self, ntype, pos=None):
        if pos is None:
            pos = self.nodes.center_pos()
        box = {}

        def fn():
            a, box["id"] = GE.add_node(self.asm, self.scope_name, ntype, (pos.x(), pos.y()))
            return a
        if self._edit(fn):
            self.selected = [box["id"]]
            return box["id"]
        return None

    def add_library(self, data, pos=None):
        if pos is None:
            pos = self.nodes.center_pos()
        box = {}

        def fn():
            a, gname = GE.import_group(self.asm, data)
            a, nid = GE.add_node(a, self.scope_name, "group", (pos.x(), pos.y()),
                                 fields={"group": gname, "carry": {}})
            box["id"] = nid
            return a
        if self._edit(fn, _tr("Added from the library.")):
            self.selected = [box["id"]]
            return box["id"]
        return None

    def load_example(self, builder="example_mse_wall"):
        if self.asm["graph"]["nodes"]:
            ans = QtWidgets.QMessageBox.question(
                self, _tr("Example"), _tr("Replace the current template with the example? (Undo brings it back)"))
            if ans != QtWidgets.QMessageBox.Yes:
                return
        self.scope, self.selected = [], []
        self.test_length = None
        if builder == "example_anchors":
            self.demo_block()
        self.push(getattr(GE, builder)(), _tr("Example loaded. Double click a custom node to see "
                                          "inside; Tab = test the construction."))
        QtCore.QTimer.singleShot(30, self.fit_all)

    def make_custom(self, title=None):
        if not self.selected:
            self.set_status(_tr("Select the nodes first (drag a box around them)."))
            return
        if title is None:
            title, ok = QtWidgets.QInputDialog.getText(self, _tr("Make custom node"), _tr("Name:"),
                                                       text=_tr("Custom node"))
            if not ok:
                return
        box = {}

        def fn():
            a, box["id"] = GE.make_group(self.asm, self.scope_name, self.selected,
                                         title.strip() or _tr("Custom node"))
            return a
        if self._edit(fn, _tr("Custom node made. Set 'count' to repeat it.")):
            self.selected = [box["id"]]

    def save_to_library(self, gname):
        try:
            path = GE.save_to_library(library_folder(), self.asm, gname)
        except (OSError, KeyError) as e:
            self.set_status(_tr("Library: %s") % e)
            return
        self.set_status(_tr("Saved to the library: %s") % path)

    def _fill_add_menu(self, menu, pos):
        menu.clear()
        def entry(target, t):
            fam = GE.family_of(t)
            title = fam[0] if fam else G.NODE_TYPES[t][0]
            target.addAction(_tr(title), lambda t=t: self.add_node(t, pos))

        for title, sections in ADD_MENU:
            sub = menu.addMenu(_tr(title))
            for section, types in sections:
                if sub.actions():
                    sub.addSeparator()
                sub.addAction(_tr(section).upper()).setEnabled(False)
                for t in types:
                    entry(sub, t)
        for t in EXTRA_MENU:
            entry(menu, t)
        lib = menu.addMenu(_tr("Library (custom nodes)"))
        items = GE.library(library_folder())
        for title, data in items:
            lib.addAction(title, lambda d=data: self.add_library(d, pos))
        if not items:
            lib.addAction(_tr("(empty - select a custom node and save it)")).setEnabled(False)
        here = self.asm.get("groups", {})
        if here:
            own = menu.addMenu(_tr("Custom nodes of this template"))
            for gname, g in here.items():
                own.addAction(g.get("title", gname), lambda n=gname: self.add_library(
                    GE.export_group(self.asm, n), pos))
        menu.addSeparator()
        examples = menu.addMenu(_tr("Examples"))
        for title, builder in EXAMPLES:
            examples.addAction(_tr(title), lambda b=builder: self.load_example(b))

    def on_canvas_menu(self, scene_pos, global_pos):
        menu = QtWidgets.QMenu(self)
        self._fill_add_menu(menu, scene_pos)
        if self.selected:
            menu.addSeparator()
            menu.addAction(_tr("Make custom node..."), lambda: self.make_custom())
            menu.addAction(_tr("Delete selected"), lambda: self.on_delete(self.selected, []))
        menu.exec_(global_pos)

    def zoom_geometry(self, factor):
        self.canvas.scale(factor, factor)

    # ============================================================ parameters
    def _fill_params(self):
        params = self.asm.get("params") or {}
        self._params.setRowCount(len(params))
        kinds = DU.param_kinds(self.asm)
        for r, name in enumerate(params):
            spec = TE.param_spec(self.asm, name)
            shown = [_fmt(self._shown(spec[key], kinds[name])) for key in ("value", "min", "max")]
            vals = [name] + shown + [spec["desc"] or ""]
            for c, text in enumerate(vals):
                it = QtWidgets.QTableWidgetItem(text)
                it.setData(Qt.UserRole, name)
                self._params.setItem(r, c, it)
            it = QtWidgets.QTableWidgetItem()
            it.setData(Qt.UserRole, name)
            it.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if kinds[name] == DU.LEN else Qt.Unchecked)
            it.setToolTip(_tr("Checked: a length, shown in mm. Unchecked: a plain number "
                              "(count, slope, angle)"))
            self._params.setItem(r, 5, it)

    def _on_param_edited(self, item):
        if self._filling:
            return
        name, col, text = item.data(Qt.UserRole), item.column(), item.text().strip()

        kind = DU.param_kinds(self.asm).get(name, DU.LEN)

        def fn():
            if col == 0:
                return GE.rename_param(self.asm, name, text)
            if col == 5:
                return TE.set_param_unit(self.asm, name, item.checkState() == Qt.Checked,
                                         DU.factor(), GE.param_users(self.asm, name) > 0)
            if col == 1:
                return TE.set_param(self.asm, name,
                                    value=self._stored(text, kind) if text else 0.0)
            spec = TE.param_spec(self.asm, name)
            if col == 4:
                return TE.set_param(self.asm, name, desc=text)
            v = self._stored(text, kind)
            if v is not None and not isinstance(v, float):
                raise GE.EditError("min / max must be numbers")
            return TE.set_param(self.asm, name, spec["value"], v if col == 2 else spec["min"],
                                v if col == 3 else spec["max"], spec["desc"], keep=False)
        self._edit(fn, _tr("Parameter %s changed.") % name)

    def add_param(self, name=None, value=1.0):
        name = name or TE.unique_name((self.asm.get("params") or {}).keys(), "p")
        self._edit(lambda: TE.set_param_unit(TE.set_param(self.asm, name, value), name, True),
                   _tr("Parameter %s added: type its name into a node input.") % name)

    def delete_param(self, name=None):
        if name is None:
            it = self._params.currentItem()
            name = it.data(Qt.UserRole) if it is not None else None
        if not name:
            return
        users = GE.param_users(self.asm, name)
        if users:
            ans = QtWidgets.QMessageBox.question(
                self, _tr("Delete parameter"),
                _tr("%d node(s) use %s and will report errors. Delete anyway?") % (users, name))
            if ans != QtWidgets.QMessageBox.Yes:
                return
        self._edit(lambda: TE.delete_param(self.asm, name), _tr("Parameter %s deleted.") % name)

    def _fill_targets(self):
        targets = self.asm.get("targets") or {}
        self._targets.setRowCount(len(targets))
        for r, (name, decl) in enumerate(targets.items()):
            for c, text in ((0, name), (2, _fmt(self._shown(decl.get("default", 0.0), DU.LEN))),
                            (3, decl.get("desc", ""))):
                it = QtWidgets.QTableWidgetItem(text)
                it.setData(Qt.UserRole, name)
                self._targets.setItem(r, c, it)
            combo = _combo()
            combo.addItems(list(TG.TYPES))
            combo.setCurrentText(decl.get("type", "surface"))
            combo.activated.connect(lambda _i, c=combo, n=name: self._edit(
                lambda: GE.set_target(self.asm, n, kind=c.currentText())))
            self._targets.setCellWidget(r, 1, combo)

    def _on_target_edited(self, item):
        if self._filling:
            return
        name, col, text = item.data(Qt.UserRole), item.column(), item.text().strip()

        def fn():
            if col == 0:
                return GE.rename_target(self.asm, name, text)
            if col == 2:
                return GE.set_target(self.asm, name,
                                     default=self._stored(text, DU.LEN) if text else 0.0)
            return GE.set_target(self.asm, name, desc=text)
        self._edit(fn, _tr("Target %s changed.") % name)

    def add_target(self, name=None, kind="surface", default=-2.0):
        name = name or TE.unique_name((self.asm.get("targets") or {}).keys(), "t")
        self._edit(lambda: GE.set_target(self.asm, name, kind, default),
                   _tr("Target %s added: choose it in a Target or Slope to surface node.") % name)

    def delete_target(self, name=None):
        if name is None:
            it = self._targets.currentItem()
            name = it.data(Qt.UserRole) if it is not None else None
        if name:
            self._edit(lambda: GE.delete_target(self.asm, name), _tr("Target %s deleted.") % name)

    # ============================================================ node properties
    def _fill_props(self):
        box = QtWidgets.QWidget()
        v = QtWidgets.QVBoxLayout(box)
        v.setContentsMargins(4, 4, 4, 4)
        graph = G.scope_of(self.asm, self.scope_name)
        node = G.node_by_id(graph, self.selected[0]) if len(self.selected) == 1 else None
        if node is None:
            text = (_tr("%d nodes selected: 'Make custom node' collapses them.") % len(self.selected)
                    if self.selected else
                    _tr("Double click the empty canvas to add a node.\nDrag from a dot to a dot to "
                    "connect.\nSelect a node to edit it here."))
            lab = QtWidgets.QLabel(text)
            lab.setWordWrap(True)
            v.addWidget(lab)
        else:
            self._node_form(v, graph, node)
        if self.scope_name is not None:
            v.addWidget(self._ports_box())
        v.addStretch(1)
        self._props_scroll.setWidget(box)

    def _fill_sketch_props(self):
        box = QtWidgets.QWidget()
        v = QtWidgets.QVBoxLayout(box)
        v.setContentsMargins(4, 4, 4, 4)
        self.sketch.panel(v)
        v.addStretch(1)
        self._props_scroll.setWidget(box)

    def _sketch_form(self, v):
        """The drawing as Python text in the 'Drawing' node."""
        lab = QtWidgets.QLabel(_tr("The drawing as Python text. Its figures and named points are "
                                   "outputs, named dimensions are inputs. The text is only read, "
                                   "never run."))
        lab.setWordWrap(True)
        v.addWidget(lab)
        shown = DU.scale_sketch(self.asm, self.asm.get("sketch"), DU.factor())
        edit = QtWidgets.QPlainTextEdit(SK.to_python(shown, DU.unit()))
        edit.setLineWrapMode(QtWidgets.QPlainTextEdit.NoWrap)
        edit.setFont(QFont("Consolas", 8))
        edit.setMinimumHeight(260)
        v.addWidget(edit)
        for text, fn in ((_tr("Apply the text"), lambda: self.apply_sketch_text(edit.toPlainText())),
                         (_tr("Open in Drawing"), lambda: self.set_mode(MODE_DRAW))):
            b = QtWidgets.QPushButton(text)
            b.clicked.connect(lambda _c=False, fn=fn: QtCore.QTimer.singleShot(0, fn))
            v.addWidget(b)

    def apply_sketch_text(self, text):
        try:
            sk = DU.scale_sketch(self.asm, SK.from_python(text), 1.0 / DU.factor())
        except SK.SketchError as e:
            self.set_status(str(e))
            return False
        self.sketch.commit(sk, _tr("The drawing was updated."))
        return True

    def _line(self, value, fn, tip=""):
        e = QtWidgets.QLineEdit("" if value is None else _fmt(value))
        e.setToolTip(tip)

        def done():
            if e.isModified():
                e.setModified(False)
                fn(e.text().strip())
        e.editingFinished.connect(done)
        return e

    def _combo(self, items, current, fn):
        c = _combo()
        c.addItems(items)
        c.setCurrentText(current)
        c.activated.connect(lambda _i, c=c: fn(c.currentText()))
        return c

    def _node_form(self, v, graph, node):
        nid, t = node["id"], node["type"]
        gname = G.field(node, "group") if t == "group" else None
        title = _tr(G.NODE_TYPES.get(t, (t,))[0])
        head = QtWidgets.QLabel("<b>%s</b>" % title)
        v.addWidget(head)
        if t == "sketch":
            self._sketch_form(v)
            return
        f = QtWidgets.QFormLayout()
        v.addLayout(f)
        names = [name for name, _d in G.NODE_TYPES[t][3]]
        fam = GE.family_of(t)
        if fam:
            labels = [label for _t, label in fam[1]]
            current = next(label for t_, label in fam[1] if t_ == t)

            def mode(s, fam=fam):
                new = next(t_ for t_, label in fam[1] if label == s)
                QtCore.QTimer.singleShot(0, lambda: self._edit(
                    lambda: GE.set_mode(self.asm, self.scope_name, nid, new)))
            f.addRow(_tr("Mode"), self._combo(labels, current, mode))
        if "anchor" in names:
            f.addRow(_tr("Anchor"), self._combo(list(G.ANCHORS), G.field(node, "anchor"),
                                           lambda s: self.set_field(nid, "anchor", s)))
        if t == "group" and gname in self.asm.get("groups", {}):
            f.addRow(_tr("Title"), self._line(self.asm["groups"][gname].get("title"), lambda s:
                                         self._edit(lambda: GE.set_title(self.asm, gname, s))))
        if "name" in names:
            f.addRow(_tr("Name"), self._line(G.field(node, "name"),
                                        lambda s: self.set_field(nid, "name", s),
                                        _tr("Name of the point / contour; elements can hang on a point by it")))
        if "block" in names:
            choices = self.block_choices()
            combo = _combo()
            combo.addItem("(choose)")
            for label, name, _e in choices:
                combo.addItem(label)
            current = G.field(node, "block")
            found = [i for i, c in enumerate(choices) if c[1] == current]
            if found:
                combo.setCurrentIndex(found[0] + 1)
            elif current:
                combo.addItem("%s  (missing)" % current)
                combo.setCurrentIndex(combo.count() - 1)

            def picked(i, choices=choices):
                if 0 < i <= len(choices):
                    c = choices[i - 1]
                    QtCore.QTimer.singleShot(0, lambda: self.choose_block(nid, c[1], c[2]))
            combo.activated[int].connect(picked)
            f.addRow(_tr("Block"), combo)
            f.addRow(_tr("Role"), self._combo(list(G.ROLES), G.field(node, "role"),
                                         lambda s: self.set_field(nid, "role", s)))
            f.addRow(_tr("Its Z points"), self._combo(list(G.FACINGS), G.field(node, "facing"),
                                                 lambda s: self.set_field(nid, "facing", s)))
            if not choices:
                hint = QtWidgets.QLabel(_tr("No blocks yet: make one with 'Make block' or add it "
                                        "to the palette."))
                hint.setWordWrap(True)
                v.addWidget(hint)
        if "op" in names:
            ops = G.COMPARE_OPS if t == "compare" else G.LOGIC_OPS
            f.addRow(_tr("Operation"), self._combo(list(ops), G.field(node, "op"),
                                              lambda s: self.set_field(nid, "op", s)))
        if "fdn" in names:
            each = t == "loop_points"
            tip = ("pn, pz = the old offset and height of the point, i = its index, a, b"
                   if each else "Point number i from 0, n points; a, b, parameters")
            labels = (_tr("new dn ="), _tr("new dz =")) if each else ("dn(i) =", "dz(i) =")
            for key, label in zip(("fdn", "fdz"), labels):
                f.addRow(DU.label(_tr(label), DU.LEN), self._line(
                    self._shown(G.field(node, key), DU.LEN),
                    lambda s, k=key: self.set_field(nid, k, str(self.type_field(nid, k, s) or "0")), tip))
        if "mirror" in names:
            f.addRow(_tr("Mirror"), self._combo(["no", "yes"], G.field(node, "mirror"),
                                           lambda s: self.set_field(nid, "mirror", s)))
        if "roll" in names:
            f.addRow(_tr("Roll, deg"), self._line(G.field(node, "roll"),
                                             lambda s: self.set_field(nid, "roll", s or "0"),
                                             _tr("Turn of a piece about the axis; k = piece number "
                                             "from 0, e.g. 30 if k % 2 else 0")))
        if "copies" in names:
            f.addRow(_tr("Identical copies"), self._combo(
                ["no", "yes"], G.field(node, "copies"), lambda s: self.set_field(nid, "copies", s)))
            hint = QtWidgets.QLabel(_tr("yes: one piece is built and copied along the axis as a rigid "
                                        "body (fast, like precast rings); no: every piece follows the "
                                        "curves of the axis"))
            hint.setWordWrap(True)
            hint.setStyleSheet("color: #666;")
            v.addWidget(hint)
        if "expr" in names:
            label = {"loop_while": "Go on while", "filter": "Keep if",
                     "filter_points": "Keep if"}.get(t, "Formula")
            kind = DU.field_kind(self.asm, self.scope_name, node, "expr")
            f.addRow(DU.label(_tr(label), kind), self._line(self._shown(G.field(node, "expr"), kind),
                                       lambda s: self.set_field(nid, "expr", str(self.type_field(nid, "expr", s))),
                                       _tr(FORMULA_TIPS.get(t, "Uses a, b, c, d, parameters, s, "
                                                           "grade, z, i, n"))))
        if "fnext" in names:
            f.addRow(_tr("Next x ="), self._line(G.field(node, "fnext"),
                                            lambda s: self.set_field(nid, "fnext", s),
                                            _tr("The value of the next step, from x, i, a, b")))
        if "code" in names:
            code = str(G.field(node, "code") or "")
            allowed = PY.is_allowed(code)
            state = QtWidgets.QLabel(_tr("The code is allowed on this computer.") if allowed else
                                     _tr("The code is NOT allowed on this computer and does not run."))
            state.setWordWrap(True)
            state.setStyleSheet("color: %s;" % ("#2a7030" if allowed else "#c00000"))
            v.addWidget(state)
            b = QtWidgets.QPushButton(_tr("Edit code..."))
            b.clicked.connect(lambda _c=False: QtCore.QTimer.singleShot(
                0, lambda: self.edit_python(nid)))
            v.addWidget(b)
        if "value" in names:
            kind = DU.field_kind(self.asm, self.scope_name, node, "value")
            f.addRow(DU.label(_tr("Value"), kind), self._line(
                self._shown(G.field(node, "value"), kind),
                lambda s: self.set_field(nid, "value", self.type_field(nid, "value", s) or 0.0)))
        if "target" in names:
            f.addRow(_tr("Target"), self._combo(list(self.asm.get("targets") or {}),
                                           G.field(node, "target"),
                                           lambda s: self.set_field(nid, "target", s)))
        if "param" in names:
            f.addRow(_tr("Parameter"), self._combo(list(self.asm.get("params") or {}), G.field(node, "param"),
                                              lambda s: self.set_field(nid, "param", s)))
        if "kind" in names:
            f.addRow(_tr("Kind"), self._combo(list(AS.SHAPE_KINDS), G.field(node, "kind"),
                                         lambda s: self.set_field(nid, "kind", s)))
        if "fill" in names:
            f.addRow(_tr("Material"), self._line(G.field(node, "fill"),
                                            lambda s: self.set_field(nid, "fill", s)))
        if "properties" in names:
            f.addRow(_tr("Properties"), self._line(G.field(node, "properties"),
                                              lambda s: self.set_field(nid, "properties", s),
                                              'JSON, e.g. {"Layer": "Base"}'))
        ins, _outs = G.ports(self.asm, node, self.scope_name)
        for name, typ, default in ins:
            wire = G.wire_into(graph, nid, name)
            if wire is not None:
                src = G.node_by_id(graph, wire[0])
                label = QtWidgets.QLabel(_tr("<i>from %s</i>") % (NodeView._title(self.asm, src)
                                                             if src else "?"))
                f.addRow(name, label)
            elif typ in (G.NUM, G.NUMS):
                kind = DU.port_kind(self.asm, self.scope_name, node, name)
                e = self._line(self._shown(node.get("values", {}).get(name), kind),
                               lambda s, p=name: self.type_input(nid, p, s),
                               _tr("Number or expression of parameters"))
                e.setPlaceholderText(_fmt(self._shown(default, kind)) if default is not None else "")
                label = {"on": "on (condition)", "count": "count (repeat)"}.get(name, name)
                if t == "group" and name == "count" and G.loop_of(node) == G.LOOP_WHILE:
                    label = _tr("at most, passes")
                if t == "layout":
                    label = {"length": "piece length", "step": "step",
                             "first": "first piece at", "count": "count (0 = all)"}.get(name, name)
                if t == "to_surface":
                    label = {"side": "side (+1 right, -1 left)", "cut": "cut slope",
                             "fill": "fill slope", "dist": "search up to"}.get(name, name)
                if t == "target":
                    label = {"dn": "at offset", "dz": "raise by"}.get(name, name)
                if t == "ring":
                    label = {"a1": "from angle", "a2": "to angle", "r_in": "inner radius",
                             "r_out": "outer radius"}.get(name, label)
                f.addRow(DU.label(_tr(label), kind), e)
            elif name == "along":
                f.addRow(_tr("along"), QtWidgets.QLabel(_tr("<i>continuous</i>")))
            elif t not in ("shape", "join"):
                f.addRow(name, QtWidgets.QLabel(_tr("<i>not connected</i>")))
        if t == "group":
            self._group_form(v, node, gname)
        if t == "rules":
            lab = QtWidgets.QLabel(_tr("Loops and conditions of an old template, kept as one block. "
                                   "Edit it in the rule designer (template context menu)."))
            lab.setWordWrap(True)
            v.addWidget(lab)

    def _group_form(self, v, node, gname):
        nid = node["id"]
        ins, outs = G.ports(self.asm, node, self.scope_name)
        carry = node["fields"].get("carry") or {}
        grp = self.asm.get("groups", {}).get(gname) or {}
        mode = G.loop_of(node)

        def set_loop(**kw):
            args = {"mode": mode, "each": node["fields"].get("each"),
                    "cond": node["fields"].get("while")}
            args.update(kw)
            self._edit(lambda: GE.set_loop(self.asm, self.scope_name, nid, **args))
        loop = QtWidgets.QGroupBox(_tr("Loop"))
        lf = QtWidgets.QFormLayout(loop)
        titles = [x[0] for x in LOOP_TITLES]
        lf.addRow(self._combo(titles, titles[G.LOOPS.index(mode)],
                              lambda s: set_loop(mode=LOOP_TITLES[titles.index(s)][1])))
        if mode == G.LOOP_EACH:
            names_ = [p["name"] for p in grp.get("inputs", []) if p["type"] in G.LIST_OF]
            lf.addRow(_tr("Items go to"), self._combo(names_, node["fields"].get("each") or "",
                                                 lambda s: set_loop(each=s)))
        elif mode == G.LOOP_WHILE:
            names_ = [p["name"] for p in grp.get("outputs", []) if p["type"] == G.NUM]
            lf.addRow(_tr("Go on while"), self._combo(names_, node["fields"].get("while") or "",
                                                 lambda s: set_loop(cond=s)))
        v.addWidget(loop)
        box = QtWidgets.QGroupBox(_tr("Repeat: the next pass takes"))
        f = QtWidgets.QFormLayout(box)
        any_row = False
        for name, typ, _d in ins:
            if name == "count":
                continue
            options = [o for o, ot in outs if ot == typ]
            if not options:
                continue
            any_row = True
            combo = self._combo(["(the same value)"] + options, carry.get(name, "(the same value)"),
                                lambda s, p=name: self._edit(lambda: GE.set_carry(
                                    self.asm, self.scope_name, nid, p,
                                    None if s.startswith("(") else s)))
            f.addRow("%s <-" % name, combo)
        if any_row:
            v.addWidget(box)
        else:
            box.deleteLater()
        for text, fn in ((_tr("Edit inside"), lambda: self.enter_group(gname)),
                         (_tr("Save to library"), lambda: self.save_to_library(gname))):
            b = QtWidgets.QPushButton(text)
            b.clicked.connect(lambda _c=False, fn=fn: QtCore.QTimer.singleShot(0, fn))
            v.addWidget(b)

    def _ports_box(self):
        gname = self.scope_name
        g = self.asm["groups"][gname]
        box = QtWidgets.QGroupBox(_tr("Ports of this custom node"))
        v = QtWidgets.QVBoxLayout(box)
        for side, label in (("inputs", "in"), ("outputs", "out")):
            for p in g[side]:
                row = QtWidgets.QHBoxLayout()
                row.addWidget(QtWidgets.QLabel("%s: %s (%s)" % (
                    label, p["name"], _tr(G.TYPE_NAMES.get(p["type"], p["type"])))), 1)
                b = QtWidgets.QPushButton("x")
                b.setFixedWidth(22)
                b.clicked.connect(lambda _c=False, s=side, n=p["name"]: self._edit(
                    lambda: GE.delete_port(self.asm, gname, s, n)))
                row.addWidget(b)
                v.addLayout(row)
        row = QtWidgets.QHBoxLayout()
        name = QtWidgets.QLineEdit()
        name.setPlaceholderText(_tr("name"))
        kind = _combo()
        types = (G.NUM, G.POINT, G.LAYOUT, G.NUMS, G.POINTS)
        kind.addItems([G.TYPE_NAMES[t] for t in types])
        row.addWidget(name, 1)
        row.addWidget(kind)
        v.addLayout(row)
        row = QtWidgets.QHBoxLayout()
        for side, text in (("inputs", _tr("Add input")), ("outputs", _tr("Add output"))):
            b = QtWidgets.QPushButton(text)
            b.clicked.connect(lambda _c=False, s=side: self.add_port(
                s, name.text().strip(),
                types[kind.currentIndex()]))
            row.addWidget(b)
        v.addLayout(row)
        return box

    def add_port(self, side, name, ptype):
        gname = self.scope_name
        return self._edit(lambda: GE.add_port(self.asm, gname, side, name, ptype))

    # ============================================================ test mode
    def _build_test(self):
        box = QtWidgets.QWidget()
        v = QtWidgets.QVBoxLayout(box)
        v.setContentsMargins(4, 4, 4, 4)
        gp = QtWidgets.QGroupBox(_tr("Parameters (test values)"))
        f = QtWidgets.QFormLayout(gp)
        self._test_spins = {}
        kinds = DU.param_kinds(self.asm)
        for name in (self.asm.get("params") or {}):
            spec = TE.param_spec(self.asm, name)
            if not TE.is_number(spec["value"]):
                f.addRow(name, QtWidgets.QLabel("= %s" % self._shown(spec["value"], kinds[name])))
                continue
            value = float(self.overrides.get(name, spec["value"]))
            lo = float(spec["min"]) if spec["min"] is not None else None
            hi = float(spec["max"]) if spec["max"] is not None else None
            spin = DimSpin() if kinds[name] == DU.LEN else NumberSpin()
            spin.setDecimals(3)
            spin.setRange(-1e6, 1e6)
            spin.setSingleStep(0.1)
            spin.setKeyboardTracking(False)
            spin.setValue(value)
            spin.setToolTip(spec["desc"] or "")
            whole = kinds[name] != DU.LEN and all(
                float(x).is_integer() for x in (spec["value"], lo, hi) if x is not None)
            if whole:
                spin.setDecimals(0)
                spin.setSingleStep(1.0)
            f.addRow(name, spin)
            slider = None
            if lo is not None and hi is not None and hi > lo:
                steps = int(hi - lo) if whole else 200
                slider = QtWidgets.QSlider(Qt.Horizontal)
                slider.setRange(0, max(steps, 1))
                slider.setValue(int(round((value - lo) / (hi - lo) * slider.maximum())))
                slider.valueChanged.connect(
                    lambda i, s=spin, a=lo, b=hi, sl=slider: s.setValue(a + (b - a) * i / sl.maximum()))
                f.addRow("", slider)
            spin.valueChanged.connect(lambda _x, n=name, s=spin: self.set_test_value(n, s.value()))
            self._test_spins[name] = spin
        v.addWidget(gp)
        self._target_box(v)
        gp = QtWidgets.QGroupBox(_tr("Situation at the station"))
        f = QtWidgets.QFormLayout(gp)
        for key, label in (("s", "station s, m"), ("grade", "grade, %"), ("z", "elevation z, m")):
            spin = NumberSpin()
            spin.setDecimals(3)
            spin.setRange(-1e6, 1e6)
            spin.setKeyboardTracking(False)
            spin.setValue(self.context[key] * (100.0 if key == "grade" else 1.0))
            spin.valueChanged.connect(lambda x, k=key: self.set_situation(k, x))
            if key == "s":
                self._s_spin = spin
            elif self.base_profile() is not None:
                spin.setEnabled(False)
                spin.setToolTip(_tr("Taken from the profile"))
            f.addRow(_tr(label), spin)
        length = NumberSpin()
        length.setDecimals(2)
        length.setRange(0.5, 1e5)
        length.setKeyboardTracking(False)
        length.setValue(self.preview_length())
        length.valueChanged.connect(self.set_preview_length)
        f.addRow(_tr("length shown, m"), length)
        v.addWidget(gp)
        for text, fn in ((_tr("Reset to the template"), self.reset_test),
                         (_tr("Check all parameter limits"), self.check_behaviour)):
            b = QtWidgets.QPushButton(text)
            b.clicked.connect(lambda _c=False, fn=fn: QtCore.QTimer.singleShot(0, fn))
            v.addWidget(b)
        v.addStretch(1)
        self._test_scroll.setWidget(box)

    def set_test_value(self, name, value):
        self.overrides[name] = value
        self.refresh_later()

    def set_situation(self, key, value):
        self.context[key] = value / 100.0 if key == "grade" else value
        self.refresh_later()

    def _target_box(self, v):
        from InfraSolids import TargetSources as TS
        doc = self.template.Document
        gp = QtWidgets.QGroupBox(_tr("Profile and targets"))
        f = QtWidgets.QFormLayout(gp)

        def combo(objects, current, fn, first):
            c = _combo()
            c.addItem(first, "")
            for o in objects:
                c.addItem(o.Label, o.Name)
            c.setCurrentIndex(max(c.findData(current or ""), 0))
            c.activated[int].connect(lambda i, c=c: QtCore.QTimer.singleShot(
                0, lambda: fn(c.itemData(i))))
            return c
        row = QtWidgets.QHBoxLayout()
        for text, kind in ((_tr("+ Offset"), "offset"), (_tr("+ Level"), "elevation"),
                           (_tr("+ Surface"), "surface")):
            b = QtWidgets.QPushButton(text)
            b.setToolTip(_tr("Create a target of this type"))
            b.clicked.connect(lambda _c=False, k=kind: QtCore.QTimer.singleShot(
                0, lambda: self.create_target(k)))
            row.addWidget(b)
        f.addRow(row)
        profiles = TS.candidates(doc, "elevation")
        f.addRow(_tr("along profile"), combo(profiles, self.along, self.set_along, "(none)"))
        self._target_combos, self._target_spins = {}, {}
        for name, decl in (self.asm.get("targets") or {}).items():
            kind = decl.get("type", "surface")
            current = self.assigned.get(name, ("", ""))[0]
            c = combo(TS.candidates(doc, kind), current,
                      lambda o, n=name: self.assign_target(n, o), NONE_TEXT)
            c.setToolTip(_tr("Object for this target (%s); needs a profile above") % kind)
            f.addRow("%s (%s)" % (name, kind), c)
            spin = DimSpin()
            spin.setDecimals(3)
            spin.setRange(-1e6, 1e6)
            spin.setKeyboardTracking(False)
            try:
                default = float(AS.eval_expr(decl.get("default", 0.0), {}))
            except AS.ExprError:
                default = 0.0
            spin.setValue(self.target_values.get(name, default))
            spin.valueChanged.connect(lambda _x, n=name, s=spin: self.set_target_value(n, s.value()))
            spin.setToolTip(_tr("Test value while no object is chosen (relative to the section origin)"))
            f.addRow("", spin)
            self._target_combos[name], self._target_spins[name] = c, spin
            row = QtWidgets.QHBoxLayout()
            if kind != "offset":
                b = QtWidgets.QPushButton(_tr("Draw ground line"))
                b.clicked.connect(lambda _c=False, n=name: self.draw_ground(n))
                row.addWidget(b)
            b = QtWidgets.QPushButton(_tr("Delete"))
            b.clicked.connect(lambda _c=False, n=name: QtCore.QTimer.singleShot(
                0, lambda: self.remove_target(n)))
            row.addWidget(b)
            f.addRow("", row)
        v.addWidget(gp)

    def create_target(self, kind):
        base, default = {"offset": ("offset", 2.0), "elevation": ("level", -1.0),
                         "surface": ("ground", -2.0)}[kind]
        name, k = base, 1
        while name in (self.asm.get("targets") or {}):
            k += 1
            name = "%s%d" % (base, k)
        self.add_target(name, kind, default)
        self._build_test()
        self.refresh()
        return name

    def remove_target(self, name):
        self.target_lines.pop(name, None)
        self.target_values.pop(name, None)
        self.assigned.pop(name, None)
        self._sources = None
        self.delete_target(name)
        self._build_test()
        self.refresh()

    def draw_ground(self, name):
        """The next clicks on the section draw the test surface of a target."""
        self.ground_draw = name
        self.target_lines[name] = []
        self.canvas.setFocus()
        self.set_status(_tr("Click the points of the ground line; right button = done."))
        self.refresh_later()

    def _target_under(self, x, y):
        """A level / offset line of the test under the cursor."""
        tol = _PX / (abs(self.canvas.transform().m11()) or 1.0)
        for name, decl in (self.asm.get("targets") or {}).items():
            if name in self.assigned or len(self.target_lines.get(name, [])) > 1:
                continue
            fn = self._fns.get(name)
            try:
                value = fn(0.0) if fn else float(AS.eval_expr(decl.get("default", 0.0), {}))
            except AS.ExprError:
                continue
            if value is None:
                continue
            if abs((x if decl.get("type") == "offset" else -y) - value) <= tol:
                return name, decl.get("type")
        return None

    def _drag_target(self, x, y):
        name, kind = self._target_drag
        value = round(x if kind == "offset" else -y, 3)
        self.target_values[name] = value
        spin = getattr(self, "_target_spins", {}).get(name)
        if spin is not None:
            spin.blockSignals(True)
            spin.setValue(value)
            spin.blockSignals(False)
        self.refresh()

    def set_preview_length(self, value):
        self.test_length = value
        self.refresh_later()

    def reset_test(self):
        self.test_length = None
        self.along, self.assigned, self.target_values = None, {}, {}
        self._sources = None
        self.overrides = {}
        self.context = {"s": 0.0, "grade": 0.0, "z": 0.0}
        self._build_test()
        self.refresh()

    def check_behaviour(self):
        cases = TE.run_cases(self.asm, TE.get_cases(self.asm))
        bad = [c for c in cases if c["problems"]]
        self._problems.clear()
        for c in bad:
            for p in c["problems"]:
                self._problems.addItem("%s: %s" % (c["case"].get("label", "case"), p))
        if not bad:
            self._problems.addItem(_tr("All %d cases build without problems.") % len(cases))
        self.set_status(_tr("%d case(s), %d with problems.") % (len(cases), len(bad)))

    def _fill_results(self):
        r = self.result
        table = QtWidgets.QTableWidget(len(r["shapes"]), 4)
        table.setHorizontalHeaderLabels([_tr("Contour"), _tr("Material"), _tr("Area / length"), _tr("Along")])
        table.verticalHeader().setVisible(False)
        table.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.Stretch)
        table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        for row, sh in enumerate(r["shapes"]):
            pts = sh["points"]
            if sh["kind"] == "Surface":
                size = IU.fmt_dim(sum(TE.distance(a, b) for a, b in zip(pts, pts[1:])), suffix=True)
            else:
                size = "%.2f m2" % abs(AS.polygon_area(pts))
            for c, text in enumerate((sh["name"], sh.get("fill", ""), size,
                                      Layout.describe(sh.get("layout")))):
                table.setItem(row, c, QtWidgets.QTableWidgetItem(text))
        for el in r.get("elements", []):
            row = table.rowCount()
            table.insertRow(row)
            for c, text in enumerate((el["name"], el["block"], "%d pcs" % len(el["points"]),
                                      Layout.describe(el.get("layout")))):
                table.setItem(row, c, QtWidgets.QTableWidgetItem(text))
        self._props_scroll.setWidget(table)

    # ============================================================ problems
    def _fill_problems(self):
        self._problems.clear()
        r = self.result
        missing = [_tr("block '%s' is not in the document") % el["block"]
                   for el in r.get("elements", []) if self.block_shape(el["block"]) is None]
        probs = AS.check_result(r)
        if r.get("elements"):           # blocks alone are something to build
            probs = [p for p in probs if "nothing" not in p.lower() or r["shapes"]]
        for p in probs + sorted(set(missing)):
            it = QtWidgets.QListWidgetItem(p)
            it.setForeground(QBrush(QColor(210, 30, 30)))
            nid = next((k for k, m in r.get("node_errors", {}).items() if m == p), None)
            it.setData(Qt.UserRole, nid)
            self._problems.addItem(it)
        if not self._problems.count():
            self._problems.addItem(_tr("No problems."))

    def _on_problem(self, item):
        nid = item.data(Qt.UserRole)
        if self.mode == MODE_NODES and nid in self.nodes.nodes:
            self.selected = [nid]
            self.refresh_later()

    # ============================================================ drawing
    def _xy(self, n, dz):
        return QPointF(n, -dz)

    def _marked_elements(self):
        chosen = {(self.scope_name, nid) for nid in self.selected}
        if self.mode != MODE_NODES:
            return set()
        return {e["name"] for e in self.result.get("elements", [])
                if not chosen.isdisjoint(e["made_by"])
                or not chosen.isdisjoint((e.get("layout") or {}).get("made_by") or ())}

    def _highlighted(self):
        """(point names, shape indices) made by the selected nodes."""
        r = self.result
        if self.mode != MODE_NODES:
            return set(), set()
        chosen = {(self.scope_name, nid) for nid in self.selected}

        def mine(item):
            return not chosen.isdisjoint(item.get("made_by") or ())
        pts = {n for n, s in r["sources"].items() if mine(s)}
        shapes = {k for k, sh in enumerate(r["shapes"])
                  if mine(sh) or mine(sh.get("layout") or {})}
        for k in shapes:
            pts.update(n for n in r["shapes"][k].get("point_names", []) if n in r["points"])
        if self.sel_point:
            pts.add(self.sel_point)
        return pts, shapes

    def redraw(self):
        sc = self._scene
        sc.clear()
        r = self.result
        if r is None:
            return
        if self.mode == MODE_DRAW:
            self._draw_targets(sc, True)
            self.sketch.draw(sc)
            return
        grey = self.mode == MODE_NODES
        mark_pts, mark_shapes = self._highlighted()
        for k, (sh, placed, present) in enumerate(self.placed_shapes()):
            path = QtGui.QPainterPath()
            surface = sh["kind"] == "Surface"
            holes = sh.get("holes") or []
            lay = sh.get("layout")
            if lay and holes:       # turned like the outline
                piece = Layout.piece_at(lay, self.context["s"], 0.0, self.preview_length())
                try:
                    holes = [Layout.placed(dict(sh, points=h), piece[0] if piece else 0,
                                           (piece[1] if piece else self.context["s"])
                                           + self.station_shift()) for h in holes]
                except AS.ExprError:
                    pass
            for loop in [placed] + holes:
                pts = [self._xy(*p) for p in loop]
                path.moveTo(pts[0])
                for p in pts[1:]:
                    path.lineTo(p)
                if not surface:
                    path.closeSubpath()
            if k in mark_shapes:
                pen = QPen(MARK, 2.6)
                brush = QBrush(QColor(240, 140, 0, 60))
            elif grey:
                pen = QPen(GREY_LINE, 1.3)
                brush = QBrush(GREY_FILL)
            else:
                color = _fill_color(sh.get("fill"), 120)
                pen = QPen(color.darker(170), 1.8 if not surface else 2.6)
                brush = QBrush(color)
            pen.setCosmetic(True)
            if not present:             # a joint / between pieces at this station
                pen.setStyle(Qt.DashLine)
                pen.setColor(MARK if k in mark_shapes else QColor(170, 170, 170))
                brush = QBrush(Qt.NoBrush)
            if surface or (sh["kind"] == "Shell" and k not in mark_shapes):
                brush = QBrush(Qt.NoBrush)
            item = sc.addPath(path, pen, brush)
            if k in mark_shapes:
                item.setZValue(3)       # over the neighbours it shares edges with
        self._draw_targets(sc, grey)
        self._draw_elements(sc, grey)
        for name, (n, dz) in r["points"].items():
            marked = name in mark_pts
            color = MARK if marked else (GREY_POINT if grey else QColor(30, 100, 210))
            d = sc.addEllipse(-3.5, -3.5, 7, 7, QPen(Qt.NoPen), QBrush(color))
            d.setPos(self._xy(n, dz))
            d.setFlag(QtWidgets.QGraphicsItem.ItemIgnoresTransformations)
            d.setZValue(5)
            if grey or self.mode == MODE_TEST:
                t = sc.addSimpleText(name, QFont("Arial", 7))
                t.setBrush(QBrush(color if marked else QColor(110, 110, 110)))
                t.setPos(self._xy(n, dz))
                t.setTransform(QtGui.QTransform().translate(5, -14))
                t.setFlag(QtWidgets.QGraphicsItem.ItemIgnoresTransformations)
                t.setZValue(6)

    def _draw_elements(self, sc, grey):
        from InfraSolids import Elements as EL
        marked = self._marked_elements()
        for el, n, dz, angle, present in self.placed_elements():
            shape = self.block_shape(el["block"])
            color = MARK if el["name"] in marked else (
                GREY_LINE if grey else QColor(30, 110, 110))
            pen = QPen(color, 2.2 if el["name"] in marked else 1.4)
            pen.setCosmetic(True)
            if not present:
                pen.setStyle(Qt.DashLine)
            path = QtGui.QPainterPath()
            outline = [] if shape is None or shape.isNull() else \
                EL.section_outline(shape, angle, el["yaw"], el["facing"])
            if outline:
                path.moveTo(self._xy(n + outline[0][0], dz + outline[0][1]))
                for a, b in outline[1:]:
                    path.lineTo(self._xy(n + a, dz + b))
                path.closeSubpath()
            fill = QColor(color)
            fill.setAlpha(90 if present else 0)
            item = sc.addPath(path, pen, QBrush(fill))
            item.setZValue(4)
            dot = sc.addEllipse(-2.5, -2.5, 5, 5, QPen(color), QBrush(Qt.NoBrush))
            dot.setPos(self._xy(n, dz))
            dot.setFlag(QtWidgets.QGraphicsItem.ItemIgnoresTransformations)
            dot.setZValue(6)

    def _draw_targets(self, sc, grey):
        """The ground line / level / axis of every target at this station."""
        decls = self.asm.get("targets") or {}
        if not decls:
            return
        rect = self._bounds()
        lo, hi = rect.left() - 0.3 * rect.width(), rect.right() + 0.3 * rect.width()
        for name, decl in decls.items():
            fn = self._fns.get(name)
            if fn is None:
                try:
                    value = float(AS.eval_expr(decl.get("default", 0.0), self.result["env"]))
                except AS.ExprError:
                    continue
                fn = lambda _n, v=value: v
            pen = QPen(QColor(150, 150, 150) if grey else GROUND, 1.6)
            pen.setCosmetic(True)
            pen.setStyle(Qt.DashLine)
            path = QtGui.QPainterPath()
            at = None
            if decl.get("type") == "offset":
                n = fn(0.0)
                if n is None:
                    continue
                path.moveTo(self._xy(n, -rect.top()))
                path.lineTo(self._xy(n, -rect.bottom()))
                at = self._xy(n, -rect.top())
            else:
                down = False
                for k in range(201):
                    n = lo + (hi - lo) * k / 200.0
                    z = fn(n)
                    if z is None:
                        down = False
                        continue
                    if down:
                        path.lineTo(self._xy(n, z))
                    else:
                        path.moveTo(self._xy(n, z))
                        down = True
                        at = at or self._xy(n, z)
            if at is None:
                continue
            sc.addPath(path, pen)
            t = sc.addSimpleText(name, QFont("Arial", 8))
            t.setBrush(QBrush(pen.color()))
            t.setPos(at)
            t.setTransform(QtGui.QTransform().translate(4, 2))
            t.setFlag(QtWidgets.QGraphicsItem.ItemIgnoresTransformations)

    def _bounds(self):
        pts = list(self.result["points"].values()) if self.result else []
        for sh in (self.result["shapes"] if self.result else []):
            pts += sh["points"]
        if self.mode == MODE_DRAW:
            pts += self.sketch.bounds_points()
            if len(pts) < 2:
                return QRectF(-5, -3, 10, 6)
            pts.append((0.0, 0.0))
        if not pts:
            return QRectF(-5, -3, 10, 6)
        xs, ys = [p[0] for p in pts], [-p[1] for p in pts]
        w, h = max(max(xs) - min(xs), 1.0), max(max(ys) - min(ys), 1.0)
        return QRectF(min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)).adjusted(
            -0.2 * w, -0.25 * h, 0.2 * w, 0.25 * h)

    def fit(self):
        try:
            rect = self._bounds()
            self.canvas.fitInView(rect, Qt.KeepAspectRatio)
            self.canvas.viewport().update()
        except RuntimeError:
            pass

    def fit_all(self):
        try:
            self.fit()
            self.nodes.fit()
        except RuntimeError:
            pass

    # ============================================================ canvas input
    def _hit_point(self, x, y):
        k = abs(self.canvas.transform().m11()) or 1.0
        best, dist = None, _PX / k
        for name, (n, dz) in self.result["points"].items():
            d = ((n - x) ** 2 + (-dz - y) ** 2) ** 0.5
            if d <= dist:
                best, dist = name, d
        return best

    def _on_press(self, event, x, y):
        if self.mode == MODE_DRAW:
            return self.sketch.press(event, x, -y)
        if self.mode == MODE_TEST:
            if self.ground_draw:
                if event.button() == Qt.LeftButton:
                    self.target_lines[self.ground_draw].append((round(x, 2), round(-y, 2)))
                else:
                    self.ground_draw = None
                    self.set_status(_tr("Ground line ready."))
                self.refresh()
                return True
            hit = self._target_under(x, y) if event.button() == Qt.LeftButton else None
            if hit:
                self._target_drag = hit
                return True
        if not (self.draw_points and event.button() == Qt.LeftButton):
            return False
        hit = self._hit_point(x, y)
        if hit is not None:
            self.sel_point = hit
            self._drag = (hit, event.pos())
            self.redraw()
            return True
        self.draw_point(round(x, 2), round(-y, 2))
        return True

    def _on_move(self, event, x, y):
        if self.mode == MODE_DRAW:
            self.sketch.move(event, x, -y)
        elif self._target_drag:
            self._drag_target(x, y)

    def _on_release(self, event, x, y):
        if self.mode == MODE_DRAW:
            return self.sketch.release(event, x, -y)
        if self._target_drag:
            self._target_drag = None
            return True
        if self._drag is None:
            return False
        name, start = self._drag
        self._drag = None
        if (event.pos() - start).manhattanLength() > 3:
            self.drag_point(name, round(x, 2), round(-y, 2))
        return True

    def _on_key(self, event):
        if self.mode == MODE_DRAW:
            return self.sketch.key(event)
        if event.key() == Qt.Key_Escape and self.draw_points:
            self.sel_point = None
            self.redraw()
            return True
        if event.key() in (Qt.Key_Delete, Qt.Key_Backspace) and self.draw_points:
            src = self.result["sources"].get(self.sel_point)
            if src and src.get("group") is None:
                self.on_delete([src["node"]], [])
            return True
        return False

    def draw_point(self, n, dz):
        """A Point node at (n, dz), hanging on the selected point."""
        anchor = self.sel_point
        src = self.result["sources"].get(anchor) if anchor else None
        hang = bool(src) and src.get("group") is None and not src.get("loop") \
            and G.node_by_id(self.asm["graph"], src["node"])["type"] in GE.POINT_TYPES
        values = {"dn": n, "dz": dz}
        pos = [0.0, 0.0]
        if hang:
            an, az = self.result["points"][anchor]
            values = {"dn": round(n - an, 6), "dz": round(dz - az, 6)}
            node = G.node_by_id(self.asm["graph"], src["node"])
            pos = [node["pos"][0] + 210.0, node["pos"][1]]
        else:
            pos = [0.0, 130.0 * len(self.asm["graph"]["nodes"])]
        box = {}

        def fn():
            a, nid = GE.add_node(self.asm, None, "point", pos, values=values)
            box["name"] = G.node_by_id(a["graph"], nid)["fields"]["name"]
            if hang:
                port = "p"
                a = GE.connect(a, None, src["node"], port, nid, "from")
            return a
        if self._edit(fn, _tr("Point added.")):
            self.refresh()
            self.sel_point = box["name"]
            self.redraw()

    def drag_point(self, name, n, dz):
        box = {}

        def fn():
            a, box["kept"] = GE.move_point(self.asm, self.result, name, n, dz)
            return a
        if self._edit(fn) and box["kept"]:
            self.set_status(_tr("%s: %s is wired or an expression and stayed.") % (
                name, ", ".join(box["kept"])))

    # ============================================================ keys
    def _tab_pressed(self):
        focus = QtWidgets.QApplication.focusWidget()
        if isinstance(focus, QtWidgets.QPlainTextEdit) and not focus.isReadOnly():
            focus.insertPlainText("\t")
            return
        self.toggle_mode()

    def event(self, ev):
        if ev.type() == QtCore.QEvent.ShortcutOverride and self.mode == MODE_DRAW \
                and ev.key() in (Qt.Key_M, Qt.Key_R) and not ev.modifiers():
            ev.accept()             # FreeCAD must not take the tool letters
            return True
        if ev.type() == QtCore.QEvent.ShortcutOverride and ev.modifiers() & Qt.ControlModifier \
                and ev.key() in (Qt.Key_Z, Qt.Key_Y, Qt.Key_S):
            ev.accept()
            return True
        return super().event(ev)

    def keyPressEvent(self, event):
        if event.modifiers() & Qt.ControlModifier:
            fn = {Qt.Key_Z: self.undo, Qt.Key_Y: self.redo, Qt.Key_S: self.save}.get(event.key())
            if fn is not None:
                fn()
                return
        super().keyPressEvent(event)

    # ============================================================ save
    def save(self):
        doc = self.template.Document
        doc.openTransaction("Edit section template")
        self.template.AssemblyData = json.dumps(self.asm)
        doc.recompute()
        doc.commitTransaction()
        self._saved = json.dumps(self.asm, sort_keys=True)
        self.dirty = False
        self._update_bar()
        self.set_status(_tr("Saved."))

    def closeEvent(self, event):
        if self.dirty:
            ans = QtWidgets.QMessageBox.question(
                self, _tr("Template"), _tr("Save the changes of the template?"),
                QtWidgets.QMessageBox.Save | QtWidgets.QMessageBox.Discard
                | QtWidgets.QMessageBox.Cancel)
            if ans == QtWidgets.QMessageBox.Cancel:
                event.ignore()
                return
            if ans == QtWidgets.QMessageBox.Save:
                try:
                    self.save()
                except Exception as e:
                    App.Console.PrintWarning("[Template] not saved: %s\n" % e)
        for key, w in list(_open.items()):
            if w is self:
                _open.pop(key)
        event.accept()


def _along(pts, n):
    """Elevation of a drawn ground line at n; level beyond its ends."""
    if n <= pts[0][0]:
        return pts[0][1]
    for (n0, z0), (n1, z1) in zip(pts, pts[1:]):
        if n <= n1:
            return z0 + (z1 - z0) * (n - n0) / (n1 - n0) if n1 > n0 else z1
    return pts[-1][1]


def open_designer(template):
    """Open (or raise) the node designer of a template in FreeCAD's MDI area."""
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
    w = NodeDesigner(template)
    _open[key] = w
    from Views.ViewLayoutManager import _get_mdi_area
    mdi = _get_mdi_area()
    if mdi is not None:
        from Views import Mdi
        sub = Mdi.add(w)
        sub.setAttribute(Qt.WA_DeleteOnClose, True)
        sub.setWindowTitle(_tr("Template: %s") % template.Label)
        sub.showMaximized()
        w.show()
        mdi.setActiveSubWindow(sub)
    else:
        w.resize(1300, 800)
        w.show()
    return w
