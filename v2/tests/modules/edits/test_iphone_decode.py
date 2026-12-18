"""CC-058: Apple's edit record decoded into this app's turn, straighten and crop, and the fallback that
works them out by comparing the iPhone's edited copy with the photo. Synthetic records and pictures."""
from __future__ import annotations

import math
import plistlib

import pytest
from PIL import Image

from core.edits import _iphone
from core.shared import edit_maths
from tests.modules.edits.iphone_kit import record, textured


def _close(box, want, tol=0.003):
    assert box is not None and all(abs(a - b) <= tol for a, b in zip(box, want)), (box, want)


@pytest.mark.parametrize("packing", ["deflate", "zlib", "plain"])
def test_a_crop_is_read_from_the_bottom_left_of_the_stored_pixels(packing):
    # 1200 x 900, the crop 600 x 450 at x 120, 90 up from the bottom: top 900 - 90 - 450 = 360
    e = _iphone.decode(record(crop=(120, 90, 600, 450), packing=packing), own_flag=1)
    assert e is not None and e.turns == 0 and e.angle == 0.0 and e.how == "record"
    _close(e.crop, (0.1, 0.4, 0.6, 0.9))


def test_the_orientation_becomes_quarter_turns_and_the_crop_turns_with_it():
    # stored 1200 x 900 with flag 1, shown by the iPhone with flag 6 (a quarter turn clockwise)
    e = _iphone.decode(record(crop=(120, 90, 600, 450), orientation=6), own_flag=1)
    assert e.turns == 1
    _close(e.crop, (0.1, 0.1, 0.6, 0.6))                     # (u, v) -> (1 - v, u) on a quarter turn
    # a photo stored sideways (flag 6) and left so on the iPhone: no turn, the crop on the upright picture
    upright = _iphone.decode(record(crop=(120, 90, 600, 450), orientation=6, master=(900, 1200)), own_flag=6)
    assert upright.turns == 0
    _close(upright.crop, (0.1, 0.1, 0.6, 0.6))
    turned_back = _iphone.decode(record(orientation=1, master=(900, 1200)), own_flag=6)
    assert turned_back.turns == 3 and turned_back.crop is None


def test_the_straighten_angle_is_in_radians_and_the_crop_follows_it():
    angle = 0.05                                             # radians: 2.86 degrees clockwise here
    e = _iphone.decode(record(crop=(0, 0, 1200, 900), angle=angle), own_flag=1)
    assert e.angle == pytest.approx(math.degrees(angle), abs=1e-3) and e.crop is None   # the whole picture
    e = _iphone.decode(record(crop=(300, 225, 600, 450), angle=angle), own_flag=1)
    # the centre half of the turned picture, as fractions of edit_maths' straightened picture
    t = math.radians(e.angle)
    scale = min(1200 / (1200 * math.cos(t) + 900 * math.sin(t)), 900 / (1200 * math.sin(t) + 900 * math.cos(t)))
    half = 0.25 / scale
    _close(e.crop, (0.5 - half, 0.5 - half, 0.5 + half, 0.5 + half))
    assert e.instructions() == [
        {"kind": "straighten", "params": {"angle": round(e.angle, 3), "source": "iphone"}},
        {"kind": "crop", "params": {"shape": "free", "orientation": "wide", "left": round(e.crop[0], 6),
                                    "top": round(e.crop[1], 6), "right": round(e.crop[2], 6),
                                    "bottom": round(e.crop[3], 6), "source": "iphone"}}]


def test_looks_are_only_noted():
    e = _iphone.decode(record(looks=("SmartTone", "SmartColor", "RKProSharpenOperation"), effect="3DVividCool"),
                       own_flag=1)
    assert e.crop is None and e.turns == 0 and e.angle == 0.0
    assert e.notes == ["Light", "Colour", "Sharpness", "Vivid Cool"]


def test_other_apps_records_are_not_decoded():
    other = plistlib.dumps({"adjustmentFormatIdentifier": "com.google.photos.editing.filtering.nondestructive",
                            "adjustmentData": b"\x00\x01"})
    assert _iphone.decode(other, 1) is None
    assert _iphone.decode(b"not a plist", 1) is None
    broken = plistlib.dumps({"adjustmentFormatIdentifier": "com.apple.photo", "adjustmentData": b"\x99junk"})
    assert _iphone.decode(broken, 1) is None


@pytest.mark.parametrize("turns", [0, 1, 2, 3])
def test_the_edited_copy_gives_the_turn_and_the_crop(turns):
    photo = textured((1200, 900), seed=turns + 3)
    shown = photo
    for _ in range(turns):
        shown = shown.transpose(Image.Transpose.ROTATE_270)  # a quarter turn clockwise
    w, h = shown.size
    box = (0.15, 0.2, 0.7, 0.85)
    render = shown.crop((round(box[0] * w), round(box[1] * h), round(box[2] * w), round(box[3] * h)))
    e = _iphone.compare(photo, render)
    assert e is not None and e.turns == turns and e.how == "compared"
    _close(e.crop, box, tol=0.01)
    smaller = render.resize((render.width // 2, render.height // 2))   # an edited copy saved smaller
    e2 = _iphone.compare(photo, smaller)
    assert e2 is not None and e2.turns == turns
    _close(e2.crop, box, tol=0.02)


def test_an_edited_copy_of_the_whole_photo_is_a_turn_only_and_a_stranger_is_no_match():
    photo = textured((1200, 900), seed=9)
    e = _iphone.compare(photo, photo.transpose(Image.Transpose.ROTATE_90))   # turned left
    assert e is not None and e.turns == 3 and e.crop is None
    assert _iphone.compare(photo, textured((800, 600), seed=10)) is None


def test_what_the_record_says_draws_like_the_iphone_copy():
    """Drawn with edit_maths, the decoded straighten and crop give the picture the record describes."""
    photo = textured((1200, 900), seed=4)
    e = _iphone.decode(record(crop=(300, 225, 600, 450), angle=0.04), own_flag=1)
    drawn = edit_maths.crop(edit_maths.straighten(photo, e.angle), dict(zip(("left", "top", "right", "bottom"),
                                                                             e.crop)))
    # the iPhone's copy: the photo turned about its centre, then the record's box (y from the bottom)
    expect = photo.rotate(-e.angle, resample=Image.Resampling.BICUBIC).crop((300, 225, 900, 675))
    assert abs(drawn.width - expect.width) <= 2 and abs(drawn.height - expect.height) <= 2
    a = drawn.resize((60, 45)).convert("L")
    b = expect.resize((60, 45)).convert("L")
    diff = sum(abs(x - y) for x, y in zip(a.getdata(), b.getdata())) / (60 * 45)
    assert diff < 6
