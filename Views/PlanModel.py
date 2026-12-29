# -*- coding: utf-8 -*-
# Infrastructure Workbench - Views/PlanModel.py
#
# The 3D model on the Plan View, with a view range like in Revit:
#
#        top     = cut + above    between cut and top: dashed outlines ("overhead")
#   ---- cut plane ----           what the plane goes through: heavy outline + fill
#        bottom  = cut - depth    between bottom and cut: seen from above, thin lines
#                                 below bottom: not drawn
#
# Without a cut plane the whole model is simply seen from above.
# Hidden lines are removed by the painter's algorithm: upward faces are filled
# with an opaque tint and drawn from the lowest to the highest.

from InfraI18n import tr as _tr
import json

import FreeCAD as App
import Part
from FreeCAD import Vector

from PySide2 import QtWidgets, QtCore, QtGui
from PySide2.QtCore import Qt

META_KEY = "InfraPlanRange"
DEFAULTS = {
    "show": True,
    "cut_on": False,
    "cut": 0.0,       # elevation of the cut plane, m
    "depth": 0.0,     # projection depth below the cut, m; 0 = unlimited
    "above": 0.0,     # dashed overhead band above the cut, m; 0 = off
}

# these have their own drawing on the plan
_OWN_DRAWING = ("InfraAlignmentFeature", "ProfileFeature")
_DEFLECTION = 0.05
_EPS = 1e-6
# A shape of very many solids (a tunnel lining, a long bridge) is drawn by the
# outlines of its solids: exact faces would take a minute and, as separate
# scene items, crashed FreeCAD.
HEAVY_SOLIDS = 200


def load(doc):
    out = dict(DEFAULTS)
    try:
        raw = json.loads(doc.Meta.get(META_KEY, "") or "{}")
        for k, v in DEFAULTS.items():
            if k in raw:
                out[k] = type(v)(raw[k])
    except Exception:
        pass
    return out


def save(doc, settings):
    meta = dict(doc.Meta)
    meta[META_KEY] = json.dumps(settings)
    doc.Meta = meta


# ----------------------------------------------------------------- geometry

def _ring(wire):
    pts = wire.discretize(Deflection=_DEFLECTION) if wire.Edges else []
    return [(p.x, p.y) for p in pts]


def _line(edge):
    try:
        return [(p.x, p.y) for p in edge.discretize(Deflection=_DEFLECTION)]
    except Exception:
        return [(v.X, v.Y) for v in edge.Vertexes]


def _clip(shape, z0, z1):
    """The part of a solid / face between two elevations."""
    bb = shape.BoundBox
    if bb.ZMin >= z0 - _EPS and bb.ZMax <= z1 + _EPS:
        return shape
    lo, hi = max(z0, bb.ZMin - 1.0), min(z1, bb.ZMax + 1.0)
    box = Part.makeBox(bb.XLength + 2.0, bb.YLength + 2.0, hi - lo,
                       Vector(bb.XMin - 1.0, bb.YMin - 1.0, lo))
    return shape.common(box)


def _face_records(shape, solid):
    """[(z, rings, triangles or None)] of the faces that are seen from above."""
    out = []
    for face in shape.Faces:
        try:
            if type(face.Surface).__name__ == "Plane":
                u0, u1, v0, v1 = face.ParameterRange
                nz = face.normalAt((u0 + u1) / 2.0, (v0 + v1) / 2.0).z
                if (nz if solid else abs(nz)) < 1e-4:
                    continue
                rings = [r for r in (_ring(w) for w in face.Wires) if len(r) >= 3]
                if rings:
                    out.append((face.BoundBox.ZMax, rings, None))
            else:
                verts, tris = face.tessellate(_DEFLECTION)
                up = []
                for a, b, c in tris:
                    p, q, r = verts[a], verts[b], verts[c]
                    nz = (q - p).cross(r - p).z
                    if face.Orientation == "Reversed":
                        nz = -nz
                    if (nz if solid else abs(nz)) > _EPS:
                        up.append(((p.x, p.y), (q.x, q.y), (r.x, r.y)))
                if up:
                    rings = [r for r in (_ring(w) for w in face.Wires) if len(r) >= 2]
                    out.append((face.BoundBox.ZMax, rings, up))
        except Exception:
            continue
    return out


def _hull(points):
    """Convex hull of [(x, y)] (monotone chain)."""
    pts = sorted(set(points))
    if len(pts) < 3:
        return pts

    def half(seq):
        out = []
        for p in seq:
            while len(out) > 1 and ((out[-1][0] - out[-2][0]) * (p[1] - out[-2][1])
                                    - (out[-1][1] - out[-2][1]) * (p[0] - out[-2][0])) <= 0:
                out.pop()
            out.append(p)
        return out[:-1]

    return half(pts) + half(pts[::-1])


def _footprints(solids, cut_on, cut, bottom, top):
    """One outline per solid (its vertices; curves of a section are already
    polygons), no booleans."""
    out = []
    for s in solids:
        b = s.BoundBox
        if b.ZMin > top + _EPS or b.ZMax < bottom - _EPS:
            continue
        pts = [(v.X, v.Y) for v in s.Vertexes]
        ring = _hull(pts)
        if len(ring) < 3:
            continue
        kind = "below"
        if cut_on and b.ZMin > cut + _EPS:
            kind = "above"
        elif cut_on and b.ZMax > cut + _EPS:
            kind = "cut"
        out.append({"kind": kind, "z": b.ZMax if kind != "cut" else cut,
                    "rings": [ring], "tris": None, "closed": True})
    return out


def shape_items(shape, settings):
    """What one world-space shape gives on the plan: a list of
    {"kind": below | cut | above, "z", "rings", "tris", "closed"}."""
    out = []
    cut_on = bool(settings["cut_on"])
    cut = float(settings["cut"]) if cut_on else 1e12
    depth = float(settings["depth"]) if cut_on else 0.0
    bottom = cut - depth if depth > _EPS else -1e12
    top = cut + max(float(settings["above"]), 0.0) if cut_on else cut
    bb = shape.BoundBox
    if bb.ZMin > top + _EPS or bb.ZMax < bottom - _EPS:
        return out

    solids = list(shape.Solids)
    if len(solids) > HEAVY_SOLIDS:
        return _footprints(solids, cut_on, cut, bottom, top)
    if solids:
        bodies = [(s, True) for s in solids]
    else:
        bodies = [(f, False) for f in shape.Faces]

    for body, solid in bodies:
        b = body.BoundBox
        if b.ZMin > top + _EPS or b.ZMax < bottom - _EPS:
            continue
        crossed = cut_on and b.ZMin < cut - _EPS and b.ZMax > cut + _EPS
        if b.ZMin < cut - _EPS or not cut_on:
            low = _clip(body, bottom, cut)
            for z, rings, tris in _face_records(low, solid):
                is_cut = solid and crossed and tris is None and abs(z - cut) < 1e-5
                out.append({"kind": "cut" if is_cut else "below", "z": z,
                            "rings": rings, "tris": tris, "closed": True})
        if crossed and not solid:
            for edge in body.slice(Vector(0, 0, 1), cut):
                for e in edge.Edges:
                    out.append({"kind": "cut", "z": cut, "rings": [_line(e)],
                                "tris": None, "closed": False})
        if top > cut + _EPS and b.ZMax > cut + _EPS:
            high = _clip(body, cut, top)
            for z, rings, _tris in _face_records(high, solid):
                out.append({"kind": "above", "z": z, "rings": rings,
                            "tris": None, "closed": True})

    if not shape.Faces:                     # 3D polylines and other bare lines
        for e in shape.Edges:
            eb = e.BoundBox
            if eb.ZMax < bottom - _EPS or eb.ZMin > top + _EPS:
                continue
            kind = "above" if cut_on and eb.ZMin > cut + _EPS else "below"
            out.append({"kind": kind, "z": eb.ZMax, "rings": [_line(e)],
                        "tris": None, "closed": False})
    return out


_CACHE = {}


def plan_items(doc, settings):
    """[(object, item)] of the whole visible model, in drawing order."""
    from CrossSection.ModelObjects import model_objects, proxy_type, world_shape
    found = []
    if doc is None or not settings["show"]:
        return found
    for obj in model_objects(doc):
        if proxy_type(obj) in _OWN_DRAWING:
            continue
        try:
            shape = world_shape(obj)
            key = (doc.Name, obj.Name, int(shape.hashCode()),
                   settings["cut_on"], settings["cut"], settings["depth"], settings["above"])
            items = _CACHE.get(key)
            if items is None:
                items = shape_items(shape, settings)
                if len(_CACHE) > 400:
                    _CACHE.clear()
                _CACHE[key] = items
        except Exception as e:
            App.Console.PrintWarning("[Plan] %s: %s\n" % (obj.Label, e))
            continue
        found.extend((obj, it) for it in items)
    order = {"below": 0, "cut": 1, "above": 2}
    found.sort(key=lambda p: (order[p[1]["kind"]], p[1]["z"]))
    return found


# ------------------------------------------------------------------ drawing

def _color(obj):
    try:
        r, g, b = obj.ViewObject.ShapeColor[:3]
        return QtGui.QColor.fromRgbF(r, g, b)
    except Exception:
        return QtGui.QColor(150, 160, 175)


def _tint(color, amount):
    mix = lambda c: int(c + (255 - c) * amount)
    return QtGui.QColor(mix(color.red()), mix(color.green()), mix(color.blue()))


def _path(rings, closed):
    path = QtGui.QPainterPath()
    path.setFillRule(Qt.OddEvenFill)
    for ring in rings:
        if len(ring) < 2:
            continue
        path.moveTo(ring[0][0], -ring[0][1])
        for x, y in ring[1:]:
            path.lineTo(x, -y)
        if closed:
            path.closeSubpath()
    return path


def _pen(color, width, style=Qt.SolidLine):
    pen = QtGui.QPen(color, width)
    pen.setCosmetic(True)
    pen.setStyle(style)
    return pen


class _ModelItem(QtWidgets.QGraphicsItem):
    """The whole model as ONE scene item painting prepared paths in order."""

    def __init__(self, entries):
        super().__init__()
        self._entries = entries                 # [(path, pen, brush)]
        rect = QtCore.QRectF()
        for path, _pen_, _brush in entries:
            rect = rect.united(path.boundingRect())
        self._rect = rect.adjusted(-1.0, -1.0, 1.0, 1.0)
        self.setAcceptedMouseButtons(Qt.NoButton)
        self.setZValue(-1000)

    def boundingRect(self):
        return self._rect

    def shape(self):                            # never found by a hit test
        return QtGui.QPainterPath()

    def paint(self, painter, option, widget=None):
        area = option.exposedRect
        for path, pen, brush in self._entries:
            if not area.isEmpty() and not path.controlPointRect().adjusted(
                    -1.0, -1.0, 1.0, 1.0).intersects(area):
                continue
            painter.setPen(pen)
            painter.setBrush(brush)
            painter.drawPath(path)


def draw(scene, doc, layer):
    """(Re)fill `layer` with the model of `doc`."""
    for child in list(layer.childItems()):
        scene.removeItem(child)
    if doc is None:
        return
    entries, colors = [], {}
    for obj, it in plan_items(doc, load(doc)):
        color = colors.get(obj.Name)
        if color is None:
            color = colors[obj.Name] = _color(obj)
        kind = it["kind"]
        no_brush = QtGui.QBrush(Qt.NoBrush)
        if kind == "cut":
            pen = _pen(QtGui.QColor(35, 35, 35), 1.8)
            brush = QtGui.QBrush(_tint(color, 0.45)) if it["closed"] else no_brush
        elif kind == "above":
            pen = _pen(QtGui.QColor(120, 120, 120), 0.8, Qt.DashLine)
            brush = no_brush
        else:
            pen = _pen(QtGui.QColor(95, 95, 95), 0.8)
            brush = QtGui.QBrush(_tint(color, 0.80)) if it["closed"] else no_brush
        if it["tris"]:
            fill = QtGui.QPainterPath()
            fill.setFillRule(Qt.WindingFill)
            for tri in it["tris"]:
                fill.addPolygon(QtGui.QPolygonF([QtCore.QPointF(x, -y) for x, y in tri]))
            entries.append((fill, QtGui.QPen(Qt.NoPen), brush))
            brush = no_brush
        entries.append((_path(it["rings"], it["closed"] and not it["tris"]), pen, brush))
    if entries:
        item = _ModelItem(entries)
        item.setFlag(QtWidgets.QGraphicsItem.ItemUsesExtendedStyleOption, True)
        item.setParentItem(layer)


# ------------------------------------------------------------------- dialog

class ViewRangeDialog(QtWidgets.QDialog):
    """Non-modal: every change is stored in the document and drawn at once."""

    def __init__(self, plan_view):
        super().__init__(plan_view)
        from Views.Widgets import LengthSpin
        self._plan = plan_view
        self._busy = False
        self.setWindowTitle(_tr("View range"))

        form = QtWidgets.QFormLayout(self)
        self.show_model = QtWidgets.QCheckBox(_tr("Show model objects"))
        form.addRow(self.show_model)
        self.cut_on = QtWidgets.QCheckBox(_tr("Cut plane (off = the model seen from above)"))
        form.addRow(self.cut_on)

        def spin(lo, tip):
            s = LengthSpin()
            s.setDecimals(2)
            s.setRange(lo, 1e6)
            s.setSingleStep(0.5)
            s.setKeyboardTracking(False)
            s.setToolTip(tip)
            s.valueChanged.connect(self.apply)
            return s

        self.cut = spin(-1e6, _tr("Elevation of the horizontal cut plane"))
        form.addRow(_tr("Cut plane elevation:"), self.cut)
        self.depth = spin(0.0, _tr("How far below the cut plane objects are projected. 0 = no limit"))
        form.addRow(_tr("Depth below (0 = all):"), self.depth)
        self.above = spin(0.0, _tr("Objects this far above the cut plane are drawn dashed. 0 = not drawn"))
        form.addRow(_tr("Show above, dashed (0 = off):"), self.above)
        self.info = QtWidgets.QLabel("")
        self.info.setStyleSheet("color: #666;")
        form.addRow(self.info)
        close = QtWidgets.QPushButton(_tr("Close"))
        close.clicked.connect(self.close)
        form.addRow(close)

        self.show_model.toggled.connect(self.apply)
        self.cut_on.toggled.connect(self.apply)

    def _doc(self):
        return getattr(self._plan._alignment, "Document", None) or App.ActiveDocument

    def load(self):
        doc = self._doc()
        if doc is None:
            return
        s = load(doc)
        self._busy = True
        try:
            self.show_model.setChecked(s["show"])
            self.cut_on.setChecked(s["cut_on"])
            self.cut.setValue(s["cut"])
            self.depth.setValue(s["depth"])
            self.above.setValue(s["above"])
        finally:
            self._busy = False
        self._sync(doc)

    def _sync(self, doc):
        on = self.cut_on.isChecked()
        for w in (self.cut, self.depth, self.above):
            w.setEnabled(on)
        import InfraUnits as U
        from CrossSection.ModelObjects import model_objects, proxy_type, world_shape
        lo, hi = None, None
        for o in model_objects(doc):
            if proxy_type(o) in _OWN_DRAWING:
                continue
            bb = world_shape(o).BoundBox
            lo = bb.ZMin if lo is None else min(lo, bb.ZMin)
            hi = bb.ZMax if hi is None else max(hi, bb.ZMax)
        if lo is None:
            self.info.setText(_tr("No visible model objects."))
        else:
            u = U.length_unit()
            self.info.setText(_tr("The model is between %s and %s %s.")
                              % (U.fmt_length(lo), U.fmt_length(hi), u))

    def apply(self, _value=None):
        doc = self._doc()
        if self._busy or doc is None:
            return
        save(doc, {"show": self.show_model.isChecked(),
                   "cut_on": self.cut_on.isChecked(),
                   "cut": float(self.cut.value()),
                   "depth": float(self.depth.value()),
                   "above": float(self.above.value())})
        self._sync(doc)
        self._plan._redraw_model()
