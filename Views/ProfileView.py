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
        self.setWindowTitle("Profile View")
        self.setMinimumSize(400, 250)

        self._alignment       = alignment
        self._active_section  = None
        self._edit_mode       = None     # ProfileEditMode (created with the view)
        self._editing         = False    # handles + tools only while editing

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
            "  PK: --  s: --  z: --"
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
        self._tabs.addTab("Drawing")
        self._tabs.addTab("Edit profile")
        self._tabs.setToolTip("Drawing: view the profiles.\n"
                              "Edit profile: create and edit them.")
        self._tabs.currentChanged.connect(
            lambda i: self.set_editing(i == 1))
        row.addWidget(self._tabs)
        self._lbl_mode = QtWidgets.QLabel("Mode: DRAWING")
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
        if action == "new_profile":
            self._new_profile()
        elif action == "remove_curve":
            self._remove_curve()
        elif action == "clear":
            obj = self._current_profile()
            if obj is None:
                self._status.setText("Select a PVI of a profile first.")
                return
            ans = QtWidgets.QMessageBox.question(
                self, "Delete geometry",
                "Delete every point of '%s' and draw it again?" % obj.Label,
                QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
                QtWidgets.QMessageBox.No)
            if ans == QtWidgets.QMessageBox.Yes:
                self._edit_mode.clear_profile(obj)

    def _build_toolbar(self):
        tb = QtWidgets.QToolBar()
        tb.setMovable(False)
        tb.setStyleSheet("QToolBar { border-bottom: 1px solid #ddd; }")

        # Current coordinate system (shared by all views; Tab = next)
        from Views.CoordSystems import CoordSystemSelector
        tb.addWidget(QtWidgets.QLabel(" CS: "))
        self._cs_selector = CoordSystemSelector(self)
        tb.addWidget(self._cs_selector)
        tb.addSeparator()

        act_fit = QtWidgets.QAction("Fit All", self)
        act_fit.setShortcut("F")
        act_fit.triggered.connect(self._fit_all)
        tb.addAction(act_fit)

        tb.addSeparator()

        act_zi = QtWidgets.QAction("Zoom +", self)
        act_zi.triggered.connect(lambda: self._view.scale(1.25, 1.25))
        tb.addAction(act_zi)

        act_zo = QtWidgets.QAction("Zoom -", self)
        act_zo.triggered.connect(lambda: self._view.scale(0.8, 0.8))
        tb.addAction(act_zo)

        tb.addSeparator()

        # Vertical exaggeration
        tb.addWidget(QtWidgets.QLabel("  V.Exag: "))
        self._spin_vexag = QtWidgets.QDoubleSpinBox()
        self._spin_vexag.setRange(1.0, 100.0)
        self._spin_vexag.setValue(10.0)
        self._spin_vexag.setSingleStep(1.0)
        self._spin_vexag.setFixedWidth(60)
        self._spin_vexag.setToolTip(
            "Vertical exaggeration factor.\n"
            "Profile Z is multiplied by this value for display."
        )
        self._spin_vexag.valueChanged.connect(self._on_vexag_changed)
        tb.addWidget(self._spin_vexag)

        tb.addSeparator()

        self._act_sections = QtWidgets.QAction("Sections", self)
        self._act_sections.setCheckable(True)
        self._act_sections.setChecked(True)
        self._act_sections.toggled.connect(
            lambda v: self._scene.set_sections_visible(v)
        )
        tb.addAction(self._act_sections)

        self._act_inter = QtWidgets.QAction("Intersections", self)
        self._act_inter.setCheckable(True)
        self._act_inter.setChecked(True)
        self._act_inter.setToolTip("Show where model objects cut the "
                                   "development space of this alignment")
        self._act_inter.toggled.connect(self._toggle_intersections)
        tb.addAction(self._act_inter)

        self._act_axisz = QtWidgets.QAction("Axis Z", self)
        self._act_axisz.setCheckable(True)
        self._act_axisz.setChecked(False)
        self._act_axisz.setToolTip(
            "Show the Z coordinate of the alignment's own vertices (the axis "
            "in space). It is not a profile; for a plan-only alignment it is "
            "a flat line at 0.")
        self._act_axisz.toggled.connect(self._toggle_axis_z)
        tb.addAction(self._act_axisz)

        self._act_grid = QtWidgets.QAction("Grid", self)
        self._act_grid.setCheckable(True)
        self._act_grid.setChecked(True)
        self._act_grid.toggled.connect(
            lambda v: self._scene.set_grid_visible(v)
        )
        tb.addAction(self._act_grid)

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
        bus.subscribe("view_reset",        self._on_view_reset,        self)

    def closeEvent(self, event):
        from Views.ViewSyncBus import get_bus
        get_bus().unsubscribe_all(self)
        super().closeEvent(event)

    def _on_active_alignment(self, event):
        a = event.data.get("alignment")
        if a is not None:
            self._load_alignment(a)

    def _on_profile_changed(self, event):
        #Any profile edit rebuilds the scene (cheap: only redraws layers)
        if self._alignment:
            self._rebuild_scene()

    def _on_alignment_changed(self, event):
        a = event.data.get("alignment")
        if a is self._alignment:
            self._rebuild_scene(a)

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

    def _toggle_intersections(self, on):
        self._scene._show_intersections = bool(on)
        self._rebuild_scene()

    def _rebuild_scene(self, alignment=None, vexag=None):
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
        self._scene.full_rebuild(self._alignment,
                                 self._vexag() if vexag is None else vexag)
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

    def set_editing(self, on):
        self._editing = bool(on) and self._alignment is not None
        self._tabs.blockSignals(True)
        self._tabs.setCurrentIndex(1 if self._editing else 0)
        self._tabs.setTabEnabled(1, self._alignment is not None)
        self._tabs.blockSignals(False)
        self._panel.setVisible(self._editing)
        self._lbl_mode.setText("Mode: EDIT" if self._editing else "Mode: DRAWING")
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
        found = self._profiles()
        return found[0] if len(found) == 1 else None

    def _profiles(self):
        doc = App.ActiveDocument
        if doc is None or self._alignment is None:
            return []
        return [o for o in doc.Objects if _is_profile_obj(o)
                and getattr(o, "ParentAxis", None) is self._alignment]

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
            self._status.setText("Select a PVI of a profile first (or create a new profile).")
            return
        self._edit_mode.begin_add(obj)

    def _curve(self, kind):
        if self._edit_mode is None or self._edit_mode.selected()[0] is None:
            self._status.setText("Select a PVI first (click it), then choose a curve.")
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
        QtCore.QTimer.singleShot(50, self._fit_all)

    def _fit_all(self):
        rect = self._scene.itemsBoundingRect()
        if not rect.isNull():
            m = max(rect.width() * 0.05, rect.height() * 0.15, 5.0)
            rect = rect.adjusted(-m, -m * 3, m, m * 3)
        else:
            rect = QRectF(0, -10, 500, 20)
        self._view.fitInView(rect, Qt.IgnoreAspectRatio)

    def _vexag(self):
        return self._spin_vexag.value()

    def _on_vexag_changed(self, val):
        if self._alignment:
            self._rebuild_scene(vexag=val)
            QtCore.QTimer.singleShot(30, self._fit_all)

    def _on_cursor_moved(self, scene_x, scene_y):
        """scene_x = station s, scene_y = display z (apply vexag inverse)."""
        s   = scene_x
        z   = -scene_y / self._vexag()   # invert display scale and flip Y

        text = "  s: %.2f m" % s
        if self._alignment and len(self._alignment.Points) >= 2:
            try:
                from CoordinateManager.CoordinateManager import CoordinateManager
                cm    = CoordinateManager(self._alignment)
                label = cm.station_label(max(0.0, s))
                text  = "  %s   s: %.2f m   z: %.3f m" % (label, s, z)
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

        self._layer_grid     = self.createItemGroup([])
        self._layer_grade    = self.createItemGroup([])
        self._layer_sections = self.createItemGroup([])
        self._layer_labels   = self.createItemGroup([])

        self._show_grid     = True
        self._show_axis_z   = False
        self._show_sections = True
        self._alignment     = None
        self._vexag         = 10.0

    # -------------------------------------------------------------------------

    def full_rebuild(self, alignment, vexag=10.0):
        self._alignment = alignment
        self._vexag     = vexag
        self.clear()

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

        self._draw_grid()
        self._draw_grade_line()
        self._draw_intersections()
        self._draw_profiles()
        self._draw_section_markers()

    # -------------------------------------------------------------------------
    #  Grid
    # -------------------------------------------------------------------------

    def _draw_grid(self):
        if not self._show_grid:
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

    def _draw_one_profile(self, obj):
        """Draw a single Profile object: design line + PVI dots."""
        from InfraProfile.ProfileGeometry import sample_pieces
        pvi = list(obj.PVIPoints)
        if len(pvi) < 2:
            return
        try:
            pieces = sample_pieces(obj.Proxy.chain(obj), 1.0)
        except Exception as e:
            App.Console.PrintWarning("[ProfileView] chain error: %s" % str(e) + chr(10))
            return

        pen = QPen(COLOR_PROFILE, PROFILE_WIDTH)
        pen.setCosmetic(True)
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
            self._layer_profiles.addToGroup(item)

        # curve markers: small ticks where a vertical curve starts / ends
        pen_pt   = QPen(COLOR_PROFILE_PVI, 1)
        pen_pt.setCosmetic(True)
        brush_pt = QBrush(COLOR_PROFILE_PVI)
        r = 2.0
        for p in pvi:
            s = float(p.x)
            y = -(float(p.y) * self._vexag)
            dot = self.addEllipse(s - r, y - r, r * 2, r * 2, pen_pt, brush_pt)
            dot.setZValue(14)
            self._layer_profiles.addToGroup(dot)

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

    def _draw_one_section(self, section_obj, active=False):
        """Draw a single vertical section marker."""
        try:
            s      = float(section_obj.Station)
            color  = COLOR_SECTION_ACTIVE if active else COLOR_SECTION_MARK
            pen    = QPen(color, 1.5 if active else SECTION_WIDTH)
            pen.setCosmetic(True)
            pen.setStyle(Qt.DashLine if not active else Qt.SolidLine)

            # Get Z range for this scene
            pts   = self._alignment.Points
            zs    = [p.z for p in pts] if pts else [0.0]
            z_min = min(zs) - 5.0
            z_max = max(zs) + 5.0
            y_top    = -(z_max * self._vexag)
            y_bottom = -(z_min * self._vexag)

            line = self.addLine(s, y_top, s, y_bottom, pen)
            line.setZValue(15 if active else 12)
            line.setData(0, section_obj.Name)
            self._layer_sections.addToGroup(line)

            # Label at top
            lbl = self.addSimpleText(section_obj.StationLabel, QFont("Arial", 0))
            lbl.setBrush(QBrush(color))
            lbl.setPos(s + 1, y_top)
            lbl.setFlag(
                QtWidgets.QGraphicsItem.ItemIgnoresTransformations, True
            )
            lbl.setZValue(20)
            self._layer_labels.addToGroup(lbl)

        except Exception as e:
            App.Console.PrintWarning(
                "[ProfileView] Section marker error: %s\n" % str(e)
            )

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
            "No alignment loaded.\nSelect an InfraAlignment.", font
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

    def wheelEvent(self, event):
        """
        Normal wheel = zoom both axes.
        Ctrl + wheel = zoom horizontal only (stretch station axis).
        Shift + wheel = zoom vertical only (stretch elevation axis).
        """
        factor = 1.15 if event.angleDelta().y() > 0 else 1.0 / 1.15
        mods   = event.modifiers()

        if mods & Qt.ControlModifier:
            self.scale(factor, 1.0)   # horizontal only
        elif mods & Qt.ShiftModifier:
            self.scale(1.0, factor)   # vertical only
        else:
            self.scale(factor, factor)

    def _edit(self):
        pv = self.parent()
        em = getattr(pv, "_edit_mode", None)
        if em is not None and getattr(pv, "_editing", False) and em.is_active():
            return em
        return None

    def keyPressEvent(self, event):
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
        em = self._edit()
        if em is not None and not self._panning:
            em.handle_move(event, pt.x(), pt.y())
        super().mouseMoveEvent(event)

    def _handle_click(self, event):
        """Click on section marker -> activate it in bus."""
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


# -------------------------------------------------------------------------
#  Helpers
# -------------------------------------------------------------------------

def _round_to(value, step):
    return math.floor(value / step) * step
