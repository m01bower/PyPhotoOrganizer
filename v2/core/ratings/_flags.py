"""Favourite and red X (TriageActions, as today), and Delete marked photos.

What: the selection toggle rule for both flags; the last look at every photo with the red
X; moving the chosen ones to the delete vault.
Why: F and D act on a whole selection the same way everywhere (Spec 7, Keys); nothing is
deleted until Delete marked photos.
Outcome: as today, setting a flag inserts a TriageActions row (action_type 'favorite' or
'delete') and clearing it sets unmarked_timestamp, so the history stays. A row needs the
photo's current file hash, so a photo still waiting for approval and not yet recorded in
UniquePhotos cannot be flagged (CONFLICT in failed).
Delete marked photos checks the red X, then hands the photos to the vault
(vault.run_send_to_vault, reason red_x), which moves the files and keeps every record.
"""
from __future__ import annotations

import sqlite3
from typing import Any, Literal

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError
from core.contracts.paging import check_page_size, decode_cursor, encode_cursor
from core.contracts.shapes import BatchResult, Failure, PhotoId
from core.db.connection import utc_now
from core.ratings import _common
from core.shared import audit_route, runtime

ACTION = {"favourite": "favorite", "red_x": "delete"}


def _flagged(conn: sqlite3.Connection, action: str, ids: list[int]) -> set[int]:
    found: set[int] = set()
    for i in range(0, len(ids), 500):
        chunk = ids[i:i + 500]
        found |= {r[0] for r in conn.execute(
            f"SELECT photo_id FROM TriageActions WHERE action_type = ? AND unmarked_timestamp IS NULL "
            f"AND photo_id IN ({','.join('?' * len(chunk))})", (action, *chunk))}
    return found


def toggle(ctx: RequestContext, photo_ids: list[Any], flag: Literal["favourite", "red_x"]) -> dict[str, Any]:
    ids = _common.check_ids(photo_ids)
    action = ACTION[flag]

    def tx(conn: sqlite3.Connection) -> tuple[bool, list[int], list[Failure]]:
        live = _common.live_photos(conn, ids)
        known = [p for p in ids if p in live]
        have = _flagged(conn, action, known)
        value = not (known and all(p in have for p in known))
        changed: list[int] = []
        failed: list[Failure] = []
        now = utc_now()
        for pid in ids:
            if pid not in live:
                failed.append(_common.not_found(pid))
                continue
            if (pid in have) == value:
                continue
            if value:
                cur = _common.current_revision(conn, pid)
                if cur is None:
                    failed.append(_common.failure(pid, ErrorCode.CONFLICT,
                                                  "the photo is not recorded yet; use the approval screen"))
                    continue
                conn.execute("INSERT INTO TriageActions (file_hash, action_type, marked_timestamp, photo_id, origin) "
                             "VALUES (?, ?, ?, ?, 'operator')", (cur["file_hash"], action, now, pid))
            else:
                conn.execute("UPDATE TriageActions SET unmarked_timestamp = ? WHERE photo_id = ? AND action_type = ? "
                             "AND unmarked_timestamp IS NULL", (now, pid, action))
            audit_route.record_change(ctx, conn, "photo", pid, flag, not value, value)
            changed.append(pid)
        return value, changed, failed

    value, changed, failed = runtime.db().write(tx)
    if changed and flag == "favourite":
        _common.queue_writes(ctx, changed, ["favourite"])
    return {"action": "added" if value else "removed", "changed": len(changed), "failed": failed}


# -- Delete marked photos -------------------------------------------------------------------
_MARKED = ("FROM TriageActions a LEFT JOIN PhotoFields f ON f.photo_id = a.photo_id "
           "WHERE a.action_type = 'delete' AND a.unmarked_timestamp IS NULL AND a.photo_id IS NOT NULL "
           f"AND NOT {_common.IN_VAULT.format(col='a.photo_id')}")


def list_marked(cursor: str | None, page_size: int | None) -> dict[str, Any]:
    """Photos with the red X, oldest taken first (no date first), then by photo ID."""
    size = check_page_size(page_size)
    pos = decode_cursor(cursor)
    db = runtime.db()
    keyed = f"SELECT DISTINCT a.photo_id, COALESCE(f.taken_local, '') AS taken {_MARKED}"
    args: list[Any] = []
    sql = f"SELECT * FROM ({keyed})"
    if pos is not None:
        sql += " WHERE (taken, photo_id) > (?, ?)"
        args = [str(pos.get("t", "")), int(pos.get("id", 0))]
    rows = db.query(sql + " ORDER BY taken, photo_id LIMIT ?", [*args, size + 1])
    conn = db.connection()
    items = [_common.summary(conn, r["photo_id"]) for r in rows[:size]]
    nxt = encode_cursor({"t": rows[size - 1]["taken"], "id": rows[size - 1]["photo_id"]}) if len(rows) > size else ""
    totals = db.query_one(
        f"SELECT COUNT(*), COALESCE(SUM(u.file_size), 0) FROM ({keyed}) m LEFT JOIN UniquePhotos u "
        "ON u.photo_id = m.photo_id AND NOT EXISTS (SELECT 1 FROM UniquePhotos r WHERE r.revised_photo = u.file_hash)")
    return {"photos": {"items": items, "next_cursor": nxt, "total": totals[0]}, "count": totals[0],
            "total_bytes": totals[1]}


def delete_marked(ctx: RequestContext, photo_ids: list[PhotoId]) -> BatchResult:
    """Send the given photos that still have the red X to the delete vault (C13's run_send_to_vault)."""
    import core.vault.service as vault     # here, not at the top: the vault imports this module for restore
    ids = _common.check_ids(photo_ids)
    conn = runtime.db().connection()
    live = _common.live_photos(conn, ids)
    marked = _flagged(conn, "delete", [p for p in ids if p in live])
    failed: list[Failure] = []
    for pid in ids:
        if pid not in live:
            failed.append(_common.not_found(pid))
        elif pid not in marked:
            failed.append(_common.failure(pid, ErrorCode.CONFLICT, "the photo no longer has the red X"))
    send = [p for p in ids if p in marked]
    if not send:
        return {"changed": 0, "failed": failed}
    try:
        result = vault.run_send_to_vault(ctx, send, "red_x")
    except ServiceError as e:
        if e.code is not ErrorCode.PRECONDITION_FAILED:       # no delete vault set up: each photo fails
            raise
        return {"changed": 0, "failed": failed + [_common.from_error(p, e) for p in send]}
    return {"changed": result["changed"], "failed": failed + result["failed"]}
