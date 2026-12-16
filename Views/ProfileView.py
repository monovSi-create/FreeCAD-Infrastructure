# -*- coding: utf-8 -*-
# Infrastructure Workbench - Views/ProfileView.py
#
# ProfileView - longitudinal profile view along the alignment axis.
#
# Horizontal axis: station s (meters along axis)
# Vertical axis:   elevation z (world Z, meters)
#
# Shows:
#   - Ground line (terrain profile) if available
#   - Alignment grade line (Z of axis points projected to s,z)
#   - Cross section markers (vertical lines at each section station)
#   - Active section highlighted
#   - Station grid and elevation grid
#   - Offset profiles (parallel alignments) in v0.2
#
# Architecture:
#   ProfileView (QWidget)
#    ├── toolbar
#    ├── QGraphicsView
#    │    └── ProfileScene (QGraphicsScene)
#    │         ├── GridLayer     - s/z grid
#    │         ├── GradeLine     - alignment Z profile
#    │         ├── SectionLayer  - vertical section markers
#    │         └── LabelLayer    - PK labels, elevation labels
#    └── status bar - cursor s, z coords

from InfraI18n import tr as _tr
from InfraI18n import combo as _combo
import math
import FreeCAD as App
import FreeCADGui as Gui

from PySide2 import QtWidgets, QtCore, QtGui
from PySide2.QtCore import Qt, QPointF, QRectF
from PySide2.QtGui import QPen, QBrush, QColor, QFont, QPainterPath, QTransform


# -------------------------------------------------------------------------
#  Visual constants
# -------------------------------------------------------------------------

COLOR_BG            = QColor(252, 252, 252)
COLOR_GRID          = QColor(220, 220, 220)
COLOR_GRID_MAJOR    = QColor(180, 180, 180)
COLOR_GRADE_ROUTE   = QColor(255, 140,   0)   # orange - Route grade line
COLOR_GRADE_STRUCT  = QColor( 30, 130, 255)   # blue   - Structure
COLOR_SECTION_MARK  = QColor(200,  50,  50)   # red    - section vertical line
COLOR_SECTION_ACTIVE= QColor(255,   0,   0)   # bright red
COLOR_LABEL         = QColor( 60,  60,  60)
COLOR_ELEV_LABEL    = QColor( 80,  80, 160)
COLOR_ZERO_LINE     = QColor(160, 160, 160)

GRADE_WIDTH         = 2.5
SECTION_WIDTH       = 1.0
COLOR_PROFILE       = QColor( 20,160, 90) # green - design profile line
COLOR_PROFILE_PVI   = QColor( 10, 120, 70) # darker green - PVI dots
PROFILE_WIDTH       = 2.5
GRID_S_STEP         = 100.0   # station grid every 100m (1 PK)
GRID_Z_STEP         = 1.0     # elevation grid every 1m (adjusted dynamically)

FIGURE_TOOLS_LIST = [("Polyline", "polyline"), ("Polygon", "polygon"), ("Rectangle", "rect"),
                     ("Delete", "delete"), ("Select / edit", "none")]


# -------------------------------------------------------------------------
#  ProfileView - main widget
# -------------------------------------------------------------------------

class ProfileView(QtWidgets.QWidget):
    """
    Longitudinal profile view: station (s) on X, elevation (z) on Y.
    Subscribes to ViewSyncBus for sync with Plan and Section views.
    """

    def __init__(self, alignment=None, parent=None):
        super().__init__(parent)
        from Views.Widgets import guard_delete_keys
        guard_delete_keys(self)
        self.setWindowTitle(_tr("Profile View"))
        self.setMinimumSize(400, 250)

        self._alignment       = alignment
        self._active_section  = None
        self._sel_profile     = None     # the profile the user selected (Tab -> Edit)
        self._edit_mode       = None     # ProfileEditMode (created with the view)
        self._editing         = False    # handles + tools only while editing
        self._pick            = None     # station pick in progress (see pick_station)
        self._fig_on          = False    # figure drawing mode (figures for 'across' solids)

        self._build_ui()
        self._subscribe_bus()

        if alignment is not None:
            self._load_alignment(alignment)

    # -------------------------------------------------------------------------
    #  UI construction
    # -------------------------------------------------------------------------

    def _build_ui(self):
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        layout.addWidget(self._build_mode_bar())
        layout.addWidget(self._build_toolbar())

        self._scene = ProfileScene(self)
        self._view  = ProfileGraphicsView(self._scene, self)
        self._view.coord_changed.connect(self._on_cursor_moved)
        from Views.ProfileEditMode import ProfileEditMode
        self._edit_mode = ProfileEditMode(self._scene, self._view, self)
        from Views.CoordSystems import install_tab_cycle
        install_tab_cycle(self, self._view)   # Tab = next coordinate system
        from Views.SectionMarks import SectionInteraction
        self._sec_io = SectionInteraction(self)
        from Views.ProfileFigures import FigureHost
        from Views.SectionEditMode import SectionEditMode
        self._fig_host = FigureHost(self)
        self._fig_host.attach_combo(self._fig_combo)
        self._fig_edit = SectionEditMode(self._scene, self._view, self._fig_host)
        self._fig_edit.enabled = False
        from Views.ViewScale import ScaleOverlay
        self._scale = ScaleOverlay(self._view, "profile",
                                   exaggeration=lambda: self._vexag())
        from Views.Annotative import AnnotativeManager
        self._annot = AnnotativeManager(self._scene, self._scale, self)
        self._scale_default_done = False

        # Left tool panel (Edit mode) + graphics view side by side, like the plan
        from Views.ProfileToolPanel import ProfileToolPanel
        self._panel = ProfileToolPanel(self)
        self._panel.tool_changed.connect(self._on_tool_changed)
        self._panel.action_requested.connect(self._on_panel_action)
        self._panel.kind_changed.connect(self._on_kind_changed)
        self._panel.setVisible(False)
        row = QtWidgets.QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        row.addWidget(self._panel)
        row.addWidget(self._view, 1)
        layout.addLayout(row, 1)

        self._status = QtWidgets.QLabel(
            _tr("  PK: --  s: --  z: --")
        )
        self._status.setFixedHeight(22)
        self._status.setStyleSheet(
            "background: #f0f0f0; color: #444; "
            "font-size: 11px; padding: 0 8px; "
            "border-top: 1px solid #ddd;"
        )
        layout.addWidget(self._status)

    def _build_mode_bar(self):
        """Top strip: Drawing / Edit profile tabs and the mode caption."""
        bar = QtWidgets.QWidget()
        bar.setObjectName("profileModeBar")
        bar.setStyleSheet("QWidget#profileModeBar { background: #ececec; "
                          "border-bottom: 1px solid #ccc; }")
        row = QtWidgets.QHBoxLayout(bar)
        row.setContentsMargins(4, 2, 6, 0)
        row.setSpacing(8)
        self._tabs = QtWidgets.QTabBar()
        self._tabs.setDrawBase(False)
        self._tabs.addTab(_tr("Drawing"))
        self._tabs.addTab(_tr("Edit profile"))
        self._tabs.setToolTip(_tr("Drawing: view the profiles.\n"
                              "Edit profile: create and edit them."))
        self._tabs.currentChanged.connect(
            lambda i: self.set_editing(i == 1))
        row.addWidget(self._tabs)
        self._lbl_mode = QtWidgets.QLabel(_tr("Mode: DRAWING"))
        self._lbl_mode.setStyleSheet("color: #333; font-size: 11px; font-weight: bold;")
        row.addWidget(self._lbl_mode, 1)
        return bar

    def current_tool(self):
        """Figure tool of the left panel: line | parabola | arc | transition | delete."""
        return self._panel.tool() if hasattr(self, "_panel") else "line"

    def _on_tool_changed(self, tool):
        em = self._edit_mode
        if em is None:
            return
        if getattr(em, "_persistent", False) and tool != "line":
            em._cancel()                        # not a drawing tool: drawing ends
        em._clear_preview()
        em.on_tool_changed(tool)
        self._view.setFocus(Qt.OtherFocusReason)

    def _on_panel_action(self, action):
        if action == "table":
            self.open_table_dialog()
        elif action == "style":
            self.open_style_dialog()
        elif action == "new_profile":
            self._new_profile()
        elif action == "remove_curve":
            self._remove_curve()
        elif action == "clear":
            obj = self._current_profile()
            if obj is None:
                self._status.setText(_tr("Select a PVI of a profile first."))
                return
            ans = QtWidgets.QMessageBox.question(
                self, _tr("Delete geometry"),
                _tr("Delete every point of '%s' and draw it again?") % obj.Label,
                QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
                QtWidgets.QMessageBox.No)
            if ans == QtWidgets.QMessageBox.Yes:
                self._edit_mode.clear_profile(obj)

    def _build_toolbar(self):
        tb = QtWidgets.QToolBar()
        tb.setMovable(False)
        tb.setStyleSheet("QToolBar { border-bottom: 1px solid #ddd; }")

        # The axis shown in this view (the coordinate system is at the right end)
        from Views.AxisSelector import AxisSelector
        tb.addWidget(QtWidgets.QLabel(_tr(" Axis: ")))
        self._axis_selector = AxisSelector(self)
        tb.addWidget(self._axis_selector)
        tb.addSeparator()

        act_fit = QtWidgets.QAction(_tr("Fit All"), self)
        act_fit.setShortcut("F")
        act_fit.triggered.connect(self._fit_all)
        tb.addAction(act_fit)

        tb.addSeparator()

        act_zi = QtWidgets.QAction(_tr("Zoom +"), self)
        act_zi.triggered.connect(lambda: self._scale.wheel_zoom(self._view, 1.25))
        tb.addAction(act_zi)

        act_zo = QtWidgets.QAction(_tr("Zoom -"), self)
        act_zo.triggered.connect(lambda: self._scale.wheel_zoom(self._view, 0.8))
        tb.addAction(act_zo)

        tb.addSeparator()

        # Vertical exaggeration
        tb.addWidget(QtWidgets.QLabel(_tr("  V.Exag: ")))
        self._spin_vexag = QtWidgets.QDoubleSpinBox()
        self._spin_vexag.setRange(1.0, 100.0)
        self._spin_vexag.setValue(1.0)
        self._spin_vexag.setSingleStep(1.0)
        self._spin_vexag.setFixedWidth(60)
        self._spin_vexag.setToolTip(
            _tr("Vertical exaggeration factor.\n"
            "Profile Z is multiplied by this value for display.")
        )
        self._spin_vexag.valueChanged.connect(self._on_vexag_changed)
        tb.addWidget(self._spin_vexag)

        tb.addSeparator()

        self._act_sections = QtWidgets.QAction(_tr("Sections"), self)
        self._act_sections.setCheckable(True)
        self._act_sections.setChecked(True)
        self._act_sections.toggled.connect(
            lambda v: self._scene.set_sections_visible(v)
        )
        tb.addAction(self._act_sections)

        self._act_inter = QtWidgets.QAction(_tr("Intersections"), self)
        self._act_inter.setCheckable(True)
        self._act_inter.setChecked(True)
        self._act_inter.setToolTip(_tr("Show where model objects cut the "
                                   "development space of this alignment"))
        self._act_inter.toggled.connect(self._toggle_intersections)
        tb.addAction(self._act_inter)

        self._act_axisz = QtWidgets.QAction(_tr("Axis Z"), self)
        self._act_axisz.setCheckable(True)
        self._act_axisz.setChecked(False)
        self._act_axisz.setToolTip(
            _tr("Show the Z coordinate of the alignment's own vertices (the axis "
            "in space). It is not a profile; for a plan-only alignment it is "
            "a flat line at 0."))
        self._act_axisz.toggled.connect(self._toggle_axis_z)
        tb.addAction(self._act_axisz)

        self._act_fig = QtWidgets.QAction(_tr("Figures"), self)
        self._act_fig.setCheckable(True)
        self._act_fig.setToolTip(
            _tr("Draw figures (outlines in station / elevation) on the profile. They "
            "are pulled ACROSS the alignment by 'Create solid...' (mode Across). "
            "Right click / Esc ends a figure"))
        self._act_fig.toggled.connect(self.set_figures_mode)
        tb.addAction(self._act_fig)
        self._fig_combo = _combo()
        for text, key in FIGURE_TOOLS_LIST:
            self._fig_combo.addItem(text, key)
        self._fig_combo.setToolTip(_tr("Figure tool"))
        self._fig_combo.currentIndexChanged.connect(self._on_fig_tool)
        tb.addWidget(self._fig_combo)
        act_body = QtWidgets.QAction(_tr("Create body..."), self)
        act_body.setToolTip(_tr("Make a body: figures of a cross section pulled along an "
                            "offset axis (the offset is picked in the Section View)"))
        act_body.triggered.connect(lambda: self._open_create_body())
        tb.addAction(act_body)

        self._act_section = QtWidgets.QAction(_tr("Section"), self)
        self._act_section.setCheckable(True)
        self._act_section.setToolTip(
            _tr("Create cross sections: click on the profile, the section is made "
            "at that station. Drag a section mark to move it, right click it "
            "for its settings. Esc / right click = off"))
        self._act_section.toggled.connect(lambda on: self._sec_io.set_tool(on))
        tb.addAction(self._act_section)

        self._act_grades = QtWidgets.QAction(_tr("Grades"), self)
        self._act_grades.setCheckable(True)
        self._act_grades.setChecked(True)
        self._act_grades.setToolTip(_tr("Show / hide the grade values of all profiles "
                                    "(the same as 'Show grades' in Display settings)"))
        self._act_grades.toggled.connect(self._toggle_grades)
        tb.addAction(self._act_grades)

        self._act_grid = QtWidgets.QAction(_tr("Grid"), self)
        self._act_grid.setCheckable(True)
        self._act_grid.setChecked(True)
        self._act_grid.toggled.connect(lambda v: self._view.set_grid(v))
        tb.addAction(self._act_grid)

        self._act_elev = QtWidgets.QAction(_tr("Elevations"), self)
        self._act_elev.setCheckable(True)
        self._act_elev.setChecked(True)
        self._act_elev.setToolTip(_tr("Elevation values along the left and right edges"))
        self._act_elev.toggled.connect(lambda v: self._view.set_elevation_labels(v))
        tb.addAction(self._act_elev)

        self._act_dist = QtWidgets.QAction(_tr("Distances"), self)
        self._act_dist.setCheckable(True)
        self._act_dist.setChecked(True)
        self._act_dist.setToolTip(_tr("Station / distance values along the top and bottom edges"))
        self._act_dist.toggled.connect(lambda v: self._view.set_distance_labels(v))
        tb.addAction(self._act_dist)

        # right end: the current coordinate system (shared by all views; Tab = next)
        from Views.CoordSystems import CoordSystemSelector
        spacer = QtWidgets.QWidget()
        spacer.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Preferred)
        tb.addWidget(spacer)
        tb.addWidget(QtWidgets.QLabel(_tr(" CS: ")))
        self._cs_selector = CoordSystemSelector(self)
        tb.addWidget(self._cs_selector)
        return tb

    # -------------------------------------------------------------------------
    #  Bus
    # -------------------------------------------------------------------------

    def _subscribe_bus(self):
        from Views.ViewSyncBus import get_bus
        bus = get_bus()
        bus.subscribe("active_alignment",  self._on_active_alignment,  self)
        bus.subscribe("profile_changed", self._on_profile_changed, self)
        bus.subscribe("alignment_changed", self._on_alignment_changed, self)
        bus.subscribe("section_changed",   self._on_section_changed,   self)
        bus.subscribe("selection_changed", self._on_selection_changed, self)
        bus.subscribe("object_removed",    self._on_object_removed,    self)
        bus.subscribe("section_preview",   self._on_section_preview,   self)
        bus.subscribe("view_reset",        self._on_view_reset,        self)

    def closeEvent(self, event):
        from Views.ViewSyncBus import get_bus
        get_bus().unsubscribe_all(self)
        super().closeEvent(event)

    def _on_active_alignment(self, event):
        a = event.data.get("alignment")
        if a is not None:
            self._load_alignment(a)

    # Bus events arrive from INSIDE property changes and recomputes (a profile
    # being created fires one per property). Rebuilding the scene right there is
    # re-entrant (the object is half built) and repeats the heavy work dozens of
    # times, so the events only schedule ONE rebuild for when control is back in
    # the event loop.
    def _schedule_rebuild(self, alignment=None):
        if alignment is not None:
            self._pending_alignment = alignment
        if getattr(self, "_rebuild_pending", False):
            return
        self._rebuild_pending = True
        QtCore.QTimer.singleShot(40, self._run_scheduled_rebuild)

    def _run_scheduled_rebuild(self):
        self._rebuild_pending = False
        a = getattr(self, "_pending_alignment", None)
        self._pending_alignment = None
        if self._alignment is None:
            return
        try:
            self._alignment.Name          # the object may be gone
            self._rebuild_scene(a) if a is not None else self._rebuild_scene()
        except Exception as e:
            App.Console.PrintWarning("[ProfileView] rebuild skipped: %s\n" % str(e))

    def _on_profile_changed(self, event):
        if self._alignment:
            self._schedule_rebuild()

    def _on_alignment_changed(self, event):
        a = event.data.get("alignment")
        if a is self._alignment:
            self._schedule_rebuild(a)

    def _on_object_removed(self, event):
        if self._alignment is not None:
            self._schedule_rebuild()

    def _on_section_preview(self, event):
        """The Section View previews a station: a dashed mark, 1/5 of the height."""
        self._scene.set_preview_height(self._view.viewport().height() / 5.0)
        self._scene.set_preview(event.data.get("alignment"), event.data.get("station"))

    def bound_from_scene(self, sec, kind, sx, sy):
        """New (wl, wr, z0, z1) of a section when its profile handle `kind`
        (top / bottom) is dragged to the scene point."""
        if kind not in ("top", "bottom"):
            return None
        z = -sy / max(float(self._scene._vexag), 1e-9)
        z0, z1 = float(sec.ZMin), float(sec.ZMax)
        if kind == "top":
            z1 = max(z, z0 + 0.5)
        else:
            z0 = min(z, z1 - 0.5)
        return float(sec.WidthLeft), float(sec.WidthRight), z0, z1

    # -- figures of the profile view ------------------------------------------
    def set_figures_mode(self, on):
        """Draw / edit figures (exclusive with editing the profile)."""
        on = bool(on) and self._alignment is not None
        self._fig_on = on
        self._fig_edit.enabled = on
        if on:
            if self._editing:
                self.set_editing(False)
            self._fig_host.reload()
            self._fig_host.redraw()
            self._status.setText(_tr("Figures: click points of the outline, right click / Esc ends it"))
        else:
            self._fig_edit.reset()
            self._fig_host.redraw()
        self._fig_edit.rebuild_overlay()
        if self._act_fig.isChecked() != on:
            self._act_fig.blockSignals(True)
            self._act_fig.setChecked(on)
            self._act_fig.blockSignals(False)
        self._view.setFocus(Qt.OtherFocusReason)

    def _on_fig_tool(self, _i=0):
        em = self._fig_edit
        em._pts, em._anchor, em._state = [], None, "idle"
        em.rebuild_overlay()

    def _open_create_body(self):
        from Views.SolidDialogs import open_create_body
        return open_create_body(self._alignment, parent=self)

    def set_body_overlay(self, data):
        """Show (or with None hide) the projected geometry of a body being made
        on the active alignment (see InfraSolids.Body.overlay_data)."""
        self._scene._body_overlay = data
        if self._alignment is not None:
            self._rebuild_scene()
            QtCore.QTimer.singleShot(30, self._fit_all)

    # -- picking a station with the mouse (like PlanView.pick_station) ----------
    def pick_station(self, alignment, callback, prompt=_tr("Pick a station")):
        """The next click on the profile gives callback(ABSOLUTE station);
        Esc / RMB gives callback(None)."""
        self._cancel_pick(False)
        self._pick = {"callback": callback, "alignment": alignment}
        self._scene._pick_s = None
        self._view.setCursor(Qt.CrossCursor)
        self._view.setFocus(Qt.OtherFocusReason)
        self._status.setText(_tr("  %s: click on the profile  |  Esc = cancel") % prompt)

    def _end_place(self, count):
        self._pick = None
        self._view.setCursor(Qt.ArrowCursor)
        try:
            self._clear_add_preview()
        except AttributeError:
            pass
        self._status.setText(_tr("  %d block(s) inserted") % count)

    def start_place_block(self, blk, alignment, doc=None, source=None, copy=False):
        """Insert block instances in the profile (station + elevation)."""
        from Views.BlockPlacement import PlacementSession
        self._cancel_pick(False)
        session = PlacementSession("profile", blk, alignment, self._view,
                                   doc or App.ActiveDocument,
                                   finished=self._end_place, source=source, copy=copy)
        self._pick = {"callback": lambda v: None, "alignment": alignment, "session": session}
        self._view.setCursor(Qt.CrossCursor)
        self._view.setFocus(Qt.OtherFocusReason)
        self._status.setText(_tr("  Insert block: click = insert, type = exact values, Esc = cancel"))
        return session

    def _cancel_pick(self, notify=True):
        pick, self._pick = self._pick, None
        if pick is not None and pick.get("session") is not None:
            pick["session"].finish()
        self._scene._pick_s = None
        self._view.viewport().update()
        if pick is not None:
            self._view.setCursor(Qt.ArrowCursor)
            if notify:
                pick["callback"](None)

    def _pick_move(self, sx, sy=None):
        sess = self._pick.get("session") if self._pick else None
        if sess is not None:
            wpos = self._view.mapFromScene(QtCore.QPointF(sx, sy or 0.0))
            sess.move(wpos, s=max(0.0, float(sx)), z=-(sy or 0.0) / self._vexag())
            self._scene._pick_s = max(0.0, min(float(self._scene._total), float(sx)))
            self._view.viewport().update()
            return
        self._scene._pick_s = max(0.0, min(float(self._scene._total), float(sx)))
        self._status.setText(_tr("  %s   (s = %.3f)") % (
            self._cm_label(self._scene._pick_s), self._scene._pick_s + float(self._scene._start)))
        self._view.viewport().update()

    def _cm_label(self, local):
        try:
            from InfraAlignment.AlignmentStyle import format_station
            return format_station("PK {pk}+{rest:05.2f}", local + float(self._scene._start))
        except Exception:
            return ""

    def _pick_click(self, sx):
        pick = self._pick
        if pick.get("session") is not None:
            pick["session"].on_click()
            return
        local = max(0.0, min(float(self._scene._total), float(sx)))
        self._pick = None
        self._scene._pick_s = None
        self._view.viewport().update()
        self._view.setCursor(Qt.ArrowCursor)
        pick["callback"](local + float(self._scene._start))

    def preview_handle_pos(self):
        """Widget position of the handle of the preview mark (on the line, at
        the axis elevation), or None."""
        s = self._scene._preview
        if s is None or self._alignment is None:
            return None
        from CrossSection import SectionTools as T
        z = T.axis_elevation(self._alignment, s)
        return self._view.mapFromScene(QPointF(float(s), -(z * self._scene._vexag)))

    def preview_handle_hit(self, pos):
        h = self.preview_handle_pos()
        return h is not None and (pos - h).manhattanLength() <= 12

    def station_at_scene(self, sx, sy):
        """LOCAL station for a scene point: the x coordinate."""
        if self._alignment is None:
            return None
        return max(0.0, min(float(self._scene._total), float(sx)))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        try:
            self._scene.set_preview_height(self._view.viewport().height() / 5.0)
        except Exception:
            pass

    def _on_section_changed(self, event):
        section = event.data.get("section")
        self._active_section = section
        em = self._edit_mode
        if em is not None:
            em.before_rebuild()
        self._scene.highlight_section(section)
        if em is not None and self._editing and self._alignment is not None:
            em.refresh()

    def _on_selection_changed(self, event):
        pass

    def _on_view_reset(self, event):
        self._rebuild_scene()
        self._fit_all()

    # -------------------------------------------------------------------------

    def _toggle_axis_z(self, on):
        self._scene._show_axis_z = bool(on)
        self._rebuild_scene()

    def _toggle_grades(self, on):
        for obj in self._profiles():
            try:
                if "ShowGrades" in obj.PropertiesList and bool(obj.ShowGrades) != bool(on):
                    obj.ShowGrades = bool(on)
            except Exception:
                pass
        self._rebuild_scene()

    def _sync_grades_action(self):
        """The toolbar toggle shows the state of the profiles."""
        try:
            on = any(bool(o.ShowGrades) for o in self._profiles() if "ShowGrades" in o.PropertiesList)
            if not self._profiles():
                return
            self._act_grades.blockSignals(True)
            self._act_grades.setChecked(on)
            self._act_grades.blockSignals(False)
        except Exception:
            pass

    def _toggle_intersections(self, on):
        self._scene._show_intersections = bool(on)
        self._rebuild_scene()

    def _rebuild_scene(self, alignment=None, vexag=None):
        self._sync_grades_action()
        """Redraw the scene; edit handles are removed before and restored
        after (they are scene items)."""
        if alignment is not None:
            self._alignment = alignment
        if self._alignment is not None:
            try:       # older documents: create the development space on demand
                from InfraProfile.ProfileSpace import ensure_profile_space
                ensure_profile_space(self._alignment)
            except Exception:
                pass
        em = self._edit_mode
        if em is not None:
            em.before_rebuild()
        fe = getattr(self, "_fig_edit", None)
        if fe is not None:
            fe.before_rebuild()
            self._fig_host.reload()
            self._scene._figures = self._fig_host.figures() if self._alignment is not None else []
        self._scene.full_rebuild(self._alignment,
                                 self._vexag() if vexag is None else vexag)
        if fe is not None:
            fe.rebuild_overlay()
        if em is not None:
            if self._editing and self._alignment is not None:
                if em.is_active() and em._alignment is self._alignment:
                    em.refresh()
                else:
                    em.set_alignment(self._alignment)
            else:
                em.deactivate()

    # -------------------------------------------------------------------------
    #  Edit mode and profile tools
    # -------------------------------------------------------------------------

    # -------------------------------------------------------------------------
    #  Selection, Tab and the default coordinate system
    # -------------------------------------------------------------------------

    def _profile_selected(self):
        """A profile the user selected: clicked on its line, picked in the
        model tree or by one of its PVI."""
        em = self._edit_mode
        if em is not None and em.selected()[0] is not None:
            return True
        o = self._sel_profile
        if o is None:
            return False
        try:
            o.Name
        except Exception:
            self._sel_profile = None
            return False
        return getattr(o, "ParentAxis", None) is self._alignment

    def select_profile(self, profile):
        self._sel_profile = profile
        try:
            Gui.Selection.clearSelection()
            Gui.Selection.addSelection(profile)
        except Exception:
            pass
        from Views.ViewSyncBus import get_bus
        get_bus().notify_selection([profile], source=self)
        self._sync_kind_combo()

    def clear_selection(self):
        if self._sel_profile is None:
            return
        self._sel_profile = None
        try:
            Gui.Selection.clearSelection()
        except Exception:
            pass
        from Views.ViewSyncBus import get_bus
        get_bus().notify_selection([], source=self)

    def on_tab(self):
        """Tab: with a profile selected it switches Drawing <-> Edit; with
        nothing selected it is left to the coordinate-system cycle."""
        if self._editing:
            self.set_editing(False)
            return True
        if self._profile_selected():
            self.set_editing(True)
            return True
        return False

    def _activated(self):
        """The profile view became the active one: the parent alignment's
        coordinate system."""
        from Views import CoordSystems as CS
        key = ("align:" + self._alignment.Name) if self._alignment is not None else CS.KEY_WORLD
        CS.activate_view(self, key)

    def showEvent(self, event):
        super().showEvent(event)
        self._activated()

    def set_editing(self, on):
        if on and getattr(self, "_fig_on", False):
            self.set_figures_mode(False)
        self._editing = bool(on) and self._alignment is not None
        if self._editing and self._sel_profile is None:
            self._sel_profile = self._current_profile()
        self._tabs.blockSignals(True)
        self._tabs.setCurrentIndex(1 if self._editing else 0)
        self._tabs.setTabEnabled(1, self._alignment is not None)
        self._tabs.blockSignals(False)
        self._panel.setVisible(self._editing)
        self._lbl_mode.setText(_tr("Mode: EDIT") if self._editing else _tr("Mode: DRAWING"))
        self._rebuild_scene()
        self._sync_kind_combo()
        if self._editing:
            self._view.setFocus(Qt.OtherFocusReason)
        elif self._edit_mode is not None:
            self._edit_mode._persistent = False

    def _current_profile(self):
        """The profile being edited: the one with the selected PVI, else the
        only profile of the alignment."""
        obj, _ = self._edit_mode.selected() if self._edit_mode else (None, None)
        if obj is not None:
            return obj
        sel = self._sel_profile          # clicked on its line / picked in the tree
        if sel is not None:
            try:
                sel.Name
                if getattr(sel, "ParentAxis", None) is self._alignment:
                    return sel
            except Exception:
                self._sel_profile = None
        found = self._profiles()
        return found[0] if len(found) == 1 else None

    def _profile_for_dialog(self):
        """The profile a dialog is about: the selected one; with several
        profiles and none selected the user is asked."""
        prof = self._current_profile()
        if prof is not None:
            return prof
        found = self._profiles()
        if not found:
            return None
        names = [o.Label for o in found]
        name, ok = QtWidgets.QInputDialog.getItem(self, _tr("Profile"), _tr("Which profile?"), names, 0, False)
        return found[names.index(name)] if ok else None

    def _profiles(self):
        doc = App.ActiveDocument
        if doc is None or self._alignment is None:
            return []
        return [o for o in doc.Objects if _is_profile_obj(o)
                and getattr(o, "ParentAxis", None) is self._alignment]

    def open_table_dialog(self, profile=None):
        """The table view of a profile (one window per profile)."""
        profile = profile or self._profile_for_dialog()
        if profile is None:
            self._status.setText(_tr("There is no profile yet - create one first."))
            return None
        from Views.ProfileTable import ProfileTableDialog
        if not hasattr(self, "_table_dialogs"):
            self._table_dialogs = {}
        dlg = self._table_dialogs.get(profile.Name)
        try:
            if dlg is not None and dlg.isVisible():
                dlg.raise_()
                dlg.activateWindow()
                return dlg
        except RuntimeError:
            pass
        dlg = ProfileTableDialog(profile, profile_view=self, parent=self)
        dlg.setAttribute(Qt.WA_DeleteOnClose)
        self._table_dialogs[profile.Name] = dlg
        dlg.show()
        return dlg

    def open_style_dialog(self, profile=None):
        profile = profile or self._profile_for_dialog()
        if profile is None:
            self._status.setText(_tr("There is no profile yet - create one first."))
            return None
        from Views.ProfileStyleDialog import ProfileStyleDialog
        self._style_dialog = ProfileStyleDialog(profile, parent=self)
        self._style_dialog.show()
        return self._style_dialog

    def _panel_kind(self):
        return self._panel._kind.currentText() if hasattr(self, "_panel") else "Function"

    def _create_profile(self, kind):
        """A new empty profile of `kind` on the active alignment."""
        from InfraProfile.ProfileFeature import make_profile
        from InfraProfile.ProfileViewProvider import attach_view_provider
        obj = make_profile(self._alignment, name="Profile")
        from Views.NewObjectDialogs import default_label, _is_profile
        obj.Label = default_label(self._alignment.Document, "Profile",
                                  lambda o: _is_profile(o) and o is not obj)
        obj.ProfileKind = kind
        attach_view_provider(obj)
        App.ActiveDocument.recompute()
        self._sync_kind_combo()
        return obj

    def _new_profile(self):
        if self._alignment is None:
            return
        from Views.NewObjectDialogs import ask_profile
        asked = ask_profile(self._alignment, parent=self)
        if asked is None:
            return
        label, kind, _elev = asked
        from InfraProfile.ProfileFeature import make_profile
        from InfraProfile.ProfileViewProvider import attach_view_provider
        obj = make_profile(self._alignment, name="Profile")
        obj.Label = label
        obj.ProfileKind = kind
        attach_view_provider(obj)
        App.ActiveDocument.recompute()
        if not self._editing:
            self.set_editing(True)
        self._edit_mode.begin_add(obj)

    def _add_points(self):
        obj = self._current_profile()
        if obj is None:
            self._status.setText(_tr("Select a PVI of a profile first (or create a new profile)."))
            return
        self._edit_mode.begin_add(obj)

    def _curve(self, kind):
        if self._edit_mode is None or self._edit_mode.selected()[0] is None:
            self._status.setText(_tr("Select a PVI first (click it), then choose a curve."))
            return
        self._status.setText(self._edit_mode.apply_curve(kind))

    def _remove_curve(self):
        if self._edit_mode is not None:
            self._status.setText(self._edit_mode.remove_curve())

    def _on_kind_changed(self, text):
        obj = self._current_profile()
        if obj is None or obj.ProfileKind == text:
            return
        obj.ProfileKind = text
        App.ActiveDocument.recompute()

    def _sync_kind_combo(self):
        obj = self._current_profile()
        if hasattr(self, "_panel"):
            self._panel.set_profile_name(obj.Label if obj is not None else "")
            if obj is not None:
                self._panel.set_kind(obj.ProfileKind)

    def _load_alignment(self, alignment):
        self._alignment = alignment
        self._rebuild_scene(alignment)
        if hasattr(self, "_axis_selector"):
            self._axis_selector.refresh()
        QtCore.QTimer.singleShot(50, self._initial_view)

    def _content_rect(self):
        """Scene rectangle of what the view is about: the alignment length in
        x, the elevations of its profiles in y. Computed from the PVI, not
        from the scene items (texts that keep their pixel size would inflate
        the bounding rectangle and shift the centre)."""
        total = float(getattr(self._scene, "_total", 0.0))
        zs = []
        for obj in self._profiles():
            try:
                zs.extend(float(p.y) for p in obj.PVIPoints)
            except Exception:
                pass
        if self._alignment is not None and not zs:
            zs = [float(p.z) for p in self._alignment.Points] or [0.0]
        if not zs:
            zs = [0.0]
        vex = self._vexag()
        y0, y1 = -(max(zs) * vex), -(min(zs) * vex)
        if y1 - y0 < 1e-6:
            y0, y1 = y0 - 5.0 * vex, y1 + 5.0 * vex
        return QRectF(0.0, y0, max(total, 1.0), y1 - y0)

    def _initial_view(self):
        """First time: the default scales (1:100 / 1:100) centred on the
        alignment and its profiles; later loads keep the scale and only bring
        the content into view when it is off screen."""
        rect = self._content_rect()
        centre = rect.center()
        if not self._scale_default_done:
            self._scale_default_done = True
            self._scale.apply_defaults(centre=centre)
            return
        visible = self._view.mapToScene(self._view.viewport().rect()).boundingRect()
        if not visible.intersects(rect):
            self._view.centerOn(centre)

    def _fit_all(self):
        rect = self._content_rect()
        m = max(rect.width() * 0.05, rect.height() * 0.15, 5.0)
        rect = rect.adjusted(-m, -m * 3, m, m * 3)
        self._scale.fit_rect(rect)

    def _vexag(self):
        return self._spin_vexag.value()

    def _on_vexag_changed(self, val):
        if self._alignment:
            self._rebuild_scene(vexag=val)
            self._annot.convert_now()
            self._annot.refresh()
            QtCore.QTimer.singleShot(30, self._fit_all)

    def _on_cursor_moved(self, scene_x, scene_y):
        """scene_x = station s, scene_y = display z (apply vexag inverse)."""
        s   = scene_x
        z   = -scene_y / self._vexag()   # invert display scale and flip Y

        import InfraUnits as U
        u = U.length_unit()
        text = "  s: %s %s" % (U.fmt_length(s, 2), u)
        if self._alignment and len(self._alignment.Points) >= 2:
            try:
                from CoordinateManager.CoordinateManager import CoordinateManager
                cm    = CoordinateManager(self._alignment)
                label = cm.station_label(max(0.0, s))
                text  = "  %s   s: %s %s   z: %s %s" % (label, U.fmt_length(s, 2), u, U.fmt_length(z), u)
                from Views.CoordSystems import describe_point
                text += "   |   " + describe_point(
                    cm.station_to_world(max(0.0, s), 0.0, z))
            except Exception:
                pass
        self._status.setText(text)


# -------------------------------------------------------------------------
#  ProfileScene
# -------------------------------------------------------------------------

class ProfileScene(QtWidgets.QGraphicsScene):
    """
    Scene for profile view.
    X axis = station s (meters)
    Y axis = elevation z * vexag (negated for Qt: up = negative Y in scene)
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setBackgroundBrush(QBrush(COLOR_BG))
        # Fixed huge scene rect: the view pans freely (middle button)
        self.setSceneRect(-1e6, -1e6, 2e6, 2e6)

        self._layer_grid     = self.createItemGroup([])
        self._layer_grade    = self.createItemGroup([])
        self._layer_sections = self.createItemGroup([])
        self._layer_labels   = self.createItemGroup([])

        self._show_grid     = True
        self._total         = 0.0      # alignment length (m), for the view's grid
        self._start         = 0.0      # StartStation (m)
        self._show_axis_z   = False
        self._show_sections = True
        self._alignment     = None
        self._vexag         = 10.0
        self._figures       = []       # figures of the development space (see ProfileFigures)
        self._figure_items  = []
        self._figure_selected = None
        self._pick_s        = None     # LOCAL station under the cursor while picking
        self._preview       = None     # LOCAL station of the section preview
        self._preview_px    = 120.0    # its height: 1/5 of the widget height
        self._preview_items = []
        self._drag_items    = []
        self._body_overlay  = None     # Body.overlay_data: projected profiles + contours

    # -------------------------------------------------------------------------

    def full_rebuild(self, alignment, vexag=10.0):
        self._alignment = alignment
        self._vexag     = vexag
        self.clear()
        self.setSceneRect(-1e6, -1e6, 2e6, 2e6)

        self._layer_grid     = self.createItemGroup([])
        self._layer_grade    = self.createItemGroup([])
        self._layer_sections = self.createItemGroup([])
        self._layer_labels   = self.createItemGroup([])
        self._layer_profiles = self.createItemGroup([])

        if alignment is None or len(alignment.Points) < 2:
            self._draw_empty_hint()
            return

        from CoordinateManager.CoordinateManager import CoordinateManager
        self._cm = CoordinateManager(alignment)
        self._total = float(self._cm.total_length())
        self._start = float(self._cm.start_station())

        self._draw_grid()
        self._draw_grade_line()
        self._draw_intersections()
        self._draw_profiles()
        self._draw_body_overlay()
        self._draw_section_markers()
        self._preview_items = []
        self._drag_items = []
        self._redraw_preview()
        self._figure_items = []
        self.set_figures(self._figures, self._figure_selected)

    # -------------------------------------------------------------------------
    #  Grid
    # -------------------------------------------------------------------------

    def _draw_grid(self):
        # The grid and the rulers are painted by ProfileGraphicsView now:
        # infinite vertically, limited to the alignment length horizontally,
        # with the elevations along the side edges and the distances along
        # the top and bottom edges (see drawBackground / paintEvent there).
        return

        total = self._cm.total_length()

        # Collect Z values to determine elevation range
        pts = self._alignment.Points
        zs  = [p.z for p in pts] if pts else [0.0]
        z_min = min(zs) - 2.0
        z_max = max(zs) + 2.0

        # Display range with vexag
        y_min = -(z_max * self._vexag)
        y_max = -(z_min * self._vexag)

        pen_minor = QPen(COLOR_GRID, 0.5)
        pen_minor.setCosmetic(True)
        pen_major = QPen(COLOR_GRID_MAJOR, 1.0)
        pen_major.setCosmetic(True)

        # Vertical grid lines (station)
        s = 0.0
        while s <= total + 1.0:
            pen = pen_major if (round(s) % int(GRID_S_STEP) == 0) else pen_minor
            line = self.addLine(s, y_min, s, y_max, pen)
            line.setZValue(0)
            self._layer_grid.addToGroup(line)
            s += GRID_S_STEP / 10.0   # minor every 10m

        # Horizontal grid lines (elevation)
        z_step = self._auto_z_step(z_min, z_max)
        z = _round_to(z_min, z_step)
        while z <= z_max + z_step:
            y    = -(z * self._vexag)
            pen  = pen_major if (round(z / z_step) % 5 == 0) else pen_minor
            line = self.addLine(0, y, total, y, pen)
            line.setZValue(0)
            self._layer_grid.addToGroup(line)

            # Elevation label on left axis
            lbl = self.addSimpleText("%.1f" % z, QFont("Arial", 0))
            lbl.setBrush(QBrush(COLOR_ELEV_LABEL))
            lbl.setPos(-20, y - 4)
            lbl.setFlag(
                QtWidgets.QGraphicsItem.ItemIgnoresTransformations, True
            )
            lbl.setZValue(5)
            self._layer_labels.addToGroup(lbl)

            z += z_step

        # Zero elevation line (bold)
        y0   = 0.0
        pen0 = QPen(COLOR_ZERO_LINE, 1.5)
        pen0.setCosmetic(True)
        pen0.setStyle(Qt.DashLine)
        line0 = self.addLine(0, y0, total, y0, pen0)
        line0.setZValue(1)
        self._layer_grid.addToGroup(line0)

    def _auto_z_step(self, z_min, z_max):
        """Pick a readable elevation grid step based on the Z range."""
        z_range = max(z_max - z_min, 0.1)
        for step in [0.1, 0.25, 0.5, 1.0, 2.0, 5.0, 10.0, 25.0, 50.0, 100.0]:
            if z_range / step <= 20:
                return step
        return 100.0

    # -------------------------------------------------------------------------
    #  Grade line
    # -------------------------------------------------------------------------

    def _draw_grade_line(self):
        """
        Draw the alignment grade line: polyline of (station, z) points.
        Each vertex of the alignment is projected to its station s and
        its world Z value.
        """
        pts   = self._alignment.Points
        # This line is the Z coordinate of the alignment's own vertices (the
        # axis in space), NOT a profile. For a plan-only alignment every Z is
        # 0 and it would show as a flat "profile" at elevation 0, so it is
        # drawn only when it carries information or when asked for.
        if not self._show_axis_z and not any(abs(p.z) > 1e-9 for p in pts):
            return
        is_route = (self._alignment.AlignmentType == "Route")
        color = COLOR_GRADE_ROUTE if is_route else COLOR_GRADE_STRUCT

        pen = QPen(color, GRADE_WIDTH)
        pen.setCosmetic(True)

        # Build (s, z) pairs for each vertex
        sz_pairs = self._build_sz_pairs()

        if len(sz_pairs) < 2:
            return

        # Draw segments
        for i in range(len(sz_pairs) - 1):
            s1, z1 = sz_pairs[i]
            s2, z2 = sz_pairs[i + 1]
            y1 = -(z1 * self._vexag)
            y2 = -(z2 * self._vexag)
            line = self.addLine(s1, y1, s2, y2, pen)
            line.setZValue(10)
            self._layer_grade.addToGroup(line)

        # Draw vertex dots
        pen_pt   = QPen(color, 1)
        pen_pt.setCosmetic(True)
        brush_pt = QBrush(color)
        r = 1.5

        for s, z in sz_pairs:
            y = -(z * self._vexag)
            dot = self.addEllipse(s - r, y - r, r * 2, r * 2, pen_pt, brush_pt)
            dot.setZValue(11)
            self._layer_grade.addToGroup(dot)

        # Station labels along bottom
        for s, z in sz_pairs:
            label = self._cm.station_label(s)
            lbl   = self.addSimpleText(label, QFont("Arial", 0))
            lbl.setBrush(QBrush(COLOR_LABEL))
            y_bottom = -(min(z for _, z in sz_pairs) * self._vexag) + 4
            lbl.setPos(s - 10, y_bottom)
            lbl.setFlag(
                QtWidgets.QGraphicsItem.ItemIgnoresTransformations, True
            )
            lbl.setZValue(20)
            self._layer_labels.addToGroup(lbl)

        # Elevation annotations at each vertex
        for s, z in sz_pairs:
            y   = -(z * self._vexag)
            lbl = self.addSimpleText("z=%.2f" % z, QFont("Arial", 0))
            lbl.setBrush(QBrush(color))
            lbl.setPos(s + 1, y - 12)
            lbl.setFlag(
                QtWidgets.QGraphicsItem.ItemIgnoresTransformations, True
            )
            lbl.setZValue(20)
            self._layer_labels.addToGroup(lbl)

    def _build_sz_pairs(self):
        """
        Build list of (station, z) for each alignment vertex.
        Station is accumulated distance from start.
        """
        pts   = self._alignment.Points
        pairs = []
        dist  = 0.0

        for i, pt in enumerate(pts):
            pairs.append((dist, pt.z))
            if i < len(pts) - 1:
                p1  = pts[i]
                p2  = pts[i + 1]
                seg = App.Vector(p2.x - p1.x, p2.y - p1.y, p2.z - p1.z)
                dist += math.sqrt(seg.x**2 + seg.y**2 + seg.z**2)

        return pairs
    
    # -------------------------------------------------------------------------
    #  Profile objects (design lines built from PVI / Elements)
    # -------------------------------------------------------------------------

    def _draw_intersections(self):
        """Curves where model objects cut the development space (sheet)."""
        from InfraProfile.ProfileSpace import find_space, intersections
        if self._alignment is None or not getattr(self, "_show_intersections", True):
            return
        sp = find_space(self._alignment)
        if sp is None or not sp.ShowIntersections:
            return
        try:
            found = intersections(sp)
        except Exception as e:
            App.Console.PrintWarning("[ProfileView] intersections: %s\n" % str(e))
            return
        pen = QPen(QColor(120, 120, 120), 1.2)
        pen.setCosmetic(True)
        for entry in found:
            for line in entry["polylines"]:
                path = QPainterPath()
                for i, (s, z) in enumerate(line):
                    y = -(z * self._vexag)
                    if i == 0:
                        path.moveTo(s, y)
                    else:
                        path.lineTo(s, y)
                item = self.addPath(path, pen)
                item.setZValue(9)
                item.setToolTip(entry["label"])
                self._layer_profiles.addToGroup(item)

    def _draw_body_overlay(self):
        """While a body is being made on this axis: the profiles of the parent
        alignment seen from the axis (dashed, translucent) and the figures of
        the section as vertical lines at the station of the section."""
        ov = getattr(self, "_body_overlay", None)
        if not ov or self._alignment is None or ov.get("axis") != self._alignment.Name:
            return
        pen = QPen(QColor(90, 90, 90, 130), 1.5)
        pen.setCosmetic(True)
        pen.setStyle(Qt.DashLine)
        for pr in ov.get("projected", []):
            poly = QPainterPath()
            for i, (s, z) in enumerate(pr["pts"]):
                if i == 0:
                    poly.moveTo(s, -(z * self._vexag))
                else:
                    poly.lineTo(s, -(z * self._vexag))
            item = self.addPath(poly, pen)
            item.setZValue(11)
        cpen = QPen(QColor(200, 60, 0, 190), 3.0)
        cpen.setCosmetic(True)
        tpen = QPen(QColor(0, 120, 200, 220), 5.0)
        tpen.setCosmetic(True)
        for c in ov.get("contours", []):
            item = self.addLine(c["s"], -(c["z_lo"] * self._vexag), c["s"], -(c["z_hi"] * self._vexag), cpen)
            item.setZValue(12)
            if c.get("touch"):
                lo, hi = c["touch"]
                t = self.addLine(c["s"], -(lo * self._vexag), c["s"], -(hi * self._vexag), tpen)
                t.setZValue(12)

    def _draw_profiles(self):
        """Draw every Profile object whose ParentAxis is the active alignment:
        the planar chain (grades, curves, transition curves, vertical jumps)
        sampled finely, plus the PVI dots."""
        import FreeCAD as App
        doc = App.ActiveDocument
        if doc is None or self._alignment is None:
            return
        for obj in doc.Objects:
            if not _is_profile_obj(obj):
                continue
            if getattr(obj, "ParentAxis", None) is not self._alignment:
                continue
            self._draw_one_profile(obj)

    def _label(self, text, x, y, d, default_color, line_angle=0.0):
        """A text next to the point (x, y) (scene units): font, colour, angle
        (against the sheet or the profile line), offset in pixels and side
        come from the detail record `d`. The text keeps its size at any zoom."""
        from InfraProfile.ProfileStyle import text_rotation
        font = QFont(d["font"])
        font.setPointSizeF(d["font_size"])
        font.setBold(d["bold"])
        font.setItalic(d["italic"])
        font.setUnderline(d["underline"])
        item = self.addSimpleText(text, font)
        col = d["text_color"]
        color = QColor(int(col[0] * 255), int(col[1] * 255), int(col[2] * 255)) \
            if col is not None else default_color
        item.setBrush(QBrush(color))
        item.setFlag(QtWidgets.QGraphicsItem.ItemIgnoresTransformations, True)
        item.setPos(x, y)
        rot = text_rotation(line_angle, d["angle"], d["angle_ref"])
        rect = item.boundingRect()
        w, h = rect.width(), rect.height()
        sign = 1.0 if d["text_side"] == "Above" else -1.0
        dist = d["text_offset"] + h / 2.0
        th = math.radians(rot)
        vx, vy = 0.0, -sign * dist
        ox = vx * math.cos(th) - vy * math.sin(th)
        oy = vx * math.sin(th) + vy * math.cos(th)
        tr = QTransform()
        tr.translate(ox, oy)
        tr.rotate(rot)
        tr.translate(-w / 2.0, -h / 2.0)
        item.setTransform(tr)
        item.setZValue(22)
        # setParentItem, not addToGroup: addToGroup bakes the translation of the
        # transform (pixels) into the item position (scene units)
        item.setParentItem(self._layer_labels)
        return item

    def _draw_one_profile(self, obj):
        """Draw a single Profile object: design line, PVI marks and the texts
        (elevations, grades, stations, curve data) of its style."""
        import json
        from InfraProfile import ProfileStyle as PS
        from InfraProfile import ProfileTable as PT
        from InfraProfile import ProfileGeometry as G
        pvi = list(obj.PVIPoints)
        if len(pvi) < 2:
            return
        try:
            chain = obj.Proxy.chain(obj)
            pieces = G.sample_pieces(chain, 1.0)
        except Exception as e:
            App.Console.PrintWarning("[ProfileView] chain error: %s" % str(e) + chr(10))
            return

        style = PS.read_style(obj)
        r, g, b = style["LineColor"]
        color = QColor(int(round(r * 255)), int(round(g * 255)), int(round(b * 255)))
        pen = QPen(color, style["LineWidth"])
        pen.setCosmetic(True)
        pen.setStyle({"Solid": Qt.SolidLine, "Dash": Qt.DashLine, "Dot": Qt.DotLine,
                      "DashDot": Qt.DashDotLine}.get(style["LineStyle"], Qt.SolidLine))
        for path in pieces:             # a deleted figure leaves a break
            poly = QPainterPath()
            for i, (s, z) in enumerate(path):
                y = -(z * self._vexag)
                if i == 0:
                    poly.moveTo(s, y)
                else:
                    poly.lineTo(s, y)
            item = self.addPath(poly, pen)
            item.setZValue(13)
            item.setData(1, obj.Name)          # click = select this profile
            self._layer_profiles.addToGroup(item)

        dark = color.darker(150)
        if style["ShowPVI"]:
            pen_pt = QPen(dark, 1)
            pen_pt.setCosmetic(True)
            brush_pt = QBrush(dark)
            r_px = max(style["PVISize"], 1.0) / 2.0
            for p in pvi:
                dot = QtWidgets.QGraphicsEllipseItem(-r_px, -r_px, 2 * r_px, 2 * r_px)
                dot.setFlag(QtWidgets.QGraphicsItem.ItemIgnoresTransformations, True)
                dot.setPen(pen_pt)
                dot.setBrush(brush_pt)
                dot.setPos(float(p.x), -(float(p.y) * self._vexag))
                dot.setZValue(14)
                self.addItem(dot)
                self._layer_profiles.addToGroup(dot)

        det = style["detail"]
        try:
            start = float(obj.ParentAxis.StartStation)
        except Exception:
            start = 0.0
        try:
            curves = json.loads(obj.PVICurves) if obj.PVICurves else {}
        except Exception:
            curves = {}
        pts = G.normalize_points(pvi, obj.ProfileKind)
        rows = PT.rows_from_model(pts, curves)
        comp = PT.computed_columns(rows)

        # elevations and stations at the PVI
        for i, (s, z) in enumerate(pts):
            x, y = s, -(z * self._vexag)
            if style["ShowElevations"]:
                self._label(PS.elevation_text(style, z, s, s + start), x, y,
                            det["elevation"], dark)
            if style["ShowStations"]:
                self._label(PS.station_text(style, s + start), x, y,
                            det["station"], dark)

        # grades on the tangents
        if style["ShowGrades"]:
            for e in chain:
                if e.element_type != "Line":
                    continue
                p0, p1 = e.point_at(0.0), e.point_at(e.length)
                ds = p1.x - p0.x
                if abs(ds) < 1e-6:
                    continue
                grade = (p1.y - p0.y) / ds
                mx, mz = (p0.x + p1.x) / 2.0, (p0.y + p1.y) / 2.0
                ang = math.degrees(math.atan2((p1.y - p0.y) * self._vexag, ds))
                self._label(PS.grade_text(style, grade), mx, -(mz * self._vexag),
                            det["grade"], dark, line_angle=ang)

        # curve data at the middle of every vertical curve
        if style["ShowCurveData"]:
            groups = {}
            for e in chain:
                pi = getattr(e, "pi_index", None)
                if pi is not None and e.element_type != "Line":
                    groups.setdefault(pi, []).append(e)
            for idx, group in groups.items():
                if idx >= len(rows):
                    continue
                kind = rows[idx]["curve"]
                if kind == PT.CURVE_NONE:
                    continue
                total = sum(e.length for e in group)
                acc, mid = 0.0, None
                for e in group:
                    if acc + e.length >= total / 2.0:
                        mid = e.point_at(total / 2.0 - acc)
                        break
                    acc += e.length
                if mid is None:
                    continue
                c = comp[idx]
                text = PS.curve_text(
                    style, "Parabola" if kind == "Parabola" else ("Curve" if kind == "Arc" else "Transition"),
                    length=c["curve_length"] or 0.0, radius=rows[idx]["radius"],
                    k=c["k"], tangent=c["tangent"], a=c["a"])
                self._label(text, mid.x, -(mid.y * self._vexag), det["curve"], dark)

    # -------------------------------------------------------------------------
    #  Section markers
    # -------------------------------------------------------------------------

    def _draw_section_markers(self):
        """Draw vertical lines at each cross section station."""
        if not self._show_sections:
            return

        doc = App.ActiveDocument
        if doc is None:
            return

        alignment = self._alignment
        for obj in doc.Objects:
            if (hasattr(obj, "Proxy") and
                    getattr(obj.Proxy, "PROXY_TYPE", "") == "CrossSectionFeature" and
                    obj.ParentAlignment is not None and
                    obj.ParentAlignment.Name == alignment.Name):
                self._draw_one_section(obj, active=False)

    def _draw_one_section(self, section_obj, active=False, station=None, temp=False,
                          bounds=None):
        """The mark of a DEFINED cross section on the profile: a vertical line
        from its lower to its upper boundary in the section's own style, head
        symbols (looking ahead = to the right) and a label. `station` (local)
        overrides the section's station while it is dragged. Returns the items."""
        from CrossSection import SectionStyle as SS
        from Views import SectionMarks as SM
        items = []
        try:
            style = SS.read_style(section_obj)
            if not style["ShowOnProfile"] and not temp:
                return items
            s = float(section_obj.Station) if station is None else float(station)
            z0, z1 = float(section_obj.ZMin), float(section_obj.ZMax)
            if bounds is not None:
                z0, z1 = bounds[2], bounds[3]
                style = dict(style, ProfileExtent="Bounds")
            zb, zt = SS.profile_extent(style, z0, z1)
            e = self._vexag
            y_top, y_bottom = -(zt * e), -(zb * e)

            line = self.addLine(s, y_top, s, y_bottom, SM.style_pen(style, active))
            line.setZValue(15 if active else 12)
            line.setData(0, section_obj.Name)
            self._layer_sections.addToGroup(line)
            items.append(line)
            for hy in (y_top, y_bottom):
                h = SM.head_item(self, self._layer_sections, style, s, hy, 1.0, 0.0)
                if h is not None:
                    h.setData(0, section_obj.Name)
                    items.append(h)
            text = SS.label_text(style, section_obj.Label, s + self._start)
            lbl = SM.label_item(self, self._layer_labels, text, style, s, y_top)
            if lbl is not None:
                items.append(lbl)
            if active:      # the active section: handles at both ends set its height
                items.append(SM.bound_handle(self, self._layer_sections, section_obj.Name, "top", s, y_top))
                items.append(SM.bound_handle(self, self._layer_sections, section_obj.Name, "bottom", s, y_bottom))
        except Exception as e:
            App.Console.PrintWarning(
                "[ProfileView] Section marker error: %s\n" % str(e)
            )
        return items

    # -- the preview mark (analysis only) --------------------------------------
    def set_preview(self, alignment, station):
        """The Section View previews a LOCAL station (None = hide)."""
        if alignment is None or alignment is not self._alignment:
            return
        self._preview = None if station is None else float(station)
        self._redraw_preview()

    def set_preview_height(self, px):
        self._preview_px = max(float(px), 10.0)
        self._redraw_preview()

    def set_figures(self, figures, selected=None):
        from Views.ProfileFigures import scene_set_figures
        scene_set_figures(self, figures or [], selected)

    def _redraw_preview(self):
        """The preview mark is painted by the graphics view (see
        ProfileGraphicsView._paint_preview): a dashed line through the WHOLE
        height of the widget; here the view only has to repaint."""
        for v in self.views():
            v.viewport().update()

    # -- dragging a section ------------------------------------------------------
    def draw_drag_mark(self, section_obj, station, bounds=None):
        self.clear_drag_mark()
        self._drag_items = self._draw_one_section(section_obj, active=True,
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
    #  Incremental updates
    # -------------------------------------------------------------------------

    def highlight_section(self, section_obj):
        """Highlight active section, rebuild section layer."""
        self.full_rebuild(self._alignment, self._vexag)
        if section_obj is not None:
            self._draw_one_section(section_obj, active=True)

    def set_grid_visible(self, visible):
        self._show_grid = visible
        self._layer_grid.setVisible(visible)

    def set_sections_visible(self, visible):
        self._show_sections = visible
        self._layer_sections.setVisible(visible)

    def _draw_empty_hint(self):
        font = QFont("Arial", 14)
        text = self.addText(
            _tr("No alignment loaded.\nSelect an InfraAlignment."), font
        )
        text.setDefaultTextColor(QColor(180, 180, 180))
        text.setPos(0, -20)


def _is_profile_obj(obj):
    """True if obj is a Profile feature (checked via proxy PROXY_TYPE)."""
    return (
        hasattr(obj, "Proxy") and
        getattr(obj.Proxy, "PROXY_TYPE", "") == "ProfileFeature"
    )


# -------------------------------------------------------------------------
#  ProfileGraphicsView
# -------------------------------------------------------------------------

class ProfileGraphicsView(QtWidgets.QGraphicsView):
    """
    QGraphicsView for profile:
      - Wheel zoom (independent H/V with Ctrl)
      - Middle button pan
      - Cursor coord signal
      - Click to activate section
    """

    coord_changed = QtCore.Signal(float, float)

    # grid and rulers (painted here, not in the scene)
    show_grid = True
    show_elevation_labels = True
    show_distance_labels = True

    def set_grid(self, on):
        self.show_grid = bool(on)
        self.viewport().update()

    def set_elevation_labels(self, on):
        self.show_elevation_labels = bool(on)
        self.viewport().update()

    def set_distance_labels(self, on):
        self.show_distance_labels = bool(on)
        self.viewport().update()

    def _geom(self):
        """(length m, exaggeration, start station m, px per metre horizontally,
        px per metre of elevation) of the current view."""
        sc = self.scene()
        length = float(getattr(sc, "_total", 0.0))
        vex = float(getattr(sc, "_vexag", 1.0))
        start = float(getattr(sc, "_start", 0.0))
        t = self.transform()
        return length, vex, start, abs(t.m11()), abs(t.m22()) * vex

    @staticmethod
    def _step_for(px_per_unit, min_px):
        """Smallest nice step (display units) that is at least min_px wide."""
        import InfraUnits as U
        for st in U.nice_steps():
            if st * px_per_unit >= min_px:
                return st
        return U.nice_steps()[-1]

    @staticmethod
    def _multiples(lo, hi, step, limit=3000):
        """Multiples of `step` in [lo, hi]."""
        import math
        out = []
        k = math.ceil(lo / step - 1e-9)
        while k * step <= hi + 1e-9 and len(out) < limit:
            out.append(k * step)
            k += 1
        return out

    def _grid_steps(self):
        """(major_station, minor_station or None, major_z, minor_z or None)
        in DISPLAY units."""
        import InfraUnits as U
        length, vex, start, sx, sy = self._geom()
        k = U.length_factor()
        ms = self._step_for(sx / k, 90.0) if sx > 0 else 100.0
        mz = self._step_for(sy / k, 50.0) if sy > 0 else 1.0
        mins = ms / 5.0 if sx > 0 and ms / 5.0 * sx / k >= 14.0 else None
        minz = mz / 5.0 if sy > 0 and mz / 5.0 * sy / k >= 12.0 else None
        return ms, mins, mz, minz

    def drawBackground(self, painter, rect):
        super().drawBackground(painter, rect)
        if not self.show_grid:
            return
        import InfraUnits as U
        length, vex, start, sx, sy = self._geom()
        if length <= 0 or sx <= 0 or sy <= 0 or vex <= 0:
            return
        k = U.length_factor()
        x0, x1 = max(rect.left(), 0.0), min(rect.right(), length)
        ms, mins, mz, minz = self._grid_steps()
        painter.save()
        minor = QPen(COLOR_GRID, 0)
        major = QPen(COLOR_GRID_MAJOR, 0)
        edge = QPen(QColor(120, 120, 120), 0)
        top, bottom = rect.top(), rect.bottom()
        if x1 >= x0:
            # vertical lines: stations, infinite vertically, only within the alignment
            for step, pen in ((mins, minor), (ms, major)):
                if not step:
                    continue
                painter.setPen(pen)
                for v in self._multiples((start + x0) * k, (start + x1) * k, step):
                    x = v / k - start
                    painter.drawLine(QPointF(x, top), QPointF(x, bottom))
            # horizontal lines: elevations, only between the alignment's ends
            z_lo = -bottom / vex * k
            z_hi = -top / vex * k
            for step, pen in ((minz, minor), (mz, major)):
                if not step:
                    continue
                painter.setPen(pen)
                for v in self._multiples(z_lo, z_hi, step):
                    y = -(v / k) * vex
                    painter.drawLine(QPointF(x0, y), QPointF(x1, y))
        # the ends of the alignment
        painter.setPen(edge)
        if rect.left() <= 0 <= rect.right():
            painter.drawLine(QPointF(0, top), QPointF(0, bottom))
        if rect.left() <= length <= rect.right():
            painter.drawLine(QPointF(length, top), QPointF(length, bottom))
        painter.restore()

    def ruler_values(self):
        """What the rulers show: {"stations": [(value, screen_x)], "elevations":
        [(value, screen_y)], "station_step", "elevation_step"} - values in the
        document's unit. Stations only inside the alignment."""
        import InfraUnits as U
        length, vex, start, sx, sy = self._geom()
        out = {"stations": [], "elevations": [], "station_step": None, "elevation_step": None}
        if length <= 0 or sx <= 0 or sy <= 0 or vex <= 0:
            return out
        k = U.length_factor()
        vp = self.viewport()
        w, h = vp.width(), vp.height()
        ms, _mins, mz, _minz = self._grid_steps()
        out["station_step"], out["elevation_step"] = ms, mz
        lo = max(0.0, self.mapToScene(0, 0).x())
        hi = min(length, self.mapToScene(w, 0).x())
        if hi >= lo:
            for v in self._multiples((start + lo) * k, (start + hi) * k, ms):
                out["stations"].append((v, self.mapFromScene(QPointF(v / k - start, 0)).x()))
        z_lo = -self.mapToScene(0, h).y() / vex * k
        z_hi = -self.mapToScene(0, 0).y() / vex * k
        for v in self._multiples(z_lo, z_hi, mz):
            out["elevations"].append((v, self.mapFromScene(QPointF(0, -(v / k) * vex)).y()))
        return out

    def _paint_preview(self):
        """The section preview: a dashed line through the whole widget at its
        station, with the station written next to it."""
        sc = self.scene()
        s = getattr(sc, "_preview", None)
        if s is None:
            return
        from Views import SectionMarks as SM
        import InfraAlignment.AlignmentStyle as AS
        vp = self.viewport()
        w, h = vp.width(), vp.height()
        x = self.mapFromScene(QPointF(float(s), 0.0)).x()
        if x < -50 or x > w + 50:
            return
        p = QtGui.QPainter(vp)
        pen = QPen(SM.COLOR_PREVIEW, 1.6)
        pen.setStyle(Qt.DashLine)
        p.setPen(pen)
        p.drawLine(x, 0, x, h)
        text = AS.format_station("PK {pk}+{rest:05.2f}", float(s) + float(getattr(sc, "_start", 0.0)))
        font = QFont("Arial")
        font.setPointSizeF(9.0)
        font.setBold(True)
        p.setFont(font)
        fm = p.fontMetrics()
        tw = fm.horizontalAdvance(text) + 8
        ty = fm.height() + 8 + 18           # below the distance ruler band
        p.fillRect(int(x + 3), ty - fm.ascent() - 2, tw, fm.height() + 4, QColor(255, 255, 255, 215))
        p.setPen(SM.COLOR_PREVIEW)
        p.drawText(int(x + 7), ty, text)
        # the handle: drag it sideways to move the preview
        owner = self.parent()
        hp = owner.preview_handle_pos() if hasattr(owner, "preview_handle_pos") else None
        if hp is not None:
            p.setPen(QPen(SM.COLOR_PREVIEW, 1.6))
            p.setBrush(QColor(210, 225, 255))
            path = QtGui.QPainterPath()
            r = 6
            path.moveTo(hp.x(), hp.y() - r)
            path.lineTo(hp.x() + r, hp.y())
            path.lineTo(hp.x(), hp.y() + r)
            path.lineTo(hp.x() - r, hp.y())
            path.closeSubpath()
            p.drawPath(path)
        p.end()

    def _paint_pick(self):
        s = getattr(self.scene(), "_pick_s", None)
        if s is None:
            return
        vp = self.viewport()
        x = self.mapFromScene(QPointF(float(s), 0.0)).x()
        p = QtGui.QPainter(vp)
        pen = QPen(QColor(220, 0, 0), 1.6)
        pen.setStyle(Qt.DashLine)
        p.setPen(pen)
        p.drawLine(x, 0, x, vp.height())
        p.end()

    def paintEvent(self, event):
        super().paintEvent(event)
        self._paint_pick()
        self._paint_preview()
        if not (self.show_elevation_labels or self.show_distance_labels):
            return
        import math
        import InfraUnits as U
        rv = self.ruler_values()
        if rv["station_step"] is None:
            return
        vp = self.viewport()
        w, h = vp.width(), vp.height()
        p = QtGui.QPainter(vp)
        font = QFont("Arial")
        font.setPointSizeF(8.0)
        p.setFont(font)
        fm = p.fontMetrics()
        band = QColor(255, 255, 255, 190)
        ink = QColor(70, 70, 70)

        def decimals(step):
            return 0 if step >= 1.0 else int(min(4, math.ceil(-math.log10(step) - 1e-9)))

        th = fm.height() + 4
        if self.show_distance_labels:
            p.fillRect(0, 0, w, th, band)
            p.fillRect(0, h - th, w, th, band)
            nd = decimals(rv["station_step"])
            p.setPen(ink)
            for v, x in rv["stations"]:
                text = "%.*f" % (nd, v)
                tw = fm.horizontalAdvance(text)
                p.drawText(int(x - tw / 2), fm.ascent() + 2, text)
                p.drawText(int(x - tw / 2), h - th + fm.ascent() + 2, text)
            unit = U.length_unit()
            p.drawText(w - fm.horizontalAdvance(unit) - 4, fm.ascent() + 2, unit)
        if self.show_elevation_labels:
            nd0 = decimals(rv["elevation_step"])
            widest = max([fm.horizontalAdvance("%.*f" % (nd0, v)) for v, y in rv["elevations"]] or [0])
            lw = widest + 10
            p.fillRect(0, th, lw, h - 2 * th, band)
            p.fillRect(w - lw, th, lw, h - 2 * th, band)
            nd = decimals(rv["elevation_step"])
            p.setPen(ink)
            for v, y in rv["elevations"]:
                if y < th + 2 or y > h - th - 2:
                    continue
                text = "%.*f" % (nd, v)
                tw = fm.horizontalAdvance(text)
                p.drawText(3, int(y + fm.ascent() / 2 - 1), text)
                p.drawText(w - tw - 3, int(y + fm.ascent() / 2 - 1), text)
        p.end()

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
        # The rulers are painted over the viewport; scrolling blits the old
        # pixels, which would drag stale ruler bands and leave half of the
        # field unpainted - repaint everything on every change.
        self.setViewportUpdateMode(QtWidgets.QGraphicsView.FullViewportUpdate)

        self._panning   = False
        self._pan_start = QtCore.QPoint()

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
        """
        Wheel = zoom about the cursor. The declared scales (and so the ratio
        between the horizontal and the vertical one) do not change.
        """
        factor = 1.15 if event.angleDelta().y() > 0 else 1.0 / 1.15
        self._wheel_zoom(factor)

    def _wheel_zoom(self, factor):
        ov = getattr(self.parent(), "_scale", None)
        if ov is not None:
            ov.wheel_zoom(self, factor)
        else:
            self.scale(factor, factor)

    def _edit(self):
        pv = self.parent()
        em = getattr(pv, "_edit_mode", None)
        if em is not None and getattr(pv, "_editing", False) and em.is_active():
            return em
        return None

    def keyPressEvent(self, event):
        if getattr(self.parent(), "_pick", None) is not None:
            sess = self.parent()._pick.get("session")
            if sess is not None:
                sess.on_key(event)
            elif event.key() == Qt.Key_Escape:
                self.parent()._cancel_pick()
            event.accept()
            return
        if getattr(self.parent(), "_fig_on", False) and self.parent()._fig_edit.handle_key(event):
            event.accept()
            return
        io = getattr(self.parent(), "_sec_io", None)
        if io is not None and event.key() == Qt.Key_Escape and (io.tool_on or io._drag is not None):
            if not io.cancel():
                self.parent()._act_section.setChecked(False)
            event.accept()
            return
        em = self._edit()
        if em is not None and em.handle_key(event):
            event.accept()
            return
        super().keyPressEvent(event)

    def mousePressEvent(self, event):
        self.setFocus(Qt.MouseFocusReason)
        if event.button() == Qt.MiddleButton:
            self._panning   = True
            self._pan_start = event.pos()
            self.setCursor(Qt.ClosedHandCursor)
        else:
            owner = self.parent()
            if getattr(owner, "_pick", None) is not None:      # picking a station
                if event.button() == Qt.LeftButton:
                    owner._pick_click(self.mapToScene(event.pos()).x())
                elif event.button() == Qt.RightButton:
                    owner._cancel_pick()
                event.accept()
                return
            if getattr(owner, "_fig_on", False):
                sp = self.mapToScene(event.pos())
                if owner._fig_edit.handle_press(event, sp.x(), sp.y()):
                    event.accept()
                    return
            io = getattr(owner, "_sec_io", None)
            if io is not None:
                sp = self.mapToScene(event.pos())
                if io.press(event, sp.x(), sp.y()):
                    event.accept()
                    return
                if event.button() == Qt.RightButton:
                    if io.tool_on:
                        owner._act_section.setChecked(False)
                        event.accept()
                        return
                    from Views.SectionMarks import section_at_items
                    sec = section_at_items(self.items(QtCore.QRect(event.pos().x() - 6, event.pos().y() - 6, 12, 12)))
                    if sec is not None:
                        io.menu(sec, event.globalPos())
                        event.accept()
                        return
            em = self._edit()
            if em is not None:
                pt = self.mapToScene(event.pos())
                if em.handle_press(event, pt.x(), pt.y()):
                    event.accept()
                    self.parent()._sync_kind_combo()
                    return
            if event.button() == Qt.LeftButton:
                self._handle_click(event)
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MiddleButton:
            self._panning = False
            self.setCursor(Qt.ArrowCursor)
        elif event.button() == Qt.LeftButton:
            if getattr(self.parent(), "_fig_on", False):
                sp = self.mapToScene(event.pos())
                if self.parent()._fig_edit.handle_release(event, sp.x(), sp.y()):
                    event.accept()
                    return
            io = getattr(self.parent(), "_sec_io", None)
            if io is not None:
                sp = self.mapToScene(event.pos())
                if io.release(event, sp.x(), sp.y()):
                    event.accept()
                    return
            em = self._edit()
            if em is not None:
                pt = self.mapToScene(event.pos())
                em.handle_release(event, pt.x(), pt.y())
        super().mouseReleaseEvent(event)

    def mouseMoveEvent(self, event):
        if self._panning:
            delta = event.pos() - self._pan_start
            self._pan_start = event.pos()
            self.horizontalScrollBar().setValue(
                self.horizontalScrollBar().value() - delta.x()
            )
            self.verticalScrollBar().setValue(
                self.verticalScrollBar().value() - delta.y()
            )

        pt = self.mapToScene(event.pos())
        self.coord_changed.emit(pt.x(), pt.y())
        if getattr(self.parent(), "_pick", None) is not None:
            self.parent()._pick_move(pt.x(), pt.y())
            event.accept()
            return
        if getattr(self.parent(), "_fig_on", False):
            if self.parent()._fig_edit.handle_move(event, pt.x(), pt.y()):
                self.coord_changed.emit(pt.x(), pt.y())
                event.accept()
                return
        io = getattr(self.parent(), "_sec_io", None)
        if io is not None and io.move(event, pt.x(), pt.y()):
            event.accept()
            return
        em = self._edit()
        if em is not None and not self._panning:
            em.handle_move(event, pt.x(), pt.y())
        super().mouseMoveEvent(event)

    def _profile_name_at(self, pos):
        """Name of the profile whose line is under the widget position."""
        rect = self.mapToScene(QtCore.QRect(pos.x() - 5, pos.y() - 5, 10, 10))
        for item in self.scene().items(rect.boundingRect()):
            name = item.data(1)
            if name:
                return name
        return None

    def focusInEvent(self, event):
        super().focusInEvent(event)
        owner = self.parent()
        if hasattr(owner, "_activated"):
            owner._activated()

    def _handle_click(self, event):
        """Click on a profile line -> select it; on a section marker ->
        activate it in bus; on empty space (Drawing mode) -> deselect."""
        owner = self.parent()
        name = self._profile_name_at(event.pos())
        doc = App.ActiveDocument
        prof = doc.getObject(name) if (name and doc) else None
        if prof is not None and hasattr(owner, "select_profile"):
            owner.select_profile(prof)
            return
        pt    = self.mapToScene(event.pos())
        items = self.scene().items(QRectF(pt.x() - 3, pt.y() - 50, 6, 100))

        for item in items:
            name = item.data(0)
            if name:
                doc = App.ActiveDocument
                if doc:
                    obj = doc.getObject(name)
                    if obj:
                        Gui.Selection.clearSelection()
                        Gui.Selection.addSelection(obj)
                        from Views.ViewSyncBus import get_bus
                        get_bus().set_active_section(obj, source=self)
                break
        else:
            if hasattr(owner, "clear_selection") and not getattr(owner, "_editing", False):
                owner.clear_selection()
            if getattr(owner, "_active_section", None) is not None:
                from Views.ViewSyncBus import get_bus
                get_bus().set_active_section(None, source=None)     # hides the section handles


# -------------------------------------------------------------------------
#  Helpers
# -------------------------------------------------------------------------

def _round_to(value, step):
    return math.floor(value / step) * step
