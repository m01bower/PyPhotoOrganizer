"""Small pictures the import kept, asked about in Needs review (CC-101; Spec 3, Step 3).

What: a picture whose long side is from the photo filter's min_long_side (400) up to its ask_long_side
(800) is not left out: the filter step logs it ('kept_small') and, once the copy group gives it a new
photo ID, this module raises PhotoIssues 'small_picture' (C2's own issue kind) with its size. The owner
answers in Needs review: keep it (set_small_pictures_kept clears the question) or delete it, through the
usual delete flow (Red X, then the delete vault).
Why: the old width-and-height rule silently left out real photos (28 tall iPhone pictures); only clear
thumbnails and icons are left out now, and the owner decides about the rest.
Outcome: one question per new small photo. A copy of a photo already in the archive, or a copy this
library exported (CC-080), is never asked about: the photo it is filed with is not small.
"""
from __future__ import annotations

import sqlite3
from typing import Any

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, invalid
from core.contracts.shapes import BatchResult, Failure
from core.db.connection import Database, utc_now
from core.shared.audit_route import record_change

ISSUE = "small_picture"
OPERATION = "kept_small"
MAX_IDS = 10_000


def _size_words(details: str | None) -> str | None:
    """"W:640xH:480" as "640 × 480 pixels"."""
    if not details or not details.startswith("W:"):
        return None
    w, _, h = details[2:].partition("xH:")
    return f"{w} × {h} pixels" if w.isdigit() and h.isdigit() else None


def flag(conn: sqlite3.Connection, session_id: str, row: sqlite3.Row, photo_id: int) -> None:
    """Raise the question for a new photo whose file the filter step kept as small."""
    log = conn.execute("SELECT filter_details FROM FileProcessingLog WHERE session_id = ? AND source_path = ? "
                       "AND operation = ? ORDER BY id DESC LIMIT 1",
                       (session_id, row["source_path"], OPERATION)).fetchone()
    if log is None:
        return
    size = _size_words(log[0])
    detail = (f"A small picture ({size}). " if size else "A small picture. ") + \
        "It may be a thumbnail or a copy sent by a messaging app."
    conn.execute("INSERT INTO PhotoIssues (photo_id, issue, detail, created_timestamp) VALUES (?, ?, ?, ?) "
                 "ON CONFLICT (photo_id, issue) DO NOTHING", (photo_id, ISSUE, detail, utc_now()))


def keep(ctx: RequestContext, db: Database, photo_ids: Any) -> BatchResult:
    """set_small_pictures_kept: the owner keeps these small pictures; the question goes and is recorded."""
    if not isinstance(photo_ids, list) or not photo_ids:
        raise invalid("photo_ids", "at least one photo is needed")
    if len(photo_ids) > MAX_IDS:
        raise invalid("photo_ids", f"at most {MAX_IDS} photos per call")
    ids = list(dict.fromkeys(photo_ids))

    def write(conn: sqlite3.Connection) -> BatchResult:
        failed: list[Failure] = []
        changed = 0
        for pid in ids:
            if not isinstance(pid, int) or isinstance(pid, bool) or conn.execute(
                    "SELECT 1 FROM PhotoIssues WHERE photo_id = ? AND issue = ?", (pid, ISSUE)).fetchone() is None:
                failed.append({"id": pid, "code": str(ErrorCode.NOT_FOUND),
                               "reason": "this photo has no question about being small"})
                continue
            conn.execute("DELETE FROM PhotoIssues WHERE photo_id = ? AND issue = ?", (pid, ISSUE))
            record_change(ctx, conn, "photo", pid, "issue:small_picture", "asked", "kept")
            changed += 1
        return {"changed": changed, "failed": failed}

    return db.write(write)
