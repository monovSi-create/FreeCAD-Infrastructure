# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraGeology/GeologyViewProvider.py
#
# View providers of the geology objects: colours from the soil layers.

import json
import os

import FreeCAD as App

from InfraGeology import GeologyFeature as GF


def _icon(name):
    p = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "Icons", name)
    return p if os.path.exists(p) else ""


class GeoViewProvider:
    def __init__(self, vobj):
        vobj.Proxy = self
        self.Object = vobj.Object
        self._style(vobj)

    def attach(self, vobj):
        self.Object = vobj.Object

    def getDisplayModes(self, vobj):
        return ["Flat Lines", "Shaded", "Wireframe"]

    def getDefaultDisplayMode(self):
        return "Flat Lines"

    def _kind(self):
        return GF.kind_of(self.Object)

    def _style(self, vobj):
        kind = GF.kind_of(vobj.Object)
        try:
            if kind == "GeoHorizonFeature":
                vobj.Transparency = 50 if vobj.Object.HorizonIndex != -1 else 60
                vobj.LineWidth = 1
            elif kind == "GeoLayerFeature":
                vobj.Transparency = 0
            elif kind == "GeoSectionFeature":
                vobj.Transparency = 0
        except Exception:
            pass

    def updateData(self, obj, prop):
        try:
            vobj = obj.ViewObject
            if vobj is None:
                return
            kind = GF.kind_of(obj)
            if prop == "Color" and kind in ("GeoHorizonFeature", "GeoLayerFeature"):
                vobj.ShapeColor = tuple(obj.Color)[:3]
            elif prop == "FaceColors" and kind in ("GeoBoreholesFeature", "GeoSectionFeature"):
                cols = json.loads(obj.FaceColors or "[]")
                if cols and len(cols) == len(obj.Shape.Faces) + (0):
                    vobj.DiffuseColor = [tuple(c) + (0.0,) for c in cols]
        except Exception:
            pass

    def onChanged(self, vobj, prop):
        pass

    def getIcon(self):
        kind = self._kind() if hasattr(self, "Object") and self.Object else ""
        name = {"GeologyModelFeature": "geology_model.svg"}.get(kind, "geology_workbench.svg")
        return _icon(name)

    def doubleClicked(self, vobj):
        kind = GF.kind_of(vobj.Object)
        try:
            if kind == "GeoSectionFeature":
                from Views.GeoSectionView import open_section
                open_section(vobj.Object)
                return True
            if kind == "GeologyModelFeature":
                from Views.GeoDialogs import open_editor
                open_editor(vobj.Object)
                return True
        except Exception as e:
            App.Console.PrintError("[Geology] %s\n" % e)
        return False

    def __getstate__(self):
        return None

    def __setstate__(self, state):
        return None


def attach(obj):
    if obj.ViewObject is not None and obj.ViewObject.Proxy is None:
        GeoViewProvider(obj.ViewObject)
