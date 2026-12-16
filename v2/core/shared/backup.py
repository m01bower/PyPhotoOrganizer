"""Back up the database (the Utilities window's "Back up the database", CC-004 item 25).

What: start_backup() submits a backup_database job that copies the open database with
SQLite's online backup API into the backup disk's `database/` folder, as
`<database name>-<UTC time>.db`, and records when it ran in DatabaseMetadata
(last_backup_timestamp, last_backup_status).
Why: the database is the archive's only record of dates, places, albums and decisions; it is
copied safely while the app keeps running and writing (the backup API copies a consistent
snapshot, WAL included).
Outcome: utilities (L2) hands Run now and schedules over to start_backup. A run that is
interrupted is not resumed: the next run makes a whole new copy.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError
from core.contracts.shapes import JobId
from core.db.connection import utc_now
from core.shared import runtime, storage
from core.shared.jobs import JobHandle, JobRunner

JOB_TYPE = "backup_database"
FOLDER = "database"
PAGES_PER_STEP = 1024


def register(runner: JobRunner) -> None:
    """Called at engine start (core.shared.runtime.start_engine)."""
    runner.register(JOB_TYPE, _run)


def _backup_root() -> int:
    row = runtime.db().query_one("SELECT id FROM StorageRoots WHERE kind = 'backup' AND status = 'active' "
                                 "ORDER BY position IS NULL, position, id LIMIT 1")
    if row is None:
        raise ServiceError(ErrorCode.PRECONDITION_FAILED, "there is no backup disk; add one under Archive and disks",
                           {"reason": "no_backup_root"})
    return int(row[0])


def start_backup(ctx: RequestContext) -> JobId:
    """Copy the database to the backup disk, in the background.

    Outcome: a backup_database job; its result is {changed: 1, failed: [], relative_path, bytes},
    relative_path being below the backup root ("database/library-20261216T120000Z.db").
    Errors: PRECONDITION_FAILED (no active backup disk, or this machine does not know where it is),
    CONFLICT (a backup is already running).
    """
    root_id = _backup_root()
    storage.root_location(runtime.db(), root_id)
    if runtime.db().query_one("SELECT 1 FROM Jobs WHERE type = ? AND state IN ('queued', 'running', 'cancelling')",
                              (JOB_TYPE,)):
        raise ServiceError(ErrorCode.CONFLICT, "a backup is already running")
    return runtime.jobs().submit(ctx, JOB_TYPE, {"root_id": root_id})


def _run(handle: JobHandle) -> dict[str, Any]:
    db = runtime.db()
    folder = storage.root_location(db, handle.params["root_id"]) / FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    stamp = utc_now()
    name = f"{Path(db.path).stem}-{stamp.replace('-', '').replace(':', '')}.db"
    part = folder / (name + ".part")

    def progress(status: int, remaining: int, total: int) -> None:
        handle.progress(total - remaining, total)

    try:
        source = sqlite3.connect(db.path)
        target = sqlite3.connect(part)
        try:
            source.backup(target, pages=PAGES_PER_STEP, progress=progress)
        finally:
            target.close()
            source.close()
        part.replace(folder / name)
    except (OSError, sqlite3.Error) as exc:
        part.unlink(missing_ok=True)
        db.write(lambda c: c.execute("UPDATE DatabaseMetadata SET last_backup_timestamp = ?, last_backup_status = ? "
                                     "WHERE id = 1", (stamp, "failed")))
        raise ServiceError(ErrorCode.EXTERNAL_FAILED, f"the backup could not be written: {exc}") from exc
    db.write(lambda c: c.execute("UPDATE DatabaseMetadata SET last_backup_timestamp = ?, last_backup_status = ? "
                                 "WHERE id = 1", (stamp, "succeeded")))
    return {"changed": 1, "failed": [], "relative_path": f"{FOLDER}/{name}", "bytes": (folder / name).stat().st_size}
