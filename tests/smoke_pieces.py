# -*- coding: utf-8 -*-
# Rigid copies of repeated pieces, detaching pieces into independent solids.
import sys, os, json, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import FreeCAD as App
from InfraAlignment.InfraAlignmentFeature import make_infra_alignment
from InfraProfile.ProfileFeature import make_profile
from InfraSolids import SectionTemplate as ST, GraphEdit as GE, Detach as DT
from InfraSolids import SolidFeatures as SF
from InfraSolids.SolidFeatures import make_profile_solid

V = App.Vector
fails = []


def check(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        fails.append(msg)


doc = App.newDocument("Pieces")
ax = make_infra_alignment("A", "Alignment")
ax.Points = [V(0, 0, 0), V(60, 0, 0), V(120, 30, 0), V(200, 30, 0)]
ax.CurveParams = json.dumps({"1": {"type": "Arc", "radius": 150.0}})
doc.recompute()
L = float(ax.TotalLength)
pr = make_profile(ax, "P")
pr.PVIPoints = [V(0, 100, 0), V(L, 103, 0)]
doc.recompute()


def build(copies):
    a = GE.example_tunnel()
    for n in a["graph"]["nodes"]:
        if n["type"] == "layout":
            n["fields"]["copies"] = copies
    t = ST.make_template(doc, label="T" + copies)
    t.AssemblyData = json.dumps(a)
    doc.recompute()
    so = make_profile_solid(pr, [], name="TS" + copies, step=5.0)
    so.Template = t
    so.LimitRange, so.FromStation, so.ToStation = True, 0.0, 30.0
    doc.recompute()
    return so


a, b = build("no"), build("yes")
ia, ib = json.loads(a.ShapeInfo), json.loads(b.ShapeInfo)
check(len(ia) == len(ib) and len(ib) > 10, "same number of parts (%d / %d)" % (len(ia), len(ib)))
check(abs(float(a.Volume3D) - float(b.Volume3D)) < 0.01 * float(a.Volume3D),
      "volume of copies close to the lofted one (%.1f / %.1f)" % (float(a.Volume3D), float(b.Volume3D)))
check(b.Shape.isValid() and not list(b.BuildProblems), "copies valid, no problems")
check(all("piece" in x for x in ib if x["name"].startswith("Segment")), "pieces numbered")

rows = DT.piece_table(b)
check(len(rows) >= 5 and rows[0]["count"] == 6, "piece table: %d rings of 6 segments" % len(rows))
before = len(b.Shape.Solids)
made = DT.detach(b, [1, 2])
check(len(made) == 12, "12 independent solids made")
check(len(b.Shape.Solids) == before - 12, "template solid skips them")
check(all(not m.Shape.isNull() and m.Shape.isValid() and m.Shape.Volume > 0 for m in made),
      "detached solids valid")
check(float(b.Volume3D) < float(a.Volume3D), "volume dropped by the detached rings")
rest = DT.excluded_table(b)
check([r["piece"] for r in rest] == [1, 2], "excluded table")

path = os.path.join(tempfile.gettempdir(), "smoke_pieces.FCStd")
doc.saveAs(path)
name, vol = b.Name, float(b.Volume3D)
App.closeDocument(doc.Name)
doc = App.openDocument(path)
b = doc.getObject(name)
doc.recompute()
check(abs(float(b.Volume3D) - vol) < 1e-6 and len(DT.excluded_table(b)) == 2, "save + reopen keeps the exclusion")

n = DT.restore(b, [1])
check(n == 6 and [r["piece"] for r in DT.excluded_table(b)] == [2], "restore one ring")
check(len(b.Shape.Solids) == before - 6, "ring 1 built again")
# faces -> pieces
ring3 = [s for s, it in zip(b.Shape.childShapes(), json.loads(b.ShapeInfo)) if it.get("piece") == 3][0]
face_no = [i + 1 for i, f in enumerate(b.Shape.Faces) if f.isSame(ring3.Faces[0])][0]
check(DT.pieces_of_faces(b, ["Face%d" % face_no]) == [3], "picked face -> piece 3")
check(DT.in_range(b, 0.0, 3.0), "pieces in a station range")

b.Profile.ProfileKind = "Polyline"
doc.recompute()
check(any("Function" in p for p in b.BuildProblems), "Polyline profile: reason in BuildProblems")
print("ALL CHECKS PASSED" if not fails else "FAILED: %s" % fails)
sys.stdout.flush()
if fails:
    sys.exit(1)
