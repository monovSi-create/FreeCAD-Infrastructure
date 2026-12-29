# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraSolids/DimExpr.py
#
# Section templates STORE lengths in metres; the user reads and types them in
# millimetres. A number is easy (x 1000). An expression is rewritten literal by
# literal: only the numbers that stand for a LENGTH are scaled, so
#
#       w/2 + 0.5     <->    w/2 + 500
#       i*3           <->    i*3000          (i is a counter)
#       lane*2        <->    lane*2          (2 is a plain factor)
#       s > 100       <->    s > 100         (stations stay metres)
#
# Which literal is a length is decided by the NAMES only (never by the values),
# so converting there and back gives the original text.
#
# Kinds of a value: LEN (a dimension), NUM (count, slope, angle ...), STA
# (station) and None (unknown: a bare literal or a name we know nothing about).
# Pure Python (tested by tests/smoke_dimexpr.py).

import ast

LEN, NUM, STA = "len", "num", "sta"

# names that are never a length
_NUM_NAMES = {"i", "k", "n", "grade", "count", "True", "False", "pi"}
_STA_NAMES = {"s"}


def names_of(lengths=(), numbers=()):
    """{name: kind} used by `convert`."""
    out = {n: NUM for n in _NUM_NAMES}
    out.update({n: STA for n in _STA_NAMES})
    out["z"] = LEN
    out.update({n: LEN for n in lengths})
    out.update({n: NUM for n in numbers})
    return out


def _infer(node, names):
    if isinstance(node, ast.Name):
        return names.get(node.id)
    if isinstance(node, ast.UnaryOp):
        return NUM if isinstance(node.op, ast.Not) else _infer(node.operand, names)
    if isinstance(node, ast.BinOp):
        a, b = _infer(node.left, names), _infer(node.right, names)
        if isinstance(node.op, (ast.Add, ast.Sub, ast.Mod)):
            return _merge(a, b)
        if isinstance(node.op, ast.Mult):
            if LEN in (a, b):
                return LEN
            return NUM if a == NUM and b == NUM else None
        if isinstance(node.op, (ast.Div, ast.FloorDiv)):
            if a == LEN:
                return NUM if b == LEN else LEN
            return NUM if a == NUM else None
        return a
    if isinstance(node, ast.IfExp):
        return _merge(_infer(node.body, names), _infer(node.orelse, names))
    if isinstance(node, (ast.Compare, ast.BoolOp)):
        return NUM
    if isinstance(node, ast.Call):
        fn = getattr(node.func, "id", "")
        if fn in ("sin", "cos", "tan", "atan", "atan2", "radians", "degrees", "int"):
            return NUM
        out = None
        for a in node.args[:1] if fn == "round" else node.args:
            out = _merge(out, _infer(a, names))
        return out
    return None


def _merge(a, b):
    for kind in (STA, LEN, NUM):
        if kind in (a, b):
            return kind
    return None


def _walk(node, kind, names, hits):
    """Collect the literal nodes that are lengths, given that `node` is
    expected to be of `kind`."""
    if isinstance(node, ast.Constant):
        if kind == LEN and not isinstance(node.value, bool) \
                and isinstance(node.value, (int, float)):
            hits.append(node)
    elif isinstance(node, ast.UnaryOp):
        _walk(node.operand, NUM if isinstance(node.op, ast.Not) else kind, names, hits)
    elif isinstance(node, ast.BinOp):
        a, b = _infer(node.left, names), _infer(node.right, names)
        if isinstance(node.op, (ast.Add, ast.Sub, ast.Mod)):
            both = _merge(a, b)
            child = both if both in (LEN, STA) else kind
            _walk(node.left, child, names, hits)
            _walk(node.right, child, names, hits)
        elif isinstance(node.op, ast.Mult):
            left, right = a or NUM, b or NUM
            if kind == LEN and LEN not in (a, b):
                # one of the factors has to carry the length
                lit_a, lit_b = _literal_only(node.left), _literal_only(node.right)
                if a == NUM:
                    right = LEN
                elif b == NUM:
                    left = LEN
                elif lit_a and not lit_b:       # 2 * x: the name is the length
                    left, right = NUM, LEN
                elif lit_b and not lit_a:
                    left, right = LEN, NUM
                else:
                    left, right = NUM, LEN
            _walk(node.left, left, names, hits)
            _walk(node.right, right, names, hits)
        elif isinstance(node.op, (ast.Div, ast.FloorDiv)):
            if kind == LEN:
                left, right = LEN, b or NUM
            elif a == LEN or b == LEN:          # a ratio of two lengths
                left, right = LEN, LEN
            else:
                left, right = a or NUM, b or NUM
            _walk(node.left, left, names, hits)
            _walk(node.right, right, names, hits)
        else:                                   # power
            _walk(node.left, kind, names, hits)
            _walk(node.right, NUM, names, hits)
    elif isinstance(node, ast.Compare):
        items = [node.left] + list(node.comparators)
        kinds = [_infer(x, names) for x in items]
        child = STA if STA in kinds else (LEN if LEN in kinds else NUM)
        for x in items:
            _walk(x, child, names, hits)
    elif isinstance(node, ast.BoolOp):
        for x in node.values:
            _walk(x, NUM, names, hits)
    elif isinstance(node, ast.IfExp):
        _walk(node.test, NUM, names, hits)
        _walk(node.body, kind, names, hits)
        _walk(node.orelse, kind, names, hits)
    elif isinstance(node, ast.Call):
        fn = getattr(node.func, "id", "")
        args = node.args
        if fn in ("sin", "cos", "tan", "radians", "degrees"):
            child = NUM
        else:
            found = None
            for a in args[:1] if fn == "round" else args:
                found = _merge(found, _infer(a, names))
            child = found or (NUM if fn in ("atan", "atan2") else kind)
        for k, a in enumerate(args):
            _walk(a, NUM if fn == "round" and k else child, names, hits)


def _literal_only(node):
    return not any(isinstance(x, ast.Name) and not _is_func(x) for x in ast.walk(node))


def _is_func(name):
    return name.id in ("min", "max", "abs", "sqrt", "round", "floor", "ceil", "int",
                       "sin", "cos", "tan", "atan", "atan2", "radians", "degrees")


def number_text(v):
    text = "%.10g" % v
    return "0" if text == "-0" else text


def convert(expr, factor, names, kind=LEN):
    """`expr` (number or text) with every length multiplied by `factor`.
    A number stays a number, a text stays a text; a text that cannot be parsed
    is returned as it is."""
    if isinstance(expr, bool) or expr is None:
        return expr
    if isinstance(expr, (int, float)):
        return float(number_text(expr * factor)) if kind == LEN else expr
    text = str(expr)
    stripped = text.strip()
    try:
        tree = ast.parse(stripped, mode="eval")
    except (SyntaxError, ValueError):
        return text
    hits = []
    _walk(tree.body, kind, names, hits)
    if not hits:
        return text
    lines = stripped.split("\n")
    if len(lines) != 1:
        return text
    raw = stripped.encode("utf-8")          # ast columns are byte offsets
    for node in sorted(hits, key=lambda x: x.col_offset, reverse=True):
        new = number_text(node.value * factor).encode("ascii")
        raw = raw[:node.col_offset] + new + raw[node.end_col_offset:]
    return raw.decode("utf-8")


def names_in(expr):
    """Names an expression refers to (functions excluded)."""
    if not isinstance(expr, str):
        return set()
    try:
        tree = ast.parse(expr.strip(), mode="eval")
    except (SyntaxError, ValueError):
        return set()
    return {x.id for x in ast.walk(tree) if isinstance(x, ast.Name) and not _is_func(x)}
