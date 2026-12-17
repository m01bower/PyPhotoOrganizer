"""Contract tests for L9 Migration. Both the stand-in and the real module must pass.

The real module's run uses a version 1 database built by tests/contracts/sample_v1.py and
migrates into a new, empty version 2 database; the stand-in accepts any existing .db file.
"""
from __future__ import annotations

import pytest

from core.contracts.errors import ErrorCode, ServiceError
from core.db import create_database
from core.jobs import service as jobs
from core.migration import service as migration
from core.shared import runtime
from tests.contracts import sample_v1


def _empty_target(tmp_path):
    """Real runs migrate into a new, empty version 2 database (the sample library already holds photos)."""
    runtime.stop_engine()
    (tmp_path / "target").mkdir()
    runtime.start_engine(create_database(tmp_path / "target" / "v2.db"), standins=set())


@pytest.fixture
def old_db(impl, tmp_path):
    if impl == "real":
        _empty_target(tmp_path)
        return str(sample_v1.build(tmp_path / "old").db)
    p = tmp_path / "PhotoDB.db"
    p.write_bytes(b"SQLite format 3\x00")
    return str(p)


@pytest.fixture
def blocked_db(impl, tmp_path):
    if impl == "real":
        _empty_target(tmp_path)
        return str(sample_v1.build(tmp_path / "old", name="blocked_PhotoDB.db", blocked=True).db)
    p = tmp_path / "blocked_PhotoDB.db"
    p.write_bytes(b"SQLite format 3\x00")
    return str(p)


def test_preview_counts_tables_and_hides_the_path(impl, ctx, old_db, tmp_path):
    c = migration.preview_migration(ctx, old_db)
    assert c["old_database_name"] == "PhotoDB.db" and str(tmp_path) not in str(c)
    assert c["can_start"] and c["blockers"] == []
    tables = {t["table"]: t for t in c["tables"]}
    assert tables["UniquePhotos"]["action"] == "copy_with_photo_ids"
    assert tables["ThumbnailCache"]["action"] == "rebuilt"
    assert tables["FavoritesArchive"]["action"] == "dropped"                            # CC-005 item 5
    assert tables["PendingOperations"]["action"] == "must_be_empty"
    assert c["revision_chains"] <= c["photos"]


def test_preview_lists_blockers(impl, ctx, blocked_db):
    c = migration.preview_migration(ctx, blocked_db)
    assert not c["can_start"]
    assert {b["table"] for b in c["blockers"]} <= {"PendingOperations", "CloudUploadQueue"} and c["blockers"]


def test_bad_places(impl, ctx, tmp_path):
    with pytest.raises(ServiceError) as e:
        migration.preview_migration(ctx, "relative/PhotoDB.db")
    assert e.value.code is ErrorCode.INVALID_INPUT
    with pytest.raises(ServiceError) as e:
        migration.preview_migration(ctx, str(tmp_path / "missing.db"))
    assert e.value.code is ErrorCode.NOT_FOUND
    other = tmp_path / "notes.txt"
    other.write_text("hello")
    with pytest.raises(ServiceError) as e:
        migration.preview_migration(ctx, str(other))
    assert e.value.code is ErrorCode.INVALID_INPUT


def test_blocked_database_cannot_start(impl, ctx, blocked_db):
    with pytest.raises(ServiceError) as e:
        migration.start_migration(ctx, blocked_db)
    assert e.value.code is ErrorCode.PRECONDITION_FAILED
    assert e.value.details["tables"]


def test_no_report_before_a_migration(impl, ctx):
    with pytest.raises(ServiceError) as e:
        migration.get_migration_report(ctx)
    assert e.value.code is ErrorCode.NOT_FOUND
    with pytest.raises(ServiceError) as e:
        migration.get_migration_report(ctx, 12345)
    assert e.value.code is ErrorCode.NOT_FOUND


def test_migration_job_and_report(impl, ctx, old_db, tmp_path):
    job_id = migration.start_migration(ctx, old_db)
    assert isinstance(job_id, int)
    runtime.jobs().wait(job_id)
    assert jobs.get_job(ctx, job_id)["state"] == "succeeded"
    r = migration.get_migration_report(ctx)
    assert r["job_id"] == job_id and r["state"] == "succeeded" and r["ok"]
    assert r["old_database_name"] == "PhotoDB.db" and str(tmp_path) not in str(r)
    t = {x["table"]: x for x in r["tables"]}
    assert t["UniquePhotos"]["old_rows"] == t["UniquePhotos"]["new_rows"] and t["UniquePhotos"]["matches"]
    assert t["ThumbnailCache"]["new_rows"] == 0
    assert r["sample_files"] and all({"photo_id", "root_id", "relative_path", "found"} <= set(s)
                                     for s in r["sample_files"])
    assert migration.get_migration_report(ctx, job_id)["job_id"] == job_id


def test_migration_can_run_again(impl, ctx, old_db):
    first = migration.start_migration(ctx, old_db)
    runtime.jobs().wait(first)
    second = migration.start_migration(ctx, old_db)
    runtime.jobs().wait(second)
    assert migration.get_migration_report(ctx)["job_id"] == second


def test_report_counts_the_archive_files_read(impl, ctx, old_db):         # CC-014
    job_id = migration.start_migration(ctx, old_db)
    runtime.jobs().wait(job_id)
    read = migration.get_migration_report(ctx, job_id)["archive_read"]
    assert read is not None and len(read["levels"]) == 5
    assert set(read) == {"files", "failed", "with_camera", "with_size", "levels", "to_review", "filed_elsewhere",
                         "kept_dates"}
    assert read["failed"] <= read["files"] and read["with_camera"] <= read["files"]
