# -*- coding: utf-8 -*-
# Smoke test: deleted figures (InfraAlignment/Gaps.py, AlignmentGaps.py and
# the profile side). Run: freecadcmd.exe C:/FreeCAD_Mod/infrastructure/tests/smoke_gaps.py

import json
import sys

sys.path.insert(0, r"C:\FreeCAD_Mod\infrastructure")

import FreeCAD as App
from FreeCAD import Vector

from InfraAlignment import Gaps as GP
from InfraAlignment import AlignmentGaps as AG
from InfraAlignment.AlignmentElements import (
    build_elements_with_curves, deserialize_elements, LineElement, ArcElement)
from InfraAlignment.InfraAlignmentFeature import make_infra_alignment
from InfraProfile import ProfileGeometry as G
from InfraProfile.ProfileFeature import make_profile

failures = []


def check(cond, msg):
    if not cond:
        failures.append(msg)
        print("FAIL: " + msg)


print("[1] index bookkeeping")
check(GP.gaps_after_insert([1, 3], 2) == [1, 2, 4], "insert splits a gap segment: %s" % GP.gaps_after_insert([1, 3], 2))
check(GP.gaps_after_insert([1], 5) == [1], "insert after: unchanged")
check(GP.gaps_after_delete([0, 3], 2) == [0, 2], "delete shifts later gaps: %s" % GP.gaps_after_delete([0, 3], 2))
check(GP.gaps_after_delete([1, 2], 2) == [1], "delete merges the two segments: %s" % GP.gaps_after_delete([1, 2], 2))

print("[2] plan: delete a straight")
pts = [(0, 0), (100, 0), (200, 0), (300, 100), (400, 100)]
cur = {"3": {"type": "Arc", "radius": 80.0}}
els = build_elements_with_curves([Vector(x, y, 0) for x, y in pts], cur)
k = [i for i, e in enumerate(els) if isinstance(e, LineElement) and abs(e.start_pt.x - 100) < 1e-6][0]
res = GP.delete_figure(els, k, pts, cur, [])
check(res is not None and res[2] == [1], "gap on segment 1: %s" % (res and res[2]))
els2 = GP.drop_gap_lines(build_elements_with_curves([Vector(x, y, 0) for x, y in pts], cur), pts, [1])
pieces = GP.chain_pieces(els2)
check(len(pieces) == 2, "two pieces (%d)" % len(pieces))
check(abs(pieces[0][-1].point_at(pieces[0][-1].length).x - 100) < 1e-6 and abs(pieces[1][0].point_at(0).x - 200) < 1e-6, "gap between x=100 and x=200")
check(abs(els2[0].station_start) < 1e-9 and abs(els2[1].station_start - els2[0].length) < 1e-6, "stations restamped without the gap")

print("[3] plan: delete an arc")
arc_i = [i for i, e in enumerate(els) if isinstance(e, ArcElement)][0]
a0 = els[arc_i].point_at(0)
a1 = els[arc_i].point_at(els[arc_i].length)
p2, c2, g2 = GP.delete_figure(els, arc_i, pts, cur, [])
check(len(p2) == len(pts) + 1 and not c2 and g2 == [3], "vertex replaced by arc start / end with a gap: pts=%d curves=%s gaps=%s" % (len(p2), c2, g2))
check(abs(p2[3][0] - a0.x) < 1e-6 and abs(p2[4][0] - a1.x) < 1e-6, "new points are the arc ends")
els3 = GP.drop_gap_lines(build_elements_with_curves([Vector(x, y, 0) for x, y in p2], c2), p2, g2)
check(len(GP.chain_pieces(els3)) == 2, "arc removed -> two pieces")

print("[4] split into parts")
parts = GP.split_parts(pts, {"2": {"type": "Arc", "radius": 50.0}, "3": {"type": "Arc", "radius": 70.0}}, [1])
check(len(parts) == 2 and len(parts[0][0]) == 2 and len(parts[1][0]) == 3, "parts %s" % [len(p[0]) for p in parts])
check(parts[1][1] == {"1": {"type": "Arc", "radius": 70.0}} and parts[0][1] == {}, "curves follow their vertex, ends lose theirs: %s" % [p[1] for p in parts])

print("[5] alignment object: delete, close, split")
doc = App.newDocument("GapSmoke")
ax = make_infra_alignment("Ax", "Alignment")
ax.Points = [Vector(x, y, 0) for x, y in pts]
ax.CurveParams = json.dumps(cur)
doc.recompute()
L0 = float(ax.TotalLength)
els_o = deserialize_elements(ax.Elements)
k = [i for i, e in enumerate(els_o) if isinstance(e, LineElement) and abs(e.start_pt.x - 100) < 1e-6][0]
check(AG.delete_figure(ax, k), "figure deleted")
check(AG.gaps(ax) == [1] and AG.part_count(ax) == 2, "one gap, two parts")
check(float(ax.TotalLength) < L0 - 99.0, "length shrank by the straight (%.1f -> %.1f)" % (L0, float(ax.TotalLength)))
check(len(ax.Shape.Wires) == 2, "shape has one wire per part")
links = AG.gap_links(ax)
check(len(links) == 1 and links[0][2] == 1 and abs(links[0][0][0] - 100) < 1e-6, "gap link for drawing: %s" % links)
AG.close_gap(ax, 1)
check(not AG.gaps(ax) and abs(float(ax.TotalLength) - L0) < 1e-6, "closing the gap restores the alignment")

from CrossSection.CrossSectionFeature import make_cross_section
from CoordinateManager.CoordinateManager import CoordinateManager
els_o = deserialize_elements(ax.Elements)
k = [i for i, e in enumerate(els_o) if isinstance(e, LineElement) and abs(e.start_pt.x - 100) < 1e-6][0]
AG.delete_figure(ax, k)
sec = make_cross_section(ax, 130.0, 0.0, "S")
doc.recompute()
world = CoordinateManager(ax).point_on_axis(float(sec.Station))
created = AG.split_at_gaps(ax)
check(len(created) == 1 and not AG.gaps(ax), "split into 2 alignments")
check(len(ax.Points) == 2 and len(created[0].Points) == 3, "points divided")
check(abs(float(created[0].StartStation)) < 1e-9, "own stationing")
check(created[0].Label.endswith("(2)"), "label " + created[0].Label)
check(sec.ParentAlignment.Name == created[0].Name, "section moved to the part it lies on")
w2 = CoordinateManager(created[0]).point_on_axis(float(sec.Station))
check((w2 - world).Length < 0.05, "section is still at the same place")

print("[6] reverse keeps gaps in place")
ax2 = make_infra_alignment("Ax2", "Alignment")
ax2.Points = [Vector(x, y, 0) for x, y in pts]
doc.recompute()
ax2.Gaps = json.dumps([0])
from InfraAlignment import AlignmentTransform as T
T.reverse_data(ax2)
check(json.loads(ax2.Gaps) == [3], "gap 0 of 5 points is gap 3 after reversing: %s" % ax2.Gaps)

print("[7] profile: gaps")
prof = make_profile(ax2, "P")
pv = [(0, 10.0), (100, 12.0), (200, 11.0), (300, 13.0)]
chain = G.build_profile_chain(pv, {"1": {"type": "Parabola", "length": 40.0}}, gaps=[1])
pcs = GP.chain_pieces(chain)
check(len(pcs) == 2, "profile chain has a break (%d pieces)" % len(pcs))
check(any(isinstance(e, G.ParabolaElement) for e in pcs[0]), "the curve at the gap stays")
chain_full = G.build_profile_chain(pv, {"1": {"type": "Parabola", "length": 40.0}})
idx = [i for i, e in enumerate(chain_full) if isinstance(e, G.ParabolaElement)][0]
res = GP.delete_figure(chain_full, idx, pv, {"1": {"type": "Parabola", "length": 40.0}}, [])
check(res is not None and len(res[0]) == 5 and res[2] == [1] and not res[1], "deleting the parabola: ends become points, gap between: %s" % (res,))
prof.PVIPoints = [Vector(s, z, 0) for s, z in pv]
prof.PVIGaps = json.dumps([1])
doc.recompute()
check(len(prof.Shape.Wires) == 2, "profile 3D shape is two wires")
sp = G.sample_pieces(prof.Proxy.chain(prof))
check(len(sp) == 2, "two sampled pieces")
pv2 = [(0, 10.0), (100, 12.0), (200, 11.0), (300, 13.0), (400, 13.0)]
ch = G.build_profile_chain(pv2, {"1": {"type": "Parabola", "length": 40.0}, "3": {"type": "Arc", "radius": 3000.0}})
arcs = [e for e in ch if isinstance(e, ArcElement)]
check(arcs and arcs[0].pi_index == 3, "arc pi_index is the original PVI index (%s)" % (arcs[0].pi_index if arcs else None))

print("[8] a deleted figure takes its points with it")
three = [(0, 0), (100, 0), (200, 0)]
els = build_elements_with_curves([Vector(x, y, 0) for x, y in three], {})
p1, c1, g1 = GP.delete_figure(els, 0, three, {}, [])
check(p1 == [(100, 0), (200, 0)] and g1 == [], "first straight deleted: its start point goes, no gap: %s %s" % (p1, g1))
els = build_elements_with_curves([Vector(x, y, 0) for x, y in three], {})
p2, c2, g2 = GP.delete_figure(els, 1, three, {}, [])
check(p2 == [(0, 0), (100, 0)] and g2 == [], "last straight deleted: its end point goes")
four = [(0, 0), (100, 0), (200, 0), (300, 0)]
els = build_elements_with_curves([Vector(x, y, 0) for x, y in four], {})
p3, c3, g3 = GP.delete_figure(els, 1, four, {}, [])
check(len(p3) == 4 and g3 == [1], "middle straight: points stay (neighbours use them), gap")
# delete everything one figure at a time
pts_now, cur_now, gaps_now = list(four), {}, []
for _ in range(10):
    if not pts_now:
        break
    els = GP.drop_gap_lines(build_elements_with_curves([Vector(x, y, 0) for x, y in pts_now], cur_now), pts_now, gaps_now) if len(pts_now) >= 2 else []
    if not els:
        break
    pts_now, cur_now, gaps_now = GP.delete_figure(els, 0, pts_now, cur_now, gaps_now)
check(pts_now == [] and not gaps_now, "deleting all figures leaves nothing: %s %s" % (pts_now, gaps_now))
# an arc between two straights, delete the arc: points of the arc go, straights keep theirs
pa = [(0, 0), (100, 0), (200, 100), (300, 100)]
ca = {"1": {"type": "Arc", "radius": 60.0}}
els = build_elements_with_curves([Vector(x, y, 0) for x, y in pa], ca)
ai = [i for i, e in enumerate(els) if isinstance(e, ArcElement)][0]
p4, c4, g4 = GP.delete_figure(els, ai, pa, ca, [])
check(len(p4) == 5 and g4 == [1] and not c4, "arc deleted between two straights: gap %s" % g4)

print("[9] alignment object: clear")
ax3 = make_infra_alignment("Ax3", "Alignment")
ax3.Points = [Vector(x, y, 0) for x, y in pa]
ax3.StartStation = 500.0
doc.recompute()
AG.clear(ax3)
check(len(ax3.Points) == 0 and not AG.gaps(ax3) and float(ax3.TotalLength) == 0.0, "cleared")
check(abs(float(ax3.StartStation) - 500.0) < 1e-9, "start station kept")
ax3.Points = [Vector(0, 0, 0), Vector(50, 0, 0)]
doc.recompute()
check(abs(float(ax3.TotalLength) - 50.0) < 1e-6, "stations rebuilt from the new geometry")

print("[10] arc built by the construction tools: no leftover points")
from InfraAlignment import AlignmentConstruction as C
info = C.tangent_arc((100, 0), (1, 0), (180, 70))
cp, cc = C.append_arc([(0, 0, 0), (100, 0, 0)], {}, info)
pc = [(x, y) for x, y, _z in cp]
els = build_elements_with_curves([Vector(x, y, 0) for x, y in pc], cc)
ai = [i for i, e in enumerate(els) if isinstance(e, ArcElement)][0]
q, qc, qg = GP.delete_figure(els, ai, pc, cc, [])
check(len(q) == 2 and not qc and not qg, "deleting the arc leaves only the straight's points: %s gaps %s" % (q, qg))
els = build_elements_with_curves([Vector(x, y, 0) for x, y in q], qc)
q2, qc2, qg2 = GP.delete_figure(els, 0, q, qc, qg)
check(q2 == [] and not qg2, "then deleting the straight leaves nothing, no stray points: %s" % q2)
# arc in the middle with straights on both sides, then everything else
pm = [(0, 0), (100, 0), (200, 100), (300, 100)]
cm_ = {"1": {"type": "Arc", "radius": 60.0}}
els = build_elements_with_curves([Vector(x, y, 0) for x, y in pm], cm_)
ai = [i for i, e in enumerate(els) if isinstance(e, ArcElement)][0]
q, qc, qg = GP.delete_figure(els, ai, pm, cm_, [])
for _ in range(6):
    if not q:
        break
    els = GP.drop_gap_lines(build_elements_with_curves([Vector(x, y, 0) for x, y in q], qc), q, qg) if len(q) >= 2 else []
    if not els:
        break
    q, qc, qg = GP.delete_figure(els, 0, q, qc, qg)
check(q == [], "everything deleted one by one: nothing joins up (%s)" % q)

print("")
if failures:
    print("%d FAILURE(S)" % len(failures))
    sys.stdout.flush()
    sys.exit(1)
print("ALL CHECKS PASSED")
