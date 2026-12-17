# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraGeology/SectionGeo.py
#
# Geological sections: a vertical cut along ANY polyline in plan. Pure maths.
#   * sampling of the horizon stack along the path,
#   * polygons of the layers (one per run where the layer exists),
#   * boreholes projected on the path,
#   * editing: manual points of a horizon placed from the section (move, add,
#     remove, a lens of given thickness),
#   * generation of paths: between boreholes, fences, grids.

import math

from InfraGeology import GeoData as GD


# ----------------------------------------------------------------------------
#  path
# ----------------------------------------------------------------------------

def path_length(path):
    return sum(math.hypot(path[i + 1][0] - path[i][0], path[i + 1][1] - path[i][1])
               for i in range(len(path) - 1))


def xy_at(path, s):
    """(x, y, direction angle) at the distance s along the polyline; s is
    clamped to the path."""
    if len(path) == 1:
        return path[0][0], path[0][1], 0.0
    acc = 0.0
    for i in range(len(path) - 1):
        x0, y0 = path[i][0], path[i][1]
        x1, y1 = path[i + 1][0], path[i + 1][1]
        L = math.hypot(x1 - x0, y1 - y0)
        if s <= acc + L or i == len(path) - 2:
            t = 0.0 if L < 1e-12 else max(0.0, min(1.0, (s - acc) / L))
            return x0 + (x1 - x0) * t, y0 + (y1 - y0) * t, math.atan2(y1 - y0, x1 - x0)
        acc += L
    return path[-1][0], path[-1][1], 0.0


def project(path, x, y):
    """(s, offset, distance): the closest point of the path to (x, y); offset
    is signed (+ to the right of the travel direction)."""
    best = None
    acc = 0.0
    for i in range(len(path) - 1):
        x0, y0 = path[i][0], path[i][1]
        x1, y1 = path[i + 1][0], path[i + 1][1]
        dx, dy = x1 - x0, y1 - y0
        L2 = dx * dx + dy * dy
        L = math.sqrt(L2)
        t = 0.0 if L2 < 1e-18 else max(0.0, min(1.0, ((x - x0) * dx + (y - y0) * dy) / L2))
        px, py = x0 + dx * t, y0 + dy * t
        d = math.hypot(x - px, y - py)
        if best is None or d < best[2] - 1e-12:
            side = (dx * (y - y0) - dy * (x - x0))
            off = -d if side > 0 else d      # right of the travel = positive
            best = (acc + L * t, off, d)
        acc += L
    return best


def stations(path, step):
    """Sample distances: every `step` and every vertex of the path."""
    total = path_length(path)
    if total <= 0:
        return [0.0]
    n = max(1, int(math.ceil(total / step)))
    ss = set(round(total * i / n, 9) for i in range(n + 1))
    acc = 0.0
    for i in range(len(path) - 1):
        acc += math.hypot(path[i + 1][0] - path[i][0], path[i + 1][1] - path[i][1])
        ss.add(round(acc, 9))
    return sorted(ss)


# ----------------------------------------------------------------------------
#  profile of the layers along the path
# ----------------------------------------------------------------------------

def profile(surf, path, step=None):
    """{"s": [...], "xy": [(x, y)], "z": [[z_0..z_n] per sample],
        "gwl": [z or None per sample]}"""
    total = path_length(path)
    if step is None:
        step = max(total / 120.0, 0.25)
    ss = stations(path, step)
    xy = [xy_at(path, s)[:2] for s in ss]
    st = surf.stack_many([p[0] for p in xy], [p[1] for p in xy])
    z = [[st[k][i] for k in range(len(st))] for i in range(len(ss))]
    gw = surf.gwl_values([p[0] for p in xy], [p[1] for p in xy])
    return {"s": ss, "xy": xy, "z": z, "gwl": gw}


def layer_polygons(prof, k, eps=1e-3):
    """Polygons [(s, z)] of layer k - one per run of samples where its
    thickness is positive. Within a run the top line goes forward and the
    bottom line back."""
    s = prof["s"]
    z = prof["z"]
    out = []
    run = []
    for i in range(len(s)):
        if z[i][k] - z[i][k + 1] > eps:
            run.append(i)
        else:
            if run:
                out.append(_poly(prof, k, run))
                run = []
    if run:
        out.append(_poly(prof, k, run))
    return out


def _poly(prof, k, run):
    s, z = prof["s"], prof["z"]
    top = [(s[i], z[i][k]) for i in run]
    bot = [(s[i], z[i][k + 1]) for i in reversed(run)]
    return top + bot


def split_path_runs(prof, path):
    """Indexes of the samples grouped by the straight piece of the path they
    lie on (a bent path is not one plane)."""
    cuts = []
    acc = 0.0
    for i in range(len(path) - 1):
        acc += math.hypot(path[i + 1][0] - path[i][0], path[i + 1][1] - path[i][1])
        cuts.append(acc)
    groups = [[] for _ in range(len(path) - 1)]
    for idx, s in enumerate(prof["s"]):
        for g, c in enumerate(cuts):
            if s <= c + 1e-9:
                groups[g].append(idx)
                break
    return groups


def project_boreholes(data, path, max_offset):
    """Boreholes within max_offset of the path, with their station and offset."""
    out = []
    for bh in data["boreholes"]:
        pr = project(path, bh["x"], bh["y"])
        if pr is None or pr[2] > max_offset:
            continue
        known, _ = GD.borehole_contacts(data, bh)
        out.append({"name": bh["name"], "id": bh["id"], "s": pr[0], "offset": pr[1],
                    "x": bh["x"], "y": bh["y"], "z": bh["z"],
                    "depth": GD.borehole_depth(bh), "gwl": bh.get("gwl"),
                    "intervals": [dict(iv) for iv in bh["intervals"]],
                    "known": known})
    out.sort(key=lambda b: b["s"])
    return out


def control_on_path(data, k, path, max_offset):
    """Manual points of horizon k (or "gwl") near the path."""
    out = []
    for c in data["control"].get(str(k), []):
        pr = project(path, c["x"], c["y"])
        if pr is not None and pr[2] <= max_offset:
            out.append({"id": c["id"], "s": pr[0], "z": c["z"], "offset": pr[1],
                        "x": c["x"], "y": c["y"]})
    out.sort(key=lambda c: c["s"])
    return out


# ----------------------------------------------------------------------------
#  editing from a section
# ----------------------------------------------------------------------------

def add_point(data, k, path, s, z):
    """Manual point of horizon k at station s of the path with elevation z.
    A point on the spot of a borehole is refused (returns None)."""
    x, y, _ = xy_at(path, s)
    for bh in data["boreholes"]:
        if math.hypot(bh["x"] - x, bh["y"] - y) < GD.MERGE_DIST:
            return None
    if _too_close(data, k, x, y, None):
        return None
    return GD.add_control_point(data, k, x, y, z)


def _too_close(data, k, x, y, skip_id):
    for c in data["control"].get(str(k), []):
        if c["id"] != skip_id and math.hypot(c["x"] - x, c["y"] - y) < GD.MERGE_DIST:
            return True
    return False


def move_point(data, k, cid, path, s, z):
    """Move a manual point to (station s, elevation z) of the section. The
    plan position follows the path. Refused when it would land on a borehole
    or on another manual point of the same horizon."""
    x, y, _ = xy_at(path, s)
    for bh in data["boreholes"]:
        if math.hypot(bh["x"] - x, bh["y"] - y) < GD.MERGE_DIST:
            return False
    if _too_close(data, k, x, y, cid):
        return False
    return GD.move_control_point(data, k, cid, x, y, z)


def lens(data, surf, layer, path, s, thickness):
    """Make layer `layer` `thickness` thick at station s of the path: a manual
    point on its bottom horizon, `thickness` below the horizon on top of it.
    Returns the point (or None). A zero thickness puts the bottom up to the
    top (a pinch-out)."""
    x, y, _ = xy_at(path, s)
    st = surf.stack(x, y)
    return add_point(data, layer + 1, path, s, st[layer] - max(0.0, thickness))


def clear_points(data, k):
    data["control"][str(k)] = []


# ----------------------------------------------------------------------------
#  paths
# ----------------------------------------------------------------------------

def path_between(data, names):
    """Polyline through the named boreholes in the given order."""
    path = []
    for n in names:
        bh = GD.find_borehole(data, n)
        if bh is not None:
            path.append((bh["x"], bh["y"]))
    return path


def neighbour_pairs(data, k=3, max_count=60):
    """Pairs of neighbouring boreholes (each borehole with its k nearest) -
    the sections that show how the ground changes between the holes."""
    bhs = data["boreholes"]
    pairs = []
    seen = set()
    for i, a in enumerate(bhs):
        near = sorted(
            (math.hypot(a["x"] - b["x"], a["y"] - b["y"]), j)
            for j, b in enumerate(bhs) if j != i)
        for _d, j in near[:k]:
            key = (min(i, j), max(i, j))
            if key not in seen:
                seen.add(key)
                pairs.append((a["name"], bhs[j]["name"]))
    return pairs[:max_count]


def all_pairs(data, max_count=200):
    bhs = data["boreholes"]
    out = []
    for i in range(len(bhs)):
        for j in range(i + 1, len(bhs)):
            out.append((bhs[i]["name"], bhs[j]["name"]))
    return out[:max_count]


def grid_paths(domain, step, direction):
    """Straight sections across the area every `step` metres, direction "x"
    (running along X, one per Y) or "y"."""
    x0, x1, y0, y1 = domain
    out = []
    if direction == "x":
        n = max(1, int(math.floor((y1 - y0) / step + 1e-9)))
        for i in range(n + 1):
            y = y0 + i * (y1 - y0) / n
            out.append([(x0, y), (x1, y)])
    else:
        n = max(1, int(math.floor((x1 - x0) / step + 1e-9)))
        for i in range(n + 1):
            x = x0 + i * (x1 - x0) / n
            out.append([(x, y0), (x, y1)])
    return out


def line_through(point, angle_deg, domain):
    """A straight section through `point` at the azimuth-free angle (degrees,
    counter-clockwise from +X), cut to the rectangle."""
    x0, x1, y0, y1 = domain
    a = math.radians(angle_deg)
    dx, dy = math.cos(a), math.sin(a)
    ts = []
    px, py = point
    if abs(dx) > 1e-12:
        ts += [(x0 - px) / dx, (x1 - px) / dx]
    if abs(dy) > 1e-12:
        ts += [(y0 - py) / dy, (y1 - py) / dy]
    cand = []
    for t in ts:
        x, y = px + dx * t, py + dy * t
        if x0 - 1e-9 <= x <= x1 + 1e-9 and y0 - 1e-9 <= y <= y1 + 1e-9:
            cand.append((t, (x, y)))
    if len(cand) < 2:
        return [(px, py), (px + dx, py + dy)]
    cand.sort()
    return [cand[0][1], cand[-1][1]]
