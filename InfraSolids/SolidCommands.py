# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraSolids/SolidCommands.py
#
#   Infra_ExtrudeAlongProfile  select a Profile (+ optionally a closed planar
#                              shape placed at a station of it)
#   Infra_ArrayAlongPath       select the object to copy, then the alignment
#                              or profile to place it along
#
# Parameters stay editable afterwards in the property panel (the objects are
# parametric: they recompute when the alignment or profile changes).

import os

import FreeCAD as App
import FreeCADGui as Gui

from PySide2 import QtWidgets

from Views.Widgets import NumberSpin, LengthSpin


def _icons_dir():
    return os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "Icons")


def _type(obj):
    return getattr(getattr(obj, "Proxy", None), "PROXY_TYPE", "")


def _spin(value, lo=-1e9, hi=1e9, decimals=3, suffix=" m"):
    sp = LengthSpin() if suffix.strip() == "m" else NumberSpin()
    sp.setRange(lo, hi)
    sp.setDecimals(decimals)
    sp.setValue(value)
    sp.setSuffix(suffix)
    return sp


def _show_in_tree(obj):
    try:
        obj.ViewObject.Visibility = True
    except Exception:
        pass


# -------------------------------------------------------------------------
#  Extrude along a profile
# -------------------------------------------------------------------------

class _ExtrudeDialog(QtWidgets.QDialog):
    def __init__(self, profile, have_shape, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Extrude along profile")
        form = QtWidgets.QFormLayout(self)
        form.addRow(QtWidgets.QLabel("Profile: <b>%s</b>" % profile.Label))
        start = float(profile.ParentAxis.StartStation)
        total = float(profile.ParentAxis.TotalLength)
        self.station = _spin(start + 0.5 * total)
        self.width = _spin(8.0, 0.001, 1e6)
        self.height = _spin(1.0, 0.001, 1e6)
        self.top = _spin(0.0)
        if have_shape:
            form.addRow("Station of the section shape", self.station)
        else:
            form.addRow("Width", self.width)
            form.addRow("Height", self.height)
            form.addRow("Top is above the profile by", self.top)
        self.step = _spin(5.0, 0.25, 1000.0)
        form.addRow("Section spacing", self.step)
        self.orient = QtWidgets.QComboBox()
        self.orient.addItems(["Vertical", "Normal"])
        self.orient.setToolTip("Vertical: the section stays in a vertical "
                               "plane (road convention). Normal: perpendicular "
                               "to the sloped profile.")
        form.addRow("Section plane", self.orient)
        box = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        form.addRow(box)


class Cmd_ExtrudeAlongProfile:
    def GetResources(self):
        return {
            "Pixmap": os.path.join(_icons_dir(), "create_profile.svg"),
            "MenuText": "Extrude Along Profile...",
            "ToolTip": ("Build a solid by moving a cross-section along the "
                        "selected profile in space.\nSelect a Profile; "
                        "optionally also a closed planar shape (sketch, "
                        "polygon) placed at a station of the profile - that "
                        "shape becomes the section."),
        }

    def IsActive(self):
        return App.ActiveDocument is not None and \
            any(_type(o) == "ProfileFeature" for o in Gui.Selection.getSelection())

    def Activated(self):
        sel = Gui.Selection.getSelection()
        prof = next((o for o in sel if _type(o) == "ProfileFeature"), None)
        shape_obj = next((o for o in sel if o is not prof and hasattr(o, "Shape")
                          and not o.Shape.isNull() and o.Shape.Wires), None)
        if prof is None:
            return
        dlg = _ExtrudeDialog(prof, shape_obj is not None)
        if dlg.exec_() != QtWidgets.QDialog.Accepted:
            return
        from InfraSolids.SolidFeatures import make_profile_solid, section_from_shape
        try:
            if shape_obj is not None:
                pts = section_from_shape(shape_obj.Shape, prof, dlg.station.value(),
                                         dlg.orient.currentText())
            else:
                w, h, t = dlg.width.value(), dlg.height.value(), dlg.top.value()
                pts = [(-w / 2, t - h), (w / 2, t - h), (w / 2, t), (-w / 2, t)]
            obj = make_profile_solid(prof, pts, step=dlg.step.value(),
                                     orientation=dlg.orient.currentText())
            App.ActiveDocument.recompute()
            _show_in_tree(obj)
            App.Console.PrintMessage("[Solids] '%s' built, volume %.2f m3\n"
                                     % (obj.Label, float(obj.Volume3D)))
        except Exception as e:
            App.Console.PrintError("[Solids] Extrude failed: %s\n" % str(e))
            QtWidgets.QMessageBox.warning(None, "Extrude along profile", str(e))


# -------------------------------------------------------------------------
#  Array along a path
# -------------------------------------------------------------------------

class _ArrayDialog(QtWidgets.QDialog):
    def __init__(self, source, path, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Array along path")
        form = QtWidgets.QFormLayout(self)
        is_profile = _type(path) == "ProfileFeature"
        axis = path.ParentAxis if is_profile else path
        start = float(axis.StartStation)
        total = float(axis.TotalLength)
        form.addRow(QtWidgets.QLabel(
            "Copy <b>%s</b> along <b>%s</b> (%s)" % (
                source.Label, path.Label,
                "profile: elevation follows" if is_profile
                else "alignment: plan only")))
        self.spacing = _spin(10.0, 0.01, 1e6)
        self.frm = _spin(start)
        self.to = _spin(start + total)
        form.addRow("Spacing", self.spacing)
        form.addRow("From station", self.frm)
        form.addRow("To station", self.to)
        box = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        form.addRow(box)


class Cmd_ArrayAlongPath:
    def GetResources(self):
        return {
            "Pixmap": os.path.join(_icons_dir(), "add_cross_section_series.svg"),
            "MenuText": "Array Along Path...",
            "ToolTip": ("Place copies of an object along an alignment (plan "
                        "only) or a profile (with elevation and slope).\n"
                        "Select the object first, then the alignment or "
                        "profile (Ctrl+click)."),
        }

    @staticmethod
    def _pick():
        sel = Gui.Selection.getSelection()
        path = next((o for o in sel if _type(o) in
                     ("InfraAlignmentFeature", "ProfileFeature")), None)
        src = next((o for o in sel if o is not path and hasattr(o, "Shape")
                    and not o.Shape.isNull()), None)
        return src, path

    def IsActive(self):
        if App.ActiveDocument is None:
            return False
        src, path = self._pick()
        return src is not None and path is not None

    def Activated(self):
        src, path = self._pick()
        if src is None or path is None:
            return
        dlg = _ArrayDialog(src, path)
        if dlg.exec_() != QtWidgets.QDialog.Accepted:
            return
        from InfraSolids.SolidFeatures import make_path_array
        obj = make_path_array(src, path, dlg.spacing.value(), dlg.frm.value(),
                              dlg.to.value())
        App.ActiveDocument.recompute()
        try:
            src.ViewObject.Visibility = False      # the array replaces it
        except Exception:
            pass
        _show_in_tree(obj)
        App.Console.PrintMessage("[Solids] '%s': %d copies\n" % (obj.Label, int(obj.Count)))


class Cmd_CreateBody:
    """Create a body: figures of a cross section pulled along an offset axis
    (an assembly that can be opened and worked on separately)."""

    def GetResources(self):
        return {
            "Pixmap": os.path.join(_icons_dir(), "create_profile.svg"),
            "MenuText": "Create Body...",
            "ToolTip": ("Make a body (assembly): pick figures of a cross section and the "
                        "offset of the extrusion axis, then confirm a horizontal "
                        "extrusion or draw a profile.\n"
                        "Select an alignment (or a profile / section of it)."),
        }

    @staticmethod
    def _alignment():
        for o in Gui.Selection.getSelection():
            if hasattr(o, "AlignmentType"):
                return o
            for attr in ("ParentAxis", "ParentAlignment", "Alignment"):
                a = getattr(o, attr, None)
                if a is not None and hasattr(a, "AlignmentType"):
                    return a
        doc = App.ActiveDocument
        if doc is not None:
            found = [o for o in doc.Objects if hasattr(o, "AlignmentType")]
            if len(found) == 1:
                return found[0]
        return None

    def IsActive(self):
        return App.ActiveDocument is not None

    def Activated(self):
        al = self._alignment()
        if al is None:
            QtWidgets.QMessageBox.information(None, "Create body", "Select an alignment first.")
            return
        from Views.SolidDialogs import open_create_body
        open_create_body(al)


class Cmd_OpenBody:
    """Open the selected body for separate work (everything else is hidden);
    a second press returns to the whole model."""

    def GetResources(self):
        return {
            "Pixmap": os.path.join(_icons_dir(), "create_profile.svg"),
            "MenuText": "Open / Close Body",
            "ToolTip": "Work inside the selected body alone, press again to return",
        }

    def IsActive(self):
        return App.ActiveDocument is not None

    def Activated(self):
        from InfraSolids import Body
        doc = App.ActiveDocument
        if Body.opened_body(doc) is not None:
            Body.close_body(doc)
            return
        sel = [o for o in Gui.Selection.getSelection() if Body.is_body(o)]
        if not sel:
            QtWidgets.QMessageBox.information(None, "Open body", "Select a body (assembly) in the tree.")
            return
        Body.open_body(sel[0])
        from Views.SolidDialogs import open_body_panel
        open_body_panel(sel[0])


def register_commands():
    Gui.addCommand("Infra_CreateBody", Cmd_CreateBody())
    Gui.addCommand("Infra_OpenBody", Cmd_OpenBody())
    Gui.addCommand("Infra_ExtrudeAlongProfile", Cmd_ExtrudeAlongProfile())
    Gui.addCommand("Infra_ArrayAlongPath", Cmd_ArrayAlongPath())
