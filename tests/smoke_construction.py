# -*- coding: utf-8 -*-
# Smoke test: interactive construction geometry
# (InfraAlignment/AlignmentConstruction.py) checked through the real
# element builder (build_elements_with_curves).
#
# Run:  freecadcmd.exe C:/FreeCAD_Mod/infrastructure/tests/smoke_construction.py
# (script path must be pure ASCII; use forward slashes)

import math
import sys

sys.path.insert(0, r"C:\FreeCAD_Mod\infrastructure")

from FreeCAD import Vector

from InfraAlignment import AlignmentConstruction as C
from InfraAlignment.AlignmentElements import (
    build_elements_with_curves, LineElement, ArcElement,
)

failures = []


def check(cond, msg):
    if not cond:
        failures.append(msg)
        print("FAIL: " + msg)


def close(a, b, tol=1e-6):
    return abs(a - b) <= tol


def build(points, curves):
    return build_elements_with_curves([Vector(*p) for p in points], curves)


def dist(p, q):
    return math.hypot(p[0] - q[0], p[1] - q[1])


def chain_ok(elements, tol=1e-6):
    """Every element starts where the previous one ended."""
    for prev, nxt in zip(elements, elements[1:]):
        if isinstance(prev, LineElement):
            end = prev.end_pt
        else:
            end = prev.point_at(prev.length)
        start = nxt.start_pt if hasattr(nxt, "start_pt") else nxt.point_at(0)
        if (end - start).Length > tol:
            return False
    return True


print("[1] tangent arc after a line")
pts = [(0.0, 0.0, 0.0), (100.0, 0.0, 0.0)]
t = C.last_segment_direction(pts)
check(t == (1.0, 0.0), "last_segment_direction: %r" % (t,))
end = (150.0, 40.0)
info = C.tangent_arc(pts[-1][:2], t, end)
check(isinstance(info, dict), "tangent_arc returned %r" % (info,))
new_pts, curves = C.append_arc(pts, {}, info)
check(len(new_pts) == 4 and "2" in curves, "PI at index 2: %r" % (curves,))
els = build(new_pts, curves)
arcs = [e for e in els if isinstance(e, ArcElement)]
check(len(arcs) == 1, "one arc built, got %d" % len(arcs))
arc = arcs[0]
last = els[-1]
last_pt = arc.point_at(arc.length) if isinstance(last, ArcElement) else last.end_pt
check(dist((last_pt.x, last_pt.y), end) < 1e-6,
      "arc ends exactly on the clicked point (off by %.3g)" % dist((last_pt.x, last_pt.y), end))
check(close(arc._radius, info["radius"], 1e-6), "radius preserved %r vs %r"
      % (arc._radius, info["radius"]))
check(chain_ok(els), "elements chain without gaps")
# tangent continuity: bearing at arc start equals bearing of the previous line (90 deg)
check(close(arc.bearing_at(0.0), 90.0, 1e-6), "tangent at arc start: %r" % arc.bearing_at(0.0))
check(info["direction"] == "left", "turn direction left")

print("[2] arc after arc (compound curve) and line after arc")
t2 = info["t_out"]
end2 = (180.0, 120.0)
info2 = C.tangent_arc(end, t2, end2)
check(isinstance(info2, dict), "second tangent arc")
pts2, curves2 = C.append_arc(new_pts, curves, info2)
els2 = build(pts2, curves2)
check(len([e for e in els2 if isinstance(e, ArcElement)]) == 2, "two arcs")
check(chain_ok(els2), "chain ok for two arcs")
arc_b = [e for e in els2 if isinstance(e, ArcElement)][1]
arc_a = [e for e in els2 if isinstance(e, ArcElement)][0]
check(close(arc_b.bearing_at(0.0), arc_a.bearing_at(arc_a.length), 1e-5),
      "tangent continuity between arcs")
# line after the arc: constrained to the end tangent
t3 = info2["t_out"]
cursor = (end2[0] + t3[0] * 30 + 5, end2[1] + t3[1] * 30 - 4)
p3 = C.project_on_ray(end2, t3, cursor)
check(p3 is not None and abs(C._cross(t3, C._sub(p3, end2))) < 1e-9, "projected on ray")
check(C.project_on_ray(end2, t3, (end2[0] - t3[0] * 5, end2[1] - t3[1] * 5)) is None,
      "point behind the start is rejected")
pts3 = [tuple(p) for p in pts2] + [(p3[0], p3[1], 0.0)]
els3 = build(pts3, curves2)
check(chain_ok(els3), "chain ok with trailing line")
check(close(els3[-1].bearing_at(0.0), arc_b.bearing_at(arc_b.length), 1e-5),
      "line tangent to the arc it follows")

print("[3] degenerate / limits")
check(C.tangent_arc((0, 0), (1, 0), (50, 0)) == "straight", "collinear -> straight")
check(C.tangent_arc((0, 0), (1, 0), (-10, 5)) is None, "behind -> None")
check(C.tangent_arc((0, 0), (1, 0), (0.0, 50)) is None, "sideways (90 deg) -> None")
check(C.tangent_arc((0, 0), (1, 0), (0, 0)) is None, "zero chord -> None")

print("[4] right turn")
inf_r = C.tangent_arc((0, 0), (1, 0), (60, -30))
check(inf_r["direction"] == "right", "right turn detected")
p_r, c_r = C.append_arc([(0.0, 0.0, 0.0), (10.0, 0.0, 0.0)], {},
                        C.tangent_arc((10, 0), (1, 0), (60, -30)))
e_r = build(p_r, c_r)
check(chain_ok(e_r), "right-turn chain ok")
ar = [e for e in e_r if isinstance(e, ArcElement)][0]
check(ar._direction == "right", "builder agrees: right")

print("[5] three-point arc")
# circle centre (0,0), R=50, from angle 0 through 45 to 90 (left turn)
a = (50.0, 0.0)
m = (50 * math.cos(math.radians(45)), 50 * math.sin(math.radians(45)))
b = (0.0, 50.0)
i3 = C.three_point_arc(a, m, b)
check(i3 is not None and close(i3["radius"], 50.0, 1e-6), "radius 50: %r" % (i3 and i3["radius"],))
check(i3["direction"] == "left" and close(i3["delta"], math.pi / 2, 1e-6), "left, 90 deg")
check(dist(i3["pi"], (50.0, 50.0)) < 1e-6, "PI at (50,50): %r" % (i3["pi"],))
p5, c5 = C.append_arc([(a[0], a[1], 0.0)], {}, i3)
e5 = build(p5, c5)
check(chain_ok(e5), "3-point chain ok")
a5 = [e for e in e5 if isinstance(e, ArcElement)][0]
mid = a5.point_at(a5.length / 2)
check(dist((mid.x, mid.y), m) < 1e-6, "built arc passes through the clicked middle point")
e_pt = a5.point_at(a5.length)
check(dist((e_pt.x, e_pt.y), b) < 1e-6, "built arc ends on the third point")
check(C.three_point_arc((0, 0), (10, 0), (20, 0)) is None, "collinear 3 points -> None")
# clockwise
i3r = C.three_point_arc(b, m, a)
check(i3r is not None and i3r["direction"] == "right", "clockwise 3-point arc")
# too large an arc cannot be one PI vertex
big = C.three_point_arc((50, 0), (-50, 0.0001), (0, -50))
check(big is None, "arc > 170 deg rejected")

print("[6] fixed radius tangent arc")
fr = C.tangent_arc_fixed_radius((0, 0), (1, 0), 100.0, (80, 30))
check(isinstance(fr, dict) and close(fr["radius"], 100.0, 1e-4),
      "fixed radius kept: %r" % (fr and fr["radius"],))
check(fr["direction"] == "left", "cursor above -> left")
fr2 = C.tangent_arc_fixed_radius((0, 0), (1, 0), 100.0, (80, -30))
check(fr2["direction"] == "right", "cursor below -> right")

print("[7] radius handle: inward = larger radius")
# Take the arc from [1]; its PI, centre and delta
c_arc = C._add(info["start"], C._mul(C._normal(info["t_in"], info["direction"]), info["radius"]))
mid_pt = C.arc_midpoint(info)
r_same = C.radius_from_handle(info["pi"], c_arc, info["delta"], mid_pt)
check(close(r_same, info["radius"], 1e-6), "handle at midpoint reproduces R: %r vs %r"
      % (r_same, info["radius"]))
u = C._unit(C._sub(c_arc, info["pi"]))
inward = C._add(mid_pt, C._mul(u, 5.0))     # toward centre
outward = C._sub(mid_pt, C._mul(u, 5.0))    # toward PI / out of the arc
r_in = C.radius_from_handle(info["pi"], c_arc, info["delta"], inward)
r_out = C.radius_from_handle(info["pi"], c_arc, info["delta"], outward)
check(r_in > info["radius"], "inward enlarges radius (%.2f > %.2f)" % (r_in, info["radius"]))
check(r_out < info["radius"], "outward shrinks radius (%.2f < %.2f)" % (r_out, info["radius"]))
r_lim = C.radius_from_handle(info["pi"], c_arc, info["delta"], inward, tl_max=10.0)
check(close(r_lim * math.tan(info["delta"] / 2.0), 10.0, 1e-6), "tl_max clamps the radius")
check(C.radius_from_handle(info["pi"], c_arc, info["delta"], info["pi"]) == 0.1,
      "cursor at the PI -> minimum radius")

print("[8] arc_polyline endpoints")
poly = C.arc_polyline(info)
check(dist(poly[0], info["start"]) < 1e-9 and dist(poly[-1], info["end"]) < 1e-6,
      "polyline starts and ends on the arc ends")

if failures:
    print("FAILURES: %d" % len(failures))
    sys.stdout.flush()   # freecadcmd drops buffered output on sys.exit
    sys.exit(1)
print("ALL CHECKS PASSED")
