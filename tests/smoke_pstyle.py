# -*- coding: utf-8 -*-
# Smoke test: profile display style (InfraProfile/ProfileStyle.py)
# Run: freecadcmd.exe C:/FreeCAD_Mod/infrastructure/tests/smoke_pstyle.py

import json
import os
import sys
import tempfile

sys.path.insert(0, r"C:\FreeCAD_Mod\infrastructure")

import FreeCAD as App
from FreeCAD import Vector

from InfraAlignment.InfraAlignmentFeature import make_infra_alignment
from InfraProfile.ProfileFeature import make_profile
from InfraProfile import ProfileStyle as PS

failures = []


def check(cond, msg):
    if not cond:
        failures.append(msg)
        print("FAIL: " + msg)


print("[1] detail records")
det = PS.parse_detail("")
check(set(det) == {"elevation", "grade", "station", "curve"}, "kinds")
check(det["station"]["text_side"] == "Below" and det["elevation"]["text_side"] == "Above", "kind defaults")
det = PS.parse_detail('{"grade": {"angle": 30, "angle_ref": "Profile line", "text_color": [1, 0, 0], "bogus": 1}, "curve": 7}')
check(det["grade"]["angle"] == 30.0 and det["grade"]["angle_ref"] == "Profile line" and det["grade"]["text_color"] == (1.0, 0.0, 0.0), "values read")
check("bogus" not in det["grade"] and det["curve"] == PS.DETAIL_DEFAULTS["curve"], "unknown keys / bad records ignored")
det = PS.parse_detail('{"elevation": {"font_size": 9999, "angle_ref": "x", "text_side": "Left", "text_offset": -4, "text_color": "red"}}')
e = det["elevation"]
check(e["font_size"] <= 200 and e["angle_ref"] == "Sheet" and e["text_side"] == "Above" and e["text_offset"] >= 0 and e["text_color"] is None, "broken values repaired")
check(PS.parse_detail("nope")["grade"] == PS.DETAIL_DEFAULTS["grade"], "broken JSON gives defaults")
check(PS.detail_to_json(PS.parse_detail("")) == "", "defaults store nothing")
j = PS.detail_to_json({"grade": dict(PS.DETAIL_DEFAULTS["grade"], angle=15.0)})
check(json.loads(j) == {"grade": {"angle": 15.0}}, "only differences stored: %s" % j)

print("[2] rotation")
check(PS.text_rotation(0.0, 20.0, "Sheet") == -20.0, "sheet angle counter-clockwise")
check(abs(PS.text_rotation(30.0, 0.0, "Profile line") + 30.0) < 1e-9, "along a rising line (30 deg)")
check(abs(PS.text_rotation(30.0, 90.0, "Profile line") - 60.0) < 1e-9 or abs(PS.text_rotation(30.0, 90.0, "Profile line") + 120.0) < 1e-9 or abs(abs(PS.text_rotation(30.0, 90.0, "Profile line")) - 60.0) < 1e-9, "across the line")
check(all(-90.0 < PS.text_rotation(a, 0.0, "Profile line") <= 90.0 for a in range(-179, 180, 17)), "never upside down")

print("[3] texts")
st = PS.read_style(None)
check(PS.elevation_text(st, 12.3456, 100.0, 1100.0) == "12.346", "elevation")
check(PS.grade_text(st, 0.0255) == "+25.5" + PS.PERMILLE, "grade per mille")
check(PS.grade_text(dict(st, GradeFormat="{p:.2f} %"), 0.0255) == "2.55 %", "grade in percent")
check(PS.station_text(st, 1150.0) == "PK 11+50.00", "station")
check(PS.station_text(st, -50.0) == "PK -0+50.00", "negative station")
check(PS.curve_text(st, "Parabola", length=100.0, k=25.0) == "Parabola L=100.0  K=25.0", "parabola text: %s" % PS.curve_text(st, "Parabola", length=100.0, k=25.0))
check(PS.curve_text(st, "Curve", radius=3000.0, tangent=45.2) == "Curve R=3000  T=45.2", "curve text")
check(PS.elevation_text(dict(st, ElevationFormat="{nope"), 1.0, 0.0, 0.0) == "1.000", "broken template falls back")

print("[4] properties on a profile")
doc = App.newDocument("PStyle")
ax = make_infra_alignment("Ax", "Alignment")
ax.Points = [Vector(0, 0, 0), Vector(500, 0, 0)]
doc.recompute()
pr = make_profile(ax, "P")
pr.PVIPoints = [Vector(0, 10, 0), Vector(250, 12, 0), Vector(500, 11, 0)]
doc.recompute()
check(all(n in pr.PropertiesList for n in PS.STYLE_PROP_NAMES), "every style property exists")
s = PS.read_style(pr)
check(s["ShowElevations"] is True and s["ShowStations"] is False and s["LineWidth"] == 2.5 and s["LineStyle"] == "Solid", "defaults")
pr.LineColor = (1.0, 0.0, 0.0)
pr.LineStyle = "Dash"
pr.GradeFormat = "{p:.1f} %"
pr.StyleDetail = j
doc.recompute()
s = PS.read_style(pr)
check(s["LineColor"] == (1.0, 0.0, 0.0) and s["LineStyle"] == "Dash" and s["detail"]["grade"]["angle"] == 15.0, "values read through read_style")
path = os.path.join(tempfile.gettempdir(), "pstyle.FCStd")
doc.saveAs(path)
name = pr.Name
App.closeDocument(doc.Name)
d2 = App.openDocument(path)
s2 = PS.read_style(d2.getObject(name))
check(s2["LineStyle"] == "Dash" and s2["GradeFormat"] == "{p:.1f} %" and s2["detail"]["grade"]["angle"] == 15.0, "style survives save / reopen")
# an old profile without the properties is upgraded on recompute
old = d2.getObject(name)
old.removeProperty("GradeFormat")
d2.recompute()
old.touch()
d2.recompute()
check("GradeFormat" in old.PropertiesList, "missing properties are added again")
App.closeDocument(d2.Name)

print("")
if failures:
    print("%d FAILURE(S)" % len(failures))
    sys.stdout.flush()
    sys.exit(1)
print("ALL CHECKS PASSED")
