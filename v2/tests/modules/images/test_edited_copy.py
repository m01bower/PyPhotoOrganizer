"""C7 (CC-029): full-size copies drawn with every edit for exports, and thumbnails of edited photos
drawn from a reduced decode so saving an edit stays fast on a 48 MP photo."""
from __future__ import annotations

import hashlib
import io
import time
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from core.contracts.errors import ErrorCode, ServiceError
from core.images import _render
from core.images import service as images
from tests.modules.images.edited_photo import EDITS, TURNED_RIGHT, check_edited, check_exif, store_edits, write_photo
from tests.modules.images.test_images_real import archive, ctx  # noqa: F401  (fixtures)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _photo(archive, name: str, **kw) -> tuple[int, Path]:  # type: ignore[no-untyped-def]  # noqa: F811
    """A photo filed by the fixture, its file replaced by the four-colour picture."""
    pid = archive(name, orientation=kw.pop("orientation", 1))
    path = archive.root / "2019" / name
    write_photo(path, **kw)
    return pid, path


@pytest.mark.parametrize("name,fmt", [("a.jpg", "JPEG"), ("b.heic", "HEIF"), ("c.png", "PNG"), ("d.tif", "TIFF")])
def test_an_edited_copy_shows_every_edit_upright_and_keeps_its_exif(archive, ctx, tmp_path, name, fmt):  # noqa: F811
    pid, path = _photo(archive, name, fmt=fmt)
    store_edits(archive.db, pid)
    before = _sha(path)
    dest = tmp_path / f"out{path.suffix}"
    state = images.run_write_edited_copy(ctx, pid, str(dest))
    assert state and state == images.run_get_edit_state(ctx, pid)
    check_edited(dest)
    if fmt in ("JPEG", "HEIF"):
        check_exif(dest)
    assert _sha(path) == before                                 # the original is never changed


def test_a_photo_shown_as_its_file_is_copied_byte_for_byte(archive, ctx, tmp_path):  # noqa: F811
    pid, path = _photo(archive, "p.jpg", flag=6, orientation=6)   # a camera's portrait: its own flag, no edits
    assert images.run_get_edit_state(ctx, pid) == ""
    dest = tmp_path / "p.jpg"
    assert images.run_write_edited_copy(ctx, pid, str(dest)) == ""
    assert _sha(dest) == _sha(path)


def test_a_turned_file_with_a_crop_comes_out_upright_with_flag_1(archive, ctx, tmp_path):  # noqa: F811
    # stored on its side with flag 6 by the camera and shown as the camera meant; cropped to its bottom half
    pid, _ = _photo(archive, "s.jpg", flag=6, orientation=6)
    store_edits(archive.db, pid, orientation=6, edits=[
        ("straighten", {"angle": -2.0}),
        ("crop", {"shape": "free", "orientation": "wide", "left": 0.0, "top": 0.5, "right": 1.0, "bottom": 1.0})])
    dest = tmp_path / "s.jpg"
    images.run_write_edited_copy(ctx, pid, str(dest))
    with Image.open(dest) as img:
        assert int(img.getexif().get(0x0112) or 1) == 1
        px = np.asarray(img.convert("RGB"), dtype=np.float32)
    h, w = px.shape[:2]
    assert w > h
    assert np.allclose(px[h // 2, w // 4], (30, 50, 220), atol=40)        # blue bottom left
    assert np.allclose(px[h // 2, 3 * w // 4], (230, 220, 30), atol=40)   # yellow bottom right
    check_exif(dest)


def test_thumbnails_and_the_copy_agree(archive, ctx, tmp_path):  # noqa: F811
    pid, _ = _photo(archive, "t.jpg", size=(1600, 1200))
    store_edits(archive.db, pid)
    for size in ("medium", "large"):
        thumb = tmp_path / f"{size}.jpg"
        thumb.write_bytes(images.get_thumbnail(ctx, pid, size)["data"])
        check_edited(thumb)
    screen = tmp_path / "screen.jpg"
    screen.write_bytes(images.get_image(ctx, pid, "screen")["data"])
    check_edited(screen)


def test_bad_destination_and_unknown_photo(archive, ctx):  # noqa: F811
    pid, _ = _photo(archive, "x.jpg")
    for call in (lambda: images.run_write_edited_copy(ctx, pid, "relative.jpg"),
                 lambda: images.run_write_edited_copy(ctx, 999_999, "/nowhere/x.jpg")):
        with pytest.raises(ServiceError) as e:
            call()
        assert e.value.code in (ErrorCode.INVALID_INPUT, ErrorCode.NOT_FOUND)


# -- saving an edit on a large photo ----------------------------------------------------------

def _large(path: Path, size: tuple[int, int], fmt: str) -> None:
    """A large picture with real detail (smooth noise), like a photo, quickly."""
    rng = np.random.default_rng(7)
    small = (rng.random((size[1] // 10, size[0] // 10, 3)) * 255).astype(np.uint8)
    img = Image.fromarray(small).resize(size, Image.Resampling.BILINEAR)
    if fmt == "HEIF":
        import pillow_heif
        pillow_heif.register_heif_opener()
    img.save(path, fmt, quality=90)


def _save_time(ctx, db, pid) -> float:  # type: ignore[no-untyped-def]  # noqa: F811
    """Seconds the thumbnails of one save take (what C12 runs after each edit), best of two saves.
    Each save sets a new brightness amount: a new edit state, so every thumbnail size is drawn again."""
    best = 10.0
    for amount in (10, 20):
        db.write(lambda c, a=amount: c.execute(
            "UPDATE PhotoEdits SET params = ? WHERE photo_id = ? AND kind = 'brightness'", (f'{{"amount": {a}}}', pid)))
        t = time.perf_counter()
        r = images.run_make_thumbnails(ctx, [pid])
        best = min(best, time.perf_counter() - t)
        assert r["changed"] == 1 and r["failed"] == []
    return best


def test_saving_an_edit_on_a_48_mp_jpeg_draws_thumbnails_in_under_half_a_second(archive, ctx):  # noqa: F811
    pid = archive("big.jpg", orientation=1)
    _large(archive.root / "2019" / "big.jpg", (8000, 6000), "JPEG")
    store_edits(archive.db, pid, edits=[*EDITS, ("brightness", {"amount": 0})])
    images.get_thumbnail(ctx, pid, "small")              # the grid showed it before the edit
    seconds = _save_time(ctx, archive.db, pid)
    assert seconds < 0.5, seconds
    with Image.open(io.BytesIO(images.get_thumbnail(ctx, pid, "large")["data"])) as t:
        assert max(t.size) == 800                       # drawn at full thumbnail size, not smaller


def test_saving_an_edit_on_a_heic_reuses_its_working_copy(archive, ctx):  # noqa: F811
    _render.forget()
    pid = archive("big.heic", orientation=1)
    _large(archive.root / "2019" / "big.heic", (4000, 3000), "HEIF")
    store_edits(archive.db, pid, orientation=TURNED_RIGHT, edits=[*EDITS, ("brightness", {"amount": 0})])
    images.get_image(ctx, pid, "screen")                # the photo was open in the large view before editing
    assert _save_time(ctx, archive.db, pid) < 0.5
    with Image.open(io.BytesIO(images.get_thumbnail(ctx, pid, "large")["data"])) as t:
        assert max(t.size) == 800


def test_the_reduced_decode_covers_what_a_crop_keeps():
    # a crop keeping a tenth of the width needs ten times the thumbnail's size from the file
    crop = [("crop", {"left": 0.0, "top": 0.0, "right": 0.1, "bottom": 0.1})]
    assert _render.edited_long_side(8000, 6000, crop) == pytest.approx(800)
    assert _render._share((8000, 6000), 800, crop) == 1.0
    assert _render._share((8000, 6000), 800, []) == pytest.approx(800 * _render.MARGIN / 8000)
    straight = _render.edited_long_side(8000, 6000, [("straighten", {"angle": 10})])
    assert 5000 < straight < 8000
