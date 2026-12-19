"""Reading the tree, an album's photos and its history, in the contract's shapes.

What: AlbumNode and AlbumDetail, the tree levels, pinned, recent and found
albums, an album's photos (own or with everything below, in its order),
generated sub-albums, the albums a photo is in, suggestions and history.
Why: the sidebar, the Add to album picker, the album tree editor and the phone
all read albums the same way.
Outcome: pages built from the database; smart albums worked out through C8.

Counts: a tree node shows a smart album's cached count (Spec 3: sidebar counts
are cached and may lag a change by moments); get_album works it out now.
"""
from __future__ import annotations

from typing import Any

from core.albums import _members as mem
from core.albums import _ops as ops
from core.albums import _store as st
from core.albums import _sync
from core.contracts.context import RequestContext
from core.contracts.errors import invalid, not_found
from core.contracts.paging import check_page_size, decode_cursor, encode_cursor
from core.contracts.shapes import Page

DATE_TAKEN = [{"field": "date_taken", "descending": False}]


def page(items: list[Any], cursor: str | None, page_size: int | None, shape: Any = None) -> Page[Any]:
    """One page of an already ordered list; shape builds each item of the page only."""
    size = check_page_size(page_size)
    start = (decode_cursor(cursor) or {}).get("i", 0)
    if not isinstance(start, int) or start < 0:
        raise invalid("cursor", "the page cursor is not valid")
    chunk = items[start:start + size]
    nxt = encode_cursor({"i": start + size}) if start + size < len(items) else ""
    return {"items": [shape(i) for i in chunk] if shape else chunk, "next_cursor": nxt, "total": len(items)}


def _bool(v: Any) -> bool:
    return bool(v)


class _Tree:
    """The whole album tree (parents, names, order) and the stored counts of one page's hand-picked albums,
    each read in one query, so a page of the sidebar costs a few queries however many albums it shows: a list
    made while a long job runs is not held up statement by statement."""

    def __init__(self, albums: list[dict[str, Any]]):
        rows = st.q("SELECT id, parent_id, album_name, membership FROM Albums ORDER BY sort_order, id")
        self.parent = {r[0]: r[1] for r in rows}
        self.name = {r[0]: r[2] for r in rows}
        self.smart = {r[0] for r in rows if r[3] == "filter"}
        self.kids: dict[int, list[int]] = {}
        for r in rows:
            if r[1] is not None:
                self.kids.setdefault(r[1], []).append(r[0])
        self.counts = st.stored_counts([a["id"] for a in albums if a["membership"] != "filter"])

    def has_children(self, album_id: int) -> bool:
        return bool(self.kids.get(album_id))

    def path(self, album_id: int) -> list[str]:
        """As st.path: the names from the top down to the album."""
        chain = [album_id]
        up = self.parent.get(album_id)
        while up is not None and up not in chain and up in self.name:
            chain.append(up)
            up = self.parent.get(up)
        return [self.name[i] for i in reversed(chain)]

    def descendants(self, album_id: int) -> list[int]:
        out, todo, seen = [], [album_id], {album_id}
        while todo:
            for k in self.kids.get(todo.pop(0), []):
                if k not in seen:
                    seen.add(k)
                    out.append(k)
                    todo.append(k)
        return out


def node(ctx: RequestContext, a: dict[str, Any], *, live: bool = False, tree: _Tree | None = None) -> dict[str, Any]:
    if a["membership"] == "filter":
        count = len(mem.members(ctx, a)) if live else _sync.cached_count(ctx, a)
    else:
        count = tree.counts.get(a["id"], 0) if tree else st.stored_count(a["id"])
    out = {
        "album_id": a["id"], "name": a["album_name"], "parent_id": a["parent_id"], "membership": a["membership"],
        "group_by": st.group_by(a),
        "write_tags": _bool(a["write_tags"]), "is_protected": _bool(a["is_protected"]),
        "is_pinned": _bool(a["is_pinned"]), "export_enabled": _bool(a["export_enabled"]),
        "export_shape": a["export_shape"], "target_type": a["target_type"], "owner_id": a["owner_id"],
        "photo_count": count, "shared_with": st.shared_with(a),
        "has_children": tree.has_children(a["id"]) if tree else st.has_children(a["id"]),
        "path": tree.path(a["id"]) if tree else st.path(a["id"]),
    }
    out["photo_count_with_sub_albums"] = count if not out["has_children"] else below_count(ctx, a["id"], tree)
    return out


def below_count(ctx: RequestContext, album_id: int, tree: _Tree | None = None) -> int:
    """Distinct photos of an album and every album inside it (CC-021). A branch of hand-picked albums
    is counted in SQL; one with a smart album in it asks for the smart albums' photos."""
    if tree is not None:
        ids = [album_id, *tree.descendants(album_id)]
        smart = any(i in tree.smart for i in ids)
    else:
        ids = [album_id, *st.descendants(album_id)]
        marks = ", ".join("?" for _ in ids)
        smart = bool(st.q1(f"SELECT COUNT(*) FROM Albums WHERE id IN ({marks}) AND membership = 'filter'",
                           tuple(ids))[0])
    if smart:
        return len(mem.members_below(ctx, album_id))
    return st.stored_count_of(ids)


def detail(ctx: RequestContext, album_id: int) -> dict[str, Any]:
    a = st.album(album_id)
    d = node(ctx, a, live=True)
    d.update({
        "rules": st.rules(a), "suggest_filter_id": a["suggest_filter_id"], "sort": st.sort_keys(a), "tag_mode": a["tag_mode"],
        "tag_path": a["tag_path"], "is_folder_tree": _bool(a["is_folder_tree"]), "holiday_key": a["holiday_key"],
        "export_root_id": a["storage_root_id"], "target_ref": a["target_ref"],
        "copy_name_mode": a["copy_name_mode"], "copy_name_template": a["copy_name_template"],
        "sync_deletions": _bool(a["sync_deletions"]),
        "last_refresh": a["last_refresh"],
    })
    return d


def nodes(ctx: RequestContext, rows: list[dict[str, Any]], cursor: str | None, page_size: int | None) -> Page[Any]:
    got = page(rows, cursor, page_size)
    tree = _Tree(got["items"])
    return {**got, "items": [node(ctx, a, tree=tree) for a in got["items"]]}


def list_albums(ctx: RequestContext, parent_id: int | None, include_filter_albums: bool, cursor: str | None,
                page_size: int | None) -> Page[Any]:
    if parent_id is not None:
        st.album(parent_id)
    rows = [a for a in st.children(parent_id) if include_filter_albums or a["membership"] != "filter"]
    return nodes(ctx, rows, cursor, page_size)


def list_pinned(ctx: RequestContext, cursor: str | None, page_size: int | None) -> Page[Any]:
    rows = [dict(r) for r in st.q("SELECT * FROM Albums WHERE is_pinned = 1 ORDER BY album_name COLLATE NOCASE, id")]
    return nodes(ctx, rows, cursor, page_size)


def list_recent(ctx: RequestContext, cursor: str | None, page_size: int | None) -> Page[Any]:
    rows = [dict(r) for r in st.q("SELECT * FROM Albums WHERE membership = 'hand_picked' AND updated_timestamp "
                                  "IS NOT NULL ORDER BY updated_timestamp DESC, id DESC")]
    return nodes(ctx, rows, cursor, page_size)


def find(ctx: RequestContext, text: Any, include_filter_albums: bool, cursor: str | None,
         page_size: int | None) -> Page[Any]:
    if not isinstance(text, str) or not text.strip():
        raise invalid("text", "type part of an album name")
    t = text.strip().lower()
    rows = [dict(r) for r in st.q("SELECT * FROM Albums ORDER BY id")
            if t in r["album_name"].lower() and (include_filter_albums or r["membership"] != "filter")]
    rows.sort(key=lambda a: [p.lower() for p in st.path(a["id"])])
    return nodes(ctx, rows, cursor, page_size)


def photos(ctx: RequestContext, album_id: int, include_sub_albums: bool, sort: Any, cursor: str | None,
           page_size: int | None) -> Page[Any]:
    a = st.album(album_id)
    keys = ops.check_sort(sort) or st.sort_keys(a)
    check_page_size(page_size)
    decode_cursor(cursor)
    ids = mem.members_below(ctx, album_id) if include_sub_albums else mem.members(ctx, a)
    if keys:
        ids = st.sort_ids(ids, keys)
    elif a["membership"] == "filter":
        ids = st.sort_ids(ids, DATE_TAKEN)
    result = page(ids, cursor, page_size)
    result["items"] = st.summaries(result["items"])
    return result


def generated(ctx: RequestContext, album_id: int, keys: Any, cursor: str | None, page_size: int | None) -> Page[Any]:
    a = st.album(album_id)
    levels = st.group_by(a)
    if a["membership"] != "filter" or not levels:
        raise st.conflict("only a grouped smart album has generated sub-albums")
    keys = list(keys or [])
    if any(not isinstance(k, str) for k in keys):
        raise invalid("keys", "group keys are text")
    if len(keys) >= len(levels):
        raise invalid("keys", "more keys than grouping levels")
    rows = [{"keys": g["keys"], "label": g["label"], "count": g["count"], "has_children": g["level"] < len(levels)}
            for g in mem.all_groups(ctx, mem.in_album_filter(album_id), levels)
            if g["level"] == len(keys) + 1 and g["keys"][:-1] == keys]
    return page(rows, cursor, page_size)


def photo_albums(ctx: RequestContext, photo_id: Any) -> list[dict[str, Any]]:
    if not st.known_photos([photo_id], vault_too=True):
        raise not_found("photo", photo_id)
    picked = {r[0] for r in st.q(
        "SELECT album_id FROM AlbumMembers WHERE photo_id = ? UNION "
        "SELECT album_id FROM AlbumPhotos WHERE photo_id = ?", (photo_id, photo_id))}
    out = []
    for r in st.q("SELECT * FROM Albums WHERE membership IN ('hand_picked', 'filter') ORDER BY id"):
        a = dict(r)
        if a["membership"] == "hand_picked":
            if a["id"] not in picked:
                continue
        elif photo_id not in mem.members(ctx, a):
            continue
        out.append({"album_id": a["id"], "path": st.path(a["id"]), "membership": a["membership"]})
    out.sort(key=lambda p: [n.lower() for n in p["path"]])
    return out


def suggestions(ctx: RequestContext, album_id: int, cursor: str | None, page_size: int | None) -> Page[Any]:
    a = st.album(album_id)
    if a["membership"] != "hand_picked" or a["suggest_filter_id"] is None:
        raise st.conflict("the album has no suggestion filter")
    have = set(st.stored_members(album_id))
    ids = [i for i in mem.filter_ids(ctx, mem.saved_filter(ctx, a["suggest_filter_id"])) if i not in have]
    result = page(ids, cursor, page_size)
    result["items"] = st.summaries(result["items"])
    return result


# --- History -----------------------------------------------------------------------------------

def _where(parent_id: int | None) -> str:
    if parent_id is None:
        return "at the top level"
    r = st.q1("SELECT album_name FROM Albums WHERE id = ?", (parent_id,))
    return f"under {r[0] if r else f'album {parent_id}'}"


def describe(h: Any) -> str:
    action = h["action"]
    if action in ("rename", "move"):
        return f"previously the album {h['old_name']} {_where(h['old_parent'])}"
    return {
        "create": f"created {_where(h['new_parent'])}",
        "delete": f"deleted; it was {_where(h['old_parent'])}",
        "convert": "changed how it gets its photos",
        "merge": f"merged into {h['new_name']}",
        "protect": "Protect switched on",
        "unprotect": "Protect switched off",
        "folders": h["new_name"] or "changed its folders",
    }[action]


def history_entry(h: Any) -> dict[str, Any]:
    return {"album_id": h["album_id"], "action": h["action"], "old_name": h["old_name"], "new_name": h["new_name"],
            "old_parent": h["old_parent"], "new_parent": h["new_parent"], "when": h["timestamp"],
            "description": describe(h)}


def history(ctx: RequestContext, album_id: int, cursor: str | None, page_size: int | None) -> Page[Any]:
    size = check_page_size(page_size)
    before = (decode_cursor(cursor) or {}).get("before")
    if before is not None and not isinstance(before, int):
        raise invalid("cursor", "the page cursor is not valid")
    if st.row(album_id) is None and st.q1("SELECT 1 FROM AlbumHistory WHERE album_id = ?", (album_id,)) is None:
        raise not_found("album", album_id)
    rows = st.q("SELECT * FROM AlbumHistory WHERE album_id = ? AND id < ? ORDER BY id DESC LIMIT ?",
                (album_id, before if before is not None else 2 ** 62, size + 1))
    nxt = encode_cursor({"before": rows[size - 1]["id"]}) if len(rows) > size else ""
    return {"items": [history_entry(h) for h in rows[:size]], "next_cursor": nxt}
