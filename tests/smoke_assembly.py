# -*- coding: utf-8 -*-
# Smoke test: parametric section engine (InfraSolids/Assembly.py) and its use
# by ProfileSolid. Run: freecadcmd.exe C:/FreeCAD_Mod/infrastructure/tests/smoke_assembly.py

import json
import sys

sys.path.insert(0, r"C:\FreeCAD_Mod\infrastructure")

import FreeCAD as App
from FreeCAD import Vector

from InfraSolids import Assembly as A

failures = []


def check(cond, msg):
    if not cond:
        failures.append(msg)
        print("FAIL: " + msg)


def close(a, b, tol=1e-9):
    return abs(a - b) <= tol


print("[1] expressions")
env = {"a": 3.0, "b": 2.0}
check(A.eval_expr("a*b + 1", env) == 7.0, "arithmetic")
check(A.eval_expr("max(a, b) if a > b else 0", env) == 3.0, "ternary and functions")
check(A.eval_expr("a > 1 and b < 5", env) == True, "boolean")
for bad in ("__import__('os')", "a.real", "open('x')", "a[0]", "lambda: 1", "[1]", "'s'", "a**99", "1/0", "zzz"):
    try:
        A.eval_expr(bad, env)
        check(False, "must reject: " + bad)
    except A.ExprError:
        pass

road = {
    "params": {"lane": 3.5, "lanes": 2, "cross": 0.02, "thick": 0.3},
    "steps": [
        {"point": "CL"},
        {"point": "CLb", "from": "CL", "dz": "-thick"},
        {"repeat": "lanes", "var": "i", "steps": [
            {"point": "T{i}", "from": "CL" if False else None, "at": ["lane*(i+1)", "-cross*lane*(i+1)"]},
            {"point": "B{i}", "from": "T{i}", "dz": "-thick"}]},
        {"shape": "Pavement", "points": ["CL", "T0", "T1", "B1", "B0", "CLb"],
         "fill": "Asphalt", "properties": {"Layer": "Wearing"}},
    ]}

print("[2] evaluation with loops")
r = A.evaluate(road, {"s": 0.0, "grade": 0.01})
check(not r["errors"], "no errors: %s" % r["errors"])
check(set(r["points"]) == {"CL", "CLb", "T0", "T1", "B0", "B1"}, "points %s" % sorted(r["points"]))
check(close(r["points"]["T1"][0], 7.0) and close(r["points"]["T1"][1], -0.02 * 7.0), "T1 at n=7 with crossfall")
check(len(r["shapes"]) == 1 and r["shapes"][0]["fill"] == "Asphalt" and r["shapes"][0]["properties"]["Layer"] == "Wearing", "shape with fill and properties")
check(not A.check_result(r), "valid shape: %s" % A.check_result(r))

print("[3] parameters, overrides and conditions")
r2 = A.evaluate(road, {}, {"lanes": 3, "lane": 4.0})
check(close(r2["points"]["T2"][0], 12.0), "override lanes / lane")
cond = {"params": {"w": 4.0}, "steps": [
    {"point": "A"}, {"point": "B", "from": "A", "dn": "w"},
    {"if": "grade > 0.05",
     "then": [{"point": "C", "from": "B", "dz": 1.0}],
     "else": [{"point": "C", "from": "B", "dz": 0.2}]},
    {"point": "D", "from": "A", "dz": "C_dz_unknown"},
    {"shape": "S", "points": ["A", "B", "C"]}]}
flat = A.evaluate(cond, {"grade": 0.01})
steep = A.evaluate(cond, {"grade": 0.08})
check(close(flat["points"]["C"][1], 0.2) and close(steep["points"]["C"][1], 1.0), "if / else follows the context")
check(any("C_dz_unknown" in e or "D" in e for e in flat["errors"]) and flat["shapes"], "a bad rule is reported, the rest still works")

print("[4] loop with chained names and limits")
chain = {"steps": [{"point": "P0"}, {"repeat": 4, "var": "k", "steps": [
    {"point": "P{k+1}", "from": "P{k}", "dn": 1.0}]}]}
rc = A.evaluate(chain)
check(close(rc["points"]["P4"][0], 4.0) and not rc["errors"], "P{k+1} from P{k}")
runaway = {"steps": [{"repeat": 100000, "var": "i", "steps": [{"point": "X{i}"}]}]}
rr = A.evaluate(runaway)
check(len(rr["points"]) <= 1000, "loop count is capped (%d)" % len(rr["points"]))

print("[5] behaviour sweep and checks")
sw = A.sweep(road, [{"s": s, "grade": g} for s, g in ((0, 0.0), (100, 0.04), (200, -0.04))])
check(len(sw) == 3 and all(not A.check_result(res) for _, res in sw), "sweep ok")
bad = {"steps": [{"point": "A"}, {"point": "B", "dn": 1}, {"point": "C", "dn": 2},
                 {"shape": "Line", "points": ["A", "B", "C"]}]}
check(any("no area" in p for p in A.check_result(A.evaluate(bad))), "degenerate shape found")
bow = {"steps": [{"point": "A", "at": [0, 0]}, {"point": "B", "at": [2, 2]},
                 {"point": "C", "at": [2, 0]}, {"point": "D", "at": [0, 2]},
                 {"shape": "Bow", "points": ["A", "B", "C", "D"]}]}
check(any("crosses itself" in p for p in A.check_result(A.evaluate(bow))), "self-intersection found")

print("[6] ProfileSolid built from an assembly")
from InfraAlignment.InfraAlignmentFeature import make_infra_alignment
from InfraProfile.ProfileFeature import make_profile
from InfraSolids.SolidFeatures import make_profile_solid
doc = App.newDocument("AsmSmoke")
ax = make_infra_alignment("Ax", "Alignment")
ax.Points = [Vector(0, 0, 0), Vector(400, 0, 0)]
doc.recompute()
prof = make_profile(ax, "P")
prof.PVIPoints = [Vector(0, 10, 0), Vector(200, 10, 0), Vector(400, 18, 0)]    # 0 % then 4 %
doc.recompute()
sol = make_profile_solid(prof, [], step=20.0)
asm = {"params": {"w": 4.0, "t": 0.5}, "steps": [
    {"point": "A", "at": ["-w", 0]}, {"point": "B", "at": ["w", 0]},
    {"point": "C", "from": "B", "dz": "-t"}, {"point": "D", "from": "A", "dz": "-t"},
    {"shape": "Slab", "points": ["A", "B", "C", "D"], "fill": "Concrete", "properties": {"Class": "Slab"}},
    {"if": "grade > 0.02", "then": [
        {"point": "K1", "at": ["w", 0]}, {"point": "K2", "at": ["w+0.3", 0]},
        {"point": "K3", "at": ["w+0.3", 0.6]}, {"point": "K4", "at": ["w", 0.6]},
        {"shape": "Kerb", "points": ["K1", "K2", "K3", "K4"], "fill": "Concrete"}], "else": []}]}
sol.AssemblyData = json.dumps(asm)
doc.recompute()
info = json.loads(sol.ShapeInfo)
names = [i["name"] for i in info]
check("Slab" in names and "Kerb" in names, "shapes in ShapeInfo: %s" % names)
slab = [i for i in info if i["name"] == "Slab"][0]
kerb = [i for i in info if i["name"] == "Kerb"][0]
check(abs(slab["volume"] - 8.0 * 0.5 * 400.0) < 8.0 * 0.5 * 400.0 * 0.01, "slab volume %.1f" % slab["volume"])
check(slab["fill"] == "Concrete" and slab["properties"]["Class"] == "Slab", "fill and properties carried to ShapeInfo")
check(kerb["from_s"] >= 200.0 - 25.0, "the kerb exists only where the grade is above 2 percent (from s=%.0f)" % kerb["from_s"])
check(len(sol.Shape.Solids) >= 2 and sol.Shape.isValid(), "compound of solids")
sol.AssemblyOverrides = json.dumps({"w": 5.0})
doc.recompute()
slab = [i for i in json.loads(sol.ShapeInfo) if i["name"] == "Slab"][0]
check(abs(slab["volume"] - 10.0 * 0.5 * 400.0) < 10.0 * 0.5 * 400.0 * 0.01, "override changes the solid (%.1f)" % slab["volume"])

print("")
if failures:
    print("%d FAILURE(S)" % len(failures))
    sys.stdout.flush()
    sys.exit(1)
print("ALL CHECKS PASSED")
