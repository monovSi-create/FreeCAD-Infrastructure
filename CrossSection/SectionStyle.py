# -*- coding: utf-8 -*-
# Infrastructure Workbench - CrossSection/SectionStyle.py
#
# Display style of a DEFINED cross section on the Plan and the Profile View,
# in the spirit of the section symbol in Revit: the cut line (colour, width,
# type), the head symbol at its ends (arrow / circle), the label (a template
# with the name and the station) and the extent of the line on the plan and on
# the profile. Stored as App::Property* in group "Style" of the section, so it
# is saved with the document. Imports nothing from FreeCAD at import time
# (tests/smoke_sections.py).

STYLE_GROUP = "Style"
LINE_STYLES = ["Solid", "Dash", "Dot", "DashDot"]
HEAD_STYLES = ["Arrow", "Circle", "None"]
EXTENTS = ["Bounds", "Fixed"]

# name -> (property type, default, tooltip)
STYLE_PROPS = [
    ("LineColor", "App::PropertyColor", (0.86, 0.24, 0.24),
     "Colour of the section line on the Plan and the Profile View"),
    ("LineWidth", "App::PropertyFloat", 1.5, "Line width in pixels"),
    ("LineStyle", "App::PropertyEnumeration", "Dash",
     "Line type: Solid, Dash, Dot, DashDot"),
    ("ShowOnPlan", "App::PropertyBool", True, "Show the section on the Plan View"),
    ("ShowOnProfile", "App::PropertyBool", True, "Show the section on the Profile View"),
    ("PlanExtent", "App::PropertyEnumeration", "Bounds",
     "Length of the line on the plan: Bounds (left + right boundary) or Fixed"),
    ("PlanLength", "App::PropertyFloat", 60.0, "Fixed length of the line on the plan, m"),
    ("ProfileExtent", "App::PropertyEnumeration", "Bounds",
     "Height of the line on the profile: Bounds (ZMin..ZMax) or Fixed"),
    ("ProfileHeight", "App::PropertyFloat", 20.0, "Fixed height of the line on the profile, m"),
    ("HeadStyle", "App::PropertyEnumeration", "Arrow",
     "Symbol at both ends of the line: Arrow (looking ahead), Circle, None"),
    ("HeadSize", "App::PropertyFloat", 9.0, "Head symbol size in pixels"),
    ("ShowLabel", "App::PropertyBool", True, "Write the label next to the section"),
    ("LabelFormat", "App::PropertyString", "{name}  PK {pk}+{rest:05.2f}",
     "Label. Fields: {name} {pk} {rest} {s} (absolute station)"),
    ("LabelFontSize", "App::PropertyFloat", 9.0, "Label font size, points"),
    ("LabelBold", "App::PropertyBool", False, "Bold label"),
]

STYLE_PROP_NAMES = tuple(p[0] for p in STYLE_PROPS)
DEFAULTS = dict((p[0], p[2]) for p in STYLE_PROPS)
_ENUMS = {"LineStyle": LINE_STYLES, "PlanExtent": EXTENTS,
          "ProfileExtent": EXTENTS, "HeadStyle": HEAD_STYLES}


def ensure_style_properties(obj):
    """Add every missing style property (idempotent; upgrades old documents)."""
    existing = set(obj.PropertiesList)
    added = False
    for name, ptype, default, tip in STYLE_PROPS:
        if name in existing:
            continue
        obj.addProperty(ptype, name, STYLE_GROUP, tip)
        if name in _ENUMS:
            setattr(obj, name, _ENUMS[name])
        setattr(obj, name, default)
        added = True
    return added


def read_style(obj):
    """The style of `obj` as a plain dict (defaults for anything missing);
    never raises."""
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
    for name, allowed in _ENUMS.items():
        if style[name] not in allowed:
            style[name] = DEFAULTS[name]
    for name in ("LineWidth", "PlanLength", "ProfileHeight", "HeadSize", "LabelFontSize"):
        try:
            style[name] = max(0.0, float(style[name]))
        except Exception:
            style[name] = DEFAULTS[name]
    return style


def plan_extent(style, width_left, width_right):
    """(left, right): how far the plan line reaches to each side."""
    if style["PlanExtent"] == "Fixed":
        h = max(style["PlanLength"], 0.0) / 2.0
        return h, h
    return max(width_left, 0.0), max(width_right, 0.0)


def profile_extent(style, z_min, z_max, z_axis=None):
    """(z_bottom, z_top) of the vertical line on the profile."""
    if style["ProfileExtent"] == "Fixed":
        c = (z_min + z_max) / 2.0 if z_axis is None else z_axis
        h = max(style["ProfileHeight"], 0.0) / 2.0
        return c - h, c + h
    return z_min, z_max


def label_text(style, name, absolute_station):
    """The label of a section; a broken template falls back to the default."""
    from InfraAlignment.AlignmentStyle import format_station
    text = format_station(style["LabelFormat"], absolute_station, name=name)
    return text
