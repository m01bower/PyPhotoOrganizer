"""Viewer tabs (ViewerTabs), kept between sessions for each user.

Tabs are the screen's own state (filter, scroll position, selection), saved
many times a minute as the operator works; they are not archive changes, so
they write no ChangeLog entries (ChangeLog has no target type for them).
"""
from __future__ import annotations

import json
import sqlite3
from typing import Any

from core.contracts.context import RequestContext
from core.contracts.errors import invalid, not_found
from core.contracts.shapes import Page
from core.filters._check import check_filter, check_levels, check_sort, small_page
from core.filters.service import NewViewerTab, ViewerTab, ViewerTabChange
from core.shared import runtime

COLUMNS = {"title": "title", "node_ref": "node_ref", "filter": "filter_json", "group_by": "group_by",
           "sort": "sort_json", "selection": "selection", "scroll_anchor": "scroll_anchor", "pinned": "pinned"}
JSON_FIELDS = {"filter", "group_by", "sort", "selection"}
MAX_SELECTION = 10_000


def _shape(r: Any) -> ViewerTab:
    def load(text: str | None, empty: Any) -> Any:
        return json.loads(text) if text else empty
    return {"tab_id": r["id"], "title": r["title"], "node_ref": r["node_ref"], "filter": load(r["filter_json"], None),
            "group_by": load(r["group_by"], []), "sort": load(r["sort_json"], []),
            "selection": load(r["selection"], []), "scroll_anchor": r["scroll_anchor"], "pinned": bool(r["pinned"]),
            "position": r["position"]}


def _check(values: dict[str, Any]) -> dict[str, Any]:
    out = dict(values)
    if "title" in out:
        if not isinstance(out["title"], str) or not out["title"].strip():
            raise invalid("title", "a tab needs a title")
        out["title"] = out["title"].strip()
    if "node_ref" in out and out["node_ref"] is not None and not isinstance(out["node_ref"], str):
        raise invalid("node_ref", "a sidebar node reference or nothing")
    if out.get("filter") is not None:
        check_filter(out["filter"])
    if "group_by" in out:
        check_levels(out["group_by"], most=2, allow_empty=True)
    if "sort" in out:
        check_sort(out["sort"])
    if "selection" in out and (not isinstance(out["selection"], list) or len(out["selection"]) > MAX_SELECTION
                               or any(not isinstance(i, int) or isinstance(i, bool) for i in out["selection"])):
        raise invalid("selection", f"a list of at most {MAX_SELECTION:,} photo IDs")
    if "scroll_anchor" in out and out["scroll_anchor"] is not None and (
            not isinstance(out["scroll_anchor"], int) or isinstance(out["scroll_anchor"], bool)):
        raise invalid("scroll_anchor", "a photo ID or nothing")
    if "pinned" in out and not isinstance(out["pinned"], bool):
        raise invalid("pinned", "true or false")
    if "position" in out and out["position"] is not None and (
            not isinstance(out["position"], int) or isinstance(out["position"], bool)):
        raise invalid("position", "a whole number")
    return out


def _row(conn: sqlite3.Connection, ctx: RequestContext, tab_id: Any) -> Any:
    r = conn.execute("SELECT * FROM ViewerTabs WHERE id = ? AND owner_id = ?", (tab_id, ctx.user_id)).fetchone()
    if r is None:
        raise not_found("viewer tab", tab_id)
    return r


def _place(conn: sqlite3.Connection, ctx: RequestContext, tab_id: int | None, position: int | None) -> None:
    """Put the tab at position (None: last) and number the others round it."""
    ids = [r[0] for r in conn.execute("SELECT id FROM ViewerTabs WHERE owner_id = ? ORDER BY position, id",
                                      (ctx.user_id,)) if r[0] != tab_id]
    if tab_id is not None:
        ids.insert(len(ids) if position is None else max(0, min(position, len(ids))), tab_id)
    for i, tid in enumerate(ids):
        conn.execute("UPDATE ViewerTabs SET position = ? WHERE id = ?", (i, tid))


def list_viewer_tabs(ctx: RequestContext, cursor: str | None, page_size: int | None) -> Page[ViewerTab]:
    rows = runtime.db().query("SELECT * FROM ViewerTabs WHERE owner_id = ? ORDER BY pinned DESC, position, id",
                              (ctx.user_id,))
    return small_page([_shape(r) for r in rows], cursor, page_size)


def create_viewer_tab(ctx: RequestContext, tab: NewViewerTab, position: int | None) -> ViewerTab:
    if not isinstance(tab, dict) or set(tab) - (set(COLUMNS) - {"selection", "scroll_anchor"}):
        raise invalid("tab", "a tab with a title and known settings")
    values = _check({"title": tab.get("title"), **tab, "position": position})

    def create(conn: sqlite3.Connection) -> ViewerTab:
        cur = conn.execute(
            "INSERT INTO ViewerTabs (owner_id, title, node_ref, filter_json, group_by, sort_json, selection, "
            "pinned, position) VALUES (?, ?, ?, ?, ?, ?, '[]', ?, ?)",
            (ctx.user_id, values["title"], values.get("node_ref"),
             json.dumps(values["filter"]) if values.get("filter") is not None else None,
             json.dumps(values.get("group_by", [])), json.dumps(values.get("sort", [])),
             int(values.get("pinned", False)), 1_000_000))
        _place(conn, ctx, cur.lastrowid, position)
        return _shape(_row(conn, ctx, cur.lastrowid))
    return runtime.db().write(create)


def update_viewer_tab(ctx: RequestContext, tab_id: int, changes: ViewerTabChange) -> ViewerTab:
    if not isinstance(changes, dict) or set(changes) - (set(COLUMNS) | {"position"}):
        raise invalid("changes", "unknown tab setting")
    values = _check(dict(changes))

    def update(conn: sqlite3.Connection) -> ViewerTab:
        _row(conn, ctx, tab_id)
        for key, value in values.items():
            if key == "position":
                continue
            stored = (json.dumps(value) if value is not None else None) if key in JSON_FIELDS else \
                int(value) if key == "pinned" else value
            conn.execute(f"UPDATE ViewerTabs SET {COLUMNS[key]} = ? WHERE id = ?", (stored, tab_id))
        if "position" in values:
            _place(conn, ctx, tab_id, values["position"])
        return _shape(_row(conn, ctx, tab_id))
    return runtime.db().write(update)


def delete_viewer_tab(ctx: RequestContext, tab_id: int) -> None:
    def delete(conn: sqlite3.Connection) -> None:
        _row(conn, ctx, tab_id)
        conn.execute("DELETE FROM ViewerTabs WHERE id = ?", (tab_id,))
        _place(conn, ctx, None, None)
    runtime.db().write(delete)
