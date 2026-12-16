"""Contract tests for C16 Underwater fix. Both the stand-in and the real module must pass."""
from __future__ import annotations

import pytest

from core.contracts.errors import ErrorCode, ServiceError
from core.jobs import service as jobs
from core.settings import service as settings
from core.shared import runtime
from core.underwater import service as underwater

@pytest.fixture(autouse=True)
def _local_model(tmp_path, monkeypatch):
    """The real code never downloads in tests: the depth model comes from a small local file."""
    fake = tmp_path / "fake-model.onnx"
    fake.write_bytes(b"not a real model" * 64)
    monkeypatch.setenv("PYPHOTO_DEPTH_MODEL_URL", fake.as_uri())


# Photos 19-32 are recognised as underwater: one dive 19-25, another 26-32 the next day.
# Photo 22 is marked Check this one; photo 48 is a video; photo 1 was taken above water.


def _download(ctx):
    job_id = underwater.start_underwater_model_download(ctx)
    assert runtime.jobs().wait(job_id) == "succeeded"
    return job_id


def _fix(ctx, ids):
    r = underwater.add_underwater_fix(ctx, ids)
    if r["job_id"] is not None:
        assert runtime.jobs().wait(r["job_id"]) == "succeeded"
    return r


def test_model_download_once(impl, ctx):
    m = underwater.get_underwater_model(ctx)
    assert m["downloaded"] is False and m["licence"] == "Apache-2.0" and m["size_bytes"] > 0
    job_id = _download(ctx)
    assert jobs.get_job(ctx, job_id)["type"] == "underwater_model_download"
    assert underwater.get_underwater_model(ctx)["downloaded"] is True
    with pytest.raises(ServiceError) as e:
        underwater.start_underwater_model_download(ctx)
    assert e.value.code is ErrorCode.CONFLICT


def test_fix_needs_the_model_first(impl, ctx):
    with pytest.raises(ServiceError) as e:
        underwater.add_underwater_fix(ctx, [19])
    assert e.value.code is ErrorCode.PRECONDITION_FAILED


def test_feature_off_is_not_available(impl, ctx):
    settings.set_feature(ctx, "underwater_fix", False)
    for call in (lambda: underwater.get_underwater_model(ctx), lambda: underwater.get_dive(ctx, 19),
                 lambda: underwater.list_underwater_checks(ctx)):
        with pytest.raises(ServiceError) as e:
            call()
        assert e.value.code is ErrorCode.NOT_AVAILABLE


def test_dives_follow_the_gap(impl, ctx):
    d = underwater.get_dive(ctx, 21)
    assert d["photo_ids"] == list(range(19, 26)) and d["gap_minutes"] == 45
    assert underwater.get_dive(ctx, 1)["photo_ids"] == [1]          # above water: a dive of its own
    assert underwater.set_dive_gap(ctx, 3 * 24 * 60 // 6) == 720
    assert underwater.get_dive(ctx, 21)["photo_ids"] == list(range(19, 26))
    for bad in (0, 721, 4.5):
        with pytest.raises(ServiceError) as e:
            underwater.set_dive_gap(ctx, bad)  # type: ignore[arg-type]
        assert e.value.code is ErrorCode.INVALID_INPUT
    with pytest.raises(ServiceError) as e:
        underwater.get_dive(ctx, 999_999)
    assert e.value.code is ErrorCode.NOT_FOUND


def test_add_fix_measures_each_photo_and_reports_failures(impl, ctx):
    _download(ctx)
    r = _fix(ctx, [19, 20, 48, 999_999])
    assert r["changed"] == 2
    assert sorted((f["id"], f["code"]) for f in r["failed"]) == [(48, "INVALID_INPUT"), (999_999, "NOT_FOUND")]
    f = underwater.get_underwater_fix(ctx, 19)
    assert f["on"] and f["recognised"] and f["touchups"] == f["measured"] and f["depth_map_ready"]
    assert underwater.add_underwater_fix(ctx, [19])["changed"] == 0     # already on: not counted


def test_touched_up_photos_keep_their_settings(impl, ctx):
    _download(ctx)
    _fix(ctx, list(range(19, 26)))
    one = underwater.set_underwater_touchups(ctx, [20], {"warmth": 30})
    assert one["changed"] == 1 and underwater.get_underwater_fix(ctx, 20)["touched_by_operator"]
    many = underwater.set_underwater_touchups(ctx, list(range(19, 26)), {"depth": 80})
    assert many["kept_own"] == 1 and many["changed"] == 6
    assert underwater.get_underwater_fix(ctx, 20)["touchups"]["depth"] != 80 or \
        underwater.get_underwater_fix(ctx, 20)["measured"]["depth"] == 80
    again = underwater.set_underwater_touchups(ctx, [19, 21], {"depth": 80})
    assert again["changed"] == 0                                        # already 80: not counted


def test_touchups_are_checked(impl, ctx):
    _download(ctx)
    _fix(ctx, [19])
    for bad in ({"depth": 101}, {"warmth": -101}, {"water_type": "red_sea"}, {"crop": 1}, {}):
        with pytest.raises(ServiceError) as e:
            underwater.set_underwater_touchups(ctx, [19], bad)  # type: ignore[arg-type]
        assert e.value.code is ErrorCode.INVALID_INPUT
    r = underwater.set_underwater_touchups(ctx, [19, 26], {"tint": 5})
    assert [(f["id"], f["code"]) for f in r["failed"]] == [(26, "CONFLICT")]


def test_apply_to_rest_of_dive_then_reset_and_remove(impl, ctx):
    _download(ctx)
    _fix(ctx, list(range(19, 26)))
    underwater.set_underwater_touchups(ctx, [21], {"strength": 70})     # 21 is now touched up
    underwater.set_underwater_touchups(ctx, [19], {"depth": 90, "tint": -10})
    r = underwater.set_underwater_touchups_for_dive(ctx, 19)
    assert r["kept_own"] == 1 and r["changed"] == 5
    assert underwater.get_underwater_fix(ctx, 23)["touchups"]["depth"] == 90
    assert underwater.get_underwater_fix(ctx, 21)["touchups"]["depth"] != 90 or \
        underwater.get_underwater_fix(ctx, 21)["measured"]["depth"] == 90
    reset = underwater.restore_underwater_touchups(ctx, [19])
    assert reset["changed"] == 1
    f = underwater.get_underwater_fix(ctx, 19)
    assert f["on"] and f["touchups"] == f["measured"] and not f["touched_by_operator"]
    assert underwater.remove_underwater_fix(ctx, [19, 26]) == {"changed": 1, "failed": []}
    assert underwater.get_underwater_fix(ctx, 19)["on"] is False
    with pytest.raises(ServiceError) as e:
        underwater.set_underwater_touchups_for_dive(ctx, 19)
    assert e.value.code is ErrorCode.CONFLICT


def test_depth_map(impl, ctx):
    with pytest.raises(ServiceError) as e:
        underwater.get_depth_map(ctx, 19)
    assert e.value.code is ErrorCode.PRECONDITION_FAILED
    _download(ctx)
    _fix(ctx, [19])
    m = underwater.get_depth_map(ctx, 19)
    assert m["media_type"] in ("image/webp", "image/jpeg") and isinstance(m["data"], bytes) and m["width"] > 0
    assert m["near"] != m["far"]


def test_checks_list_and_looks_right(impl, ctx):
    page = underwater.list_underwater_checks(ctx)
    items = page["items"]
    assert [c["photo"]["photo_id"] for c in items] == [22] and items[0]["reason"]
    assert page["next_cursor"] == ""
    r = underwater.approve_underwater_checks(ctx, [22, 23, 999_999])
    assert r["changed"] == 1 and [f["code"] for f in r["failed"]] == ["NOT_FOUND"]
    assert underwater.list_underwater_checks(ctx)["items"] == []
    assert underwater.get_underwater_fix(ctx, 22)["needs_check"] is False
