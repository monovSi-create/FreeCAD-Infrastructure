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
        self._add_preview_items = []  # temp scene items for add_points preview

        self._build_ui()
        self._subscribe_bus()

        if alignment is not None:
            self._load_alignment(alignment)

    def start_add_points(self, obj):
        """Activate point-input mode.Called from context menu."""
        self._input_mode = "add_points"
        self._input_target = obj
        self._view.setCursor(Qt.CrossCursor)
        # Toolbar hint
        self._status.setText("LeftMouseButton = add point| Right = finish")

    def _stop_add_points(self):
        self._clear_add_preview()
        self._input_mode = None
        self._input_target = None
        self._view.setCursor(Qt.ArrowCursor)
        self._status.setText("")

    def _clear_add_preview(self):
        for item in self._add_preview_items:
            try:
                if item.scene() is not None:
                    self._scene.removeItem(item)
            except RuntimeError:
                pass
        self._add_preview_items = []

    def _update_add_preview(self, from_x, from_y, to_x, to_y):
        """Draw dashed preview line from last PI to cursor during add_points."""
        self._clear_add_preview()
        pen = QPen(QColor(100, 200, 100, 200), 2)
        pen.setCosmetic(True)
        pen.setStyle(Qt.DashLine)
        line = self._scene.addLine(from_x, -from_y, to_x, -to_y, pen)
        line.setZValue(60)
        self._add_preview_items.append(line)

    # -------------------------------------------------------------------------
    #  UI construction
    # -------------------------------------------------------------------------

    def _build_ui(self):
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # -- Toolbar ----------------------------------------------------------
        toolbar = self._build_toolbar()
        layout.addWidget(toolbar)

        # -- Graphics view ----------------------------------------------------
        self._scene = PlanScene(self)
        self._view  = PlanGraphicsView(self._scene, self)
        self._view.coord_changed.connect(self._on_cursor_moved)
        layout.addWidget(self._view)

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

        # Coord system label
        self._lbl_cs = QtWidgets.QLabel("  World CS  ")
        self._lbl_cs.setStyleSheet("color: #666; font-size: 11px;")
        tb.addWidget(self._lbl_cs)

        return tb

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

    def closeEvent(self, event):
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
        if alignment is self._alignment:
            # Remove handles and previews BEFORE full_rebuild clears the scene.
            if self._edit_mode is not None:
                self._edit_mode.before_rebuild()
            self._clear_add_preview()
            self._scene.update_alignment(alignment)
            if self._edit_mode is not None:
                if alignment is not None and len(alignment.Points) >= 1:
                    self._edit_mode.set_alignment(alignment)
                else:
                    self._edit_mode.deactivate()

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

    def _load_alignment(self, alignment):
        self._alignment = alignment
        self._scene.full_rebuild(alignment)

        # Create edit mode once; set_alignment rebuilds handles after full_rebuild
        if self._edit_mode is None:
            from Views.AlignmentEditMode import AlignmentEditMode
            self._edit_mode = AlignmentEditMode(self._scene, self._view, self)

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
        text = "  X: %.2f  Y: %.2f" % (world_x, world_y)

        if self._alignment and len(self._alignment.Points) >= 2:
            try:
                from CoordinateManager.CoordinateManager import CoordinateManager
                cm  = CoordinateManager(self._alignment)
                s, n, z = cm.world_to_station(
                    App.Vector(world_x, world_y, 0)
                )
                label = cm.station_label(s)
                text += "  |  %s  n: %.2f m" % (label, n)
            except Exception:
                pass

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

        # Layer groups (drawn bottom to top)
        self._layer_grid      = self.createItemGroup([])
        self._layer_offset    = self.createItemGroup([])
        self._layer_alignment = self.createItemGroup([])
        self._layer_sections  = self.createItemGroup([])
        self._layer_objects   = self.createItemGroup([])
        self._layer_labels    = self.createItemGroup([])

        self._show_grid      = True
        self._show_stations  = True
        self._alignment      = None

    # -------------------------------------------------------------------------
    #  Full rebuild
    # -------------------------------------------------------------------------

    def full_rebuild(self, alignment):
        """Clear scene and redraw everything from alignment object."""
        self._alignment = alignment
        self.clear()

        # Recreate layer groups after clear()
        self._layer_grid      = self.createItemGroup([])
        self._layer_offset    = self.createItemGroup([])
        self._layer_alignment = self.createItemGroup([])
        self._layer_sections  = self.createItemGroup([])
        self._layer_objects   = self.createItemGroup([])
        self._layer_labels    = self.createItemGroup([])

        if alignment is None or len(alignment.Points) < 2:
            self._draw_empty_hint()
            return

        self._draw_grid(alignment)
        self._draw_alignment(alignment)
        self._draw_sections(alignment)

    # -------------------------------------------------------------------------
    #  Drawing: alignment axis
    # -------------------------------------------------------------------------

    def _draw_alignment(self, alignment):
        points = alignment.Points
        if len(points) < 2:
            return

        is_main = alignment.AlignmentType in ("Alignment", "Route")
        color   = COLOR_AXIS_ALIGNMENT if is_main else COLOR_AXIS_STRUCT

        pen_axis = QPen(color, AXIS_WIDTH)
        pen_axis.setCosmetic(True)   # width in pixels regardless of zoom

        # Draw centerline from Elements JSON so arcs are rendered as curves.
        # Falls back to straight PI lines if Elements is absent / unparsable.
        wire_pts = self._axis_wire_points(alignment)
        for i in range(len(wire_pts) - 1):
            x1, y1 = wire_pts[i]
            x2, y2 = wire_pts[i + 1]
            line = self.addLine(x1, -y1, x2, -y2, pen_axis)
            line.setZValue(10)
            self._layer_alignment.addToGroup(line)

        # Draw PI vertex points
        pen_pt  = QPen(color, 1)
        pen_pt.setCosmetic(True)
        brush_pt = QBrush(color)
        r = 2.0

        for pt in points:
            circle = self.addEllipse(
                pt.x - r, -pt.y - r, r * 2, r * 2,
                pen_pt, brush_pt
            )
            circle.setZValue(11)
            self._layer_alignment.addToGroup(circle)

        # Station ticks and labels (main Alignment only)
        if is_main and self._show_stations:
            self._draw_station_marks(alignment, color)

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

    def _draw_station_marks(self, alignment, color):
        """Draw tick marks and PK labels every 100m along the axis."""
        from CoordinateManager.CoordinateManager import CoordinateManager
        try:
            cm       = CoordinateManager(alignment)
            total    = cm.total_length()
            step     = 100.0   # 1 PK = 100m
            station  = 0.0

            pen_tick  = QPen(color, 1.0)
            pen_tick.setCosmetic(True)

            font = QFont("Arial", 0)

            while station <= total + 1e-3:
                pt  = cm.point_on_axis(station)
                n   = cm.normal_at_station(station)

                # Tick mark: perpendicular to axis
                tx = n.x * STATION_TICK
                ty = n.y * STATION_TICK

                tick = self.addLine(
                    pt.x - tx, -(pt.y - ty),
                    pt.x + tx, -(pt.y + ty),
                    pen_tick
                )
                tick.setZValue(12)
                self._layer_sections.addToGroup(tick)

                # Label
                label_text = cm.station_label(station)
                lbl = self.addSimpleText(label_text, font)
                lbl.setBrush(QBrush(COLOR_LABEL))
                lbl_x = pt.x + tx * 1.5
                lbl_y = -(pt.y + ty * 1.5)
                lbl.setPos(lbl_x, lbl_y)
                lbl.setZValue(20)

                # Scale label to be readable at any zoom
                lbl.setFlag(
                    QtWidgets.QGraphicsItem.ItemIgnoresTransformations, True
                )
                self._layer_labels.addToGroup(lbl)

                station += step

        except Exception as e:
            App.Console.PrintWarning(
                "[PlanView] Station marks error: %s\n" % str(e)
            )

    # -------------------------------------------------------------------------
    #  Drawing: cross sections
    # -------------------------------------------------------------------------

    def _draw_sections(self, alignment):
        """Draw all CrossSection objects attached to this alignment."""
        doc = App.ActiveDocument
        if doc is None:
            return

        for obj in doc.Objects:
            if (hasattr(obj, "Proxy") and
                    getattr(obj.Proxy, "PROXY_TYPE", "") == "CrossSectionFeature" and
                    obj.ParentAlignment is not None and
                    obj.ParentAlignment.Name == alignment.Name):
                self._draw_section_marker(obj, active=False)

    def _draw_section_marker(self, section_obj, active=False):
        """Draw a single cross section marker line in plan view."""
        from CoordinateManager.CoordinateManager import CoordinateManager
        try:
            cm = CoordinateManager(self._alignment)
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
    #  Drawing: grid
    # -------------------------------------------------------------------------

    def _draw_grid(self, alignment):
        """Draw background coordinate grid."""
        if not self._show_grid:
            return

        points = alignment.Points
        xs = [p.x for p in points]
        ys = [p.y for p in points]

        if not xs:
            return

        margin  = 200.0
        x_min   = min(xs) - margin
        x_max   = max(xs) + margin
        y_min   = min(ys) - margin
        y_max   = max(ys) + margin

        pen_minor = QPen(COLOR_GRID, 0.5)
        pen_minor.setCosmetic(True)
        pen_major = QPen(COLOR_GRID_MAJOR, 1.0)
        pen_major.setCosmetic(True)

        # Vertical lines
        x = _round_to(x_min, GRID_MINOR_STEP)
        while x <= x_max:
            pen = pen_major if (x % GRID_MAJOR_STEP == 0) else pen_minor
            line = self.addLine(x, -y_min, x, -y_max, pen)
            line.setZValue(0)
            self._layer_grid.addToGroup(line)
            x += GRID_MINOR_STEP

        # Horizontal lines
        y = _round_to(y_min, GRID_MINOR_STEP)
        while y <= y_max:
            pen = pen_major if (y % GRID_MAJOR_STEP == 0) else pen_minor
            line = self.addLine(x_min, -y, x_max, -y, pen)
            line.setZValue(0)
            self._layer_grid.addToGroup(line)
            y += GRID_MINOR_STEP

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
        """Add a newly created alignment to the scene."""
        self._draw_alignment(alignment_obj)

    # -------------------------------------------------------------------------
    #  Visibility toggles
    # -------------------------------------------------------------------------

    def set_grid_visible(self, visible):
        self._show_grid = visible
        self._layer_grid.setVisible(visible)

    def set_stations_visible(self, visible):
        self._show_stations = visible
        if self._alignment:
            self.full_rebuild(self._alignment)

    # -------------------------------------------------------------------------
    #  Empty state hint
    # -------------------------------------------------------------------------

    def _draw_empty_hint(self):
        font = QFont("Arial", 14)
        text = self.addText("No alignment loaded.\nSelect an InfraAlignment.", font)
        text.setDefaultTextColor(QColor(180, 180, 180))
        text.setPos(-120, -20)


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

        # Initial transform: flip Y axis (world Y up = scene Y down)
        t = QTransform()
        t.scale(1.0, -1.0)
        self.setTransform(t)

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
        super().mousePressEvent(event)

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

        # Emit world coordinates (invert Y back to world)
        scene_pt = self.mapToScene(event.pos())
        wx = scene_pt.x()
        wy = -scene_pt.y()
        self.coord_changed.emit(wx, wy)

        # Route to edit mode (skip during add_points: no hover highlighting there)
        plan_view = self.parent()
        edit_mode = getattr(plan_view, "_edit_mode", None)
        in_add_points = getattr(plan_view, "_input_mode", None) == "add_points"
        if not in_add_points and edit_mode and edit_mode.is_active():
            edit_mode.handle_move(event, scene_pt.x(), scene_pt.y(), wx, wy)

        # Preview line during add_points: dashed line from last PI to cursor
        if in_add_points:
            obj = getattr(plan_view, "_input_target", None)
            if obj is not None and len(obj.Points) >= 1:
                last = obj.Points[-1]
                plan_view._update_add_preview(last.x, last.y, wx, wy)

        super().mouseMoveEvent(event)

    def _handle_click(self, event):
        """Handle left click: depends on current input mode."""

        # --- Режим добавления точек оси ---
        if getattr(self.parent(), "_input_mode", None) == "add_points":
            scene_pt = self.mapToScene(event.pos())
            world_x  = scene_pt.x()
            world_y  = -scene_pt.y()

            from FreeCAD import Vector
            import FreeCAD as App
            obj = self.parent()._input_target
            pts = list(obj.Points)
            pts.append(Vector(world_x, world_y, 0.0))
            obj.Points = pts
            App.ActiveDocument.recompute()

            from Views.ViewSyncBus import get_bus
            get_bus().notify_alignment_changed(obj, source=self.parent())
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

    # -------------------------------------------------------------------------
    # PlanView.keyPressEvent - ESC отменяет режим
    # -------------------------------------------------------------------------
    
    def keyPressEvent(self, event):
        plan_view = self.parent()

        # Edit mode gets first chance at all keys
        edit_mode = getattr(plan_view, "_edit_mode", None)
        if edit_mode and edit_mode.is_active():
            if edit_mode.handle_key(event):
                event.accept()
                return

        # Legacy: ESC cancels add_points mode
        if event.key() == Qt.Key_Escape:
            if getattr(plan_view, "_input_mode", None) == "add_points":
                plan_view._stop_add_points()
                event.accept()
                return

        super().keyPressEvent(event)
    


# -------------------------------------------------------------------------
#  Helpers
# -------------------------------------------------------------------------

def _round_to(value, step):
    """Round value down to nearest multiple of step."""
    return math.floor(value / step) * step
