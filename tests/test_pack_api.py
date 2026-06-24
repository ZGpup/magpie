"""Tests for magpie's packaide-compatible packing API.

The adapter/model/transform tests are pure Python (no compiled extension needed). The end-to-end
``pack`` tests are skipped automatically when ``magpie._core`` has not been built.
"""

from __future__ import annotations

import importlib.util

import pytest
from shapely.geometry import Polygon

from magpie import AffineTransform, Part, Sheet
from magpie.adapter import parts_to_ext_instance

_HAS_CORE = importlib.util.find_spec("magpie._core") is not None
requires_core = pytest.mark.skipif(not _HAS_CORE, reason="magpie._core not built (run maturin develop)")


# ---------------------------------------------------------------- adapter (pure Python)

def test_simple_polygon_strips_closing_vertex():
    p = Part(id="a", polygon=Polygon([(0, 0), (10, 0), (10, 10), (0, 10)]))
    inst, id_order = parts_to_ext_instance(
        [p], strip_height=100, allowed_orientations_deg=[0, 90, 180, 270], allow_hole_nesting=True
    )
    assert inst["strip_height"] == 100.0
    assert id_order == ["a"]
    item = inst["items"][0]
    assert item["id"] == 0 and item["demand"] == 1
    assert item["shape"]["type"] == "simple_polygon"
    # 4 unique vertices, no closing duplicate
    assert item["shape"]["data"] == [[0, 0], [10, 0], [10, 10], [0, 10]]
    assert item["allowed_orientations"] == [0.0, 90.0, 180.0, 270.0]


def test_polygon_with_hole_emits_inner_rings():
    poly = Polygon([(0, 0), (40, 0), (40, 40), (0, 40)], [[(10, 10), (30, 10), (30, 30), (10, 30)]])
    p = Part(id="frame", polygon=poly)
    inst, _ = parts_to_ext_instance(
        [p], strip_height=50, allowed_orientations_deg=None, allow_hole_nesting=True
    )
    shape = inst["items"][0]["shape"]
    assert shape["type"] == "polygon"
    assert len(shape["data"]["inner"]) == 1
    assert "allowed_orientations" not in inst["items"][0]  # None => continuous rotation


def test_hole_nesting_disabled_drops_inner_rings():
    poly = Polygon([(0, 0), (40, 0), (40, 40), (0, 40)], [[(10, 10), (30, 10), (30, 30), (10, 30)]])
    inst, _ = parts_to_ext_instance(
        [Part(id="f", polygon=poly)], strip_height=50, allowed_orientations_deg=None,
        allow_hole_nesting=False,
    )
    assert inst["items"][0]["shape"]["type"] == "simple_polygon"


# ---------------------------------------------------------------- transforms (pure Python)

def test_world_transform_is_rotate_then_translate():
    # rotate 90deg about origin then translate (5, 0): (1,0) -> (0,1) -> (5,1)
    t = AffineTransform.from_translation(5, 0).compose(AffineTransform.from_rotation_deg(90))
    x, y = t.apply_to_point(1, 0)
    assert abs(x - 5) < 1e-9 and abs(y - 1) < 1e-9


# ---------------------------------------------------------------- end-to-end (needs _core)

@requires_core
def test_small_part_nests_in_frame_hole():
    frame = Part(
        id="frame",
        polygon=Polygon([(0, 0), (80, 0), (80, 80), (0, 80)], [[(20, 20), (60, 20), (60, 60), (20, 60)]]),
    )
    tile = Part(id="tile", polygon=Polygon([(0, 0), (30, 0), (30, 30), (0, 30)]))

    from magpie import pack

    result = pack([frame, tile], [Sheet(width=300, height=100)], rotations=4, offset=1.0,
                  seed=0, time_budget=4.0)

    assert "tile" not in result.unplaced
    assert result.parent_of("tile") == "frame"
    assert "tile" in result.children_of("frame")


@requires_core
def test_pack_is_stable_for_fixed_seed():
    # sparrow runs several rayon workers, so a fixed seed reproduces the *structure* (same parts,
    # sheet assignment, ordering) but not bit-identical floats — parallel reductions vary the
    # accumulation order. Assert structure is identical and positions agree to well under a micron.
    parts = [Part(id=f"p{i}", polygon=Polygon([(0, 0), (20, 0), (20, 20), (0, 20)])) for i in range(6)]
    from magpie import pack

    kw = dict(rotations=4, offset=1.0, seed=7, time_budget=3.0)
    r1 = pack(parts, [Sheet(width=100, height=60)], **kw)
    r2 = pack(parts, [Sheet(width=100, height=60)], **kw)

    assert r1.unplaced == r2.unplaced
    p1 = {p.part_id: p for p in r1.placements}
    p2 = {p.part_id: p for p in r2.placements}
    assert p1.keys() == p2.keys()
    for pid, a in p1.items():
        b = p2[pid]
        assert a.sheet_index == b.sheet_index
        assert abs(a.world_transform.matrix[0, 2] - b.world_transform.matrix[0, 2]) < 0.01
        assert abs(a.world_transform.matrix[1, 2] - b.world_transform.matrix[1, 2]) < 0.01
