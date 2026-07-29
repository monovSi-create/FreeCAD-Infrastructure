# -*- coding: utf-8 -*-
# Infrastructure Workbench - tests/smoke_profile.py
#
# Headless smoke test for the alignment -> profile geometry path.
#
# Run WITHOUT the FreeCAD GUI:
#     "C:\Program Files\FreeCAD 1.0\bin\freecadcmd.exe" C:\FreeCAD_Mod\infrastructure\tests\smoke_profile.py
#
# or from inside the FreeCAD Python console:
#     exec(open(r"C:\FreeCAD_Mod\infrastructure\tests\smoke_profile.py").read())
#
# This is not pytest - FreeCAD has its own isolated Python environment. It is a
# plain script that builds a document, recomputes it, and asserts on the result.
# It only touches modules that import FreeCAD/Part (never PySide2), so it runs
# headless; the GUI layer under Views/ cannot be covered this way and is
# checked structurally in section 6.
#
# NOTE: freecadcmd cannot open a script whose path contains Cyrillic - it dies
# with an opaque "Unknown exception while processing file". Keep this file on an
# ASCII path.
#
# Covers the three defects this test was written for:
#   [3] a trimmed profile must not extend its wire past its PVI station range
#   [4] an empty/uncomputed Elements string must not break recompute
#   [6] ProfileScene must not lose methods to an indentation slip

import sys
import os
import json
import math
import ast
import io

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

import FreeCAD as App
from FreeCAD import Vector

from InfraAlignment.InfraAlignmentFeature import make_infra_alignment
from InfraProfile.ProfileFeature import make_profile
from InfraProfile.ProfileElements import build_grade_elements, evaluate_z
from CoordinateManager.CoordinateManager import CoordinateManager

FAILURES = []


def check(name, condition, detail=""):
    """Record and report one assertion."""
    print(("  PASS  " if condition else "  FAIL  ") + name +
          (("  -> " + str(detail)) if detail != "" else ""))
    if not condition:
        FAILURES.append(name)


def stations_of(cm, shape):
    """Station of every vertex of a shape, sorted."""
    return sorted(cm.world_to_station(v.Point)[0] for v in shape.Vertexes)


doc = App.newDocument("smoke_profile")

# -----------------------------------------------------------------------------
#  1. Alignment with an arc at PI 1
# -----------------------------------------------------------------------------
axis = make_infra_alignment("Axis", "Alignment")
axis.Points = [Vector(0, 0, 0), Vector(300, 0, 0), Vector(600, 300, 0)]
# CurveParams is keyed by PI index as a string; endpoints cannot carry a curve.
axis.CurveParams = json.dumps({"1": {"type": "Arc", "radius": 100.0}})
doc.recompute()

elements = json.loads(axis.Elements)
types = [e["type"] for e in elements]
# TotalLength is App::PropertyLength -> a Quantity, so coerce before arithmetic.
total_len = float(axis.TotalLength)

print("\n[1] alignment elements: %s  TotalLength=%.3f" % (types, total_len))
check("alignment builds Line+Arc+Line", types == ["Line", "Arc", "Line"], types)
check("TotalLength > 0", total_len > 0, total_len)

span = elements[-1]["station_start"] + elements[-1]["length"]
check("elements span == TotalLength", abs(span - total_len) < 1e-6,
      "span=%.6f len=%.6f" % (span, total_len))

cm = CoordinateManager(axis)

# -----------------------------------------------------------------------------
#  2. Full-span profile, and the arc sampling step
# -----------------------------------------------------------------------------
prof_full = make_profile(axis, name="ProfFull")
prof_full.PVIPoints = [Vector(0.0, 100.0, 0.0), Vector(total_len, 112.0, 0.0)]
doc.recompute()

print("\n[2] full profile: verts=%d Length3D=%.3f"
      % (len(prof_full.Shape.Vertexes), prof_full.Length3D))
check("full profile builds a shape",
      not prof_full.Shape.isNull() and len(prof_full.Shape.Vertexes) > 2,
      len(prof_full.Shape.Vertexes))

# The arc must be sampled at ProfileFeature._ARC_STEP_DEG, not at a fixed count.
arc = [e for e in elements if e["type"] == "Arc"][0]
radius = float(arc["radius"])
expected_step = radius * math.radians(2.0)          # _ARC_STEP_DEG
expected_pts = arc["length"] / expected_step
arc_end = arc["station_start"] + arc["length"]

in_arc = [s for s in stations_of(cm, prof_full.Shape)
          if arc["station_start"] - 1e-6 <= s <= arc_end + 1e-6]
gaps = [b - a for a, b in zip(in_arc, in_arc[1:])]
print("    arc: R=%.1f len=%.3f step=%.3f -> %d pts, max gap %.3f"
      % (radius, arc["length"], expected_step, len(in_arc), max(gaps)))
check("arc station step <= R*2deg", max(gaps) <= expected_step + 1e-6, max(gaps))
check("arc point count matches angular step",
      abs(len(in_arc) - (expected_pts + 1)) <= 2,
      "%d vs ~%.1f" % (len(in_arc), expected_pts + 1))

zs = [v.Point.z for v in prof_full.Shape.Vertexes]
check("elevations within PVI range",
      min(zs) >= 100.0 - 1e-6 and max(zs) <= 112.0 + 1e-6,
      "z %.3f..%.3f" % (min(zs), max(zs)))

# -----------------------------------------------------------------------------
#  3. Trimmed profile must stay inside its own PVI station range
# -----------------------------------------------------------------------------
S_LO, S_HI = 150.0, 400.0
prof_trim = make_profile(axis, name="ProfTrim")
prof_trim.PVIPoints = [Vector(S_LO, 100.0, 0.0), Vector(S_HI, 105.0, 0.0)]
doc.recompute()

trim_stations = stations_of(cm, prof_trim.Shape)
print("\n[3] trimmed profile: verts=%d station range %.3f..%.3f (PVI %.1f..%.1f)"
      % (len(prof_trim.Shape.Vertexes), min(trim_stations), max(trim_stations),
         S_LO, S_HI))
check("wire does not start before first PVI",
      min(trim_stations) >= S_LO - 0.5, min(trim_stations))
check("wire does not run past last PVI",
      max(trim_stations) <= S_HI + 0.5, max(trim_stations))

zt = [v.Point.z for v in prof_trim.Shape.Vertexes]
check("trimmed elevations within PVI range",
      min(zt) >= 100.0 - 1e-6 and max(zt) <= 105.0 + 1e-6,
      "z %.3f..%.3f" % (min(zt), max(zt)))

# -----------------------------------------------------------------------------
#  4. An uncomputed axis must not break recompute
# -----------------------------------------------------------------------------
print("\n[4] empty Elements guard")
saved_elements = axis.Elements
try:
    axis.Elements = ""
    prof_full.touch()
    doc.recompute()
    check("recompute survives empty Elements", True)
except Exception as exc:
    check("recompute survives empty Elements", False, repr(exc))
finally:
    axis.Elements = saved_elements
    doc.recompute()

# -----------------------------------------------------------------------------
#  5. ProfileElements maths (pure, no FreeCAD geometry involved)
# -----------------------------------------------------------------------------
grades = build_grade_elements(
    [Vector(0, 100, 0), Vector(200, 105, 0), Vector(500, 101, 0)]
)
print("\n[5] grades (promille): %s" % [round(g.grade_promille, 3) for g in grades])
check("two grades from three PVI", len(grades) == 2, len(grades))
check("first grade is 25 promille",
      abs(grades[0].grade_promille - 25.0) < 1e-9, grades[0].grade_promille)
check("z at station 100 == 102.5",
      abs(evaluate_z(grades, 100.0) - 102.5) < 1e-9, evaluate_z(grades, 100.0))
check("clamped below the first element",
      abs(evaluate_z(grades, -50.0) - 100.0) < 1e-9)
check("clamped past the last element",
      abs(evaluate_z(grades, 9999.0) - 101.0) < 1e-9)
check("coincident PVI are skipped",
      len(build_grade_elements(
          [Vector(0, 10, 0), Vector(0, 20, 0), Vector(100, 30, 0)])) == 1)

# -----------------------------------------------------------------------------
#  6. ProfileScene class integrity (Views/ cannot be imported headless)
# -----------------------------------------------------------------------------
# A function accidentally defined at column 0 inside the class body silently
# truncates it and swallows the remaining methods as dead code. Check the AST
# rather than importing, because ProfileView pulls in PySide2.
print("\n[6] ProfileScene structure")
tree = ast.parse(io.open(os.path.join(REPO, "Views", "ProfileView.py"),
                         encoding="utf-8").read())
scene_methods = []
for node in tree.body:
    if isinstance(node, ast.ClassDef) and node.name == "ProfileScene":
        scene_methods = [m.name for m in node.body
                         if isinstance(m, ast.FunctionDef)]

for required in ["_draw_grid", "_draw_grade_line", "_draw_profiles",
                 "_draw_one_profile", "_draw_section_markers", "_draw_one_section",
                 "highlight_section", "set_grid_visible", "set_sections_visible",
                 "_draw_empty_hint"]:
    check("ProfileScene.%s present" % required, required in scene_methods)

# -----------------------------------------------------------------------------
#  Summary
# -----------------------------------------------------------------------------
print("\n" + "=" * 62)
if FAILURES:
    print("FAILURES: %d" % len(FAILURES))
    for name in FAILURES:
        print("  - " + name)
else:
    print("ALL CHECKS PASSED")
print("=" * 62)

App.closeDocument(doc.Name)

if FAILURES:
    sys.exit(1)
