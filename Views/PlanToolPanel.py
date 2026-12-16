# -*- coding: utf-8 -*-
# Infrastructure Workbench - Views/PlanToolPanel.py
#
# Left-hand tool panel of the Plan view (always visible):
#   - shape selector: Line / Arc / Clothoid (clothoid: inserted into a finished alignment)
#   - line style, major / intermediate ticks, station label format
#
# The style controls are bound to the ACTIVE alignment: every change is
# written straight into the alignment style properties
# (InfraAlignment/AlignmentStyle.py), so it is saved with the document and
# every Plan view redraws through the ViewSyncBus.
#
# The panel never draws anything itself and never touches geometry.

from InfraI18n import tr as _tr
from InfraI18n import combo as _combo
import FreeCAD as App

from PySide2 import QtWidgets, QtCore, QtGui
from PySide2.QtCore import Qt
from Views.Widgets import NumberSpin, LengthSpin

TOOL_SELECT = "select"
TOOL_NONE = "none"          # no tool: plain editing (all buttons off)
TOOL_LINE = "line"
TOOL_ARC = "arc"
TOOL_CLOTHOID = "clothoid"
TOOL_DELETE = "delete"

_PANEL_WIDTH = 290


# -------------------------------------------------------------------------
#  Icons drawn in code (there are no shape icons in Icons/)
# -------------------------------------------------------------------------

def _make_icon(tool):
    size = 32
    pix = QtGui.QPixmap(size, size)
    pix.fill(Qt.transparent)
    p = QtGui.QPainter(pix)
    p.setRenderHint(QtGui.QPainter.Antialiasing)
    pen = QtGui.QPen(QtGui.QColor(40, 40, 40), 2.4)
    pen.setCapStyle(Qt.RoundCap)
    p.setPen(pen)
    if tool == TOOL_SELECT:
        arrow = QtGui.QPolygonF([QtCore.QPointF(8, 4), QtCore.QPointF(8, 26),
                                 QtCore.QPointF(14, 20), QtCore.QPointF(19, 29),
                                 QtCore.QPointF(23, 27), QtCore.QPointF(18, 19),
                                 QtCore.QPointF(26, 19)])
        p.setBrush(QtGui.QColor(40, 40, 40))
        p.drawPolygon(arrow)
    elif tool == TOOL_LINE:
        p.drawLine(5, 26, 27, 6)
    elif tool == TOOL_ARC:
        path = QtGui.QPainterPath()
        path.moveTo(5, 26)
        path.quadTo(5, 6, 27, 6)
        p.drawPath(path)
    elif tool == TOOL_DELETE:
        pen.setColor(QtGui.QColor(190, 40, 40))
        p.setPen(pen)
        p.drawLine(7, 7, 25, 25)
        p.drawLine(25, 7, 7, 25)
    else:
        path = QtGui.QPainterPath()
        path.moveTo(4, 27)
        path.cubicTo(18, 27, 20, 20, 22, 14)
        path.cubicTo(24, 8, 26, 7, 28, 5)
        p.drawPath(path)
    p.end()
    return QtGui.QIcon(pix)


def _spin(minimum, maximum, step, decimals, suffix=""):
    box = LengthSpin() if suffix.strip() == "m" else NumberSpin()
    box.setRange(minimum, maximum)
    box.setSingleStep(step)
    box.setDecimals(decimals)
    box.setKeyboardTracking(False)   # commit on Enter / focus loss, not per digit
    if suffix:
        box.setSuffix(suffix)
    return box


class _WheelGuard(QtCore.QObject):
    """Ignore the wheel on unfocused spin boxes / combos so the scroll area
    gets it."""

    def eventFilter(self, obj, event):
        if event.type() == QtCore.QEvent.Wheel and not obj.hasFocus():
            event.ignore()
            return True
        return False


class PlanToolPanel(QtWidgets.QWidget):
    """Always-visible left panel of the Plan view."""

    # Emitted with TOOL_LINE / TOOL_ARC / TOOL_CLOTHOID
    tool_changed = QtCore.Signal(str)
    # "extend_end" | "extend_start" | "start_dialog"
    action_requested = QtCore.Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedWidth(_PANEL_WIDTH)
        self._alignment = None
        self._loading = False      # True while widgets are filled from the model
        self._tool = TOOL_LINE
        self._color = (1.0, 0.549, 0.0)
        self._build()
        self.set_alignment(None)

    # ------------------------------------------------------------------
    #  Public API
    # ------------------------------------------------------------------

    def tool(self):
        return self._tool

    def set_tool(self, tool):
        """Select a shape tool (TOOL_NONE switches every tool off)."""
        if tool == TOOL_NONE:
            btn = self._tool_buttons.get(self._tool)
            if btn is not None and btn.isChecked():
                btn.setChecked(False)          # -> _on_tool_toggled -> none
            return
        button = self._tool_buttons.get(tool)
        if button is None or not button.isEnabled():
            return
        button.setChecked(True)   # triggers _on_tool_toggled

    def toggle_tool(self, tool):
        """Hotkey behaviour: the active tool is switched off, any other is
        switched on."""
        self.set_tool(TOOL_NONE if self._tool == tool else tool)

    def set_alignment(self, alignment):
        """Bind the style controls to `alignment` (None disables them)."""
        self._alignment = alignment
        self._style_box.setEnabled(alignment is not None)
        self._ext_box.setEnabled(alignment is not None)
        if alignment is None:
            self._title.setText(_tr("No alignment selected"))
            return

        from InfraAlignment.AlignmentStyle import read_style, LINE_STYLES
        style = read_style(alignment)
        self._title.setText(str(alignment.Label))

        self._loading = True
        try:
            self._color = style["LineColor"]
            self._paint_color_button()
            self._width.setValue(style["LineWidth"])
            self._line_style.setCurrentIndex(
                LINE_STYLES.index(style["LineStyle"]))
            self._major_on.setChecked(bool(style["ShowMajorTicks"]))
            self._major_step.setValue(style["MajorStep"])
            self._major_len.setValue(style["MajorTickLength"])
            self._minor_on.setChecked(bool(style["ShowMinorTicks"]))
            self._minor_step.setValue(style["MinorStep"])
            self._minor_len.setValue(style["MinorTickLength"])
            self._labels_on.setChecked(bool(style["ShowLabels"]))
            self._label_fmt.setText(style["LabelFormat"])
            self._ends_on.setChecked(bool(style["ShowEndMarks"]))
            self._start_text.setText(style["StartText"])
            self._end_text.setText(style["EndText"])
        finally:
            self._loading = False

    # ------------------------------------------------------------------
    #  UI
    # ------------------------------------------------------------------

    def _build(self):
        # The content scrolls (mouse wheel / scroll bar) when the window is
        # lower than the controls.
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        content = QtWidgets.QWidget()
        content.setStyleSheet(
            "QGroupBox { margin-top: 16px; padding: 8px 6px 6px 6px; "
            "border: 1px solid #c8c8c8; border-radius: 4px; }"
            "QGroupBox::title { subcontrol-origin: margin; left: 8px; "
            "padding: 0 3px; }"
            "QDoubleSpinBox, QComboBox, QLineEdit { min-height: 24px; }"
            "QPushButton { min-height: 24px; }"
            "QCheckBox { min-height: 22px; spacing: 6px; }"
        )
        scroll.setWidget(content)
        outer.addWidget(scroll)
        self._scroll = scroll
        root = QtWidgets.QVBoxLayout(content)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(10)
        # A wheel turn over a spin box / combo must scroll the panel, not
        # change the value (unless the control has the keyboard focus)
        self._wheel_guard = _WheelGuard(self)

        # -- Shape selector ---------------------------------------------
        shape_box = QtWidgets.QGroupBox(_tr("Shape"))
        row = QtWidgets.QHBoxLayout(shape_box)
        self._tool_group = QtWidgets.QButtonGroup(self)
        self._tool_group.setExclusive(False)   # a click on the active tool switches it off
        self._busy = False
        self._tool_buttons = {}
        for tool, tip in (
            (TOOL_LINE, _tr("Line  (Ctrl+1): click on empty space to draw. New "
                        "figures join the end of the alignment nearest to the "
                        "click, at its start or at its end. Click a point to "
                        "select it, click it again to drag it")),
            (TOOL_ARC, _tr("Arc  (Ctrl+2)")),
            (TOOL_CLOTHOID, _tr("Clothoid  (Ctrl+3): click a line, then the "
                            "adjacent arc")),
            (TOOL_DELETE, _tr("Delete a figure: click a line or an arc. The "
                          "alignment is left open; join the parts again "
                          "(right-click the dashed gap) or it is split when "
                          "you leave Edit mode")),
        ):
            btn = QtWidgets.QToolButton()
            btn.setIcon(_make_icon(tool))
            btn.setIconSize(QtCore.QSize(32, 32))
            btn.setCheckable(True)
            btn.setAutoRaise(False)
            btn.setToolTip(tip)
            btn.setFixedSize(48, 48)
            self._tool_group.addButton(btn)
            self._tool_buttons[tool] = btn
            row.addWidget(btn)
            btn.toggled.connect(
                lambda checked, t=tool: self._on_tool_toggled(t, checked))
        self._tool_buttons[TOOL_LINE].setChecked(True)
        root.addWidget(shape_box)

        # -- Alignment: extend / start / direction ----------------------
        self._ext_box = QtWidgets.QGroupBox(_tr("Alignment"))
        ev = QtWidgets.QVBoxLayout(self._ext_box)
        for action, text, tip in (
            ("table", _tr("Table view..."),
             _tr("Open the alignment as a table: vertices, radii, transitions, "
             "elements; build an alignment row by row")),
            ("clear", _tr("Delete all geometry"),
             _tr("Delete every figure of the alignment and draw it again from "
             "scratch (stations are rebuilt)")),
            ("start_dialog", _tr("Start / direction..."),
             _tr("Start station, start point, reverse the stationing direction")),
        ):
            b = QtWidgets.QPushButton(text)
            b.setToolTip(tip)
            b.clicked.connect(lambda _=False, a=action: self.action_requested.emit(a))
            ev.addWidget(b)
        root.addWidget(self._ext_box)

        # -- Style (bound to the active alignment) ----------------------
        self._style_box = QtWidgets.QGroupBox(_tr("Display style"))
        form = QtWidgets.QVBoxLayout(self._style_box)
        self._title = QtWidgets.QLabel("")
        self._title.setStyleSheet("font-weight: bold;")
        form.addWidget(self._title)

        # line
        grid = QtWidgets.QGridLayout()
        grid.addWidget(QtWidgets.QLabel(_tr("Color")), 0, 0)
        self._color_btn = QtWidgets.QPushButton()
        self._color_btn.setFixedHeight(22)
        self._color_btn.clicked.connect(self._pick_color)
        grid.addWidget(self._color_btn, 0, 1)

        grid.addWidget(QtWidgets.QLabel(_tr("Width")), 1, 0)
        self._width = _spin(0.5, 20.0, 0.5, 1, " px")
        self._width.valueChanged.connect(
            lambda v: self._write("LineWidth", float(v)))
        grid.addWidget(self._width, 1, 1)

        grid.addWidget(QtWidgets.QLabel(_tr("Type")), 2, 0)
        from InfraAlignment.AlignmentStyle import LINE_STYLES
        self._line_style = _combo()
        self._line_style.addItems(LINE_STYLES)
        self._line_style.currentIndexChanged.connect(
            lambda i: self._write("LineStyle", LINE_STYLES[i]))
        grid.addWidget(self._line_style, 2, 1)
        form.addLayout(grid)

        # major ticks
        self._major_on = QtWidgets.QCheckBox(_tr("Major ticks"))
        self._major_on.toggled.connect(
            lambda v: self._write("ShowMajorTicks", bool(v)))
        form.addWidget(self._major_on)
        g2 = QtWidgets.QGridLayout()
        g2.addWidget(QtWidgets.QLabel(_tr("Step")), 0, 0)
        self._major_step = _spin(1.0, 100000.0, 10.0, 1, " m")
        self._major_step.valueChanged.connect(
            lambda _v: self._write("MajorStep", float(self._major_step.value())))
        g2.addWidget(self._major_step, 0, 1)
        g2.addWidget(QtWidgets.QLabel(_tr("Length")), 1, 0)
        self._major_len = _spin(0.5, 1000.0, 1.0, 1, " m")
        self._major_len.valueChanged.connect(
            lambda _v: self._write("MajorTickLength", float(self._major_len.value())))
        g2.addWidget(self._major_len, 1, 1)
        form.addLayout(g2)

        # intermediate ticks
        self._minor_on = QtWidgets.QCheckBox(_tr("Intermediate ticks"))
        self._minor_on.toggled.connect(
            lambda v: self._write("ShowMinorTicks", bool(v)))
        form.addWidget(self._minor_on)
        g3 = QtWidgets.QGridLayout()
        g3.addWidget(QtWidgets.QLabel(_tr("Step")), 0, 0)
        self._minor_step = _spin(1.0, 100000.0, 5.0, 1, " m")
        self._minor_step.valueChanged.connect(
            lambda _v: self._write("MinorStep", float(self._minor_step.value())))
        g3.addWidget(self._minor_step, 0, 1)
        g3.addWidget(QtWidgets.QLabel(_tr("Length")), 1, 0)
        self._minor_len = _spin(0.5, 1000.0, 1.0, 1, " m")
        self._minor_len.valueChanged.connect(
            lambda _v: self._write("MinorTickLength", float(self._minor_len.value())))
        g3.addWidget(self._minor_len, 1, 1)
        form.addLayout(g3)

        # labels
        self._labels_on = QtWidgets.QCheckBox(_tr("Station labels"))
        self._labels_on.toggled.connect(
            lambda v: self._write("ShowLabels", bool(v)))
        form.addWidget(self._labels_on)
        self._label_fmt = QtWidgets.QLineEdit()
        self._label_fmt.setToolTip(
            _tr("Label format. Fields: {pk} {rest} {s}\n"
            "Example: PK {pk}+{rest:05.2f}"))
        self._label_fmt.editingFinished.connect(
            lambda: self._write("LabelFormat", self._label_fmt.text()))
        form.addWidget(self._label_fmt)

        self._style_btn = QtWidgets.QPushButton(_tr("Display settings..."))
        self._style_btn.setToolTip(_tr("Detailed look of ticks and texts: colour, "
                                   "width, line type, font, angle, offset ..."))
        self._style_btn.clicked.connect(lambda: self.action_requested.emit("style_dialog"))
        form.addWidget(self._style_btn)

        # start / end of the alignment
        self._ends_on = QtWidgets.QCheckBox(_tr("Start / end marks"))
        self._ends_on.toggled.connect(
            lambda v: self._write("ShowEndMarks", bool(v)))
        form.addWidget(self._ends_on)
        tip = (_tr("Text template. Fields: {name} {pk} {rest} {s}") + chr(10) +
               _tr("Example: Start  PK {pk}+{rest:05.2f}"))
        self._start_text = QtWidgets.QLineEdit()
        self._start_text.setToolTip(_tr("Text at the start. ") + tip)
        self._start_text.editingFinished.connect(
            lambda: self._write("StartText", self._start_text.text()))
        form.addWidget(self._start_text)
        self._end_text = QtWidgets.QLineEdit()
        self._end_text.setToolTip(_tr("Text at the end. ") + tip)
        self._end_text.editingFinished.connect(
            lambda: self._write("EndText", self._end_text.text()))
        form.addWidget(self._end_text)

        root.addWidget(self._style_box)
        root.addStretch(1)
        for grid in content.findChildren(QtWidgets.QGridLayout):
            grid.setHorizontalSpacing(8)
            grid.setVerticalSpacing(6)
            grid.setColumnStretch(1, 1)
        for box in content.findChildren(QtWidgets.QGroupBox):
            if box.layout() is not None:
                box.layout().setSpacing(8)
        # Controls take the width they are given instead of their text width,
        # so the panel never grows wider than itself (and never scrolls
        # sideways)
        for w in (content.findChildren(QtWidgets.QAbstractSpinBox)
                  + content.findChildren(QtWidgets.QComboBox)
                  + content.findChildren(QtWidgets.QLineEdit)
                  + content.findChildren(QtWidgets.QPushButton)
                  + content.findChildren(QtWidgets.QCheckBox)):
            w.setSizePolicy(QtWidgets.QSizePolicy.Ignored,
                            QtWidgets.QSizePolicy.Fixed)
            w.setMinimumWidth(60)
        for w in (content.findChildren(QtWidgets.QAbstractSpinBox)
                  + content.findChildren(QtWidgets.QComboBox)):
            w.setFocusPolicy(Qt.StrongFocus)
            w.installEventFilter(self._wheel_guard)

    # ------------------------------------------------------------------
    #  Handlers
    # ------------------------------------------------------------------

    def _on_tool_toggled(self, tool, checked):
        if self._busy:
            return
        if checked:
            self._busy = True
            for t, b in self._tool_buttons.items():
                if t != tool and b.isChecked():
                    b.setChecked(False)
            self._busy = False
            self._tool = tool
            self.tool_changed.emit(tool)
        elif self._tool == tool:               # the user switched it off
            self._tool = TOOL_NONE
            self.tool_changed.emit(TOOL_NONE)

    def _paint_color_button(self):
        r, g, b = self._color
        self._color_btn.setStyleSheet(
            "background-color: rgb(%d, %d, %d); border: 1px solid #555;"
            % (int(round(r * 255)), int(round(g * 255)), int(round(b * 255)))
        )

    def _pick_color(self):
        r, g, b = self._color
        start = QtGui.QColor(int(round(r * 255)), int(round(g * 255)),
                             int(round(b * 255)))
        chosen = QtWidgets.QColorDialog.getColor(start, self, _tr("Line color"))
        if not chosen.isValid():
            return
        self._color = (chosen.redF(), chosen.greenF(), chosen.blueF())
        self._paint_color_button()
        self._write("LineColor", self._color)

    def _write(self, name, value):
        """Write one style property of the active alignment."""
        if self._loading or self._alignment is None:
            return
        obj = self._alignment
        try:
            from InfraAlignment.AlignmentStyle import ensure_style_properties
            ensure_style_properties(obj)
            setattr(obj, name, value)
            if obj.Document is not None:
                obj.Document.recompute()
        except Exception as e:
            App.Console.PrintWarning(
                "[PlanToolPanel] Could not set %s: %s\n" % (name, str(e))
            )
