# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraSolids/SectionTemplate.py
#
# SECTION TEMPLATE: a document object that holds a parametric section (the
# assembly JSON of Assembly.py) made in the template designer window
# (Views/TemplateDesigner.py). Solids built along a profile link to it
# (ProfileSolid.Template), so a change of the template rebuilds them.
#
# The object has no shape; its properties:
#   AssemblyData  JSON template (params, steps, cases)
#   Description   free text
#   Problems      read only: what the evaluation at the default situation
#                 (grade 0) reports, refreshed on recompute

from InfraI18n import tr as _tr
import json
import os

import FreeCAD as App

from InfraSolids import Assembly as AS

PROXY_TYPE = "SectionTemplateFeature"


def _icon():
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "Icons", "section_template.svg")
    return path if os.path.exists(path) else ""


def is_template(obj):
    return getattr(getattr(obj, "Proxy", None), "PROXY_TYPE", "") == PROXY_TYPE


def templates(doc):
    return [o for o in (doc.Objects if doc else []) if is_template(o)]


def read_assembly(obj):
    try:
        a = json.loads(obj.AssemblyData) if obj.AssemblyData else {}
        return a if isinstance(a, dict) else {}
    except Exception:
        return {}


def users(obj):
    """Objects built from the template (their Template property links it)."""
    return [o for o in obj.InList if getattr(o, "Template", None) is obj]


class SectionTemplateFeature:
    PROXY_TYPE = PROXY_TYPE

    def __init__(self, obj):
        obj.Proxy = self
        ensure_properties(obj)

    def execute(self, obj):
        ensure_properties(obj)
        asm = read_assembly(obj)
        r = AS.evaluate(asm, {"s": 0.0, "grade": 0.0, "z": 0.0})
        probs = AS.check_result(r)
        text = "; ".join(probs) if probs else "none"
        if obj.Problems != text:
            obj.Problems = text

    def onDocumentRestored(self, obj):
        ensure_properties(obj)

    def onChanged(self, obj, prop):
        if prop != "AssemblyData" or "Restore" in obj.State:
            return
        from InfraSolids import Elements as EL
        for solid in users(obj):
            EL.sync_block_links(solid)

    def __getstate__(self):
        return {"type": self.PROXY_TYPE}

    def __setstate__(self, state):
        return None


def ensure_properties(obj):
    names = obj.PropertiesList
    if "AssemblyData" not in names:
        obj.addProperty("App::PropertyString", "AssemblyData", "Template",
                        "JSON parametric section (edit it in the template designer)")
        obj.AssemblyData = json.dumps({"params": {}, "steps": []})
    if "Description" not in names:
        obj.addProperty("App::PropertyString", "Description", "Template",
                        "What the template is for")
    if "Problems" not in names:
        obj.addProperty("App::PropertyString", "Problems", "Template",
                        "Problems of the template at grade 0 (read only)")
        obj.Problems = "none"
        obj.setEditorMode("Problems", 1)


def _open_rule_designer(obj):
    from Views.TemplateDesigner import open_designer
    open_designer(obj)


class SectionTemplateViewProvider:
    def __init__(self, vobj):
        vobj.Proxy = self

    def attach(self, vobj):
        self.Object = vobj.Object

    def getDisplayModes(self, vobj):
        return []

    def getDefaultDisplayMode(self):
        return ""

    def updateData(self, obj, prop):
        pass

    def onChanged(self, vobj, prop):
        pass

    def getIcon(self):
        return _icon()

    def doubleClicked(self, vobj):
        try:
            from Views.NodeDesigner import open_designer
            open_designer(vobj.Object)
        except Exception as e:
            App.Console.PrintError("[Template] cannot open the designer: %s\n" % e)
        return True

    def setupContextMenu(self, vobj, menu):
        from PySide2 import QtWidgets
        act = QtWidgets.QAction(_tr("Open template designer"), menu)
        act.triggered.connect(lambda: self.doubleClicked(vobj))
        menu.addAction(act)
        if read_assembly(vobj.Object).get("graph") is None:
            old = QtWidgets.QAction(_tr("Open rule designer (old)"), menu)
            old.triggered.connect(lambda: _open_rule_designer(vobj.Object))
            menu.addAction(old)
        return False

    def __getstate__(self):
        return None

    def __setstate__(self, state):
        return None


def make_template(doc=None, name="SectionTemplate", assembly=None, label=None):
    doc = doc or App.ActiveDocument
    obj = doc.addObject("App::FeaturePython", name)
    SectionTemplateFeature(obj)
    if assembly is not None:
        obj.AssemblyData = json.dumps(assembly)
    if label:
        obj.Label = label
    if App.GuiUp:
        SectionTemplateViewProvider(obj.ViewObject)
    return obj


def next_label(doc):
    taken = {o.Label for o in templates(doc)}
    k = 1
    while "Template %d" % k in taken:
        k += 1
    return "Template %d" % k
