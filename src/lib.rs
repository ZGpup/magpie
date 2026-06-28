//! `magpie._core` — the Rust extension module for magpie.
//!
//! A thin pyo3 binding over the **sparrow** fork's nesting optimizer (a custom strip-packing
//! heuristic extended with cut-bar bin-packing + hole nesting). All algorithm logic lives in
//! `sparrow`; this layer only marshals JSON across the Python boundary. The Python package
//! (`magpie.pack`) builds the jagua-rs `ExtSPInstance` JSON, calls [`pack`], and reconstructs
//! placements (sheet assignment, hole-nesting parentage) from the returned solution JSON.

use std::time::Duration;

use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;

// Reach jagua-rs through sparrow's re-export so we use the *same* (patched, hole-bridging) crate
// the optimizer was built against — not a separate crates.io copy whose types would not unify.
use sparrow::config::DEFAULT_SPARROW_CONFIG;
use sparrow::jagua_rs;
use sparrow::run::solve_live;

use jagua_rs::Instant;
use jagua_rs::io::import::Importer;
use jagua_rs::probs::spp::io::ext_repr::{ExtSPInstance, ExtSPSolution};
use jagua_rs::probs::spp::io::{export, import_instance};

/// Version string for the compiled extension (confirms the maturin/pyo3 build + sparrow link).
#[pyfunction]
fn version() -> String {
    format!(
        "magpie._core {} (pyo3, sparrow backend)",
        env!("CARGO_PKG_VERSION")
    )
}

/// Run the sparrow optimizer on an SPP instance and return the solution as JSON.
///
/// `instance_json` is a jagua-rs `ExtSPInstance` (`name`, `strip_height`, `items[]`); items may be
/// `simple_polygon` or `polygon` (outer + inner rings — sparrow bridges holes so parts nest inside
/// one another's voids). The result is a jagua-rs `ExtSPSolution` (`strip_width`,
/// `layout.placed_items[]` each with `rotation` + `translation`, `density`).
///
/// Bin-packing mode: pass `bin_width` (sheet width) and optionally `bar_kerf` to inject full-height
/// cut bars so the single strip packs as a row of fixed-width sheets with no part straddling a
/// boundary. Omit `bin_width` for plain strip packing.
///
/// `min_item_separation` / `poly_simpl_tolerance` override the matching sparrow importer defaults
/// when given. The optimizer runs for `explore_secs` then `compress_secs`; `seed` makes it
/// reproducible.
///
/// `live_svg_path` (when given) streams the current best solution to that SVG file throughout the
/// run for live viewing; its parent directory must already exist. `None` runs fully headless.
#[pyfunction]
#[pyo3(signature = (
    instance_json,
    *,
    bin_width = None,
    bar_kerf = None,
    min_item_separation = None,
    poly_simpl_tolerance = None,
    seed = 0,
    explore_secs = 540.0,
    compress_secs = 60.0,
    live_svg_path = None,
))]
#[allow(clippy::too_many_arguments)]
fn pack(
    py: Python<'_>,
    instance_json: &str,
    bin_width: Option<f32>,
    bar_kerf: Option<f32>,
    min_item_separation: Option<f32>,
    poly_simpl_tolerance: Option<f32>,
    seed: u64,
    explore_secs: f64,
    compress_secs: f64,
    live_svg_path: Option<String>,
) -> PyResult<String> {
    let ext_instance: ExtSPInstance = serde_json::from_str(instance_json)
        .map_err(|e| PyValueError::new_err(format!("invalid instance JSON: {e}")))?;

    let cfg = DEFAULT_SPARROW_CONFIG;
    let importer = Importer::new(
        cfg.cde_config,
        poly_simpl_tolerance.or(cfg.poly_simpl_tolerance),
        min_item_separation.or(cfg.min_item_separation),
        cfg.narrow_concavity_cutoff_ratio,
    );

    let mut instance = import_instance(&importer, &ext_instance)
        .map_err(|e| PyValueError::new_err(format!("import failed: {e}")))?;

    // Bin mode: bars live on `base_strip` and are regenerated on every resize, so they persist
    // through the whole optimization. `bin_width == None` => plain strip packing.
    if let Some(bw) = bin_width {
        instance.base_strip.bin_width = Some(bw);
        if let Some(bk) = bar_kerf {
            instance.base_strip.bar_kerf = bk;
        }
    }

    let epoch = Instant::now();
    // Release the GIL for the long CPU-bound optimization so the calling Python thread
    // (e.g. a progress/countdown timer) keeps running while sparrow works.
    let solution = py.detach(|| {
        solve_live(
            instance.clone(),
            seed,
            Duration::from_secs_f64(explore_secs.max(0.0)),
            Duration::from_secs_f64(compress_secs.max(0.0)),
            live_svg_path,
        )
    });

    let ext_solution: ExtSPSolution = export(&instance, &solution, epoch);
    serde_json::to_string(&ext_solution)
        .map_err(|e| PyValueError::new_err(format!("serialize failed: {e}")))
}

/// The `magpie._core` module definition.
#[pymodule]
fn _core(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(version, m)?)?;
    m.add_function(wrap_pyfunction!(pack, m)?)?;
    m.add(
        "__doc__",
        "magpie Rust extension: pyo3 binding over the sparrow nesting optimizer.",
    )?;
    Ok(())
}
