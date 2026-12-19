"""A real import of made-up files with every module real (no stand-ins): for tests that must see
what an import leaves behind, such as rows recorded against the staged file rather than the photo."""
from __future__ import annotations

from pathlib import Path

from core.contracts.context import RequestContext
from core.db import create_database
from core.db.connection import Database, utc_now
from core.shared import fakes, runtime, storage


def start(tmp_path: Path) -> Database:
    """A fresh database with an archive disk, the engine started on it with every module real."""
    fakes.reset()
    tmp_path.mkdir(parents=True, exist_ok=True)
    db = create_database(tmp_path / "real.db")
    runtime.start_engine(db, standins=set())
    folder = tmp_path / "archive"
    folder.mkdir(parents=True, exist_ok=True)

    def write(conn):  # type: ignore[no-untyped-def]
        rid = conn.execute("INSERT INTO StorageRoots (kind, name, position, fill_limit_pct, created_timestamp) "
                           "VALUES ('archive', 'Archive', 1, 100, ?)", (utc_now(),)).lastrowid
        conn.execute("INSERT INTO RootLocations (root_id, machine_id, path) VALUES (?, ?, ?)",
                     (rid, storage.machine_id(), str(folder)))
    db.write(write)
    return db


def run(ctx: RequestContext, source: Path) -> dict[str, int]:
    """Import a folder as a card and wait for it; returns each original file name's photo ID."""
    from core.imports import service as imports
    rid = imports.add_import_source(ctx, str(source), name="Card", kind="card")["root_id"]
    job = imports.start_import(ctx, {"sources": [{"root_id": rid}]})
    state = runtime.jobs().wait(job, timeout=120)
    assert state == "succeeded", runtime.db().query_one("SELECT state, message, result FROM Jobs WHERE id = ?", (job,))
    wait_for_background_jobs(job)
    return {r[0]: r[1] for r in runtime.db().query(
        "SELECT original_filename, photo_id FROM ImportStaging WHERE photo_id IS NOT NULL AND is_kept = 1")}


def wait_for_background_jobs(after: int = 0, timeout: float = 120) -> None:
    """Wait for the jobs an import started on its way (the file write job, placing photos...): they change
    archive files (ExifTool writes through a temporary file beside the photo), so a test looks once they end.
    A job may start another as it ends (placing photos queues a write; a write started while another ran
    waits for it): the list is read again until no job is left running."""
    import time
    end = time.monotonic() + timeout
    while True:
        active = runtime.db().query("SELECT id FROM Jobs WHERE id > ? AND state IN ('queued', 'running', "
                                    "'cancelling') ORDER BY id", (after,))
        if not active:
            return
        for (job_id,) in active:
            state = runtime.jobs().wait(job_id, timeout=max(0.1, end - time.monotonic()))
            assert state not in ("queued", "running", "cancelling"), f"job {job_id} still {state}"
