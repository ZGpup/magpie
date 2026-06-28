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
import os
from typing import Optional

from shapely import affinity
from shapely.geometry import Polygon

from .adapter import clean_polygon, parts_to_ext_instance
from .models import PackResult, Part, Placement, Sheet
from .transforms import AffineTransform

# Auto-refreshing page that polls the live SVG by name (~10 fps). Written next to the live SVG so a
# consumer can just open it in a browser to watch packing progress. ``{svg_name}`` is filled in.
_LIVE_VIEWER_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="utf-8">
    <title>magpie — live packing</title>
    <style>
        html, body {{ height:100%; width:100%; margin:0; padding:0; display:flex;
            justify-content:center; align-items:center; overflow:hidden; }}
        .container {{ position:relative; width:100%; height:100%; }}
        #solutionSVG {{ width:100%; height:100%; object-fit:contain; position:absolute;
            top:0; left:0; display:none; }}
        .placeholder {{ width:100%; height:100%; display:flex; justify-content:center;
            align-items:center; font-size:22px; color:#888; position:absolute;
            font-family:monospace; text-align:center; top:0; left:0; }}
    </style>
    <script>
        function updateSVG() {{
            const url = "{svg_name}?t=" + new Date().getTime();
            const tempImg = new Image();
            tempImg.onload = function() {{
                const img = document.getElementById("solutionSVG");
                img.src = url;
                img.style.display = "block";
                document.querySelector(".placeholder").style.display = "none";
            }};
            tempImg.src = url;
        }}
        setInterval(updateSVG, 100);
    </script>
</head>
<body>
<div class="container">
    <span class="placeholder">waiting for the optimizer to produce a first solution…</span>
    <img id="solutionSVG" />
</div>
</body>
</html>
"""


def _prepare_live_view(live_svg_path: str) -> None:
    """Ensure the live-SVG directory exists and drop an auto-refreshing viewer beside it.

    sparrow's ``SvgExporter`` writes ``live_svg_path`` on every improved solution but does not
    create its directory; we make it here and write ``live_viewer.html`` (which polls the SVG by
    name) so a consumer can open that file in a browser to watch packing. Best-effort: the viewer
    is a convenience, so a write failure never aborts a pack.
    """
    directory = os.path.dirname(os.path.abspath(live_svg_path))
    os.makedirs(directory, exist_ok=True)
    try:
        viewer = os.path.join(directory, "live_viewer.html")
        with open(viewer, "w") as fh:
            fh.write(_LIVE_VIEWER_HTML.format(svg_name=os.path.basename(live_svg_path)))
    except OSError:
        pass


def _allowed_orientations(rotations: int, initial_rotation: float) -> list[float] | None:
    """Evenly spaced orientations, e.g. rotations=4 -> [0, 90, 180, 270] (+ initial offset).
    ``rotations <= 0`` means continuous rotation (None)."""
    if rotations is None or rotations <= 0:
        return None
    step = 360.0 / rotations
    return [(initial_rotation + i * step) % 360.0 for i in range(rotations)]


def _fits_strip(
    poly: Polygon, orientations_deg: list[float] | None, strip_height: float, tol: float = 1e-6
) -> bool:
    """True if ``poly`` fits within ``strip_height`` in at least one allowed orientation.

    sparrow grows the strip in width but its height is fixed, so a part taller than the strip
    in every orientation can never be placed (the optimizer would otherwise run the strip width
    away to infinity and panic). For a discrete rotation set we test the axis-aligned bbox height
    at each angle; for continuous rotation we use the shorter side of the minimum rotated rectangle
    (the part's minimal width)."""
    if orientations_deg is None:
        mrr = poly.minimum_rotated_rectangle
        if not isinstance(mrr, Polygon) or mrr.is_empty:
            return False
        cs = list(mrr.exterior.coords)
        sides = [math.dist(cs[i], cs[i + 1]) for i in range(len(cs) - 1)]
        return bool(sides) and min(sides) <= strip_height + tol
    for a in orientations_deg:
        r = affinity.rotate(poly, a, origin=(0, 0), use_radians=False)
        minx, miny, maxx, maxy = r.bounds
        if (maxy - miny) <= strip_height + tol:
            return True
    return False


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
    simplify_tolerance: float = 0.0,
    live_svg_path: Optional[str] = None,
) -> PackResult:
    """Pack ``parts`` onto a row of identical ``sheets`` and return a :class:`PackResult`.

    See the module docstring for the parameter mapping and current divergences from packaide.

    ``simplify_tolerance`` (in input coordinate units) controls geometry cleaning before packing:
    each part is repaired and, when it is > 0, vertex-reduced with a topology-preserving simplify
    (see :func:`magpie.adapter.clean_polygon`). Parts that are degenerate after cleaning, or that
    do not fit the strip height in any allowed orientation, are returned in ``unplaced`` instead of
    aborting the pack.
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
    strip_height = float(sheet.height)
    orientations = _allowed_orientations(rotations, initial_rotation)

    # Clean each part once, then keep only those that survive cleaning AND fit the strip height in
    # some orientation. The rest are pre-unplaced (a too-tall part would otherwise run the strip
    # width away and panic the optimizer). Cleaning here also drives the fit test off repaired
    # geometry; the original parts are kept for world geometry (rigid transforms map onto either).
    packable: list[Part] = []
    pre_unplaced: list[str] = []
    for p in parts:
        cleaned = clean_polygon(p.polygon, simplify_tolerance) if isinstance(p.polygon, Polygon) else None
        if cleaned is None or not _fits_strip(cleaned, orientations, strip_height):
            pre_unplaced.append(p.id)
            continue
        packable.append(Part(id=p.id, polygon=cleaned, extra_geometry=p.extra_geometry))

    if not packable:
        return PackResult(placements=[], unplaced=[p.id for p in parts], _parts={p.id: p for p in parts})

    any_holes = allow_hole_nesting and any(len(p.polygon.interiors) > 0 for p in packable)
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

    # packable polygons are already cleaned, so no further simplify is needed in the adapter.
    ext_instance, id_order, skipped = parts_to_ext_instance(
        packable,
        strip_height=strip_height,
        allowed_orientations_deg=orientations,
        allow_hole_nesting=allow_hole_nesting,
        name="magpie",
        simplify_tolerance=0.0,
    )
    pre_unplaced.extend(skipped)

    if explore_secs is None or compress_secs is None:
        explore_secs = 0.8 * time_budget if explore_secs is None else explore_secs
        compress_secs = 0.2 * time_budget if compress_secs is None else compress_secs

    from . import _core  # compiled extension; imported lazily so adapter/models work without it

    # Live view: an explicit path wins, else the MAGPIE_LIVE_SVG env var (empty => off). When set,
    # sparrow streams the current best solution to the SVG and we drop a viewer next to it.
    live_path = live_svg_path or os.environ.get("MAGPIE_LIVE_SVG") or None
    if live_path:
        _prepare_live_view(live_path)

    solution_json = _core.pack(
        json.dumps(ext_instance),
        bin_width=bin_width,
        bar_kerf=bar_kerf,
        min_item_separation=min_item_separation,
        seed=int(seed),
        explore_secs=float(explore_secs),
        compress_secs=float(compress_secs),
        live_svg_path=live_path,
    )
    solution = json.loads(solution_json)

    # Reconstruct against the ORIGINAL parts (world transforms are rigid; they map onto the
    # original polygon just as onto the cleaned one), then fold in the pre-unplaced ids.
    result = _reconstruct(solution, parts, id_order, pitch)
    if pre_unplaced:
        placed = {pl.part_id for pl in result.placements}
        result.unplaced = [pid for pid in (id_order + pre_unplaced) if pid not in placed]
    return result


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
