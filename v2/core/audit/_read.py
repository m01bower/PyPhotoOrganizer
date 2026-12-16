"""Reading the audit: changes and the per-file import log (Spec 3, Change audit).

What: list and get ChangeLog entries with filters and keyset paging, and list
the FileProcessingLog rows of files that did not become photos.
Why: the audit is read in one place, limited to who is asking.
Outcome: plain Change and ImportLogRow shapes; ChangeLog is never written here.
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING, Any, get_args

from core.contracts.context import RequestContext, Source
from core.contracts.errors import invalid, not_found
from core.contracts.paging import check_page_size, decode_cursor, encode_cursor
from core.contracts.shapes import Page
from core.shared import runtime

if TYPE_CHECKING:
    from core.audit.service import Change, ImportLogRow

OUTCOMES = ("duplicate", "filtered", "skipped", "error")

# Today's and version 2's FileProcessingLog operation and status values, sorted into the four
# outcomes. Rows of files that became photos (copy, move, kept_by_camera, upgrades) have none.
OUTCOME_SQL = """CASE
    WHEN status IN ('error', 'failed') OR operation = 'error' THEN 'error'
    WHEN operation IN ('duplicate', 'duplicate detected', 'content_duplicate_detected',
                       'video_content_duplicate_detected') OR status IN ('duplicate', 'video_content_duplicate')
         THEN 'duplicate'
    WHEN operation IN ('filtered', 'skip_filtered') THEN 'filtered'
    WHEN operation = 'skipped' OR status = 'skipped' THEN 'skipped'
END"""


def parse_day(value: Any, name: str) -> date:
    """An ISO 8601 day (or the day of an ISO 8601 time), or INVALID_INPUT."""
    if isinstance(value, str):
        try:
            return date.fromisoformat(value)
        except ValueError:
            try:
                return datetime.fromisoformat(value.replace("Z", "+00:00")).date()
            except ValueError:
                pass
    raise invalid(name, "must be an ISO 8601 date such as 2024-01-01")


def _cursor(cursor: str | None, *keys: str) -> dict[str, Any] | None:
    pos = decode_cursor(cursor)
    if pos is not None and any(k not in pos for k in keys):
        raise invalid("cursor", "the page cursor is not valid")
    return pos


def _change(row: Any) -> Change:
    return {"change_id": row["id"], "when": row["changed_timestamp"], "user_id": row["user_id"],
            "source": row["source"], "request_id": row["request_id"], "job_id": row["job_id"],
            "target_type": row["target_type"], "target_id": row["target_id"], "field": row["field"],
            "old_value": json.loads(row["old_value"]) if row["old_value"] is not None else None,
            "new_value": json.loads(row["new_value"]) if row["new_value"] is not None else None,
            "undoes_change_id": row["undoes_change_id"]}


def list_changes(ctx: RequestContext, photo_id: int | None, album_id: int | None, field: str | None,
                 source: Source | None, date_from: str | None, date_to: str | None, cursor: str | None,
                 page_size: int | None) -> Page[Change]:
    if photo_id is not None and album_id is not None:
        raise invalid("album_id", "filter by a photo or an album, not both")
    if source is not None and source not in get_args(Source):
        raise invalid("source", "unknown source")
    start = parse_day(date_from, "date_from") if date_from is not None else None
    end = parse_day(date_to, "date_to") if date_to is not None else None
    if start and end and start > end:
        raise invalid("date_from", "must not be after date_to")
    size = check_page_size(page_size)
    pos = _cursor(cursor, "t", "i")

    where, args = ["user_id = ?"], [ctx.user_id]
    for target, value in (("photo", photo_id), ("album", album_id)):
        if value is not None:
            where.append("target_type = ? AND target_id = ?")
            args += [target, str(value)]
    if field:
        where.append("field = ?"); args.append(field)
    if source:
        where.append("source = ?"); args.append(source)
    if start:
        where.append("changed_timestamp >= ?"); args.append(start.isoformat())
    if end:
        where.append("changed_timestamp < ?"); args.append((end + timedelta(days=1)).isoformat())
    db = runtime.db()
    total = db.query_one(f"SELECT COUNT(*) FROM ChangeLog WHERE {' AND '.join(where)}", args)[0]
    if pos:
        where.append("(changed_timestamp, id) < (?, ?)")
        args += [pos["t"], pos["i"]]
    rows = db.query(f"SELECT * FROM ChangeLog WHERE {' AND '.join(where)} "
                    "ORDER BY changed_timestamp DESC, id DESC LIMIT ?", [*args, size + 1])
    last = rows[size - 1] if len(rows) > size else None
    return {"items": [_change(r) for r in rows[:size]], "total": total,
            "next_cursor": encode_cursor({"t": last["changed_timestamp"], "i": last["id"]}) if last else ""}


def get_change(ctx: RequestContext, change_id: int) -> Change:
    row = runtime.db().query_one("SELECT * FROM ChangeLog WHERE id = ? AND user_id = ?", (change_id, ctx.user_id))
    if row is None:
        raise not_found("change", change_id)
    return _change(row)


def _split(path: str) -> tuple[str, str]:
    folder, _, name = path.replace("\\", "/").rpartition("/")
    return folder, name


def _log_row(row: Any) -> ImportLogRow:
    folder, name = _split(row["source_path"])
    reason = row["error_message"] if row["outcome"] == "error" else \
        row["filter_details"] or row["filter_reason"]
    return {"log_id": row["id"], "session_id": row["session_id"], "file_name": name, "folder": folder,
            "outcome": row["outcome"], "reason": reason, "duplicate_of_photo_id": row["dup_photo"],
            "when": row["process_timestamp"]}


def list_import_log(ctx: RequestContext, session_id: str, outcome: str | None, cursor: str | None,
                    page_size: int | None) -> Page[ImportLogRow]:
    db = runtime.db()
    if db.query_one("SELECT 1 FROM ImportSession WHERE session_id = ?", (session_id,)) is None:
        raise not_found("import", session_id)
    if outcome is not None and outcome not in OUTCOMES:
        raise invalid("outcome", f"must be one of {', '.join(OUTCOMES)}")
    size = check_page_size(page_size)
    pos = _cursor(cursor, "i")
    inner = (f"SELECT l.*, {OUTCOME_SQL} AS outcome, "
             "(SELECT u.photo_id FROM UniquePhotos u WHERE u.file_hash = "
             " COALESCE(l.duplicate_of_hash, l.content_duplicate_of_hash, l.video_content_duplicate_of_hash)) "
             "AS dup_photo FROM FileProcessingLog l WHERE l.session_id = ?")
    where, args = ["outcome IS NOT NULL"], [session_id]
    if outcome:
        where.append("outcome = ?"); args.append(outcome)
    total = db.query_one(f"SELECT COUNT(*) FROM ({inner}) WHERE {' AND '.join(where)}", args)[0]
    if pos:
        where.append("id > ?"); args.append(pos["i"])
    rows = db.query(f"SELECT * FROM ({inner}) WHERE {' AND '.join(where)} ORDER BY id LIMIT ?", [*args, size + 1])
    nxt = encode_cursor({"i": rows[size - 1]["id"]}) if len(rows) > size else ""
    return {"items": [_log_row(r) for r in rows[:size]], "next_cursor": nxt, "total": total}
