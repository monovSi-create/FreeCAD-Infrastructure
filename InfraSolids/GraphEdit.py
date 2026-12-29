# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraSolids/GraphEdit.py
#
# Pure editing operations on a NODE GRAPH template (see Graph.py): nodes and
# wires, custom (group) nodes and their ports, repeat carry, the library of
# custom nodes, conversion of rule templates, parameter renames, dragging a
# point, and a worked example. No FreeCAD, no Qt (tests/smoke_graph.py).
#
# Every operation takes a template dict and returns a NEW one. A `scope` is
# None for the root graph or the name of a group definition.

import copy
import json
import os
import re

from InfraSolids import Graph as G
from InfraSolids import Sketch as SK
from InfraSolids import PyNode as PY
from InfraSolids import TemplateEdit as TE
from InfraSolids import Targets as TG

EditError = TE.EditError

POINT_TYPES = ("point", "polar", "between", "to_level", "meet", "target", "to_surface")
FIXED = ("group_in", "group_out", "sketch")


def new_template():
    return {"params": {}, "graph": {"nodes": [], "wires": []}, "groups": {}}


def is_graph(asm):
    return isinstance(asm, dict) and asm.get("graph") is not None


def normalized(asm):
    a = copy.deepcopy(asm) if isinstance(asm, dict) else {}
    if a.get("graph") is None:
        return from_rules(a)
    a.setdefault("params", {})
    a.setdefault("groups", {})
    a["graph"].setdefault("nodes", [])
    a["graph"].setdefault("wires", [])
    a.pop("steps", None)
    return a


def _all_graphs(asm):
    yield None, asm["graph"]
    for name, g in asm.get("groups", {}).items():
        yield name, g


def new_id(asm):
    top = 0
    for _s, g in _all_graphs(asm):
        for n in g.get("nodes", []):
            m = re.match(r"n(\d+)$", n["id"])
            if m:
                top = max(top, int(m.group(1)))
    return "n%d" % (top + 1)


def unique_name(graph, base):
    taken = {n.get("fields", {}).get("name") for n in graph["nodes"]}
    k = 1
    while "%s%d" % (base, k) in taken:
        k += 1
    return "%s%d" % (base, k)


def _node(asm, scope, nid):
    n = G.node_by_id(G.scope_of(asm, scope), nid)
    if n is None:
        raise EditError("no node %s" % nid)
    return n


# -------------------------------------------------------------------------
#  Nodes and wires
# -------------------------------------------------------------------------

# Nodes of one purpose are ONE entry of the Add menu; the mode of a node is its
# type, so switching the mode changes nothing in how templates are computed.
FAMILIES = (
    ("Point", (("point", "By offset"), ("polar", "By angle and distance"),
               ("between", "Between two points"))),
    ("Intersection", (("meet", "Of two lines"), ("to_level", "Of a slope and a level"))),
    ("Choose", (("switch", "A number by a condition"), ("switch_point", "A point by a condition"),
                ("select", "A number by its index"))),
    ("Condition", (("compare", "Compare"), ("logic", "And / or"), ("in_range", "In range"),
                   ("not", "Not"))),
    ("Formula", (("math", "One value"), ("map", "Every item of a list"))),
    ("Number series", (("series", "Start, step, count"), ("loop_range", "From ... to"),
                       ("loop_while", "While a condition holds"))),
    ("Filter", (("filter", "Numbers"), ("filter_points", "Points"))),
    ("Array of points", (("points_row", "In a row"), ("points_arc", "On a circle"))),
    ("Points by formula", (("points_formula", "By the number i"),
                           ("points_xy", "From two lists of numbers"),
                           ("loop_points", "From other points"))),
)


def family_of(ntype):
    """(title, ((type, mode label), ...)) of a node type, or None."""
    return next((fam for fam in FAMILIES if any(t == ntype for t, _l in fam[1])), None)


def _fill_fields(a, g, ntype, f, given):
    """Default names and targets of a node that gets the type `ntype`."""
    base = {"point": "P", "polar": "P", "between": "M", "to_level": "T", "meet": "X",
            "target": "G", "to_surface": "T"}.get(ntype)
    if base and not given.get("name"):
        f["name"] = unique_name(g, base)
    first = {"shape": "Body", "ring": "Ring", "rect": "Body", "circle": "Round"}.get(ntype)
    if first and not given.get("name"):
        f["name"] = unique_name(g, first)
    base_name = {"points_row": "Q", "points_arc": "C", "points_formula": "F",
                 "points_xy": "N", "move": "V", "element": "E", "loop_points": "L",
                 "python": "Y"}.get(ntype)
    if base_name and not given.get("name"):
        f["name"] = unique_name(g, base_name)
    if ntype in ("target", "to_surface") and not f.get("target"):
        kinds = TG.TYPES if ntype == "target" else ("surface", "elevation")
        f["target"] = next((n for n, d in (a.get("targets") or {}).items()
                            if d.get("type") in kinds), "")


def set_mode(asm, scope, nid, ntype):
    """Another mode of the same family; wires that no longer fit are dropped."""
    a = copy.deepcopy(asm)
    node = _node(a, scope, nid)
    fam = family_of(node["type"])
    if fam is None or not any(t == ntype for t, _l in fam[1]):
        raise EditError("'%s' is not a mode of this node" % ntype)
    if ntype == node["type"]:
        return a
    defaults = dict(G.NODE_TYPES[node["type"]][3])
    fields = dict(G.NODE_TYPES[ntype][3])
    typed = {k: v for k, v in node.get("fields", {}).items()
             if k in fields and (k == "name" or v != defaults.get(k))}
    fields.update(typed)
    g = G.scope_of(a, scope)
    _fill_fields(a, g, ntype, fields, typed)
    node["type"], node["fields"] = ntype, fields
    _drop_stale(a, scope, nid)
    return a


def add_node(asm, scope, ntype, pos=(0.0, 0.0), values=None, fields=None):
    """(new template, node id)."""
    if ntype not in G.NODE_TYPES:
        raise EditError("unknown node type %s" % ntype)
    a = copy.deepcopy(asm)
    g = G.scope_of(a, scope)
    f = {name: default for name, default in G.NODE_TYPES[ntype][3]}
    f.update(fields or {})
    _fill_fields(a, g, ntype, f, fields or {})
    if ntype == "param" and not f.get("param") and a.get("params"):
        f["param"] = next(iter(a["params"]))
    nid = new_id(a)
    g["nodes"].append({"id": nid, "type": ntype, "pos": [float(pos[0]), float(pos[1])],
                       "values": dict(values or {}), "fields": f})
    return a, nid


def delete_nodes(asm, scope, ids):
    a = copy.deepcopy(asm)
    g = G.scope_of(a, scope)
    ids = {i for i in ids if _node(a, scope, i)["type"] not in FIXED}
    g["nodes"] = [n for n in g["nodes"] if n["id"] not in ids]
    g["wires"] = [w for w in g["wires"] if w[0] not in ids and w[2] not in ids]
    return a


def port_type(asm, scope, nid, port, output):
    node = _node(asm, scope, nid)
    ins, outs = G.ports(asm, node, scope)
    for p in (outs if output else ins):
        if p[0] == port:
            return p[1]
    raise EditError("no %s '%s'" % ("output" if output else "input", port))


def _reaches(graph, start, goal):
    seen, todo = set(), [start]
    while todo:
        x = todo.pop()
        if x == goal:
            return True
        if x in seen:
            continue
        seen.add(x)
        todo += [w[2] for w in graph["wires"] if w[0] == x]
    return False


def connect(asm, scope, src, out, dst, inp):
    a = copy.deepcopy(asm)
    g = G.scope_of(a, scope)
    t_out = port_type(a, scope, src, out, True)
    t_in = port_type(a, scope, dst, inp, False)
    if t_out != t_in and G.LIST_OF.get(t_out) != t_in:
        raise EditError("a %s cannot feed a %s input" % (G.TYPE_NAMES[t_out], G.TYPE_NAMES[t_in]))
    if _reaches(g, dst, src):
        raise EditError("that wire would close a loop (use a repeated group)")
    g["wires"] = [w for w in g["wires"] if not (w[2] == dst and w[3] == inp)]
    g["wires"].append([src, out, dst, inp])
    return a


def disconnect(asm, scope, dst, inp):
    a = copy.deepcopy(asm)
    g = G.scope_of(a, scope)
    g["wires"] = [w for w in g["wires"] if not (w[2] == dst and w[3] == inp)]
    return a


def check_expr(value):
    if isinstance(value, str):
        import ast
        try:
            ast.parse(value, mode="eval")
        except SyntaxError:
            raise EditError("syntax error in '%s'" % value)
    return value


def set_value(asm, scope, nid, port, value):
    """The typed value of an unwired input; None / '' = back to the default."""
    a = copy.deepcopy(asm)
    n = _node(a, scope, nid)
    if value is None or value == "":
        n.setdefault("values", {}).pop(port, None)
    else:
        n.setdefault("values", {})[port] = check_expr(value)
    return a


def set_field(asm, scope, nid, name, value):
    a = copy.deepcopy(asm)
    n = _node(a, scope, nid)
    if name in ("expr", "value", "roll", "fdn", "fdz", "fnext"):
        check_expr(value)
    n.setdefault("fields", {})[name] = value
    return a


def move_nodes(asm, scope, positions):
    a = copy.deepcopy(asm)
    for n in G.scope_of(a, scope)["nodes"]:
        if n["id"] in positions:
            n["pos"] = [float(positions[n["id"]][0]), float(positions[n["id"]][1])]
    return a


def set_carry(asm, scope, nid, inp, out):
    """Input `inp` of a repeated group takes output `out` of the previous
    pass (out None = no longer carried)."""
    a = copy.deepcopy(asm)
    n = _node(a, scope, nid)
    carry = dict(n.setdefault("fields", {}).get("carry") or {})
    if out:
        ins, outs = G.ports(a, n, scope)
        ti = {p[0]: p[1] for p in ins}.get(inp)
        to = {p[0]: p[1] for p in outs}.get(out)
        if ti is None or to is None or ti != to:
            raise EditError("the carried input and output must be of one kind")
        carry[inp] = out
    else:
        carry.pop(inp, None)
    n["fields"]["carry"] = carry
    return a


def _drop_stale(a, scope, nid):
    """After the ports of a node changed (in place in `a`): remove the wires
    and carries that no longer fit them."""
    g = G.scope_of(a, scope)
    node = _node(a, scope, nid)
    ins, outs = G.ports(a, node, scope)
    ti = {p[0]: p[1] for p in ins}
    to = {p[0]: p[1] for p in outs}

    def fits(w):
        if w[2] == nid:
            if w[3] not in ti:
                return False
            t_out = port_type(a, scope, w[0], w[1], True)
            return t_out == ti[w[3]] or G.LIST_OF.get(t_out) == ti[w[3]]
        if w[0] == nid:
            if w[1] not in to:
                return False
            t_in = port_type(a, scope, w[2], w[3], False)
            return to[w[1]] == t_in or G.LIST_OF.get(to[w[1]]) == t_in
        return True
    g["wires"] = [w for w in g["wires"] if fits(w)]
    carry = node["fields"].get("carry")
    if carry:
        node["fields"]["carry"] = {k: v for k, v in carry.items()
                                   if k in ti and v in to and ti[k] == to[v]}


def set_loop(asm, scope, nid, mode, each=None, cond=None):
    """How a custom node repeats: 'count' times, for 'each' item of the list at
    input `each`, or 'while' its number output `cond` is not 0."""
    if mode not in G.LOOPS:
        raise EditError("unknown loop %s" % mode)
    a = copy.deepcopy(asm)
    n = _node(a, scope, nid)
    if n["type"] != "group":
        raise EditError("only a custom node is repeated")
    grp = a["groups"][n["fields"]["group"]]
    f = n["fields"]
    f.pop("each", None)
    f.pop("while", None)
    if mode == G.LOOP_COUNT:
        f.pop("loop", None)
    else:
        f["loop"] = mode
    if mode == G.LOOP_EACH:
        ok = [p["name"] for p in grp["inputs"] if p["type"] in G.LIST_OF]
        if not ok:
            raise EditError("add a number or point input to the custom node first")
        f["each"] = each if each in ok else ok[0]
    if mode == G.LOOP_WHILE:
        ok = [p["name"] for p in grp["outputs"] if p["type"] == G.NUM]
        if not ok:
            raise EditError("add a number output to the custom node first (1 = go on, 0 = stop)")
        f["while"] = cond if cond in ok else ok[0]
    _drop_stale(a, scope, nid)
    return a


def set_python(asm, scope, nid, code, inputs, outputs):
    """Code and port declarations of a Python node."""
    try:
        PY.parse_ports(inputs)
        if not PY.parse_ports(outputs):
            raise EditError("declare at least one output, e.g. v:num")
        PY.compile_code(code)
    except PY.PyNodeError as e:
        raise EditError(str(e))
    a = copy.deepcopy(asm)
    n = _node(a, scope, nid)
    n.setdefault("fields", {}).update(code=code, inputs=inputs, outputs=outputs)
    _drop_stale(a, scope, nid)
    return a


# -------------------------------------------------------------------------
#  Custom (group) nodes
# -------------------------------------------------------------------------

def _free(taken, base):
    base = re.sub(r"[^A-Za-z0-9_]", "_", base) or "v"
    if base[0].isdigit():
        base = "v" + base
    name, k = base, 2
    while name in taken or name in ("i", "n", "count", "s", "grade", "z"):
        name = "%s%d" % (base, k)
        k += 1
    return name


def new_group_name(asm):
    k = 1
    while "G%d" % k in asm.get("groups", {}):
        k += 1
    return "G%d" % k


def make_group(asm, scope, ids, title="Custom node"):
    """Collapse the selected nodes into a new custom node; wires crossing the
    selection become its inputs / outputs. Returns (template, group node id)."""
    a = copy.deepcopy(asm)
    g = G.scope_of(a, scope)
    ids = [i for i in ids if _node(a, scope, i)["type"] not in FIXED]
    if not ids:
        raise EditError("select the nodes to collapse")
    sel = set(ids)
    gname = new_group_name(a)
    inner = [n for n in g["nodes"] if n["id"] in sel]
    wires_in = [w for w in g["wires"] if w[0] in sel and w[2] in sel]
    inputs, outputs, outer = [], [], []
    xs = [n["pos"][0] for n in inner]
    ys = [n["pos"][1] for n in inner]
    gi_id = new_id(a)
    num = int(gi_id[1:])
    go_id, host_id = "n%d" % (num + 1), "n%d" % (num + 2)
    in_of, out_of = {}, {}
    for w in g["wires"]:
        if w[0] not in sel and w[2] in sel:
            key = (w[0], w[1])
            if key not in in_of:
                src = _node(a, scope, w[0])
                base = src.get("fields", {}).get("name") or src.get("fields", {}).get("param") or w[3]
                name = _free({i["name"] for i in inputs}, base)
                typ = port_type(a, scope, w[0], w[1], True)
                inputs.append({"name": name, "type": typ})
                in_of[key] = name
                outer.append([w[0], w[1], host_id, name])
            wires_in.append([gi_id, in_of[key], w[2], w[3]])
    for w in g["wires"]:
        if w[0] in sel and w[2] not in sel:
            key = (w[0], w[1])
            if key not in out_of:
                src = _node(a, scope, w[0])
                base = src.get("fields", {}).get("name") or w[1]
                name = _free({o["name"] for o in outputs}, base)
                typ = port_type(a, scope, w[0], w[1], True)
                outputs.append({"name": name, "type": typ})
                out_of[key] = name
                wires_in.append([w[0], w[1], go_id, name])
            outer.append([host_id, out_of[key], w[2], w[3]])
    group_nodes = [{"id": gi_id, "type": "group_in", "pos": [min(xs) - 220, min(ys)],
                    "values": {}, "fields": {}}]
    group_nodes += inner
    group_nodes.append({"id": go_id, "type": "group_out", "pos": [max(xs) + 240, min(ys)],
                        "values": {}, "fields": {}})
    a.setdefault("groups", {})[gname] = {"title": title, "inputs": inputs, "outputs": outputs,
                                         "nodes": group_nodes, "wires": wires_in}
    g["nodes"] = [n for n in g["nodes"] if n["id"] not in sel]
    g["nodes"].append({"id": host_id, "type": "group",
                       "pos": [sum(xs) / len(xs), sum(ys) / len(ys)],
                       "values": {}, "fields": {"group": gname, "carry": {}}})
    g["wires"] = [w for w in g["wires"] if w[0] not in sel and w[2] not in sel] + outer
    return a, host_id


def add_port(asm, gname, side, name, ptype):
    """side 'inputs' / 'outputs' of a group definition."""
    a = copy.deepcopy(asm)
    grp = a["groups"][gname]
    if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", name or ""):
        raise EditError("a port name is latin letters, digits and _")
    if name in ("i", "n", "count") or name in [p["name"] for p in grp[side]]:
        raise EditError("the name %s is taken" % name)
    grp[side].append({"name": name, "type": ptype})
    return a


def delete_port(asm, gname, side, name):
    a = copy.deepcopy(asm)
    grp = a["groups"][gname]
    grp[side] = [p for p in grp[side] if p["name"] != name]
    inner = {n["id"]: n["type"] for n in grp["nodes"]}
    if side == "inputs":
        grp["wires"] = [w for w in grp["wires"]
                        if not (inner.get(w[0]) == "group_in" and w[1] == name)]
    else:
        grp["wires"] = [w for w in grp["wires"]
                        if not (inner.get(w[2]) == "group_out" and w[3] == name)]
    for _s, g in _all_graphs(a):
        hosts = {n["id"]: n for n in g["nodes"]
                 if n["type"] == "group" and n["fields"].get("group") == gname}
        if side == "inputs":
            g["wires"] = [w for w in g["wires"] if not (w[2] in hosts and w[3] == name)]
        else:
            g["wires"] = [w for w in g["wires"] if not (w[0] in hosts and w[1] == name)]
        for n in hosts.values():
            n.get("values", {}).pop(name, None)
            carry = n["fields"].get("carry") or {}
            n["fields"]["carry"] = {k: v for k, v in carry.items()
                                    if not ((side == "inputs" and k == name) or
                                            (side == "outputs" and v == name))}
    return a


def set_title(asm, gname, title):
    a = copy.deepcopy(asm)
    a["groups"][gname]["title"] = title or "Custom node"
    return a


# -------------------------------------------------------------------------
#  Library of custom nodes
# -------------------------------------------------------------------------

def export_group(asm, gname):
    """A group with every group it uses: {"root", "groups"}."""
    out, todo = {}, [gname]
    while todo:
        name = todo.pop()
        if name in out or name not in asm.get("groups", {}):
            continue
        out[name] = copy.deepcopy(asm["groups"][name])
        todo += [n["fields"].get("group") for n in out[name]["nodes"] if n["type"] == "group"]
    used = {n["fields"].get("target") for g in out.values() for n in g["nodes"]}
    targets = {k: v for k, v in (asm.get("targets") or {}).items() if k in used}
    return {"root": gname, "groups": out, "targets": targets}


def import_group(asm, data):
    """(template, group name): bring a library node in; an identical one
    already there is reused."""
    a = copy.deepcopy(asm)
    a.setdefault("groups", {})
    src = data["groups"]
    names = {}

    def bring(name, depth=0):
        if name in names:
            return names[name]
        if depth > G.MAX_DEPTH:
            raise EditError("the library node uses itself")
        grp = copy.deepcopy(src[name])
        for n in grp["nodes"]:
            if n["type"] == "group" and n["fields"].get("group") in src:
                n["fields"]["group"] = bring(n["fields"]["group"], depth + 1)
        for have, other in a["groups"].items():
            if _same_group(other, grp):
                names[name] = have
                return have
        new = name if name not in a["groups"] else new_group_name(a)
        # node ids stay unique over the whole template
        num = int(new_id(a)[1:])
        ids = {}
        for n in grp["nodes"]:
            ids[n["id"]] = "n%d" % num
            num += 1
        for n in grp["nodes"]:
            n["id"] = ids[n["id"]]
        grp["wires"] = [[ids[w[0]], w[1], ids[w[2]], w[3]] for w in grp["wires"]]
        a["groups"][new] = grp
        names[name] = new
        return new

    for name, decl in (data.get("targets") or {}).items():
        a.setdefault("targets", {}).setdefault(name, copy.deepcopy(decl))
    return a, bring(data["root"])


def _same_group(g1, g2):
    def canon(g):
        order = {n["id"]: k for k, n in enumerate(g["nodes"])}
        return json.dumps([g.get("title"), g.get("inputs"), g.get("outputs"),
                           [[n["type"], n.get("values"), n.get("fields")] for n in g["nodes"]],
                           sorted([order[w[0]], w[1], order[w[2]], w[3]] for w in g["wires"])],
                          sort_keys=True)
    return canon(g1) == canon(g2)


def library_file(folder, title):
    safe = re.sub(r"[^A-Za-z0-9 _()\-]", "_", title).strip() or "node"
    return os.path.join(folder, safe + ".json")


def save_to_library(folder, asm, gname):
    data = export_group(asm, gname)
    path = library_file(folder, data["groups"][gname].get("title", gname))
    if not os.path.isdir(folder):
        os.makedirs(folder)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    return path


def library(folder):
    """[(title, data)] of the saved custom nodes."""
    out = []
    if not os.path.isdir(folder):
        return out
    for fn in sorted(os.listdir(folder)):
        if not fn.lower().endswith(".json"):
            continue
        try:
            with open(os.path.join(folder, fn), encoding="utf-8") as f:
                data = json.load(f)
            out.append((data["groups"][data["root"]].get("title", fn[:-5]), data))
        except Exception:
            continue
    return out


# -------------------------------------------------------------------------
#  Targets (names only: objects are assigned per solid)
# -------------------------------------------------------------------------

def set_target(asm, name, kind=None, default=None, desc=None):
    """Add a target or change its type / default / description."""
    a = copy.deepcopy(asm)
    targets = a.setdefault("targets", {})
    if name not in targets:
        if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", name or ""):
            raise EditError("a target name is latin letters, digits and _")
        targets[name] = {"type": "surface", "default": 0.0, "desc": ""}
    if kind is not None:
        if kind not in TG.TYPES:
            raise EditError("unknown target type %s" % kind)
        targets[name]["type"] = kind
    if default is not None:
        targets[name]["default"] = check_expr(default)
    if desc is not None:
        targets[name]["desc"] = desc
    return a


def rename_target(asm, old, new):
    a = copy.deepcopy(asm)
    if old == new:
        return a
    if new in a.get("targets", {}) or not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", new or ""):
        raise EditError("the target name %s is taken or not allowed" % new)
    a["targets"] = {new if k == old else k: v for k, v in a["targets"].items()}
    for _s, g in _all_graphs(a):
        for n in g["nodes"]:
            if n.get("fields", {}).get("target") == old:
                n["fields"]["target"] = new
    for c in (a.get("sketch") or {}).get("constraints", []):
        if c.get("type") == "on_target" and c.get("value") == old:
            c["value"] = new
    return a


def delete_target(asm, name):
    a = copy.deepcopy(asm)
    a.get("targets", {}).pop(name, None)
    return a


# -------------------------------------------------------------------------
#  Parameters
# -------------------------------------------------------------------------

def sync_sketch_node(asm):
    """The template has one 'Drawing' node exactly while something is drawn.
    Changes `asm` in place (wires of vanished ports are dropped)."""
    g = asm["graph"]
    nodes = [n for n in g["nodes"] if n["type"] == "sketch"]
    if SK.is_empty(asm.get("sketch")):
        ids = {n["id"] for n in nodes}
        g["nodes"] = [n for n in g["nodes"] if n["id"] not in ids]
        g["wires"] = [w for w in g["wires"] if w[0] not in ids and w[2] not in ids]
        return asm
    if not nodes:
        left = min([n["pos"][0] for n in g["nodes"]] or [260.0])
        g["nodes"].append({"id": new_id(asm), "type": "sketch",
                           "pos": [float(left) - 260.0, 0.0], "values": {}, "fields": {}})
    else:
        _drop_stale(asm, None, nodes[0]["id"])
    return asm


def _map_strings(asm, fn):
    sk = asm.get("sketch") or {}
    for c in sk.get("constraints", []):
        if c.get("type") != "on_target" and isinstance(c.get("value"), str):
            c["value"] = fn(c["value"])
    for f in sk.get("figures", []):
        for k in ("dn", "dz", "angle"):
            if isinstance(f.get(k), str):
                f[k] = fn(f[k])
    for _s, g in _all_graphs(asm):
        for n in g["nodes"]:
            values = n.get("values", {})
            for k, v in values.items():
                if isinstance(v, str):
                    values[k] = fn(v)
            f = n.get("fields", {})
            for k in ("expr", "value", "roll", "fdn", "fdz", "fnext"):
                if isinstance(f.get(k), str):
                    f[k] = fn(f[k])


def rename_param(asm, old, new):
    a = copy.deepcopy(asm)
    if old == new:
        return a
    TE.check_param_name({"params": a["params"]}, new, old)
    a["params"] = {new if k == old else k: v for k, v in a["params"].items()}
    for k, v in list(a["params"].items()):
        if isinstance(v, str):
            a["params"][k] = TE._sub_word(v, old, new)
        elif isinstance(v, dict) and isinstance(v.get("value"), str):
            v["value"] = TE._sub_word(v["value"], old, new)
    _map_strings(a, lambda t: TE._sub_word(t, old, new))
    for _s, g in _all_graphs(a):
        for n in g["nodes"]:
            if n["type"] == "param" and n["fields"].get("param") == old:
                n["fields"]["param"] = new
    return a


def param_users(asm, name):
    """How many nodes read a parameter."""
    n_users = 0
    sk = asm.get("sketch") or {}
    texts = [c.get("value") for c in sk.get("constraints", []) if c.get("type") != "on_target"]
    texts += [f.get(k) for f in sk.get("figures", []) for k in ("dn", "dz", "angle")]
    if any(isinstance(t, str) and name in TE.names_in(t) for t in texts):
        n_users += 1
    for _s, g in _all_graphs(asm):
        for n in g["nodes"]:
            texts = [v for v in n.get("values", {}).values() if isinstance(v, str)]
            texts += [n.get("fields", {}).get(k)
                      for k in ("expr", "value", "roll", "fdn", "fdz")]
            if n.get("fields", {}).get("param") == name or any(
                    isinstance(t, str) and name in TE.names_in(t) for t in texts):
                n_users += 1
    return n_users


# -------------------------------------------------------------------------
#  Dragging a point on the canvas
# -------------------------------------------------------------------------

def move_point(asm, result, name, n, dz):
    """Move point `name` to (n, dz) by changing the NUMBERS of its node
    (wired inputs and expressions stay). Returns (template, [kept inputs])."""
    src = result["sources"].get(name)
    if not src or src.get("loop") or src.get("group") is not None:
        raise EditError("%s is made inside a custom node: edit that node" % name)
    a = copy.deepcopy(asm)
    node = _node(a, None, src["node"])
    if node["type"] != "point":
        raise EditError("only a plain point node can be dragged")
    cur = result["points"][name]
    wired = {w[3] for w in a["graph"]["wires"] if w[2] == node["id"]}
    values = node.setdefault("values", {})
    kept = []
    for port, delta in (("dn", n - cur[0]), ("dz", dz - cur[1])):
        if abs(delta) < 1e-9:
            continue
        v = values.get(port, 0.0)
        if port not in wired and TE.is_number(v):
            values[port] = round(float(v) + delta, 6)
        else:
            kept.append(port)
    return a, kept


# -------------------------------------------------------------------------
#  Rule templates -> graph
# -------------------------------------------------------------------------

def from_rules(asm):
    """A graph template that builds the same section as a rule template.
    Plain points and contours become nodes; a template with loops / conditions
    / computed names is kept whole in one 'rule block' node."""
    a = new_template()
    a["params"] = copy.deepcopy(asm.get("params") or {})
    if asm.get("cases"):
        a["cases"] = copy.deepcopy(asm["cases"])
    steps = asm.get("steps") or []
    if not steps:
        return a
    plain = all(isinstance(s, dict) and ("point" in s or "shape" in s)
                and "{" not in str(s.get("point") or s.get("shape"))
                for s in steps)
    names = [s["point"] for s in steps if isinstance(s, dict) and "point" in s]
    if not plain or len(names) != len(set(names)):
        a, _nid = add_node(a, None, "rules", (0, 0), fields={"steps": copy.deepcopy(steps)})
        return a
    nodes, wires = a["graph"]["nodes"], a["graph"]["wires"]
    by_name, depth, column = {}, {}, {}
    k = 0
    for s in steps:
        if "point" not in s:
            continue
        k += 1
        nid = "n%d" % k
        values = {}
        origin = None
        if "at" in s:
            values["dn"], values["dz"] = s["at"][0], s["at"][1]
        else:
            for key in ("dn", "dz", "slope"):
                if key in s:
                    values[key] = s[key]
            origin = by_name.get(s.get("from"))
            if origin:
                wires.append([origin, "p", nid, "from"])
        d = depth.get(origin, -1) + 1
        depth[nid] = d
        row = column.get(d, 0)
        column[d] = row + 1
        by_name[s["point"]] = nid
        nodes.append({"id": nid, "type": "point", "pos": [d * 210.0, row * 130.0],
                      "values": values, "fields": {"name": s["point"]}})
    right = (max(depth.values()) + 1) * 210.0 if depth else 0.0
    row = 0
    for s in steps:
        if "shape" not in s:
            continue
        k += 1
        nid = "n%d" % k
        props = s.get("properties")
        nodes.append({"id": nid, "type": "shape", "pos": [right, row * 170.0], "values": {},
                      "fields": {"name": s["shape"], "kind": s.get("kind", "Solid"),
                                 "fill": s.get("fill", ""),
                                 "properties": json.dumps(props) if props else ""}})
        row += 1
        port = 1
        for p in s.get("points") or []:
            if p in by_name:
                wires.append([by_name[p], "p", nid, "p%d" % port])
                port += 1
    return a


# -------------------------------------------------------------------------
#  A worked example
# -------------------------------------------------------------------------

def example_mse_wall():
    """Reinforced soil wall: one custom node "Backfill layer" repeated 5 times,
    each layer on the previous one; the lower layers have a drain at the face."""
    a = new_template()
    a["params"] = {
        "layers": {"value": 5, "min": 1, "max": 12, "desc": "number of backfill layers"},
        "H": {"value": 0.6, "min": 0.3, "max": 1.0, "desc": "layer thickness"},
        "B": {"value": 4.0, "min": 2.0, "max": 8.0, "desc": "reinforcement length"},
        "drain_layers": {"value": 3, "min": 0, "max": 12, "desc": "lower layers with a drain"},
        "drain_w": {"value": 0.5, "min": 0.2, "max": 1.0, "desc": "drain width"},
        "setback": {"value": 0.1, "min": 0.0, "max": 0.5, "desc": "face step per layer"},
    }

    def node(nid, ntype, x, y, values=None, **fields):
        return {"id": nid, "type": ntype, "pos": [float(x), float(y)],
                "values": values or {}, "fields": fields}

    drain = "drain_w if i < drain_layers else 0"
    inner = [
        node("n1", "group_in", 0, 120),
        node("n2", "point", 230, 0, {"dn": drain}, name="D"),
        node("n3", "point", 450, 0, {"dz": "h"}, name="DT"),
        node("n4", "point", 230, 150, {"dn": "width"}, name="E"),
        node("n5", "point", 450, 150, {"dz": "h"}, name="ET"),
        node("n6", "point", 230, 300, {"dz": "h"}, name="T"),
        node("n7", "point", 450, 300, {"dn": "setback"}, name="Next"),
        node("n8", "shape", 700, 0, name="Backfill", kind="Solid", fill="Soil",
             properties=""),
        node("n9", "shape", 700, 200, {"on": "i < drain_layers"}, name="Drain",
             kind="Solid", fill="Gravel", properties=""),
        node("n10", "shape", 700, 400, name="Grid", kind="Surface", fill="Geogrid",
             properties=""),
        node("n11", "group_out", 930, 320),
    ]
    wires = [["n1", "base", "n2", "from"], ["n2", "p", "n3", "from"],
             ["n1", "base", "n4", "from"], ["n4", "p", "n5", "from"],
             ["n1", "base", "n6", "from"], ["n6", "p", "n7", "from"],
             ["n2", "p", "n8", "p1"], ["n4", "p", "n8", "p2"],
             ["n5", "p", "n8", "p3"], ["n3", "p", "n8", "p4"],
             ["n1", "base", "n9", "p1"], ["n2", "p", "n9", "p2"],
             ["n3", "p", "n9", "p3"], ["n6", "p", "n9", "p4"],
             ["n6", "p", "n10", "p1"], ["n5", "p", "n10", "p2"],
             ["n7", "p", "n11", "top"]]
    inputs = [{"name": "base", "type": G.POINT}]
    inputs += [{"name": n, "type": G.NUM} for n in
               ("width", "h", "drain_layers", "drain_w", "setback")]
    a["groups"]["G1"] = {"title": "Backfill layer", "inputs": inputs,
                         "outputs": [{"name": "top", "type": G.POINT}],
                         "nodes": inner, "wires": wires}
    a["graph"]["nodes"] = [
        node("n20", "point", 0, 0, name="Toe"),
        node("n21", "group", 240, 0,
             {"width": "B", "h": "H", "drain_layers": "drain_layers",
              "drain_w": "drain_w", "setback": "setback", "count": "layers"},
             group="G1", carry={"base": "top"}),
    ]
    a["graph"]["wires"] = [["n20", "p", "n21", "base"]]
    return a

def _node_record(nid, ntype, x, y, values=None, **fields):
    return {"id": nid, "type": ntype, "pos": [float(x), float(y)],
            "values": values or {}, "fields": fields}


def _param(value, lo, hi, desc):
    return {"value": value, "min": lo, "max": hi, "desc": desc}


def example_wall():
    """Reinforced soil wall as it is built: a custom node "Wall course" (facing
    blocks with staggered joints, backfill, geogrid, drain) repeated upwards,
    plus the levelling pad, the coping, the drain pipe and the retained fill
    up to the natural ground."""
    a = new_template()
    a["params"] = {
        "layers": _param(5, 1, 12, "number of courses"),
        "H": _param(0.6, 0.3, 1.0, "course height"),
        "B": _param(4.0, 2.0, 8.0, "reinforcement length"),
        "setback": _param(0.1, 0.0, 0.5, "face step per course"),
        "face_t": _param(0.2, 0.1, 0.4, "facing block thickness"),
        "block": _param(1.5, 0.4, 3.0, "facing block length"),
        "joint": _param(0.01, 0.0, 0.05, "joint between blocks"),
        "drain_layers": _param(3, 0, 12, "lower courses with a drain"),
        "drain_w": _param(0.5, 0.2, 1.0, "drain width"),
        "pipe_r": _param(0.1, 0.05, 0.2, "drain pipe radius"),
        "pad_w": _param(0.6, 0.3, 1.0, "levelling pad width"),
        "pad_h": _param(0.3, 0.15, 0.6, "levelling pad height"),
        "cope_h": _param(0.2, 0.1, 0.5, "coping height"),
        "cut": _param(1.0, 0.3, 2.0, "excavation slope, height per metre"),
    }
    a["targets"] = {"ground": {"type": "surface", "default": "layers * H",
                               "desc": "natural ground behind the wall"}}
    drain = "drain_w if i < drain_layers else 0"
    inner = [
        _node_record("n1", "group_in", 0, 200),
        _node_record("n2", "layout", 230, -220,
                     {"length": "block - joint", "step": "block",
                      "first": "-block / 2 if i % 2 else 0"}, roll="0", copies="yes"),
        _node_record("n3", "rect", 470, -220, {"width": "face_t", "height": "h"}, name="Facing",
                     kind="Solid", fill="Concrete", properties="", anchor="bottom right"),
        _node_record("n4", "point", 230, 0, {"dn": drain}, name="D"),
        _node_record("n5", "point", 470, 0, {"dz": "h"}, name="DT"),
        _node_record("n6", "point", 230, 150, {"dn": "width"}, name="E"),
        _node_record("n7", "point", 470, 150, {"dz": "h"}, name="ET"),
        _node_record("n8", "point", 230, 300, {"dz": "h"}, name="T"),
        _node_record("n9", "point", 470, 300, {"dn": "setback"}, name="Next"),
        _node_record("n10", "shape", 720, 0, name="Backfill", kind="Solid", fill="Soil",
                     properties=""),
        _node_record("n11", "shape", 720, 200, {"on": "i < drain_layers"}, name="Drain",
                     kind="Solid", fill="Gravel", properties=""),
        _node_record("n12", "shape", 720, 400, name="Grid", kind="Surface", fill="Geogrid",
                     properties=""),
        _node_record("n13", "group_out", 960, 300),
    ]
    wires = [["n1", "base", "n3", "at"], ["n2", "layout", "n3", "along"],
             ["n1", "base", "n4", "from"], ["n4", "p", "n5", "from"],
             ["n1", "base", "n6", "from"], ["n6", "p", "n7", "from"],
             ["n1", "base", "n8", "from"], ["n8", "p", "n9", "from"],
             ["n4", "p", "n10", "p1"], ["n6", "p", "n10", "p2"],
             ["n7", "p", "n10", "p3"], ["n5", "p", "n10", "p4"],
             ["n1", "base", "n11", "p1"], ["n4", "p", "n11", "p2"],
             ["n5", "p", "n11", "p3"], ["n8", "p", "n11", "p4"],
             ["n8", "p", "n12", "p1"], ["n7", "p", "n12", "p2"],
             ["n9", "p", "n13", "top"]]
    numbers = ("width", "h", "drain_layers", "drain_w", "setback", "face_t", "block", "joint")
    inputs = [{"name": "base", "type": G.POINT}] + [{"name": n, "type": G.NUM} for n in numbers]
    a["groups"]["G1"] = {"title": "Wall course", "inputs": inputs,
                         "outputs": [{"name": "top", "type": G.POINT}],
                         "nodes": inner, "wires": wires}
    values = {n: n for n in numbers}
    values.update({"width": "B", "h": "H", "count": "layers"})
    # the back of the reinforced zone is a staircase: two points per course
    stairs_n = "B + setback * (layers - 1 - floor(i / 2))"
    stairs_z = "H * (layers - floor((i + 1) / 2))"
    nodes = [
        _node_record("n20", "point", 0, 0, name="Toe"),
        _node_record("n21", "group", 240, 0, values, group="G1", carry={"base": "top"}),
        _node_record("n30", "point", 0, 260, {"dn": "-face_t / 2"}, name="PadTop"),
        _node_record("n31", "rect", 240, 260, {"width": "pad_w", "height": "pad_h"}, name="Pad",
                     kind="Solid", fill="Concrete", properties="", anchor="top middle"),
        _node_record("n32", "point", 480, 0, {"dn": "-setback - face_t / 2"}, name="CopeAt"),
        _node_record("n33", "rect", 720, 0, {"width": "face_t + 0.2", "height": "cope_h"},
                     name="Coping", kind="Solid", fill="Concrete", properties="",
                     anchor="bottom middle"),
        _node_record("n34", "point", 0, 420, {"dn": "drain_w / 2", "dz": "pipe_r"}, name="PipeC"),
        _node_record("n35", "circle", 240, 420, {"r": "pipe_r", "on": "drain_layers > 0"},
                     name="Pipe", kind="Shell", fill="PVC", properties=""),
        _node_record("n40", "point", 0, 580, {"dn": "B"}, name="Back"),
        _node_record("n41", "to_surface", 240, 580, {"side": 1, "cut": "cut", "fill": 0.667},
                     name="Daylight", target="ground"),
        _node_record("n42", "points_formula", 240, 760, {"count": "2 * layers"}, name="Stair",
                     fdn=stairs_n, fdz=stairs_z),
        _node_record("n43", "shape", 500, 660, name="Retained", kind="Solid", fill="Soil",
                     properties=""),
    ]
    a["graph"]["nodes"] = nodes
    a["graph"]["wires"] = [
        ["n20", "p", "n21", "base"],
        ["n20", "p", "n30", "from"], ["n30", "p", "n31", "at"],
        ["n21", "top", "n32", "from"], ["n32", "p", "n33", "at"],
        ["n20", "p", "n34", "from"], ["n34", "p", "n35", "center"],
        ["n20", "p", "n40", "from"], ["n40", "p", "n41", "from"],
        ["n20", "p", "n42", "from"],
        ["n41", "p", "n43", "p1"], ["n42", "list", "n43", "p2"]]
    a["view"] = {"length": 12.0}
    return a


def example_tunnel():
    """Precast segmental lining: rings of segments (a custom node repeated
    around the circle), every other ring turned; an invert slab runs
    continuously."""
    a = new_template()
    a["params"] = {
        "R": _param(2.7, 2.5, 4.0, "inner radius"),
        "t": _param(0.3, 0.2, 0.6, "segment thickness"),
        "segments": _param(6, 4, 9, "segments in a ring"),
        "ring_w": _param(1.5, 1.0, 2.0, "ring width"),
        "joint": _param(0.02, 0.0, 0.1, "joint between rings"),
        "turn": _param(30.0, 0.0, 60.0, "turn of every other ring, degrees"),
        "axis_h": _param(1.8, 1.0, 2.0, "tunnel centre above the track level"),
    }
    inner = [
        _node_record("n1", "group_in", 0, 0),
        _node_record("n2", "ring", 260, 0,
                     {"r_in": "r_in", "r_out": "r_out", "a1": "90 + i * span + gap / 2",
                      "a2": "90 + (i + 1) * span - gap / 2"},
                     name="Segment", kind="Solid", fill="Concrete", properties=""),
    ]
    wires = [["n1", "center", "n2", "center"], ["n1", "rings", "n2", "along"]]
    a["groups"]["G1"] = {
        "title": "Lining segment",
        "inputs": [{"name": "center", "type": G.POINT}, {"name": "r_in", "type": G.NUM},
                   {"name": "r_out", "type": G.NUM}, {"name": "span", "type": G.NUM},
                   {"name": "gap", "type": G.NUM}, {"name": "rings", "type": G.LAYOUT}],
        "outputs": [], "nodes": inner, "wires": wires}
    low = "sqrt(max(R ** 2 - axis_h ** 2, 0.01)) - 0.02"
    deep = "sqrt(max(R ** 2 - (axis_h + 0.35) ** 2, 0.01))"
    a["graph"]["nodes"] = [
        _node_record("n20", "point", 0, 0, {"dz": "axis_h"}, name="C"),
        _node_record("n21", "layout", 230, 0,
                     {"length": "ring_w - joint", "step": "ring_w"},
                     roll="turn if k % 2 else 0", copies="yes"),
        _node_record("n22", "group", 460, 0,
                     {"r_in": "R", "r_out": "R + t", "span": "360 / segments", "gap": 0.6,
                      "count": "segments"}, group="G1", carry={}),
        _node_record("n23", "point", 0, 260, {"dn": "-(%s)" % low}, name="S1"),
        _node_record("n24", "point", 0, 420, {"dn": low}, name="S2"),
        _node_record("n25", "point", 230, 420, {"dn": deep, "dz": -0.35}, name="S3"),
        _node_record("n26", "point", 230, 260, {"dn": "-(%s)" % deep, "dz": -0.35}, name="S4"),
        _node_record("n27", "shape", 460, 340, name="Slab", kind="Solid", fill="Concrete",
                     properties=""),
    ]
    a["graph"]["wires"] = [["n20", "p", "n21", "pivot"], ["n20", "p", "n22", "center"],
                           ["n21", "layout", "n22", "rings"],
                           ["n23", "p", "n27", "p1"], ["n24", "p", "n27", "p2"],
                           ["n25", "p", "n27", "p3"], ["n26", "p", "n27", "p4"]]
    a["view"] = {"length": 9.0}
    return a


def example_bridge():
    """Reinforced concrete girder bridge: the deck and the girders in spans
    with joints, a pier cap and a wall pier under every joint. The profile is
    the road surface."""
    a = new_template()
    a["params"] = {
        "span": _param(24.0, 12.0, 42.0, "span length"),
        "joint": _param(0.04, 0.0, 0.2, "expansion joint"),
        "deck_w": _param(10.0, 7.0, 16.0, "deck width"),
        "deck_t": _param(0.25, 0.18, 0.4, "deck thickness"),
        "girders": _param(4, 2, 6, "number of girders"),
        "girder_s": _param(2.6, 1.8, 3.0, "girder spacing"),
        "girder_h": _param(1.2, 0.8, 2.0, "girder depth"),
        "web": _param(0.3, 0.2, 0.6, "girder width"),
        "cap_h": _param(0.9, 0.6, 1.5, "pier cap depth"),
        "bury": _param(0.5, 0.0, 2.0, "pier depth below the ground"),
        "pier_w": _param(4.0, 2.0, 7.0, "pier width"),
        "pier_l": _param(1.2, 0.8, 2.5, "pier size along the axis"),
    }
    inner = [
        _node_record("n1", "group_in", 0, 120),
        _node_record("n2", "point", 230, 0, {"dn": "-w / 2"}, name="A"),
        _node_record("n3", "point", 230, 150, {"dn": "w / 2"}, name="B"),
        _node_record("n4", "point", 450, 150, {"dz": "-h"}, name="C"),
        _node_record("n5", "point", 450, 0, {"dz": "-h"}, name="D"),
        _node_record("n6", "shape", 700, 0, name="Girder", kind="Solid", fill="Concrete",
                     properties=""),
        _node_record("n7", "point", 230, 300, {"dn": "spacing"}, name="Next"),
        _node_record("n8", "group_out", 700, 300),
    ]
    wires = [["n1", "top", "n2", "from"], ["n1", "top", "n3", "from"],
             ["n3", "p", "n4", "from"], ["n2", "p", "n5", "from"],
             ["n2", "p", "n6", "p1"], ["n3", "p", "n6", "p2"], ["n4", "p", "n6", "p3"],
             ["n5", "p", "n6", "p4"], ["n1", "spans", "n6", "along"],
             ["n1", "top", "n7", "from"], ["n7", "p", "n8", "next"]]
    a["groups"]["G1"] = {
        "title": "Girder",
        "inputs": [{"name": "top", "type": G.POINT}, {"name": "w", "type": G.NUM},
                   {"name": "h", "type": G.NUM}, {"name": "spacing", "type": G.NUM},
                   {"name": "spans", "type": G.LAYOUT}],
        "outputs": [{"name": "next", "type": G.POINT}], "nodes": inner, "wires": wires}
    nodes = [
        _node_record("n20", "layout", 0, -220, {"length": "span - joint", "step": "span",
                                                "first": "joint / 2"}, roll="0"),
        _node_record("n21", "layout", 0, 620, {"length": "pier_l", "step": "span",
                                               "first": "-pier_l / 2"}, roll="0"),
        _node_record("n22", "point", 0, 0, {"dn": "-deck_w / 2"}, name="D1"),
        _node_record("n23", "point", 230, 0, {"dn": "deck_w"}, name="D2"),
        _node_record("n24", "point", 460, 0, {"dz": "-deck_t"}, name="D3"),
        _node_record("n25", "point", 230, 130, {"dz": "-deck_t"}, name="D4"),
        _node_record("n26", "shape", 690, -100, name="Deck", kind="Solid", fill="Concrete",
                     properties=""),
        _node_record("n27", "point", 0, 270,
                     {"dn": "-(girders - 1) * girder_s / 2", "dz": "-deck_t"}, name="G0"),
        _node_record("n28", "group", 260, 270,
                     {"w": "web", "h": "girder_h", "spacing": "girder_s", "count": "girders"},
                     group="G1", carry={"top": "next"}),
    ]
    wires = [["n22", "p", "n23", "from"], ["n23", "p", "n24", "from"],
             ["n22", "p", "n25", "from"],
             ["n22", "p", "n26", "p1"], ["n23", "p", "n26", "p2"],
             ["n24", "p", "n26", "p3"], ["n25", "p", "n26", "p4"],
             ["n20", "layout", "n26", "along"], ["n20", "layout", "n28", "spans"],
             ["n27", "p", "n28", "top"]]
    top = "-(deck_t + girder_h)"
    base = "%s - cap_h" % top
    nodes += [
        _node_record("n40", "point", 260, 460, {"dn": "-(deck_w - 1) / 2", "dz": top},
                     name="Cap1"),
        _node_record("n41", "point", 490, 460, {"dn": "deck_w - 1"}, name="Cap2"),
        _node_record("n42", "point", 720, 460, {"dz": "-cap_h"}, name="Cap3"),
        _node_record("n43", "point", 490, 590, {"dz": "-cap_h"}, name="Cap4"),
        _node_record("n44", "shape", 950, 460, name="Cap", kind="Solid", fill="Concrete",
                     properties=""),
        _node_record("n80", "point", 260, 760, {"dn": "-pier_w / 2", "dz": base}, name="Pier1"),
        _node_record("n81", "point", 490, 760, {"dn": "pier_w"}, name="Pier2"),
        _node_record("n82", "target", 720, 760, {"dn": "pier_w / 2", "dz": "-bury"},
                     name="Pier3", target="ground"),
        _node_record("n83", "target", 490, 900, {"dn": "-pier_w / 2", "dz": "-bury"},
                     name="Pier4", target="ground"),
        _node_record("n84", "shape", 950, 760, name="Pier", kind="Solid", fill="Concrete",
                     properties=""),
    ]
    wires += [["n40", "p", "n41", "from"], ["n41", "p", "n42", "from"],
              ["n40", "p", "n43", "from"],
              ["n40", "p", "n44", "p1"], ["n41", "p", "n44", "p2"],
              ["n42", "p", "n44", "p3"], ["n43", "p", "n44", "p4"],
              ["n80", "p", "n81", "from"],
              ["n80", "p", "n84", "p1"], ["n81", "p", "n84", "p2"],
              ["n82", "p", "n84", "p3"], ["n83", "p", "n84", "p4"],
              ["n21", "layout", "n44", "along"], ["n21", "layout", "n84", "along"]]
    a["targets"] = {"ground": {"type": "surface", "default": -7.85,
                               "desc": "ground under the piers"}}
    a["graph"]["nodes"], a["graph"]["wires"] = nodes, wires
    a["view"] = {"length": 72.0}
    return a


def example_road():
    """A road on terrain: pavement, and side slopes that meet the ground
    surface - in cut they rise, in fill they fall."""
    a = new_template()
    a["params"] = {
        "width": _param(8.0, 5.0, 24.0, "road width"),
        "crossfall": _param(0.02, 0.0, 0.08, "crossfall from the centre"),
        "pave": _param(0.3, 0.1, 0.8, "pavement thickness"),
        "cut": _param(1.0, 0.3, 2.0, "cut slope, height per metre"),
        "fill": _param(0.667, 0.3, 1.0, "fill slope, height per metre"),
    }
    a["targets"] = {"ground": {"type": "surface", "default": -2.0, "desc": "existing ground"}}
    drop = "-width / 2 * crossfall"
    nodes = [
        _node_record("n1", "point", 0, 150, name="CL"),
        _node_record("n2", "point", 230, 0, {"dn": "-width / 2", "dz": drop}, name="L"),
        _node_record("n3", "point", 230, 300, {"dn": "width / 2", "dz": drop}, name="R"),
        _node_record("n4", "to_surface", 480, 0, {"side": -1, "cut": "cut", "fill": "fill"},
                     name="TL", target="ground"),
        _node_record("n5", "to_surface", 480, 300, {"side": 1, "cut": "cut", "fill": "fill"},
                     name="TR", target="ground"),
        _node_record("n6", "point", 480, 150, {"dz": "-pave"}, name="CB"),
        _node_record("n7", "point", 480, 450, {"dz": "-pave"}, name="RB"),
        _node_record("n8", "point", 480, -150, {"dz": "-pave"}, name="LB"),
        _node_record("n9", "shape", 760, 150, name="Pavement", kind="Solid", fill="Asphalt",
                     properties=""),
        _node_record("n10", "shape", 760, 420, name="Slopes", kind="Surface", fill="Soil",
                     properties=""),
    ]
    wires = [["n1", "p", "n2", "from"], ["n1", "p", "n3", "from"],
             ["n2", "p", "n4", "from"], ["n3", "p", "n5", "from"],
             ["n1", "p", "n6", "from"], ["n3", "p", "n7", "from"], ["n2", "p", "n8", "from"],
             ["n2", "p", "n9", "p1"], ["n1", "p", "n9", "p2"], ["n3", "p", "n9", "p3"],
             ["n7", "p", "n9", "p4"], ["n6", "p", "n9", "p5"], ["n8", "p", "n9", "p6"],
             ["n4", "p", "n10", "p1"], ["n2", "p", "n10", "p2"], ["n1", "p", "n10", "p3"],
             ["n3", "p", "n10", "p4"], ["n5", "p", "n10", "p5"]]
    a["graph"]["nodes"], a["graph"]["wires"] = nodes, wires
    return a


def example_anchors(block="Demo bolt"):
    """A strip footing with rows of anchor bolts: a list of points feeds a
    block element, repeated along the axis; the bolts cut their holes."""
    a = new_template()
    a["params"] = {
        "width": _param(1.6, 0.8, 4.0, "footing width"),
        "height": _param(1.0, 0.5, 2.0, "footing height"),
        "bolts": _param(4, 2, 8, "bolts across"),
        "edge": _param(0.25, 0.1, 0.6, "from the bolt row to the edge"),
        "spacing": _param(2.0, 0.5, 6.0, "distance between bolt rows"),
    }
    a["graph"]["nodes"] = [
        _node_record("n1", "point", 0, 0, {"dn": "-width / 2"}, name="A"),
        _node_record("n2", "point", 230, 0, {"dn": "width"}, name="B"),
        _node_record("n3", "point", 460, 0, {"dz": "-height"}, name="C"),
        _node_record("n4", "point", 230, 140, {"dz": "-height"}, name="D"),
        _node_record("n5", "shape", 700, 0, name="Footing", kind="Solid", fill="Concrete",
                     properties=""),
        _node_record("n6", "points_row", 230, 300,
                     {"dn": "(width - 2 * edge) / (bolts - 1)", "count": "bolts"}, name="Q"),
        _node_record("n7", "point", 0, 300, {"dn": "-width / 2 + edge", "dz": -0.4}, name="O"),
        _node_record("n8", "layout", 230, 500, {"step": "spacing", "first": "spacing / 2"},
                     roll="0"),
        _node_record("n9", "element", 500, 340, name="Bolts", block=block, role="Both",
                     facing="Up"),
    ]
    a["graph"]["wires"] = [
        ["n1", "p", "n2", "from"], ["n2", "p", "n3", "from"], ["n1", "p", "n4", "from"],
        ["n1", "p", "n5", "p1"], ["n2", "p", "n5", "p2"], ["n3", "p", "n5", "p3"],
        ["n4", "p", "n5", "p4"], ["n7", "p", "n6", "from"], ["n6", "list", "n9", "at"],
        ["n8", "layout", "n9", "along"]]
    a["view"] = {"length": 8.0}
    return a
