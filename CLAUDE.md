# CLAUDE.md — magpie (operational notes for Claude Code)

2D irregular nesting (polygon packing) exposed to Python. magpie is a thin **maturin + pyo3**
binding over the **sparrow** strip-packing optimizer — our fork that adds **cut-bar bin-packing**
and **hole nesting** on top of jagua-rs. All algorithm logic lives in sparrow; magpie marshals
geometry in/out and reconstructs placements. Human-facing docs (API, params, results) are in
[README.md](README.md) — don't duplicate them here.

The public API is a **drop-in match** for `irregular-polygon-packing-with-holes` (packaide), so
LayerAndPeak can swap one import. Don't break that surface (`Part`, `Sheet`, `Placement`,
`PackResult`, `pack`).

## Architecture (layers)
- `python/magpie/models.py` — public dataclasses `Part` / `Sheet` / `Placement` / `PackResult`
  (packaide-compatible, incl. `world_geometry` / `parent_of` / `children_of`).
- `python/magpie/adapter.py` — **the only code that knows the jagua-rs JSON schema.** Converts a
  `Part` list → jagua-rs SPP `ExtSPInstance` (items as `simple_polygon` or `polygon` with
  outer+inner rings; ids consecutive from 0; closing/duplicate vertices stripped).
- `python/magpie/transforms.py` — `AffineTransform` (rotation-then-translation; `apply_to_geometry`).
- `python/magpie/pack.py` — `pack(parts, sheets, ...)`: build instance → call `_core.pack` →
  reconstruct each placement's world pose, **sheet_index** (`floor(rep_x / pitch)`), and
  **parent_id** (a part whose interior point lies in another part's world hole).
- `src/lib.rs` — Rust extension `magpie._core`: `pack(instance_json, bin_width, bar_kerf, …) → json`
  and `version()`. Imports → sets `base_strip.bin_width`/`bar_kerf` → `sparrow::run::solve` → export.
- `python/magpie/__main__.py` — CLI (`version`, `demo`).

## Dependency model (sparrow + jagua-rs)
- magpie depends on the **sparrow crate**, which vendors the patched jagua-rs at
  `vendor/jagua-rs/` and re-exports it as `sparrow::jagua_rs`. magpie reaches jagua-rs **only**
  through `sparrow::jagua_rs` — never add a separate `jagua-rs` dep, or you get two distinct
  crates whose types don't unify (the "one-crate rule").
- `Cargo.toml` uses a local **path** dep for dev (`sparrow = { path = "../sparrow" }`); pin to the
  published fork for shipping (`git = "…", tag = "…"`). No separate jagua-rs fork is needed — the
  patch rides inside the sparrow repo's `vendor/`.

## Build / test
```bash
python -m venv .venv && source .venv/bin/activate && pip install maturin pytest
maturin develop --release            # compiles sparrow + jagua-rs (~1 min first time)
python -m pytest -q                   # pure-Python tests always run; _core tests if built
python -m magpie demo
```
Build in `--release` — sparrow's optimizer is far too slow in a debug build to converge in a
sensible `time_budget`.

## HARD RULES / gotchas
- **Hole nesting is incompatible with item separation.** A separation offset dilates the
  hole-bridge ε-slit shut and re-seals the void. `pack()` therefore maps `offset` → cut-bar
  **`bar_kerf`** only and keeps `min_item_separation = None` whenever any part has holes;
  `item_separation` is allowed only on hole-free instances.
- **Sheet assignment & world coords use the ORIGINAL polygon.** sparrow bridges holes internally,
  but the exported `ExtTransformation` maps from the original input vertices to world coords
  (confirmed by `sparrow/tools/split_sheets.py`). So transform `Part.polygon` directly; don't
  re-bridge in Python.
- **Runtime ≈ `time_budget`**, and results are reproducible in structure but **not** bit-identical
  (sparrow runs parallel workers; float order varies by sub-micron). Don't assert exact equality.
- **jagua-rs is fast-moving** — verify the SPP schema against `vendor/jagua-rs/.../spp/io/ext_repr.rs`
  in the sparrow repo before touching `adapter.py` or `src/lib.rs`.

## Legacy (pre-sparrow, no longer on the pack path)
`instances.py`, `registry.py`, `scripts/convert_lap_pieces.py`, and the `Dockerfile`/`Makefile`
date from the original `lbf`/BPP "Phase 1" and are not used by the current `pack()`. Leave them or
clean them up, but don't wire them back in.
