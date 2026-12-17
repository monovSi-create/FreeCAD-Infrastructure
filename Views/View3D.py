# -*- coding: utf-8 -*-
# Infrastructure Workbench - Views/View3D.py
#
# View3D - wrapper around FreeCAD native 3D viewport.
#
# FreeCAD already has an excellent 3D viewer, so we don't reinvent it.
# This module:
#   1. Embeds the native FreeCAD viewer inside our layout system:
#      a real 3D view of the document is created and moved out of the MDI
#      area into this widget (navigation, selection, navi cube all work)
#   2. Connects it to ViewSyncBus (selection sync, active section highlight)
#   3. Adds a small toolbar with Infrastructure-specific camera presets:
#      - Top (plan view camera)
#      - Front (profile view direction)
#      - Fit alignment
#      - Highlight active section plane
#   4. Shows active section plane highlighted in 3D when section changes

from InfraI18n import tr as _tr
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
        self.setWindowTitle(_tr("3D View"))
        self.setMinimumSize(300, 250)

        self._alignment      = alignment
        self._active_section = None
        self._viewer_widget  = None   # native Gui::View3DInventor widget
        self._view           = None   # its Python view object
        self._view_doc       = None   # name of the document it shows
        self._window         = None   # watched QMdiSubWindow
        self._creating       = False  # view creation in progress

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

        # The native viewer is added here on first show (_ensure_viewer)
        self._placeholder = QtWidgets.QLabel(_tr("3D View\n\nNo open document"))
        self._placeholder.setAlignment(Qt.AlignCenter)
        self._placeholder.setStyleSheet(
            "background: #1e1e2e; color: #8888aa; font-size: 13px;"
        )
        self._viewer_layout = QtWidgets.QVBoxLayout()
        self._viewer_layout.setContentsMargins(0, 0, 0, 0)
        self._viewer_layout.addWidget(self._placeholder)
        layout.addLayout(self._viewer_layout, 1)

        from Views.CoordSystems import install_tab_cycle
        install_tab_cycle(self)   # Tab = next coordinate system

        # Status bar
        self._status = QtWidgets.QLabel(_tr("  3D View"))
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
        tb.addWidget(QtWidgets.QLabel(_tr(" CS: ")))
        self._cs_selector = CoordSystemSelector(self)
        tb.addWidget(self._cs_selector)
        tb.addSeparator()

        # Camera presets
        act_top = QtWidgets.QAction(_tr("Top"), self)
        act_top.setToolTip(_tr("Top view (plan direction)"))
        act_top.triggered.connect(self._cam_top)
        tb.addAction(act_top)

        act_front = QtWidgets.QAction(_tr("Front"), self)
        act_front.setToolTip(_tr("Front view (profile direction)"))
        act_front.triggered.connect(self._cam_front)
        tb.addAction(act_front)

        act_iso = QtWidgets.QAction(_tr("Iso"), self)
        act_iso.setToolTip(_tr("Isometric view"))
        act_iso.triggered.connect(self._cam_iso)
        tb.addAction(act_iso)

        tb.addSeparator()

        act_fit = QtWidgets.QAction(_tr("Fit All"), self)
        act_fit.setShortcut("F")
        act_fit.setToolTip(_tr("Fit alignment in view"))
        act_fit.triggered.connect(self._fit_all)
        tb.addAction(act_fit)

        tb.addSeparator()

        # Section highlight toggle
        self._act_section = QtWidgets.QAction(_tr("Show Section"), self)
        self._act_section.setCheckable(True)
        self._act_section.setChecked(True)
        self._act_section.setToolTip(
            _tr("Highlight active cross section plane in 3D")
        )
        self._act_section.toggled.connect(self._on_section_toggle)
        tb.addAction(self._act_section)

        tb.addSeparator()

        # Alignment info label
        self._lbl_info = QtWidgets.QLabel(_tr("  No alignment  "))
        self._lbl_info.setStyleSheet("color: #666; font-size: 11px;")
        tb.addWidget(self._lbl_info)

        return tb

    # -------------------------------------------------------------------------
    #  Native viewer creation
    # -------------------------------------------------------------------------

    def showEvent(self, event):
        super().showEvent(event)
        self._watch_window()
        # deferred: creating a view inside a show event is not safe
        QtCore.QTimer.singleShot(0, self._ensure_viewer)

    def _watch_window(self):
        """Closing the MDI tab does not reach child widgets - watch it."""
        parent = self.parentWidget()
        while parent is not None and not isinstance(parent, QtWidgets.QMdiSubWindow):
            parent = parent.parentWidget()
        if parent is not None and parent is not self._window:
            self._window = parent
            parent.installEventFilter(self)

    def eventFilter(self, watched, event):
        if watched is self._window and event.type() == QtCore.QEvent.Close:
            self._release_viewer()
        return super().eventFilter(watched, event)

    def _target_document(self):
        """Name of the document to show: of the alignment, else the active one."""
        try:
            if self._alignment is not None:
                return self._alignment.Document.Name
        except (ReferenceError, RuntimeError):
            self._alignment = None   # deleted object
        doc = App.ActiveDocument
        return doc.Name if doc is not None else None

    def _viewer_alive(self):
        if self._viewer_widget is None:
            return False
        try:
            self._viewer_widget.objectName()
            return True
        except RuntimeError:         # closed together with its document
            self._viewer_widget = None
            self._view = None
            self._view_doc = None
            return False

    def _ensure_viewer(self):
        """Embed a 3D view of the target document (no-op if already there)."""
        try:
            # creating a view processes events: no re-entry
            if self._creating or not self.isVisible():
                return
            name = self._target_document()
            alive = self._viewer_alive()
            if alive and name == self._view_doc:
                return
            if alive:
                self._release_viewer()
            self._creating = True
            try:
                created = name is not None and self._create_viewer(name)
            finally:
                self._creating = False
            if not created:
                self._placeholder.show()
                return
            self._placeholder.hide()
            QtCore.QTimer.singleShot(100, self._first_fit)
        except RuntimeError:
            pass                     # this widget is already deleted

    def _create_viewer(self, doc_name):
        """
        Create a new 3D view of the document and move it into this widget.

        Gui.createViewer() is no use here: it opens an empty viewer that
        shows no document.
        """
        try:
            mdi = _get_mdi_area()
            if mdi is None:
                return False
            if App.ActiveDocument is None or App.ActiveDocument.Name != doc_name:
                App.setActiveDocument(doc_name)
            previous = mdi.activeSubWindow()
            before = mdi.subWindowList()
            states = [(w, w.windowState()) for w in before]
            Gui.runCommand("Std_ViewCreate", 0)
            added = [w for w in mdi.subWindowList() if w not in before]
            if not added:
                return False
            sub = added[-1]
            mdi.setActiveSubWindow(sub)
            view = Gui.getDocument(doc_name).ActiveView
            widget = sub.widget()

            # take the view out of its MDI tab, drop the empty tab
            sub.setWidget(None)
            mdi.removeSubWindow(sub)
            sub.deleteLater()
            self._viewer_layout.addWidget(widget)
            widget.show()
            # the temporary tab un-maximized the other ones: put them back
            for w, state in states:
                w.setWindowState(state)
            if previous is not None:
                mdi.setActiveSubWindow(previous)

            self._viewer_widget = widget
            self._view = view
            self._view_doc = doc_name
            return True
        except Exception as e:
            App.Console.PrintWarning(
                "[View3D] Could not create embedded viewer: %s\n" % str(e)
            )
            return False

    def _release_viewer(self):
        """Delete the embedded view (the document detaches it itself)."""
        if not self._viewer_alive():
            return
        widget = self._viewer_widget
        self._viewer_widget = None
        self._view = None
        self._view_doc = None
        widget.hide()
        widget.deleteLater()
        self._placeholder.show()

    def _first_fit(self):
        self._cam_iso()
        self._fit_all()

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
        self._release_viewer()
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
        QtCore.QTimer.singleShot(0, self._ensure_viewer)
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
                _tr("  %s  (%.1f m)  ") % (
                    self._alignment.Label,
                    float(self._alignment.TotalLength)
                )
            )
        else:
            self._lbl_info.setText(_tr("  No alignment  "))

    def _update_status(self, section):
        if section:
            self._status.setText(
                _tr("  Active section: %s  angle: %.1f deg") % (
                    section.StationLabel,
                    float(section.Angle)
                )
            )
        else:
            self._status.setText(_tr("  3D View"))

    # -------------------------------------------------------------------------
    #  Camera presets (operate on FreeCAD main 3D view)
    # -------------------------------------------------------------------------

    def _get_active_view(self):
        """Return the embedded 3D view or None."""
        try:
            if self._viewer_alive():
                return self._view
        except RuntimeError:
            pass
        return None

    def _cam_top(self):
        """Top view - looking down Z (plan direction)."""
        view = self._get_active_view()
        if view:
            view.viewTop()

    def _cam_front(self):
        """Front view - looking along Y (profile direction)."""
        view = self._get_active_view()
        if view:
            view.viewFront()

    def _cam_iso(self):
        """Isometric view."""
        view = self._get_active_view()
        if view:
            view.viewIsometric()

    def _fit_all(self):
        """Fit all objects in 3D view."""
        view = self._get_active_view()
        if view:
            view.fitAll()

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
