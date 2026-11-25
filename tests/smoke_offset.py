# -*- coding: utf-8 -*-
# Smoke test: derived (offset) alignment geometry, InfraAlignment/OffsetGeometry.py
# Run: freecadcmd.exe C:/FreeCAD_Mod/infrastructure/tests/smoke_offset.py

import math
import sys

sys.path.insert(0, r"C:\FreeCAD_Mod\infrastructure")

from FreeCAD import Vector
from InfraAlignment.AlignmentElements import (
    build_elements_with_curves, LineElement, ArcElement,
)
from InfraAlignment import OffsetGeometry as O

failures = []


def check(cond, msg):
    if not cond:
        failures.append(msg)
        print("FAIL: " + msg)


def close(a, b, tol=1e-4):
    return abs(a - b) <= tol


def chain_ok(elems, tol=1e-3):
    for a, b in zip(elems[:-1], elems[1:]):
        if (a.point_at(a.length) - b.point_at(0.0)).Length > tol:
            return False
    return True


def lateral(src_elems, pt):
    """signed distance of pt from the source axis (+ right) via projection"""
    best = None
    for e in src_elems:
        s, dist, sign = e.project_point(pt)
        if best is None or dist < best[0]:
            best = (dist, sign)
    return best[0] * best[1]


pts = [Vector(0, 0, 0), Vector(200, 0, 0), Vector(400, 100, 0), Vector(600, 100, 0)]
src = build_elements_with_curves(pts, {"1": {"type": "Arc", "radius": 150.0}})
total = src[-1].station_end
print("source length %.3f, %d elements" % (total, len(src)))

# [1] whole-alignment offset
print("[1] whole offset")
elems = O.build_offset_elements(src, [], 5.0)
check(chain_ok(elems), "whole: chain continuous")
for s in (10.0, total * 0.5, total - 10.0):
    p = None
    for e in elems:
        if e.station_start <= s <= e.station_end:
            p = e.point_at(s - e.station_start)
            break
    check(p is not None and close(abs(lateral(src, p)), 5.0, 0.05),
          "whole: offset 5 m at s=%.1f" % s)
check(any(isinstance(e, ArcElement) for e in elems), "whole: arc stays an arc")
arc_s = [e for e in src if isinstance(e, ArcElement)][0]
arc_o = [e for e in elems if isinstance(e, ArcElement)][0]
exp = arc_s._radius + (5.0 if arc_s._direction == "left" else -5.0)
check(close(arc_o._radius, exp), "whole: arc radius %.3f expected %.3f" % (arc_o._radius, exp))
elems_l = O.build_offset_elements(src, [], -5.0)
arc_l = [e for e in elems_l if isinstance(e, ArcElement)][0]
exp_l = arc_s._radius + (-5.0 if arc_s._direction == "left" else 5.0)
check(close(arc_l._radius, exp_l), "whole: left offset radius")

# [2] cut: offset starts at station 100 (after) with perpendicular step
print("[2] after station")
base, zones = O.zones_from_spec("after", 4.0, s1=100.0)
elems = O.build_offset_elements(src, zones, base)
check(chain_ok(elems), "after: chain continuous")
first = elems[0]
check(close(first.point_at(0).x, 0) and close(first.point_at(0).y, 0), "after: starts on the source")
links = [e for e in elems if isinstance(e, LineElement) and close(e.length, 4.0, 1e-3)]
check(len(links) == 1, "after: one 4 m cut (found %d)" % len(links))
if links:
    l = links[0]
    check(close(l.start_pt.x, 100.0, 1e-3) and abs(l.start_pt.y) < 1e-3, "after: cut at PK 100")
    check(close(abs(l.end_pt.y - l.start_pt.y), 4.0, 1e-3) and close(l.end_pt.x, l.start_pt.x, 1e-3),
          "after: cut is perpendicular to the axis")
check(close(sum(e.length for e in elems), total + 4.0, 0.5), "after: total length ~ source + cut")

# [3] before station
print("[3] before station")
base, zones = O.zones_from_spec("before", -3.0, s1=150.0)
elems = O.build_offset_elements(src, zones, base)
check(chain_ok(elems), "before: chain continuous")
check(close(abs(elems[0].point_at(0).y), 3.0, 1e-3), "before: starts offset")
last = elems[-1]
check(close(last.point_at(last.length).x, 600.0, 1e-3) and close(last.point_at(last.length).y, 100.0, 1e-3),
      "before: ends on the source")

# [4] two ranges
print("[4] ranges")
base, zones = O.zones_from_spec("ranges", 6.0, ranges=[(124.569, 352.075), (478.0, 490.09)])
elems = O.build_offset_elements(src, zones, base)
check(chain_ok(elems), "ranges: chain continuous")
cuts = [e for e in elems if isinstance(e, LineElement) and close(e.length, 6.0, 1e-3)]
check(len(cuts) == 4, "ranges: four cuts (found %d)" % len(cuts))
mid = [e for e in elems if e.station_start <= 200 <= e.station_end][0]
check(close(abs(lateral(src, mid.point_at(max(0, 200 - mid.station_start)))), 6.0, 0.1), "ranges: offset inside")
check(abs(elems[0].point_at(0).y) < 1e-6, "ranges: starts on the source")
check(close(elems[-1].point_at(elems[-1].length).x, 600.0, 1e-3), "ranges: ends on the source")

b2, z2 = O.zones_from_spec("ranges", 6.0, ranges=[(352.075, 124.569)])
check(z2[0]["from"] < z2[0]["to"], "ranges: reversed bounds swapped")

# [5] clothoid source -> polyline offset
print("[5] clothoid source")
src_c = build_elements_with_curves(pts, {"1": {"type": "Arc", "radius": 150.0,
                                              "spiral_in": 40.0, "spiral_out": 40.0}})
ec = O.build_offset_elements(src_c, [], 3.0)
check(chain_ok(ec, 2e-3), "clothoid: chain continuous")
mid_c = [e for e in src_c if e.element_type == "Clothoid"][0]
sm = mid_c.station_start + mid_c.length * 0.5
for e in ec:
    if e.station_start <= sm <= e.station_end:
        p = e.point_at(sm - e.station_start)
        check(abs(abs(lateral(src_c, p)) - 3.0) < 0.2, "clothoid: offset ~3 m (%.3f)" % lateral(src_c, p))
        break

# [6] detach: frozen part does not follow a change of the source
print("[6] detach")
base, zones = 5.0, []
frozen = O.detach_ranges(src, zones, base, [], [(250.0, 350.0)])
check(len(frozen) == 1 and close(frozen[0]["from"], 250.0) and close(frozen[0]["to"], 350.0), "detach: one frozen part")
before = O.build_offset_elements(src, zones, base, frozen)
check(chain_ok(before), "detach: chain continuous before change")
check(close(sum(e.length for e in before), sum(e.length for e in O.build_offset_elements(src, zones, base)), 1e-3),
      "detach: unchanged source gives the same length")

pts2 = [Vector(0, 0, 0), Vector(200, 0, 0), Vector(400, 160, 0), Vector(600, 100, 0)]
src2 = build_elements_with_curves(pts2, {"1": {"type": "Arc", "radius": 150.0}})
after = O.build_offset_elements(src2, zones, base, frozen)
check(chain_ok(after, 1e-3), "detach: chain continuous after source edit (links close gaps)")
fe = frozen[0]["elements"]
got = [e for e in after if any(close(e.point_at(0).x, d["start"][0], 1e-6) and close(e.point_at(0).y, d["start"][1], 1e-6) for d in fe)]
check(len(got) >= len(fe), "detach: frozen elements preserved after source edit")
free = O.build_offset_elements(src2, zones, base, [])
check(abs(sum(e.length for e in after) - sum(e.length for e in free)) > 1e-3, "detach: result really differs from a live offset")
check(close(after[0].point_at(0).x, 0, 1e-6) and close(abs(after[0].point_at(0).y), 5.0, 1e-3), "detach: live part still follows")

# [7] detach whole -> editable points + curves reproduce the geometry
print("[7] points <-> elements")
frozen_all = O.detach_ranges(src, [], 5.0, [], [(0.0, total)])
elems_all = O.build_offset_elements(src, [], 5.0, frozen_all)
p3, c3 = O.elements_to_points_curves(elems_all)
rebuilt = build_elements_with_curves(p3, c3)
check(close(rebuilt[-1].station_end, elems_all[-1].station_end, 0.05),
      "points: rebuilt length %.3f vs %.3f" % (rebuilt[-1].station_end, elems_all[-1].station_end))
e_end = rebuilt[-1].point_at(rebuilt[-1].length)
o_end = elems_all[-1].point_at(elems_all[-1].length)
check((e_end - o_end).Length < 1e-3, "points: same end point")
check(any(e.element_type == "Arc" for e in rebuilt), "points: arc survives")

check(O.merge_ranges([(1, 5), (4, 9), (20, 30)]) == [(1, 9), (20, 30)], "merge_ranges")
check(O.detach_spec("after", 100.0, s1=40.0) == [(40.0, 100.0)], "detach_spec after")

print("")
if failures:
    print("%d FAILURE(S)" % len(failures))
    sys.stdout.flush()
    sys.exit(1)
print("ALL CHECKS PASSED")
