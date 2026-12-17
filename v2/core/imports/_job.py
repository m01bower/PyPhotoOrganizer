"""C1 the import job: steps 1 to 10 for every source (D-31, CC-001).

What: start_import submits one job of type "import". The job makes one
ImportSession per source, then for each session: scans (step 1), reads every
value (step 2) on a pool of worker threads, and drives steps 3 to 10 by
calling each engine-only run_ function of C2, C3, C4 and C5 until it reports
nothing remaining. Retrying failed files and "Import anyway" run the same job
for chosen files of a finished session. Watched folders (CC-004 item 25) is
an auto_import job: it picks every enabled, connected source with new files
when it starts, then runs like an import with the saved settings.
Why: one press imports every ticked source; Pause, Stop and a restart must
never lose work or run a file twice.
Outcome: between batches and step calls the job checks should_stop() and saves
a checkpoint {sessions, index, stage}; steps pick files up by
ImportStaging.step, so a resumed job calls its current stage again and simply
continues. A file that fails a step keeps step 'failed' and its problem; the
rest of the import carries on.
"""
from __future__ import annotations

import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import core.archive.service as archive
from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, invalid
from core.contracts.shapes import Failure, JobId, StepProgress
import core.copies.service as copies
import core.dates.service as dates
from core.db.connection import BATCH_SIZE, utc_now
from core.imports import _query, _read, _scan, _settings, _sources, _workers
from core.imports.service import ImportRequest
import core.merge.service as merge
from core.shared import audit_route, exiftool, runtime, storage
from core.shared import workers as step_pool
from core.shared import sidecars as sidecar_files
from core.shared.jobs import JobHandle

STEPS: tuple[tuple[str, Any, str], ...] = (
    ("filter", copies, "run_filter_step"), ("hash", copies, "run_hash_step"), ("group", copies, "run_group_step"),
    ("score", dates, "run_score_step"), ("choose", merge, "run_choose_step"), ("merge", merge, "run_merge_step"),
    ("file", archive, "run_file_step"), ("finish", archive, "run_finish_step"))
STAGES = ("scan", "read", *(s[0] for s in STEPS))
STEP_ORDER = ("found", "read", "filtered", "hashed", "grouped", "scored", "chosen", "merged", "filed")
STAGE_STEP = {"filter": "filtered", "hash": "hashed", "group": "grouped", "score": "scored", "choose": "chosen",
              "merge": "merged", "file": "filed"}
"""The ImportStaging.step a file has once a stage is done with it (finish moves no file on)."""
STAGE_LABELS = {"scan": "Looking for files", "read": "Reading metadata", "filter": "Filtering",
                "hash": "Finding copies", "group": "Grouping copies", "score": "Judging dates",
                "choose": "Choosing copies", "merge": "Merging metadata", "file": "Filing", "finish": "Finishing"}
ACTIVE_JOB_STATES = ("queued", "running", "paused", "cancelling", "interrupted")


class StepStalled(RuntimeError):
    """A step reported files remaining but moved none on: calling it again would loop for ever."""


def ensure_registered() -> None:
    """Register (again) on this engine's runner: engine start does it too (jobs.py), and a stand-in
    run may have put its own handler in place since."""
    runtime.jobs().register("import", handle, resumable=True)
    runtime.jobs().register("auto_import", handle_watched, resumable=True)


def import_running() -> bool:
    marks = ",".join("?" * len(ACTIVE_JOB_STATES))
    return runtime.db().query_one(f"SELECT 1 FROM Jobs WHERE type IN ('import', 'auto_import') "
                                  f"AND state IN ({marks})", ACTIVE_JOB_STATES) is not None


# -- starting ----------------------------------------------------------------------


def start(ctx: RequestContext, request: ImportRequest) -> JobId:
    choices = _sources.check_request(ctx, request)
    if import_running():
        raise ServiceError(ErrorCode.CONFLICT, "an import is already running")
    params = choices.as_params()
    params.update(kind="import", speed=choices.speed or _settings.load().import_speed)
    ensure_registered()
    return runtime.jobs().submit(ctx, "import", params)


def start_retry(ctx: RequestContext, session_id: str, file_ids: list[int], which: str) -> JobId:
    session = _query.session_row(session_id)
    if not isinstance(file_ids, list) or not file_ids:
        raise invalid("file_ids", "at least one file is needed")
    if which not in ("failed", "filtered"):
        raise invalid("which", "must be failed or filtered")
    if session["status"] == "running":
        raise ServiceError(ErrorCode.CONFLICT, "this import is still running", {"session_id": session_id})
    ensure_registered()
    return runtime.jobs().submit(ctx, "import", {"kind": "retry", "session_id": session_id,
                                                 "file_ids": list(dict.fromkeys(file_ids)), "which": which})


def start_watched(ctx: RequestContext) -> JobId:
    if import_running():
        raise ServiceError(ErrorCode.CONFLICT, "an import is already running")
    ensure_registered()
    return runtime.jobs().submit(ctx, "auto_import", {"kind": "watched"})


def _watched_params() -> tuple[dict[str, Any], list[Failure]]:
    """The import a Watched folders run makes: each enabled source that is connected and has new files."""
    review = _sources.review_default()
    opts = _scan.WalkOptions.make(False, True, None)
    chosen: list[dict[str, Any]] = []
    unreachable: list[Failure] = []
    for r in runtime.db().query("SELECT d.root_id, r.name FROM SourceDirectories d JOIN StorageRoots r "
                                "ON r.id = d.root_id WHERE COALESCE(d.enabled, 1) = 1 "
                                "ORDER BY d.order_index, d.root_id"):
        if not _sources.is_reachable(r["root_id"]):
            unreachable.append(Failure(id=r["root_id"], code=str(ErrorCode.PRECONDITION_FAILED),
                                       reason=f"{r['name']} is not connected to this machine"))
            continue
        counts = _sources.count_source(r["root_id"], opts)
        if counts["photos"] + counts["videos"]:
            chosen.append({"root_id": r["root_id"], "review_first": review})
    return {"kind": "watched", "sources": chosen, "originals": "copy", "skip_videos": False,
            "include_subfolders": True, "skip_folder_names": None, "min_file_size": None,
            "speed": _settings.load().import_speed}, unreachable


# -- the job ------------------------------------------------------------------------


class _Run:
    """One run of the import job (a fresh one after each resume)."""

    def __init__(self, job: JobHandle):
        self.job = job
        self.failed: list[Failure] = list((job.checkpoint or {}).get("failed", []))

    def checkpoint(self, **values: Any) -> None:
        self.job.save_checkpoint({**(self.job.checkpoint or {}), **values, "failed": self.failed})

    # -- one session, from a stage onwards --
    def session(self, session_id: str, first_stage: str, params: dict[str, Any]) -> bool:
        """Run a session's stages; False when asked to stop."""
        for stage in STAGES[STAGES.index(first_stage):]:
            if self.job.should_stop():
                return False
            self.checkpoint(stage=stage)
            if stage in ("scan", "read"):
                done = self.scan(session_id, params) if stage == "scan" else self.read(session_id, params)
            else:
                with step_pool.pool(self.workers(session_id, params)):    # the steps' per-file work (C2 to C7)
                    done = self.step(session_id, stage)
            if not done:
                return False
        _query.set_session_status(session_id, "finished")
        return True

    def scan(self, session_id: str, params: dict[str, Any]) -> bool:
        root = _sources.location(_query.session_root(session_id))
        if root is None or not root.is_dir():
            raise ServiceError(ErrorCode.PRECONDITION_FAILED, "the source is not connected any more",
                               {"session_id": session_id})
        self.job.progress(0, None, f"{_query.session_name(session_id)}: {STAGE_LABELS['scan']}")
        opts = _scan.WalkOptions.make(params["skip_videos"], params["include_subfolders"],
                                      params["skip_folder_names"])
        _scan.write_plan(session_id, _query.session_root(session_id), root, _scan.walk(root, opts))
        return True

    @staticmethod
    def workers(session_id: str, params: dict[str, Any]) -> int:
        """Worker threads for this session's import speed and source drive."""
        root = _sources.location(_query.session_root(session_id)) or Path("/")
        return _workers.worker_count(params.get("speed", "normal"), root)

    def read(self, session_id: str, params: dict[str, Any]) -> bool:
        root = _sources.location(_query.session_root(session_id)) or Path("/")
        workers = self.workers(session_id, params)
        label = f"{_query.session_name(session_id)}: {STAGE_LABELS['read']}"
        db = runtime.db()
        total = db.query_one("SELECT COUNT(*) FROM ImportStaging WHERE session_id = ? AND status = 'Staged' "
                             "AND step != 'failed'", (session_id,))[0]
        pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="import-read")
        try:
            while True:
                files = _files_to_read(session_id, root, BATCH_SIZE * workers)
                if not files:
                    return True
                chunks = [files[i:i + BATCH_SIZE] for i in range(0, len(files), BATCH_SIZE)]
                for chunk, future in [(c, pool.submit(_read.read_batch, c)) for c in chunks]:
                    try:
                        results = future.result()
                    except Exception as exc:  # ExifTool itself failed: these files fail, the import goes on
                        results = [_read.ReadResult(f.staging_id, f.path, problem=f"could not be read: {exc}")
                                   for f in chunk]
                    db.write(lambda c, r=results: _read.write_results(c, session_id, r))
                    self.failed += [Failure(id=r.staging_id, code=str(ErrorCode.EXTERNAL_FAILED), reason=r.problem)
                                    for r in results if r.problem]
                left = db.query_one("SELECT COUNT(*) FROM ImportStaging WHERE session_id = ? AND status = 'Staged' "
                                    "AND step = 'found'", (session_id,))[0]
                self.job.progress(total - left, total, label)
                self.checkpoint(stage="read")
                if self.job.should_stop():
                    return False
        finally:
            _close_exiftool(pool, workers)
            pool.shutdown(wait=True)

    def step(self, session_id: str, stage: str) -> bool:
        _, module, name = next(s for s in STEPS if s[0] == stage)
        label = f"{_query.session_name(session_id)}: {STAGE_LABELS[stage]}"
        done_so_far = _files_past(session_id, stage)     # files this stage finished before a pause or restart
        while True:
            fn = getattr(module, name)
            progress: StepProgress = (fn(self.job.ctx, session_id) if stage == "finish"
                                      else fn(self.job.ctx, session_id, BATCH_SIZE))
            self.failed += list(progress["failed"])
            done_so_far += progress["done"] + len(progress["failed"])
            self.job.progress(done_so_far, done_so_far + progress["remaining"], label)
            if progress["remaining"] == 0:
                return True
            if progress["done"] == 0 and not progress["failed"]:
                raise StepStalled(f"{module.__name__}.{name} has {progress['remaining']} files left but moved none")
            self.checkpoint(stage=stage)
            if self.job.should_stop():
                return False

    def result(self, session_ids: list[str]) -> dict[str, Any]:
        totals = {sid: _query.totals(sid) for sid in session_ids}
        changed = sum(t["added"] + t["waiting"] for t in totals.values())
        return {"changed": changed, "failed": self.failed, "session_ids": session_ids, "totals": totals}


def _files_past(session_id: str, stage: str) -> int:
    """Files of the session a stage has already moved on (0 for the finish stage)."""
    if stage not in STAGE_STEP:
        return 0
    past = STEP_ORDER[STEP_ORDER.index(STAGE_STEP[stage]):]
    return runtime.db().query_one(
        f"SELECT COUNT(*) FROM ImportStaging WHERE session_id = ? AND step IN ({','.join('?' * len(past))})",
        (session_id, *past))[0]


def _close_exiftool(pool: ThreadPoolExecutor, workers: int) -> None:
    """Close the ExifTool process each worker thread started (one task per thread, held by a barrier)."""
    barrier = threading.Barrier(workers)

    def close() -> None:
        try:
            barrier.wait(timeout=5)
        except threading.BrokenBarrierError:
            pass
        exiftool.close()
    for f in [pool.submit(close) for _ in range(workers)]:
        f.result()


def _files_to_read(session_id: str, root: Path | None, limit: int) -> list[_read.FileToRead]:
    """The next 'found' files of a session. root None: folder words come from source_path (run_read_step)."""
    db = runtime.db()
    rows = db.query("SELECT * FROM ImportStaging "
                    "WHERE session_id = ? AND status = 'Staged' AND step = 'found' ORDER BY id LIMIT ?",
                    (session_id, limit))
    if not rows:
        return []
    ids = [r["id"] for r in rows]
    sidecars: dict[int, list[tuple[int, str, Path, bytes | None]]] = {}
    # only a .picasa.ini is parsed from its bytes; ExifTool reads every other sidecar from its file (CC-006)
    for s in db.query(f"SELECT id, staging_id, kind, source_path, root_id, relative_path, sha256, "
                      f"CASE WHEN kind = 'picasa_ini' THEN content END AS content FROM Sidecars WHERE staging_id IN "
                      f"({','.join('?' * len(ids))}) ORDER BY id", ids):
        content = s["content"]
        if content is None and s["kind"] == "picasa_ini":
            try:
                content = sidecar_files.read_bytes(db, s)
            except ServiceError:
                content = b""
        sidecars.setdefault(s["staging_id"], []).append((s["id"], s["kind"], Path(s["source_path"]), content))
    out = []
    for r in rows:
        path = _source_file(r)
        if root is None:
            folders = r["source_path"].replace("\\", "/").split("/")[:-1][-3:]
        else:
            try:
                folders = [root.name, *path.parent.relative_to(root).parts]
            except ValueError:
                folders = list(path.parent.parts[-3:])
        out.append(_read.FileToRead(r["id"], path, [f for f in folders if f], r["os_created"], r["os_modified"],
                                    r["file_size"], sidecars.get(r["id"], [])))
    return out


# -- run_read_step: step 2 for a session another module listed (CC-014) ----------------


def _read_with_times(files: list[_read.FileToRead]) -> list[_read.ReadResult]:
    """A worker's task: file times and size from the file where the row has none, then the read."""
    for f in files:
        if f.os_modified is None:
            try:
                st = f.path.stat()
            except OSError:
                continue                 # read_batch reports the file as gone
            f.os_created, f.os_modified = _scan.os_times(st)
            f.size = st.st_size if f.size is None else f.size
    try:
        return _read.read_batch(files)
    except Exception as exc:  # ExifTool itself failed: these files fail, the rest go on
        return [_read.ReadResult(f.staging_id, f.path, problem=f"could not be read: {exc}") for f in files]


def read_step(session_id: str, limit: int) -> StepProgress:
    _query.session_row(session_id)
    db = runtime.db()
    files = _files_to_read(session_id, None, max(1, int(limit)))
    size = min(BATCH_SIZE, max(1, -(-len(files) // step_pool.size())))
    chunks = [files[i:i + size] for i in range(0, len(files), size)]
    results = [r for batch in step_pool.map(_read_with_times, chunks) for r in batch]

    def write(conn: sqlite3.Connection) -> None:
        _read.write_results(conn, session_id, results)
        conn.executemany("UPDATE ImportStaging SET os_created = COALESCE(os_created, ?), "
                         "os_modified = COALESCE(os_modified, ?), file_size = COALESCE(file_size, ?) WHERE id = ?",
                         [(f.os_created, f.os_modified, f.size, f.staging_id) for f in files])
    if results:
        db.write(write)
    failed = [Failure(id=r.staging_id, code=str(ErrorCode.EXTERNAL_FAILED), reason=r.problem)
              for r in results if r.problem]
    remaining = db.query_one("SELECT COUNT(*) FROM ImportStaging WHERE session_id = ? AND status = 'Staged' "
                             "AND step = 'found'", (session_id,))[0]
    return {"done": len(results) - len(failed), "remaining": remaining, "failed": failed}


def _source_file(row: sqlite3.Row) -> Path:
    """Where a found file is on this machine: its source root and relative path, else source_path."""
    if "source_relative_path" in row.keys() and row["source_relative_path"]:
        try:
            return storage.resolve(runtime.db(), row["source_root_id"], row["source_relative_path"])
        except ServiceError:
            pass
    return Path(row["source_path"])


def _create_sessions(job: JobHandle, p: dict[str, Any]) -> list[str]:
    now = utc_now()
    ids = []
    for choice in p["sources"]:
        rid = choice["root_id"]
        sid = f"{now}-{rid}-{job.job_id}"
        _query.create_session(job.ctx, sid, rid, job.job_id, now, review=choice["review_first"],
                              originals=p["originals"], speed=p["speed"], skip_videos=p["skip_videos"],
                              notes={"include_subfolders": p["include_subfolders"],
                                     "skip_folder_names": p["skip_folder_names"],
                                     "min_file_size": p["min_file_size"]})
        ids.append(sid)
    return ids


def handle(job: JobHandle) -> dict[str, Any] | None:
    if job.params.get("kind") == "retry":
        return _handle_retry(job)
    return _run_sessions(job, job.params)


def handle_watched(job: JobHandle) -> dict[str, Any] | None:
    if "params" not in (job.checkpoint or {}):
        params, unreachable = _watched_params()
        job.save_checkpoint({"params": params, "failed": unreachable})
    return _run_sessions(job, (job.checkpoint or {})["params"])


def _run_sessions(job: JobHandle, params: dict[str, Any]) -> dict[str, Any] | None:
    run = _Run(job)
    cp = job.checkpoint or {}
    sessions = cp.get("sessions")
    if sessions is None:
        sessions = _create_sessions(job, params)
        run.checkpoint(sessions=sessions, index=0, stage="scan")
    index, stage = cp.get("index", 0), cp.get("stage", "scan")
    try:
        for i in range(index, len(sessions)):
            run.checkpoint(index=i, stage=stage)
            if not run.session(sessions[i], stage, params):
                return _stopped(job, run, sessions[i:], sessions)
            stage = "scan"
    except Exception:
        for sid in sessions:
            _query.set_session_status(sid, "failed", only_from=("running",))
        raise
    return run.result(sessions)


def _stopped(job: JobHandle, run: _Run, unfinished: list[str], sessions: list[str]) -> dict[str, Any] | None:
    """Paused: sessions stay running (shown as paused). Cancelled: unfinished sessions end as cancelled."""
    if runtime.jobs().get_job(job.ctx, job.job_id)["state"] == "paused":
        return None
    for sid in unfinished:
        _query.set_session_status(sid, "cancelled")
    return run.result(sessions)


# -- try again and import anyway --------------------------------------------------------


def _reset_files(ctx: RequestContext, session_id: str, file_ids: list[int], which: str) -> list[Failure]:
    """Put each accepted file back before the step it has to run again. Returns per-file failures."""
    failures: list[Failure] = []

    def write(conn: sqlite3.Connection) -> None:
        now = utc_now()
        for fid in file_ids:
            row = conn.execute("SELECT id, status, step, problem FROM ImportStaging WHERE id = ? AND session_id = ?",
                               (fid, session_id)).fetchone()
            if row is None:
                failures.append(Failure(id=fid, code=str(ErrorCode.NOT_FOUND), reason="file not in this import"))
                continue
            if which == "failed" and not row["problem"]:
                failures.append(Failure(id=fid, code=str(ErrorCode.CONFLICT), reason="the file did not fail"))
                continue
            if which == "filtered" and row["status"] != "Filtered":
                failures.append(Failure(id=fid, code=str(ErrorCode.CONFLICT), reason="the file was not filtered"))
                continue
            if which == "filtered":     # past the photo filter: C2 decided to import it anyway
                status, step = "Staged", "filtered"
            else:                       # read again only when nothing was read the first time
                read = conn.execute("SELECT 1 FROM MetadataEvidence WHERE staging_id = ? LIMIT 1", (fid,)).fetchone()
                status, step = row["status"], ("read" if read else "found")
            conn.execute("UPDATE ImportStaging SET status = ?, step = ?, problem = NULL, status_timestamp = ? "
                         "WHERE id = ?", (status, step, now, fid))
            audit_route.record_change(ctx, conn, "import_session", session_id, f"file {fid}",
                                      {"status": row["status"], "step": row["step"], "problem": row["problem"]},
                                      {"status": status, "step": step, "problem": None})
    runtime.db().write(write)
    return failures


def _handle_retry(job: JobHandle) -> dict[str, Any] | None:
    p = job.params
    sid = p["session_id"]
    run = _Run(job)
    cp = job.checkpoint or {}
    if "stage" not in cp:
        _query.session_row(sid)
        run.failed = _reset_files(job.ctx, sid, p["file_ids"], p["which"])
        _query.set_session_status(sid, "running", job_id=job.job_id)
        run.checkpoint(stage="read")
    params = {"speed": _query.session_row(sid)["import_speed"] or "normal"}
    try:
        if not run.session(sid, (job.checkpoint or {})["stage"], params):
            return _stopped(job, run, [sid], [sid])
    except Exception:
        _query.set_session_status(sid, "failed")
        raise
    rejected = {f["id"] for f in run.failed}
    accepted = [fid for fid in p["file_ids"] if fid not in rejected]
    marks = ",".join("?" * len(accepted)) or "NULL"
    changed = runtime.db().query_one(
        f"SELECT COUNT(*) FROM ImportStaging WHERE id IN ({marks}) AND problem IS NULL AND step != 'failed' "
        f"AND status IN ('NotKept', 'Queued', 'Approved', 'Archived')", accepted)[0]
    return {"changed": changed, "failed": run.failed, "session_ids": [sid], "totals": {sid: _query.totals(sid)}}

