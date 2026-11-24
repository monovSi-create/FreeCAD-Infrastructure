# -*- coding: utf-8 -*-
# Smoke test: alignment display style (InfraAlignment/AlignmentStyle.py)
#   - style properties are created with defaults
#   - they survive save + reopen of the document
#   - documents without style properties are upgraded on recompute
#   - station_positions / format_station maths
#
# Run:  freecadcmd.exe C:\FreeCAD_Mod\infrastructure\tests\smoke_style.py
# (script path must be pure ASCII)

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
ax = make_infra_alignment("Ax", "Alignment")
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

struct = make_infra_alignment("St", "Structure")
check(abs(read_style(struct)["LineColor"][2] - 1.0) < 1e-6,
      "Structure default colour is blue")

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
legacy.addProperty("App::PropertyEnumeration", "AlignmentType", "InfraAlignment", "")
legacy.AlignmentType = ["Alignment", "Structure"]
check("LineWidth" not in legacy.PropertiesList, "legacy has no style yet")
check(read_style(legacy)["LineWidth"] == 2.5, "read_style falls back on legacy")
check(ensure_style_properties(legacy) is True, "ensure adds properties")
check(ensure_style_properties(legacy) is False, "ensure is idempotent")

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

if failures:
    print("FAILURES: %d" % len(failures))
    sys.exit(1)
print("ALL CHECKS PASSED")
