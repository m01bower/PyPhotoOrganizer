"""The backup's job handlers, and the watcher that backs up whenever the folder can be reached (D-45).

What: register() gives the runner backup_database (a backup run; resumable: a run continues from
the journal), backup_check (the whole-backup check; resumable from its cursor) and backup_restore.
start_watcher() starts one thread per engine that, every WATCH_SECONDS, starts a backup when it is
on (automatic), the folder can be reached, nothing of the backup is running (and, for the first backup,
the first import has finished: CC-077), and the last attempt
is older than every_hours (or than RETRY_MINUTES after a run that did not finish); then the
whole-backup check when it is due. It stops with the engine.
Why: the laptop is often away; the backup catches up whenever it is home (or on the VPN).
"""
from __future__ import annotations

import os
import sys
import threading
from datetime import datetime, timezone

from core.contracts.context import RequestContext
from core.shared import runtime
from core.shared.jobs import JobRunner

WATCH_SECONDS = 120.0
RETRY_MINUTES = 15


def register(runner: JobRunner) -> None:
    from core.backup import _api
    runner.register(_api.JOB_BACKUP, _api.job_backup, resumable=True)
    runner.register(_api.JOB_CHECK, _api.job_check, resumable=True)
    runner.register(_api.JOB_RESTORE, _api.job_restore)


def _age_minutes(iso: str | None) -> float | None:
    if not iso:
        return None
    try:
        t = datetime.strptime(iso[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
    except ValueError:
        return None
    return (datetime.now(timezone.utc) - t).total_seconds() / 60


def first_import_done() -> bool:
    """Something is in the archive and no import is running: until then a first backup would copy an empty
    or half-made library (CC-077: the first backup starts after the first import, never during Setup)."""
    db = runtime.db()
    if db.query_one("SELECT 1 FROM Jobs WHERE type IN ('import', 'auto_import') "
                    "AND state IN ('queued', 'running', 'paused', 'cancelling', 'interrupted') LIMIT 1"):
        return False
    return db.query_one("SELECT 1 FROM UniquePhotos LIMIT 1") is not None


def due() -> str | None:
    """"backup" or "check" when one should start now, else None."""
    from core.backup import _api
    j = _api.journal()
    st = j.settings()
    if not st.get("automatic") or not st.get("folder") or not os.path.isdir(str(st["folder"])):
        return None
    if _api._running()[0] is not None or j.get("refusal"):
        return None
    last = j.last_run("backup")
    if last is None and not first_import_done():
        return None                               # the first backup starts after the first import (CC-077)
    age = _age_minutes(last["finished"]) if last else None
    if last is None or age is None:
        return "backup"
    finished_ok = last["outcome"] in ("checked", "nothing_new")
    if age >= 60 * int(st["every_hours"]) or (not finished_ok and age >= RETRY_MINUTES):
        return "backup"
    status = _api.get_status(RequestContext.new("job"))
    if status["full_check_due"] and finished_ok:
        check = j.last_run("check")
        check_age = _age_minutes(check["finished"]) if check else None
        if check is None or check_age is None or check_age >= RETRY_MINUTES:
            return "check"
    return None


def tick() -> int | None:
    """Start what is due; returns the job ID started."""
    from core.backup import _api
    what = due()
    if what is None:
        return None
    ctx = RequestContext.new("job")
    return _api.start_backup(ctx) if what == "backup" else _api.start_check(ctx)


def start_watcher() -> threading.Thread:
    engine = runtime.engine()

    def loop() -> None:
        stop = threading.Event()
        while not stop.wait(WATCH_SECONDS):
            try:
                if runtime.engine() is not engine:
                    return
            except RuntimeError:
                return
            try:
                tick()
            except Exception as exc:                  # noqa: BLE001 - the watcher must keep watching
                print(f"backup watcher: {exc}", file=sys.stderr, flush=True)

    t = threading.Thread(target=loop, name="backup-watcher", daemon=True)
    t.start()
    return t
