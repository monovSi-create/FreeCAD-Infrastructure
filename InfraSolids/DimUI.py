# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraSolids/DimUI.py
#
# What a section template SHOWS. Templates store metres; the designer shows
# and takes millimetres (InfraUnits.dim_factor). This module says which value
# of a template is a length and converts it both ways (InfraSolids/DimExpr.py
# does the expressions). Stations, elevations and angles are not converted.
# Pure Python (tested by tests/smoke_dimexpr.py).

import copy

import InfraUnits as U
from InfraSolids import DimExpr as DX
from InfraSolids import Graph as G
from InfraSolids import Sketch as SK
from InfraSolids import TemplateEdit as TE

LEN, NUM = DX.LEN, DX.NUM

# node inputs that are NOT lengths
_NUM_PORTS = {"slope", "angle", "count", "index", "cond", "on", "t", "side", "cut", "fill",
              "a1", "a2", "yaw"}
# nodes whose values have no dimension of their own: it follows the consumers
_GENERIC = {"number", "math", "switch", "compare", "logic", "not", "in_range", "select",
            "loop_range", "loop_while", "series", "map", "filter", "reduce"}
_GENERIC_NUM_TYPES = {"logic", "not"}
# sketch constraints whose value is not a length
_NUM_CONSTRAINTS = {"angle", "slope", "on_target"}


def factor():
    return U.dim_factor()


def unit():
    return U.dim_unit()


def label(text, kind):
    """A field label with its unit."""
    return "%s, %s" % (text, unit()) if kind == LEN else text


# -- parameters ----------------------------------------------------------

def _fields(asm):
    """(expression, expected kind) of everything typed in a template."""
    for _scope, graph in _graphs(asm):
        for node in graph.get("nodes", []):
            for port, value in node.get("values", {}).items():
                yield value, _port_base(node, port)
            f = node.get("fields", {})
            for key in ("fdn", "fdz"):
                if key in f:
                    yield f[key], LEN
            if "roll" in f:
                yield f["roll"], NUM
    sk = asm.get("sketch") or {}
    for c in sk.get("constraints", []):
        yield c.get("value"), NUM if c.get("type") in _NUM_CONSTRAINTS else LEN
    for f in sk.get("figures", []):
        for key, kind in (("dn", LEN), ("dz", LEN), ("angle", NUM)):
            yield f.get(key), kind
    yield from _rule_fields(asm.get("steps"))


def _rule_fields(steps):
    for step in steps or []:
        if not isinstance(step, dict):
            continue
        for key, kind in (("dn", LEN), ("dz", LEN), ("slope", NUM), ("repeat", NUM)):
            if key in step:
                yield step[key], kind
        for v in step.get("at") or []:
            yield v, LEN
        for key in ("steps", "then", "else"):
            yield from _rule_fields(step.get(key))


def _graphs(asm):
    if asm.get("graph") is not None:
        yield None, asm["graph"]
    for name, group in (asm.get("groups") or {}).items():
        yield name, group


def param_kinds(asm):
    """{parameter: LEN | NUM}. A record may say it ("unit": "mm" / "number"),
    else it is a number when something that is not a length reads it."""
    params = asm.get("params") or {}
    out, used_num = {}, set()
    for value, kind in _fields(asm):
        if kind == NUM and isinstance(value, str):
            # a parameter alone, or as a factor, in a count / slope / angle
            used_num |= DX.names_in(value)
    for name, spec in params.items():
        said = spec.get("unit") if isinstance(spec, dict) else None
        if said == "mm":
            out[name] = LEN
        elif said == "number":
            out[name] = NUM
        else:
            out[name] = NUM if name in used_num else LEN
    return out


def names(asm, extra_numbers=()):
    """{name: kind} for DimExpr, parameters and sketch dimensions included."""
    kinds = param_kinds(asm)
    for c in (asm.get("sketch") or {}).get("constraints", []):
        if c.get("name"):
            kinds.setdefault(c["name"], NUM if c.get("type") in _NUM_CONSTRAINTS else LEN)
    return DX.names_of([n for n, k in kinds.items() if k == LEN],
                       [n for n, k in kinds.items() if k == NUM] + list(extra_numbers))


# -- conversion ----------------------------------------------------------

def show(asm, value, kind=LEN, known=None):
    """A stored value as the designer shows it."""
    return DX.convert(value, factor(), known or names(asm), kind)


def read(asm, value, kind=LEN, known=None):
    """A typed value as the template stores it."""
    return DX.convert(value, 1.0 / factor(), known or names(asm), kind)


def number(value_m, kind=LEN):
    return value_m * factor() if kind == LEN else value_m


# -- node ports and fields -----------------------------------------------

def _port_base(node, port):
    t = node.get("type")
    if port in _NUM_PORTS and not (t == "math" and port == "c"):
        return NUM
    if t in _GENERIC_NUM_TYPES:
        return NUM
    return LEN


def port_kind(asm, scope, node, port, _seen=None):
    """Kind of a number typed into an input of a node."""
    t = node.get("type")
    if t == "sketch":
        for c in (asm.get("sketch") or {}).get("constraints", []):
            if c.get("name") == port:
                return NUM if c.get("type") in _NUM_CONSTRAINTS else LEN
    if port == "count" or port == "on":
        return NUM
    if t in _GENERIC:
        if t in _GENERIC_NUM_TYPES or port in ("cond", "index"):
            return NUM
        if t == "series" and port == "count":
            return NUM
        return node_kind(asm, scope, node, _seen)
    if t == "layout" and port == "count":
        return NUM
    return _port_base(node, port)


def node_kind(asm, scope, node, _seen=None):
    """Kind of the values of a generic node: what its outputs are wired to;
    unconnected = a length."""
    seen = set() if _seen is None else _seen
    if node["id"] in seen:
        return LEN
    seen.add(node["id"])
    graph = G.scope_of(asm, scope)
    found = []
    for src, _out, dst, inp in graph.get("wires", []):
        if src != node["id"]:
            continue
        target = G.node_by_id(graph, dst)
        if target is None:
            continue
        if target["type"] in ("group_out", "group"):
            found.append(LEN)
        else:
            found.append(port_kind(asm, scope, target, inp, seen))
    return NUM if found and all(k == NUM for k in found) else LEN


def field_kind(asm, scope, node, name):
    """Kind of a typed field of a node; None = not converted."""
    t = node.get("type")
    if name in ("fdn", "fdz"):
        return LEN
    if name in ("expr", "value", "fnext"):
        if t in ("filter", "filter_points", "loop_while") and name == "expr":
            return NUM                      # a condition
        if t == "filter_points":
            return NUM
        return node_kind(asm, scope, node)
    return None


# -- targets and situations ------------------------------------------------

def show_overrides(asm, overrides):
    kinds = param_kinds(asm)
    return {k: number(v, kinds.get(k, LEN)) for k, v in (overrides or {}).items()}


# -- the drawing -----------------------------------------------------------

def scale_sketch(asm, sk, k):
    """The sketch with every length multiplied by k (for its Python text)."""
    out = copy.deepcopy(SK.normalized(sk))
    known = names(asm)
    for p in out["points"].values():
        for key in ("n", "z"):
            p[key] = DX.convert(p[key], k, known, LEN)
    for f in out["figures"]:
        if "radius" in f:
            f["radius"] = DX.convert(f["radius"], k, known, LEN)
        for key in ("dn", "dz"):
            if key in f:
                f[key] = DX.convert(f[key], k, known, LEN)
    for c in out["constraints"]:
        if "value" in c and c.get("type") not in _NUM_CONSTRAINTS:
            c["value"] = DX.convert(c["value"], k, known, LEN)
    return out


def kind_of_constraint(ctype):
    return NUM if ctype in _NUM_CONSTRAINTS else LEN


def is_number(value):
    return TE.is_number(value)


def shown_node(asm, scope, node, ins, wired, known=None):
    """A copy of a node with the values as the canvas shows them."""
    known = known or names(asm)
    out = dict(node)
    values = dict(node.get("values", {}))
    for name, typ, default in ins:
        if typ != G.NUM or name in wired:
            continue
        v = values.get(name, default)
        if v is not None:
            values[name] = show(asm, v, port_kind(asm, scope, node, name), known)
    out["values"] = values
    fields = dict(node.get("fields", {}))
    for name in ("expr", "value", "fdn", "fdz", "fnext"):
        kind = field_kind(asm, scope, node, name)
        v = G.field(node, name)
        if kind == LEN and v is not None:
            fields[name] = show(asm, v, kind, known)
    out["fields"] = fields
    return out
