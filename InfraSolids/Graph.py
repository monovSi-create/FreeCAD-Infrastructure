# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraSolids/Graph.py
#
# Engine of a NODE GRAPH section template (visual programming). Pure Python:
# no FreeCAD document, no Qt (tested by tests/smoke_graph.py). The result has
# the same form as Assembly.evaluate (points, shapes, errors, sources, links),
# so solids, parts and assemblies work with graph templates unchanged;
# Assembly.evaluate calls run() when the template has a "graph" key.
#
#   {"params": {...},                                  (as for rule templates)
#    "graph":  {"nodes": [node], "wires": [[from_id, out, to_id, in]]},
#    "groups": {"G1": {"title", "inputs": [{"name", "type", "default"}],
#                      "outputs": [{"name", "type"}], "nodes": [], "wires": []}}}
#
#   node = {"id": "n1", "type": "point", "pos": [x, y],
#           "values": {input: number | expression},   (unwired inputs)
#           "fields": {...}}                          (name, kind, expr ...)
#
# A GROUP is a custom node: a graph of its own with named inputs / outputs
# (inside it the nodes "group_in" / "group_out"). A node {"type": "group",
# "fields": {"group": "G1", "carry": {input: output}}} may REPEAT it: input
# "count" > 1 builds it that many times; a CARRIED input takes, from the second
# pass on, the value the named output had in the previous pass (so layers stack
# on each other). Inside the group the expressions see i (pass 0, 1 ...), n
# (number of passes) and the numeric group inputs by name. Names of points and
# shapes made in a repeated group get the pass number (or use {i} in the name).

import collections
from InfraSolids import Assembly as AS
from InfraSolids import Sketch as SK
from InfraSolids import PyNode as PY
from InfraSolids import Targets as TG

MAX_DEPTH = 8
MAX_PASSES = 500
MAX_EVALS = 20000

NUM, POINT, LAYOUT = "num", "point", "layout"
NUMS, POINTS = "nums", "points"         # lists
LIST_OF = {NUM: NUMS, POINT: POINTS}
TYPE_NAMES = {NUM: "number", POINT: "point", LAYOUT: "layout",
              NUMS: "list of numbers", POINTS: "list of points"}
ROLES = ("Separate", "Cut", "Both")
FACINGS = ("Up", "Down", "Left", "Right", "Along", "Back")
MAX_ITEMS = 5000
COMPARE_OPS = ("<", "<=", "=", "!=", ">=", ">")
LOGIC_OPS = ("AND", "OR", "XOR", "NAND", "NOR")
# how a custom node is repeated
LOOP_COUNT, LOOP_EACH, LOOP_WHILE = "count", "each", "while"
LOOPS = (LOOP_COUNT, LOOP_EACH, LOOP_WHILE)
WHILE_DEFAULT_MAX = 100
ARC_STEP = 5.0          # degrees per chord of a ring segment
# which point of a rectangle stands at its input "at": (share of width, of height)
ANCHORS = collections.OrderedDict((
    ("bottom left", (0.0, 0.0)), ("bottom middle", (0.5, 0.0)), ("bottom right", (1.0, 0.0)),
    ("middle", (0.5, 0.5)),
    ("top left", (0.0, 1.0)), ("top middle", (0.5, 1.0)), ("top right", (1.0, 1.0))))


def _inp(name, typ=NUM, default=0.0):
    return (name, typ, default)


# type: title, inputs, outputs, fields (name, default)
NODE_TYPES = {
    "number": ("Number", [], [("v", NUM)], [("value", 1.0)]),
    "param": ("Parameter", [], [("v", NUM)], [("param", "")]),
    "context": ("Station", [], [("s", NUM), ("grade", NUM), ("z", NUM)], []),
    "index": ("Pass number", [], [("i", NUM), ("n", NUM)], []),
    "math": ("Formula", [_inp("a"), _inp("b"), _inp("c"), _inp("d")], [("v", NUM)],
             [("expr", "a + b")]),
    "switch": ("If / else", [_inp("cond", NUM, 1.0), _inp("a", NUM, 1.0), _inp("b")],
               [("v", NUM)], []),
    "point": ("Point", [_inp("from", POINT, None), _inp("dn"), _inp("dz"), _inp("slope")],
              [("p", POINT)], [("name", "P")]),
    "polar": ("Point by angle", [_inp("from", POINT, None), _inp("angle"),
                                 _inp("length", NUM, 1.0)], [("p", POINT)], [("name", "P")]),
    "between": ("Point between", [_inp("p1", POINT, None), _inp("p2", POINT, None),
                                  _inp("t", NUM, 0.5)], [("p", POINT)], [("name", "M")]),
    "to_level": ("Slope to level", [_inp("from", POINT, None), _inp("slope", NUM, 1.0),
                                    _inp("level")], [("p", POINT)], [("name", "T")]),
    "meet": ("Lines meet", [_inp("p1", POINT, None), _inp("p2", POINT, None),
                            _inp("p3", POINT, None), _inp("p4", POINT, None)],
             [("p", POINT)], [("name", "X")]),
    "coords": ("Coordinates", [_inp("p", POINT, None)], [("n", NUM), ("dz", NUM)], []),
    "target": ("Target", [_inp("dn"), _inp("dz")], [("v", NUM), ("p", POINT)],
               [("name", "G"), ("target", "")]),
    "to_surface": ("Slope to surface", [_inp("from", POINT, None), _inp("side", NUM, 1.0),
                                        _inp("cut", NUM, 1.0), _inp("fill", NUM, 0.667),
                                        _inp("dist", NUM, 100.0)], [("p", POINT)],
                   [("name", "T"), ("target", "")]),
    "switch_point": ("If / else point", [_inp("cond", NUM, 1.0), _inp("a", POINT, None),
                                         _inp("b", POINT, None)], [("p", POINT)], []),
    "compare": ("Compare", [_inp("a"), _inp("b")], [("v", NUM)], [("op", ">")]),
    "logic": ("And / or", [_inp("a"), _inp("b")], [("v", NUM)], [("op", "AND")]),
    "not": ("Not", [_inp("a")], [("v", NUM)], []),
    "in_range": ("In range", [_inp("x"), _inp("min"), _inp("max", NUM, 1.0)], [("v", NUM)], []),
    "select": ("Choose by number", [_inp("index"), _inp("v0"), _inp("v1"), _inp("v2"), _inp("v3")],
               [("v", NUM)], []),
    "loop_range": ("For from ... to", [_inp("from"), _inp("to", NUM, 10.0), _inp("step", NUM, 1.0)],
                   [("list", NUMS)], []),
    "loop_while": ("While", [_inp("start", NUM, 1.0), _inp("a"), _inp("b")],
                   [("list", NUMS), ("last", NUM)], [("expr", "x < 100"), ("fnext", "x * 2")]),
    "loop_points": ("For each point", [_inp("list", POINTS, None), _inp("a"), _inp("b")],
                    [("list", POINTS)], [("name", "L"), ("fdn", "pn"), ("fdz", "pz + 1")]),
    "filter": ("Filter numbers", [_inp("list", NUMS, None), _inp("a"), _inp("b")],
               [("list", NUMS)], [("expr", "x > 0")]),
    "filter_points": ("Filter points", [_inp("list", POINTS, None), _inp("a"), _inp("b")],
                      [("list", POINTS)], [("expr", "pn > 0")]),
    "reduce": ("Accumulate", [_inp("list", NUMS, None), _inp("start"), _inp("a"), _inp("b")],
               [("v", NUM)], [("expr", "acc + x")]),
    "python": ("Python", [], [], [("name", "Y"), ("code", PY.DEFAULT_CODE),
                                  ("inputs", PY.DEFAULT_INPUTS), ("outputs", PY.DEFAULT_OUTPUTS)]),
    "series": ("Number series", [_inp("start"), _inp("step", NUM, 1.0), _inp("count", NUM, 5.0)],
               [("list", NUMS)], []),
    "map": ("Formula for a list", [_inp("list", NUMS, None), _inp("a"), _inp("b")],
            [("list", NUMS)], [("expr", "x * 2")]),
    "points_row": ("Row of points", [_inp("from", POINT, None), _inp("dn", NUM, 1.0), _inp("dz"),
                                     _inp("count", NUM, 5.0)], [("list", POINTS)], [("name", "Q")]),
    "points_arc": ("Points on a circle", [_inp("center", POINT, None), _inp("r", NUM, 1.0),
                                          _inp("a1"), _inp("a2", NUM, 180.0),
                                          _inp("count", NUM, 7.0)],
                   [("list", POINTS)], [("name", "C")]),
    "points_formula": ("Points by formula", [_inp("from", POINT, None), _inp("count", NUM, 11.0),
                                             _inp("a"), _inp("b")], [("list", POINTS)],
                       [("name", "F"), ("fdn", "i * 0.5"), ("fdz", "0")]),
    "points_xy": ("Points from numbers", [_inp("from", POINT, None), _inp("dn", NUMS, None),
                                          _inp("dz", NUMS, None)], [("list", POINTS)],
                  [("name", "N")]),
    "move": ("Move / mirror points", [_inp("list", POINTS, None), _inp("dn"), _inp("dz"),
                                      _inp("angle"), _inp("pivot", POINT, None)],
             [("list", POINTS)], [("name", "V"), ("mirror", "no")]),
    "join": ("Join lists", [], [("list", POINTS)], []),
    "item": ("Item of a list", [_inp("list", POINTS, None), _inp("index")], [("p", POINT)], []),
    "count": ("Length of a list", [_inp("list", POINTS, None)], [("v", NUM)], []),
    "element": ("Block element", [_inp("at", POINTS, None), _inp("angle"), _inp("yaw"),
                                  _inp("shift"), _inp("center", POINT, None),
                                  _inp("on", NUM, 1.0), _inp("along", LAYOUT, None)],
                [], [("name", "E"), ("block", ""), ("role", "Separate"), ("facing", "Up")]),
    "shape": ("Contour", [], [], [("name", "Body"), ("kind", "Solid"), ("fill", ""),
                                  ("properties", "")]),
    "ring": ("Ring segment", [_inp("center", POINT, None), _inp("r_in", NUM, 2.7),
                              _inp("r_out", NUM, 3.0), _inp("a1"), _inp("a2", NUM, 60.0),
                              _inp("on", NUM, 1.0), _inp("along", LAYOUT, None)],
             [], [("name", "Ring"), ("kind", "Solid"), ("fill", ""), ("properties", "")]),
    "rect": ("Rectangle", [_inp("at", POINT, None), _inp("width", NUM, 1.0),
                           _inp("height", NUM, 1.0), _inp("on", NUM, 1.0),
                           _inp("along", LAYOUT, None)],
             [], [("name", "Body"), ("kind", "Solid"), ("fill", ""), ("properties", ""),
                  ("anchor", "bottom left")]),
    "circle": ("Circle", [_inp("center", POINT, None), _inp("r", NUM, 0.5), _inp("on", NUM, 1.0),
                          _inp("along", LAYOUT, None)],
               [], [("name", "Round"), ("kind", "Solid"), ("fill", ""), ("properties", "")]),
    "layout": ("Along the axis", [_inp("length"), _inp("step"), _inp("first"),
                                  _inp("count"), _inp("pivot", POINT, None)],
               [("layout", LAYOUT)], [("roll", "0"), ("copies", "no")]),
    "sketch": ("Drawing", [_inp("along", LAYOUT, None)], [], []),
    "group": ("Group", [], [], [("group", "")]),
    "group_in": ("Inputs", [], [], []),
    "group_out": ("Outputs", [], [], []),
    "rules": ("Rule block", [], [], []),
}


class GraphError(Exception):
    pass


def scope_of(asm, name=None):
    """The graph of the root (name None) or of a group definition."""
    if name is None:
        return asm["graph"]
    return asm["groups"][name]


def node_by_id(graph, nid):
    for n in graph.get("nodes", []):
        if n["id"] == nid:
            return n
    return None


def wire_into(graph, nid, port):
    for w in graph.get("wires", []):
        if w[2] == nid and w[3] == port:
            return w
    return None


def shape_ports(graph, node):
    """p1 .. pN of a contour node: up to the last wired one plus a free one."""
    last = 0
    for w in graph.get("wires", []):
        if w[2] == node["id"] and w[3].startswith("p") and w[3][1:].isdigit():
            last = max(last, int(w[3][1:]))
    return ["p%d" % i for i in range(1, max(last + 1, 3) + 1)]


def ports(asm, node, scope=None):
    """([(input, type, default)], [(output, type)]) of a node."""
    t = node["type"]
    if t == "group":
        g = (asm.get("groups") or {}).get(node.get("fields", {}).get("group"))
        if g is None:
            return [_inp("count", NUM, 1)], []
        ins = [_inp(i["name"], i["type"], i.get("default", 0.0 if i["type"] == NUM else None))
               for i in g.get("inputs", [])]
        outs = [(o["name"], o["type"]) for o in g.get("outputs", [])]
        mode = loop_of(node)
        if mode == LOOP_EACH:           # the walked input takes the whole list
            each = node["fields"].get("each")
            ins = [(n_, LIST_OF.get(t_, t_), None) if n_ == each else (n_, t_, d_)
                   for n_, t_, d_ in ins]
        if mode != LOOP_COUNT or "count" in node.get("values", {}) or \
                wire_into(scope_of(asm, scope), node["id"], "count") is not None:
            # a repeated node also gives the list of every pass
            outs += [(name + "_all", LIST_OF[typ]) for name, typ in list(outs) if typ in LIST_OF]
        if mode == LOOP_EACH:
            return ins, outs
        return ins + [_inp("count", NUM, WHILE_DEFAULT_MAX if mode == LOOP_WHILE else 1)], outs
    if t == "python":
        try:
            return ([_inp(n_, t_, 0.0 if t_ == NUM else None)
                     for n_, t_ in PY.parse_ports(field(node, "inputs"))],
                    PY.parse_ports(field(node, "outputs")))
        except PY.PyNodeError:
            return [], []
    if t == "sketch":
        sk = SK.normalized(asm.get("sketch"))
        ins = [_inp(c["name"], NUM, None) for c in sk["constraints"] if c.get("name")]
        outs = [(n_, POINT) for n_ in SK.point_names(sk)]
        outs += [(n_, POINTS) for n_ in SK.figure_names(sk)]
        return ins + [_inp("along", LAYOUT, None)], outs
    if t in ("group_in", "group_out"):
        g = (asm.get("groups") or {}).get(scope) or {}
        if t == "group_in":
            return [], [(i["name"], i["type"]) for i in g.get("inputs", [])]
        return [_inp(o["name"], o["type"], None) for o in g.get("outputs", [])], []
    if t == "join":
        graph = scope_of(asm, scope)
        return [_inp(p, POINTS, None) for p in shape_ports(graph, node)], [("list", POINTS)]
    if t == "shape":
        graph = scope_of(asm, scope)
        ins = [_inp(p, POINTS, None) for p in shape_ports(graph, node)]
        return ins + [_inp("on", NUM, 1.0), _inp("along", LAYOUT, None)], []
    spec = NODE_TYPES.get(t)
    if spec is None:
        return [], []
    return list(spec[1]), list(spec[2])


def loop_of(node):
    mode = node.get("fields", {}).get("loop") or LOOP_COUNT
    return mode if mode in LOOPS else LOOP_COUNT


def field(node, name):
    f = node.get("fields", {})
    if name in f:
        return f[name]
    for fname, default in NODE_TYPES.get(node["type"], ("", [], [], []))[3]:
        if fname == name:
            return default
    return None


class _Frame:
    """One pass through one graph (the root, or a group body)."""

    def __init__(self, run, graph, env, gname, inputs, suffix, path, top):
        self.run = run
        self.graph = graph
        self.env = env
        self.gname = gname          # group definition name, None = root
        self.inputs = inputs or {}
        self.suffix = suffix        # appended to names (repeated groups)
        self.path = path            # group node ids leading here
        self.top = top              # root node id that owns what is made here
        self.chain = []             # [(scope, group node id)] leading here
        self.memo = {}
        self.busy = set()
        self.by_id = {n["id"]: n for n in graph.get("nodes", [])}
        self.wires = {(w[2], w[3]): (w[0], w[1]) for w in graph.get("wires", [])}

    # -- values ----------------------------------------------------------
    def input(self, node, name, typ, default, required=True):
        """Value of an input port: the wire, else the typed value / default."""
        w = self.wires.get((node["id"], name))
        if w is not None:
            src = self.by_id.get(w[0])
            if src is None:
                raise GraphError("broken wire at %s" % name)
            out = self.outputs(src)
            v = out.get(w[1]) if out is not None else None
            if v is None:
                raise GraphError("")        # the cause is already reported
            if typ in (NUMS, POINTS) and not isinstance(v, list):
                v = [v]                     # a single value is a list of one
            return v
        v = node.get("values", {}).get(name, default)
        if typ == NUMS:
            if v is None and required:
                raise GraphError("input '%s' is not connected" % name)
            return [AS.eval_expr(v, self.env)] if v is not None else None
        if typ != NUM:
            if v is None and required:
                raise GraphError("input '%s' is not connected" % name)
            return v
        return AS.eval_expr(v, self.env)

    def outputs(self, node):
        nid = node["id"]
        if nid in self.memo:
            return self.memo[nid]
        if nid in self.busy:
            self.run.err("the nodes form a loop (use a repeated group instead)")
            return None
        self.busy.add(nid)
        self.run.count += 1
        out = None
        try:
            if self.run.count > MAX_EVALS:
                raise GraphError("too many nodes to build (runaway repeat?)")
            out = self.build(node)
        except (GraphError, AS.ExprError) as e:
            if str(e):
                self.run.err("%s: %s" % (self.title(node), e), self.top or nid)
        self.busy.discard(nid)
        self.memo[nid] = out
        return out

    def title(self, node):
        t = node["type"]
        base = field(node, "name") or NODE_TYPES.get(t, (t,))[0]
        if t == "group":
            g = (self.run.asm.get("groups") or {}).get(field(node, "group")) or {}
            base = g.get("title", "Group")
        return "%s%s" % (base, self.suffix)

    # -- nodes -----------------------------------------------------------
    def build(self, node):
        t = node["type"]
        if t == "number":
            return {"v": AS.eval_expr(field(node, "value"), self.env)}
        if t == "param":
            name = field(node, "param")
            if name not in self.env:
                raise GraphError("no parameter '%s'" % name)
            return {"v": self.env[name]}
        if t == "context":
            return {k: float(self.env.get(k, 0.0)) for k in ("s", "grade", "z")}
        if t == "index":
            return {"i": self.env.get("i", 0), "n": self.env.get("n", 1)}
        if t == "math":
            env = dict(self.env)
            for p in ("a", "b", "c", "d"):
                env[p] = self.input(node, p, NUM, 0.0)
            return {"v": AS.eval_expr(field(node, "expr"), env)}
        if t == "switch":
            cond = self.input(node, "cond", NUM, 1.0)
            port = "a" if cond else "b"
            return {"v": self.input(node, port, NUM, 1.0 if port == "a" else 0.0)}
        if t == "switch_point":
            cond = self.input(node, "cond", NUM, 1.0)
            return {"p": self.input(node, "a" if cond else "b", POINT, None)}
        if t in ("point", "polar", "between", "to_level", "meet"):
            return {"p": self.point(node)}
        if t in ("compare", "logic", "not", "in_range", "select"):
            return {"v": self.logic(node)}
        if t in ("loop_range", "loop_while", "loop_points", "filter", "filter_points", "reduce"):
            return getattr(self, t)(node)
        if t == "python":
            return self.python(node)
        if t in ("series", "map", "points_row", "points_arc", "points_formula",
                 "points_xy", "move", "join", "item", "count"):
            return getattr(self, "list_" + t)(node)
        if t == "element":
            self.element(node)
            return {}
        if t == "target":
            return self.target(node)
        if t == "to_surface":
            return {"p": self.to_surface(node)}
        if t == "coords":
            n, z = self.input(node, "p", POINT, None)
            return {"n": n, "dz": z}
        if t == "sketch":
            return self.sketch(node)
        if t == "shape":
            self.shape(node)
            return {}
        if t == "ring":
            self.ring(node)
            return {}
        if t in ("rect", "circle"):
            getattr(self, t)(node)
            return {}
        if t == "layout":
            return {"layout": self.layout(node)}
        if t == "group":
            return self.group(node)
        if t == "group_in":
            return dict(self.inputs)
        if t == "rules":
            self.rules(node)
            return {}
        if t == "group_out":
            return {}
        raise GraphError("unknown node type '%s'" % t)

    def point(self, node):
        t = node["type"]
        src = None
        if t in ("point", "polar", "to_level"):
            src = self.wires.get((node["id"], "from"))
            origin = self.input(node, "from", POINT, None, required=False)
            n0, z0 = origin if origin is not None else (0.0, 0.0)
        if t == "point":
            dn = self.input(node, "dn", NUM, 0.0)
            dz = self.input(node, "dz", NUM, 0.0)
            slope = self.input(node, "slope", NUM, 0.0)
            pt = (n0 + dn, z0 + dz + slope * dn)
        elif t == "polar":
            a = AS.math.radians(self.input(node, "angle", NUM, 0.0))
            ln = self.input(node, "length", NUM, 1.0)
            pt = (n0 + ln * AS.math.cos(a), z0 + ln * AS.math.sin(a))
        elif t == "to_level":
            slope = self.input(node, "slope", NUM, 1.0)
            level = self.input(node, "level", NUM, 0.0)
            if abs(slope) < 1e-12:
                raise GraphError("a level line never reaches another level")
            pt = (n0 + (level - z0) / slope, level)
        elif t == "between":
            a = self.input(node, "p1", POINT, None)
            b = self.input(node, "p2", POINT, None)
            k = self.input(node, "t", NUM, 0.5)
            pt = (a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k)
        else:
            a, b, c, d = [self.input(node, p, POINT, None) for p in ("p1", "p2", "p3", "p4")]
            r = (b[0] - a[0], b[1] - a[1])
            s = (d[0] - c[0], d[1] - c[1])
            den = r[0] * s[1] - r[1] * s[0]
            if abs(den) < 1e-12:
                raise GraphError("the lines are parallel")
            k = ((c[0] - a[0]) * s[1] - (c[1] - a[1]) * s[0]) / den
            pt = (a[0] + r[0] * k, a[1] + r[1] * k)
        return self.add_point(node, pt, src)

    def add_point(self, node, pt, src=None):
        pt = (float(pt[0]), float(pt[1]))
        name = self.run.name(self, node, self.run.points)
        self.run.points[name] = pt
        self.run.sources[name] = self.run.source(self, node)
        if src is not None:
            ref = self.run.point_of.get((self.path_key(),) + src)
            if ref is not None:
                self.run.links[name] = ref
        self.run.point_of[(self.path_key(), node["id"], "p")] = name
        return pt

    def made_by(self, node):
        """[(scope, node id)] from the root graph down to the node: what a
        selection of any of these nodes must highlight."""
        return self.chain + [(self.gname, node["id"])]

    # -- lists -----------------------------------------------------------
    def size(self, node, name, default):
        n = int(round(self.input(node, name, NUM, default)))
        if n > MAX_ITEMS:
            raise GraphError("a list of %d items is over %d" % (n, MAX_ITEMS))
        return max(0, n)

    def add_points(self, node, pts, src=None):
        """A list of points: each is a named point of the section."""
        names, out = [], []
        base = str(field(node, "name") or "Q")
        for i, pt in enumerate(pts):
            env = dict(self.env)
            env["i"] = i
            pt = (float(pt[0]), float(pt[1]))
            name = AS._name(base, env) if "{" in base else "%s%s_%d" % (base, self.suffix, i + 1)
            k = 2
            stem = name
            while name in self.run.points:
                name = "%s_%d" % (stem, k)
                k += 1
            self.run.points[name] = pt
            self.run.sources[name] = self.run.source(self, node)
            names.append(name)
            out.append(pt)
        self.run.point_of[(self.path_key(), node["id"], "list")] = names
        return {"list": out}

    def origin(self, node, name="from"):
        return self.input(node, name, POINT, None, required=False) or (0.0, 0.0)

    def list_series(self, node):
        start = self.input(node, "start", NUM, 0.0)
        step = self.input(node, "step", NUM, 1.0)
        return {"list": [start + step * i for i in range(self.size(node, "count", 5.0))]}

    def list_map(self, node):
        values = self.input(node, "list", NUMS, None)
        env = dict(self.env)
        env["a"] = self.input(node, "a", NUM, 0.0)
        env["b"] = self.input(node, "b", NUM, 0.0)
        out = []
        for i, x in enumerate(values):
            env["x"], env["i"], env["n"] = x, i, len(values)
            out.append(AS.eval_expr(field(node, "expr"), env))
        return {"list": out}

    def list_points_row(self, node):
        n0, z0 = self.origin(node)
        dn = self.input(node, "dn", NUM, 1.0)
        dz = self.input(node, "dz", NUM, 0.0)
        return self.add_points(node, [(n0 + dn * i, z0 + dz * i)
                                      for i in range(self.size(node, "count", 5.0))])

    def list_points_arc(self, node):
        cn, cz = self.origin(node, "center")
        r = self.input(node, "r", NUM, 1.0)
        a1 = self.input(node, "a1", NUM, 0.0)
        a2 = self.input(node, "a2", NUM, 180.0)
        n = self.size(node, "count", 7.0)
        full = abs(abs(a2 - a1) - 360.0) < 1e-6
        step = (a2 - a1) / (n if full else max(n - 1, 1))
        angles = [AS.math.radians(a1 + step * i) for i in range(n)]
        return self.add_points(node, [(cn + r * AS.math.cos(a), cz + r * AS.math.sin(a))
                                      for a in angles])

    def list_points_formula(self, node):
        n0, z0 = self.origin(node)
        count = self.size(node, "count", 11.0)
        env = dict(self.env)
        env["a"] = self.input(node, "a", NUM, 0.0)
        env["b"] = self.input(node, "b", NUM, 0.0)
        out = []
        for i in range(count):
            env["i"], env["n"] = i, count
            out.append((n0 + AS.eval_expr(field(node, "fdn"), env),
                        z0 + AS.eval_expr(field(node, "fdz"), env)))
        return self.add_points(node, out)

    def list_points_xy(self, node):
        n0, z0 = self.origin(node)
        xs = self.input(node, "dn", NUMS, None, required=False) or [0.0]
        ys = self.input(node, "dz", NUMS, None, required=False) or [0.0]
        count = max(len(xs), len(ys))
        if min(len(xs), len(ys)) not in (1, count):
            raise GraphError("the lists have %d and %d items" % (len(xs), len(ys)))
        return self.add_points(node, [(n0 + xs[i % len(xs)], z0 + ys[i % len(ys)])
                                      for i in range(count)])

    def list_move(self, node):
        pts = self.input(node, "list", POINTS, None)
        dn = self.input(node, "dn", NUM, 0.0)
        dz = self.input(node, "dz", NUM, 0.0)
        a = AS.math.radians(self.input(node, "angle", NUM, 0.0))
        pn, pz = self.origin(node, "pivot")
        mirror = field(node, "mirror") == "yes"
        out = []
        for n, z in pts:
            x, y = n - pn, z - pz
            if mirror:                  # to the other side of the pivot
                x = -x
            x, y = x * AS.math.cos(a) - y * AS.math.sin(a), x * AS.math.sin(a) + y * AS.math.cos(a)
            out.append((pn + x + dn, pz + y + dz))
        return self.add_points(node, out)

    def list_join(self, node):
        wired = sorted((int(p[1:]), p) for (nid, p) in self.wires
                       if nid == node["id"] and p[1:].isdigit())
        out, names = [], []
        for _k, port in wired:
            got = self.input(node, port, POINTS, None)
            out += got
            names += self.names_of(node, port, len(got))
        if len(out) > MAX_ITEMS:
            raise GraphError("a list of %d items is over %d" % (len(out), MAX_ITEMS))
        self.run.point_of[(self.path_key(), node["id"], "list")] = names
        return {"list": out}

    def names_of(self, node, port, count):
        """Point names behind a wired port ('' where there is none)."""
        src = self.wires.get((node["id"], port))
        got = self.run.point_of.get((self.path_key(),) + src) if src else None
        if isinstance(got, list):
            return list(got)
        return [got or ""] * count

    def list_item(self, node):
        pts = self.input(node, "list", POINTS, None)
        k = int(round(self.input(node, "index", NUM, 0.0)))
        if not -len(pts) <= k < len(pts):
            raise GraphError("item %d of a list of %d (the first is 0)" % (k, len(pts)))
        names = self.names_of(node, "list", len(pts))
        if names[k]:
            self.run.point_of[(self.path_key(), node["id"], "p")] = names[k]
        return {"p": pts[k]}

    def list_count(self, node):
        return {"v": float(len(self.input(node, "list", POINTS, None)))}

    # -- logic -----------------------------------------------------------
    def logic(self, node):
        t = node["type"]

        def num(port, default=0.0):
            return self.input(node, port, NUM, default)
        if t == "not":
            return float(not num("a"))
        if t == "in_range":
            return float(num("min") - 1e-9 <= num("x") <= num("max", 1.0) + 1e-9)
        if t == "select":
            k = int(round(num("index")))
            if not 0 <= k <= 3:
                raise GraphError("the index is 0, 1, 2 or 3, got %d" % k)
            return num("v%d" % k)           # only the chosen input is evaluated
        op = field(node, "op")
        a, b = num("a"), num("b")
        if t == "compare":
            same = abs(a - b) <= 1e-9
            table = {"<": a < b and not same, "<=": a < b or same, "=": same,
                     "!=": not same, ">=": a > b or same, ">": a > b and not same}
        else:
            x, y = bool(a), bool(b)
            table = {"AND": x and y, "OR": x or y, "XOR": x != y,
                     "NAND": not (x and y), "NOR": not (x or y)}
        if op not in table:
            raise GraphError("unknown operation '%s'" % op)
        return float(table[op])

    # -- loops over values -----------------------------------------------
    def loop_env(self, node, count):
        env = dict(self.env)
        env["a"] = self.input(node, "a", NUM, 0.0)
        env["b"] = self.input(node, "b", NUM, 0.0)
        env["n"] = count
        return env

    def loop_range(self, node):
        a = self.input(node, "from", NUM, 0.0)
        b = self.input(node, "to", NUM, 10.0)
        step = self.input(node, "step", NUM, 1.0)
        if abs(step) < 1e-12:
            raise GraphError("the step cannot be 0")
        span = (b - a) / step
        if span < -1e-9:
            raise GraphError("the step leads away from 'to'")
        count = int(AS.math.floor(span + 1e-9)) + 1
        if count > MAX_ITEMS:
            raise GraphError("a list of %d items is over %d" % (count, MAX_ITEMS))
        return {"list": [a + step * i for i in range(count)]}

    def loop_while(self, node):
        env = self.loop_env(node, 0)
        x = self.input(node, "start", NUM, 1.0)
        out = []
        while True:
            env["x"], env["i"] = x, len(out)
            if not AS.eval_expr(field(node, "expr"), env):
                return {"list": out, "last": x}
            if len(out) >= MAX_ITEMS:
                raise GraphError("the condition is still true after %d steps" % MAX_ITEMS)
            out.append(x)
            x = float(AS.eval_expr(field(node, "fnext"), env))

    def loop_points(self, node):
        pts = self.input(node, "list", POINTS, None)
        env = self.loop_env(node, len(pts))
        out = []
        for i, (pn, pz) in enumerate(pts):
            env["pn"], env["pz"], env["i"] = pn, pz, i
            out.append((AS.eval_expr(field(node, "fdn"), env),
                        AS.eval_expr(field(node, "fdz"), env)))
        return self.add_points(node, out)

    def filter(self, node):
        values = self.input(node, "list", NUMS, None)
        env = self.loop_env(node, len(values))
        out = []
        for i, x in enumerate(values):
            env["x"], env["i"] = x, i
            if AS.eval_expr(field(node, "expr"), env):
                out.append(x)
        return {"list": out}

    def filter_points(self, node):
        pts = self.input(node, "list", POINTS, None)
        names = self.names_of(node, "list", len(pts))
        env = self.loop_env(node, len(pts))
        out, kept = [], []
        for i, (pn, pz) in enumerate(pts):
            env["pn"], env["pz"], env["i"] = pn, pz, i
            if AS.eval_expr(field(node, "expr"), env):
                out.append((pn, pz))
                kept.append(names[i] if i < len(names) else "")
        self.run.point_of[(self.path_key(), node["id"], "list")] = kept
        return {"list": out}

    def reduce(self, node):
        values = self.input(node, "list", NUMS, None)
        env = self.loop_env(node, len(values))
        acc = self.input(node, "start", NUM, 0.0)
        for i, x in enumerate(values):
            env["x"], env["i"], env["acc"] = x, i, acc
            acc = float(AS.eval_expr(field(node, "expr"), env))
        return {"v": acc}

    # -- Python ----------------------------------------------------------
    def python(self, node):
        try:
            ins = PY.parse_ports(field(node, "inputs"))
            outs = PY.parse_ports(field(node, "outputs"))
            values = {}
            for name, typ in ins:
                values[name] = self.input(node, name, typ, 0.0 if typ == NUM else None)
            env = {k: v for k, v in self.env.items() if isinstance(v, (int, float))}
            got = PY.run(str(field(node, "code") or ""), values, env, outs, MAX_ITEMS)
        except PY.PyNodeError as e:
            raise GraphError(str(e))
        base = "%s%s" % (field(node, "name") or "Y", self.suffix)
        for name, typ in outs:          # points made by code are section points
            if typ not in (POINT, POINTS):
                continue
            pts = [got[name]] if typ == POINT else got[name]
            names = []
            for k, pt in enumerate(pts):
                stem = "%s_%s" % (base, name) if typ == POINT else "%s_%s_%d" % (base, name, k + 1)
                pname, j = stem, 2
                while pname in self.run.points:
                    pname = "%s_%d" % (stem, j)
                    j += 1
                self.run.points[pname] = pt
                self.run.sources[pname] = self.run.source(self, node)
                names.append(pname)
            self.run.point_of[(self.path_key(), node["id"], name)] = \
                names[0] if typ == POINT else names
        return got

    # -- blocks ----------------------------------------------------------
    def element(self, node):
        if not self.input(node, "on", NUM, 1.0):
            return
        block = field(node, "block")
        if not block:
            raise GraphError("choose a block")
        role = field(node, "role")
        if role not in ROLES:
            raise GraphError("unknown role '%s'" % role)
        pts = self.input(node, "at", POINTS, None, required=False) or [(0.0, 0.0)]
        angle = self.input(node, "angle", NUM, 0.0)
        center = self.input(node, "center", POINT, None, required=False)
        angles = []
        for n, z in pts:
            if center is None:
                angles.append(angle)
            else:                       # the block's up points away from the centre
                angles.append(angle - 90.0 + AS.math.degrees(
                    AS.math.atan2(z - center[1], n - center[0])))
        name = self.run.name(self, node, {e["name"] for e in self.run.elements})
        self.run.elements.append({
            "name": name, "block": str(block), "role": role,
            "facing": field(node, "facing") or "Up", "points": list(pts), "angles": angles,
            "yaw": self.input(node, "yaw", NUM, 0.0),
            "shift": self.input(node, "shift", NUM, 0.0),
            "layout": self.input(node, "along", LAYOUT, None, required=False),
            "node": self.top or node["id"], "made_by": self.made_by(node)})

    def target_fn(self, node, kinds):
        """(declaration type, fn(n) -> relative value) of the node's target."""
        name = field(node, "target")
        decl = (self.run.asm.get("targets") or {}).get(name)
        if decl is None:
            raise GraphError("choose a target (declared in the Targets table)")
        if decl.get("type") not in kinds:
            raise GraphError("target %s is not %s" % (name, " / ".join(kinds)))
        fn = self.run.targets.get(name)
        if fn is None:                          # no object assigned
            value = AS.eval_expr(decl.get("default", 0.0), self.env)

            def fn(_n, value=value):
                return value

        def read(n):
            v = fn(n)
            if v is None:
                raise GraphError("target %s: nothing at this station (offset %g)" % (name, n))
            return v
        return decl["type"], read

    def target(self, node):
        kind, read = self.target_fn(node, TG.TYPES)
        dn = self.input(node, "dn", NUM, 0.0)
        dz = self.input(node, "dz", NUM, 0.0)
        v = read(dn)
        p = self.add_point(node, (v, dz) if kind == "offset" else (dn, v + dz))
        return {"v": v, "p": p}

    def to_surface(self, node):
        _kind, read = self.target_fn(node, ("surface", "elevation"))
        src = self.wires.get((node["id"], "from"))
        start = self.input(node, "from", POINT, None, required=False) or (0.0, 0.0)
        got = TG.daylight(read, start[0], start[1], self.input(node, "side", NUM, 1.0),
                          self.input(node, "cut", NUM, 1.0), self.input(node, "fill", NUM, 0.667),
                          max(0.0, min(self.input(node, "dist", NUM, 100.0), 1000.0)))
        if got is None:
            raise GraphError("the slope does not meet the target")
        return self.add_point(node, got, src)

    def path_key(self):
        return (tuple(self.path), self.suffix)

    def shape(self, node):
        if not self.input(node, "on", NUM, 1.0):
            return
        kind = field(node, "kind") or "Solid"
        if kind not in AS.SHAPE_KINDS:
            raise GraphError("unknown contour kind '%s'" % kind)
        wired = sorted((int(p[1:]), p) for (nid, p) in self.wires
                       if nid == node["id"] and p[1:].isdigit())
        pts, names = [], []
        for _k, port in wired:
            got = self.input(node, port, POINTS, None)
            pts += got
            names += self.names_of(node, port, len(got))
        need = 2 if kind == "Surface" else 3
        if len(pts) < need:
            raise GraphError("a %s needs at least %d points" % (kind.lower(), need))
        self.emit(node, kind, pts, names)

    def emit(self, node, kind, pts, names):
        """One contour of the section, made by `node`."""
        props = {}
        text = field(node, "properties")
        if text:
            import json
            try:
                props = dict(json.loads(text))
            except (ValueError, TypeError):
                raise GraphError("properties are not a JSON object")
        name = self.run.name(self, node, self.run.shape_names)
        self.run.shape_names.add(name)
        self.run.shapes.append({
            "name": name, "points": pts, "point_names": names, "kind": kind,
            "fill": field(node, "fill") or "", "properties": props,
            "node": self.top or node["id"], "made_by": self.made_by(node),
            "layout": self.input(node, "along", LAYOUT, None, required=False),
            "path": None, "loop": bool(self.path)})

    def ring(self, node):
        """A segment of a ring: between two radii and two angles (degrees,
        counter-clockwise from the n axis)."""
        if not self.input(node, "on", NUM, 1.0):
            return
        kind = field(node, "kind") or "Solid"
        if kind not in AS.SHAPE_KINDS:
            raise GraphError("unknown contour kind '%s'" % kind)
        c = self.input(node, "center", POINT, None, required=False) or (0.0, 0.0)
        r_in = self.input(node, "r_in", NUM, 2.7)
        r_out = self.input(node, "r_out", NUM, 3.0)
        a1 = self.input(node, "a1", NUM, 0.0)
        a2 = self.input(node, "a2", NUM, 60.0)
        if r_out <= 0 or r_in < 0 or r_in >= r_out:
            raise GraphError("radii: 0 <= r_in < r_out")
        span = a2 - a1
        if not 0.0 < span < 359.999:
            raise GraphError("a segment spans more than 0 and less than 360 degrees")
        n = max(1, int(AS.math.ceil(span / ARC_STEP - 1e-9)))

        def arc(r):
            out = []
            for k in range(n + 1):
                a = AS.math.radians(a1 + span * k / n)
                out.append((c[0] + r * AS.math.cos(a), c[1] + r * AS.math.sin(a)))
            return out
        pts = arc(r_out)
        if kind != "Surface":       # a surface is the outer arc only
            pts += arc(r_in)[::-1] if r_in > 1e-9 else [(c[0], c[1])]
        self.emit(node, kind, pts, [])

    def sketch(self, node):
        """The drawing of the template: its figures are contours, its named
        points and outlines are outputs; a wired input replaces a dimension."""
        sk = SK.normalized(self.run.asm.get("sketch"))
        over = {}
        for c in sk["constraints"]:
            if c.get("name") and (node["id"], c["name"]) in self.wires:
                over[c["name"]] = self.input(node, c["name"], NUM, None)
        decls = self.run.asm.get("targets") or {}
        targets = {}
        for name, decl in decls.items():
            targets[name] = (self.target_fn_of(name, decl), decl.get("type", "surface"))
        along = self.input(node, "along", LAYOUT, None, required=False)
        try:
            sol, made, named = SK.shapes(sk, self.env, over, targets)
        except SK.SketchError as e:
            raise GraphError(str(e))
        if sol.bad:
            raise GraphError("the constraints of the drawing contradict each other")
        out = {}
        for name, pt in named.items():
            out[name] = pt
            if name not in self.run.points:
                self.run.points[name] = pt
                self.run.sources[name] = self.run.source(self, node)
        for sh in made:
            out.setdefault(sh["figure"], sh["points"])
            if not sh["build"]:
                continue
            self.run.shape_names.add(sh["name"])
            self.run.shapes.append({
                "name": sh["name"], "points": sh["points"], "point_names": sh["point_names"],
                "holes": sh["holes"], "kind": sh["kind"], "fill": sh["fill"] or "",
                "properties": {"description": sh["desc"]} if sh["desc"] else {},
                "node": node["id"], "made_by": self.made_by(node), "layout": along,
                "path": None, "loop": False})
        return out

    def target_fn_of(self, name, decl):
        """fn(n) of a declared target: the object of this station, else the
        default of the template."""
        fn = self.run.targets.get(name)
        if fn is not None:
            return fn
        value = AS.eval_expr(decl.get("default", 0.0), self.env)
        return lambda _n: value

    def figure_kind(self, node):
        kind = field(node, "kind") or "Solid"
        if kind not in AS.SHAPE_KINDS:
            raise GraphError("unknown contour kind '%s'" % kind)
        return kind

    def rect(self, node):
        if not self.input(node, "on", NUM, 1.0):
            return
        kind = self.figure_kind(node)
        n0, z0 = self.origin(node, "at")
        w = self.input(node, "width", NUM, 1.0)
        h = self.input(node, "height", NUM, 1.0)
        if w <= 0 or h <= 0:
            raise GraphError("width and height must be over 0")
        anchor = field(node, "anchor")
        if anchor not in ANCHORS:
            raise GraphError("unknown anchor '%s'" % anchor)
        kx, ky = ANCHORS[anchor]
        x, y = n0 - kx * w, z0 - ky * h
        self.emit(node, kind, [(x, y), (x + w, y), (x + w, y + h), (x, y + h)], [])

    def circle(self, node):
        """A full circle. A hollow pipe is the kind Shell."""
        if not self.input(node, "on", NUM, 1.0):
            return
        kind = self.figure_kind(node)
        cn, cz = self.origin(node, "center")
        r = self.input(node, "r", NUM, 0.5)
        if r <= 0:
            raise GraphError("the radius must be over 0")
        count = int(round(360.0 / (2 * ARC_STEP)))
        angles = [AS.math.radians(360.0 * k / count) for k in range(count)]
        self.emit(node, kind, [(cn + r * AS.math.cos(a), cz + r * AS.math.sin(a))
                               for a in angles], [])

    def layout(self, node):
        """The longitudinal layout record (InfraSolids/Layout.py)."""
        values = {p: self.input(node, p, NUM, 0.0) for p in ("length", "step", "first", "count")}
        if values["length"] < 0 or values["step"] < 0:
            raise GraphError("length and step cannot be negative")
        env = {k: v for k, v in self.env.items() if isinstance(v, (int, float))}
        roll = field(node, "roll") or "0"
        AS.eval_expr(roll, dict(env, k=0))          # report a bad formula here
        pivot = self.input(node, "pivot", POINT, None, required=False) or (0.0, 0.0)
        values.update({"count": int(round(values["count"])), "roll": roll,
                       "pivot": (pivot[0], pivot[1]), "env": env,
                       "copies": field(node, "copies") == "yes",
                       "made_by": self.made_by(node)})
        return values

    def group(self, node):
        gname = field(node, "group")
        g = (self.run.asm.get("groups") or {}).get(gname)
        if g is None:
            raise GraphError("the group definition is missing")
        if len(self.path) >= MAX_DEPTH:
            raise GraphError("groups nested too deep (a group inside itself?)")
        ins, outs = ports(self.run.asm, node, self.gname)
        mode = loop_of(node)
        each = node.get("fields", {}).get("each") if mode == LOOP_EACH else None
        cond = node.get("fields", {}).get("while") if mode == LOOP_WHILE else None
        items, item_names = [], []
        if mode == LOOP_EACH:
            typ = next((t_ for n_, t_, _d in ins if n_ == each), None)
            if typ not in (NUMS, POINTS):
                raise GraphError("choose the input to take the items of")
            items = self.input(node, each, typ, None)
            if typ == POINTS:
                item_names = self.names_of(node, each, len(items))
        if mode == LOOP_WHILE and not any(o["name"] == cond and o["type"] == NUM
                                          for o in g.get("outputs", [])):
            raise GraphError("choose the number output that says whether to go on")
        values = {}
        lists = {}
        for name, typ, default in ins:
            if name in ("count", each):
                continue
            v = self.input(node, name, typ, default, required=False)
            if v is not None:
                values[name] = v
        if mode == LOOP_EACH:
            count = len(items)
        else:
            count = int(round(self.input(node, "count", NUM,
                                         WHILE_DEFAULT_MAX if mode == LOOP_WHILE else 1)))
        if count > MAX_PASSES:
            raise GraphError("repeat count %d is over %d" % (count, MAX_PASSES))
        carry = node.get("fields", {}).get("carry") or {}
        result = {name: values.get(inp) for name, _t in outs
                  for inp, out in carry.items() if out == name}
        for k in range(max(0, count)):
            env = dict(self.env)
            env["i"], env["n"] = k, count
            if each:
                values[each] = items[k]
            for name, v in values.items():
                if isinstance(v, (int, float)):
                    env[name] = v
            suffix = self.suffix + (str(k + 1) if count > 1 or cond else "")
            sub = _Frame(self.run, g, env, gname, values, suffix,
                         self.path + [node["id"]], self.top or node["id"])
            sub.chain = self.made_by(node)
            # points arriving from outside keep their names (dependency links)
            for name, typ, _d in ins:
                w = self.wires.get((node["id"], name))
                walked = name == each and typ == POINTS
                if (typ == POINT or walked) and w is not None:
                    if walked:
                        ref = item_names[k] if k < len(item_names) and item_names[k] else None
                    else:
                        ref = self.run.point_of.get((self.path_key(),) + w)
                    if isinstance(ref, list):
                        ref = None
                    for inner in sub.by_id.values():
                        if inner["type"] == "group_in" and ref is not None:
                            self.run.point_of[(sub.path_key(), inner["id"], name)] = ref
            sub.run_all()
            result = {}
            outnode = next((n for n in sub.by_id.values() if n["type"] == "group_out"), None)
            for name, typ in outs:
                if outnode is None or typ in (NUMS, POINTS) and name.endswith("_all") \
                        and (outnode["id"], name) not in sub.wires:
                    continue
                if (outnode["id"], name) in sub.wires:
                    try:
                        result[name] = sub.input(outnode, name, typ, None)
                    except GraphError:
                        result[name] = None
                    ref = self.run.point_of.get((sub.path_key(),) + sub.wires[(outnode["id"], name)])
                    if typ == POINT and ref is not None:
                        self.run.point_of[(self.path_key(), node["id"], name)] = ref
            for inp, out in carry.items():
                if result.get(out) is not None:
                    values[inp] = result[out]
            for name, typ in outs:          # what every pass gave, as a list
                base = name[:-4]
                if name.endswith("_all") and base in result and result[base] is not None:
                    got = result[base]
                    lists.setdefault(name, []).extend(got if isinstance(got, list) else [got])
                    if typ == POINTS:
                        ref = self.run.point_of.get((self.path_key(), node["id"], base))
                        names = lists.setdefault(name + "#", [])
                        names.extend(ref if isinstance(ref, list) else [ref or ""])
            if cond:
                if result.get(cond) is None:
                    raise GraphError("the output '%s' gave no value, the loop is stopped" % cond)
                if not result[cond]:
                    break
        else:
            if cond:
                self.run.err("%s: '%s' is still true after %d passes (raise 'count', the limit)"
                             % (self.title(node), cond, count), self.top or node["id"])
        for name, typ in outs:
            if name.endswith("_all"):
                result[name] = lists.get(name, [])
                if typ == POINTS:
                    self.run.point_of[(self.path_key(), node["id"], name)] = \
                        lists.get(name + "#", [])
        return result

    def rules(self, node):
        """A block of old-style rules (converted templates with loops)."""
        r = AS._Run(dict(self.env))
        r.points = dict(self.run.points)
        r.steps(node.get("fields", {}).get("steps") or [])
        for name, pt in r.points.items():
            if name not in self.run.points:
                self.run.points[name] = pt
                self.run.sources[name] = self.run.source(self, node)
                if name in r.links:
                    self.run.links[name] = r.links[name]
        for sh in r.shapes:
            sh["node"] = self.top or node["id"]
            sh["made_by"] = self.made_by(node)
            sh["path"] = None
            self.run.shape_names.add(sh["name"])
            self.run.shapes.append(sh)
        for e in r.errors:
            self.run.err(e, self.top or node["id"])

    def run_all(self):
        """Build every node that makes something, in the order of the list."""
        for node in self.graph.get("nodes", []):
            if node["type"] in ("point", "polar", "between", "to_level", "meet",
                                "target", "to_surface", "shape", "ring", "rect", "circle", "layout",
                                "group", "rules", "element", "points_row", "points_arc",
                                "points_formula", "points_xy", "move", "join", "series", "map",
                                "loop_range", "loop_while", "loop_points", "filter",
                                "filter_points", "reduce", "python", "sketch"):
                self.outputs(node)


class _Run:
    def __init__(self, asm, env, result, targets=None):
        self.asm = asm
        self.targets = targets or {}
        self.points = result["points"]
        self.shapes = result["shapes"]
        self.errors = result["errors"]
        self.sources = result["sources"]
        self.links = result["links"]
        self.node_errors = result["node_errors"]
        self.shape_names = set()
        self.elements = result.setdefault("elements", [])
        self.point_of = {}          # (frame key, node id) -> point name
        self.count = 0

    def err(self, msg, nid=None):
        if msg not in self.errors:
            self.errors.append(msg)
        if nid is not None:
            self.node_errors.setdefault(nid, msg)

    def name(self, frame, node, taken):
        raw = str(field(node, "name") or "P")
        name = AS._name(raw, frame.env)
        if "{" not in raw:
            name += frame.suffix
        base, k = name, 2
        while name in taken:
            name = "%s_%d" % (base, k)
            k += 1
        return name

    def source(self, frame, node):
        return {"node": node["id"], "top": frame.top or node["id"], "group": frame.gname,
                "made_by": frame.made_by(node), "path": None, "loop": bool(frame.path)}


def run(assembly, env, result, targets=None):
    """Fill `result` (points, shapes, errors, sources, links, node_errors)
    from the graph of the template. env = parameters + station context."""
    result.setdefault("node_errors", {})
    r = _Run(assembly, env, result, targets)
    env = dict(env)
    env.setdefault("i", 0)
    env.setdefault("n", 1)
    frame = _Frame(r, assembly.get("graph") or {}, env, None, {}, "", [], None)
    frame.run_all()
    return result
