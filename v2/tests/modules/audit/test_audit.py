"""The change audit's real code on the sample library, with a backup root located in the test's folder."""
from __future__ import annotations

import json

import pytest

from core.audit import service as audit
from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError
from core.jobs import service as jobs
from core.shared import audit_route, fakes, runtime, storage

SESSION = "2019-06-20_101500"
BACKUP = 16          # the sample library's backup root (tests/sample_library.py BACKUP_ROOT)


@pytest.fixture
def db(tmp_path, sample_library_template):
    from tests import sample_library
    fakes.reset()
    database = sample_library.install(sample_library_template, tmp_path)
    runtime.start_engine(database, standins=set())
    yield database
    runtime.stop_engine()


@pytest.fixture
def backup(db, tmp_path):
    """The sample library's backup root (Q-45), located on this machine; its folder."""
    row = db.query_one("SELECT id FROM StorageRoots WHERE kind = 'backup' ORDER BY id LIMIT 1")
    assert row is not None and row[0] == BACKUP
    folder = storage.root_location(db, BACKUP)
    folder.mkdir(parents=True, exist_ok=True)
    return folder


@pytest.fixture
def ctx() -> RequestContext:
    return RequestContext.new("test")


def _code(fn, *args, **kw):
    with pytest.raises(ServiceError) as e:
        fn(*args, **kw)
    return e.value.code


def _result(ctx, job_id, state="succeeded"):
    assert runtime.jobs().wait(job_id) == state
    return jobs.get_job(ctx, job_id)["result"]


def _record(db, ctx, *entries):
    db.write(lambda c: audit_route.record_changes(ctx, c, list(entries)))


def test_values_come_back_as_json(db, ctx):
    _record(db, ctx, ("photo", 5, "tags", ["A"], ["A", "B"]))
    c = audit.list_changes(ctx, photo_id=5)["items"][0]
    assert c["old_value"] == ["A"] and c["new_value"] == ["A", "B"] and c["source"] == "test"
    assert audit.list_changes(RequestContext.new("test", user_id=2))["items"] == []
    assert _code(audit.get_change, RequestContext.new("test", user_id=2), c["change_id"]) is ErrorCode.NOT_FOUND


def test_paging_with_equal_times_loses_nothing(db, ctx):
    _record(db, ctx, *[("photo", 7, f"f{i}", None, i) for i in range(5)])       # same second
    seen, cursor = [], None
    while True:
        page = audit.list_changes(ctx, cursor=cursor, page_size=3)
        seen += [c["change_id"] for c in page["items"]]
        if not page["next_cursor"]:
            break
        cursor = page["next_cursor"]
    assert seen == [c["change_id"] for c in audit.list_changes(ctx, page_size=1000)["items"]]
    assert len(seen) == page["total"] == len(set(seen))


def test_dates_are_inclusive_days(db, ctx):
    one_day = audit.list_changes(ctx, date_from="2021-05-10", date_to="2021-05-10")["items"]
    assert len(one_day) == 2 and all(c["when"].startswith("2021-05-10") for c in one_day)
    assert _code(audit.list_changes, ctx, date_to="2021-13-01") is ErrorCode.INVALID_INPUT
    assert _code(audit.list_changes, ctx, page_size=0) is ErrorCode.INVALID_INPUT


def test_import_log_sorts_todays_and_new_rows(db, ctx):
    def add(c):
        for op, status in (("skip_filtered", "skipped"), ("duplicate detected", "duplicate"),
                           ("kept_by_camera", "success"), ("copy", "success"), ("copy", "failed")):
            c.execute("INSERT INTO FileProcessingLog (session_id, source_path, operation, status, process_timestamp, "
                      "filter_reason, filter_details) VALUES (?, ?, ?, ?, ?, 'file_too_small', 'Smaller than 50 KB')",
                      (SESSION, f"C:\\Card\\{op}.jpg", op, status, "2019-06-20T10:25:00Z"))
    db.write(add)
    rows = audit.list_import_log(ctx, SESSION, page_size=1000)["items"]
    assert len(rows) == 5 + 3
    new = [r for r in rows if r["folder"] == "C:/Card"]
    assert [(r["file_name"], r["outcome"]) for r in new] == [
        ("skip_filtered.jpg", "filtered"), ("duplicate detected.jpg", "duplicate"), ("copy.jpg", "error")]
    assert new[0]["reason"] == "Smaller than 50 KB"
    dup = audit.list_import_log(ctx, SESSION, outcome="duplicate")["items"]
    assert [r["duplicate_of_photo_id"] for r in dup][:2] == [1, 2]
    first = audit.list_import_log(ctx, SESSION, page_size=5)
    rest = audit.list_import_log(ctx, SESSION, cursor=first["next_cursor"], page_size=5)
    assert [r["log_id"] for r in first["items"] + rest["items"]] == [r["log_id"] for r in rows]


def test_export_writes_every_entry_to_the_backup_root(db, ctx, backup):
    preview = audit.preview_purge_audit(ctx, "2022-01-01")
    result = _result(ctx, audit.start_export_audit(ctx, "2022-01-01"))
    lines = [json.loads(x) for x in (backup / "audit" / result["file_name"]).read_text("utf-8").splitlines()]
    assert sum(x["kind"] == "change" for x in lines) == preview["changes"] == result["changes"] == 6
    assert sum(x["kind"] == "import_log" for x in lines) == preview["import_log_rows"] == result["import_log_rows"]
    assert not list((backup / "audit").glob("*.part"))


def test_export_needs_a_located_backup_root(db, ctx):
    db.write(lambda c: c.execute("DELETE FROM RootLocations WHERE root_id = ?", (BACKUP,)))   # not located here
    assert _code(audit.start_export_audit, ctx, "2022-01-01") is ErrorCode.PRECONDITION_FAILED


def test_without_a_backup_disk_the_export_goes_to_the_backup_folder(db, ctx, tmp_path):     # CC-077
    import core.backup.service as backup
    db.write(lambda c: c.execute("DELETE FROM RootLocations WHERE root_id = ?", (BACKUP,)))
    with pytest.raises(ServiceError) as e:
        audit.start_export_audit(ctx, "2022-01-01")
    assert "Settings › Backup" in e.value.message and "Archive and disks" not in e.value.message
    folder = tmp_path / "Backup disk"
    folder.mkdir()
    backup.set_backup_folder(ctx, str(folder))
    result = _result(ctx, audit.start_export_audit(ctx, "2022-01-01"))
    assert (folder / "PyPhotoOrganizer Audit exports" / result["file_name"]).read_text("utf-8").count("\n") >= 6


def test_export_fails_when_the_file_cannot_be_written(db, ctx, backup):
    (backup / "audit").write_text("a file where the folder should be")
    result = _result(ctx, audit.start_export_audit(ctx, "2022-01-01"), "failed")
    assert result["error"]["code"] == "EXTERNAL_FAILED"


def test_purge_after_export_keeps_photos_and_newer_entries(db, ctx, backup):
    old_id = audit.list_changes(ctx, date_to="2020-12-31", page_size=1)["items"][0]["change_id"]
    db.write(lambda c: audit_route.record_change(ctx, c, "photo", 2, "rating", 4, 0, undoes_change_id=old_id))
    photos = db.query_one("SELECT COUNT(*) FROM UniquePhotos")[0]
    export = audit.start_export_audit(ctx, "2022-01-01")
    _result(ctx, export)
    assert _code(audit.start_purge_audit, ctx, "2021-01-01", export) is ErrorCode.PRECONDITION_FAILED
    result = _result(ctx, audit.start_purge_audit(ctx, "2022-01-01", export))
    assert result["changes"] == 6 and result["import_log_rows"] >= 5
    assert audit.preview_purge_audit(ctx, "2022-01-01") == {"cutoff": "2022-01-01", "changes": 0,
                                                             "import_log_rows": 0, "oldest": None}
    undo = audit.list_changes(ctx, photo_id=2, field="rating")["items"][0]
    assert undo["undoes_change_id"] is None
    assert db.query_one("SELECT COUNT(*) FROM UniquePhotos")[0] == photos
    assert audit.list_import_log(ctx, SESSION)["items"] == []
    assert audit.get_audit_reminder(ctx)["due"] is False


def test_purge_refuses_an_export_that_is_not_one(db, ctx):
    other = runtime.jobs()
    other.register("test", lambda h: {"cutoff": "2022-01-01"})
    job = other.submit(ctx, "test", {})
    other.wait(job)
    assert _code(audit.start_purge_audit, ctx, "2022-01-01", job) is ErrorCode.PRECONDITION_FAILED
    assert _code(audit.start_purge_audit, ctx, "2022-01-01", "x") is ErrorCode.PRECONDITION_FAILED


def test_reminder_threshold_is_recorded(db, ctx):
    r = audit.set_audit_reminder_years(ctx, 4)
    assert r["years"] == 4 and r["due"]
    assert audit.set_audit_reminder_years(ctx, 4)["years"] == 4
    rows = audit.list_changes(ctx, field="audit_reminder_years")["items"]
    assert [(c["target_type"], c["old_value"], c["new_value"]) for c in rows] == [("setting", 2, 4)]
