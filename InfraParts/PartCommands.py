# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraParts/PartCommands.py
#
#   Infra_NewPart          new linear part (template along a profile, or a solid)
#   Infra_EditPart         part dialog of the selected part
#   Infra_AddPartElements  elements along the path of the selected part

from InfraI18n import tr as _tr
import FreeCAD as App
import FreeCADGui as Gui

from InfraParts import Parts as P
from InfraParts.PartViewProvider import icon_path


def selected_part():
    for o in Gui.Selection.getSelection() if App.ActiveDocument else []:
        if P.is_part(o):
            return o
        if P.is_array(o):
            p = P.part_of(o)
            if p is not None:
                return p
    return None


class Cmd_NewPart:
    def GetResources(self):
        return {"Pixmap": icon_path("part.svg"),
                "MenuText": _tr("New linear part..."),
                "ToolTip": _tr("A part of one material: a section template extruded along a "
                           "profile (or an existing solid), to which elements along the "
                           "path are fused or cut")}

    def IsActive(self):
        return App.ActiveDocument is not None

    def Activated(self):
        from Views.PartDialogs import new_part
        new_part()


class Cmd_EditPart:
    def GetResources(self):
        return {"Pixmap": icon_path("part.svg"),
                "MenuText": _tr("Edit part..."),
                "ToolTip": _tr("Name, material, template parameters of this part, extent and "
                           "elements of the selected part")}

    def IsActive(self):
        return selected_part() is not None

    def Activated(self):
        from Views.PartDialogs import edit_part
        edit_part(selected_part())


class Cmd_AddPartElements:
    def GetResources(self):
        return {"Pixmap": icon_path("part_array.svg"),
                "MenuText": _tr("Add elements along the part..."),
                "ToolTip": _tr("Blocks (or solids) along the path of the selected part with a "
                           "spacing or at stations, hung on a template point; fused, cut, "
                           "separate or kept as cutters for an assembly")}

    def IsActive(self):
        return selected_part() is not None

    def Activated(self):
        from Views.PartDialogs import add_elements
        from InfraBlocks import Blocks as B
        blk = next((o for o in Gui.Selection.getSelection() if B.is_block(o)), None)
        add_elements(selected_part(), block=blk)


def selected_assembly():
    from InfraParts import Assemblies as A
    for o in Gui.Selection.getSelection() if App.ActiveDocument else []:
        if A.is_assembly(o):
            return o
        p = A.parent_of(o)
        if p is not None:
            return p
    return None


class Cmd_NewAssembly:
    def GetResources(self):
        return {"Pixmap": icon_path("assembly.svg"),
                "MenuText": _tr("New assembly..."),
                "ToolTip": _tr("A construction of separate bodies with their own materials along "
                           "a profile: bodies from section templates, elements of blocks, "
                           "copies of other parts / assemblies, cavities cut by other bodies")}

    def IsActive(self):
        return App.ActiveDocument is not None

    def Activated(self):
        from Views.AssemblyDialogs import new_assembly
        new_assembly()


class Cmd_EditAssembly:
    def GetResources(self):
        return {"Pixmap": icon_path("assembly.svg"),
                "MenuText": _tr("Edit assembly..."),
                "ToolTip": _tr("Members, their insertion, replace, cuts and quantities of the "
                           "selected assembly (or of the assembly of the selected member)")}

    def IsActive(self):
        return selected_assembly() is not None

    def Activated(self):
        from Views.AssemblyDialogs import edit_assembly
        edit_assembly(selected_assembly())


PART_COMMANDS = ["Infra_NewPart", "Infra_EditPart", "Infra_AddPartElements",
                 "Infra_NewAssembly", "Infra_EditAssembly"]


def register_commands():
    Gui.addCommand("Infra_NewPart", Cmd_NewPart())
    Gui.addCommand("Infra_EditPart", Cmd_EditPart())
    Gui.addCommand("Infra_AddPartElements", Cmd_AddPartElements())
    Gui.addCommand("Infra_NewAssembly", Cmd_NewAssembly())
    Gui.addCommand("Infra_EditAssembly", Cmd_EditAssembly())
