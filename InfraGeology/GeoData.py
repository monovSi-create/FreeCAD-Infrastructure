# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraGeology/GeoData.py
#
# Pure data model of the geology (no FreeCAD, no Qt; tested by smoke_geology.py).
#
# The ground is a STACK of soil layers (top to bottom, one global order) cut by
# HORIZONS: horizon k is the top of layer k, horizon n (n = number of layers) is
# the flat base of the model. Every borehole reports where it meets the horizons;
# a layer that a borehole does not meet has thickness 0 there (pinch-out / lens).
#
#   data = {
#     "layers":    [{"name", "color": [r, g, b], "description", "props": {...}}],
#     "boreholes": [{"id", "name", "x", "y", "z", "depth", "gwl",
#                    "intervals": [{"layer", "from", "to"}], "attrs": {}}],
#     "control":   {"0": [{"id", "x", "y", "z"}], ..., "gwl": [...], "next_id": 1},
#   }
# Depths are measured down from the collar (z of the borehole), elevations are z.

import copy
import json
import math

TOL = 1e-6
MERGE_DIST = 0.05          # a manual point this close to another one is dropped

SOIL_PROPS = [
    # key, label, default
    ("gamma", "Unit weight, kN/m3", 18.0),
    ("gamma_sat", "Saturated unit weight, kN/m3", 20.0),
    ("c", "Cohesion c', kPa", 0.0),
    ("phi", "Friction angle, deg", 30.0),
    ("psi", "Dilatancy, deg", 0.0),
    ("E", "Young modulus E, kPa", 30000.0),
    ("nu", "Poisson ratio", 0.3),
    ("k", "Permeability, m/day", 1.0),
]

PALETTE = [
    [0.80, 0.70, 0.45], [0.55, 0.75, 0.45], [0.75, 0.55, 0.40],
    [0.60, 0.60, 0.75], [0.85, 0.80, 0.55], [0.55, 0.45, 0.35],
    [0.65, 0.80, 0.80], [0.75, 0.50, 0.55],
]


def new_data():
    return {"layers": [], "boreholes": [],
            "control": {"next_id": 1}, "version": 1}


def default_props():
    return dict((k, d) for k, _l, d in SOIL_PROPS)


# ----------------------------------------------------------------------------
#  json
# ----------------------------------------------------------------------------

def to_json(data):
    return json.dumps(data, separators=(",", ":"))


def from_json(text):
    """Parse a stored model; a broken or empty text gives an empty model."""
    try:
        data = json.loads(text) if text else None
    except Exception:
        data = None
    if not isinstance(data, dict):
        data = new_data()
    data.setdefault("layers", [])
    data.setdefault("boreholes", [])
    ctl = data.setdefault("control", {})
    ctl.setdefault("next_id", 1)
    for lay in data["layers"]:
        lay.setdefault("color", [0.7, 0.7, 0.7])
        lay.setdefault("description", "")
        lay.setdefault("soil", lay["name"])
        props = default_props()
        props.update(lay.get("props") or {})
        lay["props"] = props
    for bh in data["boreholes"]:
        bh.setdefault("intervals", [])
        bh.setdefault("gwl", None)
        bh.setdefault("attrs", {})
        bh.setdefault("depth", None)
    return data


def clone(data):
    return copy.deepcopy(data)


# ----------------------------------------------------------------------------
#  layers
# ----------------------------------------------------------------------------

def layer_names(data):
    return [l["name"] for l in data["layers"]]


def layer_index(data, name):
    for i, l in enumerate(data["layers"]):
        if l["name"] == name:
            return i
    return -1


def unique_name(existing, base):
    if base not in existing:
        return base
    i = 2
    while "%s %d" % (base, i) in existing:
        i += 1
    return "%s %d" % (base, i)


def add_layer(data, name=None, color=None, position=None, props=None):
    """Insert a soil layer (default: at the bottom). Horizons shift: control
    points of the horizons below the new layer move one index down."""
    names = layer_names(data)
    name = unique_name(names, name or "Layer")
    n = len(data["layers"])
    pos = n if position is None else max(0, min(n, int(position)))
    lay = {"name": name, "soil": name,
           "color": list(color) if color else list(PALETTE[n % len(PALETTE)]),
           "description": "", "props": default_props()}
    if props:
        lay["props"].update(props)
    data["layers"].insert(pos, lay)
    _shift_control(data, pos, +1)
    return lay


def add_repeat(data, name, position=None):
    """A second (third ...) occurrence of the same soil in the stack: a new
    stratum 'Name (2)' with the colour, parameters and `soil` of `name`,
    placed right below the stratum `name` unless `position` is given. Logs
    use the stratum names, quantities are summed by `soil`."""
    i = layer_index(data, name)
    if i < 0:
        return None
    src = data["layers"][i]
    soil = src.get("soil", src["name"])
    names = layer_names(data)
    k = 2
    while "%s (%d)" % (soil, k) in names:
        k += 1
    lay = add_layer(data, "%s (%d)" % (soil, k), color=src["color"],
                    position=i + 1 if position is None else position,
                    props=src["props"])
    lay["soil"] = soil
    lay["description"] = src.get("description", "")
    return lay


def strata_of_soil(data, soil):
    return [l["name"] for l in data["layers"] if l.get("soil", l["name"]) == soil]


def soil_names(data):
    out = []
    for l in data["layers"]:
        s = l.get("soil", l["name"])
        if s not in out:
            out.append(s)
    return out


def remove_layer(data, name):
    """Delete a layer with its intervals. The horizon at the top of the layer
    disappears (its manual points are dropped, the ones below shift up)."""
    i = layer_index(data, name)
    if i < 0:
        return False
    data["layers"].pop(i)
    for bh in data["boreholes"]:
        bh["intervals"] = [iv for iv in bh["intervals"] if iv["layer"] != name]
    ctl = data["control"]
    ctl.pop(str(i), None)
    _shift_control(data, i + 1, -1)
    return True


def rename_layer(data, old, new):
    if old == new or layer_index(data, old) < 0:
        return False
    if layer_index(data, new) >= 0:
        return False
    lay = data["layers"][layer_index(data, old)]
    if lay.get("soil", old) == old:                 # the soil follows its first stratum
        for other in data["layers"]:
            if other.get("soil") == old:
                other["soil"] = new
    lay["name"] = new
    for bh in data["boreholes"]:
        for iv in bh["intervals"]:
            if iv["layer"] == old:
                iv["layer"] = new
    return True


def move_layer(data, name, new_pos):
    """Change the order of the layers. Manual points stay with their numbers
    (they are elevations, the user is expected to reorder before editing)."""
    i = layer_index(data, name)
    if i < 0:
        return False
    lay = data["layers"].pop(i)
    data["layers"].insert(max(0, min(len(data["layers"]), int(new_pos))), lay)
    return True


def _shift_control(data, from_index, delta):
    ctl = data["control"]
    moved = {}
    for key in list(ctl.keys()):
        if key in ("next_id", "gwl"):
            continue
        try:
            k = int(key)
        except ValueError:
            continue
        if k >= from_index:
            moved[k + delta] = ctl.pop(key)
    for k, v in moved.items():
        ctl[str(k)] = v


# ----------------------------------------------------------------------------
#  boreholes
# ----------------------------------------------------------------------------

def find_borehole(data, bid):
    for bh in data["boreholes"]:
        if bh["id"] == bid or bh["name"] == bid:
            return bh
    return None


def add_borehole(data, name, x, y, z, depth=None, gwl=None, intervals=None,
                 attrs=None):
    names = [b["name"] for b in data["boreholes"]]
    name = unique_name(names, name or "BH")
    ids = set(b["id"] for b in data["boreholes"])
    n = len(ids) + 1
    while "B%d" % n in ids:
        n += 1
    bh = {"id": "B%d" % n, "name": name, "x": float(x), "y": float(y),
          "z": float(z), "depth": None if depth is None else float(depth),
          "gwl": None if gwl is None else float(gwl),
          "intervals": [], "attrs": dict(attrs or {})}
    data["boreholes"].append(bh)
    if intervals:
        set_intervals(data, bh, intervals)
    return bh


def remove_borehole(data, bid):
    bh = find_borehole(data, bid)
    if bh is None:
        return False
    data["boreholes"].remove(bh)
    return True


def set_intervals(data, bh, intervals):
    """intervals: iterable of (layer name, from depth, to depth). Layers that
    do not exist yet are added at the bottom in the order of appearance. A soil
    that comes AGAIN deeper in the same log (sand - clay - sand) is put on its
    next stratum: 'Sand (2)' is made right below the clay when it is missing."""
    rows = sorted(((str(l), float(d0), float(d1)) for l, d0, d1 in intervals),
                  key=lambda r: (r[1], r[2]))
    out = []
    k = 0                                  # first stratum the next interval may use
    last = None                            # stratum index of the previous interval
    for layer, d0, d1 in rows:
        i = layer_index(data, layer)
        if i < 0:
            # a soil name: use its first stratum that is not above k
            cand = [j for j, l in enumerate(data["layers"])
                    if l.get("soil", l["name"]) == layer]
            i = -1
        else:
            soil = data["layers"][i].get("soil", layer)
            cand = [j for j, l in enumerate(data["layers"]) if l.get("soil", l["name"]) == soil]
        if i < 0 and not cand:
            add_layer(data, layer)
            i = layer_index(data, layer)
        else:
            ok = [j for j in cand if j >= k]
            if ok:
                i = ok[0] if i < 0 or i < k else i
            else:
                base = data["layers"][cand[-1]]["name"]
                rep = add_repeat(data, base, position=(last + 1) if last is not None else None)
                i = layer_index(data, rep["name"])
        name = data["layers"][i]["name"]
        out.append({"layer": name, "from": d0, "to": d1})
        k = i + 1
        last = i
    bh["intervals"] = out
    if bh.get("depth") is None and out:
        bh["depth"] = max(iv["to"] for iv in out)
    return out


def borehole_depth(bh):
    d = bh.get("depth")
    if d is not None:
        return float(d)
    if bh["intervals"]:
        return max(iv["to"] for iv in bh["intervals"])
    return 0.0


def borehole_contacts(data, bh):
    """Where does the borehole meet the horizons?  -> ({k: elevation}, problems).

    Horizon 0 is the ground at the collar. Layers a borehole skips (interval of
    a deeper layer follows without a gap) have thickness 0, so their horizons
    get the same elevation. The bottom of the LAST interval is only the end of
    the hole, not a contact, so the horizons below it stay unknown."""
    order = dict((l["name"], i) for i, l in enumerate(data["layers"]))
    z = float(bh["z"])
    known = {0: z}
    problems = []
    d = 0.0
    k = 0
    for iv in sorted(bh["intervals"], key=lambda v: (v["from"], v["to"])):
        li = order.get(iv["layer"])
        if li is None:
            problems.append("%s: unknown layer '%s'" % (bh["name"], iv["layer"]))
            continue
        if iv["to"] <= iv["from"] + TOL:
            problems.append("%s: empty interval of '%s'" % (bh["name"], iv["layer"]))
            continue
        if li < k:
            problems.append("%s: '%s' is out of the layer order" % (bh["name"], iv["layer"]))
            continue
        if iv["from"] < d - TOL:
            problems.append("%s: intervals overlap at depth %.2f" % (bh["name"], iv["from"]))
            continue
        if iv["from"] > d + TOL:
            problems.append("%s: gap %.2f..%.2f between intervals" % (bh["name"], d, iv["from"]))
            break
        for j in range(k, li + 1):
            known[j] = z - d
        d = iv["to"]
        k = li + 1
    return known, problems


def validate(data):
    """List of problems (strings); an empty list = the model can be built."""
    out = []
    if not data["layers"]:
        out.append("No soil layers are defined")
    names = [l["name"] for l in data["layers"]]
    if len(set(names)) != len(names):
        out.append("Layer names must be unique")
    seen = set()
    for bh in data["boreholes"]:
        if bh["name"] in seen:
            out.append("Borehole name '%s' is used twice" % bh["name"])
        seen.add(bh["name"])
        _k, probs = borehole_contacts(data, bh)
        out.extend(probs)
        d = borehole_depth(bh)
        if bh["intervals"] and d + TOL < max(iv["to"] for iv in bh["intervals"]):
            out.append("%s: depth is smaller than the last interval" % bh["name"])
        if bh.get("gwl") is not None and bh["gwl"] < 0:
            out.append("%s: water level above the collar is given as a negative depth" % bh["name"])
    if len(data["boreholes"]) < 1:
        out.append("No boreholes are defined")
    xy = [(b["x"], b["y"]) for b in data["boreholes"]]
    for i in range(len(xy)):
        for j in range(i + 1, len(xy)):
            if math.hypot(xy[i][0] - xy[j][0], xy[i][1] - xy[j][1]) < MERGE_DIST:
                out.append("Boreholes '%s' and '%s' are at the same place"
                           % (data["boreholes"][i]["name"], data["boreholes"][j]["name"]))
    return out


# ----------------------------------------------------------------------------
#  points that define the surfaces
# ----------------------------------------------------------------------------

def control_list(data, key):
    return data["control"].setdefault(str(key), [])


def horizon_points(data, k):
    """[(x, y, z, source)] that fix horizon k; source = borehole name or
    'control:<id>'. Manual points within MERGE_DIST of an earlier point are
    left out (the measured borehole value wins)."""
    pts = []
    for bh in data["boreholes"]:
        known, _ = borehole_contacts(data, bh)
        if k in known:
            pts.append((float(bh["x"]), float(bh["y"]), known[k], bh["name"]))
    for c in data["control"].get(str(k), []):
        if not _near(pts, c["x"], c["y"]):
            pts.append((float(c["x"]), float(c["y"]), float(c["z"]),
                        "control:%s" % c["id"]))
    return pts


def gwl_points(data):
    pts = []
    for bh in data["boreholes"]:
        if bh.get("gwl") is not None:
            pts.append((float(bh["x"]), float(bh["y"]),
                        float(bh["z"]) - float(bh["gwl"]), bh["name"]))
    for c in data["control"].get("gwl", []):
        if not _near(pts, c["x"], c["y"]):
            pts.append((float(c["x"]), float(c["y"]), float(c["z"]),
                        "control:%s" % c["id"]))
    return pts


def _near(pts, x, y):
    for p in pts:
        if math.hypot(p[0] - x, p[1] - y) < MERGE_DIST:
            return True
    return False


def extent(data, margin=None):
    """(xmin, xmax, ymin, ymax) around boreholes and manual points."""
    xs, ys = [], []
    for bh in data["boreholes"]:
        xs.append(bh["x"])
        ys.append(bh["y"])
    for key, lst in data["control"].items():
        if key == "next_id":
            continue
        for c in lst:
            xs.append(c["x"])
            ys.append(c["y"])
    if not xs:
        return (0.0, 100.0, 0.0, 100.0)
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    if margin is None:
        margin = max(5.0, 0.15 * max(x1 - x0, y1 - y0))
    return (x0 - margin, x1 + margin, y0 - margin, y1 + margin)


# ----------------------------------------------------------------------------
#  manual (control) points
# ----------------------------------------------------------------------------

def add_control_point(data, k, x, y, z):
    ctl = data["control"]
    cid = ctl["next_id"]
    ctl["next_id"] = cid + 1
    pt = {"id": cid, "x": float(x), "y": float(y), "z": float(z)}
    control_list(data, k).append(pt)
    return pt


def find_control_point(data, k, cid):
    for c in data["control"].get(str(k), []):
        if c["id"] == cid:
            return c
    return None


def move_control_point(data, k, cid, x=None, y=None, z=None):
    c = find_control_point(data, k, cid)
    if c is None:
        return False
    if x is not None:
        c["x"] = float(x)
    if y is not None:
        c["y"] = float(y)
    if z is not None:
        c["z"] = float(z)
    return True


def remove_control_point(data, k, cid):
    lst = data["control"].get(str(k), [])
    for c in lst:
        if c["id"] == cid:
            lst.remove(c)
            return True
    return False


# ----------------------------------------------------------------------------
#  CSV import (the usual geologist's table)
# ----------------------------------------------------------------------------

_ALIASES = {
    "borehole": "name", "bh": "name", "name": "name", "id": "name", "hole": "name",
    "x": "x", "east": "x", "easting": "x", "y": "y", "north": "y", "northing": "y",
    "z": "z", "elevation": "z", "collar": "z", "level": "z",
    "layer": "layer", "soil": "layer", "material": "layer", "stratum": "layer",
    "from": "from", "top": "from", "to": "to", "bottom": "to",
    "depth": "depth", "gwl": "gwl", "water": "gwl",
}


def import_csv(text, data, merge=True):
    """Read boreholes from CSV text, one ROW PER INTERVAL:
        borehole;x;y;z;layer;from;to[;depth][;gwl]
    (separator , ; or tab, header row required, decimal mark . or ,). The
    collar columns are read from the first row of every borehole. Returns
    (number of boreholes, problems)."""
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if not lines:
        return 0, ["The file is empty"]
    sep = max((";", "\t", ","), key=lambda s: lines[0].count(s))
    head = [_ALIASES.get(h.strip().lower().strip('"'), None)
            for h in lines[0].split(sep)]
    for need in ("name", "layer", "from", "to"):
        if need not in head:
            return 0, ["Column '%s' is missing in the header" % need]
    groups = {}
    order = []
    problems = []
    for n, ln in enumerate(lines[1:], 2):
        cells = [c.strip().strip('"') for c in ln.split(sep)]
        row = {}
        for h, c in zip(head, cells):
            if h is not None and c != "":
                row[h] = c
        try:
            name = row["name"]
            iv = (row["layer"], _num(row["from"]), _num(row["to"]))
        except Exception:
            problems.append("Line %d is skipped (%s)" % (n, ln[:40]))
            continue
        if name not in groups:
            groups[name] = {"row": row, "iv": []}
            order.append(name)
        groups[name]["iv"].append(iv)
    count = 0
    for name in order:
        row = groups[name]["row"]
        try:
            x, y = _num(row["x"]), _num(row["y"])
            z = _num(row.get("z", "0"))
        except Exception:
            problems.append("Borehole %s: no coordinates" % name)
            continue
        depth = _num(row["depth"]) if "depth" in row else None
        gwl = _num(row["gwl"]) if "gwl" in row else None
        old = find_borehole(data, name) if merge else None
        if old is not None:
            old.update({"x": x, "y": y, "z": z})
            if depth is not None:
                old["depth"] = depth
            if gwl is not None:
                old["gwl"] = gwl
            old["intervals"] = []
            set_intervals(data, old, groups[name]["iv"])
        else:
            add_borehole(data, name, x, y, z, depth, gwl, groups[name]["iv"])
        count += 1
    return count, problems


def _num(text):
    return float(str(text).replace(",", ".").replace(" ", ""))


def export_csv(data):
    rows = ["borehole;x;y;z;layer;from;to;depth;gwl"]
    for bh in data["boreholes"]:
        for iv in bh["intervals"]:
            rows.append(";".join([
                bh["name"], "%.3f" % bh["x"], "%.3f" % bh["y"], "%.3f" % bh["z"],
                iv["layer"], "%.3f" % iv["from"], "%.3f" % iv["to"],
                "" if bh.get("depth") is None else "%.3f" % bh["depth"],
                "" if bh.get("gwl") is None else "%.3f" % bh["gwl"]]))
    return "\n".join(rows)
