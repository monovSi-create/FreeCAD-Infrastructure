# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraProfile/ProfileTable.py
#
# Data of the TABLE view of a profile (the counterpart of Civil 3D's "Profile
# Layout Parameters" and Topomatic's table of vertical angle points). Pure
# Python: no FreeCAD document, no Qt (tested by tests/smoke_ptable.py).
#
# Two tables:
#   PVI rows      one per PVI: station, elevation and the vertical curve at it
#                 (none / Parabola / Arc / Transition with length, radius,
#                 transition length) - EDITABLE; computed: grade in / out
#                 (per mille), algebraic difference A (%), K = L / A, tangent
#                 length, the stations where the curve begins and ends
#   element rows  Tangent / Parabola / Curve / Spiral / Jump of the chain with
#                 stations, elevations, length and grades
#
# Stations here are LOCAL stations of the parent axis (what the profile
# stores); the dialog adds the StartStation for display and input.

import math

from InfraProfile import ProfileEdit as E
from InfraProfile import ProfileGeometry as G
from InfraAlignment.AlignmentElements import LineElement, ArcElement, ClothoidElement

PROMILLE = 1000.0
CURVE_NONE = "None"
CURVE_KINDS = (CURVE_NONE, E.CURVE_PARABOLA, E.CURVE_ARC, E.CURVE_TRANSITION)


def rows_from_model(points, curves):
    """[{"s", "z", "curve", "length", "radius", "spiral"}]"""
    rows = []
    for i, p in enumerate(points):
        c = curves.get(str(i)) or {}
        kind = E.curve_kind(curves, i) or CURVE_NONE
        rows.append({
            "s": float(p[0]), "z": float(p[1]), "curve": kind,
            "length": float(c.get("length", 0.0) or 0.0),
            "radius": float(c.get("radius", 0.0) or 0.0),
            "spiral": float(c.get("spiral_in", 0.0) or c.get("spiral_out", 0.0) or 0.0),
        })
    return rows


def rows_to_model(rows):
    """(points [(s, z)], curves). The first and the last PVI take no curve; a
    curve without its value (length / radius 0) is dropped."""
    points = [(r["s"], r["z"]) for r in rows]
    curves = {}
    for i, r in enumerate(rows):
        if i == 0 or i == len(rows) - 1:
            continue
        kind = r.get("curve", CURVE_NONE)
        if kind == E.CURVE_PARABOLA and r.get("length", 0.0) > 0.0:
            curves[str(i)] = {"type": "Parabola", "length": float(r["length"])}
        elif kind == E.CURVE_ARC and r.get("radius", 0.0) > 0.0:
            curves[str(i)] = {"type": "Arc", "radius": float(r["radius"])}
        elif kind == E.CURVE_TRANSITION and r.get("radius", 0.0) > 0.0:
            c = {"type": "Arc", "radius": float(r["radius"])}
            if r.get("spiral", 0.0) > 0.0:
                c["spiral_in"] = float(r["spiral"])
                c["spiral_out"] = float(r["spiral"])
            curves[str(i)] = c
    return points, curves


def validate_rows(rows, kind):
    problems = []
    if len(rows) < 2:
        problems.append("A profile needs at least 2 PVI.")
    for i, r in enumerate(rows):
        for key, label in (("s", "station"), ("z", "elevation")):
            v = r.get(key)
            if not isinstance(v, float) or math.isnan(v):
                problems.append("Row %d: %s is not a number." % (i, label))
        for key in ("length", "radius", "spiral"):
            if r.get(key, 0.0) < 0.0:
                problems.append("Row %d: %s must not be negative." % (i, key))
        if kind == G.KIND_FUNCTION and i and r["s"] < rows[i - 1]["s"] - 1e-9:
            problems.append("Row %d: a Function profile needs stations in order "
                            "(use Sort, or switch to Polyline)." % i)
        if i and abs(r["s"] - rows[i - 1]["s"]) < 1e-9 and abs(r["z"] - rows[i - 1]["z"]) < 1e-9:
            problems.append("Rows %d and %d are the same point." % (i - 1, i))
    return problems


def sort_rows(rows):
    """Stable sort by station (a jump keeps its lower / upper order)."""
    return sorted(rows, key=lambda r: r["s"])


def computed_columns(rows):
    """Per row: grade_in, grade_out (per mille; None at a jump / at an end),
    a (algebraic difference, %), k, tangent (half the horizontal curve length
    or R tan), curve_start / curve_end (local stations), curve_length."""
    out = []
    n = len(rows)
    for i, r in enumerate(rows):
        info = {"grade_in": None, "grade_out": None, "a": None, "k": None,
                "tangent": None, "curve_start": None, "curve_end": None,
                "curve_length": None}
        gi = go = None
        if i > 0:
            ds = r["s"] - rows[i - 1]["s"]
            if ds > 1e-9:
                gi = (r["z"] - rows[i - 1]["z"]) / ds
        if i < n - 1:
            ds = rows[i + 1]["s"] - r["s"]
            if ds > 1e-9:
                go = (rows[i + 1]["z"] - r["z"]) / ds
        if gi is not None:
            info["grade_in"] = gi * PROMILLE
        if go is not None:
            info["grade_out"] = go * PROMILLE
        if gi is not None and go is not None:
            info["a"] = (go - gi) * 100.0
            kind = r.get("curve", CURVE_NONE)
            if kind == E.CURVE_PARABOLA and r["length"] > 0:
                cap = min(r["s"] - rows[i - 1]["s"], rows[i + 1]["s"] - r["s"])
                length = min(r["length"], cap * 2.0)
                info["curve_length"] = length
                info["tangent"] = length / 2.0
                if abs(info["a"]) > 1e-9:
                    info["k"] = length / abs(info["a"])
            elif kind in (E.CURVE_ARC, E.CURVE_TRANSITION) and r["radius"] > 0:
                delta = abs(math.atan(go) - math.atan(gi))
                info["tangent"] = r["radius"] * math.tan(delta / 2.0)
                info["curve_length"] = r["radius"] * delta
                if abs(info["a"]) > 1e-9:
                    info["k"] = info["curve_length"] / abs(info["a"])
            if info["tangent"] is not None:
                info["curve_start"] = r["s"] - info["tangent"]
                info["curve_end"] = r["s"] + info["tangent"]
        out.append(info)
    return out


def element_rows(chain, start_station=0.0):
    """One dict per element of the chain: Tangent / Parabola / Curve / Spiral
    in / Spiral out / Jump, with stations (absolute), elevations, length and
    grades (per mille) or radius."""
    rows = []
    for k, e in enumerate(chain):
        a = e.point_at(0.0)
        b = e.point_at(e.length)
        row = {"no": k + 1, "type": "", "s0": a.x + start_station, "s1": b.x + start_station,
               "z0": a.y, "z1": b.y, "length": abs(b.x - a.x), "path_length": e.length,
               "grade_in": None, "grade_out": None, "radius": None, "k": None}
        if isinstance(e, LineElement):
            if abs(b.x - a.x) < 1e-9:
                row["type"] = "Jump"
                row["length"] = 0.0
            else:
                row["type"] = "Tangent"
                g = (b.y - a.y) / (b.x - a.x) * PROMILLE
                row["grade_in"] = row["grade_out"] = g
        elif isinstance(e, G.ParabolaElement):
            row["type"] = "Parabola"
            row["grade_in"] = e.g1 * PROMILLE
            row["grade_out"] = e.g2 * PROMILLE
            da = abs(e.g2 - e.g1) * 100.0
            row["k"] = e.span / da if da > 1e-9 else None
            row["length"] = e.span
        elif isinstance(e, ArcElement):
            row["type"] = "Curve"
            row["radius"] = e._radius
            row["grade_in"] = math.tan(math.radians(90.0 - e.bearing_at(0.0))) * PROMILLE
            row["grade_out"] = math.tan(math.radians(90.0 - e.bearing_at(e.length))) * PROMILLE
        elif isinstance(e, ClothoidElement):
            row["type"] = "Spiral in" if not math.isfinite(e.radius_start) else "Spiral out"
            row["radius"] = e.radius
            row["grade_in"] = math.tan(math.radians(90.0 - e.bearing_at(0.0))) * PROMILLE
            row["grade_out"] = math.tan(math.radians(90.0 - e.bearing_at(e.length))) * PROMILLE
        else:
            row["type"] = e.element_type
        rows.append(row)
    return rows


def append_grade(rows, length, grade_promille):
    """A new row `length` metres beyond the last at a grade given in per
    mille. Returns the new list of rows."""
    if not rows:
        raise ValueError("Add the first point before adding a grade.")
    if length <= 1e-9:
        raise ValueError("The length must be positive.")
    last = rows[-1]
    new = {"s": last["s"] + length, "z": last["z"] + grade_promille / PROMILLE * length,
           "curve": CURVE_NONE, "length": 0.0, "radius": 0.0, "spiral": 0.0}
    return list(rows) + [new]


def build_warnings(rows, chain):
    """Where a curve could not be built as asked (shrunk to fit)."""
    notes = []
    by_pi = {}
    for e in chain:
        pi = getattr(e, "pi_index", None)
        if pi is not None:
            by_pi.setdefault(pi, []).append(e)
    for i, r in enumerate(rows):
        kind = r.get("curve", CURVE_NONE)
        if kind == CURVE_NONE or i in (0, len(rows) - 1):
            continue
        group = by_pi.get(i)
        if not group:
            notes.append("Row %d: the curve could not be built." % i)
            continue
        if kind == E.CURVE_PARABOLA:
            built = sum(getattr(e, "span", 0.0) for e in group)
            if r["length"] > 0 and built < r["length"] - 1e-3:
                notes.append("Row %d: parabola length %.3f was reduced to %.3f (no room)."
                             % (i, r["length"], built))
        else:
            arcs = [e for e in group if isinstance(e, ArcElement)]
            if arcs and abs(arcs[0]._radius - r["radius"]) > 1e-3:
                notes.append("Row %d: radius %.3f was reduced to %.3f (no room)."
                             % (i, r["radius"], arcs[0]._radius))
    return notes
