# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraBlocks/BlockViewProvider.py
#
# View provider of a block instance: icon, double click = the instance
# dialog, right-click menu (edit / reset / update / replace), the colour of
# the material, and deletion of the private copy together with the instance.

from InfraI18n import tr as _tr
import os
import re

import FreeCAD as App

from InfraBlocks import Blocks as B


def icon_path(name):
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "Icons", name)
    return path if os.path.exists(path) else ""


def _material_color(name):
    """(r, g, b) 0..1 of the material's appearance, None when it has none."""
    m = B.find_material(name)
    if m is None:
        return None
    try:
        txt = m.AppearanceProperties.get("DiffuseColor", "")
    except Exception:
        return None
    nums = re.findall(r"[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?", txt or "")
    if len(nums) < 3:
        return None
    return tuple(float(v) for v in nums[:3])


class BlockInstanceViewProvider:
    def __init__(self, vobj):
        vobj.Proxy = self

    def attach(self, vobj):
        self.Object = vobj.Object

    def getIcon(self):
        return icon_path("block_instance.svg")

    # the Part view provider's own display modes (Draft pattern)
    def getDisplayModes(self, vobj):
        return []

    def getDefaultDisplayMode(self):
        return "Flat Lines"

    def setDisplayMode(self, mode):
        return mode

    def updateData(self, obj, prop):
        if prop == "Material":
            col = _material_color(obj.Material)
            if col is not None:
                try:
                    obj.ViewObject.ShapeColor = col
                except Exception:
                    pass

    def onChanged(self, vobj, prop):
        pass

    def claimChildren(self):
        return []

    def doubleClicked(self, vobj):
        from Views.BlockDialogs import edit_instance
        edit_instance(vobj.Object)
        return True

    def setupContextMenu(self, vobj, menu):
        from PySide2 import QtWidgets, QtGui
        obj = vobj.Object

        def add(text, fn, icon=None):
            act = QtWidgets.QAction(text, menu)
            if icon:
                act.setIcon(QtGui.QIcon(icon_path(icon)))
            act.triggered.connect(fn)
            menu.addAction(act)
            return act

        add(_tr("Edit block instance..."), lambda: self.doubleClicked(vobj), "block_instance.svg")
        act = add(_tr("Reset parameters to the block"), lambda: _run(B.reset_overrides, obj))
        act.setEnabled(bool(B.overrides(obj)))
        add(_tr("Update from block definition"), lambda: _run(B.update_from_definition, obj))
        add(_tr("Replace block..."), lambda: _replace(obj), "replace_block.svg")
        add(_tr("Select block definition"), lambda: _select_definition(obj), "block.svg")
        return False

    def onDelete(self, vobj, subelements):
        try:
            B.delete_private(vobj.Object)
        except Exception as e:
            App.Console.PrintWarning("[Blocks] copy not removed: %s\n" % e)
        return True

    def __getstate__(self):
        return None

    def __setstate__(self, state):
        return None


def _run(fn, obj):
    doc = obj.Document
    doc.openTransaction(fn.__name__)
    try:
        fn(obj)
        doc.recompute()
    finally:
        doc.commitTransaction()


def _replace(obj):
    from Views.BlockDialogs import replace_instances
    replace_instances([obj])


def _select_definition(obj):
    import FreeCADGui as Gui
    if obj.Block is None:
        return
    Gui.Selection.clearSelection()
    Gui.Selection.addSelection(obj.Block)
