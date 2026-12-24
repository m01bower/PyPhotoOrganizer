"""People whose photos the archive keeps (CC-004, D-39).

What: add, rename and remove rows of People, and put back one removed (CC-097).
Why: an import source records whose photos it holds, and a filter can pick
photos by owner, so each person needs a lasting row and a unique name.
Outcome: each change is recorded through the audit route (target "person",
field "name") in the same transaction.

Rules:
- Names are trimmed, 1 to 100 characters, and unique ignoring case.
- Row 1 (the operator, the library owner) can be renamed but never removed.
- Removing someone never deletes a photo: their photos, import sources and saved
  views go to another person, or to the operator when the owner chose "no owner"
  (owner_id cannot be empty; the operator is who an unowned photo belongs to).
  The person also leaves every album's "who can see it" list. One ChangeLog row
  (field "removed") keeps all of it, so restore_person can put it back.
"""
from __future__ import annotations

import json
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


# -- removing someone (CC-097) -----------------------------------------------------------------

_OWNED = (("PhotoIds", "photo_id", "photos"), ("SourceDirectories", "id", "sources"),
          ("SavedQueries", "id", "saved_filters"), ("Albums", "id", "albums_owned"),
          ("ViewerTabs", "id", "viewer_tabs"))


def _shared(conn: sqlite3.Connection, person_id: int) -> list[int]:
    out = []
    for album_id, raw in conn.execute("SELECT id, shared_with FROM Albums").fetchall():
        if person_id in json.loads(raw or "[]"):
            out.append(int(album_id))
    return out


def _row(conn: sqlite3.Connection, person_id: Any) -> Any:
    row = conn.execute(f"SELECT {COLUMNS} FROM People WHERE person_id = ?", (person_id,)).fetchone()
    if row is None:
        raise not_found("person", person_id)
    return row


def get_person_use(ctx: RequestContext, person_id: Any) -> dict[str, Any]:
    conn = runtime.db().connection()
    _row(conn, person_id)
    count = lambda t: int(conn.execute(f"SELECT COUNT(*) FROM {t} WHERE owner_id = ?", (person_id,)).fetchone()[0])
    return {"person_id": person_id, "photos": count("PhotoIds"), "sources": count("SourceDirectories"),
            "shared_albums": len(_shared(conn, person_id))}


def remove_person(ctx: RequestContext, person_id: Any, photos_to: Any = None) -> dict[str, Any]:
    out: dict[str, Any] = {}

    def change(conn: sqlite3.Connection) -> None:
        row = _row(conn, person_id)
        if row[2]:
            raise ServiceError(ErrorCode.CONFLICT, "the library owner cannot be removed", {"person_id": person_id})
        to = photos_to
        if to is None:
            to = conn.execute("SELECT person_id FROM People WHERE is_operator = 1").fetchone()[0]
        if to == person_id:
            raise invalid("photos_to", "choose someone else to have their photos")
        if conn.execute("SELECT 1 FROM People WHERE person_id = ?", (to,)).fetchone() is None:
            raise not_found("person", to)
        kept: dict[str, Any] = {"name": row[1], "created": row[3], "photos_to": to}
        for table, key, field in _OWNED:
            ids = [r[0] for r in conn.execute(f"SELECT {key} FROM {table} WHERE owner_id = ?", (person_id,))]
            kept[field] = ids
            conn.execute(f"UPDATE {table} SET owner_id = ? WHERE owner_id = ?", (to, person_id))
        kept["shared_albums"] = _shared(conn, person_id)
        for album_id in kept["shared_albums"]:
            raw = conn.execute("SELECT shared_with FROM Albums WHERE id = ?", (album_id,)).fetchone()[0]
            ids = [i for i in json.loads(raw or "[]") if i != person_id]
            conn.execute("UPDATE Albums SET shared_with = ? WHERE id = ?", (json.dumps(ids), album_id))
        for pid in kept["photos"]:
            audit_route.record_change(ctx, conn, "photo", pid, "owner_id", person_id, to)
        conn.execute("DELETE FROM People WHERE person_id = ?", (person_id,))
        out["change_id"] = audit_route.record_change(ctx, conn, "person", person_id, "removed", kept, None)
        out.update(person=_person(row), photos_to=to, photos_moved=len(kept["photos"]),
                   sources_moved=len(kept["sources"]))
    runtime.db().write(change)
    return out


def restore_person(ctx: RequestContext, person_id: Any) -> Person:
    def change(conn: sqlite3.Connection) -> None:
        if conn.execute("SELECT 1 FROM People WHERE person_id = ?", (person_id,)).fetchone():
            raise ServiceError(ErrorCode.CONFLICT, "that person is not removed", {"person_id": person_id})
        found = conn.execute("SELECT id, old_value FROM ChangeLog WHERE target_type = 'person' AND target_id = ? "
                             "AND field = 'removed' AND old_value IS NOT NULL ORDER BY id DESC LIMIT 1", (str(person_id),)).fetchone()
        if found is None:
            raise not_found("person", person_id)
        kept = json.loads(found[1])
        name = _clean(conn, kept["name"], None)
        conn.execute("INSERT INTO People (person_id, name, is_operator, created_timestamp) VALUES (?, ?, 0, ?)",
                     (person_id, name, kept["created"]))
        to = kept["photos_to"]
        for table, key, field in _OWNED:        # only what still belongs where it was moved
            for item in kept.get(field, []):
                hit = conn.execute(f"UPDATE {table} SET owner_id = ? WHERE {key} = ? AND owner_id = ?",
                                   (person_id, item, to)).rowcount
                if hit and table == "PhotoIds":
                    audit_route.record_change(ctx, conn, "photo", item, "owner_id", to, person_id)
        for album_id in kept.get("shared_albums", []):
            raw = conn.execute("SELECT shared_with FROM Albums WHERE id = ?", (album_id,)).fetchone()
            if raw is not None:
                ids = json.loads(raw[0] or "[]")
                if person_id not in ids:
                    conn.execute("UPDATE Albums SET shared_with = ? WHERE id = ?",
                                 (json.dumps(ids + [person_id]), album_id))
        audit_route.record_change(ctx, conn, "person", person_id, "removed", None, kept, undoes_change_id=found[0])
    runtime.db().write(change)
    return _get(person_id)
