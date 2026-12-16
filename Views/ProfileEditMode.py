# -*- coding: utf-8 -*-
# Infrastructure Workbench - Views/ProfileEditMode.py
#
# ProfileEditMode - interactive PVI editing for Profile View.
#
# The vertical twin of Views/AlignmentEditMode.py. Same two-click interaction
# model, same key bindings, but operating on Profile objects in the (s, z)
# space of the parent alignment instead of PI points in the XY plane.
#
# Features:
#   1. Select a PVI (first LMB click on a handle)
#   2. Drag it (second LMB click on the selected handle + drag)
#      Shift = lock station, move elevation only
#      Ctrl  = lock elevation, move station only
#   3. Delete the selected PVI (D / Del / Backspace)
#   4. Insert a PVI into the selected profile (I, then LMB)
#   5. ESC deselects / cancels
#
# Sub-states:
#   IDLE        - handles visible, hover highlighting active
#   DRAG_PVI    - dragging a PVI handle
#   INSERT_PVI  - I pressed, next LMB inserts a PVI at the cursor
#
# Coordinate system:
#   scene_x = station s
#   scene_y = -(z * vexag)          (Qt Y flipped, vertical exaggeration)
#   so:  s = scene_x,  z = -scene_y / vexag
#
# Hit testing is done in SCREEN PIXELS, not world units. Profile View scales
# its axes independently (Ctrl/Shift + wheel) on top of the vertical
# exaggeration factor, so a single world-units-per-pixel ratio does not exist
# here - unlike Plan View, where AlignmentEditMode._px_to_world is valid.
#
# Station order: PVI are kept sorted by station. build_grade_elements() sorts
# internally, so letting a dragged PVI cross its neighbour would silently
# renumber the points under the user. Drag is clamped between the neighbours
# instead, which keeps PVI indices stable for the whole gesture.

from InfraI18n import tr as _tr
import json
import math

import FreeCAD as App
from FreeCAD import Vector

from PySide2 import QtWidgets, QtCore, QtGui
from PySide2.QtCore import Qt, QPointF
from PySide2.QtGui import QPen, QBrush, QColor, QFont

from InfraProfile import ProfileEdit as E
from InfraProfile import ProfileGeometry as G
from InfraAlignment import Gaps as GP
from Views.Widgets import NumberSpin, LengthSpin


# Sub-state constants
IDLE       = "idle"
DRAG_PVI   = "drag"
INSERT_PVI = "ins_pvi"
DRAG_CURVE = "drag_curve"

# Visual constants
COLOR_HANDLE_NORMAL   = QColor( 10, 120,  70, 230)   # dark green - matches profile
COLOR_HANDLE_HOVER    = QColor(255, 200,   0, 255)   # amber
COLOR_HANDLE_SELECTED = QColor(255,  40,  40, 255)   # red
COLOR_HANDLE_OTHER    = QColor(140, 140, 140, 180)   # unselected profile
COLOR_PREVIEW         = QColor(100, 200, 100, 220)
COLOR_CURVE_HANDLE    = QColor( 30, 150, 255, 255)   # curve (radius / length) handle

HANDLE_RADIUS_PX = 6     # visual radius in screen pixels
HIT_RADIUS_PX    = 12    # click detection radius in screen pixels
CLICK_SLOP_PX    = 3     # movement below this is a click, not a drag

# Minimum station gap kept between adjacent PVI. Two PVI at the same station
# produce a zero-length grade, which build_grade_elements() drops.
MIN_STATION_GAP = 0.01   # meters


class ProfileEditMode:
    """
    Interactive PVI editing for Profile View.

    Created by ProfileView when an alignment is loaded. Receives mouse and
    keyboard events routed from ProfileGraphicsView.

    Handles are drawn for every Profile object whose ParentAxis is the active
    alignment, so clicking any PVI also picks which profile is being edited.

    Call before_rebuild() BEFORE scene.full_rebuild() and refresh() after.
    """

    def __init__(self, scene, graphics_view, profile_view):
        self._scene = scene
        self._gview = graphics_view
        self._pview = profile_view

        self._alignment = None
        self._state     = IDLE
        self._active    = False

        # Selection: which profile object and which PVI index within it
        self._sel_obj    = None
        self._sel_idx    = None
        self._hover_obj  = None
        self._hover_idx  = None
        self._persistent = False   # INSERT_PVI stays on after a click (add points)
        self._add_front = False    # polyline drawing continues BEFORE the first PVI
        self._curve_handles = []   # [{item, pos, obj, idx, kind}] diamonds at curve middles
        self._cdrag = None         # curve being dragged: {obj, idx, kind, params}

        # Drag state
        self._drag_obj    = None
        self._drag_idx    = None
        self._drag_orig   = None   # (s, z) original PVI position
        self._drag_press  = None   # QPoint in view coords where the drag began
        self._drag_bounds = None   # (s_min, s_max) clamp range

        # Graphics items: parallel to _handle_keys
        self._handles     = []     # QGraphicsEllipseItem
        self._handle_keys = []     # (profile_obj, pvi_idx)
        self._preview     = []     # temporary overlay items

    # -------------------------------------------------------------------------
    #  Lifecycle
    # -------------------------------------------------------------------------

    def is_active(self):
        return self._active and self._alignment is not None

    def set_alignment(self, alignment):
        """Bind to an alignment and rebuild PVI handles for all its profiles."""
        same = (alignment is not None and alignment is self._alignment)
        old_obj = self._sel_obj if same else None
        old_idx = self._sel_idx if same else None

        self._alignment = alignment
        self._state     = IDLE
        self._reset_selection()
        self._clear_preview()
        self._rebuild_handles()
        self._active = True

        # Restore the selected PVI if it still exists after the rebuild.
        if old_obj is not None and old_idx is not None:
            try:
                if old_idx < len(old_obj.PVIPoints):
                    self._sel_obj = old_obj
                    self._sel_idx = old_idx
                    self._refresh_handles()
            except Exception:
                pass  # object was deleted while we held a reference

    def refresh(self):
        """Re-add handles after the scene was cleared by full_rebuild()."""
        self._clear_preview()
        if self._alignment is not None:
            self._rebuild_handles()
            self._refresh_handles()

    def deactivate(self):
        """Remove all edit graphics and stop editing."""
        self._clear_handles()
        self._clear_preview()
        self._active    = False
        self._alignment = None
        self._reset_selection()

    def before_rebuild(self):
        """
        Call BEFORE scene.clear() / full_rebuild() to drop handles while their
        C++ objects are still alive. Prevents dangling-pointer RuntimeErrors.

        Selection (_sel_obj / _sel_idx) is deliberately preserved here: only
        the graphics items go away, and refresh() restores the highlight.
        """
        self._clear_handles()
        self._clear_preview()

    # -------------------------------------------------------------------------
    #  Document access (PVI list + curve table go together)
    # -------------------------------------------------------------------------

    @staticmethod
    def _pts(obj):
        return [(float(p.x), float(p.y)) for p in obj.PVIPoints]

    @staticmethod
    def _curves(obj):
        try:
            return json.loads(obj.PVICurves) if obj.PVICurves else {}
        except Exception:
            return {}

    @staticmethod
    def _gaps(obj):
        try:
            v = json.loads(obj.PVIGaps) if obj.PVIGaps else []
            return [int(b) for b in v]
        except Exception:
            return []

    @staticmethod
    def _write(obj, pts, curves, gaps=None):
        if gaps is not None:
            obj.PVIGaps = json.dumps(sorted(gaps)) if gaps else ""
        obj.PVICurves = json.dumps(curves) if curves else ""
        obj.PVIPoints = [Vector(s, z, 0.0) for s, z in pts]
        App.ActiveDocument.recompute()

    # -------------------------------------------------------------------------
    #  Tools of the left panel
    # -------------------------------------------------------------------------

    def _tool(self):
        try:
            return self._pview.current_tool()
        except Exception:
            return "line"

    def on_tool_changed(self, tool):
        hints = {
            "delete": _tr("Delete: click a line or a curve - the profile is "
                      "broken there"),
            "parabola": _tr("Parabola: click a PVI"),
            "arc": _tr("Arc: click a PVI"),
            "transition": _tr("Transition curves: click a PVI"),
        }
        self._pview._status.setText(hints.get(tool, ""))

    def _figure_at(self, view_pos, px=8.0):
        """(profile, chain, element index) of the figure nearest to the cursor
        (screen distance), or None."""
        best = None
        for obj in self._profiles():
            try:
                chain = obj.Proxy.chain(obj)
            except Exception:
                continue
            for k, e in enumerate(chain):
                n = 1 if e.element_type == "Line" else max(4, int(e.length / 2.0))
                prev = None
                for i in range(n + 1):
                    p = e.point_at(e.length * i / n)
                    sp = self._gview.mapFromScene(
                        QPointF(p.x, self._z_to_scene_y(p.y)))
                    cur = (sp.x(), sp.y())
                    if prev is not None:
                        d = _seg_dist(view_pos.x(), view_pos.y(), prev, cur)
                        if d < px and (best is None or d < best[0]):
                            best = (d, obj, chain, k)
                    prev = cur
        return None if best is None else best[1:]

    def _on_delete_pick(self, event):
        hit = self._figure_at(event.pos())
        if hit is None:
            self._pview._status.setText(_tr("No figure here."))
            return True
        obj, chain, k = hit
        kind = obj.ProfileKind
        pts = G.normalize_points(list(obj.PVIPoints), kind)
        res = GP.delete_figure(chain, k, pts, self._curves(obj), self._gaps(obj))
        if res is None:
            self._pview._status.setText(_tr("That figure cannot be deleted."))
            return True
        self._reset_selection()
        new_pts, curves, gaps = res
        self._pview._panel.set_tool("line")     # one deletion, then draw on
        self._write(obj, new_pts, curves, gaps)
        if len(new_pts) < 2:
            self._pview._panel.set_tool("line")
            self.begin_add(obj)
            self._pview._status.setText(
                _tr("Everything is deleted - draw the profile again: click to "
                "add points (RMB / Esc = finish)."))
        elif gaps:
            self._pview._status.setText(_tr("Figure deleted - the profile is broken there."))
        else:
            self._pview._status.setText(_tr("Figure deleted with its points."))
        return True

    def clear_profile(self, obj):
        """Delete every point of the profile and start adding them again."""
        self._reset_selection()
        self._write(obj, [], {}, [])
        self._pview._panel.set_tool("line")
        self.begin_add(obj)

    def _on_curve_pick(self, event, tool):
        hit = self._find_handle(event.pos())
        if hit is None:
            return False
        obj, idx = hit
        self._sel_obj, self._sel_idx = obj, idx
        self._refresh_handles()
        kind = {"parabola": E.CURVE_PARABOLA, "arc": E.CURVE_ARC,
                "transition": E.CURVE_TRANSITION}[tool]
        pts = self._pts(obj)
        sug = E.suggest_curve(pts, idx, kind)
        if sug is None:
            self._pview._status.setText(_tr("A curve needs a PVI with a neighbour on both sides."))
            return True
        cur = self._curves(obj).get(str(idx))
        values = self._ask(kind, sug, cur)
        if values is not None:
            self._pview._status.setText(self.apply_curve(kind, **values))
        return True

    def selected(self):
        """(profile object, PVI index) or (None, None). A profile deleted from
        the document while selected is forgotten."""
        if self._sel_obj is not None:
            try:
                self._sel_obj.Name
            except Exception:
                self._reset_selection()
        return self._sel_obj, self._sel_idx

    def _construct(self, obj, scene_x, scene_y, tool):
        s = max(0.0, min(self._axis_length(), scene_x))
        z = self._scene_y_to_z(scene_y)
        pts = G.normalize_points(list(obj.PVIPoints), obj.ProfileKind)
        return E.construct_curve(pts, self._curves(obj), obj.ProfileKind, tool, s, z)

    def _auto_curve(self, scene_x, scene_y, tool):
        """Curve tool, click on empty space: draw a curve from the last PVI,
        tangent to the last grade, ending at the click."""
        pv = self._pview
        obj = pv._current_profile()
        if obj is None:
            pv._status.setText(_tr("Select a profile first (click one of its points)."))
            return True
        try:
            pts, curves = self._construct(obj, scene_x, scene_y, tool)
        except ValueError as e:
            pv._status.setText(str(e))
            return True
        self._reset_selection()
        self._write(obj, pts, curves)
        pv._status.setText(_tr("%s drawn from the last point - click again to go on.") % tool.capitalize())
        return True

    def _update_curve_preview(self, scene_x, scene_y, tool):
        self._clear_preview()
        pv = self._pview
        obj = pv._current_profile()
        if obj is None:
            return
        try:
            pts, curves = self._construct(obj, scene_x, scene_y, tool)
        except ValueError as e:
            pv._status.setText(str(e))
            return
        old = obj.Proxy.chain(obj)
        try:
            chain = G.build_profile_chain(pts, curves, obj.ProfileKind, self._gaps(obj))
        except Exception:
            return
        pen = QPen(COLOR_PREVIEW, 2.0)
        pen.setCosmetic(True)
        pen.setStyle(Qt.DashLine)
        for piece in G.sample_pieces(chain[len(old):], 1.0):
            for a, b in zip(piece[:-1], piece[1:]):
                self._add_preview_line(a[0], self._z_to_scene_y(a[1]),
                                       b[0], self._z_to_scene_y(b[1]), pen)
        pv._status.setText(_tr("Click: draw a %s from the last point of '%s'") % (tool, obj.Label))

    def _ortho(self, ref, s, z):
        """Shift held: the new point lies on the horizontal or the vertical
        line (on the screen) through `ref` = (s, z), whichever is nearer."""
        if ref is None:
            return s, z
        if not (QtWidgets.QApplication.keyboardModifiers() & Qt.ShiftModifier):
            return s, z
        tr = self._gview.transform()
        dx = abs((s - float(ref[0])) * tr.m11())
        dy = abs((self._z_to_scene_y(z) - self._z_to_scene_y(float(ref[1]))) * tr.m22())
        if dx >= dy:
            return s, float(ref[1])
        return float(ref[0]), z

    def _ref_of(self, obj, idx):
        """The point the next PVI is drawn from (the selected one)."""
        pts = self._pts(obj)
        if not pts or idx is None:
            return None
        if idx == -1:
            return pts[0]
        return pts[idx] if 0 <= idx < len(pts) else None

    def _update_auto_preview(self, scene_x, scene_y):
        """Line tool, nothing under way: show where the next click puts a PVI
        and how it joins the profile (dashed lines + a marker)."""
        self._clear_preview()
        pv = self._pview
        obj = pv._current_profile()
        s = max(0.0, min(self._axis_length(), scene_x))
        z = self._scene_y_to_z(scene_y)
        if obj is not None:
            _p = self._pts(obj)
            if _p:
                s, z = self._ortho(_p[-1] if obj.ProfileKind != "Polyline" or len(_p) < 2
                                   else (_p[0] if (_p[0][0] - s) ** 2 + ((_p[0][1] - z) * self._vexag()) ** 2
                                         < (_p[-1][0] - s) ** 2 + ((_p[-1][1] - z) * self._vexag()) ** 2 else _p[-1]),
                                   s, z)
        y = self._z_to_scene_y(z)
        pen = QPen(COLOR_PREVIEW, 2.0)
        pen.setCosmetic(True)
        pen.setStyle(Qt.DashLine)
        if obj is None:
            self._add_preview_handle(s, y, COLOR_PREVIEW)
            pv._status.setText(
                _tr("Click: the first point of a new profile") if not pv._profiles()
                else _tr("Select a profile first (click one of its points)"))
            return
        pts = self._pts(obj)
        if obj.ProfileKind == "Polyline" and len(pts) >= 2:
            d0 = (pts[0][0] - s) ** 2 + ((pts[0][1] - z) * self._vexag()) ** 2
            d1 = (pts[-1][0] - s) ** 2 + ((pts[-1][1] - z) * self._vexag()) ** 2
            near = pts[0] if d0 < d1 else pts[-1]
            neigh = [near]
            where = "start" if d0 < d1 else "end"
        else:
            pos = E.insertion_index(pts, s, obj.ProfileKind, None)
            neigh = []
            if pos > 0:
                neigh.append(pts[pos - 1])
            if pos < len(pts):
                neigh.append(pts[pos])
            where = _tr("station order")
        for p in neigh:
            self._add_preview_line(float(p[0]), self._z_to_scene_y(p[1]), s, y, pen)
        self._add_preview_handle(s, y, COLOR_PREVIEW)
        pv._status.setText(_tr("Click: add a PVI to '%s' (%s)  s=%.2f  z=%.3f")
                           % (obj.Label, where, s, z))

    def _auto_add(self, scene_x, scene_y):
        """Line tool click: add a PVI to the profile being edited (the
        selected one, or the only one; none yet = a new Function profile).
        A Function profile keeps the PVI sorted by station - the new one goes
        where its station is. A Polyline joins the end nearest to the click."""
        pv = self._pview
        obj = pv._current_profile()
        if obj is None:
            if pv._profiles():
                pv._status.setText(_tr("Select a profile first (click one of its points)."))
                return True
            obj = pv._create_profile(pv._panel_kind())
        pts = self._pts(obj)
        if obj.ProfileKind == "Polyline" and len(pts) >= 2:
            s = max(0.0, min(self._axis_length(), scene_x))
            z = self._scene_y_to_z(scene_y)
            d0 = (pts[0][0] - s) ** 2 + ((pts[0][1] - z) * self._vexag()) ** 2
            d1 = (pts[-1][0] - s) ** 2 + ((pts[-1][1] - z) * self._vexag()) ** 2
            self._sel_obj = obj
            self._add_front = d0 < d1
            self._sel_idx = -1 if d0 < d1 else len(pts) - 1
        else:
            self._add_front = False
            self._sel_obj = obj
            self._sel_idx = len(pts) - 1 if pts else None
        self._persistent = True
        self._state = INSERT_PVI
        self._gview.setCursor(Qt.CrossCursor)
        self._insert_pvi(scene_x, scene_y)
        return True

    def begin_add(self, obj):
        """Add-points mode for `obj`: every click adds a PVI (a Function
        profile keeps them sorted, a Polyline appends after the last one);
        RMB / Esc finishes."""
        if not self.is_active():
            return
        self._sel_obj = obj
        n = len(obj.PVIPoints)
        self._sel_idx = n - 1 if n else None
        self._persistent = True
        self._add_front = False
        self._state = INSERT_PVI
        self._gview.setCursor(Qt.CrossCursor)
        self._refresh_handles()
        self._pview._status.setText(
            _tr("Add PVI to '%s'  |  LMB = add  |  RMB / Esc = finish") % obj.Label)

    def apply_curve(self, kind, **params):
        """Put a vertical curve on the selected PVI; missing parameters get
        sensible defaults. Returns a status text."""
        obj, idx = self._sel_obj, self._sel_idx
        if obj is None or idx is None:
            return _tr("Select a PVI first.")
        pts = self._pts(obj)
        sug = E.suggest_curve(pts, idx, kind)
        if sug is None:
            return _tr("A curve needs a PVI with a neighbour on both sides.")
        sug.update(params)
        curves = E.set_curve(self._curves(obj), idx, kind, **sug)
        self._write(obj, pts, curves)
        return "%s at PVI %d: %s" % (kind, idx, ", ".join(
            "%s=%g" % kv for kv in sorted(sug.items())))

    def remove_curve(self):
        obj, idx = self._sel_obj, self._sel_idx
        if obj is None or idx is None:
            return _tr("Select a PVI first.")
        self._write(obj, self._pts(obj), E.remove_curve(self._curves(obj), idx))
        return _tr("Curve removed from PVI %d.") % idx

    def _curve_menu(self, obj, idx):
        menu = QtWidgets.QMenu(self._pview)
        acts = {}
        for kind in (E.CURVE_PARABOLA, E.CURVE_ARC, E.CURVE_TRANSITION):
            acts[menu.addAction("%s..." % kind)] = kind
        rm = menu.addAction(_tr("Remove curve"))
        rm.setEnabled(E.curve_kind(self._curves(obj), idx) is not None)
        chosen = menu.exec_(QtGui.QCursor.pos())
        if chosen is None:
            return
        self._sel_obj, self._sel_idx = obj, idx
        if chosen is rm:
            self._pview._status.setText(self.remove_curve())
            return
        kind = acts[chosen]
        pts = self._pts(obj)
        sug = E.suggest_curve(pts, idx, kind)
        if sug is None:
            self._pview._status.setText(_tr("A curve needs a PVI with a neighbour on both sides."))
            return
        values = self._ask(kind, sug, E.curve_kind(self._curves(obj), idx) and
                           self._curves(obj).get(str(idx)))
        if values is None:
            return
        self._pview._status.setText(self.apply_curve(kind, **values))

    def _ask(self, kind, sug, current):
        dlg = QtWidgets.QDialog(self._pview)
        dlg.setWindowTitle(_tr("%s vertical curve") % kind)
        form = QtWidgets.QFormLayout(dlg)
        spins = {}
        labels = {"length": _tr("Length (horizontal), m"), "radius": _tr("Radius, m"),
                  "spiral": _tr("Transition length, m")}
        cur = current or {}
        init = {"length": cur.get("length"), "radius": cur.get("radius"),
                "spiral": cur.get("spiral_in")}
        for key in sorted(sug):
            sp = LengthSpin()
            sp.setRange(0.1, 1e7)
            sp.setDecimals(2)
            sp.setValue(float(init.get(key) or sug[key]))
            form.addRow(labels.get(key, key), sp)
            spins[key] = sp
        box = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        box.accepted.connect(dlg.accept)
        box.rejected.connect(dlg.reject)
        form.addRow(box)
        if dlg.exec_() != QtWidgets.QDialog.Accepted:
            return None
        return {k: sp.value() for k, sp in spins.items()}

    # -------------------------------------------------------------------------
    #  Event routing (called from ProfileGraphicsView)
    # -------------------------------------------------------------------------

    def handle_press(self, event, scene_x, scene_y):
        """Process a mouse press. Returns True if the event was consumed."""
        if not self.is_active():
            return False

        if event.button() == Qt.LeftButton:
            return self._on_lmb(event, scene_x, scene_y)
        if event.button() == Qt.RightButton:
            if self._state == INSERT_PVI:
                was_adding = self._persistent
                self._cancel()
                if was_adding:
                    self._pview._panel.set_tool("none")   # RMB = Esc
                return True
            hit = self._find_handle(event.pos())
            if hit is not None and self._state == IDLE:
                self._curve_menu(*hit)
                return True
        return False

    def handle_move(self, event, scene_x, scene_y):
        """Process a mouse move. Returns True if the view should not pan."""
        if not self.is_active():
            return False

        if self._state == DRAG_PVI:
            self._update_drag(event, scene_x, scene_y)
            return True

        if self._state == DRAG_CURVE:
            self._update_curve_drag(scene_x, scene_y)
            return True

        if self._state == INSERT_PVI:
            self._update_insert_preview(scene_x, scene_y)
            return True

        over = (self._find_handle(event.pos()) is not None
                or self._find_curve_handle(event.pos()) is not None)
        tool = self._tool()
        if self._state == IDLE and not over and tool == "line":
            self._update_auto_preview(scene_x, scene_y)
        elif self._state == IDLE and not over and tool in ("parabola", "arc", "transition"):
            self._update_curve_preview(scene_x, scene_y, tool)
        else:
            self._clear_preview()
        self._update_hover(event)
        return False

    def handle_release(self, event, scene_x, scene_y):
        """Process a mouse release."""
        if not self.is_active():
            return False

        if event.button() == Qt.LeftButton and self._state == DRAG_PVI:
            self._commit_drag(event, scene_x, scene_y)
            return True
        if event.button() == Qt.LeftButton and self._state == DRAG_CURVE:
            self._commit_curve_drag()
            return True
        return False

    def handle_key(self, event):
        """Process a key press. Returns True if the event was consumed."""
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

        # Ctrl+1 Line, 2 Parabola, 3 Arc, 4 Transition, 5 Delete: the tool
        # goes on, or off when it is already active (same as the buttons)
        if event.modifiers() & Qt.ControlModifier:
            for digit, tool in ((1, "line"), (2, "parabola"), (3, "arc"),
                                (4, "transition"), (5, "delete")):
                if key == int(Qt.Key_0) + digit or nvk == 0x30 + digit:
                    self._pview._panel.toggle_tool(tool)
                    return True

        # Key identity by typed character, so the binding survives a Russian
        # keyboard layout: в / В sit on the physical D key in the
        # JCUKEN layout, ш / Ш on the physical I key. Native VK
        # codes and scan codes are extra fallbacks. FreeCAD swallows some keys
        # (notably X) before they reach the view, which is why delete is D.
        # Escapes, not literals: source files must stay pure ASCII.
        is_delete = (text in ('d', 'D', 'в', 'В') or
                     key in (Qt.Key_Delete, Qt.Key_Backspace) or
                     nvk == 0x44 or scan == 32)
        is_insert = (text in ('i', 'I', 'ш', 'Ш') or
                     nvk == 0x49 or scan == 23)

        if key == Qt.Key_Escape:
            if self._state != IDLE:
                was_adding = self._persistent
                self._cancel()
                if was_adding:
                    self._pview._panel.set_tool("none")   # Esc also switches the tool off
                return True
            if self._sel_obj is not None:
                self._reset_selection()
                self._refresh_handles()
                self._pview._status.setText("")
                return True
            if self._tool() != "none":
                self._pview._panel.set_tool("none")       # nothing to cancel: tool off
                return True
            return False

        if is_delete:
            if self._sel_obj is not None and self._state == IDLE:
                self._delete_selected_pvi()
                return True
            return False

        if is_insert:
            if self._sel_obj is not None and self._state == IDLE:
                self._state = INSERT_PVI
                self._gview.setCursor(Qt.CrossCursor)
                self._pview._status.setText(
                    _tr("Insert PVI into '%s'  |  LMB = place  |  ESC = cancel")
                    % self._sel_obj.Label
                )
                return True
            self._pview._status.setText(
                _tr("Select a PVI first, then press I to insert into that profile.")
            )
            return False

        return False

    # -------------------------------------------------------------------------
    #  LMB dispatch
    # -------------------------------------------------------------------------

    def _on_lmb(self, event, scene_x, scene_y):
        if self._state == INSERT_PVI:
            self._insert_pvi(scene_x, scene_y)
            return True

        tool = self._tool()
        if self._state == IDLE and tool == "delete":
            return self._on_delete_pick(event)
        if self._state == IDLE and tool != "delete":
            ch = self._find_curve_handle(event.pos())
            if ch is not None:
                pvi = self._find_handle(event.pos())
                if pvi is None or ch[1] < self._pvi_distance(pvi, event.pos()):
                    self._begin_curve_drag(ch[0])
                    return True
        if self._state == IDLE and tool in ("parabola", "arc", "transition"):
            if self._on_curve_pick(event, tool):
                return True

        hit = self._find_handle(event.pos())
        if hit is not None:
            obj, idx = hit
            if (self._state == IDLE and
                    obj is self._sel_obj and idx == self._sel_idx):
                # Second click on the already-selected handle: begin drag.
                self._begin_drag(event, obj, idx)
            else:
                # First click (or a different handle): select only, no drag.
                self._sel_obj = obj
                self._sel_idx = idx
                self._state   = IDLE
                self._clear_preview()
                self._refresh_handles()
                self._pview._status.setText(self._selection_text(obj, idx))
            return True

        # Clicked empty space: deselect; with the Line tool the click also adds a
        # PVI (see _auto_add). Otherwise the view handles it (section markers
        # are picked by ProfileGraphicsView._handle_click).
        if self._sel_obj is not None:
            self._reset_selection()
            self._clear_preview()
            self._state = IDLE
            self._refresh_handles()
            self._pview._status.setText("")
        if self._state == IDLE and tool == "line":
            return self._auto_add(scene_x, scene_y)
        if self._state == IDLE and tool in ("parabola", "arc", "transition"):
            return self._auto_curve(scene_x, scene_y, tool)
        return False

    # -------------------------------------------------------------------------
    #  PVI drag
    # -------------------------------------------------------------------------

    def _find_curve_handle(self, view_pos):
        """(record, distance in pixels) of the nearest curve handle, or None."""
        best = None
        for rec in self._curve_handles:
            vp = self._gview.mapFromScene(QPointF(*rec["pos"]))
            d = math.hypot(vp.x() - view_pos.x(), vp.y() - view_pos.y())
            if d < HIT_RADIUS_PX and (best is None or d < best[1]):
                best = (rec, d)
        return best

    def _pvi_distance(self, hit, view_pos):
        obj, idx = hit
        try:
            p = list(obj.PVIPoints)[idx]
        except Exception:
            return 1e9
        vp = self._gview.mapFromScene(QPointF(float(p.x), self._z_to_scene_y(float(p.y))))
        return math.hypot(vp.x() - view_pos.x(), vp.y() - view_pos.y())

    def _begin_curve_drag(self, rec):
        self._cdrag = {"obj": rec["obj"], "idx": rec["idx"], "kind": rec["kind"],
                       "params": None}
        self._state = DRAG_CURVE
        self._sel_obj, self._sel_idx = rec["obj"], rec["idx"]
        self._refresh_handles()
        self._pview._status.setText(
            _tr("Drag: %s of the curve at PVI %d  |  release = apply  |  Esc = cancel")
            % ("length" if rec["kind"] == E.CURVE_PARABOLA else "radius", rec["idx"]))

    def _curve_with(self, obj, idx, kind, params):
        """The curve table with the dragged value in (transitions keep theirs)."""
        curves = self._curves(obj)
        if kind == E.CURVE_PARABOLA:
            return E.set_curve(curves, idx, E.CURVE_PARABOLA, length=params["length"])
        old = curves.get(str(idx), {})
        sp = old.get("spiral_in") or old.get("spiral_out")
        if kind == E.CURVE_TRANSITION and sp:
            return E.set_curve(curves, idx, E.CURVE_TRANSITION, radius=params["radius"], spiral=sp)
        return E.set_curve(curves, idx, E.CURVE_ARC, radius=params["radius"])

    def _update_curve_drag(self, scene_x, scene_y):
        d = self._cdrag
        if d is None:
            return
        obj, idx, kind = d["obj"], d["idx"], d["kind"]
        z = self._scene_y_to_z(scene_y)
        params = E.curve_param_from_cursor(self._pts(obj), idx, kind, z)
        d["params"] = params
        self._clear_preview()
        if params is None:
            return
        try:
            chain = G.build_profile_chain(
                G.normalize_points(list(obj.PVIPoints), obj.ProfileKind),
                self._curve_with(obj, idx, kind, params), obj.ProfileKind, self._gaps(obj))
        except Exception:
            return
        pen = QPen(COLOR_PREVIEW, 2.0)
        pen.setCosmetic(True)
        pen.setStyle(Qt.DashLine)
        for piece in G.sample_pieces(chain, 1.0):
            for a, b in zip(piece[:-1], piece[1:]):
                self._add_preview_line(a[0], self._z_to_scene_y(a[1]),
                                       b[0], self._z_to_scene_y(b[1]), pen)
        if kind == E.CURVE_PARABOLA:
            pts = self._pts(obj)
            g = E._grades(pts, idx)
            k = (params["length"] / (abs(g[1] - g[0]) * 100.0)) if g and abs(g[1] - g[0]) > 1e-9 else 0.0
            text = _tr("Parabola L = %.2f m   K = %.1f") % (params["length"], k)
        else:
            text = "%s R = %.2f m" % (kind, params["radius"])
        self._pview._status.setText(_tr("%s  |  release = apply  |  Esc = cancel") % text)

    def _commit_curve_drag(self):
        d, self._cdrag = self._cdrag, None
        self._state = IDLE
        self._clear_preview()
        if d is None or d["params"] is None:
            self._refresh_handles()
            return
        obj, idx, kind = d["obj"], d["idx"], d["kind"]
        self._write(obj, self._pts(obj), self._curve_with(obj, idx, kind, d["params"]))
        self._pview._status.setText(_tr("%s at PVI %d: %s") % (kind, idx, ", ".join(
            "%s=%g" % kv for kv in sorted(d["params"].items()))))

    def _begin_drag(self, event, obj, idx):
        pvi = list(obj.PVIPoints)
        if idx >= len(pvi):
            return

        p = pvi[idx]
        self._drag_obj   = obj
        self._drag_idx   = idx
        self._drag_orig  = (float(p.x), float(p.y))
        self._drag_press = QtCore.QPoint(event.pos())
        self._drag_bounds = self._station_bounds(pvi, idx)
        self._state = DRAG_PVI

        self._pview._status.setText(
            _tr("Dragging PVI %d  |  Shift = elevation only  |  "
            "Ctrl = station only  |  release to finish  |  ESC = cancel") % idx
        )

    def _station_bounds(self, pvi, idx):
        """Allowed station range while dragging PVI idx: inside the parent
        axis, and (Function profile) not past a neighbour - reaching it makes
        a vertical jump. A Polyline is free inside the axis extent."""
        pts = [(float(p.x), float(p.y)) for p in pvi]
        kind = getattr(self._drag_obj, "ProfileKind", "Function")
        return E.move_bounds(pts, idx, kind, 0.0, self._axis_length())

    def _drag_target(self, event, scene_x, scene_y):
        """Resolve the cursor into a clamped, modifier-constrained (s, z)."""
        s = scene_x
        z = self._scene_y_to_z(scene_y)

        mods = event.modifiers()
        if mods & Qt.ShiftModifier:
            s = self._drag_orig[0]     # lock station, move elevation
        elif mods & Qt.ControlModifier:
            z = self._drag_orig[1]     # lock elevation, move station

        s_lo, s_hi = self._drag_bounds
        s = max(s_lo, min(s_hi, s))
        return s, z

    def _update_drag(self, event, scene_x, scene_y):
        idx = self._drag_idx
        if idx is None:
            return

        s, z = self._drag_target(event, scene_x, scene_y)

        # Move the handle visually without touching the document.
        item = self._handle_item(self._drag_obj, idx)
        if item is not None:
            try:
                item.setPos(s, self._z_to_scene_y(z))
            except RuntimeError:
                return  # C++ item deleted under us; a rebuild is pending

        self._clear_preview()
        self._draw_drag_preview(s, z)
        self._pview._status.setText(self._drag_text(s, z))

    def _commit_drag(self, event, scene_x, scene_y):
        obj = self._drag_obj
        idx = self._drag_idx
        if obj is None or idx is None:
            return

        # A gesture that barely moved is a click, not a drag: keep the
        # selection and skip the recompute entirely.
        press = self._drag_press
        if press is not None:
            dx = event.pos().x() - press.x()
            dy = event.pos().y() - press.y()
            if dx * dx + dy * dy < CLICK_SLOP_PX * CLICK_SLOP_PX:
                self._end_drag()
                self._refresh_handles()
                self._pview._status.setText(self._selection_text(obj, idx))
                return

        s, z = self._drag_target(event, scene_x, scene_y)

        pvi = list(obj.PVIPoints)
        if idx >= len(pvi):
            self._end_drag()
            return
        pvi[idx] = Vector(s, z, 0.0)

        # Reset state and drop preview items BEFORE assigning: the property
        # write fires ProfileFeature.onChanged -> profile_changed on the bus,
        # which rebuilds this scene synchronously.
        self._end_drag()
        self._clear_preview()

        obj.PVIPoints = pvi
        App.ActiveDocument.recompute()

        self._pview._status.setText(self._selection_text(obj, idx))

    def _end_drag(self):
        self._state       = IDLE
        self._drag_obj    = None
        self._drag_idx    = None
        self._drag_orig   = None
        self._drag_press  = None
        self._drag_bounds = None

    # -------------------------------------------------------------------------
    #  PVI insertion
    # -------------------------------------------------------------------------

    def _update_insert_preview(self, scene_x, scene_y):
        self._clear_preview()
        obj = self._sel_obj
        if obj is None:
            return

        s = max(0.0, min(self._axis_length(), scene_x))
        z = self._scene_y_to_z(scene_y)
        s, z = self._ortho(self._ref_of(obj, self._sel_idx), s, z)

        pvi = list(obj.PVIPoints)
        pos = self._insert_position(pvi, s)

        pen = QPen(COLOR_PREVIEW, 2.0)
        pen.setCosmetic(True)
        pen.setStyle(Qt.DashLine)

        y = self._z_to_scene_y(z)
        if pos > 0:
            prev = pvi[pos - 1]
            self._add_preview_line(
                float(prev.x), self._z_to_scene_y(float(prev.y)), s, y, pen
            )
        if pos < len(pvi):
            nxt = pvi[pos]
            self._add_preview_line(
                s, y, float(nxt.x), self._z_to_scene_y(float(nxt.y)), pen
            )

        self._add_preview_handle(s, y, COLOR_PREVIEW)
        self._pview._status.setText(
            _tr("Insert PVI at s=%.2f m  z=%.3f m  |  LMB = place  |  ESC = cancel")
            % (s, z)
        )

    def _insert_position(self, pvi, s):
        """Index a new PVI at station s gets (see ProfileEdit.insertion_index)."""
        obj = self._sel_obj
        kind = getattr(obj, "ProfileKind", "Function")
        pts = [(float(p.x), float(p.y)) for p in pvi]
        return E.insertion_index(pts, s, kind, self._sel_idx)

    def _insert_pvi(self, scene_x, scene_y):
        obj = self._sel_obj
        if obj is None:
            return

        s = max(0.0, min(self._axis_length(), scene_x))
        z = self._scene_y_to_z(scene_y)
        kind = getattr(obj, "ProfileKind", "Function")
        if self._persistent and self._add_front and kind == "Polyline":
            self._sel_idx = -1          # keep drawing in front of the profile
        s, z = self._ortho(self._ref_of(obj, self._sel_idx), s, z)

        pts, curves, pos = E.insert_pvi(self._pts(obj), self._curves(obj),
                                        kind, s, z, self._sel_idx)
        gaps = GP.gaps_after_insert(self._gaps(obj), pos)

        if not self._persistent:
            self._state = IDLE
            self._gview.setCursor(Qt.ArrowCursor)
        self._sel_idx = pos
        self._clear_preview()

        self._write(obj, pts, curves, gaps)

        self._pview._status.setText(
            (_tr("Add PVI to '%s'  |  LMB = add  |  RMB / Esc = finish") % obj.Label)
            if self._persistent else self._selection_text(obj, pos))

    # -------------------------------------------------------------------------
    #  PVI deletion
    # -------------------------------------------------------------------------

    def _delete_selected_pvi(self):
        obj = self._sel_obj
        idx = self._sel_idx
        if obj is None or idx is None:
            return

        pts = self._pts(obj)
        if len(pts) <= 2:
            self._pview._status.setText(
                _tr("Need at least 2 PVI - delete the profile object instead.")
            )
            return
        if idx >= len(pts):
            return

        n_before = len(pts)
        pts, curves = E.delete_pvi(pts, self._curves(obj), idx)
        gaps = GP.gaps_after_delete(self._gaps(obj), idx, n_before)

        self._reset_selection()
        self._state = IDLE
        self._clear_preview()

        self._write(obj, pts, curves, gaps)

        self._pview._status.setText(_tr("PVI %d deleted.") % idx)

    # -------------------------------------------------------------------------
    #  Visual handles
    # -------------------------------------------------------------------------

    def _profiles(self):
        """Profile objects whose ParentAxis is the active alignment."""
        doc = App.ActiveDocument
        if doc is None or self._alignment is None:
            return []
        out = []
        for obj in doc.Objects:
            if not _is_profile_obj(obj):
                continue
            if getattr(obj, "ParentAxis", None) is not self._alignment:
                continue
            out.append(obj)
        return out

    def _rebuild_handles(self):
        self._clear_handles()
        if self._alignment is None:
            return

        for obj in self._profiles():
            try:
                pvi = list(obj.PVIPoints)
            except Exception:
                continue
            for i, p in enumerate(pvi):
                item = QtWidgets.QGraphicsEllipseItem(
                    -HANDLE_RADIUS_PX, -HANDLE_RADIUS_PX,
                    HANDLE_RADIUS_PX * 2, HANDLE_RADIUS_PX * 2
                )
                # Screen-sized handles: the scene is scaled anisotropically,
                # so a scene-space ellipse would render as a squashed oval.
                item.setFlag(QtWidgets.QGraphicsItem.ItemIgnoresTransformations)
                item.setPos(float(p.x), self._z_to_scene_y(float(p.y)))
                item.setZValue(40)
                self._scene.addItem(item)
                self._handles.append(item)
                self._handle_keys.append((obj, i))

        self._rebuild_curve_handles()
        self._refresh_handles()

    def _rebuild_curve_handles(self):
        """A blue diamond at the middle of every vertical curve: drag it to
        change the length (parabola) or the radius (arc / transition)."""
        self._curve_handles = []
        for obj in self._profiles():
            try:
                chain = obj.Proxy.chain(obj)
                curves = self._curves(obj)
            except Exception:
                continue
            groups = {}
            for e in chain:
                pi = getattr(e, "pi_index", None)
                if pi is not None and e.element_type != "Line":
                    groups.setdefault(pi, []).append(e)
            for idx, group in groups.items():
                kind = E.curve_kind(curves, idx)
                if kind is None:
                    continue
                total = sum(e.length for e in group)
                acc = 0.0
                mid = None
                for e in group:
                    if acc + e.length >= total / 2.0:
                        mid = e.point_at(total / 2.0 - acc)
                        break
                    acc += e.length
                if mid is None:
                    continue
                r = HANDLE_RADIUS_PX + 1
                poly = QtGui.QPolygonF([QPointF(0, -r), QPointF(r, 0), QPointF(0, r), QPointF(-r, 0)])
                item = QtWidgets.QGraphicsPolygonItem(poly)
                item.setFlag(QtWidgets.QGraphicsItem.ItemIgnoresTransformations)
                pos = (float(mid.x), self._z_to_scene_y(float(mid.y)))
                item.setPos(*pos)
                item.setPen(QPen(COLOR_CURVE_HANDLE, 2))
                item.setBrush(QBrush(QColor(30, 150, 255, 90)))
                item.setZValue(41)
                item.setToolTip(_tr("Drag: %s") % (_tr("length") if kind == E.CURVE_PARABOLA else _tr("radius")))
                self._scene.addItem(item)
                self._curve_handles.append({"item": item, "pos": pos, "obj": obj,
                                            "idx": idx, "kind": kind})

    def _refresh_handles(self):
        """Update handle colors without a full rebuild."""
        for item, (obj, idx) in zip(self._handles, self._handle_keys):
            color = self._handle_color(obj, idx)
            try:
                item.setPen(QPen(color, 2))
                item.setBrush(
                    QBrush(QColor(color.red(), color.green(), color.blue(), 90))
                )
            except RuntimeError:
                pass  # C++ item already deleted; a rebuild will follow

    def _handle_color(self, obj, idx):
        if obj is self._sel_obj:
            if idx == self._sel_idx:
                return COLOR_HANDLE_SELECTED
            return COLOR_HANDLE_NORMAL
        if obj is self._hover_obj and idx == self._hover_idx:
            return COLOR_HANDLE_HOVER
        if self._sel_obj is None:
            return COLOR_HANDLE_NORMAL
        return COLOR_HANDLE_OTHER

    def _handle_item(self, obj, idx):
        for item, key in zip(self._handles, self._handle_keys):
            if key[0] is obj and key[1] == idx:
                return item
        return None

    def _clear_handles(self):
        for item in self._handles:
            try:
                if item.scene() is not None:
                    self._scene.removeItem(item)
            except RuntimeError:
                pass  # already destroyed by scene.clear()
        self._handles = []
        self._handle_keys = []
        for rec in self._curve_handles:
            try:
                if rec["item"].scene() is not None:
                    self._scene.removeItem(rec["item"])
            except RuntimeError:
                pass
        self._curve_handles = []

    # -------------------------------------------------------------------------
    #  Preview items
    # -------------------------------------------------------------------------

    def _clear_preview(self):
        for item in self._preview:
            try:
                if item.scene() is not None:
                    self._scene.removeItem(item)
            except RuntimeError:
                pass
        self._preview = []

    def _add_preview_line(self, x1, y1, x2, y2, pen, z=45):
        line = self._scene.addLine(x1, y1, x2, y2, pen)
        line.setZValue(z)
        self._preview.append(line)

    def _add_preview_handle(self, scene_x, scene_y, color):
        item = QtWidgets.QGraphicsEllipseItem(-7, -7, 14, 14)
        item.setFlag(QtWidgets.QGraphicsItem.ItemIgnoresTransformations)
        item.setPos(scene_x, scene_y)
        item.setPen(QPen(color, 2))
        item.setBrush(QBrush(QColor(color.red(), color.green(), color.blue(), 160)))
        item.setZValue(46)
        self._scene.addItem(item)
        self._preview.append(item)

    def _draw_drag_preview(self, s, z):
        """Dashed grades from the dragged PVI to its neighbours."""
        obj = self._drag_obj
        idx = self._drag_idx
        if obj is None:
            return
        try:
            pvi = list(obj.PVIPoints)
        except Exception:
            return

        pen = QPen(COLOR_PREVIEW, 2.0)
        pen.setCosmetic(True)
        pen.setStyle(Qt.DashLine)

        y = self._z_to_scene_y(z)
        if idx > 0:
            p = pvi[idx - 1]
            self._add_preview_line(
                float(p.x), self._z_to_scene_y(float(p.y)), s, y, pen
            )
        if idx < len(pvi) - 1:
            p = pvi[idx + 1]
            self._add_preview_line(
                s, y, float(p.x), self._z_to_scene_y(float(p.y)), pen
            )

    # -------------------------------------------------------------------------
    #  Hover detection
    # -------------------------------------------------------------------------

    def _update_hover(self, event):
        hit = self._find_handle(event.pos())
        new_obj, new_idx = hit if hit is not None else (None, None)
        if new_obj is not self._hover_obj or new_idx != self._hover_idx:
            self._hover_obj = new_obj
            self._hover_idx = new_idx
            self._refresh_handles()

    # -------------------------------------------------------------------------
    #  Hit testing (in screen pixels)
    # -------------------------------------------------------------------------

    def _find_handle(self, view_pos):
        """
        Nearest PVI handle within HIT_RADIUS_PX of view_pos, or None.

        Returns (profile_obj, pvi_idx).

        Distances are measured in view (pixel) space because Profile View
        scales X and Y independently; PVI coordinates are read from the live
        FreeCAD objects rather than from QGraphicsItem positions, which may
        have been invalidated by scene.clear().
        """
        best     = None
        best_dist = float("inf")

        for obj in self._profiles():
            try:
                pvi = list(obj.PVIPoints)
            except Exception:
                continue
            for i, p in enumerate(pvi):
                scene_pt = QPointF(
                    float(p.x), self._z_to_scene_y(float(p.y))
                )
                vp = self._gview.mapFromScene(scene_pt)
                dx = vp.x() - view_pos.x()
                dy = vp.y() - view_pos.y()
                d  = math.sqrt(dx * dx + dy * dy)
                if d < HIT_RADIUS_PX and d < best_dist:
                    best_dist = d
                    best      = (obj, i)

        return best

    # -------------------------------------------------------------------------
    #  Coordinate helpers
    # -------------------------------------------------------------------------

    def _vexag(self):
        try:
            v = float(self._pview._vexag())
        except Exception:
            return 10.0
        return v if abs(v) > 1e-9 else 1.0

    def _z_to_scene_y(self, z):
        return -(float(z) * self._vexag())

    def _scene_y_to_z(self, scene_y):
        return -float(scene_y) / self._vexag()

    def _axis_length(self):
        """Parent axis length in meters (TotalLength is a Quantity)."""
        if self._alignment is None:
            return 0.0
        try:
            return float(self._alignment.TotalLength)
        except Exception:
            return 0.0

    # -------------------------------------------------------------------------
    #  Status text
    # -------------------------------------------------------------------------

    def _selection_text(self, obj, idx):
        try:
            pvi = list(obj.PVIPoints)
            p   = pvi[idx]
            base = "%s  PVI %d  s=%.2f m  z=%.3f m" % (
                obj.Label, idx, float(p.x), float(p.y)
            )
            grades = self._grade_text(pvi, idx)
            if grades:
                base += "  |  " + grades
        except Exception:
            base = "PVI selected"
        return base + "  |  click + drag = move  |  D = delete  |  I = insert"

    def _drag_text(self, s, z):
        idx = self._drag_idx
        obj = self._drag_obj
        text = "s=%.2f m  z=%.3f m" % (s, z)
        try:
            pvi = list(obj.PVIPoints)
            pvi[idx] = Vector(s, z, 0.0)
            grades = self._grade_text(pvi, idx)
            if grades:
                text += "  |  " + grades
        except Exception:
            pass
        return text + "  |  Shift = z only  |  Ctrl = s only"

    def _grade_text(self, pvi, idx):
        """
        Grades into and out of PVI idx, in promille.

        Grades are stored dimensionless (dz/ds) and presented in per-mille -
        see the grade-units note in InfraProfile/ProfileElements.py.
        """
        try:
            from InfraProfile.ProfileElements import grade_to_promille
        except Exception:
            return ""

        parts = []
        if idx > 0:
            g = _grade_between(pvi[idx - 1], pvi[idx])
            if g is not None:
                parts.append("in %+.2f%s" % (grade_to_promille(g), _PROMILLE_SIGN))
        if idx < len(pvi) - 1:
            g = _grade_between(pvi[idx], pvi[idx + 1])
            if g is not None:
                parts.append("out %+.2f%s" % (grade_to_promille(g), _PROMILLE_SIGN))
        return "  ".join(parts)

    # -------------------------------------------------------------------------
    #  State helpers
    # -------------------------------------------------------------------------

    def _reset_selection(self):
        self._sel_obj   = None
        self._sel_idx   = None
        self._hover_obj = None
        self._hover_idx = None
        self._end_drag()

    def _cancel(self):
        """Abort the current gesture, keep the alignment bound."""
        was_adding = (self._state == INSERT_PVI and self._persistent)
        self._persistent = False
        self._cdrag = None
        was_dragging = (self._state == DRAG_PVI)
        drag_obj = self._drag_obj
        drag_idx = self._drag_idx

        self._end_drag()
        self._clear_preview()
        self._state = IDLE
        self._gview.setCursor(Qt.ArrowCursor)

        # A cancelled drag only moved a QGraphicsItem, never the document,
        # so putting the handle back is enough to undo it.
        if was_dragging and drag_obj is not None:
            item = self._handle_item(drag_obj, drag_idx)
            if item is not None:
                try:
                    p = list(drag_obj.PVIPoints)[drag_idx]
                    item.setPos(float(p.x), self._z_to_scene_y(float(p.y)))
                except Exception:
                    pass

        self._refresh_handles()
        self._pview._status.setText(_tr("Finished adding points.") if was_adding else "")


# -------------------------------------------------------------------------
#  Private helpers
# -------------------------------------------------------------------------

def _seg_dist(px, py, a, b):
    """Distance from a point to the segment a-b (screen pixels)."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    l2 = dx * dx + dy * dy
    if l2 < 1e-12:
        return math.hypot(px - a[0], py - a[1])
    t = max(0.0, min(1.0, ((px - a[0]) * dx + (py - a[1]) * dy) / l2))
    return math.hypot(px - (a[0] + t * dx), py - (a[1] + t * dy))


def _grade_between(p1, p2):
    """Dimensionless grade (dz/ds) between two PVI, or None if coincident."""
    ds = float(p2.x) - float(p1.x)
    if abs(ds) < MIN_STATION_GAP:
        return None
    return (float(p2.y) - float(p1.y)) / ds


def _is_profile_obj(obj):
    """True if obj is a Profile feature (checked via proxy PROXY_TYPE)."""
    return (
        hasattr(obj, "Proxy") and
        getattr(obj.Proxy, "PROXY_TYPE", "") == "ProfileFeature"
    )
