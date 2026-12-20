"""What is waiting to be written into files, and which photos a write scope covers.

Pending work has three homes (D-08): PendingFileWrites rows (dates, orientation,
favourite, original folder, photo ID, edits, place, title and caption) are this
module's own; tags (PhotoTags) and ratings and labels (PhotoMarks) carry
written_to_file themselves and are only read here.
"""
from __future__ import annotations

import json
from typing import Any

from core.contracts.context import RequestContext
from core.contracts.errors import invalid
from core.contracts.paging import check_page_size, decode_cursor, encode_cursor
from core.contracts.shapes import Page, PhotoId
from core.db.connection import Database, utc_now
import core.filters.service as filters
from core.shared.features import require_feature

MAX_IDS = 10_000
DEFAULT_IMMEDIATE_LIMIT = 200
READ_ONLY_VIDEO = (".avi", ".mkv", ".webm", ".mts", ".m2ts", ".wmv", ".asf")
"""Video formats ExifTool cannot write: their metadata goes into an .xmp sidecar beside them."""

QUEUE_FIELDS: dict[str, str | None] = {
    "date": "date", "orientation": "orientation", "favourite": "favourite",
    "original_folder": "original_folder", "photo_id": "photo_id", "edits": "edits",
    "place": "gps", "gps": "gps", "title": "title_caption", "caption": "title_caption",
    "title_caption": "title_caption",
    # pending through their owners' written_to_file flags: nothing to queue here
    "tags": None, "albums": None, "rating": None, "colour_label": None,
    "tags_again": None,               # CC-079: every tag of the photo written again (marked unwritten)
}

# Every waiting change as (photo_id, kind, since).
_PENDING_SQL = """
    SELECT photo_id, field AS kind, queued_timestamp AS since FROM PendingFileWrites
    UNION ALL
    SELECT photo_id, CASE origin WHEN 'album' THEN 'albums' ELSE 'tags' END,
           COALESCE(removed_timestamp, added_timestamp) FROM PhotoTags WHERE written_to_file = 0
    UNION ALL
    SELECT photo_id, 'rating', changed_timestamp FROM PhotoMarks
     WHERE written_to_file = 0 AND (rating > 0 OR color_label IS NULL)
    UNION ALL
    SELECT photo_id, 'colour_label', changed_timestamp FROM PhotoMarks
     WHERE written_to_file = 0 AND color_label IS NOT NULL
"""

_FILED = "EXISTS (SELECT 1 FROM UniquePhotos q WHERE q.photo_id = i.photo_id)"
"""A photo waiting for approval has no file in the archive yet: its marks are no file write until it is approved
(filing it queues the write, and the marks go with it); a rejected one never has any (CC-089)."""

_MEDIA_SQL = """
    COALESCE(f.media_kind, 'photo') AS media_kind,
    COALESCE((SELECT u.relative_path FROM UniquePhotos u
               WHERE u.photo_id = p.photo_id AND u.relative_path IS NOT NULL
                 AND NOT EXISTS (SELECT 1 FROM UniquePhotos r WHERE r.revised_photo = u.file_hash)
               LIMIT 1), '') AS relative_path
"""


def _per_photo(db: Database, where: str = "", args: tuple[Any, ...] = (), tail: str = "") -> list[Any]:
    """One row per pending photo: photo_id, kinds (comma list), queued, media_kind, relative_path."""
    return db.query(
        f"SELECT p.photo_id, p.kinds, p.queued, {_MEDIA_SQL} FROM ("
        f"  SELECT photo_id, GROUP_CONCAT(DISTINCT kind) AS kinds, MIN(since) AS queued"
        f"  FROM ({_PENDING_SQL}) GROUP BY photo_id) p"
        f" JOIN PhotoIds i ON i.photo_id = p.photo_id AND {_FILED}"
        f" LEFT JOIN PhotoFields f ON f.photo_id = p.photo_id {where} {tail}", args)


def file_name(relative_path: str) -> str:
    return relative_path.rsplit("/", 1)[-1]


def is_sidecar_video(media_kind: str, relative_path: str) -> bool:
    return media_kind == "video" and relative_path.lower().endswith(READ_ONLY_VIDEO)


def by_kind(rows: list[Any]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for r in rows:
        for k in r["kinds"].split(","):
            counts[k] = counts.get(k, 0) + 1
    return dict(sorted(counts.items()))


def summary(db: Database) -> dict[str, Any]:
    rows = _per_photo(db)
    return {"photos": len(rows), "videos": sum(1 for r in rows if r["media_kind"] == "video"),
            "by_kind": by_kind(rows)}


def list_page(db: Database, cursor: str | None, page_size: int | None) -> Page[Any]:
    size = check_page_size(page_size)
    pos = decode_cursor(cursor)
    where, args = "", ()
    if pos:
        where, args = "WHERE (p.queued, p.photo_id) > (?, ?)", (str(pos["q"]), int(pos["id"]))
    rows = _per_photo(db, where, args, f"ORDER BY p.queued, p.photo_id LIMIT {size + 1}")
    items = [{"photo_id": r["photo_id"], "file_name": file_name(r["relative_path"]),
              "media_kind": r["media_kind"], "kinds": sorted(r["kinds"].split(",")), "queued": r["queued"]}
             for r in rows[:size]]
    nxt = encode_cursor({"q": rows[size - 1]["queued"], "id": rows[size - 1]["photo_id"]}) if len(rows) > size else ""
    return {"items": items, "next_cursor": nxt, "total": len(_per_photo(db))}


def pending_rows(db: Database, photo_ids: list[int] | None) -> list[Any]:
    """The pending photos, by photo ID; only those in photo_ids when given."""
    rows = _per_photo(db, tail="ORDER BY p.photo_id")
    if photo_ids is None:
        return rows
    wanted = set(photo_ids)
    return [r for r in rows if r["photo_id"] in wanted]


def _check_ids(photo_ids: Any) -> list[int]:
    if not isinstance(photo_ids, list) or not photo_ids:
        raise invalid("photo_ids", "at least one photo is needed")
    if len(photo_ids) > MAX_IDS:
        raise invalid("photo_ids", f"at most {MAX_IDS} photos per call")
    if not all(isinstance(p, int) and not isinstance(p, bool) for p in photo_ids):
        raise invalid("photo_ids", "photo IDs are whole numbers")
    return list(dict.fromkeys(photo_ids))


def _filter_ids(ctx: RequestContext, filter_id: int) -> list[int]:
    """Every photo a saved filter finds (NOT_FOUND for no such filter)."""
    saved = filters.get_saved_filter(ctx, filter_id)
    ids: list[int] = []
    cursor: str | None = None
    while True:
        page = filters.list_photos(ctx, saved["filter"], cursor=cursor, page_size=1000)
        ids += [p["photo_id"] for p in page["items"]]
        cursor = page["next_cursor"]
        if not cursor:
            return ids


def scope_rows(ctx: RequestContext, db: Database, scope: Any) -> list[Any]:
    """Check a WriteScope and return the pending photos it covers."""
    require_feature(db, "write_into_files")
    kind = scope.get("kind") if isinstance(scope, dict) else None
    if kind == "pending":
        return pending_rows(db, None)
    if kind == "photo_ids":
        return pending_rows(db, _check_ids(scope.get("photo_ids")))
    if kind == "filter_id":
        fid = scope.get("filter_id")
        if not isinstance(fid, int) or isinstance(fid, bool):
            raise invalid("filter_id", "a saved filter is needed")
        return pending_rows(db, _filter_ids(ctx, fid))
    raise invalid("scope", "kind must be pending, photo_ids or filter_id")


def immediate_limit(db: Database) -> int:
    """filter_defaults.immediate_write_limit (C8's setting, read here)."""
    row = db.query_one("SELECT filter_defaults FROM DatabaseMetadata WHERE id = 1")
    value = json.loads(row[0] or "{}").get("immediate_write_limit") if row else None
    return value if isinstance(value, int) else DEFAULT_IMMEDIATE_LIMIT


def queue(db: Database, photo_ids: list[PhotoId], fields: list[str]) -> tuple[list[int], list[Any], list[int]]:
    """Add PendingFileWrites rows. Returns (queued photo IDs, failures, the queued photos that are not videos).

    A field queued again takes the new time, so a write that read the older change
    does not clear the newer one.
    """
    if not isinstance(fields, list) or not fields or any(f not in QUEUE_FIELDS for f in fields):
        raise invalid("fields", f"fields must be some of {', '.join(QUEUE_FIELDS)}")
    if not isinstance(photo_ids, list) or not photo_ids:
        raise invalid("photo_ids", "at least one photo is needed")
    ids = list(dict.fromkeys(photo_ids))
    known = {r["photo_id"]: r["media_kind"] for r in db.query(
        "SELECT i.photo_id, COALESCE(f.media_kind, 'photo') AS media_kind FROM PhotoIds i "
        f"LEFT JOIN PhotoFields f ON f.photo_id = i.photo_id WHERE i.photo_id IN ({','.join('?' * len(ids))})",
        [p if isinstance(p, int) else -1 for p in ids])}
    failed = [{"id": p, "code": "NOT_FOUND", "reason": f"photo {p} was not found"} for p in ids if p not in known]
    queued = [p for p in ids if p in known]
    rows = sorted({QUEUE_FIELDS[f] for f in fields} - {None})  # type: ignore[type-var]
    now = utc_now()

    def add(conn: Any) -> None:
        conn.executemany(
            "INSERT INTO PendingFileWrites (photo_id, field, queued_timestamp) VALUES (?, ?, ?) "
            "ON CONFLICT (photo_id, field) DO UPDATE SET queued_timestamp = excluded.queued_timestamp",
            [(p, f, now) for p in queued for f in rows])

    if queued and rows:
        db.write(add)
    if queued and "tags_again" in fields:
        # CC-079: the photos' tags are written again, also those already marked written (Check my library
        # found a file that does not hold them).
        marks = ",".join("?" * len(queued))
        db.write(lambda c: c.execute(f"UPDATE PhotoTags SET written_to_file = 0 WHERE removed_timestamp IS NULL "
                                     f"AND written_to_file = 1 AND photo_id IN ({marks})", queued))
    return queued, failed, [p for p in queued if known[p] != "video"]
