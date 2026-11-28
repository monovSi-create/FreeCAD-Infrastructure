# -*- coding: utf-8 -*-
# Smoke test: clothoid (transition curve) geometry.
#   - SpiralGeometry maths against independent closed-form / series results
#   - build_elements_with_curves with spiral_in / spiral_out
#   - ClothoidElement (point, tangent, projection, serialisation)
#   - the real alignment object + CoordinateManager on a curve with clothoids
#   - drag solvers used by the clothoid / radius handles
#
# Run:  freecadcmd.exe C:/FreeCAD_Mod/infrastructure/tests/smoke_spiral.py
# (script path must be pure ASCII; use forward slashes)

import json
import math
import sys

sys.path.insert(0, r"C:\FreeCAD_Mod\infrastructure")

import FreeCAD as App
from FreeCAD import Vector

from InfraAlignment import SpiralGeometry as G
from InfraAlignment.AlignmentElements import (
    build_elements_with_curves, deserialize_elements, serialize_elements,
    LineElement, ArcElement, ClothoidElement,
)

failures = []


def check(cond, msg):
    if not cond:
        failures.append(msg)
        print("FAIL: " + msg)


def close(a, b, tol=1e-6):
    return abs(a - b) <= tol


def dist(p, q):
    return math.hypot(p[0] - q[0], p[1] - q[1])


def unit(a, b):
    d = math.hypot(b[0] - a[0], b[1] - a[1])
    return ((b[0] - a[0]) / d, (b[1] - a[1]) / d)


# A left-turning corner: east, then north-east. PI at (200, 0).
PI = (200.0, 0.0)
T_IN = (1.0, 0.0)
T_OUT = (math.cos(math.radians(50)), math.sin(math.radians(50)))
R = 300.0
DELTA = math.radians(50)

print("[1] no transition == plain arc")
g0 = G.spiral_arc_spiral(PI, T_IN, T_OUT, R, 0.0, 0.0)
tl = R * math.tan(DELTA / 2)
check(close(g0["ts1"], tl, 1e-9) and close(g0["ts2"], tl, 1e-9),
      "ts == R*tan(delta/2): %r vs %r" % (g0["ts1"], tl))
check(close(g0["theta_arc"], DELTA, 1e-12), "whole deflection is arc")

print("[2] symmetric spiral matches the textbook formulas")
L = 60.0
g = G.spiral_arc_spiral(PI, T_IN, T_OUT, R, L, L)
th = L / (2 * R)
p_shift = L ** 2 / (24 * R) - L ** 4 / (2688 * R ** 3)
k_off = L / 2 - L ** 3 / (240 * R ** 2)
ts_ref = (R + p_shift) * math.tan(DELTA / 2) + k_off
check(close(g["ts1"], ts_ref, 2e-4) and close(g["ts2"], ts_ref, 2e-4),
      "Ts = (R+p)tan(D/2)+k : %.6f vs %.6f" % (g["ts1"], ts_ref))
check(close(g["ts1"], g["ts2"], 1e-9), "symmetric: equal tangent distances")
check(dist(g["st"], (PI[0] + T_OUT[0] * g["ts2"], PI[1] + T_OUT[1] * g["ts2"])) < 1e-9,
      "ST lies on the outgoing tangent")
check(abs(g["ts"][1]) < 1e-12, "TS lies on the incoming tangent")
check(close(g["theta_arc"], DELTA - 2 * th, 1e-12), "arc angle = delta - 2*theta")
# the clothoid's own end heading change is L/(2R)
sc_tan = G.heading_at(g["h0"], g["sigma"], 0.0, 1.0 / R, L, L) - g["h0"]
check(close(sc_tan, th, 1e-12), "heading change of a clothoid is L/(2R)")

print("[3] one-sided and unequal transitions still close")
for l1, l2 in ((40.0, 0.0), (0.0, 40.0), (30.0, 70.0)):
    gg = G.spiral_arc_spiral(PI, T_IN, T_OUT, R, l1, l2)
    check(dist(gg["st"], (PI[0] + T_OUT[0] * gg["ts2"], PI[1] + T_OUT[1] * gg["ts2"])) < 1e-9,
          "closes for l_in=%g l_out=%g" % (l1, l2))
    check(abs(gg["ts"][1]) < 1e-12, "TS on tangent for l_in=%g l_out=%g" % (l1, l2))
g_one = G.spiral_arc_spiral(PI, T_IN, T_OUT, R, 40.0, 0.0)
check(g_one["ts1"] > g_one["ts2"], "entry transition lengthens only the entry side")

print("[4] elements built from CurveParams")
pts = [Vector(0, 0, 0), Vector(PI[0], PI[1], 0),
       Vector(PI[0] + T_OUT[0] * 250, PI[1] + T_OUT[1] * 250, 0)]
els = build_elements_with_curves(pts, {"1": {"type": "Arc", "radius": R,
                                             "spiral_in": 50.0, "spiral_out": 50.0}})
types = [e.element_type for e in els]
check(types == ["Line", "Clothoid", "Arc", "Clothoid", "Line"], "types: %r" % types)


def start_of(e):
    return e.start_pt if hasattr(e, "start_pt") else e.point_at(0)


def end_of(e):
    return e.end_pt if isinstance(e, LineElement) else e.point_at(e.length)


gap = max((end_of(a) - start_of(b)).Length for a, b in zip(els, els[1:]))
check(gap < 1e-6, "no gaps between elements (max gap %.3g)" % gap)
bear_jump = max(abs(((a.bearing_at(a.length) - b.bearing_at(0.0) + 180) % 360) - 180)
                for a, b in zip(els, els[1:]))
check(bear_jump < 1e-6, "tangent continuous at every joint (max jump %.3g deg)" % bear_jump)
check(all(e.pi_index == 1 for e in els if e.element_type != "Line"),
      "arc and clothoids remember their PI index")
total = els[-1].station_end
check(close(els[0].station_start, 0.0) and close(els[2].station_start,
      els[1].station_end, 1e-9), "stations are contiguous")
last_pt = end_of(els[-1])
check(dist((last_pt.x, last_pt.y), (pts[2].x, pts[2].y)) < 1e-6, "ends on the last PI point")

print("[5] ClothoidElement behaviour")
cl = els[1]
check(close(cl.length, 50.0), "clothoid length")
g5 = G.spiral_arc_spiral(PI, T_IN, T_OUT, R, 50.0, 50.0)
e5 = cl.point_at(cl.length)
check(dist((e5.x, e5.y), g5["sc"]) < 1e-3, "clothoid end == SC (off by %.3g)" %
      dist((e5.x, e5.y), g5["sc"]))
chain = cl.sample(200)
chord_len = sum((chain[i + 1] - chain[i]).Length for i in range(200))
check(close(chord_len, cl.length, 2e-3), "sampled arc length %.6f vs %.6f" % (chord_len, cl.length))
mid = cl.point_at(cl.length / 2)
s, d, sign = cl.project_point(Vector(mid.x, mid.y, 0))
check(close(s, cl.length / 2, 1e-3) and d < 1e-6, "projecting a point on the curve: s=%.5f d=%.2e" % (s, d))
# a point to the right of a left-turning spiral is on the right side (+1)
t_mid = cl.tangent_at(cl.length / 2)
right = Vector(mid.x + t_mid.y * 5, mid.y - t_mid.x * 5, 0)
s2, d2, sign2 = cl.project_point(right)
check(sign2 > 0 and close(d2, 5.0, 1e-3), "right-hand point: sign=%r dist=%.4f" % (sign2, d2))
left = Vector(mid.x - t_mid.y * 5, mid.y + t_mid.x * 5, 0)
check(cl.project_point(left)[2] < 0, "left-hand point has negative sign")
check(abs(cl.bearing_at(0.0) - 90.0) < 1e-9, "starts heading east (bearing 90)")
check(cl.bearing_at(cl.length) < 90.0, "left turn: bearing decreases")
# serialisation round trip
back = deserialize_elements(serialize_elements(els))
check([e.element_type for e in back] == types, "round trip keeps types")
check(back[1].pi_index == 1 and back[2].pi_index == 1, "round trip keeps pi_index")
bp = back[1].point_at(back[1].length)
check(dist((bp.x, bp.y), (e5.x, e5.y)) < 1e-9, "round trip keeps geometry")
d_cl = cl.to_dict()
check(d_cl["radius"] == R and d_cl["radius_start"] is None and d_cl["radius_end"] == R,
      "to_dict keys: %r" % {k: d_cl[k] for k in ("radius", "radius_start", "radius_end")})

print("[6] right turn is the mirror image")
t_out_r = (T_OUT[0], -T_OUT[1])
gr = G.spiral_arc_spiral(PI, T_IN, t_out_r, R, 50.0, 30.0)
gl = G.spiral_arc_spiral(PI, T_IN, T_OUT, R, 50.0, 30.0)
check(gr["sigma"] < 0 and close(gr["ts1"], gl["ts1"], 1e-9) and close(gr["ts2"], gl["ts2"], 1e-9),
      "mirror gives the same tangent distances")
check(dist(gr["sc"], (gl["sc"][0], -gl["sc"][1])) < 1e-9, "SC mirrored")
pts_r = [Vector(0, 0, 0), Vector(PI[0], PI[1], 0),
         Vector(PI[0] + t_out_r[0] * 250, PI[1] + t_out_r[1] * 250, 0)]
els_r = build_elements_with_curves(pts_r, {"1": {"type": "Arc", "radius": R, "spiral_in": 50.0}})
check([e.element_type for e in els_r] == ["Line", "Clothoid", "Arc", "Line"], "right turn, entry only")
check(els_r[1].direction == "right" and els_r[1].bearing_at(els_r[1].length) > 90.0,
      "right turn: bearing increases")

print("[7] fitting to the room")
fit = G.fit_spirals(PI, T_IN, T_OUT, R, 400.0, 400.0, 1e9, 1e9)
check(fit["l_in"] + fit["l_out"] <= G.MAX_SPIRAL_SHARE * DELTA * 2 * R + 1e-6,
      "angle limit caps the transitions")
need = G.spiral_arc_spiral(PI, T_IN, T_OUT, R, 60.0, 60.0)["ts1"]
tight = G.fit_spirals(PI, T_IN, T_OUT, R, 60.0, 60.0, need - 5.0, need - 5.0)
check(tight["ts1"] <= need - 5.0 + 1e-6 and 0 < tight["l_in"] < 60.0,
      "transitions shrink to fit: l=%.3f ts=%.3f" % (tight["l_in"], tight["ts1"]))
plain = G.spiral_arc_spiral(PI, T_IN, T_OUT, R, 0, 0)["ts1"]
sq = G.fit_spirals(PI, T_IN, T_OUT, R, 60.0, 60.0, plain - 20.0, plain - 20.0)
check(sq["l_in"] == 0.0 and sq["radius"] < R and sq["ts1"] <= plain - 20.0 + 1e-6,
      "arc itself too big: radius reduced to %.2f" % sq["radius"])

print("[8] handle solvers: cursor on the dragged end gives back the length")
ROOM = 1e9
for side in ("in", "out"):
    for end in ("line", "arc"):
        l_true = 45.0
        a, b = (l_true, 20.0) if side == "in" else (20.0, l_true)
        gg = G.spiral_arc_spiral(PI, T_IN, T_OUT, R, a, b)
        if side == "in":
            cursor = gg["ts"] if end == "line" else gg["sc"]
        else:
            cursor = gg["st"] if end == "line" else gg["cs"]
        got = G.solve_spiral_length(PI, T_IN, T_OUT, R, a, b, side, end, cursor, ROOM, ROOM)
        check(close(got, l_true, 1e-4), "solve %s/%s: %.5f vs %.5f" % (side, end, got, l_true))
# dragging the tangent-end farther out lengthens it, clamped by the room
base = G.spiral_arc_spiral(PI, T_IN, T_OUT, R, 30.0, 0.0)
far = (base["ts"][0] - 40.0, 0.0)
l_far = G.solve_spiral_length(PI, T_IN, T_OUT, R, 30.0, 0.0, "in", "line", far, ROOM, ROOM)
check(l_far > 30.0, "dragging TS away from the PI lengthens the transition")
room = base["ts1"] + 3.0
l_cap = G.solve_spiral_length(PI, T_IN, T_OUT, R, 30.0, 0.0, "in", "line", far, room, ROOM)
check(G.spiral_arc_spiral(PI, T_IN, T_OUT, R, l_cap, 0.0)["ts1"] <= room + 1e-6,
      "length is capped by the room (ts=%.3f <= %.3f)" % (
          G.spiral_arc_spiral(PI, T_IN, T_OUT, R, l_cap, 0.0)["ts1"], room))
check(G.solve_spiral_length(PI, T_IN, T_OUT, R, 30.0, 0.0, "in", "line",
                            (PI[0] - 5.0, 0.0), ROOM, ROOM) < 30.0,
      "dragging TS toward the PI shortens it")

print("[9] radius handle with transitions")
gm = G.spiral_arc_spiral(PI, T_IN, T_OUT, R, 40.0, 40.0)
mid_pt = G.arc_mid(gm)
u = G.__dict__["_unit"]((T_OUT[0] - T_IN[0], T_OUT[1] - T_IN[1]))
r_same = G.radius_for_midpoint(PI, T_IN, T_OUT, 40.0, 40.0, mid_pt, ROOM, ROOM)
check(r_same is not None and close(r_same, R, 1e-3), "handle at the midpoint reproduces R: %r" % r_same)
inward = (mid_pt[0] + u[0] * 6, mid_pt[1] + u[1] * 6)
outward = (mid_pt[0] - u[0] * 6, mid_pt[1] - u[1] * 6)
r_in = G.radius_for_midpoint(PI, T_IN, T_OUT, 40.0, 40.0, inward, ROOM, ROOM)
r_out = G.radius_for_midpoint(PI, T_IN, T_OUT, 40.0, 40.0, outward, ROOM, ROOM)
check(r_in > R > r_out, "inward enlarges, outward shrinks (%.1f > %.1f > %.1f)" % (r_in, R, r_out))

print("[10] real alignment object + CoordinateManager")
from InfraAlignment.InfraAlignmentFeature import make_infra_alignment
from CoordinateManager.CoordinateManager import CoordinateManager

ax = make_infra_alignment("Ax", "Alignment")
ax.Points = [Vector(0, 0, 0), Vector(200, 0, 0), Vector(200 + 250 * math.cos(math.radians(50)),
                                                         250 * math.sin(math.radians(50)), 0)]
ax.CurveParams = json.dumps({"1": {"type": "Arc", "radius": 300.0,
                                   "spiral_in": 50.0, "spiral_out": 50.0}})
ax.Document.recompute()
jt = [e["type"] for e in json.loads(ax.Elements)]
check(jt == ["Line", "Clothoid", "Arc", "Clothoid", "Line"], "Elements JSON types: %r" % jt)
cm = CoordinateManager(ax)
tot = cm.total_length()
check(close(tot, float(ax.TotalLength), 1e-6), "TotalLength matches the element table")
worst = 0.0
for s_test in [0.0, 100.0, 160.0, 175.0, 190.0, 215.0, 240.0, 330.0, tot - 1.0]:
    p = cm.point_on_axis(s_test)
    s_back, n_back, _ = cm.world_to_station(p)
    worst = max(worst, abs(s_back - s_test), abs(n_back))
check(worst < 5e-3, "world_to_station round trip across clothoids (worst %.3g)" % worst)
# offset points keep the right sign on the clothoid
s_c = 0.5 * (json.loads(ax.Elements)[1]["station_start"] + json.loads(ax.Elements)[1]["station_start"]
             + json.loads(ax.Elements)[1]["length"])
p_off = cm.station_to_world(s_c, 3.0)
s_o, n_o, _ = cm.world_to_station(p_off)
check(close(s_o, s_c, 5e-3) and close(n_o, 3.0, 5e-3), "offset +3 m on a clothoid: s=%.4f n=%.4f" % (s_o, n_o))
check(ax.Shape.Length > 0 and not ax.Shape.isNull(), "3D wire built")
wire_len = ax.Shape.Length
check(abs(wire_len - tot) < 0.05, "wire length %.4f vs TotalLength %.4f" % (wire_len, tot))

print("[11] CurveParams keys other than radius survive a recompute")
check(json.loads(ax.CurveParams)["1"]["spiral_in"] == 50.0, "spiral_in kept")

print("[12] transitions reach over collinear vertices (back and forward)")
# Straight 0 -> 300 has two extra collinear vertices; the outgoing straight
# has one (A) before the far end (B). A 60 m + 60 m transition needs ~170 m
# on each side, i.e. beyond P2 and beyond A.
cos50, sin50 = math.cos(math.radians(50)), math.sin(math.radians(50))
pts12 = [Vector(0, 0, 0), Vector(100, 0, 0), Vector(200, 0, 0), Vector(300, 0, 0),
         Vector(300 + 60 * cos50, 60 * sin50, 0), Vector(300 + 260 * cos50, 260 * sin50, 0)]
cur12 = {"3": {"type": "Arc", "radius": 300.0, "spiral_in": 60.0, "spiral_out": 60.0}}
els12 = build_elements_with_curves(pts12, cur12)
t12 = [e.element_type for e in els12]
check(t12 == ["Line", "Clothoid", "Arc", "Clothoid", "Line"], "types over collinear vertices: %r" % t12)
check(abs(els12[0].start_pt.x) < 1e-9 and abs(els12[0].start_pt.y) < 1e-9,
      "first line starts at the very first point (the collinear run was merged)")
check(close(els12[1].length, 60.0, 1e-6) and close(els12[3].length, 60.0, 1e-6),
      "the full 60 m transitions fit: %r" % [round(e.length, 3) for e in els12 if e.element_type == "Clothoid"])
gap12 = max((end_of(a) - start_of(b)).Length for a, b in zip(els12, els12[1:]))
check(gap12 < 1e-6, "no gaps (%.3g)" % gap12)
last12 = end_of(els12[-1])
check(dist((last12.x, last12.y), (pts12[-1].x, pts12[-1].y)) < 1e-6, "ends on the last point B")
check(all(e.length > 1e-9 for e in els12), "no zero or negative length elements")
# the passed vertex A must not add a stray segment
check(len([e for e in els12 if isinstance(e, LineElement)]) == 2, "exactly two lines (before and after)")
# same result as the one-vertex straight (extra collinear vertices change nothing)
pts12b = [Vector(0, 0, 0), Vector(300, 0, 0), Vector(300 + 260 * cos50, 260 * sin50, 0)]
els12b = build_elements_with_curves(pts12b, {"1": {"type": "Arc", "radius": 300.0,
                                                   "spiral_in": 60.0, "spiral_out": 60.0}})
check(close(els12[-1].station_end, els12b[-1].station_end, 1e-6),
      "total length equals the plain 3-point alignment (%.6f vs %.6f)" % (
          els12[-1].station_end, els12b[-1].station_end))
# a vertex that carries its own curve is NOT crossed
cur_block = {"3": {"type": "Arc", "radius": 300.0, "spiral_in": 60.0},
             "2": {"type": "Arc", "radius": 500.0}}
pts_blk = [Vector(0, 0, 0), Vector(100, 0, 0), Vector(200, 20, 0), Vector(300, 0, 0),
           Vector(300 + 260 * cos50, 260 * sin50, 0)]
els_blk = build_elements_with_curves(pts_blk, cur_block)
check(all(e.length > 1e-9 for e in els_blk), "a curved neighbour limits the room without breaking the chain")

if failures:
    print("FAILURES: %d" % len(failures))
    sys.stdout.flush()
    sys.exit(1)
print("ALL CHECKS PASSED")
