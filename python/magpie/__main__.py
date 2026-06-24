"""magpie command-line interface.

    python -m magpie version    # print magpie + _core (sparrow) versions
    python -m magpie demo       # pack a tiny frame+hole instance and print the result
"""

from __future__ import annotations

import argparse

from . import __version__, core_version


def _cmd_version(_args: argparse.Namespace) -> int:
    print(f"magpie {__version__}")
    try:
        print(f"  _core: {core_version()}")
    except ImportError as exc:
        print(f"  _core: not built ({exc})")
    return 0


def _cmd_demo(args: argparse.Namespace) -> int:
    from shapely.geometry import Polygon

    from . import Part, Sheet, pack

    frame = Part(
        id="frame",
        polygon=Polygon(
            [(0, 0), (80, 0), (80, 80), (0, 80)],
            [[(20, 20), (60, 20), (60, 60), (20, 60)]],  # interior hole
        ),
    )
    tile = Part(id="tile", polygon=Polygon([(0, 0), (30, 0), (30, 30), (0, 30)]))

    result = pack(
        [frame, tile],
        [Sheet(width=200, height=100)],
        rotations=4,
        offset=1.0,
        seed=args.seed,
        time_budget=args.time_budget,
    )

    print(f"placed   : {[p.part_id for p in result.placements]}")
    print(f"unplaced : {result.unplaced}")
    for p in result.placements:
        print(
            f"  {p.part_id:>6}  sheet={p.sheet_index}  parent={p.parent_id}  "
            f"centroid={tuple(round(c, 2) for c in result.world_geometry(p.part_id).centroid.coords[0])}"
        )
    nested = result.parent_of("tile")
    print(f"tile nested in: {nested}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="magpie", description="2D irregular nesting (sparrow backend)")
    sub = parser.add_subparsers(dest="command", required=True)

    p_ver = sub.add_parser("version", help="print magpie + _core versions")
    p_ver.set_defaults(func=_cmd_version)

    p_demo = sub.add_parser("demo", help="pack a tiny frame+hole instance")
    p_demo.add_argument("--seed", type=int, default=0)
    p_demo.add_argument("--time-budget", type=float, default=5.0)
    p_demo.set_defaults(func=_cmd_demo)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
