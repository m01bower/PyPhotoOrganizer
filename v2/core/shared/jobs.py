"""The job runner (Spec 5, Changes: "Long work is a job"; Spec 3, Jobs).

What: start_ functions call submit(), which records a Jobs row and returns its
ID at once; the work runs on a background thread through the handler
registered for the job type.
Why: long work never runs inside a web request, progress can be shown on any
device, and a job stopped by a restart resumes from its checkpoint.
Outcome: every module runs long work the same way, and get_job / list_jobs /
cancel_job / pause_job / resume_job work for all of them.

States: queued -> running -> succeeded | failed | cancelled.
running -> paused -> queued (resume_job); running -> cancelling -> cancelled.
On engine start, a job left 'running' or 'cancelling' by a runner that has gone
becomes 'interrupted', and resume_interrupted() queues the resumable ones again.

The final state is written with retries and growing waits (FINISH_WAITS), so a job never
stays 'running' because the database was busy at its last write. If every try fails, the
runner keeps the final state and tries again before its next job and at shutdown; should the
process end first, the next start marks the job interrupted, as for any runner that has gone.

Two engines on one database (CC-004 item 27): each runner has an ID, machine_id
+ process ID + process start (+ a number for each runner made in the process),
and a job records the runner that runs it (Jobs.runner_id). mark_interrupted
leaves alone the jobs of a runner that is still running, and a queued job is
claimed by one runner only.

A handler receives a JobHandle. It reads params and checkpoint, calls
progress() as it goes, save_checkpoint() after each batch (about 100 photos),
and should_stop() between batches; when should_stop() is True it saves its
checkpoint and returns. Its return value (a dict, for batch work a
BatchResult plus totals) becomes the job's result. A ServiceError or any other
exception fails the job and is recorded in its errors.
"""
from __future__ import annotations

import itertools
import json
import os
import logging
import subprocess
import sys
import threading
import time
import traceback
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, not_found
from core.contracts.paging import check_page_size, decode_cursor, encode_cursor
from core.contracts.shapes import Failure, JobStatus, Page
from core.db.connection import Database, utc_now
from core.shared import storage

JOB_TYPES: frozenset[str] = frozenset({
    "import", "approve_staged", "reject_staged", "write_to_files", "rename_archive_files",
    "apply_rotations", "rescore", "time_shift", "find_similar", "find_edited_versions", "settle_duplicates", "refresh_album",
    "rebuild_album", "export_album", "export_photos", "check_in", "delete_marked", "purge_vault",
    "purge_audit", "export_audit", "metadata_upgrade", "move_into_standard_layout", "underwater_fix",
    "underwater_model_download", "map_download", "world_map_download", "place_photos", "suggest_albums", "migration",
    "auto_import", "rebuild_thumbnails", "check_archive", "backup_database", "backup_check", "backup_restore",
    "prepare_library", "voice_model_download",
    "test",
})
"""Every job type. Adding one is a contract change (CONTRACT_CHANGES.md)."""

ACTIVE_STATES = ("queued", "running", "paused", "cancelling")
RESUMABLE_TYPES: set[str] = set()
FINISH_WAITS: tuple[float, ...] = (0.5, 1, 2, 4, 8, 15, 30)
"""Seconds between tries of a job's final write (about a minute in all, on top of the busy wait)."""

_log = logging.getLogger(__name__)


def process_start(pid: int) -> str | None:
    """When process pid started, as the system reports it; None when no such process runs."""
    if sys.platform.startswith("linux"):
        try:
            stat = open(f"/proc/{pid}/stat", encoding="utf-8").read()
        except OSError:
            return None
        return stat.rsplit(")", 1)[1].split()[19]           # field 22, starttime in clock ticks
    if os.name == "nt":                                     # pragma: no cover - not tested on Linux
        return _windows_process_start(pid)
    try:                                                    # pragma: no cover - macOS and BSD
        out = subprocess.run(["ps", "-o", "lstart=", "-p", str(pid)], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() or None


def _windows_process_start(pid: int) -> str | None:  # pragma: no cover - Windows only
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.windll.kernel32  # type: ignore[attr-defined]
    handle = kernel.OpenProcess(0x1000, False, pid)         # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return None
    try:
        code = wintypes.DWORD()
        if kernel.GetExitCodeProcess(handle, ctypes.byref(code)) and code.value != 259:   # not STILL_ACTIVE
            return None
        times = [wintypes.FILETIME() for _ in range(4)]
        if not kernel.GetProcessTimes(handle, *(ctypes.byref(t) for t in times)):
            return None
        return str((times[0].dwHighDateTime << 32) | times[0].dwLowDateTime)
    finally:
        kernel.CloseHandle(handle)


_MY_START = process_start(os.getpid()) or utc_now()
_numbers = itertools.count(1)
_live_runners: set[str] = set()
"""This process's runners that have not been shut down."""


def new_runner_id() -> str:
    """A new runner ID of this process, running until retire_runner_id(); the scheduler takes one too."""
    runner_id = f"{storage.machine_id()}/{os.getpid()}/{_MY_START}#{next(_numbers)}"
    _live_runners.add(runner_id)
    return runner_id


def retire_runner_id(runner_id: str) -> None:
    _live_runners.discard(runner_id)


def runner_gone(runner_id: str | None) -> bool:
    """True when the runner that wrote runner_id no longer runs.

    The database is always on this machine (CC-004 item 21), so a runner of another
    machine is gone too, as is a job with no runner recorded.
    """
    try:
        machine, pid, rest = (runner_id or "").split("/", 2)
        start = rest.rsplit("#", 1)[0]
        pid_number = int(pid)
    except ValueError:
        return True
    if machine != storage.machine_id():
        return True
    if pid_number == os.getpid() and start == _MY_START:
        return runner_id not in _live_runners
    return process_start(pid_number) != start


class JobStopped(Exception):
    """Raised by JobHandle.stop_if_asked() so a handler can leave its loop."""


@dataclass
class JobHandle:
    job_id: int
    ctx: RequestContext
    params: dict[str, Any]
    checkpoint: dict[str, Any] | None
    _runner: "JobRunner"

    def progress(self, done: int, total: int | None = None, message: str | None = None) -> None:
        self._runner._update(self.job_id, progress_done=done, progress_total=total, message=message)

    def save_checkpoint(self, checkpoint: dict[str, Any]) -> None:
        self.checkpoint = checkpoint
        self._runner._update(self.job_id, checkpoint=json.dumps(checkpoint))

    def should_stop(self) -> bool:
        state = self._runner._state(self.job_id)
        return state in ("cancelling", "paused")

    def interrupt(self) -> None:
        """The engine is stopping: leave this job interrupted, to go on from its checkpoint at the next start."""
        self._runner._update(self.job_id, state="interrupted")
        raise JobStopped()

    def stop_if_asked(self) -> None:
        if self.should_stop():
            raise JobStopped()


Handler = Callable[[JobHandle], dict[str, Any] | None]


class JobRunner:
    """Runs jobs for one database. Create one per engine process."""

    def __init__(self, db: Database, workers: int = 2):
        self.db = db
        self._handlers: dict[str, tuple[Handler, bool]] = {}
        self._on_ended: list[Callable[[RequestContext, int, str], None]] = []
        self._pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="job")
        self.runner_id = new_runner_id()
        self._unfinished: dict[int, Callable[[Any], None]] = {}
        """Final writes that failed every try: job ID -> the write, tried again later."""
        self._unfinished_lock = threading.Lock()
        self._job_locks: dict[int, threading.Lock] = {}
        """One run of a job at a time: a run resumed just after a pause waits until the paused run has
        written its end (otherwise the two could overlap, or the old end could finish the new run)."""
        self._job_locks_lock = threading.Lock()

    # -- registration ------------------------------------------------------
    def register(self, job_type: str, handler: Handler, *, resumable: bool = False) -> None:
        """Register the handler for a job type. resumable: may be restarted from its checkpoint."""
        if job_type not in JOB_TYPES:
            raise ValueError(f"unknown job type {job_type!r}; add it to JOB_TYPES through a contract change")
        self._handlers[job_type] = (handler, resumable)

    # -- service functions -------------------------------------------------
    def submit(self, ctx: RequestContext, job_type: str, params: dict[str, Any], *,
               priority: str = "low", schedule_id: int | None = None) -> int:
        """Record a job and start it in the background. Returns the job ID at once.

        INVALID_INPUT for an unknown job type or a type with no handler.
        """
        if job_type not in self._handlers:
            raise ServiceError(ErrorCode.INVALID_INPUT, f"no handler for job type {job_type}",
                               {"field": "type"})
        now = utc_now()
        job_id = self.db.write(lambda c: c.execute(
            "INSERT INTO Jobs (type, state, params, priority, user_id, source, request_id, schedule_id, "
            "created_timestamp) VALUES (?, 'queued', ?, ?, ?, ?, ?, ?, ?)",
            (job_type, json.dumps(params), priority, ctx.user_id, ctx.source, ctx.request_id, schedule_id,
             now)).lastrowid)
        try:
            self._pool.submit(self._run, int(job_id))
        except RuntimeError:                   # the engine is stopping: the next start goes on with it
            self._update(int(job_id), state="interrupted")
        return int(job_id)

    def get_job(self, ctx: RequestContext, job_id: int) -> JobStatus:
        """One job's status. NOT_FOUND when it does not exist or belongs to another user."""
        row = self.db.query_one("SELECT * FROM Jobs WHERE id = ? AND user_id = ?", (job_id, ctx.user_id))
        if row is None:
            raise not_found("job", job_id)
        return _status(row)

    def list_jobs(self, ctx: RequestContext, *, state: str | None = None, job_type: str | None = None,
                  cursor: str | None = None, page_size: int | None = None) -> Page[JobStatus]:
        """Jobs, newest first, optionally only one state or type."""
        size = check_page_size(page_size)
        pos = decode_cursor(cursor)
        sql = "SELECT * FROM Jobs WHERE user_id = ?"
        args: list[Any] = [ctx.user_id]
        if state:
            sql += " AND state = ?"; args.append(state)
        if job_type:
            sql += " AND type = ?"; args.append(job_type)
        if pos:
            sql += " AND id < ?"; args.append(int(pos["before"]))
        sql += " ORDER BY id DESC LIMIT ?"; args.append(size + 1)
        rows = self.db.query(sql, args)
        items = [_status(r) for r in rows[:size]]
        nxt = encode_cursor({"before": rows[size - 1]["id"]}) if len(rows) > size else ""
        return {"items": items, "next_cursor": nxt}

    def cancel_job(self, ctx: RequestContext, job_id: int) -> JobStatus:
        """Ask a job to stop. A queued or paused job is cancelled at once; a running one at its next
        batch. CONFLICT when it has already finished."""
        job = self.get_job(ctx, job_id)
        if job["state"] in ("succeeded", "failed", "cancelled"):
            raise ServiceError(ErrorCode.CONFLICT, "the job has already finished", {"state": job["state"]})
        new = "cancelling" if job["state"] == "running" else "cancelled"
        self._update(job_id, state=new, finished_timestamp=utc_now() if new == "cancelled" else None)
        return self.get_job(ctx, job_id)

    def pause_job(self, ctx: RequestContext, job_id: int) -> JobStatus:
        """Pause a running resumable job at its next batch. CONFLICT when not running or not resumable."""
        job = self.get_job(ctx, job_id)
        if job["state"] != "running" or not self._handlers.get(job["type"], (None, False))[1]:
            raise ServiceError(ErrorCode.CONFLICT, "only a running job that can resume can be paused",
                               {"state": job["state"]})
        self._update(job_id, state="paused")
        return self.get_job(ctx, job_id)

    def resume_job(self, ctx: RequestContext, job_id: int) -> JobStatus:
        """Continue a paused or interrupted job from its checkpoint. CONFLICT in any other state."""
        job = self.get_job(ctx, job_id)
        if job["state"] not in ("paused", "interrupted"):
            raise ServiceError(ErrorCode.CONFLICT, "only a paused or interrupted job can resume",
                               {"state": job["state"]})
        self._update(job_id, state="queued")
        self._pool.submit(self._run, job_id)
        return self.get_job(ctx, job_id)

    def on_ended(self, call: Callable[[RequestContext, int, str], None]) -> None:
        """call(ctx, job_id, state) when a job's work has ended, just before its final state is written (so work it
        starts is there when the job is seen to be done). Its failure is logged, never the job's."""
        self._on_ended.append(call)

    def _tell_ended(self, ctx: RequestContext, job_id: int, state: str | None) -> None:
        now = self._state(job_id)
        final = state or {"running": "succeeded", "cancelling": "cancelled"}.get(now, now)
        for call in self._on_ended:
            try:
                call(ctx, job_id, final)
            except Exception:  # noqa: BLE001 - the job itself went well
                _log.exception("after job %s", job_id)

    # -- engine start and stop ---------------------------------------------
    def mark_interrupted(self) -> int:
        """At engine start: jobs left running by a runner that has gone become interrupted; another
        engine's running jobs are left alone. Returns how many were marked."""
        rows = self.db.query("SELECT id, runner_id FROM Jobs WHERE state IN ('running', 'cancelling')")
        gone = [(r["id"],) for r in rows if runner_gone(r["runner_id"])]
        if gone:
            self.db.write(lambda c: c.executemany(
                "UPDATE Jobs SET state = 'interrupted' WHERE id = ? AND state IN ('running', 'cancelling')", gone))
        return len(gone)

    def resume_interrupted(self) -> list[int]:
        """Queue again every interrupted job whose type is resumable, and those still queued when the app
        was killed (they never began; a job another engine has queued is claimed by one of the two only).
        Returns their IDs."""
        rows = self.db.query("SELECT id, type FROM Jobs WHERE state IN ('interrupted', 'queued') ORDER BY id")
        ids = [r["id"] for r in rows if self._handlers.get(r["type"], (None, False))[1]]
        for job_id in ids:
            self._update(job_id, state="queued")
            self._pool.submit(self._run, job_id)
        return ids

    def shutdown(self, wait: bool = True) -> None:
        self._pool.shutdown(wait=wait)
        self._write_unfinished()
        retire_runner_id(self.runner_id)

    def wait(self, job_id: int, timeout: float = 30.0) -> str:
        """Tests only: wait until a job leaves the active states; returns its state."""
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            state = self._state(job_id)
            if state not in ACTIVE_STATES:
                return state
            time.sleep(0.01)
        return self._state(job_id)

    # -- internals ---------------------------------------------------------
    def _state(self, job_id: int) -> str:
        row = self.db.query_one("SELECT state FROM Jobs WHERE id = ?", (job_id,))
        return row[0] if row else "missing"

    def _update(self, job_id: int, **cols: Any) -> None:
        cols = {k: v for k, v in cols.items() if v is not None or k in ("finished_timestamp",)}
        cols = {k: v for k, v in cols.items() if not (k == "finished_timestamp" and v is None)}
        if not cols:
            return
        sets = ", ".join(f"{k} = ?" for k in cols)
        self.db.write(lambda c: c.execute(f"UPDATE Jobs SET {sets} WHERE id = ?", (*cols.values(), job_id)))

    def _run(self, job_id: int) -> None:
        with self._job_locks_lock:
            lock = self._job_locks.setdefault(job_id, threading.Lock())
        with lock:
            self._run_once(job_id)

    def _run_once(self, job_id: int) -> None:
        self._write_unfinished()
        claimed = self.db.write(lambda c: c.execute(      # one runner only, even with two engines
            "UPDATE Jobs SET state = 'running', runner_id = ?, started_timestamp = COALESCE(started_timestamp, ?) "
            "WHERE id = ? AND state = 'queued'", (self.runner_id, utc_now(), job_id)).rowcount)
        if not claimed:
            return
        row = self.db.query_one("SELECT * FROM Jobs WHERE id = ?", (job_id,))
        handler, _ = self._handlers[row["type"]]
        ctx = RequestContext(user_id=row["user_id"], request_id=row["request_id"], source=row["source"],
                             job_id=job_id)
        handle = JobHandle(job_id=job_id, ctx=ctx, params=json.loads(row["params"]),
                           checkpoint=json.loads(row["checkpoint"]) if row["checkpoint"] else None, _runner=self)
        try:
            result = handler(handle)
        except JobStopped:
            result = None
        except ServiceError as exc:
            self._tell_ended(ctx, job_id, "failed")
            self._finish(job_id, "failed", {"error": exc.to_dict()},
                         [{"id": job_id, "code": str(exc.code), "reason": exc.message}])
            return
        except Exception as exc:  # a bug in a handler: record it, never kill the runner
            self._tell_ended(ctx, job_id, "failed")
            self._finish(job_id, "failed", {"error": {"code": "INTERNAL", "message": str(exc),
                                                      "traceback": traceback.format_exc()}},
                         [{"id": job_id, "code": "INTERNAL", "reason": str(exc)}])
            return
        self._tell_ended(ctx, job_id, None)
        self._finish(job_id, None, result or {}, [])

    def _finish(self, job_id: int, state: str | None, result: dict[str, Any], errors: list[Failure]) -> None:
        """Write the job's final state; state None: succeeded when still running, cancelled when it was
        asked to stop; any other state is left as it is (paused, or already queued again by Resume, or
        marked otherwise meanwhile). Retried with growing waits; see the module text."""
        if errors:
            result = {**result, "errors": errors}
        text = json.dumps(result)

        def write(c: Any) -> None:
            now = c.execute("SELECT state FROM Jobs WHERE id = ?", (job_id,)).fetchone()
            final = state or {"running": "succeeded", "cancelling": "cancelled"}.get(now[0] if now else "")
            if final is not None:
                c.execute("UPDATE Jobs SET state = ?, result = ?, finished_timestamp = ? WHERE id = ?",
                          (final, text, utc_now(), job_id))
        for wait in (*FINISH_WAITS, None):
            try:
                self.db.write(write)
                return
            except Exception as exc:          # busy, or the disk refused: wait and try again
                if wait is None:
                    _log.error("job %s: its final state could not be written: %s", job_id, exc)
                    with self._unfinished_lock:
                        self._unfinished[job_id] = write
                    return
                time.sleep(wait)

    def _write_unfinished(self) -> None:
        """One more try for each final write that failed every try before."""
        with self._unfinished_lock:
            pending = list(self._unfinished.items())
        for job_id, write in pending:
            try:
                self.db.write(write)
            except Exception:
                continue
            with self._unfinished_lock:
                self._unfinished.pop(job_id, None)


def _failure_list(value: Any) -> list[Failure]:
    """A job result's "errors"/"failed": a list of Failure as every job writes it. A count (an older job wrote
    "failed": 0) or anything else gives no failures, never an error for the whole job list."""
    if not isinstance(value, list):
        return []
    return [f for f in value if isinstance(f, dict)]


def _status(row: Any) -> JobStatus:
    result = json.loads(row["result"]) if row["result"] else None
    errors: list[Failure] = []
    if isinstance(result, dict):
        errors = _failure_list(result.get("errors")) + _failure_list(result.get("failed"))
    return {
        "job_id": row["id"], "type": row["type"], "state": row["state"],
        "progress_done": row["progress_done"], "progress_total": row["progress_total"],
        "message": row["message"], "result": result, "errors": errors,
        "created": row["created_timestamp"], "started": row["started_timestamp"],
        "finished": row["finished_timestamp"],
    }
