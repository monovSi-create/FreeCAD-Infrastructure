# -*- coding: utf-8 -*-
# Infrastructure Workbench - Views/AlignmentEditMode.py
#
# AlignmentEditMode - interactive PI point editing for Plan View.
#
# Features:
#   1. Drag PI points (LMB on handle + drag)
#   2. Delete selected point (X key)
#   3. Insert point on segment (I key when segment selected + LMB)
#   4. Add point at end (I key when nothing selected + LMB)
#   5. Tabular geometry editor (RMB on axis -> "Edit Geometry...")
#   6. Insert arc between two adjacent segments
#      (select two segments -> I key -> drag cursor to set radius -> LMB)
#
# Sub-states:
#   IDLE          - handles visible, hover highlighting active
#   DRAG_POINT    - dragging a PI point handle
#   SEG_SELECTED  - one segment highlighted/selected
#   TWO_SEG       - two adjacent segments selected (arc mode ready)
#   INSERT_SEG    - I pressed, inserting point on selected segment
#   INSERT_END    - I pressed with no segment, appending to end
#   ARC_PREVIEW   - cursor controls arc radius, live preview shown
#
# Coordinate system:
#   scene_x = world_x,   scene_y = -world_y  (Qt Y flipped)

from InfraI18n import tr as _tr
import math
import json

import FreeCAD as App
from FreeCAD import Vector

from PySide2 import QtWidgets, QtCore, QtGui
from PySide2.QtCore import Qt, QPointF
from PySide2.QtGui import QPen, QBrush, QColor, QFont

from InfraAlignment import AlignmentConstruction as C
from InfraAlignment import SpiralGeometry as G
from Views.PlanToolPanel import TOOL_CLOTHOID, TOOL_DELETE, TOOL_LINE, TOOL_ARC
from InfraAlignment import AlignmentGaps as AG


# Sub-state constants
IDLE         = "idle"
DRAG_POINT   = "drag"
SEG_SELECTED = "seg_sel"
TWO_SEG      = "two_seg"
INSERT_SEG   = "ins_seg"
INSERT_END   = "ins_end"
ARC_PREVIEW  = "arc_prev"
RADIUS_DRAG  = "rad_drag"   # dragging the radius handle at an arc midpoint
CLOTHOID_DRAG = "cl_drag"   # dragging an end handle of a clothoid
COLOR_CLOTHOID_HANDLE = QColor( 60, 180,  75, 240)
COLOR_CLOTHOID_PREVIEW = QColor( 40, 160,  60, 230)
COLOR_PICK            = QColor(255, 140,   0, 230)

# Visual constants
COLOR_RADIUS_HANDLE   = QColor( 30, 150, 255, 235)
COLOR_RADIUS_HOVER    = QColor(255, 220,   0, 255)
COLOR_HANDLE_NORMAL   = QColor(255, 140,   0, 220)
COLOR_HANDLE_HOVER    = QColor(255, 220,   0, 255)
COLOR_HANDLE_SELECTED = QColor(255,  40,  40, 255)
COLOR_SEG_SELECTED    = QColor( 30, 150, 255, 230)
COLOR_PREVIEW         = QColor(100, 200, 100, 220)
COLOR_ARC_PREVIEW     = QColor( 30, 150, 255, 220)

HANDLE_RADIUS_PX = 7    # visual radius in screen pixels
HIT_RADIUS_PX    = 12   # click detection radius in screen pixels
SEG_HIT_PX       = 8    # segment click detection in screen pixels


class AlignmentEditMode:
    """
    Interactive alignment PI editing for Plan View.

    Created by PlanView when an alignment is loaded.
    Receives mouse/keyboard events routed from PlanGraphicsView.

    Call refresh() after the scene is fully rebuilt to re-add handles.
    Call set_alignment(obj) when switching to a different alignment.
    Call deactivate() to remove all edit items and stop editing.
    """

    def __init__(self, scene, graphics_view, plan_view):
        self._scene = scene
        self._gview = graphics_view
        self._pview = plan_view

        self._obj     = None
        self._state   = IDLE
        self._active  = False
        self.enabled  = True    # PlanView turns this off in Drawing mode

        # Selection state
        self._sel_pt_idx  = None   # selected PI point index
        self._hover_pt_idx = None  # hovered PI point index
        self._sel_seg_idx  = None  # first selected segment index
        self._sel_seg2_idx = None  # second selected segment (arc mode)

        # Drag state
        self._drag_pt_idx  = None
        self._drag_orig    = None  # (x, y, z) original point position
        self._drag_start   = None  # (x, y) world position where drag began (press)

        # Arc preview state
        self._arc_radius   = 0.0

        # Radius handles (one per arc, at the arc midpoint)
        self._arc_handles  = []   # dicts, see _rebuild_arc_handles
        self._rad_drag     = None # the dict being dragged
        self._rad_value    = 0.0  # radius under the cursor while dragging

        # Clothoid handles (squares at both ends of every clothoid)
        self._cl_handles   = []   # dicts, see _rebuild_arc_handles
        self._cl_drag      = None # the dict being dragged
        self._cl_value     = 0.0  # clothoid length under the cursor
        self._cl_first     = None # element index picked first (clothoid tool)

        # Graphics items
        self._handles      = []   # QGraphicsEllipseItem per PI
        self._preview      = []   # temporary overlay items

    # -------------------------------------------------------------------------
    #  Lifecycle
    # -------------------------------------------------------------------------

    def is_active(self):
        return self._active and self._obj is not None

    def select_point(self, idx):
        """Highlight a PI handle by index (called from AlignmentGeometryEditor)."""
        if not self.is_active():
            return
        self._sel_pt_idx = idx if (idx is not None and idx >= 0) else None
        self._refresh_handles()

    def set_alignment(self, obj):
        """Bind to a new alignment object and rebuild handles."""
        # Handles exist only in Edit mode, and never on a derived alignment
        # (its geometry follows the parent; detach it to edit by hand).
        if not self.enabled or _is_derived(obj):
            self._clear_handles()
            self._clear_preview()
            self._active = False
            self._obj = None
            if self.enabled and obj is not None:
                self._pview._status.setText(
                    _tr("'%s' follows its parent alignment - use 'Detach from "
                    "parent' to edit it by hand") % obj.Label)
            return
        # Preserve selection when refreshing the same alignment (e.g. after drag commit).
        old_sel = self._sel_pt_idx if (obj is not None and obj is self._obj) else None

        self._obj   = obj
        self._state = IDLE
        self._reset_selection()
        self._clear_preview()
        self._rebuild_handles()
        self._active = True

        # Restore selected PI if it still exists after the rebuild.
        if old_sel is not None and obj is not None:
            n = len(obj.Points) if obj else 0
            if old_sel < n:
                self._sel_pt_idx = old_sel
                self._refresh_handles()
                self._pview._status.setText(
                    _tr("PI %d  |  Del = delete  |  click + drag = move  |  ESC = deselect") % old_sel
                )

    def refresh(self):
        """Re-add handles after scene was cleared by full_rebuild()."""
        self._clear_preview()
        if self._obj is not None:
            self._rebuild_handles()

    def deactivate(self):
        """Remove all edit graphics and stop editing."""
        self._clear_handles()
        self._clear_preview()
        self._active = False
        self._obj    = None

    def before_rebuild(self):
        """
        Call this BEFORE scene.clear() / full_rebuild() to remove handles
        while their C++ objects are still alive.  Prevents dangling-pointer
        RuntimeErrors when the scene destroys QGraphicsItems we still reference.
        """
        self._clear_handles()
        self._clear_preview()

    # -------------------------------------------------------------------------
    #  Event routing (called from PlanGraphicsView)
    # -------------------------------------------------------------------------

    def handle_press(self, event, scene_x, scene_y, world_x, world_y):
        """
        Process a mouse press event.
        Returns True if the event was consumed.
        """
        if not self.is_active():
            return False

        if event.button() == Qt.LeftButton:
            return self._on_lmb(world_x, world_y, event)
        elif event.button() == Qt.RightButton:
            return self._on_rmb(world_x, world_y, event)
        return False

    def handle_move(self, event, scene_x, scene_y, world_x, world_y):
        """
        Process a mouse move event.
        Returns True if view should suppress default handling.
        """
        if not self.is_active():
            return False

        if self._state == DRAG_POINT:
            self._update_drag(world_x, world_y)
            return True

        if self._state == RADIUS_DRAG:
            self._update_radius_drag(world_x, world_y)
            return True

        if self._state == CLOTHOID_DRAG:
            self._update_clothoid_drag(world_x, world_y)
            return True

        if self._state in (INSERT_SEG, INSERT_END):
            self._update_insert_preview(world_x, world_y)
            return True

        if self._state == ARC_PREVIEW:
            self._update_arc_preview(world_x, world_y)
            return True

        # Hover highlighting in IDLE and SEG_SELECTED states
        self._update_hover(world_x, world_y)
        return False

    def handle_release(self, event, scene_x, scene_y, world_x, world_y):
        """Process a mouse release event."""
        if not self.is_active():
            return False

        if event.button() == Qt.LeftButton and self._state == DRAG_POINT:
            self._commit_drag(world_x, world_y)
            return True

        if event.button() == Qt.LeftButton and self._state == RADIUS_DRAG:
            self._commit_radius_drag()
            return True

        if event.button() == Qt.LeftButton and self._state == CLOTHOID_DRAG:
            self._commit_clothoid_drag()
            return True

        return False

    def handle_key(self, event):
        """
        Process a key press event.
        Returns True if the event was consumed.
        """
        if not self.is_active():
            return False

        key  = event.key()
        text = event.text()
        try:
            nvk  = event.nativeVirtualKey()
            scan = event.nativeScanCode()
        except Exception:
            nvk  = 0
            scan = 0

        # Key identity: compare typed character (layout- and case-independent).
        # Latin x/X or the Cyrillic letter at the same physical position
        # in the standard Russian JCUKEN layout (\u0447 = lowercase, \u0427 = uppercase).
        # Del / Backspace and Windows VK_X (0x58) are extra fallbacks.
        _IS_X = (text in ('d', 'D', '\u0432', '\u0412') or
                 key in (Qt.Key_Delete, Qt.Key_Backspace) or nvk == 0x44 or scan == 32)
        # Latin i/I or the Cyrillic letter at the same physical key (\u0448 / \u0428).
        _IS_I = (text in ('i', 'I', '\u0448', '\u0428') or nvk == 0x49 or scan == 23)

        if key == Qt.Key_Escape:
            if self._state != IDLE:
                self._cancel()
                return True
            elif (self._sel_pt_idx is not None or self._sel_seg_idx is not None
                  or self._cl_first is not None):
                self._reset_selection()
                self._refresh_handles()
                self._pview._status.setText("")
                return True
            elif self._pview.current_tool() != "none":
                self._pview._panel.set_tool("none")   # nothing to cancel: tool off
                return True

        elif _IS_X:
            if self._sel_pt_idx is not None and self._state == IDLE:
                self._delete_selected_point()
                return True

        elif _IS_I:
            if self._state == TWO_SEG:
                # Enter arc preview mode
                self._state = ARC_PREVIEW
                self._pview._status.setText(
                    _tr("Move cursor to set radius  |  LMB = confirm  |  ESC = cancel")
                )
                return True
            elif self._state == SEG_SELECTED and self._sel_seg_idx is not None:
                # Enter insert-on-segment mode
                self._state = INSERT_SEG
                self._gview.setCursor(Qt.CrossCursor)
                self._pview._status.setText(
                    _tr("LMB = insert point on segment  |  ESC = cancel")
                )
                return True
            else:
                # Enter add-to-end mode
                self._state = INSERT_END
                self._sel_seg_idx  = None
                self._sel_seg2_idx = None
                self._gview.setCursor(Qt.CrossCursor)
                self._pview._status.setText(
                    _tr("LMB = add point at end  |  ESC = finish")
                )
                return True

        return False

    # -------------------------------------------------------------------------
    #  LMB dispatch
    # -------------------------------------------------------------------------

    def _on_lmb(self, world_x, world_y, event):
        # Consume click in transient modes
        if self._state == INSERT_SEG:
            self._insert_on_segment(world_x, world_y)
            return True

        if self._state == INSERT_END:
            self._add_to_end(world_x, world_y)
            return True

        if self._state == ARC_PREVIEW:
            self._commit_arc()
            return True

        # Clothoid end handle (green square): press + drag changes its length
        if self._state in (IDLE, SEG_SELECTED, TWO_SEG):
            cl_h = (self._find_clothoid_handle(world_x, world_y)
                    if self._cl_first is None else None)
            if cl_h is not None:
                self._begin_clothoid_drag(cl_h)
                return True

        # Clothoid tool: a click on a figure is a pick (line, then the adjacent
        # arc). It comes BEFORE the radius / PI handles - the arc midpoint
        # (radius diamond) and the vertices lie on the very figures to pick.
        if self._pview.current_tool() == TOOL_CLOTHOID and self._state == IDLE:
            return self._on_clothoid_pick(world_x, world_y)

        # Delete tool: a click on a figure deletes it (also before the handles)
        if self._pview.current_tool() == TOOL_DELETE and self._state == IDLE:
            return self._on_delete_pick(world_x, world_y)

        # Radius handle of an arc (diamond at the arc midpoint): press + drag
        if self._state in (IDLE, SEG_SELECTED, TWO_SEG):
            arc_h = self._find_arc_handle(world_x, world_y)
            if arc_h is not None:
                self._begin_radius_drag(arc_h)
                return True

        # Check PI point handles first
        pt_idx = self._find_handle(world_x, world_y)
        if pt_idx is not None:
            if self._sel_pt_idx == pt_idx and self._state == IDLE:
                # Second click on already-selected handle: start drag
                self._drag_pt_idx = pt_idx
                pts = self._obj.Points
                p   = pts[pt_idx]
                self._drag_orig  = (p.x, p.y, p.z)
                self._drag_start = (world_x, world_y)  # press position for threshold
                self._state      = DRAG_POINT
                self._pview._status.setText(
                    _tr("Dragging PI %d  |  release to finish  |  ESC = cancel") % pt_idx
                )
            else:
                # First click (or different handle): select only, no drag yet
                self._sel_pt_idx   = pt_idx
                self._sel_seg_idx  = None
                self._sel_seg2_idx = None
                self._clear_preview()
                self._state = IDLE
                self._refresh_handles()
                self._pview._status.setText(
                    _tr("PI %d  |  Del = delete  |  click + drag = move  |  ESC = deselect") % pt_idx
                )
            return True

        # Clothoid tool: a click on a figure is a pick (line, then adjacent arc)
        if self._pview.current_tool() == TOOL_CLOTHOID and self._state == IDLE:
            return self._on_clothoid_pick(world_x, world_y)

        # Check segment hit
        seg_idx = self._find_segment(world_x, world_y)
        if seg_idx is not None:
            return self._on_segment_click(seg_idx)

        # Clicked on empty space: deselect; with a drawing tool (Line / Arc) the
        # click also draws - the figure joins the end of the alignment nearest
        # to the click (see PlanView.auto_extend)
        self._reset_selection()
        self._clear_preview()
        self._state = IDLE
        self._refresh_handles()
        if self._pview.current_tool() in (TOOL_LINE, TOOL_ARC):
            return self._pview.auto_extend(world_x, world_y)
        return False

    def _on_segment_click(self, seg_idx):
        if self._state == SEG_SELECTED:
            if self._sel_seg_idx == seg_idx:
                # Toggle deselect
                self._reset_selection()
                self._clear_preview()
                self._state = IDLE
                self._refresh_handles()
                return True

            # Check adjacency for arc mode
            first = self._sel_seg_idx
            if first is not None and abs(seg_idx - first) == 1:
                self._sel_seg2_idx = seg_idx
                self._sel_pt_idx   = None
                self._state = TWO_SEG
                self._pview._status.setText(
                    _tr("I = insert arc  |  ESC = cancel")
                )
                self._draw_seg_highlights()
                return True

        # Select this segment
        self._sel_seg_idx  = seg_idx
        self._sel_seg2_idx = None
        self._sel_pt_idx   = None
        self._state = SEG_SELECTED
        self._pview._status.setText(
            _tr("I = insert point  |  click adjacent segment = arc mode  |  ESC = cancel")
        )
        self._clear_preview()
        self._refresh_handles()
        self._draw_seg_highlights()
        return True

    # -------------------------------------------------------------------------
    #  RMB dispatch
    # -------------------------------------------------------------------------

    def _on_rmb(self, world_x, world_y, event):
        if self._state in (INSERT_SEG, INSERT_END, ARC_PREVIEW):
            self._cancel()
            return True

        # RMB on a clothoid handle: remove that transition curve
        cl_h = self._find_clothoid_handle(world_x, world_y)
        if cl_h is not None:
            self._clothoid_context_menu(cl_h)
            return True

        # Context menu when hovering axis
        pt_idx  = self._find_handle(world_x, world_y)
        seg_idx = self._find_segment(world_x, world_y)
        if pt_idx is not None or seg_idx is not None:
            self._show_context_menu(seg_idx)
            return True

        return False

    # -------------------------------------------------------------------------
    #  Point drag
    # -------------------------------------------------------------------------

    def _update_drag(self, world_x, world_y):
        idx = self._drag_pt_idx
        if idx is None or idx >= len(self._handles):
            return

        # Move handle visually
        try:
            self._handles[idx].setPos(world_x, -world_y)
        except RuntimeError:
            return  # C++ item deleted under us; rebuild is pending

        # Draw preview lines to neighbors
        self._clear_preview()
        self._draw_drag_preview(world_x, world_y, idx)

    def _commit_drag(self, world_x, world_y):
        idx = self._drag_pt_idx
        if idx is None:
            return

        orig   = self._drag_orig
        orig_z = orig[2] if orig else 0.0

        # If the mouse barely moved from the second-click press position,
        # treat it as a plain click (not a drag): keep selection, skip recompute.
        click_threshold = self._px_to_world(3)
        start = self._drag_start
        if start is not None:
            dx = world_x - start[0]
            dy = world_y - start[1]
            if dx * dx + dy * dy < click_threshold * click_threshold:
                self._state       = IDLE
                self._drag_pt_idx = None
                self._drag_orig   = None
                self._drag_start  = None
                self._refresh_handles()
                return

        pts = list(self._obj.Points)
        pts[idx] = Vector(world_x, world_y, orig_z)
        self._obj.Points = pts

        # Reset state BEFORE notify (callbacks are synchronous)
        self._state       = IDLE
        self._drag_pt_idx = None
        self._drag_orig   = None
        self._drag_start  = None
        self._clear_preview()

        App.ActiveDocument.recompute()
        _notify_changed(self._obj)

    # -------------------------------------------------------------------------
    #  Point insertion on segment
    # -------------------------------------------------------------------------

    def _update_insert_preview(self, world_x, world_y):
        self._clear_preview()
        pts = self._obj.Points

        if self._state == INSERT_SEG and self._sel_seg_idx is not None:
            seg_idx = self._sel_seg_idx
            if seg_idx + 1 >= len(pts):
                return
            p1 = pts[seg_idx]
            p2 = pts[seg_idx + 1]

            pen = QPen(COLOR_PREVIEW, 2.0)
            pen.setCosmetic(True)
            pen.setStyle(Qt.DashLine)

            self._add_preview_line(p1.x, -p1.y, world_x, -world_y, pen, 60)
            self._add_preview_line(world_x, -world_y, p2.x, -p2.y, pen, 60)
            self._add_preview_handle(world_x, -world_y, COLOR_PREVIEW)

        elif self._state == INSERT_END:
            if not pts:
                return
            last = pts[-1]
            pen = QPen(COLOR_PREVIEW, 2.0)
            pen.setCosmetic(True)
            self._add_preview_line(last.x, -last.y, world_x, -world_y, pen, 60)
            self._add_preview_handle(world_x, -world_y, COLOR_PREVIEW)

    def _insert_on_segment(self, world_x, world_y):
        seg_idx = self._sel_seg_idx
        if seg_idx is None:
            return

        pts = list(self._obj.Points)
        new_pt = Vector(world_x, world_y, 0.0)
        pts.insert(seg_idx + 1, new_pt)
        self._obj.Points = pts
        AG.shift_for_insert(self._obj, seg_idx + 1)

        # Shift CurveParams indices above insertion point
        self._shift_curve_params(seg_idx + 1, +1)

        self._clear_preview()
        self._state       = IDLE
        self._sel_seg_idx = None
        self._gview.setCursor(Qt.ArrowCursor)
        self._pview._status.setText("")

        App.ActiveDocument.recompute()
        _notify_changed(self._obj)

    def _add_to_end(self, world_x, world_y):
        pts = list(self._obj.Points)
        pts.append(Vector(world_x, world_y, 0.0))
        self._obj.Points = pts

        self._clear_preview()
        # Stay in INSERT_END so user can keep clicking to add more points
        App.ActiveDocument.recompute()
        _notify_changed(self._obj)

    # -------------------------------------------------------------------------
    #  Point deletion
    # -------------------------------------------------------------------------

    def _delete_selected_point(self):
        idx = self._sel_pt_idx
        if idx is None:
            return

        pts = list(self._obj.Points)
        if len(pts) <= 2:
            self._pview._status.setText(_tr("Need at least 2 PI points."))
            return

        pts.pop(idx)
        self._obj.Points = pts
        AG.shift_for_delete(self._obj, idx)
        self._remove_curve_param(idx)
        self._shift_curve_params(idx, -1)

        self._sel_pt_idx = None
        self._state      = IDLE

        App.ActiveDocument.recompute()
        _notify_changed(self._obj)

    # -------------------------------------------------------------------------
    #  Arc insertion
    # -------------------------------------------------------------------------

    def _update_arc_preview(self, world_x, world_y):
        self._clear_preview()

        if self._sel_seg_idx is None or self._sel_seg2_idx is None:
            return

        s1 = min(self._sel_seg_idx, self._sel_seg2_idx)
        pts = self._obj.Points
        if s1 + 2 >= len(pts):
            return

        p0   = pts[s1]        # start of first tangent
        p_pi = pts[s1 + 1]    # PI (intersection point)
        p2   = pts[s1 + 2]    # end of second tangent

        arc_data = _compute_arc_at_pi(p0, p_pi, p2, None)
        if arc_data is None:
            return

        t_in_x, t_in_y, t_out_x, t_out_y, delta, len_in, len_out, direction = arc_data

        # Cursor distance from PI = requested tangent length
        dx_c = world_x - p_pi.x
        dy_c = world_y - p_pi.y
        TL_cursor = math.sqrt(dx_c*dx_c + dy_c*dy_c)
        if TL_cursor < 0.5:
            return

        TL_max = min(len_in * 0.95, len_out * 0.95)
        TL = min(TL_cursor, TL_max)
        if TL < 0.5:
            return

        tan_half = math.tan(delta / 2.0)
        if abs(tan_half) < 1e-9:
            return

        radius = TL / tan_half
        self._arc_radius = radius

        bearing_start = math.degrees(math.atan2(t_in_x, t_in_y)) % 360.0
        arc_start = Vector(p_pi.x - t_in_x*TL, p_pi.y - t_in_y*TL, p_pi.z)
        arc_end   = Vector(p_pi.x + t_out_x*TL, p_pi.y + t_out_y*TL, p_pi.z)
        arc_length = radius * delta

        pen_dash = QPen(COLOR_ARC_PREVIEW, 2.0)
        pen_dash.setCosmetic(True)
        pen_dash.setStyle(Qt.DashLine)

        # Shortened incoming tangent
        self._add_preview_line(p0.x, -p0.y, arc_start.x, -arc_start.y, pen_dash, 60)
        # Shortened outgoing tangent
        self._add_preview_line(arc_end.x, -arc_end.y, p2.x, -p2.y, pen_dash, 60)

        # Arc itself
        try:
            from InfraAlignment.AlignmentElements import ArcElement
            arc_elem = ArcElement(0, arc_start, bearing_start, radius, arc_length, direction)
            steps = max(8, int(math.degrees(delta)))
            pts_arc = []
            for k in range(steps + 1):
                ap = arc_elem.point_at(arc_length * k / steps)
                pts_arc.append((ap.x, -ap.y))

            pen_arc = QPen(COLOR_ARC_PREVIEW, 2.5)
            pen_arc.setCosmetic(True)
            for k in range(len(pts_arc) - 1):
                self._add_preview_line(
                    pts_arc[k][0], pts_arc[k][1],
                    pts_arc[k+1][0], pts_arc[k+1][1],
                    pen_arc, 60
                )

            # Radius label near arc midpoint
            if pts_arc:
                mid = pts_arc[len(pts_arc) // 2]
                lbl = self._scene.addSimpleText("R=%.1f m" % radius, QFont("Arial", 0))
                lbl.setFlag(QtWidgets.QGraphicsItem.ItemIgnoresTransformations)
                lbl.setPos(mid[0], mid[1])
                lbl.setBrush(QBrush(QColor(0, 90, 200)))
                lbl.setZValue(62)
                self._preview.append(lbl)
        except Exception as exc:
            App.Console.PrintWarning("[AlignmentEditMode] Arc preview error: %s\n" % str(exc))

    def _commit_arc(self):
        if self._arc_radius < 0.1:
            return
        if self._sel_seg_idx is None or self._sel_seg2_idx is None:
            return

        s1 = min(self._sel_seg_idx, self._sel_seg2_idx)
        pi_idx = s1 + 1

        params = self._read_curve_params()
        params[str(pi_idx)] = {"type": "Arc", "radius": self._arc_radius}
        self._write_curve_params(params)

        self._arc_radius   = 0.0
        self._clear_preview()
        self._reset_selection()
        self._state = IDLE
        self._gview.setCursor(Qt.ArrowCursor)
        self._pview._status.setText("")

        App.ActiveDocument.recompute()
        _notify_changed(self._obj)

    # -------------------------------------------------------------------------
    #  Context menu
    # -------------------------------------------------------------------------

    def _show_context_menu(self, seg_idx):
        menu = QtWidgets.QMenu(self._pview)
        act_edit = menu.addAction(_tr("Edit Geometry..."))
        act_offset = menu.addAction(_tr("Create offset alignment..."))

        act_remove_arc = None
        if seg_idx is not None:
            pi_idx = seg_idx + 1
            params = self._read_curve_params()
            if str(pi_idx) in params:
                act_remove_arc = menu.addAction(
                    _tr("Remove Arc at PI %d") % pi_idx
                )

        chosen = menu.exec_(QtGui.QCursor.pos())

        if chosen == act_offset:
            self._pview.open_offset_dialog(self._obj)
        elif chosen == act_edit:
            self._open_geometry_editor()
        elif act_remove_arc and chosen == act_remove_arc:
            self._remove_arc_at(pi_idx)

    def _open_geometry_editor(self):
        from Views.AlignmentGeometryEditor import AlignmentGeometryEditor
        dlg = AlignmentGeometryEditor(
            self._obj, self._pview, on_row_selected=self.select_point
        )
        if dlg.exec_() == QtWidgets.QDialog.Accepted:
            App.ActiveDocument.recompute()
            _notify_changed(self._obj)
        self.select_point(-1)  # clear highlight when dialog closes

    def _remove_arc_at(self, pi_idx):
        params = self._read_curve_params()
        key = str(pi_idx)
        if key in params:
            del params[key]
            self._write_curve_params(params)
            App.ActiveDocument.recompute()
            _notify_changed(self._obj)

    # -------------------------------------------------------------------------
    #  Visual handles
    # -------------------------------------------------------------------------

    def _rebuild_handles(self):
        self._clear_handles()
        if self._obj is None:
            return
        pts = self._obj.Points
        for i, pt in enumerate(pts):
            color = self._handle_color(i)
            item = QtWidgets.QGraphicsEllipseItem(
                -HANDLE_RADIUS_PX, -HANDLE_RADIUS_PX,
                HANDLE_RADIUS_PX * 2, HANDLE_RADIUS_PX * 2
            )
            item.setFlag(QtWidgets.QGraphicsItem.ItemIgnoresTransformations)
            item.setPos(pt.x, -pt.y)
            item.setPen(QPen(color, 2))
            item.setBrush(QBrush(QColor(color.red(), color.green(), color.blue(), 80)))
            item.setZValue(50)
            self._scene.addItem(item)
            self._handles.append(item)
        self._rebuild_arc_handles()

    # -------------------------------------------------------------------------
    #  Radius handles (arc midpoint) - drag to change the radius
    # -------------------------------------------------------------------------

    def _elements(self):
        """Parsed Elements table of the alignment ([] on any problem)."""
        if self._obj is None:
            return []
        try:
            from InfraAlignment.AlignmentElements import deserialize_elements
            return deserialize_elements(self._obj.Elements)
        except Exception:
            return []

    def _curve_groups(self, elements):
        """
        One record per curved PI: [clothoid] arc [clothoid] cut out of the same
        vertex (they share `pi_index`). A record holds what the handles need:
        PI, tangent directions, radius, the two transition lengths (0 = none)
        and the room in the neighbouring straights.
        """
        from InfraAlignment.AlignmentElements import (
            LineElement, ArcElement, ClothoidElement, _collinear
        )
        groups = []
        pts = self._obj.Points
        curves = self._read_curve_params()

        def hypot_pt(a, b):
            return math.hypot(a[0] - b.x, a[1] - b.y)

        for k, e in enumerate(elements):
            if not isinstance(e, ArcElement):
                continue
            pi_idx = e.pi_index
            cl_in = cl_out = None
            if pi_idx is not None:
                prev_e = elements[k - 1] if k > 0 else None
                next_e = elements[k + 1] if k + 1 < len(elements) else None
                if isinstance(prev_e, ClothoidElement) and prev_e.pi_index == pi_idx:
                    cl_in = prev_e
                if isinstance(next_e, ClothoidElement) and next_e.pi_index == pi_idx:
                    cl_out = next_e
            first = cl_in or e
            last = cl_out or e
            t0 = first.tangent_at(0.0)
            t1 = last.tangent_at(last.length)
            t_in = (t0.x, t0.y)
            t_out = (t1.x, t1.y)

            if pi_idx is None:
                # Elements saved before pi_index existed (arc only): the PI is
                # where the start tangent meets the point list.
                tl = e._radius * math.tan(e._delta_angle / 2.0)
                pi_guess = (e.start_pt.x + t_in[0] * tl, e.start_pt.y + t_in[1] * tl)
                for i, p in enumerate(pts):
                    if math.hypot(p.x - pi_guess[0], p.y - pi_guess[1]) < 0.01:
                        pi_idx = i
                        break
            if pi_idx is None or pi_idx >= len(pts) or str(pi_idx) not in curves:
                continue
            pi = (pts[pi_idx].x, pts[pi_idx].y)

            delta, _ = G.deflection(t_in, t_out)
            if delta < 1e-6 or delta >= math.pi:
                continue

            i_first = k - 1 if cl_in else k
            i_last = k + 1 if cl_out else k

            # The straight before / after the curve is the whole run of
            # collinear Line elements (same rule as the element builder).
            start_idx = i_first - 1
            run_start = first.start_pt
            while (start_idx >= 0 and isinstance(elements[start_idx], LineElement)):
                run_start = elements[start_idx].start_pt
                if (start_idx - 1 >= 0 and isinstance(elements[start_idx - 1], LineElement)
                        and _collinear(elements[start_idx - 1].start_pt,
                                       elements[start_idx].start_pt,
                                       elements[start_idx].end_pt)):
                    start_idx -= 1
                else:
                    break
            end_idx = i_last + 1
            run_end = last.point_at(last.length)
            while (end_idx < len(elements) and isinstance(elements[end_idx], LineElement)):
                run_end = elements[end_idx].end_pt
                if (end_idx + 1 < len(elements) and isinstance(elements[end_idx + 1], LineElement)
                        and _collinear(elements[end_idx].start_pt,
                                       elements[end_idx].end_pt,
                                       elements[end_idx + 1].end_pt)):
                    end_idx += 1
                else:
                    break
            room_in = hypot_pt(pi, run_start)
            room_out = hypot_pt(pi, run_end)

            groups.append({
                "pi_idx": pi_idx, "pi": pi, "t_in": t_in, "t_out": t_out,
                "delta": delta, "direction": e._direction,
                "radius": e._radius, "centre": (e._cx, e._cy),
                "l_in": cl_in.length if cl_in else 0.0,
                "l_out": cl_out.length if cl_out else 0.0,
                "cl_in": cl_in, "cl_out": cl_out, "arc": e,
                "room_in": room_in, "room_out": room_out,
            })
        return groups

    def _rebuild_arc_handles(self):
        """
        Per curve: a diamond radius handle at the arc midpoint, and a square
        handle at each end of every clothoid (one on the straight, one on the
        arc side). Each record keeps what its drag needs.
        """
        self._arc_handles = []
        self._cl_handles = []
        if self._obj is None:
            return
        for g in self._curve_groups(self._elements()):
            arc = g["arc"]
            m = arc.point_at(arc.length / 2.0)
            mid = (m.x, m.y)

            diamond = QtGui.QPolygonF([
                QPointF(0, -HANDLE_RADIUS_PX - 1), QPointF(HANDLE_RADIUS_PX + 1, 0),
                QPointF(0, HANDLE_RADIUS_PX + 1), QPointF(-HANDLE_RADIUS_PX - 1, 0),
            ])
            item = QtWidgets.QGraphicsPolygonItem(diamond)
            item.setFlag(QtWidgets.QGraphicsItem.ItemIgnoresTransformations)
            item.setPos(mid[0], -mid[1])
            item.setPen(QPen(COLOR_RADIUS_HANDLE, 2))
            item.setBrush(QBrush(QColor(30, 150, 255, 90)))
            item.setZValue(52)
            item.setToolTip(_tr("Drag: radius (in = larger, out = smaller)"))
            self._scene.addItem(item)

            rec = dict(g)
            rec.update({
                "item": item, "mid": mid,
                # plain arc: the tangent length is the limit; with
                # transitions the drag solver uses room_in / room_out
                "tl_max": min(g["room_in"], g["room_out"]),
            })
            self._arc_handles.append(rec)

            for side, cl in (("in", g["cl_in"]), ("out", g["cl_out"])):
                if cl is None:
                    continue
                p_start = (cl.start_pt.x, cl.start_pt.y)
                e_pt = cl.point_at(cl.length)
                p_end = (e_pt.x, e_pt.y)
                # entry: start on the straight, end on the arc; exit: reverse
                ends = (("line", p_start), ("arc", p_end)) if side == "in" \
                    else (("arc", p_start), ("line", p_end))
                for end, pos in ends:
                    sq = QtWidgets.QGraphicsRectItem(-5, -5, 10, 10)
                    sq.setFlag(QtWidgets.QGraphicsItem.ItemIgnoresTransformations)
                    sq.setPos(pos[0], -pos[1])
                    sq.setPen(QPen(COLOR_CLOTHOID_HANDLE, 2))
                    sq.setBrush(QBrush(QColor(60, 180, 75, 90)))
                    sq.setZValue(53)
                    sq.setToolTip(_tr("Drag: clothoid length (RMB: remove)"))
                    self._scene.addItem(sq)
                    self._cl_handles.append({
                        "item": sq, "group": g, "side": side, "end": end,
                        "pos": pos,
                    })

    def _find_clothoid_handle(self, world_x, world_y):
        threshold = self._px_to_world(HIT_RADIUS_PX)
        best, best_d = None, float("inf")
        for h in self._cl_handles:
            d = math.hypot(world_x - h["pos"][0], world_y - h["pos"][1])
            if d < threshold and d < best_d:
                best, best_d = h, d
        return best

    def _find_arc_handle(self, world_x, world_y):
        threshold = self._px_to_world(HIT_RADIUS_PX)
        best, best_d = None, float("inf")
        for h in self._arc_handles:
            d = math.hypot(world_x - h["mid"][0], world_y - h["mid"][1])
            if d < threshold and d < best_d:
                best, best_d = h, d
        return best

    def _begin_radius_drag(self, handle):
        self._rad_drag = handle
        self._rad_value = handle["radius"]
        self._state = RADIUS_DRAG
        self._sel_pt_idx = None
        self._refresh_handles()
        self._pview._status.setText(
            _tr("R=%.1f m  |  drag in = larger radius, out = smaller  |  "
            "release = apply  |  ESC = cancel") % handle["radius"]
        )

    def _radius_info(self, h, radius):
        """Arc info dict for `radius` at the handle's PI (same tangents)."""
        tl = radius * math.tan(h["delta"] / 2.0)
        return {
            "start": (h["pi"][0] - h["t_in"][0] * tl, h["pi"][1] - h["t_in"][1] * tl),
            "end": (h["pi"][0] + h["t_out"][0] * tl, h["pi"][1] + h["t_out"][1] * tl),
            "pi": h["pi"], "radius": radius, "delta": h["delta"],
            "direction": h["direction"], "t_in": h["t_in"], "t_out": h["t_out"],
        }

    def _update_radius_drag(self, world_x, world_y):
        h = self._rad_drag
        if h is None:
            return
        if h["l_in"] > 0.0 or h["l_out"] > 0.0:
            # With transitions the arc midpoint has no closed form: solve it
            radius = G.radius_for_midpoint(
                h["pi"], h["t_in"], h["t_out"], h["l_in"], h["l_out"],
                (world_x, world_y), h["room_in"], h["room_out"]
            )
            if radius is None:
                return
            geom = G.spiral_arc_spiral(h["pi"], h["t_in"], h["t_out"], radius,
                                       h["l_in"], h["l_out"])
            if geom is None:
                return
            poly = G.sample_curve(geom)
            mid = G.arc_mid(geom)
        else:
            radius = C.radius_from_handle(
                h["pi"], h["centre"], h["delta"], (world_x, world_y), h["tl_max"]
            )
            if radius is None:
                return
            info = self._radius_info(h, radius)
            poly = C.arc_polyline(info)
            mid = C.arc_midpoint(info)
        self._rad_value = radius

        self._clear_preview()
        pen = QPen(COLOR_ARC_PREVIEW, 2.5)
        pen.setCosmetic(True)
        pen.setStyle(Qt.DashLine)
        for k in range(len(poly) - 1):
            self._add_preview_line(poly[k][0], -poly[k][1],
                                   poly[k + 1][0], -poly[k + 1][1], pen, 60)
        try:
            h["item"].setPos(mid[0], -mid[1])   # handle follows the new arc
        except RuntimeError:
            return
        lbl = self._scene.addSimpleText("R=%.1f m" % radius, QFont("Arial", 0))
        lbl.setFlag(QtWidgets.QGraphicsItem.ItemIgnoresTransformations)
        lbl.setPos(mid[0], -mid[1])
        lbl.setBrush(QBrush(QColor(0, 90, 200)))
        lbl.setZValue(62)
        self._preview.append(lbl)
        self._pview._status.setText(
            _tr("R=%.1f m  |  release = apply  |  ESC = cancel") % radius
        )

    def _commit_radius_drag(self):
        h = self._rad_drag
        radius = self._rad_value
        self._rad_drag = None
        self._state = IDLE
        self._clear_preview()
        if h is None or abs(radius - h["radius"]) < 1e-6:
            self._rebuild_arc_handles_visual()
            return
        params = self._read_curve_params()
        key = str(h["pi_idx"])
        entry = dict(params.get(key, {"type": "Arc"}))
        entry["radius"] = radius
        params[key] = entry
        self._write_curve_params(params)
        self._pview._status.setText("")
        App.ActiveDocument.recompute()
        _notify_changed(self._obj)

    def _rebuild_arc_handles_visual(self):
        """Drop and recreate arc handles (used after a cancelled drag)."""
        self._clear_handles()
        self._rebuild_handles()

    # -------------------------------------------------------------------------
    #  Clothoid: insertion by two clicks, length by dragging the end handles
    # -------------------------------------------------------------------------

    _CLOTHOID_HINT = (_tr("Clothoid: click a line, then the adjacent arc  |  "
                      "drag the green squares to change a clothoid (other tools: "
                      "Ctrl+1 / Ctrl+2 to move points and radius)  |  "
                      "RMB on a square = remove"))

    def on_tool_changed(self, tool):
        """Called by PlanView when the shape tool changes (not constructing)."""
        self._cl_first = None
        self._clear_preview()
        hint = ""
        if tool == TOOL_CLOTHOID:
            hint = self._CLOTHOID_HINT
        elif tool == TOOL_DELETE:
            hint = (_tr("Delete: click a line or an arc  |  the alignment stays "
                    "open until you join the parts or leave Edit mode"))
        self._pview._status.setText(hint)

    def _on_delete_pick(self, world_x, world_y):
        """Delete the figure under the cursor; the alignment is left in parts."""
        elements = self._elements()
        k = self._find_element(elements, world_x, world_y)
        if k is None:
            self._pview._status.setText(_tr("No figure here."))
            return True
        self._clear_preview()
        obj = self._obj
        if AG.delete_figure(obj, k):
            n = AG.part_count(obj) if len(obj.Points) >= 2 else 1
            empty = len(obj.Points) < 2
            if empty:
                msg = (_tr("Everything is deleted - draw the alignment again: "
                       "click to place points (stations are rebuilt)."))
            elif n > 1:
                msg = ("Figure deleted - the alignment is in %d parts. Join "
                       "them (right-click the dashed gap) or it will be split "
                       "into %d alignments when you leave Edit mode." % (n, n))
            else:
                msg = _tr("Figure deleted with its points.")
            _notify_changed(obj)          # may unbind this edit mode
            self._pview._panel.set_tool("line")     # one deletion, then draw on
            self._pview._status.setText(msg)
            if empty:
                self._pview.restart_drawing(obj)
        else:
            self._pview._status.setText(_tr("That figure cannot be deleted."))
        return True

    def _find_element(self, elements, world_x, world_y):
        """Index of the element nearest to the point (within a few px), or None."""
        threshold = self._px_to_world(SEG_HIT_PX + 2)
        v = Vector(world_x, world_y, 0.0)
        best, best_d = None, float("inf")
        for k, e in enumerate(elements):
            try:
                _s, d, _sign = e.project_point(v)
            except Exception:
                continue
            if d < threshold and d < best_d:
                best, best_d = k, d
        return best

    def _highlight_element(self, elem):
        """Draw the picked element in a heavy pen."""
        from InfraAlignment.AlignmentElements import LineElement
        if isinstance(elem, LineElement):
            pts = [(elem.start_pt.x, elem.start_pt.y), (elem.end_pt.x, elem.end_pt.y)]
        else:
            pts = []
            for i in range(25):
                p = elem.point_at(elem.length * i / 24.0)
                pts.append((p.x, p.y))
        pen = QPen(COLOR_PICK, 4.0)
        pen.setCosmetic(True)
        self._clear_preview()
        for k in range(len(pts) - 1):
            self._add_preview_line(pts[k][0], -pts[k][1],
                                   pts[k + 1][0], -pts[k + 1][1], pen, 58)

    def _on_clothoid_pick(self, world_x, world_y):
        """Clothoid tool: first click picks a figure, the second the neighbour."""
        elements = self._elements()
        k = self._find_element(elements, world_x, world_y)
        if k is None:
            self._cl_first = None
            self._clear_preview()
            self._pview._status.setText(self._CLOTHOID_HINT)
            return True
        if self._cl_first is None:
            self._cl_first = k
            self._highlight_element(elements[k])
            self._pview._status.setText(
                _tr("Clothoid: now click the adjacent line or arc  |  ESC = cancel")
            )
            return True
        first = self._cl_first
        if k == first:                      # second click on the same figure
            self._cl_first = None
            self._clear_preview()
            self._pview._status.setText(self._CLOTHOID_HINT)
            return True
        self._cl_first = None
        self._clear_preview()
        self._insert_clothoid(elements, first, k)
        return True

    @staticmethod
    def _line_run(elements, idx):
        """Indices of the collinear Line elements that form one straight with
        elements[idx] (just {idx} for a non-line or an isolated line)."""
        from InfraAlignment.AlignmentElements import LineElement, _collinear
        if idx < 0 or idx >= len(elements) or not isinstance(elements[idx], LineElement):
            return set()
        run = {idx}
        k = idx
        while (k - 1 >= 0 and isinstance(elements[k - 1], LineElement)
               and _collinear(elements[k - 1].start_pt, elements[k].start_pt,
                              elements[k].end_pt)):
            k -= 1
            run.add(k)
        k = idx
        while (k + 1 < len(elements) and isinstance(elements[k + 1], LineElement)
               and _collinear(elements[k].start_pt, elements[k].end_pt,
                              elements[k + 1].end_pt)):
            k += 1
            run.add(k)
        return run

    def _insert_clothoid(self, elements, i, j):
        """Insert a default clothoid between elements i and j (line + arc)."""
        from InfraAlignment.AlignmentElements import (
            LineElement, ArcElement, ClothoidElement
        )
        status = self._pview._status
        kinds = [type(elements[x]) for x in (i, j)]
        if ClothoidElement in kinds:
            status.setText(_tr("That is already a transition curve - drag its "
                           "green squares to change it."))
            return
        arcs = [x for x in (i, j) if isinstance(elements[x], ArcElement)]
        lines = [x for x in (i, j) if isinstance(elements[x], LineElement)]
        if len(arcs) == 2:
            status.setText(_tr("A clothoid goes between a line and an arc "
                           "(arc-to-arc transitions are not supported)."))
            return
        if len(arcs) != 1 or len(lines) != 1:
            status.setText(_tr("Pick two neighbouring figures: a line and an arc."))
            return
        ai, li = arcs[0], lines[0]
        arc = elements[ai]

        # A straight may consist of several collinear Line elements: the
        # picked line only has to belong to the run next to the arc.
        side = None
        if ai - 1 >= 0 and li in self._line_run(elements, ai - 1):
            side = "in"                     # line, then arc: entry transition
        elif ai + 1 < len(elements) and li in self._line_run(elements, ai + 1):
            side = "out"                    # arc, then line: exit transition
        if side is None:
            shielded = ((ai - 1 >= 0 and li in self._line_run(elements, ai - 2)
                         and isinstance(elements[ai - 1], ClothoidElement))
                        or (li in self._line_run(elements, ai + 2)
                            and ai + 1 < len(elements)
                            and isinstance(elements[ai + 1], ClothoidElement)))
            status.setText(_tr("These two already have a transition curve - drag "
                           "its green squares to change it.") if shielded else
                           _tr("Pick two neighbouring figures: a line and an arc."))
            return

        group = next((g for g in self._curve_groups(elements) if g["arc"] is arc), None)
        if group is None:
            status.setText(_tr("This arc is not a curve of the point list - cannot "
                           "attach a clothoid."))
            return
        other = group["l_out"] if side == "in" else group["l_in"]
        room = G.max_spiral_length(group["pi"], group["t_in"], group["t_out"],
                                   group["radius"], other, side,
                                   group["room_in"], group["room_out"])
        if room < 1.0:
            # The arc uses the whole neighbouring segment (tangent arcs made
            # by the construction tools do), so the transition has nowhere to
            # start. Shrink the radius until a reasonable clothoid fits; this
            # frees straight length on both sides.
            fitted = self._radius_that_fits(group, side, other)
            if fitted is None:
                status.setText(_tr("No room for a clothoid here (the straights "
                               "next to the arc are too short or the arc "
                               "turns too little)."))
                return
            new_r, length = fitted
            params = self._read_curve_params()
            entry = dict(params.get(str(group["pi_idx"]), {"type": "Arc"}))
            old_r = entry.get("radius", group["radius"])
            entry["radius"] = float(new_r)
            params[str(group["pi_idx"])] = entry
            self._write_curve_params(params)
            self._set_spiral(group["pi_idx"], side, length)
            status.setText(_tr("Clothoid inserted, L=%.1f m; radius reduced %.1f -> "
                           "%.1f m to make room.") % (length, old_r, new_r))
            return
        length = min(G.default_spiral_length(group["radius"]), room)
        self._set_spiral(group["pi_idx"], side, length)
        status.setText(_tr("Clothoid inserted, L=%.1f m  |  drag the green squares "
                       "to change it.") % length)

    @staticmethod
    def _radius_that_fits(group, side, other):
        """(radius, length) with a smaller radius at which a clothoid of a
        reasonable length fits the straights, or None."""
        r = group["radius"]
        for _ in range(40):
            r *= 0.93
            if r < 0.25 * group["radius"] or r < 10.0:
                return None
            room = G.max_spiral_length(group["pi"], group["t_in"], group["t_out"],
                                       r, other, side,
                                       group["room_in"], group["room_out"])
            want = G.default_spiral_length(r)
            if room >= max(5.0, 0.6 * want):
                return round(r, 1), min(want, room)
        return None

    def _set_spiral(self, pi_idx, side, length):
        """Write one transition length into CurveParams (< 0.5 m removes it)."""
        params = self._read_curve_params()
        key = str(pi_idx)
        entry = dict(params.get(key, {"type": "Arc"}))
        name = "spiral_in" if side == "in" else "spiral_out"
        if length >= 0.5:
            entry[name] = float(length)
        else:
            entry.pop(name, None)
        params[key] = entry
        self._write_curve_params(params)
        App.ActiveDocument.recompute()
        _notify_changed(self._obj)

    def _clothoid_context_menu(self, handle):
        menu = QtWidgets.QMenu(self._pview)
        act = menu.addAction(_tr("Remove transition curve (clothoid)"))
        if menu.exec_(QtGui.QCursor.pos()) == act:
            self._set_spiral(handle["group"]["pi_idx"], handle["side"], 0.0)
            self._pview._status.setText(_tr("Clothoid removed."))

    def _begin_clothoid_drag(self, handle):
        g = handle["group"]
        self._cl_drag = handle
        self._cl_value = g["l_in"] if handle["side"] == "in" else g["l_out"]
        self._state = CLOTHOID_DRAG
        self._sel_pt_idx = None
        self._refresh_handles()
        self._pview._status.setText(
            _tr("Clothoid L=%.1f m  |  drag = change the length  |  "
            "release = apply  |  ESC = cancel") % self._cl_value
        )

    def _update_clothoid_drag(self, world_x, world_y):
        h = self._cl_drag
        if h is None:
            return
        g = h["group"]
        side, end = h["side"], h["end"]
        length = G.solve_spiral_length(
            g["pi"], g["t_in"], g["t_out"], g["radius"], g["l_in"], g["l_out"],
            side, end, (world_x, world_y), g["room_in"], g["room_out"]
        )
        l_in, l_out = (length, g["l_out"]) if side == "in" else (g["l_in"], length)
        geom = G.spiral_arc_spiral(g["pi"], g["t_in"], g["t_out"], g["radius"],
                                   l_in, l_out)
        if geom is None:
            return
        self._cl_value = length

        self._clear_preview()
        pen = QPen(COLOR_CLOTHOID_PREVIEW, 2.5)
        pen.setCosmetic(True)
        pen.setStyle(Qt.DashLine)
        poly = G.sample_curve(geom)
        for k in range(len(poly) - 1):
            self._add_preview_line(poly[k][0], -poly[k][1],
                                   poly[k + 1][0], -poly[k + 1][1], pen, 60)

        if side == "in":
            pos = geom["ts"] if end == "line" else geom["sc"]
        else:
            pos = geom["st"] if end == "line" else geom["cs"]
        try:
            h["item"].setPos(pos[0], -pos[1])      # handle follows the new end
        except RuntimeError:
            return
        lbl = self._scene.addSimpleText("L=%.1f m" % length, QFont("Arial", 0))
        lbl.setFlag(QtWidgets.QGraphicsItem.ItemIgnoresTransformations)
        lbl.setPos(pos[0], -pos[1])
        lbl.setBrush(QBrush(QColor(20, 120, 40)))
        lbl.setZValue(62)
        self._preview.append(lbl)
        self._pview._status.setText(
            _tr("Clothoid L=%.1f m  |  release = apply  |  ESC = cancel") % length
        )

    def _commit_clothoid_drag(self):
        h = self._cl_drag
        length = self._cl_value
        self._cl_drag = None
        self._state = IDLE
        self._clear_preview()
        if h is None:
            return
        g = h["group"]
        current = g["l_in"] if h["side"] == "in" else g["l_out"]
        if abs(length - current) < 1e-6:
            self._rebuild_arc_handles_visual()
            return
        self._pview._status.setText("")
        self._set_spiral(g["pi_idx"], h["side"], length)

    def _refresh_handles(self):
        """Update handle colors without full rebuild."""
        for i, item in enumerate(self._handles):
            color = self._handle_color(i)
            try:
                item.setPen(QPen(color, 2))
                item.setBrush(QBrush(QColor(color.red(), color.green(), color.blue(), 80)))
            except RuntimeError:
                pass  # C++ item already deleted; rebuild will follow

    def _handle_color(self, idx):
        if idx == self._sel_pt_idx:
            return COLOR_HANDLE_SELECTED
        if idx == self._hover_pt_idx:
            return COLOR_HANDLE_HOVER
        return COLOR_HANDLE_NORMAL

    def _clear_handles(self):
        for item in self._handles:
            try:
                if item.scene() is not None:
                    self._scene.removeItem(item)
            except RuntimeError:
                pass  # C++ item already deleted by scene.clear(); nothing to remove
        self._handles.clear()
        for h in self._arc_handles:
            try:
                if h["item"].scene() is not None:
                    self._scene.removeItem(h["item"])
            except RuntimeError:
                pass
        self._arc_handles = []
        self._rad_drag = None
        for h in self._cl_handles:
            try:
                if h["item"].scene() is not None:
                    self._scene.removeItem(h["item"])
            except RuntimeError:
                pass
        self._cl_handles = []
        self._cl_drag = None

    # -------------------------------------------------------------------------
    #  Preview items
    # -------------------------------------------------------------------------

    def _clear_preview(self):
        for item in self._preview:
            if item.scene() is not None:
                self._scene.removeItem(item)
        self._preview.clear()

    def _add_preview_line(self, x1, y1, x2, y2, pen, z=60):
        line = self._scene.addLine(x1, y1, x2, y2, pen)
        line.setZValue(z)
        self._preview.append(line)

    def _add_preview_handle(self, scene_x, scene_y, color):
        item = QtWidgets.QGraphicsEllipseItem(-8, -8, 16, 16)
        item.setFlag(QtWidgets.QGraphicsItem.ItemIgnoresTransformations)
        item.setPos(scene_x, scene_y)
        item.setPen(QPen(color, 2))
        item.setBrush(QBrush(QColor(color.red(), color.green(), color.blue(), 160)))
        item.setZValue(61)
        self._scene.addItem(item)
        self._preview.append(item)

    def _draw_drag_preview(self, world_x, world_y, idx):
        pts = self._obj.Points
        pen = QPen(QColor(255, 140, 0, 160), 2.0)
        pen.setCosmetic(True)
        pen.setStyle(Qt.DashLine)

        if idx > 0:
            p = pts[idx - 1]
            self._add_preview_line(p.x, -p.y, world_x, -world_y, pen, 55)
        if idx < len(pts) - 1:
            p = pts[idx + 1]
            self._add_preview_line(world_x, -world_y, p.x, -p.y, pen, 55)

    def _draw_seg_highlights(self):
        self._clear_preview()
        pts = self._obj.Points
        pen = QPen(COLOR_SEG_SELECTED, 4.0)
        pen.setCosmetic(True)

        for si in (self._sel_seg_idx, self._sel_seg2_idx):
            if si is None or si + 1 >= len(pts):
                continue
            p1 = pts[si]
            p2 = pts[si + 1]
            self._add_preview_line(p1.x, -p1.y, p2.x, -p2.y, pen, 48)

    # -------------------------------------------------------------------------
    #  Hover detection
    # -------------------------------------------------------------------------

    def _update_hover(self, world_x, world_y):
        new_hover = self._find_handle(world_x, world_y)
        if new_hover != self._hover_pt_idx:
            self._hover_pt_idx = new_hover
            self._refresh_handles()

    # -------------------------------------------------------------------------
    #  Hit testing
    # -------------------------------------------------------------------------

    def _find_handle(self, world_x, world_y):
        """Return index of the nearest PI handle within HIT_RADIUS_PX, or None."""
        if self._obj is None:
            return None
        threshold = self._px_to_world(HIT_RADIUS_PX)
        best_idx  = None
        best_dist = float("inf")
        # Use alignment Points directly — avoids accessing C++ QGraphicsItem state
        # which may have been invalidated by scene.clear().
        for i, pt in enumerate(self._obj.Points):
            dx = world_x - pt.x
            dy = world_y - pt.y
            d  = math.sqrt(dx*dx + dy*dy)
            if d < threshold and d < best_dist:
                best_dist = d
                best_idx  = i
        return best_idx

    def _find_segment(self, world_x, world_y):
        """Return index of the nearest segment within SEG_HIT_PX, or None."""
        threshold = self._px_to_world(SEG_HIT_PX)
        pts = self._obj.Points
        best_idx  = None
        best_dist = float("inf")

        for i in range(len(pts) - 1):
            p1 = pts[i]
            p2 = pts[i + 1]
            dx = p2.x - p1.x
            dy = p2.y - p1.y
            len2 = dx*dx + dy*dy
            if len2 < 1e-12:
                continue
            t  = max(0.0, min(1.0, ((world_x - p1.x)*dx + (world_y - p1.y)*dy) / len2))
            proj_x = p1.x + dx*t
            proj_y = p1.y + dy*t
            dist = math.sqrt((world_x - proj_x)**2 + (world_y - proj_y)**2)
            if dist < threshold and dist < best_dist:
                best_dist = dist
                best_idx  = i

        return best_idx

    def _px_to_world(self, pixels):
        """Convert a distance in screen pixels to world (scene) units."""
        scale = abs(self._gview.transform().m11())
        return (pixels / scale) if scale > 1e-12 else pixels

    # -------------------------------------------------------------------------
    #  State helpers
    # -------------------------------------------------------------------------

    def _reset_selection(self):
        self._sel_pt_idx   = None
        self._hover_pt_idx = None
        self._sel_seg_idx  = None
        self._sel_seg2_idx = None
        self._drag_pt_idx  = None
        self._drag_orig    = None
        self._drag_start   = None
        self._arc_radius   = 0.0
        self._cl_first     = None

    def _cancel(self):
        was_radius_drag = (self._state in (RADIUS_DRAG, CLOTHOID_DRAG))
        self._clear_preview()
        self._reset_selection()
        self._state = IDLE
        self._gview.setCursor(Qt.ArrowCursor)
        self._pview._status.setText("")
        if was_radius_drag:
            self._rebuild_arc_handles_visual()   # handle jumps back to the arc
        else:
            self._refresh_handles()

    # -------------------------------------------------------------------------
    #  CurveParams helpers
    # -------------------------------------------------------------------------

    def _read_curve_params(self):
        if not hasattr(self._obj, "CurveParams") or not self._obj.CurveParams:
            return {}
        try:
            return json.loads(self._obj.CurveParams)
        except Exception:
            return {}

    def _write_curve_params(self, params):
        if not hasattr(self._obj, "CurveParams"):
            return
        self._obj.CurveParams = json.dumps(params) if params else ""

    def _remove_curve_param(self, deleted_idx):
        """Remove curve param for a deleted PI (before shifting)."""
        params = self._read_curve_params()
        key = str(deleted_idx)
        if key in params:
            del params[key]
            self._write_curve_params(params)

    def _shift_curve_params(self, from_idx, delta):
        """
        Shift PI indices in CurveParams.
        Used after inserting (delta=+1) or deleting (delta=-1) a PI at from_idx.
        """
        params = self._read_curve_params()
        if not params:
            return

        new_params = {}
        for k, v in params.items():
            idx = int(k)
            if idx >= from_idx:
                new_idx = idx + delta
                if new_idx >= 0:
                    new_params[str(new_idx)] = v
            else:
                new_params[str(idx)] = v

        self._write_curve_params(new_params)


# -------------------------------------------------------------------------
#  Private geometry helpers
# -------------------------------------------------------------------------

def _compute_arc_at_pi(p0, p_pi, p2, requested_radius):
    """
    Compute arc geometry at a PI vertex.

    Returns tuple:
      (t_in_x, t_in_y, t_out_x, t_out_y, delta, len_in, len_out, direction)
    or None if geometry is degenerate.

    requested_radius: if None, only the tangent info is returned (radius 0).
    """
    t_in_x = p_pi.x - p0.x
    t_in_y = p_pi.y - p0.y
    len_in = math.sqrt(t_in_x*t_in_x + t_in_y*t_in_y)

    t_out_x = p2.x - p_pi.x
    t_out_y = p2.y - p_pi.y
    len_out = math.sqrt(t_out_x*t_out_x + t_out_y*t_out_y)

    if len_in < 1e-9 or len_out < 1e-9:
        return None

    t_in_x /= len_in
    t_in_y /= len_in
    t_out_x /= len_out
    t_out_y /= len_out

    cos_delta = max(-1.0, min(1.0, t_in_x*t_out_x + t_in_y*t_out_y))
    delta = math.acos(cos_delta)

    if delta < 0.005:
        return None

    cross_z = t_in_x * t_out_y - t_in_y * t_out_x
    direction = "left" if cross_z > 0 else "right"

    return (t_in_x, t_in_y, t_out_x, t_out_y, delta, len_in, len_out, direction)


def _notify_changed(obj):
    """Publish alignment_changed event to ViewSyncBus."""
    try:
        from Views.ViewSyncBus import get_bus
        get_bus().notify_alignment_changed(obj)
    except Exception as exc:
        App.Console.PrintWarning("[AlignmentEditMode] Bus notify error: %s\n" % str(exc))


def _is_derived(obj):
    """True for an offset alignment that still follows a source alignment."""
    try:
        return ("SourceAlignment" in obj.PropertiesList
                and obj.SourceAlignment is not None)
    except Exception:
        return False
