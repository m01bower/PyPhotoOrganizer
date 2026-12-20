"""Contract tests for the delete vault. Both the stand-in and the real module must pass."""
from __future__ import annotations

import pytest

from core.contracts.errors import ErrorCode, ServiceError
from core.jobs import service as jobs
from core.ratings import service as ratings
from core.shared import runtime
from core.vault import service as vault

# Photo 1 is in the archive. Deleting it through Delete marked photos (C10) puts it in the vault.


def _delete(ctx, photo_id):  # type: ignore[no-untyped-def]
    ratings.toggle_red_x(ctx, [photo_id])
    assert ratings.delete_red_x_photos(ctx, [photo_id])["changed"] == 1


def _ids(page):  # type: ignore[no-untyped-def]
    return [r["photo"]["photo_id"] for r in page["items"]]


def _wait_result(ctx, job_id):  # type: ignore[no-untyped-def]
    assert runtime.jobs().wait(job_id) == "succeeded"
    return jobs.get_job(ctx, job_id)["result"]


def test_deleted_photo_is_listed(impl, ctx):
    _delete(ctx, 1)
    page = vault.list_deleted_photos(ctx)
    row = next(r for r in page["items"] if r["photo"]["photo_id"] == 1)
    assert row["photo"]["stage"] == "in_vault" and row["purged"] is None
    assert row["deleted"] and row["file_size"] > 0 and isinstance(row["deleted_id"], int)
    assert 1 in _ids(vault.list_deleted_photos(ctx, purged=False))
    assert 1 not in _ids(vault.list_deleted_photos(ctx, purged=True))


def test_restore_brings_photo_back_and_reports_unknown(impl, ctx):
    _delete(ctx, 1)
    r = vault.restore_deleted_photos(ctx, [1, 999_999])
    assert r["changed"] == 1 and [(f["id"], f["code"]) for f in r["failed"]] == [(999_999, "NOT_FOUND")]
    assert 1 not in _ids(vault.list_deleted_photos(ctx))
    assert ratings.list_photo_tags(ctx, 1) is not None          # back in the archive
    with pytest.raises(ServiceError) as e:
        vault.restore_deleted_photos(ctx, [])
    assert e.value.code is ErrorCode.INVALID_INPUT


def test_undo_of_a_delete_keeps_the_red_x(impl, ctx):
    """CC-090: Restore clears the red X; Undo of the delete puts the photo back as it was, marked."""
    def marked() -> list[int]:
        return [p["photo_id"] for p in ratings.list_red_x_photos(ctx)["photos"]["items"]]
    _delete(ctx, 1)
    assert vault.restore_deleted_photos(ctx, [1], keep_red_x=True)["changed"] == 1
    assert 1 in marked()
    assert ratings.delete_red_x_photos(ctx, [1])["changed"] == 1
    assert vault.restore_deleted_photos(ctx, [1])["changed"] == 1
    assert 1 not in marked()


def test_purge_keeps_records_and_blocks_restore(impl, ctx):
    _delete(ctx, 1)
    before = vault.preview_purge_vault(ctx)
    assert before["files"] >= 1 and before["total_bytes"] > 0
    result = _wait_result(ctx, vault.start_purge_vault(ctx))
    assert result["changed"] == before["files"] and result["failed"] == []
    assert vault.preview_purge_vault(ctx)["files"] == 0
    row = next(r for r in vault.list_deleted_photos(ctx, purged=True)["items"] if r["photo"]["photo_id"] == 1)
    assert row["purged"]                                         # the record stays, marked purged
    r = vault.restore_deleted_photos(ctx, [1])
    assert r["changed"] == 0 and [f["code"] for f in r["failed"]] == ["CONFLICT"]


def test_purge_selected_only_touches_those(impl, ctx):
    _delete(ctx, 1)
    _delete(ctx, 2)
    result = _wait_result(ctx, vault.start_purge_deleted_photos(ctx, [1, 999_999]))
    assert result["changed"] == 1 and [f["id"] for f in result["failed"]] == [999_999]
    assert 2 in _ids(vault.list_deleted_photos(ctx, purged=False))
    again = _wait_result(ctx, vault.start_purge_deleted_photos(ctx, [1]))
    assert again["changed"] == 0 and again["failed"] == []      # already purged: not counted
    assert vault.restore_deleted_photos(ctx, [2])["changed"] == 1


def test_paging(impl, ctx):
    for pid in (1, 2, 3):
        _delete(ctx, pid)
    first = vault.list_deleted_photos(ctx, page_size=2)
    assert len(first["items"]) == 2 and first["next_cursor"]
    rest = vault.list_deleted_photos(ctx, cursor=first["next_cursor"], page_size=1000)
    assert not set(_ids(first)) & set(_ids(rest))
    with pytest.raises(ServiceError) as e:
        vault.list_deleted_photos(ctx, page_size=0)
    assert e.value.code is ErrorCode.INVALID_INPUT


def test_forget_removes_the_photo_from_the_vault_list(impl, ctx):
    """CC-041: Erase and forget completely, for a photo still restorable and for one already erased."""
    _delete(ctx, 1)
    _delete(ctx, 2)
    _wait_result(ctx, vault.start_purge_deleted_photos(ctx, [2]))
    result = _wait_result(ctx, vault.start_forget_deleted_photos(ctx, [1, 2, 999_999]))
    assert result["changed"] == 2 and [(f["id"], f["code"]) for f in result["failed"]] == [(999_999, "NOT_FOUND")]
    assert result["bytes_freed"] > 0                             # photo 1's file was still there
    left = _ids(vault.list_deleted_photos(ctx))
    assert 1 not in left and 2 not in left
    r = vault.restore_deleted_photos(ctx, [1])
    assert r["changed"] == 0 and [f["code"] for f in r["failed"]] == ["NOT_FOUND"]
    with pytest.raises(ServiceError) as e:
        vault.start_forget_deleted_photos(ctx, [])
    assert e.value.code is ErrorCode.INVALID_INPUT


def test_a_rejected_photo_brought_back_waits_for_approval_again(impl, ctx):    # CC-088
    from core.archive import service as archive
    from core.ratings import service as marks
    session = "2024-07-01_090000"

    def waiting():  # type: ignore[no-untyped-def]
        return archive.list_waiting_photos(ctx, session)["items"]
    before = waiting()
    _wait_result(ctx, archive.reject_waiting_photos(ctx, [9104]))
    assert len(waiting()) == len(before) - 1
    r = vault.restore_deleted_photos(ctx, [9104])
    assert (r["changed"], r["waiting"], r["failed"]) == (1, 1, [])
    assert waiting() == before                                   # its group, date, name, place and marks as before
    assert 9104 not in _ids(vault.list_deleted_photos(ctx))
    again = vault.restore_deleted_photos(ctx, [9104])
    assert again["changed"] == 0 and len(again["failed"]) == 1
    _wait_result(ctx, archive.approve_waiting_photos(ctx, [9104]))        # it can still be approved
    assert marks.list_photo_tags(ctx, 9104) is not None
    _delete(ctx, 1)
    assert vault.restore_deleted_photos(ctx, [1])["waiting"] == 0         # a photo of the archive goes back there
