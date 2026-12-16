# -*- coding: utf-8 -*-
# Infrastructure Workbench - Views/ViewLayoutManager.py
#
# ViewLayoutManager - opens views and manages split layouts inside FreeCAD MDI.
#
# Layouts available:
#   Single : plan / profile / section / 3d  (full MDI area)
#   Double : any 2 views side by side
#   Triple : 1 top + 2 bottom
#   Quad   : 2x2 grid (all four views)
#
# Each layout is a QSplitter containing the view widgets.
# The manager tracks open views so they share the same ViewSyncBus.

from InfraI18n import tr as _tr
import FreeCAD as App
import FreeCADGui as Gui


# Layout constants - used as keys in menus and commands
LAYOUT_PLAN      = "plan"
LAYOUT_PROFILE   = "profile"
LAYOUT_SECTION   = "section"
LAYOUT_3D        = "3d"

LAYOUT_PLAN_PROFILE   = "plan+profile"
LAYOUT_PLAN_SECTION   = "plan+section"
LAYOUT_PLAN_3D        = "plan+3d"
LAYOUT_PROFILE_SECTION= "profile+section"
LAYOUT_PROFILE_3D     = "profile+3d"
LAYOUT_SECTION_3D     = "section+3d"

LAYOUT_PLAN_PROFILE_SECTION = "plan+profile+section"
LAYOUT_PLAN_PROFILE_3D      = "plan+profile+3d"
LAYOUT_PLAN_SECTION_3D      = "plan+section+3d"

LAYOUT_ALL = "all"
LAYOUT_ENGINEERING = "engineering"  # Plan(top-left) + Profile(bottom-left) + Section(right)


class ViewLayoutManager:
    """
    Manages creation and lifecycle of Infrastructure view panels.

    Usage:
        mgr = ViewLayoutManager.instance()
        mgr.open_layout(LAYOUT_PLAN)
        mgr.open_layout(LAYOUT_ALL)
        mgr.close_all()
    """

    _instance = None

    @classmethod
    def instance(cls):
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    def __init__(self):
        # Track open view widgets: { layout_key: QWidget }
        self._open_layouts = {}
        App.Console.PrintLog("[ViewLayoutManager] Initialized\n")

    # -------------------------------------------------------------------------
    #  Public API
    # -------------------------------------------------------------------------

    def open_layout(self, layout_key):
        """
        Open a view layout in the FreeCAD MDI area.

        If the layout is already open, brings it to front.
        Automatically resolves the active alignment from selection
        or from the bus.

        Args:
            layout_key - one of the LAYOUT_* constants

        Example:
            ViewLayoutManager.instance().open_layout(LAYOUT_ALL)
        """
        alignment = self._resolve_alignment()

        # Reuse an already open layout instead of rebuilding it: the views
        # draw the whole document, so nothing needs to be recreated and
        # nothing is lost.
        existing = self._open_layouts.get(layout_key)
        if existing is not None:
            if self._raise_existing(existing):
                if alignment is not None:
                    from Views.ViewSyncBus import get_bus
                    get_bus().set_active_alignment(alignment)
                return
            del self._open_layouts[layout_key]

        # Build the layout widget
        widget = self._build_layout(layout_key, alignment)
        if widget is None:
            App.Console.PrintWarning(
                "[ViewLayoutManager] Unknown layout: %s\n" % layout_key
            )
            return

        # Embed in FreeCAD MDI
        mdi = _get_mdi_area()
        if mdi is not None:
            sub = mdi.addSubWindow(widget)
            sub.setWindowTitle(_tr("Infrastructure - %s") % layout_key)
            sub.show()
            widget.show()
        else:
            # Fallback: standalone window
            widget.setWindowTitle(_tr("Infrastructure - %s") % layout_key)
            widget.resize(1200, 800)
            widget.show()

        self._open_layouts[layout_key] = widget

        # Announce active alignment to all views
        if alignment is not None:
            from Views.ViewSyncBus import get_bus
            get_bus().set_active_alignment(alignment)

        App.Console.PrintLog(
            "[ViewLayoutManager] Opened layout '%s'\n" % layout_key
        )

    @staticmethod
    def _raise_existing(widget):
        """Bring an open layout to front. Return False if it is dead/closed."""
        try:
            if not widget.isVisible() and widget.parentWidget() is None:
                return False
            sub = widget.parentWidget()
            while sub is not None and sub.metaObject().className() != "QMdiSubWindow":
                sub = sub.parentWidget()
            if sub is not None:
                sub.show()
                sub.setFocus()
                mdi = sub.mdiArea()
                if mdi is not None:
                    mdi.setActiveSubWindow(sub)
            else:
                widget.raise_()
            return True
        except RuntimeError:
            # underlying C++ object was deleted (window closed by the user)
            return False

    def close_all(self):
        """Close all open Infrastructure view layouts."""
        for key, widget in list(self._open_layouts.items()):
            try:
                widget.close()
            except Exception:
                pass
        self._open_layouts.clear()
        App.Console.PrintLog("[ViewLayoutManager] All layouts closed\n")

    def get_open_layouts(self):
        """Return dict of currently open layouts."""
        return dict(self._open_layouts)

    # -------------------------------------------------------------------------
    #  Layout builders
    # -------------------------------------------------------------------------

    def _build_layout(self, layout_key, alignment):
        """Build and return a QWidget for the requested layout."""
        from PySide2 import QtWidgets, QtCore

        builders = {
            LAYOUT_PLAN:    lambda: self._make_single("plan",    alignment),
            LAYOUT_PROFILE: lambda: self._make_single("profile", alignment),
            LAYOUT_SECTION: lambda: self._make_single("section", alignment),
            LAYOUT_3D:      lambda: self._make_single("3d",      alignment),

            LAYOUT_PLAN_PROFILE:    lambda: self._make_split_h(["plan",    "profile"], alignment),
            LAYOUT_PLAN_SECTION:    lambda: self._make_split_h(["plan",    "section"], alignment),
            LAYOUT_PLAN_3D:         lambda: self._make_split_h(["plan",    "3d"],      alignment),
            LAYOUT_PROFILE_SECTION: lambda: self._make_split_h(["profile", "section"], alignment),
            LAYOUT_PROFILE_3D:      lambda: self._make_split_h(["profile", "3d"],      alignment),
            LAYOUT_SECTION_3D:      lambda: self._make_split_h(["section", "3d"],      alignment),

            LAYOUT_PLAN_PROFILE_SECTION: lambda: self._make_triple(["plan", "profile", "section"], alignment),
            LAYOUT_PLAN_PROFILE_3D:      lambda: self._make_triple(["plan", "profile", "3d"],      alignment),
            LAYOUT_PLAN_SECTION_3D:      lambda: self._make_triple(["plan", "section", "3d"],      alignment),

            LAYOUT_ALL: lambda: self._make_quad(alignment),
            LAYOUT_ENGINEERING: lambda: self._make_engineering(alignment),
        }

        builder = builders.get(layout_key)
        if builder is None:
            return None
        return builder()

    def _make_single(self, view_type, alignment):
        """Single view filling the whole panel."""
        return _wrap(_make_view_widget(view_type, alignment))

    def _make_split_h(self, view_types, alignment):
        """Two views side by side (horizontal split)."""
        from PySide2 import QtWidgets, QtCore

        splitter = QtWidgets.QSplitter(QtCore.Qt.Horizontal)
        for vt in view_types:
            splitter.addWidget(_make_view_widget(vt, alignment))
        splitter.setSizes([500, 500])
        return _wrap(splitter)

    def _make_triple(self, view_types, alignment):
        """
        Triple layout: one view on top, two below.
            [ view_types[0]              ]
            [ view_types[1] | view_types[2] ]
        """
        from PySide2 import QtWidgets, QtCore

        outer = QtWidgets.QSplitter(QtCore.Qt.Vertical)

        top = _make_view_widget(view_types[0], alignment)
        outer.addWidget(top)

        bottom = QtWidgets.QSplitter(QtCore.Qt.Horizontal)
        bottom.addWidget(_make_view_widget(view_types[1], alignment))
        bottom.addWidget(_make_view_widget(view_types[2], alignment))
        bottom.setSizes([500, 500])
        outer.addWidget(bottom)

        outer.setSizes([400, 400])
        return _wrap(outer)

    def _make_engineering(self, alignment):
        """
        Classic engineering layout:
          Left 60%:  Plan (top) + Profile (bottom)
          Right 40%: Section
        """
        from PySide2 import QtWidgets, QtCore

        # Outer: horizontal split (left 60% / right 40%)
        outer = QtWidgets.QSplitter(QtCore.Qt.Horizontal)

        # Left side: vertical split (Plan top / Profile bottom)
        left = QtWidgets.QSplitter(QtCore.Qt.Vertical)
        left.addWidget(_make_view_widget("plan",    alignment))
        left.addWidget(_make_view_widget("profile", alignment))
        left.setSizes([500, 500])

        # Right side: Section
        right = _make_view_widget("section", alignment)

        outer.addWidget(left)
        outer.addWidget(right)
        outer.setSizes([600, 400])   # 60% / 40%
        return _wrap(outer)

    def _make_quad(self, alignment):
        """
        2x2 grid of all four views:
            [ Plan    | Section ]
            [ Profile | 3D      ]
        """
        from PySide2 import QtWidgets, QtCore

        outer = QtWidgets.QSplitter(QtCore.Qt.Vertical)

        top = QtWidgets.QSplitter(QtCore.Qt.Horizontal)
        top.addWidget(_make_view_widget("plan",    alignment))
        top.addWidget(_make_view_widget("section", alignment))
        top.setSizes([500, 500])

        bottom = QtWidgets.QSplitter(QtCore.Qt.Horizontal)
        bottom.addWidget(_make_view_widget("profile", alignment))
        bottom.addWidget(_make_view_widget("3d",      alignment))
        bottom.setSizes([500, 500])

        outer.addWidget(top)
        outer.addWidget(bottom)
        outer.setSizes([400, 400])
        return _wrap(outer)

    # -------------------------------------------------------------------------
    #  Alignment resolution
    # -------------------------------------------------------------------------

    def _resolve_alignment(self):
        """
        Find the alignment to display:
        1. Currently selected InfraAlignment in FreeCAD tree
        2. Active alignment stored in ViewSyncBus
        3. First InfraAlignment found in active document
        4. None (views will show empty state)
        """
        # 1. Selected object
        for obj in Gui.Selection.getSelection():
            if hasattr(obj, "AlignmentType"):
                return obj

        # 2. Bus state
        from Views.ViewSyncBus import get_bus
        active = get_bus().get_active_alignment()
        if active is not None:
            return active

        # 3. First in document
        doc = App.ActiveDocument
        if doc:
            for obj in doc.Objects:
                if hasattr(obj, "AlignmentType"):
                    return obj

        return None


# -------------------------------------------------------------------------
#  Private helpers
# -------------------------------------------------------------------------

def _make_view_widget(view_type, alignment):
    """
    Instantiate the correct view widget for a given type string.
    Returns a QWidget ready to embed.
    """
    try:
        if view_type == "plan":
            from Views.PlanView import PlanView
            return PlanView(alignment)

        elif view_type == "profile":
            from Views.ProfileView import ProfileView
            return ProfileView(alignment)

        elif view_type == "section":
            from Views.SectionView import SectionView
            return SectionView(alignment)

        elif view_type == "3d":
            from Views.View3D import View3D
            return View3D(alignment)

        else:
            return _make_placeholder(view_type)

    except Exception as e:
        App.Console.PrintError(
            "[ViewLayoutManager] Could not create '%s' view: %s\n"
            % (view_type, str(e))
        )
        return _make_placeholder(view_type + " (error)")


def _make_3d_placeholder(alignment):
    """
    Placeholder for 3D view - uses FreeCAD's native viewer.
    Full 3D view implementation in View3D.py.
    """
    from PySide2 import QtWidgets
    label = QtWidgets.QLabel(_tr("3D View\n(uses FreeCAD native viewport)"))
    label.setAlignment(__import__("PySide2.QtCore", fromlist=["Qt"]).Qt.AlignCenter)
    label.setStyleSheet("background: #1a1a2e; color: #aaaacc; font-size: 14px;")
    return label


def _make_placeholder(label_text):
    """Temporary placeholder widget shown when a view is not yet implemented."""
    from PySide2 import QtWidgets, QtCore
    label = QtWidgets.QLabel(label_text)
    label.setAlignment(QtCore.Qt.AlignCenter)
    label.setStyleSheet(
        "background: #f5f5f5; color: #888; "
        "font-size: 13px; border: 1px dashed #ccc;"
    )
    return label


def _wrap(widget):
    """Wrap a widget in a container with minimal margins."""
    from PySide2 import QtWidgets
    container = QtWidgets.QWidget()
    layout = QtWidgets.QVBoxLayout(container)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(0)
    layout.addWidget(widget)
    return container


def _get_mdi_area():
    """Return FreeCAD's main MDI area widget, or None."""
    try:
        main_win = Gui.getMainWindow()
        for child in main_win.findChildren(
            __import__("PySide2.QtWidgets", fromlist=["QMdiArea"]).QMdiArea
        ):
            return child
    except Exception:
        pass
    return None
