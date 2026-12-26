"""CC-101: the photo filter measures a picture by its long side; small pictures are asked about, not left out.

- a tall and a wide picture are treated alike (738x1600, 1600x738: imported, nothing asked);
- under 400 pixels along the long side: left out (a thumbnail or an icon);
- from 400 up to 799: imported, and the photo gets the Needs review question 'small_picture';
- a camera's photo is always imported and never asked about (the camera override);
- a file under 20 KB is left out (the new smallest file size);
- set_small_pictures_kept clears the question and records the answer.
"""
from __future__ import annotations

from PIL import Image

from core.copies import service as copies
from tests.modules.copies.test_steps import _import, _row, _run_steps, ctx, engine  # noqa: F401 (fixtures)
from tests.photo_factory import make_photo


def _issues(db, photo_id):
    return {r[0] for r in db.query("SELECT issue FROM PhotoIssues WHERE photo_id = ?", (photo_id,))}


def test_defaults_measure_the_long_side(engine, ctx):
    s = copies.get_photo_filter_settings(ctx)
    assert (s["min_long_side"], s["ask_long_side"], s["min_file_size"]) == (400, 800, 20 * 1024)
    assert "min_width" not in s and "min_height" not in s


def test_tall_and_wide_pictures_are_treated_alike(engine, ctx, tmp_path):
    copies.update_photo_filter_settings(ctx, {"min_file_size": 0})
    tall = make_photo(tmp_path / "phone/tall.jpg", camera=None, size=(738, 1600))
    wide = make_photo(tmp_path / "phone/wide.jpg", camera=None, size=(1600, 738))
    ids = _import(engine, [tall, wide])
    _run_steps(ctx)
    for name in ("tall.jpg", "wide.jpg"):
        row = _row(engine, ids[name])
        assert row["status"] == "Staged" and row["photo_id"], name
        assert _issues(engine, row["photo_id"]) == set(), name


def test_a_thumbnail_is_left_out_and_a_small_picture_is_asked_about(engine, ctx, tmp_path):
    thumb = make_photo(tmp_path / "web/pic300.jpg", camera=None, size=(300, 225))
    small = make_photo(tmp_path / "web/pic640.jpg", camera=None, size=(640, 480))
    tall_small = make_photo(tmp_path / "web/story.jpg", camera=None, size=(450, 799))
    copies.update_photo_filter_settings(ctx, {"min_file_size": 0})   # the made-up pictures are plain, so small files
    ids = _import(engine, [thumb, small, tall_small])
    _run_steps(ctx)
    assert _row(engine, ids["pic300.jpg"])["status"] == "Filtered"
    log = {r["source_path"].rsplit("/", 1)[-1]: (r["operation"], r["filter_reason"], r["filter_details"])
           for r in engine.query("SELECT * FROM FileProcessingLog")}
    assert log["pic300.jpg"][:2] == ("skip_filtered", "dimensions_out_of_range")
    assert "long side is under 400 pixels" in log["pic300.jpg"][2]
    assert log["pic640.jpg"] == ("kept_small", "small_picture", "W:640xH:480")
    for name in ("pic640.jpg", "story.jpg"):
        row = _row(engine, ids[name])
        assert row["status"] == "Staged" and row["photo_id"], name
        assert _issues(engine, row["photo_id"]) == {"small_picture"}, name
    pid = _row(engine, ids["pic640.jpg"])["photo_id"]
    detail = engine.query_one("SELECT detail FROM PhotoIssues WHERE photo_id = ?", (pid,))[0]
    assert "640 × 480 pixels" in detail

    r = copies.set_small_pictures_kept(ctx, [pid, pid, 424242])
    assert r["changed"] == 1 and [f["id"] for f in r["failed"]] == [424242]
    assert _issues(engine, pid) == set()
    assert engine.query_one("SELECT new_value FROM ChangeLog WHERE target_type = 'photo' AND target_id = ? "
                            "AND field = 'issue:small_picture'", (str(pid),))[0] == '"kept"'
    assert copies.set_small_pictures_kept(ctx, [pid])["failed"][0]["code"] == "NOT_FOUND"   # asked once only


def test_a_cameras_small_photo_is_imported_and_not_asked_about(engine, ctx, tmp_path):
    copies.update_photo_filter_settings(ctx, {"min_file_size": 0, "camera_overrides_size": True})
    cam = make_photo(tmp_path / "card/IMG_0001.jpg", size=(640, 480))           # Canon EOS 80D in its EXIF
    ids = _import(engine, [cam])
    _run_steps(ctx)
    row = _row(engine, ids["IMG_0001.jpg"])
    assert row["status"] == "Staged" and _issues(engine, row["photo_id"]) == set()


def test_with_the_camera_override_off_a_cameras_small_photo_is_asked_about(engine, ctx, tmp_path):
    copies.update_photo_filter_settings(ctx, {"camera_overrides_size": False, "min_file_size": 0})
    cam = make_photo(tmp_path / "card/IMG_0002.jpg", size=(640, 480))
    ids = _import(engine, [cam])
    _run_steps(ctx)
    row = _row(engine, ids["IMG_0002.jpg"])
    assert row["status"] == "Staged" and _issues(engine, row["photo_id"]) == {"small_picture"}


def test_a_file_under_20_kb_is_left_out(engine, ctx, tmp_path):
    empty_looking = tmp_path / "scans/blank.jpg"
    empty_looking.parent.mkdir(parents=True)
    Image.new("RGB", (800, 600), (250, 250, 250)).save(empty_looking, quality=30)
    assert empty_looking.stat().st_size < 20 * 1024
    ids = _import(engine, [empty_looking])
    _run_steps(ctx)
    assert _row(engine, ids["blank.jpg"])["status"] == "Filtered"
    reason = engine.query_one("SELECT filter_reason FROM FileProcessingLog WHERE source_path = ?", (str(empty_looking),))
    assert reason[0] == "file_size_too_small"


def test_old_size_settings_are_no_longer_read(engine, ctx):
    engine.write(lambda c: c.execute("UPDATE DatabaseMetadata SET photo_filter = ? WHERE id = 1",
                                     ('{"min_width": 1000, "min_height": 900}',)))
    s = copies.get_photo_filter_settings(ctx)
    assert (s["min_long_side"], s["ask_long_side"], s["min_file_size"]) == (400, 800, 20 * 1024)


def test_a_real_import_lists_the_small_picture_in_needs_review(tmp_path):
    """Every module real: the tall iPhone picture is imported quietly, the 640 x 480 one is imported and is in
    Needs review › Small pictures until it is kept; the 300-pixel thumbnail is left out."""
    import numpy as np

    from core.contracts.context import RequestContext
    from core.filters import service as filters
    from core.shared import exiftool, runtime
    from tests import real_import
    if not exiftool.available():
        import pytest
        pytest.skip("ExifTool is needed for a real import")
    card = tmp_path / "card"
    card.mkdir()
    rng = np.random.default_rng(7)
    for name, size in (("tall.jpg", (738, 1600)), ("chat.jpg", (640, 480)), ("thumb300.jpg", (300, 225))):
        Image.fromarray(rng.integers(0, 255, (size[1], size[0], 3), dtype=np.uint8)).save(card / name, quality=90)
    assert (card / "chat.jpg").stat().st_size > 20 * 1024
    ctx = RequestContext.new("test")
    real_import.start(tmp_path / "lib")
    try:
        ids = real_import.run(ctx, card)
        assert set(ids) == {"tall.jpg", "chat.jpg"}                          # the thumbnail was left out
        saved = {f["name"]: f["filter_id"] for f in filters.list_saved_filters(ctx, page_size=200)["items"]}
        small = filters.get_saved_filter(ctx, saved["Small pictures"])["filter"]
        listed = {p["photo_id"] for p in filters.list_photos(ctx, small, page_size=50)["items"]}
        assert listed == {ids["chat.jpg"]}
        assert copies.set_small_pictures_kept(ctx, [ids["chat.jpg"]])["changed"] == 1
        assert filters.list_photos(ctx, small, page_size=50)["items"] == []
    finally:
        runtime.stop_engine()
