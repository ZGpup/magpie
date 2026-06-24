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

from shapely.geometry import MultiPolygon, Polygon

from .models import Part

Point = tuple[float, float]


def clean_polygon(poly: Polygon, simplify_tolerance: float = 0.0) -> Polygon | None:
    """Repair a polygon into jagua-rs-importable form, **preserving interior holes**.

    Real-world rings (e.g. from an offset/buffer op) carry sub-micron near-duplicate
    vertices and tiny self-touching spikes. jagua-rs validates the *raw* ring before its own
    simplification and panics on degenerate edges / self-intersections, so we repair up front:
    ``buffer(0)`` when the polygon is invalid, then (when ``simplify_tolerance > 0``) a
    topology-preserving ``simplify`` to drop near-duplicate vertices while keeping every ring.
    If a repair splits the polygon we keep the largest part. Returns ``None`` if nothing valid
    with positive area remains. Rigid placement transforms map equally onto the original or the
    cleaned polygon, so callers may keep the original for world geometry.
    """
    if not isinstance(poly, Polygon) or poly.is_empty:
        return None
    if not poly.is_valid:
        poly = poly.buffer(0)
    if simplify_tolerance and simplify_tolerance > 0:
        poly = poly.simplify(simplify_tolerance, preserve_topology=True)
    if isinstance(poly, MultiPolygon):
        candidates = [g for g in poly.geoms if (not g.is_empty) and g.area > 0]
        if not candidates:
            return None
        poly = max(candidates, key=lambda g: g.area)
    if (not isinstance(poly, Polygon)) or poly.is_empty or poly.area <= 0:
        return None
    return poly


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


def _part_to_shape(
    part: Part, allow_hole_nesting: bool, simplify_tolerance: float
) -> dict[str, Any] | None:
    """A ``Part`` -> jagua-rs ``ExtShape``, or ``None`` if the polygon is degenerate after
    cleaning (the caller drops such parts to ``unplaced``)."""
    poly = part.polygon
    if not isinstance(poly, Polygon):
        raise TypeError(f"part {part.id!r}: polygon must be a shapely Polygon, got {type(poly).__name__}")
    cleaned = clean_polygon(poly, simplify_tolerance)
    if cleaned is None:
        return None
    outer = _ring_xy(cleaned.exterior.coords)
    if len(outer) < 3:
        return None

    inner = [_ring_xy(r.coords) for r in cleaned.interiors] if allow_hole_nesting else []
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
    simplify_tolerance: float = 0.0,
) -> tuple[dict[str, Any], list[str], list[str]]:
    """Build an ``ExtSPInstance`` dict, the parallel ``id_order`` (item-index -> part id), and the
    list of part ids that were dropped as degenerate after cleaning.

    Items are emitted with consecutive ``id`` from 0 (jagua-rs requires it); ``id_order`` recovers
    the original ``Part.id`` from a solution's ``item_id``. Parts whose polygon does not survive
    :func:`clean_polygon` are skipped (returned in ``skipped`` so the caller can mark them unplaced)
    rather than aborting the whole instance.
    """
    items: list[dict[str, Any]] = []
    id_order: list[str] = []
    skipped: list[str] = []

    for part in parts:
        shape = _part_to_shape(part, allow_hole_nesting, simplify_tolerance)
        if shape is None:
            skipped.append(part.id)
            continue
        item: dict[str, Any] = {"id": len(items), "demand": 1, "shape": shape}
        if allowed_orientations_deg is not None:
            item["allowed_orientations"] = [float(a) for a in allowed_orientations_deg]
        items.append(item)
        id_order.append(part.id)

    ext_instance = {"name": name, "strip_height": float(strip_height), "items": items}
    return ext_instance, id_order, skipped
