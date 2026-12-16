# -*- coding: utf-8 -*-
# Infrastructure Workbench - ContextMenu/InfraContextMenu.py
#
# Right-click context menu for Infrastructure objects in FreeCAD model tree.
#
# How it works:
#   FreeCAD calls workbench.setupContextMenu() when user right-clicks
#   an object in the model tree. We inspect the selected object(s) and
#   add relevant menu items depending on object type:
#
#   InfraAlignment (Route):
#     - Open Plan View
#     - Open Profile View
#     - Open Engineering Layout (Plan + Profile + Section)
#     - --- separator ---
#     - Add Cross Section
#     - Add Section Series
#     - --- separator ---
#     - Alignment Properties
#
#   InfraAlignment (Structure):
#     - Open Plan View
#     - Open Section View
#     - --- separator ---
#     - Add Cross Section
#     - Alignment Properties
#
#   CrossSection:
#     - Open Section View (at this station)
#     - Open Engineering Layout
#     - --- separator ---
#     - Edit Station...
#     - Edit Angle...
#     - Delete Section
#
#   Any other object with Shape:
#     - Open Plan View
#     - Open 3D View
#
# Registration:
#   Called from InfraWorkbench.setupContextMenu() in InitGui.py.

from InfraI18n import tr as _tr
import FreeCAD as App
import FreeCADGui as Gui

from PySide2 import QtWidgets, QtGui


# -------------------------------------------------------------------------
#  Main entry point - called from InfraWorkbench.setupContextMenu()
# -------------------------------------------------------------------------

def build_context_menu(menu, selection):
    """
    Build Infrastructure context menu for the given selection.

    Args:
        menu      - QMenu to add items to
        selection - list of selected FreeCAD objects

    Called from InfraWorkbench.setupContextMenu().
    """
    if not selection:
        return

    # Determine primary object type
    primary = selection[0]
    proxy_type = _get_proxy_type(primary)

    if proxy_type == "InfraAlignmentFeature":
        _build_alignment_menu(menu, primary)

    elif proxy_type == "CrossSectionFeature":
        _build_section_menu(menu, primary)

    elif proxy_type == "ProfileFeature":
        _build_profile_menu(menu, primary)

    else:
        # Generic object - offer basic views
        _build_generic_menu(menu, primary)


# -------------------------------------------------------------------------
#  Menu builders per object type
# -------------------------------------------------------------------------

def _build_alignment_menu(menu, obj):
    """Context menu for InfraAlignment objects."""
    atype = getattr(obj, "AlignmentType", "Route")

    # Header (disabled label showing object info)
    _add_header(menu, "%s: %s  (%.1f m)" % (
        atype, obj.Label, float(obj.TotalLength)
    ))
    menu.addSeparator()

    # --- View actions ---
    if atype in ("Alignment", "Route"):  # "Route" = legacy alias
        _add_action(
            menu, _tr("Open Plan View"),
            _tr("Open Plan View for this alignment"),
            lambda: _open_layout_for(obj, "plan")
        )
        _add_action(
            menu, _tr("Open Profile View"),
            _tr("Open Profile View for this alignment"),
            lambda: _open_layout_for(obj, "profile")
        )
        _add_action(
            menu, _tr("Engineering Layout  (Plan + Profile + Section)"),
            _tr("Open Plan, Profile and Section views"),
            lambda: _open_engineering_for(obj)
        )
    else:
        _add_action(
            menu, _tr("Open Plan View"),
            _tr("Show this structure axis in Plan View"),
            lambda: _open_layout_for(obj, "plan")
        )
        _add_action(
            menu, _tr("Open Section View"),
            _tr("Open Section View for this structure"),
            lambda: _open_layout_for(obj, "section")
        )

    menu.addSeparator()

    # --- Section actions ---
    _add_action(
        menu, _tr("Add Cross Section..."),
        _tr("Add a cross section at a station on this alignment"),
        lambda: _cmd_add_section(obj)
    )
    _add_action(
        menu, _tr("Add Section Series..."),
        _tr("Add multiple cross sections at regular interval"),
        lambda: _cmd_add_section_series(obj)
    )

    menu.addSeparator()

    # --- Edit actions ---
    _add_action(
        menu, _tr("Edit Alignment"),
        _tr("Open the Plan View in Edit mode for this alignment"),
        lambda: _cmd_edit_alignment(obj)
    )
    _add_action(
        menu, _tr("Offset Alignment..."),
        _tr("Create an alignment derived from this one (offset)"),
        lambda: _cmd_offset_alignment(obj)
    )
    if _is_derived(obj):
        _add_action(
            menu, _tr("Detach from Parent..."),
            _tr("Freeze parts of this alignment so the parent no longer moves them"),
            lambda: _cmd_detach_alignment(obj)
        )
    _add_action(
        menu, _tr("Add Points (Interactive)"),
        _tr("Continue adding points to this alignment by clicking in 3D view"),
        lambda: _cmd_add_points(obj)
    )
    _add_action(
        menu, _tr("Properties"),
        _tr("Show alignment properties in panel"),
        lambda: _cmd_show_properties(obj)
    )


def _build_profile_menu(menu, obj):
    """Context menu for Profile objects."""
    _add_header(menu, _tr("Profile: %s  (%s)") % (obj.Label, getattr(obj, "ProfileKind", "")))
    menu.addSeparator()
    if getattr(obj, "ParentAxis", None) is not None:
        _add_action(
            menu, _tr("Open Profile View"),
            _tr("Open the Profile View of this profile's alignment"),
            lambda: _open_layout_for(obj.ParentAxis, "profile")
        )
    _add_action(
        menu, _tr("Extrude Along Profile..."),
        _tr("Build a solid by moving a cross-section along this profile"),
        lambda: Gui.runCommand("Infra_ExtrudeAlongProfile")
    )
    _add_action(
        menu, _tr("Array Along Path..."),
        _tr("Place copies of the other selected object along this profile"),
        lambda: Gui.runCommand("Infra_ArrayAlongPath")
    )


def _build_section_menu(menu, obj):
    """Context menu for CrossSection objects."""
    _add_header(menu, _tr("CrossSection: %s") % obj.StationLabel)
    menu.addSeparator()

    # --- View actions ---
    _add_action(
        menu, _tr("Open Section View"),
        _tr("Open Section View at this station"),
        lambda: _open_section_view_at(obj)
    )
    _add_action(
        menu, _tr("Open Engineering Layout"),
        _tr("Open Plan + Profile + Section views"),
        lambda: _open_engineering_for_section(obj)
    )

    menu.addSeparator()

    # --- Edit actions ---
    _add_action(
        menu, _tr("Edit Station..."),
        _tr("Change station of this cross section"),
        lambda: _cmd_edit_station(obj)
    )
    _add_action(
        menu, _tr("Edit Angle..."),
        _tr("Change skew angle of this cross section"),
        lambda: _cmd_edit_angle(obj)
    )

    menu.addSeparator()

    _add_action(
        menu, _tr("Delete Section"),
        _tr("Delete this cross section"),
        lambda: _cmd_delete_section(obj),
        icon_name="delete"
    )


def _build_generic_menu(menu, obj):
    """Context menu for generic objects with Shape."""
    if not hasattr(obj, "Shape"):
        return

    _add_header(menu, _tr("Infrastructure: %s") % obj.Label)
    menu.addSeparator()

    _add_action(
        menu, _tr("Open Plan View"),
        _tr("Open Plan View"),
        lambda: _open_any_layout("plan")
    )
    _add_action(
        menu, _tr("Open Engineering Layout"),
        _tr("Open Plan + Profile + Section"),
        lambda: _open_any_layout("engineering")
    )


# -------------------------------------------------------------------------
#  Actions implementation
# -------------------------------------------------------------------------

def _open_layout_for(alignment, view_type):
    """Set alignment as active and open a specific view."""
    from Views.ViewSyncBus import get_bus
    from Views.ViewLayoutManager import ViewLayoutManager

    get_bus().set_active_alignment(alignment)

    layout_map = {
        "plan":    "plan",
        "profile": "profile",
        "section": "section",
        "3d":      "3d",
    }
    layout_key = layout_map.get(view_type, "plan")
    ViewLayoutManager.instance().open_layout(layout_key)


def _open_engineering_for(alignment):
    """Set alignment as active and open engineering layout."""
    from Views.ViewSyncBus import get_bus
    from Views.ViewLayoutManager import ViewLayoutManager, LAYOUT_ENGINEERING

    get_bus().set_active_alignment(alignment)
    ViewLayoutManager.instance().open_layout(LAYOUT_ENGINEERING)


def _open_section_view_at(section_obj):
    """Open engineering layout and activate this section."""
    parent = section_obj.ParentAlignment
    if parent is None:
        return

    from Views.ViewSyncBus import get_bus
    from Views.ViewLayoutManager import ViewLayoutManager, LAYOUT_ENGINEERING

    bus = get_bus()
    bus.set_active_alignment(parent)
    ViewLayoutManager.instance().open_layout(LAYOUT_ENGINEERING)

    # Small delay to let views initialise before activating section
    from PySide2 import QtCore
    QtCore.QTimer.singleShot(
        200, lambda: bus.set_active_section(section_obj)
    )


def _open_engineering_for_section(section_obj):
    """Open engineering layout for the parent alignment of this section."""
    parent = section_obj.ParentAlignment
    if parent:
        _open_engineering_for(parent)


def _open_any_layout(layout_key):
    """Open a layout with whatever alignment is currently active."""
    from Views.ViewLayoutManager import ViewLayoutManager
    ViewLayoutManager.instance().open_layout(layout_key)


def _cmd_add_section(alignment):
    """Run Add Cross Section command for this alignment."""
    try:
        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(alignment)
        Gui.runCommand("Infra_AddCrossSection", 0)
    except Exception as e:
        App.Console.PrintError(
            "[ContextMenu] Add section error: %s\n" % str(e)
        )


def _cmd_add_section_series(alignment):
    """Run Add Section Series command for this alignment."""
    try:
        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(alignment)
        Gui.runCommand("Infra_AddCrossSectionSeries", 0)
    except Exception as e:
        App.Console.PrintError(
            "[ContextMenu] Add section series error: %s\n" % str(e)
        )


def _is_derived(obj):
    try:
        from InfraAlignment.DerivedAlignment import is_derived
        return is_derived(obj)
    except Exception:
        return False


def _cmd_edit_alignment(alignment):
    try:
        from InfraAlignment.InfraAlignmentCommands import open_plan_for
        plan = open_plan_for(alignment)
        if plan is not None:
            plan.edit_alignment(alignment)
    except Exception as e:
        App.Console.PrintError("[ContextMenu] Edit alignment error: %s\n" % str(e))


def _cmd_offset_alignment(alignment):
    try:
        from InfraAlignment.InfraAlignmentCommands import open_plan_for
        plan = open_plan_for(alignment)
        if plan is not None:
            plan.open_offset_dialog(alignment)
    except Exception as e:
        App.Console.PrintError("[ContextMenu] Offset alignment error: %s\n" % str(e))


def _cmd_detach_alignment(alignment):
    try:
        from InfraAlignment.InfraAlignmentCommands import open_plan_for
        plan = open_plan_for(alignment.SourceAlignment)
        if plan is not None:
            plan.open_detach_dialog(alignment)
    except Exception as e:
        App.Console.PrintError("[ContextMenu] Detach error: %s\n" % str(e))


def _cmd_add_points(alignment):
    """Start interactive point adding for this alignment."""
    try:
        from InfraAlignment.InfraAlignmentCommands import AlignmentInteractiveHandler
        handler = AlignmentInteractiveHandler(alignment, auto_created=False)
        handler.start()
    except Exception as e:
        App.Console.PrintError(
            "[ContextMenu] Add points error: %s\n" % str(e)
        )


def _cmd_show_properties(obj):
    """Select object to show its properties in FreeCAD panel."""
    try:
        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(obj)
    except Exception:
        pass


def _cmd_edit_station(section_obj):
    """Quick dialog to edit section station."""
    val, ok = QtWidgets.QInputDialog.getDouble(
        Gui.getMainWindow(),
        _tr("Edit Station"),
        _tr("Station (meters):"),
        float(section_obj.Station),
        0.0, 999999.0, 2
    )
    if ok:
        section_obj.Station = val
        App.ActiveDocument.recompute()
        from Views.ViewSyncBus import get_bus
        get_bus().set_active_section(section_obj)


def _cmd_edit_angle(section_obj):
    """Quick dialog to edit section skew angle."""
    val, ok = QtWidgets.QInputDialog.getDouble(
        Gui.getMainWindow(),
        _tr("Edit Skew Angle"),
        _tr("Angle from perpendicular (degrees):\n"
        "0 = orthogonal, positive = clockwise"),
        float(section_obj.Angle),
        -89.9, 89.9, 1
    )
    if ok:
        section_obj.Angle = val
        App.ActiveDocument.recompute()
        from Views.ViewSyncBus import get_bus
        get_bus().set_active_section(section_obj)


def _cmd_delete_section(section_obj):
    """Confirm and delete a cross section."""
    reply = QtWidgets.QMessageBox.question(
        Gui.getMainWindow(),
        _tr("Delete Cross Section"),
        _tr("Delete section %s?") % section_obj.StationLabel,
        QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
        QtWidgets.QMessageBox.No
    )
    if reply == QtWidgets.QMessageBox.Yes:
        doc = App.ActiveDocument
        doc.removeObject(section_obj.Name)
        doc.recompute()
        App.Console.PrintMessage(
            "[ContextMenu] Section deleted.\n"
        )


# -------------------------------------------------------------------------
#  Qt menu helpers
# -------------------------------------------------------------------------

def _add_header(menu, text):
    """Add a disabled label as section header."""
    action = QtWidgets.QWidgetAction(menu)
    label  = QtWidgets.QLabel("  " + text + "  ")
    label.setStyleSheet(
        "font-weight: bold; color: #555; "
        "padding: 4px 8px; font-size: 11px;"
    )
    action.setDefaultWidget(label)
    action.setEnabled(False)
    menu.addAction(action)


def _add_action(menu, text, tooltip, callback, icon_name=None):
    """Add a clickable action to the menu."""
    action = QtWidgets.QAction(text, menu)
    action.setToolTip(tooltip)
    action.triggered.connect(callback)

    if icon_name:
        icon = QtGui.QIcon.fromTheme(icon_name)
        if not icon.isNull():
            action.setIcon(icon)

    menu.addAction(action)
    return action


# -------------------------------------------------------------------------
#  Helper
# -------------------------------------------------------------------------

def _get_proxy_type(obj):
    """Safely get PROXY_TYPE from object's Proxy."""
    if hasattr(obj, "Proxy"):
        return getattr(obj.Proxy, "PROXY_TYPE", "")
    return ""
