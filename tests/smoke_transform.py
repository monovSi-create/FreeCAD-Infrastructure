# -*- coding: utf-8 -*-
# Smoke test: start / direction of an alignment (InfraAlignment/AlignmentTransform.py)
#   - negative station labels (PK -0+50.00)
#   - reversing the stationing direction (points, curves, spirals, sections, profile)
#   - extending at the start keeps every old station (StartStation drops)
#   - decimal input of NumberSpin (dot and comma)
#
# Run: freecadcmd.exe C:/FreeCAD_Mod/infrastructure/tests/smoke_transform.py

import json
import sys

sys.path.insert(0, r"C:\FreeCAD_Mod\infrastructure")

import FreeCAD as App
from FreeCAD import Vector

from InfraAlignment.InfraAlignmentFeature import make_infra_alignment
from InfraAlignment.AlignmentStyle import format_station, station_positions
from InfraAlignment import AlignmentTransform as T
from InfraAlignment import DerivedAlignment as DA
from CoordinateManager.CoordinateManager import CoordinateManager

failures = []


def check(cond, msg):
    if not cond:
        failures.append(msg)
        print("FAIL: " + msg)


def close(a, b, tol=1e-3):
    return abs(a - b) <= tol


print("[1] station labels")
fmt = "PK {pk}+{rest:05.2f}"
check(format_station(fmt, 150.0) == "PK 1+50.00", "positive: " + format_station(fmt, 150.0))
check(format_station(fmt, 0.0) == "PK 0+00.00", "zero: " + format_station(fmt, 0.0))
check(format_station(fmt, -50.0) == "PK -0+50.00", "-50: " + format_station(fmt, -50.0))
check(format_station(fmt, -150.0) == "PK -1+50.00", "-150: " + format_station(fmt, -150.0))
check(format_station("{s:.1f}", -50.0) == "-50.0", "{s} keeps the sign")
marks = station_positions(-250.0, 400.0, 100.0, 0.0)
check([round(m[0], 3) for m in marks] == [50.0, 150.0, 250.0, 350.0], "ticks on negative stations %s" % marks)

print("[2] reverse_points_curves")
pts = [Vector(0, 0, 0), Vector(100, 0, 0), Vector(200, 50, 0), Vector(300, 50, 0)]
cur = {"1": {"type": "Arc", "radius": 80.0, "spiral_in": 20.0}, "2": {"type": "Arc", "radius": 90.0, "spiral_out": 10.0}}
rp, rc = T.reverse_points_curves(pts, cur)
check(rp[0].x == 300 and rp[-1].x == 0, "points reversed")
check(rc["2"]["radius"] == 80.0 and rc["2"].get("spiral_out") == 20.0 and "spiral_in" not in rc["2"], "index mirrored, spiral_in -> spiral_out")
check(rc["1"]["radius"] == 90.0 and rc["1"].get("spiral_in") == 10.0, "spiral_out -> spiral_in")

print("[3] reverse an alignment with a section and a profile")
doc = App.newDocument("TrSmoke")
a = make_infra_alignment("A", "Alignment")
a.Points = pts
a.CurveParams = json.dumps({"1": {"type": "Arc", "radius": 80.0}, "2": {"type": "Arc", "radius": 90.0}})
doc.recompute()
L = float(a.TotalLength)
from CrossSection.CrossSectionFeature import make_cross_section
sec = make_cross_section(a, 60.0, 0.0, "S1")
from InfraProfile.ProfileFeature import make_profile
prof = make_profile(a, "P1")
prof.PVIPoints = [Vector(0, 10, 0), Vector(100, 12, 0), Vector(L, 11, 0)]
doc.recompute()
end_before = CoordinateManager(a).point_on_axis(L)
sec_pt = CoordinateManager(a).point_on_axis(60.0)
T.reverse_alignment(a)
cm = CoordinateManager(a)
check(close(float(a.TotalLength), L, 1e-3), "length unchanged")
p0 = cm.point_on_axis(0.0)
check((p0 - end_before).Length < 1e-6, "new start = old end")
check(close(float(sec.Station), L - 60.0, 1e-6), "section station mirrored")
check((cm.point_on_axis(float(sec.Station)) - sec_pt).Length < 0.05, "section stays at the same place")
xs = [v.x for v in prof.PVIPoints]
check(xs == sorted(xs) and close(xs[0], 0.0) and close(xs[-1], L), "profile PVI mirrored and sorted %s" % xs)
check(close(prof.PVIPoints[0].y, 11.0), "profile elevations follow the points")
T.reverse_alignment(a)
check((CoordinateManager(a).point_on_axis(0.0) - Vector(0, 0, 0)).Length < 1e-6, "double reverse = original")

print("[4] reverse is refused with offset alignments")
d = DA.make_offset_alignment(a, "whole", 5.0)
try:
    T.reverse_alignment(a)
    check(False, "reverse with dependents must raise")
except ValueError:
    pass
try:
    T.reverse_alignment(d)
    check(False, "reverse of a derived alignment must raise")
except ValueError:
    pass
doc.removeObject(d.Name)
doc.recompute()

print("[5] extend at the start")
a.StartStation = 1000.0
doc.recompute()
sec.Station = 60.0
doc.recompute()
pt_before = CoordinateManager(a).point_on_axis(60.0)
label_before = CoordinateManager(a).station_label(60.0)
old_len, old_start = float(a.TotalLength), float(a.StartStation)
# what PlanView.start_extend_at_start does:
T.reverse_data(a)
pts_r = list(a.Points)
a.Points = pts_r + [Vector(-80, -40, 0)]          # new point beyond the (old) start
doc.recompute()
T.reverse_data(a)
added = T.extend_start_finish(a, old_len, old_start)
check(added > 80.0, "added length %.3f" % added)
check(close(float(a.StartStation), 1000.0 - added), "StartStation lowered by the added length")
cm = CoordinateManager(a)
check((cm.point_on_axis(float(sec.Station)) - pt_before).Length < 1e-3, "section did not move")
check(cm.station_label(float(sec.Station)) == label_before, "station label of the section unchanged: %s" % cm.station_label(float(sec.Station)))
check(a.Points[0].x == -80, "new point is first")
check(CoordinateManager(a).station_label(0.0) == format_station("PK {pk}+{rest:05.2f}", 1000.0 - added).replace("PK ", "PK ", 1), "label of the new start")
xs = [v.x for v in prof.PVIPoints]
check(close(xs[0], added), "profile PVI shifted by the added length")

print("[6] negative start station")
a.StartStation = -50.0
doc.recompute()
check(CoordinateManager(a).station_label(0.0) == "PK -0+50.00", CoordinateManager(a).station_label(0.0))
check(CoordinateManager(a).station_label(100.0) == "PK 0+50.00", CoordinateManager(a).station_label(100.0))

print("")
if failures:
    print("%d FAILURE(S)" % len(failures))
    sys.stdout.flush()
    sys.exit(1)
print("ALL CHECKS PASSED")
