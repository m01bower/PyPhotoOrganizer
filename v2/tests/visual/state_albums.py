"""State for the album boards (AlbumTree, AlbumHandPicked, AlbumGrouped, AddToAlbum...): a fuller album tree.

What: a pinned, protected "Events" album holding two hand-picked albums; a suggestion filter
on the hand-picked "Tuscany 2019" (Four stars and up); and a filter album "Four stars by year"
grouped by year then month, so the tree shows generated sub-albums in italics.
Why: the sample library's four albums have no pinned or protected album, no suggestions and no
grouping, which the boards show.
"""
from __future__ import annotations

import json
import sqlite3

STAMP = "2026-12-01T10:00:00Z"


def _album(conn: sqlite3.Connection, name: str, parent: int | None, membership: str, order: int, **cols: object) -> int:
    fields = {"album_name": name, "parent_id": parent, "membership": membership, "sort_order": order,
              "created_timestamp": STAMP, **cols}
    names = ", ".join(fields)
    marks = ", ".join("?" for _ in fields)
    return conn.execute(f"INSERT INTO Albums ({names}) VALUES ({marks})", tuple(fields.values())).lastrowid or 0


def add(conn: sqlite3.Connection) -> None:
    events = _album(conn, "Events", None, "none", 0, is_pinned=1, is_protected=1)
    for name, order, photos in (("Birthday dinner 2025", 1, [7, 8]), ("Venice weekend 2019", 2, [9, 10, 11])):
        aid = _album(conn, name, events, "hand_picked", order)
        for pos, pid in enumerate(photos, 1):
            conn.execute("INSERT INTO AlbumMembers (album_id, photo_id, position, added_timestamp) VALUES (?, ?, ?, ?)",
                         (aid, pid, pos, STAMP))
    conn.execute("UPDATE Albums SET suggest_filter_id = 3 WHERE album_name = 'Tuscany 2019'")
    _album(conn, "Four stars by year", None, "filter", 5, filter_id=3, scope="archive",
           group_by=json.dumps(["year", "month"]), write_tags=0)
