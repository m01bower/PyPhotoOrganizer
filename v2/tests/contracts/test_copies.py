"""Contract tests for C2 Filter, hash and copy groups. Both the stand-in and the real module must pass."""
from __future__ import annotations

import json

import pytest

from core.contracts.errors import ErrorCode, ServiceError
from core.copies import service as copies
from core.imports import service as imports
from core.jobs import service as jobs
from core.shared import runtime

# Sample imports (see test_imports.py): on the "Canon card" photo 2 was found twice and an icon was
# filtered; the "Phone" sent photo 1 again; "Old laptop" was imported with review on and has
# similar shots (photos 33-35, and 38 that looks like archived photo 37).


def _code(fn, *args, **kw):  # type: ignore[no-untyped-def]
    with pytest.raises(ServiceError) as e:
        fn(*args, **kw)
    return e.value.code


def _sid(ctx, source_name):  # type: ignore[no-untyped-def]
    return next(s["session_id"] for s in imports.list_import_sessions(ctx)["items"]
                if s["source_name"] == source_name)


def test_photo_filter_settings(impl, ctx):
    s = copies.get_photo_filter_settings(ctx)
    assert s["camera_overrides_size"] is True and s["min_file_size"] == 20_480 and s["max_width"] >= s["min_long_side"]
    assert (s["min_long_side"], s["ask_long_side"]) == (400, 800)       # CC-101: the long side decides
    after = copies.update_photo_filter_settings(ctx, {"camera_overrides_size": False, "min_long_side": 300})
    assert after["camera_overrides_size"] is False and after["min_long_side"] == 300
    assert after["ask_long_side"] == s["ask_long_side"]                 # keys left out keep their value
    assert copies.get_photo_filter_settings(ctx) == after


def test_photo_filter_settings_are_checked(impl, ctx):
    for bad in ({"min_file_size": -1}, {"min_long_side": 60_000}, {"min_width": 640}, {"colour": True}, {"excluded_name_patterns": [""]},
                {"require_exif": "yes"}):
        assert _code(copies.update_photo_filter_settings, ctx, bad) is ErrorCode.INVALID_INPUT


def test_set_small_pictures_kept_checks_its_photos(impl, ctx):
    assert _code(copies.set_small_pictures_kept, ctx, []) is ErrorCode.INVALID_INPUT
    r = copies.set_small_pictures_kept(ctx, [999_999])
    assert r["changed"] == 0 and [f["code"] for f in r["failed"]] == ["NOT_FOUND"]


def test_copy_groups_of_an_import(impl, ctx):
    groups = copies.list_copy_groups(ctx, _sid(ctx, "Canon card"))["items"]
    g = next(x for x in groups if x["photo_id"] == 2)
    assert g["copy_count"] == len(g["members"]) == 2 and not g["already_in_archive"]
    assert g["members"][0]["is_kept"] and g["kept_file_id"] == g["members"][0]["file_id"]
    assert g["keep_reason"] in ("best_own_date", "most_metadata", "only_copy", "operator") and g["why"]
    assert sum(m["is_kept"] for m in g["members"]) == 1


def test_copies_of_archived_photos(impl, ctx):
    phone = copies.list_copy_groups(ctx, _sid(ctx, "Phone"), already_in_archive=True)["items"]
    g = next(x for x in phone if x["photo_id"] == 1)
    sessions = {m["session_id"] for m in g["members"]}           # every import's copies, not only this one's
    assert g["already_in_archive"] and {_sid(ctx, "Canon card"), _sid(ctx, "Phone")} <= sessions
    everywhere = {x["photo_id"] for x in copies.list_copy_groups(ctx)["items"]}
    assert {1, 2} <= everywhere
    assert _code(copies.list_copy_groups, ctx, "no-such-session") is ErrorCode.NOT_FOUND


def test_get_copy_group(impl, ctx):
    single = copies.get_copy_group(ctx, 5)
    assert single["copy_count"] == 1 and single["keep_reason"] == "only_copy"
    assert copies.get_copy_group(ctx, 2)["copy_count"] == 2
    assert _code(copies.get_copy_group, ctx, 999_999) is ErrorCode.NOT_FOUND


def test_similar_shots_of_an_import(impl, ctx):
    page = copies.list_import_similar_groups(ctx, _sid(ctx, "Old laptop"))
    assert page["items"]
    for g in page["items"]:
        assert len(g["members"]) >= 2 and g["status"] in ("open", "settled", "kept_all")
        assert g["suggested_photo_id"] in [m["photo_id"] for m in g["members"]]
    assert any(g["looks_like_archived"] for g in page["items"])
    assert copies.list_import_similar_groups(ctx, _sid(ctx, "Canon card"))["items"] == []   # review was off
    assert _code(copies.list_import_similar_groups, ctx, "no-such-session") is ErrorCode.NOT_FOUND


def test_similar_shots_need_the_feature(impl, ctx):
    runtime.db().write(lambda c: c.execute("UPDATE DatabaseMetadata SET enabled_features = ? WHERE id = 1",
                                           (json.dumps(["tags"]),)))
    assert _code(copies.list_import_similar_groups, ctx, _sid(ctx, "Old laptop")) is ErrorCode.NOT_AVAILABLE


def test_import_anyway_brings_back_a_filtered_file(impl, ctx):
    sid = _sid(ctx, "Canon card")
    filtered = imports.list_import_files(ctx, sid, status="Filtered")["items"][0]
    kept = imports.list_import_files(ctx, sid, status="Archived", page_size=1)["items"][0]
    assert _code(copies.start_import_anyway, ctx, sid, []) is ErrorCode.INVALID_INPUT
    assert _code(copies.start_import_anyway, ctx, "no-such-session", [1]) is ErrorCode.NOT_FOUND
    job_id = copies.start_import_anyway(ctx, sid, [filtered["file_id"], kept["file_id"]])
    assert runtime.jobs().wait(job_id) == "succeeded"
    result = jobs.get_job(ctx, job_id)["result"]
    assert result["changed"] == 1 and [f["code"] for f in result["failed"]] == ["CONFLICT"]
    assert imports.list_import_files(ctx, sid, status="Filtered")["items"] == []
