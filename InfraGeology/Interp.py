# -*- coding: utf-8 -*-
# Infrastructure Workbench - InfraGeology/Interp.py
#
# Scattered-data interpolation of one surface z(x, y). Pure Python; numpy is
# used when it is importable (FreeCAD ships it), the result is the same.
#
# Methods:
#   "tps"    thin plate spline  (smooth, exact at the points)
#   "linear" radial basis phi = r (no overshoot, cone-like at the points)
#   "idw"    inverse distance weighting (never leaves the range of the data)
# Fewer than 3 points, or points on a line, fall back to a constant / linear
# interpolation along the line.

import math

try:
    import numpy as _np
except Exception:       # pragma: no cover
    _np = None

METHODS = ("tps", "linear", "idw")


class Interpolator:
    def __init__(self, pts, method="tps", smoothing=0.0):
        """pts: [(x, y, z, ...)]; smoothing >= 0 relaxes the surface away from
        the points (0 = exact)."""
        self.method = method if method in METHODS else "tps"
        self.pts = [(float(p[0]), float(p[1]), float(p[2])) for p in pts]
        self.smoothing = max(0.0, float(smoothing))
        self.kind = "empty"
        self._build()

    # -- construction --------------------------------------------------------
    def _build(self):
        n = len(self.pts)
        if n == 0:
            return
        xs = [p[0] for p in self.pts]
        ys = [p[1] for p in self.pts]
        self.cx = sum(xs) / n
        self.cy = sum(ys) / n
        span = max(max(xs) - min(xs), max(ys) - min(ys))
        self.scale = span if span > 1e-9 else 1.0
        if n == 1:
            self.kind = "const"
            self.z0 = self.pts[0][2]
            return
        if self._collinear():
            self.kind = "line"
            self._build_line()
            return
        if self.method == "idw":
            self.kind = "idw"
            return
        try:
            self._build_rbf()
            self.kind = "rbf"
        except Exception:
            self.kind = "idw"

    def _collinear(self):
        p0 = self.pts[0]
        # the farthest point from p0 gives the direction
        far = max(self.pts, key=lambda p: (p[0] - p0[0]) ** 2 + (p[1] - p0[1]) ** 2)
        dx, dy = far[0] - p0[0], far[1] - p0[1]
        L = math.hypot(dx, dy)
        if L < 1e-12:
            return True
        for p in self.pts:
            if abs((p[0] - p0[0]) * dy - (p[1] - p0[1]) * dx) / L > 1e-6 * max(1.0, L):
                return False
        return True

    def _build_line(self):
        p0 = self.pts[0]
        far = max(self.pts, key=lambda p: (p[0] - p0[0]) ** 2 + (p[1] - p0[1]) ** 2)
        dx, dy = far[0] - p0[0], far[1] - p0[1]
        L = math.hypot(dx, dy) or 1.0
        self._ox, self._oy, self._ux, self._uy = p0[0], p0[1], dx / L, dy / L
        pairs = sorted(((p[0] - p0[0]) * self._ux + (p[1] - p0[1]) * self._uy, p[2])
                       for p in self.pts)
        out = []
        for t, z in pairs:                      # equal parameters: average
            if out and abs(out[-1][0] - t) < 1e-9:
                out[-1] = (t, 0.5 * (out[-1][1] + z))
            else:
                out.append((t, z))
        self._line = out

    def _phi(self, r):
        if self.method == "linear":
            return r
        return r * r * math.log(r) if r > 1e-12 else 0.0

    def _build_rbf(self):
        n = len(self.pts)
        s = self.scale
        X = [((p[0] - self.cx) / s, (p[1] - self.cy) / s) for p in self.pts]
        Z = [p[2] for p in self.pts]
        m = n + 3
        lam = 1e-10 + self.smoothing
        if _np is not None:
            A = _np.zeros((m, m))
            xy = _np.array(X)
            d = _np.sqrt(((xy[:, None, :] - xy[None, :, :]) ** 2).sum(-1))
            A[:n, :n] = self._phi_np(d) + lam * _np.eye(n)
            A[:n, n] = 1.0
            A[:n, n + 1] = xy[:, 0]
            A[:n, n + 2] = xy[:, 1]
            A[n:, :n] = A[:n, n:].T
            b = _np.zeros(m)
            b[:n] = Z
            w = _np.linalg.solve(A, b)
            self._w = w
            self._X = xy
        else:
            A = [[0.0] * m for _ in range(m)]
            for i in range(n):
                for j in range(n):
                    A[i][j] = self._phi(math.hypot(X[i][0] - X[j][0], X[i][1] - X[j][1]))
                A[i][i] += lam
                A[i][n], A[i][n + 1], A[i][n + 2] = 1.0, X[i][0], X[i][1]
                A[n][i], A[n + 1][i], A[n + 2][i] = 1.0, X[i][0], X[i][1]
            b = list(Z) + [0.0, 0.0, 0.0]
            self._w = _solve(A, b)
            self._X = X

    def _phi_np(self, d):
        if self.method == "linear":
            return d
        with _np.errstate(divide="ignore", invalid="ignore"):
            out = d * d * _np.log(d)
        out[~_np.isfinite(out)] = 0.0
        return out

    # -- evaluation ----------------------------------------------------------
    def value(self, x, y):
        return self.values([x], [y])[0]

    def values(self, xs, ys):
        """z at every (xs[i], ys[i])."""
        if self.kind == "empty":
            return [0.0] * len(xs)
        if self.kind == "const":
            return [self.z0] * len(xs)
        if self.kind == "line":
            return [self._line_value(x, y) for x, y in zip(xs, ys)]
        if self.kind == "idw":
            return [self._idw(x, y) for x, y in zip(xs, ys)]
        return self._rbf_values(xs, ys)

    def _line_value(self, x, y):
        t = (x - self._ox) * self._ux + (y - self._oy) * self._uy
        L = self._line
        if t <= L[0][0]:
            return L[0][1]
        if t >= L[-1][0]:
            return L[-1][1]
        for i in range(1, len(L)):
            if t <= L[i][0]:
                t0, z0 = L[i - 1]
                t1, z1 = L[i]
                return z0 + (z1 - z0) * (t - t0) / (t1 - t0)
        return L[-1][1]

    def _idw(self, x, y):
        num = den = 0.0
        for px, py, pz in self.pts:
            d2 = (px - x) ** 2 + (py - y) ** 2
            if d2 < 1e-12:
                return pz
            w = 1.0 / d2
            num += w * pz
            den += w
        return num / den

    def _rbf_values(self, xs, ys):
        n = len(self.pts)
        s = self.scale
        if _np is not None:
            q = _np.column_stack([(_np.asarray(xs, float) - self.cx) / s,
                                  (_np.asarray(ys, float) - self.cy) / s])
            d = _np.sqrt(((q[:, None, :] - self._X[None, :, :]) ** 2).sum(-1))
            w = self._w
            z = self._phi_np(d).dot(w[:n]) + w[n] + w[n + 1] * q[:, 0] + w[n + 2] * q[:, 1]
            return [float(v) for v in z]
        w = self._w
        out = []
        for x, y in zip(xs, ys):
            qx, qy = (x - self.cx) / s, (y - self.cy) / s
            z = w[n] + w[n + 1] * qx + w[n + 2] * qy
            for i in range(n):
                z += w[i] * self._phi(math.hypot(qx - self._X[i][0], qy - self._X[i][1]))
            out.append(z)
        return out


def _solve(A, b):
    """Gaussian elimination with partial pivoting (fallback without numpy)."""
    n = len(b)
    M = [row[:] + [b[i]] for i, row in enumerate(A)]
    for c in range(n):
        p = max(range(c, n), key=lambda r: abs(M[r][c]))
        if abs(M[p][c]) < 1e-14:
            raise ValueError("singular")
        M[c], M[p] = M[p], M[c]
        for r in range(c + 1, n):
            f = M[r][c] / M[c][c]
            if f:
                for k in range(c, n + 1):
                    M[r][k] -= f * M[c][k]
    x = [0.0] * n
    for r in range(n - 1, -1, -1):
        x[r] = (M[r][n] - sum(M[r][k] * x[k] for k in range(r + 1, n))) / M[r][r]
    return x
