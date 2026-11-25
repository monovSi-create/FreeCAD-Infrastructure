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
        return _FUNCS[n.func.id](*[_ev(a, env) for a in n.args])
    raise ExprError("expression not allowed")


_FIELD = re.compile(r"\{([^{}]*)\}")


def _name(template, env):
    """Expand {expr} fields of a point / shape name."""
    def sub(m):
        v = eval_expr(m.group(1), env)
        return str(int(v)) if float(v).is_integer() else str(v)
    return _FIELD.sub(sub, str(template))


class _Run:
    def __init__(self, env):
        self.env = env
        self.points = {}
        self.shapes = []
        self.errors = []
        self.count = 0

    def err(self, msg):
        self.errors.append(msg)

    def steps(self, steps):
        for step in steps or []:
            self.count += 1
            if self.count > MAX_STEPS:
                self.err("too many steps (runaway loop?)")
                return
            try:
                self.one(step)
            except ExprError as e:
                self.err("%s: %s" % (step.get("point") or step.get("shape")
                                      or step.get("repeat") or "rule", e))

    def one(self, step):
        if "repeat" in step:
            n = int(eval_expr(step["repeat"], self.env))
            var = step.get("var", "i")
            saved = self.env.get(var)
            for k in range(max(0, min(n, 1000))):
                self.env[var] = k
                self.steps(step.get("steps", []))
            if saved is None:
                self.env.pop(var, None)
            else:
                self.env[var] = saved
        elif "if" in step:
            branch = "then" if eval_expr(step["if"], self.env) else "else"
            self.steps(step.get(branch, []))
        elif "point" in step:
            self.point(step)
        elif "shape" in step:
            self.shape(step)
        else:
            raise ExprError("rule has none of point / shape / repeat / if")

    def point(self, step):
        name = _name(step["point"], self.env)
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

    def shape(self, step):
        name = _name(step["shape"], self.env)
        pts = []
        for p in step.get("points", []):
            ref = _name(p, self.env)
            if ref not in self.points:
                raise ExprError("point '%s' is not defined" % ref)
            pts.append(self.points[ref])
        if len(pts) < 3:
            raise ExprError("a shape needs at least 3 points")
        self.shapes.append({
            "name": name, "points": pts,
            "fill": step.get("fill", ""),
            "properties": copy.deepcopy(step.get("properties", {})),
        })


def evaluate(assembly, context=None, overrides=None):
    """Evaluate the assembly for one station.

    context   dict of situation values (s, grade, z, ...)
    overrides dict that replaces parameters (the 'what if' of the designer)
    Returns {"points": {name: (n, dz)}, "shapes": [...], "errors": [...]}.
    """
    env = {}
    errors = []
    for k, v in (assembly.get("params") or {}).items():
        try:
            env[k] = eval_expr(v, env)
        except ExprError as e:
            errors.append("parameter %s: %s" % (k, e))
    env.update(overrides or {})
    env.update(context or {})
    run = _Run(env)
    run.errors = errors
    run.steps(assembly.get("steps"))
    return {"points": run.points, "shapes": run.shapes, "errors": run.errors}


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
