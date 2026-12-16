# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraSolids/PyNode.py
#
# The "Python" node of a graph template: port declarations, running the code
# and the list of code texts the user has allowed on THIS computer.
#
# A template travels inside .FCStd files and library files and is evaluated on
# every recompute, so code is never run just because a file contains it: it runs
# only when its hash is in the allow list of this machine (the code editor of
# the node designer adds it) or when it is the built-in default.

import hashlib
import math
import os
import re
import sys
import time

TIME_LIMIT = 3.0
FILE_NAME = "<python node>"
TYPES = ("num", "point", "nums", "points")

DEFAULT_INPUTS = "a:num, b:num"
DEFAULT_OUTPUTS = "v:num"
DEFAULT_CODE = "v = a + b\n"

TRUST_FILE = None           # tests point this at a temporary file
_cache = {"path": None, "mtime": None, "hashes": frozenset()}
_compiled = {}


class PyNodeError(Exception):
    pass


def parse_ports(text):
    """'a:num, p:point' -> [(name, type)]."""
    out = []
    for part in str(text or "").replace(";", ",").replace("\n", ",").split(","):
        part = part.strip()
        if not part:
            continue
        name, _sep, typ = part.partition(":")
        name, typ = name.strip(), typ.strip() or "num"
        if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", name):
            raise PyNodeError("a port name is latin letters, digits and _: '%s'" % name)
        if typ not in TYPES:
            raise PyNodeError("port %s: the type is one of %s" % (name, ", ".join(TYPES)))
        if name in [n for n, _t in out]:
            raise PyNodeError("the port %s is declared twice" % name)
        out.append((name, typ))
    return out


# -- the allow list ----------------------------------------------------------

def _path():
    if TRUST_FILE:
        return TRUST_FILE
    try:
        import FreeCAD
        return os.path.join(FreeCAD.getUserAppDataDir(), "InfraTrustedPython.txt")
    except ImportError:
        return None


def digest(code):
    text = str(code).replace("\r\n", "\n").strip()
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _hashes():
    path = _path()
    if not path or not os.path.exists(path):
        return frozenset()
    mtime = os.path.getmtime(path)
    if _cache["path"] != path or _cache["mtime"] != mtime:
        with open(path, encoding="ascii", errors="ignore") as f:
            _cache.update(path=path, mtime=mtime, hashes=frozenset(f.read().split()))
    return _cache["hashes"]


def is_allowed(code):
    d = digest(code)
    return d == digest(DEFAULT_CODE) or d in _hashes()


def allow(code):
    if is_allowed(code):
        return
    path = _path()
    if not path:
        raise PyNodeError("there is no place to remember the permission")
    with open(path, "a", encoding="ascii") as f:
        f.write(digest(code) + "\n")
    _cache["mtime"] = None


# -- running -----------------------------------------------------------------

def compile_code(code):
    got = _compiled.get(code)
    if got is None:
        try:
            got = compile(code, FILE_NAME, "exec")
        except SyntaxError as e:
            raise PyNodeError("line %s: %s" % (e.lineno, e.msg))
        if len(_compiled) > 256:
            _compiled.clear()
        _compiled[code] = got
    return got


def _where(exc):
    line, tb = None, exc.__traceback__
    while tb is not None:
        if tb.tb_frame.f_code.co_filename == FILE_NAME:
            line = tb.tb_lineno
        tb = tb.tb_next
    return "line %d: " % line if line else ""


def _number(v, name):
    try:
        x = float(v)
    except (TypeError, ValueError):
        raise PyNodeError("output %s: a number is expected, got %r" % (name, v))
    if not math.isfinite(x):
        raise PyNodeError("output %s is not a finite number" % name)
    return x


def _point(v, name):
    try:
        n, z = v
    except (TypeError, ValueError):
        raise PyNodeError("output %s: a point is a pair (n, z), got %r" % (name, v))
    return (_number(n, name), _number(z, name))


def run(code, inputs, env, outputs, max_items):
    """Run allowed code; {output name: value} with the values checked."""
    if not is_allowed(code):
        raise PyNodeError("this code has not been allowed on this computer: select the node, "
                          "press 'Edit code', read it and press 'Allow and apply'")
    compiled = compile_code(code)
    space = {"math": math}
    space.update(env)
    for name, v in inputs.items():
        space[name] = list(v) if isinstance(v, list) else v

    # a loop that never ends would freeze FreeCAD on every recompute
    deadline = time.monotonic() + TIME_LIMIT

    def watch(frame, event, arg):
        if time.monotonic() > deadline:
            raise PyNodeError("stopped: the code ran longer than %g s" % TIME_LIMIT)
        return watch

    def tracer(frame, event, arg):
        return watch if frame.f_code.co_filename == FILE_NAME else None

    old = sys.gettrace()
    sys.settrace(tracer)
    try:
        exec(compiled, space)
    except PyNodeError:
        raise
    except (Exception, SystemExit) as e:
        raise PyNodeError("%s%s: %s" % (_where(e), type(e).__name__, e))
    finally:
        sys.settrace(old)

    result = {}
    for name, typ in outputs:
        if name not in space:
            raise PyNodeError("the code does not set the output '%s'" % name)
        v = space[name]
        if typ == "num":
            result[name] = _number(v, name)
        elif typ == "point":
            result[name] = _point(v, name)
        else:
            try:
                items = list(v)
            except TypeError:
                raise PyNodeError("output %s: a list is expected" % name)
            if len(items) > max_items:
                raise PyNodeError("output %s: %d items is over %d" % (name, len(items), max_items))
            conv = _number if typ == "nums" else _point
            result[name] = [conv(x, name) for x in items]
    return result
