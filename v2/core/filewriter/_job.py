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
from pathlib import Path
from typing import Any

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, not_found
from core.contracts.paging import check_page_size, decode_cursor, encode_cursor
from core.contracts.shapes import Page
from core.db.connection import Database, utc_now
from core.filewriter import _fields, _pending
from core.shared import audit_route, exiftool, runtime, storage

JOB_TYPE = "write_to_files"
BATCH = 100
ACTIVE = ("queued", "running", "paused", "cancelling")
EXIFTOOL_HOME = str(Path(__file__).with_name("exiftool_home"))
WRITABLE_ROOTS = ("archive", "video")

_start_lock = threading.Lock()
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


def start(ctx: RequestContext, db: Database, scope: dict[str, Any], photo_ids: list[int]) -> int:
    """Submit a write job for these pending photos. CONFLICT while another write job is active."""
    if not exiftool.available():
        raise ServiceError(ErrorCode.PRECONDITION_FAILED, "ExifTool is not installed")
    ensure_registered()
    with _start_lock:
        active = db.query_one(f"SELECT id FROM Jobs WHERE type = ? AND state IN ({','.join('?' * len(ACTIVE))})",
                              (JOB_TYPE, *ACTIVE))
        if active is not None:
            raise ServiceError(ErrorCode.CONFLICT, "a write to files is already running", {"job_id": active["id"]})
        clean = {k: scope[k] for k in ("kind", "photo_ids", "filter_id") if k in scope}
        return runtime.jobs().submit(ctx, JOB_TYPE, {"scope": clean, "photo_ids": photo_ids})


# -- the job ------------------------------------------------------------------

def _run(handle: Any) -> dict[str, Any]:
    db = runtime.db()
    ids: list[int] = handle.params["photo_ids"]
    scope = handle.params["scope"]
    cp = handle.checkpoint or {"done": 0, "written": 0, "failed": []}
    _use_private_namespace()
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


def _use_private_namespace() -> None:
    """ExifTool learns the private XMP section from the config file in EXIFTOOL_HOME; restart this
    thread's ExifTool so it has read it."""
    os.environ["EXIFTOOL_HOME"] = EXIFTOOL_HOME
    exiftool.close()


def _log(db: Database, job_id: int, cp: dict[str, Any], status: str, finished: bool = False) -> None:
    db.write(lambda c: c.execute(
        "UPDATE MarkWriteJobs SET files_written = ?, errors = ?, status = ?, finished = ? WHERE job_id = ?",
        (cp["written"], len(cp["failed"]), status, utc_now() if finished else None, job_id)))


def _current_file(db: Database, pid: int) -> Any:
    return db.query_one(
        "SELECT u.*, s.kind AS root_kind FROM UniquePhotos u JOIN StorageRoots s ON s.id = u.root_id "
        "WHERE u.photo_id = ? AND u.relative_path IS NOT NULL "
        "AND NOT EXISTS (SELECT 1 FROM UniquePhotos r WHERE r.revised_photo = u.file_hash)", (pid,))


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _write_photo(ctx: RequestContext, db: Database, pid: int) -> bool:
    """Write one photo's pending fields. False when nothing is pending any more."""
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
    if row is None:
        raise _FileFailed(ErrorCode.NOT_FOUND, "the photo has no file in the archive yet")
    if row["root_kind"] not in WRITABLE_ROOTS:
        raise _FileFailed(ErrorCode.CONFLICT, f"the file is on a {row['root_kind']} storage, not in the archive")
    media = db.query_one("SELECT media_kind FROM PhotoFields WHERE photo_id = ?", (pid,))
    media_kind = media["media_kind"] if media else "photo"
    sidecar = _pending.is_sidecar_video(media_kind, row["relative_path"])
    try:
        path = storage.resolve(db, row["root_id"], row["relative_path"])
        target = path.with_suffix(".xmp") if sidecar else path
        if not path.exists():
            raise _FileFailed(ErrorCode.NOT_FOUND, "the archive file is missing")
        if not os.access(target if target.exists() else path, os.W_OK):
            raise _FileFailed(ErrorCode.EXTERNAL_FAILED, "the file is read-only")   # the operator locked it
        if sidecar and not target.exists():
            target.write_text(_EMPTY_XMP, encoding="utf-8")
        exiftool.write_tags(target, _fields.build(db, pid, sorted(set(kinds)),
                                                  _fields.Target(row["relative_path"], media_kind, sidecar)))
        new_hash = None if sidecar else _sha256(path)
    except ServiceError as e:
        raise _FileFailed(ErrorCode.EXTERNAL_FAILED, e.details.get("exiftool") or e.message) from e
    except OSError as e:
        raise _FileFailed(ErrorCode.EXTERNAL_FAILED, str(e)) from e

    def done(conn: Any) -> None:
        conn.executemany("DELETE FROM PendingFileWrites WHERE photo_id = ? AND field = ? AND queued_timestamp = ?",
                         [(pid, r["field"], r["queued_timestamp"]) for r in fields])
        conn.executemany("UPDATE PhotoTags SET written_to_file = 1 WHERE id = ? AND removed_timestamp IS ?",
                         [(r["id"], r["removed_timestamp"]) for r in tags])
        if marks is not None:
            conn.execute("UPDATE PhotoMarks SET written_to_file = 1 WHERE photo_id = ? AND changed_timestamp = ?",
                         (pid, marks["changed_timestamp"]))
        if new_hash and new_hash != row["file_hash"]:
            _record_revision(ctx, conn, row, new_hash, path.stat().st_size)
        audit_route.record_change(ctx, conn, "photo", pid, "written_to_file", None,
                                  {"kinds": sorted(set(kinds)), "sidecar": sidecar})

    try:
        db.write(done)
    except ServiceError as e:
        raise _FileFailed(e.code, e.message) from e
    return True


def _record_revision(ctx: RequestContext, conn: Any, old: Any, new_hash: str, size: int) -> None:
    """The written file is a new revision of the photo (reason tag_write). No prior copy is kept,
    so the old row keeps its history but no longer has a file."""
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
