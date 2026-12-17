"""After the copy: read every archive file as 3.0's import would (CC-014).

What: the migration job's last step. It lists every archive file (each version of each photo
outside the delete vault) in an import session of its own, then drives the import's own steps
on it: imports.run_read_step reads each file where it is in the archive (only reads it) on the
shared worker pool, dates.run_score_step scores the dates found under 3.0's rules, and
archive.run_reread_step fills camera, size and the other searchable fields and sends photos to
Needs review exactly as an import would (level 2 or worse), plus those whose 3.0 date differs
from the date folder they are filed under, keeping every date the operator corrected or accepted.
No file is moved: a review decision moves it.
Why: 2.x stored no camera, size or date evidence, so without this 3.0 cannot filter by camera,
judge quality or rescore dates. The archive is only read: nothing moves, nothing is written.
Outcome: the session's files end at step 'filed' (or 'failed' with a problem); the job's result
is the migration report with its archive_read counts. A paused or restarted job carries on from
its checkpoint: each phase picks files up by ImportStaging.step.

The session's rows keep the place each photo was first found (2.x source_path, history) for its
file name and folder dates; a version with none takes its photo's first version's place, and a
photo with none at all gets its file name only, so the archive's own date folders (made from 2.x's
date) are never read as evidence. The session is named "Archive read after migration" and has no
job (so a new migration may still replace this one).
"""
from __future__ import annotations

import json
import os
import sqlite3
from typing import Any

import core.archive.service as archive
from core.contracts.shapes import StepProgress
import core.dates.service as dates
from core.db.connection import BATCH_SIZE, utc_now
import core.imports.service as imports
from core.migration import _report, _rows
from core.shared import audit_route, runtime, workers
from core.shared.jobs import JobHandle

STEP = "archive"
SESSION_NAME = "Archive read after migration"
LABELS = {"read": "Reading the archive's files", "score": "Judging the dates",
          "fill": "Filling in camera, size and dates"}
FILED_ELSEWHERE = "filed under a different date"
"""archive.run_reread_step's review reason for a photo whose 3.0 date is not its date folder's."""


class Stalled(RuntimeError):
    """A step reported files remaining but moved none on."""


def session_id(job_id: int) -> str:
    return f"migration-{job_id}"


def worker_count() -> int:
    """Half the cores, as the import's Normal speed."""
    return max(1, (os.cpu_count() or 2) // 2)


# --- list ------------------------------------------------------------------------------------

def _list(sid: str) -> None:
    """The session and one 'found' row per archive file, in one transaction."""
    db = runtime.db()
    rows = db.query(
        "SELECT u.file_hash, u.photo_id, u.root_id, u.relative_path, u.source_path, u.file_size, u.content_hash, "
        "u.storage_type, u.revised_photo, EXISTS (SELECT 1 FROM UniquePhotos v WHERE v.revised_photo = u.file_hash) "
        "AS replaced FROM UniquePhotos u WHERE u.root_id IS NOT NULL AND u.relative_path IS NOT NULL "
        "AND NOT EXISTS (SELECT 1 FROM DeletedFiles d WHERE d.file_hash = u.file_hash AND COALESCE(d.is_restored, 0) = 0) "
        "ORDER BY u.photo_id, u.rowid")
    first = {r["photo_id"]: r["source_path"] for r in rows if r["revised_photo"] is None and r["source_path"]}
    now = utc_now()

    def write(conn: sqlite3.Connection) -> None:
        conn.execute("DELETE FROM ImportStaging WHERE session_id = ?", (sid,))
        conn.execute("INSERT OR REPLACE INTO ImportSession (session_id, start_timestamp, status, source_directories, "
                     "source_device, review_before_archive, originals_mode, import_speed, skip_videos, notes) "
                     "VALUES (?, ?, 'running', ?, ?, 0, 'copy', 'normal', 0, ?)",
                     (sid, now, json.dumps(sorted({r["root_id"] for r in rows})), SESSION_NAME,
                      "the archive's files, read where they are after the migration (CC-014)"))
        for r in rows:
            found_at = r["source_path"] or first.get(r["photo_id"]) or r["relative_path"].rsplit("/", 1)[-1]
            kept = not r["replaced"]
            conn.execute(
                "INSERT INTO ImportStaging (session_id, source_path, source_root_id, source_relative_path, "
                "original_filename, media_kind, file_size, file_hash, content_hash, group_key, photo_id, is_kept, "
                "keep_reason, status, status_timestamp, step) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?, 'Staged', ?, 'found')",
                (sid, found_at, r["root_id"], r["relative_path"], _rows.norm(found_at).rsplit("/", 1)[-1],
                 _rows.media_kind(r["relative_path"], r["storage_type"]), r["file_size"], r["file_hash"],
                 r["content_hash"], r["file_hash"], r["photo_id"], int(kept), "only_copy" if kept else None, now))
    db.write(write)


# --- the steps -------------------------------------------------------------------------------

def _drive(h: JobHandle, label: str, call: Any, before: int, total: int) -> bool:
    """Call a step until nothing remains. False when asked to stop."""
    done = before
    while True:
        p: StepProgress = call()
        done += p["done"] + len(p["failed"])
        h.progress(min(done, total), total, label)
        if p["remaining"] == 0:
            return True
        if p["done"] == 0 and not p["failed"]:
            raise Stalled(f"{label}: {p['remaining']} files left but none moved on")
        if h.should_stop():
            return False


def _count(sid: str, where: str = "1") -> int:
    return int(runtime.db().query_one(f"SELECT COUNT(*) FROM ImportStaging WHERE session_id = ? AND {where}",
                                      (sid,))[0])


def _summary(sid: str, review_from: int) -> dict[str, Any]:
    db = runtime.db()
    kept = "SELECT photo_id FROM ImportStaging WHERE session_id = ? AND is_kept = 1 AND step = 'filed'"
    fields = db.query_one(
        "SELECT SUM(camera_make IS NOT NULL OR camera_model IS NOT NULL), SUM(width IS NOT NULL AND height IS NOT NULL) "
        f"FROM PhotoFields WHERE photo_id IN ({kept})", (sid,))
    levels = dict(db.query(
        f"SELECT u.date_level, COUNT(DISTINCT u.photo_id) FROM UniquePhotos u JOIN ImportStaging s "
        f"ON s.file_hash = u.file_hash AND s.session_id = ? AND s.is_kept = 1 AND s.step = 'filed' GROUP BY u.date_level",
        (sid,)))
    return {"files": _count(sid), "failed": _count(sid, "step = 'failed'"),
            "with_camera": int(fields[0] or 0), "with_size": int(fields[1] or 0),
            "levels": [int(levels.get(n, 0)) for n in range(1, 6)],
            "to_review": int(db.query_one(f"SELECT COUNT(DISTINCT photo_id) FROM UnreliableDates WHERE id > ? "
                                          f"AND photo_id IN ({kept})", (review_from, sid))[0]),
            "filed_elsewhere": int(db.query_one(f"SELECT COUNT(DISTINCT photo_id) FROM UnreliableDates WHERE id > ? "
                                                f"AND flag_reason = ? AND photo_id IN ({kept})",
                                                (review_from, FILED_ELSEWHERE, sid))[0]),
            "kept_dates": int(levels.get(None, 0))}


def run(h: JobHandle) -> dict[str, Any] | None:
    """Carry the step on from the checkpoint; the report with archive_read, or None when stopped."""
    db, ctx = runtime.db(), h.ctx
    sid = session_id(h.job_id)
    cp: dict[str, Any] = dict(h.checkpoint or {})
    cp.setdefault("phase", "list")

    def phase(name: str, **more: Any) -> None:
        cp.update(phase=name, **more)
        h.save_checkpoint(cp)

    if cp["phase"] == "list":
        h.progress(0, None, LABELS["read"])
        _list(sid)
        phase("read", review_from=int(db.query_one("SELECT COALESCE(MAX(id), 0) FROM UnreliableDates")[0]))
    total = _count(sid)
    if cp["phase"] == "read":
        with workers.pool(worker_count(), "migration-read"):
            if not _drive(h, LABELS["read"], lambda: imports.run_read_step(ctx, sid, BATCH_SIZE * workers.size()),
                          total - _count(sid, "step = 'found'"), total):
                return None
        phase("group")
    if cp["phase"] == "group":      # every file is its own photo's copy: step 4 is already known
        db.write(lambda c: c.execute("UPDATE ImportStaging SET step = 'grouped' WHERE session_id = ? AND step = 'read'",
                                     (sid,)))
        phase("score")
    if cp["phase"] == "score":
        if not _drive(h, LABELS["score"], lambda: dates.run_score_step(ctx, sid, BATCH_SIZE),
                      _count(sid, "step IN ('scored', 'filed', 'failed')"), total):
            return None
        phase("fill")
    if cp["phase"] == "fill":
        if not _drive(h, LABELS["fill"], lambda: archive.run_reread_step(ctx, sid, BATCH_SIZE),
                      _count(sid, "step IN ('filed', 'failed')"), total):
            return None
        summary = _summary(sid, cp["review_from"])

        def finish(conn: sqlite3.Connection) -> None:
            conn.execute("UPDATE ImportSession SET status = 'finished', end_timestamp = ?, total_files_scanned = ?, "
                         "total_errors = ? WHERE session_id = ?", (utc_now(), summary["files"], summary["failed"], sid))
            audit_route.record_change(ctx, conn, "job", h.job_id, "archive_read", None, summary)
        db.write(finish)
        _report.add_archive_read(h.job_id, summary)
        phase("done", archive_read=summary)
    return {**cp["report"], "archive_read": cp["archive_read"]}
