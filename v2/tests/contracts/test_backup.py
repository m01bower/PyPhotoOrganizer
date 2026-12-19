"""Contract tests for the backup (CC-030). Both the stand-in and the real module must pass."""
from __future__ import annotations

import pytest

from core.backup import service as backup
from core.contracts.errors import ErrorCode, ServiceError
from core.jobs import service as jobs
from core.shared import runtime


def _done(ctx, job_id):  # type: ignore[no-untyped-def]
    assert runtime.jobs().wait(job_id, timeout=60) == "succeeded", jobs.get_job(ctx, job_id)
    return jobs.get_job(ctx, job_id)["result"]


def _code(fn, *args):  # type: ignore[no-untyped-def]
    with pytest.raises(ServiceError) as e:
        fn(*args)
    return e.value.code


def test_not_set_up_until_a_folder_is_chosen(impl, ctx, tmp_path):
    status = backup.get_backup_status(ctx)
    assert status["state"] == "not_set_up" and status["folder"] is None and status["problems"] == []
    settings = backup.get_backup_settings(ctx)
    assert settings["folder"] is None and settings["automatic"] is True and settings["remind_after_days"] == 3
    assert (settings["keep_all_days"], settings["keep_daily_days"], settings["keep_monthly_months"]) == (7, 30, 12)
    assert _code(backup.start_backup_now, ctx) is ErrorCode.PRECONDITION_FAILED
    assert _code(backup.preview_backup, ctx) is ErrorCode.PRECONDITION_FAILED
    assert _code(backup.set_backup_folder, ctx, "relative/place") is ErrorCode.INVALID_INPUT
    assert _code(backup.set_backup_folder, ctx, str(tmp_path / "not-there")) is ErrorCode.EXTERNAL_FAILED


def test_settings_are_checked(impl, ctx):
    out = backup.set_backup_settings(ctx, {"every_hours": 6, "speed": "full", "automatic": False})
    assert (out["every_hours"], out["speed"], out["automatic"]) == (6, "full", False)
    for bad in ({"every_hours": 0}, {"speed": "fast"}, {"automatic": "yes"}, {"folder": "/x"}, {"nonsense": 1},
                {"keep_all_days": True}):
        assert _code(backup.set_backup_settings, ctx, bad) is ErrorCode.INVALID_INPUT
    assert backup.get_backup_settings(ctx)["every_hours"] == 6


def test_back_up_list_and_restore(impl, ctx, tmp_path):
    server = tmp_path / "server"
    server.mkdir()
    status = backup.set_backup_folder(ctx, str(server))
    assert status["state"] == "never_run" and status["folder"] == str(server)
    assert backup.set_backup_folder(ctx, str(server))["folder"] == str(server)          # again: no change
    estimate = backup.preview_backup(ctx)
    assert estimate["files_to_copy"] > 0 and estimate["bytes_to_copy"] > 0 and estimate["fits"]
    result = _done(ctx, backup.start_backup_now(ctx))
    assert result["outcome"] == "checked" and result["snapshot_id"]
    status = backup.get_backup_status(ctx)
    assert status["state"] == "ok" and status["first_backup_done"] and status["last_good_snapshot"] == result["snapshot_id"]
    assert "everything checked" in status["words"]
    snaps = backup.list_backup_snapshots(ctx)["items"]
    latest = [s for s in snaps if s["latest"]]
    assert latest and latest[0]["snapshot_id"] == result["snapshot_id"] and latest[0]["checked"]
    assert backup.preview_backup(ctx)["files_to_copy"] == 0
    # A restore goes into an empty folder only, and proves itself.
    busy = tmp_path / "busy"
    busy.mkdir()
    (busy / "x.txt").write_text("x")
    assert _code(backup.start_restore, ctx, result["snapshot_id"], str(busy)) is ErrorCode.INVALID_INPUT
    assert _code(backup.start_restore, ctx, "20000101T000000Z-g1-00000000", str(tmp_path / "r0")) is ErrorCode.NOT_FOUND
    out = _done(ctx, backup.start_restore(ctx, result["snapshot_id"], str(tmp_path / "restored")))
    assert out["integrity"] and out["counts_match"] and out["hashes_match"] and out["files_failed"] == 0
    assert out["files_restored"] > 0 and out["photos"] > 0
    assert _done(ctx, backup.start_backup_check(ctx))["outcome"] == "checked"
    assert backup.get_backup_status(ctx)["last_full_check"]


def test_restore_file_and_new_line_refuse_when_nothing_is_wrong(impl, ctx, tmp_path):
    server = tmp_path / "server"
    server.mkdir()
    backup.set_backup_folder(ctx, str(server))
    _done(ctx, backup.start_backup_now(ctx))
    assert _code(backup.create_backup_line, ctx) is ErrorCode.CONFLICT
    assert _code(backup.restore_file_from_backup, ctx, 1, "../x.jpg") is ErrorCode.INVALID_INPUT
    if impl == "real":
        row = runtime.db().query_one("SELECT root_id, relative_path FROM UniquePhotos u JOIN StorageRoots r ON "
                                     "r.id = u.root_id WHERE r.kind = 'archive' AND u.relative_path IS NOT NULL "
                                     "AND NOT EXISTS (SELECT 1 FROM DeletedFiles d WHERE d.file_hash = u.file_hash) "
                                     "LIMIT 1")
        root_id, rel = row[0], row[1]
    else:
        root_id, rel = 1, "2024/IMG_0001.jpg"
    assert _code(backup.restore_file_from_backup, ctx, root_id, rel) is ErrorCode.CONFLICT     # it is intact


def test_one_job_at_a_time(impl, ctx, tmp_path):
    server = tmp_path / "server"
    server.mkdir()
    backup.set_backup_folder(ctx, str(server))
    first = backup.start_backup_now(ctx)
    try:
        backup.start_backup_check(ctx)
        second_refused = False
    except ServiceError as e:
        second_refused = e.code is ErrorCode.CONFLICT
    runtime.jobs().wait(first, timeout=60)
    assert second_refused or jobs.get_job(ctx, first)["state"] == "succeeded"


def test_where_should_your_backup_go(impl, ctx, tmp_path):                     # CC-077
    s = backup.get_backup_suggestion(ctx)
    assert set(s) == {"folder", "name", "disk", "other_disk", "free_bytes", "words", "why"} and s["why"]
    assert backup.check_backup_place(ctx, "relative/folder")["problem"]
    hidden = backup.check_backup_place(ctx, str(tmp_path / "$Windows.~WS"))                 # CC-078
    assert hidden["problem"] and "$Windows.~WS" in hidden["problem"]
    assert set(hidden) == {"folder", "exists", "same_disk", "warning", "problem", "free_bytes", "backup_here",
                           "whole_disk"}
    first = backup.get_backup_status(ctx)
    if first["state"] == "not_set_up":
        assert not first["folder_asked"] and not first["remind"]
        later = backup.set_backup_later(ctx)
        assert later["folder_asked"] and later["remind"] and later["state"] == "not_set_up"
    place = tmp_path / "PyPhotoOrganizer-Backup"
    with pytest.raises(ServiceError) as e:
        backup.set_backup_place(ctx, str(place), same_disk_ok="yes")  # type: ignore[arg-type]
    assert e.value.code is ErrorCode.INVALID_INPUT
    status = backup.set_backup_place(ctx, str(place), same_disk_ok=True)
    assert status["folder"] == str(place) and status["folder_asked"] and not status["remind"]
    with pytest.raises(ServiceError) as e:
        backup.set_backup_place(ctx, str(place), True, "yes")  # type: ignore[arg-type]
    assert e.value.code is ErrorCode.INVALID_INPUT
