"""Real imports of made-up files with every module real: the counts an import, Waiting for approval and
approving give agree on a Live Photo being one photo, and "Skip files smaller than" counts for the import
it was asked with."""
from __future__ import annotations

import shutil

import pytest
from PIL import Image, ImageDraw

from core.archive import service as archive
from core.copies import service as copies
from core.imports import service as imports
from core.settings import service as settings
from core.shared import runtime
from tests import real_import
from tests.modules.images.test_live_photos import _clip, _still


@pytest.fixture
def db(tmp_path):
    yield real_import.start(tmp_path / "library")
    runtime.stop_engine()


def _import(ctx, folder, **request) -> dict:
    """Import the folder (a new source, or the one it is already); the import's session."""
    known = {s["name"]: s["root_id"] for s in imports.list_import_sources(ctx)["items"]}
    rid = known.get(folder.name) or imports.add_import_source(ctx, str(folder), name=folder.name)["root_id"]
    review = request.pop("review_first", False)
    job = imports.start_import(ctx, {"sources": [{"root_id": rid, "review_first": review}], **request})
    assert runtime.jobs().wait(job, timeout=120) == "succeeded"
    real_import.wait_for_background_jobs(job)
    return next(s for s in imports.list_import_sessions(ctx)["items"] if s["job_id"] == job)


@pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("exiftool")), reason="needs ffmpeg and ExifTool")
def test_a_live_photo_is_one_photo_in_every_count(db, ctx, tmp_path):
    settings.set_feature(ctx, "review_before_archive", True)
    phone = tmp_path / "phone"
    _still(phone / "IMG_0001.JPG", "2021:06:14 18:32:05", 1)
    _clip(phone / "IMG_0001.MOV", 2, "2021:06:14 18:32:04")
    _still(phone / "IMG_0002.JPG", "2021:06:14 19:32:05", 2)
    _still(phone / "IMG_0003.JPG", "2021:06:14 20:32:05", 3)
    session = _import(ctx, phone, review_first=True)
    sid = session["session_id"]

    listed = archive.list_waiting_photos(ctx, sid)["items"]
    assert len(listed) == 3
    assert [w["waiting"] for w in archive.list_waiting_imports(ctx)["items"]] == [3]
    assert session["totals"]["found"] == 4 and session["totals"]["waiting"] == 3      # 4 files, 3 photos
    assert session["totals"]["live_clips"] == 1
    assert len(session["recent_photo_ids"]) == 3
    assert imports.list_import_files(ctx, sid, status="Queued")["total"] == 3
    assert imports.list_import_files(ctx, sid)["total"] == 4                           # every file is still listed

    ids = {w["photo"]["file_name"]: w["photo"]["photo_id"] for w in listed}
    live_still = next(w["photo"]["photo_id"] for w in listed if w["photo"].get("live_motion_id"))
    other = next(i for i in ids.values() if i != live_still)
    job = archive.approve_waiting_photos(ctx, [live_still, other])
    assert runtime.jobs().wait(job, timeout=60) == "succeeded"
    assert runtime.jobs().get_job(ctx, job)["result"] == {"changed": 2, "failed": []}  # not 3
    totals = imports.get_import_session(ctx, sid)["totals"]
    assert (totals["added"], totals["waiting"]) == (2, 1)
    assert db.query_one("SELECT COUNT(*) FROM ImportStaging WHERE status = 'Archived'")[0] == 3  # the clip went along


def test_the_smallest_size_asked_for_is_the_one_used(db, ctx, tmp_path):
    folder = tmp_path / "old scans"
    folder.mkdir()
    for i in range(3):
        im = Image.new("RGB", (1000, 800), (60 * i, 90, 120))
        ImageDraw.Draw(im).rectangle((90 * i, 60, 500, 400), fill=(200, 40 * i, 10))
        im.save(folder / f"old{i}.jpg", quality=60)
        assert (folder / f"old{i}.jpg").stat().st_size < 20 * 1024
    assert copies.get_photo_filter_settings(ctx)["min_file_size"] == 20 * 1024
    assert _import(ctx, folder)["totals"]["filtered"] == 3                              # the setting, when not asked
    again = tmp_path / "old scans again"
    shutil.copytree(folder, again)
    totals = _import(ctx, again, min_file_size=0)["totals"]
    assert (totals["filtered"], totals["added"]) == (0, 3)                              # 0: none is too small
    assert copies.get_photo_filter_settings(ctx)["min_file_size"] == 20 * 1024          # only this import
