"""Contract tests for C3 Date scoring. Both the stand-in and the real module must pass."""
from __future__ import annotations

import pytest

from core.contracts.errors import ErrorCode, ServiceError
from core.dates import service as dates
from core.jobs import service as jobs
from core.shared import runtime

# Photo 1 is a Tuscany photo with a camera date (Level 1); photos 43-47 have no date at all;
# the scans 33-42 have month-only or year-only folder dates.


def _err(fn, *args, **kw) -> ErrorCode:
    with pytest.raises(ServiceError) as e:
        fn(*args, **kw)
    return e.value.code


def test_evidence_panel_shape(impl, ctx):
    ev = dates.get_date_evidence(ctx, 1)
    assert ev["photo_id"] == 1 and ev["date_level"] == 1 and ev["rules_version"] >= 1
    assert ev["suggested"]["precision"] in ("day", "time")
    row = ev["dates_found"][0]
    assert {"evidence_id", "value", "precision", "family", "label", "role", "points", "is_conflict", "note",
            "writer", "standalone_value", "from_copy"} <= set(row)
    f = ev["folder"]
    assert 0 < f["reliability"] < 1 and f["dated"] >= f["matching"]


def test_undated_photo_suggestion_is_only_a_limit_or_none(impl, ctx):
    ev = dates.get_date_evidence(ctx, 43)
    assert ev["suggested"] is None or ev["suggested"].get("is_limit") is True
    assert all(r["role"] != "candidate" for r in ev["dates_found"])


def test_unknown_photo(impl, ctx):
    assert _err(dates.get_date_evidence, ctx, 999_999) is ErrorCode.NOT_FOUND


def test_weights_round_trip_and_unchanged_save_starts_nothing(impl, ctx):
    w = dates.get_score_weights(ctx)
    assert w["auto_accept"] > w["level_2_min"] > w["level_3_min"]
    saved = dates.set_score_weights(ctx, w)
    assert saved["rescore_job_id"] is None and saved["weights"] == w


def test_weights_validation(impl, ctx):
    w = dates.get_score_weights(ctx)
    bad_order = {**w, "level_2_min": w["auto_accept"]}
    assert _err(dates.preview_score_weights, ctx, bad_order) is ErrorCode.INVALID_INPUT
    missing = {k: v for k, v in w.items() if k != "names_cap"}
    assert _err(dates.set_score_weights, ctx, missing) is ErrorCode.INVALID_INPUT
    assert _err(dates.preview_score_weights, ctx, {**w, "agree_max": 101}) is ErrorCode.INVALID_INPUT


def test_preview_counts_moves_without_saving(impl, ctx):
    w = dates.get_score_weights(ctx)
    lower = {**w, "level_2_min": 32, "level_3_min": 20}   # the year-only scans (score 35 real, 45 stand-in) move 3 to 2
    p = dates.preview_score_weights(ctx, lower)
    assert p["photos_rescored"] > 0
    assert any(m["from_level"] == 3 and m["to_level"] == 2 and m["count"] > 0 for m in p["moves"])
    assert len(p["examples"]) <= 12
    assert dates.get_score_weights(ctx) == w


def test_saving_new_weights_starts_a_rescore_job(impl, ctx):
    w = dates.get_score_weights(ctx)
    saved = dates.set_score_weights(ctx, {**w, "level_2_min": 40})
    job_id = saved["rescore_job_id"]
    assert isinstance(job_id, int)
    assert runtime.jobs().wait(job_id) == "succeeded"
    job = jobs.get_job(ctx, job_id)
    assert job["type"] == "rescore" and job["result"]["changed"] >= 1


def test_profiles(impl, ctx):
    items = dates.list_score_profiles(ctx)["items"]
    assert items[0]["is_standard"]
    made = dates.create_score_profile(ctx, "Old scans")
    assert made["weights"] == dates.get_score_weights(ctx) and not made["is_standard"]
    assert _err(dates.create_score_profile, ctx, "old SCANS") is ErrorCode.CONFLICT
    assert _err(dates.create_score_profile, ctx, " ") is ErrorCode.INVALID_INPUT
    assert _err(dates.delete_score_profile, ctx, items[0]["name"]) is ErrorCode.CONFLICT
    assert dates.delete_score_profile(ctx, "Old scans")["name"] == "Old scans"
    assert _err(dates.delete_score_profile, ctx, "Old scans") is ErrorCode.NOT_FOUND


def test_start_rescore_inputs_and_job(impl, ctx):
    assert _err(dates.start_rescore, ctx, photo_ids=[]) is ErrorCode.INVALID_INPUT
    assert _err(dates.start_rescore, ctx, session_id="x", photo_ids=[1]) is ErrorCode.INVALID_INPUT
    job_id = dates.start_rescore(ctx, photo_ids=[33, 999_999])
    assert runtime.jobs().wait(job_id) == "succeeded"
    result = jobs.get_job(ctx, job_id)["result"]
    assert [f["code"] for f in result["failed"]] == ["NOT_FOUND"]


def test_clock_shift_batches_page(impl, ctx):
    page = dates.find_clock_shift_batches(ctx, page_size=1)
    assert "next_cursor" in page
    for b in page["items"]:
        assert b["photo_count"] >= len(b["sample_photo_ids"]) and any(b["shift"].values())
    assert _err(dates.find_clock_shift_batches, ctx, page_size=0) is ErrorCode.INVALID_INPUT


def test_review_accuracy_has_five_levels(impl, ctx):
    acc = dates.get_review_accuracy(ctx)
    assert [a["level"] for a in acc] == [1, 2, 3, 4, 5]
    for a in acc:
        assert a["accepted_unchanged"] <= a["decided"]
        assert (a["rate"] is None) == (a["decided"] == 0)


def test_check_archive_reads_every_file_and_changes_nothing(impl, ctx):
    job_id = dates.start_check_archive(ctx)
    assert runtime.jobs().wait(job_id) == "succeeded"
    job = jobs.get_job(ctx, job_id)
    assert job["type"] == "check_archive" and job["result"]["changed"] == 0
    assert job["result"]["checked"] >= 40


def test_check_my_library_reports_in_parts_and_fixes_what_it_can(impl, ctx):     # CC-079
    from core.contracts.errors import ErrorCode, ServiceError
    job_id = dates.start_check_archive(ctx, ["files", "in_files", "live_photos"])
    assert runtime.jobs().wait(job_id, timeout=120) == "succeeded"
    result = jobs.get_job(ctx, job_id)["result"]
    assert [line["check"] for line in result["checks"]] == ["files", "in_files", "live_photos"]
    assert {line["outcome"] for line in result["checks"]} <= {"all_good", "found", "not_available"}
    keys = {"finding_id", "check", "kind", "title", "detail", "count", "photo_ids", "examples", "fix", "what_to_do"}
    for f in result["findings"]:
        assert set(f) == keys and (f["fix"] is not None or f["what_to_do"])
    assert isinstance(result["all_good"], bool)
    with pytest.raises(ServiceError) as e:
        dates.start_library_fix(ctx, job_id, "no-such-finding")
    assert e.value.code is ErrorCode.NOT_FOUND
    with pytest.raises(ServiceError) as e:
        dates.start_check_archive(ctx, ["everything"])  # type: ignore[list-item]
    assert e.value.code is ErrorCode.INVALID_INPUT


def test_a_copy_beside_the_original_has_its_own_weight(impl, ctx):          # CC-057
    st = dates.get_score_weights(ctx)["standalone"]
    assert st["camera_exif"] > st["sibling_exif"] > st["filename_full"] > st["os_alone"]
