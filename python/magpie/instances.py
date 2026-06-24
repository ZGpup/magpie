"""magpie instance model + synthetic instance generator.

A magpie ``Instance`` is *our* representation of a nesting problem (independent of the
jagua-rs JSON schema). The adapter (:mod:`magpie.adapter`) converts it to jagua-rs's
bin-packing format. Keeping our own model means the public API does not change when the
fast-moving jagua-rs schema does.
"""

from __future__ import annotations

import json
import math
import random
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

Point = tuple[float, float]


@dataclass
class Piece:
    """A single part to be placed.

    ``id`` is a stable per-piece identifier. jagua-rs requires item ids to be consecutive
    integers starting at 0, so within an :class:`Instance` the pieces are expected to be
    ordered with ``id == index``. Any *original* id and arbitrary metadata can be carried
    in ``payload`` and recovered after packing via the :class:`magpie.registry.PieceRegistry`.
    """

    id: int
    polygon: list[Point]  # outer boundary only (Phase 1 ignores holes)
    payload: dict[str, Any] = field(default_factory=dict)


@dataclass
class Sheet:
    """The stock sheet (a jagua-rs *bin*). One rectangular sheet type for now."""

    width: float
    height: float
    stock: int = 100  # how many identical sheets are available
    cost: int = 1  # per-sheet cost (lbf minimizes total cost == #sheets used)


@dataclass
class Instance:
    """A complete nesting problem: pieces + the sheet they pack into."""

    name: str
    pieces: list[Piece]
    sheet: Sheet
    # None => continuous (free) rotation; [0.0] => no rotation; [a, b, ...] => discrete degrees.
    allowed_orientations_deg: list[float] | None = None

    # ---- serialization (magpie's own JSON format; NOT the jagua-rs schema) ----
    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "sheet": {
                "width": self.sheet.width,
                "height": self.sheet.height,
                "stock": self.sheet.stock,
                "cost": self.sheet.cost,
            },
            "allowed_orientations_deg": self.allowed_orientations_deg,
            "pieces": [
                {"id": p.id, "polygon": [[x, y] for x, y in p.polygon], "payload": p.payload}
                for p in self.pieces
            ],
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Instance":
        s = d["sheet"]
        sheet = Sheet(
            width=float(s["width"]),
            height=float(s["height"]),
            stock=int(s.get("stock", 100)),
            cost=int(s.get("cost", 1)),
        )
        pieces = [
            Piece(
                id=int(p["id"]),
                polygon=[(float(x), float(y)) for x, y in p["polygon"]],
                payload=dict(p.get("payload", {})),
            )
            for p in d["pieces"]
        ]
        return cls(
            name=str(d["name"]),
            pieces=pieces,
            sheet=sheet,
            allowed_orientations_deg=d.get("allowed_orientations_deg"),
        )

    def to_json(self, path: str | Path) -> None:
        Path(path).write_text(json.dumps(self.to_dict(), indent=2))

    @classmethod
    def from_json(cls, path: str | Path) -> "Instance":
        return cls.from_dict(json.loads(Path(path).read_text()))


# --------------------------------------------------------------------------------------
# Synthetic instance generator
# --------------------------------------------------------------------------------------
def _random_blob(
    rng: random.Random,
    n_vertices: int,
    base_radius: float,
    min_radius_frac: float = 0.45,
) -> list[Point]:
    """Generate one simple (non-self-intersecting) non-convex polygon.

    Vertices are sampled at jittered, *sorted* angles around the origin with strongly
    varying radii. Sorting the angles guarantees a star-shaped (hence simple) polygon;
    the varying radii guarantee concavities (non-convex). Centroid is near the origin —
    jagua-rs re-centers items anyway.
    """
    step = 2.0 * math.pi / n_vertices
    pts: list[Point] = []
    for i in range(n_vertices):
        angle = i * step + rng.uniform(-0.35, 0.35) * step
        r = base_radius * rng.uniform(min_radius_frac, 1.0)
        pts.append((round(r * math.cos(angle), 4), round(r * math.sin(angle), 4)))

    # Drop consecutive duplicates (extremely unlikely after rounding, but be safe).
    deduped: list[Point] = []
    for p in pts:
        if not deduped or deduped[-1] != p:
            deduped.append(p)
    return deduped


def generate_synthetic_instance(
    n: int = 100,
    *,
    seed: int = 0,
    min_vertices: int = 20,
    max_vertices: int = 60,
    # Default sized so ~100 parts overflow one sheet onto several (exercises the BPP
    # multi-sheet path, mirroring the real use case). Shrink for a single-sheet test.
    radius_range: tuple[float, float] = (18.0, 40.0),
    sheet: tuple[float, float] = (300.0, 300.0),
    stock: int = 40,
    rotations_deg: list[float] | None = (0.0, 90.0, 180.0, 270.0),
    name: str | None = None,
) -> Instance:
    """Build a stand-in instance of ~``n`` moderately complex non-convex polygons.

    Mirrors the shape of the user's real workload (~100 complex parts) so the runner is
    testable before real data arrives. Deterministic for a given ``seed``.
    """
    rng = random.Random(seed)
    pieces: list[Piece] = []
    for i in range(n):
        v = rng.randint(min_vertices, max_vertices)
        base_r = rng.uniform(*radius_range)
        poly = _random_blob(rng, v, base_r)
        # id == index keeps it directly compatible with jagua-rs's consecutive-id rule.
        pieces.append(Piece(id=i, polygon=poly, payload={"synthetic": True, "n_vertices": len(poly)}))

    return Instance(
        name=name or f"synthetic-{n}",
        pieces=pieces,
        sheet=Sheet(width=sheet[0], height=sheet[1], stock=stock),
        allowed_orientations_deg=list(rotations_deg) if rotations_deg is not None else None,
    )
