# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraSolids/Body.py
#
# A BODY is an assembly (App::Part, like an assembly in SolidWorks) that holds
# everything needed to make one object or a set of objects:
#
#   * the extrusion AXIS - the current alignment offset sideways by `offset`
#     (a derived alignment; + is to the right of travel),
#   * the figures of a cross section that are pulled along that axis,
#   * the profile(s) on the axis that the section follows,
#   * the results (ProfileSolid: Solid / Shell / Surface), one per range.
#
# Rules (user's workflow):
#   - a figure takes part only if the axis (a vertical line at n = offset in
#     the section) CROSSES or TOUCHES it in at least one point; the others are
#     reported and no result is made for them;
#   - closed + filled outline -> Solid; closed without fill -> Shell; open
#     outline -> Surface (FreeCAD: a Face made from a closed wire extrudes to a
#     Solid, a bare wire extrudes to a Shell / Face set);
#   - by default the section is pulled HORIZONTALLY along the whole axis; with
#     a profile it follows it; "parallel profiles" gives every figure its own
#     copy of the profile moved vertically so that it touches the figure;
#   - several ranges give several independent objects.
#
# The geometry helpers at the top are pure (no FreeCAD document).

import json
import math

import FreeCAD as App

TOL = 1e-6
PROP = "InfraBody"


# ------------------------------------------------------------------ pure

def figure_kind(fig):
    """Solid | Shell | Surface for a figure record of SectionModel."""
    if fig.get("closed") and fig.get("fill"):
        return "Solid"
    if fig.get("closed"):
        return "Shell"
    return "Surface"


def axis_hits(fig, n, tol=TOL):
    """Elevations where the vertical line at offset `n` meets the outline of
    the figure (its edges; a closed figure also has the closing edge)."""
    pts = fig["pts"]
    edges = list(zip(pts[:-1], pts[1:]))
    if fig.get("closed") and len(pts) > 2:
        edges.append((pts[-1], pts[0]))
    zs = []
    for a, b in edges:
        lo, hi = min(a[0], b[0]), max(a[0], b[0])
        if n < lo - tol or n > hi + tol:
            continue
        if hi - lo <= tol:                    # the edge lies on the line
            zs += [a[1], b[1]]
        else:
            t = (n - a[0]) / (b[0] - a[0])
            t = min(1.0, max(0.0, t))
            zs.append(a[1] + t * (b[1] - a[1]))
    return sorted(zs)


def touch_range(fig, n, tol=TOL):
    """(z_low, z_high) of the contact of the axis with the figure, or None."""
    zs = axis_hits(fig, n, tol)
    if not zs:
        return None
    return zs[0], zs[-1]


def analyze(figures, offset):
    """One record per figure: id, name, kind, ok, z (contact range), reason."""
    out = []
    for f in figures:
        rec = {"id": f["id"], "name": f.get("name") or ("Figure %d" % f["id"]),
               "kind": figure_kind(f), "ok": True, "z": None, "reason": ""}
        if len(f["pts"]) < 2:
            rec.update(ok=False, reason="too few points")
        else:
            rng = touch_range(f, offset)
            if rng is None:
                lo = min(p[0] for p in f["pts"])
                hi = max(p[0] for p in f["pts"])
                rec.update(ok=False, reason=(
                    "the axis (offset %+.2f) does not cross or touch the figure "
                    "(it spans %.2f ... %.2f)" % (offset, lo, hi)))
            else:
                rec["z"] = rng
                if rec["kind"] == "Solid" and len(f["pts"]) < 3:
                    rec.update(ok=False, reason="a filled figure needs 3 points")
        out.append(rec)
    return out


# -------------------------------------------------------------- document

def is_body(obj):
    return obj is not None and PROP in getattr(obj, "PropertiesList", [])


def bodies(doc):
    return [o for o in doc.Objects if is_body(o)]


def body_info(part):
    try:
        return json.loads(getattr(part, PROP)) or {}
    except Exception:
        return {}


def _save_info(part, info):
    setattr(part, PROP, json.dumps(info))


def _proxy_type(o):
    return getattr(getattr(o, "Proxy", None), "PROXY_TYPE", "")


def _axis_station(alignment, axis, local_station, offset):
    """Station on the offset axis that lies opposite to `local_station` of the
    parent alignment (they differ on curves)."""
    from CoordinateManager.CoordinateManager import CoordinateManager
    from FreeCAD import Vector
    pt = CoordinateManager(alignment).station_to_world(float(local_station), float(offset), 0.0)
    s, _n, _z = CoordinateManager(axis).world_to_station(Vector(pt.x, pt.y, 0.0))
    return float(s)


def _profile_z(profile, s):
    from InfraProfile import ProfileGeometry as G
    chain = profile.Proxy.chain(profile)
    return float(G.z_at(chain, float(s))) if chain else 0.0


def _into(part, obj):
    try:
        part.addObject(obj)
    except Exception as e:
        App.Console.PrintWarning("[Body] could not move '%s' into the body: %s\n" % (obj.Label, e))


def _new_profile(axis, pvi, curves=None, kind=None, gaps=None, name="Profile", label=None):
    from InfraProfile.ProfileFeature import make_profile
    from InfraProfile.ProfileViewProvider import attach_view_provider
    from FreeCAD import Vector
    p = make_profile(axis, name=name)
    if kind:
        p.ProfileKind = kind
    p.PVIPoints = [Vector(float(s), float(z), 0.0) for s, z in pvi]
    if curves:
        p.PVICurves = curves
    if gaps:
        p.PVIGaps = gaps
    try:
        attach_view_provider(p)
    except Exception:
        pass
    if label:
        p.Label = label
    return p


def begin_body(alignment, section, figure_ids, offset, name=None):
    """Step 1: make the assembly with the offset axis. Returns (part, report);
    `report` = analyze() records for the chosen figures (ok False = no result
    will be made for it)."""
    from CrossSection import SectionModel as M
    from InfraAlignment.DerivedAlignment import make_offset_alignment
    doc = alignment.Document
    try:
        App.setActiveDocument(doc.Name)
    except Exception:
        pass
    figs = M.parse_content(section.Content)
    chosen = [f for f in figs if f["id"] in set(figure_ids)]
    if not chosen:
        raise ValueError("Choose at least one figure of the section.")
    report = analyze(chosen, float(offset))
    if not any(r["ok"] for r in report):
        raise ValueError("The axis does not cross or touch any chosen figure:\n" +
                         "\n".join("- %s: %s" % (r["name"], r["reason"]) for r in report))
    part = doc.addObject("App::Part", "Body")
    part.Label = name or ("Body %+.2f" % float(offset))
    part.addProperty("App::PropertyString", PROP, "Infra", "Body data (JSON)")
    axis = make_offset_alignment(alignment, "whole", float(offset),
                                 name="%s axis %+.2f" % (part.Label, float(offset)))
    _into(part, axis)
    info = {"alignment": alignment.Name, "section": section.Name, "axis": axis.Name,
            "offset": float(offset), "figures": [r["id"] for r in report if r["ok"]],
            "skipped": [{"id": r["id"], "name": r["name"], "reason": r["reason"]}
                        for r in report if not r["ok"]],
            "auto_profiles": [], "built": False}
    _save_info(part, info)
    adopt(part)
    doc.recompute()
    return part, report


def adopt(part):
    """Move what belongs to the body's axis (its development space, profiles
    drawn on it) into the assembly, so the links stay inside one scope."""
    doc = part.Document
    axis = doc.getObject(body_info(part).get("axis", ""))
    if axis is None:
        return
    inside = {o.Name for o in part.Group}
    for o in doc.Objects:
        if o.Name in inside or o is axis:
            continue
        t = _proxy_type(o)
        if (t == "ProfileFeature" and getattr(o, "ParentAxis", None) is axis) or                 (t == "ProfileSpaceFeature" and getattr(o, "Alignment", None) is axis) or                 (hasattr(o, "Alignment") and getattr(o, "Alignment", None) is axis
                 and "ShowIntersections" in o.PropertiesList):
            _into(part, o)


def _objects(part, ptype):
    return [o for o in part.Group if _proxy_type(o) == ptype]


def _clear_results(part, info):
    doc = part.Document
    for o in _objects(part, "ProfileSolidFeature"):
        doc.removeObject(o.Name)
    for nm in info.get("auto_profiles", []):
        if doc.getObject(nm) is not None:
            doc.removeObject(nm)
    info["auto_profiles"] = []


def _check_result(obj):
    try:
        shp = obj.Shape
        if shp.isNull():
            return False
        if obj.BodyKind == "Solid":
            return abs(float(shp.Volume)) > 1e-9
        return float(shp.Area) > 1e-9
    except Exception:
        return False


def build_body(part, profile=None, parallel=True, profiles=None, ranges=None,
               orientation="Vertical", step=5.0):
    """Step 2: make the results.

    profile   a profile on the axis the section follows; None = horizontal.
    parallel  every figure gets its own copy of the profile (or a flat one),
              moved vertically so that it touches the figure.
    profiles  {figure id: profile} - a profile of its own for a figure; it must
              touch the figure (else the figure is skipped and reported).
    ranges    [(from, to)] ABSOLUTE stations on the axis, None = the whole axis;
              one independent object per range.
    Returns {"objects": [...], "skipped": [{"name", "reason"}]}."""
    from CrossSection import SectionModel as M
    from InfraSolids.SolidFeatures import make_profile_solid
    doc = part.Document
    info = body_info(part)
    alignment = doc.getObject(info["alignment"])
    section = doc.getObject(info["section"])
    axis = doc.getObject(info["axis"])
    offset = float(info["offset"])
    if alignment is None or section is None or axis is None:
        raise ValueError("The body lost its alignment, section or axis.")
    profiles = profiles or {}
    adopt(part)
    _clear_results(part, info)
    figs = {f["id"]: f for f in M.parse_content(section.Content)}
    skipped = [dict(s) for s in info.get("skipped", [])]
    s_axis = _axis_station(alignment, axis, float(section.Station), offset)
    axis_len = float(axis.TotalLength)
    rng_list = list(ranges) if ranges else [None]
    made = []
    for fid in info["figures"]:
        fig = figs.get(fid)
        if fig is None:
            skipped.append({"id": fid, "name": "Figure %d" % fid, "reason": "the figure no longer exists"})
            continue
        name = fig.get("name") or ("Figure %d" % fid)
        rng = touch_range(fig, offset)
        if rng is None:
            skipped.append({"id": fid, "name": name,
                            "reason": "the axis no longer touches the figure"})
            continue
        z_touch = 0.5 * (rng[0] + rng[1])
        prof = profiles.get(fid)
        if prof is None and profile is not None and not parallel:
            prof = profile
        if prof is not None:
            z_p = _profile_z(prof, s_axis)
            if z_p < rng[0] - 1e-3 or z_p > rng[1] + 1e-3:
                skipped.append({"id": fid, "name": name, "reason": (
                    "its profile (z = %.2f at the section) does not touch the figure "
                    "(%.2f ... %.2f)" % (z_p, rng[0], rng[1]))})
                continue
        else:
            if profile is not None:        # parallel copy, moved to touch
                dz = z_touch - _profile_z(profile, s_axis)
                prof = _new_profile(
                    axis, [(p.x, p.y + dz) for p in profile.PVIPoints],
                    curves=profile.PVICurves, kind=profile.ProfileKind,
                    gaps=profile.PVIGaps, label="%s - %s" % (name, profile.Label))
            else:                           # horizontal
                prof = _new_profile(axis, [(0.0, z_touch), (axis_len, z_touch)],
                                    label="%s - horizontal" % name)
            _into(part, prof)
            info["auto_profiles"].append(prof.Name)
            z_p = z_touch
        outline = [(p[0] - offset, p[1] - z_p) for p in fig["pts"]]
        kind = figure_kind(fig)
        for k, rg in enumerate(rng_list):
            label = name if len(rng_list) == 1 else "%s (%d)" % (name, k + 1)
            obj = make_profile_solid(prof, outline, name="BodyPart", step=step,
                                     orientation=orientation, kind=kind)
            obj.Label = label
            _into(part, obj)
            if rg is not None:
                obj.LimitRange = True
                obj.FromStation, obj.ToStation = float(rg[0]), float(rg[1])
            doc.recompute()
            if not _check_result(obj):
                doc.removeObject(obj.Name)
                skipped.append({"id": fid, "name": label,
                                "reason": "the result came out empty (check the range)"})
                continue
            try:
                obj.ViewObject.Visibility = True
            except Exception:
                pass
            made.append(obj)
    info["built"] = bool(made)
    info["skipped_build"] = skipped
    _save_info(part, info)
    doc.recompute()
    return {"objects": made, "skipped": skipped}


def overlay_data(part, step=2.0):
    """What the profile view of the body's axis shows besides the axis itself:
    `projected` - the profiles of the parent alignment seen from the axis
    (dashed, translucent) and `contours` - the figures of the section as
    vertical lines at the station of the section."""
    from CrossSection import SectionModel as M
    from CoordinateManager.CoordinateManager import CoordinateManager
    from FreeCAD import Vector
    doc = part.Document
    info = body_info(part)
    alignment = doc.getObject(info.get("alignment", ""))
    section = doc.getObject(info.get("section", ""))
    axis = doc.getObject(info.get("axis", ""))
    out = {"axis": info.get("axis"), "projected": [], "contours": []}
    if alignment is None or axis is None:
        return out
    offset = float(info["offset"])
    cm_a, cm_x = CoordinateManager(alignment), CoordinateManager(axis)
    from InfraProfile import ProfileGeometry as G
    total = float(alignment.TotalLength)
    for o in doc.Objects:
        if _proxy_type(o) != "ProfileFeature" or getattr(o, "ParentAxis", None) is not alignment:
            continue
        chain = o.Proxy.chain(o)
        if not chain:
            continue
        pts = []
        n = max(2, int(total / max(step, 0.25)) + 1)
        for i in range(n + 1):
            s = total * i / n
            p = cm_a.station_to_world(s, offset, 0.0)
            sx = cm_x.world_to_station(Vector(p.x, p.y, 0.0))[0]
            pts.append((float(sx), float(G.z_at(chain, s))))
        out["projected"].append({"name": o.Label, "pts": pts})
    if section is not None:
        s_axis = _axis_station(alignment, axis, float(section.Station), offset)
        figs = {f["id"]: f for f in M.parse_content(section.Content)}
        for fid in info.get("figures", []):
            f = figs.get(fid)
            if f is None:
                continue
            rng = touch_range(f, offset)
            zs = [p[1] for p in f["pts"]]
            out["contours"].append({"name": f.get("name") or ("Figure %d" % fid),
                                    "s": s_axis, "z_lo": min(zs), "z_hi": max(zs),
                                    "touch": rng})
    return out


# --------------------------------------------------- open / close (GUI)

_ISOLATED = {}
USE_ACTIVE_CONTAINER = True      # Gui setActiveObject("part", ...) on open / close


def _members(part):
    out = set()
    stack = list(part.Group)
    while stack:
        o = stack.pop()
        out.add(o.Name)
        if hasattr(o, "Group"):
            stack += list(o.Group)
    return out


def open_body(part):
    """Isolate the body: everything else is hidden, the body is the active
    container. close_body() brings the document back."""
    close_body(part.Document)
    doc = part.Document
    keep = _members(part) | {part.Name}
    saved = {}
    for o in doc.Objects:
        try:
            vo = o.ViewObject
        except Exception:
            vo = None
        if vo is None:
            continue
        saved[o.Name] = bool(vo.Visibility)
        if o.Name not in keep:
            vo.Visibility = False
        else:
            vo.Visibility = True
    _ISOLATED[doc.Name] = {"part": part.Name, "vis": saved}
    if USE_ACTIVE_CONTAINER:
        try:
            import FreeCADGui as Gui
            Gui.ActiveDocument.ActiveView.setActiveObject("part", part)
        except Exception:
            pass


def close_body(doc):
    st = _ISOLATED.pop(doc.Name, None)
    if st is None:
        return False
    if USE_ACTIVE_CONTAINER:
        try:
            import FreeCADGui as Gui
            Gui.ActiveDocument.ActiveView.setActiveObject("part", None)
        except Exception:
            pass
    for nm, vis in st["vis"].items():
        o = doc.getObject(nm)
        try:
            if o is not None and o.ViewObject is not None:
                o.ViewObject.Visibility = vis
        except Exception:
            pass
    return True


def opened_body(doc):
    st = _ISOLATED.get(doc.Name)
    return doc.getObject(st["part"]) if st else None
