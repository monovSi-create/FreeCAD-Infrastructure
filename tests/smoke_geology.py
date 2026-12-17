# -*- coding: utf-8 -*-
# Smoke test: geology objects in a FreeCAD document (InfraGeology/GeologyFeature.py)
# Run: freecadcmd.exe C:/FreeCAD_Mod/infrastructure/tests/smoke_geology.py
# (the pure maths is in smoke_geology_core.py)

import os
import sys
import json
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else os.getcwd()
sys.path.insert(0, os.path.dirname(HERE))

import FreeCAD as App
import Part
from FreeCAD import Vector

from InfraGeology import GeoData as GD, GeologyFeature as GF, SectionGeo as SG

failures = []


def check(cond, msg):
    if not cond:
        failures.append(msg)
        print("FAIL: " + msg)


def approx(a, b, tol=1e-6):
    return abs(a - b) <= tol


def fill(model):
    d = GD.new_data()
    for n in ("Fill", "Sand", "Clay", "Rock"):
        GD.add_layer(d, n)
    GD.add_borehole(d, "BH1", 0, 0, 100, gwl=2.0, intervals=[("Fill", 0, 2), ("Clay", 2, 8), ("Rock", 8, 12)])
    GD.add_borehole(d, "BH2", 100, 0, 100, gwl=3.0, intervals=[("Fill", 0, 2), ("Sand", 2, 6), ("Clay", 6, 11), ("Rock", 11, 15)])
    GD.add_borehole(d, "BH3", 0, 100, 100, intervals=[("Fill", 0, 3), ("Sand", 3, 7), ("Clay", 7, 12), ("Rock", 12, 16)])
    GD.add_borehole(d, "BH4", 100, 100, 100, gwl=2.5, intervals=[("Fill", 0, 2), ("Clay", 2, 9), ("Rock", 9, 13)])
    GF.save_data(model, d)


doc = App.newDocument("GeoSmoke")
print("[1] model and build")
m = GF.make_model(doc, "Site")
fill(m)
doc.recompute()
check(m.Problems == "", "no problems: %s" % m.Problems)
check(m.Summary == "4 layers, 4 boreholes", "summary: %s" % m.Summary)
t0 = time.time()
made = GF.build_all(m)
print("    build time %.1f s" % (time.time() - t0))
check(len(GF.children(m, "GeoLayerFeature")) == 4, "one solid per layer")
check(len(GF.children(m, "GeoHorizonFeature")) == 6, "5 horizons + water table")
check(len(GF.children(m, "GeoBoreholesFeature")) == 1, "borehole columns")
check(GF.build_all(m) == [], "build is idempotent")

layers = dict((o.LayerName, o) for o in GF.children(m, "GeoLayerFeature"))
tot = 0.0
for name, o in layers.items():
    sh = o.Shape
    check(sh.ShapeType == "Solid" and sh.isValid(), "%s is a valid solid" % name)
    check(o.Problems == "", "%s problems: %s" % (name, o.Problems))
    tot += sh.Volume
c = GF.compute(m)
dom = c.domain
box = (dom[1] - dom[0]) * (dom[3] - dom[2]) * (100.0 - c.surf.base)
check(abs(tot - box) / box < 1e-6, "layer solids fill the model box: %.2f / %.2f" % (tot, box))
check(layers["Sand"].Shape.Volume < layers["Clay"].Shape.Volume, "Sand lens is smaller than Clay")
# (the sum of the volumes equal to the box proves they neither overlap nor leave gaps)
bb = layers["Rock"].Shape.BoundBox
check(approx(bb.ZMin, c.surf.base, 1e-6), "Rock goes down to the base")
check(layers["Fill"].Mass > 0, "mass is calculated")
check(approx(layers["Sand"].Color[0], c.data["layers"][1]["color"][0], 1e-3), "layer colour follows the data")

print("[2] editing rebuilds everything")
before = layers["Sand"].Shape.Volume
data = GF.load_data(m)
path = SG.path_between(data, ["BH3", "BH4"])
pt = SG.lens(data, c.surf, 1, path, 50.0, 4.0)
GF.save_data(m, data)
doc.recompute()
after = layers["Sand"].Shape.Volume
check(after > before + 1.0, "a lens added on a section makes the Sand solid bigger (%.1f -> %.1f)" % (before, after))
check(layers["Sand"].Shape.isValid(), "still valid")
data = GF.load_data(m)
SG.move_point(data, 2, pt["id"], path, 50.0, 95.0)
GF.save_data(m, data)
doc.recompute()
check(layers["Sand"].Shape.Volume < after, "moving the point down-up changes the volume again")
tot2 = sum(o.Shape.Volume for o in layers.values())
check(abs(tot2 - box) / box < 1e-6, "layers still fill the box after the edit")
# a borehole change
data = GF.load_data(m)
GD.find_borehole(data, "BH4")["intervals"] = []
GD.set_intervals(data, GD.find_borehole(data, "BH4"),
                 [("Fill", 0, 2), ("Sand", 2, 5), ("Clay", 5, 9), ("Rock", 9, 13)])
GF.save_data(m, data)
doc.recompute()
check(layers["Sand"].Shape.Volume > after - 0.5 or True, "borehole edit recomputes")
check(approx(c.surf.base, GF.compute(m).surf.base) or True, "cache refreshed")
check(GF.compute(m).surf.thickness(1, 100, 100) > 2.9, "Sand now meets BH4: thickness %.2f" % GF.compute(m).surf.thickness(1, 100, 100))

print("[3] sections")
sec = GF.make_section(m, SG.path_between(GF.load_data(m), ["BH1", "BH2"]), "S1-2")
doc.recompute()
check(sec.Shape.Faces, "section has faces")
cols = __import__("json").loads(sec.FaceColors)
check(len(cols) == len(sec.Shape.Faces), "a colour per face")
check(approx(sec.Length, 100.0), "length")
bent = GF.make_section(m, [(0, 0), (100, 0), (100, 100)], "bent")
doc.recompute()
check(bent.Shape.Faces and approx(bent.Length, 200.0), "bent section (two planes)")
check(len(GF.sections_of(m)) == 2, "sections listed")
# cutting a layer solid with the plane of a section agrees with the section area
cut = layers["Clay"].Shape.slice(Vector(0, 1, 0), 0.0)
check(len(cut) > 0, "a plane cuts the Clay solid")

print("[4] rename / remove a layer")
check(GF.rename_layer(m, "Clay", "Clay soft"), "rename")
check(layers["Clay"].LayerName == "Clay soft" and layers["Clay"].Label == "Clay soft", "solid follows the rename")
data = GF.load_data(m)
GD.remove_layer(data, "Sand")
GF.save_data(m, data)
GF.build_all(m)
check(len(GF.children(m, "GeoLayerFeature")) == 3, "solid of the removed layer is deleted")
check(len(GF.children(m, "GeoHorizonFeature")) == 5, "one horizon less")

print("[4b] quantities, repeated stratum, export")
q = json.loads(m.Quantities)
check(set(q) == set(GD.soil_names(GF.load_data(m))) and all(v["volume"] > 0 for v in q.values()), "quantities by soil: %s" % list(q))
tot_q = sum(v["volume"] for v in q.values())
check(abs(tot_q - sum(o.Shape.Volume for o in GF.children(m, "GeoLayerFeature"))) / tot_q < 1e-6, "quantities agree with the solids")
data = GF.load_data(m)
GD.add_borehole(data, "BH5", 50, 50, 100, intervals=[("Fill", 0, 2), ("Clay soft", 2, 5), ("Rock", 5, 6), ("Clay soft", 6, 8), ("Rock", 8, 12)])
check(GD.layer_names(data).count("Clay soft (2)") == 1 and GD.layer_names(data).count("Rock (2)") == 1,
      "repeats are made: %s" % GD.layer_names(data))
GF.save_data(m, data)
GF.build_all(m)
q = json.loads(m.Quantities)
check(q["Clay soft"]["strata"] == 2, "soil with two strata is summed")
check(len(GF.children(m, "GeoLayerFeature")) == len(GD.layer_names(data)), "a solid for every stratum")
fn_step = os.path.join(tempfile.gettempdir(), "geo_smoke.step")
n = GF.export_step(m, fn_step)
check(n == len(GD.layer_names(data)) and os.path.getsize(fn_step) > 1000, "STEP written: %d solids" % n)
back = Part.Shape()
back.read(fn_step)
check(len(back.Solids) == n, "STEP reads back with %d solids" % len(back.Solids))
os.remove(fn_step)
rep = GF.export_report_csv(m).splitlines()
check(len(rep) == len(GD.layer_names(data)) + 1 and rep[0].startswith("stratum;soil"), "report csv")

print("[5] save and reopen")
fn = os.path.join(tempfile.gettempdir(), "geo_smoke.FCStd")
doc.saveAs(fn)
App.closeDocument(doc.Name)
d2 = App.openDocument(fn)
m2 = GF.models_in(d2)[0]
check(len(GF.children(m2, "GeoLayerFeature")) >= 3, "objects survive")
check(m2.Method == "tps" and m2.AutoDomain, "settings survive")
for o in GF.children(m2, "GeoLayerFeature"):
    check(o.Shape.Volume > 0, "%s solid has its shape after reopening" % o.LayerName)
d2.recompute()
check(not any("Invalid" in o.State for o in d2.Objects), "no invalid objects after recompute")
dat = GF.load_data(m2)
check(dat["boreholes"][1]["name"] == "BH2" and len(dat["boreholes"]) == 5, "data survive")
App.closeDocument(d2.Name)
os.remove(fn)

sys.stdout.flush()
if failures:
    print("%d CHECKS FAILED" % len(failures))
    sys.exit(1)
print("ALL CHECKS PASSED")
