# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraSolids/TargetSources.py
#
# The document side of template targets: which objects can be assigned to a
# target, and functions fn(n) -> value at one frame of the path (see
# Targets.py; values are relative to the section origin).
#
#   surface    a mesh, or the faces of a shape (all of them or one "FaceN")
#   elevation  a profile
#   offset     an alignment

import FreeCAD as App

from InfraSolids import Targets as TG

TESSELLATION = 0.05         # m, for faces


class _MeshWatcher:
    """FreeCAD does not mark the dependents of a mesh whose triangles change:
    touch the solids that use it as a target."""

    def slotChangedObject(self, obj, prop):
        if prop not in ("Mesh", "Placement"):
            return
        try:
            if not _is_mesh(obj):
                return
            for o in obj.InList:
                if "TargetData" in o.PropertiesList:
                    o.touch()
        except Exception:
            pass


_watcher = _MeshWatcher()
App.addDocumentObserver(_watcher)


def proxy_type(obj):
    return getattr(getattr(obj, "Proxy", None), "PROXY_TYPE", "")


def _is_mesh(obj):
    return obj.isDerivedFrom("Mesh::Feature")


def _faces(obj):
    shape = getattr(obj, "Shape", None)
    try:
        return [] if shape is None or shape.isNull() else shape.Faces
    except Exception:
        return []


def fits(obj, kind):
    """Can this object be a target of this type?"""
    if kind == "elevation":
        return proxy_type(obj) == "ProfileFeature"
    if kind == "offset":
        return proxy_type(obj) == "InfraAlignmentFeature"
    if _is_mesh(obj):
        return obj.Mesh.CountFacets > 0
    if obj.TypeId.startswith("App::") or proxy_type(obj) in (
            "ProfileSpaceFeature", "CrossSectionFeature", "InfraAlignmentFeature",
            "ProfileFeature", "ProfileSpace"):
        return False
    return bool(_faces(obj))


def candidates(doc, kind, solid=None):
    """Objects of the document that can be assigned; never `solid` itself or
    anything built from it."""
    out = []
    for o in doc.Objects:
        if solid is not None and (o == solid or solid in o.OutListRecursive):
            continue
        if fits(o, kind):
            out.append(o)
    return out


class Sources:
    """Target functions for many frames; geometry is prepared once."""

    def __init__(self, assignments, decls):
        self.assignments = assignments      # {name: (object, sub)}
        self.decls = decls or {}
        self._cache = {}

    def _surface(self, obj, sub):
        key = (obj.Name, sub)
        if key not in self._cache:
            points, tris = [], []
            if _is_mesh(obj):
                pts, facets = obj.Mesh.Topology
                points = [(p.x, p.y, p.z) for p in pts]
                tris = list(facets)
            else:
                faces = [obj.Shape.getElement(sub)] if sub else _faces(obj)
                for face in faces:
                    pts, facets = face.tessellate(TESSELLATION)
                    base = len(points)
                    points += [(p.x, p.y, p.z) for p in pts]
                    tris += [(base + i, base + j, base + k) for i, j, k in facets]
            self._cache[key] = TG.TriangleSurface(points, tris)
        return self._cache[key]

    def _plan_line(self, obj):
        key = (obj.Name, "plan")
        if key not in self._cache:
            pts = []
            for edge in obj.Shape.OrderedEdges if obj.Shape.Wires else obj.Shape.Edges:
                got = edge.discretize(Distance=1.0) if edge.Length > 1.0 else \
                    [v.Point for v in edge.Vertexes]
                if pts and got and (pts[-1][0] - got[0].x) ** 2 + (pts[-1][1] - got[0].y) ** 2 \
                        > (pts[-1][0] - got[-1].x) ** 2 + (pts[-1][1] - got[-1].y) ** 2:
                    got = got[::-1]
                pts += [(p.x, p.y) for p in got]
            self._cache[key] = pts
        return self._cache[key]

    def _profile_z(self, obj, base, frame):
        """World elevation of profile `obj` abreast of the frame."""
        from InfraProfile import ProfileGeometry as G
        from CoordinateManager.CoordinateManager import CoordinateManager
        if obj.ParentAxis is None:
            return None
        if base is not None and obj.ParentAxis == base.ParentAxis:
            s = frame.s
        else:
            key = (obj.Name, "cm")
            if key not in self._cache:
                self._cache[key] = CoordinateManager(obj.ParentAxis)
            s = self._cache[key].world_to_station(frame.origin)[0]
        key = (obj.Name, "chain")
        if key not in self._cache:
            self._cache[key] = obj.Proxy.chain(obj)
        chain = self._cache[key]
        if not chain or not obj.PVIPoints:
            return None
        xs = [p.x for p in obj.PVIPoints]
        if s < min(xs) - 1e-6 or s > max(xs) + 1e-6:
            return None
        return G.z_at(chain, s, "below")

    def at(self, base, frame, on=0.0, oz=0.0):
        """{name: fn(n)} at a frame of profile `base`; (on, oz) is the shift
        of the section. Targets without an object are left to their default."""
        out = {}
        for name, (obj, sub) in self.assignments.items():
            kind = (self.decls.get(name) or {}).get("type")
            if kind is None or obj is None or not fits(obj, kind):
                continue
            level = frame.origin.z + oz
            if kind == "surface":
                def fn(n, surf=self._surface(obj, sub), level=level):
                    p = frame.point(n + on, 0.0)
                    z = surf.z_at(p.x, p.y)
                    return None if z is None else z - level
            elif kind == "elevation":
                z = self._profile_z(obj, base, frame)

                def fn(n, z=z, level=level):
                    return None if z is None else z - level
            else:
                got = TG.line_offset((frame.origin.x, frame.origin.y),
                                     (frame.right.x, frame.right.y), self._plan_line(obj))

                def fn(n, got=got):
                    return None if got is None else got - on
            out[name] = fn
        return out
