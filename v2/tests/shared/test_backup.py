"""core.shared.backup (CC-030): Utilities' "Back up the database" runs the whole-library backup (core.backup),
into the chosen backup folder or, before one is chosen, the backup disk located on this computer."""
from __future__ import annotations

import sqlite3

import pytest

from core.backup import _layout
from core.backup._fs import FS
from core.contracts.errors import ErrorCode, ServiceError
from core.shared import backup, runtime
from core.shared.storage import machine_id


@pytest.fixture
def engine(db):
    runtime.start_engine(db, standins=set())
    yield db
    runtime.stop_engine()


def _backup_root(db, folder) -> None:  # type: ignore[no-untyped-def]
    folder.mkdir(parents=True, exist_ok=True)

    def write(c):  # type: ignore[no-untyped-def]
        c.execute("INSERT INTO StorageRoots (id, kind, name, created_timestamp) VALUES (16, 'backup', 'Backup disk', 'x')")
        c.execute("INSERT INTO RootLocations (root_id, machine_id, path) VALUES (16, ?, ?)", (machine_id(), str(folder)))
    db.write(write)


def test_backup_disk_becomes_the_backup_folder(engine, ctx, tmp_path):
    _backup_root(engine, tmp_path / "backup")
    job_id = backup.start_backup(ctx)
    assert runtime.jobs().wait(job_id) == "succeeded"
    result = runtime.jobs().get_job(ctx, job_id)["result"]
    assert result["outcome"] == "checked" and result["snapshot_id"]
    latest = _layout.find_latest(FS(), tmp_path / "backup" / _layout.FOLDER_NAME)
    assert latest is not None and latest.snapshot_id == result["snapshot_id"]
    con = sqlite3.connect(latest.folder / "library.db")
    assert con.execute("SELECT name FROM People WHERE person_id = 1").fetchone() == ("Me",)
    con.close()
    row = engine.query_one("SELECT last_backup_status, last_backup_timestamp FROM DatabaseMetadata")
    assert row[0] == "succeeded" and row[1]


def test_backup_needs_a_folder_or_a_located_backup_disk(engine, ctx):
    with pytest.raises(ServiceError) as e:
        backup.start_backup(ctx)
    assert e.value.code is ErrorCode.PRECONDITION_FAILED and e.value.details["reason"] == "no_backup_root"
    engine.write(lambda c: c.execute("INSERT INTO StorageRoots (kind, name, created_timestamp) "
                                     "VALUES ('backup', 'Elsewhere', 'x')"))
    with pytest.raises(ServiceError) as e:                   # not located on this machine
        backup.start_backup(ctx)
    assert e.value.code is ErrorCode.PRECONDITION_FAILED
