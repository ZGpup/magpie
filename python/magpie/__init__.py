"""magpie — 2D irregular nesting (polygon packing) with hole nesting + sheet bin-packing.

Public API (drop-in compatible with ``irregular-polygon-packing-with-holes``):
    pack(parts, sheets, ...) -> PackResult
    Part, Sheet, Placement, PackResult, AffineTransform

Backed by the sparrow optimizer via the ``magpie._core`` Rust extension (built with maturin).
"""

from __future__ import annotations

from .models import PackResult, Part, Placement, Sheet
from .pack import pack
from .transforms import AffineTransform

__version__ = "0.1.0"

__all__ = [
    "pack",
    "Part",
    "Sheet",
    "Placement",
    "PackResult",
    "AffineTransform",
    "core_version",
    "__version__",
]


def core_version() -> str:
    """Return the ``magpie._core`` (Rust/sparrow) extension version string.

    Requires the compiled extension (``maturin develop`` or the Docker image). Raises ImportError
    with a helpful message if it is not present.
    """
    try:
        from . import _core  # compiled extension; only present after a maturin build
    except ImportError as exc:  # pragma: no cover - depends on build state
        raise ImportError(
            "magpie._core is not built. Run `maturin develop` (or use the Docker image). "
            f"Underlying error: {exc}"
        ) from exc
    return _core.version()
