# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraProfile/ProfileViewProvider.py
#
# ViewProvider for Profile objects.
# Handles only visual representation of the 3D profile polyline:
#   - line color and width
#   - icon in model tree
#   - right-click context menu
#
# Unlike InfraAlignment (hidden in 3D, shown in PlanView), a Profile IS
# visible in the 3D model by default: it is the vertical geometry the user
# wants to see lifted into space. The 2D editing happens in ProfileView,
# but the resulting polyline lives in the 3D viewport.

import os
import FreeCAD as App
import FreeCADGui as Gui


# Visual style, RGB in [0.0, 1.0]
PROFILE_COLOR  = (0.85, 0.10, 0.10)   # red - design line convention
LINE_WIDTH     = 2.5
POINT_COLOR    = (0.85, 0.10, 0.10)
POINT_SIZE     = 5.0


class ProfileViewProvider:
    """
    ViewProvider for Profile.
    Loaded only when FreeCAD runs with GUI (FreeCAD.GuiUp == True).
    Shows the profile polyline in the 3D viewport.
    """

    def __init__(self, vobj):
        vobj.Proxy = self
        self._apply_visual(vobj)

    # -------------------------------------------------------------------------
    #  Required FreeCAD ViewProvider interface
    # -------------------------------------------------------------------------

    def attach(self, vobj):
        self.Object = vobj.Object
        # Visible in 3D by default - the profile is meant to be seen in space.

    def getDisplayModes(self, vobj):
        return ["Flat Lines", "Wireframe"]

    def getDefaultDisplayMode(self):
        return "Flat Lines"

    def updateData(self, obj, prop):
        pass

    def onChanged(self, vobj, prop):
        pass

    def getIcon(self):
        icons_dir = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "Icons"
        )
        icon_path = os.path.join(icons_dir, "profile.svg")
        if os.path.exists(icon_path):
            return icon_path
        return ""

    def setEdit(self, vobj, mode=0):
        return False

    def unsetEdit(self, vobj, mode=0):
        return False

    def doubleClicked(self, vobj):
        """Double-click opens the Profile View focused on this profile's axis."""
        try:
            from Views.ViewLayoutManager import ViewLayoutManager, LAYOUT_PROFILE
            from Views.ViewSyncBus import get_bus
            axis = getattr(vobj.Object, "ParentAxis", None)
            if axis is not None:
                get_bus().set_active_alignment(axis)
            ViewLayoutManager.instance().open_layout(LAYOUT_PROFILE)
        except Exception as e:
            App.Console.PrintError(
                "[Profile] doubleClicked error: %s\n" % str(e)
            )
        return True

    def setupContextMenu(self, vobj, menu):
        try:
            from ContextMenu.InfraContextMenu import build_context_menu
            selection = Gui.Selection.getSelection()
            if not selection:
                selection = [vobj.Object]
            build_context_menu(menu, selection)
        except Exception as e:
            App.Console.PrintError(
                "[Profile] Context menu error: %s\n" % str(e)
            )
        return True

    def __getstate__(self):
        return None

    def __setstate__(self, state):
        return None

    # -------------------------------------------------------------------------
    #  Visual helpers
    # -------------------------------------------------------------------------

    def _apply_visual(self, vobj):
        try:
            vobj.LineColor  = PROFILE_COLOR
            vobj.LineWidth  = LINE_WIDTH
            vobj.PointColor = POINT_COLOR
            vobj.PointSize  = POINT_SIZE
        except Exception as e:
            App.Console.PrintWarning(
                "[Profile] ViewProvider._apply_visual: %s\n" % str(e)
            )


# -------------------------------------------------------------------------
#  Attach helper (called from factory commands after make_profile)
# -------------------------------------------------------------------------

def attach_view_provider(obj):
    """
    Attach ProfileViewProvider to a newly created profile object.
    Must be called after make_profile() and before recompute().

    Example:
        obj = make_profile(parent_axis, "DesignLine")
        attach_view_provider(obj)
        App.ActiveDocument.recompute()
    """
    if obj.ViewObject:
        ProfileViewProvider(obj.ViewObject)
