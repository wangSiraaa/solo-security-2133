"""Pedal-coordinate -> terminal-grid geometry.

The foot-pedal assist board reports points in its own hinge-local sensor frame.
A calibration record supplies paired points ``(pedal_xy, terminal_xy)`` and the
current per-hinge affine map is fitted from them.  The board was *legally
rotated once* in the past, so an old rotation record is history only: the map
that binds a pedal landing to a button must be fitted from the **current**
same-version pairs that actually arrived at the terminal.

The binding rule is deliberately fail-closed: a pedal landing is bound to one
public button only when its *possible mapping footprint* (mapped point plus the
calibration/landing uncertainty) is fully inside that button's tile and does
not even graze a redaction (mask) block or any other anchored target.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from privacy_forwarder.engine import Rect

Point = Tuple[float, float]


# --------------------------------------------------------------------------- #
# Affine transforms
# --------------------------------------------------------------------------- #

@dataclass(frozen=True)
class Affine:
    """``dst_x = a*src_x + b*src_y + c``, ``dst_y = d*src_x + e*src_y + f``."""

    a: float
    b: float
    c: float
    d: float
    e: float
    f: float

    def apply(self, p: Point) -> Point:
        x, y = p
        return (self.a * x + self.b * y + self.c,
                self.d * x + self.e * y + self.f)

    def inverse(self) -> "Affine":
        # Invert the homogeneous matrix [[a,b,c],[d,e,f],[0,0,1]].
        det = self.a * self.e - self.b * self.d
        if abs(det) < 1e-12:
            raise ValueError("affine transform is singular")
        ia = self.e / det
        ib = -self.b / det
        id_ = -self.d / det
        ie = self.a / det
        ic = -(ia * self.c + ib * self.f)
        iff = -(id_ * self.c + ie * self.f)
        return Affine(ia, ib, ic, id_, ie, iff)

    def as_dict(self) -> Dict[str, float]:
        return {"a": self.a, "b": self.b, "c": self.c,
                "d": self.d, "e": self.e, "f": self.f}

    @staticmethod
    def from_dict(d: Dict[str, float]) -> "Affine":
        return Affine(float(d["a"]), float(d["b"]), float(d["c"]),
                      float(d["d"]), float(d["e"]), float(d["f"]))


def _solve3(rows: Sequence[Sequence[float]], rhs: Sequence[float]) -> List[float]:
    """Gaussian elimination with partial pivoting for a 3x3 system."""
    m = [list(map(float, rows[i])) + [float(rhs[i])] for i in range(3)]
    for col in range(3):
        piv = max(range(col, 3), key=lambda r: abs(m[r][col]))
        if abs(m[piv][col]) < 1e-12:
            raise ValueError("degenerate calibration points (collinear)")
        m[col], m[piv] = m[piv], m[col]
        piv_val = m[col][col]
        for j in range(col, 4):
            m[col][j] /= piv_val
        for r in range(3):
            if r == col:
                continue
            factor = m[r][col]
            for j in range(col, 4):
                m[r][j] -= factor * m[col][j]
    return [m[i][3] for i in range(3)]


def non_collinear(points: Sequence[Point]) -> bool:
    if len(points) < 3:
        return False
    (x1, y1), (x2, y2), (x3, y3) = points[:3]
    return abs((x2 - x1) * (y3 - y1) - (y2 - y1) * (x3 - x1)) > 1e-9


def fit_affine(src: Sequence[Point], dst: Sequence[Point]) -> Affine:
    """Fit an affine map from paired source->destination points.

    Three non-collinear pairs determine the map exactly; any additional pairs
    are used by the caller for the residual / sufficiency checks.
    """
    if len(src) != len(dst) or len(src) < 3:
        raise ValueError("need at least 3 paired points to fit an affine map")
    idx = None
    for i in range(len(src)):
        for j in range(i + 1, len(src)):
            for k in range(j + 1, len(src)):
                if non_collinear([src[i], src[j], src[k]]):
                    idx = (i, j, k)
                    break
            if idx:
                break
        if idx:
            break
    if idx is None:
        raise ValueError("calibration source points are all collinear")
    i, j, k = idx
    s = [src[i], src[j], src[k]]
    t = [dst[i], dst[j], dst[k]]
    rows = [[s[n][0], s[n][1], 1.0] for n in range(3)]
    coef_x = _solve3(rows, [t[n][0] for n in range(3)])
    coef_y = _solve3(rows, [t[n][1] for n in range(3)])
    return Affine(coef_x[0], coef_x[1], coef_x[2],
                  coef_y[0], coef_y[1], coef_y[2])


def residual_max(aff: Affine, src: Sequence[Point], dst: Sequence[Point]) -> float:
    worst = 0.0
    for s, t in zip(src, dst):
        m = aff.apply(s)
        worst = max(worst, math.hypot(m[0] - t[0], m[1] - t[1]))
    return worst


# --------------------------------------------------------------------------- #
# Footprint / grazing geometry
# --------------------------------------------------------------------------- #

@dataclass(frozen=True)
class Footprint:
    """The possible mapped area of one pedal landing.

    ``half`` is the uncertainty half-extent in terminal pixels (fit residual
    plus pedal repeatability).  Boundary contact is treated as a graze.
    """

    cx: float
    cy: float
    half: float

    @property
    def rect(self) -> Rect:
        return Rect(int(math.floor(self.cx - self.half)),
                    int(math.floor(self.cy - self.half)),
                    int(math.ceil(2 * self.half)),
                    int(math.ceil(2 * self.half)))

    def grazes(self, r: Rect) -> bool:
        """Inclusive overlap: touching an edge/corner counts as grazing."""
        x0, x1 = self.cx - self.half, self.cx + self.half
        y0, y1 = self.cy - self.half, self.cy + self.half
        return not (x1 < r.x or x0 > r.x + r.w
                    or y1 < r.y or y0 > r.y + r.h)

    def contained_in(self, r: Rect) -> bool:
        x0, x1 = self.cx - self.half, self.cx + self.half
        y0, y1 = self.cy - self.half, self.cy + self.half
        return (r.x <= x0 and x1 <= r.x + r.w
                and r.y <= y0 and y1 <= r.y + r.h)


def tile_rect_at(regions: Dict[str, object], rid: str, ci: int, cj: int) -> Rect:
    return regions[rid].tile_rect(ci, cj)  # type: ignore[attr-defined]


def rect_center(r: Rect) -> Point:
    return (r.x + r.w / 2.0, r.y + r.h / 2.0)


def find_grazes(fp: Footprint, obstacles: Iterable[Tuple[str, Rect]]) -> List[str]:
    """Return labels of every obstacle rect the footprint even touches."""
    return [label for label, r in obstacles if fp.grazes(r)]


def fully_inside_target(fp: Footprint, target: Rect) -> bool:
    return fp.contained_in(target)
