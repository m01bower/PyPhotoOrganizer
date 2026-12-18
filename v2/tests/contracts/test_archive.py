"""Contract tests for C5 Archive writer. Both the stand-in and the real module must pass.

Real-module runs build the same sample: import 2024-07-01_090000 with six
photos waiting for approval (photo IDs 9101-9106; 9105 month-only, 9106 no
date) and import 2024-07-08_180000 with two.
"""
from __future__ import annotations

import pytest

from core.archive import service as archive
from core.contracts.errors import ErrorCode, ServiceError
from core.jobs import service as jobs
from core.shared import runtime
from core.vault import service as vault

SESSION = "2024-07-01_090000"


def _code(fn, *args, **kw):  # type: ignore[no-untyped-def]
    with pytest.raises(ServiceError) as e:
        fn(*args, **kw)
    return e.value.code


def _finish(ctx, job_id):  # type: ignore[no-untyped-def]
    assert runtime.jobs().wait(job_id) == "succeeded"
    return jobs.get_job(ctx, job_id)["result"]


def _waiting_ids(ctx):  # type: ignore[no-untyped-def]
    return [w["photo"]["photo_id"] for w in archive.list_waiting_photos(ctx, SESSION)["items"]]


def test_waiting_imports_and_photos(impl, ctx):
    imports = archive.list_waiting_imports(ctx)["items"]
    assert SESSION in [i["session_id"] for i in imports] and all(i["waiting"] > 0 for i in imports)
    rows = archive.list_waiting_photos(ctx, SESSION)["items"]
    assert rows and all(r["photo"]["stage"] == "queued" for r in rows)
    assert [r["date_folder"] for r in rows] == sorted(r["date_folder"] for r in rows)
    folders = {r["photo"]["photo_id"]: r["date_folder"] for r in rows}
    assert folders[9105].endswith("/00") and folders[9106] == "0000/00/00"
    assert _code(archive.list_waiting_photos, ctx, "no-such-import") is ErrorCode.NOT_FOUND


def test_approve_files_photos_and_reports_per_photo(impl, ctx):
    result = _finish(ctx, archive.approve_waiting_photos(ctx, [9103, 999_999]))
    assert result["changed"] == 1 and [(f["id"], f["code"]) for f in result["failed"]] == [(999_999, "NOT_FOUND")]
    assert 9103 not in _waiting_ids(ctx)
    again = _finish(ctx, archive.approve_waiting_photos(ctx, [9103]))
    assert again["changed"] == 0 and [f["code"] for f in again["failed"]] == ["CONFLICT"]


def test_reject_sends_to_vault_with_red_x(impl, ctx):
    result = _finish(ctx, archive.reject_waiting_photos(ctx, [9104]))
    assert result == {"changed": 1, "failed": []}
    assert 9104 not in _waiting_ids(ctx)
    row = next(r for r in vault.list_deleted_photos(ctx)["items"] if r["photo"]["photo_id"] == 9104)
    assert row["photo"]["red_x"] and row["purged"] is None


def test_approve_and_reject_need_photos(impl, ctx):
    assert _code(archive.approve_waiting_photos, ctx, []) is ErrorCode.INVALID_INPUT
    assert _code(archive.reject_waiting_photos, ctx, []) is ErrorCode.INVALID_INPUT


def test_import_leaves_list_when_all_decided(impl, ctx):
    _finish(ctx, archive.approve_waiting_photos(ctx, _waiting_ids(ctx)))
    assert SESSION not in [i["session_id"] for i in archive.list_waiting_imports(ctx)["items"]]


def test_filename_template_rules(impl, ctx):
    t = archive.get_filename_template(ctx)
    assert t["template"] == "{year}-{month}-{day}-{hour}{minute}{second}" and "year" in t["placeholders"]
    for bad in ("", "{year}-{colour}", "{year", "photo", "{year}/{month}"):
        assert _code(archive.set_filename_template, ctx, bad) is ErrorCode.INVALID_INPUT
    assert archive.set_filename_template(ctx, "{year}{month}{day}_{original_name}")["template"] == \
        "{year}{month}{day}_{original_name}"


def test_template_preview_and_clash_suffix(impl, ctx):
    sample = archive.preview_filename_template(ctx, "{year}-{month}", [1, 2])
    names = [s["new_name"] for s in sample]
    assert names[0] == "2019-06.jpg" and names[1] == "2019-06-1.jpg"
    assert archive.get_filename_template(ctx)["template"] != "{year}-{month}"   # preview saves nothing
    assert _code(archive.preview_filename_template, ctx, "{nope}") is ErrorCode.INVALID_INPUT


def test_rename_archive_files(impl, ctx):
    archive.set_filename_template(ctx, "{year}{month}{day}_{hour}{minute}{second}")
    p = archive.preview_rename_archive_files(ctx)
    assert p["files_to_rename"] > 0 and p["sample"]
    assert all(s["old_name"] != s["new_name"] for s in p["sample"])
    result = _finish(ctx, archive.start_rename_archive_files(ctx))
    assert result["changed"] == p["files_to_rename"] and result["failed"] == []
    assert archive.preview_rename_archive_files(ctx)["files_to_rename"] == 0


# --- CC-004 -----------------------------------------------------------------------------------

def test_set_photo_owner(impl, ctx):
    r = archive.set_photo_owner(ctx, [1, 2, 999_999], 2)
    assert r["changed"] == 2 and [f["id"] for f in r["failed"]] == [999_999]
    assert r["failed"][0]["code"] == "NOT_FOUND"
    assert archive.set_photo_owner(ctx, [1], 2) == {"changed": 0, "failed": []}       # already hers
    assert _code(archive.set_photo_owner, ctx, [1], 999) is ErrorCode.NOT_FOUND
    assert _code(archive.set_photo_owner, ctx, [], 1) is ErrorCode.INVALID_INPUT


def test_add_revision_gives_a_new_file_and_keeps_the_photo(impl, ctx):
    from core.filters import service as filters
    if impl == "real":          # the checked-out copy came back edited (the stand-in needs no file)
        from core.shared import storage
        from tests.photo_factory import make_photo
        make_photo(storage.resolve(runtime.db(), 14, "returned/photo-9.jpg"), seed="edited")
    before = filters.get_photo(ctx, 9)["summary"]
    new_hash = archive.run_add_revision(ctx, 9, 14, "returned/photo-9.jpg", "check_in")
    after = filters.get_photo(ctx, 9)["summary"]
    assert new_hash == after["file_hash"] != before["file_hash"]
    assert after["thumbnail_version"] > before["thumbnail_version"]
    assert _code(archive.run_add_revision, ctx, 9101, 14, "x.jpg", "check_in") is ErrorCode.CONFLICT   # waiting
    assert _code(archive.run_add_revision, ctx, 9, 14, "../x.jpg", "check_in") is ErrorCode.INVALID_INPUT


def test_move_archive_files_keeps_names(impl, ctx):
    r = archive.run_move_archive_files(ctx, [{"photo_id": 1, "folder": "2019/06/00"},
                                             {"photo_id": 999_999, "folder": "2019/06/14"},
                                             {"photo_id": 2, "folder": "../outside"}])
    assert r["changed"] == 1
    assert {f["id"]: f["code"] for f in r["failed"]} == {999_999: "NOT_FOUND", 2: "INVALID_INPUT"}
    assert archive.run_move_archive_files(ctx, [{"photo_id": 1, "folder": "2019/06/00"}])["changed"] == 0
    assert _code(archive.run_move_archive_files, ctx, []) is ErrorCode.INVALID_INPUT


def test_waiting_photos_say_where_they_wait_and_their_album(impl, ctx):    # CC-008
    for r in archive.list_waiting_photos(ctx, SESSION)["items"]:
        assert r["staged_in"] and not r["staged_in"].startswith("/") and SESSION in r["staged_in"]
        assert r["album"] is None or isinstance(r["album"], str)


def test_reread_step_for_a_finished_import(impl, ctx):                  # CC-014
    from core.imports import service as imports
    sid = imports.list_import_sessions(ctx)["items"][0]["session_id"]
    assert archive.run_reread_step(ctx, sid) == {"done": 0, "remaining": 0, "failed": []}   # nothing scored waits


def test_photo_files_say_where_the_original_and_copy_are(impl, ctx):    # CC-056
    from core.shared import fakes
    name = fakes.library().photos[1].file_name
    files = archive.get_photo_files(ctx, 1)
    assert files["photo_id"] == 1 and files["copy_place"] == "archive"
    copy = files["copy"]
    assert copy["exists"] is True and copy["path"].endswith("/" + name) and copy["disk_name"]
    assert copy["root"] and copy["path"].startswith(copy["root"] + "/") and copy["path"].startswith(copy["folder"])
    original = files["original"]
    assert original["path"].endswith(name) and original["exists"] is False and original["root"] is None
    assert original["folder"] and original["path"].startswith(original["folder"])

    vaulted = archive.get_photo_files(ctx, 9001)
    assert vaulted["copy_place"] == "vault" and vaulted["copy"]["exists"] is True
    assert vaulted["copy"]["path"].endswith("IMG_3001.jpg")
    waiting = archive.get_photo_files(ctx, 9101)
    assert waiting["copy_place"] == "waiting" and waiting["copy"]["path"].endswith("IMG_5001.JPG")
    assert _code(archive.get_photo_files, ctx, 9003) is ErrorCode.NOT_FOUND        # erased from the vault
    assert _code(archive.get_photo_files, ctx, 999_999) is ErrorCode.NOT_FOUND
