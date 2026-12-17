# -*- coding: utf-8 -*-
# Smoke test: pure geology core (GeoData, Interp, Horizons, SolidMesh, SectionGeo).
# No FreeCAD needed:  python tests/smoke_geology_core.py
# Run: freecadcmd.exe C:/FreeCAD_Mod/infrastructure/tests/smoke_geology_core.py

import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else os.getcwd()
sys.path.insert(0, os.path.dirname(HERE))

from InfraGeology import GeoData as GD
from InfraGeology import Interp, Horizons, SolidMesh as SM, SectionGeo as SG

failures = []


def check(cond, msg):
    if not cond:
        failures.append(msg)
        print("FAIL: " + msg)


def approx(a, b, tol=1e-6):
    return abs(a - b) <= tol


def make_model():
    d = GD.new_data()
    for n in ("Fill", "Sand", "Clay", "Rock"):
        GD.add_layer(d, n)
    # flat ground at 100; Sand is a lens: absent in BH1 / BH4, thick in the middle
    GD.add_borehole(d, "BH1", 0, 0, 100, gwl=2.0,
                    intervals=[("Fill", 0, 2), ("Clay", 2, 8), ("Rock", 8, 12)])
    GD.add_borehole(d, "BH2", 100, 0, 100, gwl=3.0,
                    intervals=[("Fill", 0, 2), ("Sand", 2, 6), ("Clay", 6, 11), ("Rock", 11, 15)])
    GD.add_borehole(d, "BH3", 0, 100, 100,
                    intervals=[("Fill", 0, 3), ("Sand", 3, 7), ("Clay", 7, 12), ("Rock", 12, 16)])
    GD.add_borehole(d, "BH4", 100, 100, 100, gwl=2.5,
                    intervals=[("Fill", 0, 2), ("Clay", 2, 9), ("Rock", 9, 13)])
    return d


print("[1] data model")
d = make_model()
check(GD.validate(d) == [], "valid model: %s" % GD.validate(d))
bh1 = GD.find_borehole(d, "BH1")
known, probs = GD.borehole_contacts(d, bh1)
# Fill 0-2, Sand skipped, Clay 2-8, Rock 8-12 (the end of the hole is no contact)
check(approx(known[0], 100) and approx(known[1], 98) and approx(known[2], 98)
      and approx(known[3], 92), "contacts with a skipped layer: %s" % known)
check(4 not in known, "bottom of the last interval is not a contact")
bad = GD.clone(d)
GD.find_borehole(bad, "BH1")["intervals"][1]["from"] = 3.0
check(any("gap" in p for p in GD.validate(bad)), "a gap in a log is reported")
js = GD.to_json(d)
check(GD.from_json(js)["boreholes"][1]["name"] == "BH2", "json round trip")
check(GD.from_json("garbage")["layers"] == [], "broken json gives an empty model")

csv = ("borehole;x;y;z;layer;from;to;gwl\n"
       "A1;0;0;50,5;Silt;0;3;1,5\nA1;;;;Gravel;3;9;\nA2;10;0;50;Silt;0;4;\n")
d2 = GD.new_data()
n, pr = GD.import_csv(csv, d2)
check(n == 2 and pr == [], "csv import: %s %s" % (n, pr))
a1 = GD.find_borehole(d2, "A1")
check(approx(a1["z"], 50.5) and approx(a1["gwl"], 1.5) and len(a1["intervals"]) == 2,
      "csv collar, decimal comma, intervals")
check(GD.layer_names(d2) == ["Silt", "Gravel"], "layers are made from the table")
back = GD.import_csv(GD.export_csv(d2), GD.new_data())
check(back[0] == 2, "csv export reads back")

d3 = make_model()
GD.rename_layer(d3, "Clay", "Clay soft")
check(GD.find_borehole(d3, "BH1")["intervals"][1]["layer"] == "Clay soft", "rename follows intervals")
GD.add_control_point(d3, 3, 50, 50, 90)
GD.add_layer(d3, "New", position=1)
check(d3["control"].get("4") and not d3["control"].get("3"), "control points shift with an inserted layer")
GD.remove_layer(d3, "New")
check(d3["control"].get("3"), "and back when it is removed")

print("[2] interpolation")
pts = [(0, 0, 10), (10, 0, 20), (0, 10, 30), (10, 10, 40), (5, 5, 25)]
for method in ("tps", "linear", "idw"):
    it = Interp.Interpolator(pts, method)
    err = max(abs(it.value(p[0], p[1]) - p[2]) for p in pts)
    check(err < 1e-6, "%s is exact at the points (err %.2e)" % (method, err))
plane = [(0, 0, 0), (10, 0, 10), (0, 10, 20), (10, 10, 30)]       # z = x + 2y
it = Interp.Interpolator(plane, "tps")
check(approx(it.value(5, 5), 15, 1e-6) and approx(it.value(20, 20), 60, 1e-4), "tps reproduces a plane")
check(approx(Interp.Interpolator([(1, 1, 7)]).value(50, -3), 7), "one point = constant")
it = Interp.Interpolator([(0, 0, 0), (10, 0, 10), (20, 0, 10)])
check(approx(it.value(5, 99), 5) and approx(it.value(30, 0), 10), "points on a line: linear along it, flat beyond")
lo = Interp.Interpolator(pts, "idw")
check(10 <= lo.value(4, 3) <= 40, "idw stays inside the data range")
# numpy and the pure fallback agree
if Interp._np is not None:
    saved = Interp._np
    a = Interp.Interpolator(pts, "tps")
    va = a.values([2, 7, 12], [3, 8, -4])
    Interp._np = None
    try:
        b = Interp.Interpolator(pts, "tps")
        vb = b.values([2, 7, 12], [3, 8, -4])
    finally:
        Interp._np = saved
    check(max(abs(x - y) for x, y in zip(va, vb)) < 1e-6, "numpy and pure python give the same surface")

print("[3] horizon stack")
d = make_model()
S = Horizons.Surfaces(d)
st = S.stack(0, 0)
check(approx(st[0], 100) and approx(st[1], 98) and approx(st[2], 98) and approx(st[3], 92),
      "stack at BH1 (Sand absent): %s" % [round(v, 3) for v in st])
st = S.stack(100, 0)
check(approx(st[2] - st[3], 5.0) and approx(st[1] - st[2], 4.0), "stack at BH2: Sand 4, Clay 5")
bad = 0
for x in range(-20, 121, 10):
    for y in range(-20, 121, 10):
        z = S.stack(x, y)
        for k in range(len(z) - 1):
            if z[k] < z[k + 1] - 1e-12:
                bad += 1
check(bad == 0, "horizons never cross (%d violations)" % bad)
check(S.base < 100 - 16, "automatic base is below every borehole")
check(S.layer_at(0, 0, 97.0) == 2, "layer_at: Clay under BH1 (Sand is absent)")
check(S.layer_at(100, 0, 97.0) == 1, "layer_at: Sand under BH2")
check(S.gwl(0, 0) is not None and approx(S.gwl(0, 0), 98.0), "water level at BH1")

print("[4] solid meshes")
dom = (-10, 110, -10, 110)
xs, ys = SM.make_grid(dom, 10)
heights, gwl = S.grid(xs, ys)
check(len(heights) == 5 and len(heights[0]) == len(ys) and len(heights[0][0]) == len(xs), "grid shape")
vol_sum = 0.0
for k in range(4):
    m = SM.layer_mesh(xs, ys, heights[k], heights[k + 1])
    check(m is not None, "layer %d has a mesh" % k)
    if m is None:
        continue
    m = SM.drop_degenerate(m)
    check(SM.is_closed(m), "layer %d mesh is watertight (also with pinch-outs)" % k)
    v = SM.mesh_volume(m)
    check(v > 0, "layer %d outward faces, volume %.1f" % (k, v))
    vol_sum += v
total = 120 * 120 * (heights[0][0][0] - S.base)
# the ground is flat at 100, so the layers fill the whole box
check(abs(vol_sum - total) / total < 1e-9, "layers fill the box exactly: %.3f vs %.3f" % (vol_sum, total))
# a layer with no volume gives no mesh
flat = [[5.0] * len(xs) for _ in ys]
check(SM.layer_mesh(xs, ys, flat, flat) is None, "empty layer = None")
# the Sand lens pinches out: some nodes have no thickness
sand = SM.layer_mesh(xs, ys, heights[1], heights[2])
pinched = sum(1 for j in range(len(ys)) for i in range(len(xs))
              if heights[1][j][i] - heights[2][j][i] <= 0)
check(pinched > 0 and sand is not None, "the lens has pinched nodes (%d)" % pinched)
sm = SM.surface_mesh(xs, ys, heights[0])
check(sm is not None and abs(sum(1 for _ in sm[1]) - 2 * 12 * 12) == 0, "horizon surface triangles")

print("[5] sections")
path = SG.path_between(d, ["BH1", "BH2"])
check(approx(SG.path_length(path), 100.0), "path length")
check(SG.project(path, 50, 10)[0] > 49.9 and approx(abs(SG.project(path, 50, 10)[2]), 10.0), "projection")
check(SG.project(path, 50, 10)[1] < 0 < SG.project(path, 50, -10)[1] or
      SG.project(path, 50, 10)[1] > 0 > SG.project(path, 50, -10)[1], "offset has a sign")
prof = SG.profile(S, path, 5.0)
check(approx(prof["s"][0], 0) and approx(prof["s"][-1], 100), "profile covers the path")
polys = SG.layer_polygons(prof, 1)          # Sand: from somewhere to BH2
check(len(polys) == 1 and polys[0][0][0] > 0, "Sand is one lens that starts after BH1: %s" % [p[0] for p in polys])
bhs = SG.project_boreholes(d, path, 5.0)
check([b["name"] for b in bhs] == ["BH1", "BH2"], "boreholes on the section")
check(len(SG.project_boreholes(d, path, 150.0)) == 4, "all boreholes with a big tolerance")

print("[6] editing from a section")
path = SG.path_between(d, ["BH3", "BH4"])               # Sand is thick at BH3, absent at BH4
before = Horizons.Surfaces(d).thickness(1, 50, 100)
pt = SG.lens(d, S, 1, path, 50.0, 4.0)
check(pt is not None, "lens point added")
S2 = Horizons.Surfaces(d)
check(approx(S2.thickness(1, 50, 100), 4.0, 1e-6), "lens is 4 m thick where it was made (was %.2f)" % before)
check(approx(S2.thickness(1, 100, 100), 0.0, 1e-6), "and still absent at BH4")
SG.move_point(d, 2, pt["id"], path, 50.0, 80.0)
check(SG.move_point(d, 2, pt["id"], path, 50.0, 93.0), "point moved")
check(GD.find_control_point(d, 2, pt["id"])["z"] == 93.0, "elevation written")
check(SG.add_point(d, 2, path, 0.0, 90.0) is None, "a point on a borehole is refused")
SG.add_point(d, 2, path, 25.0, 95.0)
check(len(SG.control_on_path(d, 2, path, 1.0)) == 2, "manual points on the path")
a = SG.control_on_path(d, 2, path, 1.0)[0]
GD.remove_control_point(d, 2, a["id"])
check(len(SG.control_on_path(d, 2, path, 1.0)) == 1, "point removed")
S3 = Horizons.Surfaces(d)
check(all(S3.stack(x, 100)[1] >= S3.stack(x, 100)[2] for x in range(0, 101, 10)), "stack stays ordered after edits")
# an edit near a borehole must not change the borehole
check(approx(S3.stack(100, 100)[2], Horizons.Surfaces(make_model()).stack(100, 100)[2], 1e-6), "borehole data are not moved by edits")

print("[7] section paths")
d = make_model()
check(len(SG.all_pairs(d)) == 6, "all pairs of 4 holes")
check(len(SG.neighbour_pairs(d, k=2)) >= 4, "neighbour pairs")
gp = SG.grid_paths((0, 100, 0, 50), 25, "x")
check(len(gp) == 3 and gp[0] == [(0, 0), (100, 0)], "grid paths along X")
ln = SG.line_through((50, 50), 45, (0, 100, 0, 100))
check(approx(ln[0][0], 0) and approx(ln[1][0], 100), "diagonal line cut to the area")

print("[8] a soil that occurs twice in a log")
d = GD.new_data()
GD.add_borehole(d, "R1", 0, 0, 50, intervals=[("Sand", 0, 3), ("Clay", 3, 6), ("Sand", 6, 9), ("Rock", 9, 12)])
check(GD.layer_names(d) == ["Sand", "Clay", "Sand (2)", "Rock"], "repeat is made below the clay: %s" % GD.layer_names(d))
check(GD.strata_of_soil(d, "Sand") == ["Sand", "Sand (2)"], "both strata are Sand")
check(d["layers"][2]["color"] == d["layers"][0]["color"] and d["layers"][2]["soil"] == "Sand",
      "repeat copies colour and soil")
check(GD.validate(d) == [], "log with a repeat is valid: %s" % GD.validate(d))
known, _ = GD.borehole_contacts(d, GD.find_borehole(d, "R1"))
check(approx(known[1], 47) and approx(known[2], 44) and approx(known[3], 41),
      "tops of Clay / Sand (2) / Rock at 3 / 6 / 9 m: %s" % known)
# a second hole without the clay: the sand is ONE stratum there, clay is absent
GD.add_borehole(d, "R2", 50, 0, 50, intervals=[("Sand", 0, 5), ("Rock", 5, 10)])
check(GD.validate(d) == [], "second log is valid")
check(GD.layer_names(d) == ["Sand", "Clay", "Sand (2)", "Rock"], "no new strata for the second log")
GD.add_borehole(d, "R3", 80, 0, 50, intervals=[("Clay", 0, 2), ("Sand", 2, 5), ("Clay", 5, 7)])
check(GD.layer_names(d).count("Clay (2)") == 1, "clay - sand - clay makes Clay (2): %s" % GD.layer_names(d))
dd = GD.new_data()
GD.import_csv("borehole;x;y;z;layer;from;to\nC1;0;0;10;Silt;0;2\nC1;;;;Gravel;2;4\nC1;;;;Silt;4;6\n", dd)
check(GD.layer_names(dd) == ["Silt", "Gravel", "Silt (2)"], "csv with a repeated soil: %s" % GD.layer_names(dd))
d4 = GD.clone(d)
GD.add_repeat(d4, "Rock")
check(GD.soil_names(d4) == ["Sand", "Clay", "Rock"], "soil_names ignores repeats")
Sx = Horizons.Surfaces(d)
st = Sx.stack(0, 0)
check(approx(st[1] - st[2], 3.0) and approx(st[2] - st[3], 3.0), "stack with repeated strata: %s" % st)

sys.stdout.flush()
if failures:
    print("%d CHECKS FAILED" % len(failures))
    sys.exit(1)
print("ALL CHECKS PASSED")
