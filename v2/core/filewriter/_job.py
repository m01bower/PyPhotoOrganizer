"""The write_to_files job: write each pending photo's fields into its archive file.

One photo at a time, in batches of about 100 with a checkpoint after each:
1. Read what is pending for the photo now, and the exact rows that say so.
2. Find its current archive file (root kind archive or video only: never a source).
3. Build the tags from the database and write them with ExifTool, into the file,
   or into an .xmp sidecar beside a read-only video.
4. Only after the write succeeded, in one transaction: clear exactly the pending
   rows read in step 1 (a newer change stays pending), record the new hash as a
   revision with reason tag_write and no prior copy, and audit both.
A file that fails keeps its pending rows and is listed in the result's failed;
the batch goes on.

The next run really happens: a small change asked for while a job is active is noted (_late), and a job
that ends (done or cancelled, not paused) starts another for what was asked meanwhile. Each job writes the
photos it was started for, so a change is never added to a list already being worked through.

Tables written outside this module's own (PendingFileWrites, MarkWriteJobs), because
the contract gives the write job these duties and no owner offers a call for them:
PhotoTags.written_to_file and PhotoMarks.written_to_file (C10's rows: set to 1 once
written) and UniquePhotos tag_write revisions (C5's table). See the architect requests.
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

import core.backup.service as backup
from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, not_found
from core.contracts.paging import check_page_size, decode_cursor, encode_cursor
from core.contracts.shapes import Page
from core.db.connection import Database, utc_now
from core.filewriter import _fields, _pending
from core.shared import audit_route, exiftool, heif, photo_files, runtime, storage
from core.shared.features import is_on

JOB_TYPE = "write_to_files"
BATCH = 100
ACTIVE = ("queued", "running", "paused", "cancelling")
WRITABLE_ROOTS = ("archive", "video")

_start_lock = threading.Lock()
_held = threading.Event()
"""Set while the library is being made ready at engine start (CC-089): no file is written until every catch-up
has ended, so one list holds all there is to write and each file is written once."""
_late: dict[int, None] = {}
"""Photos whose small change was asked for while a write job was active, in order (guarded by _start_lock)."""
_by_job: dict[int, dict[int, None]] = {}
"""Photos whose changes a running job asked for, per job. An import files a hundred at a time, so its size is only
known when it ends: up to the immediate-write limit together is then written at once; more is a large batch, which
waits for Run now or the schedule (Spec 3, CC-089)."""
_ending: set[int] = set()
"""Jobs whose photos are all done and that only have their final state left to write: they no longer count as
active, so nothing asked for in that moment is missed."""
_EMPTY_XMP = ('<?xpacket begin="" id="W5M0MpCehiHzreSzNTczkc9d"?>\n<x:xmpmeta xmlns:x="adobe:ns:meta/">'
              '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"></rdf:RDF></x:xmpmeta>\n'
              '<?xpacket end="w"?>\n')


class _FileFailed(Exception):
    def __init__(self, code: ErrorCode, reason: str):
        super().__init__(reason)
        self.code, self.reason = code, reason


def ensure_registered() -> None:
    runtime.jobs().register(JOB_TYPE, _run, resumable=True)


def _scope_json(scope: dict[str, Any]) -> str:
    """MarkWriteJobs.scope: {"pending": true} | {"photo_ids": [...]} | {"filter_id": n}."""
    if scope["kind"] == "pending":
        return json.dumps({"pending": True})
    key = scope["kind"]
    return json.dumps({key: scope[key]})


def _active(db: Database) -> int | None:
    rows = db.query(f"SELECT id FROM Jobs WHERE type = ? AND state IN ({','.join('?' * len(ACTIVE))}) ORDER BY id",
                    (JOB_TYPE, *ACTIVE))
    return next((r["id"] for r in rows if r["id"] not in _ending), None)


def start(ctx: RequestContext, db: Database, scope: dict[str, Any], photo_ids: list[int]) -> int:
    """Submit a write job for these pending photos. CONFLICT while another write job is active."""
    if not exiftool.available():
        raise ServiceError(ErrorCode.PRECONDITION_FAILED, "ExifTool is not installed")
    ensure_registered()
    with _start_lock:
        active = _active(db)
        if active is not None:
            raise ServiceError(ErrorCode.CONFLICT, "a write to files is already running", {"job_id": active})
        clean = {k: scope[k] for k in ("kind", "photo_ids", "filter_id") if k in scope}
        return runtime.jobs().submit(ctx, JOB_TYPE, {"scope": clean, "photo_ids": photo_ids})


def start_small(ctx: RequestContext, db: Database, photo_ids: list[int]) -> int | None:
    """Write a small change now, or straight after the job that is writing. Returns the job, or None when the
    photos wait for the active job to end (or have nothing to write)."""
    if not exiftool.available():
        return None                                    # they stay waiting until ExifTool is there
    ensure_registered()
    with _start_lock:
        if _held.is_set() or _active(db) is not None:
            _late.update(dict.fromkeys(photo_ids))
            return None
        return _submit_small(ctx, db, photo_ids)


def note_for_job(job_id: int, photo_ids: list[int]) -> None:
    """A change made by a running job: decided when the job ends (job_ended)."""
    with _start_lock:
        _by_job.setdefault(job_id, {}).update(dict.fromkeys(photo_ids))


def job_ended(ctx: RequestContext, job_id: int, state: str) -> None:
    """The runner says a job has ended: its changes are written now when they are few. A paused job keeps them."""
    if state in ("queued", "running", "paused", "cancelling"):
        return
    with _start_lock:
        ids = list(_by_job.pop(job_id, ()))
    db = runtime.db()
    if ids and state != "interrupted" and len(ids) <= _pending.immediate_limit(db) and is_on(db, "write_into_files"):
        start_small(replace(ctx, job_id=None), db, ids)


def _submit_small(ctx: RequestContext, db: Database, photo_ids: list[int]) -> int | None:
    waiting = [r["photo_id"] for r in _pending.pending_rows(db, photo_ids)]
    if not waiting:
        return None
    return runtime.jobs().submit(ctx, JOB_TYPE, {"scope": {"kind": "photo_ids", "photo_ids": photo_ids},
                                                 "photo_ids": waiting})


def forget_late() -> None:
    """A new engine: nothing noted for another database."""
    with _start_lock:
        _late.clear(), _by_job.clear(), _ending.clear(), _held.clear()


def forget_queued() -> None:
    """At engine start: a write job still queued when the app was killed never began. As an interrupted one it no
    longer counts as active (every later write would wait for it); its changes are still pending."""
    runtime.db().write(lambda c: c.execute(
        "UPDATE Jobs SET state = 'interrupted' WHERE type = ? AND state = 'queued'", (JOB_TYPE,)))


def interrupted(db: Database) -> int | None:
    """The newest write job, when a stop or a kill cut it off; None once a later one has run, or without ExifTool."""
    row = db.query_one("SELECT id, state FROM Jobs WHERE type = ? ORDER BY id DESC LIMIT 1", (JOB_TYPE,))
    return int(row["id"]) if row is not None and row["state"] == "interrupted" and exiftool.available() else None


def hold() -> None:
    """Write no file until release(): small changes are noted, a Run now waits."""
    _held.set()


def release(ctx: RequestContext, db: Database, ids: list[int]) -> int | None:
    """The catch-ups have ended: one write for these photos and for what was changed meanwhile."""
    with _start_lock:
        _held.clear()
        ids = list(dict.fromkeys([*ids, *_late]))
        _late.clear()
        _by_job.pop(ctx.job_id or 0, None)             # the catch-up's own changes are in the list
    return start_small(ctx, db, ids) if ids else None


def _wait_until_released(handle: Any) -> bool:
    """A Run now asked for while the library is being made ready starts when that has ended. False: it was
    stopped meanwhile."""
    while _held.is_set():
        if handle.should_stop():
            return False
        if runtime.stopping():
            handle.interrupt()
        time.sleep(0.1)
    return True


def _follow_up(ctx: RequestContext, db: Database, job_id: int) -> None:
    """This job is done: start the next one for what was asked for while it ran. A paused job keeps them."""
    with _start_lock:
        if db.query_one("SELECT state FROM Jobs WHERE id = ?", (job_id,))["state"] == "paused":
            return
        _ending.add(job_id)
        ids = list(_late)
        _late.clear()
        if ids and is_on(db, "write_into_files"):
            _submit_small(ctx, db, ids)


# -- the job ------------------------------------------------------------------

def _run(handle: Any) -> dict[str, Any]:
    with _start_lock:
        _ending.discard(handle.job_id)
    _wait_until_released(handle)
    try:
        return _write_all(handle)
    finally:
        _follow_up(handle.ctx, runtime.db(), handle.job_id)


def _write_all(handle: Any) -> dict[str, Any]:
    db = runtime.db()
    backup.run_get_library_id(handle.ctx)         # given now if the library has none: every file names it
    ids: list[int] = handle.params["photo_ids"]
    scope = handle.params["scope"]
    cp = handle.checkpoint or {"done": 0, "written": 0, "failed": []}
    db.write(lambda c: c.execute(
        "INSERT INTO MarkWriteJobs (job_id, started, scope, files_total, status) SELECT ?, ?, ?, ?, 'running' "
        "WHERE NOT EXISTS (SELECT 1 FROM MarkWriteJobs WHERE job_id = ?)",
        (handle.job_id, utc_now(), _scope_json(scope), len(ids), handle.job_id)))
    handle.progress(cp["done"], len(ids))
    stopped = False
    while cp["done"] < len(ids):
        if handle.should_stop():
            stopped = True
            break
        for pid in ids[cp["done"]:cp["done"] + BATCH]:
            try:
                if _write_photo(handle.ctx, db, pid):
                    cp["written"] += 1
            except _FileFailed as f:
                cp["failed"].append({"id": pid, "code": str(f.code), "reason": f.reason})
        cp["done"] = min(cp["done"] + BATCH, len(ids))
        handle.save_checkpoint(cp)
        handle.progress(cp["done"], len(ids))
        _log(db, handle.job_id, cp, "running")
    state = db.query_one("SELECT state FROM Jobs WHERE id = ?", (handle.job_id,))["state"] if stopped else "succeeded"
    if state == "cancelling":
        state = "cancelled"
    _log(db, handle.job_id, cp, state, finished=state != "paused")
    return {"changed": cp["written"], "failed": cp["failed"], "files_total": len(ids),
            "files_written": cp["written"], "scope": scope}




def _log(db: Database, job_id: int, cp: dict[str, Any], status: str, finished: bool = False) -> None:
    db.write(lambda c: c.execute(
        "UPDATE MarkWriteJobs SET files_written = ?, errors = ?, status = ?, finished = ? WHERE job_id = ?",
        (cp["written"], len(cp["failed"]), status, utc_now() if finished else None, job_id)))


def _current_file(db: Database, pid: int) -> Any:
    return db.query_one(
        "SELECT u.*, s.kind AS root_kind FROM UniquePhotos u JOIN StorageRoots s ON s.id = u.root_id "
        "WHERE u.photo_id = ? AND u.relative_path IS NOT NULL "
        "AND NOT EXISTS (SELECT 1 FROM UniquePhotos r WHERE r.revised_photo = u.file_hash)", (pid,))


def _leftover(path: Path, recorded_hash: str) -> bool:
    """Remove ExifTool's temporary file beside path when path is there and still the file recorded (a write
    stopped half way: the file was not replaced). True when one was removed. A temporary file beside a
    missing or changed file is left for the operator (Check the archive names the file)."""
    tmp = path.with_name(path.name + storage.EXIFTOOL_TMP)
    try:
        if not tmp.is_file() or tmp.is_symlink() or not path.is_file() or _sha256(path) != recorded_hash:
            return False
        tmp.unlink()
        return True
    except OSError:
        return False


def tidy_leftovers() -> list[int]:
    """At engine start, before any write job runs: the photos whose file write did not finish (their
    changes still wait) get ExifTool's temporary file beside their archive file removed, when the
    archive file is intact. Only "<name>_exiftool_tmp" beside a known archive file. Returns the photos."""
    db = runtime.db()
    rows = db.query(
        "SELECT u.photo_id, u.file_hash, u.root_id, u.relative_path FROM UniquePhotos u "
        "JOIN StorageRoots s ON s.id = u.root_id AND s.kind IN ('archive', 'video') "
        "WHERE u.relative_path IS NOT NULL AND NOT EXISTS (SELECT 1 FROM UniquePhotos r WHERE r.revised_photo = "
        "u.file_hash) AND u.photo_id IN (SELECT photo_id FROM PendingFileWrites UNION SELECT photo_id FROM "
        "PhotoTags WHERE written_to_file = 0 UNION SELECT photo_id FROM PhotoMarks WHERE written_to_file = 0)")
    done = []
    for r in rows:
        try:
            path = storage.resolve(db, r["root_id"], r["relative_path"])
        except ServiceError:
            continue                                   # a disk not connected here
        with photo_files.held([r["photo_id"]]):
            if _leftover(path, r["file_hash"]):
                done.append(r["photo_id"])
    return done


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _write_photo(ctx: RequestContext, db: Database, pid: int) -> bool:
    """Write one photo's pending fields. False when nothing is pending any more. A file that already says
    it all is not written again; its changes count as done.
    The photo's file lock is held throughout, so no refile, rename or new revision moves or replaces the
    file while ExifTool writes it (core/shared/photo_files.py)."""
    with photo_files.held([pid]):
        return _write_locked(ctx, db, pid)


_UNSTABLE = (f"{_fields.PRIVATE}:Written", f"{_fields.PRIVATE}:DateDecidedAt")
"""Tags that say when they were written: left out when the tags written are compared with the database now."""


def _same_tags(a: dict[str, Any], b: dict[str, Any]) -> bool:
    return {k: v for k, v in a.items() if k not in _UNSTABLE} == {k: v for k, v in b.items() if k not in _UNSTABLE}


def _write_locked(ctx: RequestContext, db: Database, pid: int) -> bool:
    fields = db.query("SELECT field, queued_timestamp FROM PendingFileWrites WHERE photo_id = ?", (pid,))
    tags = db.query("SELECT id, origin, removed_timestamp FROM PhotoTags WHERE photo_id = ? AND written_to_file = 0",
                    (pid,))
    marks = db.query_one("SELECT changed_timestamp FROM PhotoMarks WHERE photo_id = ? AND written_to_file = 0", (pid,))
    kinds = [r["field"] for r in fields] + [("albums" if r["origin"] == "album" else "tags") for r in tags]
    if marks is not None:
        kinds.append("rating")
    if not kinds:
        return False
    row = _current_file(db, pid)
    if row is None and db.query_one("SELECT 1 FROM UniquePhotos WHERE photo_id = ?", (pid,)) is None:
        return False                                 # waiting for approval: written when it is approved
    if row is None:
        raise _FileFailed(ErrorCode.NOT_FOUND, "the photo has no file in the archive")
    if row["root_kind"] not in WRITABLE_ROOTS:
        raise _FileFailed(ErrorCode.CONFLICT, f"the file is on a {row['root_kind']} storage, not in the archive")
    media = db.query_one("SELECT media_kind FROM PhotoFields WHERE photo_id = ?", (pid,))
    media_kind = media["media_kind"] if media else "photo"
    sidecar = _pending.is_sidecar_video(media_kind, row["relative_path"])
    target_kind = _fields.Target(row["relative_path"], media_kind, sidecar)
    try:
        path = storage.resolve(db, row["root_id"], row["relative_path"])
        target = path.with_suffix(".xmp") if sidecar else path
        if not path.exists():
            raise _FileFailed(ErrorCode.NOT_FOUND, "the archive file is missing")
        if not os.access(target if target.exists() else path, os.W_OK):
            raise _FileFailed(ErrorCode.EXTERNAL_FAILED, "the file is read-only")   # the operator locked it
        if sidecar and not target.exists():
            target.write_text(_EMPTY_XMP, encoding="utf-8")
        if not sidecar:
            _leftover(path, row["file_hash"])         # a write stopped half way left ExifTool's temporary file
        # a turn alone has nothing to write into a HEIC (its turn stays in the archive, _fields._orientation)
        written: dict[str, Any] | None = None
        same, now = False, {}
        if not sidecar and heif.is_heif(row["relative_path"]) and set(kinds) <= {"orientation"}:
            new_hash = None
        else:
            [now] = exiftool.read_tags([target])
            if "Error" in now:
                raise _FileFailed(ErrorCode.EXTERNAL_FAILED, str(now["Error"]))
            written = _fields.build(db, pid, sorted(set(kinds)), target_kind, now)
            same = _fields.holds(now, written, kinds)      # nothing to add: the file is not written again
            if not same:
                exiftool.write_tags(target, written)
            new_hash = None if sidecar else _sha256(path)  # also when a stopped run wrote it and recorded nothing
    except ServiceError as e:
        raise _FileFailed(ErrorCode.EXTERNAL_FAILED, e.details.get("exiftool") or e.message) from e
    except OSError as e:
        raise _FileFailed(ErrorCode.EXTERNAL_FAILED, str(e)) from e

    def done(conn: Any) -> None:
        # The record as it is now, inside this transaction: a decision made while ExifTool wrote (a date,
        # a rating, a title...) changed the photo's rows after the file's tags were read. The revision is
        # made from the row as it is now, so no decision is lost; and what was written is compared with
        # the database now: when they differ, the pending rows stay, so the newer change is written later.
        fresh = conn.execute("SELECT u.*, s.kind AS root_kind FROM UniquePhotos u JOIN StorageRoots s "
                             "ON s.id = u.root_id WHERE u.file_hash = ?", (row["file_hash"],)).fetchone()
        if fresh is None or fresh["root_id"] != row["root_id"] or fresh["relative_path"] != row["relative_path"] \
                or conn.execute("SELECT 1 FROM UniquePhotos WHERE revised_photo = ?", (row["file_hash"],)).fetchone():
            raise ServiceError(ErrorCode.CONFLICT, "the file was moved or replaced while it was written; "
                                                   "its changes stay waiting")
        if written is None or _same_tags(written, _fields.build(db, pid, sorted(set(kinds)), target_kind, now)):
            _clear(conn)
        if new_hash and new_hash != row["file_hash"]:
            _record_revision(ctx, conn, fresh, new_hash, path.stat().st_size)
        if not same or (new_hash and new_hash != row["file_hash"]):
            audit_route.record_change(ctx, conn, "photo", pid, "written_to_file", None,
                                      {"kinds": sorted(set(kinds)), "sidecar": sidecar})

    def _clear(conn: Any) -> None:
        conn.executemany("DELETE FROM PendingFileWrites WHERE photo_id = ? AND field = ? AND queued_timestamp = ?",
                         [(pid, r["field"], r["queued_timestamp"]) for r in fields])
        conn.executemany("UPDATE PhotoTags SET written_to_file = 1 WHERE id = ? AND removed_timestamp IS ?",
                         [(r["id"], r["removed_timestamp"]) for r in tags])
        if marks is not None:
            conn.execute("UPDATE PhotoMarks SET written_to_file = 1 WHERE photo_id = ? AND changed_timestamp = ?",
                         (pid, marks["changed_timestamp"]))

    try:
        db.write(done)
    except ServiceError as e:
        raise _FileFailed(e.code, e.message) from e
    return True


def _record_revision(ctx: RequestContext, conn: Any, old: Any, new_hash: str, size: int) -> None:
    """The written file is a new revision of the photo (reason tag_write). No prior copy is kept,
    so the old row keeps its history but no longer has a file. old is the row read inside this
    transaction, so every column a decision changed while the file was written is carried over."""
    if conn.execute("SELECT 1 FROM UniquePhotos WHERE file_hash = ?", (new_hash,)).fetchone():
        raise ServiceError(ErrorCode.CONFLICT, "the written file matches another archive file")
    cols = [r[1] for r in conn.execute("PRAGMA table_info(UniquePhotos)")]
    new = {c: old[c] for c in cols}
    new.update(file_hash=new_hash, file_size=size, revised_photo=old["file_hash"], revision_reason="tag_write",
               revision_timestamp=utc_now())
    conn.execute(f"INSERT INTO UniquePhotos ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                 [new[c] for c in cols])
    conn.execute("UPDATE UniquePhotos SET root_id = NULL, relative_path = NULL WHERE file_hash = ?",
                 (old["file_hash"],))
    audit_route.record_change(ctx, conn, "photo", old["photo_id"], "file_hash", old["file_hash"], new_hash)


# -- the write log --------------------------------------------------------------

def list_runs(ctx: RequestContext, db: Database, cursor: str | None, page_size: int | None) -> Page[Any]:
    size = check_page_size(page_size)
    pos = decode_cursor(cursor)
    sql = ("SELECT j.id, j.state, j.params, j.started_timestamp, j.finished_timestamp, m.files_total, "
           "m.files_written, m.errors FROM Jobs j LEFT JOIN MarkWriteJobs m ON m.job_id = j.id "
           "WHERE j.type = ? AND j.user_id = ?")
    args: list[Any] = [JOB_TYPE, ctx.user_id]
    if pos:
        sql += " AND j.id < ?"
        args.append(int(pos["before"]))
    rows = db.query(sql + " ORDER BY j.id DESC LIMIT ?", [*args, size + 1])
    items = []
    for r in rows[:size]:
        params = json.loads(r["params"])
        items.append({"job_id": r["id"], "state": r["state"], "started": r["started_timestamp"],
                      "finished": r["finished_timestamp"], "scope": params["scope"],
                      "files_total": r["files_total"] if r["files_total"] is not None else len(params["photo_ids"]),
                      "files_written": r["files_written"] or 0, "errors": r["errors"] or 0})
    nxt = encode_cursor({"before": rows[size - 1]["id"]}) if len(rows) > size else ""
    return {"items": items, "next_cursor": nxt}


def list_errors(ctx: RequestContext, db: Database, job_id: Any, cursor: str | None,
                page_size: int | None) -> Page[Any]:
    size = check_page_size(page_size)
    job = db.query_one("SELECT result, checkpoint FROM Jobs WHERE id = ? AND type = ? AND user_id = ?",
                       (job_id, JOB_TYPE, ctx.user_id))
    if job is None:
        raise not_found("write job", job_id)
    source = json.loads(job["result"] or job["checkpoint"] or "{}")
    failed = source.get("failed", [])
    start = int((decode_cursor(cursor) or {}).get("i", 0))
    chunk = failed[start:start + size]
    names = {r["photo_id"]: _pending.file_name(r["relative_path"] or r["file_name"]) for r in db.query(
        f"SELECT photo_id, relative_path, file_name FROM UniquePhotos WHERE photo_id IN "
        f"({','.join('?' * len(chunk))}) ORDER BY relative_path IS NULL DESC", [f["id"] for f in chunk])} if chunk else {}
    items = [{"photo_id": f["id"], "file_name": names.get(f["id"], ""), "code": f["code"], "reason": f["reason"]}
             for f in chunk]
    nxt = encode_cursor({"i": start + size}) if start + size < len(failed) else ""
    return {"items": items, "next_cursor": nxt, "total": len(failed)}
