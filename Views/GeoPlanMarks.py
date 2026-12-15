# -*- coding: utf-8 -*-
# Infrastructure Workbench - Views/GeoPlanMarks.py
#
# Boreholes and section lines of the geology models, drawn in the Plan View.
# Called by PlanScene.full_rebuild; a model hides itself with ShowOnPlan = False.
#   borehole  : a ring with a dot of the ground colour, name + collar elevation
#   section   : a dashed brown line along its path, name at the start, ticks at
#               the ends (so the direction of the section is readable)

import math

from PySide2 import QtWidgets, QtCore, QtGui

from InfraGeology import GeologyFeature as GF

BH_COLOR = QtGui.QColor(60, 40, 20)
SEC_COLOR = QtGui.QColor(150, 90, 30)
MARK = "geology"


def _pen(color, w=1.2, dash=False):
    pen = QtGui.QPen(color)
    pen.setCosmetic(True)
    pen.setWidthF(w)
    if dash:
        pen.setStyle(QtCore.Qt.DashLine)
    return pen


def draw(scene, doc, parent_group=None):
    """Add the marks of every geology model of `doc` to `scene` (scene Y is -Y)."""
    if doc is None:
        return 0
    n = 0
    for m in GF.models_in(doc):
        if not m.ShowOnPlan:
            continue
        data = GF.load_data(m)
        for bh in data["boreholes"]:
            _borehole(scene, bh, data, parent_group)
            n += 1
        for sec in GF.sections_of(m):
            path = GF.section_path(sec)
            if len(path) >= 2:
                _section(scene, sec.Label, path, parent_group)
                n += 1
    return n


def _add(scene, item, parent):
    item.setData(0, MARK)
    item.setData(3, "noprint")
    if parent is not None:
        item.setParentItem(parent)
    return item


def _borehole(scene, bh, data, parent):
    x, y = bh["x"], -bh["y"]
    r = 5.0
    ground = data["layers"][0]["color"] if data["layers"] else (0.6, 0.6, 0.6)
    col = QtGui.QColor(int(ground[0] * 255), int(ground[1] * 255), int(ground[2] * 255))
    ring = scene.addEllipse(-r, -r, 2 * r, 2 * r, _pen(BH_COLOR, 1.6), QtGui.QBrush(col))
    ring.setFlag(QtWidgets.QGraphicsItem.ItemIgnoresTransformations, True)
    ring.setPos(x, y)
    ring.setZValue(40)
    _add(scene, ring, parent)
    dot = scene.addEllipse(-1.5, -1.5, 3, 3, _pen(BH_COLOR), QtGui.QBrush(BH_COLOR))
    dot.setFlag(QtWidgets.QGraphicsItem.ItemIgnoresTransformations, True)
    dot.setPos(x, y)
    dot.setZValue(41)
    _add(scene, dot, parent)
    txt = scene.addSimpleText("%s  %.2f" % (bh["name"], bh["z"]))
    txt.setBrush(QtGui.QBrush(BH_COLOR))
    txt.setFlag(QtWidgets.QGraphicsItem.ItemIgnoresTransformations, True)
    txt.setPos(x + 7, y - 16)
    txt.setZValue(42)
    _add(scene, txt, parent)


def _section(scene, name, path, parent):
    pp = QtGui.QPainterPath()
    for i, p in enumerate(path):
        (pp.moveTo if i == 0 else pp.lineTo)(p[0], -p[1])
    line = scene.addPath(pp, _pen(SEC_COLOR, 1.8, dash=True))
    line.setZValue(38)
    _add(scene, line, parent)
    # end ticks: a short bar across the line, thicker at the START
    for idx, (a, b) in ((0, (path[0], path[1])), (1, (path[-1], path[-2]))):
        dx, dy = (b[0] - a[0]), -(b[1] - a[1])
        L = math.hypot(dx, dy) or 1.0
        nx, ny = -dy / L, dx / L
        t = 7.0
        bar = scene.addLine(-nx * t, -ny * t, nx * t, ny * t, _pen(SEC_COLOR, 3.0 if idx == 0 else 1.6))
        bar.setFlag(QtWidgets.QGraphicsItem.ItemIgnoresTransformations, True)
        bar.setPos(a[0], -a[1])
        bar.setZValue(39)
        _add(scene, bar, parent)
    txt = scene.addSimpleText(name)
    txt.setBrush(QtGui.QBrush(SEC_COLOR))
    txt.setFlag(QtWidgets.QGraphicsItem.ItemIgnoresTransformations, True)
    txt.setPos(path[0][0] + 6, -path[0][1] + 6)
    txt.setZValue(42)
    _add(scene, txt, parent)
