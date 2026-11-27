# -*- coding: utf-8 -*-
# smoke_extrude.py - solids made from drawn figures: contour helpers (pure),
# ProfileSolid with gaps, a profile-view figure pulled ACROSS the alignment,
# a loft between the figures of several sections, save + reopen.
import json
import math
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import FreeCAD as App
from FreeCAD import Vector

fails = []


def check(cond, msg):
    if not cond:
        fails.append(msg)
        print("FAIL: " + msg)


def near(a, b, tol):
    return abs(a - b) <= tol


from InfraSolids import Contours as C

print("[1] contours (pure)")
sq = [(0, 0), (4, 0), (4, 2), (0, 2)]
check(near(C.area(sq), 8.0, 1e-9) and near(C.area(list(reversed(sq))), -8.0, 1e-9), "signed area")
check(near(C.perimeter(sq), 12.0, 1e-9), "perimeter")
d = C.densify(sq, 1.0, True)
check(len(d) == 12 and (2.0, 0.0) in d, "densify to edges of at most 1: %d points" % len(d))
d2 = C.densify([(0, 0), (10, 0), (10, 5), (0, 5)], 2.0, True, axis=0)
check(len(d2) == 5 + 1 + 5 + 1 and (10.0, 5.0) in d2, "densify along s only (axis=0): %d" % len(d2))
r = C.resample_closed(sq, 12)
check(len(r) == 12 and near(C.perimeter(r), 12.0, 1e-6) and r[0] == (0, 0), "resample keeps the shape")
check(C.resample_closed(sq, 4) == [tuple(p) for p in sq], "same count: unchanged")
a = [(0, 0), (2, 0), (2, 2), (0, 2)]
b = [(5, 5), (5, 3), (3, 3), (3, 5)]          # other orientation and start
m = C.match_contours([a, b])
check(C.area(m[0]) > 0 and C.area(m[1]) > 0, "orientations are matched")
check(m[1][0] in [(3, 3), (3.0, 3.0)] or math.hypot(m[1][0][0] - 2, m[1][0][1] - 0) < 4.5, "the start is the nearest corner: %s" % (m[1][0],))
m2 = C.match_contours([a, [(0, 0), (1, 0), (2, 0), (2, 2), (0, 2)]])
check(len(m2[0]) == 5 and len(m2[1]) == 5, "different point counts are resampled to the most")
check(C.lerp_contours([(0, 0)], [(10, 20)], 0.25) == [(2.5, 5.0)], "lerp")
check(C.normalize_gaps([[5, 3], [1, 2], [2, 4]]) == [[1, 5]], "gaps are sorted and merged: %s" % C.normalize_gaps([[5, 3], [1, 2], [2, 4]]))
check(C.segments_without_gaps(0, 100, [[10, 20], [50, 60]]) == [(0, 10), (20, 50), (60, 100)], "segments between gaps")
check(C.segments_without_gaps(0, 100, [[-5, 20]]) == [(20, 100)] and C.segments_without_gaps(0, 100, [[90, 200]]) == [(0, 90)], "gaps at the ends")
check(C.segments_without_gaps(0, 100, [[0, 100]]) == [], "everything is a gap")
st = C.stations_between(0, 100, 30, extra=[10, 150])
check(st[0] == 0 and st[-1] == 100 and 10 in st and max(b - a for a, b in zip(st, st[1:])) <= 30 + 1e-9, "stations: %s" % st)

tr, vt = C.decompose([(0, 0), (10, 0), (10, 4), (0, 4)])
check(len(tr) == 1 and tr[0] == (0.0, 10.0, 0.0, 0.0, 4.0, 4.0) and len(vt) == 2, "decompose a rectangle: %s %s" % (tr, vt))
tr, vt = C.decompose([(0, 0), (10, 0), (0, 4)])
area_t = sum((t[1] - t[0]) * ((t[4] - t[2]) + (t[5] - t[3])) / 2.0 for t in tr)
check(abs(area_t - 20.0) < 1e-9 and len(vt) == 1, "a right triangle: area %.3f" % area_t)
tr, vt = C.decompose([(0, 0), (6, 0), (6, 4), (4, 4), (4, 2), (2, 2), (2, 4), (0, 4)])      # a U shape
area_u = sum((t[1] - t[0]) * ((t[4] - t[2]) + (t[5] - t[3])) / 2.0 for t in tr)
check(abs(area_u - (24 - 4)) < 1e-9, "a U shape: area %.3f" % area_u)

print("[2] ProfileSolid with gaps")
from InfraAlignment.InfraAlignmentFeature import make_infra_alignment
from InfraProfile.ProfileFeature import make_profile
from InfraSolids.SolidFeatures import make_profile_solid

doc = App.newDocument("ex")
al = make_infra_alignment("A", "Alignment")
al.Points = [Vector(0, 0, 0), Vector(300, 0, 0)]
al.StartStation = 1000.0
doc.recompute()
pr = make_profile(al, "P")
pr.PVIPoints = [Vector(0, 0, 0), Vector(300, 0, 0)]
doc.recompute()
rect = [(-2, 0), (2, 0), (2, 2), (-2, 2)]
sol = make_profile_solid(pr, rect, step=10.0)
doc.recompute()
v0 = abs(sol.Shape.Volume)
check(near(v0, 8.0 * 300, 1.0), "no gaps: %.1f" % v0)
sol.Gaps = json.dumps([[1100, 1150]])
doc.recompute()
v1 = abs(sol.Shape.Volume)
check(near(v1, 8.0 * 250, 1.0) and len(sol.Shape.Solids) == 2, "a gap of 50 m: volume %.1f, %d solids" % (v1, len(sol.Shape.Solids)))
sol.Gaps = json.dumps([[1100, 1150], [1200, 1220], [1000, 1010]])
doc.recompute()
check(near(abs(sol.Shape.Volume), 8.0 * (300 - 50 - 20 - 10), 1.0) and len(sol.Shape.Solids) == 3, "three gaps incl. one at the start: %.1f, %d solids" % (abs(sol.Shape.Volume), len(sol.Shape.Solids)))
sol.Gaps = json.dumps([[0, 5000]])
doc.recompute()
check(sol.Shape.isNull() or len(sol.Shape.Solids) == 0, "everything a gap: no solid")
sol.Gaps = "[]"
sol.LimitRange = True
sol.FromStation, sol.ToStation = 1050.0, 1250.0
sol.Gaps = json.dumps([[1100, 1120]])
doc.recompute()
check(near(abs(sol.Shape.Volume), 8.0 * (200 - 20), 1.0), "range + gap: %.1f" % abs(sol.Shape.Volume))
sol.LimitRange = False
sol.Gaps = "[]"
doc.recompute()

print("[3] a profile-view figure pulled across the alignment")
from InfraSolids.CrossSolids import make_across_solid, make_loft_solid, AcrossSolidFeature
outline = [(50, 1), (70, 1), (70, 4), (50, 4)]
ac = make_across_solid(al, outline, -3.0, 5.0, "Across", step=2.0)
doc.recompute()
va = abs(ac.Shape.Volume)
check(near(va, 20 * 3 * 8, 1e-3), "volume = area x width: %.3f" % va)
bb = ac.Shape.BoundBox
check(near(bb.XMin, 50, 1e-6) and near(bb.XMax, 70, 1e-6) and near(bb.ZMin, 1, 1e-6) and near(bb.ZMax, 4, 1e-6), "at s 50..70, z 1..4")
check(near(bb.YMin, -5.0, 1e-6) and near(bb.YMax, 3.0, 1e-6), "offsets: + right = -y when the axis runs east (y %.2f .. %.2f)" % (bb.YMin, bb.YMax))
tri = make_across_solid(al, [(50, 1), (70, 1), (50, 5)], -2.0, 2.0, "Tri", step=2.0)
doc.recompute()
check(near(abs(tri.Shape.Volume), 0.5 * 20 * 4 * 4, 1e-3) and tri.Shape.isValid(), "a triangle outline: %.3f" % abs(tri.Shape.Volume))
uu = make_across_solid(al, [(0, 0), (6, 0), (6, 4), (4, 4), (4, 2), (2, 2), (2, 4), (0, 4)], 0.0, 3.0, "U", step=1.0)
doc.recompute()
check(near(abs(uu.Shape.Volume), 20 * 3, 1e-3) and uu.Shape.isValid(), "a U shaped outline: %.3f" % abs(uu.Shape.Volume))
ac.N1, ac.N2 = 5.0, -3.0
doc.recompute()
check(near(abs(ac.Shape.Volume), va, 1e-3), "N1 > N2 is the same solid")
ac.N2 = ac.N1
doc.recompute()
check(ac.Shape.isNull() or not ac.Shape.Solids, "zero width: nothing")
ac.N1, ac.N2 = -3.0, 5.0
doc.recompute()
# a curved alignment: the solid follows it
al2 = make_infra_alignment("B", "Alignment")
al2.Points = [Vector(0, 100, 0), Vector(100, 100, 0), Vector(100, 200, 0)]
al2.CurveParams = json.dumps({"1": {"type": "Arc", "radius": 40.0}})
doc.recompute()
L = float(al2.TotalLength)
ac2 = make_across_solid(al2, [(10, 0), (L - 10, 0), (L - 10, 2), (10, 2)], -2.0, 2.0, "AcrossCurve", step=1.0)
doc.recompute()
va2 = abs(ac2.Shape.Volume)
check(ac2.Shape.isValid() and not ac2.Shape.isNull() and near(va2, (L - 20) * 2 * 4, (L - 20) * 8 * 0.03), "on a curve: %.1f vs about %.1f" % (va2, (L - 20) * 8))
check(ac2.Shape.BoundBox.YLength > 40 and ac2.Shape.BoundBox.XLength > 40, "it turns with the alignment")

print("[4] loft between the figures of two sections")
from CrossSection import SectionTools as T, SectionModel as M
s1 = T.make_section(al, 50.0)
s2 = T.make_section(al, 150.0)
f1, _ = M.add_figure([], "Rectangle", [[-2, 0], [2, 1]], "A")
f2, _ = M.add_figure([], "Rectangle", [[-4, 0], [4, 3]], "B")
s1.Content = M.dump_content(f1)
s2.Content = M.dump_content(f2)
want = 100 * (4 + 12 * 0.5 + 8 / 3.0 * 0.5 * 2 / 2.0)      # integral of (4+4t)(1+2t) dt = 4+6+8/3
want = 100 * (4 + 6 + 8 / 3.0)
for path in ("Direct", "Follow alignment"):
    lo = make_loft_solid(al, [(s1, 1), (s2, 1)], "Loft", path=path, step=5.0)
    doc.recompute()
    v = abs(lo.Shape.Volume)
    check(not lo.Shape.isNull() and near(v, want, want * 0.01), "%s: volume %.1f (about %.1f)" % (path, v, want))
    bb = lo.Shape.BoundBox
    check(near(bb.XMin, 50, 1e-6) and near(bb.XMax, 150, 1e-6) and near(bb.YMax, 4.0, 1e-6) and near(bb.ZMax, 3.0, 1e-6), "%s: between the two sections" % path)
    if path == "Direct":
        doc.removeObject(lo.Name)
        lo = None
check(lo is not None, "kept the last loft")
lo_follow = lo
# order does not matter, one section gives nothing
lo2 = make_loft_solid(al, [(s2, 1), (s1, 1)], "LoftRev")
doc.recompute()
check(near(abs(lo2.Shape.Volume), want, want * 0.01), "the order of the sections does not matter")
lo3 = make_loft_solid(al, [(s1, 1)], "LoftOne")
doc.recompute()
check(lo3.Shape.isNull() or not lo3.Shape.Solids, "one section: nothing")
lo4 = make_loft_solid(al, [(s1, 1), (s2, 99)], "LoftBad")
doc.recompute()
check(lo4.Shape.isNull() or not lo4.Shape.Solids, "a missing figure id is skipped")
# three sections: the middle one shapes the solid
s3 = T.make_section(al, 250.0)
s3.Content = M.dump_content(f1)
lo5 = make_loft_solid(al, [(s1, 1), (s2, 1), (s3, 1)], "Loft3", step=5.0)
doc.recompute()
check(near(abs(lo5.Shape.Volume), want * 2 - 0, want * 2 * 0.1) and lo5.Shape.BoundBox.XMax > 249, "three sections: wide in the middle")
# different point counts
f3, _ = M.add_figure([], "Polygon", [[-3, 0], [0, -1], [3, 0], [2, 2], [-2, 2]], "Pent")
s3.Content = M.dump_content(f3)
lo6 = make_loft_solid(al, [(s2, 1), (s3, 1)], "LoftPent", step=5.0)
doc.recompute()
check(abs(lo6.Shape.Volume) > 100 and lo6.Shape.isValid(), "a rectangle and a pentagon are matched: %.1f" % abs(lo6.Shape.Volume))
# reference: profile
pr.PVIPoints = [Vector(0, 0, 0), Vector(300, 30, 0)]
doc.recompute()
s1.Content = M.dump_content(M.add_figure([], "Rectangle", [[-2, 5], [2, 6]], "A")[0])
s2.Content = M.dump_content(M.add_figure([], "Rectangle", [[-2, 15], [2, 16]], "A")[0])
loP = make_loft_solid(al, [(s1, 1), (s2, 1)], "LoftProf", reference="Profile", step=10.0)
loA = make_loft_solid(al, [(s1, 1), (s2, 1)], "LoftAbs", reference="Absolute", step=10.0)
doc.recompute()
check(near(abs(loP.Shape.Volume), 4 * 100, 2.0) and near(abs(loA.Shape.Volume), 4 * 100, 2.0), "volumes %.1f %.1f" % (abs(loP.Shape.Volume), abs(loA.Shape.Volume)))
check(abs(loP.Shape.BoundBox.ZMin - loA.Shape.BoundBox.ZMin) < 0.01 and abs(loP.Shape.BoundBox.ZMax - loA.Shape.BoundBox.ZMax) < 0.01, "same ends: the figures are on the profile at both sections")
pr.PVIPoints = [Vector(0, 0, 0), Vector(300, 0, 0)]
doc.recompute()

print("[5] save and reopen")
path_ = os.path.join(tempfile.gettempdir(), "smoke_extrude.FCStd")
doc.saveAs(path_)
names = (sol.Name, ac.Name, lo_follow.Name)
App.closeDocument(doc.Name)
d2 = App.openDocument(path_)
sol2, ac2_, lo2_ = [d2.getObject(n) for n in names]
d2.recompute()
check(near(abs(ac2_.Shape.Volume), va, 1e-3) and ac2_.N1 == -3.0, "the across solid survives")
check(len(lo2_.Sections) == 2 and json.loads(lo2_.FigureIds) == [1, 1] and lo2_.Path == "Follow alignment", "the loft keeps its sources and options")
check(sol2.Gaps == "[]", "gaps property survives")
App.closeDocument(d2.Name)

print("")
if fails:
    print("%d FAILURE(S)" % len(fails))
    sys.stdout.flush()
    sys.exit(1)
print("ALL CHECKS PASSED")
