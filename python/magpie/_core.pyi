"""Type stub for the magpie._core Rust extension (pyo3 binding over the sparrow optimizer)."""

def version() -> str:
    """Return the compiled extension's version string (confirms the build + sparrow link)."""
    ...

def pack(
    instance_json: str,
    *,
    bin_width: float | None = None,
    bar_kerf: float | None = None,
    min_item_separation: float | None = None,
    poly_simpl_tolerance: float | None = None,
    seed: int = 0,
    explore_secs: float = 540.0,
    compress_secs: float = 60.0,
    live_svg_path: str | None = None,
) -> str:
    """Run the sparrow optimizer on a jagua-rs ``ExtSPInstance`` JSON string.

    Returns a jagua-rs ``ExtSPSolution`` JSON string (``strip_width``, ``layout.placed_items``
    each with ``transformation`` = ``{rotation, translation}``, ``density``). Pass ``bin_width``
    (and optionally ``bar_kerf``) for bin-packing mode; omit for plain strip packing. When
    ``live_svg_path`` is given, the current best solution is streamed to that SVG during the run
    (its parent directory must already exist).
    """
    ...
