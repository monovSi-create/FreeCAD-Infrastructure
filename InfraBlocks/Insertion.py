# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraBlocks/Insertion.py
#
# Where a block instance stands, in the coordinate system of an alignment
# (station, offset, elevation) or in the world (X, Y, Z).
#
# An instance placed in the axis system and LOCKED remembers it: properties
# InsertAxis (link) and InsertData (JSON {"s", "n", "z", "locked", "yaw"}),
# so it follows the axis when the axis changes. In the world system nothing is
# remembered: the Placement is the truth.

import json
import math

import FreeCAD as App
from FreeCAD import Vector

AXIS, WORLD = "axis", "world"


def foot(cm, x, y):
    """Perpendicular foot of a world point on the axis: (local s, n)."""
    s, n, _z = cm.world_to_station(Vector(x, y, 0.0))
    return max(0.0, min(s, cm.total_length())), n


def axis_z(alignment, s):
    from CrossSection import SectionTools as T
    try:
        return float(T.axis_elevation(alignment, s))
    except Exception:
        return 0.0


def to_world(cm, s, n, z):
    p = cm.station_to_world(s, n, z)
    return p.x, p.y, p.z


def from_world(cm, x, y, z):
    s, n = foot(cm, x, y)
    return s, n, z


def yaw_at(cm, s):
    """Rotation about Z that turns the block's X along the axis at s (degrees)."""
    return 90.0 - cm.bearing_at_station(s)


def placement(x, y, z, yaw=0.0):
    return App.Placement(Vector(x, y, z), App.Rotation(yaw, 0.0, 0.0))


def ensure_binding_properties(inst):
    names = inst.PropertiesList
    if "InsertAxis" not in names:
        inst.addProperty("App::PropertyLinkGlobal", "InsertAxis", "Insertion",
                         "Alignment the instance is locked to (empty = world)")
    if "InsertData" not in names:
        inst.addProperty("App::PropertyString", "InsertData", "Insertion",
                         "JSON: station (local), offset, elevation, locked")


def bind(inst, alignment, s, n, z, yaw=0.0):
    """Lock the instance to the axis system."""
    ensure_binding_properties(inst)
    inst.InsertAxis = alignment
    inst.InsertData = json.dumps({"s": s, "n": n, "z": z, "locked": True, "yaw": yaw})


def unbind(inst):
    if "InsertAxis" in inst.PropertiesList:
        inst.InsertAxis = None
        inst.InsertData = ""


def data_of(inst):
    try:
        d = json.loads(inst.InsertData) if "InsertData" in inst.PropertiesList else None
    except ValueError:
        return None
    return d if isinstance(d, dict) and d.get("locked") else None


def expected(inst):
    """The Placement a locked instance should have, or None."""
    d = data_of(inst)
    axis = getattr(inst, "InsertAxis", None) if d else None
    if axis is None:
        return None
    from CoordinateManager.CoordinateManager import CoordinateManager
    cm = CoordinateManager(axis)
    s = max(0.0, min(float(d["s"]), cm.total_length()))
    x, y, z = to_world(cm, s, float(d["n"]), float(d["z"]))
    return placement(x, y, z, yaw_at(cm, s) + float(d.get("yaw", 0.0)))


def refresh(inst):
    """Re-place a locked instance after its axis changed. True if moved."""
    pl = expected(inst)
    if pl is None:
        return False
    if inst.Placement.isSame(pl, 1e-9):
        return False
    from InfraBlocks import Blocks as B
    with B._Busy(inst):
        inst.Placement = pl
    return True


def place(blk, doc, alignment, mode, s, n, z, x=0.0, y=0.0, lock=True, name=None):
    """Insert an instance. mode AXIS: (s local, n, z) of `alignment`;
    WORLD: (x, y, z). Returns the instance."""
    from InfraBlocks import Blocks as B
    if mode == AXIS and alignment is not None:
        from CoordinateManager.CoordinateManager import CoordinateManager
        cm = CoordinateManager(alignment)
        wx, wy, wz = to_world(cm, s, n, z)
        yaw = yaw_at(cm, s)
        inst = B.make_instance(blk, doc, placement(wx, wy, wz, yaw), name=name)
        if lock:
            bind(inst, alignment, s, n, z)
    else:
        inst = B.make_instance(blk, doc, placement(x, y, z), name=name)
    return inst
