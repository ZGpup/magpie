#!/usr/bin/env python3
"""Generate a small magpie instance of basic geometric shapes (a simple benchmark).

Squares, rectangles, circles (polygon-approximated), triangles, regular pentagons/hexagons,
and a couple of non-convex stars. Pure stdlib so it runs anywhere. Writes a magpie-format
instance JSON; pack it with `python -m magpie pack <out> --work-dir <dir>`.
"""

from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "python"))

from magpie.instances import Instance, Piece, Sheet  # noqa: E402


def regular_polygon(n: int, r: float) -> list[tuple[float, float]]:
    return [
        (round(r * math.cos(2 * math.pi * i / n), 4), round(r * math.sin(2 * math.pi * i / n), 4))
        for i in range(n)
    ]


def rectangle(w: float, h: float) -> list[tuple[float, float]]:
    return [(0.0, 0.0), (w, 0.0), (w, h), (0.0, h)]


def star(n_points: int, r_outer: float, r_inner: float) -> list[tuple[float, float]]:
    pts = []
    for i in range(2 * n_points):
        r = r_outer if i % 2 == 0 else r_inner
        a = math.pi * i / n_points
        pts.append((round(r * math.cos(a), 4), round(r * math.sin(a), 4)))
    return pts


def build() -> list[tuple[str, list[tuple[float, float]]]]:
    """Return a list of (kind, polygon). A couple of each basic shape."""
    shapes: list[tuple[str, list[tuple[float, float]]]] = []
    # squares
    for s in (30.0, 45.0, 60.0):
        shapes.append(("square", rectangle(s, s)))
    # rectangles
    for w, h in ((70.0, 35.0), (90.0, 40.0), (50.0, 25.0)):
        shapes.append(("rectangle", rectangle(w, h)))
    # circles (48-gon approximations)
    for r in (20.0, 28.0, 35.0):
        shapes.append(("circle", regular_polygon(48, r)))
    # triangles (equilateral)
    for r in (30.0, 40.0):
        shapes.append(("triangle", regular_polygon(3, r)))
    # regular polygons
    shapes.append(("pentagon", regular_polygon(5, 32.0)))
    shapes.append(("hexagon", regular_polygon(6, 34.0)))
    # non-convex stars
    shapes.append(("star5", star(5, 38.0, 16.0)))
    shapes.append(("star6", star(6, 36.0, 18.0)))
    return shapes


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default="data/basic_shapes.json")
    ap.add_argument("--sheet-width", type=float, default=250.0)
    ap.add_argument("--sheet-height", type=float, default=250.0)
    ap.add_argument("--stock", type=int, default=10)
    ap.add_argument("--rotations", default="0,90,180,270")
    args = ap.parse_args()

    rotations = None if args.rotations.strip().lower() == "continuous" else [
        float(x) for x in args.rotations.split(",") if x.strip()
    ]
    pieces = [
        Piece(id=i, polygon=poly, payload={"kind": kind, "n_vertices": len(poly)})
        for i, (kind, poly) in enumerate(build())
    ]
    inst = Instance(
        name="basic-shapes",
        pieces=pieces,
        sheet=Sheet(args.sheet_width, args.sheet_height, stock=args.stock),
        allowed_orientations_deg=rotations,
    )
    inst.to_json(args.out)
    kinds = {}
    for p in pieces:
        kinds[p.payload["kind"]] = kinds.get(p.payload["kind"], 0) + 1
    print(f"wrote {args.out}: {len(pieces)} shapes -> {kinds}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
