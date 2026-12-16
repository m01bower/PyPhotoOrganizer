"""core.shared.backup: the database copied with SQLite's online backup into the backup disk's database/ folder."""
from __future__ import annotations

import sqlite3

import pytest

from core.contracts.errors import ErrorCode, ServiceError
from core.shared import backup, runtime
from core.shared.storage import machine_id


@pytest.fixture
def engine(db):
    runtime.start_engine(db, standins=set())
    yield db
    runtime.stop_engine()


def _backup_root(db, folder) -> None:  # type: ignore[no-untyped-def]
    def write(c):  # type: ignore[no-untyped-def]
        c.execute("INSERT INTO StorageRoots (id, kind, name, created_timestamp) VALUES (16, 'backup', 'Backup disk', 'x')")
        c.execute("INSERT INTO RootLocations (root_id, machine_id, path) VALUES (16, ?, ?)", (machine_id(), str(folder)))
    db.write(write)


def test_backup_copies_the_database(engine, ctx, tmp_path):
    _backup_root(engine, tmp_path / "backup")
    job_id = backup.start_backup(ctx)
    assert runtime.jobs().wait(job_id) == "succeeded"
    result = runtime.jobs().get_job(ctx, job_id)["result"]
    assert result["changed"] == 1 and result["relative_path"].startswith("database/")
    copy = tmp_path / "backup" / result["relative_path"]
    con = sqlite3.connect(copy)
    assert con.execute("SELECT name FROM People WHERE person_id = 1").fetchone() == ("Me",)
    con.close()
    assert not list((tmp_path / "backup" / "database").glob("*.part"))
    row = engine.query_one("SELECT last_backup_status, last_backup_timestamp FROM DatabaseMetadata")
    assert row[0] == "succeeded" and row[1]


def test_backup_needs_a_located_backup_disk(engine, ctx):
    with pytest.raises(ServiceError) as e:
        backup.start_backup(ctx)
    assert e.value.code is ErrorCode.PRECONDITION_FAILED
    engine.write(lambda c: c.execute("INSERT INTO StorageRoots (kind, name, created_timestamp) "
                                     "VALUES ('backup', 'Elsewhere', 'x')"))
    with pytest.raises(ServiceError) as e:                   # not located on this machine
        backup.start_backup(ctx)
    assert e.value.code is ErrorCode.PRECONDITION_FAILED
