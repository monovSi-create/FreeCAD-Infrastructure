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

from InfraSolids import Assembly as AS
from InfraSolids import Targets as TG

MAX_DEPTH = 8
MAX_PASSES = 500
MAX_EVALS = 20000

NUM, POINT, LAYOUT = "num", "point", "layout"
TYPE_NAMES = {NUM: "number", POINT: "point", LAYOUT: "layout"}
ARC_STEP = 5.0          # degrees per chord of a ring segment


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
    "shape": ("Contour", [], [], [("name", "Body"), ("kind", "Solid"), ("fill", ""),
                                  ("properties", "")]),
    "ring": ("Ring segment", [_inp("center", POINT, None), _inp("r_in", NUM, 2.7),
                              _inp("r_out", NUM, 3.0), _inp("a1"), _inp("a2", NUM, 60.0),
                              _inp("on", NUM, 1.0), _inp("along", LAYOUT, None)],
             [], [("name", "Ring"), ("kind", "Solid"), ("fill", ""), ("properties", "")]),
    "layout": ("Along the axis", [_inp("length"), _inp("step"), _inp("first"),
                                  _inp("count"), _inp("pivot", POINT, None)],
               [("layout", LAYOUT)], [("roll", "0")]),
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
        return ins + [_inp("count", NUM, 1)], [(o["name"], o["type"]) for o in g.get("outputs", [])]
    if t in ("group_in", "group_out"):
        g = (asm.get("groups") or {}).get(scope) or {}
        if t == "group_in":
            return [], [(i["name"], i["type"]) for i in g.get("inputs", [])]
        return [_inp(o["name"], o["type"], None) for o in g.get("outputs", [])], []
    if t == "shape":
        graph = scope_of(asm, scope)
        ins = [_inp(p, POINT, None) for p in shape_ports(graph, node)]
        return ins + [_inp("on", NUM, 1.0), _inp("along", LAYOUT, None)], []
    spec = NODE_TYPES.get(t)
    if spec is None:
        return [], []
    return list(spec[1]), list(spec[2])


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
            return v
        v = node.get("values", {}).get(name, default)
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
        if t == "target":
            return self.target(node)
        if t == "to_surface":
            return {"p": self.to_surface(node)}
        if t == "coords":
            n, z = self.input(node, "p", POINT, None)
            return {"n": n, "dz": z}
        if t == "shape":
            self.shape(node)
            return {}
        if t == "ring":
            self.ring(node)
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
            src = self.wires[(node["id"], port)]
            pts.append(self.input(node, port, POINT, None))
            names.append(self.run.point_of.get((self.path_key(),) + src, ""))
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
                       "made_by": self.made_by(node)})
        return values

    def group(self, node):
        gname = field(node, "group")
        g = (self.run.asm.get("groups") or {}).get(gname)
        if g is None:
            raise GraphError("the group definition is missing")
        if len(self.path) >= MAX_DEPTH:
            raise GraphError("groups nested too deep (a group inside itself?)")
        ins, outs = ports(self.run.asm, node)
        values = {}
        for name, typ, default in ins:
            if name == "count":
                continue
            v = self.input(node, name, typ, default, required=False)
            if v is not None:
                values[name] = v
        count = int(round(self.input(node, "count", NUM, 1)))
        if count > MAX_PASSES:
            raise GraphError("repeat count %d is over %d" % (count, MAX_PASSES))
        carry = node.get("fields", {}).get("carry") or {}
        result = {name: values.get(inp) for name, _t in outs
                  for inp, out in carry.items() if out == name}
        for k in range(max(0, count)):
            env = dict(self.env)
            env["i"], env["n"] = k, count
            for name, v in values.items():
                if isinstance(v, (int, float)):
                    env[name] = v
            suffix = self.suffix + (str(k + 1) if count > 1 else "")
            sub = _Frame(self.run, g, env, gname, values, suffix,
                         self.path + [node["id"]], self.top or node["id"])
            sub.chain = self.made_by(node)
            # points arriving from outside keep their names (dependency links)
            for name, typ, _d in ins:
                w = self.wires.get((node["id"], name))
                if typ == POINT and w is not None:
                    ref = self.run.point_of.get((self.path_key(),) + w)
                    for inner in sub.by_id.values():
                        if inner["type"] == "group_in" and ref is not None:
                            self.run.point_of[(sub.path_key(), inner["id"], name)] = ref
            sub.run_all()
            result = {}
            outnode = next((n for n in sub.by_id.values() if n["type"] == "group_out"), None)
            for name, typ in outs:
                if outnode is None:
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
                                "target", "to_surface", "shape", "ring", "layout",
                                "group", "rules"):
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
