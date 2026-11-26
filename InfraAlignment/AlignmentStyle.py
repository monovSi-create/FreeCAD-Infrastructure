# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraAlignment/AlignmentStyle.py
#
# Display style of an alignment (line, station ticks, station label format).
#
# The style lives in App::Property* properties of the alignment object
# (group "Style"), so it is saved with the document and survives closing and
# re-opening of the Plan view. Views only READ it through read_style().
#
# This module imports nothing from FreeCAD at import time, so the pure
# helpers (format_station, station_positions) are testable anywhere.

import json
import math

STYLE_GROUP = "Style"

LINE_STYLES = ["Solid", "Dash", "Dot", "DashDot"]

# name -> (property type, default, tooltip)
STYLE_PROPS = [
    ("LineColor",       "App::PropertyColor",       (1.0, 0.549, 0.0),
     "Line color of the alignment in Plan view"),
    ("LineWidth",       "App::PropertyFloat",       2.5,
     "Line width in pixels"),
    ("LineStyle",       "App::PropertyEnumeration", "Solid",
     "Line type: Solid, Dash, Dot, DashDot"),
    ("ShowMajorTicks",  "App::PropertyBool",        True,
     "Show ticks at major stations"),
    ("MajorStep",       "App::PropertyFloat",       100.0,
     "Major station step, meters"),
    ("MajorTickLength", "App::PropertyFloat",       6.0,
     "Major tick total length, meters"),
    ("ShowMinorTicks",  "App::PropertyBool",        False,
     "Show ticks at intermediate stations"),
    ("MinorStep",       "App::PropertyFloat",       20.0,
     "Intermediate station step, meters"),
    ("MinorTickLength", "App::PropertyFloat",       3.0,
     "Intermediate tick total length, meters"),
    ("ShowLabels",      "App::PropertyBool",        True,
     "Show text label at major stations"),
    ("LabelFormat",     "App::PropertyString",      "PK {pk}+{rest:05.2f}",
     "Station label format. Fields: {pk} {rest} {s} (absolute station, m)"),
    ("ShowEndMarks",    "App::PropertyBool",        True,
     "Mark the start and the end of the alignment in Plan view"),
    ("StartText",       "App::PropertyString",      "Start  PK {pk}+{rest:05.2f}",
     "Text at the start of the alignment. Fields: {name} {pk} {rest} {s}"),
    ("EndText",         "App::PropertyString",      "End  PK {pk}+{rest:05.2f}",
     "Text at the end of the alignment. Fields: {name} {pk} {rest} {s}"),
    ("StyleDetail",     "App::PropertyString",      "",
     "JSON: detailed look of the ticks and texts (colour, width, line type, "
     "font, angle, offset ...) for major / minor / start / end. Edit it with "
     "'Display settings...' in the Plan View"),
]

STYLE_PROP_NAMES = tuple(p[0] for p in STYLE_PROPS)

# ---- detailed look of ticks and texts ------------------------------------
# One record per kind of mark. None = "take it from the basic style".
DETAIL_KINDS = ("major", "minor", "start", "end")
ANGLE_REFS = ("Sheet", "Alignment")
TICK_SIDES = ("Both", "Left", "Right")
TEXT_SIDES = ("Right", "Left")

_DETAIL_BASE = {
    "tick_color": None,        # (r, g, b) 0..1; None = colour of the alignment
    "tick_width": 1.0,         # pixels
    "tick_type": "Solid",      # one of LINE_STYLES
    "tick_side": "Both",       # Both = centred on the axis, Left / Right
    "tick_length": None,       # metres; None = from the basic style
    "show_text": None,         # None = from the basic style
    "text_format": None,       # None = from the basic style
    "font": "Arial",
    "font_size": 9.0,          # points
    "bold": False,
    "italic": False,
    "underline": False,
    "text_color": None,        # None = dark grey
    "angle": 0.0,              # degrees, counter-clockwise
    "angle_ref": "Sheet",      # Sheet: against the screen; Alignment: against the axis
    "text_offset": None,       # metres from the axis; None = automatic
    "text_side": "Right",      # side of the axis the text sits on
    "text_every": 1,           # label every N-th major tick
}

DETAIL_DEFAULTS = {
    "major": dict(_DETAIL_BASE),
    "minor": dict(_DETAIL_BASE, tick_width=0.7, show_text=False),
    "start": dict(_DETAIL_BASE, tick_width=2.0),
    "end":   dict(_DETAIL_BASE, tick_width=2.0),
}


def parse_detail(text):
    """JSON text -> {kind: record} with every key present (defaults filled in;
    unknown keys and broken values are ignored, never raises)."""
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
        out[kind] = _sanitise_detail(rec, DETAIL_DEFAULTS[kind])
    return out


def _sanitise_detail(rec, defaults):
    def num(key, lo, hi):
        try:
            rec[key] = min(max(float(rec[key]), lo), hi)
        except Exception:
            rec[key] = defaults[key]
    num("tick_width", 0.1, 50.0)
    num("font_size", 1.0, 200.0)
    num("angle", -360.0, 360.0)
    for key in ("tick_length", "text_offset"):
        if rec[key] is not None:
            try:
                rec[key] = float(rec[key])
            except Exception:
                rec[key] = None
    try:
        rec["text_every"] = max(1, int(rec["text_every"]))
    except Exception:
        rec["text_every"] = 1
    if rec["tick_type"] not in LINE_STYLES:
        rec["tick_type"] = "Solid"
    if rec["tick_side"] not in TICK_SIDES:
        rec["tick_side"] = "Both"
    if rec["text_side"] not in TEXT_SIDES:
        rec["text_side"] = "Right"
    if rec["angle_ref"] not in ANGLE_REFS:
        rec["angle_ref"] = "Sheet"
    for key in ("tick_color", "text_color"):
        col = rec[key]
        if col is not None:
            try:
                rec[key] = (float(col[0]), float(col[1]), float(col[2]))
            except Exception:
                rec[key] = None
    for key in ("bold", "italic", "underline"):
        rec[key] = bool(rec[key])
    if not isinstance(rec["font"], str) or not rec["font"]:
        rec["font"] = "Arial"
    return rec


def detail_to_json(detail):
    """Store only what differs from the defaults (keeps the property short)."""
    out = {}
    for kind in DETAIL_KINDS:
        rec = detail.get(kind, {})
        diff = {k: v for k, v in rec.items()
                if k in DETAIL_DEFAULTS[kind] and v != DETAIL_DEFAULTS[kind][k]}
        if diff:
            out[kind] = diff
    return json.dumps(out) if out else ""


def text_rotation(axis_bearing_deg, angle, ref):
    """Rotation (degrees, Qt: clockwise positive) of a label.

    `angle` is counter-clockwise as the user thinks of it. ref "Sheet":
    against the screen. ref "Alignment": against the direction of the axis at
    that point (0 = along it); the result is turned by 180 degrees when it
    would read upside down."""
    if ref == "Alignment":
        b = math.radians(axis_bearing_deg)
        theta = math.degrees(math.atan2(math.cos(b), math.sin(b)))   # CCW from +x
        rot = -(theta + angle)
        while rot > 90.0:
            rot -= 180.0
        while rot <= -90.0:
            rot += 180.0
        return rot
    return -angle

# Plain-dict defaults (what read_style falls back to)
DEFAULTS = dict((p[0], p[2]) for p in STYLE_PROPS)

# Structure axes are blue by default (same as the old hard-coded colour)
STRUCTURE_COLOR = (30 / 255.0, 130 / 255.0, 1.0)


def ensure_style_properties(obj):
    """
    Add every missing style property to `obj` (idempotent).
    Called from __init__ for new objects and from execute() so documents
    saved before the style existed are upgraded on first recompute.
    Returns True if anything was added.
    """
    existing = set(obj.PropertiesList)
    added = False
    for name, ptype, default, tip in STYLE_PROPS:
        if name in existing:
            continue
        obj.addProperty(ptype, name, STYLE_GROUP, tip)
        if name == "LineStyle":
            obj.LineStyle = LINE_STYLES
            obj.LineStyle = default
        elif name == "LineColor":
            is_struct = getattr(obj, "AlignmentType", "") == "Structure"
            obj.LineColor = STRUCTURE_COLOR if is_struct else default
        else:
            setattr(obj, name, default)
            try:       # an imperial document: steps of 100 ft / 20 ft, not metres
                import InfraUnits as U
                if U.is_imperial() and name in ("MajorStep", "MinorStep"):
                    setattr(obj, name, default * U.FT_TO_M)
            except Exception:
                pass
        added = True
    return added


def read_style(obj):
    """
    Return the style of `obj` as a plain dict. Missing / unreadable
    properties fall back to DEFAULTS, so this never raises.
    """
    style = dict(DEFAULTS)
    if obj is None:
        return style
    for name in STYLE_PROP_NAMES:
        try:
            value = getattr(obj, name)
        except Exception:
            continue
        style[name] = value
    # Sanitise
    col = style["LineColor"]
    try:
        style["LineColor"] = (float(col[0]), float(col[1]), float(col[2]))
    except Exception:
        style["LineColor"] = DEFAULTS["LineColor"]
    for key in ("LineWidth", "MajorStep", "MinorStep",
                "MajorTickLength", "MinorTickLength"):
        try:
            style[key] = float(style[key])
        except Exception:
            style[key] = DEFAULTS[key]
    if style["LineWidth"] <= 0:
        style["LineWidth"] = DEFAULTS["LineWidth"]
    for key in ("StartText", "EndText"):
        if not isinstance(style[key], str):
            style[key] = DEFAULTS[key]
    style["detail"] = parse_detail(style.get("StyleDetail", ""))
    if style["LineStyle"] not in LINE_STYLES:
        style["LineStyle"] = "Solid"
    return style


class _Pk(int):
    """PK number that prints as '-0' for stations just before zero."""

    negative = False

    def __str__(self):
        return "-0" if (self.negative and int(self) == 0) else int.__repr__(self)

    __repr__ = __str__

    def __format__(self, spec):
        if not spec:
            return str(self)
        return int.__format__(self, spec)


def split_station(absolute_s):
    """(pk, rest) of a station. Stations before zero are negative: the
    magnitude is split and the sign goes on the PK ('-0' + 50.00 = -50 m),
    so rest is always 0..100 and the label reads PK -0+50.00."""
    mag = abs(absolute_s)
    pk = int(mag // 100)
    rest = mag - pk * 100
    if absolute_s < -1e-9:
        p = _Pk(-pk)
        p.negative = True
        return p, rest
    return _Pk(pk), rest


def format_station(fmt, absolute_s, name=""):
    """
    Format an absolute station with a user template.
    Fields: {pk} (int, 100 m units), {rest} (float, metres inside the PK),
    {s} (float, absolute station). A broken template falls back to the
    default format instead of raising.
    """
    # in an imperial document stations are feet and a PK is 100 ft
    try:
        import InfraUnits as U
        absolute_s = absolute_s * U.length_factor()
    except Exception:
        pass
    pk, rest = split_station(absolute_s)
    try:
        return str(fmt).format(pk=pk, rest=rest, s=absolute_s, name=name)
    except Exception:
        return DEFAULTS["LabelFormat"].format(pk=pk, rest=rest, s=absolute_s)


def station_positions(start_station, total_length, major_step, minor_step,
                      show_major=True, show_minor=False):
    """
    Return [(local_s, is_major), ...] sorted by local_s.

    Marks sit on multiples of the step in ABSOLUTE station
    (start_station + local_s), so a start station of 50 m still puts the
    major ticks on PK 1+00, PK 2+00, ... A position that is a multiple of
    the major step is always reported as major.
    A step <= 0 disables that kind of tick.
    """
    result = {}
    end_abs = start_station + total_length
    eps = 1e-6

    def _walk(step, is_major):
        if step <= 0:
            return
        k = int(math.ceil((start_station - eps) / step))
        while True:
            s_abs = k * step
            if s_abs > end_abs + eps:
                break
            local = round(s_abs - start_station, 6)
            local = min(max(local, 0.0), total_length)
            if is_major or local not in result:
                result[local] = is_major
            k += 1

    if show_minor:
        _walk(minor_step, False)
    if show_major:
        _walk(major_step, True)

    # An intermediate mark that coincides with a major one is major.
    if show_minor and show_major and major_step > 0:
        for local in list(result):
            s_abs = start_station + local
            ratio = s_abs / major_step
            if abs(ratio - round(ratio)) < 1e-6:
                result[local] = True
    return sorted(result.items())
