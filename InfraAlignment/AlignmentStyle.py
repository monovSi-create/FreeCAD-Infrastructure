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
]

STYLE_PROP_NAMES = tuple(p[0] for p in STYLE_PROPS)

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


def format_station(fmt, absolute_s):
    """
    Format an absolute station with a user template.
    Fields: {pk} (int, 100 m units), {rest} (float, metres inside the PK),
    {s} (float, absolute station). A broken template falls back to the
    default format instead of raising.
    """
    pk, rest = split_station(absolute_s)
    try:
        return fmt.format(pk=pk, rest=rest, s=absolute_s)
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
