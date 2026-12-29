# -*- coding: utf-8 -*-
# Infrastructure Workbench - Views/CoordSystems.py
#
# Coordinate systems shared by all views.
#
#   "world"          World CS (X, Y, Z)
#   "ucs:<name>"     user CS of the drawing (origin + rotation about Z)
#   "align:<Name>"   alignment CS: station (PK), offset n, elevation z
#
# The list is: World, the drawing's UCS (saved in the document, see
# doc.Meta["InfraUCS"]) and one alignment CS per alignment. The CURRENT system
# is process-wide state (one per session); Tab in any view steps to the next
# one, and the selector field at the top of every view shows / picks it.
#
# A change is published on the ViewSyncBus as "cs_changed" (data["key"]).

from InfraI18n import tr as _tr
import json
import math

import FreeCAD as App
from FreeCAD import Vector

from PySide2 import QtWidgets, QtCore, QtGui
from PySide2.QtCore import Qt
from Views.Widgets import NumberSpin, LengthSpin
from InfraAlignment.InfraAlignmentFeature import is_alignment

KEY_WORLD = "world"
META_KEY = "InfraUCS"

_current = KEY_WORLD


# -------------------------------------------------------------------------
#  Model: the list of systems
# -------------------------------------------------------------------------

def _doc(doc=None):
    return doc or App.ActiveDocument


def load_ucs(doc=None):
    """User coordinate systems of the document: [{name, origin, angle}]."""
    doc = _doc(doc)
    if doc is None:
        return []
    try:
        raw = doc.Meta.get(META_KEY, "")
        data = json.loads(raw) if raw else []
        return [u for u in data if "name" in u]
    except Exception:
        return []


def save_ucs(ucs_list, doc=None):
    doc = _doc(doc)
    if doc is None:
        return
    meta = dict(doc.Meta)
    meta[META_KEY] = json.dumps(ucs_list)
    doc.Meta = meta


def add_ucs(name, origin, angle_deg, doc=None):
    """Add (or replace by name) a UCS; returns its key."""
    ucs = [u for u in load_ucs(doc) if u["name"] != name]
    ucs.append({"name": name, "origin": [float(v) for v in origin],
                "angle": float(angle_deg)})
    save_ucs(ucs, doc)
    return "ucs:" + name


def remove_ucs(name, doc=None):
    save_ucs([u for u in load_ucs(doc) if u["name"] != name], doc)
    if _current == "ucs:" + name:
        set_current(KEY_WORLD)


def _alignments(doc=None):
    doc = _doc(doc)
    if doc is None:
        return []
    return [o for o in doc.Objects if is_alignment(o)]


def list_systems(doc=None):
    """[{key, name, kind}] in Tab order: World, UCS..., alignments..."""
    out = [{"key": KEY_WORLD, "name": _tr("World"), "kind": "world"}]
    for u in load_ucs(doc):
        out.append({"key": "ucs:" + u["name"], "name": "UCS: " + u["name"],
                    "kind": "ucs"})
    for a in _alignments(doc):
        out.append({"key": "align:" + a.Name,
                    "name": _tr("Alignment: ") + a.Label, "kind": "alignment"})
    return out


def current_key(doc=None):
    keys = [s["key"] for s in list_systems(doc)]
    return _current if _current in keys else KEY_WORLD


def current_name(doc=None):
    key = current_key(doc)
    for s in list_systems(doc):
        if s["key"] == key:
            return s["name"]
    return _tr("World")


def set_current(key, source=None):
    global _current
    _current = key
    from Views.ViewSyncBus import get_bus, ViewEvent
    get_bus().publish(ViewEvent("cs_changed", source=source, key=key))


def cycle(source=None, doc=None):
    """Step to the next system (wraps around). Returns the new key."""
    keys = [s["key"] for s in list_systems(doc)]
    key = current_key(doc)
    nxt = keys[(keys.index(key) + 1) % len(keys)] if keys else KEY_WORLD
    set_current(nxt, source=source)
    return nxt


# -------------------------------------------------------------------------
#  Conversion / display
# -------------------------------------------------------------------------

def world_to_ucs(ucs, p):
    ox, oy, oz = ucs["origin"]
    a = math.radians(float(ucs.get("angle", 0.0)))
    dx, dy = p.x - ox, p.y - oy
    return (dx * math.cos(a) + dy * math.sin(a),
            -dx * math.sin(a) + dy * math.cos(a),
            p.z - oz)


def ucs_to_world(ucs, x, y, z=0.0):
    ox, oy, oz = ucs["origin"]
    a = math.radians(float(ucs.get("angle", 0.0)))
    return Vector(ox + x * math.cos(a) - y * math.sin(a),
                  oy + x * math.sin(a) + y * math.cos(a), oz + z)


def describe_point(world_pt, key=None, doc=None):
    """Text for `world_pt` in the current (or given) coordinate system."""
    key = key or current_key(doc)
    try:
        if key.startswith("ucs:"):
            for u in load_ucs(doc):
                if "ucs:" + u["name"] == key:
                    import InfraUnits as U
                    x, y, z = world_to_ucs(u, world_pt)
                    return "%s  x: %s  y: %s  z: %s %s" % (
                        u["name"], U.fmt_length(x), U.fmt_length(y), U.fmt_length(z),
                        U.length_unit())
        elif key.startswith("align:"):
            d = _doc(doc)
            obj = d.getObject(key[6:]) if d else None
            if obj is not None and len(obj.Points) >= 2:
                from CoordinateManager.CoordinateManager import CoordinateManager
                cm = CoordinateManager(obj)
                s, n, z = cm.world_to_station(world_pt)
                import InfraUnits as U
                return "%s  %s  n: %s  z: %s %s" % (
                    obj.Label, cm.station_label(s), U.fmt_dim(n, suffix=True),
                    U.fmt_length(z), U.length_unit())
    except Exception:
        pass
    import InfraUnits as U
    return _tr("World  X: %s  Y: %s  Z: %s %s") % (
        U.fmt_length(world_pt.x), U.fmt_length(world_pt.y),
        U.fmt_length(world_pt.z), U.length_unit())


# -------------------------------------------------------------------------
#  UI: selector field + Tab shortcut
# -------------------------------------------------------------------------

class UcsDialog(QtWidgets.QDialog):
    """Name, origin and rotation of a new user coordinate system."""

    def __init__(self, parent=None, origin=(0.0, 0.0, 0.0)):
        super().__init__(parent)
        self.setWindowTitle(_tr("New user coordinate system"))
        form = QtWidgets.QFormLayout(self)
        self.name = QtWidgets.QLineEdit("UCS%d" % (len(load_ucs()) + 1))
        form.addRow(_tr("Name"), self.name)
        self.spins = []
        for label, v in zip((_tr("Origin X"), _tr("Origin Y"), _tr("Origin Z")), origin):
            sp = LengthSpin()
            sp.setRange(-1e9, 1e9)
            sp.setDecimals(3)
            sp.setValue(v)
            form.addRow(label, sp)
            self.spins.append(sp)
        self.angle = NumberSpin()
        self.angle.setRange(-360.0, 360.0)
        self.angle.setDecimals(4)
        self.angle.setSuffix(_tr(" deg"))
        form.addRow(_tr("Rotation of the X axis"), self.angle)
        box = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        form.addRow(box)

    def values(self):
        return (self.name.text().strip() or "UCS",
                [s.value() for s in self.spins], self.angle.value())


class CoordSystemSelector(QtWidgets.QToolButton):
    """Field showing the current coordinate system; a click opens the list."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setPopupMode(QtWidgets.QToolButton.InstantPopup)
        self.setToolTip(_tr("Current coordinate system (Tab = next)"))
        self.setStyleSheet(
            "QToolButton { border: 1px solid #aaa; border-radius: 3px; "
            "padding: 1px 14px 1px 6px; background: #fff; color: #333; "
            "font-size: 11px; min-width: 130px; text-align: left; }"
            "QToolButton::menu-indicator { subcontrol-position: right center; }"
        )
        self._menu = QtWidgets.QMenu(self)
        self._menu.aboutToShow.connect(self._fill_menu)
        self.setMenu(self._menu)
        self.refresh()
        from Views.ViewSyncBus import get_bus
        bus = get_bus()
        bus.subscribe("cs_changed", lambda e: self.refresh(), self)
        bus.subscribe("active_alignment", lambda e: self.refresh(), self)

    def refresh(self):
        try:
            self.setText(current_name())
        except RuntimeError:
            pass

    def _fill_menu(self):
        self._menu.clear()
        cur = current_key()
        for s in list_systems():
            act = self._menu.addAction(s["name"])
            act.setCheckable(True)
            act.setChecked(s["key"] == cur)
            act.triggered.connect(lambda _=False, k=s["key"]: set_current(k))
        self._menu.addSeparator()
        self._menu.addAction(_tr("Add UCS...")).triggered.connect(self._add_ucs)
        ucs = load_ucs()
        if ucs:
            rm = self._menu.addMenu(_tr("Remove UCS"))
            for u in ucs:
                rm.addAction(u["name"]).triggered.connect(
                    lambda _=False, n=u["name"]: remove_ucs(n))

    def _add_ucs(self):
        dlg = UcsDialog(self)
        if dlg.exec_() == QtWidgets.QDialog.Accepted:
            name, origin, angle = dlg.values()
            set_current(add_ucs(name, origin, angle))


def _on_tab(owner):
    """Tab in a view: if the view has an object of its own selected (an
    alignment in the plan, a profile in the profile view) it switches between
    Drawing and Edit; otherwise it steps to the next coordinate system."""
    handler = getattr(owner, "on_tab", None)
    try:
        if handler is not None and handler():
            return
    except RuntimeError:
        return
    cycle(source=None)


def install_tab_cycle(owner, target=None):
    """Tab while `target` (default: the owner) has the keyboard focus: see
    `_on_tab` (the owner's `on_tab()` returns True when it used the key).
    Uses a QShortcut so it works even in widgets that would use Tab for focus
    changes."""
    target = target or owner
    sc = QtWidgets.QShortcut(QtGui.QKeySequence(Qt.Key_Tab), target)
    sc.setContext(Qt.WidgetWithChildrenShortcut)
    sc.activated.connect(lambda: _on_tab(owner))
    return sc


_active_owner = None


def activate_view(owner, default_key):
    """A view became the active one (opened, shown, got the focus): switch to
    its DEFAULT coordinate system - World for the plan, the parent alignment's
    system for the profile and the section. Does nothing while the same view
    stays active, so Tab inside a view is not undone."""
    global _active_owner
    if _active_owner is owner:
        return
    _active_owner = owner
    keys = [s["key"] for s in list_systems()]
    set_current(default_key if default_key in keys else KEY_WORLD)
