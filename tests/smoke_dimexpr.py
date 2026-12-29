# -*- coding: utf-8 -*-
# Millimetres in section templates: InfraSolids/DimExpr.py + DimUI.py.
# Pure Python (also runs under plain `python`).

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from InfraSolids import DimExpr as DX
from InfraSolids import DimUI as DU
from InfraSolids import Assembly as AS
import InfraUnits as U

U.force_system("metric")
failures = []


def check(name, got, want):
    if got != want:
        failures.append("%s: got %r, want %r" % (name, got, want))


NAMES = DX.names_of(["w", "h", "lane"], ["lanes", "cross"])

print("[1] expressions")
for metres, mm, kind in (
        ("0.5", "500", DX.LEN),
        ("-0.15", "-150", DX.LEN),
        ("w/2 + 0.5", "w/2 + 500", DX.LEN),
        ("i*3", "i*3000", DX.LEN),
        ("3*i", "3000*i", DX.LEN),
        ("2*w", "2*w", DX.LEN),
        ("w*0.5 + 0.1", "w*0.5 + 100", DX.LEN),
        ("lane*lanes", "lane*lanes", DX.LEN),
        ("-cross", "-cross", DX.NUM),
        ("0.02", "0.02", DX.NUM),
        ("max(w, 1.5)", "max(w, 1500)", DX.LEN),
        ("0.3 if s > 100 else 0.5", "300 if s > 100 else 500", DX.LEN),
        ("1 if w > 2.5 else 0", "1 if w > 2500 else 0", DX.NUM),
        ("h/w", "h/w", DX.NUM),
        ("sqrt(w*w + h*h)", "sqrt(w*w + h*h)", DX.LEN),
        ("i % 2", "i % 2", DX.NUM),
        ("z + 0.5", "z + 500", DX.LEN),
        ("bad +", "bad +", DX.LEN)):
    check("to mm " + metres, DX.convert(metres, 1000.0, NAMES, kind), mm)
    check("to m " + mm, DX.convert(mm, 0.001, NAMES, kind), metres)

print("[2] numbers")
check("number", DX.convert(0.3333, 1000.0, NAMES), 333.3)
check("count", DX.convert(3.0, 1000.0, NAMES, DX.NUM), 3.0)

print("[3] the converted text means the same")
env = {"w": 3.0, "h": 2.0, "i": 2}
for text in ("w/2 + 0.5", "i*0.3 - h", "max(w, h) + 0.25"):
    mm = DX.convert(text, 1000.0, NAMES)
    big = dict(env, w=3000.0, h=2000.0)
    if abs(AS.eval_expr(mm, big) - 1000.0 * AS.eval_expr(text, env)) > 1e-6:
        failures.append("value of %s -> %s" % (text, mm))

print("[4] parameter kinds")
asm = {"params": {"lane": 3.5, "lanes": 2, "cross": 0.02,
                  "said": {"value": 4, "unit": "number"}},
       "steps": [{"repeat": "lanes", "var": "i", "steps": [
           {"point": "R{i}", "dn": "lane", "slope": "-cross"}]}]}
check("kinds", DU.param_kinds(asm), {"lane": DU.LEN, "lanes": DU.NUM, "cross": DU.NUM,
                                     "said": DU.NUM})
check("show", DU.show(asm, "lane + 0.25"), "lane + 250")
check("read", DU.read(asm, "lane + 250"), "lane + 0.25")

print("[5] sketch scaling")
sk = {"points": {"p1": {"n": 1.5, "z": -0.2}},
      "figures": [{"name": "C", "type": "circle", "center": "p1", "radius": 0.4, "dn": "0.1"}],
      "constraints": [{"id": "c1", "type": "angle", "refs": [], "value": 30},
                      {"id": "c2", "type": "distance", "refs": [], "value": "lane/2"}]}
big = DU.scale_sketch(asm, sk, 1000.0)
check("point", (big["points"]["p1"]["n"], big["points"]["p1"]["z"]), (1500.0, -200.0))
check("circle", (big["figures"][0]["radius"], big["figures"][0]["dn"]), (400.0, "100"))
check("constraints", [c["value"] for c in big["constraints"]], [30, "lane/2"])

U.force_system(None)
if failures:
    print("FAILURES:")
    for f in failures:
        print("  " + f)
    sys.stdout.flush()
    sys.exit(1)
print("ALL CHECKS PASSED")
