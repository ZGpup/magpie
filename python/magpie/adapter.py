"""Adapter: magpie ``Part`` list -> jagua-rs ``ExtSPInstance`` JSON (the strip-packing schema).

This is the only place that knows the jagua-rs JSON schema, which is young and changing
(see CLAUDE.md): re-verify against ``vendor/jagua-rs`` before editing.

Schema (jagua-rs 0.7.2, spp variant):
  ExtSPInstance = { "name", "strip_height": f32, "items": [ExtItem...] }
  ExtItem  = { "id": u64, "demand": u64, "shape": ExtShape,
               "allowed_orientations": [deg]? (omit => continuous rotation),
               "min_quality": usize? (omit => max quality) }
  ExtShape = { "type": "simple_polygon", "data": [[x, y], ...] }                 # outer ring
           | { "type": "polygon", "data": {"outer": [[x,y]...], "inner": [[[x,y]...]...]} }

jagua-rs rules (it errors otherwise): item ids consecutive from 0; rings need >= 3 unique
vertices, no consecutive duplicates, non-zero area (winding is auto-corrected to CCW).
sparrow bridges a part's holes into its outer ring at import, so a part inside another part's
hole is feasible — we just hand over outer + inner rings and let the optimizer do the rest.
"""

from __future__ import annotations

from typing import Any, Sequence

from shapely.geometry import Polygon

from .models import Part

Point = tuple[float, float]


def _ring_xy(coords: Sequence[Sequence[float]]) -> list[list[float]]:
    """A shapely ring's coords -> ``[[x, y], ...]`` with the closing duplicate and any
    consecutive duplicate vertices removed (jagua-rs rejects both)."""
    pts: list[list[float]] = []
    for x, y in coords:
        xy = [float(x), float(y)]
        if not pts or pts[-1] != xy:
            pts.append(xy)
    # drop the closing vertex if it duplicates the first (shapely rings are closed)
    if len(pts) > 1 and pts[0] == pts[-1]:
        pts.pop()
    return pts


def _part_to_shape(part: Part, allow_hole_nesting: bool) -> dict[str, Any]:
    poly = part.polygon
    if not isinstance(poly, Polygon):
        raise TypeError(f"part {part.id!r}: polygon must be a shapely Polygon, got {type(poly).__name__}")
    outer = _ring_xy(poly.exterior.coords)
    if len(outer) < 3:
        raise ValueError(f"part {part.id!r}: outer ring has < 3 unique vertices")

    inner = [_ring_xy(r.coords) for r in poly.interiors] if allow_hole_nesting else []
    inner = [r for r in inner if len(r) >= 3]
    if inner:
        return {"type": "polygon", "data": {"outer": outer, "inner": inner}}
    return {"type": "simple_polygon", "data": outer}


def parts_to_ext_instance(
    parts: list[Part],
    *,
    strip_height: float,
    allowed_orientations_deg: list[float] | None,
    allow_hole_nesting: bool,
    name: str = "magpie",
) -> tuple[dict[str, Any], list[str]]:
    """Build an ``ExtSPInstance`` dict and the parallel ``id_order`` (item-index -> part id).

    Items are emitted with ``id == index`` (jagua-rs requires consecutive ids from 0); ``id_order``
    recovers the original ``Part.id`` from a solution's ``item_id``.
    """
    items: list[dict[str, Any]] = []
    id_order: list[str] = []

    for idx, part in enumerate(parts):
        item: dict[str, Any] = {
            "id": idx,
            "demand": 1,
            "shape": _part_to_shape(part, allow_hole_nesting),
        }
        if allowed_orientations_deg is not None:
            item["allowed_orientations"] = [float(a) for a in allowed_orientations_deg]
        items.append(item)
        id_order.append(part.id)

    ext_instance = {"name": name, "strip_height": float(strip_height), "items": items}
    return ext_instance, id_order
