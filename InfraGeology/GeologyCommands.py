# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraGeology/GeologyCommands.py
#
#   Geo_NewModel            new geology model + borehole editor
#   Geo_EditBoreholes       boreholes, soil layers, water, CSV import
#   Geo_Build               (re)build horizons, layer solids, borehole columns
#   Geo_NewSections         sections between boreholes / by line / grids
#   Geo_SectionAlongAxis    section along a selected alignment
#   Geo_OpenSection         open the section editor

from InfraI18n import tr as _tr
import os

import FreeCAD as App
import FreeCADGui as Gui

from InfraGeology import GeologyFeature as GF

_ICONS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "Icons")


def _icon(name="geology_workbench.svg"):
    return os.path.join(_ICONS, name)


def _selected_model():
    doc = App.ActiveDocument
    if doc is None:
        return None
    for o in Gui.Selection.getSelection():
        m = GF.model_of(o)
        if m is not None and GF.is_model(m):
            return m
    models = GF.models_in(doc)
    return models[0] if len(models) == 1 else None


def _need_model():
    m = _selected_model()
    if m is None:
        App.Console.PrintWarning("[Geology] Select a geology model (or make one) first.\n")
    return m


class _Cmd:
    text = ""
    tip = ""
    icon = "geology_workbench.svg"

    def GetResources(self):
        return {"Pixmap": _icon(self.icon), "MenuText": self.text, "ToolTip": self.tip}

    def IsActive(self):
        return App.ActiveDocument is not None


class Cmd_NewModel(_Cmd):
    text = _tr("New geology model")
    tip = _tr("Create a geology model: boreholes, soil layers, surfaces and solids")
    icon = "geology_model.svg"

    def Activated(self):
        doc = App.ActiveDocument
        doc.openTransaction(_tr("New geology model"))
        m = GF.make_model(doc, "Geology")
        doc.recompute()
        doc.commitTransaction()
        from Views.GeoDialogs import open_editor
        open_editor(m)


class Cmd_EditBoreholes(_Cmd):
    text = _tr("Boreholes and layers...")
    tip = _tr("Edit the boreholes (position, logs, water level) and the soil layers; import CSV")

    def IsActive(self):
        return App.ActiveDocument is not None and _selected_model() is not None

    def Activated(self):
        m = _need_model()
        if m is not None:
            from Views.GeoDialogs import open_editor
            open_editor(m)


class Cmd_Build(_Cmd):
    text = _tr("Build / rebuild model")
    tip = _tr("Make the horizon surfaces, the solids of the soil layers and the borehole columns")

    def IsActive(self):
        return App.ActiveDocument is not None and _selected_model() is not None

    def Activated(self):
        m = _need_model()
        if m is None:
            return
        doc = App.ActiveDocument
        doc.openTransaction("Build geology")
        try:
            GF.build_all(m)
            m.touch()
            doc.recompute()
        finally:
            doc.commitTransaction()
        if m.Problems:
            App.Console.PrintWarning("[Geology] %s\n" % m.Problems)


class Cmd_NewSections(_Cmd):
    text = _tr("New sections...")
    tip = _tr("Sections between boreholes, along a line, through every neighbouring pair or as a grid")

    def IsActive(self):
        return App.ActiveDocument is not None and _selected_model() is not None

    def Activated(self):
        m = _need_model()
        if m is None:
            return
        from Views.GeoDialogs import create_sections
        made = create_sections(m, Gui.getMainWindow())
        if made:
            from Views.GeoSectionView import open_section
            open_section(made[0])


class Cmd_SectionAlongAxis(_Cmd):
    text = _tr("Section along alignment")
    tip = _tr("Make a geological section along the selected alignment (select the alignment and the geology model)")

    def IsActive(self):
        return App.ActiveDocument is not None

    def Activated(self):
        m = _need_model()
        axis = None
        for o in Gui.Selection.getSelection():
            if getattr(getattr(o, "Proxy", None), "PROXY_TYPE", "") == "InfraAlignmentFeature":
                axis = o
        if m is None or axis is None:
            App.Console.PrintWarning("[Geology] Select a geology model and an alignment.\n")
            return
        pts = axis.Shape.discretize(Deflection=0.5) if axis.Shape and axis.Shape.Edges else []
        path = [(p.x, p.y) for p in pts]
        if len(path) < 2:
            App.Console.PrintWarning("[Geology] The alignment has no geometry.\n")
            return
        doc = App.ActiveDocument
        doc.openTransaction("Geology section along alignment")
        sec = GF.make_section(m, path, "Section along %s" % axis.Label)
        doc.recompute()
        doc.commitTransaction()
        from Views.GeoSectionView import open_section
        open_section(sec)


class Cmd_OpenSection(_Cmd):
    text = _tr("Open section editor")
    tip = _tr("Edit the position of the layer boundaries on a geological section")

    def IsActive(self):
        return App.ActiveDocument is not None

    def Activated(self):
        sec = None
        for o in Gui.Selection.getSelection():
            if GF.kind_of(o) == "GeoSectionFeature":
                sec = o
        if sec is None:
            m = _need_model()
            secs = GF.sections_of(m) if m is not None else []
            sec = secs[0] if secs else None
        if sec is None:
            App.Console.PrintWarning("[Geology] No section yet: use 'New sections...'.\n")
            return
        from Views.GeoSectionView import open_section
        open_section(sec)


class Cmd_Export(_Cmd):
    text = _tr("Export layers (STEP + report)...")
    tip = _tr("STEP file with one solid per soil stratum (Midas GTS NX, Plaxis 3D, other FE tools) and a CSV report")

    def IsActive(self):
        return App.ActiveDocument is not None and _selected_model() is not None

    def Activated(self):
        m = _need_model()
        if m is None:
            return
        from PySide2 import QtWidgets
        fn, _ = QtWidgets.QFileDialog.getSaveFileName(
            Gui.getMainWindow(), _tr("Export geology"), "geology.step", "STEP (*.step *.stp)")
        if not fn:
            return
        try:
            n = GF.export_step(m, fn)
            with open(os.path.splitext(fn)[0] + "_layers.csv", "w", encoding="utf-8") as f:
                f.write(GF.export_report_csv(m))
            App.Console.PrintMessage("[Geology] %d solids exported to %s\n" % (n, fn))
        except Exception as e:
            QtWidgets.QMessageBox.warning(Gui.getMainWindow(), _tr("Export"), str(e))


COMMANDS = [
    ("Geo_NewModel", Cmd_NewModel),
    ("Geo_EditBoreholes", Cmd_EditBoreholes),
    ("Geo_Build", Cmd_Build),
    ("Geo_NewSections", Cmd_NewSections),
    ("Geo_SectionAlongAxis", Cmd_SectionAlongAxis),
    ("Geo_OpenSection", Cmd_OpenSection),
    ("Geo_Export", Cmd_Export),
]


def register_commands():
    for name, cls in COMMANDS:
        Gui.addCommand(name, cls())
