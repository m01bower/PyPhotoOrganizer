"""C12: a crop (and red eyes) stay on the same part of the photo through quarter turns, in the preview,
the thumbnails and Undo; and a straighten preview at stage size stays fast on a large photo."""
from __future__ import annotations

import io
import time

import numpy as np
import pytest
from PIL import Image

from core.edits import _rules
from core.edits import service as edits
from core.images import service as images
from tests.modules.edits.test_edits_real import archive, ctx  # noqa: F401  (fixtures)

RED, GREEN, BLUE, YELLOW = (220, 30, 30), (30, 200, 40), (30, 50, 220), (230, 220, 30)
# the middle top of the photo: the right half of the red (top-left) quarter and the left half of the green
CROP = {"kind": "crop", "params": {"shape": "free", "orientation": "wide",
                                   "left": 0.25, "top": 0.0, "right": 0.75, "bottom": 0.5}}


def _quadrants(w: int = 400, h: int = 300) -> Image.Image:
    img = Image.new("RGB", (w, h))
    for colour, box in ((RED, (0, 0, w // 2, h // 2)), (GREEN, (w // 2, 0, w, h // 2)),
                        (BLUE, (0, h // 2, w // 2, h)), (YELLOW, (w // 2, h // 2, w, h))):
        img.paste(colour, box)
    return img


def _picture(data: bytes) -> np.ndarray:
    return np.asarray(Image.open(io.BytesIO(data)).convert("RGB"), dtype=np.float32)


def _at(px: np.ndarray, fx: float, fy: float) -> tuple[int, ...]:
    h, w = px.shape[:2]
    return tuple(int(v) for v in px[int(fy * (h - 1)), int(fx * (w - 1))])


def _near(a: tuple[int, ...], b: tuple[int, ...]) -> bool:
    return max(abs(x - y) for x, y in zip(a, b)) < 40


# where red and green sit in the cropped picture after 0..3 turns right: (red point, green point)
WHERE = {0: ((0.25, 0.5), (0.75, 0.5)), 1: ((0.5, 0.25), (0.5, 0.75)),
         2: ((0.75, 0.5), (0.25, 0.5)), 3: ((0.5, 0.75), (0.5, 0.25))}


def _check(px: np.ndarray, turns: int) -> None:
    red, green = WHERE[turns % 4]
    assert _near(_at(px, *red), RED), (turns, _at(px, *red))
    assert _near(_at(px, *green), GREEN), (turns, _at(px, *green))
    for fx in (0.05, 0.5, 0.95):                        # nothing of the bottom half (blue, yellow) is in it
        for fy in (0.05, 0.5, 0.95):
            c = _at(px, fx, fy)
            assert not _near(c, BLUE) and not _near(c, YELLOW), (turns, fx, fy, c)


def _active(ctx, pid):  # type: ignore[no-untyped-def]
    return [{"kind": e["kind"], "params": e["params"]} for e in edits.get_edits(ctx, pid)["edits"]]


@pytest.mark.parametrize("steps", [[1], [2], [3], [1, 1], [3, 3, 3], [1, 2, 1], [1, 1, 1, 1]])
def test_a_crop_stays_on_the_same_part_of_the_photo_through_turns(archive, ctx, steps):  # noqa: F811
    pid = archive("q.jpg", picture=_quadrants())
    edits.add_edit(ctx, [pid], CROP)
    _check(_picture(edits.preview_edit(ctx, pid, _active(ctx, pid))["data"]), 0)
    for q in steps:
        edits.update_orientation(ctx, [pid], q)
    turns = sum(steps) % 4
    assert edits.get_edits(ctx, pid)["quarter_turns"] == turns
    shown = edits.preview_edit(ctx, pid, _active(ctx, pid))
    _check(_picture(shown["data"]), turns)
    # 200 x 150 cropped: tall after an odd number of turns
    assert (shown["width"] > shown["height"]) == (turns % 2 == 0)
    # what core.images draws agrees: the grid's thumbnail and the large view's picture
    _check(_picture(images.get_thumbnail(ctx, pid, "medium")["data"]), turns)
    _check(_picture(images.get_image(ctx, pid, "screen")["data"]), turns)


def test_a_fixed_shape_crop_turns_tall_and_undo_brings_both_back(archive, ctx):  # noqa: F811
    pid = archive("q.jpg", picture=_quadrants())
    edits.add_edit(ctx, [pid], {"kind": "crop", "params": {"shape": "4:3", "orientation": "wide",
                                                           "left": 0.0, "top": 0.0, "right": 0.5, "bottom": 0.5}})
    before = edits.get_edits(ctx, pid)
    edits.update_orientation(ctx, [pid], 1)
    after = edits.get_edits(ctx, pid)
    crop = after["edits"][0]
    assert crop["edit_id"] == before["edits"][0]["edit_id"]
    assert crop["params"] == {"shape": "4:3", "orientation": "tall", "left": 0.5, "top": 0.0, "right": 1.0,
                              "bottom": 0.5}
    assert crop["name"] == "Crop 4:3 tall"
    edits.undo_edit(ctx, pid)                       # one Undo: the turn and the turned crop together
    again = edits.get_edits(ctx, pid)
    assert again["quarter_turns"] == 0 and again["edits"] == before["edits"]
    edits.restore_edit(ctx, pid)
    assert edits.get_edits(ctx, pid)["edits"] == after["edits"]
    edits.update_orientation(ctx, [pid], 3)         # turned back left: the crop as it was made
    assert edits.get_edits(ctx, pid)["edits"][0]["params"] == before["edits"][0]["params"]


def test_as_taken_and_square_keep_their_shape_and_follow_the_photo():
    for shape in ("as_taken", "square", "free"):
        e = [{"kind": "crop", "params": {"shape": shape, "orientation": "wide",
                                         "left": 0.1, "top": 0.2, "right": 0.6, "bottom": 0.7}}]
        p = _rules.turned(e, 1, None)[0]["params"]
        assert p["orientation"] == "wide" and p["shape"] == shape
        assert (p["left"], p["top"], p["right"], p["bottom"]) == pytest.approx((0.3, 0.1, 0.8, 0.6))


def test_straighten_with_a_crop_and_a_turn_stays_on_the_same_part(archive, ctx):  # noqa: F811
    pid = archive("q.jpg", picture=_quadrants(800, 600))
    edits.add_edit(ctx, [pid], {"kind": "straighten", "params": {"angle": 4.0}})
    edits.add_edit(ctx, [pid], CROP)
    for q in (1, 1, 1, 1):
        edits.update_orientation(ctx, [pid], q)
        turns = edits.get_edits(ctx, pid)["quarter_turns"]
        _check(_picture(edits.preview_edit(ctx, pid, _active(ctx, pid))["data"]), turns)
        _check(_picture(images.get_image(ctx, pid, "screen")["data"]), turns)
        assert edits.get_edits(ctx, pid)["edits"][0]["params"] == {"angle": 4.0}


def test_red_eyes_turn_with_the_photo(archive, ctx):  # noqa: F811
    pid = archive("q.jpg", picture=_quadrants(400, 200))
    edits.add_edit(ctx, [pid], {"kind": "red_eye", "params": {"eyes": [{"x": 0.1, "y": 0.2, "radius": 0.05}]}})
    edits.update_orientation(ctx, [pid], 1)
    eye = edits.get_edits(ctx, pid)["edits"][0]["params"]["eyes"][0]
    # top left -> top right; 20 px of a 400 px width is 20 px of the 200 px width it has now
    assert (eye["x"], eye["y"], eye["radius"]) == pytest.approx((0.8, 0.1, 0.1))
    edits.update_orientation(ctx, [pid], 3)
    eye = edits.get_edits(ctx, pid)["edits"][0]["params"]["eyes"][0]
    assert (eye["x"], eye["y"], eye["radius"]) == pytest.approx((0.1, 0.2, 0.05))


def test_a_straighten_preview_at_stage_size_stays_fast_on_a_large_photo(archive, ctx):  # noqa: F811
    pid = archive("big.jpg", picture=_quadrants(6000, 4000))
    edits.preview_edit(ctx, pid, [], "screen")                  # the base copy decoded once and kept
    start = time.perf_counter()
    for angle in (-6.5, -3.0, 0.5, 4.0, 12.0):
        shown = edits.preview_edit(ctx, pid, [{"kind": "straighten", "params": {"angle": angle}}], "screen")
        assert max(shown["width"], shown["height"]) <= 1600           # stage size, never the whole file
    assert (time.perf_counter() - start) / 5 < 0.4
