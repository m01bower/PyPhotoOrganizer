"""The scheduler service: runs due schedules, one job at a time (Spec 3, Scheduled jobs).

What: Scheduler.tick() starts the earliest due schedule through the same hand-over as Run now,
but only while no other job is queued, running or stopping, so two jobs never touch the same
file at once. A schedule missed while the computer was off runs once at the next tick. Every
tick writes a heartbeat file next to the database (<database>.scheduler.json), which
get_scheduler_status reads; a lock file (<database>.scheduler.lock) keeps it to one scheduler
per database.
Why: big jobs belong at quiet times, and the app must know whether the service is running.
Outcome: two ways to run it, the same code either way:
- inside an engine process: `handle = start_in_engine()`, later `handle.stop()`;
- as its own process, started by the system (v2/service/pyphoto-scheduler.service):
  `python -m core.utilities.scheduler --db <database>` (`--once` runs one tick, waits for the
  job it started, and exits). Stopping it waits for the running job; if the system kills it
  first, the job is left interrupted and the next engine start resumes it when it can resume.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import signal
import sys
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError
from core.shared import features, runtime
from core.utilities import _schedules, _utilities
from core.utilities._catalogue import BY_KEY, CATALOGUE

log = logging.getLogger("pyphoto.scheduler")

INTERVAL_SECONDS = 30.0
ACTIVE = ("queued", "running", "cancelling")
RETRY_LATER = (ErrorCode.CONFLICT, ErrorCode.BUSY)    # the owner is busy: try again next tick


def heartbeat_path(db_path: Path) -> Path:
    return db_path.with_name(db_path.name + ".scheduler.json")


def lock_path(db_path: Path) -> Path:
    return db_path.with_name(db_path.name + ".scheduler.lock")


def read_heartbeat(db_path: Path) -> dict[str, Any]:
    try:
        value = json.loads(heartbeat_path(db_path).read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


class Scheduler:
    """One scheduler for the engine's database. Call tick() on a timer, or run() until stopped."""

    def __init__(self, interval: float = INTERVAL_SECONDS):
        self.db_path = Path(runtime.db().path)
        self.interval = interval
        self.stopping = threading.Event()
        self._lock_file: Any = None

    # -- one scheduler per database --------------------------------------------------------
    def acquire(self) -> bool:
        """Take the database's scheduler lock; False when another scheduler holds it."""
        handle = open(lock_path(self.db_path), "a+")
        try:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except ImportError:
            pass                                            # no flock (Windows): one scheduler by convention
        except OSError:
            handle.close()
            return False
        self._lock_file = handle
        return True

    def release(self) -> None:
        if self._lock_file is not None:
            self._lock_file.close()                         # closing drops the lock
            self._lock_file = None

    # -- the work ----------------------------------------------------------------------------
    def tick(self, now: datetime | None = None) -> int | None:
        """Start at most one due schedule. Returns the job started, or None."""
        now = now or datetime.now(timezone.utc)
        db = runtime.db()
        busy = db.query_one(f"SELECT id FROM Jobs WHERE state IN ({','.join('?' * len(ACTIVE))}) ORDER BY id LIMIT 1",
                            ACTIVE)
        self._beat(now, busy[0] if busy else None)
        if busy:
            return None
        on = features.enabled_features(db)
        due = db.query("SELECT * FROM Schedules WHERE enabled = 1 AND next_run IS NOT NULL AND next_run <= ? "
                       "ORDER BY next_run, id", (_schedules.utc_text(now),))
        for row in due:
            spec = _schedules._row_spec(row)
            u = BY_KEY.get(row["utility"])
            if u is None or not _utilities.feature_on(u, on):
                self._record(row["id"], spec, now, None)    # kept, not run, until the feature is back
                continue
            try:
                job_id = _utilities.start(RequestContext.new("job"), u, spec["options"])
            except ServiceError as exc:
                if exc.code in RETRY_LATER:
                    return None
                log.warning("schedule %s (%s) could not start: %s", row["id"], u.name, exc.message)
                self._record(row["id"], spec, now, None, ran=True)
                continue
            except runtime.NotBuilt as exc:
                log.warning("schedule %s (%s) could not start: %s", row["id"], u.name, exc)
                self._record(row["id"], spec, now, None, ran=True)
                continue
            self._record(row["id"], spec, now, job_id, ran=True)
            self._beat(now, job_id)
            return job_id
        return None

    def run(self) -> None:
        """Tick every interval until stop() is called."""
        while not self.stopping.is_set():
            try:
                self.tick()
            except Exception:                               # a bad tick never ends the service
                log.exception("scheduler tick failed")
            self.stopping.wait(self.interval)

    def stop(self) -> None:
        self.stopping.set()

    # -- bookkeeping -------------------------------------------------------------------------
    def _record(self, schedule_id: int, spec: dict[str, Any], now: datetime, job_id: int | None,
                ran: bool = False) -> None:
        nxt = _schedules.next_run(spec, after=now)

        def write(conn: Any) -> None:
            if ran:
                conn.execute("UPDATE Schedules SET next_run = ?, last_run = ?, "
                             "last_job_id = COALESCE(?, last_job_id) WHERE id = ?",
                             (nxt, _schedules.utc_text(now), job_id, schedule_id))
            else:
                conn.execute("UPDATE Schedules SET next_run = ? WHERE id = ?", (nxt, schedule_id))
        runtime.db().write(write)

    def _beat(self, now: datetime, running_job_id: int | None) -> None:
        path = heartbeat_path(self.db_path)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps({"pid": os.getpid(), "last_seen": _schedules.utc_text(now),
                                   "interval": self.interval, "running_job_id": running_job_id}), encoding="utf-8")
        os.replace(tmp, path)


def status(ctx: RequestContext) -> dict[str, Any]:
    """get_scheduler_status: the heartbeat, and the work waiting by utility."""
    db = runtime.db()
    beat = read_heartbeat(Path(db.path))
    running = False
    if isinstance(beat.get("last_seen"), str):
        try:
            age = (datetime.now(timezone.utc) - _schedules.parse_utc(beat["last_seen"])).total_seconds()
            running = age <= max(3 * float(beat.get("interval") or INTERVAL_SECONDS), 120.0)
        except ValueError:
            running = False
    job_id = beat.get("running_job_id") if running else None
    if job_id is not None:
        row = db.query_one("SELECT state FROM Jobs WHERE id = ?", (job_id,))
        job_id = job_id if row and row[0] in ACTIVE else None
    on = features.enabled_features(db)
    waiting = [{"utility": u.key, "count": u.waiting(ctx)} for u in CATALOGUE
               if u.waiting is not None and _utilities.feature_on(u, on)]
    return {"running": running, "last_seen": beat.get("last_seen") if isinstance(beat.get("last_seen"), str) else None,
            "running_job_id": job_id, "waiting": waiting}


class _InEngine:
    def __init__(self, scheduler: Scheduler, thread: threading.Thread):
        self.scheduler, self.thread = scheduler, thread

    def stop(self) -> None:
        self.scheduler.stop()
        self.thread.join(timeout=10)
        self.scheduler.release()


def start_in_engine(interval: float = INTERVAL_SECONDS) -> _InEngine | None:
    """Run the scheduler on a thread of this engine process. None when another scheduler
    (for example the system service) already serves this database."""
    scheduler = Scheduler(interval)
    if not scheduler.acquire():
        return None
    thread = threading.Thread(target=scheduler.run, name="scheduler", daemon=True)
    thread.start()
    return _InEngine(scheduler, thread)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m core.utilities.scheduler",
                                description="Run PyPhotoOrganizer's scheduled utilities.")
    p.add_argument("--db", required=True, type=Path, help="the version 2 database file")
    p.add_argument("--interval", type=float, default=INTERVAL_SECONDS, help="seconds between checks")
    p.add_argument("--once", action="store_true", help="check once, wait for the job it started, and exit")
    args = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        runtime.open_engine(args.db, job_workers=1, resume=True)
    except ServiceError as exc:
        print(f"cannot open {args.db}: {exc.message}", file=sys.stderr)
        return 1
    scheduler = Scheduler(args.interval)
    try:
        if not scheduler.acquire():
            print("another scheduler already serves this database", file=sys.stderr)
            return 0
        if args.once:
            job_id = scheduler.tick()
            if job_id is not None:
                runtime.jobs().wait(job_id, timeout=float("inf"))
            return 0
        signal.signal(signal.SIGTERM, lambda *_: scheduler.stop())
        signal.signal(signal.SIGINT, lambda *_: scheduler.stop())
        log.info("scheduler started for %s", args.db)
        scheduler.run()
        return 0
    finally:
        scheduler.release()
        runtime.stop_engine()


if __name__ == "__main__":
    sys.exit(main())
