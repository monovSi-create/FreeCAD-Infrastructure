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

from InfraI18n import tr as _tr
import InfraUnits as U
from InfraI18n import combo as _combo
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
        from Views.Widgets import guard_delete_keys
        guard_delete_keys(self)
        self.setWindowTitle(_tr("Section View"))
        self.setMinimumSize(400, 300)

        self._alignment = alignment
        self._section = None          # the active DEFINED section (CrossSection object) or None
        self._active_section = None   # kept for old callers
        self._sections = []           # defined sections of the alignment, by station
        self._preview = 0.0           # LOCAL station of the preview
        self._editing = False
        self._figs = []               # figures of the active section
        self._busy = False
        self._bounds_live = None      # boundaries while a handle is dragged
        self._cut = ([], [])          # (polylines, points) of the last cut
        self._cut_range = None        # (n0, n1, z0, z1) the preview cut covers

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
        self._view.view_moved.connect(self._on_view_moved)
        self._range_timer = QtCore.QTimer(self)
        self._range_timer.setSingleShot(True)
        self._range_timer.setInterval(250)
        self._range_timer.timeout.connect(self._check_preview_range)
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

        self._status = QtWidgets.QLabel(_tr("  n: --  z: --"))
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
        self._tabs.addTab(_tr("Preview"))
        self._tabs.addTab(_tr("Edit section"))
        self._tabs.setToolTip(_tr("Preview: look at any station (analysis only).\n"
                              "Edit section: draw inside a defined section."))
        self._tabs.currentChanged.connect(lambda i: self.set_editing(i == 1))
        row.addWidget(self._tabs)
        self._lbl_mode = QtWidgets.QLabel(_tr("Mode: PREVIEW"))
        self._lbl_mode.setStyleSheet("color: #333; font-size: 11px; font-weight: bold;")
        row.addWidget(self._lbl_mode, 1)
        return bar

    def _build_toolbar(self):
        from Views.Widgets import LengthSpin
        tb = QtWidgets.QToolBar()
        tb.setMovable(False)
        tb.setStyleSheet("QToolBar { border-bottom: 1px solid #ddd; }")

        from Views.CoordSystems import CoordSystemSelector
        tb.addWidget(QtWidgets.QLabel(_tr(" CS: ")))
        self._cs_selector = CoordSystemSelector(self)
        tb.addWidget(self._cs_selector)
        tb.addSeparator()

        act_prev = QtWidgets.QAction(_tr("< Prev"), self)
        act_prev.setToolTip(_tr("Previous defined section (before the current station)"))
        act_prev.triggered.connect(self._go_prev)
        tb.addAction(act_prev)

        tb.addWidget(QtWidgets.QLabel(_tr(" Station: ")))
        self._spin_station = LengthSpin()
        self._spin_station.setDecimals(2)
        self._spin_station.setRange(-1e7, 1e8)
        self._spin_station.setFixedWidth(110)
        self._spin_station.setToolTip(
            _tr("Station of the section (absolute). In Preview mode it moves the "
            "preview; with a defined section it moves the section."))
        self._spin_station.setKeyboardTracking(False)
        self._spin_station.valueChanged.connect(self._on_station_typed)
        tb.addWidget(self._spin_station)
        self._lbl_station = QtWidgets.QLabel("")
        self._lbl_station.setMinimumWidth(90)
        self._lbl_station.setStyleSheet("font-weight: bold; color: #333;")
        tb.addWidget(self._lbl_station)

        act_next = QtWidgets.QAction(_tr("Next >"), self)
        act_next.setToolTip(_tr("Next defined section (after the current station)"))
        act_next.triggered.connect(self._go_next)
        tb.addAction(act_next)

        tb.addWidget(QtWidgets.QLabel(_tr("  Section: ")))
        self._combo = _combo()
        self._combo.setMinimumWidth(130)
        self._combo.setToolTip(_tr("Preview, or one of the defined sections"))
        self._combo.activated.connect(self._on_combo)
        tb.addWidget(self._combo)

        self._act_create = QtWidgets.QAction(_tr("Create cross section"), self)
        self._act_create.setToolTip(
            _tr("Make a defined section at the station in the field: it remembers "
            "the figures drawn in it, can be extruded along the alignment and "
            "is shown on the plan and the profile"))
        self._act_create.triggered.connect(self.create_section)
        tb.addAction(self._act_create)

        tb.addSeparator()

        act_fit = QtWidgets.QAction(_tr("Fit All"), self)
        act_fit.setShortcut("F")
        act_fit.triggered.connect(self._fit_all)
        tb.addAction(act_fit)
        act_zi = QtWidgets.QAction(_tr("Zoom +"), self)
        act_zi.triggered.connect(lambda: self._scale.wheel_zoom(self._view, 1.25))
        tb.addAction(act_zi)
        act_zo = QtWidgets.QAction(_tr("Zoom -"), self)
        act_zo.triggered.connect(lambda: self._scale.wheel_zoom(self._view, 0.8))
        tb.addAction(act_zo)

        tb.addSeparator()
        tb.addWidget(QtWidgets.QLabel(_tr("  V.Exag: ")))
        self._spin_vexag = QtWidgets.QDoubleSpinBox()
        self._spin_vexag.setRange(1.0, 50.0)
        self._spin_vexag.setValue(1.0)
        self._spin_vexag.setSingleStep(0.5)
        self._spin_vexag.setFixedWidth(60)
        self._spin_vexag.valueChanged.connect(self._on_vexag_changed)
        tb.addWidget(self._spin_vexag)

        tb.addSeparator()
        self._act_grid = QtWidgets.QAction(_tr("Grid"), self)
        self._act_grid.setCheckable(True)
        self._act_grid.setChecked(True)
        self._act_grid.toggled.connect(lambda v: self._view.set_grid(v))
        tb.addAction(self._act_grid)
        self._act_zr = QtWidgets.QAction(_tr("Elevations"), self)
        self._act_zr.setCheckable(True)
        self._act_zr.setChecked(True)
        self._act_zr.toggled.connect(lambda v: self._view.set_elevation_labels(v))
        tb.addAction(self._act_zr)
        self._act_nr = QtWidgets.QAction(_tr("Offsets"), self)
        self._act_nr.setCheckable(True)
        self._act_nr.setChecked(True)
        self._act_nr.toggled.connect(lambda v: self._view.set_offset_labels(v))
        tb.addAction(self._act_nr)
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
        bus.subscribe("model_changed", self._on_model_changed, self)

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
            # asked from the plan / profile (the handle of the preview mark is
            # dragged there): follow without re-fitting the view
            self.set_preview_station(float(event.data.get("station", 0.0)), fit=False)

    def _on_objects_changed(self, event):
        self._reload_sections()
        if self._section is not None:
            try:
                self._section.Name
            except Exception:
                self._section = None
                self._set_editing_flag(False)
                self._refresh_scene()

    def _on_model_changed(self, event):
        """A shape or its visibility changed: cut again, once."""
        t = getattr(self, "_model_timer", None)
        if t is None:
            t = self._model_timer = QtCore.QTimer(self)
            t.setSingleShot(True)
            t.setInterval(300)
            t.timeout.connect(self._refresh_scene)
        t.start()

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
        if self._bounds_live is not None and self._section is not None:
            return self._bounds_live
        if self._section is not None:
            try:
                return (float(self._section.WidthLeft), float(self._section.WidthRight),
                        float(self._section.ZMin), float(self._section.ZMax))
            except Exception:
                pass
        z = T.axis_elevation(self._alignment, self._preview) if self._alignment is not None else 0.0
        return PREVIEW_HALF_WIDTH, PREVIEW_HALF_WIDTH, z - PREVIEW_HALF_HEIGHT, z + PREVIEW_HALF_HEIGHT

    def set_bounds_live(self, b):
        """Boundaries of the defined section while a handle is dragged
        (None = back to the stored ones)."""
        self._bounds_live = b
        self._refresh_scene(reuse_cut=True)

    def commit_bounds(self):
        """The drag ended: write the boundaries into the section."""
        b, self._bounds_live = self._bounds_live, None
        if b is not None and self._section is not None:
            wl, wr, z0, z1 = b
            self._section.WidthLeft, self._section.WidthRight = wl, wr
            self._section.ZMin, self._section.ZMax = z0, z1
            try:
                self._section.Document.recompute()
            except Exception:
                pass
        self._refresh_scene()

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

    def set_preview_station(self, local, fit=True):
        """Show the PREVIEW at a LOCAL station (fit = bring it into view)."""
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
        if fit:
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
        self._lbl_mode.setText(_tr("Mode: EDIT SECTION") if on else
                               (_tr("Mode: SECTION (view)") if self._section is not None else _tr("Mode: PREVIEW")))
        self._panel.set_section_name(self._section.Label if self._section is not None else "")
        self._edit.rebuild_overlay()

    def set_editing(self, on):
        if on and self._section is None:
            self._status.setText(_tr("Preview is only for analysis. Create a cross section "
                                 "(button on the toolbar) to draw inside it."))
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
        self._status.setText(_tr("Created '%s'. Draw inside it with the tools on the left.") % sec.Label)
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
            text, ok = QtWidgets.QInputDialog.getText(self, _tr("Rename section"), _tr("Name:"),
                                                      text=self._section.Label)
            if ok and text.strip():
                self._section.Label = text.strip()
                self._reload_sections()
                self._panel.set_section_name(self._section.Label)
                self._refresh_scene()
        elif action == "delete_section":
            ans = QtWidgets.QMessageBox.question(
                self, _tr("Delete section"),
                _tr("Delete '%s' and the figures drawn in it?") % self._section.Label,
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
        """Create a body from the selected figures (or all of them)."""
        from Views.SolidDialogs import open_create_body
        if self._section is None:
            self._status.setText(_tr("Make a defined section first (Create cross section)."))
            return None
        sel = list(self._edit.selected()) if self._edit is not None else []
        return open_create_body(self._alignment, section=self._section,
                                figure_ids=[f for f in sel if f is not None],
                                section_view=self, parent=self)

    # -- picking an offset with the mouse -----------------------------------
    def start_place_block(self, blk, alignment, doc=None, source=None, copy=False):
        """Insert block instances in the section (offset + elevation at the
        station of the section)."""
        from Views.BlockPlacement import PlacementSession
        self._end_place(None)
        cm_start = float(getattr(alignment, "StartStation", 0.0))
        local = float(self._spin_station.value()) - cm_start
        session = PlacementSession("section", blk, alignment, self._view,
                                   doc or App.ActiveDocument, section_station=local,
                                   finished=self._end_place, source=source, copy=copy)
        self._view._place = session
        self._view.setCursor(Qt.CrossCursor)
        self._view.setFocus(Qt.OtherFocusReason)
        return session

    def _end_place(self, count):
        self._view._place = None
        self._view.setCursor(Qt.ArrowCursor)

    def pick_offset(self, callback, prompt=_tr("Pick the offset of the axis")):
        """The next click gives callback(n) (n = offset, + right); a dashed
        vertical line follows the mouse. Esc / RMB gives callback(None)."""
        self._view.begin_offset_pick(callback)
        self._status.setText(prompt + _tr(" (click, Esc = cancel)"))
        self._view.setFocus(Qt.OtherFocusReason)

    def show_offset_line(self, n):
        """A persistent dashed line at offset n (None hides it)."""
        self._view.set_offset_mark(n)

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

    def _cut_window(self):
        """(wl, wr, z0, z1) the cutting plane covers. A defined section: its
        boundaries. The preview: the VISIBLE area (the space is infinite)
        with a margin, never smaller than the default."""
        if self._section is not None:
            return self._bounds()
        z = T.axis_elevation(self._alignment, self._preview) if self._alignment is not None else 0.0
        n0, n1, y0, y1 = -PREVIEW_HALF_WIDTH, PREVIEW_HALF_WIDTH, z - PREVIEW_HALF_HEIGHT, z + PREVIEW_HALF_HEIGHT
        try:
            vis = self._view.mapToScene(self._view.viewport().rect()).boundingRect()
            e = self._vexag()
            m = max(vis.width(), vis.height() / e) * 0.25
            n0 = min(n0, vis.left() - m)
            n1 = max(n1, vis.right() + m)
            y0 = min(y0, -vis.bottom() / e - m)
            y1 = max(y1, -vis.top() / e + m)
        except Exception:
            pass
        self._cut_range = (n0, n1, y0, y1)
        return -n0, n1, y0, y1

    def _refresh_scene(self, figs=None, reuse_cut=False):
        self._show_station()
        self._edit.before_rebuild()
        wl, wr, z0, z1 = self._bounds()
        state = {
            "bounds": (wl, wr, z0, z1),
            "defined": self._section is not None,
            "figures": self._figs if figs is None else figs,
            "selected": self._edit.selected()[0] if self._editing else None,
            "cut": [], "points": [],
            "axis": None,
        }
        if self._alignment is not None:
            try:
                state["axis"] = (self._alignment.Label, T.axis_elevation(self._alignment, self.station_local()))
            except Exception:
                pass
        self._view.title = self._title_text()
        if self._alignment is not None:
            if reuse_cut:
                state["cut"], state["points"] = self._cut
            else:
                angle = float(self._section.Angle) if self._section is not None else 0.0
                cw = self._cut_window()
                self._cut = T.cut_items(self._alignment, self.station_local(), angle,
                                        cw[0], cw[1], cw[2], cw[3])
                state["cut"], state["points"] = self._cut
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
        return _tr("Preview   %s") % pk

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

    def _on_view_moved(self):
        """Panned / zoomed: the preview cut must cover what is visible."""
        if self._section is None and self._alignment is not None:
            self._range_timer.start()

    def _check_preview_range(self):
        if self._section is not None or self._cut_range is None:
            return
        try:
            vis = self._view.mapToScene(self._view.viewport().rect()).boundingRect()
            e = self._vexag()
            n0, n1, y0, y1 = self._cut_range
            inside = (vis.left() >= n0 and vis.right() <= n1
                      and -vis.bottom() / e >= y0 and -vis.top() / e <= y1)
        except Exception:
            return
        if not inside:
            self._refresh_scene()

    def _on_vexag_changed(self, val):
        self._refresh_scene()
        QtCore.QTimer.singleShot(30, self._fit_all)

    def _on_cursor_moved(self, scene_x, scene_y):
        n = scene_x
        z = -scene_y / self._spin_vexag.value()
        import InfraUnits as U
        text = "  n: %s   z: %s %s" % (U.fmt_dim(n, suffix=True), U.fmt_length(z), U.length_unit())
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
            self._text(_tr("No alignment loaded. Select an InfraAlignment."), 0, 0)
            return
        wl, wr, z0, z1 = state["bounds"]
        if state["defined"]:
            self._draw_bounds(wl, wr, z0, z1, True)
        self._draw_figures(state["figures"], state.get("selected"))
        self._draw_cut(state["cut"])
        self._draw_points(state.get("points", []))
        if state.get("axis"):
            name, z_axis = state["axis"]
            t = self._text(name, 0.0, -z_axis * self._vexag, COLOR_CENTER_LINE, bold=True)
            t.setTransform(QtGui.QTransform.fromTranslate(6, -18))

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

    def _draw_points(self, points):
        """Lines that cross the plane (other alignments, profiles, 3D
        polylines) show as POINTS: a ring of constant pixel size + the name."""
        e = self._vexag
        for n, z, label in points:
            r = 4.0
            ring = self.addEllipse(-r, -r, 2 * r, 2 * r, QPen(COLOR_CUT, 1.6), QBrush(QColor(255, 255, 255)))
            ring.setFlag(QtWidgets.QGraphicsItem.ItemIgnoresTransformations, True)
            ring.setPos(n, -z * e)
            ring.setZValue(16)
            ring.setToolTip(_tr("%s  n=%s  z=%.3f") % (label, U.fmt_dim(n, suffix=True), z))
            dot = self.addEllipse(-1.5, -1.5, 3.0, 3.0, QPen(Qt.NoPen), QBrush(COLOR_CUT))
            dot.setFlag(QtWidgets.QGraphicsItem.ItemIgnoresTransformations, True)
            dot.setPos(n, -z * e)
            dot.setZValue(17)
            t = self._text(label, n, -z * e, COLOR_CUT)
            t.setTransform(QtGui.QTransform.fromTranslate(7, -16))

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
    view_moved = QtCore.Signal()

    # grid and rulers (painted here, not in the scene): infinite both ways
    show_grid = True
    show_elevation_labels = True
    show_offset_labels = True
    title = ""

    def set_grid(self, on):
        self.show_grid = bool(on)
        self.viewport().update()

    def set_elevation_labels(self, on):
        self.show_elevation_labels = bool(on)
        self.viewport().update()

    def set_offset_labels(self, on):
        self.show_offset_labels = bool(on)
        self.viewport().update()

    def _geom(self):
        """(exaggeration, px per metre of offset, px per metre of elevation)."""
        vex = float(getattr(self.scene(), "_vexag", 1.0))
        t = self.transform()
        return vex, abs(t.m11()), abs(t.m22()) * vex

    @staticmethod
    def _step_for(px_per_unit, min_px):
        import InfraUnits as U
        for st in U.nice_steps():
            if st * px_per_unit >= min_px:
                return st
        return U.nice_steps()[-1]

    @staticmethod
    def _multiples(lo, hi, step, limit=3000):
        out = []
        k = math.ceil(lo / step - 1e-9)
        while k * step <= hi + 1e-9 and len(out) < limit:
            out.append(k * step)
            k += 1
        return out

    def _factors(self):
        """(offsets, elevations): display value = metres * factor."""
        import InfraUnits as U
        return U.dim_factor(), U.length_factor()

    def _units(self):
        import InfraUnits as U
        return U.dim_unit(), U.length_unit()

    def _grid_steps(self):
        """(major n, minor n or None, major z, minor z or None) in DISPLAY
        units - nice numbers chosen from the zoom."""
        import InfraUnits as U
        vex, sx, sy = self._geom()
        kn, k = self._factors()
        mn = self._step_for(sx / kn, 90.0) if sx > 0 else 10.0 * kn
        mz = self._step_for(sy / k, 50.0) if sy > 0 else 1.0
        minn = mn / 5.0 if sx > 0 and mn / 5.0 * sx / kn >= 14.0 else None
        minz = mz / 5.0 if sy > 0 and mz / 5.0 * sy / k >= 12.0 else None
        return mn, minn, mz, minz

    def drawBackground(self, painter, rect):
        super().drawBackground(painter, rect)
        vex, sx, sy = self._geom()
        if sx <= 0 or sy <= 0 or vex <= 0:
            return
        import InfraUnits as U
        kn, k = self._factors()
        top, bottom, left, right = rect.top(), rect.bottom(), rect.left(), rect.right()
        painter.save()
        if self.show_grid:
            mn, minn, mz, minz = self._grid_steps()
            minor = QPen(COLOR_GRID, 0)
            major = QPen(COLOR_GRID_MAJOR, 0)
            for step, pen in ((minn, minor), (mn, major)):
                if not step:
                    continue
                painter.setPen(pen)
                for v in self._multiples(left * kn, right * kn, step):
                    x = v / kn
                    painter.drawLine(QtCore.QPointF(x, top), QtCore.QPointF(x, bottom))
            z_lo, z_hi = -bottom / vex * k, -top / vex * k
            for step, pen in ((minz, minor), (mz, major)):
                if not step:
                    continue
                painter.setPen(pen)
                for v in self._multiples(z_lo, z_hi, step):
                    y = -(v / k) * vex
                    painter.drawLine(QtCore.QPointF(left, y), QtCore.QPointF(right, y))
        # the axis of the alignment: a dash-dot line, infinite vertically
        pen = QPen(COLOR_CENTER_LINE, CENTER_WIDTH)
        pen.setCosmetic(True)
        pen.setStyle(Qt.DashDotLine)
        painter.setPen(pen)
        if left <= 0 <= right:
            painter.drawLine(QtCore.QPointF(0, top), QtCore.QPointF(0, bottom))
        painter.restore()

    def ruler_values(self):
        """{"offsets": [(value, screen_x)], "elevations": [(value, screen_y)],
        "offset_step", "elevation_step"} in the document's unit."""
        import InfraUnits as U
        vex, sx, sy = self._geom()
        out = {"offsets": [], "elevations": [], "offset_step": None, "elevation_step": None}
        if sx <= 0 or sy <= 0 or vex <= 0:
            return out
        kn, k = self._factors()
        vp = self.viewport()
        w, h = vp.width(), vp.height()
        mn, _a, mz, _b = self._grid_steps()
        out["offset_step"], out["elevation_step"] = mn, mz
        lo, hi = self.mapToScene(0, 0).x(), self.mapToScene(w, 0).x()
        for v in self._multiples(lo * kn, hi * kn, mn):
            out["offsets"].append((v, self.mapFromScene(QtCore.QPointF(v / kn, 0)).x()))
        z_lo = -self.mapToScene(0, h).y() / vex * k
        z_hi = -self.mapToScene(0, 0).y() / vex * k
        for v in self._multiples(z_lo, z_hi, mz):
            out["elevations"].append((v, self.mapFromScene(QtCore.QPointF(0, -(v / k) * vex)).y()))
        return out

    def paintEvent(self, event):
        super().paintEvent(event)
        key = (round(self.transform().m11(), 9), round(self.transform().m22(), 9),
               self.horizontalScrollBar().value(), self.verticalScrollBar().value(),
               self.viewport().width(), self.viewport().height())
        if key != getattr(self, "_last_key", None):
            self._last_key = key
            self.view_moved.emit()
        import InfraUnits as U
        rv = self.ruler_values()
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
            return 0 if (step is None or step >= 1.0) else int(min(4, math.ceil(-math.log10(step) - 1e-9)))

        th = fm.height() + 4
        top_off = 0
        if self.show_offset_labels and rv["offset_step"] is not None:
            p.fillRect(0, 0, w, th, band)
            p.fillRect(0, h - th, w, th, band)
            nd = decimals(rv["offset_step"])
            p.setPen(ink)
            for v, x in rv["offsets"]:
                text = "%.*f" % (nd, v)
                tw = fm.horizontalAdvance(text)
                p.drawText(int(x - tw / 2), fm.ascent() + 2, text)
                p.drawText(int(x - tw / 2), h - th + fm.ascent() + 2, text)
            unit = self._units()[0]
            p.drawText(w - fm.horizontalAdvance(unit) - 4, fm.ascent() + 2, unit)
            top_off = th
        if self.show_elevation_labels and rv["elevation_step"] is not None:
            nd = decimals(rv["elevation_step"])
            widest = max([fm.horizontalAdvance("%.*f" % (nd, v)) for v, y in rv["elevations"]] or [0])
            lw = widest + 10
            p.fillRect(0, th, lw, h - 2 * th, band)
            p.fillRect(w - lw, th, lw, h - 2 * th, band)
            p.setPen(ink)
            for v, y in rv["elevations"]:
                if y < th + 2 or y > h - th - 2:
                    continue
                text = "%.*f" % (nd, v)
                tw = fm.horizontalAdvance(text)
                p.drawText(3, int(y + fm.ascent() / 2 - 1), text)
                p.drawText(w - tw - 3, int(y + fm.ascent() / 2 - 1), text)
        # the title (section name + station), fixed in the corner
        if self.title:
            tf = QFont("Arial")
            tf.setPointSizeF(10.0)
            tf.setBold(True)
            p.setFont(tf)
            p.setPen(QColor(50, 50, 50))
            x0 = 8 + (lw if (self.show_elevation_labels and rv["elevation_step"] is not None) else 0)
            p.drawText(x0, top_off + p.fontMetrics().ascent() + 6, self.title)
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
        self.setViewportUpdateMode(QtWidgets.QGraphicsView.FullViewportUpdate)
        self._panning = False
        self._pan_start = QtCore.QPoint()

    def _edit(self):
        owner = self.parent()
        em = getattr(owner, "_edit", None)
        return em if (em is not None and em.active()) else None

    def mouseDoubleClickEvent(self, event):
        """A double click = Fit All."""
        if event.button() in (Qt.LeftButton, Qt.MiddleButton):
            owner = self.parent()
            if hasattr(owner, "_fit_all"):
                owner._fit_all()
                event.accept()
                return
        super().mouseDoubleClickEvent(event)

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
        sess = getattr(self, "_place", None)
        if sess is not None:
            sess.on_key(event)
            event.accept()
            return
        if getattr(self, "_pick_cb", None) is not None and event.key() == Qt.Key_Escape:
            self._end_pick(None)
            event.accept()
            return
        em = self._edit()
        if em is not None and em.handle_key(event):
            event.accept()
            return
        super().keyPressEvent(event)

    def mousePressEvent(self, event):
        sess = getattr(self, "_place", None)
        if sess is not None and event.button() in (Qt.LeftButton, Qt.RightButton):
            if event.button() == Qt.LeftButton:
                sess.on_click()
            else:
                sess.finish()
            event.accept()
            return
        if getattr(self, "_pick_cb", None) is not None and event.button() in (Qt.LeftButton, Qt.RightButton):
            self._end_pick(self.mapToScene(event.pos()).x() if event.button() == Qt.LeftButton else None)
            event.accept()
            return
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

    # -- offset picking: a translucent dashed vertical line like the axis ----
    def begin_offset_pick(self, callback):
        self._pick_cb = callback
        self._hover_n = None
        self.setCursor(Qt.CrossCursor)
        self.viewport().update()

    def _end_pick(self, value):
        cb, self._pick_cb = getattr(self, "_pick_cb", None), None
        self._hover_n = None
        self.setCursor(Qt.ArrowCursor)
        self.viewport().update()
        if cb is not None:
            cb(value)

    def set_offset_mark(self, n):
        self._offset_mark = n
        self.viewport().update()

    def drawForeground(self, painter, rect):
        super().drawForeground(painter, rect)
        painter.save()
        for n, alpha in ((getattr(self, "_offset_mark", None), 200),
                         (getattr(self, "_hover_n", None), 130)):
            if n is None:
                continue
            pen = QPen(QColor(0, 110, 200, alpha), 2.0)
            pen.setCosmetic(True)
            pen.setStyle(Qt.DashLine)
            painter.setPen(pen)
            painter.drawLine(QtCore.QPointF(n, rect.top()), QtCore.QPointF(n, rect.bottom()))
        painter.restore()

    def mouseMoveEvent(self, event):
        if self._panning:
            delta = event.pos() - self._pan_start
            self._pan_start = event.pos()
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - delta.x())
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - delta.y())
        pt = self.mapToScene(event.pos())
        sess = getattr(self, "_place", None)
        if sess is not None:
            sess.move(event.pos(), n=pt.x(), z=-pt.y() / self.parent()._vexag())
        if getattr(self, "_pick_cb", None) is not None:
            self._hover_n = pt.x()
            self.viewport().update()
        em = self._edit()
        if em is not None and getattr(self, "_pick_cb", None) is None:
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
