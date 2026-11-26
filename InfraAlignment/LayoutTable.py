# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraAlignment/LayoutTable.py
#
# Data of the TABLE view of an alignment (the counterpart of Civil 3D's
# "Alignment Layout Parameters" and Topomatic's table of angle vertices).
# Pure Python: no FreeCAD document, no Qt (tested by tests/smoke_table.py).
#
# Two tables, both made from the same model as everything else (PI points +
# CurveParams) and the computed element chain:
#
#   PI rows       one per vertex: X, Y, radius, entry / exit transition
#                 length (editable) and, computed, the station of the PI, the
#                 deflection angle, the tangent length and the radius really
#                 built (the builder shrinks a curve that does not fit)
#   element rows  one per Line / Curve / Spiral of the chain: stations,
#                 length, radius, end points, bearings, deflection, tangent
#                 length, clothoid parameter A, turn direction
#
# And the creation helpers that need nothing but numbers - append a straight
# by bearing and length, append a curve by radius and arc length - which work
# on (points, curves) so the table can build an alignment row by row.
#
# Bearings are azimuths in degrees: 0 = North, clockwise.

import math

from InfraAlignment import AlignmentConstruction as C
from InfraAlignment.AlignmentElements import (
    LineElement, ArcElement, ClothoidElement,
)

_EPS = 1e-9


def azimuth(dx, dy):
    """Azimuth (deg, 0 = North, clockwise) of a direction."""
    return math.degrees(math.atan2(dx, dy)) % 360.0


def direction(bearing_deg):
    b = math.radians(bearing_deg)
    return (math.sin(b), math.cos(b))


# -------------------------------------------------------------------------
#  PI rows
# -------------------------------------------------------------------------

def rows_from_model(points, curves):
    """Editable rows: [{"x", "y", "z", "radius", "spiral_in", "spiral_out"}]
    (radius 0 = no curve at the vertex)."""
    rows = []
    for i, p in enumerate(points):
        c = curves.get(str(i)) or {}
        rows.append({
            "x": float(p[0]), "y": float(p[1]),
            "z": float(p[2]) if len(p) > 2 else 0.0,
            "radius": float(c.get("radius", 0.0)) if c else 0.0,
            "spiral_in": float(c.get("spiral_in", 0.0) or 0.0),
            "spiral_out": float(c.get("spiral_out", 0.0) or 0.0),
        })
    return rows


def rows_to_model(rows):
    """(points [(x, y, z)], curves {idx: {...}}). The end points cannot carry
    a curve; a radius of 0 (or less) means a plain vertex."""
    points = [(r["x"], r["y"], r.get("z", 0.0)) for r in rows]
    curves = {}
    for i, r in enumerate(rows):
        if i == 0 or i == len(rows) - 1:
            continue
        if r.get("radius", 0.0) > 0.0:
            c = {"type": "Arc", "radius": float(r["radius"])}
            if r.get("spiral_in", 0.0) > 0.0:
                c["spiral_in"] = float(r["spiral_in"])
            if r.get("spiral_out", 0.0) > 0.0:
                c["spiral_out"] = float(r["spiral_out"])
            curves[str(i)] = c
    return points, curves


def validate_rows(rows):
    """Problems that stop the table from being applied (list of strings)."""
    problems = []
    if len(rows) < 2:
        problems.append("An alignment needs at least 2 vertices.")
    for i, r in enumerate(rows):
        for key in ("x", "y"):
            if not isinstance(r.get(key), float) or math.isnan(r[key]):
                problems.append("Row %d: %s is not a number." % (i, key.upper()))
        for key in ("radius", "spiral_in", "spiral_out"):
            if r.get(key, 0.0) < 0.0:
                problems.append("Row %d: %s must not be negative." % (i, key))
        if i and abs(r["x"] - rows[i - 1]["x"]) < 1e-9 and abs(r["y"] - rows[i - 1]["y"]) < 1e-9:
            problems.append("Rows %d and %d are at the same place." % (i - 1, i))
    return problems


def computed_columns(rows, elements, start_station=0.0):
    """Per row, what the geometry says: {"station", "deflection", "tangent",
    "built_radius", "built_in", "built_out"}. `deflection` is signed: + left,
    - right (degrees). Missing values are None."""
    out = []
    n = len(rows)
    for i, r in enumerate(rows):
        info = {"station": None, "deflection": None, "tangent": None,
                "built_radius": None, "built_in": None, "built_out": None}
        if 0 < i < n - 1:
            a = (r["x"] - rows[i - 1]["x"], r["y"] - rows[i - 1]["y"])
            b = (rows[i + 1]["x"] - r["x"], rows[i + 1]["y"] - r["y"])
            if math.hypot(*a) > _EPS and math.hypot(*b) > _EPS:
                info["deflection"] = math.degrees(
                    math.atan2(a[0] * b[1] - a[1] * b[0], a[0] * b[0] + a[1] * b[1]))
        group = [e for e in elements if getattr(e, "pi_index", None) == i
                 and not isinstance(e, LineElement)]
        if group:
            first, last = group[0], group[-1]
            p0 = first.point_at(0.0)
            info["tangent"] = math.hypot(r["x"] - p0.x, r["y"] - p0.y)
            info["station"] = first.station_start + info["tangent"] + start_station
            for e in group:
                if isinstance(e, ArcElement):
                    info["built_radius"] = e._radius
                elif isinstance(e, ClothoidElement):
                    if not math.isfinite(e.radius_start):
                        info["built_in"] = e.length
                    else:
                        info["built_out"] = e.length
        else:
            for e in elements:
                p0 = e.point_at(0.0)
                if math.hypot(p0.x - r["x"], p0.y - r["y"]) < 1e-6:
                    info["station"] = e.station_start + start_station
                    break
            else:
                if elements:
                    e = elements[-1]
                    p1 = e.point_at(e.length)
                    if math.hypot(p1.x - r["x"], p1.y - r["y"]) < 1e-6:
                        info["station"] = e.station_end + start_station
        out.append(info)
    return out


def build_warnings(rows, computed):
    """Where the builder could not honour a row (curve shrunk to fit)."""
    notes = []
    for i, (r, c) in enumerate(zip(rows, computed)):
        if r["radius"] > 0 and c["built_radius"] is not None \
                and abs(c["built_radius"] - r["radius"]) > 1e-3:
            notes.append("Row %d: radius %.3f was reduced to %.3f (no room)."
                         % (i, r["radius"], c["built_radius"]))
        if r["radius"] > 0 and c["built_radius"] is None and 0 < i < len(rows) - 1:
            notes.append("Row %d: the curve could not be built." % i)
        for key, built, label in (("spiral_in", "built_in", "entry"),
                                  ("spiral_out", "built_out", "exit")):
            if r[key] > 0 and c[built] is not None and abs(c[built] - r[key]) > 1e-3:
                notes.append("Row %d: %s transition %.3f was shortened to %.3f."
                             % (i, label, r[key], c[built]))
    return notes


# -------------------------------------------------------------------------
#  Element rows
# -------------------------------------------------------------------------

def element_rows(elements, start_station=0.0):
    """One dict per element of the chain (Civil 3D style layout parameters)."""
    rows = []
    for k, e in enumerate(elements):
        p0 = e.point_at(0.0)
        p1 = e.point_at(e.length)
        row = {
            "no": k + 1, "type": "", "start_station": e.station_start + start_station,
            "end_station": e.station_end + start_station, "length": e.length,
            "radius": None, "start": (p0.x, p0.y), "end": (p1.x, p1.y),
            "bearing_in": e.bearing_at(0.0), "bearing_out": e.bearing_at(e.length),
            "delta": None, "tangent": None, "param_a": None, "turn": "",
            "pi_index": getattr(e, "pi_index", None),
        }
        if isinstance(e, LineElement):
            row["type"] = "Line"
        elif isinstance(e, ArcElement):
            row["type"] = "Curve"
            row["radius"] = e._radius
            row["delta"] = math.degrees(e.length / e._radius)
            row["tangent"] = e._radius * math.tan(e.length / e._radius / 2.0)
            row["turn"] = "L" if e._direction == "left" else "R"
        elif isinstance(e, ClothoidElement):
            row["type"] = "Spiral in" if not math.isfinite(e.radius_start) else "Spiral out"
            row["radius"] = e.radius
            row["param_a"] = e._param_A
            row["turn"] = "L" if e.direction == "left" else "R"
            row["delta"] = math.degrees(e.length / (2.0 * e.radius)) if e.radius else None
        else:
            row["type"] = e.element_type
        rows.append(row)
    return rows


# -------------------------------------------------------------------------
#  Creating an alignment row by row
# -------------------------------------------------------------------------

def end_bearing(points):
    """Azimuth of the last segment of a point list, or None."""
    t = C.last_segment_direction(points)
    return None if t is None else azimuth(t[0], t[1])


def append_line(points, curves, bearing_deg, length):
    """A straight of `length` at azimuth `bearing_deg` from the last point.
    Returns (points, curves). Raises ValueError on nonsense."""
    if not points:
        raise ValueError("Place the first point before adding a straight.")
    if length <= _EPS:
        raise ValueError("The length must be positive.")
    d = direction(bearing_deg)
    x, y, z = points[-1][0], points[-1][1], (points[-1][2] if len(points[-1]) > 2 else 0.0)
    pts = [tuple(p) for p in points]
    pts.append((x + d[0] * length, y + d[1] * length, z))
    return pts, dict(curves)


def append_curve(points, curves, radius, arc_length, side, bearing_deg=None,
                 spiral_in=0.0, spiral_out=0.0):
    """A circular curve continuing tangentially from the last point.

    radius, arc_length  metres; side "left" | "right"; bearing_deg the
    direction at the start (default: the direction of the last segment, needed
    when there is only one point). Returns (points, curves): the PI and the
    end point are appended and the PI gets the curve (with transitions also
    a short exit straight, see below). Raises ValueError when
    one PI vertex cannot hold the deflection (170 degrees or more)."""
    if not points:
        raise ValueError("Place the first point before adding a curve.")
    if radius <= 0 or arc_length <= 0:
        raise ValueError("Radius and arc length must be positive.")
    if side not in ("left", "right"):
        raise ValueError("Side must be left or right.")
    if bearing_deg is not None:
        t = direction(bearing_deg)
    else:
        t = C.last_segment_direction(points)
        if t is None:
            raise ValueError("Give the start bearing (there is no previous segment).")
    delta = arc_length / radius
    if delta >= C.MAX_DELTA:
        raise ValueError("The curve turns %.1f degrees; one vertex holds less "
                         "than 170 - split it into two curves."
                         % math.degrees(delta))
    p0 = (points[-1][0], points[-1][1])
    sgn = 1.0 if side == "left" else -1.0
    nrm = (-t[1], t[0]) if side == "left" else (t[1], -t[0])
    centre = (p0[0] + nrm[0] * radius, p0[1] + nrm[1] * radius)
    ang = sgn * delta
    rx, ry = p0[0] - centre[0], p0[1] - centre[1]
    end = (centre[0] + rx * math.cos(ang) - ry * math.sin(ang),
           centre[1] + rx * math.sin(ang) + ry * math.cos(ang))
    info = C.tangent_arc(p0, t, end)
    if not isinstance(info, dict):
        raise ValueError("That curve cannot be built from the last point.")
    pts, cur = C.append_arc(points, curves, info)
    key = str(len(pts) - 2)
    cur[key] = dict(cur[key], radius=float(radius))
    if spiral_in > 0:
        cur[key]["spiral_in"] = float(spiral_in)
    if spiral_out > 0:
        cur[key]["spiral_out"] = float(spiral_out)
    if spiral_in > 0 or spiral_out > 0:
        # Transitions start and end further from the PI than the plain curve,
        # so the exit tangent needs room: a short straight after the curve
        # (a curve ending exactly at the last point has none and would lose
        # its transitions).
        t_out = info["t_out"]
        room = max(spiral_in, spiral_out)
        pts.append((pts[-1][0] + t_out[0] * room, pts[-1][1] + t_out[1] * room,
                    pts[-1][2]))
    return pts, cur
