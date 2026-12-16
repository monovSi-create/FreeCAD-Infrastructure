# -*- coding: utf-8 -*-
# Infrastructure Workbench - Views/ProfileToolPanel.py
#
# Left panel of the Profile View in Edit mode - the counterpart of
# PlanToolPanel: figure tools as icon buttons, then the profile actions.
#
#   Line        click = add PVI (add-points mode), select / drag handles
#   Parabola    click a PVI = parabolic vertical curve (dialog for the length)
#   Arc         click a PVI = circular vertical curve (dialog for the radius)
#   Transition  click a PVI = arc with transition curves
#   Delete      click a figure = delete it (the profile is simply broken there)
#
# The panel only emits signals; ProfileView / ProfileEditMode act on them.

from InfraI18n import tr as _tr
from InfraI18n import combo as _combo
from PySide2 import QtWidgets, QtCore, QtGui
from PySide2.QtCore import Qt

from Views.PlanToolPanel import _WheelGuard

PT_SELECT = "select"
PT_NONE = "none"          # no tool: plain editing (all buttons off)
PT_LINE = "line"
PT_PARABOLA = "parabola"
PT_ARC = "arc"
PT_TRANSITION = "transition"
PT_DELETE = "delete"

CURVE_TOOLS = {PT_PARABOLA: "Parabola", PT_ARC: "Arc", PT_TRANSITION: "Transition"}

_PANEL_WIDTH = 290


def _make_icon(tool):
    size = 32
    pix = QtGui.QPixmap(size, size)
    pix.fill(Qt.transparent)
    p = QtGui.QPainter(pix)
    p.setRenderHint(QtGui.QPainter.Antialiasing)
    pen = QtGui.QPen(QtGui.QColor(40, 40, 40), 2.4)
    pen.setCapStyle(Qt.RoundCap)
    p.setPen(pen)
    path = QtGui.QPainterPath()
    if tool == PT_SELECT:
        arrow = QtGui.QPolygonF([QtCore.QPointF(8, 4), QtCore.QPointF(8, 26),
                                 QtCore.QPointF(14, 20), QtCore.QPointF(19, 29),
                                 QtCore.QPointF(23, 27), QtCore.QPointF(18, 19),
                                 QtCore.QPointF(26, 19)])
        p.setBrush(QtGui.QColor(40, 40, 40))
        p.drawPolygon(arrow)
    elif tool == PT_LINE:
        p.drawLine(5, 26, 27, 6)
    elif tool == PT_PARABOLA:
        path.moveTo(4, 8)
        path.quadTo(16, 40, 28, 8)
        p.drawPath(path)
    elif tool == PT_ARC:
        path.moveTo(5, 26)
        path.quadTo(5, 6, 27, 6)
        p.drawPath(path)
    elif tool == PT_TRANSITION:
        path.moveTo(4, 27)
        path.cubicTo(18, 27, 20, 20, 22, 14)
        path.cubicTo(24, 8, 26, 7, 28, 5)
        p.drawPath(path)
    else:                                    # delete
        pen.setColor(QtGui.QColor(190, 40, 40))
        p.setPen(pen)
        p.drawLine(7, 7, 25, 25)
        p.drawLine(25, 7, 7, 25)
    p.end()
    return QtGui.QIcon(pix)


class ProfileToolPanel(QtWidgets.QWidget):
    tool_changed = QtCore.Signal(str)
    # "new_profile" | "add_points" | "remove_curve"
    action_requested = QtCore.Signal(str)
    kind_changed = QtCore.Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedWidth(_PANEL_WIDTH)
        self._tool = PT_LINE
        self._build()

    # ------------------------------------------------------------------
    def tool(self):
        return self._tool

    def set_tool(self, tool):
        """Select a tool (PT_NONE switches every tool off)."""
        if tool == PT_NONE:
            btn = self._buttons.get(self._tool)
            if btn is not None and btn.isChecked():
                btn.setChecked(False)
            return
        btn = self._buttons.get(tool)
        if btn is not None:
            btn.setChecked(True)

    def toggle_tool(self, tool):
        """Hotkey behaviour: the active tool goes off, any other goes on."""
        self.set_tool(PT_NONE if self._tool == tool else tool)

    def set_kind(self, kind):
        if kind and self._kind.currentText() != kind:
            self._kind.blockSignals(True)
            self._kind.setCurrentText(kind)
            self._kind.blockSignals(False)

    def set_profile_name(self, text):
        self._title.setText(text or _tr("No profile selected"))

    # ------------------------------------------------------------------
    def _build(self):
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
            "QComboBox { min-height: 24px; } QPushButton { min-height: 24px; }"
        )
        scroll.setWidget(content)
        outer.addWidget(scroll)
        self._scroll = scroll
        root = QtWidgets.QVBoxLayout(content)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(10)
        self._wheel_guard = _WheelGuard(self)

        # -- figures ----------------------------------------------------
        box = QtWidgets.QGroupBox(_tr("Figure"))
        grid = QtWidgets.QGridLayout(box)
        grid.setHorizontalSpacing(6)
        grid.setVerticalSpacing(6)
        self._group = QtWidgets.QButtonGroup(self)
        self._group.setExclusive(False)    # a click on the active tool switches it off
        self._busy = False
        self._buttons = {}
        tools = (
            (PT_LINE, _tr("Line: click on empty space to add a PVI (a Function "
                      "profile keeps them in station order, a Polyline joins "
                      "the end nearest to the click). Click a PVI to select "
                      "it, click it again to drag it")),
            (PT_PARABOLA, _tr("Parabola: click a PVI, enter the length")),
            (PT_ARC, _tr("Arc: click a PVI, enter the radius")),
            (PT_TRANSITION, _tr("Transition curves: click a PVI, enter the "
                            "radius and the transition length")),
            (PT_DELETE, _tr("Delete a figure: click a line or a curve. The "
                        "profile is simply broken there")),
        )
        for i, (tool, tip) in enumerate(tools):
            b = QtWidgets.QToolButton()
            b.setIcon(_make_icon(tool))
            b.setIconSize(QtCore.QSize(32, 32))
            b.setCheckable(True)
            b.setToolTip(tip)
            b.setFixedSize(48, 48)
            self._group.addButton(b)
            self._buttons[tool] = b
            grid.addWidget(b, i // 4, i % 4)
            b.toggled.connect(lambda on, t=tool: self._on_toggled(t, on))
        self._buttons[PT_LINE].setChecked(True)
        root.addWidget(box)

        # -- profile ----------------------------------------------------
        pbox = QtWidgets.QGroupBox(_tr("Profile"))
        pv = QtWidgets.QVBoxLayout(pbox)
        pv.setSpacing(8)
        self._title = QtWidgets.QLabel(_tr("No profile selected"))
        self._title.setStyleSheet("font-weight: bold;")
        pv.addWidget(self._title)
        pv.addWidget(QtWidgets.QLabel(_tr("Kind")))
        self._kind = _combo()
        self._kind.addItems(["Function", "Polyline"])
        self._kind.setToolTip(
            _tr("Function: z = f(s), vertical jumps allowed.\n"
            "Polyline: any layout in the development plane."))
        self._kind.currentTextChanged.connect(
            lambda _t: self.kind_changed.emit(self._kind.currentText()))
        pv.addWidget(self._kind)
        for action, text, tip in (
            ("table", _tr("Table view..."),
             _tr("Open the selected profile as a table: PVI, curves, grades, K; "
             "build a profile row by row")),
            ("style", _tr("Display settings..."),
             _tr("Colour, width and line type of the profile, PVI marks, and the "
             "look of the elevations, grades, stations and curve data")),
            ("new_profile", _tr("New profile"),
             _tr("Create a profile on this alignment and start adding points")),
            ("clear", _tr("Delete all geometry"),
             _tr("Delete every point of the selected profile and draw it again")),
            ("remove_curve", _tr("No curve"),
             _tr("Remove the curve from the selected PVI")),
        ):
            b = QtWidgets.QPushButton(text)
            b.setToolTip(tip)
            b.clicked.connect(lambda _=False, a=action: self.action_requested.emit(a))
            pv.addWidget(b)
        root.addWidget(pbox)
        root.addStretch(1)

        for w in (content.findChildren(QtWidgets.QComboBox)
                  + content.findChildren(QtWidgets.QPushButton)):
            w.setSizePolicy(QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Fixed)
            w.setMinimumWidth(60)
        for w in content.findChildren(QtWidgets.QComboBox):
            w.setFocusPolicy(Qt.StrongFocus)
            w.installEventFilter(self._wheel_guard)

    def _on_toggled(self, tool, on):
        if self._busy:
            return
        if on:
            self._busy = True
            for t, b in self._buttons.items():
                if t != tool and b.isChecked():
                    b.setChecked(False)
            self._busy = False
            self._tool = tool
            self.tool_changed.emit(tool)
        elif self._tool == tool:
            self._tool = PT_NONE
            self.tool_changed.emit(PT_NONE)
