# -*- coding: utf-8 -*-
# Smoke test: profile table data (InfraProfile/ProfileTable.py)
# Run: freecadcmd.exe C:/FreeCAD_Mod/infrastructure/tests/smoke_ptable.py

import math
import sys

sys.path.insert(0, r"C:\FreeCAD_Mod\infrastructure")

from InfraProfile import ProfileTable as PT
from InfraProfile import ProfileGeometry as G
from InfraProfile import ProfileEdit as E

failures = []


def check(cond, msg):
    if not cond:
        failures.append(msg)
        print("FAIL: " + msg)


def close(a, b, tol=1e-6):
    return abs(a - b) <= tol


pts = [(0.0, 100.0), (200.0, 104.0), (400.0, 100.0), (600.0, 103.0)]
cur = {"1": {"type": "Parabola", "length": 100.0}, "2": {"type": "Arc", "radius": 3000.0, "spiral_in": 20.0, "spiral_out": 20.0}}

print("[1] rows <-> model")
rows = PT.rows_from_model(pts, cur)
check(rows[1]["curve"] == "Parabola" and rows[1]["length"] == 100.0, "parabola row")
check(rows[2]["curve"] == "Transition" and rows[2]["radius"] == 3000.0 and rows[2]["spiral"] == 20.0, "transition row")
check(rows[0]["curve"] == "None" and rows[3]["curve"] == "None", "plain rows")
p2, c2 = PT.rows_to_model(rows)
check(p2 == pts and c2 == cur, "round trip: %s" % c2)
rows[0]["curve"] = "Arc"; rows[0]["radius"] = 100.0
rows[3]["curve"] = "Parabola"; rows[3]["length"] = 50.0
check(set(PT.rows_to_model(rows)[1]) == {"1", "2"}, "the end PVI take no curve")
rows[1]["length"] = 0.0
check("1" not in PT.rows_to_model(rows)[1], "a curve without a value is dropped")
rows[2]["curve"] = "Arc"
check(PT.rows_to_model(rows)[1]["2"] == {"type": "Arc", "radius": 3000.0}, "Arc drops the transitions")

print("[2] validation")
rows = PT.rows_from_model(pts, cur)
check(not PT.validate_rows(rows, G.KIND_FUNCTION), "valid")
check(PT.validate_rows(rows[:1], G.KIND_FUNCTION), "needs two PVI")
bad = PT.rows_from_model([(0.0, 1.0), (100.0, 2.0), (50.0, 3.0)], {})
check(any("in order" in p for p in PT.validate_rows(bad, G.KIND_FUNCTION)), "stations out of order (Function)")
check(not any("in order" in p for p in PT.validate_rows(bad, G.KIND_POLYLINE)), "fine for a polyline")
check([r["s"] for r in PT.sort_rows(bad)] == [0.0, 50.0, 100.0], "sort")
jump = PT.rows_from_model([(0.0, 1.0), (100.0, 2.0), (100.0, 5.0), (200.0, 6.0)], {})
check(not PT.validate_rows(jump, G.KIND_FUNCTION), "a jump (same station, other level) is valid")
same = PT.rows_from_model([(0.0, 1.0), (0.0, 1.0)], {})
check(any("same point" in p for p in PT.validate_rows(same, G.KIND_FUNCTION)), "duplicate point")
nan = PT.rows_from_model(pts, cur)
nan[1]["z"] = float("nan")
check(any("not a number" in p for p in PT.validate_rows(nan, G.KIND_FUNCTION)), "NaN")

print("[3] computed columns")
rows = PT.rows_from_model(pts, cur)
cc = PT.computed_columns(rows)
check(cc[0]["grade_in"] is None and close(cc[0]["grade_out"], 20.0), "first row: grade out 20 per mille")
check(close(cc[1]["grade_in"], 20.0) and close(cc[1]["grade_out"], -20.0), "crest: +20 / -20")
check(close(cc[1]["a"], -4.0), "A = -4 %%: %s" % cc[1]["a"])
check(close(cc[1]["k"], 100.0 / 4.0), "K = L / |A| = 25: %s" % cc[1]["k"])
check(close(cc[1]["tangent"], 50.0) and close(cc[1]["curve_start"], 150.0) and close(cc[1]["curve_end"], 250.0), "curve stations")
delta = abs(math.atan(0.015) - math.atan(-0.02)) if False else abs(math.atan(0.015) - math.atan(-0.02))
check(close(cc[2]["tangent"], 3000.0 * math.tan(abs(math.atan(0.015) - math.atan(-0.02)) / 2.0), 1e-6), "arc tangent length")
check(cc[3]["grade_out"] is None and cc[3]["a"] is None, "last row")
# the parabola is limited by its neighbours
rows[1]["length"] = 5000.0
cl = PT.computed_columns(rows)[1]["curve_length"]
check(close(cl, 400.0), "parabola length limited to the room: %s" % cl)
jr = PT.computed_columns(jump)
check(jr[1]["grade_out"] is None and jr[2]["grade_in"] is None, "no grade across a jump")

print("[4] element rows")
chain = G.build_profile_chain(pts, cur)
er = PT.element_rows(chain, 1000.0)
types = [r["type"] for r in er]
check("Parabola" in types and "Tangent" in types and "Curve" in types and "Spiral in" in types, "types: %s" % types)
tan = [r for r in er if r["type"] == "Tangent"][0]
check(close(tan["grade_in"], 20.0, 1e-6) and close(tan["s0"], 1000.0), "tangent grade and absolute station")
par = [r for r in er if r["type"] == "Parabola"][0]
check(close(par["grade_in"], 20.0) and close(par["grade_out"], -20.0) and close(par["k"], 25.0), "parabola grades and K")
check(close(par["length"], 100.0), "parabola horizontal length")
jr_chain = G.build_profile_chain([(0.0, 1.0), (100.0, 2.0), (100.0, 5.0), (200.0, 6.0)])
jt = [r["type"] for r in PT.element_rows(jr_chain)]
check(jt == ["Tangent", "Jump", "Tangent"], "jump row: %s" % jt)
arc = [r for r in er if r["type"] == "Curve"][0]
check(arc["radius"] is not None and abs(arc["grade_in"]) < 100, "curve radius and grades")

print("[5] append a grade")
r2 = PT.append_grade(PT.rows_from_model(pts, cur), 100.0, -25.0)
check(close(r2[-1]["s"], 700.0) and close(r2[-1]["z"], 103.0 - 2.5), "100 m at -25 per mille")
for args in ((0.0, 10.0),):
    try:
        PT.append_grade(PT.rows_from_model(pts, cur), *args)
        check(False, "zero length")
    except ValueError:
        pass
try:
    PT.append_grade([], 10.0, 0.0)
    check(False, "needs a first point")
except ValueError:
    pass

print("[6] warnings")
rows = PT.rows_from_model(pts, {"1": {"type": "Parabola", "length": 900.0}})
w = PT.build_warnings(rows, G.build_profile_chain(*PT.rows_to_model(rows)))
check(any("reduced" in x for x in w), "a parabola that does not fit: %s" % w)
rows = PT.rows_from_model(pts, cur)
check(not PT.build_warnings(rows, G.build_profile_chain(*PT.rows_to_model(rows))), "no warnings when everything fits: %s" % PT.build_warnings(rows, G.build_profile_chain(*PT.rows_to_model(rows))))

print("")
if failures:
    print("%d FAILURE(S)" % len(failures))
    sys.stdout.flush()
    sys.exit(1)
print("ALL CHECKS PASSED")
