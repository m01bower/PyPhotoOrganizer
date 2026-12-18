"""C12 "Finds the print and squares it" (CC-049): a crop with four corners draws a print seen at an angle
flat and square, in the preview, the thumbnails and exports (CC-029), and never touches the file.

Every picture is generated: a print of four coloured quarters drawn keystoned and turned onto a dark
desk with a known homography, and the scanner benchmark's borderless prints (print_finder_bench), never
the operator's photos.
"""
from __future__ import annotations

import hashlib
import io
import math

import cv2
import numpy as np
import pytest
from PIL import Image

from core.edits import _rules
from core.edits import service as edits
from core.images import service as images
from core.shared import edit_maths
from tests.modules.edits.print_finder_bench import generate, scanner, score
from tests.modules.edits.test_edits_real import archive, ctx  # noqa: F401  (fixtures)

RED, GREEN, BLUE, YELLOW = (220, 30, 30), (30, 200, 40), (30, 50, 220), (230, 220, 30)
W, H = 1600, 1200
# the print's corners on the desk: turned about 6 degrees and seen from below (the far side shorter)
QUAD = [(430.0, 260.0), (1150.0, 330.0), (1270.0, 930.0), (300.0, 870.0)]
CORNERS = [[round(x / W, 6), round(y / H, 6)] for x, y in QUAD]


def _print(w: int = 600, h: int = 400) -> Image.Image:
    img = Image.new("RGB", (w, h))
    for colour, box in ((RED, (0, 0, w // 2, h // 2)), (GREEN, (w // 2, 0, w, h // 2)),
                        (BLUE, (0, h // 2, w // 2, h)), (YELLOW, (w // 2, h // 2, w, h))):
        img.paste(colour, box)
    return img


def _desk_photo() -> Image.Image:
    """The print drawn onto a dark desk at QUAD."""
    flat = np.asarray(_print(), np.uint8)
    h, w = flat.shape[:2]
    m = cv2.getPerspectiveTransform(np.float32([[0, 0], [w, 0], [w, h], [0, h]]), np.float32(QUAD))
    desk = np.full((H, W, 3), (38, 30, 26), np.uint8)
    warped = cv2.warpPerspective(flat, m, (W, H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_TRANSPARENT,
                                 dst=desk.copy())
    return Image.fromarray(warped)


def _px(data: bytes | Image.Image) -> np.ndarray:
    img = data if isinstance(data, Image.Image) else Image.open(io.BytesIO(data))
    return np.asarray(img.convert("RGB"), np.int32)


def _at(px: np.ndarray, fx: float, fy: float) -> tuple[int, ...]:
    h, w = px.shape[:2]
    return tuple(int(v) for v in px[int(fy * (h - 1)), int(fx * (w - 1))])


def _near(a: tuple[int, ...], b: tuple[int, ...]) -> bool:
    return max(abs(x - y) for x, y in zip(a, b)) < 45


# where each quarter's middle is in the squared print after 0..3 turns right
WHERE = {0: {RED: (0.25, 0.25), GREEN: (0.75, 0.25), BLUE: (0.25, 0.75), YELLOW: (0.75, 0.75)},
         1: {RED: (0.75, 0.25), GREEN: (0.75, 0.75), BLUE: (0.25, 0.25), YELLOW: (0.25, 0.75)}}


def _is_the_print(px: np.ndarray, turns: int = 0) -> None:
    """The squared print: each quarter where it belongs, and no desk at its corners or sides."""
    for colour, (fx, fy) in WHERE[turns].items():
        assert _near(_at(px, fx, fy), colour), (turns, colour, _at(px, fx, fy))
    for fx, fy in ((0.02, 0.02), (0.98, 0.02), (0.98, 0.98), (0.02, 0.98), (0.5, 0.01), (0.01, 0.5)):
        assert max(_at(px, fx, fy)) > 120, (fx, fy, _at(px, fx, fy))      # the desk is dark


def test_the_quad_is_drawn_square_and_sized_from_its_sides():
    out = edit_maths.crop(_desk_photo(), {"shape": "free", "corners": CORNERS})
    top, bottom = math.dist(QUAD[0], QUAD[1]), math.dist(QUAD[3], QUAD[2])
    left, right = math.dist(QUAD[0], QUAD[3]), math.dist(QUAD[1], QUAD[2])
    assert out.size == (round(max(top, bottom)), round(max(left, right)))
    _is_the_print(_px(out))
    # the plain crop is unchanged
    assert edit_maths.crop(Image.new("RGB", (100, 80)), {"left": 0.1, "top": 0.25, "right": 0.6, "bottom": 1}).size == (50, 60)


def test_a_crop_with_corners_is_checked_and_named():
    p = _rules.check_params("crop", {"shape": "4:3", "corners": CORNERS})
    xs, ys = [c[0] for c in CORNERS], [c[1] for c in CORNERS]
    assert p == {"shape": "free", "orientation": "wide", "left": min(xs), "top": min(ys), "right": max(xs),
                 "bottom": max(ys), "corners": CORNERS}
    assert _rules.name("crop", p) == "Crop squared"


def test_squared_in_the_preview_thumbnails_and_export_and_the_file_untouched(archive, ctx, tmp_path):  # noqa: F811
    pid = archive("desk.jpg", picture=_desk_photo())
    path = tmp_path / "archive" / "desk.jpg"
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    edits.add_edit(ctx, [pid], {"kind": "brightness", "params": {"amount": 5}})
    edits.add_edit(ctx, [pid], {"kind": "straighten", "params": {"angle": -3}})
    r = edits.add_edit(ctx, [pid], {"kind": "crop", "params": {"shape": "free", "corners": CORNERS}})
    assert r == {"changed": 1, "failed": []}
    lst = edits.get_edits(ctx, pid)
    assert [(e["kind"], e["name"]) for e in lst["edits"]] == [("crop", "Crop squared"), ("brightness", "Brightness +5")]
    active = [{"kind": e["kind"], "params": e["params"]} for e in lst["edits"]]
    _is_the_print(_px(edits.preview_edit(ctx, pid, active)["data"]))
    _is_the_print(_px(images.get_image(ctx, pid, "screen")["data"]))
    _is_the_print(_px(images.get_thumbnail(ctx, pid, "medium")["data"]))
    # an export draws it at full size (CC-029)
    dest = tmp_path / "out" / "desk.jpg"
    dest.parent.mkdir()
    assert images.run_write_edited_copy(ctx, pid, str(dest)) != ""
    out = Image.open(dest)
    tw, th = edit_maths.perspective_size(CORNERS, W, H)
    assert abs(out.width - tw) <= 2 and abs(out.height - th) <= 2
    _is_the_print(_px(out))
    # Undo brings the straighten back and the photo whole; Back to the original takes everything off
    edits.undo_edit(ctx, pid)
    assert [e["kind"] for e in edits.get_edits(ctx, pid)["edits"]] == ["brightness", "straighten"]
    edits.restore_edit(ctx, pid)
    edits.delete_edits(ctx, [pid])
    assert edits.get_edits(ctx, pid)["edits"] == [] and images.run_get_edit_state(ctx, pid) == ""
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before          # the file was never written


def test_a_squared_print_turns_with_the_photo(archive, ctx):  # noqa: F811
    pid = archive("desk.jpg", picture=_desk_photo())
    edits.add_edit(ctx, [pid], {"kind": "crop", "params": {"shape": "free", "corners": CORNERS}})
    edits.update_orientation(ctx, [pid], 1)
    active = [{"kind": e["kind"], "params": e["params"]} for e in edits.get_edits(ctx, pid)["edits"]]
    shown = edits.preview_edit(ctx, pid, active)
    assert shown["height"] > shown["width"]
    _is_the_print(_px(shown["data"]), turns=1)
    _is_the_print(_px(images.get_image(ctx, pid, "screen")["data"]), turns=1)


@pytest.mark.parametrize("name", ["scan_dark_wood_dark_plain_0", "scan_black_cloth_light_plain_1"])
def test_crop_for_me_squares_a_borderless_print_on_a_dark_desk(archive, ctx, name):  # noqa: F811
    case = {c.name: c for c in scanner.cases("dev")}[name]
    img, (truth,) = generate.make(case)
    pid = archive("print.jpg", picture=img)
    out = edits.find_crop_suggestions(ctx, pid, ["border"])
    (s,) = out["suggestions"]
    assert s["reason"] == "Finds the print and squares it" and s["angle"] == 0.0 and out["notes"] == []
    corners = s["crop"]["corners"]
    assert corners == s["print_corners"]
    found = [(x * img.width, y * img.height) for x, y in corners]
    assert score.corner_error(found, truth, math.hypot(*img.size)) < score.GOOD_CORNER
    assert edits.add_edit(ctx, [pid], {"kind": "crop", "params": s["crop"]})["changed"] == 1
    squared = _px(images.get_image(ctx, pid, "screen")["data"])
    # the squared print fills the picture: its edges are the print, not the dark desk round it
    tw, th = edit_maths.perspective_size(corners, img.width, img.height)
    assert abs(squared.shape[1] / squared.shape[0] - tw / th) < 0.02
    surface = np.asarray(img.convert("RGB"), np.int32)[:8].reshape(-1, 3).mean(axis=0)
    rim = np.concatenate([squared[2], squared[-3], squared[:, 2], squared[:, -3]]).astype(float)
    assert np.mean(np.abs(rim - surface).max(axis=1) < 12) < 0.5, "the desk shows round the squared print"
