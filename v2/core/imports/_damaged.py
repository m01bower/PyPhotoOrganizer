"""Damaged files on the photo itself (CC-103): Needs review › Damaged files.

What: sync() gives every photo or video whose kept file was copied as it is although part of it is damaged
(ImportStaging.read_error one of damage.FILE_DAMAGE) the PhotoIssues row 'damaged_file', its words as detail.
keep() answers it: Keep (stop asking) takes the row away, recorded through the audit route (ChangeLog field
'damaged_file'); keep(..., False) asks again (its Undo).
Why: the import record said so, the photo did not: opened in the archive, a cut-off video looked whole.
Outcome: sync runs after each import session and once at every engine start, which also brings in the photos
imported before CC-103. It never asks again about a photo the owner answered (any ChangeLog row of that field),
nor about a photo in the delete vault.
"""
from __future__ import annotations

import logging
import sqlite3
from typing import Any

from core.contracts.context import RequestContext
from core.contracts.errors import invalid
from core.contracts.shapes import BatchResult, Failure
from core.db.connection import utc_now
from core.shared import damage, runtime
from core.shared.audit_route import record_change

_log = logging.getLogger(__name__)
ISSUE = damage.ISSUE
FIELD = "damaged_file"


def _answered(pid: str) -> str:
    return (f"EXISTS (SELECT 1 FROM ChangeLog c WHERE c.target_type = 'photo' AND c.target_id = CAST({pid} AS TEXT) "
            f"AND c.field = '{FIELD}')")


def sync(conn: sqlite3.Connection, session_id: str | None = None) -> int:
    """Add the missing 'damaged_file' rows (of one session's photos, or all). Returns how many were added."""
    marks = ", ".join("?" * len(damage.FILE_DAMAGE))
    only = "AND s.session_id = ?" if session_id else ""
    rows = conn.execute(
        f"SELECT DISTINCT s.photo_id FROM ImportStaging s WHERE s.read_error IN ({marks}) AND s.is_kept = 1 "
        f"AND s.photo_id IS NOT NULL {only} "
        f"AND EXISTS (SELECT 1 FROM PhotoFields f WHERE f.photo_id = s.photo_id) "
        f"AND NOT EXISTS (SELECT 1 FROM PhotoIssues i WHERE i.photo_id = s.photo_id AND i.issue = '{ISSUE}') "
        f"AND NOT {_answered('s.photo_id')}",
        (*damage.FILE_DAMAGE, *([session_id] if session_id else []))).fetchall()
    now = utc_now()
    for (pid,) in rows:
        words = conn.execute(f"SELECT {damage.file_damage_sql('?')}", (pid,)).fetchone()[0]
        if words:
            conn.execute("INSERT OR IGNORE INTO PhotoIssues (photo_id, issue, detail, created_timestamp) "
                         "VALUES (?, ?, ?, ?)", (pid, ISSUE, words, now))
    return len(rows)


def sync_session(session_id: str) -> None:
    """After an import session: its damaged files are asked about in Needs review."""
    runtime.db().write(lambda conn: sync(conn, session_id))


def sync_at_start() -> None:
    """At engine start (and so for photos imported before CC-103); a failure is logged, never stops the engine."""
    if runtime.uses_standin("imports"):
        return
    try:
        added = runtime.db().write(sync)
        if added:
            _log.info("Damaged files: %d photos now asked about in Needs review (CC-103)", added)
    except Exception:  # noqa: BLE001 - start-up goes on; the next start tries again
        _log.exception("finding the damaged files failed")


def keep(ctx: RequestContext, photo_ids: Any, keep: Any = True) -> BatchResult:
    """Keep (stop asking), or with keep False ask again. Per photo: NOT_FOUND when it is not a damaged file."""
    if not isinstance(photo_ids, list) or not photo_ids or \
            any(not isinstance(i, int) or isinstance(i, bool) for i in photo_ids):
        raise invalid("photo_ids", "a list of photo IDs is needed")
    if not isinstance(keep, bool):
        raise invalid("kept", "must be true or false")
    ids = list(dict.fromkeys(photo_ids))

    def write(conn: sqlite3.Connection) -> BatchResult:
        changed, failed = 0, []
        now = utc_now()
        for pid in ids:
            words = conn.execute(f"SELECT {damage.file_damage_sql('?')}", (pid,)).fetchone()[0]
            if not words:
                failed.append(Failure(id=pid, code="NOT_FOUND", reason="this photo's file is not damaged"))
                continue
            asked = conn.execute("SELECT 1 FROM PhotoIssues WHERE photo_id = ? AND issue = ?", (pid, ISSUE)).fetchone()
            if keep and asked:
                conn.execute("DELETE FROM PhotoIssues WHERE photo_id = ? AND issue = ?", (pid, ISSUE))
                record_change(ctx, conn, "photo", pid, FIELD, words, None)
                changed += 1
            elif not keep and not asked:
                conn.execute("INSERT INTO PhotoIssues (photo_id, issue, detail, created_timestamp) VALUES (?,?,?,?)",
                             (pid, ISSUE, words, now))
                record_change(ctx, conn, "photo", pid, FIELD, None, words)
                changed += 1
        return {"changed": changed, "failed": failed}
    result: BatchResult = runtime.db().write(write)
    return result
