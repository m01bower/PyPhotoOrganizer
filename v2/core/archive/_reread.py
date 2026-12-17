"""Files read again where they already are in the archive (CC-012: after a migration from 2.x).

What: run_reread_step takes a session's 'scored' rows whose file_hash is in UniquePhotos. The
current version of each photo fills the photo's empty PhotoFields from what was read and takes the
date score, level and precision of its scoring; a photo at level 3 or worse, with no date found or
with a date before 1900 gets a Needs review row, as filing makes one. A photo whose date the
operator corrected or accepted keeps its date, score and review rows.
Why: a migrated archive has no camera, size or date evidence; reading its files gives 3.0 what its
own import would know, without moving or changing a file.
Outcome: rows move to step 'filed', status Archived; a file not in UniquePhotos fails (NOT_FOUND).

Tables written (as filing writes them, C5): PhotoFields (empty values only; title and caption only
while empty), UniquePhotos date_score/date_level/date_precision, UnreliableDates (new Pending rows,
and the score and suggestion of the photo's Pending rows), ImportStaging status and step.
"""
from __future__ import annotations

import sqlite3
from typing import Any

from core.archive import _records
from core.archive._filing import _set_filed, session_row
from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode
from core.contracts.shapes import Failure, StepProgress
from core.shared import runtime

FIELDS = ("camera_make", "camera_model", "lens", "width", "height", "software", "duration_seconds",
          "taken_utc_offset", "title", "caption")
OPERATOR_REVISIONS = ("date_correction", "manual_correction", "exif_edit")
"""2.x revision reasons that protect an operator's edit (its metadata upgrades never replace them)."""


def operator_dated(conn: sqlite3.Connection, photo_id: int) -> bool:
    """The operator corrected or accepted the photo's date (2.x correction, a review decision, or a date
    the operator gave); such a date is never replaced."""
    return conn.execute(
        "SELECT 1 FROM UnreliableDates WHERE photo_id = ? AND review_status != 'Pending' UNION ALL "
        "SELECT 1 FROM UniquePhotos WHERE photo_id = ? AND (date_source = 'operator' OR date_score = 100 "
        f"OR revision_reason IN ({','.join('?' * len(OPERATOR_REVISIONS))})) LIMIT 1",
        (photo_id, photo_id, *OPERATOR_REVISIONS)).fetchone() is not None


def needs_review(row: Any) -> bool:
    value, level = row["suggested_date"], row["date_level"]
    return not value or level is None or level >= 3 or value[:4] < "1900"


def _fill_fields(conn: sqlite3.Connection, row: Any) -> None:
    found = _records.fields(conn, row)
    sets = ", ".join(f"{c} = COALESCE({c}, ?)" for c in FIELDS)
    values = [found[c] for c in FIELDS]
    conn.execute(f"UPDATE PhotoFields SET {sets}, orientation = CASE WHEN orientation = 1 THEN ? ELSE orientation "
                 "END WHERE photo_id = ?", (*values, found["orientation"], row["photo_id"]))


def _set_date(conn: sqlite3.Connection, row: Any, archived: Any) -> bool:
    """The photo's score and its Needs review row. True when a new review row was made."""
    pid = row["photo_id"]
    conn.execute("UPDATE UniquePhotos SET date_score = ?, date_level = ?, date_precision = ? WHERE photo_id = ?",
                 (row["date_score"], row["date_level"], row["date_precision"], pid))
    pending = conn.execute("UPDATE UnreliableDates SET date_score = ?, date_level = ?, suggested_date = ?, "
                           "suggested_precision = ?, suggested_is_limit = ? WHERE photo_id = ? "
                           "AND review_status = 'Pending'",
                           (row["date_score"], row["date_level"], row["suggested_date"], row["date_precision"],
                            row["date_is_limit"], pid)).rowcount
    if pending or not needs_review(row):
        return False
    _records.add_review_row(conn, row, archived["root_id"], archived["relative_path"], archived["create_datetime"],
                            _records.date_family(conn, row), _records.flag_reason(row))
    return True


def reread_step(ctx: RequestContext, session_id: str, limit: int) -> StepProgress:
    session_row(session_id)
    db = runtime.db()
    rows = db.query("SELECT * FROM ImportStaging WHERE session_id = ? AND step = 'scored' ORDER BY id LIMIT ?",
                    (session_id, max(1, int(limit))))
    failed: list[Failure] = []

    def write(conn: sqlite3.Connection) -> None:
        for row in rows:
            archived = conn.execute("SELECT root_id, relative_path, create_datetime FROM UniquePhotos "
                                    "WHERE file_hash = ? AND photo_id = ?", (row["file_hash"], row["photo_id"])).fetchone()
            if archived is None:
                reason = "the file is not in the archive"
                conn.execute("UPDATE ImportStaging SET step = 'failed', problem = ? WHERE id = ?", (reason, row["id"]))
                failed.append({"id": row["id"], "code": str(ErrorCode.NOT_FOUND), "reason": reason})
                continue
            if row["file_hash"] == _records.current_hash(conn, row["photo_id"]):
                _fill_fields(conn, row)
                if row["date_level"] is not None and not operator_dated(conn, row["photo_id"]):
                    _set_date(conn, row, archived)
            _set_filed(conn, row["id"], "Archived")
    db.write(write)
    remaining = db.query_one("SELECT COUNT(*) FROM ImportStaging WHERE session_id = ? AND step = 'scored'",
                             (session_id,))[0]
    return {"done": len(rows) - len(failed), "remaining": remaining, "failed": failed}
