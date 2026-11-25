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
        self.setWindowTitle("Plan View")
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

    def _on_panel_action(self, action):
        obj = self._alignment
        if obj is None:
            return
        from InfraAlignment.DerivedAlignment import is_derived
        if is_derived(obj):
            self._status.setText("'%s' follows its parent - detach it first" % obj.Label)
            return
        if action == "clear":
            ans = QtWidgets.QMessageBox.question(
                self, "Delete geometry",
                "Delete the whole geometry of '%s' and draw it again?" % obj.Label,
                QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
                QtWidgets.QMessageBox.No)
            if ans == QtWidgets.QMessageBox.Yes:
                self.clear_alignment(obj)
        elif action == "start_dialog":
            from Views.AlignmentTools import StartDialog
            self._tool_dialog = StartDialog(obj, plan_view=self, parent=self)
            self._tool_dialog.show()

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
            self._status.setText("'%s' follows its parent - detach it first" % obj.Label)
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
        self._status.setText("Geometry deleted - draw the alignment again "
                             "(click to place points).")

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
        self._status.setText("Extending at the START: click new points "
                             "(Esc Esc / RMB = finish)")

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
        self._status.setText("Extended at start by %.3f m; new start station "
                             "%.3f" % (added, float(obj.StartStation)))

    def _stop_add_points(self):
        if self._builder is not None:
            self._builder.stop()
        self._clear_add_preview()
        self._input_mode = None
        self._input_target = None
        self._view.setCursor(Qt.ArrowCursor)
        self._status.setText("")
        self._finish_prepend()
        if self._panel.tool() not in ("line", "arc"):
            self._panel.set_tool("line")

    # -------------------------------------------------------------------------
    #  Picking a station on an alignment (used by the offset / detach dialogs)
    # -------------------------------------------------------------------------

    def pick_station(self, alignment, callback, prompt="Pick a station"):
        """Next click on the plan is projected onto `alignment`; callback gets
        the ABSOLUTE station (includes StartStation). RMB / Esc cancels
        (callback(None))."""
        self._cancel_pick()
        self._pick = {"alignment": alignment, "callback": callback}
        self._view.setCursor(Qt.CrossCursor)
        self._view.setFocus(Qt.OtherFocusReason)
        self._status.setText("  %s: click on the alignment  |  Esc = cancel" % prompt)

    def _cancel_pick(self, notify=True):
        pick, self._pick = self._pick, None
        self._clear_add_preview()
        if pick is not None:
            self._view.setCursor(Qt.ArrowCursor)
            if notify:
                pick["callback"](None)

    def pick_point(self, callback, prompt="Pick a point"):
        """Next click gives callback((x, y)) in world coordinates; RMB / Esc
        gives callback(None)."""
        self.pick_station(None, callback, prompt)
        self._status.setText("  %s: click on the plan  |  Esc = cancel" % prompt)

    def _pick_station_at(self, wx, wy):
        from CoordinateManager.CoordinateManager import CoordinateManager
        cm = CoordinateManager(self._pick["alignment"])
        s, n, z = cm.world_to_station(App.Vector(wx, wy, 0))
        s = max(0.0, min(s, cm.total_length()))
        return cm, s

    def _pick_move(self, wx, wy):
        """Preview: a cross mark at the station under the cursor."""
        self._clear_add_preview()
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
        self._status.setText("  %s   (s = %.3f)" % (
            cm.station_label(s), s + cm.start_station()))

    def _pick_click(self, wx, wy):
        pick = self._pick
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
        menu.addAction("Edit alignment").triggered.connect(
            lambda: self.edit_alignment(alignment))
        menu.addAction("Create offset alignment...").triggered.connect(
            lambda: self.open_offset_dialog(alignment))
        if is_derived(alignment):
            menu.addAction("Detach from parent...").triggered.connect(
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
        self._status = QtWidgets.QLabel("  X: --  Y: --  |  PK: --  n: --")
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
        act_fit = QtWidgets.QAction("Fit All", self)
        act_fit.setToolTip("Fit all objects in view (F)")
        act_fit.setShortcut("F")
        act_fit.triggered.connect(self._fit_all)
        tb.addAction(act_fit)

        tb.addSeparator()

        # Zoom in / out
        act_zi = QtWidgets.QAction("Zoom +", self)
        act_zi.triggered.connect(lambda: self._view.scale(1.25, 1.25))
        tb.addAction(act_zi)

        act_zo = QtWidgets.QAction("Zoom -", self)
        act_zo.triggered.connect(lambda: self._view.scale(0.8, 0.8))
        tb.addAction(act_zo)

        tb.addSeparator()

        # Grid toggle
        self._act_grid = QtWidgets.QAction("Grid", self)
        self._act_grid.setCheckable(True)
        self._act_grid.setChecked(True)
        self._act_grid.toggled.connect(self._toggle_grid)
        tb.addAction(self._act_grid)

        # Stations toggle
        self._act_stations = QtWidgets.QAction("Stations", self)
        self._act_stations.setCheckable(True)
        self._act_stations.setChecked(True)
        self._act_stations.toggled.connect(self._toggle_stations)
        tb.addAction(self._act_stations)

        tb.addSeparator()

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
        self._tabs.addTab("Drawing")
        self._tabs.addTab("Edit alignment")
        self._tabs.setToolTip(
            "Drawing: the alignment is one more coordinate system.\n"
            "Edit alignment: construct and edit the active alignment.")
        self._tabs.currentChanged.connect(self._on_tab_changed)
        row.addWidget(self._tabs)

        self._lbl_mode = QtWidgets.QLabel("")
        self._lbl_mode.setStyleSheet("color: #333; font-size: 11px; "
                                     "font-weight: bold;")
        row.addWidget(self._lbl_mode, 1)

        row.addWidget(QtWidgets.QLabel("CS:"))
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
        self._status.setText("Split into %d alignments." % (len(created) + 1))
        return True

    def _ask_split(self, a, n):
        """Ask whether to split an alignment left in n parts (True = split)."""
        box = QtWidgets.QMessageBox(self)
        box.setIcon(QtWidgets.QMessageBox.Warning)
        box.setWindowTitle("Alignment in parts")
        box.setText("Alignment '%s' was left in %d parts (a figure was "
                    "deleted)." % (a.Label, n))
        box.setInformativeText(
            "If you leave now it will be split into %d alignments, each "
            "with its own stationing. To keep one alignment, go back and "
            "join the parts (right-click the dashed gap)." % n)
        split = box.addButton("Split into %d alignments" % n,
                              QtWidgets.QMessageBox.AcceptRole)
        keep = box.addButton("Keep editing", QtWidgets.QMessageBox.RejectRole)
        box.setDefaultButton(keep)
        box.exec_()
        return box.clickedButton() is split

    def show_gap_menu(self, alignment, gap_index, global_pos):
        menu = QtWidgets.QMenu(self)
        act = menu.addAction("Close gap with a line")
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
            self._lbl_mode.setText("Mode: EDIT  -  alignment '%s'" % name)
        else:
            self._lbl_mode.setText("Mode: DRAWING  -  alignment '%s' is a "
                                   "coordinate system" % name)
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
        bus.subscribe("view_reset",        self._on_view_reset,        self)
        bus.subscribe("cs_changed",        self._on_cs_changed,        self)

    def closeEvent(self, event):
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

    def _on_object_added(self, event):
        obj = event.data.get("object")
        if obj and hasattr(obj, "AlignmentType"):
            self._scene.add_alignment_item(obj)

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

    def _on_tool_changed(self, tool):
        if self._input_mode == "add_points":
            if tool == "delete":
                self._panel.set_tool("line")     # deleting is not a construction tool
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

        QtCore.QTimer.singleShot(50, self._fit_all)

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
        self._view.fitInView(rect, Qt.KeepAspectRatio)

    def _toggle_grid(self, checked):
        self._scene.set_grid_visible(checked)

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
        self._layer_offset    = self.createItemGroup([])
        self._layer_alignment = self.createItemGroup([])
        self._layer_sections  = self.createItemGroup([])
        self._layer_objects   = self.createItemGroup([])
        self._layer_labels    = self.createItemGroup([])

        self._show_grid      = True
        self._show_stations  = True
        self._show_vertices  = False   # PI dots: Edit mode only
        self._alignment      = None

    # -------------------------------------------------------------------------
    #  Full rebuild
    # -------------------------------------------------------------------------

    def full_rebuild(self, alignment):
        """Clear scene and redraw everything from alignment object."""
        self._alignment = alignment
        self.clear()

        # Recreate layer groups after clear(); restore fixed scene rect
        self.setSceneRect(-1e6, -1e6, 2e6, 2e6)
        self._layer_offset    = self.createItemGroup([])
        self._layer_alignment = self.createItemGroup([])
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
            line.setToolTip("Gap - right-click to close it with a line")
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

    def _draw_station_marks(self, alignment, color, style):
        """
        Draw major / intermediate tick marks and PK labels, as configured
        by the alignment style (steps, lengths, label format).
        """
        from CoordinateManager.CoordinateManager import CoordinateManager
        from InfraAlignment.AlignmentStyle import (
            station_positions, format_station
        )
        try:
            cm    = CoordinateManager(alignment)
            total = cm.total_length()
            start = cm.start_station()

            marks = station_positions(
                start, total,
                style["MajorStep"], style["MinorStep"],
                show_major=bool(style["ShowMajorTicks"]),
                show_minor=bool(style["ShowMinorTicks"]),
            )

            pen_tick = QPen(color, 1.0)
            pen_tick.setCosmetic(True)
            pen_minor = QPen(color, 0.7)
            pen_minor.setCosmetic(True)

            font = QFont("Arial", 0)

            for station, is_major in marks:
                pt = cm.point_on_axis(station)
                n  = cm.normal_at_station(station)

                # Tick mark: perpendicular to axis, centred on the axis
                half = 0.5 * (style["MajorTickLength"] if is_major
                              else style["MinorTickLength"])
                tx = n.x * half
                ty = n.y * half

                tick = self.addLine(
                    pt.x - tx, -(pt.y - ty),
                    pt.x + tx, -(pt.y + ty),
                    pen_tick if is_major else pen_minor
                )
                tick.setZValue(12)
                self._layer_sections.addToGroup(tick)

                if not (is_major and style["ShowLabels"]):
                    continue

                # Label (major stations only)
                label_text = format_station(style["LabelFormat"],
                                            station + start)
                lbl = self.addSimpleText(label_text, font)
                lbl.setBrush(QBrush(COLOR_LABEL))
                lbl.setPos(pt.x + tx * 1.5, -(pt.y + ty * 1.5))
                lbl.setZValue(20)

                # Scale label to be readable at any zoom
                lbl.setFlag(
                    QtWidgets.QGraphicsItem.ItemIgnoresTransformations, True
                )
                self._layer_labels.addToGroup(lbl)

        except Exception as e:
            App.Console.PrintWarning(
                "[PlanView] Station marks error: %s\n" % str(e)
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

    def _draw_section_marker(self, section_obj, active=False, alignment=None):
        """Draw a single cross section marker line in plan view."""
        from CoordinateManager.CoordinateManager import CoordinateManager
        try:
            if alignment is None:
                alignment = section_obj.ParentAlignment or self._alignment
            cm = CoordinateManager(alignment)
            station   = float(section_obj.Station)
            angle_deg = float(section_obj.Angle)
            half_w    = float(section_obj.HalfWidth)

            pt     = cm.point_on_axis(station)
            normal = cm.normal_at_station(station)

            # Rotate normal by section angle
            rad   = math.radians(angle_deg)
            nx    = normal.x * math.cos(rad) - normal.y * math.sin(rad)
            ny    = normal.x * math.sin(rad) + normal.y * math.cos(rad)

            x1 = pt.x + nx * (-half_w)
            y1 = pt.y + ny * (-half_w)
            x2 = pt.x + nx * half_w
            y2 = pt.y + ny * half_w

            color = COLOR_SECTION_ACTIVE if active else COLOR_SECTION_MARK
            pen   = QPen(color, 1.5 if active else 1.0)
            pen.setCosmetic(True)

            line = self.addLine(x1, -y1, x2, -y2, pen)
            line.setZValue(15)
            line.setData(0, section_obj.Name)  # store name for click detection
            self._layer_sections.addToGroup(line)

            # Small label with station
            lbl = self.addSimpleText(section_obj.StationLabel, QFont("Arial", 0))
            lbl.setBrush(QBrush(color))
            lbl.setPos(x2, -y2)
            lbl.setFlag(
                QtWidgets.QGraphicsItem.ItemIgnoresTransformations, True
            )
            lbl.setZValue(20)
            self._layer_labels.addToGroup(lbl)

        except Exception as e:
            App.Console.PrintWarning(
                "[PlanView] Section marker error: %s\n" % str(e)
            )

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

    def set_stations_visible(self, visible):
        self._show_stations = visible
        if self._alignment:
            self.full_rebuild(self._alignment)



# -------------------------------------------------------------------------
#  PlanGraphicsView - handles pan, zoom, mouse events
# -------------------------------------------------------------------------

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

    def wheelEvent(self, event):
        """Zoom in/out with mouse wheel."""
        factor = 1.15 if event.angleDelta().y() > 0 else 1.0 / 1.15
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
        if getattr(plan_view, "_pick", None) is not None:
            plan_view._pick_move(wx, wy)
            super().mouseMoveEvent(event)
            return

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
                self.parent().activate_alignment(obj)

    # -------------------------------------------------------------------------
    # PlanView.keyPressEvent - ESC отменяет режим
    # -------------------------------------------------------------------------
    
    def keyPressEvent(self, event):
        plan_view = self.parent()

        if getattr(plan_view, "_pick", None) is not None:
            if event.key() == Qt.Key_Escape:
                plan_view._cancel_pick()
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
