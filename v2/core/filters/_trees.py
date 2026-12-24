"""Sidebar trees and the filter behind each node.

Every count is the count list_photos gives for get_node_filter(node): each tree
counts with the same base condition and the same rule SQL as the grid
(today's gotcha 19: tree counts must match the grid).
"""
from __future__ import annotations

import calendar
import json
import re
from typing import Any

from core.contracts.context import RequestContext
from core.contracts.errors import invalid, not_found
from core.contracts.shapes import Page
from core.filters import _query as q
from core.filters._check import COLOURS, feature_on, make_filter, rule, small_page
from core.filters._photos import MONTHS, count, count_filter, session_label
from core.filters._saved import ensure_system_filters, get_saved_filter
from core.filters.service import Filter, TreeName, TreeNode
from core.shared import runtime

RECENT_IMPORTS = 5
"""Recent imports: the newest import sessions."""
PREFIX = {"library": "library:", "needs_review": "filter:", "archive_folders": "date:", "places": "place:",
          "original_folders": "folder:", "import_sessions": "session:"}
NO_PLACE = "No place yet"
"""CC-096: the built-in list of photos without an approved place (a suggestion is not a place)."""
RATINGS_PREFIXES = ("rating:", "colour:", "flag:")


def _node(ref: str, label: str, n: int, has_children: bool) -> TreeNode:
    return {"node_ref": ref, "label": label, "count": n, "has_children": has_children}


def _visible() -> str:
    return q.base(False, counting=True)


def _count_of(ctx: RequestContext, ref: str) -> int:
    return count_filter(get_node_filter(ctx, ref))


def _grouped(select: str, joins: str, where: str, params: list[Any], group: str) -> list[Any]:
    return runtime.db().query(f"SELECT {select}, COUNT(DISTINCT p.photo_id) FROM PhotoFields p {joins} "
                              f"WHERE {_visible()} AND {where} GROUP BY {group} ORDER BY 1", params)


def recent_sessions() -> list[str]:
    """The sessions of the newest imports, newest first. An import has one session for each source, all with the
    import's own start time, so the imports are counted, not the sessions: one import of six cards is one import,
    and all of it is shown (CC-087). An import that brought no photo is not one of them (CC-089)."""
    rows = runtime.db().query("SELECT session_id FROM ImportSession WHERE start_timestamp IN (SELECT DISTINCT "
                              "start_timestamp FROM ImportSession WHERE session_id IN (SELECT import_session_id FROM "
                              "UniquePhotos UNION SELECT session_id FROM ImportStaging WHERE status = 'Queued') "
                              "ORDER BY start_timestamp DESC LIMIT ?) "
                              "ORDER BY start_timestamp DESC, session_id DESC", (RECENT_IMPORTS,))
    return [r[0] for r in rows]


def segments(path: str) -> list[str]:
    """An original folder's levels: 'D:/Cards/2019' -> ['D:', 'Cards', '2019']; '/home/x' -> ['/home', 'x']."""
    parts = path.split("/")
    if parts[0] == "" and len(parts) > 1:
        parts = ["/" + parts[1]] + parts[2:]
    return [s for s in parts if s != ""] or [path]


def list_tree_nodes(ctx: RequestContext, tree: TreeName, parent_ref: str | None, cursor: str | None,
                    page_size: int | None) -> Page[TreeNode]:
    if tree not in PREFIX and tree != "ratings_colours":
        raise invalid("tree", f"unknown tree {tree!r}")
    if parent_ref is not None:
        prefixes = (PREFIX[tree],) if tree in PREFIX else RATINGS_PREFIXES
        if not isinstance(parent_ref, str) or not parent_ref.startswith(prefixes):
            raise invalid("parent_ref", f"{parent_ref} is not a node of the {tree} tree")
    rows: list[TreeNode] = []
    if tree == "library":
        if parent_ref is None:
            rows = [_node("library:all", "All photos", _count_of(ctx, "library:all"), False),
                    _node("library:recent", "Recent imports", _count_of(ctx, "library:recent"), True),
                    _node("library:undated", "Undated", _count_of(ctx, "library:undated"), False)]
            if feature_on("map_places"):     # CC-096: photos without an approved place (suggestions do not count)
                rows.append(_node("library:no_place", NO_PLACE, _count_of(ctx, "library:no_place"), False))
        elif parent_ref == "library:recent":
            rows = _sessions(recent_sessions())
        else:
            raise not_found("node", parent_ref)
    elif tree == "import_sessions":
        if parent_ref is not None:
            raise not_found("node", parent_ref)
        rows = _sessions(None)
    elif tree == "needs_review":
        if parent_ref is not None:
            raise not_found("node", parent_ref)
        ensure_system_filters(ctx)        # shown in the order they are shipped in
        for r in runtime.db().query("SELECT id, name FROM SavedQueries WHERE is_system = 1 ORDER BY id"):
            rows.append(_node(f"filter:{r['id']}", r["name"], _count_of(ctx, f"filter:{r['id']}"), False))
    elif tree == "archive_folders":
        rows = _dates(parent_ref)
    elif tree == "places":
        rows = _places(parent_ref)
    elif tree == "original_folders":
        rows = _folders(parent_ref)
    else:
        if parent_ref is not None:
            raise not_found("node", parent_ref)
        rows = _marks()
    return small_page(rows, cursor, page_size)


def _sessions(only: list[str] | None) -> list[TreeNode]:
    """Import sessions with photos, newest first. A session counts every photo its filter shows (_session_filter,
    the import_session rule of _query.py): those of any of its revisions, those still in Needs review and those
    waiting for approval (CC-015). One grouped query for every session."""
    where, params = "", []
    if only is not None:
        if not only:
            return []
        where, params = f"AND m.sid IN ({', '.join('?' * len(only))})", list(only)
    members = ("SELECT import_session_id AS sid, photo_id FROM UniquePhotos WHERE import_session_id IS NOT NULL "
               "AND photo_id IS NOT NULL UNION SELECT session_id, photo_id FROM ImportStaging "
               "WHERE status = 'Queued' AND session_id IS NOT NULL AND photo_id IS NOT NULL")
    counts = dict(runtime.db().query(
        f"SELECT m.sid, COUNT(DISTINCT p.photo_id) FROM PhotoFields p JOIN ({members}) m ON m.photo_id = p.photo_id "
        f"WHERE {q.base(True, counting=True)} {where} GROUP BY m.sid", params))
    order = runtime.db().query("SELECT session_id FROM ImportSession ORDER BY start_timestamp DESC, session_id DESC")
    return [_node(f"session:{sid}", session_label(sid), counts[sid], False) for (sid,) in order if counts.get(sid)]


def _session_filter(sid: str) -> Filter:
    return make_filter(rule("import_session", session_ids=[sid]), include_in_review=True)   # CC-015


def _dates(parent_ref: str | None) -> list[TreeNode]:
    value = parent_ref[5:] if parent_ref else ""
    if not re.fullmatch(r"(\d{4}(-\d\d)?)?", value):
        raise not_found("node", parent_ref)
    width = {0: 4, 4: 7, 7: 10}[len(value)]
    where, params = f"length({q.T}) >= ?", [width]
    if value:
        where += f" AND {q.T} >= ? AND {q.T} < ?"
        params += [value, value + "~"]
    rows = _grouped(f"substr({q.T}, 1, {width})", "", where, params, "1")
    if parent_ref and not rows:
        raise not_found("node", parent_ref)
    out = []
    for key, n in rows:
        label = key if width == 4 else MONTHS[int(key[5:7]) - 1] if width == 7 else str(int(key[8:10]))
        out.append(_node(f"date:{key}", label, n, width < 10))
    return out


PLACE_LEVELS = ("country", "region", "city")


def _places(parent_ref: str | None) -> list[TreeNode]:
    parts = parent_ref[6:].split("|") if parent_ref else []
    if len(parts) >= 3 or any(not p for p in parts):
        raise not_found("node", parent_ref)
    column = PLACE_LEVELS[len(parts)]
    where = " AND ".join([f"g.{c} = ? COLLATE NOCASE" for c in PLACE_LEVELS[:len(parts)]]
                         + [f"g.{column} IS NOT NULL", f"g.{column} <> ''"])
    rows = _grouped(f"MIN(g.{column})", "JOIN PhotoGPS g ON g.photo_id = p.photo_id AND g.status = 'approved'",
                    where, parts, f"g.{column} COLLATE NOCASE")
    if parent_ref and not rows:
        raise not_found("node", parent_ref)
    return [_node("place:" + "|".join(parts + [k]), k, n, len(parts) < 2) for k, n in rows]


def _child_folder(base: str) -> str:
    """SQL for the child of base that f.folder_path lies in (the first level when base is '')."""
    fp = "f.folder_path"
    if base:
        rest = f"substr({fp}, {len(base) + 2})"
        return f"CASE WHEN instr({rest}, '/') > 0 THEN substr({fp}, 1, {len(base)} + instr({rest}, '/')) ELSE {fp} END"
    rest = f"CASE WHEN substr({fp}, 1, 1) = '/' THEN substr({fp}, 2) ELSE {fp} END"
    first = f"CASE WHEN instr({rest}, '/') > 0 THEN substr({rest}, 1, instr({rest}, '/') - 1) ELSE {rest} END"
    return f"(CASE WHEN substr({fp}, 1, 1) = '/' THEN '/' ELSE '' END) || {first}"


def _folders(parent_ref: str | None) -> list[TreeNode]:
    """Each copy's original folder, one level at a time; a photo with copies in two folders is in both."""
    if parent_ref is not None and not parent_ref[7:].strip():
        raise not_found("node", parent_ref)
    base = q.clean_folder(parent_ref[7:]) if parent_ref else ""
    if base:
        in_base, params = q.under("f.folder_path", base, "/")
        if runtime.db().query_one(f"SELECT 1 FROM PhotoFolders f WHERE {in_base}", params) is None:
            raise not_found("node", parent_ref)
    where, params = ("f.folder_path >= ? AND f.folder_path < ?", [base + "/", base + "0"]) if base else ("1", [])
    child = _child_folder(base)
    rows = runtime.db().query(
        f"SELECT {child} AS child, COUNT(DISTINCT p.photo_id), MAX(length(f.folder_path) > length({child})) "
        f"FROM PhotoFields p JOIN PhotoFolders f ON f.photo_id = p.photo_id "
        f"WHERE {_visible()} AND {where} GROUP BY child", params)
    return [_node(f"folder:{c}", segments(c)[-1], n, bool(deeper))
            for c, n, deeper in sorted(rows, key=lambda r: r[0].casefold()) if c]


def _marks() -> list[TreeNode]:
    rows: list[TreeNode] = []
    if feature_on("ratings_labels"):
        def by(column: str) -> dict[Any, int]:
            return {r[0]: r[1] for r in runtime.db().query(
                f"SELECT m.{column}, COUNT(*) FROM PhotoMarks m JOIN PhotoFields p ON p.photo_id = m.photo_id "
                f"WHERE {_visible()} GROUP BY m.{column}")}
        ratings, labels = by("rating"), by("color_label")
        names = json.loads(runtime.db().query_one("SELECT colour_label_names FROM DatabaseMetadata WHERE id = 1")[0]
                           or "{}")
        rows += [_node(f"rating:{n}", f"\u2605{n}", ratings.get(n, 0), False) for n in range(5, 0, -1)]
        rows += [_node(f"colour:{c}", names.get(c) or c, labels.get(c, 0), False) for c in COLOURS]
    for ref, label, cond in (("flag:favourite", "Favourite", q.FAVOURITE), ("flag:red_x", "Red X", q.RED_X)):
        rows.append(_node(ref, label, count((f"{_visible()} AND {cond}", [])), False))
    return rows


def get_node_filter(ctx: RequestContext, node_ref: str) -> Filter:
    if not isinstance(node_ref, str) or ":" not in node_ref:
        raise invalid("node_ref", "not a sidebar node")
    kind, _, value = node_ref.partition(":")
    if kind == "library" and value in ("all", "recent", "undated", "no_place"):
        if value == "undated":
            return make_filter(rule("issue", issues=["no_date"]), include_in_review=True)
        if value == "no_place":
            return make_filter({**rule("has_place"), "negate": True}, include_in_review=True)  # type: ignore[arg-type]
        if value == "recent":
            sessions = recent_sessions()
            if not sessions:
                return make_filter(rule("in_album", album_ids=[0]))   # nothing yet: a filter that finds no photo
            return make_filter(rule("import_session", session_ids=sessions), include_in_review=True)   # CC-015
        return make_filter(include_in_review=True)   # All photos: those still in Needs review too (CC-010)
    if kind == "filter" and value.isdigit():
        return get_saved_filter(ctx, int(value))["filter"]
    if kind == "date" and re.fullmatch(r"\d{4}(-(0[1-9]|1[0-2])(-\d\d)?)?", value):
        if len(value) == 4:
            return make_filter(rule("years", years=[int(value)]))
        y, m = int(value[:4]), int(value[5:7])
        if len(value) == 10 and not 1 <= int(value[8:10]) <= calendar.monthrange(y, m)[1]:
            raise invalid("node_ref", f"{node_ref} is not a day")
        start = value if len(value) == 10 else f"{value}-01"
        end = value if len(value) == 10 else f"{value}-{calendar.monthrange(y, m)[1]:02d}"
        return make_filter(rule("date_window", ranges=[{"start": start, "end": end}]))
    if kind == "place" and value and all(value.split("|")) and len(value.split("|")) <= 3:
        return make_filter(*[rule("gps_area", area={"shape": "place", "place_level": level, "place_name": name})
                             for level, name in zip(PLACE_LEVELS, value.split("|"))])
    if kind == "folder" and value.strip():
        return make_filter(rule("original_folder", folder=value))
    if kind == "rating" and value in ("1", "2", "3", "4", "5"):
        return make_filter(rule("rating", number_ranges=[{"min": int(value), "max": int(value)}]))
    if kind == "colour" and value in COLOURS:
        return make_filter(rule("colour_label", labels=[value]))
    if kind == "flag" and value in ("favourite", "red_x"):
        return make_filter(rule(value))
    if kind == "session" and value:
        if runtime.db().query_one("SELECT 1 FROM ImportSession WHERE session_id = ?", (value,)) is None:
            raise not_found("import session", value)
        return _session_filter(value)
    if kind == "album" and value.isdigit():
        if runtime.db().query_one("SELECT 1 FROM Albums WHERE id = ?", (int(value),)) is None:
            raise not_found("album", value)
        return make_filter(rule("in_album", album_ids=[int(value)], include_sub_albums=False))
    if kind == "tag" and value:
        return make_filter(rule("tag", tag_paths=[value]))
    raise invalid("node_ref", f"{node_ref} is not a sidebar node")
