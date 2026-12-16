"""Saved filters (SavedQueries), with the locked system filters, "Used in", and the filter bar's shortcuts and
defaults (DatabaseMetadata.filter_shortcuts and filter_defaults, this module's own settings columns)."""
from __future__ import annotations

import copy
import json
import sqlite3
from typing import Any

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, invalid, not_found
from core.contracts.paging import check_page_size, decode_cursor, encode_cursor
from core.contracts.shapes import FilterId, JobId, Page
from core.db.connection import utc_now
from core.filters import _query as q
from core.filters._check import KINDS, check_filter, check_levels, check_sort, make_filter, rule, small_page, walk_rules
from core.filters._photos import count
from core.filters.service import (DEFAULT_SHORTCUTS, AlbumEffect, Filter, FilterBarShortcuts, FilterDefaults,
                                  FilterDefaultsChange, FilterUsage, SavedFilter, SavedFilterInfo, SavedFilterSaved,
                                  SortKey)
from core.shared import runtime
from core.shared.audit_route import record_change

SECTIONS = ("when", "where", "what", "marks", "date_quality")
DEFAULTS: FilterDefaults = {"default_radius_m": 100, "default_holiday_ids": [], "default_group_by": [],
                            "immediate_write_limit": 200}


def _issues(*issues: str) -> Filter:
    return make_filter(rule("issue", issues=list(issues)), include_in_review=True)


def _pending_level(level: int) -> Filter:
    return make_filter(rule("review_status", statuses=["Pending"]), rule("date_level", levels=[level]),
                       include_in_review=True)


SYSTEM_FILTERS: list[tuple[str, str, Filter]] = [
    ("Needs a date", "Photos with no date, or only a month or year", _issues("no_date", "partial_date")),
    ("Level 2 dates", "Waiting for review: probably right", _pending_level(2)),
    ("Level 3 dates", "Waiting for review: a fair guess", _pending_level(3)),
    ("Level 4 dates", "Waiting for review: weak clues", _pending_level(4)),
    ("Level 5 dates", "Waiting for review: no real clue", _pending_level(5)),
    ("Before 1900", "Dates before 1900", _issues("before_1900")),
    ("Problems", "Dates that disagree or look wrong",
     _issues("dates_disagree", "midnight", "lone_date", "batch_stamped_time", "unset_clock", "impossible_date",
             "outlier", "sidecar_date_from_modified")),
    ("Places disagree", "Positions that disagree", _issues("places_disagree")),
    ("Notes files disagree", "Sidecar files that disagree with the photo",
     _issues("sidecar_conflict", "stale_sidecar", "metadata_conflict")),
    ("Duplicates", "Likely duplicates", _issues("likely_duplicate")),
    ("Similar photos", "Similar-photo stacks", _issues("similar_stack")),
    ("Underwater check", "Underwater photos to check", _issues("underwater_check")),
]
"""The Needs review lists, shipped as locked saved filters (Spec 3, System filters)."""


def _db() -> Any:
    return runtime.db()


def ensure_system_filters(ctx: RequestContext) -> None:
    """A database without system filters gets the shipped ones (a migrated database brings its own)."""
    if _db().query_one("SELECT 1 FROM SavedQueries WHERE is_system = 1 LIMIT 1"):
        return

    def seed(conn: sqlite3.Connection) -> None:
        if conn.execute("SELECT 1 FROM SavedQueries WHERE is_system = 1 LIMIT 1").fetchone():
            return
        for name, description, f in SYSTEM_FILTERS:
            if conn.execute("SELECT 1 FROM SavedQueries WHERE name = ?", (name,)).fetchone():
                continue
            cur = conn.execute("INSERT INTO SavedQueries (name, description, query_json, is_system, created_date, "
                               "owner_id) VALUES (?, ?, ?, 1, ?, ?)",
                               (name, description, _stored(f, [], []), utc_now(), ctx.user_id))
            record_change(ctx, conn, "saved_filter", cur.lastrowid, "saved_filter", None,
                          {"name": name, "filter": f, "is_system": True})
    _db().write(seed)


def _stored(f: Filter, group_by: list[str], sort: list[SortKey]) -> str:
    return json.dumps({**f, "group_by": group_by, "sort": sort}, sort_keys=True)


def _row(filter_id: Any, conn: sqlite3.Connection | None = None) -> Any:
    sql, args = "SELECT * FROM SavedQueries WHERE id = ?", (filter_id,)
    r = conn.execute(sql, args).fetchone() if conn else _db().query_one(sql, args)
    if r is None or isinstance(filter_id, bool):
        raise not_found("saved filter", filter_id)
    return r


def _extras(r: Any) -> tuple[list[str], list[SortKey]]:
    try:
        data = json.loads(r["query_json"])
    except ValueError:
        data = {}
    data = data if isinstance(data, dict) else {}
    return list(data.get("group_by") or []), list(data.get("sort") or [])


# --- Used in ---------------------------------------------------------------------------------

def album_path(comp: q.Compiler, album_id: int) -> list[str]:
    albums, path, seen = comp.albums(), [], set()
    a = albums.get(album_id)
    while a is not None and a["id"] not in seen:
        seen.add(a["id"])
        path.insert(0, a["album_name"])
        a = albums.get(a["parent_id"])
    return path


def usage(filter_id: int, comp: q.Compiler | None = None) -> list[FilterUsage]:
    comp = comp or q.Compiler()
    out: list[FilterUsage] = []
    for r in _db().query("SELECT id, membership, filter_id, suggest_filter_id FROM Albums "
                         "WHERE filter_id = ? OR suggest_filter_id = ? ORDER BY id", (filter_id, filter_id)):
        if r["membership"] == "filter" and r["filter_id"] == filter_id:
            out.append({"album_id": r["id"], "path": album_path(comp, r["id"]), "role": "filter"})
        if r["suggest_filter_id"] == filter_id:
            out.append({"album_id": r["id"], "path": album_path(comp, r["id"]), "role": "suggestion"})
    return out


def _info(r: Any, comp: q.Compiler) -> SavedFilterInfo:
    return {"filter_id": r["id"], "name": r["name"], "description": r["description"],
            "is_system": bool(r["is_system"]), "used_in_count": len(usage(r["id"], comp))}


def _full(r: Any, comp: q.Compiler | None = None) -> SavedFilter:
    group_by, sort = _extras(r)
    return {**_info(r, comp or q.Compiler()), "filter": q.stored_filter(r["query_json"]),  # type: ignore[typeddict-item]
            "group_by": group_by, "sort": sort}


# --- Reading ---------------------------------------------------------------------------------

def list_saved_filters(ctx: RequestContext, cursor: str | None, page_size: int | None) -> Page[SavedFilterInfo]:
    ensure_system_filters(ctx)
    size = check_page_size(page_size)
    pos = decode_cursor(cursor)
    sql, params = "SELECT * FROM SavedQueries", []
    if pos is not None:
        if not isinstance(pos.get("s"), int) or not isinstance(pos.get("n"), str) or not isinstance(pos.get("i"), int):
            raise invalid("cursor", "the page cursor is not valid")
        sql += " WHERE (CASE WHEN is_system = 1 THEN 0 ELSE 1 END, lower(name), id) > (?, ?, ?)"
        params = [pos["s"], pos["n"], pos["i"]]
    rows = _db().query(sql + " ORDER BY CASE WHEN is_system = 1 THEN 0 ELSE 1 END, lower(name), id LIMIT ?",
                       params + [size + 1])
    total = int(_db().query_one("SELECT COUNT(*) FROM SavedQueries")[0])
    comp = q.Compiler()
    items = [_info(r, comp) for r in rows[:size]]
    nxt = ""
    if len(rows) > size:
        last = rows[size - 1]
        nxt = encode_cursor({"s": 0 if last["is_system"] else 1, "n": last["name"].lower(), "i": last["id"]})
    return {"items": items, "next_cursor": nxt, "total": total}


def get_saved_filter(ctx: RequestContext, filter_id: FilterId) -> SavedFilter:
    return _full(_row(filter_id))


def list_filter_usage(ctx: RequestContext, filter_id: FilterId, cursor: str | None,
                      page_size: int | None) -> Page[FilterUsage]:
    _row(filter_id)
    return small_page(usage(filter_id), cursor, page_size)


# --- Changing --------------------------------------------------------------------------------

def _clean_name(name: Any) -> str:
    if not isinstance(name, str) or not name.strip():
        raise invalid("name", "a saved filter needs a name")
    if len(name.strip()) > 100:
        raise invalid("name", "at most 100 characters")
    return name.strip()


def _name_free(conn: sqlite3.Connection, name: str, other_than: int | None = None) -> None:
    r = conn.execute("SELECT id FROM SavedQueries WHERE name = ? COLLATE NOCASE AND id IS NOT ?",
                     (name, other_than)).fetchone()
    if r is not None:
        raise ServiceError(ErrorCode.CONFLICT, f"a saved filter is already named {name}", {"filter_id": r[0]})


def create_saved_filter(ctx: RequestContext, name: str, filter: Filter, description: str | None,
                        group_by: list[str] | None, sort: list[SortKey] | None) -> SavedFilter:
    clean = _clean_name(name)
    f = check_filter(filter)
    levels = check_levels(group_by, most=2, allow_empty=True)
    keys = check_sort(sort)
    if description is not None and not isinstance(description, str):
        raise invalid("description", "text or nothing")

    def create(conn: sqlite3.Connection) -> int:
        _name_free(conn, clean)
        cur = conn.execute("INSERT INTO SavedQueries (name, description, query_json, is_system, created_date, "
                           "owner_id) VALUES (?, ?, ?, 0, ?, ?)",
                           (clean, description, _stored(f, levels, keys), utc_now(), ctx.user_id))
        record_change(ctx, conn, "saved_filter", cur.lastrowid, "saved_filter", None,
                      {"name": clean, "description": description, "filter": f, "group_by": levels, "sort": keys})
        return int(cur.lastrowid)
    return _full(_row(_db().write(create)))


def create_saved_filter_copy(ctx: RequestContext, filter_id: FilterId, name: str) -> SavedFilter:
    src = _full(_row(filter_id))
    return create_saved_filter(ctx, name, src["filter"], src["description"], src["group_by"], src["sort"])


def _not_system(r: Any) -> None:
    if r["is_system"]:
        raise ServiceError(ErrorCode.CONFLICT, "system filters cannot be changed, renamed or deleted; copy one instead",
                           {"filter_id": r["id"]})


def _members(comp: q.Compiler, album_id: int) -> q.Sql:
    return q.join_sql([(q.base(True, comp.counting), []), comp.album_own(album_id)], "AND")


def album_effect(comp_before: q.Compiler, comp_after: q.Compiler, album_id: int) -> AlbumEffect:
    before, after = _members(comp_before, album_id), _members(comp_after, album_id)
    joined = count(q.join_sql([after, (f"NOT {before[0]}", before[1])], "AND"))
    left = count(q.join_sql([before, (f"NOT {after[0]}", after[1])], "AND"))
    return {"album_id": album_id, "path": album_path(comp_before, album_id), "join": joined, "leave": left,
            "before": count(before), "after": count(after)}


def preview_update_saved_filter(ctx: RequestContext, filter_id: FilterId, filter: Filter) -> Page[AlbumEffect]:
    r = _row(filter_id)
    _not_system(r)
    f = check_filter(filter)
    before, after = q.Compiler(counting=True), q.Compiler(counting=True)
    after.use_instead(filter_id, f)
    rows = [album_effect(before, after, u["album_id"]) for u in usage(filter_id, before) if u["role"] == "filter"]
    return {"items": rows, "next_cursor": "", "total": len(rows)}


def refers_to_itself(filter_id: int, new: Filter) -> bool:
    """Would an album using this filter reach itself through In album (directly, through sub-albums, or through
    the filters of the filter albums it names)?"""
    comp = q.Compiler()
    users = {u["album_id"] for u in usage(filter_id, comp) if u["role"] == "filter"}
    todo: list[Filter] = [new]
    seen_albums: set[int] = set()
    while todo:
        f = todo.pop()
        for r in walk_rules(f):
            if r["kind"] != "in_album":
                continue
            for a in r["album_ids"]:
                reach = comp.subtree(a) if r.get("include_sub_albums") else [a]
                for b in reach:
                    if b in users:
                        return True
                    row = comp.albums().get(b)
                    if b in seen_albums or row is None:
                        continue
                    seen_albums.add(b)
                    if row["membership"] == "filter":
                        other = comp.saved_filter(row["filter_id"])
                        if other is not None:
                            todo.append(other)
    return False


def update_saved_filter(ctx: RequestContext, filter_id: FilterId, name: str | None, filter: Filter | None,
                        description: str | None, group_by: list[str] | None,
                        sort: list[SortKey] | None) -> SavedFilterSaved:
    r = _row(filter_id)
    _not_system(r)
    clean = _clean_name(name) if name is not None else None
    f = check_filter(filter) if filter is not None else None
    levels = check_levels(group_by, most=2, allow_empty=True) if group_by is not None else None
    keys = check_sort(sort) if sort is not None else None
    if description is not None and not isinstance(description, str):
        raise invalid("description", "text or nothing")
    if f is not None and refers_to_itself(filter_id, f):
        raise ServiceError(ErrorCode.CONFLICT, "an album using this filter would refer to itself through In album",
                           {"filter_id": filter_id})

    def update(conn: sqlite3.Connection) -> bool:
        row = _row(filter_id, conn)
        old_filter = q.stored_filter(row["query_json"])
        old_levels, old_sort = _extras(row)
        new_filter, new_levels, new_sort = f or old_filter, levels if levels is not None else old_levels, \
            keys if keys is not None else old_sort
        if clean is not None and clean != row["name"]:
            _name_free(conn, clean, filter_id)
            conn.execute("UPDATE SavedQueries SET name = ? WHERE id = ?", (clean, filter_id))
            record_change(ctx, conn, "saved_filter", filter_id, "name", row["name"], clean)
        if description is not None and description != row["description"]:
            conn.execute("UPDATE SavedQueries SET description = ? WHERE id = ?", (description, filter_id))
            record_change(ctx, conn, "saved_filter", filter_id, "description", row["description"], description)
        changes = [("filter", old_filter, new_filter), ("group_by", old_levels, new_levels),
                   ("sort", old_sort, new_sort)]
        if any(old != new for _, old, new in changes):
            conn.execute("UPDATE SavedQueries SET query_json = ? WHERE id = ?",
                         (_stored(new_filter, new_levels, new_sort), filter_id))
            for field, old, new in changes:
                record_change(ctx, conn, "saved_filter", filter_id, field, old, new)
        return new_filter != old_filter
    tree_changed = _db().write(update)
    job_id: JobId | None = None
    if tree_changed and any(u["role"] == "filter" for u in usage(filter_id)):
        import core.albums.service as albums
        job_id = albums.start_update_filter_albums(ctx, filter_id)
    return {"saved_filter": _full(_row(filter_id)), "job_id": job_id}


def delete_saved_filter(ctx: RequestContext, filter_id: FilterId) -> None:
    r = _row(filter_id)
    _not_system(r)
    users = usage(filter_id)
    if users:
        raise ServiceError(ErrorCode.CONFLICT, "albums use this filter; change them first",
                           {"albums": sorted({u["album_id"] for u in users})})

    def delete(conn: sqlite3.Connection) -> None:
        row = _row(filter_id, conn)
        group_by, sort = _extras(row)
        conn.execute("DELETE FROM SavedQueries WHERE id = ?", (filter_id,))
        record_change(ctx, conn, "saved_filter", filter_id, "saved_filter",
                      {"name": row["name"], "description": row["description"],
                       "filter": q.stored_filter(row["query_json"]), "group_by": group_by, "sort": sort}, None)
        shortcuts = _setting(conn, "filter_shortcuts", [])
        kept = [s for s in shortcuts if s != f"filter:{filter_id}"]
        if kept != shortcuts:
            _put_setting(ctx, conn, "filter_shortcuts", shortcuts, kept)
    _db().write(delete)


# --- Filter bar settings ---------------------------------------------------------------------

def _setting(conn: sqlite3.Connection | None, column: str, empty: Any) -> Any:
    sql = f"SELECT {column} FROM DatabaseMetadata WHERE id = 1"
    r = conn.execute(sql).fetchone() if conn else _db().query_one(sql)
    try:
        value = json.loads(r[0]) if r and r[0] else empty
    except ValueError:
        value = empty
    return value if isinstance(value, type(empty)) else copy.deepcopy(empty)


def _put_setting(ctx: RequestContext, conn: sqlite3.Connection, column: str, old: Any, new: Any) -> None:
    if old == new:
        return
    conn.execute(f"UPDATE DatabaseMetadata SET {column} = ? WHERE id = 1", (json.dumps(new),))
    record_change(ctx, conn, "setting", column, column, old, new)


def _bar(stored: list[str]) -> FilterBarShortcuts:
    """An empty stored list is the default five."""
    shortcuts = stored or list(DEFAULT_SHORTCUTS)
    return {"shortcuts": shortcuts, "is_default": shortcuts == DEFAULT_SHORTCUTS}


def get_filter_bar_shortcuts(ctx: RequestContext) -> FilterBarShortcuts:
    return _bar(_setting(None, "filter_shortcuts", []))


def set_filter_bar_shortcuts(ctx: RequestContext, shortcuts: list[str] | None) -> FilterBarShortcuts:
    if shortcuts is not None:
        if not isinstance(shortcuts, list) or any(not isinstance(s, str) for s in shortcuts) \
                or len(set(shortcuts)) != len(shortcuts):
            raise invalid("shortcuts", "a list with each shortcut once")
        for s in shortcuts:
            kind, _, value = s.partition(":")
            if kind == "section" and value in SECTIONS or kind == "rule" and value in KINDS:
                continue
            if kind == "filter" and value.isdigit():
                _row(int(value))
                continue
            raise invalid("shortcuts", f"{s} is not a section, rule or saved filter")
    new = [] if shortcuts is None or shortcuts == DEFAULT_SHORTCUTS else list(shortcuts)

    def put(conn: sqlite3.Connection) -> None:
        _put_setting(ctx, conn, "filter_shortcuts", _setting(conn, "filter_shortcuts", []), new)
    _db().write(put)
    return get_filter_bar_shortcuts(ctx)


def get_filter_defaults(ctx: RequestContext) -> FilterDefaults:
    stored = _setting(None, "filter_defaults", {})
    return {k: copy.deepcopy(stored.get(k, v)) for k, v in DEFAULTS.items()}  # type: ignore[return-value]


def set_filter_defaults(ctx: RequestContext, changes: FilterDefaultsChange) -> FilterDefaults:
    if not isinstance(changes, dict) or set(changes) - set(DEFAULTS):
        raise invalid("changes", "unknown filter default")

    def whole(v: Any) -> bool:
        return isinstance(v, int) and not isinstance(v, bool)
    if "default_radius_m" in changes and not (whole(changes["default_radius_m"])
                                              and 1 <= changes["default_radius_m"] <= 100_000):
        raise invalid("default_radius_m", "1 m to 100 km")
    if "immediate_write_limit" in changes and not (whole(changes["immediate_write_limit"])
                                                   and 0 <= changes["immediate_write_limit"] <= 10_000):
        raise invalid("immediate_write_limit", "0 to 10,000 photos")
    if "default_group_by" in changes:
        check_levels(changes["default_group_by"], most=2, allow_empty=True)
    if "default_holiday_ids" in changes:
        ids = changes["default_holiday_ids"]
        if not isinstance(ids, list) or any(not whole(i) for i in ids):
            raise invalid("default_holiday_ids", "a list of holiday IDs")
        for hid in ids:
            if _db().query_one("SELECT 1 FROM Holidays WHERE id = ?", (hid,)) is None:
                raise not_found("holiday", hid)

    def put(conn: sqlite3.Connection) -> None:
        old = _setting(conn, "filter_defaults", {})
        _put_setting(ctx, conn, "filter_defaults", old, {**old, **copy.deepcopy(dict(changes))})
    _db().write(put)
    return get_filter_defaults(ctx)


def drop_default_holiday(ctx: RequestContext) -> Any:
    """For delete_holiday: take a deleted holiday out of the default holidays, in its transaction."""
    def drop(conn: sqlite3.Connection, holiday_id: int) -> None:
        old = _setting(conn, "filter_defaults", {})
        ids = old.get("default_holiday_ids") or []
        if holiday_id in ids:
            _put_setting(ctx, conn, "filter_defaults", old,
                         {**old, "default_holiday_ids": [i for i in ids if i != holiday_id]})
    return drop
