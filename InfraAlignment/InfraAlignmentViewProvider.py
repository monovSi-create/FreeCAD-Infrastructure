# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraAlignment/InfraAlignmentViewProvider.py
#
# ViewProvider for InfraAlignment objects.
# Handles only visual representation:
#   - line color and width
#   - icon in model tree
#   - right-click context menu
#
# By default the 3D object is hidden (Visibility = False):
# the primary visualization is PlanView (2D engineering drawing).

import os
import FreeCAD as App
import FreeCADGui as Gui


LINE_COLOR = (1.0, 0.5, 0.0)   # orange
LINE_WIDTH = 3.0


class InfraAlignmentViewProvider:
    """
    ViewProvider for InfraAlignment.
    Loaded only when FreeCAD runs with GUI (FreeCAD.GuiUp == True).
    """

    def __init__(self, vobj):
        vobj.Proxy = self
        self._apply_visual(vobj)

    # -------------------------------------------------------------------------
    #  Required FreeCAD ViewProvider interface
    # -------------------------------------------------------------------------

    def attach(self, vobj):
        self.Object = vobj.Object
        # Hidden in 3D by default - primary visualization is PlanView
        vobj.Visibility = False

    def getDisplayModes(self, vobj):
        return ["Flat Lines"]

    def getDefaultDisplayMode(self):
        return "Flat Lines"

    def updateData(self, obj, prop):
        pass

    def onChanged(self, vobj, prop):
        pass

    def getIcon(self):
        icon_path = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "Icons", "alignment_route.svg"
        )
        return icon_path if os.path.exists(icon_path) else ""

    def setEdit(self, vobj, mode=0):
        return False

    def unsetEdit(self, vobj, mode=0):
        return False

    def doubleClicked(self, vobj):
        App.Console.PrintMessage(
            "[InfraAlignment] Double-clicked: %s\n" % vobj.Object.Label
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
                "[InfraAlignment] Context menu error: %s\n" % str(e)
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
            vobj.LineColor  = LINE_COLOR
            vobj.LineWidth  = LINE_WIDTH
            vobj.PointColor = LINE_COLOR
            vobj.PointSize  = 4.0
        except Exception as e:
            App.Console.PrintWarning(
                "[InfraAlignment] ViewProvider._apply_visual: %s\n" % str(e)
            )


# -------------------------------------------------------------------------
#  Attach helper (called from factory commands after make_infra_alignment)
# -------------------------------------------------------------------------

def attach_view_provider(obj):
    """
    Attach InfraAlignmentViewProvider to a newly created alignment object.
    Must be called after make_infra_alignment() and before recompute().

    Example:
        obj = make_infra_alignment("MainRoad")
        attach_view_provider(obj)
        App.ActiveDocument.recompute()
    """
    if obj.ViewObject:
        InfraAlignmentViewProvider(obj.ViewObject)
