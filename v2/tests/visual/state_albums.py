"""State for the album boards (AlbumTree, AlbumHandPicked, AddToAlbum...): the mockups' album tree.

What: the sample library's four albums become part of the tree the boards draw (CC-018: two kinds,
smart albums own their rules), and the rest of that tree is added:

    Grandkids              hand-picked, pinned
    Kitchen frame          smart (four stars and up), pinned, exported to the frame
    Events                 hand-picked, holding albums only
        Birthday dinner 2025, Venice weekend 2019   hand-picked with photos
    Italy                  album 1 (was Trips), hand-picked, protected
        Best of Italy      album 4 (was Best of), smart: rating 4+ AND in Italy (with what is
                           inside it) AND Red X not marked; shared with Anna and Sam
        Florence, Lake Como                 hand-picked with photos
        Tuscany            album 2 (was Tuscany 2019), hand-picked, exported, suggestions from
                           the saved filter "Four stars and up"
        Venice             album 3 (was Venice 2022), hand-picked with the Venice photos
    My Homes > Lake house  hand-picked (the 1987 Lake house scans)
    Sunsets                smart: Tag or caption "sunset" (three photos are tagged Sunset)
    Family                 hand-picked (the Family scans)

Why: the sample library's tree (Trips, Tuscany 2019, Venice 2022, Best of) is the contract tests'
and is not the tree the boards show.
"""
from __future__ import annotations

import json
import sqlite3

STAMP = "2026-12-01T10:00:00Z"
SAM = 3


def _rules(*nodes: dict) -> str:
    return json.dumps({"version": 1, "include_in_review": False,
                       "root": {"type": "group", "negate": False,
                                "items": [{"join": "and", "node": n} for n in nodes]}})


FOUR_UP = {"type": "rule", "kind": "rating", "number_ranges": [{"min": 4, "max": None}]}


def _album(conn: sqlite3.Connection, name: str, parent: int | None, membership: str, order: int, **cols: object) -> int:
    fields = {"album_name": name, "parent_id": parent, "membership": membership, "sort_order": order,
              "created_timestamp": STAMP, "write_tags": int(membership == "hand_picked"), **cols}
    names = ", ".join(fields)
    marks = ", ".join("?" for _ in fields)
    return conn.execute(f"INSERT INTO Albums ({names}) VALUES ({marks})", tuple(fields.values())).lastrowid or 0


def _members(conn: sqlite3.Connection, album_id: int, photo_ids: list[int]) -> None:
    conn.executemany("INSERT INTO AlbumMembers (album_id, photo_id, position, added_timestamp) VALUES (?, ?, ?, ?)",
                     [(album_id, pid, pos, STAMP) for pos, pid in enumerate(photo_ids, 1)])


def add(conn: sqlite3.Connection) -> None:
    conn.execute("INSERT OR IGNORE INTO People (person_id, name, is_operator, created_timestamp) "
                 "VALUES (?, 'Sam', 0, ?)", (SAM, STAMP))
    anna = conn.execute("SELECT person_id FROM People WHERE name = 'Anna'").fetchone()[0]

    grandkids = _album(conn, "Grandkids", None, "hand_picked", 0, is_pinned=1)
    _members(conn, grandkids, [43, 44, 45])
    kitchen = _album(conn, "Kitchen frame", None, "filter", 1, is_pinned=1, rules_json=_rules(FOUR_UP))
    conn.execute("UPDATE Albums SET (storage_root_id, export_enabled, export_shape, target_type, target_ref) = "
                 "(SELECT storage_root_id, 1, export_shape, target_type, target_ref FROM Albums WHERE id = 2) "
                 "WHERE id = ?", (kitchen,))
    events = _album(conn, "Events", None, "hand_picked", 2)
    for name, order, photos in (("Birthday dinner 2025", 0, [7, 8]), ("Venice weekend 2019", 1, [9, 10, 11])):
        _members(conn, _album(conn, name, events, "hand_picked", order), photos)

    # The sample's albums, renamed and moved into the Italy branch.
    conn.execute("UPDATE Albums SET album_name = 'Italy', is_protected = 1, sort_order = 3 WHERE id = 1")
    conn.execute("UPDATE Albums SET album_name = 'Best of Italy', parent_id = 1, sort_order = 0, rules_json = ?, "
                 "shared_with = ? WHERE id = 4",
                 (_rules(FOUR_UP, {"type": "rule", "kind": "in_album", "album_ids": [1], "include_sub_albums": True},
                         {"type": "rule", "kind": "red_x", "negate": True}), json.dumps([anna, SAM])))
    _members(conn, _album(conn, "Florence", 1, "hand_picked", 1), [2, 5, 8, 11])
    _members(conn, _album(conn, "Lake Como", 1, "hand_picked", 2), [16, 17, 18])
    conn.execute("UPDATE Albums SET album_name = 'Tuscany', sort_order = 3 WHERE id = 2")
    conn.execute("UPDATE Albums SET album_name = 'Venice', sort_order = 4, membership = 'hand_picked', "
                 "rules_json = NULL, write_tags = 1 WHERE id = 3")
    _members(conn, 3, list(range(19, 33)))

    homes = _album(conn, "My Homes", None, "hand_picked", 4)
    _members(conn, _album(conn, "Lake house", homes, "hand_picked", 0), [33, 34, 35, 36])
    _album(conn, "Sunsets", None, "filter", 5, write_tags=0,
           rules_json=_rules({"type": "rule", "kind": "text", "text": "sunset"}))
    conn.executemany("INSERT INTO PhotoTags (photo_id, tag, tag_path, origin, added_timestamp) "
                     "VALUES (?, 'Sunset', 'Sunset', 'operator', ?)", [(pid, STAMP) for pid in (6, 12, 26)])
    _members(conn, _album(conn, "Family", None, "hand_picked", 6), [37, 38, 39, 40, 41, 42])

    # Tuscany's suggestions come from a saved filter, the one use a saved filter keeps (CC-020).
    four_up = json.dumps({**json.loads(_rules(FOUR_UP)), "group_by": [], "sort": []})
    fid = conn.execute("INSERT INTO SavedQueries (name, query_json, is_system, created_date) "
                       "VALUES ('Four stars and up', ?, 0, ?)", (four_up, STAMP)).lastrowid
    conn.execute("UPDATE Albums SET suggest_filter_id = ? WHERE id = 2", (fid,))
