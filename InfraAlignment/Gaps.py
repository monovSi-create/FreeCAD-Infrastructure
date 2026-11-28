# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraAlignment/Gaps.py
#
# GAPS: figures deleted from an alignment (plan) or a profile.
#
# The PI / PVI list stays the primary input. A gap is the index b of a segment
# (between point b and b+1) whose straight is deleted. The element chain is
# built from the whole list as usual and then the Line elements that lie on a
# gap segment are dropped - so curves next to the gap keep their geometry.
# Deleting a CURVE replaces its vertex by two points (where the curve started
# and ended) with a gap between them.
#
# An alignment with gaps is a TEMPORARY state of editing: the plan asks the
# user to join the parts again, otherwise the alignment is split into one
# alignment per part (`split_parts`). A profile may simply keep its gaps.
#
# Pure geometry on (x, y) pairs (plan: X, Y; profile: s, z). No FreeCAD
# document, no Qt (tested by tests/smoke_gaps.py).

import copy
import math

from InfraAlignment.AlignmentElements import LineElement

_TOL = 1e-6


# -------------------------------------------------------------------------
#  Index bookkeeping
# -------------------------------------------------------------------------

def gaps_after_insert(gaps, pos):
    """A point was inserted at index `pos`. Segments from pos on shift up;
    the segment that was split keeps its gap on both halves."""
    out = set()
    for b in gaps:
        if b >= pos:
            out.add(b + 1)
        elif b == pos - 1:
            out.add(b)
            out.add(b + 1)
        else:
            out.add(b)
    return sorted(out)


def gaps_after_delete(gaps, idx, n_before=None):
    """Point `idx` was deleted (n_before = number of points before). Inside
    the list its two segments merge (gap if either had one); deleting an END
    point removes its single segment. Later segments shift down."""
    out = set()
    if idx == 0:
        return sorted(b - 1 for b in gaps if b >= 1)
    if n_before is not None and idx == n_before - 1:
        return sorted(b for b in gaps if b != idx - 1)
    for b in gaps:
        if b < idx - 1:
            out.add(b)
        elif b in (idx - 1, idx):
            out.add(idx - 1)
        else:
            out.add(b - 1)
    return sorted(out)


def valid_gaps(gaps, n_points):
    return sorted(b for b in set(gaps) if 0 <= b < n_points - 1)


# -------------------------------------------------------------------------
#  Applying gaps to an element chain
# -------------------------------------------------------------------------

def _on_segment(p, a, b):
    """Is point p on the open segment a-b?"""
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = math.hypot(dx, dy)
    if length < _TOL:
        return False
    t = ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / (length * length)
    dist = abs((p[0] - a[0]) * dy - (p[1] - a[1]) * dx) / length
    return dist < 1e-4 and -1e-9 < t < 1.0 + 1e-9


def drop_gap_lines(elements, points, gaps):
    """Remove the Line elements that lie on a gap segment; restamps stations."""
    if not gaps:
        return elements
    segs = [((points[b][0], points[b][1]), (points[b + 1][0], points[b + 1][1]))
            for b in valid_gaps(gaps, len(points))]
    kept = []
    for e in elements:
        if isinstance(e, LineElement):
            mid = ((e.start_pt.x + e.end_pt.x) / 2.0, (e.start_pt.y + e.end_pt.y) / 2.0)
            if any(_on_segment(mid, a, b) for a, b in segs):
                continue
        kept.append(e)
    s = 0.0
    for e in kept:
        e.station_start = s
        s += e.length
    return kept


def chain_pieces(elements, tol=1e-6):
    """Group a chain into connected runs; a gap starts a new run."""
    pieces, cur = [], []
    for e in elements:
        if cur:
            a = cur[-1].point_at(cur[-1].length)
            b = e.point_at(0.0)
            if math.hypot(a.x - b.x, a.y - b.y) > tol:
                pieces.append(cur)
                cur = []
        cur.append(e)
    if cur:
        pieces.append(cur)
    return pieces


# -------------------------------------------------------------------------
#  Deleting a figure
# -------------------------------------------------------------------------

def merge_coincident(points, curves, gaps, tol=1e-6):
    """Collapse consecutive points at the same place (a tangent arc starts at
    the previous figure's end point, so the construction tools leave such
    duplicates). The zero-length segment between them disappears."""
    pts = list(points)
    cur = copy.deepcopy(curves)
    g = list(gaps)
    i = 0
    while i < len(pts) - 1:
        if math.hypot(pts[i][0] - pts[i + 1][0], pts[i][1] - pts[i + 1][1]) < tol:
            n = len(pts)
            j = i + 1
            cur = {str(int(k) - 1 if int(k) > j else int(k)): v
                   for k, v in cur.items() if int(k) != j}
            g = gaps_after_delete(g, j, n)
            pts.pop(j)
        else:
            i += 1
    return pts, cur, valid_gaps(g, len(pts))


def prune_orphans(points, curves, gaps):
    """Remove points that no remaining figure uses: a point whose segments on
    both sides are deleted (or that is an end of a deleted segment) goes with
    the figure. Returns (points, curves, gaps); an alignment whose every
    figure was deleted becomes empty."""
    pts, cur, g = merge_coincident(points, copy.deepcopy(curves),
                                   valid_gaps(gaps, len(points)))
    changed = True
    while changed and pts:
        changed = False
        n = len(pts)
        for i in range(n):
            left = i - 1 >= 0 and (i - 1) not in g
            right = i + 1 < n and i not in g
            if not left and not right:
                cur = {str(int(k) - 1 if int(k) > i else int(k)): v
                       for k, v in cur.items() if int(k) != i}
                g = gaps_after_delete(g, i, n)
                g = valid_gaps(g, n - 1)
                pts.pop(i)
                changed = True
                break
    return pts, cur, g


def cut_curve(points, curves, gaps, k, p_start, p_end):
    """Delete the curve at vertex k: the vertex becomes two points (curve
    start, curve end) with a gap between them. Returns (points, curves, gaps)."""
    pts = list(points)
    pts[k:k + 1] = [(float(p_start[0]), float(p_start[1])),
                    (float(p_end[0]), float(p_end[1]))]
    cur = {}
    for key, v in curves.items():
        i = int(key)
        if i == k:
            continue
        cur[str(i + 1 if i > k else i)] = copy.deepcopy(v)
    g = set()
    for b in gaps:
        g.add(b + 1 if b >= k else b)
    g.add(k)
    return pts, cur, sorted(g)


def delete_figure(elements, index, points, curves, gaps):
    """Delete chain element `index` (a curve deletes its whole group: spiral,
    arc, spiral). Returns (points, curves, gaps) or None when the element
    cannot be mapped to the point list."""
    e = elements[index]
    pi = getattr(e, "pi_index", None)
    if pi is not None and not isinstance(e, LineElement):
        group = [x for x in elements if getattr(x, "pi_index", None) == pi
                 and not isinstance(x, LineElement)]
        first, last = group[0], group[-1]
        a = first.point_at(0.0)
        b = last.point_at(last.length)
        return prune_orphans(*cut_curve(points, curves, gaps, pi, (a.x, a.y), (b.x, b.y)))
    if isinstance(e, LineElement):
        mid = ((e.start_pt.x + e.end_pt.x) / 2.0, (e.start_pt.y + e.end_pt.y) / 2.0)
        for b in range(len(points) - 1):
            if _on_segment(mid, points[b], points[b + 1]):
                return prune_orphans(list(points), copy.deepcopy(curves),
                                     sorted(set(gaps) | {b}))
    return None


def close_gap(gaps, b):
    return sorted(set(gaps) - {b})


# -------------------------------------------------------------------------
#  Splitting an alignment at its gaps
# -------------------------------------------------------------------------

def split_parts(points, curves, gaps):
    """[(points, curves)] - one entry per run of vertices between gaps.
    Curves at the cut ends are dropped (an end point cannot carry a curve)."""
    gaps = valid_gaps(gaps, len(points))
    if not gaps:
        return [(list(points), copy.deepcopy(curves))]
    parts, start = [], 0
    for b in gaps + [len(points) - 1]:
        end = b                       # last vertex of this part
        idx = list(range(start, end + 1))
        pts = [points[i] for i in idx]
        cur = {}
        for key, v in curves.items():
            i = int(key)
            if start < i < end:
                cur[str(i - start)] = copy.deepcopy(v)
        if len(pts) >= 2:
            parts.append((pts, cur))
        start = b + 1
    return parts
