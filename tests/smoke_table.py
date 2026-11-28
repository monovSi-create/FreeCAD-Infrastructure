# -*- coding: utf-8 -*-
# Smoke test: table view data (InfraAlignment/LayoutTable.py)
# Run: freecadcmd.exe C:/FreeCAD_Mod/infrastructure/tests/smoke_table.py

import math
import sys

sys.path.insert(0, r"C:\FreeCAD_Mod\infrastructure")

from FreeCAD import Vector

from InfraAlignment import LayoutTable as T
from InfraAlignment.AlignmentElements import (
    build_elements_with_curves, ArcElement, ClothoidElement, LineElement)

failures = []


def check(cond, msg):
    if not cond:
        failures.append(msg)
        print("FAIL: " + msg)


def close(a, b, tol=1e-6):
    return abs(a - b) <= tol


def build(points, curves):
    return build_elements_with_curves([Vector(*p) for p in points], curves)


print("[1] rows <-> model")
pts = [(0, 0, 0), (200, 0, 0), (400, 100, 0), (600, 100, 0)]
cur = {"1": {"type": "Arc", "radius": 150.0, "spiral_in": 30.0}, "2": {"type": "Arc", "radius": 200.0}}
rows = T.rows_from_model(pts, cur)
check(rows[1]["radius"] == 150.0 and rows[1]["spiral_in"] == 30.0 and rows[1]["spiral_out"] == 0.0 and rows[0]["radius"] == 0.0, "rows read")
p2, c2 = T.rows_to_model(rows)
check(p2 == pts and c2 == cur, "round trip: %s" % c2)
rows[0]["radius"] = 50.0
rows[3]["radius"] = 50.0
check(T.rows_to_model(rows)[1] == cur, "end points never carry a curve")
rows[1]["radius"] = 0.0
check("1" not in T.rows_to_model(rows)[1], "radius 0 = plain vertex")

print("[2] validation")
check(not T.validate_rows(T.rows_from_model(pts, cur)), "valid table")
check(T.validate_rows(T.rows_from_model(pts[:1], {})), "one vertex is not enough")
bad = T.rows_from_model(pts, cur)
bad[2]["radius"] = -5.0
check(any("negative" in p for p in T.validate_rows(bad)), "negative radius")
dup = T.rows_from_model([(0, 0, 0), (0, 0, 0), (5, 5, 0)], {})
check(any("same place" in p for p in T.validate_rows(dup)), "coincident vertices")
nan = T.rows_from_model(pts, cur)
nan[1]["x"] = float("nan")
check(any("not a number" in p for p in T.validate_rows(nan)), "NaN")

print("[3] computed columns")
rows = T.rows_from_model(pts, cur)
els = build(pts, cur)
comp = T.computed_columns(rows, els, start_station=1000.0)
check(comp[0]["station"] is not None and close(comp[0]["station"], 1000.0), "start station")
check(close(comp[3]["station"], 1000.0 + els[-1].station_end), "end station")
d1 = math.degrees(math.atan2(100, 200))
check(close(comp[1]["deflection"], d1, 1e-6) and comp[1]["deflection"] > 0, "deflection at PI 1 is left: %.4f" % comp[1]["deflection"])
check(close(comp[2]["deflection"], -d1, 1e-6), "and right at PI 2")
check(comp[0]["deflection"] is None and comp[3]["deflection"] is None, "none at the ends")
check(comp[1]["tangent"] and comp[1]["tangent"] > 0 and comp[1]["built_radius"] is not None, "tangent length and built radius")
check(comp[1]["built_in"] is not None and abs(comp[1]["built_in"] - 30.0) < 1e-6, "built entry transition %s" % comp[1]["built_in"])
check(comp[1]["station"] > 1000.0 + 150.0, "station of a curved PI = TS station + tangent distance")
check(not T.build_warnings(rows, comp), "no warnings when everything fits: %s" % T.build_warnings(rows, comp))
tight = T.rows_from_model([(0, 0, 0), (50, 0, 0), (100, 40, 0), (150, 40, 0)], {"1": {"type": "Arc", "radius": 500.0}})
tc = T.computed_columns(tight, build([(r["x"], r["y"], 0) for r in tight], {"1": {"type": "Arc", "radius": 500.0}}))
w = T.build_warnings(tight, tc)
check(any("reduced" in x for x in w), "a radius that does not fit is reported: %s" % w)

print("[4] element rows")
er = T.element_rows(els, 1000.0)
types = [r["type"] for r in er]
check(types[0] == "Line" and "Curve" in types and "Spiral in" in types and types.count("Line") >= 2, "types %s" % types)
cv = [r for r in er if r["type"] == "Curve"][0]
check(close(cv["delta"], math.degrees(cv["length"] / cv["radius"])) and close(cv["tangent"], cv["radius"] * math.tan(math.radians(cv["delta"]) / 2)), "curve delta and tangent")
check(cv["turn"] == "L" and cv["radius"] > 0, "turn direction")
sp = [r for r in er if r["type"] == "Spiral in"][0]
check(sp["param_a"] > 0 and close(sp["param_a"] ** 2, sp["radius"] * sp["length"], 1e-3), "A^2 = R L")
check(close(er[0]["start_station"], 1000.0) and close(er[-1]["end_station"], 1000.0 + els[-1].station_end), "stations of the table")
check(all(close(a["end_station"], b["start_station"], 1e-6) for a, b in zip(er[:-1], er[1:])), "stations are continuous")
check(close(er[0]["bearing_in"], 90.0), "bearing of the first straight is 90 (east)")
check(all(0 <= r["bearing_in"] < 360 for r in er), "bearings in 0..360")

print("[5] creating row by row")
p, c = T.append_line([(0, 0, 0)], {}, 90.0, 100.0)
check(close(p[-1][0], 100.0) and close(p[-1][1], 0.0), "line by bearing 90 east: %s" % (p[-1],))
p, c = T.append_line(p, c, 0.0, 50.0)
check(close(p[-1][0], 100.0) and close(p[-1][1], 50.0), "then 50 m north")
check(close(T.end_bearing(p), 0.0), "end bearing")
try:
    T.append_line([], {}, 0.0, 10.0)
    check(False, "needs a first point")
except ValueError:
    pass
try:
    T.append_line(p, c, 0.0, 0.0)
    check(False, "zero length")
except ValueError:
    pass

p, c = T.append_line([(0, 0, 0)], {}, 90.0, 100.0)
p, c = T.append_curve(p, c, 100.0, 100.0, "left")           # turns 1 rad to the left
els = build(p, c)
arc = [e for e in els if isinstance(e, ArcElement)][0]
check(close(arc._radius, 100.0, 1e-6) and close(arc.length, 100.0, 1e-4), "curve radius 100, length %.4f" % arc.length)
check(close(T.end_bearing(p), 90.0 - math.degrees(1.0), 1e-6) or close(T.end_bearing(p), (90.0 - math.degrees(1.0)) % 360, 1e-6), "left curve turns the bearing by 1 rad: %.4f" % T.end_bearing(p))
check(arc._direction == "left", "direction")
last = els[-1]
check(close(last.bearing_at(last.length), T.end_bearing(p), 1e-4), "chain end tangent matches the new last segment")
check(close(els[-1].point_at(els[-1].length).x, p[-1][0], 1e-6), "chain ends at the appended point")
# keep going: a straight then a right curve
p, c = T.append_line(p, c, T.end_bearing(p), 80.0)
p, c = T.append_curve(p, c, 150.0, 120.0, "right")
els = build(p, c)
check(len([e for e in els if isinstance(e, ArcElement)]) == 2 and len(els) >= 4, "four figures")
check(all((a.point_at(a.length) - b.point_at(0)).Length < 1e-4 for a, b in zip(els[:-1], els[1:])), "the chain is continuous")
t_end = els[-1].bearing_at(els[-1].length)
check(close(T.end_bearing(p), t_end, 1e-3), "end tangent after two curves")
# a curve with transitions
p3, c3 = T.append_line([(0, 0, 0)], {}, 90.0, 200.0)
p3, c3 = T.append_curve(p3, c3, 200.0, 150.0, "right", spiral_in=40.0, spiral_out=40.0)
check(c3[str(len(p3) - 3)]["spiral_in"] == 40.0 and len(p3) == 5, "spirals stored on the PI, plus a short exit straight")
check(any(isinstance(e, ClothoidElement) for e in build(p3, c3)), "spirals built")
# first curve needs a bearing when there is a single point
try:
    T.append_curve([(0, 0, 0)], {}, 100.0, 50.0, "left")
    check(False, "single point needs a bearing")
except ValueError:
    pass
q, qc = T.append_curve([(0, 0, 0)], {}, 100.0, 50.0, "left", bearing_deg=0.0)
check(len(q) == 3, "curve from a single point with a given bearing")
for bad_args in ((100.0, 800.0, "left"), (0.0, 50.0, "left"), (100.0, 50.0, "up")):
    try:
        T.append_curve(p, c, *bad_args)
        check(False, "must refuse %s" % (bad_args,))
    except ValueError:
        pass

print("")
if failures:
    print("%d FAILURE(S)" % len(failures))
    sys.stdout.flush()
    sys.exit(1)
print("ALL CHECKS PASSED")
