"""Contract tests for L4 Similar photos. Both the stand-in and the real module must pass."""
from __future__ import annotations

import pytest

from core.contracts.errors import ErrorCode, ServiceError
from core.jobs import service as jobs
from core.settings import service as settings
from core.shared import runtime
from core.similar import service as similar

# Sample library: photos 1-3 are a burst (a group with 2 as the suggested pick), 7 and 8 a
# format conversion (kept all), 19-21 a Venice burst; scan 40 is a print of photo 9 under
# another date. Photos 33-48 have no perceptual hash yet, except 40.


def test_find_similar_in_time_window_closest_first(impl, ctx):
    page = similar.find_similar(ctx, 1)
    ids = [s["photo"]["photo_id"] for s in page["items"]]
    assert {2, 3} <= set(ids) and 1 not in ids
    bits = [s["closeness_bits"] for s in page["items"]]
    assert bits == sorted(bits) and all(0 <= b <= 64 for b in bits)


def test_whole_library_finds_the_same_photo_under_another_date(impl, ctx):
    assert 40 not in [s["photo"]["photo_id"] for s in similar.find_similar(ctx, 9)["items"]]
    found = [s["photo"]["photo_id"] for s in similar.find_similar(ctx, 9, "whole_library")["items"]]
    assert 40 in found


def test_find_similar_errors(impl, ctx):
    with pytest.raises(ServiceError) as e:
        similar.find_similar(ctx, 999_999)
    assert e.value.code is ErrorCode.NOT_FOUND
    with pytest.raises(ServiceError) as e:
        similar.find_similar(ctx, 1, "everywhere")  # type: ignore[arg-type]
    assert e.value.code is ErrorCode.INVALID_INPUT


def test_groups_list_and_detail(impl, ctx):
    groups = similar.list_similar_groups(ctx)["items"]
    assert len(groups) >= 2 and all(g["count"] >= 2 for g in groups)
    burst = similar.list_similar_groups(ctx, photo_id=1)["items"]
    assert len(burst) == 1
    detail = similar.get_similar_group(ctx, burst[0]["group_id"])
    assert {m["photo"]["photo_id"] for m in detail["members"]} >= {1, 2, 3}
    assert detail["pick_photo_id"] in {1, 2, 3} and detail["status"] == "open"
    assert all(m["decision"] is None for m in detail["members"])      # never decided for the operator
    assert all(g["status"] == "kept_all" for g in similar.list_similar_groups(ctx, status="kept_all")["items"])
    with pytest.raises(ServiceError) as e:
        similar.get_similar_group(ctx, 999_999)
    assert e.value.code is ErrorCode.NOT_FOUND


def test_groups_page(impl, ctx):
    first = similar.list_similar_groups(ctx, page_size=1)
    assert len(first["items"]) == 1 and first["next_cursor"]
    second = similar.list_similar_groups(ctx, cursor=first["next_cursor"], page_size=1)
    assert second["items"][0]["group_id"] != first["items"][0]["group_id"]


def test_settings_defaults_and_rules(impl, ctx):
    s = similar.get_similar_settings(ctx)
    assert s == {"on_import": True, "time_window_seconds": 120, "threshold_bits": 10}
    s = similar.update_similar_settings(ctx, {"time_window_seconds": 60})
    assert s["time_window_seconds"] == 60 and s["threshold_bits"] == 10
    for bad in ({"time_window_seconds": 30}, {"threshold_bits": 65}, {"on_import": 1}, {"colour": "red"}):
        with pytest.raises(ServiceError) as e:
            similar.update_similar_settings(ctx, bad)  # type: ignore[arg-type]
        assert e.value.code is ErrorCode.INVALID_INPUT


def test_threshold_narrows_the_search(impl, ctx):
    similar.update_similar_settings(ctx, {"threshold_bits": 0})
    assert similar.find_similar(ctx, 1)["items"] == []


def test_start_find_similar_makes_missing_hashes_and_finishes(impl, ctx):
    job = similar.start_find_similar(ctx)
    runtime.jobs().wait(job)
    status = jobs.get_job(ctx, job)
    assert status["state"] == "succeeded" and status["type"] == "find_similar"
    assert status["result"]["hashes_made"] > 0
    again = similar.start_find_similar(ctx, "date_range", "2019-06-01", "2019-06-30")
    runtime.jobs().wait(again)
    assert jobs.get_job(ctx, again)["result"]["hashes_made"] == 0


@pytest.mark.parametrize("kwargs", [{"scope": "date_range"}, {"scope": "date_range", "date_from": "2019-07-01",
                                                               "date_to": "2019-06-01"},
                                    {"scope": "photos"}, {"scope": "archive", "photo_ids": [1]},
                                    {"scope": "galaxy"}])
def test_start_find_similar_checks_its_scope(impl, ctx, kwargs):
    with pytest.raises(ServiceError) as e:
        similar.start_find_similar(ctx, **kwargs)
    assert e.value.code is ErrorCode.INVALID_INPUT


def test_hidden_when_feature_off(impl, ctx):
    settings.set_feature(ctx, "similar_photos", False)
    for call in (lambda: similar.find_similar(ctx, 1), lambda: similar.list_similar_groups(ctx),
                 lambda: similar.start_find_similar(ctx), lambda: similar.get_similar_settings(ctx)):
        with pytest.raises(ServiceError) as e:
            call()
        assert e.value.code is ErrorCode.NOT_AVAILABLE


def _only(*ids: int) -> dict:
    return {"version": 1, "include_in_review": False,
            "root": {"type": "group", "negate": False,
                     "items": [{"join": "and", "node": {"type": "rule", "kind": "photo_ids", "photo_ids": list(ids)}}]}}


def test_the_filter_bar_narrows_stacks_and_look_alikes(impl, ctx):      # CC-102
    everything = similar.list_similar_groups(ctx)["items"]
    burst = similar.list_similar_groups(ctx, photo_id=1)["items"][0]
    narrowed = similar.list_similar_groups(ctx, filter=_only(3))
    assert [g["group_id"] for g in narrowed["items"]] == [burst["group_id"]]   # one matching photo keeps the stack
    assert len(everything) > 1
    empty = {"version": 1, "include_in_review": False, "root": {"type": "group", "negate": False, "items": []}}
    assert len(similar.list_similar_groups(ctx, filter=empty)["items"]) == len(everything)
    assert similar.list_similar_groups(ctx, filter=_only(999_999))["items"] == []
    found = [s["photo"]["photo_id"] for s in similar.find_similar(ctx, 1, filter=_only(3))["items"]]
    assert found == [3]                                                    # the photo searched from need not match
    with pytest.raises(ServiceError) as e:
        similar.find_similar(ctx, 1, filter={"version": 1, "root": {"type": "rule", "kind": "nonsense"}})
    assert e.value.code is ErrorCode.INVALID_INPUT
