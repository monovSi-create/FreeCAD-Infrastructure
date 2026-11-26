# -*- coding: utf-8 -*-
# Infrastructure Workbench - Views/SectionView.py
#
# SectionView - cross section view, built like the Profile View.
#
# Horizontal axis: lateral offset n (meters, + right, - left)
# Vertical axis:   elevation z (meters)
#
# Two kinds of content:
#   PREVIEW  - any station of the alignment (type it, or Prev / Next). What the
#              cutting plane meets in the 3D model is shown. It is an analysis
#              tool: nothing can be created in it. The Plan and the Profile
#              View show a dashed annotative mark at the station.
#   DEFINED SECTION - a CrossSection object (station + boundaries). Created
#              with "Create cross section"; in Edit mode figures can be drawn
#              inside it (they are remembered in the section), used to pull
#              solids along the alignment, and the look of the section on the
#              plan and the profile can be edited.
#
# Layout (like the Profile View): mode tabs Preview / Edit section, toolbar,
# left tool panel (Edit mode), the graphics view, status bar.

import math
import FreeCAD as App
import FreeCADGui as Gui

from PySide2 import QtWidgets, QtCore, QtGui
from PySide2.QtCore import Qt, QRectF
from PySide2.QtGui import QPen, QBrush, QColor, QFont

from CrossSection import SectionModel as M
from CrossSection import SectionTools as T


# -------------------------------------------------------------------------
#  Visual constants
# -------------------------------------------------------------------------

COLOR_BG           = QColor(252, 252, 252)
COLOR_GRID         = QColor(225, 225, 225)
COLOR_GRID_MAJOR   = QColor(190, 190, 190)
COLOR_CENTER_LINE  = QColor(255, 140,   0)   # orange - axis center
COLOR_DATUM_LINE   = QColor(160, 160, 160)
COLOR_CUT          = QColor( 30,  30, 180)   # dark blue - cut geometry
COLOR_LABEL        = QColor( 60,  60,  60)
COLOR_BOUNDS       = QColor(200,  60,  60)
COLOR_FIGURE       = QColor( 20, 110,  60)

CENTER_WIDTH       = 1.5
CUT_WIDTH          = 2.0

PREVIEW_HALF_WIDTH  = 30.0
PREVIEW_HALF_HEIGHT = 15.0

_FILLS = [QColor(120, 170, 235, 90), QColor(120, 210, 150, 90),
          QColor(240, 190, 110, 90), QColor(200, 150, 230, 90)]


# -------------------------------------------------------------------------
#  SectionView
# -------------------------------------------------------------------------

class SectionView(QtWidgets.QWidget):
    """Cross section view: preview at any station, defined sections editable."""

    def __init__(self, alignment=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Section View")
        self.setMinimumSize(400, 300)

        self._alignment = alignment
        self._section = None          # the active DEFINED section (CrossSection object) or None
        self._active_section = None   # kept for old callers
        self._sections = []           # defined sections of the alignment, by station
        self._preview = 0.0           # LOCAL station of the preview
        self._editing = False
        self._figs = []               # figures of the active section
        self._busy = False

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

        layout.addWidget(self._build_mode_bar())
        layout.addWidget(self._build_toolbar())

        self._scene = SectionScene(self)
        self._view = SectionGraphicsView(self._scene, self)
        self._view.coord_changed.connect(self._on_cursor_moved)
        from Views.SectionEditMode import SectionEditMode
        from Views.SectionToolPanel import SectionToolPanel
        self._panel = SectionToolPanel(self)
        self._edit = SectionEditMode(self._scene, self._view, self)
        from Views.CoordSystems import install_tab_cycle
        install_tab_cycle(self, self._view)
        from Views.ViewScale import ScaleOverlay
        self._scale = ScaleOverlay(self._view, "section",
                                   exaggeration=lambda: self._spin_vexag.value())
        from Views.Annotative import AnnotativeManager
        self._annot = AnnotativeManager(self._scene, self._scale, self)
        self._scale_default_done = False

        self._panel.tool_changed.connect(self._on_tool_changed)
        self._panel.action_requested.connect(self._on_panel_action)
        self._panel.figure_selected.connect(self._on_figure_picked)
        self._panel.setVisible(False)
        row = QtWidgets.QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        row.addWidget(self._panel)
        row.addWidget(self._view, 1)
        layout.addLayout(row, 1)

        self._status = QtWidgets.QLabel("  n: --  z: --")
        self._status.setFixedHeight(22)
        self._status.setStyleSheet(
            "background: #f0f0f0; color: #444; font-size: 11px; "
            "padding: 0 8px; border-top: 1px solid #ddd;")
        layout.addWidget(self._status)

    def _build_mode_bar(self):
        bar = QtWidgets.QWidget()
        bar.setObjectName("sectionModeBar")
        bar.setStyleSheet("QWidget#sectionModeBar { background: #ececec; "
                          "border-bottom: 1px solid #ccc; }")
        row = QtWidgets.QHBoxLayout(bar)
        row.setContentsMargins(4, 2, 6, 0)
        row.setSpacing(8)
        self._tabs = QtWidgets.QTabBar()
        self._tabs.setDrawBase(False)
        self._tabs.addTab("Preview")
        self._tabs.addTab("Edit section")
        self._tabs.setToolTip("Preview: look at any station (analysis only).\n"
                              "Edit section: draw inside a defined section.")
        self._tabs.currentChanged.connect(lambda i: self.set_editing(i == 1))
        row.addWidget(self._tabs)
        self._lbl_mode = QtWidgets.QLabel("Mode: PREVIEW")
        self._lbl_mode.setStyleSheet("color: #333; font-size: 11px; font-weight: bold;")
        row.addWidget(self._lbl_mode, 1)
        return bar

    def _build_toolbar(self):
        from Views.Widgets import LengthSpin
        tb = QtWidgets.QToolBar()
        tb.setMovable(False)
        tb.setStyleSheet("QToolBar { border-bottom: 1px solid #ddd; }")

        from Views.CoordSystems import CoordSystemSelector
        tb.addWidget(QtWidgets.QLabel(" CS: "))
        self._cs_selector = CoordSystemSelector(self)
        tb.addWidget(self._cs_selector)
        tb.addSeparator()

        act_prev = QtWidgets.QAction("< Prev", self)
        act_prev.setToolTip("Previous defined section (before the current station)")
        act_prev.triggered.connect(self._go_prev)
        tb.addAction(act_prev)

        tb.addWidget(QtWidgets.QLabel(" Station: "))
        self._spin_station = LengthSpin()
        self._spin_station.setDecimals(2)
        self._spin_station.setRange(-1e7, 1e8)
        self._spin_station.setFixedWidth(110)
        self._spin_station.setToolTip(
            "Station of the section (absolute). In Preview mode it moves the "
            "preview; with a defined section it moves the section.")
        self._spin_station.setKeyboardTracking(False)
        self._spin_station.valueChanged.connect(self._on_station_typed)
        tb.addWidget(self._spin_station)
        self._lbl_station = QtWidgets.QLabel("")
        self._lbl_station.setMinimumWidth(90)
        self._lbl_station.setStyleSheet("font-weight: bold; color: #333;")
        tb.addWidget(self._lbl_station)

        act_next = QtWidgets.QAction("Next >", self)
        act_next.setToolTip("Next defined section (after the current station)")
        act_next.triggered.connect(self._go_next)
        tb.addAction(act_next)

        tb.addWidget(QtWidgets.QLabel("  Section: "))
        self._combo = QtWidgets.QComboBox()
        self._combo.setMinimumWidth(130)
        self._combo.setToolTip("Preview, or one of the defined sections")
        self._combo.activated.connect(self._on_combo)
        tb.addWidget(self._combo)

        self._act_create = QtWidgets.QAction("Create cross section", self)
        self._act_create.setToolTip(
            "Make a defined section at the station in the field: it remembers "
            "the figures drawn in it, can be extruded along the alignment and "
            "is shown on the plan and the profile")
        self._act_create.triggered.connect(self.create_section)
        tb.addAction(self._act_create)

        tb.addSeparator()

        act_fit = QtWidgets.QAction("Fit All", self)
        act_fit.setShortcut("F")
        act_fit.triggered.connect(self._fit_all)
        tb.addAction(act_fit)
        act_zi = QtWidgets.QAction("Zoom +", self)
        act_zi.triggered.connect(lambda: self._scale.wheel_zoom(self._view, 1.25))
        tb.addAction(act_zi)
        act_zo = QtWidgets.QAction("Zoom -", self)
        act_zo.triggered.connect(lambda: self._scale.wheel_zoom(self._view, 0.8))
        tb.addAction(act_zo)

        tb.addSeparator()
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
        self._act_grid.toggled.connect(lambda v: (self._scene.set_grid_visible(v)))
        tb.addAction(self._act_grid)
        return tb

    # -------------------------------------------------------------------------
    #  Bus
    # -------------------------------------------------------------------------

    def _subscribe_bus(self):
        from Views.ViewSyncBus import get_bus
        bus = get_bus()
        bus.subscribe("active_alignment", self._on_active_alignment, self)
        bus.subscribe("alignment_changed", self._on_alignment_changed, self)
        bus.subscribe("section_changed", self._on_section_changed, self)
        bus.subscribe("section_preview_request", self._on_preview_request, self)
        bus.subscribe("object_added", self._on_objects_changed, self)
        bus.subscribe("object_removed", self._on_objects_changed, self)
        bus.subscribe("view_reset", self._on_view_reset, self)

    def closeEvent(self, event):
        from Views.ViewSyncBus import get_bus
        bus = get_bus()
        bus.unsubscribe_all(self)
        self._publish_preview(None)
        super().closeEvent(event)

    def _publish_preview(self, local):
        """Tell the plan and the profile where the preview is (None = hide)."""
        try:
            from Views.ViewSyncBus import get_bus, ViewEvent
            get_bus().publish(ViewEvent("section_preview", source=self,
                                        alignment=self._alignment, station=local))
        except Exception:
            pass

    def _on_active_alignment(self, event):
        a = event.data.get("alignment")
        if a is not None and a is not self._alignment:
            self._load_alignment(a)

    def _on_alignment_changed(self, event):
        if event.data.get("alignment") is self._alignment:
            self._reload_sections()
            self._refresh_scene()

    def _on_section_changed(self, event):
        section = event.data.get("section")
        if section is None:
            return
        try:
            if section.ParentAlignment is None or section.ParentAlignment.Name != getattr(self._alignment, "Name", None):
                return
        except Exception:
            return
        if event.source is self:
            return
        self._reload_sections()
        self._set_section(section, keep_mode=(section is self._section))

    def _on_preview_request(self, event):
        if event.data.get("alignment") is self._alignment:
            self.set_preview_station(float(event.data.get("station", 0.0)))

    def _on_objects_changed(self, event):
        self._reload_sections()
        if self._section is not None:
            try:
                self._section.Name
            except Exception:
                self._section = None
                self._set_editing_flag(False)
                self._refresh_scene()

    def _on_view_reset(self, event):
        self._reload_sections()
        self._refresh_scene()

    # -------------------------------------------------------------------------
    #  Data
    # -------------------------------------------------------------------------

    def _load_alignment(self, alignment):
        self._alignment = alignment
        self._section = None
        self._editing = False
        self._reload_sections()
        self._preview = T.clamp_station(alignment, self._preview)
        self._set_editing_flag(False)
        self._refresh_scene()
        self._publish_preview(self._preview)
        QtCore.QTimer.singleShot(50, self._initial_view)

    def _reload_sections(self):
        self._sections = T.sections_of(self._alignment) if self._alignment is not None else []
        self._fill_combo()

    def _fill_combo(self):
        self._busy = True
        try:
            self._combo.clear()
            self._combo.addItem("Preview", None)
            cur = 0
            for i, s in enumerate(self._sections):
                self._combo.addItem(s.Label, s.Name)
                if s is self._section:
                    cur = i + 1
            self._combo.setCurrentIndex(cur)
        finally:
            self._busy = False

    def _start(self):
        return T.start_station(self._alignment) if self._alignment is not None else 0.0

    def station_local(self):
        if self._section is not None:
            try:
                return float(self._section.Station)
            except Exception:
                pass
        return self._preview

    def _show_station(self):
        """Put the current station into the field and the caption."""
        self._busy = True
        try:
            self._spin_station.setValue(self.station_local() + self._start())
        finally:
            self._busy = False
        try:
            from InfraAlignment.AlignmentStyle import format_station
            self._lbl_station.setText(format_station("PK {pk}+{rest:05.2f}",
                                                     self.station_local() + self._start()))
        except Exception:
            self._lbl_station.setText("")

    def _bounds(self):
        """(wl, wr, z0, z1) of what is shown."""
        if self._section is not None:
            try:
                return (float(self._section.WidthLeft), float(self._section.WidthRight),
                        float(self._section.ZMin), float(self._section.ZMax))
            except Exception:
                pass
        z = T.axis_elevation(self._alignment, self._preview) if self._alignment is not None else 0.0
        return PREVIEW_HALF_WIDTH, PREVIEW_HALF_WIDTH, z - PREVIEW_HALF_HEIGHT, z + PREVIEW_HALF_HEIGHT

    def figures(self):
        return self._figs

    def set_figures(self, figs):
        """Write the figures into the active section and redraw."""
        self._figs = figs
        if self._section is not None:
            try:
                self._section.Content = M.dump_content(figs)
            except Exception:
                pass
        self.redraw(figs)
        self._sync_figure_list()

    def _sync_figure_list(self):
        sel = self._edit.selected()[0] if hasattr(self, "_edit") else None
        self._panel.set_figures(self._figs, sel)

    def redraw(self, figs=None):
        """Rebuild the scene (figures `figs` instead of the stored ones)."""
        self._refresh_scene(figs)

    # -------------------------------------------------------------------------
    #  Section state
    # -------------------------------------------------------------------------

    def set_preview_station(self, local):
        """Show the PREVIEW at a LOCAL station."""
        if self._alignment is None:
            return
        self._section = None
        self._active_section = None
        self._preview = T.clamp_station(self._alignment, local)
        self._figs = []
        self._set_editing_flag(False)
        self._fill_combo()
        self._refresh_scene()
        self._publish_preview(self._preview)
        QtCore.QTimer.singleShot(30, self._fit_all)

    def _set_section(self, section, keep_mode=False):
        """Make a defined section the active one."""
        self._section = section
        self._active_section = section
        try:
            self._figs = M.parse_content(section.Content) if section is not None else []
        except Exception:
            self._figs = []
        self._set_editing_flag(self._editing and keep_mode and section is not None)
        self._edit.reset()
        self._fill_combo()
        self._publish_preview(None if section is not None else self._preview)
        self._refresh_scene()
        self._sync_figure_list()
        QtCore.QTimer.singleShot(50, self._initial_view)

    def _set_editing_flag(self, on):
        on = bool(on) and self._section is not None
        self._editing = on
        self._edit.enabled = on
        self._panel.setVisible(on)
        self._tabs.blockSignals(True)
        self._tabs.setCurrentIndex(1 if on else 0)
        self._tabs.blockSignals(False)
        self._lbl_mode.setText("Mode: EDIT SECTION" if on else
                               ("Mode: SECTION (view)" if self._section is not None else "Mode: PREVIEW"))
        self._panel.set_section_name(self._section.Label if self._section is not None else "")
        self._edit.rebuild_overlay()

    def set_editing(self, on):
        if on and self._section is None:
            self._status.setText("Preview is only for analysis. Create a cross section "
                                 "(button on the toolbar) to draw inside it.")
            self._tabs.blockSignals(True)
            self._tabs.setCurrentIndex(0)
            self._tabs.blockSignals(False)
            return
        self._set_editing_flag(on)
        if on:
            self._sync_figure_list()
            self._view.setFocus(Qt.OtherFocusReason)

    def create_section(self):
        """The button: a defined section at the station in the field."""
        if self._alignment is None:
            return
        local = T.clamp_station(self._alignment, self.station_local())
        sec = T.make_section(self._alignment, local)
        self._reload_sections()
        from Views.ViewSyncBus import get_bus
        get_bus().set_active_section(sec, source=self)
        self._set_section(sec)
        self.set_editing(True)
        self._status.setText("Created '%s'. Draw inside it with the tools on the left." % sec.Label)
        return sec

    def _on_combo(self, index):
        if self._busy:
            return
        name = self._combo.itemData(index)
        if name is None:
            self.set_preview_station(self.station_local())
            return
        doc = App.ActiveDocument
        obj = doc.getObject(name) if doc else None
        if obj is not None:
            from Views.ViewSyncBus import get_bus
            get_bus().set_active_section(obj, source=self)
            self._set_section(obj)

    def _on_station_typed(self, _value=None):
        """The user typed a station (absolute, metres)."""
        if self._busy or self._alignment is None:
            return
        local = T.clamp_station(self._alignment, self._spin_station.value() - self._start())
        if self._section is not None:
            try:
                self._section.Station = local
                self._section.Document.recompute()
            except Exception:
                pass
            self._set_section(self._section, keep_mode=True)
        else:
            self.set_preview_station(local)

    # -------------------------------------------------------------------------
    #  Navigation
    # -------------------------------------------------------------------------

    def _go_prev(self):
        cur = self.station_local()
        prev = [s for s in self._sections if float(s.Station) < cur - 1e-6]
        if prev:
            self._open_section(prev[-1])

    def _go_next(self):
        cur = self.station_local()
        nxt = [s for s in self._sections if float(s.Station) > cur + 1e-6]
        if nxt:
            self._open_section(nxt[0])

    def _open_section(self, sec):
        from Views.ViewSyncBus import get_bus
        get_bus().set_active_section(sec, source=self)
        self._set_section(sec, keep_mode=self._editing)

    # -------------------------------------------------------------------------
    #  Panel actions
    # -------------------------------------------------------------------------

    def current_tool(self):
        return self._panel.tool()

    def _on_tool_changed(self, tool):
        self._edit._pts = []
        self._edit._anchor = None
        self._edit._state = "idle"
        self._edit.rebuild_overlay()
        self._view.setFocus(Qt.OtherFocusReason)

    def _on_figure_picked(self, fid):
        self._edit.select_figure(fid)

    def _on_panel_action(self, action):
        if self._section is None:
            return
        if action == "bounds":
            self.open_bounds_dialog()
        elif action == "style":
            self.open_style_dialog()
        elif action == "extrude":
            self.open_extrude_dialog()
        elif action == "rename":
            text, ok = QtWidgets.QInputDialog.getText(self, "Rename section", "Name:",
                                                      text=self._section.Label)
            if ok and text.strip():
                self._section.Label = text.strip()
                self._reload_sections()
                self._panel.set_section_name(self._section.Label)
                self._refresh_scene()
        elif action == "delete_section":
            ans = QtWidgets.QMessageBox.question(
                self, "Delete section",
                "Delete '%s' and the figures drawn in it?" % self._section.Label,
                QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No, QtWidgets.QMessageBox.No)
            if ans == QtWidgets.QMessageBox.Yes:
                self.delete_section()

    def delete_section(self):
        sec = self._section
        if sec is None:
            return
        doc = sec.Document
        station = float(sec.Station)
        self._section = None
        doc.removeObject(sec.Name)
        doc.recompute()
        self._reload_sections()
        self.set_preview_station(station)

    def open_bounds_dialog(self):
        from Views.SectionDialogs import BoundsDialog
        if self._section is None:
            return
        dlg = BoundsDialog(self._section, self)
        if dlg.exec_():
            self._set_section(self._section, keep_mode=True)
            self._publish_changed()

    def open_style_dialog(self, section=None):
        from Views.SectionDialogs import SectionStyleDialog
        sec = section or self._section
        if sec is None:
            return
        dlg = SectionStyleDialog(sec, self)
        dlg.exec_()
        self._refresh_scene()

    def open_extrude_dialog(self):
        from Views.SectionDialogs import ExtrudeDialog
        fid = self._edit.selected()[0]
        fig = M.find(self._figs, fid) if fid is not None else None
        if fig is None:
            self._status.setText("Select a figure first (click it, or pick it in the list).")
            return
        dlg = ExtrudeDialog(self._alignment, self._section, fig, self)
        dlg.exec_()

    def _publish_changed(self):
        try:
            from Views.ViewSyncBus import get_bus
            get_bus().set_active_section(self._section, source=self)
        except Exception:
            pass

    # -------------------------------------------------------------------------
    #  Scene
    # -------------------------------------------------------------------------

    def _vexag(self):
        return self._spin_vexag.value()

    def _refresh_scene(self, figs=None):
        self._show_station()
        self._edit.before_rebuild()
        wl, wr, z0, z1 = self._bounds()
        state = {
            "bounds": (wl, wr, z0, z1),
            "defined": self._section is not None,
            "title": self._title_text(),
            "figures": self._figs if figs is None else figs,
            "selected": self._edit.selected()[0] if self._editing else None,
            "cut": [],
        }
        if self._alignment is not None:
            angle = float(self._section.Angle) if self._section is not None else 0.0
            state["cut"] = T.cut_polylines(self._alignment, self.station_local(), angle,
                                           wl, wr, z0, z1)
        self._scene.full_rebuild(self._alignment, state, self._vexag())
        self._annot.convert_now()
        self._annot.refresh()
        self._edit.rebuild_overlay()

    def _title_text(self):
        if self._alignment is None:
            return ""
        try:
            from InfraAlignment.AlignmentStyle import format_station
            pk = format_station("PK {pk}+{rest:05.2f}", self.station_local() + self._start())
        except Exception:
            pk = ""
        if self._section is not None:
            return "%s   %s" % (self._section.Label, pk)
        return "Preview   %s" % pk

    # -------------------------------------------------------------------------
    #  View
    # -------------------------------------------------------------------------

    def _initial_view(self):
        """First time: the default scales (1:100 / 1:100); the section is
        brought into view."""
        wl, wr, z0, z1 = self._bounds()
        centre = QtCore.QPointF((wr - wl) / 2.0, -((z0 + z1) / 2.0) * self._vexag())
        if not self._scale_default_done:
            self._scale_default_done = True
            self._scale.apply_defaults(centre=centre)
            return
        rect = self._content_rect()
        visible = self._view.mapToScene(self._view.viewport().rect()).boundingRect()
        if not visible.intersects(rect):
            self._view.centerOn(rect.center())

    def _content_rect(self):
        wl, wr, z0, z1 = self._bounds()
        e = self._vexag()
        return QRectF(-wl, -z1 * e, wl + wr, max((z1 - z0) * e, 1e-6))

    def _activated(self):
        from Views import CoordSystems as CS
        key = ("align:" + self._alignment.Name) if self._alignment is not None else CS.KEY_WORLD
        CS.activate_view(self, key)

    def showEvent(self, event):
        super().showEvent(event)
        self._activated()
        if self._alignment is not None:
            self._publish_preview(self._preview if self._section is None else None)

    def on_tab(self):
        """Tab: with a defined section it switches Preview <-> Edit; in the
        preview (nothing of its own selected) it is left to the coordinate
        systems."""
        if self._editing:
            self.set_editing(False)
            return True
        if self._section is not None:
            self.set_editing(True)
            return True
        return False

    def _fit_all(self):
        rect = self._content_rect()
        m = max(rect.width(), rect.height()) * 0.08 + 1.0
        self._scale.fit_rect(rect.adjusted(-m, -m, m, m))

    def _on_vexag_changed(self, val):
        self._refresh_scene()
        QtCore.QTimer.singleShot(30, self._fit_all)

    def _on_cursor_moved(self, scene_x, scene_y):
        n = scene_x
        z = -scene_y / self._spin_vexag.value()
        import InfraUnits as U
        text = "  n: %s %s   z: %s %s" % (U.fmt_length(n), U.length_unit(), U.fmt_length(z), U.length_unit())
        if self._alignment is not None:
            try:
                from CoordinateManager.CoordinateManager import CoordinateManager
                from Views.CoordSystems import describe_point
                cm = CoordinateManager(self._alignment)
                text += "   |   " + describe_point(cm.station_to_world(self.station_local(), n, z))
            except Exception:
                pass
        if not self._editing or self._edit._state == "idle":
            self._status.setText(text)


# -------------------------------------------------------------------------
#  SectionScene
# -------------------------------------------------------------------------

class SectionScene(QtWidgets.QGraphicsScene):
    """
    X = lateral offset n (meters, + right)
    Y = -(elevation z * vexag)  [Qt Y flipped]
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setBackgroundBrush(QBrush(COLOR_BG))
        self.setSceneRect(-1e6, -1e6, 2e6, 2e6)
        self._layer_grid = self.createItemGroup([])
        self._layer_axes = self.createItemGroup([])
        self._layer_cut = self.createItemGroup([])
        self._layer_labels = self.createItemGroup([])
        self._show_grid = True
        self._alignment = None
        self._vexag = 1.0

    def full_rebuild(self, alignment, state, vexag=1.0):
        self._alignment = alignment
        self._vexag = vexag
        self.clear()
        self.setSceneRect(-1e6, -1e6, 2e6, 2e6)
        self._layer_grid = self.createItemGroup([])
        self._layer_axes = self.createItemGroup([])
        self._layer_cut = self.createItemGroup([])
        self._layer_labels = self.createItemGroup([])
        self._layer_grid.setVisible(self._show_grid)

        if alignment is None:
            self._text("No alignment loaded. Select an InfraAlignment.", 0, 0)
            return
        wl, wr, z0, z1 = state["bounds"]
        self._draw_grid(wl, wr, z0, z1)
        self._draw_bounds(wl, wr, z0, z1, state["defined"])
        self._draw_axes(wl, wr, z0, z1)
        self._draw_figures(state["figures"], state.get("selected"))
        self._draw_cut(state["cut"])
        self._text(state["title"], -wl, -z1 * self._vexag - 4, bold=True, above=True)

    # ------------------------------------------------------------------ text
    def _text(self, text, x, y, color=COLOR_LABEL, bold=False, above=False):
        font = QFont("Arial", 9)
        font.setBold(bold)
        lbl = self.addSimpleText(text, font)
        lbl.setBrush(QBrush(color))
        lbl.setPos(x, y)
        lbl.setFlag(QtWidgets.QGraphicsItem.ItemIgnoresTransformations, True)
        if above:
            lbl.setTransform(QtGui.QTransform.fromTranslate(0, -lbl.boundingRect().height()))
        lbl.setZValue(20)
        # setParentItem, not addToGroup (it would bake the pixel translation into pos)
        lbl.setParentItem(self._layer_labels)
        return lbl

    # ------------------------------------------------------------------ grid
    def _draw_grid(self, wl, wr, z0, z1):
        if not self._show_grid:
            return
        e = self._vexag
        pen_minor = QPen(COLOR_GRID, 0.5)
        pen_minor.setCosmetic(True)
        pen_major = QPen(COLOR_GRID_MAJOR, 1.0)
        pen_major.setCosmetic(True)
        n_step = self._auto_step(wl + wr)
        z_step = self._auto_step(z1 - z0)
        y_t, y_b = -z1 * e, -z0 * e
        n = _round_up(-wl, n_step)
        while n <= wr + 1e-6:
            major = abs(round(n / n_step) % 5) == 0
            ln = self.addLine(n, y_t, n, y_b, pen_major if major else pen_minor)
            ln.setZValue(0)
            self._layer_grid.addToGroup(ln)
            if major:
                self._text("%g" % round(n, 3), n, y_b + 2, COLOR_LABEL)
            n += n_step
        z = _round_up(z0, z_step)
        while z <= z1 + 1e-6:
            major = abs(round(z / z_step) % 5) == 0
            y = -z * e
            ln = self.addLine(-wl, y, wr, y, pen_major if major else pen_minor)
            ln.setZValue(0)
            self._layer_grid.addToGroup(ln)
            if major:
                self._text("%g" % round(z, 3), -wl - 2, y - 7, QColor(80, 80, 160))
            z += z_step

    def _auto_step(self, span):
        for step in (0.05, 0.1, 0.25, 0.5, 1.0, 2.0, 5.0, 10.0, 25.0, 50.0, 100.0):
            if span / step <= 40:
                return step
        return 100.0

    def _draw_bounds(self, wl, wr, z0, z1, defined):
        e = self._vexag
        pen = QPen(COLOR_BOUNDS if defined else COLOR_DATUM_LINE, 1.6)
        pen.setCosmetic(True)
        pen.setStyle(Qt.SolidLine if defined else Qt.DashLine)
        r = self.addRect(-wl, -z1 * e, wl + wr, (z1 - z0) * e, pen)
        r.setZValue(6)
        self._layer_axes.addToGroup(r)

    def _draw_axes(self, wl, wr, z0, z1):
        e = self._vexag
        pen_c = QPen(COLOR_CENTER_LINE, CENTER_WIDTH)
        pen_c.setCosmetic(True)
        line_c = self.addLine(0, -z1 * e, 0, -z0 * e, pen_c)
        line_c.setZValue(8)
        self._layer_axes.addToGroup(line_c)
        self._text("axis", 1, -z1 * e, COLOR_CENTER_LINE)
        self._text("LEFT", -wl + 1, -z0 * e - 16, QColor(110, 110, 110))
        self._text("RIGHT", wr - 1, -z0 * e - 16, QColor(110, 110, 110))

    # --------------------------------------------------------------- figures
    def _draw_figures(self, figures, selected):
        e = self._vexag
        for i, f in enumerate(figures):
            poly = QtGui.QPolygonF([QtCore.QPointF(p[0], -p[1] * e) for p in f["pts"]])
            pen = QPen(COLOR_FIGURE, 2.4 if f["id"] == selected else 1.8)
            pen.setCosmetic(True)
            if f["closed"]:
                item = self.addPolygon(poly, pen, QBrush(_FILLS[i % len(_FILLS)] if f["fill"] else Qt.NoBrush))
            else:
                path = QtGui.QPainterPath()
                path.addPolygon(poly)
                item = self.addPath(path, pen)
            item.setZValue(12)
            item.setData(2, f["id"])
            cx = sum(p[0] for p in f["pts"]) / len(f["pts"])
            cz = sum(p[1] for p in f["pts"]) / len(f["pts"])
            self._text(f["name"], cx, -cz * e, COLOR_FIGURE)

    def _draw_cut(self, polylines):
        e = self._vexag
        pen = QPen(COLOR_CUT, CUT_WIDTH)
        pen.setCosmetic(True)
        for line in polylines:
            for (n1, z1), (n2, z2) in zip(line, line[1:]):
                it = self.addLine(n1, -z1 * e, n2, -z2 * e, pen)
                it.setZValue(15)
                self._layer_cut.addToGroup(it)

    def set_grid_visible(self, visible):
        self._show_grid = visible
        self._layer_grid.setVisible(visible)


# -------------------------------------------------------------------------
#  SectionGraphicsView
# -------------------------------------------------------------------------

class SectionGraphicsView(QtWidgets.QGraphicsView):
    """Wheel zoom, middle-button pan, cursor read-out; in Edit mode the mouse
    and keys go to SectionEditMode."""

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
        self.setViewportUpdateMode(QtWidgets.QGraphicsView.FullViewportUpdate)
        self._panning = False
        self._pan_start = QtCore.QPoint()

    def _edit(self):
        owner = self.parent()
        em = getattr(owner, "_edit", None)
        return em if (em is not None and em.active()) else None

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

    def keyPressEvent(self, event):
        em = self._edit()
        if em is not None and em.handle_key(event):
            event.accept()
            return
        super().keyPressEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MiddleButton:
            self._panning = True
            self._pan_start = event.pos()
            self.setCursor(Qt.ClosedHandCursor)
            event.accept()
            return
        em = self._edit()
        if em is not None and event.button() in (Qt.LeftButton, Qt.RightButton):
            pt = self.mapToScene(event.pos())
            if em.handle_press(event, pt.x(), pt.y()):
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MiddleButton:
            self._panning = False
            self.setCursor(Qt.ArrowCursor)
            event.accept()
            return
        em = self._edit()
        if em is not None and event.button() == Qt.LeftButton:
            pt = self.mapToScene(event.pos())
            if em.handle_release(event, pt.x(), pt.y()):
                event.accept()
                return
        super().mouseReleaseEvent(event)

    def contextMenuEvent(self, event):
        event.accept()

    def mouseMoveEvent(self, event):
        if self._panning:
            delta = event.pos() - self._pan_start
            self._pan_start = event.pos()
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - delta.x())
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - delta.y())
        pt = self.mapToScene(event.pos())
        em = self._edit()
        if em is not None:
            em.handle_move(event, pt.x(), pt.y())
        self.coord_changed.emit(pt.x(), pt.y())
        super().mouseMoveEvent(event)


# -------------------------------------------------------------------------
#  Helpers
# -------------------------------------------------------------------------

def _round_up(value, step):
    return math.ceil(value / step - 1e-9) * step


def _round_to(value, step):
    return math.floor(value / step) * step
