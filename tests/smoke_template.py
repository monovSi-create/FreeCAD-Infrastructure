# -*- coding: utf-8 -*-
# Smoke test: section templates - the template operations of the designer
# (InfraSolids/TemplateEdit.py), the engine additions (sources, links,
# parameter ranges, shape kinds), the SectionTemplate object, a ProfileSolid
# linked to a template (rebuild on a template change, save + reopen) and the
# designer window headless (QT_QPA_PLATFORM=offscreen is set here).
# Run: freecadcmd.exe C:/FreeCAD_Mod/infrastructure/tests/smoke_template.py

import json
import os
import sys
import tempfile

sys.path.insert(0, r"C:\FreeCAD_Mod\infrastructure")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import FreeCAD as App
from FreeCAD import Vector

from InfraSolids import Assembly as AS
from InfraSolids import TemplateEdit as TE

failures = []


def check(cond, msg):
    if not cond:
        failures.append(msg)
        print("FAIL: " + msg)


def close(a, b, tol=1e-6):
    return abs(a - b) <= tol


print("[1] engine: sources, links, parameter ranges, kinds")
asm = {"params": {"w": {"value": 3.5, "min": 2.75, "max": 4.0, "desc": "lane"}, "t": 0.3},
       "steps": [
           {"point": "CL"},
           {"point": "E", "from": "CL", "dn": "w", "slope": -0.02},
           {"point": "Eb", "from": "E", "dz": "-t"},
           {"point": "CLb", "from": "CL", "dz": "-t"},
           {"repeat": 2, "var": "i", "steps": [{"point": "R{i}", "at": ["i", 1]}]},
           {"if": "grade > 0", "then": [{"point": "K", "from": "E", "dz": 0.15}], "else": []},
           {"shape": "Pav", "points": ["CL", "E", "Eb", "CLb"]},
           {"shape": "Top", "kind": "Surface", "points": ["CL", "E"]}]}
r = AS.evaluate(asm, {"grade": 0.01})
check(not r["errors"], "no errors %s" % r["errors"])
check(r["sources"]["E"]["path"] == ["steps", 1] and not r["sources"]["E"]["loop"], "source of E")
check(r["sources"]["R1"]["loop"] and r["sources"]["R1"]["path"] == ["steps", 4, "steps", 0], "loop source")
check(r["sources"]["K"]["path"] == ["steps", 5, "then", 0], "if source")
check(r["links"].get("Eb") == "E" and "CL" not in r["links"], "links")
check([s["kind"] for s in r["shapes"]] == ["Solid", "Surface"], "kinds")
check(not AS.check_result(r), "valid: %s" % AS.check_result(r))
r2 = AS.evaluate(asm, {}, {"w": 5.0})
check(any("above its maximum" in e for e in r2["errors"]), "range check")
check(close(r2["points"]["E"][0], 5.0), "still evaluated outside the range")

print("[2] adding points and shapes")
a = TE.new_template()
a, p1 = TE.add_rule(a, TE.point_step("CL", 0, 0))
a, p2 = TE.add_rule(a, TE.point_step("E", 3.5, -0.07, "CL", (0.0, 0.0)), p1)
check(p2 == ["steps", 1], "inserted after the selection")
check(TE.get(a, p2) == {"point": "E", "from": "CL", "dn": 3.5, "dz": -0.07}, "relative point %s" % TE.get(a, p2))
a, _ = TE.add_rule(a, TE.point_step("B", 3.5, -0.5, "E", (3.5, -0.07)))
a, _ = TE.add_rule(a, TE.point_step("A", 0, -0.5))
a, ps = TE.add_rule(a, {"shape": "S", "points": ["CL", "E", "B", "A"]})
r = AS.evaluate(a)
check(close(r["points"]["B"][1], -0.5) and not AS.check_result(r), "shape built")
check(TE.unique_name(TE.point_names(a)) == "P1", "unique name")

print("[3] moving points: numbers change, expressions stay")
a = TE.set_param(a, "w", 3.5)
a = TE.set_rule(a, p2, {"point": "E", "from": "CL", "dn": "w", "dz": -0.07})
r = AS.evaluate(a)
a2, locked = TE.move_point(a, r, "E", 5.0, -0.2)
r2 = AS.evaluate(a2)
check(locked == ["dn"] and close(r2["points"]["E"][0], 3.5) and close(r2["points"]["E"][1], -0.2), "dn locked by the parameter")
check(close(r2["points"]["B"][1], -0.63), "dependent point follows (%.3f)" % r2["points"]["B"][1])
a3, locked = TE.move_point(a, r, "A", 1.0, -0.6)
check(not locked and TE.get(a3, ["steps", 3])["at"] == [1.0, -0.6], "absolute point moved")
sl = {"steps": [{"point": "O"}, {"point": "Q", "from": "O", "dn": 2.0, "slope": "-0.5"}]}
rs = AS.evaluate(sl)
sl2, _ = TE.move_point(sl, rs, "Q", 4.0, 0.0)
check(close(AS.evaluate(sl2)["points"]["Q"][1], 0.0) and close(TE.get(sl2, ["steps", 1])["dz"], 2.0), "slope kept, dz compensates")
try:
    TE.move_point(asm, AS.evaluate(asm), "R1", 5, 5)
    check(False, "loop point must not move")
except TE.EditError:
    pass

print("[4] rename, delete, dependents, order, wrap")
a4 = TE.rename_point(a, ["steps", 1], "Edge")
check(TE.get(a4, ["steps", 2])["from"] == "Edge" and "Edge" in TE.get(a4, ps)["points"], "references follow a rename")
try:
    TE.rename_point(a, ["steps", 1], "CL")
    check(False, "duplicate name refused")
except TE.EditError:
    pass
deps = TE.dependents(a, "E")
check(sorted(p[0][1] for p in deps) == [2, 4], "dependents of E %s" % deps)
a5, np_ = TE.move_rule(a, ["steps", 3], -1)
check(np_ == ["steps", 2] and TE.get(a5, np_)["point"] == "A", "move up")
a6, cp = TE.wrap(a, ["steps", 3], "if", "grade > 0")
check(TE.get(a6, cp)["then"][0]["point"] == "A", "wrapped in a condition")
check("A" not in AS.evaluate(a6, {"grade": -0.01})["points"], "condition off")
a7 = TE.unwrap(a6, cp)
check(TE.get(a7, ["steps", 3])["point"] == "A", "unwrap")
a8, inner = TE.add_rule(a6, TE.point_step("X", 9, 9), cp)
check(inner == ["steps", 3, "then", 1], "new rule goes into the selected condition")
a9 = TE.delete_rule(a, ["steps", 4])
check(not AS.evaluate(a9)["shapes"], "shape deleted")

print("[5] parameters")
a = TE.set_param(a, "w", 3.75, 3.0, 4.0, "lane width")
check(TE.param_spec(a, "w") == {"value": 3.75, "min": 3.0, "max": 4.0, "desc": "lane width"}, "spec %s" % TE.param_spec(a, "w"))
a = TE.set_param(a, "w2", "w*2")
check(close(AS.evaluate(a)["env"]["w2"], 7.5), "parameter from a parameter")
ar = TE.rename_param(a, "w", "lane")
check(TE.get(ar, p2)["dn"] == "lane" and ar["params"]["w2"] == "lane*2", "rename follows expressions")
check(TE.param_users(a, "w") == [p2], "users of w %s" % TE.param_users(a, "w"))
for bad in ("grade", "2x", "a b", "w2"):
    try:
        TE.rename_param(a, "w", bad)
        check(False, "bad name accepted: " + bad)
    except TE.EditError:
        pass
nm = {"steps": [{"repeat": "k", "var": "i", "steps": [{"point": "R{i+k}", "at": ["k", 0]}]}], "params": {"k": 2}}
nm2 = TE.rename_param(nm, "k", "kk")
check(TE.get(nm2, ["steps", 0])["repeat"] == "kk" and TE.get(nm2, ["steps", 0, "steps", 0])["point"] == "R{i+kk}", "fields of names renamed")
ad = TE.delete_param(a, "w2")
check("w2" not in ad["params"], "delete param")

print("[6] behaviour check cases")
cases = TE.default_cases(a)
check(len(cases) == 5 and cases[3]["overrides"] == {"w": 3.0}, "default cases %s" % [c["label"] for c in cases])
res = TE.run_cases(a, cases)
check(all(not x["problems"] for x in res), "all cases pass")
bad = TE.set_param(a, "w", 3.75, 3.0, 4.0)
bad = TE.set_rule(bad, ["steps", 3], {"point": "A", "at": ["w*3 - 7.5", -0.5]})   # A passes B when w > 3.75
res = TE.run_cases(bad, TE.default_cases(bad))
check(not res[1]["problems"] and any("crosses itself" in p for p in res[4]["problems"]),
      "only the w = max case crosses: %s" % [x["problems"] for x in res])
ac = TE.set_cases(a, cases[:2])
check(TE.get_cases(ac) == cases[:2] and AS.evaluate(ac)["shapes"], "custom cases stored, engine ignores them")

print("[7] figures of a section")
figs = [{"id": 1, "name": "Slab", "kind": "Rectangle", "pts": [[-2, 10], [2, 10], [2, 10.5], [-2, 10.5]], "closed": True, "fill": True},
        {"id": 2, "name": "", "kind": "Polyline", "pts": [[-5, 9], [5, 9]], "closed": False, "fill": False}]
fi = TE.import_figures(TE.new_template(), figs, z_ref=10.0)
rf = AS.evaluate(fi)
kinds = {s["name"]: s["kind"] for s in rf["shapes"]}
check(kinds == {"Slab": "Solid", "F2": "Surface"}, "imported kinds %s" % kinds)
check(close(rf["points"]["Slab_3"][1], 0.5) and close(rf["points"]["F2_1"][1], -1.0), "dz from the axis elevation")
check(abs(AS.polygon_area(rf["shapes"][0]["points"])) > 1.9, "area")

print("[8] the template object and a solid built from it")
from InfraAlignment.InfraAlignmentFeature import make_infra_alignment
from InfraProfile.ProfileFeature import make_profile
from InfraSolids.SolidFeatures import make_profile_solid
from InfraSolids import SectionTemplate as ST
doc = App.newDocument("TplSmoke")
ax = make_infra_alignment("Ax", "Alignment")
ax.Points = [Vector(0, 0, 0), Vector(200, 0, 0)]
doc.recompute()
prof = make_profile(ax, "P")
prof.PVIPoints = [Vector(0, 10, 0), Vector(200, 10, 0)]
doc.recompute()
tpl_asm = {"params": {"w": 4.0, "t": 0.5}, "steps": [
    {"point": "A", "at": ["-w", 0]}, {"point": "B", "at": ["w", 0]},
    {"point": "C", "from": "B", "dz": "-t"}, {"point": "D", "from": "A", "dz": "-t"},
    {"shape": "Slab", "points": ["A", "B", "C", "D"], "fill": "Concrete"},
    {"point": "G1", "at": ["-w-3", -1]}, {"point": "G2", "at": ["w+3", -1]},
    {"shape": "Ground", "kind": "Surface", "points": ["G1", "G2"]}]}
tpl = ST.make_template(doc, "Tpl", tpl_asm, "Road")
sol = make_profile_solid(prof, [], step=20.0)
sol.Template = tpl
doc.recompute()
info = {i["name"]: i for i in json.loads(sol.ShapeInfo)}
check(set(info) == {"Slab", "Ground"}, "shapes %s" % list(info))
check(abs(info["Slab"]["volume"] - 8 * 0.5 * 200) < 8.0, "slab volume %.1f" % info["Slab"]["volume"])
check(info["Ground"]["kind"] == "Surface" and abs(info["Ground"]["area"] - 14 * 200) < 14.0, "surface area %.1f" % info["Ground"]["area"])
check(tpl.Problems == "none", "template problems: %s" % tpl.Problems)
tpl_asm["params"]["w"] = 5.0
tpl.AssemblyData = json.dumps(tpl_asm)
doc.recompute()
info = {i["name"]: i for i in json.loads(sol.ShapeInfo)}
check(abs(info["Slab"]["volume"] - 10 * 0.5 * 200) < 10.0, "solid follows the template (%.1f)" % info["Slab"]["volume"])
check(ST.users(tpl) == [sol], "users of the template")
path = os.path.join(tempfile.gettempdir(), "tpl_smoke.FCStd")
sol_name = sol.Name
doc.saveAs(path)
App.closeDocument(doc.Name)
doc = App.openDocument(path)
tpl, sol = doc.getObject("Tpl"), doc.getObject(sol_name)
check(ST.is_template(tpl) and sol.Template is tpl, "link survives save + reopen")
doc.recompute()
check(abs(float(sol.Volume3D) - 10 * 0.5 * 200) < 10.0, "rebuilt after reopen (%.1f)" % float(sol.Volume3D))

print("[9] designer window (headless)")
try:
    from PySide2 import QtWidgets, QtCore
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from Views.TemplateDesigner import TemplateDesigner
    d = TemplateDesigner(tpl)
    d.resize(1200, 800)
    d.show()
    app.processEvents()
    d.fit()
    check(d._px() < 0.1, "fitted: %.3f m per pixel" % d._px())
    check(len(d.result["points"]) == 6, "designer evaluated the template")
    d.set_tool("point")
    d.canvas_click(2.0, -2.0)
    check("P1" in d.result["points"] and d.dirty, "point tool adds P1")
    d.select_point("B")
    d.canvas_click(6.0, 1.0)
    st = TE.get(d.asm, d.selected_path)
    check(st.get("from") == "B" and close(st["dn"], 1.0), "new point hangs on the selected one: %s" % st)
    d.select_point("C")
    d.drag_point("C", 5.0, -2.0)
    st_c = TE.get(d.asm, d.result["sources"]["C"]["path"])
    check(close(d.result["points"]["C"][1], -0.5) and st_c["dz"] == "-t", "drag of C keeps dz = -t (a dependency): %s" % st_c)
    d.undo()
    d.undo()
    check("P2" not in d.result["points"], "undo")
    d.redo()
    check("P2" in d.result["points"], "redo")
    d.set_tool("shape")
    for nm_ in ("A", "B", "P2"):
        d.canvas_click(*d.result["points"][nm_])
    d.canvas_click(*d.result["points"]["A"])
    names = [s["name"] for s in d.result["shapes"]]
    check(len(names) == 3, "shape tool closes on the first point: %s" % names)
    d.set_mode("check")
    check(d.mode == "check" and len(d.case_results) == len(TE.get_cases(d.asm)), "check mode runs the cases")
    d.set_mode("build")
    d.save()
    check(json.loads(tpl.AssemblyData) == d.asm and not d.dirty, "saved to the object")
    d.dirty = False
    d.close()
except Exception as e:
    import traceback
    traceback.print_exc()
    check(False, "designer: %s" % e)

print("")
if failures:
    print("%d FAILURE(S)" % len(failures))
    sys.stdout.flush()
    sys.exit(1)
print("ALL CHECKS PASSED")
sys.stdout.flush()
