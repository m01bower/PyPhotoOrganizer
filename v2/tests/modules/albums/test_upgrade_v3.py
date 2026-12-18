"""Schema 2 to 3 (CC-020, core/db/upgrade_v3.py): saved filters become smart albums, each smart
album owns its rules. Every rule of the upgrade, a failed upgrade leaving the database as it was,
and the time on 10,000 albums.

The schema 2 database is today's schema with the Albums table put back as version 2 has it (the
lines below are those of `git show version-2:v2/core/db/schema.sql`; only Albums changed).
"""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path

import pytest

from core.contracts.errors import ErrorCode, ServiceError
from core.db import upgrade_v3
from core.db.connection import SCHEMA_VERSION, _schema_sql, create_database, open_database

V3_TO_V2 = [
    ("    membership TEXT NOT NULL DEFAULT 'hand_picked' CHECK (membership IN ('hand_picked', 'filter')),"
     "  -- filter: a smart album [CC-018]\n",
     "    membership TEXT NOT NULL DEFAULT 'hand_picked' CHECK (membership IN ('hand_picked', 'filter', 'none')),\n"),
    ("    rules_json TEXT,                       -- a smart album's own rules: a C8 Filter as JSON [CC-018]\n"
     "    shared_with TEXT NOT NULL DEFAULT '[]',  -- who can see it besides the operator: person IDs as JSON [CC-019]\n",
     "    filter_id INTEGER REFERENCES SavedQueries(id),\n"
     "    scope TEXT CHECK (scope IS NULL OR scope IN ('parent', 'album', 'archive')),\n"),
    ("    CHECK (membership <> 'filter' OR rules_json IS NOT NULL)\n",
     "    CHECK (membership <> 'filter' OR (filter_id IS NOT NULL AND scope IS NOT NULL))\n"),
]
V2_INDEXES = ["CREATE INDEX idx_albums_active ON Albums(is_active);",
              "CREATE INDEX idx_albums_name ON Albums(album_name);",
              "CREATE INDEX idx_albums_parent ON Albums(parent_id, sort_order);",
              "CREATE INDEX idx_albums_filter ON Albums(filter_id);",
              "CREATE INDEX idx_albums_suggest ON Albums(suggest_filter_id);"]
STAMP = "2026-01-01T00:00:00Z"


def _v2_albums_sql() -> str:
    schema = _schema_sql()
    start = schema.index("CREATE TABLE Albums (")
    table = schema[start:schema.index("\n);", start) + 3] + "\n"
    for new, old in V3_TO_V2:
        assert new in table, new
        table = table.replace(new, old)
    return table


def make_v2(path: Path) -> sqlite3.Connection:
    """A schema 2 database (empty but for the first rows), open with foreign keys off for filling."""
    create_database(path).close()
    con = sqlite3.connect(path, isolation_level=None)
    con.execute("PRAGMA foreign_keys = OFF")
    con.execute("DROP TABLE Albums")
    con.execute(_v2_albums_sql())
    for index in V2_INDEXES:
        con.execute(index)
    con.execute("PRAGMA user_version = 2")
    con.execute("UPDATE DatabaseMetadata SET schema_version = 2")
    return con


def flt(*nodes, include_in_review=False):
    return {"version": 1, "include_in_review": include_in_review,
            "root": {"type": "group", "negate": False, "items": [{"join": "and", "node": n} for n in nodes]}}


RATING = {"type": "rule", "kind": "rating", "number_ranges": [{"min": 4, "max": None}]}
VENICE = {"type": "rule", "kind": "gps_area", "area": {"shape": "place", "place_level": "city", "place_name": "Venice"}}


def saved(con, fid, name, f, *, system=False, owner=1):
    query = json.dumps({**f, "group_by": ["year"], "sort": []}) if isinstance(f, dict) else f
    con.execute("INSERT INTO SavedQueries (id, name, query_json, is_system, created_date, owner_id) "
                "VALUES (?, ?, ?, ?, ?, ?)", (fid, name, query, int(system), STAMP, owner))


def album(con, aid, name, parent=None, membership="hand_picked", filter_id=None, scope=None, order=0, **cols):
    fields = {"id": aid, "album_name": name, "created_timestamp": STAMP, "parent_id": parent,
              "membership": membership, "filter_id": filter_id, "scope": scope, "sort_order": order,
              "write_tags": int(membership == "hand_picked"), **cols}
    con.execute(f"INSERT INTO Albums ({', '.join(fields)}) VALUES ({', '.join('?' * len(fields))})",
                tuple(fields.values()))


def tab(con, node_ref, position):
    con.execute("INSERT INTO ViewerTabs (title, node_ref, position) VALUES (?, ?, ?)", (node_ref, node_ref, position))


def rows(db, sql, *args):
    return [tuple(r) for r in db.query(sql, args)]


@pytest.fixture
def upgraded(tmp_path):
    con = make_v2(tmp_path / "v2.db")
    saved(con, 10, "Venice", flt(VENICE))
    saved(con, 11, "Stars", flt(RATING))
    saved(con, 12, "Unused nice", flt(RATING, include_in_review=True), owner=1)
    saved(con, 13, "Suggest", flt(RATING))
    saved(con, 14, "Summer (2.x)", '{"month": [6, 7, 8]}')            # a 2.x query this app cannot read
    saved(con, 15, "Sys", flt(RATING), system=True)
    saved(con, 16, "Trips", flt(VENICE))                               # an album already has the name
    saved(con, 17, "Clash", flt(VENICE))                               # ...and "Clash (smart)" too
    album(con, 1, "Trips", membership="none", order=0, write_tags=0, is_pinned=1)
    album(con, 2, "Tuscany", parent=1, suggest_filter_id=13)
    album(con, 3, "Venice", parent=1, membership="filter", filter_id=10, scope="archive", order=1,
          group_by=json.dumps(["year"]))
    album(con, 4, "Stars here", parent=1, membership="filter", filter_id=11, scope="parent", order=2)
    album(con, 5, "Deep", parent=2)
    album(con, 6, "Stars in top", parent=5, membership="filter", filter_id=11, scope="album")
    album(con, 7, "Lost filter", membership="filter", filter_id=99, scope="archive", order=1)
    album(con, 8, "Clash", order=2)
    album(con, 9, "Clash (smart)", order=3)
    album(con, 10, "Stars top", membership="filter", filter_id=11, scope="parent", order=4)  # top: looks everywhere
    con.execute("UPDATE DatabaseMetadata SET filter_shortcuts = ?",
                (json.dumps(["rule:tag", "filter:10", "filter:12", "filter:15", "filter:13", "filter:14"]),))
    for n, ref in enumerate(["filter:10", "filter:12", "filter:15", "filter:14", "filter:11", "folder:x"]):
        tab(con, ref, n)
    con.close()
    db = open_database(tmp_path / "v2.db")
    yield db
    db.close()


def rules_of(db, aid):
    return json.loads(db.query_one("SELECT rules_json FROM Albums WHERE id = ?", (aid,))[0])


def test_version_and_table(upgraded):
    db = upgraded
    assert db.query_one("PRAGMA user_version")[0] == SCHEMA_VERSION
    assert db.query_one("SELECT schema_version FROM DatabaseMetadata")[0] == SCHEMA_VERSION
    cols = {r[1] for r in db.query("PRAGMA table_info(Albums)")}
    assert {"rules_json", "shared_with"} <= cols and not {"filter_id", "scope"} & cols
    indexes = {r[1] for r in db.query("PRAGMA index_list(Albums)")}
    assert {"idx_albums_active", "idx_albums_name", "idx_albums_parent", "idx_albums_suggest"} <= indexes
    assert "idx_albums_filter" not in indexes
    assert db.query("PRAGMA foreign_key_check") == []
    assert {r[0] for r in db.query("SELECT DISTINCT shared_with FROM Albums")} == {"[]"}
    with pytest.raises(sqlite3.IntegrityError):         # only two kinds now
        db.write(lambda c: c.execute("UPDATE Albums SET membership = 'none' WHERE id = 2"))
    with pytest.raises(sqlite3.IntegrityError):         # a smart album has rules
        db.write(lambda c: c.execute("UPDATE Albums SET membership = 'filter' WHERE id = 2"))


def test_a_filter_albums_own_their_rules_with_scope_folded_in(upgraded):
    db = upgraded
    assert rules_of(db, 3) == flt(VENICE)                                     # archive: the rules as they were
    assert db.query_one("SELECT group_by FROM Albums WHERE id = 3")[0] == json.dumps(["year"])
    within = {"type": "rule", "negate": False, "kind": "in_album", "include_sub_albums": True}
    parent = rules_of(db, 4)["root"]["items"]                                  # parent: AND in Trips, inside it
    assert parent[0] == {"join": "and", "node": flt(RATING)["root"]}
    assert parent[1] == {"join": "and", "node": {**within, "album_ids": [1]}}
    top = rules_of(db, 6)["root"]["items"]                                     # album: AND in the top album (Trips)
    assert top[1]["node"]["album_ids"] == [1]
    assert rules_of(db, 10) == flt(RATING)                                     # a top-level album looked everywhere
    assert rules_of(db, 7) == upgrade_v3.NOTHING                               # its saved filter was gone


def test_b_none_becomes_hand_picked(upgraded):
    assert rows(upgraded, "SELECT membership, write_tags, is_pinned FROM Albums WHERE id = 1") == [("hand_picked", 1, 1)]
    assert {r[0] for r in upgraded.query("SELECT membership FROM Albums")} == {"hand_picked", "filter"}


def test_c_unused_saved_filters_become_top_level_smart_albums(upgraded):
    made = rows(upgraded, "SELECT album_name, parent_id, membership, write_tags, group_by, sort_order, owner_id "
                          "FROM Albums WHERE id > 10 ORDER BY id")
    assert made == [("Unused nice", None, "filter", 0, None, 5, 1),
                    ("Trips (smart)", None, "filter", 0, None, 6, 1),
                    ("Clash (smart 2)", None, "filter", 0, None, 7, 1)]
    nice = upgraded.query_one("SELECT id FROM Albums WHERE album_name = 'Unused nice'")[0]
    assert rules_of(upgraded, nice) == flt(RATING, include_in_review=True)    # grouping and sort left behind
    names = {r[0] for r in upgraded.query("SELECT album_name FROM Albums")}
    assert "Suggest" not in names and "Summer (2.x)" not in names and "Sys" not in names


def test_d_saved_filters_left(upgraded):
    left = rows(upgraded, "SELECT id, name, is_system FROM SavedQueries WHERE id >= 10 ORDER BY id")
    assert left == [(13, "Suggest", 0), (14, "Summer (2.x)", 0), (15, "Sys", 1)]
    assert upgraded.query_one("SELECT suggest_filter_id FROM Albums WHERE id = 2")[0] == 13


def test_e_shortcuts_and_tabs(upgraded):
    shortcuts = json.loads(upgraded.query_one("SELECT filter_shortcuts FROM DatabaseMetadata")[0])
    assert shortcuts == ["rule:tag", "filter:15", "filter:13", "filter:14"]
    nice = upgraded.query_one("SELECT id FROM Albums WHERE album_name = 'Unused nice'")[0]
    tabs = [r[0] for r in upgraded.query("SELECT node_ref FROM ViewerTabs ORDER BY position")]
    assert tabs == ["album:3", f"album:{nice}", "filter:15", "filter:14", "album:4", "folder:x"]


def test_an_upgrade_that_fails_leaves_schema_2(tmp_path, monkeypatch):
    con = make_v2(tmp_path / "v2.db")
    saved(con, 10, "Venice", flt(VENICE))
    album(con, 1, "Venice", membership="filter", filter_id=10, scope="archive")
    con.close()

    def broken(*args):
        raise ServiceError(ErrorCode.PRECONDITION_FAILED, "stop")
    monkeypatch.setattr(upgrade_v3, "_move", broken)
    with pytest.raises(ServiceError):
        open_database(tmp_path / "v2.db")
    con = sqlite3.connect(tmp_path / "v2.db")
    assert con.execute("PRAGMA user_version").fetchone()[0] == 2
    assert con.execute("SELECT membership, filter_id, scope FROM Albums").fetchall() == [("filter", 10, "archive")]
    assert con.execute("SELECT COUNT(*) FROM SavedQueries WHERE id = 10").fetchone()[0] == 1
    con.close()


def test_ten_thousand_albums_upgrade_in_moments(tmp_path):
    con = make_v2(tmp_path / "big.db")
    con.execute("BEGIN")
    for fid in range(1, 301):                   # some used by albums, the rest become albums
        saved(con, fid, f"Filter {fid}", flt({**RATING, "number_ranges": [{"min": fid % 5, "max": None}]}))
    aid, used = 0, set()
    for top in range(100):
        aid += 1
        album(con, aid, f"Top {top}", membership="none", order=top)
        holder = aid
        for k in range(99):
            aid += 1
            if k % 2:
                used.add(1 + aid % 100)
                album(con, aid, f"Smart {aid}", parent=holder, membership="filter", filter_id=1 + aid % 100,
                      scope="parent" if k % 4 == 1 else "archive", order=k)
            else:
                album(con, aid, f"Picked {aid}", parent=holder, order=k)
    con.execute("COMMIT")
    con.close()
    started = time.perf_counter()
    db = open_database(tmp_path / "big.db")
    took = time.perf_counter() - started
    try:
        assert db.query_one("SELECT COUNT(*) FROM Albums")[0] == 10_000 + 300 - len(used)
        assert db.query_one("SELECT COUNT(*) FROM Albums WHERE membership = 'filter' AND rules_json IS NULL")[0] == 0
        assert db.query_one("SELECT COUNT(*) FROM SavedQueries WHERE is_system = 0")[0] == 0
        assert took < 10, f"the upgrade took {took:.1f} s"
    finally:
        db.close()
