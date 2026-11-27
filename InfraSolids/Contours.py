# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraSolids/Contours.py
#
# Pure helpers (no FreeCAD, no Qt; tests/smoke_extrude.py) for the solids that
# are made from drawn figures:
#   - densifying and resampling closed contours [(a, b), ...],
#   - interpolating between two contours (lofts that follow the alignment),
#   - ranges and gaps along the alignment.

import math


# ---------------------------------------------------------------- contours

def area(pts):
    """Signed area (counter-clockwise > 0) of a closed contour."""
    a = 0.0
    for i in range(len(pts)):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % len(pts)]
        a += x1 * y2 - x2 * y1
    return a / 2.0


def perimeter(pts, closed=True):
    n = len(pts)
    total = 0.0
    for i in range(n if closed else n - 1):
        a, b = pts[i], pts[(i + 1) % n]
        total += math.hypot(b[0] - a[0], b[1] - a[1])
    return total


def densify(pts, max_len, closed=True, axis=None):
    """Add points on the edges so that no edge is longer than `max_len`.
    axis=0 measures only the first coordinate (an edge is split by its extent
    along s), axis=None the true length."""
    out = []
    n = len(pts)
    m = n if closed else n - 1
    for i in range(m):
        a, b = pts[i], pts[(i + 1) % n]
        out.append(tuple(a))
        L = abs(b[axis] - a[axis]) if axis is not None else math.hypot(b[0] - a[0], b[1] - a[1])
        k = int(math.ceil(L / max_len - 1e-9)) if max_len > 0 else 1
        for j in range(1, k):
            t = j / float(k)
            out.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
    if not closed:
        out.append(tuple(pts[-1]))
    return out


def resample_closed(pts, count):
    """`count` points on the closed contour, evenly by length, starting at the
    first vertex. The original vertices are kept when count == len(pts)."""
    n = len(pts)
    if count == n:
        return [tuple(p) for p in pts]
    total = perimeter(pts)
    if total < 1e-12:
        return [tuple(pts[0])] * count
    step = total / count
    out = []
    edge, edge_start = 0, 0.0
    lens = []
    for i in range(n):
        a, b = pts[i], pts[(i + 1) % n]
        lens.append(math.hypot(b[0] - a[0], b[1] - a[1]))
    for k in range(count):
        d = k * step
        while edge < n - 1 and edge_start + lens[edge] < d - 1e-12:
            edge_start += lens[edge]
            edge += 1
        a, b = pts[edge], pts[(edge + 1) % n]
        t = (d - edge_start) / lens[edge] if lens[edge] > 1e-12 else 0.0
        out.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
    return out


def match_contours(contours, count=None):
    """Make several closed contours loftable: the same number of points, the
    same orientation, and a cyclic start that keeps neighbours close (so the
    loft does not twist). Returns a new list."""
    if not contours:
        return []
    if count is None:
        count = max(len(c) for c in contours)
    out = [resample_closed(c, count) for c in contours]
    ref = 1.0 if area(out[0]) >= 0 else -1.0
    for i in range(len(out)):
        if i > 0 and (area(out[i]) >= 0) != (ref > 0):
            out[i] = list(reversed(out[i]))
    for i in range(1, len(out)):
        prev, cur = out[i - 1], out[i]
        best, best_k = None, 0
        for k in range(count):
            d = sum((prev[j][0] - cur[(j + k) % count][0]) ** 2 +
                    (prev[j][1] - cur[(j + k) % count][1]) ** 2 for j in range(count))
            if best is None or d < best:
                best, best_k = d, k
        out[i] = [cur[(j + best_k) % count] for j in range(count)]
    return out


def lerp_contours(a, b, t):
    return [(p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t) for p, q in zip(a, b)]


# ----------------------------------------------------------------- ranges

def normalize_gaps(gaps):
    """Sorted, merged list of [from, to] pairs with from < to."""
    pairs = []
    for g in gaps or []:
        try:
            a, b = float(g[0]), float(g[1])
        except Exception:
            continue
        if a > b:
            a, b = b, a
        if b - a > 1e-9:
            pairs.append([a, b])
    pairs.sort()
    out = []
    for a, b in pairs:
        if out and a <= out[-1][1] + 1e-9:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out


def segments_without_gaps(s_from, s_to, gaps):
    """[(from, to), ...]: the range with the gaps cut out."""
    out = []
    cur = s_from
    for a, b in normalize_gaps(gaps):
        if b <= cur or a >= s_to:
            continue
        if a > cur + 1e-9:
            out.append((cur, min(a, s_to)))
        cur = max(cur, b)
    if cur < s_to - 1e-9:
        out.append((cur, s_to))
    return out


def stations_between(s0, s1, step, extra=()):
    """Stations from s0 to s1 inclusive, at most `step` apart, plus `extra`
    stations inside the range, sorted."""
    out = set([round(s0, 9), round(s1, 9)])
    if step > 0 and s1 > s0:
        n = int(math.ceil((s1 - s0) / step - 1e-9))
        for k in range(1, n):
            out.add(round(s0 + (s1 - s0) * k / n, 9))
    for e in extra:
        if s0 < e < s1:
            out.add(round(e, 9))
    return sorted(out)


# ------------------------------------------------- decomposition for "across"

def decompose(pts, eps=1e-9):
    """Split a closed polygon in the (s, z) plane into TRAPEZOIDS between its
    vertical lines (every vertex gives one). Returns (traps, verticals):
      traps     [(s0, s1, zl0, zl1, zu0, zu1)] - lower and upper z at s0 / s1
      verticals [(s, z0, z1)]                  - outline edges with constant s
    The lower / upper edges of the trapezoids are exactly the non-vertical
    boundary of the polygon (even-odd rule)."""
    n = len(pts)
    edges = [(pts[i], pts[(i + 1) % n]) for i in range(n)]
    xs = sorted(set(round(p[0], 9) for p in pts))
    verticals = [(a[0], min(a[1], b[1]), max(a[1], b[1])) for a, b in edges
                 if abs(a[0] - b[0]) <= eps and abs(a[1] - b[1]) > eps]

    def z_on(edge, x):
        a, b = edge
        t = 0.0 if abs(b[0] - a[0]) <= eps else (x - a[0]) / (b[0] - a[0])
        return a[1] + (b[1] - a[1]) * t

    traps = []
    for k in range(len(xs) - 1):
        x0, x1 = xs[k], xs[k + 1]
        if x1 - x0 <= eps:
            continue
        xm = 0.5 * (x0 + x1)
        cut = []
        for e in edges:
            lo, hi = min(e[0][0], e[1][0]), max(e[0][0], e[1][0])
            if hi - lo > eps and lo <= xm <= hi:
                cut.append((z_on(e, xm), e))
        cut.sort(key=lambda c: c[0])
        for i in range(0, len(cut) - 1, 2):
            el, eu = cut[i][1], cut[i + 1][1]
            traps.append((x0, x1, z_on(el, x0), z_on(el, x1), z_on(eu, x0), z_on(eu, x1)))
    return traps, verticals
