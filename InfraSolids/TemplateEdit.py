# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraSolids/TemplateEdit.py
#
# Pure operations on a SECTION TEMPLATE (the assembly JSON of Assembly.py)
# used by the template designer window. No FreeCAD document, no Qt (tested
# by tests/smoke_template.py).
#
# Every operation takes an assembly dict and returns a NEW one (the input is
# never changed), so the designer keeps an undo history of plain snapshots.
#
# Rules are addressed by PATHS: the list of keys from the assembly root to
# the rule, e.g. ["steps", 2] or ["steps", 4, "then", 0]. A path ending in a
# branch key ("steps", "then", "else") addresses a LIST of rules.
#
# Besides "params" and "steps" a template may hold "cases": the situations of
# the behaviour check, [{"label", "context": {s, grade, z}, "overrides"}].
# Assembly.evaluate ignores the key.

import copy
import math
import re

from InfraSolids import Assembly as AS

# situation values every expression can read (see SolidFeatures._frame_context)
CONTEXT_VARS = (
    ("s", "station of the section (absolute, m)", 0.0),
    ("grade", "longitudinal grade of the profile (dz / ds, 0.02 = 2 %)", 0.0),
    ("z", "elevation of the profile point (m)", 0.0),
)
CONTEXT_NAMES = tuple(c[0] for c in CONTEXT_VARS)
RESERVED = set(CONTEXT_NAMES) | set(AS._FUNCS) | {"and", "or", "not", "if", "else", "True", "False"}
BRANCH_KEYS = ("steps", "then", "else")
_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class EditError(Exception):
    pass


# -------------------------------------------------------------------------
#  Basics
# -------------------------------------------------------------------------

def new_template():
    return {"params": {}, "steps": []}


def clone(asm):
    return copy.deepcopy(asm or {})


def normalized(asm):
    """A template with the keys the designer expects (never raises)."""
    a = clone(asm) if isinstance(asm, dict) else {}
    if not isinstance(a.get("params"), dict):
        a["params"] = {}
    if not isinstance(a.get("steps"), list):
        a["steps"] = []
    return a


def is_number(x):
    if isinstance(x, bool):
        return False
    if isinstance(x, (int, float)):
        return True
    if isinstance(x, str):
        try:
            float(x.strip())
            return True
        except ValueError:
            return False
    return False


def num(v):
    """Round a coordinate for storage (0.1 mm)."""
    v = round(float(v), 4)
    return 0.0 if v == 0 else v


def get(asm, path):
    node = asm
    for key in path:
        node = node[key]
    return node


def container(asm, path):
    """(list holding the rule, index) for the path of a rule."""
    if not path or isinstance(path[-1], str):
        raise EditError("not the path of a rule")
    return get(asm, path[:-1]), path[-1]


def walk(asm):
    """Every rule, depth first: [(path, step)]."""
    out = []

    def rec(lst, base):
        for i, st in enumerate(lst or []):
            p = base + [i]
            out.append((p, st))
            if isinstance(st, dict):
                if "repeat" in st:
                    rec(st.get("steps", []), p + ["steps"])
                elif "if" in st:
                    rec(st.get("then", []), p + ["then"])
                    rec(st.get("else", []), p + ["else"])
    rec((asm or {}).get("steps", []), ["steps"])
    return out


def rule_kind(step):
    for k in ("point", "shape", "repeat", "if"):
        if isinstance(step, dict) and k in step:
            return k
    return "?"


def in_loop(path):
    """True when the path lies inside a repeat (its names carry fields)."""
    for i, key in enumerate(path):
        if key == "steps" and i > 0:
            return True
    return False


def point_names(asm):
    """Raw names of the point rules (templates such as 'R{i}' included)."""
    return [st["point"] for _p, st in walk(asm) if rule_kind(st) == "point"]


def shape_names(asm):
    return [st["shape"] for _p, st in walk(asm) if rule_kind(st) == "shape"]


def unique_name(taken, base="P"):
    taken = set(taken)
    k = 1
    while "%s%d" % (base, k) in taken:
        k += 1
    return "%s%d" % (base, k)


# -------------------------------------------------------------------------
#  Adding, deleting, moving rules
# -------------------------------------------------------------------------

def insertion_point(asm, where):
    """(path of the list, index) where a new rule goes for a selection
    `where`: None = end of the top level; a repeat = end of its body; an if =
    end of its 'then'; a list path = end of that list; another rule = right
    after it."""
    if not where:
        return ["steps"], len(asm.get("steps", []))
    if isinstance(where[-1], str):
        lst = get(asm, where)
        return list(where), len(lst)
    st = get(asm, where)
    kind = rule_kind(st)
    if kind == "repeat":
        st.setdefault("steps", [])
        return list(where) + ["steps"], len(st["steps"])
    if kind == "if":
        st.setdefault("then", [])
        return list(where) + ["then"], len(st["then"])
    return list(where[:-1]), where[-1] + 1


def add_rule(asm, step, where=None):
    """Insert a rule; returns (new assembly, path of the new rule)."""
    a = normalized(asm)
    lst_path, idx = insertion_point(a, where)
    get(a, lst_path).insert(idx, copy.deepcopy(step))
    return a, lst_path + [idx]


def point_step(name, n, dz, anchor=None, anchor_pos=None):
    """A point rule at (n, dz): hanging on `anchor` (offsets dn / dz from
    it) when given, else absolute."""
    if anchor is not None and anchor_pos is not None:
        return {"point": name, "from": anchor,
                "dn": num(n - anchor_pos[0]), "dz": num(dz - anchor_pos[1])}
    return {"point": name, "at": [num(n), num(dz)]}


def delete_rule(asm, path):
    a = normalized(asm)
    lst, idx = container(a, path)
    del lst[idx]
    return a


def dependents(asm, name):
    """Rules that use the point `name` (raw names): [(path, step)]."""
    out = []
    for p, st in walk(asm):
        k = rule_kind(st)
        if k == "point" and st.get("from") == name:
            out.append((p, st))
        elif k == "shape" and name in (st.get("points") or []):
            out.append((p, st))
    return out


def move_rule(asm, path, delta):
    """Move a rule up (-1) / down (+1) inside its list; returns
    (assembly, new path); at an end nothing moves."""
    a = normalized(asm)
    lst, idx = container(a, path)
    j = idx + delta
    if j < 0 or j >= len(lst):
        return a, list(path)
    lst[idx], lst[j] = lst[j], lst[idx]
    return a, list(path[:-1]) + [j]


def wrap(asm, path, kind, expr):
    """Put a rule into a new loop ('repeat', expr = count) or condition
    ('if', expr = test). Returns (assembly, path of the container)."""
    a = normalized(asm)
    lst, idx = container(a, path)
    st = lst[idx]
    if kind == "repeat":
        lst[idx] = {"repeat": expr, "var": "i", "steps": [st]}
    elif kind == "if":
        lst[idx] = {"if": expr, "then": [st], "else": []}
    else:
        raise EditError("unknown container '%s'" % kind)
    return a, list(path)


def unwrap(asm, path):
    """Replace a loop / condition by its rules (the 'then' branch of a
    condition; its 'else' rules are dropped)."""
    a = normalized(asm)
    lst, idx = container(a, path)
    st = lst[idx]
    kind = rule_kind(st)
    if kind == "repeat":
        body = st.get("steps", [])
    elif kind == "if":
        body = st.get("then", [])
    else:
        raise EditError("not a loop or a condition")
    lst[idx:idx + 1] = body
    return a


def set_rule(asm, path, step):
    a = normalized(asm)
    lst, idx = container(a, path)
    lst[idx] = copy.deepcopy(step)
    return a


# -------------------------------------------------------------------------
#  Points
# -------------------------------------------------------------------------

def move_point(asm, result, name, n, dz):
    """Put the point `name` (as evaluated in `result`) at (n, dz) by changing
    the NUMBERS of its rule. Fields that are expressions are dependencies and
    stay as they are; they are returned in `locked`.
    Returns (assembly, locked field names)."""
    src = (result.get("sources") or {}).get(name)
    if src is None:
        raise EditError("point %s is not built" % name)
    if src.get("loop"):
        raise EditError("point %s is made by a loop: change its rule" % name)
    a = normalized(asm)
    step = get(a, src["path"])
    env = result.get("env") or {}
    locked = []
    if "at" in step:
        at = list(step["at"])
        for i, (field, val) in enumerate((("n", n), ("dz", dz))):
            if is_number(at[i]):
                at[i] = num(val)
            else:
                locked.append(field)
        step["at"] = at
        return a, locked
    ref = (result.get("links") or {}).get(name)
    n0, dz0 = result["points"][ref] if ref is not None else (0.0, 0.0)
    if "dn" not in step or is_number(step["dn"]):
        dn = n - n0
        step["dn"] = num(dn)
    else:
        locked.append("dn")
        dn = AS.eval_expr(step["dn"], env)
    slope = AS.eval_expr(step["slope"], env) if "slope" in step else 0.0
    if "dz" not in step or is_number(step["dz"]):
        step["dz"] = num(dz - dz0 - slope * dn)
    else:
        locked.append("dz")
    for key in ("dn", "dz"):
        if key in step and is_number(step[key]) and float(step[key]) == 0.0:
            del step[key]
    return a, locked


def rename_point(asm, path, new):
    """Rename the point rule at `path`; rules that refer to the old raw name
    follow."""
    new = str(new).strip()
    if not new:
        raise EditError("a point needs a name")
    a = normalized(asm)
    step = get(a, path)
    old = step["point"]
    if new == old:
        return a
    if new in point_names(a):
        raise EditError("there is already a point %s" % new)
    step["point"] = new
    for _p, st in walk(a):
        k = rule_kind(st)
        if k == "point" and st.get("from") == old:
            st["from"] = new
        elif k == "shape":
            st["points"] = [new if q == old else q for q in st.get("points", [])]
    return a


# -------------------------------------------------------------------------
#  Parameters
# -------------------------------------------------------------------------

def param_spec(asm, name):
    """{"value", "min", "max", "desc"} of a parameter."""
    v = (asm.get("params") or {}).get(name)
    if isinstance(v, dict):
        out = {"value": v.get("value", 0.0), "min": v.get("min"),
               "max": v.get("max"), "desc": v.get("desc", "")}
        if v.get("unit"):               # "mm" / "number" (what the designer shows)
            out["unit"] = v["unit"]
        return out
    return {"value": v, "min": None, "max": None, "desc": ""}


def _store_spec(spec):
    if spec.get("min") is None and spec.get("max") is None and not spec.get("desc") \
            and not spec.get("unit"):
        return spec["value"]
    out = {"value": spec["value"]}
    for k in ("min", "max"):
        if spec.get(k) is not None:
            out[k] = spec[k]
    if spec.get("desc"):
        out["desc"] = spec["desc"]
    if spec.get("unit"):
        out["unit"] = spec["unit"]
    return out


def check_param_name(asm, name, old=None):
    if not _IDENT.match(name or ""):
        raise EditError("'%s' is not a valid name (letters, digits, _)" % name)
    if name in RESERVED:
        raise EditError("'%s' is reserved" % name)
    if name != old and name in (asm.get("params") or {}):
        raise EditError("there is already a parameter %s" % name)


def set_param(asm, name, value=None, vmin=None, vmax=None, desc=None, keep=True):
    """Create / change a parameter. With keep=True the fields given as None
    keep their old values; numbers are stored as numbers."""
    a = normalized(asm)
    if name not in a["params"]:
        check_param_name(a, name)
        spec = {"value": 0.0, "min": None, "max": None, "desc": ""}
    else:
        spec = param_spec(a, name)
    if value is not None or not keep:
        spec["value"] = float(value) if is_number(value) else (value if value is not None else 0.0)
    if vmin is not None or not keep:
        spec["min"] = float(vmin) if is_number(vmin) else None
    if vmax is not None or not keep:
        spec["max"] = float(vmax) if is_number(vmax) else None
    if desc is not None or not keep:
        spec["desc"] = desc or ""
    if spec["min"] is not None and spec["max"] is not None and spec["min"] > spec["max"]:
        raise EditError("minimum of %s is above its maximum" % name)
    a["params"][name] = _store_spec(spec)
    return a


def set_param_unit(asm, name, is_length, factor=1.0, used=True):
    """Say what a parameter is: a length (shown in mm) or a plain number. An
    UNUSED parameter keeps the number on screen (a count typed as 2 before it
    was marked stays 2); a used one keeps its stored value."""
    a = normalized(asm)
    spec = param_spec(a, name)
    was = spec.get("unit")
    spec["unit"] = "mm" if is_length else "number"
    if not used and was is not None and was != spec["unit"]:
        k = 1.0 / factor if is_length else factor
        for key in ("value", "min", "max"):
            if isinstance(spec[key], (int, float)) and not isinstance(spec[key], bool):
                spec[key] = float("%.10g" % (spec[key] * k))
    a["params"][name] = _store_spec(spec)
    return a


def delete_param(asm, name):
    a = normalized(asm)
    a["params"].pop(name, None)
    for c in a.get("cases") or []:
        (c.get("overrides") or {}).pop(name, None)
    return a


def _sub_word(text, old, new):
    return re.sub(r"(?<![A-Za-z0-9_.])%s(?![A-Za-z0-9_])" % re.escape(old), new, text)


def _map_exprs(asm, fn):
    """Apply fn(text) -> text to every expression of the template (fields of
    names included)."""
    def ex(v):
        return fn(v) if isinstance(v, str) else v

    def names(v):
        if not isinstance(v, str):
            return v
        return AS._FIELD.sub(lambda m: "{" + fn(m.group(1)) + "}", v)

    for k, v in list(asm["params"].items()):
        if isinstance(v, dict):
            v["value"] = ex(v.get("value"))
        else:
            asm["params"][k] = ex(v)
    for _p, st in walk(asm):
        for key in ("dn", "dz", "slope", "repeat", "if"):
            if key in st:
                st[key] = ex(st[key])
        if "at" in st and isinstance(st["at"], list):
            st["at"] = [ex(x) for x in st["at"]]
        for key in ("point", "from", "shape"):
            if key in st:
                st[key] = names(st[key])
        if "points" in st:
            st["points"] = [names(q) for q in st["points"]]


def rename_param(asm, old, new):
    a = normalized(asm)
    if old not in a["params"]:
        raise EditError("no parameter %s" % old)
    if new == old:
        return a
    check_param_name(a, new, old)
    items = [(new if k == old else k, v) for k, v in a["params"].items()]
    a["params"] = dict(items)
    _map_exprs(a, lambda t: _sub_word(t, old, new))
    for c in a.get("cases") or []:
        ov = c.get("overrides") or {}
        if old in ov:
            ov[new] = ov.pop(old)
    return a


def names_in(expr):
    """Names an expression reads (empty for a number / a bad expression)."""
    if not isinstance(expr, str):
        return set()
    import ast
    try:
        tree = ast.parse(expr.strip(), mode="eval")
    except SyntaxError:
        return set()
    return {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} - set(AS._FUNCS)


def param_users(asm, name):
    """Paths of the rules whose expressions read the parameter."""
    out = []
    for p, st in walk(asm):
        exprs = [st.get(k) for k in ("dn", "dz", "slope", "repeat", "if")]
        exprs += list(st.get("at") or [])
        for key in ("point", "from", "shape"):
            if isinstance(st.get(key), str):
                exprs += AS._FIELD.findall(st[key])
        if any(name in names_in(e) for e in exprs):
            out.append(p)
    return out


# -------------------------------------------------------------------------
#  Behaviour check (cases)
# -------------------------------------------------------------------------

def default_cases(asm):
    """Grades -6 %, 0, +6 %, then every parameter with a range at its
    minimum and at its maximum."""
    cases = []
    for g in (-0.06, 0.0, 0.06):
        cases.append({"label": "grade %+g %%" % (g * 100.0),
                      "context": {"s": 0.0, "grade": g, "z": 0.0}, "overrides": {}})
    for name in (asm.get("params") or {}):
        spec = param_spec(asm, name)
        for key in ("min", "max"):
            if spec.get(key) is not None:
                cases.append({"label": "%s = %s (%s)" % (name, _fmt(spec[key]), key),
                              "context": {"s": 0.0, "grade": 0.0, "z": 0.0},
                              "overrides": {name: float(spec[key])}})
    return cases


def get_cases(asm):
    c = asm.get("cases")
    return copy.deepcopy(c) if isinstance(c, list) and c else default_cases(asm)


def set_cases(asm, cases):
    a = normalized(asm)
    if cases:
        a["cases"] = copy.deepcopy(cases)
    else:
        a.pop("cases", None)
    return a


def run_cases(asm, cases):
    """[{"case", "result", "problems"}] for every case."""
    out = []
    for c in cases:
        r = AS.evaluate(asm, c.get("context") or {}, c.get("overrides") or {})
        out.append({"case": c, "result": r, "problems": AS.check_result(r)})
    return out


def _fmt(v):
    v = float(v)
    return ("%d" % v) if v.is_integer() else ("%g" % v)


# -------------------------------------------------------------------------
#  Figures of a cross section -> template
# -------------------------------------------------------------------------

def _clean_name(text, fallback):
    t = re.sub(r"[^A-Za-z0-9_]", "_", str(text or "")).strip("_")
    return t or fallback


def import_figures(asm, figures, z_ref=0.0, n_ref=0.0):
    """Append the figures of a section (SectionModel records in (n, z)) as
    absolute points + shapes; dz is measured from z_ref, n from n_ref.
    Polyline -> Surface, closed with fill -> Solid, without fill -> Shell."""
    a = normalized(asm)
    taken = set(point_names(a))
    shapes_taken = set(shape_names(a))
    for f in figures:
        base = _clean_name(f.get("name"), "F%d" % int(f.get("id", 0)))
        names = []
        for k, (n, z) in enumerate(f["pts"]):
            nm = "%s_%d" % (base, k + 1)
            while nm in taken:
                nm += "x"
            taken.add(nm)
            names.append(nm)
            a["steps"].append({"point": nm, "at": [num(n - n_ref), num(z - z_ref)]})
        if not f.get("closed"):
            kind = "Surface"
        else:
            kind = "Solid" if f.get("fill") else "Shell"
        sname = base
        while sname in shapes_taken:
            sname += "x"
        shapes_taken.add(sname)
        a["steps"].append({"shape": sname, "kind": kind, "points": names, "fill": ""})
    return a


# -------------------------------------------------------------------------
#  Text for the rule tree
# -------------------------------------------------------------------------

def _e(v):
    if isinstance(v, float) and v.is_integer():
        return "%d" % v
    return str(v)


def step_label(step):
    k = rule_kind(step)
    if k == "point":
        if "at" in step:
            at = step.get("at") or [0, 0]
            return "Point %s at (%s, %s)" % (step["point"], _e(at[0]), _e(at[1]))
        parts = []
        if "dn" in step:
            parts.append("dn %s" % _e(step["dn"]))
        if "dz" in step:
            parts.append("dz %s" % _e(step["dz"]))
        if "slope" in step:
            parts.append("slope %s" % _e(step["slope"]))
        origin = step.get("from") or "origin"
        return "Point %s from %s%s" % (step["point"], origin,
                                       (": " + ", ".join(parts)) if parts else "")
    if k == "shape":
        return "%s %s (%d points)" % (step.get("kind", "Solid"), step["shape"],
                                      len(step.get("points") or []))
    if k == "repeat":
        return "Repeat %s times (%s = 0, 1, ...)" % (_e(step["repeat"]), step.get("var", "i"))
    if k == "if":
        return "If %s" % _e(step["if"])
    return "(bad rule)"


def problems_of(asm, context=None, overrides=None):
    r = AS.evaluate(asm, context or {}, overrides or {})
    return r, AS.check_result(r)


def bounds(result):
    """(n0, dz0, n1, dz1) of the evaluated points, None if there are none."""
    pts = list((result or {}).get("points", {}).values())
    if not pts:
        return None
    ns = [p[0] for p in pts]
    zs = [p[1] for p in pts]
    return min(ns), min(zs), max(ns), max(zs)


def distance(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])
