#!/usr/bin/env python3
"""Adapter: LayerAndPeak ``pieces.json`` -> a magpie-format instance JSON.

This converts the output of the user's older Packaide-based project
(``irregular-polygon-packing-with-holes`` / LayerAndPeak) into magpie's instance format
so it can be packed by ``magpie.pack``. It is intentionally a standalone script (not part
of the library) because it knows a *foreign*, project-specific input format.

Input format (observed):
    [ { "idx": <int>, "serialized": [ { "exterior": [[x,y],...], "holes": [[[x,y],...]] }, ... ] }, ... ]
  - coordinates are in millimetres,
  - a piece's ``serialized`` is a list of sub-polygons (usually 1; a MultiPolygon has >1),
  - each sub-polygon has an ``exterior`` ring and a list of ``holes``.

DOCUMENTED ASSUMPTIONS / DECISIONS (Phase 1):
  * Sheet size = ``desired_width_mm`` x ``desired_height_mm`` from ``config_used.json``
    (225 x 300 mm here), passed via --sheet-width/--sheet-height.
  * HOLES ARE DROPPED. jagua-rs 0.7.2 ignores item holes anyway (it packs the outer ring
    as solid). This means pieces with holes pack as if solid — relevant to the eventual
    "pack small parts into holes" goal, which is NOT a Phase-1 feature. (#holes is recorded
    in each piece's payload so nothing is silently lost.)
  * MULTI-POLYGON pieces are SPLIT into one magpie piece per sub-polygon (jagua-rs has no
    MultiPolygon support). The original piece idx + sub-index are kept in the payload, so
    the split is reversible. This can increase the piece count slightly (76 -> 77 here).
  * Rotations default to 8 (0,45,...,315) to match the old packer's "8 rotations".
  * Pieces are packed AS-IS (no extra separation added); they are assumed to already be the
    final/offset geometry that was packed.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# Make `magpie` importable when run from a checkout without installation.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "python"))

from magpie.instances import Instance, Piece, Sheet  # noqa: E402


def _strip_closing_vertex(ring: list[tuple[float, float]]) -> list[tuple[float, float]]:
    if len(ring) > 1 and ring[0] == ring[-1]:
        ring = ring[:-1]
    return ring


def _clean_ring(exterior: list[list[float]], simplify_tol: float) -> list[tuple[float, float]] | None:
    """Return a cleaned, jagua-valid outer ring (no holes), or None if degenerate.

    Why this is needed: the LAP rings come from an offset/buffer operation and contain
    sub-micron near-duplicate vertices and tiny spikes (e.g. x = 218.9999, 218.99991,
    218.99992). jagua-rs checks self-intersection on the RAW ring (before its own
    simplification), so such spikes make import fail. We repair with shapely's buffer(0)
    and reduce vertex count with simplify(); if a repair splits the ring, we keep the
    largest part. Falls back to coordinate rounding + dedup when shapely is unavailable.
    """
    pts = [(float(x), float(y)) for x, y in exterior]
    try:
        from shapely.geometry import Polygon  # optional; best-effort robust cleaning

        poly = Polygon(pts)
        if not poly.is_valid:
            poly = poly.buffer(0)  # standard self-intersection repair
        if simplify_tol > 0:
            poly = poly.simplify(simplify_tol, preserve_topology=True)
        geoms = list(poly.geoms) if poly.geom_type == "MultiPolygon" else [poly]
        geoms = [g for g in geoms if (not g.is_empty) and g.area > 0]
        if not geoms:
            return None
        biggest = max(geoms, key=lambda g: g.area)  # discard sliver artifacts from repair
        ring = _strip_closing_vertex([(float(x), float(y)) for x, y in biggest.exterior.coords])
        return ring if len(ring) >= 3 else None
    except ImportError:
        # stdlib fallback: round to ~1 micron and drop consecutive duplicates. Handles the
        # common spike case but cannot guarantee a self-intersection-free result.
        rounded = [(round(x, 3), round(y, 3)) for x, y in pts]
        deduped: list[tuple[float, float]] = []
        for p in rounded:
            if not deduped or deduped[-1] != p:
                deduped.append(p)
        deduped = _strip_closing_vertex(deduped)
        return deduped if len(deduped) >= 3 else None


def _load_extra_entries(baseplate_path: str | None, walls_path: str | None) -> list[dict]:
    """Normalize baseplate.json / walls.json into the same entry shape as pieces.json.

    These auxiliary files use a different, simpler layout than pieces.json — a single flat
    outer ring under ``points`` (no holes / sub-polygons):
        baseplate.json : { "points": [[x,y],...], "width", "height", "sheet_index" }
        walls.json     : [ { "index": <int>, "points": [[x,y],...], "width", "height" }, ... ]
    The old packer included these in the layout, so they must be in the comparison too.
    """
    entries: list[dict] = []
    if baseplate_path:
        bp = json.loads(Path(baseplate_path).read_text())
        entries.append({"idx": "baseplate", "serialized": [{"exterior": bp["points"], "holes": []}]})
    if walls_path:
        for w in json.loads(Path(walls_path).read_text()):
            entries.append(
                {"idx": f"wall{w['index']}", "serialized": [{"exterior": w["points"], "holes": []}]}
            )
    return entries


def convert(
    pieces: list[dict], sheet: Sheet, rotations: list[float] | None, name: str, simplify_tol: float
) -> Instance:
    out_pieces: list[Piece] = []
    n_holes_dropped = 0
    n_multipolygon = 0

    for entry in pieces:
        orig_idx = entry["idx"]
        sub_polys = entry["serialized"]
        if len(sub_polys) > 1:
            n_multipolygon += 1
        for sub_i, sub in enumerate(sub_polys):
            exterior = _clean_ring(sub["exterior"], simplify_tol)
            if exterior is None:
                continue  # degenerate after cleaning; skip (jagua-rs requires >= 3 vertices)
            holes = sub.get("holes") or []
            n_holes_dropped += len(holes)
            out_pieces.append(
                Piece(
                    id=len(out_pieces),  # consecutive 0..N-1 (assigned again by the adapter)
                    polygon=exterior,
                    payload={
                        "lap_orig_idx": orig_idx,
                        "lap_sub_index": sub_i,
                        "lap_n_sub": len(sub_polys),
                        "lap_n_holes_dropped": len(holes),
                    },
                )
            )

    print(
        f"converted {len(pieces)} LAP pieces -> {len(out_pieces)} magpie pieces "
        f"({n_multipolygon} multi-polygon split, {n_holes_dropped} holes dropped)",
        file=sys.stderr,
    )
    return Instance(name=name, pieces=out_pieces, sheet=sheet, allowed_orientations_deg=rotations)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pieces_json", help="path to LayerAndPeak pieces.json")
    ap.add_argument("--out", required=True, help="output magpie-format instance JSON")
    ap.add_argument("--sheet-width", type=float, default=225.0, help="sheet width mm (default 225)")
    ap.add_argument("--sheet-height", type=float, default=300.0, help="sheet height mm (default 300)")
    ap.add_argument("--stock", type=int, default=80, help="sheets available (default 80)")
    ap.add_argument(
        "--rotations",
        default="0,45,90,135,180,225,270,315",
        help="allowed rotations in degrees, or 'continuous' (default: 8 rotations)",
    )
    ap.add_argument("--baseplate", default=None, help="path to baseplate.json (added as a piece)")
    ap.add_argument("--walls", default=None, help="path to walls.json (each wall added as a piece)")
    ap.add_argument("--name", default="lap-order", help="instance name")
    ap.add_argument(
        "--simplify-tol",
        type=float,
        default=0.02,
        help="shapely simplify tolerance in mm (default 0.02 ~= 20 microns; 0 disables)",
    )
    args = ap.parse_args()

    pieces = json.loads(Path(args.pieces_json).read_text())
    pieces = pieces + _load_extra_entries(args.baseplate, args.walls)
    rotations = None if args.rotations.strip().lower() == "continuous" else [
        float(x) for x in args.rotations.split(",") if x.strip()
    ]
    sheet = Sheet(width=args.sheet_width, height=args.sheet_height, stock=args.stock)
    instance = convert(pieces, sheet, rotations, args.name, args.simplify_tol)
    instance.to_json(args.out)
    print(f"wrote {args.out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
