"""C13 stand-in: an in-memory audit with sample entries and one import's log.

The sample audit holds old entries (2019 to 2021, so the two-year reminder
is due) and recent ones, on photos 1-3 and album 2. Import 2019-06-20_101500
has a few files that did not become photos.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any, Literal

from core.audit.service import AuditPurgePreview, AuditReminder, Change, ImportLogRow
from core.contracts.context import RequestContext, Source
from core.contracts.errors import ErrorCode, ServiceError, invalid, not_found
from core.contracts.paging import check_page_size, decode_cursor, encode_cursor
from core.contracts.shapes import AlbumId, JobId, Page, PhotoId, SessionId
from core.jobs.service import get_job
from core.shared import fakes, runtime

SOURCES = ("screen", "job", "import", "web", "mcp", "migration", "test")
OUTCOMES = ("duplicate", "filtered", "skipped", "error")
SESSION = "2019-06-20_101500"

_changes: list[dict[str, Any]] = []
_log: list[dict[str, Any]] = []
_state: dict[str, Any] = {}


def _reset() -> None:
    _changes.clear()
    _log.clear()
    _state.clear()
    _state["years"] = 2
    recent = (datetime.now(timezone.utc) - timedelta(days=3)).strftime("%Y-%m-%dT%H:%M:%SZ")
    rows = [
        ("2019-06-20T10:30:00Z", "import", "import_session", SESSION, "import", None, {"photos": 19, "duplicates": 2}),
        ("2020-02-01T09:00:00Z", "screen", "photo", "1", "rating", 0, 3),
        ("2020-02-01T09:00:05Z", "screen", "photo", "2", "rating", 0, 4),
        ("2021-05-10T12:00:00Z", "screen", "photo", "1", "tags", ["Trips|Italy"], ["Trips|Italy", "Family"]),
        ("2021-05-10T12:01:00Z", "screen", "album", "2", "album_membership", None, [1, 2, 3]),
        ("2021-08-01T20:00:00Z", "job", "photo", "3", "file_name", "IMG_0003.jpg", "2019-06-14-120000.jpg"),
        (recent, "web", "photo", "2", "colour_label", None, "Red"),
        (recent, "screen", "photo", "1", "taken_date", "2019-06-14", "2019-06-15"),
    ]
    for i, (when, source, ttype, tid, field, old, new) in enumerate(rows, 1):
        _changes.append({"change_id": i, "when": when, "user_id": 1, "source": source,
                         "request_id": f"sample{i:04d}", "job_id": None, "target_type": ttype, "target_id": tid,
                         "field": field, "old_value": old, "new_value": new, "undoes_change_id": None})
    for i, (name, outcome, reason, dup) in enumerate([
            ("IMG_0101.jpg", "duplicate", "already in the archive", 1),
            ("IMG_0102.jpg", "duplicate", "found twice in this import", 2),
            ("favicon.png", "filtered", "smaller than 50 KB", None),
            ("Thumbs.db", "skipped", "not a photo or video", None),
            ("IMG_0107.jpg", "error", "the file could not be read", None)], 1):
        _log.append({"log_id": i, "session_id": SESSION, "file_name": name, "folder": "D:/Cards/2019 Tuscany",
                     "outcome": outcome, "reason": reason, "duplicate_of_photo_id": dup,
                     "when": "2019-06-20T10:20:00Z"})


_reset()
fakes.on_reset(_reset)


def _page(items: list, cursor: str | None, page_size: int | None) -> Page:  # type: ignore[type-arg]
    size = check_page_size(page_size)
    start = int((decode_cursor(cursor) or {}).get("i", 0))
    chunk = items[start:start + size]
    nxt = encode_cursor({"i": start + size}) if start + size < len(items) else ""
    return {"items": chunk, "next_cursor": nxt, "total": len(items)}


def _day(value: str, name: str) -> date:
    try:
        if not isinstance(value, str) or len(value) < 10:
            raise ValueError(value)
        return date.fromisoformat(value[:10])
    except ValueError:
        raise invalid(name, "must be an ISO 8601 date such as 2024-01-01") from None


def _cutoff(cutoff: str) -> str:
    d = _day(cutoff, "cutoff")
    if d > date.today():
        raise invalid("cutoff", "the cutoff cannot be after today")
    return d.isoformat()


def list_changes(ctx: RequestContext, photo_id: PhotoId | None = None, album_id: AlbumId | None = None,
                 field: str | None = None, source: Source | None = None, date_from: str | None = None,
                 date_to: str | None = None, cursor: str | None = None,
                 page_size: int | None = None) -> Page[Change]:
    if photo_id is not None and album_id is not None:
        raise invalid("album_id", "filter by a photo or an album, not both")
    if source is not None and source not in SOURCES:
        raise invalid("source", "unknown source")
    start = _day(date_from, "date_from").isoformat() if date_from else None
    end = _day(date_to, "date_to").isoformat() if date_to else None
    if start and end and start > end:
        raise invalid("date_from", "must not be after date_to")
    rows = []
    for c in _changes:
        if c["user_id"] != ctx.user_id:
            continue
        if photo_id is not None and (c["target_type"], c["target_id"]) != ("photo", str(photo_id)):
            continue
        if album_id is not None and (c["target_type"], c["target_id"]) != ("album", str(album_id)):
            continue
        if (field and c["field"] != field) or (source and c["source"] != source):
            continue
        if (start and c["when"][:10] < start) or (end and c["when"][:10] > end):
            continue
        rows.append(dict(c))
    rows.sort(key=lambda c: (c["when"], c["change_id"]), reverse=True)
    return _page(rows, cursor, page_size)


def get_change(ctx: RequestContext, change_id: int) -> Change:
    for c in _changes:
        if c["change_id"] == change_id and c["user_id"] == ctx.user_id:
            return dict(c)  # type: ignore[return-value]
    raise not_found("change", change_id)


def list_import_log(ctx: RequestContext, session_id: SessionId,
                    outcome: Literal["duplicate", "filtered", "skipped", "error"] | None = None,
                    cursor: str | None = None, page_size: int | None = None) -> Page[ImportLogRow]:
    if session_id != SESSION:
        raise not_found("import", session_id)
    if outcome is not None and outcome not in OUTCOMES:
        raise invalid("outcome", f"must be one of {', '.join(OUTCOMES)}")
    rows = [dict(r) for r in _log if r["session_id"] == session_id and (outcome is None or r["outcome"] == outcome)]
    return _page(rows, cursor, page_size)


def _older(cutoff: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    return ([c for c in _changes if c["when"][:10] < cutoff and c["user_id"] == 1],
            [r for r in _log if r["when"][:10] < cutoff])


def preview_purge_audit(ctx: RequestContext, cutoff: str) -> AuditPurgePreview:
    day = _cutoff(cutoff)
    changes, log = _older(day)
    return {"cutoff": day, "changes": len(changes), "import_log_rows": len(log),
            "oldest": min((c["when"] for c in changes), default=None)}


def _export(handle):  # type: ignore[no-untyped-def]
    day = handle.params["cutoff"]
    changes, log = _older(day)
    handle.progress(len(changes) + len(log), len(changes) + len(log))
    return {"cutoff": day, "changes": len(changes), "import_log_rows": len(log),
            "file_name": f"audit-before-{day}.jsonl"}


def _purge(handle):  # type: ignore[no-untyped-def]
    day = handle.params["cutoff"]
    with fakes.lock():
        changes, log = _older(day)
        _changes[:] = [c for c in _changes if c not in changes]
        _log[:] = [r for r in _log if r not in log]
    return {"cutoff": day, "changes": len(changes), "import_log_rows": len(log)}


def start_export_audit(ctx: RequestContext, cutoff: str) -> JobId:
    day = _cutoff(cutoff)
    runtime.jobs().register("export_audit", _export)
    return runtime.jobs().submit(ctx, "export_audit", {"cutoff": day})


def start_purge_audit(ctx: RequestContext, cutoff: str, export_job_id: JobId) -> JobId:
    day = _cutoff(cutoff)
    try:
        job = get_job(ctx, export_job_id)
    except ServiceError:
        job = None
    if job is None or job["type"] != "export_audit" or job["state"] != "succeeded" \
            or (job["result"] or {}).get("cutoff") != day:
        raise ServiceError(ErrorCode.PRECONDITION_FAILED, "export the entries before this cutoff first",
                           {"cutoff": day, "export_job_id": export_job_id})
    runtime.jobs().register("purge_audit", _purge)
    return runtime.jobs().submit(ctx, "purge_audit", {"cutoff": day, "export_job_id": export_job_id})


def get_audit_reminder(ctx: RequestContext) -> AuditReminder:
    years = _state["years"]
    today = date.today()
    try:
        older = today.replace(year=today.year - years)
    except ValueError:  # 29 February
        older = today.replace(year=today.year - years, day=28)
    count = len(_older(older.isoformat())[0])
    return {"years": years, "older_than": older.isoformat(), "changes": count, "due": count > 0}


def set_audit_reminder_years(ctx: RequestContext, years: int) -> AuditReminder:
    if not isinstance(years, int) or isinstance(years, bool) or not 1 <= years <= 50:
        raise invalid("years", "must be 1 to 50")
    _state["years"] = years
    return get_audit_reminder(ctx)
