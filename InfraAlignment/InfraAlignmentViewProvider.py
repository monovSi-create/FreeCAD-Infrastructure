# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraAlignment/InfraAlignmentViewProvider.py
#
# ViewProvider for InfraAlignment objects.
# Handles only visual representation:
#   - line color and width (depends on axis subtype)
#   - icon in model tree
#   - right-click context menu
#
# By default the 3D object is hidden (Visibility = False):
# the primary visualization is PlanView (2D engineering drawing).

import os
import FreeCAD as App
import FreeCADGui as Gui


# Line colors per axis subtype, RGB in [0.0, 1.0]
COLORS = {
    "Alignment": (1.0, 0.5, 0.0),   # orange - main alignment axis
    "Structure": (0.0, 0.5, 1.0),   # blue   - structure axis
    "Route":     (1.0, 0.5, 0.0),   # legacy alias for Alignment
}

LINE_WIDTH = {
    "Alignment": 3.0,
    "Structure": 2.0,
    "Route":     3.0,
}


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
        if prop == "AlignmentType":
            self._apply_visual(obj.ViewObject)

    def onChanged(self, vobj, prop):
        pass

    def getIcon(self):
        obj = self.Object if hasattr(self, "Object") else None
        icons_dir = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "Icons"
        )
        if obj and hasattr(obj, "AlignmentType"):
            atype = obj.AlignmentType
            if atype in ("Alignment", "Route"):
                icon_path = os.path.join(icons_dir, "alignment_route.svg")
            else:
                icon_path = os.path.join(icons_dir, "alignment_structure.svg")
            if os.path.exists(icon_path):
                return icon_path
        return ""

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
            obj   = vobj.Object
            atype = obj.AlignmentType if hasattr(obj, "AlignmentType") else "Alignment"
            color = COLORS.get(atype, (0.5, 0.5, 0.5))
            width = LINE_WIDTH.get(atype, 2.0)
            vobj.LineColor  = color
            vobj.LineWidth  = width
            vobj.PointColor = color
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
        obj = make_infra_alignment("MainRoad", "Alignment")
        attach_view_provider(obj)
        App.ActiveDocument.recompute()
    """
    if obj.ViewObject:
        InfraAlignmentViewProvider(obj.ViewObject)
