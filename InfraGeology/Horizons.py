# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraGeology/Horizons.py
#
# The horizon surfaces of a geology model, evaluated at points and on a grid.
# Pure (no FreeCAD, no Qt). Horizon k is the top of layer k, horizon n is the
# flat base. Raw interpolated horizons can cross each other; the STACK made
# from them never does:   z_k = min(raw_k, z_(k-1)),  z_n = base,  and a
# thickness below EPS is snapped to 0 - that is how pinch-outs and lenses are
# born (a layer is thin only where the data say so).

import math

from InfraGeology import GeoData as GD
from InfraGeology.Interp import Interpolator

EPS = 1e-3          # thickness below this is a pinch-out (metres)


class Surfaces:
    def __init__(self, data, method="tps", smoothing=0.0, base=None,
                 eps=EPS):
        self.data = data
        self.n = len(data["layers"])
        self.eps = eps
        self.method = method
        self.smoothing = smoothing
        self._interp = []
        self._empty = []
        lowest = []
        for k in range(self.n):
            pts = GD.horizon_points(data, k)
            lowest.extend(p[2] for p in pts)
            self._interp.append(Interpolator(pts, method, smoothing) if pts else None)
            self._empty.append(not pts)
        gp = GD.gwl_points(data)
        self._gwl = Interpolator(gp, method, smoothing) if gp else None
        for bh in data["boreholes"]:
            lowest.append(float(bh["z"]) - GD.borehole_depth(bh))
        self._zmin = min(lowest) if lowest else 0.0
        self._zmax = max(lowest) if lowest else 0.0
        if base is None:
            base = self._zmin - max(2.0, 0.15 * (self._zmax - self._zmin))
        self.base = float(base)

    # -- stack ---------------------------------------------------------------
    def raw_values(self, k, xs, ys):
        it = self._interp[k] if 0 <= k < self.n else None
        if it is None:
            return None
        return it.values(xs, ys)

    def stack_many(self, xs, ys):
        """[z_0 .. z_n] at every point: a list (per horizon) of lists."""
        N = len(xs)
        out = []
        prev = None
        for k in range(self.n):
            raw = self.raw_values(k, xs, ys)
            if k == 0:
                cur = raw if raw is not None else [0.0] * N
            elif raw is None:
                cur = list(prev)                # no data: the layer above is as thick as it is
            else:
                cur = [min(r, p) for r, p in zip(raw, prev)]
            cur = [max(c, self.base) for c in cur]
            if k > 0:
                cur = [p if p - c < self.eps else c for c, p in zip(cur, prev)]
            cur = [self.base if c - self.base < self.eps else c for c in cur]
            out.append(cur)
            prev = cur
        out.append([self.base] * N)
        return out

    def stack(self, x, y):
        st = self.stack_many([x], [y])
        return [col[0] for col in st]

    def gwl_values(self, xs, ys):
        if self._gwl is None:
            return None
        return self._gwl.values(xs, ys)

    def gwl(self, x, y):
        v = self.gwl_values([x], [y])
        return None if v is None else v[0]

    def thickness(self, k, x, y):
        st = self.stack(x, y)
        return st[k] - st[k + 1]

    def layer_at(self, x, y, z):
        """Index of the layer that contains the point, or -1."""
        st = self.stack(x, y)
        for k in range(self.n):
            if st[k] >= z > st[k + 1]:
                return k
        return -1

    # -- grid ----------------------------------------------------------------
    def grid(self, xs, ys):
        """Horizons on a rectangular grid: heights[k][j][i] for x = xs[i],
        y = ys[j] (k = 0..n)."""
        X, Y = [], []
        for y in ys:
            for x in xs:
                X.append(x)
                Y.append(y)
        st = self.stack_many(X, Y)
        nx = len(xs)
        res = []
        for col in st:
            res.append([col[j * nx:(j + 1) * nx] for j in range(len(ys))])
        gw = self.gwl_values(X, Y)
        gwl = None if gw is None else [gw[j * nx:(j + 1) * nx] for j in range(len(ys))]
        return res, gwl


def volume_check(surf, domain, step):
    """Volume of every layer by the same piecewise rule as the solids (used by
    tests / reports): average thickness over the cell centres."""
    x0, x1, y0, y1 = domain
    nx = max(1, int(math.ceil((x1 - x0) / step)))
    ny = max(1, int(math.ceil((y1 - y0) / step)))
    dx, dy = (x1 - x0) / nx, (y1 - y0) / ny
    vol = [0.0] * surf.n
    for j in range(ny):
        for i in range(nx):
            st = surf.stack(x0 + (i + 0.5) * dx, y0 + (j + 0.5) * dy)
            for k in range(surf.n):
                vol[k] += (st[k] - st[k + 1]) * dx * dy
    return vol
