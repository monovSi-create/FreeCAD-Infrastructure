# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraUnits.py
#
# The unit system of the document, as far as the workbench is concerned.
#
# Model values (points, stations, radii, elevations ...) are stored as plain
# numbers that mean METRES - that has always been the convention of this
# workbench. What changes with the document's unit system (Edit > Preferences
# > General > Units, or the document's own UnitSystem property in FreeCAD 1.0)
# is how they are SHOWN and typed:
#
#   metric   - metres, stations in 100 m ("PK 1+00" = 100 m)
#   imperial - feet,   stations in 100 ft ("1+00" = 100 ft)
#
# All views, tables and read-outs go through the helpers here instead of
# printing a metre value with an " m". The helpers never raise; with no
# document or an unknown system they fall back to metric.
#
# Pure Python apart from the optional FreeCAD lookup (so it is testable
# anywhere: `system()` takes an explicit name for tests).

M_TO_FT = 3.280839895013123
FT_TO_M = 1.0 / M_TO_FT

METRIC = "metric"
IMPERIAL = "imperial"

# document UnitSystem strings (FreeCAD 1.0) that mean imperial
_IMPERIAL_WORDS = ("imperial", "us customary", "building us")

# user-preference schema numbers (App.Units.getSchema) that mean imperial
_IMPERIAL_SCHEMAS = (2, 3, 6, 9)

# per-session override (tests, or a future workbench preference)
_forced = None


def force_system(name):
    """Override the lookup (None = follow the document again)."""
    global _forced
    _forced = name if name in (METRIC, IMPERIAL) else None


def system(doc=None):
    """'metric' or 'imperial' for `doc` (default: the active document)."""
    if _forced is not None:
        return _forced
    try:
        import FreeCAD as App
        doc = doc or App.ActiveDocument
        if doc is not None and "UnitSystem" in doc.PropertiesList:
            text = str(doc.UnitSystem).encode("ascii", "ignore").decode("ascii").lower()
            if any(w in text for w in _IMPERIAL_WORDS):
                return IMPERIAL
            return METRIC
        schema = App.ParamGet("User parameter:BaseApp/Preferences/Units").GetInt("UserSchema", 0)
        return IMPERIAL if schema in _IMPERIAL_SCHEMAS else METRIC
    except Exception:
        return METRIC


def is_imperial(doc=None):
    return system(doc) == IMPERIAL


def length_factor(doc=None):
    """Display value = model value (metres) * factor."""
    return M_TO_FT if is_imperial(doc) else 1.0


def length_unit(doc=None):
    return "ft" if is_imperial(doc) else "m"


def to_display(value_m, doc=None):
    return value_m * length_factor(doc)


def from_display(value, doc=None):
    return value / length_factor(doc)


def fmt_length(value_m, nd=3, doc=None, suffix=False):
    """A model length (metres) as text in the document's unit."""
    if value_m is None:
        return ""
    text = "%.*f" % (nd, value_m * length_factor(doc))
    return text + (" " + length_unit(doc) if suffix else "")


# DIMENSIONS of sections and constructions (offsets, widths, thicknesses,
# blocks, template and sketch values) are shown in MILLIMETRES in a metric
# document, as on drawings; stations, elevations, coordinates and the radii /
# curve lengths of alignments stay in metres (the helpers above).

def dim_factor(doc=None):
    """Display value of a dimension = model value (metres) * factor."""
    return M_TO_FT if is_imperial(doc) else 1000.0


def dim_unit(doc=None):
    return "ft" if is_imperial(doc) else "mm"


def to_dim(value_m, doc=None):
    return value_m * dim_factor(doc)


def from_dim(value, doc=None):
    return value / dim_factor(doc)


def dim_decimals(doc=None):
    return 3 if is_imperial(doc) else 1


def fmt_dim(value_m, doc=None, suffix=False):
    """A dimension (metres) as short text: mm without trailing zeros."""
    if value_m is None:
        return ""
    v = round(value_m * dim_factor(doc), dim_decimals(doc))
    text = "%.*f" % (dim_decimals(doc), v if v else 0.0)
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text + (" " + dim_unit(doc) if suffix else "")


def station_unit(doc=None):
    """Length of one 'PK' in model metres: 100 m or 100 ft."""
    return 100.0 * (FT_TO_M if is_imperial(doc) else 1.0)


def area_factor(doc=None):
    f = length_factor(doc)
    return f * f


def slope_text(grade, doc=None):
    """Grade (dimensionless) as per mille - the same in both systems."""
    return "%+.1f" % (grade * 1000.0)


def nice_steps(doc=None):
    """Grid steps (in DISPLAY units) to pick from, ascending."""
    base = [0.1, 0.2, 0.5, 1.0, 2.0, 5.0, 10.0, 20.0, 50.0, 100.0, 200.0,
            500.0, 1000.0, 2000.0, 5000.0, 10000.0, 20000.0, 50000.0]
    return [0.01, 0.02, 0.05] + base + [100000.0, 200000.0, 500000.0]


def pick_step(span_display, max_lines=12, doc=None):
    """The smallest nice step (display units) that gives at most `max_lines`
    lines over `span_display`."""
    span = max(abs(span_display), 1e-9)
    for step in nice_steps(doc):
        if span / step <= max_lines:
            return step
    return nice_steps(doc)[-1]
