# -*- coding: utf-8 -*-
# Infrastructure Workbench - Views/SectionToolPanel.py
#
# Left panel of the Section View in Edit mode - the counterpart of the plan and
# profile panels: drawing tools as icon buttons, the list of the figures of the
# section and the section actions. It only emits signals; SectionView /
# SectionEditMode act on them.

from InfraI18n import tr as _tr
from PySide2 import QtWidgets, QtCore, QtGui
from PySide2.QtCore import Qt

ST_NONE = "none"
ST_POLYLINE = "polyline"
ST_POLYGON = "polygon"
ST_RECT = "rect"
ST_DELETE = "delete"

_PANEL_WIDTH = 290


def _make_icon(tool):
    size = 32
    pix = QtGui.QPixmap(size, size)
    pix.fill(Qt.transparent)
    p = QtGui.QPainter(pix)
    p.setRenderHint(QtGui.QPainter.Antialiasing)
    pen = QtGui.QPen(QtGui.QColor(40, 40, 40), 2.2)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    p.setPen(pen)
    if tool == ST_POLYLINE:
        p.drawPolyline(QtGui.QPolygonF([QtCore.QPointF(4, 24), QtCore.QPointF(12, 8),
                                        QtCore.QPointF(20, 20), QtCore.QPointF(28, 6)]))
    elif tool == ST_POLYGON:
        p.setBrush(QtGui.QColor(120, 150, 230, 90))
        p.drawPolygon(QtGui.QPolygonF([QtCore.QPointF(5, 24), QtCore.QPointF(10, 8),
                                       QtCore.QPointF(24, 6), QtCore.QPointF(28, 22)]))
    elif tool == ST_RECT:
        p.setBrush(QtGui.QColor(120, 150, 230, 90))
        p.drawRect(5, 8, 22, 16)
    else:
        pen.setColor(QtGui.QColor(190, 40, 40))
        p.setPen(pen)
        p.drawLine(7, 7, 25, 25)
        p.drawLine(25, 7, 7, 25)
    p.end()
    return QtGui.QIcon(pix)


class SectionToolPanel(QtWidgets.QWidget):
    tool_changed = QtCore.Signal(str)
    # "bounds" | "style" | "extrude" | "delete_section" | "rename"
    action_requested = QtCore.Signal(str)
    figure_selected = QtCore.Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedWidth(_PANEL_WIDTH)
        self._tool = ST_POLYLINE
        self._busy = False
        self._build()

    def tool(self):
        return self._tool

    def set_tool(self, tool):
        if tool == ST_NONE:
            btn = self._buttons.get(self._tool)
            if btn is not None and btn.isChecked():
                btn.setChecked(False)
            return
        btn = self._buttons.get(tool)
        if btn is not None:
            btn.setChecked(True)

    def toggle_tool(self, tool):
        self.set_tool(ST_NONE if self._tool == tool else tool)

    def set_section_name(self, text):
        self._title.setText(text or _tr("No section"))

    def set_figures(self, figures, selected=None):
        """Fill the list of the figures (dicts of SectionModel)."""
        self._busy = True
        self._list.clear()
        for f in figures:
            item = QtWidgets.QListWidgetItem("%s  (%s, %d pts)" % (f["name"], f["kind"], len(f["pts"])))
            item.setData(Qt.UserRole, f["id"])
            self._list.addItem(item)
            if f["id"] == selected:
                self._list.setCurrentItem(item)
        self._busy = False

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
            "QGroupBox::title { subcontrol-origin: margin; left: 8px; padding: 0 3px; }"
            "QPushButton { min-height: 24px; }")
        scroll.setWidget(content)
        outer.addWidget(scroll)
        root = QtWidgets.QVBoxLayout(content)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(10)

        box = QtWidgets.QGroupBox(_tr("Figure"))
        grid = QtWidgets.QGridLayout(box)
        grid.setHorizontalSpacing(6)
        self._group = QtWidgets.QButtonGroup(self)
        self._group.setExclusive(False)
        self._buttons = {}
        tools = (
            (ST_POLYLINE, _tr("Polyline: click points; right click / Esc ends it. "
                          "Shift = horizontal / vertical segments")),
            (ST_POLYGON, _tr("Polygon: a closed filled outline")),
            (ST_RECT, _tr("Rectangle: click two opposite corners")),
            (ST_DELETE, _tr("Delete a figure: click it")),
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
            grid.addWidget(b, 0, i)
            b.toggled.connect(lambda on, t=tool: self._on_toggled(t, on))
        self._buttons[ST_POLYLINE].setChecked(True)
        root.addWidget(box)

        sbox = QtWidgets.QGroupBox(_tr("Section"))
        sv = QtWidgets.QVBoxLayout(sbox)
        sv.setSpacing(8)
        self._title = QtWidgets.QLabel(_tr("No section"))
        self._title.setStyleSheet("font-weight: bold;")
        sv.addWidget(self._title)
        self._list = QtWidgets.QListWidget()
        self._list.setMaximumHeight(120)
        self._list.setToolTip(_tr("The figures drawn in this section"))
        self._list.currentItemChanged.connect(self._on_list)
        sv.addWidget(self._list)
        for action, text, tip in (
            ("bounds", _tr("Boundaries and station..."),
             _tr("Station, skew angle and the boundaries of the section "
             "(left, right, lower, upper)")),
            ("style", _tr("Display settings..."),
             _tr("How the section looks on the Plan and the Profile View: line, "
             "head symbols, label, extent")),
            ("extrude", _tr("Extrude along alignment..."),
             _tr("Make a solid by pulling the selected figure along the alignment "
             "and its profile")),
            ("rename", _tr("Rename..."), _tr("Name of the section")),
            ("delete_section", _tr("Delete section"),
             _tr("Delete this section and the figures drawn in it")),
        ):
            b = QtWidgets.QPushButton(text)
            b.setToolTip(tip)
            b.setSizePolicy(QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Fixed)
            b.clicked.connect(lambda _=False, a=action: self.action_requested.emit(a))
            sv.addWidget(b)
        root.addWidget(sbox)
        root.addStretch(1)

    def _on_list(self, cur, _prev):
        if self._busy or cur is None:
            return
        self.figure_selected.emit(int(cur.data(Qt.UserRole)))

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
            self._tool = ST_NONE
            self.tool_changed.emit(ST_NONE)
