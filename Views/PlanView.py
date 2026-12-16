# -*- coding: utf-8 -*-
# Infrastructure Workbench - Views/PlanView.py
#
# PlanView - top-down XY projection of the alignment and all objects.
#
# Architecture:
#   PlanView (QWidget)
#    ├── toolbar (QToolBar)  - zoom fit, snap, coord display
#    ├── QGraphicsView       - pan/zoom container
#    │    └── QGraphicsScene - actual drawing canvas
#    │         ├── GridLayer       - background grid
#    │         ├── AlignmentLayer  - axis polyline + station marks
#    │         ├── OffsetLayer     - offset alignment lines
#    │         ├── SectionLayer    - cross section markers
#    │         └── ObjectLayer     - ISSO objects (bridges, tunnels...)
#    └── status bar (QLabel) - cursor coords in World CS and Station CS
#
# Coordinate convention:
#   Scene XY == World XY (meters).
#   Qt Y axis is flipped (down = positive) so we negate Y when drawing.

from InfraI18n import tr as _tr
import math
import FreeCAD as App
import FreeCADGui as Gui

from PySide2 import QtWidgets, QtCore, QtGui
from PySide2.QtCore import Qt, QPointF, QRectF
from PySide2.QtGui import QPen, QBrush, QColor, QFont, QPainterPath, QTransform


# -------------------------------------------------------------------------
#  Visual constants
# -------------------------------------------------------------------------

COLOR_GRID          = QColor(220, 220, 220)
COLOR_GRID_MAJOR    = QColor(180, 180, 180)
COLOR_AXIS_ALIGNMENT = QColor(255, 140, 0)     # orange  - Alignment (main axis)
COLOR_AXIS_STRUCT    = QColor(30,  130, 255)   # blue    - Structure axis
COLOR_OFFSET        = QColor(180, 100, 255)    # purple  - offset axis
COLOR_SECTION_MARK  = QColor(220,  60,  60)    # red     - section cut line
COLOR_SECTION_ACTIVE= QColor(255,   0,   0)    # bright red - active section
COLOR_POINT         = QColor(255, 100,   0)
COLOR_LABEL         = QColor( 60,  60,  60)
COLOR_BG            = QColor(250, 250, 250)
COLOR_CURSOR_CROSS  = QColor(100, 100, 255, 120)

AXIS_WIDTH          = 2.5
OFFSET_WIDTH        = 1.2
SECTION_WIDTH       = 1.0
STATION_TICK        = 3.0   # half-length of station tick mark (scene units)

GRID_MINOR_STEP     = 10    # meters
GRID_MAJOR_STEP     = 100   # meters (= 1 PK)

FONT_LABEL          = QFont("Arial", 0)  # size set dynamically

# AlignmentStyle.LINE_STYLES -> Qt pen style
_QT_LINE_STYLES = {
    "Solid":   Qt.SolidLine,
    "Dash":    Qt.DashLine,
    "Dot":     Qt.DotLine,
    "DashDot": Qt.DashDotLine,
}


# -------------------------------------------------------------------------
#  PlanView - main widget
# -------------------------------------------------------------------------

class PlanView(QtWidgets.QWidget):
    """
    Top-down plan view showing alignment, sections and objects.
    Subscribes to ViewSyncBus for live sync with other views.
    """

    def __init__(self, alignment=None, parent=None):
        super().__init__(parent)
        from Views.Widgets import guard_delete_keys
        guard_delete_keys(self)
        self.setWindowTitle(_tr("Plan View"))
        self.setMinimumSize(400, 300)

        # Initialize all attributes before _build_ui / _subscribe_bus so that
        # any bus callback that fires during subscription finds them defined.
        self._alignment = alignment
        self._active_section = None
        self._input_mode = None   # None | "add_points"
        self._input_target = None
        self._edit_mode = None    # AlignmentEditMode, created lazily
        self._builder = None      # AlignmentBuilder, created on first use
        self._add_preview_items = []  # temp scene items for add_points preview
        self._mode = "drawing"    # "drawing" | "edit"  (see set_mode)
        self._sel_alignment = None   # the alignment the user selected (Tab -> Edit)
        self._last_cursor = None  # last world point under the cursor
        self._pick = None         # station pick in progress (see pick_station)
        self._prepend = None      # "extend at start" bookkeeping

        self._build_ui()
        self._subscribe_bus()

        if alignment is not None:
            self._load_alignment(alignment)

    def start_add_points(self, obj):
        """Activate construction mode (line / arc figures). Called from the
        context menu and the create-alignment command."""
        from Views.AlignmentBuilder import AlignmentBuilder
        if self._builder is None:
            self._builder = AlignmentBuilder(self)
        if self._alignment is None:
            self._alignment = obj
        self.set_mode("edit")
        if self._panel.tool() not in ("line", "arc"):
            self._panel.set_tool("line")        # a drawing tool is needed
        self._input_mode = "add_points"
        self._input_target = obj
        self._view.setCursor(Qt.CrossCursor)
        self._view.setFocus(Qt.OtherFocusReason)   # Ctrl+1/2, R, Esc need focus
        self._builder.start(obj)

    # -------------------------------------------------------------------------
    #  Extending an alignment / start and direction
    # -------------------------------------------------------------------------

    def open_table_dialog(self, alignment=None):
        """The table view of an alignment (one window per alignment)."""
        alignment = alignment or self._alignment
        if alignment is None:
            return None
        from Views.AlignmentTable import AlignmentTableDialog
        if not hasattr(self, "_table_dialogs"):
            self._table_dialogs = {}
        dlg = self._table_dialogs.get(alignment.Name)
        try:
            if dlg is not None and dlg.isVisible():
                dlg.raise_()
                dlg.activateWindow()
                return dlg
        except RuntimeError:
            pass
        dlg = AlignmentTableDialog(alignment, plan_view=self, parent=self)
        dlg.setAttribute(Qt.WA_DeleteOnClose)
        self._table_dialogs[alignment.Name] = dlg
        dlg.show()
        return dlg

    def open_style_dialog(self, alignment=None):
        alignment = alignment or self._alignment
        if alignment is None:
            return
        from Views.StyleDialog import StyleDialog
        self._style_dialog = StyleDialog(alignment, parent=self)
        self._style_dialog.show()

    def _on_panel_action(self, action):
        obj = self._alignment
        if obj is None:
            return
        if action == "style_dialog":
            self.open_style_dialog(obj)
            return
        if action == "table":
            self.open_table_dialog(obj)
            return
        from InfraAlignment.DerivedAlignment import is_derived
        if is_derived(obj):
            self._status.setText(_tr("'%s' follows its parent - detach it first") % obj.Label)
            return
        if action == "clear":
            ans = QtWidgets.QMessageBox.question(
                self, _tr("Delete geometry"),
                _tr("Delete the whole geometry of '%s' and draw it again?") % obj.Label,
                QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
                QtWidgets.QMessageBox.No)
            if ans == QtWidgets.QMessageBox.Yes:
                self.clear_alignment(obj)
        elif action == "start_dialog":
            from Views.AlignmentTools import StartDialog
            self._tool_dialog = StartDialog(obj, plan_view=self, parent=self)
            self._tool_dialog.show()

    def update_extend_preview(self, wx, wy):
        """Edit mode with a drawing tool and nothing under way: show what the
        next click will do - the end it joins (ring), the figure (dashed) and
        a hint in the status line."""
        self._clear_add_preview()
        tool = self.current_tool()
        obj = self._alignment
        em = self._edit_mode
        if (self._mode != "edit" or tool not in ("line", "arc") or obj is None
                or self._input_mode is not None or self._pick is not None):
            return
        from InfraAlignment.DerivedAlignment import is_derived
        if is_derived(obj):
            return
        if em is not None and em.is_active():
            if em._state != "idle":
                return
            if (em._find_handle(wx, wy) is not None
                    or em._find_segment(wx, wy) is not None
                    or em._find_arc_handle(wx, wy) is not None):
                self._status.setText(_tr("Click: select (click again to drag)"))
                return
        from InfraAlignment import AlignmentConstruction as C
        green = QColor(30, 160, 60, 230)
        pen = QPen(green, 2.0)
        pen.setCosmetic(True)
        pen.setStyle(Qt.DashLine)
        pts = [(p.x, p.y, p.z) for p in obj.Points]

        def add_line(a, b):
            item = self._scene.addLine(a[0], -a[1], b[0], -b[1], pen)
            item.setZValue(60)
            self._add_preview_items.append(item)

        def ring(p, radius_px=7.0):
            r = radius_px / max(abs(self._view.transform().m11()), 1e-9)
            ringp = QPen(green, 2.0)
            ringp.setCosmetic(True)
            item = self._scene.addEllipse(p[0] - r, -p[1] - r, 2 * r, 2 * r, ringp)
            item.setZValue(61)
            self._add_preview_items.append(item)

        if len(pts) == 0:
            ring((wx, wy))
            self._status.setText(_tr("Click: the first point of the alignment"))
            return
        if len(pts) == 1:
            p0, t, where = pts[0][:2], None, _tr("the point")
        else:
            d0 = (pts[0][0] - wx) ** 2 + (pts[0][1] - wy) ** 2
            d1 = (pts[-1][0] - wx) ** 2 + (pts[-1][1] - wy) ** 2
            if d0 < d1:
                p0, where = pts[0][:2], "START"
                t = C.last_segment_direction(list(reversed(pts)))
            else:
                p0, where = pts[-1][:2], "END"
                t = C.last_segment_direction(pts)
        ring(p0)
        shown = False
        if tool == "arc" and t is not None:
            info = C.tangent_arc(p0, t, (wx, wy))
            if isinstance(info, dict):
                poly = C.arc_polyline(info)
                for k in range(len(poly) - 1):
                    add_line(poly[k], poly[k + 1])
                shown = True
        if not shown:
            add_line(p0, (wx, wy))
        self._status.setText(_tr("Click: build from the %s of the alignment "
                             "(%s)") % (where, "arc" if tool == "arc" else "line"))

    def auto_extend(self, wx, wy):
        """A click with a drawing tool in Edit mode: the figure joins the end
        of the alignment NEAREST to the click - its start (the data is turned
        around while drawing, stations before the old start are negative) or
        its end. On an empty alignment the click is the first point."""
        obj = self._alignment
        if obj is None:
            return False
        from InfraAlignment.DerivedAlignment import is_derived
        if is_derived(obj):
            self._status.setText(_tr("'%s' follows its parent - detach it first") % obj.Label)
            return True
        pts = list(obj.Points)
        if len(pts) >= 2:
            d0 = (pts[0].x - wx) ** 2 + (pts[0].y - wy) ** 2
            d1 = (pts[-1].x - wx) ** 2 + (pts[-1].y - wy) ** 2
            if d0 < d1:
                self.start_extend_at_start(obj)
            else:
                self.start_add_points(obj)
        else:
            self.start_add_points(obj)
        if self._builder is not None and self._input_mode == "add_points":
            self._builder.handle_click(wx, wy)
        return True

    def restart_drawing(self, obj):
        """The alignment was emptied in Edit mode: go straight to drawing it
        again with the Line tool."""
        self._panel.set_tool("line")
        self.start_add_points(obj)

    def clear_alignment(self, obj):
        """Delete the whole geometry of `obj` and start drawing it again."""
        from InfraAlignment import AlignmentGaps as AG
        if self._input_mode == "add_points":
            self._stop_add_points()
        AG.clear(obj)
        from Views.ViewSyncBus import get_bus
        get_bus().notify_alignment_changed(obj)
        self.restart_drawing(obj)
        self._status.setText(_tr("Geometry deleted - draw the alignment again "
                             "(click to place points)."))

    def start_extend_at_start(self, obj):
        """Build BEFORE the first point. The alignment is reversed for the
        time of the construction (the builder always appends at the end) and
        turned back when it finishes; see _stop_add_points."""
        if len(obj.Points) < 2:
            self.start_add_points(obj)
            return
        from InfraAlignment import AlignmentTransform as T
        self._prepend = {"obj": obj, "length": float(obj.TotalLength),
                         "start": float(obj.StartStation)}
        T.reverse_data(obj)
        self.start_add_points(obj)
        self._status.setText(_tr("Extending at the START: click new points "
                             "(Esc Esc / RMB = finish)"))

    def _finish_prepend(self):
        info, self._prepend = self._prepend, None
        if info is None:
            return
        from InfraAlignment import AlignmentTransform as T
        obj = info["obj"]
        T.reverse_data(obj)
        added = T.extend_start_finish(obj, info["length"], info["start"])
        from Views.ViewSyncBus import get_bus
        get_bus().notify_alignment_changed(obj)
        self._status.setText(_tr("Extended at start by %.3f m; new start station "
                             "%.3f") % (added, float(obj.StartStation)))

    def _stop_add_points(self):
        if self._builder is not None:
            self._builder.stop()
        self._clear_add_preview()
        self._input_mode = None
        self._input_target = None
        self._view.setCursor(Qt.ArrowCursor)
        self._status.setText("")
        self._finish_prepend()

    # -------------------------------------------------------------------------
    #  Picking a station on an alignment (used by the offset / detach dialogs)
    # -------------------------------------------------------------------------

    def pick_station(self, alignment, callback, prompt=_tr("Pick a station")):
        """Next click on the plan is projected onto `alignment`; callback gets
        the ABSOLUTE station (includes StartStation). RMB / Esc cancels
        (callback(None))."""
        self._cancel_pick()
        self._pick = {"alignment": alignment, "callback": callback}
        self._view.setCursor(Qt.CrossCursor)
        self._view.setFocus(Qt.OtherFocusReason)
        self._status.setText(_tr("  %s: click on the alignment  |  Esc = cancel") % prompt)

    def _end_place(self, count):
        self._pick = None
        self._view.setCursor(Qt.ArrowCursor)
        try:
            self._clear_add_preview()
        except AttributeError:
            pass
        self._status.setText(_tr("  %d block(s) inserted") % count)

    def start_place_block(self, blk, alignment, doc=None, source=None, copy=False):
        """Insert block instances: the cursor carries the object (see
        Views/BlockPlacement). Esc Esc / RMB ends."""
        from Views.BlockPlacement import PlacementSession
        self._cancel_pick()
        session = PlacementSession("plan", blk, alignment, self._view,
                                   doc or App.ActiveDocument,
                                   finished=self._end_place, source=source, copy=copy)
        self._pick = {"alignment": alignment, "callback": lambda v: None, "session": session}
        self._view.setCursor(Qt.CrossCursor)
        self._view.setFocus(Qt.OtherFocusReason)
        self._status.setText(_tr("  Insert block: click = insert, type = exact values, Esc = cancel"))
        return session

    def _cancel_pick(self, notify=True):
        pick, self._pick = self._pick, None
        if pick is not None and pick.get("session") is not None:
            pick["session"].finish()
        self._clear_add_preview()
        if pick is not None:
            self._view.setCursor(Qt.ArrowCursor)
            if notify:
                pick["callback"](None)

    def pick_point(self, callback, prompt=_tr("Pick a point")):
        """Next click gives callback((x, y)) in world coordinates; RMB / Esc
        gives callback(None)."""
        self.pick_station(None, callback, prompt)
        self._status.setText(_tr("  %s: click on the plan  |  Esc = cancel") % prompt)

    def _pick_station_at(self, wx, wy):
        from CoordinateManager.CoordinateManager import CoordinateManager
        cm = CoordinateManager(self._pick["alignment"])
        s, n, z = cm.world_to_station(App.Vector(wx, wy, 0))
        s = max(0.0, min(s, cm.total_length()))
        return cm, s

    def _pick_move(self, wx, wy):
        """Preview: a cross mark at the station under the cursor."""
        self._clear_add_preview()
        sess = self._pick.get("session")
        if sess is not None:
            self._place_move(sess, wx, wy)
            return
        if self._pick["alignment"] is None:
            return
        try:
            cm, s = self._pick_station_at(wx, wy)
            pt = cm.point_on_axis(s)
            nrm = cm.normal_at_station(s)
        except Exception:
            return
        pen = QPen(QColor(220, 0, 0), 2.0)
        pen.setCosmetic(True)
        half = 6.0 / max(abs(self._view.transform().m11()), 1e-9)
        item = self._scene.addLine(pt.x - nrm.x * half, -(pt.y - nrm.y * half),
                                   pt.x + nrm.x * half, -(pt.y + nrm.y * half), pen)
        item.setZValue(70)
        self._add_preview_items.append(item)
        self._status.setText(_tr("  %s   (s = %.3f)") % (
            cm.station_label(s), s + cm.start_station()))

    def _place_move(self, sess, wx, wy):
        wpos = self._view.mapFromScene(QtCore.QPointF(wx, -wy))
        foot_pos = None
        if sess.cm is not None:
            try:
                fs, _fn = INS_foot(sess, wx, wy)
                fp = sess.cm.point_on_axis(fs)
                foot_pos = self._view.mapFromScene(QtCore.QPointF(fp.x, -fp.y))
            except Exception:
                foot_pos = None
        sess.move(wpos, x=wx, y=wy, foot=foot_pos)
        if sess.cm is None:
            return
        try:
            ls, n = INS_foot(sess, wx, wy)
            pt = sess.cm.point_on_axis(ls)
        except Exception:
            return
        pen = QPen(QColor(220, 0, 0), 1.5)
        pen.setCosmetic(True)
        pen.setStyle(Qt.DashLine)
        shown = sess.world if sess.detached else (wx, wy)
        for item in (self._scene.addLine(pt.x, -pt.y, shown[0], -shown[1], pen),):
            item.setZValue(70)
            self._add_preview_items.append(item)
        mark = self._scene.addEllipse(shown[0] - 0.5, -shown[1] - 0.5, 1.0, 1.0, pen)
        mark.setFlag(QtWidgets.QGraphicsItem.ItemIgnoresTransformations)
        self._add_preview_items.append(mark)

    def _pick_click(self, wx, wy):
        pick = self._pick
        if pick.get("session") is not None:
            pick["session"].on_click()
            return
        if pick["alignment"] is None:
            self._pick = None
            self._view.setCursor(Qt.ArrowCursor)
            pick["callback"]((wx, wy))
            return
        try:
            cm, s = self._pick_station_at(wx, wy)
            value = s + cm.start_station()
        except Exception:
            return
        self._pick = None
        self._clear_add_preview()
        self._view.setCursor(Qt.ArrowCursor)
        pick["callback"](value)

    # -------------------------------------------------------------------------
    #  Right-click menu on an alignment (Drawing mode)
    # -------------------------------------------------------------------------

    def show_alignment_menu(self, alignment, global_pos):
        from InfraAlignment.DerivedAlignment import is_derived
        menu = QtWidgets.QMenu(self)
        menu.addAction(_tr("Edit alignment")).triggered.connect(
            lambda: self.edit_alignment(alignment))
        menu.addAction(_tr("Create offset alignment...")).triggered.connect(
            lambda: self.open_offset_dialog(alignment))
        menu.addAction(_tr("Table view...")).triggered.connect(
            lambda: self.open_table_dialog(alignment))
        menu.addAction(_tr("Display settings...")).triggered.connect(
            lambda: self.open_style_dialog(alignment))
        if is_derived(alignment):
            menu.addAction(_tr("Detach from parent...")).triggered.connect(
                lambda: self.open_detach_dialog(alignment))
        menu.exec_(global_pos)

    def open_offset_dialog(self, alignment):
        from Views.AlignmentTools import OffsetDialog
        self._tool_dialog = OffsetDialog(alignment, plan_view=self, parent=self)
        self._tool_dialog.show()

    def open_detach_dialog(self, alignment):
        from Views.AlignmentTools import DetachDialog
        self._tool_dialog = DetachDialog(alignment, plan_view=self, parent=self)
        self._tool_dialog.show()

    def _clear_add_preview(self):
        for item in self._add_preview_items:
            try:
                if item.scene() is not None:
                    self._scene.removeItem(item)
            except RuntimeError:
                pass
        self._add_preview_items = []

    # -------------------------------------------------------------------------
    #  UI construction
    # -------------------------------------------------------------------------

    def _build_ui(self):
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # -- Mode bar (Drawing / Edit alignment) + coordinate system ----------
        layout.addWidget(self._build_mode_bar())

        # -- Toolbar ----------------------------------------------------------
        toolbar = self._build_toolbar()
        layout.addWidget(toolbar)

        # -- Graphics view ----------------------------------------------------
        self._scene = PlanScene(self)
        self._view  = PlanGraphicsView(self._scene, self)
        self._view.coord_changed.connect(self._on_cursor_moved)
        from Views.CoordSystems import install_tab_cycle
        install_tab_cycle(self, self._view)   # Tab = next coordinate system
        from Views.SectionMarks import SectionInteraction
        self._sec_io = SectionInteraction(self)
        from Views.ViewScale import ScaleOverlay
        self._scale = ScaleOverlay(self._view, "plan")     # "Scale 1:N", lower left
        from Views.Annotative import AnnotativeManager
        self._annot = AnnotativeManager(self._scene, self._scale, self)
        self._scale_default_done = False

        # Left tool panel (always visible) + graphics view side by side.
        # NOTE: PlanGraphicsView finds its PlanView through self.parent(),
        # so the view keeps PlanView as its parent; the row below is only a
        # layout, it does not re-parent the widgets away from PlanView.
        from Views.PlanToolPanel import PlanToolPanel
        self._panel = PlanToolPanel(self)
        self._panel.tool_changed.connect(self._on_tool_changed)
        self._panel.action_requested.connect(self._on_panel_action)
        row = QtWidgets.QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        row.addWidget(self._panel)
        row.addWidget(self._view, 1)
        layout.addLayout(row, 1)

        # -- Status bar -------------------------------------------------------
        self._status = QtWidgets.QLabel(_tr("  X: --  Y: --  |  PK: --  n: --"))
        self._status.setFixedHeight(22)
        self._status.setStyleSheet(
            "background: #f0f0f0; color: #444; "
            "font-size: 11px; padding: 0 8px; "
            "border-top: 1px solid #ddd;"
        )
        layout.addWidget(self._status)

    def _build_toolbar(self):
        tb = QtWidgets.QToolBar()
        tb.setIconSize(QtCore.QSize(16, 16))
        tb.setMovable(False)
        tb.setStyleSheet("QToolBar { border-bottom: 1px solid #ddd; }")

        # Fit all
        act_fit = QtWidgets.QAction(_tr("Fit All"), self)
        act_fit.setToolTip(_tr("Fit all objects in view (F)"))
        act_fit.setShortcut("F")
        act_fit.triggered.connect(self._fit_all)
        tb.addAction(act_fit)

        tb.addSeparator()

        # Zoom in / out
        act_zi = QtWidgets.QAction(_tr("Zoom +"), self)
        act_zi.triggered.connect(lambda: self._scale.wheel_zoom(self._view, 1.25))
        tb.addAction(act_zi)

        act_zo = QtWidgets.QAction(_tr("Zoom -"), self)
        act_zo.triggered.connect(lambda: self._scale.wheel_zoom(self._view, 0.8))
        tb.addAction(act_zo)

        tb.addSeparator()

        # Grid toggle
        self._act_grid = QtWidgets.QAction(_tr("Grid"), self)
        self._act_grid.setCheckable(True)
        self._act_grid.setChecked(True)
        self._act_grid.toggled.connect(self._toggle_grid)
        tb.addAction(self._act_grid)

        # Stations toggle
        self._act_stations = QtWidgets.QAction(_tr("Stations"), self)
        self._act_stations.setCheckable(True)
        self._act_stations.setChecked(True)
        self._act_stations.toggled.connect(self._toggle_stations)
        tb.addAction(self._act_stations)

        self._act_section = QtWidgets.QAction(_tr("Section"), self)
        self._act_section.setCheckable(True)
        self._act_section.setToolTip(
            _tr("Create cross sections: click on the plan, the section is made at "
            "the nearest station of the alignment. Drag a section mark to move "
            "it, right click it for its settings. Esc / right click = off"))
        self._act_section.toggled.connect(lambda on: self._sec_io.set_tool(on))
        tb.addAction(self._act_section)

        self._act_tangents = QtWidgets.QAction(_tr("Tangents"), self)
        self._act_tangents.setCheckable(True)
        self._act_tangents.setChecked(True)
        self._act_tangents.setToolTip(
            _tr("Show the straights continued to the vertices of the curves "
            "(dashed, translucent, construction layer - not printed)"))
        self._act_tangents.toggled.connect(self._toggle_tangents)
        tb.addAction(self._act_tangents)

        tb.addSeparator()

        act_range = QtWidgets.QAction(_tr("View range..."), self)
        act_range.setToolTip(
            _tr("Model objects on the plan: show / hide, elevation of the cut plane, "
            "depth of projection below it, what to show above it"))
        act_range.triggered.connect(self.open_view_range_dialog)
        tb.addAction(act_range)

        return tb

    def _build_mode_bar(self):
        """Top strip: mode tabs, the current-mode caption, CS selector."""
        from Views.CoordSystems import CoordSystemSelector
        bar = QtWidgets.QWidget()
        bar.setObjectName("planModeBar")
        bar.setStyleSheet("QWidget#planModeBar { background: #ececec; "
                          "border-bottom: 1px solid #ccc; }")
        row = QtWidgets.QHBoxLayout(bar)
        row.setContentsMargins(4, 2, 6, 0)
        row.setSpacing(8)

        self._tabs = QtWidgets.QTabBar()
        self._tabs.setDrawBase(False)
        self._tabs.addTab(_tr("Drawing"))
        self._tabs.addTab(_tr("Edit alignment"))
        self._tabs.setToolTip(
            _tr("Drawing: the alignment is one more coordinate system.\n"
            "Edit alignment: construct and edit the active alignment."))
        self._tabs.currentChanged.connect(self._on_tab_changed)
        row.addWidget(self._tabs)

        self._lbl_mode = QtWidgets.QLabel("")
        self._lbl_mode.setStyleSheet("color: #333; font-size: 11px; "
                                     "font-weight: bold;")
        row.addWidget(self._lbl_mode, 1)

        row.addWidget(QtWidgets.QLabel(_tr("CS:")))
        self._cs_selector = CoordSystemSelector(self)
        row.addWidget(self._cs_selector)
        self._update_mode_ui()
        return bar

    def _on_tab_changed(self, index):
        self.set_mode("edit" if index == 1 else "drawing")

    # -------------------------------------------------------------------------
    #  Mode: drawing / edit alignment
    # -------------------------------------------------------------------------

    def mode(self):
        """'drawing' (alignment = extra coordinate system) or 'edit'."""
        return self._mode

    def _gap_guard(self):
        """True when it is fine to leave the alignment being edited. An
        alignment with gaps (deleted figures) must be joined or is split."""
        a = self._alignment
        if a is None:
            return True
        from InfraAlignment import AlignmentGaps as AG
        if not AG.gaps(a):
            return True
        n = AG.part_count(a)
        if n <= 1:
            return True
        if not self._ask_split(a, n):
            return False
        created = AG.split_at_gaps(a)
        from Views.ViewSyncBus import get_bus, ViewEvent
        bus = get_bus()
        for new in created:
            bus.publish(ViewEvent("object_added", source=None, object=new))
        bus.notify_alignment_changed(a)
        self._status.setText(_tr("Split into %d alignments.") % (len(created) + 1))
        return True

    def _ask_split(self, a, n):
        """Ask whether to split an alignment left in n parts (True = split)."""
        box = QtWidgets.QMessageBox(self)
        box.setIcon(QtWidgets.QMessageBox.Warning)
        box.setWindowTitle(_tr("Alignment in parts"))
        box.setText(_tr("Alignment '%s' was left in %d parts (a figure was "
                    "deleted).") % (a.Label, n))
        box.setInformativeText(
            _tr("If you leave now it will be split into %d alignments, each "
            "with its own stationing. To keep one alignment, go back and "
            "join the parts (right-click the dashed gap).") % n)
        split = box.addButton(_tr("Split into %d alignments") % n,
                              QtWidgets.QMessageBox.AcceptRole)
        keep = box.addButton(_tr("Keep editing"), QtWidgets.QMessageBox.RejectRole)
        box.setDefaultButton(keep)
        box.exec_()
        return box.clickedButton() is split

    def show_gap_menu(self, alignment, gap_index, global_pos):
        menu = QtWidgets.QMenu(self)
        act = menu.addAction(_tr("Close gap with a line"))
        if menu.exec_(global_pos) is act:
            from InfraAlignment import AlignmentGaps as AG
            AG.close_gap(alignment, gap_index)
            from Views.ViewSyncBus import get_bus
            get_bus().notify_alignment_changed(alignment)

    def set_mode(self, mode):
        """Switch between Drawing and Edit-alignment mode.

        Edit needs an active alignment. Leaving edit mode ends construction,
        hides the PI / radius / clothoid handles and the tool panel."""
        if mode == "edit" and self._alignment is None:
            mode = "drawing"
        if mode == "drawing" and self._mode == "edit":
            if self._input_mode == "add_points":
                self._stop_add_points()
            if not self._gap_guard():
                self._update_mode_ui()      # stay in Edit mode
                return
        if mode == "drawing" and self._input_mode == "add_points":
            self._stop_add_points()
        self._mode = mode
        if mode == "edit":
            self._sel_alignment = self._alignment      # editing implies a selection
        em = self._ensure_edit_mode()
        em.before_rebuild()
        self._scene.set_vertices_visible(mode == "edit")
        self._scene.full_rebuild(self._alignment)
        em.enabled = (mode == "edit")
        if em.enabled and self._alignment is not None and len(self._alignment.Points) >= 1:
            em.set_alignment(self._alignment)
        else:
            em.deactivate()
        self._update_mode_ui()

    def activate_alignment(self, alignment):
        """Make `alignment` the active one (click on it in the plan). Unlike
        a bus 'active_alignment' it does not refit the view."""
        if alignment is None or self._alignment is alignment:
            return
        if self._mode == "edit" and not self._gap_guard():
            return
        self._alignment = alignment
        em = self._ensure_edit_mode()
        em.before_rebuild()
        self._panel.set_alignment(alignment)
        self._scene.full_rebuild(alignment)
        if self._mode == "edit" and len(alignment.Points) >= 1:
            em.set_alignment(alignment)
        else:
            em.deactivate()
        self._update_mode_ui()
        from Views.ViewSyncBus import get_bus
        get_bus().set_active_alignment(alignment, source=self)
        try:
            Gui.Selection.clearSelection()
            Gui.Selection.addSelection(alignment)
        except Exception:
            pass

    def edit_alignment(self, alignment):
        """Make `alignment` the active one and enter edit mode (context menu)."""
        self._load_alignment(alignment)
        self.set_mode("edit")

    def _update_mode_ui(self):
        edit = (self._mode == "edit")
        self._tabs.blockSignals(True)
        self._tabs.setCurrentIndex(1 if edit else 0)
        self._tabs.setTabEnabled(1, self._alignment is not None)
        self._tabs.blockSignals(False)
        name = self._alignment.Label if self._alignment is not None else "-"
        if edit:
            self._lbl_mode.setText(_tr("Mode: EDIT  -  alignment '%s'") % name)
        else:
            self._lbl_mode.setText(_tr("Mode: DRAWING  -  alignment '%s' is a "
                                   "coordinate system") % name)
        panel = getattr(self, "_panel", None)   # not built yet on first call
        if panel is not None:
            panel.setVisible(edit)

    def _ensure_edit_mode(self):
        if self._edit_mode is None:
            from Views.AlignmentEditMode import AlignmentEditMode
            self._edit_mode = AlignmentEditMode(self._scene, self._view, self)
            self._edit_mode.enabled = (self._mode == "edit")
        return self._edit_mode

    # -------------------------------------------------------------------------
    #  Bus subscription
    # -------------------------------------------------------------------------

    def _subscribe_bus(self):
        from Views.ViewSyncBus import get_bus
        bus = get_bus()
        bus.subscribe("active_alignment",  self._on_active_alignment,  self)
        bus.subscribe("alignment_changed", self._on_alignment_changed, self)
        bus.subscribe("section_changed",   self._on_section_changed,   self)
        bus.subscribe("selection_changed", self._on_selection_changed, self)
        bus.subscribe("object_added",      self._on_object_added,      self)
        bus.subscribe("object_removed",    self._on_object_removed,    self)
        bus.subscribe("section_preview",   self._on_section_preview,   self)
        bus.subscribe("view_reset",        self._on_view_reset,        self)
        bus.subscribe("cs_changed",        self._on_cs_changed,        self)
        bus.subscribe("model_changed",     self._on_model_changed,     self)
        try:
            from InfraGeology import GeologyFeature as _GF
            _GF.add_listener(self._geo_changed)
        except Exception:
            pass

    def _on_model_changed(self, event):
        """A shape or its visibility changed: redraw the model layer, once."""
        t = getattr(self, "_model_timer", None)
        if t is None:
            t = self._model_timer = QtCore.QTimer(self)
            t.setSingleShot(True)
            t.setInterval(300)
            t.timeout.connect(self._redraw_model)
        t.start()

    def _redraw_model(self):
        self._scene.redraw_model()
        self._annot.convert_now()
        self._annot.refresh()

    def open_view_range_dialog(self):
        from Views.PlanModel import ViewRangeDialog
        dlg = getattr(self, "_range_dialog", None)
        if dlg is None:
            dlg = self._range_dialog = ViewRangeDialog(self)
        dlg.load()
        dlg.show()
        dlg.raise_()
        return dlg

    def _geo_changed(self, model):
        """A geology model changed (boreholes edited, section made): redraw."""
        try:
            QtCore.QTimer.singleShot(0, self._geo_redraw)
        except RuntimeError:
            self._geo_unlisten()

    def _geo_redraw(self):
        try:
            class _Ev:
                data = {"alignment": self._alignment}
            if self._alignment is not None:
                self._on_alignment_changed(_Ev())
            else:
                self._scene.full_rebuild(None)
        except RuntimeError:
            self._geo_unlisten()

    def _geo_unlisten(self):
        try:
            from InfraGeology import GeologyFeature as _GF
            _GF.remove_listener(self._geo_changed)
        except Exception:
            pass

    def closeEvent(self, event):
        self._geo_unlisten()
        if self._mode == "edit" and not self._gap_guard():
            event.ignore()
            return
        if self._edit_mode is not None:
            self._edit_mode.deactivate()
            self._edit_mode = None
        from Views.ViewSyncBus import get_bus
        get_bus().unsubscribe_all(self)
        super().closeEvent(event)

    # -------------------------------------------------------------------------
    #  Bus event handlers
    # -------------------------------------------------------------------------

    def _on_active_alignment(self, event):
        alignment = event.data.get("alignment")
        if alignment is not None:
            self._load_alignment(alignment)

    def _on_alignment_changed(self, event):
        alignment = event.data.get("alignment")
        # Any alignment change redraws the whole plan (it shows all alignments);
        # the edit handles stay bound to the active alignment.
        active = self._alignment
        if active is None:
            active = alignment
            self._alignment = alignment
        # Remove handles and previews BEFORE full_rebuild clears the scene.
        if self._edit_mode is not None:
            self._edit_mode.before_rebuild()
        self._clear_add_preview()
        self._panel.set_alignment(active)
        self._scene.update_alignment(active)
        if self._edit_mode is not None:
            if active is not None and len(active.Points) >= 1:
                self._edit_mode.set_alignment(active)
            else:
                self._edit_mode.deactivate()

    def _on_cs_changed(self, event):
        if self._last_cursor is not None:
            self._on_cursor_moved(*self._last_cursor)

    def _on_section_changed(self, event):
        section = event.data.get("section")
        self._active_section = section
        if self._edit_mode is not None:
            self._edit_mode.before_rebuild()
        self._scene.highlight_section(section)
        if self._edit_mode is not None and self._alignment and len(self._alignment.Points) >= 1:
            self._edit_mode.set_alignment(self._alignment)

    def _on_selection_changed(self, event):
        objects = event.data.get("objects", [])
        self._scene.highlight_objects(objects)
        # a selection made elsewhere (model tree, another view)
        found = None
        for o in objects:
            if hasattr(o, "AlignmentType") and hasattr(o, "Elements"):
                found = o
                break
        self._sel_alignment = found
        if found is not None and found is not self._alignment and self._mode == "drawing":
            self.activate_alignment(found)

    # -------------------------------------------------------------------------
    #  Selection and Tab
    # -------------------------------------------------------------------------

    def _alignment_selected(self):
        """True when the user has an alignment selected: clicked in the plan,
        picked in the model tree, or being edited."""
        a = self._alignment
        if a is None:
            return False
        try:
            if self._sel_alignment is not None and self._sel_alignment.Name == a.Name:
                return True
            return any(o.Name == a.Name for o in Gui.Selection.getSelection())
        except Exception:
            return False

    def select_alignment(self, alignment):
        """The user clicked an alignment: select and activate it."""
        self._sel_alignment = alignment
        if alignment is not self._alignment:
            self.activate_alignment(alignment)
        else:
            try:
                Gui.Selection.clearSelection()
                Gui.Selection.addSelection(alignment)
            except Exception:
                pass
        from Views.ViewSyncBus import get_bus
        get_bus().notify_selection([alignment], source=self)

    def clear_selection(self):
        """A click on empty space in Drawing mode."""
        if self._sel_alignment is None:
            return
        self._sel_alignment = None
        try:
            Gui.Selection.clearSelection()
        except Exception:
            pass
        from Views.ViewSyncBus import get_bus
        get_bus().notify_selection([], source=self)

    def on_tab(self):
        """Tab: with an alignment selected it switches Drawing <-> Edit; with
        nothing selected it is left to the coordinate-system cycle."""
        if self._mode == "edit":
            self.set_mode("drawing")
            return True
        if self._alignment_selected():
            self.set_mode("edit")
            return True
        return False

    def _activated(self):
        """The plan became the active view: World coordinate system."""
        from Views import CoordSystems as CS
        CS.activate_view(self, CS.KEY_WORLD)

    def showEvent(self, event):
        super().showEvent(event)
        self._activated()

    def _on_object_added(self, event):
        obj = event.data.get("object")
        if obj and hasattr(obj, "AlignmentType"):
            self._scene.add_alignment_item(obj)

    def _on_object_removed(self, event):
        """A deleted cross section: redraw the marks."""
        if self._alignment is None:
            return
        try:
            self._scene.full_rebuild(self._alignment)
            if self._edit_mode is not None and len(self._alignment.Points) >= 1:
                self._edit_mode.set_alignment(self._alignment)
        except Exception:
            pass

    def _on_section_preview(self, event):
        """The Section View previews a station: a dashed mark (annotative 60 m)."""
        self._scene.set_preview(event.data.get("alignment"), event.data.get("station"))

    def bound_from_scene(self, sec, kind, sx, sy):
        """New (wl, wr, z0, z1) of a section when its plan handle `kind`
        (left / right) is dragged to the scene point; None if not on the plan."""
        if kind not in ("left", "right") or self._alignment is None:
            return None
        pt, (nx, ny), _t = self._scene._section_frame(
            self._alignment, float(sec.Station), float(sec.Angle))
        w = (sx - pt.x) * nx + (-sy - pt.y) * ny          # offset along the line, + right
        wl, wr = float(sec.WidthLeft), float(sec.WidthRight)
        if kind == "left":
            wl = max(-w, 0.25)
        else:
            wr = max(w, 0.25)
        return wl, wr, float(sec.ZMin), float(sec.ZMax)

    def preview_handle_hit(self, pos):
        """True when the widget position is on the handle of the preview mark."""
        for it in self._view.items(QtCore.QRect(pos.x() - 7, pos.y() - 7, 14, 14)):
            if it.data(5) == "preview":
                return True
        return False

    def station_at_scene(self, sx, sy):
        """LOCAL station of the active alignment nearest to the scene point."""
        if self._alignment is None:
            return None
        from CoordinateManager.CoordinateManager import CoordinateManager
        try:
            cm = CoordinateManager(self._alignment)
            s, n, z = cm.world_to_station(App.Vector(sx, -sy, 0))
            return max(0.0, min(s, cm.total_length()))
        except Exception:
            return None

    def _on_view_reset(self, event):
        if self._edit_mode is not None:
            self._edit_mode.before_rebuild()
        self._scene.full_rebuild(self._alignment)
        if self._edit_mode is not None and self._alignment and len(self._alignment.Points) >= 1:
            self._edit_mode.set_alignment(self._alignment)
        self._fit_all()

    # -------------------------------------------------------------------------
    #  Data loading
    # -------------------------------------------------------------------------

    def current_tool(self):
        """Shape tool selected in the left panel: 'line' | 'arc' | 'clothoid'."""
        return self._panel.tool()

    def _handle_tool_key(self, event):
        """Ctrl+1 Line, Ctrl+2 Arc, Ctrl+3 Clothoid, Ctrl+4 Delete: switch the
        tool on, or off when it is already active (same as the panel buttons).
        True when the key was used."""
        if self._mode != "edit" or not (event.modifiers() & Qt.ControlModifier):
            return False
        try:
            nvk = event.nativeVirtualKey()
        except Exception:
            nvk = 0
        for digit, tool in ((1, "line"), (2, "arc"), (3, "clothoid"), (4, "delete")):
            if event.key() == int(Qt.Key_0) + digit or nvk == 0x30 + digit:
                self._panel.toggle_tool(tool)
                return True
        return False

    def _on_tool_changed(self, tool):
        self._clear_add_preview()
        if self._input_mode == "add_points" and tool in ("none", "clothoid", "delete"):
            self._stop_add_points()      # not a drawing tool: the drawing ends
            if self._edit_mode is not None:
                self._edit_mode.on_tool_changed(tool)
            return

        # Switching figure while constructing keeps the last point.
        if self._input_mode == "add_points" and self._builder is not None:
            self._builder.on_tool_changed(tool)
            self._view.setFocus(Qt.OtherFocusReason)
        elif self._edit_mode is not None:
            # Editing a finished alignment: the clothoid tool turns clicks on
            # figures into picks (line, then adjacent arc).
            self._edit_mode.on_tool_changed(tool)
            self._view.setFocus(Qt.OtherFocusReason)

    def _load_alignment(self, alignment):
        if (self._alignment is not None and alignment is not self._alignment
                and self._mode == "edit" and not self._gap_guard()):
            return
        self._alignment = alignment
        self._panel.set_alignment(alignment)
        self._scene.full_rebuild(alignment)

        # Create edit mode once; set_alignment rebuilds handles after full_rebuild
        self._ensure_edit_mode()
        if alignment is None and self._mode == "edit":
            self._mode = "drawing"
        self._update_mode_ui()

        if alignment is not None and len(alignment.Points) >= 1:
            self._edit_mode.set_alignment(alignment)
        else:
            self._edit_mode.deactivate()

        QtCore.QTimer.singleShot(50, self._initial_view)

    def _initial_view(self):
        """First time: the default scale (1:1000) centred on the drawing.
        Later loads keep the user's scale and only bring the drawing into
        view when it is off screen."""
        if not self._scale_default_done:
            self._scale_default_done = True
            self._scale.apply_defaults()
            return
        rect = self._scene.itemsBoundingRect()
        if rect.isNull():
            return
        visible = self._view.mapToScene(self._view.viewport().rect()).boundingRect()
        if not visible.intersects(rect):
            self._view.centerOn(rect.center())

    # -------------------------------------------------------------------------
    #  Toolbar actions
    # -------------------------------------------------------------------------

    def _fit_all(self):
        """Fit all scene content in the view."""
        rect = self._scene.itemsBoundingRect()
        if not rect.isNull():
            margin = max(rect.width(), rect.height()) * 0.1 + 10
            rect = rect.adjusted(-margin, -margin, margin, margin)
        else:
            rect = QRectF(-100, -100, 200, 200)
        self._scale.fit_rect(rect)

    def _toggle_grid(self, checked):
        self._scene.set_grid_visible(checked)

    def _toggle_tangents(self, checked):
        self._scene.set_tangents_visible(checked)

    def _toggle_stations(self, checked):
        if self._edit_mode is not None:
            self._edit_mode.before_rebuild()
        self._scene.set_stations_visible(checked)
        if self._edit_mode is not None and self._alignment and len(self._alignment.Points) >= 1:
            self._edit_mode.set_alignment(self._alignment)

    # -------------------------------------------------------------------------
    #  Status bar
    # -------------------------------------------------------------------------

    def _on_cursor_moved(self, world_x, world_y):
        """Update status bar with world and station coordinates."""
        from Views.CoordSystems import describe_point, current_key, KEY_WORLD
        self._last_cursor = (world_x, world_y)
        pt = App.Vector(world_x, world_y, 0)
        text = "  " + describe_point(pt)
        if current_key() != KEY_WORLD:
            text += "   |   X: %.2f  Y: %.2f" % (world_x, world_y)
        if self._input_mode is None:
            self._status.setText(text)


# -------------------------------------------------------------------------
#  PlanScene - QGraphicsScene with layered drawing
# -------------------------------------------------------------------------

class PlanScene(QtWidgets.QGraphicsScene):
    """
    Graphics scene for Plan View.
    Uses item groups as layers for organised drawing.
    All coordinates stored in World XY; Qt Y is negated on drawing.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setBackgroundBrush(QBrush(COLOR_BG))

        # Fixed large scene rect so the view never resizes/jumps as points are added
        self.setSceneRect(-1e6, -1e6, 2e6, 2e6)

        # Layer groups (drawn bottom to top)
        self._layer_model     = self.createItemGroup([])
        self._layer_offset    = self.createItemGroup([])
        self._layer_alignment = self.createItemGroup([])
        self._layer_construction = self.createItemGroup([])   # tangents to the PI: not printed
        self._layer_sections  = self.createItemGroup([])
        self._layer_objects   = self.createItemGroup([])
        self._layer_labels    = self.createItemGroup([])

        self._show_grid      = True
        self._show_stations  = True
        self._show_tangents  = True
        self._show_vertices  = False   # PI dots: Edit mode only
        self._alignment      = None
        self._previews       = {}      # alignment name -> local station of the section preview
        self._preview_items  = []
        self._drag_items     = []

    # -------------------------------------------------------------------------
    #  Full rebuild
    # -------------------------------------------------------------------------

    def full_rebuild(self, alignment):
        """Clear scene and redraw everything from alignment object."""
        self._alignment = alignment
        self.clear()

        # Recreate layer groups after clear(); restore fixed scene rect
        self.setSceneRect(-1e6, -1e6, 2e6, 2e6)
        self._layer_model     = self.createItemGroup([])
        self._layer_offset    = self.createItemGroup([])
        self._layer_alignment = self.createItemGroup([])
        self._layer_construction = self.createItemGroup([])   # tangents to the PI: not printed
        self._layer_sections  = self.createItemGroup([])
        self._layer_objects   = self.createItemGroup([])
        self._layer_labels    = self.createItemGroup([])

        # One plan per document: draw EVERY alignment of the document, not
        # only the active one. The active alignment only decides what is
        # editable (handles) - it never decides what is visible.
        for obj in self._document_alignments(alignment):
            if len(obj.Points) < 2:
                continue
            self._draw_alignment(obj)
            self._draw_sections(obj)
        self._draw_geology(alignment)
        self.redraw_model()
        self._preview_items = []
        self._drag_items = []
        self._redraw_previews()

    def redraw_model(self):
        """The visible 3D model cut and projected by the view range (never fatal)."""
        try:
            from Views import PlanModel
            doc = getattr(self._alignment, "Document", None) or App.ActiveDocument
            PlanModel.draw(self, doc, self._layer_model)
        except Exception as e:
            App.Console.PrintWarning("[Plan] model layer: %s\n" % e)

    def _draw_geology(self, active):
        """Boreholes and section lines of the geology models (never fatal)."""
        try:
            from Views import GeoPlanMarks
            doc = getattr(active, "Document", None) or App.ActiveDocument
            GeoPlanMarks.draw(self, doc, self._layer_objects)
        except Exception as e:
            App.Console.PrintWarning("[Plan] geology marks: %s\n" % e)

    @staticmethod
    def _document_alignments(active):
        """Return all alignment objects of the document that owns `active`
        (or of the active document when `active` is None)."""
        doc = getattr(active, "Document", None) or App.ActiveDocument
        if doc is None:
            return []
        result = [o for o in doc.Objects if hasattr(o, "AlignmentType")]
        # Draw the active one last so it ends up on top
        if active is not None and active in result:
            result.remove(active)
            result.append(active)
        return result

    # -------------------------------------------------------------------------
    #  Drawing: alignment axis
    # -------------------------------------------------------------------------

    def _draw_alignment(self, alignment):
        points = alignment.Points
        if len(points) < 2:
            return

        from InfraAlignment.AlignmentStyle import read_style
        style   = read_style(alignment)
        is_main = alignment.AlignmentType in ("Alignment", "Route")
        r, g, b = style["LineColor"]
        color   = QColor(int(round(r * 255)), int(round(g * 255)),
                         int(round(b * 255)))

        pen_axis = QPen(color, style["LineWidth"])
        pen_axis.setCosmetic(True)   # width in pixels regardless of zoom
        pen_axis.setStyle(_QT_LINE_STYLES.get(style["LineStyle"], Qt.SolidLine))

        # Draw centerline from Elements JSON so arcs are rendered as curves.
        # Falls back to straight PI lines if Elements is absent / unparsable.
        wire_pts = self._axis_wire_points(alignment)
        if self._is_active(alignment) and len(wire_pts) >= 2:
            path = QPainterPath()
            path.moveTo(wire_pts[0][0], -wire_pts[0][1])
            for x, y in wire_pts[1:]:
                path.lineTo(x, -y)
            halo = QPen(QColor(0, 170, 255, 85), style["LineWidth"] + 8)
            halo.setCosmetic(True)
            halo.setCapStyle(Qt.RoundCap)
            halo.setJoinStyle(Qt.RoundJoin)
            item = self.addPath(path, halo)
            item.setZValue(5)
            self._layer_alignment.addToGroup(item)
        for i in range(len(wire_pts) - 1):
            x1, y1 = wire_pts[i]
            x2, y2 = wire_pts[i + 1]
            line = self.addLine(x1, -y1, x2, -y2, pen_axis)
            line.setZValue(10)
            line.setData(1, alignment.Name)   # for the right-click menu
            self._layer_alignment.addToGroup(line)

        # Draw PI vertex points
        pen_pt  = QPen(color, 1)
        pen_pt.setCosmetic(True)
        brush_pt = QBrush(color)
        r = 2.0

        if self._show_vertices:
            self._draw_gaps(alignment, color)

        for pt in (points if self._show_vertices else []):
            circle = self.addEllipse(
                pt.x - r, -pt.y - r, r * 2, r * 2,
                pen_pt, brush_pt
            )
            circle.setZValue(11)
            self._layer_alignment.addToGroup(circle)

        # Station ticks and labels (main Alignment only)
        if is_main and self._show_stations:
            self._draw_station_marks(alignment, color, style)

        if style["ShowEndMarks"]:
            self._draw_end_marks(alignment, color, style)

        self._draw_tangents(alignment, color)

    def _draw_tangents(self, alignment, color):
        """The straights continued to the vertex (PI) of every curve: from the
        start of the curve to the PI and from the PI to its end. Dashed and
        translucent, in the construction layer (data(3) = "noprint": it is
        scaffolding, never part of a print or an export)."""
        try:
            from InfraAlignment.AlignmentElements import deserialize_elements, LineElement
            elements = deserialize_elements(alignment.Elements)
            pts = alignment.Points
        except Exception:
            return
        groups = {}
        for e in elements:
            pi = getattr(e, "pi_index", None)
            if pi is not None and not isinstance(e, LineElement):
                groups.setdefault(pi, []).append(e)
        pen = QPen(QColor(color.red(), color.green(), color.blue(), 120), 1.2)
        pen.setCosmetic(True)
        pen.setStyle(Qt.DashLine)
        for pi, group in groups.items():
            if not (0 <= pi < len(pts)):
                continue
            first, last = group[0], group[-1]
            a = first.point_at(0.0)
            b = last.point_at(last.length)
            p = pts[pi]
            for (x1, y1), (x2, y2) in (((a.x, a.y), (p.x, p.y)),
                                       ((p.x, p.y), (b.x, b.y))):
                if abs(x1 - x2) < 1e-9 and abs(y1 - y2) < 1e-9:
                    continue
                line = self.addLine(x1, -y1, x2, -y2, pen)
                line.setZValue(8)
                line.setData(3, "noprint")
                self._layer_construction.addToGroup(line)

    def _draw_end_marks(self, alignment, color, style):
        """Mark the start and the end of the alignment: a tick across the axis
        and the text from the StartText / EndText templates; the look (colour,
        width, line type, font, angle ...) is the 'start' / 'end' detail."""
        from CoordinateManager.CoordinateManager import CoordinateManager
        from InfraAlignment.AlignmentStyle import format_station
        try:
            cm = CoordinateManager(alignment)
            total = cm.total_length()
            if total <= 0:
                return
            start = cm.start_station()
            for s, key, kind in ((0.0, "StartText", "start"), (total, "EndText", "end")):
                d = style["detail"][kind]
                length = d["tick_length"] if d["tick_length"] is not None else \
                    2.0 * max(style["MajorTickLength"], 4.0)
                sq = min(s, max(total - 1e-6, 0.0))
                pt = cm.point_on_axis(s)
                n = cm.normal_at_station(sq)
                self._add_tick(pt, n, length, d, color, z=13)
                text = format_station(style[key], s + start, alignment.Label)
                if text:
                    self._add_text(text, pt, n, cm.bearing_at_station(sq), d, length)
        except Exception as e:
            App.Console.PrintWarning("[PlanView] End marks error: %s" % str(e) + chr(10))

    def _draw_gaps(self, alignment, color):
        """Dashed red lines where a deleted figure left the alignment open."""
        try:
            from InfraAlignment import AlignmentGaps as AG
            links = AG.gap_links(alignment)
        except Exception:
            return
        pen = QPen(QColor(210, 40, 40), 2.0)
        pen.setCosmetic(True)
        pen.setStyle(Qt.DashLine)
        for (x1, y1), (x2, y2), idx in links:
            line = self.addLine(x1, -y1, x2, -y2, pen)
            line.setZValue(12)
            line.setData(2, "%s:%s" % (alignment.Name, idx))
            line.setToolTip(_tr("Gap - right-click to close it with a line"))
            self._layer_alignment.addToGroup(line)

    def _is_active(self, alignment):
        try:
            return (self._alignment is not None
                    and self._alignment.Name == alignment.Name)
        except Exception:
            return False

    def set_vertices_visible(self, visible):
        self._show_vertices = bool(visible)

    def _axis_wire_points(self, alignment):
        """
        Return list of (x, y) tuples tracing the alignment centerline.
        Reads Elements JSON to honour arc/clothoid geometry.
        Falls back to straight PI lines if Elements is unavailable.
        """
        elements_json = getattr(alignment, "Elements", None)
        if elements_json and elements_json not in ("[]", ""):
            try:
                from InfraAlignment.AlignmentElements import (
                    deserialize_elements, LineElement, ArcElement
                )
                elements = deserialize_elements(elements_json)
                if elements:
                    pts = []
                    for elem in elements:
                        if isinstance(elem, LineElement):
                            if not pts:
                                pts.append((elem.start_pt.x, elem.start_pt.y))
                            pts.append((elem.end_pt.x, elem.end_pt.y))
                        elif isinstance(elem, ArcElement):
                            steps = max(6, int(math.degrees(abs(elem._delta_angle))))
                            if not pts:
                                p = elem.point_at(0.0)
                                pts.append((p.x, p.y))
                            for k in range(1, steps + 1):
                                s_local = elem.length * k / steps
                                p = elem.point_at(s_local)
                                pts.append((p.x, p.y))
                        elif elem.element_type == "Clothoid":
                            samples = elem.sample()
                            if not pts:
                                pts.append((samples[0].x, samples[0].y))
                            for p in samples[1:]:
                                pts.append((p.x, p.y))
                        else:
                            if not pts:
                                p = elem.point_at(0.0)
                                pts.append((p.x, p.y))
                    if pts:
                        return pts
            except Exception as e:
                App.Console.PrintError("[PlanView] _axis_wire_points error: %s\n" % str(e))
        # Fallback: straight lines between PI points
        return [(p.x, p.y) for p in alignment.Points]

    # -- ticks and texts (look from the style, see AlignmentStyle.DETAIL_*) ----

    @staticmethod
    def _qcolor(rgb, fallback):
        if rgb is None:
            return fallback
        return QColor(int(round(rgb[0] * 255)), int(round(rgb[1] * 255)),
                      int(round(rgb[2] * 255)))

    def _add_tick(self, pt, n, length, d, default_color, z=12):
        """A tick across the axis at `pt`: length in metres, the colour, width,
        line type and side come from the detail record `d`."""
        if d["tick_side"] == "Left":
            a, b = -length, 0.0
        elif d["tick_side"] == "Right":
            a, b = 0.0, length
        else:
            a, b = -0.5 * length, 0.5 * length
        pen = QPen(self._qcolor(d["tick_color"], default_color), d["tick_width"])
        pen.setCosmetic(True)
        pen.setStyle(_QT_LINE_STYLES.get(d["tick_type"], Qt.SolidLine))
        tick = self.addLine(pt.x + n.x * a, -(pt.y + n.y * a),
                            pt.x + n.x * b, -(pt.y + n.y * b), pen)
        tick.setZValue(z)
        self._layer_sections.addToGroup(tick)
        return tick

    def _add_text(self, text, pt, n, bearing, d, tick_length):
        """A label next to the axis: font, colour, angle (against the sheet or
        the axis), offset and side come from the detail record `d`."""
        from InfraAlignment.AlignmentStyle import text_rotation
        font = QFont(d["font"])
        font.setPointSizeF(d["font_size"])
        font.setBold(d["bold"])
        font.setItalic(d["italic"])
        font.setUnderline(d["underline"])
        lbl = self.addSimpleText(text, font)
        lbl.setBrush(QBrush(self._qcolor(d["text_color"], COLOR_LABEL)))
        off = d["text_offset"]
        if off is None:
            off = 0.75 * tick_length
        sign = 1.0 if d["text_side"] == "Right" else -1.0
        lbl.setPos(pt.x + n.x * off * sign, -(pt.y + n.y * off * sign))
        lbl.setRotation(text_rotation(bearing, d["angle"], d["angle_ref"]))
        lbl.setZValue(20)
        # Scale label to be readable at any zoom
        lbl.setFlag(QtWidgets.QGraphicsItem.ItemIgnoresTransformations, True)
        self._layer_labels.addToGroup(lbl)
        return lbl

    def _draw_station_marks(self, alignment, color, style):
        """
        Draw major / intermediate tick marks and PK labels, as configured
        by the alignment style (steps, lengths, label format, and the detailed
        look of ticks and texts).
        """
        from CoordinateManager.CoordinateManager import CoordinateManager
        from InfraAlignment.AlignmentStyle import (
            station_positions, format_station
        )
        try:
            cm    = CoordinateManager(alignment)
            total = cm.total_length()
            start = cm.start_station()
            det   = style["detail"]

            marks = station_positions(
                start, total,
                style["MajorStep"], style["MinorStep"],
                show_major=bool(style["ShowMajorTicks"]),
                show_minor=bool(style["ShowMinorTicks"]),
            )

            major_count = -1
            for station, is_major in marks:
                kind = "major" if is_major else "minor"
                d = det[kind]
                pt = cm.point_on_axis(station)
                n  = cm.normal_at_station(station)
                length = d["tick_length"] if d["tick_length"] is not None else (
                    style["MajorTickLength"] if is_major
                    else style["MinorTickLength"])
                self._add_tick(pt, n, length, d, color)

                if is_major:
                    major_count += 1
                    show = style["ShowLabels"] if d["show_text"] is None else d["show_text"]
                    if major_count % d["text_every"] != 0:
                        show = False
                    fmt = style["LabelFormat"] if d["text_format"] is None else d["text_format"]
                else:
                    show = bool(d["show_text"])
                    fmt = d["text_format"] if d["text_format"] is not None else style["LabelFormat"]
                if not show:
                    continue
                text = format_station(fmt, station + start, alignment.Label)
                if text:
                    self._add_text(text, pt, n, cm.bearing_at_station(station), d, length)

        except Exception as e:
            App.Console.PrintWarning(
                "[PlanView] Station marks error: %s" % str(e) + chr(10)
            )

    # -------------------------------------------------------------------------
    #  Drawing: cross sections
    # -------------------------------------------------------------------------

    def _draw_sections(self, alignment):
        """Draw all CrossSection objects attached to this alignment."""
        doc = getattr(alignment, "Document", None) or App.ActiveDocument
        if doc is None:
            return

        for obj in doc.Objects:
            if (hasattr(obj, "Proxy") and
                    getattr(obj.Proxy, "PROXY_TYPE", "") == "CrossSectionFeature" and
                    obj.ParentAlignment is not None and
                    obj.ParentAlignment.Name == alignment.Name):
                self._draw_section_marker(obj, active=False, alignment=alignment)

    def _section_frame(self, alignment, station, angle_deg):
        """(point on the axis, unit vector across the road (to the right),
        unit vector ahead) in world XY, both turned by the skew angle."""
        from CoordinateManager.CoordinateManager import CoordinateManager
        cm = CoordinateManager(alignment)
        pt = cm.point_on_axis(station)
        n = cm.normal_at_station(station)
        t = cm.tangent_at_station(station)
        rad = math.radians(angle_deg)
        c, s_ = math.cos(rad), math.sin(rad)
        nx, ny = n.x * c - n.y * s_, n.x * s_ + n.y * c
        tl = math.hypot(t.x, t.y) or 1.0
        tx, ty = t.x / tl, t.y / tl
        tx, ty = tx * c - ty * s_, tx * s_ + ty * c
        return pt, (nx, ny), (tx, ty)

    def _draw_section_marker(self, section_obj, active=False, alignment=None,
                             station=None, temp=False, bounds=None):
        """The mark of a DEFINED cross section on the plan: a line across the
        road in the section's own style (colour, width, type), head symbols and
        a label. `station` (local) overrides the section's station while it is
        dragged. Returns the items."""
        from CrossSection import SectionStyle as SS
        from Views import SectionMarks as SM
        items = []
        try:
            if alignment is None:
                alignment = section_obj.ParentAlignment or self._alignment
            style = SS.read_style(section_obj)
            if not style["ShowOnPlan"] and not temp:
                return items
            st = float(section_obj.Station) if station is None else float(station)
            pt, (nx, ny), (tx, ty) = self._section_frame(alignment, st, float(section_obj.Angle))
            wl, wr = float(section_obj.WidthLeft), float(section_obj.WidthRight)
            if bounds is not None:
                wl, wr = bounds[0], bounds[1]
                style = dict(style, PlanExtent="Bounds")
            left, right = SS.plan_extent(style, wl, wr)
            x1, y1 = pt.x - nx * left, pt.y - ny * left
            x2, y2 = pt.x + nx * right, pt.y + ny * right

            line = self.addLine(x1, -y1, x2, -y2, SM.style_pen(style, active))
            line.setZValue(15)
            line.setData(0, section_obj.Name)       # click detection
            self._layer_sections.addToGroup(line)
            items.append(line)
            for (hx, hy) in ((x1, y1), (x2, y2)):
                h = SM.head_item(self, self._layer_sections, style, hx, -hy, tx, -ty)
                if h is not None:
                    h.setData(0, section_obj.Name)
                    items.append(h)
            from InfraAlignment.AlignmentStyle import format_station
            text = SS.label_text(style, section_obj.Label,
                                 st + float(getattr(alignment, "StartStation", 0.0)))
            lbl = SM.label_item(self, self._layer_labels, text, style, x2, -y2)
            if lbl is not None:
                items.append(lbl)
            if active:      # the active section: handles at both ends set its width
                items.append(SM.bound_handle(self, self._layer_sections, section_obj.Name, "left", x1, -y1))
                items.append(SM.bound_handle(self, self._layer_sections, section_obj.Name, "right", x2, -y2))
        except Exception as e:
            App.Console.PrintWarning("[PlanView] Section marker error: %s\n" % str(e))
        return items

    # -- the preview mark (analysis only: nothing can be created in it) ------
    def set_preview(self, alignment, station):
        """The Section View shows a preview at a LOCAL station (None = hide)."""
        if alignment is None:
            return
        if station is None:
            self._previews.pop(alignment.Name, None)
        else:
            self._previews[alignment.Name] = float(station)
        self._redraw_previews()

    def _redraw_previews(self):
        for it in self._preview_items:
            try:
                if it.scene() is self:
                    self.removeItem(it)
            except RuntimeError:
                pass
        self._preview_items = []
        doc = App.ActiveDocument
        if doc is None:
            return
        from Views import SectionMarks as SM
        for name, station in self._previews.items():
            al = doc.getObject(name)
            if al is None or len(getattr(al, "Points", [])) < 2:
                continue
            try:
                pt, (nx, ny), _t = self._section_frame(al, station, 0.0)
                h = SM.PREVIEW_PLAN_LENGTH / 2.0     # 60 m
                it = SM.dash_line(self, pt.x - nx * h, -(pt.y - ny * h), pt.x + nx * h, -(pt.y + ny * h))
                it.setZValue(30)
                self._preview_items.append(it)
                # the handle: drag it along the alignment to move the preview
                hd = SM.preview_handle(self, pt.x, -pt.y)
                self._preview_items.append(hd)
            except Exception:
                continue

    # -- dragging a section ---------------------------------------------------
    def draw_drag_mark(self, section_obj, station, bounds=None):
        self.clear_drag_mark()
        self._drag_items = self._draw_section_marker(section_obj, active=True,
                                                     station=station, temp=True, bounds=bounds)

    def clear_drag_mark(self):
        for it in getattr(self, "_drag_items", []):
            try:
                if it.scene() is self:
                    self.removeItem(it)
            except RuntimeError:
                pass
        self._drag_items = []

    # -------------------------------------------------------------------------
    #  Drawing: infinite grid (painted in drawBackground, no scene items)
    # -------------------------------------------------------------------------

    def drawBackground(self, painter, rect):
        super().drawBackground(painter, rect)
        if not self._show_grid:
            return

        pen_minor = QPen(COLOR_GRID)
        pen_minor.setWidth(0)   # cosmetic 1px
        pen_major = QPen(COLOR_GRID_MAJOR)
        pen_major.setWidth(0)

        painter.save()

        # Snap to grid step boundaries
        x = _round_to(rect.left(), GRID_MINOR_STEP)
        while x <= rect.right():
            pen = pen_major if (int(round(x)) % GRID_MAJOR_STEP == 0) else pen_minor
            painter.setPen(pen)
            painter.drawLine(QPointF(x, rect.top()), QPointF(x, rect.bottom()))
            x += GRID_MINOR_STEP

        y = _round_to(rect.top(), GRID_MINOR_STEP)
        while y <= rect.bottom():
            pen = pen_major if (int(round(y)) % GRID_MAJOR_STEP == 0) else pen_minor
            painter.setPen(pen)
            painter.drawLine(QPointF(rect.left(), y), QPointF(rect.right(), y))
            y += GRID_MINOR_STEP

        painter.restore()

    # -------------------------------------------------------------------------
    #  Incremental updates (called from bus events)
    # -------------------------------------------------------------------------

    def update_alignment(self, alignment):
        """Rebuild only the alignment layer (points changed)."""
        self.full_rebuild(alignment)

    def highlight_section(self, section_obj):
        """Highlight the active section marker."""
        self.full_rebuild(self._alignment)
        if section_obj is not None:
            self._draw_section_marker(section_obj, active=True)

    def highlight_objects(self, objects):
        """Highlight selected objects (stub - expanded in v0.2)."""
        pass

    def add_alignment_item(self, alignment_obj):
        """A new alignment appeared: redraw the whole document (no duplicates)."""
        self.full_rebuild(self._alignment or alignment_obj)

    # -------------------------------------------------------------------------
    #  Visibility toggles
    # -------------------------------------------------------------------------

    def set_grid_visible(self, visible):
        self._show_grid = visible
        self.update()  # trigger drawBackground repaint

    def set_tangents_visible(self, visible):
        self._show_tangents = bool(visible)
        self._layer_construction.setVisible(self._show_tangents)

    def set_stations_visible(self, visible):
        self._show_stations = visible
        if self._alignment:
            self.full_rebuild(self._alignment)



# -------------------------------------------------------------------------
#  PlanGraphicsView - handles pan, zoom, mouse events
# -------------------------------------------------------------------------

def INS_foot(sess, wx, wy):
    from InfraBlocks import Insertion
    return Insertion.foot(sess.cm, wx, wy)


class PlanGraphicsView(QtWidgets.QGraphicsView):
    """
    QGraphicsView with:
      - Mouse wheel zoom
      - Middle button / right button pan
      - Cursor coordinate signal
      - Click to select sections / objects
    """

    # Signal emitted on mouse move: (world_x, world_y)
    coord_changed = QtCore.Signal(float, float)

    def __init__(self, scene, parent=None):
        super().__init__(scene, parent)
        self.setRenderHint(QtGui.QPainter.Antialiasing)
        self.setDragMode(QtWidgets.QGraphicsView.NoDrag)
        self.setTransformationAnchor(QtWidgets.QGraphicsView.AnchorUnderMouse)
        self.setResizeAnchor(QtWidgets.QGraphicsView.AnchorViewCenter)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)

        self._panning   = False
        self._pan_start = QtCore.QPoint()

        # Scene Y = -world Y is already done by the drawing code, so the view
        # keeps an identity transform (an extra flip here mirrored the plan:
        # north pointed down and left / right of the axis were swapped).
        self._tip_timer = QtCore.QTimer(self)
        self._tip_timer.setSingleShot(True)
        self._tip_timer.setInterval(1000)
        self._tip_timer.timeout.connect(self._show_alignment_tip)
        self._tip_pos = None

    def mouseDoubleClickEvent(self, event):
        """A double click on a section mark = go to the Section View with it;
        elsewhere = Fit All."""
        if event.button() == Qt.LeftButton:
            from Views.SectionMarks import section_at_items, open_in_section_view
            sec = section_at_items(self.items(QtCore.QRect(event.pos().x() - 6, event.pos().y() - 6, 12, 12)))
            if sec is not None:
                if getattr(self.parent(), "_sec_io", None) is not None:
                    self.parent()._sec_io.cancel()
                open_in_section_view(sec, self.parent())
                event.accept()
                return
        if event.button() in (Qt.LeftButton, Qt.MiddleButton):
            owner = self.parent()
            if hasattr(owner, "_fit_all"):
                owner._fit_all()
                event.accept()
                return
        super().mouseDoubleClickEvent(event)

    def wheelEvent(self, event):
        """Zoom in/out with mouse wheel."""
        factor = 1.15 if event.angleDelta().y() > 0 else 1.0 / 1.15
        self._wheel_zoom(factor)

    def _wheel_zoom(self, factor):
        ov = getattr(self.parent(), "_scale", None)
        if ov is not None:
            ov.wheel_zoom(self, factor)
        else:
            self.scale(factor, factor)

    def mousePressEvent(self, event):
        # Steal keyboard focus so keyPressEvent (X, I, ESC) works after clicking.
        self.setFocus(Qt.MouseFocusReason)

        if event.button() == Qt.MiddleButton:
            self._panning   = True
            self._pan_start = event.pos()
            self.setCursor(Qt.ClosedHandCursor)
            super().mousePressEvent(event)
            return

        plan_view = self.parent()
        edit_mode = getattr(plan_view, "_edit_mode", None)

        # Station pick (offset / detach dialogs) owns the mouse
        if getattr(plan_view, "_pick", None) is not None:
            if event.button() == Qt.LeftButton:
                scene_pt = self.mapToScene(event.pos())
                plan_view._pick_click(scene_pt.x(), -scene_pt.y())
            elif event.button() == Qt.RightButton:
                plan_view._cancel_pick()
            event.accept()
            return

        # Route to edit mode first (it handles both LMB and RMB),
        # but skip during add_points mode so new points can be placed freely.
        in_add_points = getattr(plan_view, "_input_mode", None) == "add_points"
        # sections: the Section tool creates them, a mark under the cursor is dragged
        if (not in_add_points and getattr(plan_view, "_pick", None) is None
                and getattr(plan_view, "_sec_io", None) is not None):
            sp = self.mapToScene(event.pos())
            if plan_view._sec_io.press(event, sp.x(), sp.y()):
                event.accept()
                return
            if event.button() == Qt.RightButton:
                if plan_view._sec_io.tool_on:
                    plan_view._act_section.setChecked(False)
                    event.accept()
                    return
                from Views.SectionMarks import section_at_items
                sec = section_at_items(self.items(QtCore.QRect(event.pos().x() - 6, event.pos().y() - 6, 12, 12)))
                if sec is not None:
                    plan_view._sec_io.menu(sec, event.globalPos())
                    event.accept()
                    return
        if not in_add_points and edit_mode and edit_mode.is_active():
            scene_pt = self.mapToScene(event.pos())
            wx = scene_pt.x()
            wy = -scene_pt.y()
            if edit_mode.handle_press(event, scene_pt.x(), scene_pt.y(), wx, wy):
                event.accept()
                return

        if event.button() == Qt.LeftButton:
            self._handle_click(event)
        elif event.button() == Qt.RightButton:
            if getattr(plan_view, "_input_mode", None) == "add_points":
                # RMB = Esc: cancel the half-made figure, then reset the
                # tangent binding, then finish and switch the tool off
                builder = getattr(plan_view, "_builder", None)
                if builder is not None:
                    builder._on_escape()
                else:
                    plan_view._stop_add_points()
                event.accept()
                return
            gap = self._gap_at(event.pos())
            if gap is not None:
                doc = App.ActiveDocument
                obj = doc.getObject(gap[0]) if doc else None
                if obj is not None:
                    plan_view.show_gap_menu(obj, gap[1], event.globalPos())
                    event.accept()
                    return
            name = self._alignment_name_at(event.pos())
            doc = App.ActiveDocument
            obj = doc.getObject(name) if (name and doc) else None
            if obj is not None:
                plan_view.show_alignment_menu(obj, event.globalPos())
                event.accept()
                return
        super().mousePressEvent(event)

    def _gap_at(self, pos):
        """(alignment name, gap index) of a dashed gap line under pos, or None."""
        rect = self.mapToScene(QtCore.QRect(pos.x() - 6, pos.y() - 6, 12, 12))
        for item in self.scene().items(rect.boundingRect()):
            tag = item.data(2)
            if tag:
                name, _, idx = str(tag).partition(":")
                if idx not in ("", "None"):
                    return name, int(idx)
        return None

    def _show_alignment_tip(self):
        if self._tip_pos is None:
            return
        name = self._alignment_name_at(self._tip_pos)
        doc = App.ActiveDocument
        obj = doc.getObject(name) if (name and doc) else None
        if obj is None:
            return
        QtWidgets.QToolTip.showText(
            self.mapToGlobal(self._tip_pos),
            "%s  (%s)" % (obj.Label, obj.AlignmentType), self)

    def _alignment_name_at(self, pos):
        """Name of the alignment drawn under the widget position, or None."""
        rect = self.mapToScene(QtCore.QRect(pos.x() - 5, pos.y() - 5, 10, 10))
        for item in self.scene().items(rect.boundingRect()):
            name = item.data(1)
            if name:
                return name
        return None

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MiddleButton:
            self._panning = False
            self.setCursor(Qt.ArrowCursor)
        elif event.button() == Qt.LeftButton:
            plan_view = self.parent()
            io = getattr(plan_view, "_sec_io", None)
            if io is not None:
                sp = self.mapToScene(event.pos())
                if io.release(event, sp.x(), sp.y()):
                    event.accept()
                    return
            edit_mode = getattr(plan_view, "_edit_mode", None)
            if edit_mode and edit_mode.is_active():
                scene_pt = self.mapToScene(event.pos())
                edit_mode.handle_release(
                    event, scene_pt.x(), scene_pt.y(),
                    scene_pt.x(), -scene_pt.y()
                )
        super().mouseReleaseEvent(event)

    def mouseMoveEvent(self, event):
        # Pan
        if self._panning:
            delta = event.pos() - self._pan_start
            self._pan_start = event.pos()
            self.horizontalScrollBar().setValue(
                self.horizontalScrollBar().value() - delta.x()
            )
            self.verticalScrollBar().setValue(
                self.verticalScrollBar().value() - delta.y()
            )

        # Hover tip: the alignment name after 1 s without moving
        self._tip_pos = event.pos()
        QtWidgets.QToolTip.hideText()
        self._tip_timer.start()

        # Emit world coordinates (invert Y back to world)
        scene_pt = self.mapToScene(event.pos())
        wx = scene_pt.x()
        wy = -scene_pt.y()
        self.coord_changed.emit(wx, wy)

        plan_view = self.parent()
        io = getattr(plan_view, "_sec_io", None)
        if io is not None and io.move(event, scene_pt.x(), scene_pt.y()):
            event.accept()
            return
        if getattr(plan_view, "_pick", None) is not None:
            plan_view._pick_move(wx, wy)
            super().mouseMoveEvent(event)
            return
        if getattr(plan_view, "_input_mode", None) is None:
            plan_view.update_extend_preview(wx, wy)

        # Route to edit mode (skip during add_points: no hover highlighting there)
        edit_mode = getattr(plan_view, "_edit_mode", None)
        in_add_points = getattr(plan_view, "_input_mode", None) == "add_points"
        if not in_add_points and edit_mode and edit_mode.is_active():
            edit_mode.handle_move(event, scene_pt.x(), scene_pt.y(), wx, wy)

        # Construction preview (line / arc under the cursor)
        if in_add_points and plan_view._builder is not None:
            plan_view._builder.handle_move(wx, wy)

        super().mouseMoveEvent(event)

    def _handle_click(self, event):
        """Handle left click: depends on current input mode."""

        # --- Режим добавления точек оси ---
        if getattr(self.parent(), "_input_mode", None) == "add_points":
            scene_pt = self.mapToScene(event.pos())
            world_x  = scene_pt.x()
            world_y  = -scene_pt.y()

            # The builder decides what the click means (line point, arc, ...)
            builder = self.parent()._builder
            if builder is not None:
                builder.handle_click(world_x, world_y)
            return   # <-- выходим, клик "съеден"

        # --- Обычный режим: выбор объекта/сечения ---
        scene_pt = self.mapToScene(event.pos())
        items    = self.scene().items(
            QRectF(scene_pt.x() - 3, scene_pt.y() - 3, 6, 6)
            )
        for item in items:
            name = item.data(0)
            if name:
                doc = App.ActiveDocument
                if doc:
                    obj = doc.getObject(name)
                    if obj:
                        Gui.Selection.clearSelection()
                        Gui.Selection.addSelection(obj)
                        from Views.ViewSyncBus import get_bus, ViewEvent
                        if getattr(obj.Proxy, "PROXY_TYPE", "") == "CrossSectionFeature":
                            get_bus().set_active_section(obj, source=self)
                        else:
                            get_bus().notify_selection([obj], source=self)
                break
        else:
            name = self._alignment_name_at(event.pos())
            doc = App.ActiveDocument
            obj = doc.getObject(name) if (name and doc) else None
            if obj is not None:
                self.parent().select_alignment(obj)
            elif self.parent().mode() == "drawing":
                self.parent().clear_selection()
            if getattr(self.parent(), "_active_section", None) is not None:
                from Views.ViewSyncBus import get_bus
                get_bus().set_active_section(None, source=None)     # hides the section handles

    # -------------------------------------------------------------------------
    # PlanView.keyPressEvent - ESC отменяет режим
    # -------------------------------------------------------------------------
    
    def focusInEvent(self, event):
        super().focusInEvent(event)
        owner = self.parent()
        if hasattr(owner, "_activated"):
            owner._activated()

    def keyPressEvent(self, event):
        plan_view = self.parent()

        io = getattr(plan_view, "_sec_io", None)
        if io is not None and event.key() == Qt.Key_Escape and (io.tool_on or io._drag is not None):
            if not io.cancel():
                plan_view._act_section.setChecked(False)
            event.accept()
            return

        if getattr(plan_view, "_pick", None) is not None:
            sess = plan_view._pick.get("session")
            if sess is not None:
                sess.on_key(event)
            elif event.key() == Qt.Key_Escape:
                plan_view._cancel_pick()
            event.accept()
            return

        # Ctrl+1..4 switch the tools on / off (also while drawing)
        if plan_view._handle_tool_key(event):
            event.accept()
            return

        # Construction mode owns the keyboard (Ctrl+1/2, R, Esc, Esc Esc);
        # the edit-mode keys (I, X) must not fire while building.
        if getattr(plan_view, "_input_mode", None) == "add_points":
            builder = getattr(plan_view, "_builder", None)
            if builder is not None and builder.handle_key(event):
                event.accept()
                return
            super().keyPressEvent(event)
            return

        # Edit mode gets first chance at all keys
        edit_mode = getattr(plan_view, "_edit_mode", None)
        if edit_mode and edit_mode.is_active():
            if edit_mode.handle_key(event):
                event.accept()
                return

        super().keyPressEvent(event)
    


# -------------------------------------------------------------------------
#  Helpers
# -------------------------------------------------------------------------

def _round_to(value, step):
    """Round value down to nearest multiple of step."""
    return math.floor(value / step) * step
