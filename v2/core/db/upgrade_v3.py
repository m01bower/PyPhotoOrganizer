"""Schema 2 to 3 (CC-020): saved filters become smart albums; each smart album owns its rules.

What: one transaction that rebuilds Albums to its schema 3 form and moves the operator's
saved filters into albums:
a. every filter album gets its own copy of its saved filter's rules (rules_json); where it
   looked ("scope") becomes a rule: scope "parent" adds "in album <parent>, and inside it",
   scope "album" the same for the top album, both joined with "and" to the old rules;
b. an album of the old third kind ("none": holds albums only) becomes hand-picked;
c. each of the operator's saved filters (is_system 0) that no album used, as its filter or
   its suggestion filter, becomes a top-level smart album with the same name ("<name> (smart)", "(smart 2)"... when
   an album already has it), last at the top level, Write as tags off, no grouping (a saved
   filter whose JSON this app cannot read is left as it is);
d. the operator's saved filters are then deleted, except a hand-picked album's suggestion
   filter (kept for its suggestions); the system filters stay;
e. filter-bar shortcuts to a deleted filter are dropped, and a viewer tab on one opens the
   album made from it or the first album that used it ("album:<id>").
Why: D-44, two kinds of album; editing one album's rules never changes another.
Outcome: the database at schema 3, or unchanged if anything fails. Set-based SQL plus one
pass over the albums and saved filters (no per-photo work), so a library with 10,000 albums
upgrades in moments.
"""
from __future__ import annotations

import json
import sqlite3
from typing import Any

from core.contracts.errors import ErrorCode, ServiceError

NOTHING = {"version": 1, "include_in_review": False, "root": {"type": "group", "negate": False, "items": [
    {"join": "and", "node": {"type": "rule", "negate": False, "kind": "in_album", "album_ids": [0],
                             "include_sub_albums": False}}]}}
"""Rules that match no photo: for a filter album whose saved filter is missing (album 0 never exists)."""


def _rules(query_json: str | None) -> dict[str, Any] | None:
    """The Filter part of a saved filter's query_json (which also holds its grouping and sort)."""
    try:
        data = json.loads(query_json or "")
    except ValueError:
        return None
    if not isinstance(data, dict) or not isinstance(data.get("root"), dict):
        return None
    return {"version": int(data.get("version", 1)), "include_in_review": bool(data.get("include_in_review", False)),
            "root": data["root"]}


def _with_album(rules: dict[str, Any], album_id: int) -> dict[str, Any]:
    """The rules joined with "and" to "in album <album_id>, and inside it" (the old scope)."""
    within = {"type": "rule", "negate": False, "kind": "in_album", "album_ids": [album_id], "include_sub_albums": True}
    root = {"type": "group", "negate": False,
            "items": [{"join": "and", "node": rules["root"]}, {"join": "and", "node": within}]}
    return {**rules, "root": root}


def _new_albums_sql(schema_sql: str) -> str:
    start = schema_sql.index("CREATE TABLE Albums (")
    return schema_sql[start:schema_sql.index("\n);", start) + 3].replace("CREATE TABLE Albums (",
                                                                         "CREATE TABLE Albums_new (", 1)


def upgrade(conn: sqlite3.Connection, schema_sql: str) -> None:
    """Bring a schema 2 database to schema 3 in one transaction (foreign keys checked at the end)."""
    columns = {r[1] for r in conn.execute("PRAGMA table_info(Albums)")}
    move = "filter_id" in columns           # no Albums table, or already schema 3's: only the version moves
    indexes = [line for line in schema_sql.splitlines() if line.startswith("CREATE INDEX") and " ON Albums(" in line]
    conn.execute("PRAGMA foreign_keys = OFF")
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            if move:
                _move(conn, schema_sql, indexes)
            if conn.execute("PRAGMA foreign_key_check").fetchone() is not None:
                raise ServiceError(ErrorCode.PRECONDITION_FAILED, "the database upgrade found broken links")
            conn.execute("PRAGMA user_version = 3")
            conn.execute("UPDATE DatabaseMetadata SET schema_version = 3 WHERE id = 1")
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise
    finally:
        conn.execute("PRAGMA foreign_keys = ON")


def _move(conn: sqlite3.Connection, schema_sql: str, indexes: list[str]) -> None:
    albums = {r["id"]: dict(r) for r in conn.execute("SELECT id, parent_id, membership, filter_id, scope FROM Albums")}
    saved = {r["id"]: dict(r) for r in conn.execute("SELECT id, name, query_json, is_system, owner_id FROM SavedQueries")}

    def top(aid: int) -> int:
        seen = {aid}
        while albums[aid]["parent_id"] in albums and albums[aid]["parent_id"] not in seen:
            aid = albums[aid]["parent_id"]
            seen.add(aid)
        return aid

    # a. each filter album's own rules, its scope folded in
    rules_of: list[tuple[int, str]] = []
    for aid, a in albums.items():
        if a["membership"] != "filter":
            continue
        rules = _rules(saved.get(a["filter_id"], {}).get("query_json")) or NOTHING
        parent = a["parent_id"] if a["parent_id"] in albums else None
        if parent is not None and a["scope"] == "parent":
            rules = _with_album(rules, parent)
        elif parent is not None and a["scope"] == "album":
            rules = _with_album(rules, top(aid))
        rules_of.append((aid, json.dumps(rules)))

    # the new table, with every row (b: none becomes hand-picked)
    conn.execute(_new_albums_sql(schema_sql))
    new_cols = [r[1] for r in conn.execute("PRAGMA table_info(Albums_new)")]
    old_cols = {r[1] for r in conn.execute("PRAGMA table_info(Albums)")}
    conn.execute("CREATE TEMP TABLE upgrade_rules (id INTEGER PRIMARY KEY, rules_json TEXT NOT NULL)")
    conn.executemany("INSERT INTO upgrade_rules VALUES (?, ?)", rules_of)
    select = []
    for c in new_cols:
        if c == "membership":
            select.append("CASE a.membership WHEN 'none' THEN 'hand_picked' ELSE a.membership END")
        elif c == "write_tags":
            select.append("CASE a.membership WHEN 'none' THEN 1 ELSE a.write_tags END")
        elif c == "rules_json":
            select.append("(SELECT r.rules_json FROM upgrade_rules r WHERE r.id = a.id)")
        elif c in old_cols:
            select.append(f"a.{c}")
        else:
            select.append("NULL" if c != "shared_with" else "'[]'")
    conn.execute(f"INSERT INTO Albums_new ({', '.join(new_cols)}) SELECT {', '.join(select)} FROM Albums a")
    conn.execute("DROP TABLE upgrade_rules")
    conn.execute("DROP TABLE Albums")
    conn.execute("ALTER TABLE Albums_new RENAME TO Albums")
    for index in indexes:
        conn.execute(index)

    # c. unused saved filters of the operator's own become top-level smart albums
    used = {a["filter_id"] for a in albums.values() if a["membership"] == "filter"}
    suggest = {r[0] for r in conn.execute("SELECT suggest_filter_id FROM Albums WHERE suggest_filter_id IS NOT NULL")}
    taken = {r[0].lower() for r in conn.execute("SELECT album_name FROM Albums")}
    order = conn.execute("SELECT COALESCE(MAX(sort_order), -1) FROM Albums WHERE parent_id IS NULL").fetchone()[0]
    now = conn.execute("SELECT strftime('%Y-%m-%dT%H:%M:%SZ', 'now')").fetchone()[0]
    made: dict[int, int] = {}
    for fid, f in sorted(saved.items()):
        if f["is_system"] or fid in used or fid in suggest:
            continue
        rules = _rules(f["query_json"])
        if rules is None:
            continue                      # not a filter this app can read (kept as it is)
        name, n = f["name"], 1
        while name.lower() in taken:
            name = f"{f['name']} (smart)" if n == 1 else f"{f['name']} (smart {n})"
            n += 1
        taken.add(name.lower())
        order += 1
        made[fid] = int(conn.execute(
            "INSERT INTO Albums (album_name, created_timestamp, parent_id, owner_id, membership, rules_json, "
            "write_tags, sort_order) VALUES (?, ?, NULL, ?, 'filter', ?, 0, ?)",
            (name, now, f["owner_id"] or 1, json.dumps(rules), order)).lastrowid)

    # d. the operator's saved filters go, but a suggestion filter and one this app cannot read
    gone = [fid for fid, f in saved.items() if not f["is_system"] and fid not in suggest
            and (fid in used or fid in made)]
    conn.executemany("DELETE FROM SavedQueries WHERE id = ?", [(fid,) for fid in gone])

    # e. shortcuts and tabs that pointed at a deleted filter
    gone_refs = {f"filter:{fid}" for fid in gone}
    row = conn.execute("SELECT filter_shortcuts FROM DatabaseMetadata WHERE id = 1").fetchone()
    if row is not None:
        try:
            shortcuts = json.loads(row[0] or "[]")
        except ValueError:
            shortcuts = []
        if isinstance(shortcuts, list) and any(s in gone_refs for s in shortcuts):
            conn.execute("UPDATE DatabaseMetadata SET filter_shortcuts = ? WHERE id = 1",
                         (json.dumps([s for s in shortcuts if s not in gone_refs]),))
    first_user = {}
    for aid in sorted(albums, reverse=True):
        if albums[aid]["membership"] == "filter":
            first_user[albums[aid]["filter_id"]] = aid
    for fid in gone:
        conn.execute("UPDATE ViewerTabs SET node_ref = ? WHERE node_ref = ?",
                     (f"album:{made.get(fid, first_user.get(fid))}", f"filter:{fid}"))
