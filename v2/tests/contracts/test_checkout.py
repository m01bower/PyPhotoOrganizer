"""Contract tests for L5 Export and check-out. Both the stand-in and the real module must pass."""
from __future__ import annotations

import shutil

import pytest

from core.checkout import service as checkout
from core.contracts.errors import ErrorCode, ServiceError
from core.jobs import service as jobs
from core.shared import runtime

# The sample library starts with check-out 1 (photo 5) In review with a conflicting date,
# and check-out 2 (photo 7) Out.


def _run(ctx, job_id):
    assert isinstance(job_id, int)
    runtime.jobs().wait(job_id)
    return jobs.get_job(ctx, job_id)


def test_preview_export_shape(impl, ctx):
    p = checkout.preview_export(ctx, [1, 2, 999_999])
    assert p["photos"] == 2 and p["files"] >= 2 and len(p["sample"]) == 2
    item = p["sample"][0]
    assert {"photo_id", "image_action", "sidecars", "warnings"} <= set(item)
    assert any("999999" in w for w in p["warnings"])


def test_preview_counts_every_photo_and_says_each_note_once(impl, ctx):  # CC-048
    p = checkout.preview_export(ctx, [1, 2, 3], picture="original")
    assert sum(p["images"].values()) == p["photos"] == 3
    assert set(p["images"]) <= {"copy", "copy_with_metadata", "copy_edited", "copy_raw_untouched"}
    texts = [n["text"] for n in p["notes"]]
    assert len(texts) == len(set(texts))
    for n in p["notes"]:
        assert 1 <= n["photos"] <= p["photos"]
        assert n["photos"] == sum(n["text"] in i["warnings"] for i in p["sample"])
    assert not any("Lightroom" in w for w in p["warnings"])     # the sample photos' sidecars are not Lightroom's


def test_preview_and_export_check_inputs(impl, ctx, tmp_path):
    for call in (lambda: checkout.preview_export(ctx, []),
                 lambda: checkout.preview_export(ctx, [1], "raw"),  # type: ignore[arg-type]
                 lambda: checkout.preview_export(ctx, [1], sidecar_formats=["json"]),
                 lambda: checkout.start_export(ctx, [1], "relative/folder"),
                 lambda: checkout.start_export(ctx, [1], "")):
        with pytest.raises(ServiceError) as e:
            call()
        assert e.value.code is ErrorCode.INVALID_INPUT


def test_an_edited_photo_goes_out_edited_unless_original_is_asked(impl, ctx, tmp_path):  # CC-029
    from core.edits import service as edits
    edits.add_edit(ctx, [3], {"kind": "brightness", "params": {"amount": 20}})
    assert checkout.preview_export(ctx, [3])["sample"][0]["image_action"] == "copy_edited"
    assert checkout.preview_export(ctx, [3], picture="original")["sample"][0]["image_action"] != "copy_edited"
    job = _run(ctx, checkout.start_export(ctx, [3], str(tmp_path / "Out"), picture="original"))
    assert job["state"] == "succeeded" and job["result"]["changed"] == 1
    for call in (lambda: checkout.preview_export(ctx, [3], picture="raw"),  # type: ignore[arg-type]
                 lambda: checkout.start_export(ctx, [3], str(tmp_path), picture="raw")):  # type: ignore[arg-type]
        with pytest.raises(ServiceError) as e:
            call()
        assert e.value.code is ErrorCode.INVALID_INPUT


def test_export_with_check_out_records_and_reports_bad_photos(impl, ctx, tmp_path):
    job = _run(ctx, checkout.start_export(ctx, [3, 999_999], str(tmp_path / "Out"), check_out=True))
    assert job["state"] == "succeeded"
    assert job["result"]["changed"] == 1
    assert [(f["id"], f["code"]) for f in job["result"]["failed"]] == [(999_999, "NOT_FOUND")]
    outs = checkout.list_check_outs(ctx, photo_id=3)["items"]
    assert len(outs) == 1 and outs[0]["status"] == "Out"
    assert str(tmp_path) not in outs[0]["destination_name"]
    log = checkout.list_export_log(ctx, photo_id=3)["items"]
    assert log and log[0]["file_hash"]


def test_check_in_sets_a_status(impl, ctx):
    job = _run(ctx, checkout.start_check_in(ctx, [2, 1, 999]))
    assert job["state"] == "succeeded" and job["result"]["changed"] == 1
    codes = {f["id"]: f["code"] for f in job["result"]["failed"]}
    assert codes == {1: "CONFLICT", 999: "NOT_FOUND"}       # 1 is not Out; 999 does not exist
    assert checkout.get_check_out(ctx, 2)["status"] in ("Returned unchanged", "Returned changed", "In review",
                                                          "Accepted")
    assert checkout.get_check_out(ctx, 2)["checked_in"]


def test_changes_listed_field_by_field(impl, ctx):
    c = checkout.get_check_out(ctx, 1)
    assert c["status"] == "In review" and c["has_conflict"] and c["changes"] >= 1
    changes = checkout.list_check_in_changes(ctx, 1)["items"]
    assert {"field", "old", "new", "conflict"} <= set(changes[0])


def test_approve_and_reject_only_in_review(impl, ctx):
    r = checkout.approve_check_in(ctx, [1, 2, 999])
    assert r["changed"] == 1
    assert {f["id"]: f["code"] for f in r["failed"]} == {2: "CONFLICT", 999: "NOT_FOUND"}
    assert checkout.get_check_out(ctx, 1)["status"] == "Accepted"
    assert checkout.reject_check_in(ctx, [1])["failed"][0]["code"] == "CONFLICT"
    with pytest.raises(ServiceError) as e:
        checkout.approve_check_in(ctx, [])
    assert e.value.code is ErrorCode.INVALID_INPUT


def test_unknown_check_out_is_not_found(impl, ctx):
    for call in (lambda: checkout.get_check_out(ctx, 999), lambda: checkout.list_check_in_changes(ctx, 999)):
        with pytest.raises(ServiceError) as e:
            call()
        assert e.value.code is ErrorCode.NOT_FOUND


def test_list_check_outs_filters_and_pages(impl, ctx):
    assert [c["check_out_id"] for c in checkout.list_check_outs(ctx, status="Out")["items"]] == [2]
    first = checkout.list_check_outs(ctx, page_size=1)
    assert len(first["items"]) == 1 and first["next_cursor"]
    second = checkout.list_check_outs(ctx, cursor=first["next_cursor"], page_size=1)
    assert second["items"][0]["check_out_id"] != first["items"][0]["check_out_id"]
    with pytest.raises(ServiceError) as e:
        checkout.list_check_outs(ctx, status="Lost")  # type: ignore[arg-type]
    assert e.value.code is ErrorCode.INVALID_INPUT


def test_sidecar_formats(impl, ctx):
    assert checkout.get_sidecar_formats(ctx) == ["xmp"]
    assert checkout.set_sidecar_formats(ctx, ["xmp", "aae"]) == ["xmp", "aae"]
    for bad in ([], ["picasa.ini"], ["docx"]):
        with pytest.raises(ServiceError) as e:
            checkout.set_sidecar_formats(ctx, bad)
        assert e.value.code is ErrorCode.INVALID_INPUT


def test_list_checked_out_photos_names_only_photos_out(impl, ctx, tmp_path):  # CC-060
    assert checkout.list_checked_out_photos(ctx, [5, 7, 7, 999_999]) == [7]   # 5 is back In review
    assert checkout.list_checked_out_photos(ctx, []) == []
    _run(ctx, checkout.start_export(ctx, [3], str(tmp_path / "Out"), check_out=True))
    assert checkout.list_checked_out_photos(ctx, [3, 7]) == [3, 7]
    _run(ctx, checkout.start_check_in(ctx, [2]))
    assert checkout.list_checked_out_photos(ctx, [3, 7]) == [3]
    for bad in ("7", [True], ["7"], list(range(1, 502))):
        with pytest.raises(ServiceError) as e:
            checkout.list_checked_out_photos(ctx, bad)  # type: ignore[arg-type]
        assert e.value.code is ErrorCode.INVALID_INPUT


def test_last_export_names_its_folder_for_show_folder(impl, ctx, tmp_path):  # CC-061
    before = checkout.get_last_export(ctx)
    assert before is None or {"exported", "destination_name", "photos", "folder", "exists"} <= set(before)
    out = tmp_path / "Lightroom in"
    out.mkdir()
    job = _run(ctx, checkout.start_export(ctx, [2, 3], str(out)))
    assert job["state"] == "succeeded" and job["result"]["changed"] == 2, job["result"]
    last = checkout.get_last_export(ctx)
    assert last is not None
    assert (last["destination_name"], last["photos"], last["folder"], last["exists"]) == ("Lightroom in", 2, str(out), True)
    assert last["exported"]
    shutil.rmtree(out)
    assert checkout.get_last_export(ctx)["exists"] is False  # type: ignore[index]
