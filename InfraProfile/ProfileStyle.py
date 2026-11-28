# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraProfile/ProfileStyle.py
#
# Display style of a PROFILE in the Profile View: the line, the PVI marks and
# the texts (elevations, grades, stations, curve data). Stored as
# App::Property* properties in group "Style" of the profile (saved with the
# document, independent of any open view) - the same idea as
# InfraAlignment/AlignmentStyle.py. The detailed look of every kind of text
# (font, colour, angle, offset ...) is one JSON property, StyleDetail.
#
# Imports nothing from FreeCAD at import time: the pure helpers are testable
# anywhere (tests/smoke_pstyle.py).

import json
import math

STYLE_GROUP = "Style"
LINE_STYLES = ["Solid", "Dash", "Dot", "DashDot"]

PERMILLE = chr(8240)          # the per mille sign (kept out of the source text)

# name -> (property type, default, tooltip)
STYLE_PROPS = [
    ("LineColor", "App::PropertyColor", (0.078, 0.627, 0.353),
     "Colour of the design line in the Profile View"),
    ("LineWidth", "App::PropertyFloat", 2.5, "Line width in pixels"),
    ("LineStyle", "App::PropertyEnumeration", "Solid",
     "Line type: Solid, Dash, Dot, DashDot"),
    ("ShowPVI", "App::PropertyBool", True, "Mark the PVI"),
    ("PVISize", "App::PropertyFloat", 4.0, "PVI mark size in pixels"),
    ("ShowElevations", "App::PropertyBool", True, "Write the elevation at every PVI"),
    ("ElevationFormat", "App::PropertyString", "{z:.3f}",
     "Elevation text. Fields: {z} elevation, {s} local station, {pk} {rest} station"),
    ("ShowGrades", "App::PropertyBool", True, "Write the grade on every tangent"),
    ("GradeFormat", "App::PropertyString", "{g:+.1f}" + PERMILLE,
     "Grade text. Fields: {g} per mille, {p} percent"),
    ("ShowStations", "App::PropertyBool", False, "Write the station at every PVI"),
    ("StationFormat", "App::PropertyString", "PK {pk}+{rest:05.2f}",
     "Station text. Fields: {pk} {rest} {s} (absolute station, m)"),
    ("ShowCurveData", "App::PropertyBool", True, "Write the data of every vertical curve"),
    ("CurveFormat", "App::PropertyString", "{type} {info}",
     "Curve text. Fields: {type} {info} {length} {radius} {k} {tangent} {a}"),
    ("StyleDetail", "App::PropertyString", "",
     "JSON: detailed look of the texts (font, colour, angle, offset ...). "
     "Edit it with 'Display settings...' in the Profile View"),
]

STYLE_PROP_NAMES = tuple(p[0] for p in STYLE_PROPS)
DEFAULTS = dict((p[0], p[2]) for p in STYLE_PROPS)

# ---- detailed look of the texts -------------------------------------------
DETAIL_KINDS = ("elevation", "grade", "station", "curve")
ANGLE_REFS = ("Sheet", "Profile line")
TEXT_SIDES = ("Above", "Below")

_BASE = {
    "font": "Arial",
    "font_size": 9.0,          # points
    "bold": False,
    "italic": False,
    "underline": False,
    "text_color": None,        # (r, g, b) 0..1; None = a dark shade of the line colour
    "angle": 0.0,              # degrees, counter-clockwise
    "angle_ref": "Sheet",      # Sheet: against the screen; Profile line: against the line
    "text_offset": 6.0,        # pixels from the point
    "text_side": "Above",
}

DETAIL_DEFAULTS = {
    "elevation": dict(_BASE),
    "grade": dict(_BASE, text_side="Above"),
    "station": dict(_BASE, text_side="Below"),
    "curve": dict(_BASE, text_side="Below", font_size=8.0, italic=True),
}


def parse_detail(text):
    """JSON text -> {kind: record}, defaults filled in, bad values repaired;
    never raises."""
    try:
        raw = json.loads(text) if text else {}
        if not isinstance(raw, dict):
            raw = {}
    except Exception:
        raw = {}
    out = {}
    for kind in DETAIL_KINDS:
        rec = dict(DETAIL_DEFAULTS[kind])
        user = raw.get(kind)
        if isinstance(user, dict):
            for key, value in user.items():
                if key in rec:
                    rec[key] = value
        out[kind] = _sanitise(rec, DETAIL_DEFAULTS[kind])
    return out


def _sanitise(rec, defaults):
    for key, lo, hi in (("font_size", 1.0, 200.0), ("angle", -360.0, 360.0),
                        ("text_offset", 0.0, 500.0)):
        try:
            rec[key] = min(max(float(rec[key]), lo), hi)
        except Exception:
            rec[key] = defaults[key]
    if rec["angle_ref"] not in ANGLE_REFS:
        rec["angle_ref"] = "Sheet"
    if rec["text_side"] not in TEXT_SIDES:
        rec["text_side"] = defaults["text_side"]
    col = rec["text_color"]
    if col is not None:
        try:
            rec["text_color"] = (float(col[0]), float(col[1]), float(col[2]))
        except Exception:
            rec["text_color"] = None
    for key in ("bold", "italic", "underline"):
        rec[key] = bool(rec[key])
    if not isinstance(rec["font"], str) or not rec["font"]:
        rec["font"] = "Arial"
    return rec


def detail_to_json(detail):
    """Only what differs from the defaults is stored."""
    out = {}
    for kind in DETAIL_KINDS:
        rec = detail.get(kind, {})
        diff = {k: v for k, v in rec.items()
                if k in DETAIL_DEFAULTS[kind] and v != DETAIL_DEFAULTS[kind][k]}
        if diff:
            out[kind] = diff
    return json.dumps(out) if out else ""


def text_rotation(line_angle_deg, angle, ref):
    """Rotation (degrees, Qt: clockwise positive) of a label. `angle` is
    counter-clockwise; with ref "Profile line" it is measured against the
    direction of the line (`line_angle_deg`: that direction on the screen,
    counter-clockwise from the right), and the text is turned by 180 degrees
    when it would read upside down."""
    if ref == "Profile line":
        rot = -(line_angle_deg + angle)
        while rot > 90.0:
            rot -= 180.0
        while rot <= -90.0:
            rot += 180.0
        return rot
    return -angle


def ensure_style_properties(obj):
    """Add every missing style property (idempotent; upgrades old documents)."""
    existing = set(obj.PropertiesList)
    added = False
    for name, ptype, default, tip in STYLE_PROPS:
        if name in existing:
            continue
        obj.addProperty(ptype, name, STYLE_GROUP, tip)
        if name == "LineStyle":
            obj.LineStyle = LINE_STYLES
            obj.LineStyle = default
        else:
            setattr(obj, name, default)
        added = True
    return added


def read_style(obj):
    """The style of `obj` as a plain dict (defaults for anything missing);
    never raises. style["detail"] holds the parsed StyleDetail."""
    style = dict(DEFAULTS)
    if obj is not None:
        for name in STYLE_PROP_NAMES:
            try:
                style[name] = getattr(obj, name)
            except Exception:
                continue
    col = style["LineColor"]
    try:
        style["LineColor"] = (float(col[0]), float(col[1]), float(col[2]))
    except Exception:
        style["LineColor"] = DEFAULTS["LineColor"]
    for key in ("LineWidth", "PVISize"):
        try:
            style[key] = float(style[key])
        except Exception:
            style[key] = DEFAULTS[key]
    if style["LineWidth"] <= 0:
        style["LineWidth"] = DEFAULTS["LineWidth"]
    if style["LineStyle"] not in LINE_STYLES:
        style["LineStyle"] = "Solid"
    for key in ("ElevationFormat", "GradeFormat", "StationFormat", "CurveFormat"):
        if not isinstance(style[key], str):
            style[key] = DEFAULTS[key]
    style["detail"] = parse_detail(style.get("StyleDetail", ""))
    return style


def _safe_format(fmt, default, **fields):
    try:
        return str(fmt).format(**fields)
    except Exception:
        return default.format(**fields)


def elevation_text(style, z, s_local, station_abs):
    from InfraAlignment.AlignmentStyle import split_station
    pk, rest = split_station(station_abs)
    return _safe_format(style["ElevationFormat"], DEFAULTS["ElevationFormat"],
                        z=z, s=s_local, pk=pk, rest=rest)


def grade_text(style, grade):
    """`grade` is dimensionless (dz/ds)."""
    return _safe_format(style["GradeFormat"], DEFAULTS["GradeFormat"],
                        g=grade * 1000.0, p=grade * 100.0)


def station_text(style, station_abs):
    from InfraAlignment.AlignmentStyle import split_station
    pk, rest = split_station(station_abs)
    return _safe_format(style["StationFormat"], DEFAULTS["StationFormat"],
                        pk=pk, rest=rest, s=station_abs)


def curve_text(style, kind, length=0.0, radius=0.0, k=None, tangent=None, a=None):
    """Text of a vertical curve. {info} is a ready summary: parabola
    'L=100.0 K=25.0', arc 'R=3000 T=45.2'."""
    if kind == "Parabola":
        info = "L=%.1f" % length + ("  K=%.1f" % k if k else "")
    else:
        info = "R=%.0f" % radius + ("  T=%.1f" % tangent if tangent else "")
    return _safe_format(style["CurveFormat"], DEFAULTS["CurveFormat"],
                        type=kind, info=info, length=length, radius=radius,
                        k=k or 0.0, tangent=tangent or 0.0, a=a or 0.0)
