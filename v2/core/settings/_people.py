"""People whose photos the archive keeps (CC-004, D-39).

What: add and rename rows of People.
Why: an import source records whose photos it holds, and a filter can pick
photos by owner, so each person needs a lasting row and a unique name.
Outcome: each change is recorded through the audit route (target "person",
field "name") in the same transaction.

Rules:
- Names are trimmed, 1 to 100 characters, and unique ignoring case.
- Row 1 (the operator) can be renamed but never removed; nobody is removed.
"""
from __future__ import annotations

import sqlite3
from typing import Any

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, invalid, not_found
from core.contracts.shapes import Person
from core.db.connection import utc_now
from core.shared import audit_route, runtime

COLUMNS = "person_id, name, is_operator, created_timestamp"


def _person(row: Any) -> Person:
    return {"person_id": row[0], "name": row[1], "is_operator": bool(row[2]), "created": row[3]}


def _clean(conn: sqlite3.Connection, name: Any, person_id: int | None) -> str:
    if not isinstance(name, str) or not name.strip():
        raise invalid("name", "a person needs a name")
    clean = name.strip()
    if len(clean) > 100:
        raise invalid("name", "at most 100 characters")
    other = conn.execute("SELECT person_id FROM People WHERE casefold(name) = casefold(?) AND person_id IS NOT ?",
                         (clean, person_id)).fetchone()
    if other:
        raise ServiceError(ErrorCode.CONFLICT, "someone already has that name", {"person_id": other[0]})
    return clean


def add_person(ctx: RequestContext, name: Any) -> Person:
    def change(conn: sqlite3.Connection) -> int:
        clean = _clean(conn, name, None)
        pid = int(conn.execute("INSERT INTO People (name, is_operator, created_timestamp) VALUES (?, 0, ?)",
                               (clean, utc_now())).lastrowid)
        audit_route.record_change(ctx, conn, "person", pid, "name", None, clean)
        return pid
    return _get(runtime.db().write(change))


def update_person(ctx: RequestContext, person_id: Any, name: Any) -> Person:
    def change(conn: sqlite3.Connection) -> None:
        row = conn.execute("SELECT name FROM People WHERE person_id = ?", (person_id,)).fetchone()
        if row is None:
            raise not_found("person", person_id)
        clean = _clean(conn, name, person_id)
        if clean != row[0]:
            conn.execute("UPDATE People SET name = ? WHERE person_id = ?", (clean, person_id))
            audit_route.record_change(ctx, conn, "person", person_id, "name", row[0], clean)
    runtime.db().write(change)
    return _get(person_id)


def _get(person_id: int) -> Person:
    return _person(runtime.db().query_one(f"SELECT {COLUMNS} FROM People WHERE person_id = ?", (person_id,)))
