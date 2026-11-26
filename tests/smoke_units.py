# -*- coding: utf-8 -*-
# Smoke test: document unit system (InfraUnits.py)
# Run: freecadcmd.exe C:/FreeCAD_Mod/infrastructure/tests/smoke_units.py

import sys

sys.path.insert(0, r"C:\FreeCAD_Mod\infrastructure")

import FreeCAD as App
import InfraUnits as U

failures = []


def check(cond, msg):
    if not cond:
        failures.append(msg)
        print("FAIL: " + msg)


def close(a, b, tol=1e-9):
    return abs(a - b) <= tol


print("[1] following the document")
doc = App.newDocument("UnitsSmoke")
doc.UnitSystem = doc.getEnumerationsOfProperty("UnitSystem")[1]   # whatever it is, ask what it means
print("   default document system:", U.system(doc))
names = doc.getEnumerationsOfProperty("UnitSystem")
imp = [n for n in names if any(w in n.encode("ascii", "ignore").decode().lower() for w in ("imperial", "us customary", "building us"))]
met = [n for n in names if n not in imp]
check(len(imp) >= 2 and len(met) >= 2, "the document offers metric and imperial systems (%d / %d)" % (len(met), len(imp)))
for n in met:
    doc.UnitSystem = n
    check(U.system(doc) == U.METRIC, "metric: %s" % n.encode("ascii", "ignore").decode())
for n in imp:
    doc.UnitSystem = n
    check(U.system(doc) == U.IMPERIAL, "imperial: %s" % n.encode("ascii", "ignore").decode())
doc.UnitSystem = imp[0]
check(close(U.length_factor(doc), U.M_TO_FT) and U.length_unit(doc) == "ft", "imperial factor and unit")
check(U.fmt_length(100.0, 2, doc) == "328.08" and U.fmt_length(100.0, 1, doc, suffix=True) == "328.1 ft", "fmt_length in feet")
check(close(U.from_display(U.to_display(123.456, doc), doc), 123.456), "round trip")
check(close(U.station_unit(doc), 30.48), "one PK = 100 ft = 30.48 m")
doc.UnitSystem = met[0]
check(U.length_factor(doc) == 1.0 and U.length_unit(doc) == "m" and U.fmt_length(100.0, 2, doc, suffix=True) == "100.00 m", "metric")
check(U.station_unit(doc) == 100.0, "one PK = 100 m")
check(U.fmt_length(None) == "", "None -> empty text")

print("[2] override and fallbacks")
U.force_system("imperial")
check(U.is_imperial(), "forced imperial")
U.force_system("metric")
check(not U.is_imperial(), "forced metric")
U.force_system(None)
check(U.system(None) in (U.METRIC, U.IMPERIAL), "no document: still answers")
check(U.slope_text(0.0255) == "+25.5", "grades are the same in both systems")

print("[3] grid steps")
check(U.pick_step(100.0, 10) == 10.0, "100 over <= 10 lines -> 10")
check(U.pick_step(3.0, 10) == 0.5, "3 over <= 10 lines -> 0.5: %s" % U.pick_step(3.0, 10))
check(U.pick_step(1e12, 10) == U.nice_steps()[-1], "huge span falls back to the largest step")
check(all(a < b for a, b in zip(U.nice_steps(), U.nice_steps()[1:])), "ascending")

print("")
if failures:
    print("%d FAILURE(S)" % len(failures))
    sys.stdout.flush()
    sys.exit(1)
print("ALL CHECKS PASSED")
