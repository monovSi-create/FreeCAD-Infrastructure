# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraSolids/Detach.py
#
# Taking PIECES out of a template solid. A piece of a repeated contour (a
# ring, a span) is one of many identical copies; where it has to be different
# the user pulls it out: it becomes an independent solid that can be edited
# by hand, and the template solid skips it (ProfileSolid.Excluded). Putting
# it back deletes the independent solid and the template builds the piece
# again.

import json

import FreeCAD as App
import Part

from InfraSolids import SolidFeatures as SF


def piece_table(obj):
    """[{"piece": k, "from_s", "to_s", "names": [...], "count": n}] of the
    pieces now in the solid, ordered by number (all contours of one piece
    together, e.g. the segments of a ring)."""
    info = json.loads(obj.ShapeInfo or "[]")
    rows = {}
    for it in info:
        if "piece" not in it:
            continue
        r = rows.setdefault(it["piece"], {"piece": it["piece"], "from_s": it["from_s"],
                                          "to_s": it["to_s"], "names": [], "count": 0})
        r["from_s"] = min(r["from_s"], it["from_s"])
        r["to_s"] = max(r["to_s"], it["to_s"])
        r["names"].append(it["name"])
        r["count"] += 1
    return [rows[k] for k in sorted(rows)]


def excluded_table(obj):
    """[{"piece", "names": [...], "objects": [...]}] of the pieces taken out."""
    rows = {}
    for e in SF.excluded_pieces(obj):
        r = rows.setdefault(e.get("piece"), {"piece": e.get("piece"), "names": [], "objects": []})
        r["names"].append(e.get("name"))
        r["objects"].append(e.get("object"))
    return [rows[k] for k in sorted(rows, key=lambda x: (x is None, x))]


def _solids_of(obj):
    info = json.loads(obj.ShapeInfo or "[]")
    shape = obj.Shape
    if shape.isNull():
        raise ValueError("the solid has no shape: recompute it first")
    kids = shape.childShapes() if shape.ShapeType == "Compound" else [shape]
    if len(kids) != len(info):
        raise ValueError("cannot tell which part is which (%d parts, %d records): "
                         "use the 'Full' detail or recompute the solid" % (len(kids), len(info)))
    return info, kids


def detach(obj, pieces):
    """Make every contour of the given piece numbers independent. Returns the
    new objects."""
    pieces = set(int(k) for k in pieces)
    info, kids = _solids_of(obj)
    SF.ensure_excluded_property(obj)
    doc = obj.Document
    done = SF.excluded_pieces(obj)
    made = []
    group = None
    for it, shape in zip(info, kids):
        k = it.get("piece")
        if k is None or k not in pieces:
            continue
        if group is None:
            group = doc.addObject("App::DocumentObjectGroup", "DetachedPieces")
            group.Label = "%s: detached pieces" % obj.Label
        part = doc.addObject("Part::Feature", "Piece")
        part.Label = "%s %d (%s)" % (it["name"], k, obj.Label)
        part.Shape = shape.copy()
        group.addObject(part)
        made.append(part)
        done.append({"name": it["name"], "piece": k, "object": part.Name})
    obj.Excluded = json.dumps(done)
    doc.recompute()
    return made


def restore(obj, pieces):
    """Put the pieces back: delete the independent solids, let the template
    build them again."""
    pieces = set(int(k) for k in pieces)
    doc = obj.Document
    keep, gone = [], []
    for e in SF.excluded_pieces(obj):
        (gone if e.get("piece") in pieces else keep).append(e)
    obj.Excluded = json.dumps(keep)
    for e in gone:
        o = doc.getObject(e.get("object") or "")
        if o is not None:
            doc.removeObject(o.Name)
    doc.recompute()
    return len(gone)


def pieces_of_faces(obj, face_names):
    """Piece numbers of the picked faces ('Face12' ...) of the solid."""
    info, kids = _solids_of(obj)
    out = set()
    faces = obj.Shape.Faces
    for fn in face_names:
        try:
            face = faces[int(fn[4:]) - 1]
        except (ValueError, IndexError):
            continue
        for it, shape in zip(info, kids):
            if it.get("piece") is not None and any(face.isSame(f) for f in shape.Faces):
                out.add(it["piece"])
                break
    return sorted(out)


def in_range(obj, s_from, s_to):
    """Piece numbers lying fully or partly inside [s_from, s_to] (absolute)."""
    return [r["piece"] for r in piece_table(obj) if r["to_s"] >= s_from and r["from_s"] <= s_to]
