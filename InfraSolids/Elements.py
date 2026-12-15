# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraSolids/Elements.py
#
# Blocks placed by the "Block element" nodes of a section template: which
# block definitions a solid uses (and depends on), and the copies standing
# along its profile. A block is referred to by NAME (InfraBlockName) and must
# be in the solid's document.

import FreeCAD as App
from FreeCAD import Vector

from InfraSolids import Layout
from InfraSolids import PathFrames as PF

MAX_ELEMENTS = 5000


def find_block(doc, name):
    from InfraBlocks import Blocks as B
    for d in B.definitions(doc):
        if B.block_title(d) == name:
            return d
    return None


def block_shape(blk):
    """The definition in its own frame: insertion point at the origin, metres."""
    from InfraBlocks import Blocks as B
    return B._local_shape(blk, blk)


def names_in(assembly):
    """Block names referred to by the element nodes of a template."""
    graphs = [assembly.get("graph") or {}]
    graphs += list((assembly.get("groups") or {}).values())
    out = []
    for g in graphs:
        for n in g.get("nodes", []):
            name = n.get("fields", {}).get("block") if n.get("type") == "element" else None
            if name and name not in out:
                out.append(name)
    return out


def sync_block_links(solid):
    """BlockLinks = the definitions the solid's template places, so that a
    change of a block rebuilds the solid. Call outside of execute()."""
    from InfraSolids import SolidFeatures as SF
    names = names_in(SF.assembly_of(solid))
    if "BlockLinks" not in solid.PropertiesList:
        if not names:
            return
        solid.addProperty("App::PropertyLinkListGlobal", "BlockLinks", "Assembly",
                          "Block definitions placed by the template (dependency)")
    want = []
    for name in names:
        blk = find_block(solid.Document, name)
        if blk is not None and solid not in blk.OutListRecursive:
            want.append(blk)
    if [o.Name for o in solid.BlockLinks] != [o.Name for o in want]:
        solid.BlockLinks = want


def placement(frame, n, dz, angle=0.0, yaw=0.0, facing="Up"):
    """A block copy at section point (n, dz): turned by `angle` in the section
    plane (counter-clockwise), by `yaw` about its vertical, facing preset."""
    from InfraParts import Parts as P
    z_rot, y_rot, x_rot = P.FACING.get(facing, P.FACING["Up"])
    pl = P.frame_placement(frame, n, dz)
    # local X is along the path: a counter-clockwise turn in the view is -X
    pl = pl.multiply(App.Placement(Vector(), App.Rotation(Vector(1, 0, 0), -angle)))
    pl = pl.multiply(App.Placement(Vector(), App.Rotation(yaw, 0.0, 0.0)))
    return pl.multiply(App.Placement(Vector(), App.Rotation(z_rot, y_rot, x_rot)))


def section_outline(shape, angle=0.0, yaw=0.0, facing="Up"):
    """[(n, dz)] hull of a block's bounding box as seen in the section, around
    its insertion point (for the designer's preview)."""
    from InfraParts import Parts as P
    z_rot, y_rot, x_rot = P.FACING.get(facing, P.FACING["Up"])
    rot = App.Rotation(Vector(1, 0, 0), -angle).multiply(
        App.Rotation(yaw, 0.0, 0.0)).multiply(App.Rotation(z_rot, y_rot, x_rot))
    box = shape.BoundBox
    pts = []
    for x in (box.XMin, box.XMax):
        for y in (box.YMin, box.YMax):
            for z in (box.ZMin, box.ZMax):
                q = rot.multVec(Vector(x, y, z))
                pts.append((round(-q.y, 9), round(q.z, 9)))     # local Y is left
    return _hull(pts)


def _hull(points):
    pts = sorted(set(points))
    if len(pts) < 3:
        return pts

    def half(seq):
        out = []
        for p in seq:
            while len(out) >= 2 and ((out[-1][0] - out[-2][0]) * (p[1] - out[-2][1])
                                     - (out[-1][1] - out[-2][1]) * (p[0] - out[-2][0])) <= 1e-12:
                out.pop()
            out.append(p)
        return out[:-1]
    return half(pts) + half(pts[::-1])


def build(obj, prof, elements, evaluate, lo, hi, pieces, st, on, oz, problems):
    """Copies of the blocks. elements {name: layout} of the template at this
    solid; evaluate(frame) -> section result. Returns [(shape, role, info)]."""
    def problem(text):
        if text not in problems:
            problems.append(text)

    if not elements:
        return []
    if prof.ProfileKind != "Function":
        problem("block elements need a Function profile")
        return []
    shapes = {}
    out = []

    def on_path(s):
        return any(fr[0].s - 1e-6 <= s <= fr[-1].s + 1e-6 for fr in pieces)

    cache = {}

    def at(s):
        key = round(s, 6)
        if key not in cache:
            frame = PF.profile_frames_at(prof, [s], obj.Orientation)[0]
            cache[key] = (frame, evaluate(frame))
        return cache[key]

    for name, layout in elements.items():
        for k, s in Layout.positions(layout, lo, hi):
            if not on_path(s):
                continue
            frame, r = at(s)
            el = next((e for e in r.get("elements", []) if e["name"] == name), None)
            if el is None:
                continue
            if el["shift"]:
                s += el["shift"]
                if not on_path(s):
                    continue
                frame = at(s)[0]
            block = el["block"]
            if block not in shapes:
                blk = find_block(obj.Document, block)
                if blk is None:
                    problem("block '%s' is not in the document" % block)
                    shapes[block] = None
                else:
                    shapes[block] = (block_shape(blk), getattr(blk, "BlockMaterial", ""))
            got = shapes[block]
            if got is None or got[0].isNull():
                continue
            roll = Layout.roll_angle(layout, k, s + st) if layout else 0.0
            pivot = (layout.get("pivot") if layout else None) or (0.0, 0.0)
            for (n, dz), angle in zip(Layout.rotate(el["points"], roll, pivot), el["angles"]):
                if len(out) >= MAX_ELEMENTS:
                    problem("more than %d block copies" % MAX_ELEMENTS)
                    return out
                copy = got[0].copy()
                copy.Placement = placement(frame, n + on, dz + oz, angle + roll, el["yaw"],
                                           el["facing"]).multiply(copy.Placement)
                volume = sum(abs(float(x.Volume)) for x in copy.Solids)
                out.append((copy, el["role"], {
                    "name": name, "kind": "Element", "block": block, "fill": got[1],
                    "properties": {}, "from_s": s + st, "to_s": s + st,
                    "piece": k, "volume": volume, "area": 0.0}))
    return out


def cut(solids, info, tools, problems):
    """Subtract the tool shapes from the template solids they reach (in place)."""
    for i, (solid, item) in enumerate(zip(solids, info)):
        if item["kind"] != "Solid":
            continue
        box = solid.BoundBox
        near = [t for t in tools if box.intersect(t.BoundBox)]
        if not near:
            continue
        try:
            got = solid.cut(near)
            if len(got.Solids) == 1:
                got = got.Solids[0]
            if not got.Solids:
                raise ValueError("nothing left")
        except Exception as e:
            text = "cannot cut %s: %s" % (item["name"], e)
            if text not in problems:
                problems.append(text)
            continue
        solids[i] = got
        item["volume"] = sum(abs(float(x.Volume)) for x in got.Solids)
