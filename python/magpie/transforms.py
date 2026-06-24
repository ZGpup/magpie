"""Composable 2D affine transforms (rotation-then-translation, as sparrow exports).

sparrow/jagua-rs report each placed item as an ``ExtTransformation`` = a rotation (degrees,
about the origin) followed by a translation, applied to the item's *original input* vertices.
:meth:`AffineTransform.apply_to_geometry` reproduces that on any Shapely geometry, so a part's
world pose is ``from_translation(tx, ty).compose(from_rotation_deg(rot))`` applied to its polygon.

Matrix layout: points are column vectors ``[x, y, 1]^T``; transforms are 3x3 matrices applied as
``M @ v``; composition is ``A.compose(B).matrix == A.matrix @ B.matrix`` (B applied first).
"""

from __future__ import annotations

import math
from typing import Tuple

import numpy as np
from shapely import affinity
from shapely.geometry.base import BaseGeometry


class AffineTransform:
    """Immutable 3x3 affine transform."""

    __slots__ = ("_m",)

    def __init__(self, matrix: np.ndarray) -> None:
        self._m = np.asarray(matrix, dtype=float).reshape(3, 3)

    @property
    def matrix(self) -> np.ndarray:
        return self._m

    # ------------------------------------------------------------------ factories

    @staticmethod
    def identity() -> "AffineTransform":
        return AffineTransform(np.eye(3))

    @staticmethod
    def from_translation(dx: float, dy: float) -> "AffineTransform":
        m = np.eye(3)
        m[0, 2] = dx
        m[1, 2] = dy
        return AffineTransform(m)

    @staticmethod
    def from_rotation_deg(
        angle_deg: float, pivot_x: float = 0.0, pivot_y: float = 0.0
    ) -> "AffineTransform":
        return AffineTransform.from_rotation_rad(math.radians(angle_deg), pivot_x, pivot_y)

    @staticmethod
    def from_rotation_rad(
        angle_rad: float, pivot_x: float = 0.0, pivot_y: float = 0.0
    ) -> "AffineTransform":
        c, s = math.cos(angle_rad), math.sin(angle_rad)
        t_to = np.array([[1, 0, pivot_x], [0, 1, pivot_y], [0, 0, 1]], float)
        r = np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]], float)
        t_back = np.array([[1, 0, -pivot_x], [0, 1, -pivot_y], [0, 0, 1]], float)
        return AffineTransform(t_to @ r @ t_back)

    # ------------------------------------------------------------------ operations

    def compose(self, other: "AffineTransform") -> "AffineTransform":
        """Return ``self ∘ other`` (``other`` is applied first to a point)."""
        return AffineTransform(self._m @ other._m)

    def apply_to_point(self, x: float, y: float) -> Tuple[float, float]:
        v = self._m @ np.array([x, y, 1.0])
        return float(v[0]), float(v[1])

    def apply_to_geometry(self, geom: BaseGeometry) -> BaseGeometry:
        """Apply this transform to any Shapely geometry."""
        m = self._m
        # shapely affine_transform wants [a, b, d, e, xoff, yoff] with
        # x' = a*x + b*y + xoff ; y' = d*x + e*y + yoff
        return affinity.affine_transform(
            geom, [m[0, 0], m[0, 1], m[1, 0], m[1, 1], m[0, 2], m[1, 2]]
        )

    # ------------------------------------------------------------------ utility

    def is_identity(self, tol: float = 1e-9) -> bool:
        return bool(np.allclose(self._m, np.eye(3), atol=tol))

    def __repr__(self) -> str:
        return f"AffineTransform(\n{self._m}\n)"

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, AffineTransform):
            return NotImplemented
        return bool(np.allclose(self._m, other._m, atol=1e-9))
