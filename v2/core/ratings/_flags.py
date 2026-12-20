"""Favourite and red X (TriageActions, as today), and Delete marked photos.

What: the selection toggle rule for both flags; the last look at every photo with the red
X; moving the chosen ones to the delete vault.
Why: F and D act on a whole selection the same way everywhere (Spec 7, Keys); nothing is
deleted until Delete marked photos.
Outcome: as today, setting a flag inserts a TriageActions row (action_type 'favorite' or
'delete') and clearing it sets unmarked_timestamp, so the history stays. Rows are found by
photo_id; a photo still waiting for approval, not yet in UniquePhotos, gets a row with
file_hash NULL (CC-004 item 16).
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


def put_flag(conn: sqlite3.Connection, pid: int, flag: str, on: bool, now: str) -> None:
    """Set or clear one photo's flag: a new TriageActions row, or the open one closed."""
    if on:
        cur = _common.current_revision(conn, pid)
        conn.execute("INSERT INTO TriageActions (file_hash, action_type, marked_timestamp, photo_id, origin) "
                     "VALUES (?, ?, ?, ?, 'operator')",
                     (cur["file_hash"] if cur is not None else None, ACTION[flag], now, pid))
    else:
        conn.execute("UPDATE TriageActions SET unmarked_timestamp = ? WHERE photo_id = ? AND action_type = ? "
                     "AND unmarked_timestamp IS NULL", (now, pid, ACTION[flag]))


def has_flag(conn: sqlite3.Connection, pid: int, flag: str) -> bool:
    return bool(_flagged(conn, ACTION[flag], [pid]))


def toggle(ctx: RequestContext, photo_ids: list[Any], flag: Literal["favourite", "red_x"], *,
           step: bool = True) -> dict[str, Any]:
    """step: the operator's own key or click, one Undo step like stars and labels (CC-090); False when the
    engine sets the flag as part of something else (a restore, a rejection)."""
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
        to_change = [p for p in known if (p in have) != value]
        if step and to_change:
            audit_route.record_change(ctx, conn, "photo", to_change[0], "apply", None,
                                      {"kind": flag, "photos": len(to_change)})
        for pid in ids:
            if pid not in live:
                failed.append(_common.not_found(pid))
                continue
            if (pid in have) == value:
                continue
            put_flag(conn, pid, flag, value, now)
            audit_route.record_change(ctx, conn, "photo", pid, flag, not value, value)
            changed.append(pid)
        return value, changed, failed

    value, changed, failed = runtime.db().write(tx)
    if changed and flag == "favourite":
        _common.queue_writes(ctx, changed, ["favourite"])
    return {"action": "added" if value else "removed", "changed": len(changed), "failed": failed}


def set_red_x(ctx: RequestContext, photo_ids: list[Any], on: bool) -> dict[str, Any]:
    """The red X set or cleared by the engine itself: no Undo step."""
    ids = _common.check_ids(photo_ids)
    have = _flagged(runtime.db().connection(), "delete", ids)
    todo = [p for p in ids if (p in have) != on]
    if not todo:
        return {"changed": 0, "failed": []}
    r = toggle(ctx, todo, "red_x", step=False)
    return {"changed": r["changed"], "failed": r["failed"]}


# -- Delete marked photos -------------------------------------------------------------------
# Only photos the library shows (archived, or waiting for approval), as the grid's "Marked with Red X" counts them:
# a marked photo whose import was rejected or forgotten is in no view and cannot be deleted, so it is not listed.
_MARKED = ("FROM TriageActions a LEFT JOIN PhotoFields f ON f.photo_id = a.photo_id "
           "WHERE a.action_type = 'delete' AND a.unmarked_timestamp IS NULL AND a.photo_id IS NOT NULL "
           f"AND NOT {_common.IN_VAULT.format(col='a.photo_id')} "
           "AND (EXISTS (SELECT 1 FROM UniquePhotos u WHERE u.photo_id = a.photo_id) "
           "OR EXISTS (SELECT 1 FROM ImportStaging s WHERE s.photo_id = a.photo_id AND s.status = 'Queued'))")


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
    reasons = [_why_marked(conn, p["photo_id"]) for p in items]
    nxt = encode_cursor({"t": rows[size - 1]["taken"], "id": rows[size - 1]["photo_id"]}) if len(rows) > size else ""
    totals = db.query_one(
        f"SELECT COUNT(*), COALESCE(SUM(u.file_size), 0) FROM ({keyed}) m LEFT JOIN UniquePhotos u "
        "ON u.photo_id = m.photo_id AND NOT EXISTS (SELECT 1 FROM UniquePhotos r WHERE r.revised_photo = u.file_hash)")
    return {"photos": {"items": items, "next_cursor": nxt, "total": totals[0]}, "count": totals[0],
            "total_bytes": totals[1], "reasons": reasons}


def _why_marked(conn: sqlite3.Connection, pid: int) -> dict[str, Any]:
    """Why a photo has the red X (CC-012): a similar shot or a copy whose group kept another photo
    (the kept one named), else marked with D; with its title, size and when it was marked."""
    marked = conn.execute("SELECT MAX(marked_timestamp) FROM TriageActions WHERE photo_id = ? AND "
                          "action_type = 'delete' AND unmarked_timestamp IS NULL", (pid,)).fetchone()[0]
    fields = conn.execute("SELECT title FROM PhotoFields WHERE photo_id = ?", (pid,)).fetchone()
    cur = _common.current_revision(conn, pid)
    out: dict[str, Any] = {"photo_id": pid, "reason": "marked", "kept_photo_id": None, "kept_name": None,
                           "title": fields["title"] if fields else None,
                           "file_size": cur["file_size"] if cur is not None else None, "marked": marked}
    groups = conn.execute("SELECT g.id, g.kind FROM SimilarGroupMembers m JOIN SimilarGroups g ON g.id = m.group_id "
                          "WHERE m.photo_id = ? ORDER BY g.kind = 'duplicate' DESC, g.id DESC", (pid,)).fetchall()
    for g in groups:
        kept = conn.execute(
            "SELECT m.photo_id FROM SimilarGroupMembers m WHERE m.group_id = ? AND m.photo_id <> ? "
            f"AND NOT {_common.IN_VAULT.format(col='m.photo_id')} AND NOT EXISTS (SELECT 1 FROM TriageActions t "
            "WHERE t.photo_id = m.photo_id AND t.action_type = 'delete' AND t.unmarked_timestamp IS NULL) "
            "ORDER BY m.decision = 'keep' DESC, m.closeness_bits, m.photo_id LIMIT 1", (g["id"], pid)).fetchone()
        if kept is not None:
            out.update(reason="copy" if g["kind"] == "duplicate" else "similar", kept_photo_id=kept[0],
                       kept_name=_name(conn, kept[0]))
            break
    return out


def _name(conn: sqlite3.Connection, pid: int) -> str:
    """A photo as the operator knows it: its title, else its file name."""
    row = conn.execute("SELECT title FROM PhotoFields WHERE photo_id = ?", (pid,)).fetchone()
    if row is not None and row["title"]:
        return str(row["title"])
    return _common.summary(conn, pid)["file_name"]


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
