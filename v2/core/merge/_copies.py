"""Copies of a photo, the record of merge decisions, and better copies of archived photos.

What: list every copy found at import with why one was kept, let the operator keep another
copy of a photo still being imported, list MetadataResolutions, and list upgrade candidates.
Why: the Copies view, the evidence panel and Upgrade Review read these (Spec 3, Step 6, Step 7).
Outcome: plain shapes from ImportStaging, MetadataResolutions and UniquePhotos.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, not_found
from core.contracts.paging import check_page_size, decode_cursor, encode_cursor
from core.db.connection import utc_now
from core.merge import _details, _fields, _steps
from core.shared import audit_route, runtime

COPY_STATUSES = ("Staged", "NotKept", "Queued", "Approved", "Archived", "Rejected")


def _photo_exists(photo_id: int) -> None:
    if runtime.db().query_one("SELECT 1 FROM PhotoIds WHERE photo_id = ?", (photo_id,)) is None:
        raise not_found("photo", photo_id)


def _cursor_before(cursor: str | None) -> int:
    pos = decode_cursor(cursor) or {}
    try:
        return int(pos.get("before", 2 ** 62))
    except (TypeError, ValueError):
        raise ServiceError(ErrorCode.INVALID_INPUT, "the page cursor is not valid", {"field": "cursor"}) from None


def _readable(row) -> bool:  # type: ignore[no-untyped-def]
    """False when the original can no longer be read: deleted after a Move, or missing from its folder.
    A source that is not connected here (its folder is absent) still counts as readable."""
    if row["original_deleted"]:
        return False
    path = Path(row["source_path"])
    return path.is_file() or not path.parent.is_dir()


def list_copies(photo_id: int) -> list[dict[str, Any]]:
    _photo_exists(photo_id)
    conn = runtime.db().connection()
    rows = conn.execute(f"SELECT * FROM ImportStaging WHERE photo_id = ? AND status IN "
                        f"({','.join('?' * len(COPY_STATUSES))}) ORDER BY is_kept DESC, id",
                        (photo_id, *COPY_STATUSES)).fetchall()
    out = []
    for r in rows:
        size = _details.copy_details(conn, r["id"]).get("size") or [None, None]
        out.append({"copy_id": r["id"], "original_folder": _details.folder_of(r["source_path"]),
                    "original_filename": r["original_filename"], "session_id": r["session_id"],
                    "kept": bool(r["is_kept"]), "keep_reason": r["keep_reason"] if r["is_kept"] else None,
                    "own_date_score": r["own_date_score"], "width": size[0], "height": size[1],
                    "file_bytes": r["file_size"], "available": _readable(r)})
    return out


def set_kept_copy(ctx: RequestContext, photo_id: int, copy_id: int) -> list[dict[str, Any]]:
    copies = list_copies(photo_id)
    chosen = next((c for c in copies if c["copy_id"] == copy_id), None)
    if chosen is None:
        raise not_found("copy", copy_id)
    if chosen["kept"]:
        return copies
    if not chosen["available"]:
        raise ServiceError(ErrorCode.CONFLICT, "the copy's original file can no longer be read", {"copy_id": copy_id})
    db = runtime.db()
    old = db.query_one("SELECT * FROM ImportStaging WHERE photo_id = ? AND is_kept = 1 ORDER BY id DESC LIMIT 1",
                       (photo_id,))
    if _details.current_revision(db.connection(), photo_id) is not None:
        return _replace_archived_file(ctx, photo_id, old, copy_id)
    if old is not None and old["status"] == "Queued":
        # The kept copy waits for approval in the staging area (CC-004 item 19): the archive writer puts the
        # chosen copy there in its place (CC-094).
        import core.archive.service as archive
        archive.run_replace_waiting_file(ctx, photo_id, copy_id)
        return list_copies(photo_id)
    if old is not None and old["status"] != "Staged":
        raise ServiceError(ErrorCode.CONFLICT, "the photo's kept copy can no longer be changed here",
                           {"photo_id": photo_id})

    def write(conn) -> None:  # type: ignore[no-untyped-def]
        now = utc_now()
        if old is not None:
            conn.execute("UPDATE ImportStaging SET is_kept = 0, keep_reason = NULL, status = 'NotKept', "
                         "status_timestamp = ? WHERE id = ?", (now, old["id"]))
        conn.execute("UPDATE ImportStaging SET is_kept = 1, keep_reason = 'operator', status = 'Staged', "
                     "status_timestamp = ? WHERE id = ?", (now, copy_id))
        audit_route.record_change(ctx, conn, "photo", photo_id, "kept_copy", old["id"] if old else None, copy_id)
        row = conn.execute("SELECT session_id, group_key, step FROM ImportStaging WHERE id = ?", (copy_id,)).fetchone()
        if row["step"] == "merged":       # merge again around the new kept copy
            group = conn.execute("SELECT * FROM ImportStaging WHERE session_id = ? AND photo_id = ? AND step = 'merged' "
                                 "ORDER BY id", (row["session_id"], photo_id)).fetchall()
            _steps.merge_group(ctx, conn, group)

    db.write(write)
    return list_copies(photo_id)


def _replace_archived_file(ctx: RequestContext, photo_id: int, old: Any, copy_id: int,
                           reason: Literal["replace_copy", "metadata_upgrade"] = "replace_copy") -> list[dict[str, Any]]:
    """The chosen copy becomes the archived photo's file through the archive writer (reason replace_copy,
    or metadata_upgrade for an upgrade); the old file goes to the Prior Revision Archive. Only the keep columns change here."""
    import core.archive.service as archive
    db = runtime.db()
    chosen = db.query_one("SELECT source_root_id, source_relative_path FROM ImportStaging WHERE id = ?", (copy_id,))
    if chosen["source_root_id"] is None or not chosen["source_relative_path"]:
        raise ServiceError(ErrorCode.CONFLICT, "the copy's original file can no longer be read", {"copy_id": copy_id})
    try:
        archive.run_add_revision(ctx, photo_id, chosen["source_root_id"], chosen["source_relative_path"],
                                 reason)
    except ServiceError as exc:
        if exc.code is not ErrorCode.NOT_FOUND:
            raise
        raise ServiceError(ErrorCode.CONFLICT, "the copy's original file can no longer be read",
                           {"copy_id": copy_id}) from exc

    def write(conn) -> None:  # type: ignore[no-untyped-def]
        if old is not None:
            conn.execute("UPDATE ImportStaging SET is_kept = 0, keep_reason = NULL, status = 'NotKept', "
                         "status_timestamp = ? WHERE id = ?", (utc_now(), old["id"]))
        conn.execute("UPDATE ImportStaging SET is_kept = 1, keep_reason = 'operator' WHERE id = ?", (copy_id,))
        audit_route.record_change(ctx, conn, "photo", photo_id, "kept_copy", old["id"] if old else None, copy_id)
    db.write(write)
    return list_copies(photo_id)


def list_resolutions(photo_id: int, cursor: str | None, page_size: int | None) -> dict[str, Any]:
    _photo_exists(photo_id)
    size = check_page_size(page_size)
    before = _cursor_before(cursor)
    conn = runtime.db().connection()
    rows = conn.execute(
        "SELECT r.*, s.source_path AS copy_path, c.source_path AS sidecar_path FROM MetadataResolutions r "
        "LEFT JOIN ImportStaging s ON s.id = r.source_staging_id LEFT JOIN Sidecars c ON c.id = r.sidecar_id "
        "WHERE r.photo_id = ? AND r.id < ? ORDER BY r.id DESC LIMIT ?", (photo_id, before, size + 1)).fetchall()
    items = []
    for r in rows[:size]:
        value = json.loads(r["value_taken"]) if r["value_taken"] is not None else None
        if r["source_kind"] == "sidecar" and r["sidecar_path"]:
            label = _details.file_name_of(r["sidecar_path"])
        elif r["source_kind"] == "file" and r["copy_path"]:
            label = f"Copy from {_details.folder_of(r['copy_path'])}"
        else:
            label = "Your choice" if r["source_kind"] == "operator" else "This photo"
        field = r["field"]
        shown = _details.album_names(conn, value) if field == "albums" else value
        items.append({"field": field, "value": _fields.show(field, shown), "source_kind": r["source_kind"],
                      "source_label": label, "rule": r["rule"], "decided": r["decided_timestamp"]})
    nxt = encode_cursor({"before": rows[size - 1]["id"]}) if len(rows) > size else ""
    return {"items": items, "next_cursor": nxt}


def list_upgrade_candidates(cursor: str | None, page_size: int | None) -> dict[str, Any]:
    """Copies set aside at import whose own date scores higher than the archived photo's."""
    size = check_page_size(page_size)
    before = _cursor_before(cursor)
    conn = runtime.db().connection()
    rows = conn.execute(
        "SELECT s.*, u.date_score AS current_score, u.file_hash AS current_hash FROM ImportStaging s "
        "JOIN UniquePhotos u ON u.photo_id = s.photo_id AND NOT EXISTS "
        "(SELECT 1 FROM UniquePhotos n WHERE n.revised_photo = u.file_hash) "
        "WHERE s.status = 'NotKept' AND s.own_date_score > COALESCE(u.date_score, -1) AND s.file_hash IS NOT NULL "
        "AND NOT EXISTS (SELECT 1 FROM MetadataUpgradeHistory h WHERE h.incoming_file_hash = s.file_hash) "
        "AND s.id < ? ORDER BY s.id DESC LIMIT ?", (before, size + 1)).fetchall()
    items = []
    for r in rows[:size]:
        ev = conn.execute("SELECT date_value, precision, family FROM DateEvidence WHERE staging_id = ? "
                          "AND role = 'candidate' ORDER BY points DESC LIMIT 1", (r["id"],)).fetchone()
        taken = {"value": ev["date_value"], "precision": ev["precision"], "source": ev["family"]} if ev else None
        summary = _details.summary(conn, r["photo_id"])
        current = (summary["taken"] or {}).get("value")
        items.append({"candidate_id": r["id"], "photo": summary, "incoming_file_name": r["original_filename"],
                      "incoming_folder": _details.folder_of(r["source_path"]), "session_id": r["session_id"],
                      "current_score": r["current_score"], "incoming_score": r["own_date_score"],
                      "incoming_taken": taken, "date_changes": bool(taken and taken["value"] != current)})
    nxt = encode_cursor({"before": rows[size - 1]["id"]}) if len(rows) > size else ""
    return {"items": items, "next_cursor": nxt}
