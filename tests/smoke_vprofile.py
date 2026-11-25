# -*- coding: utf-8 -*-
# Smoke test: profile geometry as a planar chain (InfraProfile/ProfileGeometry.py)
# Run: freecadcmd.exe C:/FreeCAD_Mod/infrastructure/tests/smoke_vprofile.py

import math
import sys

sys.path.insert(0, r"C:\FreeCAD_Mod\infrastructure")

from FreeCAD import Vector
from InfraAlignment.AlignmentElements import (
    serialize_elements, deserialize_elements, LineElement, ArcElement, ClothoidElement)
from InfraProfile import ProfileGeometry as G

failures = []


def check(cond, msg):
    if not cond:
        failures.append(msg)
        print("FAIL: " + msg)


def close(a, b, tol=1e-6):
    return abs(a - b) <= tol


def continuous(chain, tol=1e-6):
    return all((a.point_at(a.length) - b.point_at(0)).Length < tol
               for a, b in zip(chain[:-1], chain[1:]))


print("[1] function profile, straight grades")
pvi = [(0, 10.0), (100, 12.0), (250, 9.0), (400, 9.0)]
ch = G.build_profile_chain(pvi)
check(len(ch) == 3 and all(isinstance(e, LineElement) for e in ch), "three grades")
check(close(G.z_at(ch, 50.0), 11.0) and close(G.z_at(ch, 175.0), 10.5) and close(G.z_at(ch, 300.0), 9.0), "z_at on grades")
check(close(G.grade_at(ch, 50.0), 0.02, 1e-6) and close(G.grade_at(ch, 175.0), -0.02, 1e-6), "grade_at")
check(close(G.z_at(ch, -20.0), 10.0) and close(G.z_at(ch, 999.0), 9.0), "clamped outside")
check(not G.check_function(ch), "a function profile is fine")
# unsorted input is sorted
ch2 = G.build_profile_chain([(400, 9.0), (0, 10.0), (250, 9.0), (100, 12.0)])
check(close(G.z_at(ch2, 100.0), 12.0), "sorted by station")

print("[2] vertical jump")
jp = [(0, 10.0), (100, 12.0), (100, 15.0), (200, 16.0)]
ch = G.build_profile_chain(jp)
check(len(ch) == 3 and continuous(ch), "grade, jump, grade; continuous")
j = G.jumps(ch)
check(len(j) == 1 and close(j[0][0], 100.0) and close(j[0][1], 12.0) and close(j[0][2], 15.0), "jump found %s" % j)
check(close(G.z_at(ch, 100.0, "below"), 12.0) and close(G.z_at(ch, 100.0, "above"), 15.0), "both levels at the jump")
check(close(G.z_at(ch, 100.0, "first"), 12.0) and close(G.z_at(ch, 100.0, "last"), 15.0), "first / last level")
check(close(G.z_at(ch, 50.0), 11.0) and close(G.z_at(ch, 150.0), 15.5), "levels away from the jump")
check(not G.check_function(ch), "a jump is still a function profile")

print("[3] parabola")
pv = [(0, 100.0), (200, 104.0), (400, 100.0)]            # crest, g1=+2%, g2=-2%
ch = G.build_profile_chain(pv, {"1": {"type": "Parabola", "length": 100.0}})
par = [e for e in ch if isinstance(e, G.ParabolaElement)]
check(len(ch) == 3 and len(par) == 1 and continuous(ch, 1e-6), "line, parabola, line; continuous")
p = par[0]
check(close(p.s0, 150.0) and close(p.span, 100.0), "VPC/VPT at PVI -+ L/2")
check(close(G.z_at(ch, 200.0), 104.0 - 0.02 * 100 / 4.0 * 1.0 * 1.0 * 1.0 * 0 - (0.04 * 100) / 8.0, 1e-6), "mid-curve elevation = PVI - (g2-g1)L/8: %s" % G.z_at(ch, 200.0))
check(close(G.grade_at(ch, 200.0), 0.0, 1e-3), "grade passes through 0 at the crest")
check(close(G.grade_at(ch, 100.0), 0.02, 1e-3) and close(G.grade_at(ch, 300.0), -0.02, 1e-3), "grades on the tangents")
d = p.to_dict()
q = deserialize_elements(serialize_elements(ch))
check(any(isinstance(e, G.ParabolaElement) for e in q), "parabola survives (de)serialization")
check(close(G.z_at(q, 200.0), G.z_at(ch, 200.0)), "same z after round trip")
# length is clamped to the neighbours
ch = G.build_profile_chain(pv, {"1": {"type": "Parabola", "length": 5000.0}})
p = [e for e in ch if isinstance(e, G.ParabolaElement)][0]
check(p.span <= 400.0 + 1e-9, "span clamped (%s)" % p.span)

print("[4] arc and transition curves reuse the plan builder")
ch = G.build_profile_chain(pv, {"1": {"type": "Arc", "radius": 3000.0}})
check(any(isinstance(e, ArcElement) for e in ch) and continuous(ch, 1e-6), "arc inserted")
zc = G.z_at(ch, 200.0)
check(abs(zc - 104.0) < 1.0 and zc < 104.0, "crest arc lies below the PVI (%.4f)" % zc)
ch = G.build_profile_chain(pv, {"1": {"type": "Arc", "radius": 3000.0, "spiral_in": 30.0, "spiral_out": 30.0}})
check(any(isinstance(e, ClothoidElement) for e in ch) and continuous(ch, 1e-5), "transition curves inserted")
check(not G.check_function(ch), "still a function of s")
# z_at inverts arcs / clothoids
for s in (190.0, 200.0, 210.0, 230.0):
    z = G.z_at(ch, s)
    nearest = min(G.sample_path(ch, 0.25), key=lambda p: abs(p[0] - s))
    check(abs(z - nearest[1]) < 0.01, "z_at(%.0f) matches the sampled curve" % s)

print("[5] polyline profile may loop")
loop = [(0, 0.0), (100, 0.0), (100, 50.0), (50, 50.0), (50, -20.0), (200, -20.0)]
ch = G.build_profile_chain(loop, kind=G.KIND_POLYLINE)
check(len(ch) == 5 and continuous(ch), "polyline keeps the user's order")
check(G.check_function(ch), "the loop is reported as not a function")
chf = G.build_profile_chain(loop, kind=G.KIND_FUNCTION)
check(not G.check_function(chf), "the same points as a Function profile are sorted into one")

print("[6] curve next to a jump is ignored")
ch = G.build_profile_chain([(0, 0.0), (100, 5.0), (100, 9.0), (200, 10.0)], {"1": {"type": "Parabola", "length": 50.0}})
check(not any(isinstance(e, G.ParabolaElement) for e in ch), "no parabola at a jump")

print("[7] editing operations keep curves on their PVI")
from InfraProfile import ProfileEdit as E
pts = [(0, 10.0), (100, 12.0), (200, 11.0), (300, 13.0)]
cur = {"1": {"type": "Parabola", "length": 40.0}, "2": {"type": "Arc", "radius": 500.0}}
p2, c2, i = E.insert_pvi(pts, cur, G.KIND_FUNCTION, 50.0, 11.0)
check(i == 1 and c2["2"]["type"] == "Parabola" and c2["3"]["type"] == "Arc" and "1" not in c2, "insert before shifts curve keys up")
p3, c3, i = E.insert_pvi(pts, cur, G.KIND_FUNCTION, 100.0, 15.0)
check(i == 2 and p3[1] == (100.0, 12.0) and p3[2] == (100.0, 15.0), "same station inserts after = jump")
p4, c4 = E.delete_pvi(pts, cur, 1)
check(len(p4) == 3 and "1" in c4 and c4["1"]["type"] == "Arc" and len(c4) == 1, "delete drops its curve and shifts the rest")
p5, c5, i = E.insert_pvi(pts, cur, G.KIND_POLYLINE, 5.0, 5.0, after=0)
check(i == 1 and p5[1] == (5.0, 5.0), "polyline inserts after the selected PVI")
check(E.move_bounds(pts, 1, G.KIND_FUNCTION, 0, 300) == (0, 200), "function drag stays between neighbours")
check(E.move_bounds(pts, 1, G.KIND_POLYLINE, 0, 300) == (0, 300), "polyline drag is free")
c6 = E.set_curve({}, 2, E.CURVE_TRANSITION, radius=800.0, spiral=30.0)
check(c6["2"]["spiral_in"] == 30.0 and E.curve_kind(c6, 2) == E.CURVE_TRANSITION, "transition = arc with spirals")
check(E.curve_kind(E.set_curve({}, 1, E.CURVE_PARABOLA, length=50.0), 1) == E.CURVE_PARABOLA, "parabola kind")
check(E.curve_kind(E.remove_curve(c6, 2), 2) is None, "remove curve")
sg = E.suggest_curve(pts, 1, E.CURVE_PARABOLA)
check(sg and sg["length"] > 0, "suggested parabola")
chain = G.build_profile_chain(pts, E.set_curve({}, 1, E.CURVE_ARC, **E.suggest_curve(pts, 1, E.CURVE_ARC)))
check(any(isinstance(e, ArcElement) for e in chain), "suggested arc builds")
chain = G.build_profile_chain(pts, E.set_curve({}, 2, E.CURVE_TRANSITION, **E.suggest_curve(pts, 2, E.CURVE_TRANSITION)))
check(any(isinstance(e, ClothoidElement) for e in chain), "suggested transition builds")
check(E.suggest_curve(pts, 0, E.CURVE_ARC) is None, "no curve at the ends")

print("")
if failures:
    print("%d FAILURE(S)" % len(failures))
    sys.stdout.flush()
    sys.exit(1)
print("ALL CHECKS PASSED")
