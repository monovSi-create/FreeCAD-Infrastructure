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

from InfraI18n import tr as _tr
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


def bound_handle(scene, parent, name, kind, x, y, shape="diamond"):
    """A small handle (constant pixel size) on an end of the active section's
    mark; dragging it changes a boundary. setData(4, (section name, kind))."""
    r = 5.0
    path = QPainterPath()
    path.moveTo(0, -r)
    path.lineTo(r, 0)
    path.lineTo(0, r)
    path.lineTo(-r, 0)
    path.closeSubpath()
    pen = QPen(QColor(210, 50, 50), 1.4)
    pen.setCosmetic(True)
    it = scene.addPath(path, pen, QBrush(QColor(255, 225, 225)))
    it.setFlag(QtWidgets.QGraphicsItem.ItemIgnoresTransformations, True)
    it.setPos(x, y)
    it.setZValue(50)
    it.setData(4, (name, kind))
    if parent is not None:
        it.setParentItem(parent)
    return it


def handle_at_items(items):
    """(section object, kind) of a boundary handle among the items, or None."""
    doc = App.ActiveDocument
    if doc is None:
        return None
    for it in items:
        tag = it.data(4)
        if tag:
            obj = doc.getObject(str(tag[0]))
            if obj is not None and T.is_section(obj):
                return obj, str(tag[1])
    return None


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
        self._pdrag = False        # the handle of the PREVIEW mark is dragged
        self._bdrag = None         # [section object, kind] while a boundary handle is dragged
        self._bvalue = None        # the new boundaries (wl, wr, z0, z1)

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
        if self.owner.preview_handle_hit(event.pos()):
            self._pdrag = True
            return True
        if self.tool_on:
            local = self.owner.station_at_scene(sx, sy)
            if local is not None:
                self.create(local)
            return True
        hit_items = view.items(QtCore.QRect(event.pos().x() - 6, event.pos().y() - 6, 12, 12))
        h = handle_at_items(hit_items)
        if h is not None:
            self._bdrag = [h[0], h[1]]
            return True
        sec = section_at_items(hit_items)
        if sec is None:
            return False
        self._drag = [sec, event.pos(), False, float(sec.Station)]
        return True

    def _request_preview(self, sx, sy):
        local = self.owner.station_at_scene(sx, sy)
        if local is None:
            return
        al = self.owner._alignment
        local = T.clamp_station(al, local)
        from Views.ViewSyncBus import get_bus, ViewEvent
        get_bus().publish(ViewEvent("section_preview_request", source=self.owner,
                                    alignment=al, station=local))
        try:
            self.owner._status.setText(_tr("Section preview: %s") % _pk(al, local))
        except Exception:
            pass

    def move(self, event, sx, sy):
        if self._pdrag:
            self._request_preview(sx, sy)
            return True
        if self._bdrag is not None:
            sec, kind = self._bdrag
            b = self.owner.bound_from_scene(sec, kind, sx, sy)
            if b is not None:
                self._bvalue = b
                self.owner._scene.draw_drag_mark(sec, float(sec.Station), bounds=b)
                self.owner._status.setText(_tr("Section '%s': left %.2f  right %.2f  z %.2f .. %.2f") % ((sec.Label,) + tuple(b)))
            return True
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
            self.owner._status.setText(_tr("Section '%s' -> %s") % (sec.Label, _pk(self.owner._alignment, self._drag[3])))
        return True

    def release(self, event, sx, sy):
        if self._pdrag:
            self._request_preview(sx, sy)
            self._pdrag = False
            return True
        if self._bdrag is not None:
            sec, kind = self._bdrag
            val, self._bdrag, self._bvalue = self._bvalue, None, None
            self.owner._scene.clear_drag_mark()
            if val is not None:
                wl, wr, z0, z1 = val
                try:
                    sec.WidthLeft, sec.WidthRight, sec.ZMin, sec.ZMax = wl, wr, z0, z1
                    # a fixed extent would ignore the new boundary
                    if kind in ("left", "right") and sec.PlanExtent == "Fixed":
                        sec.PlanExtent = "Bounds"
                    if kind in ("top", "bottom") and sec.ProfileExtent == "Fixed":
                        sec.ProfileExtent = "Bounds"
                    sec.Document.recompute()
                except Exception:
                    pass
            return True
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
        # source=None: every view reacts, the clicking one too (it shows the
        # boundary handles of the now active section)
        get_bus().set_active_section(sec, source=None)
        return True

    def cancel(self):
        if self._pdrag:
            self._pdrag = False
            return True
        if self._bdrag is not None:
            self._bdrag = self._bvalue = None
            try:
                self.owner._scene.clear_drag_mark()
            except Exception:
                pass
            return True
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
        get_bus().set_active_section(sec, source=None)
        try:
            self.owner._status.setText(_tr("Created '%s' at %s. Drag it to move; right click for its settings.")
                                       % (sec.Label, _pk(al, float(sec.Station))))
        except Exception:
            pass
        return sec

    def menu(self, sec, global_pos):
        """Right-click menu of a section mark."""
        menu = QtWidgets.QMenu(self.owner)
        menu.addAction(_tr("Open in Section View")).triggered.connect(lambda: open_in_section_view(sec, self.owner))
        menu.addAction(_tr("Display settings...")).triggered.connect(lambda: open_style(sec, self.owner))
        menu.addAction(_tr("Boundaries and station...")).triggered.connect(lambda: open_bounds(sec, self.owner))
        menu.addSeparator()
        menu.addAction(_tr("Delete section")).triggered.connect(lambda: delete_section(sec))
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


def find_view(cls, alignment=None):
    """An open widget of class `cls` (for `alignment` if given), or None."""
    for w in QtWidgets.QApplication.allWidgets():
        try:
            if isinstance(w, cls) and (alignment is None or w._alignment is alignment):
                return w
        except RuntimeError:
            continue
    return None


def open_in_section_view(sec, owner=None, edit=True):
    """Go to the Section View with `sec` active (opened if needed), in Edit
    mode when `edit`."""
    from Views.ViewSyncBus import get_bus
    from Views.SectionView import SectionView
    al = sec.ParentAlignment
    bus = get_bus()
    if find_view(SectionView, al) is None:
        try:
            bus.set_active_alignment(al)
            from Views.ViewLayoutManager import ViewLayoutManager, LAYOUT_SECTION
            ViewLayoutManager.instance().open_layout(LAYOUT_SECTION)
        except Exception:
            pass
    bus.set_active_section(sec, source=None)
    sv = find_view(SectionView, al)
    if sv is not None:
        sv._open_section(sec)
        if edit:
            sv.set_editing(True)
        try:
            sv.window().raise_()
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


def preview_handle(scene, x, y):
    """The handle of the PREVIEW mark on the plan (constant pixel size):
    drag it along the alignment to move the preview. setData(5, "preview")."""
    r = 6.0
    path = QPainterPath()
    path.moveTo(0, -r)
    path.lineTo(r, 0)
    path.lineTo(0, r)
    path.lineTo(-r, 0)
    path.closeSubpath()
    pen = QPen(COLOR_PREVIEW, 1.6)
    pen.setCosmetic(True)
    it = scene.addPath(path, pen, QBrush(QColor(210, 225, 255)))
    it.setFlag(QtWidgets.QGraphicsItem.ItemIgnoresTransformations, True)
    it.setPos(x, y)
    it.setZValue(31)
    it.setData(5, "preview")
    return it
