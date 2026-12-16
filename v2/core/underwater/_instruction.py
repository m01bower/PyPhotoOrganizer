"""The 'underwater' edit instruction rows in PhotoEdits (D-06).

What: read, add, change and drop a photo's active 'underwater' instruction; its params
are the touch-ups in use.
Why: the fix is an edit instruction like any other, so core.edits lists it and Undo
takes it back. core.edits has no call for adding it ("only core.underwater adds or
changes it"), so this module writes its own 'underwater' rows, and only those, each
recorded through the audit route under field "edits.underwater". This is the one place
to swap for a core.edits call if the architect adds one (see the builder's report).
Outcome: one active 'underwater' row per photo at most, at the end of its list when added.
"""
from __future__ import annotations

import json
import sqlite3
from typing import Any

from core.contracts.context import RequestContext
from core.db.connection import utc_now
from core.shared import audit_route

FIELD = "edits.underwater"


def active(conn: sqlite3.Connection, photo_id: int) -> tuple[int, dict[str, Any]] | None:
    row = conn.execute("SELECT id, params FROM PhotoEdits WHERE photo_id = ? AND kind = 'underwater' "
                       "AND state = 'active' ORDER BY position DESC LIMIT 1", (photo_id,)).fetchone()
    return None if row is None else (int(row[0]), json.loads(row[1]))


def add(ctx: RequestContext, conn: sqlite3.Connection, photo_id: int, params: dict[str, Any]) -> None:
    pos = conn.execute("SELECT COALESCE(MAX(position), 0) + 1 FROM PhotoEdits WHERE photo_id = ?",
                       (photo_id,)).fetchone()[0]
    conn.execute("INSERT INTO PhotoEdits (photo_id, position, kind, params, state, request_id, created_timestamp) "
                 "VALUES (?, ?, 'underwater', ?, 'active', ?, ?)",
                 (photo_id, pos, json.dumps(params, sort_keys=True), ctx.request_id, utc_now()))
    audit_route.record_change(ctx, conn, "photo", photo_id, FIELD, None, params)


def change(ctx: RequestContext, conn: sqlite3.Connection, photo_id: int, edit_id: int,
           old: dict[str, Any], new: dict[str, Any]) -> bool:
    """Set new params; False (nothing written) when they are the same."""
    if old == new:
        return False
    conn.execute("UPDATE PhotoEdits SET params = ? WHERE id = ?", (json.dumps(new, sort_keys=True), edit_id))
    audit_route.record_change(ctx, conn, "photo", photo_id, FIELD, old, new)
    return True


def drop(ctx: RequestContext, conn: sqlite3.Connection, photo_id: int, edit_id: int, old: dict[str, Any]) -> None:
    conn.execute("DELETE FROM PhotoEdits WHERE id = ?", (edit_id,))
    audit_route.record_change(ctx, conn, "photo", photo_id, FIELD, old, None)
