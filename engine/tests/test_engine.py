import os
import sys

import numpy as np
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "engine"))

import manifold3d as mf  # noqa: E402

from squish_engine import field, shapes  # noqa: E402
from squish_engine.catalog import catalog  # noqa: E402
from squish_engine.drawing import DrawingError, convert  # noqa: E402
from squish_engine.mould import (MouldError, _release_check, fits, half_sizes, largest_size,  # noqa: E402
                                 make_mould, plan_block, verify_stl, write_stl)
from squish_engine.seeds import bench_seeds, random_design  # noqa: E402
from squish_engine.textures import PATTERNS  # noqa: E402
from squish_engine.toy import build_toy  # noqa: E402

CAT = os.path.join(ROOT, "examples", "example-cat.jpg")


def all_ok(m):
    return {k: v["ok"] for k, v in m.checks.items() if not v["ok"]} == {}


# ---------------------------------------------------------------- shapes and merging

@pytest.mark.parametrize("name", sorted(shapes.SHAPES))
def test_shape_stays_inside_its_reach(name):
    rng = np.random.default_rng(1)
    d = rng.normal(size=(4000, 3))
    d /= np.linalg.norm(d, axis=1, keepdims=True)
    pts = d * (shapes.REACH[name] + 1e-3)
    assert np.all(shapes.SHAPES[name](pts) > 0), "part of the shape pokes outside its bounding sphere"


@pytest.mark.parametrize("name", sorted(shapes.SHAPES))
def test_shape_has_an_inside(name):
    pts = np.random.default_rng(2).uniform(-1.5, 1.5, (20000, 3))
    inside = (shapes.SHAPES[name](pts) < 0).mean()
    assert 0.02 < inside < 0.6


def test_merge_does_not_depend_on_order():
    pieces = random_design(42)["pieces"]
    a = field.normalise({"pieces": pieces})
    b = field.normalise({"pieces": list(reversed(pieces))})
    pts = np.random.default_rng(3).uniform(-1.5, 1.5, (20000, 3))
    assert np.allclose(field.evaluate(a, pts), field.evaluate(b, pts), atol=1e-9)


def test_crisp_join_keeps_both_shapes_exact():
    nd = field.normalise({"pieces": [{"shape": "ball", "soft": 0}, {"shape": "ball", "at": [1.5, 0, 0], "soft": 0}]})
    assert abs(field.evaluate(nd, np.array([[0.0, 0, 1.0]]))[0]) < 1e-9


@pytest.mark.parametrize("bad, why", [
    ({"pieces": []}, "at least one piece"),
    ({"pieces": [{"shape": "teapot"}]}, "unknown shape"),
    ({"pieces": [{"shape": "ball", "mode": "press"}]}, "adds material"),
    ({"pieces": [{"shape": "ball", "size": 0}]}, "sizes"),
    ({"pieces": [{"shape": "ball"}], "squish": 2}, "squish"),
    ({"pieces": [{"shape": "limb", "points": [[0, 0, 0]], "radii": [0.1]}]}, "limb"),
])
def test_bad_designs_are_refused_with_a_reason(bad, why):
    with pytest.raises(field.DesignError, match=why):
        field.normalise(bad)


# ---------------------------------------------------------------- moulds

@pytest.mark.parametrize("name", sorted(shapes.SHAPES))
def test_every_starter_shape_makes_a_good_mould(name):
    m = make_mould({"size_mm": 50, "pieces": [{"shape": name, "size": 0.8}]})
    assert all_ok(m), m.checks
    assert [h.name for h in m.halves] == ["top", "bottom"]


@pytest.mark.parametrize("seed", bench_seeds(12))
def test_random_designs_pass_every_check_and_read_back(seed, tmp_path):
    m = make_mould(random_design(seed))
    assert all_ok(m), m.checks
    for h in m.halves:
        p = tmp_path / f"{h.name}.stl"
        write_stl(p, h.verts, h.faces)
        rb = verify_stl(str(p), h.manifold.volume())
        assert rb["ok"], rb


def test_same_seed_same_squishie():
    assert random_design(7) == random_design(7)
    assert random_design(7) != random_design(8)


def test_cast_volume_matches_the_toy():
    m = make_mould({"size_mm": 60, "pieces": [{"shape": "egg", "size": 0.8}], "texture": {"name": "fur"}})
    assert m.checks["volume"]["diff_pct"] < 1.0
    assert m.checks["surface_volume"]["diff_pct"] < 1.0


def test_size_sets_the_longest_side():
    for size in (30, 80):
        m = make_mould({"size_mm": size, "pieces": [{"shape": "capsule", "size": [0.5, 0.5, 1]}]})
        assert max(m.facts["toy_mm"]) == pytest.approx(size, abs=0.6)


def test_halves_close_one_way_with_three_pins():
    m = make_mould({"size_mm": 50, "pieces": [{"shape": "ball"}]})
    assert m.facts["pins"]["count"] == 3


def test_squish_keeps_volume_and_lowers_the_toy():
    base = {"size_mm": 60, "pieces": [{"shape": "ball", "size": 0.8}]}
    flat = make_mould(dict(base, squish=0.6))
    round_ = make_mould(base)
    assert flat.facts["toy_mm"][2] < round_.facts["toy_mm"][2] * 0.85
    # same longest side, so compare shape: a squished ball is wide and low
    assert flat.facts["toy_mm"][0] > flat.facts["toy_mm"][2] * 1.3


@pytest.mark.parametrize("tex", sorted(PATTERNS))
def test_every_texture_makes_a_good_mould(tex):
    m = make_mould({"size_mm": 45, "pieces": [{"shape": "egg", "size": 0.8}], "texture": {"name": tex}})
    assert all_ok(m), (tex, m.checks)


def test_overhang_is_filled_and_direction_search_avoids_it():
    standing_ring = {"size_mm": 60, "pieces": [{"shape": "doughnut", "turn": [90, 0, 0]}]}
    upright = build_toy(standing_ring, turn_to_fit=False)
    assert upright.stats["fill_added_pct"] > 5          # the hole has to be filled to release
    turned = build_toy(standing_ring)
    assert turned.stats["fill_added_pct"] < 1           # laid flat, the hole moulds as it is
    m = make_mould(standing_ring)
    assert m.checks["releases"]["ok"]


def test_release_check_catches_a_locked_shape():
    # A ring standing on its edge would lock into a two-part mould split horizontally.
    ring = mf.Manifold.cylinder(10, 20, 20, 48) - mf.Manifold.cylinder(12, 8, 8, 48).translate((0, 0, -1))
    ring = ring.rotate((90, 0, 0))
    assert not _release_check(ring)["ok"]


def test_thin_spike_warns():
    m = make_mould({"size_mm": 60, "pieces": [
        {"shape": "ball", "size": 0.8},
        {"shape": "limb", "at": [0.75, 0, 0], "points": [[0, 0, 0], [0.5, 0, 0]], "radii": [0.012, 0.012], "soft": 0.02}]})
    assert any("thinner" in w for w in m.warnings)


def test_printer_fit_and_largest_size():
    lo, hi, w = plan_block(np.array([-30, -30, -20.0]), np.array([30, 30, 20.0]), 60)
    assert fits(half_sizes(lo, hi, w), (180, 180, 180))
    assert not fits(half_sizes(lo, hi, w), (50, 50, 50))
    biggest = largest_size(np.array([-30, -30, -20.0]), np.array([30, 30, 20.0]), 60, (180, 180, 180))
    assert 100 < biggest < 180
    with pytest.raises(MouldError, match="largest size"):
        make_mould({"size_mm": 300, "pieces": [{"shape": "ball"}]}, printer_bed=(180, 180, 180))


# ---------------------------------------------------------------- drawings

def test_cat_drawing_becomes_a_mould():
    piece = convert(open(CAT, "rb").read())
    assert piece["found"]["lines"] >= 3          # two eyes and a smile at least
    assert {"shape", "at", "size", "turn", "soft", "mode"} <= set(piece)
    assert piece["found"]["filled_share"] > 0.6   # a filled head, not just the pen stroke
    m = make_mould({"size_mm": 70, "pieces": [piece]})
    assert all_ok(m), m.checks
    assert m.warnings == []
    # a pillow, not a ring: nearly the whole footprint is solid at the seam
    assert m.facts["fill_ml"] > 0.25 * 70 * 70 * 15 / 1000


def test_unclosable_scribble_is_refused_kindly():
    import cv2
    img = np.full((600, 800, 3), 240, np.uint8)
    cv2.line(img, (100, 300), (700, 310), (30, 30, 30), 8)   # one straight line encloses nothing
    ok, buf = cv2.imencode(".png", img)
    with pytest.raises(DrawingError):
        convert(buf.tobytes())


def test_not_a_picture():
    with pytest.raises(DrawingError):
        convert(b"hello")


def test_blank_page_says_what_to_do():
    import cv2
    blank = np.full((400, 600, 3), 240, np.uint8)
    ok, buf = cv2.imencode(".png", blank)
    with pytest.raises(DrawingError):
        convert(buf.tobytes())


def test_catalog_lists_every_shape_and_texture():
    c = catalog()
    assert len(c["shapes"]) == len(shapes.SHAPES)
    assert sum(len(v) for v in c["textures"].values()) == len(PATTERNS)


def test_toy_build_reports_volumes():
    t = build_toy({"size_mm": 50, "pieces": [{"shape": "ball"}]})
    assert t.stats["field_volume_mm3"] > 0 and t.stats["design_volume_mm3"] > 0
