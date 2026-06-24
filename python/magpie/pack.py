"""magpie's packing API: ``pack(parts, sheets, ...) -> PackResult``.

Drop-in compatible with ``irregular-polygon-packing-with-holes`` (packaide), but backed by the
**sparrow** optimizer (custom strip packing + cut-bar bin-packing + hole nesting) via the
``magpie._core`` Rust extension.

Flow: build a jagua-rs ``ExtSPInstance`` from the parts (:mod:`magpie.adapter`), run the optimizer
(``_core.pack``), then reconstruct each placement's world pose, sheet index, and hole-nesting
parent from the returned ``ExtSPSolution``.

Notes / current divergences from packaide, all documented so callers aren't surprised:
  * Sheets tile infinitely (sparrow grows the strip), so behaviour is always like
    ``repeat_sheets=True``; a single ``Sheet`` describes the repeating tile (width x height).
  * ``offset`` maps to the inter-sheet cut-bar kerf. Inter-*part* spacing is NOT applied, because
    the separation offset would dilate the hole-bridge slit shut and break hole nesting. Use
    ``item_separation`` explicitly (and only on hole-free instances) if you need part spacing.
  * ``tolerance`` and the jostle/best_fit knobs are accepted for signature compatibility but not
    used by the sparrow backend.
  * Runtime is ~``time_budget`` seconds regardless of instance size (sparrow uses the whole budget
    to maximise density).
"""

from __future__ import annotations

import json
import math
from typing import Optional

from shapely.geometry import Polygon

from .adapter import parts_to_ext_instance
from .models import PackResult, Part, Placement, Sheet
from .transforms import AffineTransform


def _allowed_orientations(rotations: int, initial_rotation: float) -> list[float] | None:
    """Evenly spaced orientations, e.g. rotations=4 -> [0, 90, 180, 270] (+ initial offset).
    ``rotations <= 0`` means continuous rotation (None)."""
    if rotations is None or rotations <= 0:
        return None
    step = 360.0 / rotations
    return [(initial_rotation + i * step) % 360.0 for i in range(rotations)]


def pack(
    parts: list[Part],
    sheets: list[Sheet],
    *,
    rotations: int = 4,
    offset: float = 1.0,
    tolerance: float = 1.0,
    allow_hole_nesting: bool = True,
    repeat_sheets: bool = False,
    initial_rotation: float = 0.0,
    show_progress: bool = False,
    jostle: bool = False,
    jostle_step: float = 1.0,
    jostle_rounds: int = 5,
    best_fit: bool = False,
    # --- magpie/sparrow-specific knobs ---
    seed: int = 0,
    time_budget: float = 10.0,
    explore_secs: Optional[float] = None,
    compress_secs: Optional[float] = None,
    item_separation: Optional[float] = None,
) -> PackResult:
    """Pack ``parts`` onto a row of identical ``sheets`` and return a :class:`PackResult`.

    See the module docstring for the parameter mapping and current divergences from packaide.
    """
    if not parts:
        return PackResult(placements=[], unplaced=[], _parts={})
    if not sheets:
        raise ValueError("pack() requires at least one Sheet")

    # sparrow packs onto one repeating tile; only a single sheet size is supported.
    sizes = {(s.width, s.height) for s in sheets}
    if len(sizes) > 1:
        raise ValueError(
            f"sparrow backend supports a single sheet size; got {len(sizes)} distinct sizes"
        )
    sheet = sheets[0]
    bin_width = float(sheet.width)
    bar_kerf = float(offset)
    pitch = bin_width + bar_kerf

    any_holes = allow_hole_nesting and any(len(p.polygon.interiors) > 0 for p in parts)
    # Inter-part separation would dilate the hole-bridge slit shut, so only honor it when there
    # are no holes to nest into.
    min_item_separation = None
    if item_separation is not None:
        if any_holes:
            raise ValueError(
                "item_separation cannot be combined with hole nesting (it would re-seal hole "
                "slits); pass allow_hole_nesting=False or drop item_separation"
            )
        min_item_separation = float(item_separation)

    ext_instance, id_order = parts_to_ext_instance(
        parts,
        strip_height=float(sheet.height),
        allowed_orientations_deg=_allowed_orientations(rotations, initial_rotation),
        allow_hole_nesting=allow_hole_nesting,
        name="magpie",
    )

    if explore_secs is None or compress_secs is None:
        explore_secs = 0.8 * time_budget if explore_secs is None else explore_secs
        compress_secs = 0.2 * time_budget if compress_secs is None else compress_secs

    from . import _core  # compiled extension; imported lazily so adapter/models work without it

    solution_json = _core.pack(
        json.dumps(ext_instance),
        bin_width=bin_width,
        bar_kerf=bar_kerf,
        min_item_separation=min_item_separation,
        seed=int(seed),
        explore_secs=float(explore_secs),
        compress_secs=float(compress_secs),
    )
    solution = json.loads(solution_json)

    return _reconstruct(solution, parts, id_order, pitch)


def _reconstruct(
    solution: dict, parts: list[Part], id_order: list[str], pitch: float
) -> PackResult:
    parts_by_id = {p.id: p for p in parts}
    placed_items = solution.get("layout", {}).get("placed_items", [])

    # First pass: world transform + world polygon + sheet index for each placed part.
    records: list[dict] = []
    for placed in placed_items:
        part_id = id_order[int(placed["item_id"])]
        part = parts_by_id[part_id]
        tf = placed["transformation"]
        rot = float(tf["rotation"])
        tx, ty = (float(v) for v in tf["translation"])

        world_transform = AffineTransform.from_translation(tx, ty).compose(
            AffineTransform.from_rotation_deg(rot)
        )
        world_poly = world_transform.apply_to_geometry(part.polygon)

        # Sheet (lane) index from the part's interior point — robust to float noise on the edges.
        rep_x = world_poly.representative_point().x
        sheet_index = max(0, int(math.floor(rep_x / pitch)))

        records.append(
            {
                "part_id": part_id,
                "world_transform": world_transform,
                "world_poly": world_poly,
                "sheet_index": sheet_index,
            }
        )

    # Second pass: hole-nesting parentage. A part is a child of P if its interior point lies inside
    # one of P's world holes. Pick the smallest containing hole (most specific parent).
    holes_by_parent: list[tuple[str, Polygon]] = []
    for r in records:
        wp: Polygon = r["world_poly"]
        for ring in wp.interiors:
            holes_by_parent.append((r["part_id"], Polygon(ring)))

    placements: list[Placement] = []
    for r in records:
        child_pt = r["world_poly"].representative_point()
        best_parent: Optional[str] = None
        best_area = math.inf
        for parent_id, hole in holes_by_parent:
            if parent_id == r["part_id"]:
                continue
            if hole.area < best_area and hole.contains(child_pt):
                best_parent = parent_id
                best_area = hole.area
        placements.append(
            Placement(
                part_id=r["part_id"],
                parent_id=best_parent,
                sheet_index=r["sheet_index"],
                world_transform=r["world_transform"],
            )
        )

    placed_ids = {p.part_id for p in placements}
    unplaced = [pid for pid in id_order if pid not in placed_ids]

    return PackResult(placements=placements, unplaced=unplaced, _parts=parts_by_id)
