# -*- coding: utf-8 -*-
# Infrastructure Workbench - Views/AlignmentBuilder.py
#
# AlignmentBuilder - interactive construction of an alignment in the Plan
# view (the "add points" mode). Replaces the old "every click appends a PI"
# logic with figure-aware construction:
#
#   Line  - a click appends a point. After an arc the line is constrained to
#           the arc end tangent (the alignment stays smooth).
#   Arc   - tangent arc: it starts at the last point along the last
#           tangent and ends where the user clicks (radius follows from that).
#           R key = lock a radius; then the cursor only chooses side/length.
#           Without a tangent (first figure, or after Esc) the arc is built
#           through 3 points: start (last point), a point on the arc, end.
#
# Keys (Plan view has focus):
#   Ctrl+1 / Ctrl+2     Line / Arc  (the last point carries over)
#   R                   lock / unlock arc radius (arc tool)
#   Esc                 cancel a half-made arc; else reset the tangent binding
#   Esc, Esc            finish construction (RMB finishes immediately)
#
# All geometry lives in InfraAlignment/AlignmentConstruction.py. An arc is
# stored as PI points + CurveParams (see AlignmentElements), so the result
# stays editable with the existing PI handles.

from InfraI18n import tr as _tr
import json

import FreeCAD as App
from FreeCAD import Vector

from PySide2 import QtWidgets, QtCore
from PySide2.QtCore import Qt
from PySide2.QtGui import QPen, QColor, QFont, QBrush

from InfraAlignment import AlignmentConstruction as C
from Views.PlanToolPanel import TOOL_LINE, TOOL_ARC, TOOL_CLOTHOID

COLOR_LINE_PREVIEW = QColor(100, 200, 100, 220)
COLOR_ARC_PREVIEW = QColor(30, 150, 255, 230)
COLOR_GUIDE = QColor(120, 120, 120, 150)
COLOR_BAD = QColor(220, 60, 60, 200)

_MIN_STEP = 1e-3   # clicks closer than this to the last point are ignored


class AlignmentBuilder:
    """Construction state machine; created and owned by PlanView."""

    def __init__(self, plan_view):
        self._pv = plan_view
        self._obj = None
        self._pending = []         # clicked middle point of a 3-point arc
        self._free_start = False   # tangent binding dropped (Esc)
        self._esc_armed = False    # one Esc already pressed -> next finishes
        self._radius_lock = 0.0    # 0 = free radius

    # ------------------------------------------------------------------
    #  Lifecycle
    # ------------------------------------------------------------------

    def start(self, obj):
        self._obj = obj
        self._pending = []
        self._free_start = False
        self._esc_armed = False
        self._radius_lock = 0.0
        self._show_status()

    def stop(self):
        self._pv._clear_add_preview()
        self._obj = None
        self._pending = []

    def on_tool_changed(self, tool):
        """Switching figure keeps the last point; half-made input is dropped."""
        if self._obj is None:
            return
        self._pending = []
        self._esc_armed = False
        self._pv._clear_add_preview()
        self._show_status()

    # ------------------------------------------------------------------
    #  Model access
    # ------------------------------------------------------------------

    def _points(self):
        return [(p.x, p.y, p.z) for p in self._obj.Points]

    def _curves(self):
        try:
            return json.loads(self._obj.CurveParams) if self._obj.CurveParams else {}
        except Exception:
            return {}

    def _last_element_is_arc(self):
        try:
            elements = json.loads(self._obj.Elements)
            # a clothoid is a curved end too: the tangent line must follow it
            return bool(elements) and elements[-1].get("type") in ("Arc", "Clothoid")
        except Exception:
            return False

    def _tangent(self):
        """End tangent of the alignment, or None when not bound."""
        if self._free_start:
            return None
        return C.last_segment_direction(self._points())

    def _tool(self):
        return self._pv.current_tool()

    def _write(self, points, curves):
        obj = self._obj
        obj.CurveParams = json.dumps(curves) if curves else ""
        obj.Points = [Vector(p[0], p[1], p[2]) for p in points]
        App.ActiveDocument.recompute()
        from Views.ViewSyncBus import get_bus
        get_bus().notify_alignment_changed(obj)

    # ------------------------------------------------------------------
    #  Geometry for the current tool / cursor
    # ------------------------------------------------------------------

    def _arc_info(self, cursor):
        """Arc (dict) / "straight" / None for the cursor, arc tool only."""
        pts = self._points()
        if not pts:
            return None
        p0 = pts[-1][:2]
        t = self._tangent()
        if t is not None:
            if self._radius_lock > 0:
                return C.tangent_arc_fixed_radius(p0, t, self._radius_lock, cursor)
            return C.tangent_arc(p0, t, cursor)
        if len(self._pending) == 1:
            return C.three_point_arc(p0, self._pending[0], cursor)
        return None

    def _line_point(self, cursor):
        """Point a line click would add, or None if not allowed."""
        pts = self._points()
        if not pts:
            return cursor
        last = pts[-1][:2]
        t = self._tangent()
        if t is not None and self._last_element_is_arc():
            return C.project_on_ray(last, t, cursor)
        if C._len(C._sub(cursor, last)) < _MIN_STEP:
            return None
        return cursor

    # ------------------------------------------------------------------
    #  Mouse
    # ------------------------------------------------------------------

    def handle_click(self, wx, wy):
        """LMB in construction mode. Always consumes the click."""
        if self._obj is None:
            return True
        cursor = (wx, wy)
        pts = self._points()
        tool = self._tool()

        if tool == TOOL_CLOTHOID:
            self._say(_tr("Clothoids are inserted into a finished alignment: "
                      "Esc Esc to finish, then click a line and the adjacent arc."))
            return True

        # First click of any figure on an empty alignment = start point
        if not pts:
            self._commit_points([(wx, wy, 0.0)], self._curves())
            return True

        if tool == TOOL_LINE:
            p = self._line_point(cursor)
            if p is None:
                self._say(_tr("Point must be ahead of the arc end (tangent line)."))
                return True
            self._commit_points(pts + [(p[0], p[1], pts[-1][2])], self._curves())
            return True

        # ---- Arc ----
        if self._tangent() is None:
            # 3-point arc: start = last point, 1st click = point on arc, 2nd = end
            if not self._pending:
                self._pending = [cursor]
                self._show_status()
                return True
            info = self._arc_info(cursor)
            if not isinstance(info, dict):
                self._say(_tr("Cannot build an arc through these points "
                          "(collinear or turns more than 170 deg)."))
                return True
            self._commit_arc(info)
            return True

        info = self._arc_info(cursor)
        if info == "straight":
            p = self._line_point(cursor)
            if p is not None:
                self._commit_points(pts + [(p[0], p[1], pts[-1][2])], self._curves())
            return True
        if not isinstance(info, dict):
            self._say(_tr("End point must be ahead of the start tangent "
                      "(arc turns less than 170 deg)."))
            return True
        self._commit_arc(info)
        return True

    def _commit_arc(self, info):
        new_pts, new_curves = C.append_arc(self._points(), self._curves(), info)
        self._commit_points(new_pts, new_curves)

    def _commit_points(self, points, curves):
        self._pending = []
        self._free_start = False     # a new figure re-establishes the tangent
        self._esc_armed = False
        self._pv._clear_add_preview()
        self._write(points, curves)
        self._show_status()

    def handle_move(self, wx, wy):
        """Draw the preview of the figure under construction."""
        if self._obj is None:
            return
        pv = self._pv
        pv._clear_add_preview()
        pts = self._points()
        if not pts:
            return
        cursor = (wx, wy)
        last = pts[-1][:2]
        tool = self._tool()

        if tool == TOOL_LINE:
            p = self._line_point(cursor)
            if p is None:
                return
            self._add_line(last, p, COLOR_LINE_PREVIEW, Qt.DashLine)
            return
        if tool != TOOL_ARC:
            return

        if self._tangent() is None:
            if not self._pending:
                self._add_line(last, cursor, COLOR_GUIDE, Qt.DotLine)
                return
            mid = self._pending[0]
            self._add_marker(mid)
            info = self._arc_info(cursor)
            if isinstance(info, dict):
                self._draw_arc_preview(info)
            else:
                self._add_line(last, mid, COLOR_BAD, Qt.DotLine)
                self._add_line(mid, cursor, COLOR_BAD, Qt.DotLine)
            return

        info = self._arc_info(cursor)
        if info == "straight":
            self._add_line(last, cursor, COLOR_LINE_PREVIEW, Qt.DashLine)
        elif isinstance(info, dict):
            self._draw_arc_preview(info)
        else:
            self._add_line(last, cursor, COLOR_BAD, Qt.DotLine)

    # ------------------------------------------------------------------
    #  Keys
    # ------------------------------------------------------------------

    def handle_key(self, event):
        """Return True if the key was consumed."""
        if self._obj is None:
            return False
        key = event.key()
        text = event.text()
        shift = bool(event.modifiers() & Qt.ControlModifier)   # Ctrl+digit
        try:
            nvk = event.nativeVirtualKey()
        except Exception:
            nvk = 0

        # Ctrl+1 / Ctrl+2 / Ctrl+3: layout independent (digit row VK codes)
        if shift:
            if key in (Qt.Key_1, Qt.Key_Exclam) or nvk == 0x31:
                self._pv._panel.set_tool(TOOL_LINE)
                return True
            if key in (Qt.Key_2, Qt.Key_At, Qt.Key_QuoteDbl) or nvk == 0x32:
                self._pv._panel.set_tool(TOOL_ARC)
                return True
            if key in (Qt.Key_3, Qt.Key_NumberSign) or nvk == 0x33:
                self._pv._panel.set_tool(TOOL_CLOTHOID)
                self._say(_tr("Clothoid tool: finish construction (Esc Esc), then "
                          "click a line and the adjacent arc."))
                return True

        if key == Qt.Key_Escape:
            self._on_escape()
            return True

        # R (Latin) or the Cyrillic key at the same physical place (U+043A / U+041A)
        if text in ("r", "R", "\u043a", "\u041a") or nvk == 0x52:
            if self._tool() == TOOL_ARC:
                self._ask_radius()
                return True
        return False

    def _on_escape(self):
        if self._pending:
            self._pending = []
            self._pv._clear_add_preview()
            self._say(_tr("Arc point cancelled."))
            return
        if not self._esc_armed:
            self._esc_armed = True
            self._free_start = True
            self._pv._clear_add_preview()
            self._say(_tr("Tangent binding reset (arcs use 3 points, lines are free). "
                      "Esc again = finish and switch the tool off."))
            return
        self._pv._stop_add_points()
        self._pv._panel.set_tool("none")          # Esc also switches the tool off

    def _ask_radius(self):
        value, ok = QtWidgets.QInputDialog.getDouble(
            self._pv, _tr("Arc radius"), _tr("Radius, m (0 = free radius):"),
            self._radius_lock, 0.0, 1.0e6, 2
        )
        if ok:
            self._radius_lock = float(value)
            self._show_status()

    # ------------------------------------------------------------------
    #  Preview drawing
    # ------------------------------------------------------------------

    def _pen(self, color, width=2.0, style=Qt.SolidLine):
        pen = QPen(color, width)
        pen.setCosmetic(True)
        pen.setStyle(style)
        return pen

    def _add_line(self, a, b, color, style):
        item = self._pv._scene.addLine(a[0], -a[1], b[0], -b[1],
                                       self._pen(color, 2.0, style))
        item.setZValue(60)
        self._pv._add_preview_items.append(item)

    def _add_marker(self, p):
        r = 4.0
        item = self._pv._scene.addEllipse(
            -r, -r, 2 * r, 2 * r, self._pen(COLOR_ARC_PREVIEW, 2.0),
            QBrush(QColor(30, 150, 255, 120)))
        item.setFlag(QtWidgets.QGraphicsItem.ItemIgnoresTransformations)
        item.setPos(p[0], -p[1])
        item.setZValue(61)
        self._pv._add_preview_items.append(item)

    def _draw_arc_preview(self, info):
        poly = C.arc_polyline(info)
        pen = self._pen(COLOR_ARC_PREVIEW, 2.5)
        scene = self._pv._scene
        for k in range(len(poly) - 1):
            item = scene.addLine(poly[k][0], -poly[k][1],
                                 poly[k + 1][0], -poly[k + 1][1], pen)
            item.setZValue(60)
            self._pv._add_preview_items.append(item)
        # tangent guides start -> PI -> end
        self._add_line(info["start"], info["pi"], COLOR_GUIDE, Qt.DotLine)
        self._add_line(info["pi"], info["end"], COLOR_GUIDE, Qt.DotLine)
        mid = poly[len(poly) // 2]
        lbl = scene.addSimpleText("R=%.1f m" % info["radius"], QFont("Arial", 0))
        lbl.setFlag(QtWidgets.QGraphicsItem.ItemIgnoresTransformations)
        lbl.setBrush(QBrush(QColor(0, 90, 200)))
        lbl.setPos(mid[0], -mid[1])
        lbl.setZValue(62)
        self._pv._add_preview_items.append(lbl)

    # ------------------------------------------------------------------
    #  Status line
    # ------------------------------------------------------------------

    def _say(self, text):
        self._pv._status.setText(text)

    def _show_status(self):
        tool = self._tool()
        if tool == TOOL_ARC:
            if self._tangent() is not None:
                what = _tr("Arc (tangent)")
                if self._radius_lock > 0:
                    what += " R=%.1f" % self._radius_lock
                hint = _tr("click = arc end")
            elif self._pending:
                what = _tr("Arc (3 points)")
                hint = _tr("click = arc end")
            else:
                what = _tr("Arc (3 points)")
                hint = _tr("click = point on arc")
            hint += " | R = radius"
        else:
            what = _tr("Line")
            hint = _tr("click = add point")
        self._say(_tr("%s: %s | Ctrl+1 Line, Ctrl+2 Arc | Esc = reset tangent, "
                      "Esc Esc / RMB = finish") % (what, hint))
