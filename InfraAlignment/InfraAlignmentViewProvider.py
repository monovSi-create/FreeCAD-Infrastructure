# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraAlignment/InfraAlignmentViewProvider.py
#
# ViewProvider for InfraAlignment objects.
# Handles only visual representation:
#   - line color and width (depends on axis type)
#   - icon in model tree
#   - right-click context menu

import os
import FreeCAD as App
import FreeCADGui as Gui

# Line colors per axis type (R, G, B) in range 0.0-1.0
COLORS = {
    "Route":     (1.0, 0.5, 0.0),   # orange - main route axis
    "Structure": (0.0, 0.5, 1.0),   # blue   - structure axis
}

LINE_WIDTH = {
    "Route":     3.0,
    "Structure": 2.0,
}


class InfraAlignmentViewProvider:
    """
    ViewProvider for InfraAlignment.
    Loaded only when FreeCAD runs with GUI.
    """

    def __init__(self, vobj):
        vobj.Proxy = self
        self._apply_visual(vobj)

    # -------------------------------------------------------------------------
    #  Required FreeCAD ViewProvider methods
    # -------------------------------------------------------------------------

    def attach(self, vobj):
        self.Object = vobj.Object
        # —крываем в 3D - ось видна только в PlanView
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
            if obj.AlignmentType == "Route":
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
            import FreeCADGui as Gui
            selection = Gui.Selection.getSelection()
            if not selection:
                selection = [vobj.Object]
            build_context_menu(menu, selection)
        except Exception as e:
            import FreeCAD as App
            App.Console.PrintError(
                "[InfraAlignment] Context menu error: %s" % str(e)
            )
        return True

    def __getstate__(self):
        return None

    def __setstate__(self, state):
        return None

    # -------------------------------------------------------------------------

    def _apply_visual(self, vobj):
        """
        try:
            obj   = vobj.Object
            atype = obj.AlignmentType if hasattr(obj, "AlignmentType") else "Route"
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
         """
        pass

    def _cmd_add_points(self):
        from InfraAlignment.InfraAlignmentCommands import AlignmentInteractiveHandler
        handler = AlignmentInteractiveHandler(self.Object)
        handler.start()

    def _cmd_show_stationing(self):
        App.Console.PrintMessage(
            "[InfraAlignment] Show stationing - planned for v0.2\n"
        )


# -------------------------------------------------------------------------
#  Attach helper
# -------------------------------------------------------------------------

def attach_view_provider(obj):
    """
    Attach InfraAlignmentViewProvider to an object.
    Call after make_infra_alignment().

    Example:
        obj = make_infra_alignment("BridgeAxis", "Structure")
        attach_view_provider(obj)
    """
    if obj.ViewObject:
        InfraAlignmentViewProvider(obj.ViewObject)
