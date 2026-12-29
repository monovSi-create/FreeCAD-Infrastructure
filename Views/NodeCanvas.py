# -*- coding: utf-8 -*-
# Infrastructure Workbench - Views/NodeCanvas.py
#
# The canvas of the node editor: a transparent QGraphicsView that lies over
# the geometry view. It only DRAWS the graph and reports what the user did to
# its owner (Views/NodeDesigner.py), which changes the template and calls
# show_graph() again:
#   owner.on_connect(src, out, dst, inp)   owner.on_disconnect(dst, inp)
#   owner.on_nodes_moved({id: (x, y)})     owner.on_delete(ids, wires)
#   owner.on_selection(ids)                owner.on_node_double(id)
#   owner.on_input_double(id, port)        owner.on_canvas_menu(pos, global)
#   owner.toggle_mode()                    owner.zoom_geometry(factor)

from InfraI18n import tr as _tr
from PySide2 import QtWidgets, QtCore, QtGui
from PySide2.QtCore import Qt, QPointF, QRectF
from PySide2.QtGui import QColor, QPen, QBrush, QPainterPath, QFont

from InfraSolids import Graph as G
from InfraSolids import DimUI as DU
from InfraSolids import PyNode as PY
from Views import NodeHelp as NH

WIDTH = 168.0
HEAD = 22.0
ROW = 17.0
RADIUS = 5.0

COLOR_PORT = {G.POINT: QColor(40, 110, 220), G.NUM: QColor(80, 140, 90),
              G.LAYOUT: QColor(190, 90, 30), G.POINTS: QColor(125, 60, 200),
              G.NUMS: QColor(20, 140, 150)}
COLOR_HEAD = {
    "number": QColor(120, 140, 120), "param": QColor(90, 130, 95), "context": QColor(90, 130, 95),
    "index": QColor(90, 130, 95), "math": QColor(125, 120, 80), "switch": QColor(150, 110, 60),
    "switch_point": QColor(150, 110, 60), "point": QColor(60, 105, 170),
    "polar": QColor(60, 105, 170), "between": QColor(60, 105, 170),
    "to_level": QColor(60, 105, 170), "meet": QColor(60, 105, 170),
    "coords": QColor(125, 120, 80), "shape": QColor(150, 80, 110), "group": QColor(110, 75, 160),
    "ring": QColor(150, 80, 110), "rect": QColor(150, 80, 110),
    "circle": QColor(150, 80, 110), "layout": QColor(175, 85, 30),
    "target": QColor(135, 100, 55), "to_surface": QColor(135, 100, 55),
    "element": QColor(55, 90, 90),
    "compare": QColor(150, 110, 60), "logic": QColor(150, 110, 60), "not": QColor(150, 110, 60),
    "in_range": QColor(150, 110, 60), "select": QColor(150, 110, 60),
    "loop_range": QColor(40, 125, 115), "loop_while": QColor(40, 125, 115),
    "loop_points": QColor(40, 125, 115), "filter": QColor(40, 125, 115),
    "filter_points": QColor(40, 125, 115), "reduce": QColor(40, 125, 115),
    "python": QColor(45, 75, 110),
    "group_in": QColor(70, 70, 70), "group_out": QColor(70, 70, 70), "rules": QColor(100, 100, 100),
}
COLOR_SELECT = QColor(240, 140, 0)
COLOR_ERROR = QColor(220, 30, 30)


def _font(size=8.0, bold=False):
    f = QFont("Arial")
    f.setPointSizeF(size)
    f.setBold(bold)
    return f


def _value_text(v):
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    text = str(v)
    return text if len(text) <= 16 else text[:15] + "..."


class PortItem(QtWidgets.QGraphicsEllipseItem):
    def __init__(self, node, name, ptype, output, pos):
        super().__init__(-RADIUS, -RADIUS, 2 * RADIUS, 2 * RADIUS, node)
        self.node, self.name, self.ptype, self.output = node, name, ptype, output
        self.setPos(pos)
        self.setBrush(QBrush(COLOR_PORT[ptype]))
        self.setPen(QPen(Qt.white, 1.2))
        self.setZValue(3)


class NodeItem(QtWidgets.QGraphicsItem):
    def __init__(self, view, node, title, subtitle, ins, outs, wired, error):
        super().__init__()
        self.view = view
        self.nid = node["id"]
        self.ntype = node["type"]
        self.title, self.subtitle, self.error = title, subtitle, error
        self.ins, self.outs = ins, outs
        self.values = node.get("values", {})
        self.wired = wired
        self.ports = {}
        rows = max(len(ins), len(outs), 1)
        self.top = HEAD + (ROW if subtitle else 0)
        self.height = self.top + rows * ROW + 6
        for k, (name, ptype, _d) in enumerate(ins):
            self.ports[(False, name)] = PortItem(self, name, ptype, False,
                                                 QPointF(0, self.top + ROW * (k + 0.5)))
        for k, (name, ptype) in enumerate(outs):
            self.ports[(True, name)] = PortItem(self, name, ptype, True,
                                                QPointF(WIDTH, self.top + ROW * (k + 0.5)))
        self.setFlags(QtWidgets.QGraphicsItem.ItemIsMovable
                      | QtWidgets.QGraphicsItem.ItemIsSelectable
                      | QtWidgets.QGraphicsItem.ItemSendsGeometryChanges)
        self.setPos(node["pos"][0], node["pos"][1])
        self.setZValue(2)

    def port_at(self, pos):
        """(output, name) of the port whose dot or label is at pos (item
        coordinates), or None: then pos is on the node itself."""
        k = int((pos.y() - self.top) // ROW)
        if pos.y() < self.top or k >= max(len(self.ins), len(self.outs)):
            return None
        has_in, has_out = k < len(self.ins), k < len(self.outs)
        if has_out and (not has_in or pos.x() > WIDTH * 0.65):
            return (True, self.outs[k][0])
        if has_in:
            return (False, self.ins[k][0])
        return None

    def boundingRect(self):
        return QRectF(-RADIUS - 2, -2, WIDTH + 2 * RADIUS + 4, self.height + 4)

    def shape(self):
        p = QPainterPath()
        p.addRect(QRectF(0, 0, WIDTH, self.height))
        return p

    def paint(self, painter, option, widget=None):
        painter.setRenderHint(QtGui.QPainter.Antialiasing)
        body = QRectF(0, 0, WIDTH, self.height)
        pen = QPen(QColor(90, 90, 90), 1.0)
        if self.error:
            pen = QPen(COLOR_ERROR, 2.5)
        if self.isSelected():
            pen = QPen(COLOR_SELECT, 2.5)
        painter.setPen(pen)
        painter.setBrush(QColor(255, 255, 255, 228))
        painter.drawRoundedRect(body, 6, 6)
        painter.setPen(Qt.NoPen)
        painter.setBrush(COLOR_HEAD.get(self.ntype, QColor(95, 70, 150) if self.ntype.startswith(
            ("points_", "series", "map", "move", "join", "item", "count"))
            else QColor(100, 100, 100)))
        painter.drawRoundedRect(QRectF(1, 1, WIDTH - 2, HEAD - 2), 5, 5)
        painter.setPen(Qt.white)
        painter.setFont(_font(8.5, True))
        painter.drawText(QRectF(8, 0, WIDTH - 16, HEAD), Qt.AlignVCenter | Qt.AlignLeft, self.title)
        painter.setFont(_font(8.0))
        if self.subtitle:
            painter.setPen(QColor(90, 60, 20))
            painter.drawText(QRectF(8, HEAD, WIDTH - 16, ROW), Qt.AlignVCenter | Qt.AlignLeft,
                             painter.fontMetrics().elidedText(self.subtitle, Qt.ElideRight,
                                                              int(WIDTH - 16)))
        for k, (name, ptype, default) in enumerate(self.ins):
            y = self.top + ROW * k
            text = name
            if ptype == G.NUM and name not in self.wired:
                v = self.values.get(name, default)
                text = "%s = %s" % (name, _value_text(v))
            painter.setPen(QColor(40, 40, 40))
            painter.drawText(QRectF(9, y, WIDTH - 18, ROW), Qt.AlignVCenter | Qt.AlignLeft, text)
        for k, (name, _t) in enumerate(self.outs):
            y = self.top + ROW * k
            painter.setPen(QColor(40, 40, 40))
            painter.drawText(QRectF(9, y, WIDTH - 18, ROW), Qt.AlignVCenter | Qt.AlignRight, name)

    def itemChange(self, change, value):
        if change == QtWidgets.QGraphicsItem.ItemPositionHasChanged:
            self.view.update_wires(self.nid)
        return super().itemChange(change, value)


def _bezier(a, b):
    path = QPainterPath(a)
    dx = max(40.0, abs(b.x() - a.x()) * 0.5)
    path.cubicTo(a + QPointF(dx, 0), b - QPointF(dx, 0), b)
    return path


class WireItem(QtWidgets.QGraphicsPathItem):
    def __init__(self, src_port, dst_port, wire):
        super().__init__()
        self.src, self.dst, self.wire = src_port, dst_port, wire
        self.setFlag(QtWidgets.QGraphicsItem.ItemIsSelectable)
        self.setZValue(1)
        self.update_path()

    def update_path(self):
        self.setPath(_bezier(self.src.scenePos(), self.dst.scenePos()))

    def shape(self):
        stroker = QtGui.QPainterPathStroker()
        stroker.setWidth(9.0)
        return stroker.createStroke(self.path())

    def paint(self, painter, option, widget=None):
        painter.setRenderHint(QtGui.QPainter.Antialiasing)
        color = COLOR_SELECT if self.isSelected() else QColor(COLOR_PORT[self.src.ptype])
        painter.setPen(QPen(color, 2.6 if self.isSelected() else 1.8))
        painter.setBrush(Qt.NoBrush)
        painter.drawPath(self.path())


class NodeView(QtWidgets.QGraphicsView):
    def __init__(self, owner, parent=None):
        scene = QtWidgets.QGraphicsScene()
        super().__init__(scene, parent)
        self._scene = scene
        self.owner = owner
        self.nodes = {}
        self.wires = []
        self._drag_port = None
        self._drag_item = None
        self._pan = None
        self._start_pos = {}
        self._building = False
        scene.setSceneRect(-1e5, -1e5, 2e5, 2e5)
        self.setRenderHint(QtGui.QPainter.Antialiasing)
        self.setFrameShape(QtWidgets.QFrame.NoFrame)
        # scoped: a bare "background: transparent" also reaches the tooltips,
        # which Windows then fills with black
        self.setStyleSheet(
            "QGraphicsView { background: transparent; }"
            "QToolTip { color: #202020; background-color: #fffff0;"
            " border: 1px solid #8a8a8a; padding: 4px; }")
        self.viewport().setAutoFillBackground(False)
        self.setBackgroundBrush(QBrush(Qt.NoBrush))
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setViewportUpdateMode(QtWidgets.QGraphicsView.FullViewportUpdate)
        self.setTransformationAnchor(QtWidgets.QGraphicsView.AnchorUnderMouse)
        self.setDragMode(QtWidgets.QGraphicsView.RubberBandDrag)
        self.setFocusPolicy(Qt.StrongFocus)
        scene.selectionChanged.connect(self._on_selection)

    # -- content -----------------------------------------------------------
    def show_graph(self, asm, scope, errors, selected=()):
        graph = G.scope_of(asm, scope)
        self._asm, self._scope_name = asm, scope
        self._building = True
        try:
            self._drag_port = self._drag_item = None
            self.nodes, self.wires = {}, []
            self._scene.clear()
            wired = {}
            for w in graph.get("wires", []):
                wired.setdefault(w[2], set()).add(w[3])
            known = DU.names(asm)
            for node in graph.get("nodes", []):
                ins, outs = G.ports(asm, node, scope)
                shown = DU.shown_node(asm, scope, node, ins, wired.get(node["id"], set()), known)
                item = NodeItem(self, shown, self._title(asm, node), self._subtitle(shown),
                                ins, outs, wired.get(node["id"], set()), errors.get(node["id"]))
                self._scene.addItem(item)
                item.setSelected(node["id"] in selected)
                self.nodes[node["id"]] = item
            for w in graph.get("wires", []):
                a, b = self.nodes.get(w[0]), self.nodes.get(w[2])
                if a is None or b is None:
                    continue
                pa, pb = a.ports.get((True, w[1])), b.ports.get((False, w[3]))
                if pa is None or pb is None:
                    continue
                wire = WireItem(pa, pb, list(w))
                self._scene.addItem(wire)
                self.wires.append(wire)
        finally:
            self._building = False

    # -- tooltips ----------------------------------------------------------
    def tip_at(self, view_pos):
        """Tooltip text for a position of the viewport, '' = none."""
        for item in self.items(view_pos):
            if isinstance(item, PortItem):
                node_item, port = item.node, (item.output, item.name)
            elif isinstance(item, NodeItem):
                node_item = item
                port = item.port_at(item.mapFromScene(self.mapToScene(view_pos)))
            else:
                continue
            graph = G.scope_of(self._asm, self._scope_name)
            node = G.node_by_id(graph, node_item.nid)
            if node is None:
                return ""
            if port is None:
                return NH.node_tip(self._asm, node, self._scope_name, node_item.title,
                                   node_item.error)
            output, name = port
            wire = None if output else G.wire_into(graph, node["id"], name)
            src = G.node_by_id(graph, wire[0]) if wire else None
            return NH.port_tip(self._asm, node, self._scope_name, name, output,
                               self._title(self._asm, src) if src else "")
        return ""

    def viewportEvent(self, event):
        if event.type() == QtCore.QEvent.ToolTip:
            busy = self._drag_port is not None or self._pan is not None
            text = "" if busy else self.tip_at(event.pos())
            if text:
                QtWidgets.QToolTip.showText(event.globalPos(), text, self.viewport())
            else:
                QtWidgets.QToolTip.hideText()
            return True
        return super().viewportEvent(event)

    @staticmethod
    def _title(asm, node):
        t = node["type"]
        if t == "group":
            g = (asm.get("groups") or {}).get(G.field(node, "group")) or {}
            return g.get("title", "Custom node")
        name = _tr(G.NODE_TYPES.get(t, (t,))[0])
        own = G.field(node, "name")
        return "%s  %s" % (own, "(%s)" % name.lower()) if own else name

    @staticmethod
    def _subtitle(node):
        t = node["type"]
        if t in ("math", "map", "reduce"):
            return "= %s" % G.field(node, "expr")
        if t == "compare":
            return "a %s b" % G.field(node, "op")
        if t == "logic":
            return "a %s b" % G.field(node, "op")
        if t in ("filter", "filter_points"):
            return _tr("keep if %s") % G.field(node, "expr")
        if t == "loop_while":
            return "while %s: x = %s" % (G.field(node, "expr"), G.field(node, "fnext"))
        if t == "loop_points":
            return "n = %s; z = %s" % (G.field(node, "fdn"), G.field(node, "fdz"))
        if t == "python":
            code = str(G.field(node, "code") or "")
            if not PY.is_allowed(code):
                return _tr("code is not allowed yet")
            return next((x.strip() for x in code.splitlines()
                         if x.strip() and not x.strip().startswith("#")), "")
        if t == "element":
            return "%s (%s)" % (G.field(node, "block") or "choose a block", G.field(node, "role"))
        if t == "points_formula":
            return "dn = %s; dz = %s" % (G.field(node, "fdn"), G.field(node, "fdz"))
        if t == "number":
            return _value_text(G.field(node, "value"))
        if t == "param":
            return str(G.field(node, "param"))
        if t in ("target", "to_surface"):
            return "target: %s" % (G.field(node, "target") or "(choose)")
        if t == "layout":
            values = node.get("values", {})
            return "length %s, step %s" % (_value_text(values.get("length", 0)),
                                           _value_text(values.get("step", 0)))
        if t in ("shape", "ring", "rect", "circle"):
            kind, fill = G.field(node, "kind"), G.field(node, "fill")
            return "%s %s" % (kind, fill)
        if t == "group":
            count = node.get("values", {}).get("count", 1)
            carry = node.get("fields", {}).get("carry") or {}
            mode = G.loop_of(node)
            if mode == G.LOOP_EACH:
                text = _tr("for each: %s") % node["fields"].get("each")
            elif mode == G.LOOP_WHILE:
                text = _tr("repeat while: %s") % node["fields"].get("while")
            else:
                text = _tr("repeat: %s") % _value_text(count)
            if carry:
                text += "  (%s)" % ", ".join("%s<-%s" % kv for kv in carry.items())
            return text
        if t == "rules":
            return "%d rules (loops, conditions)" % len(node.get("fields", {}).get("steps") or [])
        return ""

    def update_wires(self, nid=None):
        for w in self.wires:
            if nid is None or w.wire[0] == nid or w.wire[2] == nid:
                w.update_path()

    def selected_ids(self):
        return [i.nid for i in self._scene.selectedItems() if isinstance(i, NodeItem)]

    def selected_wires(self):
        return [i.wire for i in self._scene.selectedItems() if isinstance(i, WireItem)]

    def fit(self):
        r = self._scene.itemsBoundingRect()
        if r.isEmpty():
            r = QRectF(0, 0, 600, 400)
        r = r.adjusted(-40, -40, 40, 40)
        self.resetTransform()
        vp = self.viewport().rect()
        k = min(1.0, vp.width() / max(r.width(), 1.0), vp.height() / max(r.height(), 1.0))
        self.scale(k, k)
        self.centerOn(r.center())

    def center_pos(self):
        return self.mapToScene(self.viewport().rect().center())

    def _on_selection(self):
        if self._building:
            return
        try:
            ids = self.selected_ids()
        except RuntimeError:
            return      # the scene is being destroyed with the window
        self.owner.on_selection(ids)

    # -- mouse / keys ------------------------------------------------------
    def _port_at(self, pos):
        for item in self.items(QtCore.QRect(pos.x() - 7, pos.y() - 7, 14, 14)):
            if isinstance(item, PortItem):
                return item
        return None

    def mousePressEvent(self, event):
        self.setFocus()
        if event.button() == Qt.MiddleButton:
            self._pan = event.pos()
            self.setCursor(Qt.ClosedHandCursor)
            return
        if event.button() == Qt.LeftButton:
            port = self._port_at(event.pos())
            if port is not None:
                # dragging from a wired input picks the wire up
                if not port.output:
                    for w in self.wires:
                        if w.dst is port:
                            self.owner.on_disconnect(port.node.nid, port.name)
                            return
                self._drag_port = port
                self._drag_item = QtWidgets.QGraphicsPathItem()
                self._drag_item.setPen(QPen(COLOR_PORT[port.ptype], 1.6, Qt.DashLine))
                self._scene.addItem(self._drag_item)
                return
        super().mousePressEvent(event)
        self._start_pos = {nid: (i.pos().x(), i.pos().y()) for nid, i in self.nodes.items()}

    def mouseMoveEvent(self, event):
        if self._pan is not None:
            d = event.pos() - self._pan
            self._pan = event.pos()
            k = self.transform().m11() or 1.0
            c = self.mapToScene(self.viewport().rect().center())
            self.centerOn(c - QPointF(d.x() / k, d.y() / k))
            return
        if self._drag_item is not None:
            a = self._drag_port.scenePos()
            b = self.mapToScene(event.pos())
            self._drag_item.setPath(_bezier(a, b) if self._drag_port.output else _bezier(b, a))
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MiddleButton:
            self._pan = None
            self.setCursor(Qt.ArrowCursor)
            return
        if self._drag_item is not None:
            start, self._drag_port = self._drag_port, None
            self._scene.removeItem(self._drag_item)
            self._drag_item = None
            end = self._port_at(event.pos())
            if end is not None and end.output != start.output and end.node is not start.node:
                src, dst = (start, end) if start.output else (end, start)
                self.owner.on_connect(src.node.nid, src.name, dst.node.nid, dst.name)
            return
        super().mouseReleaseEvent(event)
        moved = {}
        for nid, item in self.nodes.items():
            now = (item.pos().x(), item.pos().y())
            was = self._start_pos.get(nid)
            if was is not None and (abs(now[0] - was[0]) > 0.5 or abs(now[1] - was[1]) > 0.5):
                moved[nid] = now
        self._start_pos = {}
        if moved:
            self.owner.on_nodes_moved(moved)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MiddleButton:
            self.fit()
            return
        item = next((i for i in self.items(event.pos())
                     if isinstance(i, (NodeItem, PortItem, WireItem))), None)
        if item is None:
            self.owner.on_canvas_menu(self.mapToScene(event.pos()), event.globalPos())
        elif isinstance(item, PortItem):
            if not item.output:
                self.owner.on_input_double(item.node.nid, item.name)
        elif isinstance(item, NodeItem):
            self.owner.on_node_double(item.nid)

    def contextMenuEvent(self, event):
        event.accept()
        self.owner.on_canvas_menu(self.mapToScene(event.pos()), event.globalPos())

    def wheelEvent(self, event):
        factor = 1.15 if event.angleDelta().y() > 0 else 1.0 / 1.15
        if event.modifiers() & Qt.ControlModifier:
            self.owner.zoom_geometry(factor)
            return
        k = self.transform().m11() * factor
        if 0.15 <= k <= 3.0:
            self.scale(factor, factor)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Delete, Qt.Key_Backspace):
            self.owner.on_delete(self.selected_ids(), self.selected_wires())
            return
        super().keyPressEvent(event)

    def event(self, ev):
        if ev.type() == QtCore.QEvent.KeyPress and ev.key() == Qt.Key_Tab:
            self.owner.toggle_mode()
            return True
        return super().event(ev)
