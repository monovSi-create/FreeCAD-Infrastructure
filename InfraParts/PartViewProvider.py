# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraParts/PartViewProvider.py
#
# View providers of a linear part and of its elements along the path: the
# tree shows the owned base and the element arrays under the part, and an
# owned block instance under its array; double click opens the dialogs;
# deleting a part / an array deletes what it owns.

from InfraI18n import tr as _tr
import os

import FreeCAD as App

from InfraParts import Parts as P


def icon_path(name):
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "Icons", name)
    return path if os.path.exists(path) else ""


class _Base:
    ICON = ""

    def __init__(self, vobj):
        vobj.Proxy = self

    def attach(self, vobj):
        self.Object = vobj.Object

    def getIcon(self):
        return icon_path(self.ICON)

    # the Part view provider's own display modes (Draft pattern)
    def getDisplayModes(self, vobj):
        return []

    def getDefaultDisplayMode(self):
        return "Flat Lines"

    def setDisplayMode(self, mode):
        return mode

    def updateData(self, obj, prop):
        pass

    def onChanged(self, vobj, prop):
        pass

    def __getstate__(self):
        return None

    def __setstate__(self, state):
        return None


def _action(menu, text, fn, icon=None):
    from PySide2 import QtWidgets, QtGui
    act = QtWidgets.QAction(text, menu)
    if icon:
        act.setIcon(QtGui.QIcon(icon_path(icon)))
    act.triggered.connect(fn)
    menu.addAction(act)
    return act


class PartViewProvider(_Base):
    ICON = "part.svg"

    def updateData(self, obj, prop):
        if prop == "Material":
            try:
                from InfraBlocks.BlockViewProvider import _material_color
                col = _material_color(obj.Material)
                if col is not None:
                    obj.ViewObject.ShapeColor = col
            except Exception:
                pass

    def claimChildren(self):
        obj = self.Object
        out = []
        if obj.Base is not None and obj.OwnsBase:
            out.append(obj.Base)
        out += list(obj.Features)
        return out

    def doubleClicked(self, vobj):
        from Views.PartDialogs import edit_part
        edit_part(vobj.Object)
        return True

    def setupContextMenu(self, vobj, menu):
        obj = vobj.Object
        _action(menu, _tr("Edit part..."), lambda: self.doubleClicked(vobj), "part.svg")
        _action(menu, _tr("Add elements along the path..."), lambda: _add_elements(obj),
                "part_array.svg")
        act = _action(menu, _tr("Reset parameters to the template"),
                      lambda: _run(obj, "Reset part parameters", P.reset_params))
        act.setEnabled(bool(P.base_overrides(obj)))
        _action(menu, _tr("Cavities (cuts by other bodies)..."), lambda: _cuts(obj))
        fast = obj.Detail == "Fast"
        _action(menu, _tr("Full detail (booleans)") if fast else _tr("Fast display (no booleans)"),
                lambda: _set_detail(obj, "Full" if fast else "Fast"))
        return False

    def onDelete(self, vobj, subelements):
        obj = vobj.Object
        try:
            from InfraParts import Assemblies as A
            asm = A.parent_of(obj)
            if asm is not None:
                asm.Members = [m for m in asm.Members if m is not obj]
            for p in P.parts(obj.Document):
                if obj in p.CutBy:
                    P.remove_cut(p, obj)
            base = P.release_part(obj)
            if base is not None:
                # remove the base after the part is gone
                from PySide2 import QtCore
                doc, name = obj.Document, base.Name
                QtCore.QTimer.singleShot(0, lambda: _remove_later(doc, name))
        except Exception as e:
            App.Console.PrintWarning("[Part] cleanup: %s\n" % e)
        return True


class ArrayViewProvider(_Base):
    ICON = "part_array.svg"

    def claimChildren(self):
        obj = self.Object
        if obj.Source is not None and obj.OwnsSource:
            return [obj.Source]
        return []

    def doubleClicked(self, vobj):
        from Views.PartDialogs import edit_elements
        edit_elements(vobj.Object)
        return True

    def setupContextMenu(self, vobj, menu):
        obj = vobj.Object
        _action(menu, _tr("Edit elements..."), lambda: self.doubleClicked(vobj), "part_array.svg")
        return False

    def onDelete(self, vobj, subelements):
        try:
            P.release_array(vobj.Object)
        except Exception as e:
            App.Console.PrintWarning("[Part] cleanup: %s\n" % e)
        return True


def _remove_later(doc, name):
    try:
        o = doc.getObject(name)
        if o is not None and not o.InList:
            doc.removeObject(name)
    except Exception:
        pass


def _run(obj, title, fn):
    doc = obj.Document
    doc.openTransaction(title)
    try:
        fn(obj)
        doc.recompute()
    finally:
        doc.commitTransaction()


def _set_detail(obj, value):
    _run(obj, "Part detail", lambda o: setattr(o, "Detail", value))


class AssemblyViewProvider(_Base):
    ICON = "assembly.svg"

    def getDefaultDisplayMode(self):
        return ""

    def claimChildren(self):
        return list(self.Object.Members)

    def doubleClicked(self, vobj):
        from Views.AssemblyDialogs import edit_assembly
        edit_assembly(vobj.Object)
        return True

    def setupContextMenu(self, vobj, menu):
        _action(menu, _tr("Edit assembly..."), lambda: self.doubleClicked(vobj), "assembly.svg")
        return False

    def onDelete(self, vobj, subelements):
        obj = vobj.Object
        try:
            from InfraParts import Assemblies as A
            parent = A.parent_of(obj)
            if parent is not None:
                parent.Members = [m for m in parent.Members if m is not obj]
            for p in P.parts(obj.Document):
                if obj in p.CutBy:
                    P.remove_cut(p, obj)
            A.release_assembly(obj)
        except Exception as e:
            App.Console.PrintWarning("[Assembly] cleanup: %s\n" % e)
        return True


def _cuts(part):
    from Views.AssemblyDialogs import edit_cuts
    edit_cuts(part)


def _add_elements(part):
    from Views.PartDialogs import add_elements
    add_elements(part)
