# -*- coding: utf-8 -*-
# Infrastructure Workbench - Views/SectionView.py
#
# SectionView - cross section view at a given station.
#
# Horizontal axis: lateral offset n (meters, + right, - left)
# Vertical axis:   elevation z (meters)
#
# Shows:
#   - Cutting plane intersection with 3D objects (if available)
#   - Section axes (n=0 center line, z=0 datum)
#   - Active section station label
#   - Navigation: prev/next section buttons
#   - Offset markers (where offset alignments cross this section)
#
# Architecture:
#   SectionView (QWidget)
#    ├── toolbar  - prev/next section, station display, fit
#    ├── QGraphicsView
#    │    └── SectionScene (QGraphicsScene)
#    │         ├── GridLayer    - n/z grid
#    │         ├── AxisLayer    - center line + datum
#    │         ├── CutLayer     - intersection geometry
#    │         └── LabelLayer   - offset/elevation labels
#    └── status bar - cursor n, z coords

import math
import FreeCAD as App
import FreeCADGui as Gui

from PySide2 import QtWidgets, QtCore, QtGui
from PySide2.QtCore import Qt, QRectF
from PySide2.QtGui import QPen, QBrush, QColor, QFont


# -------------------------------------------------------------------------
#  Visual constants
# -------------------------------------------------------------------------

COLOR_BG           = QColor(252, 252, 252)
COLOR_GRID         = QColor(220, 220, 220)
COLOR_GRID_MAJOR   = QColor(180, 180, 180)
COLOR_CENTER_LINE  = QColor(255, 140,   0)   # orange - axis center
COLOR_DATUM_LINE   = QColor(160, 160, 160)   # gray   - z=0 datum
COLOR_CUT          = QColor( 30,  30, 180)   # dark blue - cut geometry
COLOR_FILL         = QColor(180, 200, 255, 80)  # light blue fill
COLOR_LABEL        = QColor( 60,  60,  60)
COLOR_OFFSET_MARK  = QColor(180,  60, 200)   # purple - offset axis marker

CENTER_WIDTH       = 1.5
DATUM_WIDTH        = 1.0
CUT_WIDTH          = 2.0
GRID_N_STEP        = 1.0    # offset grid every 1m
GRID_Z_STEP        = 1.0    # elevation grid every 1m


# -------------------------------------------------------------------------
#  SectionView
# -------------------------------------------------------------------------

class SectionView(QtWidgets.QWidget):
    """
    Cross section view at a given station along the alignment.
    n axis (horizontal) = lateral offset from alignment axis.
    z axis (vertical)   = elevation.
    """

    def __init__(self, alignment=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Section View")
        self.setMinimumSize(300, 300)

        self._alignment      = alignment
        self._active_section = None
        self._sections       = []   # ordered list of CrossSection objects

        self._build_ui()
        self._subscribe_bus()

        if alignment is not None:
            self._load_alignment(alignment)

    # -------------------------------------------------------------------------
    #  UI
    # -------------------------------------------------------------------------

    def _build_ui(self):
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        layout.addWidget(self._build_toolbar())

        self._scene = SectionScene(self)
        self._view  = SectionGraphicsView(self._scene, self)
        self._view.coord_changed.connect(self._on_cursor_moved)
        from Views.CoordSystems import install_tab_cycle
        install_tab_cycle(self, self._view)   # Tab = next coordinate system
        from Views.ViewScale import ScaleOverlay
        self._scale = ScaleOverlay(self._view, "section",
                                   exaggeration=lambda: self._spin_vexag.value())
        from Views.Annotative import AnnotativeManager
        self._annot = AnnotativeManager(self._scene, self._scale, self)
        self._scale_default_done = False
        layout.addWidget(self._view)

        self._status = QtWidgets.QLabel("  n: --  z: --")
        self._status.setFixedHeight(22)
        self._status.setStyleSheet(
            "background: #f0f0f0; color: #444; "
            "font-size: 11px; padding: 0 8px; "
            "border-top: 1px solid #ddd;"
        )
        layout.addWidget(self._status)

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

        # Prev section
        act_prev = QtWidgets.QAction("< Prev", self)
        act_prev.setToolTip("Previous cross section")
        act_prev.triggered.connect(self._go_prev)
        tb.addAction(act_prev)

        # Station display label
        self._lbl_station = QtWidgets.QLabel("  --  ")
        self._lbl_station.setMinimumWidth(120)
        self._lbl_station.setAlignment(Qt.AlignCenter)
        self._lbl_station.setStyleSheet(
            "font-weight: bold; font-size: 12px; color: #333;"
        )
        tb.addWidget(self._lbl_station)

        # Next section
        act_next = QtWidgets.QAction("Next >", self)
        act_next.setToolTip("Next cross section")
        act_next.triggered.connect(self._go_next)
        tb.addAction(act_next)

        tb.addSeparator()

        act_fit = QtWidgets.QAction("Fit All", self)
        act_fit.setShortcut("F")
        act_fit.triggered.connect(self._fit_all)
        tb.addAction(act_fit)

        tb.addSeparator()

        act_zi = QtWidgets.QAction("Zoom +", self)
        act_zi.triggered.connect(lambda: self._scale.wheel_zoom(self._view, 1.25))
        tb.addAction(act_zi)

        act_zo = QtWidgets.QAction("Zoom -", self)
        act_zo.triggered.connect(lambda: self._scale.wheel_zoom(self._view, 0.8))
        tb.addAction(act_zo)

        tb.addSeparator()

        # Vertical exaggeration
        tb.addWidget(QtWidgets.QLabel("  V.Exag: "))
        self._spin_vexag = QtWidgets.QDoubleSpinBox()
        self._spin_vexag.setRange(1.0, 50.0)
        self._spin_vexag.setValue(1.0)
        self._spin_vexag.setSingleStep(0.5)
        self._spin_vexag.setFixedWidth(60)
        self._spin_vexag.valueChanged.connect(self._on_vexag_changed)
        tb.addWidget(self._spin_vexag)

        tb.addSeparator()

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
        bus.subscribe("alignment_changed", self._on_alignment_changed, self)
        bus.subscribe("section_changed",   self._on_section_changed,   self)
        bus.subscribe("object_added",      self._on_object_added,      self)
        bus.subscribe("view_reset",        self._on_view_reset,        self)

    def closeEvent(self, event):
        from Views.ViewSyncBus import get_bus
        get_bus().unsubscribe_all(self)
        super().closeEvent(event)

    def _on_active_alignment(self, event):
        a = event.data.get("alignment")
        if a is not None:
            self._load_alignment(a)

    def _on_alignment_changed(self, event):
        a = event.data.get("alignment")
        if a is self._alignment:
            self._reload_sections()
            self._refresh_scene()

    def _on_section_changed(self, event):
        section = event.data.get("section")
        if section is not None:
            self._set_active_section(section)

    def _on_object_added(self, event):
        obj = event.data.get("object")
        if (obj and hasattr(obj, "Proxy") and
                getattr(obj.Proxy, "PROXY_TYPE", "") == "CrossSectionFeature"):
            self._reload_sections()

    def _on_view_reset(self, event):
        self._reload_sections()
        self._refresh_scene()

    # -------------------------------------------------------------------------
    #  Data loading
    # -------------------------------------------------------------------------

    def _load_alignment(self, alignment):
        self._alignment = alignment
        self._reload_sections()

        # Activate first section if available
        if self._sections:
            self._set_active_section(self._sections[0])
        else:
            self._refresh_scene()
            QtCore.QTimer.singleShot(50, self._initial_view)

    def _reload_sections(self):
        """Reload and sort all CrossSection objects for this alignment."""
        self._sections = []
        doc = App.ActiveDocument
        if doc is None or self._alignment is None:
            return

        for obj in doc.Objects:
            if (hasattr(obj, "Proxy") and
                    getattr(obj.Proxy, "PROXY_TYPE", "") == "CrossSectionFeature" and
                    obj.ParentAlignment is not None and
                    obj.ParentAlignment.Name == self._alignment.Name):
                self._sections.append(obj)

        # Sort by station
        self._sections.sort(key=lambda o: float(o.Station))

    def _set_active_section(self, section_obj):
        """Switch to a given section and refresh the scene."""
        self._active_section = section_obj
        self._lbl_station.setText(
            section_obj.StationLabel if section_obj else "--"
        )
        self._refresh_scene()
        QtCore.QTimer.singleShot(50, self._initial_view)

    def _refresh_scene(self):
        """Rebuild scene for current active section."""
        self._scene.full_rebuild(
            self._alignment,
            self._active_section,
            self._spin_vexag.value()
        )

    # -------------------------------------------------------------------------
    #  Navigation
    # -------------------------------------------------------------------------

    def _go_prev(self):
        """Switch to the previous section."""
        if not self._sections or self._active_section is None:
            return
        try:
            idx = self._sections.index(self._active_section)
        except ValueError:
            return
        if idx > 0:
            new_sec = self._sections[idx - 1]
            self._set_active_section(new_sec)
            from Views.ViewSyncBus import get_bus
            get_bus().set_active_section(new_sec, source=self)

    def _go_next(self):
        """Switch to the next section."""
        if not self._sections or self._active_section is None:
            return
        try:
            idx = self._sections.index(self._active_section)
        except ValueError:
            return
        if idx < len(self._sections) - 1:
            new_sec = self._sections[idx + 1]
            self._set_active_section(new_sec)
            from Views.ViewSyncBus import get_bus
            get_bus().set_active_section(new_sec, source=self)

    # -------------------------------------------------------------------------
    #  Toolbar callbacks
    # -------------------------------------------------------------------------

    def _initial_view(self):
        """First time: the default scales (1:100, 1:100) centred on the
        section; later the scale stays and the section is brought into view."""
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

    def _activated(self):
        """The section view became the active one: the parent alignment's
        coordinate system."""
        from Views import CoordSystems as CS
        key = ("align:" + self._alignment.Name) if self._alignment is not None else CS.KEY_WORLD
        CS.activate_view(self, key)

    def showEvent(self, event):
        super().showEvent(event)
        self._activated()

    def _fit_all(self):
        rect = self._scene.itemsBoundingRect()
        if not rect.isNull():
            m = max(rect.width(), rect.height()) * 0.12 + 1.0
            rect = rect.adjusted(-m, -m, m, m)
        else:
            rect = QRectF(-20, -10, 40, 20)
        self._scale.fit_rect(rect)

    def _on_vexag_changed(self, val):
        self._refresh_scene()
        self._annot.convert_now()
        self._annot.refresh()
        QtCore.QTimer.singleShot(30, self._fit_all)

    def _on_cursor_moved(self, scene_x, scene_y):
        n = scene_x
        z = -scene_y / self._spin_vexag.value()
        import InfraUnits as U
        text = "  n: %s %s   z: %s %s" % (U.fmt_length(n), U.length_unit(), U.fmt_length(z), U.length_unit())
        sec = self._active_section
        if sec is not None and self._alignment is not None:
            try:
                from CoordinateManager.CoordinateManager import CoordinateManager
                from Views.CoordSystems import describe_point
                cm = CoordinateManager(self._alignment)
                text += "   |   " + describe_point(
                    cm.station_to_world(float(sec.Station), n, z))
            except Exception:
                pass
        self._status.setText(text)


# -------------------------------------------------------------------------
#  SectionScene
# -------------------------------------------------------------------------

class SectionScene(QtWidgets.QGraphicsScene):
    """
    Scene for cross section view.
    X = lateral offset n (meters, + right)
    Y = -(elevation z * vexag)  [Qt Y flipped]
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setBackgroundBrush(QBrush(COLOR_BG))
        self.setSceneRect(-1e6, -1e6, 2e6, 2e6)      # pan freely

        self._layer_grid   = self.createItemGroup([])
        self._layer_axes   = self.createItemGroup([])
        self._layer_cut    = self.createItemGroup([])
        self._layer_labels = self.createItemGroup([])

        self._show_grid = True
        self._alignment = None
        self._section   = None
        self._vexag     = 1.0

    # -------------------------------------------------------------------------

    def full_rebuild(self, alignment, section, vexag=1.0):
        self._alignment = alignment
        self._section   = section
        self._vexag     = vexag
        self.clear()
        self.setSceneRect(-1e6, -1e6, 2e6, 2e6)

        self._layer_grid   = self.createItemGroup([])
        self._layer_axes   = self.createItemGroup([])
        self._layer_cut    = self.createItemGroup([])
        self._layer_labels = self.createItemGroup([])

        if alignment is None or section is None:
            self._draw_empty_hint(alignment, section)
            return

        half_w  = float(section.HalfWidth)
        half_h  = float(section.HalfHeight)

        self._draw_grid(half_w, half_h)
        self._draw_axes(half_w, half_h)
        self._draw_section_info(section)
        self._draw_cut_geometry(alignment, section)

    # -------------------------------------------------------------------------
    #  Grid
    # -------------------------------------------------------------------------

    def _draw_grid(self, half_w, half_h):
        if not self._show_grid:
            return

        n_min = -half_w
        n_max =  half_w
        z_min = -half_h
        z_max =  half_h

        pen_minor = QPen(COLOR_GRID, 0.5)
        pen_minor.setCosmetic(True)
        pen_major = QPen(COLOR_GRID_MAJOR, 1.0)
        pen_major.setCosmetic(True)

        n_step = self._auto_step(half_w * 2)
        z_step = self._auto_step(half_h * 2)

        # Vertical grid (n axis)
        n = _round_to(n_min, n_step)
        while n <= n_max + 1e-6:
            pen  = pen_major if abs(round(n / n_step) % 5) == 0 else pen_minor
            y_t  = -(z_max * self._vexag)
            y_b  = -(z_min * self._vexag)
            line = self.addLine(n, y_t, n, y_b, pen)
            line.setZValue(0)
            self._layer_grid.addToGroup(line)

            # n label at bottom
            lbl = self.addSimpleText("%.0f" % n, QFont("Arial", 0))
            lbl.setBrush(QBrush(COLOR_LABEL))
            lbl.setPos(n - 3, y_b + 2)
            lbl.setFlag(
                QtWidgets.QGraphicsItem.ItemIgnoresTransformations, True
            )
            lbl.setZValue(5)
            self._layer_labels.addToGroup(lbl)
            n += n_step

        # Horizontal grid (z axis)
        z = _round_to(z_min, z_step)
        while z <= z_max + 1e-6:
            pen  = pen_major if abs(round(z / z_step) % 5) == 0 else pen_minor
            y    = -(z * self._vexag)
            line = self.addLine(n_min, y, n_max, y, pen)
            line.setZValue(0)
            self._layer_grid.addToGroup(line)

            # z label on left
            lbl = self.addSimpleText("%.1f" % z, QFont("Arial", 0))
            lbl.setBrush(QBrush(QColor(80, 80, 160)))
            lbl.setPos(n_min - 2, y - 4)
            lbl.setFlag(
                QtWidgets.QGraphicsItem.ItemIgnoresTransformations, True
            )
            lbl.setZValue(5)
            self._layer_labels.addToGroup(lbl)
            z += z_step

    def _auto_step(self, span):
        for step in [0.1, 0.25, 0.5, 1.0, 2.0, 5.0, 10.0, 25.0, 50.0]:
            if span / step <= 20:
                return step
        return 50.0

    # -------------------------------------------------------------------------
    #  Axes
    # -------------------------------------------------------------------------

    def _draw_axes(self, half_w, half_h):
        """Draw center line (n=0) and datum (z=0)."""
        y_top = -(half_h * self._vexag)
        y_bot =  (half_h * self._vexag)

        # Center line: n = 0 (alignment axis position)
        pen_c = QPen(COLOR_CENTER_LINE, CENTER_WIDTH)
        pen_c.setCosmetic(True)
        line_c = self.addLine(0, y_top, 0, y_bot, pen_c)
        line_c.setZValue(8)
        self._layer_axes.addToGroup(line_c)

        # Center label
        lbl_c = self.addSimpleText("axis", QFont("Arial", 0))
        lbl_c.setBrush(QBrush(COLOR_CENTER_LINE))
        lbl_c.setPos(1, y_top)
        lbl_c.setFlag(
            QtWidgets.QGraphicsItem.ItemIgnoresTransformations, True
        )
        lbl_c.setZValue(9)
        self._layer_labels.addToGroup(lbl_c)

        # Datum: z = 0
        pen_d = QPen(COLOR_DATUM_LINE, DATUM_WIDTH)
        pen_d.setStyle(Qt.DashLine)
        pen_d.setCosmetic(True)
        line_d = self.addLine(-half_w, 0, half_w, 0, pen_d)
        line_d.setZValue(7)
        self._layer_axes.addToGroup(line_d)

        # Datum label
        lbl_d = self.addSimpleText("z=0", QFont("Arial", 0))
        lbl_d.setBrush(QBrush(COLOR_DATUM_LINE))
        lbl_d.setPos(half_w - 5, -2)
        lbl_d.setFlag(
            QtWidgets.QGraphicsItem.ItemIgnoresTransformations, True
        )
        lbl_d.setZValue(9)
        self._layer_labels.addToGroup(lbl_d)

        # Arrow tip on center line (top)
        pen_arr = QPen(COLOR_CENTER_LINE, 1.5)
        pen_arr.setCosmetic(True)
        arr_size = 0.5
        self.addLine(0, y_top, -arr_size, y_top + arr_size, pen_arr)
        self.addLine(0, y_top,  arr_size, y_top + arr_size, pen_arr)

    # -------------------------------------------------------------------------
    #  Section info header
    # -------------------------------------------------------------------------

    def _draw_section_info(self, section):
        """Draw station label and angle at top of scene."""
        half_w = float(section.HalfWidth)
        half_h = float(section.HalfHeight)
        y_top  = -(half_h * self._vexag)

        angle  = float(section.Angle)
        info   = section.StationLabel
        if abs(angle) > 0.01:
            info += "  (skew: %.1f deg)" % angle

        lbl = self.addSimpleText(info, QFont("Arial", 0))
        lbl.setBrush(QBrush(QColor(60, 60, 60)))
        lbl.setPos(-half_w, y_top - 20)
        lbl.setFlag(
            QtWidgets.QGraphicsItem.ItemIgnoresTransformations, True
        )
        lbl.setZValue(20)
        self._layer_labels.addToGroup(lbl)

        # Right / Left markers
        lbl_r = self.addSimpleText("RIGHT (+n)", QFont("Arial", 0))
        lbl_r.setBrush(QBrush(QColor(100, 100, 100)))
        lbl_r.setPos(half_w - 10, y_top - 2)
        lbl_r.setFlag(
            QtWidgets.QGraphicsItem.ItemIgnoresTransformations, True
        )
        lbl_r.setZValue(20)
        self._layer_labels.addToGroup(lbl_r)

        lbl_l = self.addSimpleText("LEFT (-n)", QFont("Arial", 0))
        lbl_l.setBrush(QBrush(QColor(100, 100, 100)))
        lbl_l.setPos(-half_w, y_top - 2)
        lbl_l.setFlag(
            QtWidgets.QGraphicsItem.ItemIgnoresTransformations, True
        )
        lbl_l.setZValue(20)
        self._layer_labels.addToGroup(lbl_l)

    # -------------------------------------------------------------------------
    #  Cut geometry
    # -------------------------------------------------------------------------

    def _draw_cut_geometry(self, alignment, section):
        """
        Intersect section plane with all Part objects in document
        and draw the resulting edges in the section view.

        Each world point of each cut edge is converted to (n, z)
        using CoordinateManager.world_to_station().
        """
        doc = App.ActiveDocument
        if doc is None:
            return

        try:
            from CoordinateManager.CoordinateManager import CoordinateManager
            cm = CoordinateManager(alignment)
        except Exception as e:
            App.Console.PrintWarning(
                "[SectionView] CoordinateManager error: %s\n" % str(e)
            )
            return

        pen_cut = QPen(COLOR_CUT, CUT_WIDTH)
        pen_cut.setCosmetic(True)

        for obj in doc.Objects:
            # Skip alignment and section objects themselves
            if not hasattr(obj, "Shape"):
                continue
            proxy_type = getattr(
                getattr(obj, "Proxy", None), "PROXY_TYPE", ""
            )
            if proxy_type in ("InfraAlignmentFeature", "CrossSectionFeature"):
                continue

            try:
                shape     = obj.Shape
                plane     = section.Shape  # Face representing cut plane
                if shape.isNull() or plane.isNull():
                    continue

                cut = shape.section(plane)
                if cut.isNull():
                    continue

                # Draw each edge of the cut result
                for edge in cut.Edges:
                    pts = _sample_edge(edge, steps=20)
                    if len(pts) < 2:
                        continue

                    nz = []
                    for pt in pts:
                        s, n, z = cm.world_to_station(pt)
                        nz.append((n, z))

                    for i in range(len(nz) - 1):
                        n1, z1 = nz[i]
                        n2, z2 = nz[i + 1]
                        y1 = -(z1 * self._vexag)
                        y2 = -(z2 * self._vexag)
                        line = self.addLine(n1, y1, n2, y2, pen_cut)
                        line.setZValue(15)
                        self._layer_cut.addToGroup(line)

            except Exception:
                pass   # silently skip objects that can't be sectioned

    # -------------------------------------------------------------------------
    #  Visibility
    # -------------------------------------------------------------------------

    def set_grid_visible(self, visible):
        self._show_grid = visible
        self._layer_grid.setVisible(visible)

    # -------------------------------------------------------------------------
    #  Empty hint
    # -------------------------------------------------------------------------

    def _draw_empty_hint(self, alignment, section):
        font = QFont("Arial", 12)
        if alignment is None:
            msg = "No alignment loaded.\nSelect an InfraAlignment."
        elif section is None:
            msg = "No cross sections found.\nAdd sections with Infra_AddCrossSection."
        else:
            msg = "Section: %s" % section.StationLabel

        text = self.addText(msg, font)
        text.setDefaultTextColor(QColor(180, 180, 180))
        text.setPos(-80, -15)


# -------------------------------------------------------------------------
#  SectionGraphicsView
# -------------------------------------------------------------------------

class SectionGraphicsView(QtWidgets.QGraphicsView):
    """
    QGraphicsView for section:
      - Wheel zoom (Ctrl = horizontal, Shift = vertical)
      - Middle button pan
      - Cursor coord signal (n, display_y)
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

        self._panning   = False
        self._pan_start = QtCore.QPoint()

    def wheelEvent(self, event):
        factor = 1.15 if event.angleDelta().y() > 0 else 1.0 / 1.15
        self._wheel_zoom(factor)

    def _wheel_zoom(self, factor):
        ov = getattr(self.parent(), "_scale", None)
        if ov is not None:
            ov.wheel_zoom(self, factor)
        else:
            self.scale(factor, factor)

    def focusInEvent(self, event):
        super().focusInEvent(event)
        owner = self.parent()
        if hasattr(owner, "_activated"):
            owner._activated()

    def mousePressEvent(self, event):
        if event.button() == Qt.MiddleButton:
            self._panning   = True
            self._pan_start = event.pos()
            self.setCursor(Qt.ClosedHandCursor)
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MiddleButton:
            self._panning = False
            self.setCursor(Qt.ArrowCursor)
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
        super().mouseMoveEvent(event)


# -------------------------------------------------------------------------
#  Helpers
# -------------------------------------------------------------------------

def _sample_edge(edge, steps=20):
    """Sample points along a Part edge for drawing."""
    import Part
    pts = []
    try:
        first = edge.FirstParameter
        last  = edge.LastParameter
        for i in range(steps + 1):
            t  = first + (last - first) * i / steps
            pt = edge.valueAt(t)
            pts.append(App.Vector(pt.x, pt.y, pt.z))
    except Exception:
        try:
            for v in edge.Vertexes:
                pts.append(App.Vector(v.X, v.Y, v.Z))
        except Exception:
            pass
    return pts


def _round_to(value, step):
    return math.floor(value / step) * step
