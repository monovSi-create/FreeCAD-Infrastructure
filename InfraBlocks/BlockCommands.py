# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraBlocks/BlockCommands.py
#
#   Infra_BlockPalette        show the block palette (dock)
#   Infra_MakeBlock           selected object -> block definition
#   Infra_InsertBlock         selected definition -> new instance
#   Infra_EditBlockInstance   instance dialog of the selected instance
#   Infra_ReplaceBlock        selected instances take another block
#   Infra_UpdateBlockInstance re-read the definition (new parameters,
#                             geometry edits reach private copies)

import FreeCAD as App
import FreeCADGui as Gui

from InfraBlocks import Blocks as B
from InfraBlocks.BlockViewProvider import icon_path


def _sel():
    return Gui.Selection.getSelection() if App.ActiveDocument else []


class Cmd_BlockPalette:
    def GetResources(self):
        return {"Pixmap": icon_path("block_palette.svg"),
                "MenuText": "Block palette",
                "ToolTip": "Blocks of this document, of the open documents and of "
                           "the library folder: insert, replace, make"}

    def IsActive(self):
        return True

    def Activated(self):
        from Views.BlockPalette import show_palette
        show_palette()


class Cmd_MakeBlock:
    def GetResources(self):
        return {"Pixmap": icon_path("make_block.svg"),
                "MenuText": "Make block...",
                "ToolTip": "Make the selected solid (PartDesign Body, Part object ...) "
                           "a block: name, material, unit, insertion point, parameters"}

    def IsActive(self):
        s = _sel()
        return len(s) == 1 and hasattr(s[0], "Shape") and not B.is_instance(s[0])

    def Activated(self):
        from Views.BlockDialogs import make_block_ui
        make_block_ui(_sel()[0])


class Cmd_InsertBlock:
    def GetResources(self):
        return {"Pixmap": icon_path("block_instance.svg"),
                "MenuText": "Insert block...",
                "ToolTip": "Insert the selected block definition (or choose one)"}

    def IsActive(self):
        return App.ActiveDocument is not None

    def Activated(self):
        from Views.BlockDialogs import insert_block, PickBlockDialog
        s = [o for o in _sel() if B.is_block(o)]
        blk = s[0] if s else None
        if blk is None:
            dlg = PickBlockDialog("Insert block")
            if not dlg.exec_():
                return
            blk = dlg.block()
        if blk is not None:
            insert_block(blk)


class Cmd_EditBlockInstance:
    def GetResources(self):
        return {"Pixmap": icon_path("block_instance.svg"),
                "MenuText": "Edit block instance...",
                "ToolTip": "Name, material, position, rotation and parameters "
                           "of the selected instance"}

    def IsActive(self):
        s = _sel()
        return len(s) == 1 and B.is_instance(s[0])

    def Activated(self):
        from Views.BlockDialogs import edit_instance
        edit_instance(_sel()[0])


class Cmd_ReplaceBlock:
    def GetResources(self):
        return {"Pixmap": icon_path("replace_block.svg"),
                "MenuText": "Replace block...",
                "ToolTip": "Selected instances take another block; position, "
                           "rotation, name and matching parameters stay. Select a "
                           "definition too to use it without a dialog."}

    def IsActive(self):
        return any(B.is_instance(o) for o in _sel())

    def Activated(self):
        from Views.BlockDialogs import replace_instances
        s = _sel()
        defs = [o for o in s if B.is_block(o)]
        replace_instances([o for o in s if B.is_instance(o)], defs[0] if defs else None)


class Cmd_UpdateBlockInstance:
    def GetResources(self):
        return {"MenuText": "Update from block definition",
                "ToolTip": "Re-read the definition of the selected instances: new "
                           "parameters, and geometry edits of the definition reach "
                           "instances that have their own copy"}

    def IsActive(self):
        return any(B.is_instance(o) for o in _sel())

    def Activated(self):
        doc = App.ActiveDocument
        doc.openTransaction("Update block instances")
        try:
            for o in _sel():
                if B.is_instance(o):
                    B.update_from_definition(o)
            doc.recompute()
        finally:
            doc.commitTransaction()


BLOCK_COMMANDS = ["Infra_BlockPalette", "Infra_MakeBlock", "Infra_InsertBlock",
                  "Infra_EditBlockInstance", "Infra_ReplaceBlock"]


def register_commands():
    Gui.addCommand("Infra_BlockPalette", Cmd_BlockPalette())
    Gui.addCommand("Infra_MakeBlock", Cmd_MakeBlock())
    Gui.addCommand("Infra_InsertBlock", Cmd_InsertBlock())
    Gui.addCommand("Infra_EditBlockInstance", Cmd_EditBlockInstance())
    Gui.addCommand("Infra_ReplaceBlock", Cmd_ReplaceBlock())
    Gui.addCommand("Infra_UpdateBlockInstance", Cmd_UpdateBlockInstance())
