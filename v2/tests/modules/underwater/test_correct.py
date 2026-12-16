"""C16 pixel work on synthetic blue-green pictures made with NumPy: the correction, CLAHE,
recognition, measurement and the depth estimate. No real photos are read."""
from __future__ import annotations

import numpy as np
from PIL import Image

from core.shared import edit_maths
from core.underwater import _pixels

STANDARD = {"water_type": "blue_ocean", "depth": 50, "strength": 100, "warmth": 0, "tint": 0, "brightness": 0,
            "contrast": 0, "saturation": 0}


def underwater(h: int = 120, w: int = 160, green: bool = False, seed: int = 1) -> np.ndarray:
    """A scene of grey-ish objects seen through water: red nearly flat, a haze floor, far water at the top."""
    rng = np.random.default_rng(seed)
    scene = np.clip(0.35 + 0.4 * rng.random((h, w, 1)) * np.ones((1, 1, 3)), 0, 1)
    far = np.linspace(1.0, 0.0, h)[:, None, None]           # top is far away
    water = np.array([0.03, 0.6, 0.2] if green else [0.03, 0.35, 0.6])
    keep = np.array([0.15, 0.8, 0.85]) * (1 - 0.6 * far) + 0.05
    return np.clip(scene * keep + water * far * 0.6 + np.array([0.02, 0.06, 0.08]), 0, 1).astype(np.float32)


def test_correction_brings_red_back_and_balances():
    x = underwater()
    out = edit_maths.correct(x, STANDARD)
    before, after = x.reshape(-1, 3).mean(0), out.reshape(-1, 3).mean(0)
    assert after[0] > before[0] * 2                          # red rebuilt
    assert np.ptp(after) < np.ptp(before)                    # channels closer together
    assert out.min() >= 0 and out.max() <= 1 and out.shape == x.shape


def test_original_untouched_and_strength_zero_keeps_it():
    x = underwater()
    copy = x.copy()
    out = edit_maths.correct(x, {**STANDARD, "strength": 0})
    assert np.array_equal(x, copy)
    assert np.allclose(out, x, atol=1e-6)


def test_white_balance_gain_is_capped_at_three():
    x = np.full((40, 40, 3), (0.05, 0.5, 0.5), np.float32)
    out = edit_maths.white_balance(x)
    assert out[..., 0].max() <= 0.05 * edit_maths.GAIN_CAP + 1e-6


def test_black_offset_removed_per_channel():
    x = underwater() * 0.5 + 0.2
    out = edit_maths.remove_black_offset(x)
    assert np.allclose(np.percentile(out.reshape(-1, 3), edit_maths.BLACK_PERCENTILE, axis=0), 0, atol=0.01)


def test_green_lake_also_rebuilds_blue():
    x = underwater(green=True)
    ocean = edit_maths.compensate(x, "blue_ocean", 1.0, None)
    lake = edit_maths.compensate(x, "green_lake", 1.0, None)
    assert lake[..., 2].mean() > ocean[..., 2].mean()
    assert np.array_equal(ocean[..., 2], x[..., 2])


def test_depth_gives_far_parts_more_red():
    x = underwater()
    far = np.ones(x.shape[:2], np.float32)
    near = np.zeros(x.shape[:2], np.float32)
    assert edit_maths.compensate(x, "blue_ocean", 1.0, far)[..., 0].mean() > \
        edit_maths.compensate(x, "blue_ocean", 1.0, near)[..., 0].mean()


def test_clahe_spreads_a_low_contrast_ramp_and_keeps_order():
    ramp = np.tile(np.linspace(0.4, 0.6, 200, dtype=np.float32), (50, 1))
    out = edit_maths.clahe(ramp)
    assert np.ptp(out) > np.ptp(ramp)
    assert (np.diff(out[25]) >= -0.005).all()                # still increasing left to right, near enough
    flat = edit_maths.clahe(np.full((30, 30), 0.5, np.float32))
    assert np.ptp(flat) < 1e-6                               # a flat picture stays flat


def test_touchups_move_the_right_way():
    x = np.full((10, 10, 3), 0.5, np.float32)
    warm = edit_maths.touch_up(x, {"warmth": 50})
    assert warm[..., 0].mean() > warm[..., 2].mean()
    assert edit_maths.touch_up(x, {"brightness": 40}).mean() > 0.5
    assert edit_maths.touch_up(x, {"tint": 50})[..., 1].mean() < 0.5


def test_correct_image_with_a_depth_map():
    img = Image.fromarray((underwater() * 255).astype(np.uint8), "RGB")
    depth = Image.linear_gradient("L").resize((40, 30))
    out = edit_maths.correct_image(img, STANDARD, depth)
    assert out.size == img.size and out.mode == "RGB"


def test_recognise_and_measure():
    rec, t, reason = _pixels.measure(underwater())
    assert rec and t["water_type"] == "blue_ocean" and 0 <= t["depth"] <= 100 and t["strength"] == 100
    assert reason is None
    assert _pixels.measure(underwater(green=True))[1]["water_type"] == "green_lake"
    grey = np.random.default_rng(2).random((60, 80, 3)).astype(np.float32)
    assert not _pixels.recognise(grey)


def test_open_water_needs_a_check():
    blue = np.full((60, 80, 3), (0.05, 0.3, 0.55), np.float32)
    assert _pixels.measure(blue)[2] == _pixels.OPEN_WATER_REASON


def test_depth_estimate_says_top_is_farther():
    d = _pixels.estimate_depth(underwater())
    assert d.shape == (120, 160) and 0 <= d.min() and d.max() <= 1
    assert d[:30].mean() > d[-30:].mean()
