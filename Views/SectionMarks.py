# -*- coding: utf-8 -*-
# Infrastructure Workbench - Views/SectionMarks.py
#
# Shared by the Plan and the Profile View:
#   - drawing helpers for the mark of a DEFINED cross section (line from its
#     style, head symbols, label) and for the PREVIEW mark (a dashed line of
#     annotative size: 60 m on the plan, 1/5 of the widget height on the
#     profile);
#   - SectionInteraction: creating sections with the mouse (tool "Section") and
#     moving them by dragging; the right-click menu of a section mark.
#
# A mark's items carry setData(0, section name) so that clicks find them.

import math

import FreeCAD as App

from PySide2 import QtWidgets, QtCore, QtGui
from PySide2.QtCore import Qt, QPointF
from PySide2.QtGui import QPen, QBrush, QColor, QFont, QPainterPath

from CrossSection import SectionStyle as SS
from CrossSection import SectionTools as T

PREVIEW_PLAN_LENGTH = 60.0          # m, the preview line on the plan
PREVIEW_PROFILE_FRACTION = 5.0      # 1/5 of the widget height on the profile
COLOR_PREVIEW = QColor(40, 90, 200)

_DASH = {"Solid": Qt.SolidLine, "Dash": Qt.DashLine, "Dot": Qt.DotLine,
         "DashDot": Qt.DashDotLine}


def qcolor(rgb):
    return QColor(int(rgb[0] * 255), int(rgb[1] * 255), int(rgb[2] * 255))


def style_pen(style, active=False):
    pen = QPen(qcolor(style["LineColor"]), style["LineWidth"] + (1.0 if active else 0.0))
    pen.setCosmetic(True)
    pen.setStyle(_DASH.get(style["LineStyle"], Qt.DashLine))
    return pen


def head_item(scene, parent, style, x, y, dx, dy):
    """Head symbol at the end (x, y) of a section line. (dx, dy) = the
    direction of view on the SCREEN (unit). Drawn in pixels, whatever the zoom."""
    kind = style["HeadStyle"]
    if kind == "None":
        return None
    size = max(style["HeadSize"], 2.0)
    col = qcolor(style["LineColor"])
    path = QPainterPath()
    if kind == "Circle":
        path.addEllipse(QPointF(0, 0), size / 2.0, size / 2.0)
    else:
        # stem along the direction of view + an arrow head
        L = size * 1.8
        ex, ey = dx * L, dy * L
        px, py = -dy, dx
        path.moveTo(0, 0)
        path.lineTo(ex, ey)
        b = size * 0.55
        path.moveTo(ex, ey)
        path.lineTo(ex - dx * b + px * b * 0.6, ey - dy * b + py * b * 0.6)
        path.moveTo(ex, ey)
        path.lineTo(ex - dx * b - px * b * 0.6, ey - dy * b - py * b * 0.6)
    item = scene.addPath(path, style_pen(dict(style, LineStyle="Solid")),
                         QBrush(col) if kind == "Circle" else QBrush(Qt.NoBrush))
    item.setFlag(QtWidgets.QGraphicsItem.ItemIgnoresTransformations, True)
    item.setPos(x, y)
    item.setZValue(16)
    if parent is not None:
        item.setParentItem(parent)
    return item


def label_item(scene, parent, text, style, x, y, off_x=6.0, off_y=-4.0):
    """The label of a section: an annotative text (the AnnotativeManager of the
    view gives it the size of the declared scale) next to (x, y)."""
    if not style["ShowLabel"] or not text:
        return None
    font = QFont("Arial")
    font.setPointSizeF(max(style["LabelFontSize"], 1.0))
    font.setBold(bool(style["LabelBold"]))
    lbl = scene.addSimpleText(text, font)
    lbl.setBrush(QBrush(qcolor(style["LineColor"])))
    lbl.setFlag(QtWidgets.QGraphicsItem.ItemIgnoresTransformations, True)
    lbl.setTransform(QtGui.QTransform.fromTranslate(off_x, off_y - lbl.boundingRect().height()))
    lbl.setPos(x, y)
    lbl.setZValue(20)
    if parent is not None:
        lbl.setParentItem(parent)
    return lbl


def dash_line(scene, x1, y1, x2, y2, color=COLOR_PREVIEW, width=1.6):
    pen = QPen(color, width)
    pen.setCosmetic(True)
    pen.setStyle(Qt.DashLine)
    item = scene.addLine(x1, y1, x2, y2, pen)
    item.setZValue(14)
    return item


def section_at_items(items):
    """The CrossSection object whose mark is among the scene items, or None."""
    doc = App.ActiveDocument
    if doc is None:
        return None
    for it in items:
        name = it.data(0)
        if name:
            obj = doc.getObject(str(name))
            if obj is not None and T.is_section(obj):
                return obj
    return None


# ---------------------------------------------------------------------------
#  Mouse: creating and moving sections on the Plan and the Profile View
# ---------------------------------------------------------------------------

class SectionInteraction:
    """Owned by a PlanView or ProfileView.

    owner must provide:  _alignment, _view (graphics view), _scene,
                         station_at_scene(x, y) -> local station or None,
                         and the scene must provide draw_drag_mark(obj, station)
                         / clear_drag_mark().
    """

    DRAG_PX = 4

    def __init__(self, owner):
        self.owner = owner
        self.tool_on = False
        self._drag = None          # (section object, press pos, moved?, station)

    # ---- tool -----------------------------------------------------------
    def set_tool(self, on):
        self.tool_on = bool(on)
        try:
            self.owner._view.setCursor(Qt.CrossCursor if on else Qt.ArrowCursor)
        except Exception:
            pass

    # ---- events (return True when the event was used) -------------------
    def press(self, event, sx, sy):
        if event.button() != Qt.LeftButton or self.owner._alignment is None:
            return False
        view = self.owner._view
        if self.tool_on:
            local = self.owner.station_at_scene(sx, sy)
            if local is not None:
                self.create(local)
            return True
        rect = view.mapToScene(QtCore.QRect(event.pos().x() - 5, event.pos().y() - 5, 10, 10)).boundingRect()
        sec = section_at_items(self.owner._scene.items(rect))
        if sec is None:
            return False
        self._drag = [sec, event.pos(), False, float(sec.Station)]
        return True

    def move(self, event, sx, sy):
        if self._drag is None:
            return False
        sec, p0, moved, _ = self._drag
        if not moved and (event.pos() - p0).manhattanLength() < self.DRAG_PX:
            return True
        local = self.owner.station_at_scene(sx, sy)
        if local is not None:
            self._drag[2] = True
            self._drag[3] = T.clamp_station(self.owner._alignment, local)
            self.owner._scene.draw_drag_mark(sec, self._drag[3])
            self.owner._status.setText("Section '%s' -> %s" % (sec.Label, _pk(self.owner._alignment, self._drag[3])))
        return True

    def release(self, event, sx, sy):
        if self._drag is None:
            return False
        sec, _p0, moved, station = self._drag
        self._drag = None
        self.owner._scene.clear_drag_mark()
        from Views.ViewSyncBus import get_bus
        if moved:
            try:
                sec.Station = station
                sec.Document.recompute()
            except Exception:
                pass
        try:
            Gui_select(sec)
        except Exception:
            pass
        get_bus().set_active_section(sec, source=self.owner)
        return True

    def cancel(self):
        if self._drag is not None:
            self._drag = None
            try:
                self.owner._scene.clear_drag_mark()
            except Exception:
                pass
            return True
        return False

    # ---- actions --------------------------------------------------------
    def create(self, local):
        al = self.owner._alignment
        sec = T.make_section(al, T.clamp_station(al, local))
        from Views.ViewSyncBus import get_bus
        get_bus().set_active_section(sec, source=self.owner)
        try:
            self.owner._status.setText("Created '%s' at %s. Drag it to move; right click for its settings."
                                       % (sec.Label, _pk(al, float(sec.Station))))
        except Exception:
            pass
        return sec

    def menu(self, sec, global_pos):
        """Right-click menu of a section mark."""
        menu = QtWidgets.QMenu(self.owner)
        menu.addAction("Open in Section View").triggered.connect(lambda: open_in_section_view(sec, self.owner))
        menu.addAction("Display settings...").triggered.connect(lambda: open_style(sec, self.owner))
        menu.addAction("Boundaries and station...").triggered.connect(lambda: open_bounds(sec, self.owner))
        menu.addSeparator()
        menu.addAction("Delete section").triggered.connect(lambda: delete_section(sec))
        menu.exec_(global_pos)


def Gui_select(obj):
    import FreeCADGui as Gui
    Gui.Selection.clearSelection()
    Gui.Selection.addSelection(obj)


def _pk(alignment, local):
    try:
        from InfraAlignment.AlignmentStyle import format_station
        return format_station("PK {pk}+{rest:05.2f}", local + T.start_station(alignment))
    except Exception:
        return "%.2f" % local


def open_in_section_view(sec, owner=None):
    from Views.ViewSyncBus import get_bus
    get_bus().set_active_section(sec, source=owner)
    try:
        from Views.ViewLayoutManager import ViewLayoutManager, LAYOUT_SECTION
        ViewLayoutManager.instance().open_layout(LAYOUT_SECTION)
    except Exception:
        pass


def open_style(sec, parent=None):
    from Views.SectionDialogs import SectionStyleDialog
    SectionStyleDialog(sec, parent).exec_()


def open_bounds(sec, parent=None):
    from Views.SectionDialogs import BoundsDialog
    BoundsDialog(sec, parent).exec_()


def delete_section(sec):
    doc = sec.Document
    doc.removeObject(sec.Name)
    doc.recompute()
