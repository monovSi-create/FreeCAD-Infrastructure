# -*- coding: utf-8 -*-
# Infrastructure Workbench - Views/View3D.py
#
# View3D - wrapper around FreeCAD native 3D viewport.
#
# FreeCAD already has an excellent 3D viewer, so we don't reinvent it.
# This module:
#   1. Embeds the native FreeCAD viewer inside our layout system
#   2. Connects it to ViewSyncBus (selection sync, active section highlight)
#   3. Adds a small toolbar with Infrastructure-specific camera presets:
#      - Top (plan view camera)
#      - Front (profile view direction)
#      - Fit alignment
#      - Highlight active section plane
#   4. Shows active section plane highlighted in 3D when section changes

import FreeCAD as App
import FreeCADGui as Gui

from PySide2 import QtWidgets, QtCore, QtGui
from PySide2.QtCore import Qt


# -------------------------------------------------------------------------
#  View3D - main widget
# -------------------------------------------------------------------------

class View3D(QtWidgets.QWidget):
    """
    3D view widget wrapping FreeCAD native viewer.
    Syncs selection and active section with other Infrastructure views.
    """

    def __init__(self, alignment=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("3D View")
        self.setMinimumSize(300, 250)

        self._alignment      = alignment
        self._active_section = None
        self._viewer_widget  = None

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

        # Try to embed native FreeCAD 3D viewer
        viewer = self._create_viewer()
        if viewer is not None:
            self._viewer_widget = viewer
            layout.addWidget(viewer)
        else:
            # Fallback: placeholder
            placeholder = QtWidgets.QLabel(
                "3D View\n\nFreeCAD native viewport\n"
                "(active in main window)"
            )
            placeholder.setAlignment(Qt.AlignCenter)
            placeholder.setStyleSheet(
                "background: #1e1e2e; color: #8888aa; font-size: 13px;"
            )
            layout.addWidget(placeholder)

        from Views.CoordSystems import install_tab_cycle
        install_tab_cycle(self)   # Tab = next coordinate system

        # Status bar
        self._status = QtWidgets.QLabel("  3D View")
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

        # Camera presets
        act_top = QtWidgets.QAction("Top", self)
        act_top.setToolTip("Top view (plan direction)")
        act_top.triggered.connect(self._cam_top)
        tb.addAction(act_top)

        act_front = QtWidgets.QAction("Front", self)
        act_front.setToolTip("Front view (profile direction)")
        act_front.triggered.connect(self._cam_front)
        tb.addAction(act_front)

        act_iso = QtWidgets.QAction("Iso", self)
        act_iso.setToolTip("Isometric view")
        act_iso.triggered.connect(self._cam_iso)
        tb.addAction(act_iso)

        tb.addSeparator()

        act_fit = QtWidgets.QAction("Fit All", self)
        act_fit.setShortcut("F")
        act_fit.setToolTip("Fit alignment in view")
        act_fit.triggered.connect(self._fit_all)
        tb.addAction(act_fit)

        tb.addSeparator()

        # Section highlight toggle
        self._act_section = QtWidgets.QAction("Show Section", self)
        self._act_section.setCheckable(True)
        self._act_section.setChecked(True)
        self._act_section.setToolTip(
            "Highlight active cross section plane in 3D"
        )
        self._act_section.toggled.connect(self._on_section_toggle)
        tb.addAction(self._act_section)

        tb.addSeparator()

        # Alignment info label
        self._lbl_info = QtWidgets.QLabel("  No alignment  ")
        self._lbl_info.setStyleSheet("color: #666; font-size: 11px;")
        tb.addWidget(self._lbl_info)

        return tb

    # -------------------------------------------------------------------------
    #  Native viewer creation
    # -------------------------------------------------------------------------

    def _create_viewer(self):
        """
        Try to create an embedded FreeCAD 3D viewer widget.

        FreeCAD provides Gui.createViewer() in newer versions.
        Falls back gracefully if not available.
        """
        try:
            # Method 1: Gui.createViewer (FreeCAD 0.21+)
            if hasattr(Gui, "createViewer"):
                viewer = Gui.createViewer()
                if viewer is not None:
                    widget = viewer.getViewer().getWidget()
                    return widget

            # Method 2: Grab existing active view widget
            mdi = _get_mdi_area()
            if mdi is not None:
                active = mdi.activeSubWindow()
                if active is not None:
                    return None   # don't steal main window

        except Exception as e:
            App.Console.PrintWarning(
                "[View3D] Could not create embedded viewer: %s\n" % str(e)
            )

        return None

    # -------------------------------------------------------------------------
    #  Bus
    # -------------------------------------------------------------------------

    def _subscribe_bus(self):
        from Views.ViewSyncBus import get_bus
        bus = get_bus()
        bus.subscribe("active_alignment",  self._on_active_alignment,  self)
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

    def _on_alignment_changed(self, event):
        a = event.data.get("alignment")
        if a is self._alignment:
            self._update_info_label()

    def _on_section_changed(self, event):
        section = event.data.get("section")
        self._active_section = section
        if self._act_section.isChecked():
            self._highlight_section(section)
        self._update_status(section)

    def _on_selection_changed(self, event):
        """Sync FreeCAD selection highlight."""
        objects = event.data.get("objects", [])
        try:
            Gui.Selection.clearSelection()
            for obj in objects:
                Gui.Selection.addSelection(obj)
        except Exception:
            pass

    def _on_view_reset(self, event):
        self._fit_all()

    # -------------------------------------------------------------------------
    #  Data loading
    # -------------------------------------------------------------------------

    def _load_alignment(self, alignment):
        self._alignment = alignment
        self._update_info_label()
        self._select_alignment_in_tree(alignment)
        QtCore.QTimer.singleShot(100, self._fit_all)

    def _select_alignment_in_tree(self, alignment):
        """Select alignment in FreeCAD tree to make it visible in 3D."""
        try:
            Gui.Selection.clearSelection()
            Gui.Selection.addSelection(alignment)
        except Exception:
            pass

    def _update_info_label(self):
        if self._alignment:
            self._lbl_info.setText(
                "  %s  (%.1f m)  " % (
                    self._alignment.Label,
                    float(self._alignment.TotalLength)
                )
            )
        else:
            self._lbl_info.setText("  No alignment  ")

    def _update_status(self, section):
        if section:
            self._status.setText(
                "  Active section: %s  angle: %.1f deg" % (
                    section.StationLabel,
                    float(section.Angle)
                )
            )
        else:
            self._status.setText("  3D View")

    # -------------------------------------------------------------------------
    #  Camera presets (operate on FreeCAD main 3D view)
    # -------------------------------------------------------------------------

    def _get_active_view(self):
        """Return FreeCAD active 3D view or None."""
        try:
            doc = Gui.ActiveDocument
            if doc:
                return doc.ActiveView
        except Exception:
            pass
        return None

    def _cam_top(self):
        """Top view - looking down Z (plan direction)."""
        view = self._get_active_view()
        if view:
            try:
                view.viewTop()
            except Exception:
                Gui.runCommand("Std_ViewTop", 0)

    def _cam_front(self):
        """Front view - looking along Y (profile direction)."""
        view = self._get_active_view()
        if view:
            try:
                view.viewFront()
            except Exception:
                Gui.runCommand("Std_ViewFront", 0)

    def _cam_iso(self):
        """Isometric view."""
        view = self._get_active_view()
        if view:
            try:
                view.viewIsometric()
            except Exception:
                Gui.runCommand("Std_ViewIsometric", 0)

    def _fit_all(self):
        """Fit all objects in 3D view."""
        try:
            view = self._get_active_view()
            if view:
                view.fitAll()
            else:
                Gui.runCommand("Std_ViewFitAll", 0)
        except Exception:
            try:
                Gui.runCommand("Std_ViewFitAll", 0)
            except Exception:
                pass

    # -------------------------------------------------------------------------
    #  Section highlighting
    # -------------------------------------------------------------------------

    def _highlight_section(self, section_obj):
        """
        Highlight active section plane in 3D view.
        Sets section object color to highlighted state.
        Resets previous section to normal color.
        """
        try:
            doc = App.ActiveDocument
            if doc is None:
                return

            # Reset all section objects to normal color
            for obj in doc.Objects:
                if (hasattr(obj, "Proxy") and
                        getattr(obj.Proxy, "PROXY_TYPE", "") == "CrossSectionFeature"):
                    vobj = obj.ViewObject
                    if vobj:
                        vobj.ShapeColor    = (0.2, 0.6, 1.0)
                        vobj.Transparency  = 65

            # Highlight active section
            if section_obj and section_obj.ViewObject:
                section_obj.ViewObject.ShapeColor   = (1.0, 0.3, 0.0)
                section_obj.ViewObject.Transparency = 30

                # Select it so it's visible
                Gui.Selection.clearSelection()
                Gui.Selection.addSelection(section_obj)

        except Exception as e:
            App.Console.PrintWarning(
                "[View3D] Highlight section error: %s\n" % str(e)
            )

    def _on_section_toggle(self, checked):
        """Show/hide section plane highlighting."""
        if checked and self._active_section:
            self._highlight_section(self._active_section)
        else:
            self._reset_section_colors()

    def _reset_section_colors(self):
        """Reset all section planes to default color."""
        try:
            doc = App.ActiveDocument
            if doc is None:
                return
            for obj in doc.Objects:
                if (hasattr(obj, "Proxy") and
                        getattr(obj.Proxy, "PROXY_TYPE", "") == "CrossSectionFeature"):
                    vobj = obj.ViewObject
                    if vobj:
                        vobj.ShapeColor   = (0.2, 0.6, 1.0)
                        vobj.Transparency = 65
        except Exception:
            pass


# -------------------------------------------------------------------------
#  Private helpers
# -------------------------------------------------------------------------

def _get_mdi_area():
    """Return FreeCAD MDI area or None."""
    try:
        from PySide2.QtWidgets import QMdiArea
        main = Gui.getMainWindow()
        for child in main.findChildren(QMdiArea):
            return child
    except Exception:
        pass
    return None
