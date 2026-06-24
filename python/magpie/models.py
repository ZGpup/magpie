"""Public data models for magpie's packing API.

Intentionally a **drop-in match** for ``irregular-polygon-packing-with-holes`` (packaide) so a
consumer can swap ``from irregular_polygon_packing_with_holes import Part, Sheet, pack`` for
``from magpie import Part, Sheet, pack`` unchanged. The backend is the sparrow optimizer
(custom strip packing with cut-bar bin-packing + hole nesting); see :mod:`magpie.pack`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import cached_property
from typing import Optional

from shapely.geometry import Polygon
from shapely.geometry.base import BaseGeometry

from .transforms import AffineTransform


@dataclass
class Part:
    """A part to place. ``polygon`` may carry interior rings (holes); with hole nesting on, a
    smaller part can be placed inside another part's hole. ``extra_geometry`` rides along and is
    transformed with the part (e.g. engraving layers) — see :meth:`PackResult.world_extra_geometry`.
    """

    id: str
    polygon: Polygon
    extra_geometry: dict[str, BaseGeometry] = field(default_factory=dict)


@dataclass
class Sheet:
    """A stock sheet. magpie packs onto a row of identical ``width`` x ``height`` sheets (the
    sparrow cut-bar mechanism), adding sheets as needed. ``existing_holes`` is accepted for
    packaide compatibility but not yet honored by the sparrow backend.
    """

    width: float
    height: float
    existing_holes: list[Polygon] = field(default_factory=list)


@dataclass
class Placement:
    """Where one part ended up. ``world_transform`` maps the part's original polygon to its packed
    pose. ``sheet_index`` is the 0-based sheet the part sits on. ``parent_id`` is set when the part
    was nested inside another part's hole (else ``None``)."""

    part_id: str
    parent_id: Optional[str]
    sheet_index: Optional[int]
    world_transform: AffineTransform


@dataclass
class PackResult:
    placements: list[Placement]
    unplaced: list[str]
    # part_id -> Part, so the world_* accessors can fetch original geometry. Not part of the
    # public repr; populated by magpie.pack.
    _parts: dict[str, Part] = field(default_factory=dict, repr=False)

    # --- cached lookup maps ---

    @cached_property
    def _placement_map(self) -> dict[str, Placement]:
        return {p.part_id: p for p in self.placements}

    @cached_property
    def _children_map(self) -> dict[str, list[str]]:
        cm: dict[str, list[str]] = {}
        for p in self.placements:
            if p.parent_id is not None:
                cm.setdefault(p.parent_id, []).append(p.part_id)
        return cm

    # --- public accessors ---

    def world_geometry(self, part_id: str) -> Polygon:
        """The part's polygon transformed to world coordinates."""
        pl = self._placement_map[part_id]
        return pl.world_transform.apply_to_geometry(self._parts[part_id].polygon)

    def world_extra_geometry(self, part_id: str, key: str) -> BaseGeometry:
        """An ``extra_geometry`` entry transformed to world coordinates."""
        pl = self._placement_map[part_id]
        return pl.world_transform.apply_to_geometry(self._parts[part_id].extra_geometry[key])

    def parent_of(self, part_id: str) -> Optional[str]:
        return self._placement_map[part_id].parent_id

    def children_of(self, part_id: str) -> list[str]:
        return self._children_map.get(part_id, [])
