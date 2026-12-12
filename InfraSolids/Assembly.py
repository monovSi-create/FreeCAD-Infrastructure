# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraSolids/Assembly.py
#
# Engine of the PARAMETRIC SECTION (the counterpart of a Civil 3D assembly):
# a rule set that, given parameters and the situation at a station, produces
# the cross-section shapes in the (n, dz) plane of the profile.
#
# Pure Python: no FreeCAD document, no Qt (tested by tests/smoke_assembly.py).
# The assembly is plain JSON so it can be stored on an object and edited by
# a designer window later:
#
#   {"params": {"lane": 3.5, "lanes": 2, "cross": 0.02},
#    "steps": [
#       {"point": "CL"},                                     # at the origin
#       {"point": "E1", "from": "CL", "dn": "lane", "slope": "-cross"},
#       {"repeat": "lanes", "var": "i", "steps": [
#           {"point": "R{i}", "from": "R{i-1}", "dn": "lane", "slope": "-cross"}]},
#       {"if": "grade > 0.05",
#        "then": [{"point": "Kerb", "from": "E1", "dz": 0.15}],
#        "else": []},
#       {"shape": "Pavement", "points": ["CL", "E1", "Kerb"],
#        "fill": "Asphalt", "properties": {"Layer": "Wearing course"}}]}
#
# Point rule keys:   point (name), from (point name, default the origin),
#                    dn, dz (expressions; offsets from `from`), slope
#                    (adds slope * dn to dz), at [n, dz] (absolute).
# Names may contain {expr} fields, evaluated and formatted as integers when
# they are whole numbers ("R{i-1}"). Expressions see the parameters, the loop
# variables and the context of the station (s, grade, z, ...) and allow
# + - * / // % **, comparisons, and / or / not, a if c else b, and the
# functions min max abs sqrt round floor ceil int sin cos tan atan atan2
# radians degrees. Anything else is rejected.
#
# `evaluate` never raises on a bad rule: it records the problem in
# result["errors"] and skips what depends on it, so a half-built assembly can
# still be previewed.
#
# A parameter is a number / expression, or a record
#   {"value": 3.5, "min": 2.75, "max": 4.0, "desc": "lane width"}
# (min / max are checked: a value outside is an error of the evaluation).
# A shape may carry "kind": Solid (default, closed, filled) / Shell (closed,
# hollow) / Surface (open chain, 2 points are enough).
# The result also tells WHERE every point comes from (result["sources"]:
# name -> {"path": [...], "loop": bool}, the path of keys from the assembly
# root to the rule, e.g. ["steps", 3, "then", 0]) and what it hangs on
# (result["links"]: name -> name of its `from` point) - the designer needs
# both to map a point on the canvas back to its rule.

import ast
import copy
import math
import operator
import re

MAX_STEPS = 20000          # guards runaway loops


class ExprError(Exception):
    pass


_FUNCS = {
    "min": min, "max": max, "abs": abs, "sqrt": math.sqrt, "round": round,
    "floor": math.floor, "ceil": math.ceil, "int": int, "sin": math.sin,
    "cos": math.cos, "tan": math.tan, "atan": math.atan, "atan2": math.atan2,
    "radians": math.radians, "degrees": math.degrees,
}
_BIN = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
        ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv,
        ast.Mod: operator.mod, ast.Pow: operator.pow}
_CMP = {ast.Lt: operator.lt, ast.LtE: operator.le, ast.Gt: operator.gt,
        ast.GtE: operator.ge, ast.Eq: operator.eq, ast.NotEq: operator.ne}


def eval_expr(expr, env):
    """Evaluate an expression (number, string) safely."""
    if isinstance(expr, bool):
        return float(expr)
    if isinstance(expr, (int, float)):
        return float(expr)
    if expr is None:
        raise ExprError("empty expression")
    try:
        tree = ast.parse(str(expr).strip(), mode="eval")
    except SyntaxError as e:
        raise ExprError("syntax error in '%s'" % expr)
    return _ev(tree.body, env)


def _ev(n, env):
    if isinstance(n, ast.Constant):
        if isinstance(n.value, (int, float, bool)):
            return n.value
        raise ExprError("only numbers are allowed")
    if isinstance(n, ast.Name):
        if n.id in env:
            return env[n.id]
        raise ExprError("unknown name '%s'" % n.id)
    if isinstance(n, ast.UnaryOp):
        v = _ev(n.operand, env)
        if isinstance(n.op, ast.USub):
            return -v
        if isinstance(n.op, ast.UAdd):
            return +v
        if isinstance(n.op, ast.Not):
            return not v
        raise ExprError("operator not allowed")
    if isinstance(n, ast.BinOp):
        op = _BIN.get(type(n.op))
        if op is None:
            raise ExprError("operator not allowed")
        a, b = _ev(n.left, env), _ev(n.right, env)
        if isinstance(n.op, ast.Pow) and abs(b) > 16:
            raise ExprError("exponent too large")
        try:
            return op(a, b)
        except ZeroDivisionError:
            raise ExprError("division by zero")
    if isinstance(n, ast.BoolOp):
        vals = [_ev(v, env) for v in n.values]
        return all(vals) if isinstance(n.op, ast.And) else any(vals)
    if isinstance(n, ast.Compare):
        left = _ev(n.left, env)
        for op, comp in zip(n.ops, n.comparators):
            f = _CMP.get(type(op))
            if f is None:
                raise ExprError("comparison not allowed")
            right = _ev(comp, env)
            if not f(left, right):
                return False
            left = right
        return True
    if isinstance(n, ast.IfExp):
        return _ev(n.body, env) if _ev(n.test, env) else _ev(n.orelse, env)
    if isinstance(n, ast.Call):
        if not isinstance(n.func, ast.Name) or n.func.id not in _FUNCS or n.keywords:
            raise ExprError("function not allowed")
        args = [_ev(a, env) for a in n.args]
        try:
            return _FUNCS[n.func.id](*args)
        except (ValueError, TypeError, OverflowError, ZeroDivisionError) as e:
            raise ExprError("%s: %s" % (n.func.id, e))
    raise ExprError("expression not allowed")


_FIELD = re.compile(r"\{([^{}]*)\}")


def _name(template, env):
    """Expand {expr} fields of a point / shape name."""
    def sub(m):
        v = eval_expr(m.group(1), env)
        return str(int(v)) if float(v).is_integer() else str(v)
    return _FIELD.sub(sub, str(template))


SHAPE_KINDS = ("Solid", "Shell", "Surface")


def param_value(spec):
    """The value (number / expression) of a parameter record."""
    if isinstance(spec, dict):
        return spec.get("value", 0.0)
    return spec


class _Run:
    def __init__(self, env):
        self.env = env
        self.points = {}
        self.shapes = []
        self.errors = []
        self.sources = {}
        self.links = {}
        self.count = 0
        self.loop = 0

    def err(self, msg):
        self.errors.append(msg)

    def steps(self, steps, base=None):
        base = list(base or ["steps"])
        for idx, step in enumerate(steps or []):
            self.count += 1
            if self.count > MAX_STEPS:
                self.err("too many steps (runaway loop?)")
                return
            try:
                if not isinstance(step, dict):
                    raise ExprError("a rule must be a record")
                self.one(step, base + [idx])
            except ExprError as e:
                label = "rule"
                if isinstance(step, dict):
                    label = (step.get("point") or step.get("shape")
                             or step.get("repeat") or step.get("if") or "rule")
                self.err("%s: %s" % (label, e))

    def one(self, step, path):
        if "repeat" in step:
            n = int(eval_expr(step["repeat"], self.env))
            var = step.get("var", "i")
            saved = self.env.get(var)
            self.loop += 1
            try:
                for k in range(max(0, min(n, 1000))):
                    self.env[var] = k
                    self.steps(step.get("steps", []), path + ["steps"])
            finally:
                self.loop -= 1
                if saved is None:
                    self.env.pop(var, None)
                else:
                    self.env[var] = saved
        elif "if" in step:
            branch = "then" if eval_expr(step["if"], self.env) else "else"
            self.steps(step.get(branch, []), path + [branch])
        elif "point" in step:
            self.point(step, path)
        elif "shape" in step:
            self.shape(step, path)
        else:
            raise ExprError("rule has none of point / shape / repeat / if")

    def point(self, step, path=None):
        name = _name(step["point"], self.env)
        if not name:
            raise ExprError("a point needs a name")
        ref = None
        if "at" in step:
            n = eval_expr(step["at"][0], self.env)
            dz = eval_expr(step["at"][1], self.env)
        else:
            origin = step.get("from")
            if origin is None:
                n0 = dz0 = 0.0
            else:
                ref = _name(origin, self.env)
                if ref not in self.points:
                    raise ExprError("point '%s' is not defined" % ref)
                n0, dz0 = self.points[ref]
            dn = eval_expr(step["dn"], self.env) if "dn" in step else 0.0
            dd = eval_expr(step["dz"], self.env) if "dz" in step else 0.0
            if "slope" in step:
                dd += eval_expr(step["slope"], self.env) * dn
            n, dz = n0 + dn, dz0 + dd
        self.points[name] = (float(n), float(dz))
        self.sources[name] = {"path": list(path or []), "loop": self.loop > 0}
        if ref is not None:
            self.links[name] = ref
        else:
            self.links.pop(name, None)

    def shape(self, step, path=None):
        name = _name(step["shape"], self.env)
        kind = step.get("kind", "Solid")
        if kind not in SHAPE_KINDS:
            raise ExprError("unknown shape kind '%s'" % kind)
        names, pts = [], []
        for p in step.get("points", []):
            ref = _name(p, self.env)
            if ref not in self.points:
                raise ExprError("point '%s' is not defined" % ref)
            names.append(ref)
            pts.append(self.points[ref])
        need = 2 if kind == "Surface" else 3
        if len(pts) < need:
            raise ExprError("a %s needs at least %d points" % (kind.lower(), need))
        self.shapes.append({
            "name": name, "points": pts, "point_names": names, "kind": kind,
            "fill": step.get("fill", ""),
            "properties": copy.deepcopy(step.get("properties", {})),
            "path": list(path or []), "loop": self.loop > 0,
        })


def evaluate(assembly, context=None, overrides=None):
    """Evaluate the assembly for one station.

    context   dict of situation values (s, grade, z, ...)
    overrides dict that replaces parameters (the 'what if' of the designer)
    Returns {"points": {name: (n, dz)}, "shapes": [...], "errors": [...],
             "sources": {...}, "links": {...}, "env": {...}}.
    """
    env = {}
    errors = []
    params = assembly.get("params") or {}
    for k, v in params.items():
        try:
            env[k] = eval_expr(param_value(v), env)
        except ExprError as e:
            errors.append("parameter %s: %s" % (k, e))
    env.update(overrides or {})
    for k, v in params.items():
        if isinstance(v, dict) and k in env:
            try:
                lo, hi = v.get("min"), v.get("max")
                if lo is not None and env[k] < float(lo) - 1e-12:
                    errors.append("parameter %s = %g is below its minimum %g" % (k, env[k], float(lo)))
                if hi is not None and env[k] > float(hi) + 1e-12:
                    errors.append("parameter %s = %g is above its maximum %g" % (k, env[k], float(hi)))
            except (TypeError, ValueError):
                errors.append("parameter %s: bad min / max" % k)
    context = dict(context or {})
    targets = context.pop("targets", None)      # {name: fn(n)} of this station
    env.update(context)
    if assembly.get("graph") is not None:
        # a node graph template (InfraSolids/Graph.py)
        from InfraSolids import Graph
        result = {"points": {}, "shapes": [], "errors": errors, "sources": {},
                  "links": {}, "env": dict(env), "node_errors": {}}
        return Graph.run(assembly, env, result, targets)
    run = _Run(env)
    run.errors = errors
    run.steps(assembly.get("steps"))
    return {"points": run.points, "shapes": run.shapes, "errors": run.errors,
            "sources": run.sources, "links": run.links, "env": dict(run.env)}


def sweep(assembly, contexts, overrides=None):
    """Evaluate for a list of station contexts: the behaviour check (does the
    section stay valid when the grade, the width, ... change?). Returns
    [(context, result)]."""
    return [(c, evaluate(assembly, c, overrides)) for c in contexts]


def polygon_area(points):
    a = 0.0
    for (x1, y1), (x2, y2) in zip(points, points[1:] + points[:1]):
        a += x1 * y2 - x2 * y1
    return 0.5 * a


def check_result(result):
    """Problems worth showing in the designer: errors, degenerate or
    self-intersecting shapes."""
    problems = list(result["errors"])
    for sh in result["shapes"]:
        pts = sh["points"]
        if sh.get("kind", "Solid") == "Surface":
            if sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(pts, pts[1:])) < 1e-9:
                problems.append("surface %s has no length" % sh["name"])
            continue
        if _self_intersects(pts):
            problems.append("shape %s crosses itself" % sh["name"])
        elif abs(polygon_area(pts)) < 1e-9:
            problems.append("shape %s has no area" % sh["name"])
    return problems


def _self_intersects(pts):
    n = len(pts)
    segs = [(pts[i], pts[(i + 1) % n]) for i in range(n)]
    for i in range(n):
        for j in range(i + 1, n):
            if j == i + 1 or (i == 0 and j == n - 1):
                continue
            if _seg_cross(segs[i], segs[j]):
                return True
    return False


def _seg_cross(a, b):
    (p1, p2), (p3, p4) = a, b

    def orient(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    d1, d2 = orient(p3, p4, p1), orient(p3, p4, p2)
    d3, d4 = orient(p1, p2, p3), orient(p1, p2, p4)
    return (d1 * d2 < -1e-12) and (d3 * d4 < -1e-12)
