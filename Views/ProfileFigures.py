# -*- coding: utf-8 -*-
# Infrastructure Workbench - Views/ProfileFigures.py
#
# FIGURES drawn in the PROFILE view: outlines in (s, z) (s = LOCAL station,
# z = elevation) kept in the development space of the alignment
# (ProfileSpace.Figures, the same JSON records as the figures of a cross
# section, see CrossSection/SectionModel.py). They are the source of the
# "Across" solid: pulled across the alignment from offset N1 to N2.
#
# The drawing and editing is the SAME code as in the Section View
# (SectionEditMode): the profile scene has the same mapping x = coordinate,
# y = -(z * vexag), so a small host object gives that editor what it needs.

import json

from PySide2 import QtWidgets, QtCore, QtGui
from PySide2.QtCore import Qt
from PySide2.QtGui import QPen, QBrush, QColor, QFont

from CrossSection import SectionModel as M

FIGURE_TOOLS = [("Polyline", "polyline"), ("Polygon", "polygon"),
                ("Rectangle", "rect"), ("Delete", "delete"), ("Select / edit", "none")]

COLOR_FIGURE = QColor(120, 60, 160)
_FILLS = [QColor(190, 150, 230, 80), QColor(150, 200, 230, 80), QColor(230, 190, 150, 80)]


def space_of(alignment):
    from InfraProfile.ProfileSpace import ensure_profile_space
    return ensure_profile_space(alignment)


def ensure_figures_property(space):
    if "Figures" not in space.PropertiesList:
        space.addProperty("App::PropertyString", "Figures", "Space",
                          "JSON: figures drawn in the Profile View, (s, z)")
        space.Figures = ""


def read_figures(alignment):
    sp = space_of(alignment)
    ensure_figures_property(sp)
    return M.parse_content(sp.Figures)


class _ToolBox:
    """What SectionEditMode expects of a panel: tool() / set_tool()."""

    def __init__(self, combo):
        self._combo = combo

    def tool(self):
        return self._combo.currentData()

    def set_tool(self, tool):
        i = self._combo.findData(tool)
        if i >= 0:
            self._combo.setCurrentIndex(i)


class FigureHost:
    """Adapter between the Profile View and SectionEditMode."""

    show_bounds = False                   # no boundary handles here

    def __init__(self, view):
        self._view = view
        self._figs = None
        self._section = True              # "an object is active" for SectionEditMode.active()
        self._panel = None

    @property
    def _status(self):
        return self._view._status

    def attach_combo(self, combo):
        self._panel = _ToolBox(combo)

    # -- API of SectionEditMode ----------------------------------------
    def figures(self):
        if self._figs is None:
            self._figs = read_figures(self._view._alignment) if self._view._alignment is not None else []
        return self._figs

    def reload(self):
        self._figs = None

    def set_figures(self, figs):
        self._figs = figs
        al = self._view._alignment
        if al is not None:
            sp = space_of(al)
            ensure_figures_property(sp)
            sp.Figures = M.dump_content(figs)
        self.redraw(figs)

    def redraw(self, figs=None):
        self._view._scene.set_figures(self.figures() if figs is None else figs,
                                      self._view._fig_edit.selected()[0] if self._view._fig_on else None)

    def _vexag(self):
        return self._view._vexag()

    def _sync_figure_list(self):
        self.redraw()

    def _bounds(self):
        return 0.0, 0.0, 0.0, 0.0


# ------------------------------------------------------------ scene drawing

def scene_set_figures(scene, figures, selected=None):
    """Draw the figures on a ProfileScene (replaces the previous ones)."""
    for it in getattr(scene, "_figure_items", []):
        try:
            if it.scene() is scene:
                scene.removeItem(it)
        except RuntimeError:
            pass
    scene._figure_items = []
    scene._figures = figures
    scene._figure_selected = selected
    e = float(scene._vexag)
    for i, f in enumerate(figures):
        poly = QtGui.QPolygonF([QtCore.QPointF(p[0], -p[1] * e) for p in f["pts"]])
        pen = QPen(COLOR_FIGURE, 2.4 if f["id"] == selected else 1.6)
        pen.setCosmetic(True)
        if f["closed"]:
            item = scene.addPolygon(poly, pen, QBrush(_FILLS[i % len(_FILLS)] if f["fill"] else Qt.NoBrush))
        else:
            path = QtGui.QPainterPath()
            path.addPolygon(poly)
            item = scene.addPath(path, pen)
        item.setZValue(11)
        item.setData(2, "figure:%d" % f["id"])
        scene._figure_items.append(item)
        cx = sum(p[0] for p in f["pts"]) / len(f["pts"])
        cz = sum(p[1] for p in f["pts"]) / len(f["pts"])
        font = QFont("Arial")
        font.setPointSizeF(9.0)
        lbl = scene.addSimpleText(f["name"], font)
        lbl.setBrush(QBrush(COLOR_FIGURE))
        lbl.setFlag(QtWidgets.QGraphicsItem.ItemIgnoresTransformations, True)
        lbl.setPos(cx, -cz * e)
        lbl.setZValue(21)
        scene._figure_items.append(lbl)
