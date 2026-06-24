"""Per-piece payload registry — the metadata carry-through seam.

jagua-rs only ever refers to pieces by an integer id (0..N-1). The end goal of magpie is
to carry arbitrary per-piece metadata through a pack (engraving geometry, the three-colour
cut/engrave convention, the original part id, ...). This registry is that seam: a plain
``dict[piece_id, payload]`` populated by the adapter and returned on the result, so callers
can re-attach payloads to placed pieces after packing.

Phase 1 just stands the seam up; nothing downstream interprets the payload yet.
"""

from __future__ import annotations

from typing import Any, Iterator


class PieceRegistry:
    """Maps a stable per-piece id (the jagua-rs item id) to an arbitrary payload."""

    def __init__(self) -> None:
        self._by_id: dict[int, Any] = {}

    def register(self, piece_id: int, payload: Any) -> None:
        self._by_id[piece_id] = payload

    def get(self, piece_id: int, default: Any = None) -> Any:
        return self._by_id.get(piece_id, default)

    def as_dict(self) -> dict[int, Any]:
        return dict(self._by_id)

    def __getitem__(self, piece_id: int) -> Any:
        return self._by_id[piece_id]

    def __contains__(self, piece_id: int) -> bool:
        return piece_id in self._by_id

    def __len__(self) -> int:
        return len(self._by_id)

    def __iter__(self) -> Iterator[int]:
        return iter(self._by_id)

    def items(self):
        return self._by_id.items()
