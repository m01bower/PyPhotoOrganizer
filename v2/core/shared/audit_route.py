"""The one route every change goes through (Spec 5, Changes; Spec 3, Change audit).

What: record_change writes one ChangeLog row with the old value, new value,
when, who, where from and the request ID.
Why: one place records every change, so every change can be listed, audited
and undone, and no module writes the audit table itself.
Outcome: call record_change inside the same transaction as the change, so a
change is never saved without its record and never recorded without being saved.

Rules:
- Setting a value it already has is not a change: no row is written and None
  is returned.
- Values are stored as JSON.
- One request may change many things; they share the request ID, which is the
  unit of Undo.
"""
from __future__ import annotations

import json
import sqlite3
from typing import Any, Literal

from core.contracts.context import RequestContext
from core.db.connection import utc_now

TargetType = Literal["photo", "album", "saved_filter", "import_session", "storage_root", "setting",
                     "holiday", "place", "schedule", "job", "person"]

_UNSET = object()


def _dump(value: Any) -> str | None:
    if value is None:
        return None
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def record_change(ctx: RequestContext, conn: sqlite3.Connection, target_type: TargetType,
                  target_id: int | str, field: str, old: Any, new: Any,
                  undoes_change_id: int | None = None) -> int | None:
    """Record one change. Must be called inside the caller's write transaction (pass its connection).

    Returns the ChangeLog ID, or None when old equals new (nothing recorded).
    """
    old_s, new_s = _dump(old), _dump(new)
    if old_s == new_s:
        return None
    cur = conn.execute(
        "INSERT INTO ChangeLog (changed_timestamp, user_id, source, request_id, job_id, target_type, "
        "target_id, field, old_value, new_value, undoes_change_id) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (utc_now(), ctx.user_id, ctx.source, ctx.request_id, ctx.job_id, target_type, str(target_id),
         field, old_s, new_s, undoes_change_id))
    return int(cur.lastrowid)


def record_changes(ctx: RequestContext, conn: sqlite3.Connection,
                   entries: list[tuple[TargetType, int | str, str, Any, Any]]) -> int:
    """Record several changes in the caller's transaction. Returns how many were recorded."""
    return sum(1 for e in entries if record_change(ctx, conn, *e) is not None)


def record_import(ctx: RequestContext, conn: sqlite3.Connection, session_id: str, totals: dict[str, Any]) -> int:
    """An import is one audit entry with its totals (Spec 3, Change audit)."""
    change_id = record_change(ctx, conn, "import_session", session_id, "import", None, totals)
    assert change_id is not None
    return change_id
