"""The delete vault's real code on the sample library: photos 9001-9003 are in the vault (9003 purged),
photos 1-48 are in the archive. Ratings is served from its stand-in."""
from __future__ import annotations

import json
import threading

import pytest

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError
from core.jobs import service as jobs
from core.shared import fakes, runtime, storage
from core.vault import _vault
from core.vault import service as vault


@pytest.fixture
def db(tmp_path, sample_library_template):
    from tests import sample_library
    fakes.reset()
    database = sample_library.install(sample_library_template, tmp_path)
    runtime.start_engine(database, standins={"ratings"})
    yield database
    runtime.stop_engine()


@pytest.fixture
def ctx() -> RequestContext:
    return RequestContext.new("test")


def _path(db, root_id, rel):
    return storage.resolve(db, root_id, rel)


def _row(db, pid):
    return db.query_one("SELECT * FROM DeletedFiles WHERE photo_id = ? ORDER BY id DESC LIMIT 1", (pid,))


def _result(ctx, job_id):
    assert runtime.jobs().wait(job_id) == "succeeded"
    return jobs.get_job(ctx, job_id)["result"]


def test_lists_the_sample_vault_newest_first(db, ctx):
    page = vault.list_deleted_photos(ctx)
    assert [r["photo"]["photo_id"] for r in page["items"]] == [9002, 9001, 9003] and page["total"] == 3
    purged = vault.list_deleted_photos(ctx, purged=True)["items"]
    assert [r["photo"]["photo_id"] for r in purged] == [9003] and purged[0]["purged"]
    row = page["items"][0]
    assert row["reason"] == "rejected" and row["photo"]["stage"] == "in_vault" and row["photo"]["file_name"]
    assert row["photo"]["taken"]["value"].startswith("2024-03-02")
    with pytest.raises(ServiceError) as e:
        vault.list_deleted_photos(ctx, cursor="e30")       # {} is not a vault cursor
    assert e.value.code is ErrorCode.INVALID_INPUT


def test_send_moves_the_file_and_keeps_every_record(db, ctx):
    cur = db.query_one("SELECT * FROM UniquePhotos WHERE photo_id = 1")
    archive_file = _path(db, cur["root_id"], cur["relative_path"])
    r = _vault.send(ctx, [1, 1, 999_999], "deleted")
    assert r["changed"] == 1 and [(f["id"], f["code"]) for f in r["failed"]] == [(999_999, "NOT_FOUND")]
    rec = _row(db, 1)
    assert not archive_file.exists() and _path(db, rec["vault_root_id"], rec["relative_vault_path"]).is_file()
    assert db.query_one("SELECT relative_path FROM UniquePhotos WHERE photo_id = 1")[0] == cur["relative_path"]
    assert rec["deletion_reason"] == "deleted" and rec["file_size"] == cur["file_size"]
    change = db.query_one("SELECT * FROM ChangeLog WHERE target_id = '1' AND field = 'vault'")
    assert json.loads(change["new_value"]) == {"deleted_id": rec["id"]} and change["request_id"] == ctx.request_id
    assert _vault.send(ctx, [1], "deleted") == {"changed": 0, "failed": []}     # already there


def test_send_finds_a_free_name_in_the_vault(db, ctx):
    cur = db.query_one("SELECT * FROM UniquePhotos WHERE photo_id = 2")
    taken = _path(db, 5, cur["relative_path"])
    taken.parent.mkdir(parents=True, exist_ok=True)
    taken.write_bytes(b"someone else")
    assert _vault.send(ctx, [2], "red_x")["changed"] == 1
    assert _row(db, 2)["relative_vault_path"] != cur["relative_path"] and taken.read_bytes() == b"someone else"


def test_restore_moves_back_and_records_the_undo(db, ctx):
    rec = _row(db, 9001)
    r = vault.restore_deleted_photos(ctx, [9001, 9003, 9001])
    assert r["changed"] == 1 and [(f["id"], f["code"]) for f in r["failed"]] == [(9003, "CONFLICT")]
    assert _path(db, rec["archive_root_id"], rec["relative_archive_path"]).is_file()
    assert not _path(db, rec["vault_root_id"], rec["relative_vault_path"]).exists()
    assert _row(db, 9001)["is_restored"] == 1
    change = db.query_one("SELECT * FROM ChangeLog WHERE target_id = '9001' AND field = 'vault'")
    assert change["new_value"] is None and json.loads(change["old_value"]) == {"deleted_id": rec["id"]}
    assert 9001 not in [x["photo"]["photo_id"] for x in vault.list_deleted_photos(ctx)["items"]]
    assert vault.restore_deleted_photos(ctx, [9001])["failed"][0]["code"] == "NOT_FOUND"


def test_send_then_restore_links_the_undo(db, ctx):
    _vault.send(ctx, [3], "deleted")
    sent = db.query_one("SELECT id FROM ChangeLog WHERE target_id = '3' AND field = 'vault'")[0]
    assert vault.restore_deleted_photos(ctx, [3])["changed"] == 1
    assert db.query_one("SELECT undoes_change_id FROM ChangeLog WHERE target_id = '3' AND field = 'vault' "
                        "AND new_value IS NULL")[0] == sent


def test_restore_fails_on_a_missing_file_and_changes_nothing(db, ctx):
    rec = _row(db, 9002)
    _path(db, rec["vault_root_id"], rec["relative_vault_path"]).unlink()
    r = vault.restore_deleted_photos(ctx, [9002])
    assert r["changed"] == 0 and r["failed"][0]["code"] == "EXTERNAL_FAILED"
    assert _row(db, 9002)["is_restored"] == 0


def test_restore_puts_back_the_file_when_the_record_cannot_be_written(db, ctx, monkeypatch):
    rec = _row(db, 9001)
    src = _path(db, rec["vault_root_id"], rec["relative_vault_path"])

    def broken(conn, *a, **k):
        raise RuntimeError("database down")
    monkeypatch.setattr(_vault.audit_route, "record_change", broken)
    with pytest.raises(RuntimeError):
        vault.restore_deleted_photos(ctx, [9001])
    assert src.is_file() and _row(db, 9001)["is_restored"] == 0


def test_purge_erases_only_files(db, ctx):
    files = {pid: _path(db, _row(db, pid)["vault_root_id"], _row(db, pid)["relative_vault_path"])
             for pid in (9001, 9002)}
    preview = vault.preview_purge_vault(ctx)
    assert preview["files"] == 2 and preview["total_bytes"] > 0 and preview["oldest_deleted"]
    result = _result(ctx, vault.start_purge_vault(ctx))
    assert result["changed"] == 2 and result["failed"] == [] and result["bytes_freed"] > 0
    assert not any(p.exists() for p in files.values())
    assert all(_row(db, pid)["purged_timestamp"] for pid in files)
    assert db.query_one("SELECT COUNT(*) FROM UniquePhotos WHERE photo_id IN (9001, 9002)")[0] == 2
    assert vault.preview_purge_vault(ctx)["files"] == 0
    assert db.query_one("SELECT COUNT(*) FROM ChangeLog WHERE field = 'vault_purged'")[0] == 2


def test_purge_selected_reports_unknown_and_skips_purged(db, ctx):
    result = _result(ctx, vault.start_purge_deleted_photos(ctx, [9001, 9003, 999_999]))
    assert result["changed"] == 1 and [f["id"] for f in result["failed"]] == [999_999]
    assert _row(db, 9002)["purged_timestamp"] is None
    with pytest.raises(ServiceError) as e:
        vault.start_purge_deleted_photos(ctx, [])
    assert e.value.code is ErrorCode.INVALID_INPUT


def test_unerasable_file_stays_restorable(db, ctx, monkeypatch):
    from pathlib import Path

    def refuse(self, missing_ok=False):
        raise PermissionError("read-only disk")
    monkeypatch.setattr(Path, "unlink", refuse)
    result = _result(ctx, vault.start_purge_deleted_photos(ctx, [9001]))
    assert result["changed"] == 0 and result["failed"][0]["code"] == "EXTERNAL_FAILED"
    assert _row(db, 9001)["purged_timestamp"] is None
    assert db.query_one("SELECT COUNT(*) FROM ChangeLog WHERE field = 'vault_purged'")[0] == 0


def test_only_one_purge_at_a_time(db, ctx):
    gate = threading.Event()
    from core.vault import _purge
    real = _purge._erase

    def slow(c, pid):
        gate.wait(5)
        return real(c, pid)
    _purge._erase = slow
    try:
        first = vault.start_purge_vault(ctx)
        with pytest.raises(ServiceError) as e:
            vault.start_purge_deleted_photos(ctx, [9001])
        assert e.value.code is ErrorCode.CONFLICT
    finally:
        gate.set()
        _purge._erase = real
    assert runtime.jobs().wait(first) == "succeeded"
