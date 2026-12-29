# -*- coding: utf-8 -*-
# The drawing of a section template: constraints, dimensions, booleans, the
# Python text, the "Drawing" node and solids with openings.
#   freecadcmd tests/smoke_sketch.py
import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import FreeCAD as App

from InfraSolids import Assembly as AS
from InfraSolids import GraphEdit as GE
from InfraSolids import Sketch as SK

FAILS = []


def check(ok, what):
    if not ok:
        FAILS.append(what)
        print("FAIL: " + what)


def near(a, b, tol=1e-4):
    return abs(a - b) <= tol


def box(sk, x0, z0, x1, z1, name="Body"):
    ids = []
    for n, z in ((x0, z0), (x1, z0), (x1, z1), (x0, z1)):
        sk, pid = SK.add_point(sk, n, z)
        ids.append(pid)
    sk, name = SK.add_polygon(sk, ids, name=name)
    return sk, name, ids


def error(fn):
    try:
        fn()
    except SK.SketchError as e:
        return str(e)
    return ""


print("[1] constraints and dimensions")
sk, body, (a, b, c, d) = box(SK.empty(), 0.1, 0.02, 2.2, 1.1)
for kind, refs in (("horizontal", [a, b]), ("vertical", [b, c]), ("horizontal", [c, d]),
                   ("vertical", [d, a])):
    sk, _cid = SK.add_constraint(sk, kind, refs)
sk, _ = SK.add_constraint(sk, "dist_n", ["O", a], 0.0)
sk, _ = SK.add_constraint(sk, "dist_z", ["O", a], 0.0)
env = {"width": 3.0, "height": 1.5}
sk, cw = SK.add_constraint(sk, "distance", [a, b], "width", name="w", env=env)
sk, ch = SK.add_constraint(sk, "distance", [b, c], "height", env=env)
sol = SK.solve(sk, env, want_dof=True)
check(not sol.bad and sol.dof == 0, "a fully dimensioned box: dof %s bad %s" % (sol.dof, sol.bad))
check(near(sol.pos[c][0], 3.0) and near(sol.pos[c][1], 1.5), "corner of the box %s" % (sol.pos[c],))
sol = SK.solve(sk, {"width": 5.0, "height": 0.4})
check(near(sol.pos[c][0], 5.0) and near(sol.pos[c][1], 0.4), "the box follows the parameters")
sol = SK.solve(sk, env, {"w": 4.0})
check(near(sol.pos[b][0], 4.0), "a named dimension can be overridden")
check("contradicts" in error(lambda: SK.add_constraint(sk, "distance", [a, c], 99.0, env=env)),
      "a contradicting dimension is refused")
moved = SK.move_points(sk, {c: (9.0, 9.0)}, env)
check(near(moved["points"][c]["n"], 3.0), "dragging cannot break the dimensions")

free, _b, (a2, b2, c2, _d2) = box(SK.empty(), 0, 0, 2, 1)
free, _ = SK.add_constraint(free, "horizontal", [a2, b2])
moved = SK.move_points(free, {b2: (3.0, 0.5)})
check(near(moved["points"][b2]["n"], 3.0, 1e-3) and
      near(moved["points"][a2]["z"], moved["points"][b2]["z"]), "drag keeps the line horizontal")
check(near(moved["points"][c2]["n"], 2.0, 1e-3), "points that are not concerned stay")
for kind in ("parallel", "perpendicular", "equal"):
    s2, _ = SK.add_constraint(free, kind, [a2, b2, b2, c2] if kind != "parallel"
                              else [a2, b2, _d2, c2])
    check(not SK.solve(s2).bad, "constraint %s" % kind)
s2, _ = SK.add_constraint(free, "slope", [b2, c2], 2.0)
p = s2["points"]
check(near((p[c2]["z"] - p[b2]["z"]) / (p[c2]["n"] - p[b2]["n"]), 2.0), "slope")
s2, _ = SK.add_constraint(free, "angle", [a2, _d2], 60.0)
p = s2["points"]
check(near(math.degrees(math.atan2(p[_d2]["z"] - p[a2]["z"], p[_d2]["n"] - p[a2]["n"])), 60.0),
      "angle")

print("[2] booleans, arcs, placement")
sk2, _n, _i = box(sk, 0.5, 0.25, 1.0, 0.75, "Hole")
sk2 = SK.add_boolean(sk2, "subtract", "Body", ["Hole"])
_s, made, _named = SK.shapes(sk2, env)
check(len(made) == 1 and len(made[0]["holes"]) == 1, "subtraction leaves a hole")
area = abs(AS.polygon_area(made[0]["points"])) - abs(AS.polygon_area(made[0]["holes"][0]))
check(near(area, 4.5 - 0.25), "area after subtraction %s" % area)
for op, want, count in (("union", 4.75, 1), ("intersect", 0.25, 1), ("exclude", 4.5, 2)):
    s3, _n, _i = box(sk, 2.5, 0.5, 3.5, 1.0, "Other")       # overlaps by 0.25 m2
    s3 = SK.add_boolean(s3, op, "Body", ["Other"])
    _s, made, _named = SK.shapes(s3, env)
    total = sum(abs(AS.polygon_area(m["points"])) - sum(abs(AS.polygon_area(h)) for h in m["holes"])
                for m in made)
    check(near(total, want) and len(made) == count, "%s: area %s, %d pieces" % (op, total, len(made)))
s3, cen = SK.add_point(SK.empty(), 1.0, 1.0)
s3, rn = SK.add_circle(s3, cen, 0.5)
s3, rc = SK.add_constraint(s3, "radius", [rn], "r", env={"r": 0.8})
_s, made, _named = SK.shapes(s3, {"r": 0.3})
check(near(max(p[0] for p in made[0]["points"]), 1.3), "circle radius from a parameter")
arc = SK.set_arc(SK.normalized(sk), body, 0, (1.5, -0.5))
_s, made, _named = SK.shapes(arc, env)
check(len(made[0]["points"]) > 10, "an arc segment is drawn as chords")
placed = SK.set_figure(sk, body, "dn", "width / 2")
_s, made, _named = SK.shapes(placed, env)
check(near(min(p[0] for p in made[0]["points"]), 1.5), "placement by an expression")
turned, dropped = SK.transform(free, figures=["Body"], angle=30.0)
check(dropped == 1 and not turned["constraints"], "a turn drops the horizontal constraint")
gone = SK.delete(sk2, figures=["Hole"])
check(SK.figure_names(gone) == ["Body"] and not gone["booleans"] and len(gone["points"]) == 4,
      "deleting a figure removes its points and the operation")

print("[3] the drawing as Python text")
text = SK.to_python(sk2)
back = SK.from_python(text)
check(SK.signature(back) == SK.signature(SK.from_python(SK.to_python(back))), "text round trip")
_s, m1, _n1 = SK.shapes(sk2, env)
_s, m2, _n2 = SK.shapes(back, env)
check([m["points"] for m in m1] == [m["points"] for m in m2], "the text gives the same geometry")
for bad in ("import os", "s.point('p1', __import__('os'), 0)", "open('x', 'w')",
            "x = 1", "s.polygon('A', ['p1'], closed=True, hack=1)"):
    check(error(lambda: SK.from_python(bad)), "refused: %s" % bad)

print("[4] the Drawing node of a graph template")
asm = GE.new_template()
asm["params"] = {"width": {"value": 3.0, "min": 2.0, "max": 4.0, "desc": ""},
                 "height": 1.5}
asm["sketch"] = sk2
GE.sync_sketch_node(asm)
r = AS.evaluate(asm, {"s": 0.0, "grade": 0.0, "z": 0.0})
check(not r["errors"] and len(r["shapes"]) == 1 and r["shapes"][0]["holes"], "node result %s" % r["errors"])
r = AS.evaluate(asm, {}, {"width": 4.0})
check(near(max(p[0] for p in r["shapes"][0]["points"]), 4.0), "test value of a parameter")
ren = GE.rename_param(asm, "width", "b_w")
check(not AS.evaluate(ren, {})["errors"], "renaming a parameter follows into the drawing")
nid = next(n["id"] for n in asm["graph"]["nodes"] if n["type"] == "sketch")
a3, num = GE.add_node(asm, None, "number", values={}, fields={"value": 3.6})
a3 = GE.connect(a3, None, num, "v", nid, "w")
r = AS.evaluate(a3, {})
check(near(max(p[0] for p in r["shapes"][0]["points"]), 3.6), "a wire drives a dimension")
a4 = GE.set_target(asm, "ground", "surface", -2.0)
a4["sketch"], top = SK.add_point(a4["sketch"], 5.0, 0.0, name="Toe")
a4["sketch"]["constraints"].append({"id": "c90", "type": "on_target", "refs": [top],
                                    "value": "ground"})
GE.sync_sketch_node(a4)
r = AS.evaluate(a4, {"targets": {"ground": lambda n: -n / 10.0}})
check(near(r["points"]["Toe"][1], -0.5, 1e-3), "a point on a target surface %s" % (r["points"],))
check(near(AS.evaluate(a4, {})["points"]["Toe"][1], -2.0, 1e-3), "target default")
a5 = GE.new_template()
a5["sketch"] = SK.empty()
GE.sync_sketch_node(a5)
check(not a5["graph"]["nodes"], "no node without a drawing")

print("[5] solids with openings")
from InfraAlignment.InfraAlignmentFeature import make_infra_alignment
from InfraProfile.ProfileFeature import make_profile
from InfraSolids import SectionTemplate as ST
from InfraSolids import SolidFeatures as SF

doc = App.newDocument("sk")
al = make_infra_alignment("Axis")
al.Points = [App.Vector(0, 0, 0), App.Vector(100, 0, 0)]
doc.recompute()
prof = make_profile(al, "P1")
prof.PVIPoints = [App.Vector(0, 10, 0), App.Vector(100, 10, 0)]
doc.recompute()
asm["sketch"] = SK.set_figure(asm["sketch"], "Body", "fill", "Concrete")
tpl = ST.make_template(doc, "T", asm)
doc.recompute()
obj = SF.make_profile_solid(prof, [(0, 0), (1, 0), (1, 1)], "S")
obj.Template = tpl
obj.Step = 25.0
doc.recompute()
info = json.loads(obj.ShapeInfo or "[]")
vol = sum(i["volume"] for i in info)
check(not obj.BuildProblems and near(vol, 425.0, 0.5), "lofted volume with a hole %s %s"
      % (vol, obj.BuildProblems))
check(obj.Shape.isValid(), "valid solid")

# pieces as rigid copies keep the opening
a6 = json.loads(json.dumps(asm))
a6, lay = GE.add_node(a6, None, "layout", values={"length": 10.0, "step": 20.0},
                      fields={"copies": "yes"})
nid = next(n["id"] for n in a6["graph"]["nodes"] if n["type"] == "sketch")
a6 = GE.connect(a6, None, lay, "layout", nid, "along")
tpl.AssemblyData = json.dumps(a6)
doc.recompute()
info = json.loads(obj.ShapeInfo or "[]")
vol = sum(i["volume"] for i in info)
check(len(info) == 5 and near(vol, 212.5, 0.5), "rigid pieces with a hole %s %d" % (vol, len(info)))

print("[6] tangent, fillet")
from InfraSolids import SketchTools as ST2
from InfraSolids import SketchImport as SI

t, c0 = SK.add_point(SK.empty(), 0.0, 1.3)
t, rn = SK.add_circle(t, c0, 1.0)
t, p1 = SK.add_point(t, -2.0, 0.0)
t, p2 = SK.add_point(t, 2.0, 0.0)
t, _ln = SK.add_polygon(t, [p1, p2], closed=False)
t, _ = SK.add_constraint(t, "tangent", [p1, p2], circle=rn)
line_z = 0.5 * (t["points"][p1]["z"] + t["points"][p2]["z"])
dist = abs(t["points"][c0]["z"] - line_z)
check(near(dist, t["figures"][0]["radius"], 1e-3), "a line tangent to a circle %s" % dist)
check(SK.signature(SK.from_python(SK.to_python(t))["constraints"]) ==
      SK.signature(t["constraints"]), "tangent in the text")

f, _n, ids = box(SK.empty(), 0.0, 0.0, 3.0, 2.0)
for kind, refs in (("horizontal", [ids[0], ids[1]]), ("vertical", [ids[1], ids[2]]),
                   ("horizontal", [ids[2], ids[3]]), ("vertical", [ids[3], ids[0]])):
    f, _ = SK.add_constraint(f, kind, refs)
f, _ = SK.add_constraint(f, "distance", [ids[0], ids[1]], 3.0)
f, _ = SK.add_constraint(f, "distance", [ids[1], ids[2]], 2.0)
f = ST2.fillet(f, ids[1], "r", env={"r": 0.5})
sol, made, _named = SK.shapes(f, {"r": 0.5})
area = abs(AS.polygon_area(made[0]["points"]))
want = 6.0 - (1 - math.pi / 4) * 0.25
check(not sol.bad and near(area, want, 2e-3), "rounded corner: area %s %s" % (area, want))
sol, made, _named = SK.shapes(f, {"r": 0.8})
area = abs(AS.polygon_area(made[0]["points"]))
check(not sol.bad and near(area, 6.0 - (1 - math.pi / 4) * 0.64, 6e-3),
      "the radius follows its parameter: %s %s" % (area, sol.bad))
for start in (0, 2, 3):
    g, _n, ids = box(SK.empty(), 0.0, 0.0, 3.0, 2.0)
    g = ST2.fillet(g, ids[start], 0.5)
    _s, made, _named = SK.shapes(g)
    check(near(abs(AS.polygon_area(made[0]["points"])), want, 2e-3), "fillet of corner %d" % start)
check("fit" in error(lambda: ST2.fillet(sk, a, 9.0, env=env)), "a radius that does not fit")

for start in (0, 1, 2):
    g, _n, ids = box(SK.empty(), 0.0, 0.0, 3.0, 2.0)
    g = ST2.chamfer(g, ids[start], 0.5)
    sol, made, _named = SK.shapes(g)
    check(not sol.bad and near(abs(AS.polygon_area(made[0]["points"])), 6.0 - 0.125, 2e-3),
          "chamfer of corner %d" % start)
g, _n, ids = box(SK.empty(), 0.0, 0.0, 3.0, 2.0)
g = ST2.chamfer(g, ids[1], "c", 0.4, env={"c": 0.5})
sol = SK.solve(g, {"c": 0.8})       # the box is free: measure from the corner
cut = g["figures"][0]["points"][1:3]
legs = tuple(math.dist(sol.pos[ids[1]], sol.pos[p]) for p in cut)
check(not sol.bad and near(legs[0], 0.8, 2e-3) and near(legs[1], 0.4, 2e-3),
      "two distances, one follows its parameter %s" % (legs,))
g, _n, ids = box(SK.empty(), 0.0, 0.0, 3.0, 2.0)
check("fit" in error(lambda: ST2.chamfer(g, ids[1], 9.0)), "a chamfer that does not fit")

print("[7] trim and snaps")
g, _n, _i = box(SK.empty(), 0.0, 0.0, 2.0, 2.0, "A")
g, _n, _i = box(g, 1.0, 1.0, 3.0, 3.0, "B")
for at in ((2.0, 1.5), (1.5, 2.0), (1.5, 1.0), (1.0, 1.5)):     # inner pieces
    c = next(c for c in ST2.curves(g) if c.holds(at))
    g = ST2.trim(g, c.figure, c.seg, at)
_s, made, _named = SK.shapes(g)
check(len(made) == 1 and made[0]["kind"] == "Solid" and
      near(abs(AS.polygon_area(made[0]["points"])), 7.0),
      "two boxes trimmed to one outline %s" % [(m["kind"], len(m["points"])) for m in made])
g, _n, _i = box(SK.empty(), 0.0, 0.0, 2.0, 2.0, "A")
g, c0 = SK.add_point(g, 1.0, 2.0)
g, rn = SK.add_circle(g, c0, 0.5)
g = ST2.trim(g, rn, None, (1.0, 1.5))      # the lower half of the circle
g = ST2.trim(g, "A", 2, (1.0, 2.0))        # the side inside it
_s, made, _named = SK.shapes(g)
check(len(made) == 1 and made[0]["kind"] == "Solid" and
      near(abs(AS.polygon_area(made[0]["points"])), 4.0 + math.pi / 8, 3e-3),
      "a bump made by trimming %s" % [(m["kind"], abs(AS.polygon_area(m["points"]))) for m in made])
g, _n, _i = box(SK.empty(), 0.0, 0.0, 2.0, 2.0, "A")
g = ST2.trim(g, "A", 0, (1.0, 0.0))
_s, made, _named = SK.shapes(g)
check(len(made) == 1 and made[0]["kind"] == "Surface" and len(made[0]["points"]) == 4,
      "a side with no crossings goes whole")

g, _n, _i = box(SK.empty(), 0.0, 0.0, 2.0, 1.0)
got = ST2.snap(g, 1.02, 0.01, 0.1)
check(got and got[0] == "middle" and near(got[1][0], 1.0), "snap to the middle %s" % (got,))
got = ST2.snap(g, 0.4, 0.03, 0.1)
check(got and got[0] == "on" and near(got[1][1], 0.0), "snap to a line")
g, c0 = SK.add_point(g, 1.0, 1.0)
g, rn = SK.add_circle(g, c0, 0.5)
got = ST2.snap(g, 1.52, 1.02, 0.1)
check(got and got[0] == "crossing" and near(got[1][0], 1.5), "snap to a crossing %s" % (got,))
check(ST2.snap(g, 5.0, 5.0, 0.1) is None, "nothing to snap to")

print("[8] import of a Sketcher sketch")
import Part
import Sketcher

sdoc = App.newDocument("skimp")
obj = sdoc.addObject("Sketcher::SketchObject", "Wall")
V = App.Vector
corners = [V(0, 0, 0), V(3000, 0, 0), V(3000, 1500, 0), V(0, 1500, 0)]
for i in range(4):
    obj.addGeometry(Part.LineSegment(corners[i], corners[(i + 1) % 4]), False)
for i in range(4):
    obj.addConstraint(Sketcher.Constraint("Coincident", i, 2, (i + 1) % 4, 1))
obj.addConstraint(Sketcher.Constraint("Horizontal", 0))
obj.addConstraint(Sketcher.Constraint("Vertical", 1))
obj.addConstraint(Sketcher.Constraint("Horizontal", 2))
obj.addConstraint(Sketcher.Constraint("Vertical", 3))
obj.addConstraint(Sketcher.Constraint("Coincident", 0, 1, -1, 1))
w = obj.addConstraint(Sketcher.Constraint("DistanceX", 0, 1, 0, 2, 3000))
obj.renameConstraint(w, "width")
h = obj.addConstraint(Sketcher.Constraint("DistanceY", 1, 1, 1, 2, 1500))
obj.renameConstraint(h, "height")
hole = obj.addGeometry(Part.Circle(V(1500, 750, 0), V(0, 0, 1), 300), False)
obj.addConstraint(Sketcher.Constraint("Radius", hole, 300))
obj.addGeometry(Part.LineSegment(V(0, -500, 0), V(100, -900, 0)), True)    # construction
sdoc.recompute()
env = {}
got, params, report = SI.read(obj, SK.empty(), {}, SI.MM, env)
check(report["params"] == ["width", "height"] and near(params["width"], 3.0), "parameters %s" % report)
check(len(got["figures"]) == 2, "a rectangle and a circle %s" % SK.figure_names(got))
_s, made, _named = SK.shapes(got, params)
sizes = sorted(round(abs(AS.polygon_area(m["points"])), 2) for m in made)
check(len(made) == 1 and len(made[0]["holes"]) == 1 and sizes == [4.5],
      "the inner circle is an opening %s" % sizes)
sol, made, _named = SK.shapes(got, {"width": 4.0, "height": 1.5})
wall = next(m for m in made if m["name"] == "Wall")
check(not sol.bad and near(max(p[0] for p in wall["points"]),
      4.0), "the imported width drives the drawing")

# a sketch with fillets: tangent arcs
obj2 = sdoc.addObject("Sketcher::SketchObject", "Arch")
obj2.addGeometry(Part.LineSegment(V(0, 0, 0), V(1000, 0, 0)), False)
obj2.addGeometry(Part.ArcOfCircle(Part.Circle(V(1000, 500, 0), V(0, 0, 1), 500),
                                  -math.pi / 2, math.pi / 2), False)
obj2.addGeometry(Part.LineSegment(V(1000, 1000, 0), V(0, 1000, 0)), False)
obj2.addGeometry(Part.LineSegment(V(0, 1000, 0), V(0, 0, 0)), False)
obj2.addConstraint(Sketcher.Constraint("Tangent", 0, 2, 1, 1))
sdoc.recompute()
got, params, report = SI.read(obj2, SK.empty(), {}, SI.MM, {})
_s, made, _named = SK.shapes(got)
area = abs(AS.polygon_area(made[0]["points"]))
check(len(made) == 1 and near(area, 1.0 + math.pi / 8, 3e-3), "outline with an arc %s %s" % (area, report))

if FAILS:
    print("FAILURES: %d" % len(FAILS))
    sys.stdout.flush()
    sys.exit(1)
print("ALL CHECKS PASSED")
