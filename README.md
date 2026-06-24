# magpie

A Python library for **2D irregular nesting** (packing complex polygons onto sheets) with two
headline features:

- **Hole nesting** — a smaller part placed entirely inside a larger part's interior void is
  feasible, so contour rings nest inside one another and density goes up.
- **Sheet bin-packing** — parts are tiled onto a row of identical fixed-size sheets (via
  full-height "cut bars") so no part straddles a sheet boundary.

magpie is a thin [maturin](https://www.maturin.rs/) + [pyo3](https://pyo3.rs/) binding over the
[**sparrow**](https://github.com/JeroenGar/sparrow) strip-packing optimizer — specifically our fork
that adds the cut-bar and hole-nesting features on top of
[jagua-rs](https://github.com/JeroenGar/jagua-rs). All algorithm logic lives in the sparrow crate;
magpie just marshals geometry in/out and reconstructs placements.

## Public API

The API is a **drop-in match** for `irregular-polygon-packing-with-holes` (the previous
Packaide-based packer), so a consumer can swap one import:

```python
from magpie import Part, Sheet, pack          # was: from irregular_polygon_packing_with_holes import ...
from shapely.geometry import Polygon

frame = Part(id="frame", polygon=Polygon(
    [(0, 0), (80, 0), (80, 80), (0, 80)],
    [[(20, 20), (60, 20), (60, 60), (20, 60)]],   # interior hole
))
tile = Part(id="tile", polygon=Polygon([(0, 0), (30, 0), (30, 30), (0, 30)]))

result = pack(
    [frame, tile],
    [Sheet(width=600, height=300)],
    rotations=4, offset=1.0, seed=0, time_budget=10.0,
)

for p in result.placements:
    world = result.world_geometry(p.part_id)         # part's polygon in packed coords
    print(p.part_id, p.sheet_index, p.parent_id)
result.parent_of("tile")     # -> "frame"  (tile nested inside the frame's hole)
result.unplaced              # ids that did not fit (empty for a strip packer that grows)
```

`Part(id, polygon, extra_geometry={})`, `Sheet(width, height, existing_holes=[])`,
`Placement(part_id, parent_id, sheet_index, world_transform)`, and
`PackResult(placements, unplaced)` mirror the packaide models, including
`world_geometry` / `world_extra_geometry` / `parent_of` / `children_of`.

### `pack()` parameters

| param | meaning |
|-------|---------|
| `rotations` | number of evenly spaced allowed orientations (4 → 0/90/180/270). `<=0` → continuous |
| `offset` | inter-sheet **cut-bar kerf** (the gap between sheets) |
| `time_budget` | total optimizer seconds (split 0.8 explore / 0.2 compress); runtime ≈ this |
| `seed` | RNG seed (reproducible *structure*; see caveats) |
| `allow_hole_nesting` | honor each part's interior rings as nest-able voids (default `True`) |
| `item_separation` | optional part-to-part spacing; **incompatible with hole nesting** (see below) |
| `simplify_tolerance` | geometry-cleaning tolerance (input coord units); repairs near-duplicate/spike vertices before packing while preserving holes. `0` (default) = repair invalid only |

`tolerance`, `repeat_sheets`, `initial_rotation`, `show_progress`, `jostle*`, `best_fit` are
accepted for packaide signature compatibility.

Robustness: parts whose polygon is degenerate after cleaning, or that do not fit the strip height
(`Sheet.height`) in any allowed orientation, are returned in `result.unplaced` rather than aborting
the pack — so a single too-tall part (e.g. an oversized base plate) no longer panics the optimizer.
Real-world rings from offset/buffer ops usually need a small `simplify_tolerance` (jagua-rs rejects
sub-micron near-duplicate vertices); pass e.g. `simplify_tolerance=0.01` for mm-scale geometry.

### Divergences from packaide (by design)

- Sheets tile infinitely (sparrow grows the strip), so behaviour is always like
  `repeat_sheets=True`; a single `Sheet` describes the repeating `width × height` tile.
- `offset` maps to the **cut-bar** kerf only. Inter-*part* spacing is not applied by default,
  because a separation offset would dilate the hole-bridge slit shut and break nesting. Pass
  `item_separation` explicitly (and only on hole-free instances) if you need part spacing.
- Runtime ≈ `time_budget` regardless of instance size (sparrow uses the whole budget to maximise
  density), and results are reproducible in **structure** but not bit-identical floats — sparrow
  runs several parallel workers, so float accumulation order varies by sub-micron amounts.

## Build / local development

magpie is a mixed Rust/Python maturin project (Python under `python/`, the compiled extension
installed as `magpie._core`). It depends on the sparrow crate, which vendors the patched jagua-rs
internally and re-exports it (so magpie builds against the exact same jagua-rs the optimizer uses).

```bash
python -m venv .venv && source .venv/bin/activate
pip install maturin
maturin develop --release            # compiles sparrow + jagua-rs + the binding (~1 min first time)

python -c "import magpie; print(magpie.core_version())"
python -m magpie demo                 # pack a tiny frame+hole instance
python -m pytest -q                   # adapter/transform tests + (if built) end-to-end pack tests
```

The sparrow dependency is a local **path** during development (`Cargo.toml`:
`sparrow = { path = "../sparrow" }`) and should be pinned to the published fork for shipping, e.g.
`sparrow = { git = "https://github.com/<you>/sparrow", tag = "v0.1.0-magpie" }`.

## Results (through the magpie API)

- **`holes_synthetic`** (4 frames with voids + 4 small parts): all 8 placed, **all 4 smalls nested**
  into the frames' voids, no straddles.
- **`mount_rainier`** bin mode (61 real LayerAndPeak parts, 15 holey, `Sheet(598×298)`, 90 s):
  all 61 placed across **2 sheets**, 13 nested in holes, **no straddles** — reproducing the sparrow
  CLI headline result.

## License

TBD. jagua-rs and sparrow are MPL-2.0; magpie links sparrow as a Cargo dependency.
