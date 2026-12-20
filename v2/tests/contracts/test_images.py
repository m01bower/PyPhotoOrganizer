"""Contract tests for C7 Thumbnails and images. Both the stand-in and the real module must pass."""
from __future__ import annotations

import pytest

from core.contracts.errors import ErrorCode, ServiceError
from core.images import service as images
from core.jobs import service as jobs
from core.shared import runtime



@pytest.fixture(autouse=True)
def _thumb_cache(tmp_path, monkeypatch):
    """Keep the real code's per-machine cache in the test folder, never the operator's settings folder."""
    monkeypatch.setenv("PYPHOTO_THUMB_CACHE", str(tmp_path / "thumbs"))


# Photo 1 is a Tuscany JPEG, photo 48 the video, in the sample library.


def _code(fn, *args, **kw):  # type: ignore[no-untyped-def]
    with pytest.raises(ServiceError) as e:
        fn(*args, **kw)
    return e.value.code


def test_thumbnail_is_browser_ready_bytes(impl, ctx):
    t = images.get_thumbnail(ctx, 1, "medium")
    assert isinstance(t["data"], bytes) and t["data"][:2] == b"\xff\xd8"
    assert t["media_type"] == "image/jpeg"
    assert t["width"] > 0 and t["height"] > 0 and t["etag"]


def test_phone_thumbnail_is_webp(impl, ctx):
    t = images.get_thumbnail(ctx, 1, "phone")
    assert t["media_type"] == "image/webp" and t["data"][8:12] == b"WEBP"
    assert t["width"] <= images.get_thumbnail(ctx, 1, "large")["width"]


def test_video_has_a_thumbnail(impl, ctx):
    assert images.get_thumbnail(ctx, 48, "small")["data"]


def test_sizes_and_unknown_photo(impl, ctx):
    assert _code(images.get_thumbnail, ctx, 1, "screen") is ErrorCode.INVALID_INPUT
    assert _code(images.get_thumbnail, ctx, 1, "huge") is ErrorCode.INVALID_INPUT
    assert _code(images.get_thumbnail, ctx, 999_999, "small") is ErrorCode.NOT_FOUND
    assert _code(images.get_image, ctx, 999_999) is ErrorCode.NOT_FOUND
    assert _code(images.get_image, ctx, 1, "phone") is ErrorCode.INVALID_INPUT


def test_screen_and_full_images(impl, ctx):
    screen = images.get_image(ctx, 1)
    full = images.get_image(ctx, 1, "full")
    assert screen["media_type"] in ("image/jpeg", "image/webp")
    assert full["width"] >= screen["width"]
    assert full["etag"] != screen["etag"]


def test_address_matches_etag_and_is_stable(impl, ctx):
    a = images.get_thumbnail_address(ctx, 1)
    assert a["photo_id"] == 1 and a["file_hash"] and a["thumbnail_version"] >= 1
    assert "phone" in a["sizes"] and "screen" not in a["sizes"]
    assert images.get_thumbnail(ctx, 1, "small")["etag"] == images.get_thumbnail(ctx, 1, "small")["etag"]
    assert _code(images.get_thumbnail_address, ctx, 999_999) is ErrorCode.NOT_FOUND


def test_rebuild_thumbnails_job_finishes_and_reports_unknown(impl, ctx):
    job_id = images.start_rebuild_thumbnails(ctx, [1, 2, 999_999])
    assert isinstance(job_id, int)
    assert runtime.jobs().wait(job_id) == "succeeded"
    result = jobs.get_job(ctx, job_id)["result"]
    assert result["changed"] == 2 and [f["id"] for f in result["failed"]] == [999_999]
    whole = images.start_rebuild_thumbnails(ctx)
    assert runtime.jobs().wait(whole) == "succeeded"
    assert _code(images.start_rebuild_thumbnails, ctx, []) is ErrorCode.INVALID_INPUT


def test_cache_limit(impl, ctx):
    info = images.get_thumbnail_cache(ctx)
    assert info["used_bytes"] >= 0 and info["limit_mb"] >= 100
    assert images.set_thumbnail_cache_limit(ctx, 5000)["limit_mb"] == 5000
    assert images.get_thumbnail_cache(ctx)["limit_mb"] == 5000
    for bad in (0, 99, 2_000_000, True):
        assert _code(images.set_thumbnail_cache_limit, ctx, bad) is ErrorCode.INVALID_INPUT


def test_edit_state_and_edited_copy(impl, ctx, tmp_path):  # CC-029
    from PIL import Image

    from core.edits import service as edits
    assert images.run_get_edit_state(ctx, 1) == ""
    edits.add_edit(ctx, [1], {"kind": "brightness", "params": {"amount": 20}})
    state = images.run_get_edit_state(ctx, 1)
    assert state and isinstance(state, str)
    edits.add_edit(ctx, [1], {"kind": "contrast", "params": {"amount": 10}})
    assert images.run_get_edit_state(ctx, 1) not in ("", state)
    dest = tmp_path / "copy.jpg"
    assert images.run_write_edited_copy(ctx, 1, str(dest)) == images.run_get_edit_state(ctx, 1)
    with Image.open(dest) as img:
        assert img.width > 0
    assert _code(images.run_write_edited_copy, ctx, 1, "relative.jpg") is ErrorCode.INVALID_INPUT
    assert _code(images.run_get_edit_state, ctx, 999_999) is ErrorCode.NOT_FOUND
    assert _code(images.run_write_edited_copy, ctx, 999_999, str(tmp_path / "x.jpg")) is ErrorCode.NOT_FOUND


def test_a_video_gives_its_own_file_to_stream(impl, ctx):    # CC-070
    v = images.get_video(ctx, 48)
    from pathlib import Path
    p = Path(v["path"])
    assert p.is_absolute() and p.is_file() and p.stat().st_size == v["size"] > 0
    assert v["media_type"] == "video/quicktime"            # the sample's video is a .mov
    assert _code(images.get_video, ctx, 1) is ErrorCode.INVALID_INPUT          # a photo, not a video
    assert _code(images.get_video, ctx, 999_999) is ErrorCode.NOT_FOUND


def test_all_file_information_reads_every_field(impl, ctx):    # CC-072
    import json
    import re
    info = images.get_file_info(ctx, 1)
    assert info["photo_id"] == 1 and info["file_name"] and isinstance(info["from_file"], bool)
    assert info["groups"] and all(g["heading"] and g["family"] and g["rows"] for g in info["groups"])
    assert all(isinstance(r["name"], str) and isinstance(r["value"], str) for g in info["groups"] for r in g["rows"])
    assert info["note"] is None if info["from_file"] else info["note"]
    text = json.dumps(info)
    assert not re.search(r'"(/|[A-Za-z]:\\\\)[^"]*/', text)                  # never a path of the file or its folder
    video = images.get_file_info(ctx, 48)
    if video["from_file"] and impl == "real":
        assert "QuickTime" in {g["family"] for g in video["groups"]}
    assert _code(images.get_file_info, ctx, 999_999) is ErrorCode.NOT_FOUND


def test_the_live_photo_check_gives_findings_for_check_my_library(impl, ctx):    # CC-084
    found = images.run_check_live_photo_pairs(ctx)
    assert isinstance(found, list)
    for f in found:
        assert set(f) == {"finding_id", "kind", "title", "detail", "count", "photo_ids", "examples", "fix", "what_to_do"}
        assert f["fix"] is not None or f["what_to_do"]
