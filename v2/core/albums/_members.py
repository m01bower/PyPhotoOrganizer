"""Which photos an album holds: stored for hand-picked albums, worked out for filter albums.

What: a filter album's photos are its saved filter's photos (C8 list_photos)
limited by where it looks; the self-reference rule (in_album, directly or
through a chain); and which filter albums depend on other albums, so a change
to one can be carried to the others.
Why: filter album members are worked out, never stored (Spec 3, How albums are
stored), and "where a filter looks" decides which photos it may see.
Outcome: members(), members_below() and the dependency checks every change uses.

Where a filter looks: "archive" (or any top-level album) sees every photo;
"parent" sees the photos hand-picked into the parent or any hand-picked album
below it (a filter-album parent: its worked-out photos); "album" is the same
from the top-level album.
"""
from __future__ import annotations

import threading
from typing import Any

import core.filters.service as filters
from core.albums import _store as st
from core.contracts.context import RequestContext
from core.contracts.errors import invalid, not_found
from core.filters.service import Filter

PAGE = 1000
_busy = threading.local()


def saved_filter(ctx: RequestContext, filter_id: int) -> Filter:
    return filters.get_saved_filter(ctx, filter_id)["filter"]


def filter_ids(ctx: RequestContext, f: Filter | None, group_by: list[str] | None = None,
               group_keys: list[str] | None = None) -> list[int]:
    ids, cursor = [], None
    while True:
        page = filters.list_photos(ctx, f, group_by=group_by, group_keys=group_keys, cursor=cursor, page_size=PAGE)
        ids += [p["photo_id"] for p in page["items"]]
        cursor = page["next_cursor"]
        if not cursor:
            return ids


def all_groups(ctx: RequestContext, f: Filter | None, group_by: list[str]) -> list[dict[str, Any]]:
    rows, cursor = [], None
    while True:
        page = filters.list_photo_groups(ctx, f, group_by, cursor=cursor, page_size=PAGE)["groups"]  # type: ignore[arg-type]
        rows += page["items"]
        cursor = page["next_cursor"]
        if not cursor:
            return rows


def group_photo_ids(ctx: RequestContext, f: Filter | None, group_by: list[str], keys: list[str]) -> list[int]:
    ids, cursor = [], None
    while True:
        page = filters.list_group_photo_ids(ctx, f, group_by, [keys], cursor=cursor, page_size=PAGE)  # type: ignore[arg-type]
        ids += page["items"]
        cursor = page["next_cursor"]
        if not cursor:
            return ids


def in_album_filter(album_id: int) -> Filter:
    """The filter "In album <album_id>", used for an album's generated sub-albums."""
    return {"version": filters.FILTER_VERSION, "include_in_review": True,
            "root": {"type": "group", "negate": False, "items": [
                {"join": "and", "node": {"type": "rule", "kind": "in_album", "album_ids": [album_id]}}]}}


# --- Members -----------------------------------------------------------------------------------

def members(ctx: RequestContext, a: dict[str, Any]) -> list[int]:
    """The album's own photos: manual order for hand-picked albums, the filter's order for filter albums."""
    kind = a["membership"]
    if kind == "hand_picked":
        return st.stored_members(a["id"])
    if kind == "none":
        return []
    busy: set[int] = getattr(_busy, "ids", set())
    if a["id"] in busy:               # a chain the self-reference rule refuses; never loop
        return []
    _busy.ids = busy | {a["id"]}
    try:
        ids = filter_ids(ctx, saved_filter(ctx, a["filter_id"]))
        base = scope_base(ctx, a)
        return ids if base is None else [i for i in ids if i in base]
    finally:
        _busy.ids = busy


def scope_root(a: dict[str, Any]) -> int | None:
    """The album whose photos a filter album may see; None means the whole archive."""
    if (a.get("scope") or "archive") == "archive" or a.get("parent_id") is None:
        return None
    return a["parent_id"] if a["scope"] == "parent" else st.top(a["id"])


def scope_base(ctx: RequestContext, a: dict[str, Any]) -> set[int] | None:
    root_id = scope_root(a)
    if root_id is None:
        return None
    root = st.album(root_id)
    if root["membership"] == "filter":
        return set(members(ctx, root))
    out: set[int] = set()
    for aid in [root_id, *st.descendants(root_id)]:
        r = st.row(aid)
        if r is not None and r["membership"] == "hand_picked":
            out |= set(st.stored_members(aid))
    return out


def members_below(ctx: RequestContext, album_id: int) -> list[int]:
    """The album's photos and every album's below it, each once."""
    out = dict.fromkeys(members(ctx, st.album(album_id)))
    for d in st.descendants(album_id):
        out.update(dict.fromkeys(members(ctx, st.album(d))))
    return list(out)


def count(ctx: RequestContext, a: dict[str, Any]) -> int:
    if a["membership"] == "hand_picked":
        return st.stored_count(a["id"])
    return len(members(ctx, a)) if a["membership"] == "filter" else 0


# --- In album rules and dependencies -----------------------------------------------------------

def in_album_rules(f: Filter) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []

    def walk(g: dict[str, Any]) -> None:
        for item in g.get("items", []):
            n = item["node"]
            if n.get("type") == "group":
                walk(n)
            elif n.get("kind") == "in_album":
                out.append(n)
    walk(f["root"])  # type: ignore[arg-type]
    return out


def referenced(f: Filter) -> set[int]:
    """Albums whose photos a filter reads through its in_album rules (with their branches where asked)."""
    out: set[int] = set()
    for rule in in_album_rules(f):
        for aid in rule.get("album_ids") or []:
            out.add(aid)
            if rule.get("include_sub_albums") and st.row(aid) is not None:
                out.update(st.descendants(aid))
    return out


def depends_on(ctx: RequestContext, a: dict[str, Any]) -> set[int]:
    """The albums a filter album's photos are worked out from."""
    if a["membership"] != "filter":
        return set()
    out = referenced(saved_filter(ctx, a["filter_id"]))
    root_id = scope_root(a)
    root = st.row(root_id) if root_id is not None else None
    if root is not None and root["membership"] == "filter":
        out.add(root_id)  # type: ignore[arg-type]
    elif root is not None:
        branch = [root_id, *st.descendants(root_id)]  # type: ignore[list-item]
        out |= {r[0] for r in st.q(f"SELECT id FROM Albums WHERE membership = 'hand_picked' "
                                   f"AND id IN ({st.marks(len(branch))})", branch)}
    return out


def refers_to_itself(ctx: RequestContext, album_id: int, filter_id: int, scope: str | None,
                     parent_id: int | None) -> bool:
    """Would album_id, using filter_id and scope under parent_id, read its own photos, directly or through a chain?"""
    probe = {"id": album_id, "membership": "filter", "filter_id": filter_id, "scope": scope, "parent_id": parent_id}
    todo, seen = list(referenced(saved_filter(ctx, filter_id))), set()
    root = scope_root(probe) if parent_id is not None else None
    if root is not None:
        todo.append(root)
    while todo:
        aid = todo.pop()
        if aid == album_id:
            return True
        if aid in seen:
            continue
        seen.add(aid)
        other = st.row(aid)
        if other is not None:
            todo.extend(depends_on(ctx, other))
    return False


def filter_albums() -> list[dict[str, Any]]:
    return [dict(r) for r in st.q("SELECT * FROM Albums WHERE membership = 'filter' ORDER BY id")]


def dependents(ctx: RequestContext, album_ids: set[int]) -> set[int]:
    """Filter albums whose photos may change when these albums' photos change, through any chain."""
    found: set[int] = set()
    changed = set(album_ids)
    candidates = filter_albums()
    if not candidates or not changed:
        return found
    deps = {a["id"]: depends_on(ctx, a) for a in candidates}
    grew = True
    while grew:
        grew = False
        for aid, uses in deps.items():
            if aid not in found and uses & changed:
                found.add(aid)
                changed.add(aid)
                grew = True
    return found


def check_scope(scope: Any, parent_id: int | None) -> None:
    if scope not in ("parent", "album", "archive"):
        raise invalid("scope", "Choose where its filter looks")
    if parent_id is None and scope != "archive":
        raise invalid("scope", "a top-level filter album looks in the whole archive")


def check_filter(filter_id: Any) -> int:
    if not st.saved_filter_exists(filter_id):
        raise not_found("saved filter", filter_id)
    return filter_id
