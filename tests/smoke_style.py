# -*- coding: utf-8 -*-
# Smoke test: alignment display style (InfraAlignment/AlignmentStyle.py)
#   - style properties are created with defaults
#   - they survive save + reopen of the document
#   - documents without style properties are upgraded on recompute
#   - station_positions / format_station maths
#
# Run:  freecadcmd.exe C:\FreeCAD_Mod\infrastructure\tests\smoke_style.py
# (script path must be pure ASCII)

import json
import os
import sys
import tempfile

sys.path.insert(0, r"C:\FreeCAD_Mod\infrastructure")

import FreeCAD as App
from FreeCAD import Vector

from InfraAlignment.InfraAlignmentFeature import make_infra_alignment
from InfraAlignment.AlignmentStyle import (
    STYLE_PROP_NAMES, DEFAULTS, read_style, format_station,
    station_positions, ensure_style_properties,
)

failures = []


def check(cond, msg):
    if not cond:
        failures.append(msg)
        print("FAIL: " + msg)


doc = App.newDocument("StyleSmoke")
ax = make_infra_alignment("Ax")
ax.Points = [Vector(0, 0, 0), Vector(250, 0, 0)]
doc.recompute()

print("[1] properties and defaults")
for name in STYLE_PROP_NAMES:
    check(name in ax.PropertiesList, "missing property " + name)
st = read_style(ax)
check(st["LineWidth"] == 2.5, "default LineWidth")
check(st["MajorStep"] == 100.0 and st["MinorStep"] == 20.0, "default steps")
check(st["LineStyle"] == "Solid", "default LineStyle")
check(st["LabelFormat"] == DEFAULTS["LabelFormat"], "default LabelFormat")

print("[2] save / reopen keeps the style")
ax.LineWidth = 4.0
ax.LineStyle = "DashDot"
ax.MinorStep = 25.0
ax.ShowMinorTicks = True
ax.LabelFormat = "KM {pk}/{rest:.1f}"
ax.LineColor = (0.1, 0.2, 0.3)
doc.recompute()

path = os.path.join(tempfile.gettempdir(), "infra_style_smoke.FCStd")
doc.saveAs(path)
App.closeDocument(doc.Name)
doc2 = App.openDocument(path)
ax2 = doc2.getObject("Ax")
doc2.recompute()
st2 = read_style(ax2)
check(st2["LineWidth"] == 4.0, "LineWidth after reopen: %r" % st2["LineWidth"])
check(st2["LineStyle"] == "DashDot", "LineStyle after reopen")
check(st2["MinorStep"] == 25.0 and st2["ShowMinorTicks"], "minor after reopen")
check(st2["LabelFormat"] == "KM {pk}/{rest:.1f}", "LabelFormat after reopen")
check(abs(st2["LineColor"][1] - 0.2) < 1e-3, "LineColor after reopen")

print("[3] migration of an object without style properties")
legacy = doc2.addObject("Part::FeaturePython", "Legacy")
from InfraAlignment.InfraAlignmentFeature import InfraAlignmentFeature
legacy.addProperty("App::PropertyVectorList", "Points", "InfraAlignment", "")
check("LineWidth" not in legacy.PropertiesList, "legacy has no style yet")
check(read_style(legacy)["LineWidth"] == 2.5, "read_style falls back on legacy")
check(ensure_style_properties(legacy) is True, "ensure adds properties")
check(ensure_style_properties(legacy) is False, "ensure is idempotent")

from CoordinateManager.CoordinateManager import CoordinateManager
print("[3b] an old 'Structure' axis loses its type when the document is opened")
App.newDocument("Old")
old = make_infra_alignment("Old")
old.Points = [App.Vector(0, 0, 0), App.Vector(100, 0, 0)]
old.addProperty("App::PropertyEnumeration", "AlignmentType", "InfraAlignment", "")
old.AlignmentType = ["Alignment", "Structure"]
old.AlignmentType = "Structure"
for t, n in (("App::PropertyLink", "ParentAlignment"), ("App::PropertyFloat", "StationStart"),
             ("App::PropertyFloat", "StationEnd"), ("App::PropertyFloat", "Offset")):
    old.addProperty(t, n, "Structure", "")
old.StationStart = 500.0
old.LineColor = (0.0, 0.5, 1.0)
old_name = old.Name
path_old = os.path.join(tempfile.gettempdir(), "infra_old_type_smoke.FCStd")
old.Document.saveAs(path_old)
App.closeDocument(old.Document.Name)
doc3 = App.openDocument(path_old)
old = doc3.getObject(old_name)
left = [n for n in ("AlignmentType", "ParentAlignment", "StationStart", "StationEnd", "Offset")
        if n in old.PropertiesList]
check(left == [], "old properties left: %r" % left)
check(old.StartStation == 500.0, "StartStation from StationStart: %r" % old.StartStation)
check(abs(old.LineColor[2] - 1.0) < 1e-3, "colour kept")
check(abs(CoordinateManager(old).start_station() - 500.0) < 1e-9, "stations start at 500")

App.closeDocument(doc3.Name)
App.setActiveDocument(doc2.Name)
print("[4] station_positions")
p = station_positions(0.0, 250.0, 100.0, 20.0, True, False)
check([s for s, m in p] == [0.0, 100.0, 200.0], "major only: %r" % p)
p = station_positions(0.0, 250.0, 100.0, 50.0, True, True)
check(p == [(0.0, True), (50.0, False), (100.0, True), (150.0, False),
            (200.0, True), (250.0, False)], "major+minor: %r" % p)
p = station_positions(50.0, 200.0, 100.0, 20.0, True, False)
check([s for s, m in p] == [50.0, 150.0], "StartStation 50: %r" % p)
check(station_positions(0.0, 100.0, 0.0, 0.0, True, True) == [],
      "zero steps disable ticks")

print("[5] format_station")
check(format_station("PK {pk}+{rest:05.2f}", 1050.0) == "PK 10+50.00",
      "default format")
check(format_station("{s:.0f}", 1050.0) == "1050", "custom format")
check(format_station("{broken", 150.0) == "PK 1+50.00", "bad format falls back")

App.closeDocument(doc2.Name)
try:
    os.remove(path)
except Exception:
    pass


print("[extra] start / end marks")
check(DEFAULTS["ShowEndMarks"] is True and "{pk}" in DEFAULTS["StartText"] and DEFAULTS["EndText"].startswith("End"), "end-mark defaults")
check(format_station("{name}: {pk}+{rest:05.2f}", 150.0, "Main") == "Main: 1+50.00", "{name} field")
check(format_station("{nope}", 150.0, "Main") == "PK 1+50.00", "broken template falls back")
doc3 = App.newDocument("EndMarks")
ax = make_infra_alignment("Ax3")
ax.Points = [Vector(0, 0, 0), Vector(250, 0, 0)]
doc3.recompute()
st = read_style(ax)
check(st["ShowEndMarks"] is True and isinstance(st["StartText"], str), "properties present on the alignment")
ax.StartText = "NK"
check(read_style(ax)["StartText"] == "NK", "text is editable")


print("[extra] detailed look of ticks and texts")
from InfraAlignment import AlignmentStyle as AS
det = AS.parse_detail("")
check(set(det) == {"major", "minor", "start", "end"} and det["major"]["font"] == "Arial", "defaults for every kind")
check(det["minor"]["show_text"] is False and det["start"]["tick_width"] == 2.0, "kind-specific defaults")
det = AS.parse_detail('{"major": {"tick_color": [1, 0, 0], "tick_width": 3, "angle": 45, "bogus": 1}, "minor": 5}')
check(det["major"]["tick_color"] == (1.0, 0.0, 0.0) and det["major"]["tick_width"] == 3.0 and det["major"]["angle"] == 45.0, "values read")
check("bogus" not in det["major"] and det["minor"] == AS.DETAIL_DEFAULTS["minor"], "unknown keys and bad records are ignored")
det = AS.parse_detail('{"major": {"tick_width": -4, "tick_type": "Zigzag", "angle_ref": "x", "text_every": 0, "font_size": 9999, "tick_color": "red"}}')
m = det["major"]
check(m["tick_width"] >= 0.1 and m["tick_type"] == "Solid" and m["angle_ref"] == "Sheet" and m["text_every"] == 1 and m["font_size"] <= 200 and m["tick_color"] is None, "broken values are repaired")
check(AS.parse_detail("not json")["major"] == AS.DETAIL_DEFAULTS["major"], "broken JSON gives defaults")
check(AS.detail_to_json(AS.parse_detail("")) == "", "defaults store nothing")
j = AS.detail_to_json({"major": dict(AS.DETAIL_DEFAULTS["major"], angle=30.0)})
check(json.loads(j) == {"major": {"angle": 30.0}}, "only the differences are stored: %s" % j)
check(abs(AS.text_rotation(90.0, 0.0, "Sheet")) < 1e-9 and AS.text_rotation(0.0, 30.0, "Sheet") == -30.0, "sheet angle is counter-clockwise on the screen")
check(abs(AS.text_rotation(90.0, 0.0, "Alignment")) < 1e-9, "along an axis running east: horizontal")
check(abs(abs(AS.text_rotation(90.0, 90.0, "Alignment")) - 90.0) < 1e-9, "across an axis running east: vertical")
r = AS.text_rotation(270.0, 0.0, "Alignment")
check(-90.0 < r <= 90.0 and abs(r) < 1e-9, "axis running west: text is not upside down (%s)" % r)
check(-90.0 < AS.text_rotation(200.0, 0.0, "Alignment") <= 90.0, "always readable")
ax.StyleDetail = j
doc3.recompute()
check(AS.read_style(ax)["detail"]["major"]["angle"] == 30.0, "StyleDetail read through read_style")
path2 = os.path.join(tempfile.gettempdir(), "style_detail.FCStd")
doc3.saveAs(path2)
name3 = ax.Name
App.closeDocument(doc3.Name)
d4 = App.openDocument(path2)
check(AS.read_style(d4.getObject(name3))["detail"]["major"]["angle"] == 30.0, "StyleDetail survives save / reopen")
App.closeDocument(d4.Name)

if failures:
    print("FAILURES: %d" % len(failures))
    sys.exit(1)
print("ALL CHECKS PASSED")
