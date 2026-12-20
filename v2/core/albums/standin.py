"""C9 stand-in: the album tree served from the shared sample library.

Follows every rule in service.py (two kinds, a smart album's own rules, nothing
hand-picked inside a smart album, names unique across the archive, Protect,
per-photo failures, drafts all-or-nothing, history and Undo) but keeps its data
in memory (core.shared.fakes plus this module's own state) and does not write
tags, files or audit rows. Smart albums ("filter") are worked out from their own
rules through core.filters.service.
"""
from __future__ import annotations

import calendar
import copy
import re
import threading
from datetime import datetime, timezone
from typing import Any, Literal, get_args

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, invalid, not_found
from core.contracts.paging import check_page_size, decode_cursor, encode_cursor
from core.contracts.shapes import AlbumId, BatchResult, Failure, JobId, Page, PersonId, PhotoId, PhotoSummary, SessionId
from core.albums.service import (AlbumChange, AlbumDeletePreview, AlbumDeleteResult, AlbumDetail, AlbumDraft,
                                 AlbumEffect, AlbumFolder, AlbumHistoryEntry, AlbumTarget, AlbumMergeResult, AlbumMoveImpact, AlbumNode,
                                 AlbumsMade, DraftPreview, DraftWriteResult, FilterAlbumCheck, FolderMoveResult, GeneratedAlbum,
                                 MAX_SHARED_WITH, Membership, NewAlbum, NewDraftChange, PhotoAlbum, RefreshPreview,
                                 TagAlbumsPreview, DraftChangeType)
import core.filters.service as filters
from core.filters.service import Filter, GroupLevel, SortKey
from core.shared import fakes, runtime

MAX_IDS = 10_000
LEVELS = set(get_args(GroupLevel))
SORT_FIELDS = {"date_taken", "date_added", "file_name", "rating", "colour_label", "date_score", "file_size",
               "original_folder"}
CHANGE_TYPES = set(get_args(DraftChangeType))
COLOURS = ("Red", "Yellow", "Green", "Blue", "Purple")
SETTING_KEYS = set(AlbumChange.__annotations__)


def _fresh_state() -> dict[str, Any]:
    return {"history": [], "undo": [], "recent": [], "drafts": {}, "next_draft": 1, "last_members": {},
            "folder_trees": {}, "places": {}, "made_folders": {}}


_state: dict[str, Any] = _fresh_state()
_busy = threading.local()


def _reset() -> None:
    global _state
    _state = _fresh_state()


fakes.on_reset(_reset)


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _page(items: list, cursor: str | None, page_size: int | None) -> Page:  # type: ignore[type-arg]
    size = check_page_size(page_size)
    start = int((decode_cursor(cursor) or {}).get("i", 0))
    chunk = items[start:start + size]
    nxt = encode_cursor({"i": start + size}) if start + size < len(items) else ""
    return {"items": chunk, "next_cursor": nxt, "total": len(items)}


def _conflict(message: str, **details: Any) -> ServiceError:
    return ServiceError(ErrorCode.CONFLICT, message, details)


def _check_ids(photo_ids: list[PhotoId]) -> None:
    if not photo_ids:
        raise invalid("photo_ids", "at least one photo is needed")
    if len(photo_ids) > MAX_IDS:
        raise invalid("photo_ids", f"at most {MAX_IDS} photos per call")


# --- The tree --------------------------------------------------------------------------------

def _albums() -> dict[int, dict[str, Any]]:
    return fakes.library().albums


def _album(album_id: AlbumId) -> dict[str, Any]:
    a = _albums().get(album_id)
    if a is None:
        raise not_found("album", album_id)
    return a


def _children(parent_id: AlbumId | None) -> list[dict[str, Any]]:
    kids = [a for a in _albums().values() if a.get("parent_id") == parent_id]
    return sorted(kids, key=lambda a: (a.get("position", a["album_id"]), a["album_id"]))


def _descendants(album_id: AlbumId) -> list[int]:
    out, todo = [], [album_id]
    while todo:
        for c in _children(todo.pop()):
            out.append(c["album_id"])
            todo.append(c["album_id"])
    return out


def _ancestors(album_id: AlbumId) -> list[int]:
    out, a = [], _albums().get(album_id)
    while a is not None and a.get("parent_id") is not None and a["parent_id"] not in out:
        out.append(a["parent_id"])
        a = _albums().get(a["parent_id"])
    return out


def _top(album_id: AlbumId) -> int:
    chain = _ancestors(album_id)
    return chain[-1] if chain else album_id


def _path(album_id: AlbumId) -> list[str]:
    return [_albums()[i]["name"] for i in reversed(_ancestors(album_id))] + [_albums()[album_id]["name"]]


def _protected(album_id: AlbumId) -> bool:
    return any(_albums()[i].get("is_protected") for i in [album_id, *_ancestors(album_id)])


def _check_not_protected(album_id: AlbumId) -> None:
    if _protected(album_id):
        raise _conflict("the album is protected; switch Protect off first", album_id=album_id)


def _membership(a: dict[str, Any]) -> str:
    return a.get("membership", "hand_picked")


# --- Members ---------------------------------------------------------------------------------

def _filter_ids(ctx: RequestContext, f: Filter) -> list[int]:
    ids, cursor = [], None
    while True:
        page = filters.list_photos(ctx, f, cursor=cursor, page_size=1000)
        ids += [p["photo_id"] for p in page["items"]]
        cursor = page["next_cursor"]
        if not cursor:
            return ids


def _members(ctx: RequestContext, album_id: AlbumId) -> list[int]:
    a = _album(album_id)
    photos = fakes.library().photos
    kind = _membership(a)
    if kind == "hand_picked":
        return [p for p in fakes.library().album_members.get(album_id, []) if p in photos]
    busy = getattr(_busy, "ids", set())
    if album_id in busy:          # a chain the self-reference rule should have refused
        return []
    _busy.ids = busy | {album_id}
    try:
        rules = a["rules"]
        if not (rules and rules["root"].get("items")):     # no rules yet: every photo, as All photos (D-47)
            rules = filters.get_node_filter(ctx, "library:all")
        ids = _filter_ids(ctx, rules)
        if a.get("is_folder_tree"):       # and the photos put in its folders by hand (CC-069)
            have = set(ids)
            ids += [p for p in _state["places"].get(album_id, {}) if p not in have and p in photos]
        return ids
    finally:
        _busy.ids = busy


def _members_below(ctx: RequestContext, album_id: AlbumId) -> list[int]:
    out = dict.fromkeys(_members(ctx, album_id))
    for d in _descendants(album_id):
        out.update(dict.fromkeys(_members(ctx, d)))
    return list(out)


# --- Shapes ----------------------------------------------------------------------------------

def _node(ctx: RequestContext, a: dict[str, Any]) -> AlbumNode:
    shape = dict(fakes.album_shape(a))
    shape["membership"] = _membership(a)
    shape["write_tags"] = a.get("write_tags", _membership(a) == "hand_picked")
    shape["photo_count"] = len(_members(ctx, a["album_id"]))
    shape["shared_with"] = [p for p in a.get("shared_with", []) if p in fakes.library().people]
    shape["has_children"] = bool(_children(a["album_id"]))
    shape["path"] = _path(a["album_id"])
    shape["photo_count_with_sub_albums"] = (shape["photo_count"] if not shape["has_children"]
                                            else len(_members_below(ctx, a["album_id"])))
    return shape  # type: ignore[return-value]


def _detail(ctx: RequestContext, a: dict[str, Any]) -> AlbumDetail:
    d = dict(_node(ctx, a))
    d.update({"rules": copy.deepcopy(a.get("rules")) if _membership(a) == "filter" else None,
              "suggest_filter_id": a.get("suggest_filter_id"), "sort": list(a.get("sort", [])),
              "tag_mode": a.get("tag_mode", "album_path"), "tag_path": a.get("tag_path"),
              "is_folder_tree": a.get("is_folder_tree", False), "holiday_key": a.get("holiday_key"),
              "export_root_id": a.get("export_root_id"), "target_ref": a.get("target_ref"),
              "copy_name_mode": a.get("copy_name_mode", "archive"),
              "copy_name_template": a.get("copy_name_template"), "sync_deletions": a.get("sync_deletions", True),
              "last_refresh": a.get("last_refresh")})
    return d  # type: ignore[return-value]


def _sorted(ids: list[int], sort: list[SortKey]) -> list[int]:
    """Photos still waiting in review (the archive stand-in's, not in the sample library) come last."""
    lib = fakes.library().photos
    waiting = [i for i in ids if i not in lib]
    photos = [lib[i] for i in ids if i in lib]
    for key in reversed(sort):
        getter = {
            "date_taken": lambda p: p.taken or "", "date_added": lambda p: p.photo_id,
            "file_name": lambda p: p.file_name.lower(), "rating": lambda p: p.rating,
            "colour_label": lambda p: COLOURS.index(p.colour_label) if p.colour_label else 9,
            "date_score": lambda p: p.date_score or 0, "file_size": lambda p: len(p.file_name),
            "original_folder": lambda p: p.folder.lower(),
        }[key["field"]]
        photos.sort(key=getter, reverse=key.get("descending", False))
    return [p.photo_id for p in photos] + waiting


# --- Checks ----------------------------------------------------------------------------------

def _check_name(name: Any, parent_id: AlbumId | None, other_than: AlbumId | None = None) -> str:
    if not isinstance(name, str) or not name.strip():
        raise invalid("name", "an album needs a name")
    clean = name.strip()
    if "|" in clean or len(clean) > 100:
        raise invalid("name", "no '|' and at most 100 characters")
    for s in _albums().values():      # D-23: unique across the whole archive, case ignored
        if s["album_id"] != other_than and s["name"].lower() == clean.lower():
            raise _conflict(f"another album is already named {clean}", album_id=s["album_id"])
    return clean


def _check_levels(group_by: Any) -> list[str]:
    if group_by is None:
        return []
    if not isinstance(group_by, list) or len(group_by) > 3 or len(set(group_by)) != len(group_by) \
            or any(g not in LEVELS for g in group_by):
        raise invalid("group_by", "up to 3 different grouping levels")
    return group_by


def _check_sort(sort: Any) -> list[SortKey]:
    if sort is None:
        return []
    if not isinstance(sort, list) or len(sort) > 3 or any(
            not isinstance(k, dict) or k.get("field") not in SORT_FIELDS for k in sort):
        raise invalid("sort", "up to 3 sort keys, each a known field")
    return sort


def _in_album_rules(f: Filter | None) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []

    def walk(g: dict[str, Any]) -> None:
        for item in g["items"]:
            n = item["node"]
            if n["type"] == "group":
                walk(n)
            elif n["kind"] == "in_album":
                out.append(n)
    if f:
        walk(f["root"])  # type: ignore[arg-type]
    return out


class _Tree:
    """The album tree for the self-reference rule, as kept or after moving branch `root` to `new_parent`."""

    def __init__(self, move: tuple[int, int | None] | None = None):
        self.branch: set[int] = set()
        self.chain: set[int] = set()
        if move is not None:
            self.branch = {move[0], *_descendants(move[0])}
            self.chain = set() if move[1] is None else {move[1], *_ancestors(move[1])}

    def ancestors(self, aid: int) -> set[int]:
        if aid in self.branch:
            return {x for x in _ancestors(aid) if x in self.branch} | self.chain
        return set(_ancestors(aid))

    def descendants(self, aid: int) -> set[int]:
        out = set(_descendants(aid))
        if self.branch and aid not in self.branch:
            out -= self.branch
            if aid in self.chain:
                out |= self.branch
        return out


def _named(f: Filter | None, above: set[int], tree: _Tree) -> set[int]:
    """Albums the rules name; an album above the owner named with what is inside it is left out."""
    out: set[int] = set()
    for r in _in_album_rules(f):
        for aid in r.get("album_ids") or []:
            if aid in above and r.get("include_sub_albums"):
                continue
            out.add(aid)
            if r.get("include_sub_albums") and aid in _albums():
                out.update(tree.descendants(aid))
    return out


def _refers_to(album_id: AlbumId | None, rules: Filter | None, parent_id: AlbumId | None,
               move: tuple[int, int | None] | None = None) -> bool:
    """Would the album read its own photos: naming itself or an album inside it, or through a chain?"""
    if album_id is None:
        return False
    tree = _Tree(move)
    branch = {album_id, *_descendants(album_id)}
    above = set() if parent_id is None else {parent_id, *tree.ancestors(parent_id)}
    todo, seen = list(_named(rules, above, tree)), set()
    while todo:
        aid = todo.pop()
        if aid in branch:
            return True
        if aid in seen or aid not in _albums():
            continue
        seen.add(aid)
        other = _albums()[aid]
        if _membership(other) == "filter":
            todo.extend(_named(other.get("rules"), tree.ancestors(aid), tree))
    return False


def _check_rules(ctx: RequestContext, membership: str, rules: Any, parent_id: AlbumId | None,
                 album_id: AlbumId | None) -> Filter | None:
    """A smart album's rules, checked (C8 preview_filter); refused on a hand-picked album."""
    if membership == "filter":
        if not isinstance(rules, dict):
            raise invalid("rules", "a smart album needs its rules")
        filters.preview_filter(ctx, rules)                # INVALID_INPUT, NOT_AVAILABLE
        if _refers_to(album_id, rules, parent_id):  # type: ignore[arg-type]
            raise _conflict("the album's rules would take photos from the album itself")
        return copy.deepcopy(rules)  # type: ignore[return-value]
    if rules is not None:
        raise invalid("rules", "only smart albums have rules")
    return None


def _check_parent_kind(parent_id: AlbumId | None, membership: str) -> None:
    if parent_id is not None and _membership(_album(parent_id)) == "filter" and membership != "filter":
        raise _conflict("nothing hand-picked goes inside a smart album, because its photos are worked out")


# --- History and Undo ------------------------------------------------------------------------

def _snapshot() -> dict[str, Any]:
    lib = fakes.library()
    return {"albums": copy.deepcopy(lib.albums), "members": copy.deepcopy(lib.album_members),
            "places": copy.deepcopy(_state["places"]), "made_folders": copy.deepcopy(_state["made_folders"])}


def _record(ctx: RequestContext, album_id: int, action: str, before: dict[str, Any] | None, *,
            old_name: str | None = None, new_name: str | None = None, old_parent: int | None = None,
            new_parent: int | None = None, undoable: bool = True) -> AlbumHistoryEntry:
    if action in ("rename", "move"):
        where = (_albums()[old_parent]["name"] if old_parent in _albums() else "the top level") \
            if old_parent is not None else "the top level"
        desc = f"previously the album {old_name or new_name} {'at' if old_parent is None else 'under'} {where}"
    elif action == "folders":
        desc = new_name or "changed its folders"
    else:
        desc = f"{action} {new_name or old_name or ''}".strip()
    entry: AlbumHistoryEntry = {"album_id": album_id, "action": action, "old_name": old_name,  # type: ignore[typeddict-item]
                                "new_name": new_name, "old_parent": old_parent, "new_parent": new_parent,
                                "when": _now(), "description": desc}
    _state["history"].append(entry)
    if before is not None and undoable:
        _state["undo"].append({"entry": entry, "before": before, "user": ctx.user_id})
    return entry


# --- Reading the tree ------------------------------------------------------------------------

def list_albums(ctx: RequestContext, parent_id: AlbumId | None = None, include_filter_albums: bool = True,
                cursor: str | None = None, page_size: int | None = None) -> Page[AlbumNode]:
    if parent_id is not None:
        _album(parent_id)
    rows = [a for a in _children(parent_id) if include_filter_albums or _membership(a) != "filter"]
    return _page([_node(ctx, a) for a in rows], cursor, page_size)


def list_pinned_albums(ctx: RequestContext, cursor: str | None = None,
                       page_size: int | None = None) -> Page[AlbumNode]:
    rows = sorted((a for a in _albums().values() if a.get("is_pinned")), key=lambda a: a["name"].lower())
    return _page([_node(ctx, a) for a in rows], cursor, page_size)


def list_recent_albums(ctx: RequestContext, cursor: str | None = None,
                       page_size: int | None = None) -> Page[AlbumNode]:
    rows = [_albums()[i] for i in _state["recent"] if i in _albums() and _membership(_albums()[i]) == "hand_picked"]
    return _page([_node(ctx, a) for a in rows], cursor, page_size)


def find_albums(ctx: RequestContext, text: str, include_filter_albums: bool = True,
                cursor: str | None = None, page_size: int | None = None) -> Page[AlbumNode]:
    if not isinstance(text, str) or not text.strip():
        raise invalid("text", "type part of an album name")
    t = text.strip().lower()
    rows = sorted((a for a in _albums().values() if t in a["name"].lower()
                   and (include_filter_albums or _membership(a) != "filter")), key=lambda a: _path(a["album_id"]))
    return _page([_node(ctx, a) for a in rows], cursor, page_size)


def get_album(ctx: RequestContext, album_id: AlbumId) -> AlbumDetail:
    return _detail(ctx, _album(album_id))


def list_album_photos(ctx: RequestContext, album_id: AlbumId, include_sub_albums: bool = False,
                      sort: list[SortKey] | None = None, cursor: str | None = None,
                      page_size: int | None = None) -> Page[PhotoSummary]:
    a = _album(album_id)
    keys = _check_sort(sort) or list(a.get("sort", []))
    check_page_size(page_size)
    ids = _members_below(ctx, album_id) if include_sub_albums else _members(ctx, album_id)
    if keys or _membership(a) == "filter":
        ids = _sorted(_sorted(ids, [{"field": "date_taken", "descending": False}]), keys)
    lib = fakes.library().photos
    waiting = [i for i in ids if i not in lib]      # photos still in review, held by a smart album with no rules
    other = {p["photo_id"]: p for p in filters.list_photos(ctx, {
        "version": filters.FILTER_VERSION, "include_in_review": True, "root": {"type": "group", "negate": False, "items": [
            {"join": "and", "node": {"type": "rule", "kind": "photo_ids", "photo_ids": waiting}}]}},
        page_size=1000)["items"]} if waiting else {}
    return _page([fakes.summary(lib[i]) if i in lib else other[i] for i in ids], cursor, page_size)


def _album_filter(album_id: AlbumId) -> Filter:
    return {"version": filters.FILTER_VERSION, "include_in_review": True,
            "root": {"type": "group", "negate": False, "items": [
                {"join": "and", "node": {"type": "rule", "kind": "in_album", "album_ids": [album_id]}}]}}


def _all_groups(ctx: RequestContext, album_id: AlbumId, group_by: list[str]) -> list[dict[str, Any]]:
    rows, cursor = [], None
    while True:
        page = filters.list_photo_groups(ctx, _album_filter(album_id), group_by, cursor=cursor,  # type: ignore[arg-type]
                                         page_size=1000)["groups"]
        rows += page["items"]
        cursor = page["next_cursor"]
        if not cursor:
            return rows


def list_generated_sub_albums(ctx: RequestContext, album_id: AlbumId, keys: list[str] | None = None,
                              cursor: str | None = None, page_size: int | None = None) -> Page[GeneratedAlbum]:
    a = _album(album_id)
    group_by = list(a.get("group_by", []))
    if _membership(a) != "filter" or not group_by:
        raise _conflict("only a grouped filter album has generated sub-albums")
    keys = list(keys or [])
    if len(keys) >= len(group_by):
        raise invalid("keys", "more keys than grouping levels")
    rows = [{"keys": g["keys"], "label": g["label"], "count": g["count"], "has_children": g["level"] < len(group_by)}
            for g in _all_groups(ctx, album_id, group_by) if g["level"] == len(keys) + 1 and g["keys"][:-1] == keys]
    return _page(rows, cursor, page_size)


def list_photo_albums(ctx: RequestContext, photo_id: PhotoId) -> list[PhotoAlbum]:
    fakes.get_photo(photo_id)
    out: list[PhotoAlbum] = []
    for a in sorted(_albums().values(), key=lambda a: _path(a["album_id"])):
        kind = _membership(a)
        if photo_id in _members(ctx, a["album_id"]):
            out.append({"album_id": a["album_id"], "path": _path(a["album_id"]), "membership": kind})  # type: ignore[typeddict-item]
    return out


def list_album_suggestions(ctx: RequestContext, album_id: AlbumId, cursor: str | None = None,
                           page_size: int | None = None) -> Page[PhotoSummary]:
    a = _album(album_id)
    if _membership(a) != "hand_picked" or not a.get("suggest_filter_id"):
        raise _conflict("the album has no suggestion filter")
    have = set(_members(ctx, album_id))
    ids = [i for i in _filter_ids(ctx, filters.get_saved_filter(ctx, a["suggest_filter_id"])["filter"]) if i not in have]
    return _page([fakes.summary(fakes.library().photos[i]) for i in ids], cursor, page_size)


def list_album_history(ctx: RequestContext, album_id: AlbumId, cursor: str | None = None,
                       page_size: int | None = None) -> Page[AlbumHistoryEntry]:
    rows = [e for e in reversed(_state["history"]) if e["album_id"] == album_id]
    if not rows and album_id not in _albums():
        raise not_found("album", album_id)
    return _page(rows, cursor, page_size)


# --- Creating and changing albums ------------------------------------------------------------

def create_album(ctx: RequestContext, album: NewAlbum) -> AlbumDetail:
    if not isinstance(album, dict):
        raise invalid("album", "an album is needed")
    membership = album.get("membership", "hand_picked")
    if membership not in ("hand_picked", "filter"):
        raise invalid("membership", "hand_picked or filter")
    parent_id = album.get("parent_id")
    if parent_id is not None:
        _album(parent_id)
    if membership == "hand_picked" and album.get("write_tags") is False:
        raise invalid("write_tags", "hand-picked albums always write tags")
    if album.get("tag_mode") == "custom" and not album.get("tag_path"):
        raise invalid("tag_path", "a custom tag target needs a tag")
    if album.get("suggest_filter_id") is not None:
        if membership != "hand_picked":
            raise invalid("suggest_filter_id", "only hand-picked albums have a suggestion filter")
        filters.get_saved_filter(ctx, album["suggest_filter_id"])
    group_by = _check_levels(album.get("group_by"))
    sort = _check_sort(album.get("sort"))
    rules = _check_rules(ctx, membership, album.get("rules"), parent_id, None)
    with fakes.lock():
        _check_parent_kind(parent_id, membership)
        name = _check_name(album.get("name"), parent_id)
        before = _snapshot()
        aid = fakes.next_id("album")
        siblings = _children(parent_id)
        a = {"album_id": aid, "name": name, "parent_id": parent_id, "membership": membership,
             "rules": rules, "shared_with": [], "group_by": group_by,
             "write_tags": True if membership == "hand_picked" else bool(album.get("write_tags", False)),
             "suggest_filter_id": album.get("suggest_filter_id"), "sort": sort,
             "tag_mode": album.get("tag_mode", "album_path"), "tag_path": album.get("tag_path"),
             "is_protected": bool(album.get("is_protected", False)), "is_pinned": bool(album.get("is_pinned", False)),
             "position": len(siblings)}
        _albums()[aid] = a
        if membership == "hand_picked":
            fakes.library().album_members[aid] = []
        _place(a, album.get("position"))
        _record(ctx, aid, "create", before, new_name=name, new_parent=parent_id)
    return _detail(ctx, a)


def _place(a: dict[str, Any], position: int | None) -> None:
    sibs = [s for s in _children(a.get("parent_id")) if s["album_id"] != a["album_id"]]
    at = len(sibs) if position is None else max(0, min(position, len(sibs)))
    sibs.insert(at, a)
    for i, s in enumerate(sibs):
        s["position"] = i


def create_album_from_filter(ctx: RequestContext, name: str, filter: Filter, parent_id: AlbumId | None,
                             group_by: list[GroupLevel] | None = None) -> AlbumDetail:
    if parent_id is not None:
        _album(parent_id)
    _check_name(name, parent_id)
    _check_levels(group_by)
    return create_album(ctx, {"name": name, "parent_id": parent_id, "membership": "filter",
                              "rules": filter, "group_by": list(group_by or [])})


def _group_rule(level: str, key: str) -> dict[str, Any]:
    r: dict[str, Any] = {"type": "rule"}
    if level == "year":
        r.update(kind="years", years=[int(key)])
    elif level in ("month", "day", "time_cluster"):
        if len(key) == 4:
            r.update(kind="years", years=[int(key)])
        else:
            last = calendar.monthrange(int(key[:4]), int(key[5:7]))[1]
            end = key[:10] if len(key) >= 10 else f"{key[:7]}-{last:02d}"
            r.update(kind="date_window", ranges=[{"start": key[:10] if len(key) >= 10 else f"{key[:7]}-01", "end": end}])
    elif level in ("country", "region", "city"):
        r.update(kind="gps_area", area={"shape": "place", "place_level": level, "place_name": key})
    elif level == "tag":
        r.update(kind="tag", tag_paths=[key], include_below=False)
    elif level == "rating":
        r.update(kind="rating", number_ranges=[{"min": int(key), "max": int(key)}])
    elif level == "colour_label":
        r.update(kind="colour_label", labels=[key])
    elif level == "date_level":
        r.update(kind="date_level", levels=[int(key)])
    elif level == "issue":
        r.update(kind="issue", issues=[key])
    elif level == "review_status":
        r.update(kind="review_status", statuses=[key])
    elif level == "original_folder":
        r.update(kind="original_folder", folder=key)
    elif level == "camera":
        r.update(kind="camera", cameras=[key])
    elif level == "import_session":
        r.update(kind="import_session", session_ids=[key])
    elif level == "album":
        r.update(kind="in_album", album_ids=[int(key)])
    elif level == "holiday":
        hid, year = key.split("-")
        r.update(kind="holidays", holiday_ids=[int(hid)], years=[int(year)])
    else:
        raise invalid("keys", f"a {level} group cannot be its own album")
    return r


def create_album_from_generated(ctx: RequestContext, album_id: AlbumId, keys: list[str],
                                name: str | None = None) -> AlbumDetail:
    a = _album(album_id)
    group_by = list(a.get("group_by", []))
    if _membership(a) != "filter" or not group_by:
        raise _conflict("only a grouped smart album has generated sub-albums")
    if not keys or len(keys) > len(group_by):
        raise invalid("keys", "one key per grouping level, at most")
    group = next((g for g in _all_groups(ctx, album_id, group_by) if g["keys"] == list(keys)), None)
    if group is None:
        raise not_found("generated sub-album", "/".join(keys))
    if "none" in keys:
        raise invalid("keys", "the group of photos with nothing to group by cannot be its own album")
    base = a["rules"]
    new: Filter = copy.deepcopy(base)
    new["root"] = {"type": "group", "negate": False, "items": [{"join": "and", "node": base["root"]}] + [
        {"join": "and", "node": _group_rule(group_by[i], k)} for i, k in enumerate(keys)]}  # type: ignore[typeddict-item]
    label = name.strip() if isinstance(name, str) and name.strip() else f"{a['name']}, {group['label']}"
    _check_name(label, a.get("parent_id"))
    return create_album(ctx, {"name": label, "parent_id": a.get("parent_id"), "membership": "filter",
                              "rules": new, "group_by": group_by[len(keys):]})  # type: ignore[typeddict-item]


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def create_albums_from_groups(ctx: RequestContext, filter: Filter | None, group_by: list[GroupLevel],
                              groups: list[list[str]], parent_id: AlbumId | None) -> AlbumsMade:
    if not groups:
        raise invalid("groups", "choose at least one group")
    if parent_id is not None:
        _album(parent_id)
        _check_parent_kind(parent_id, "hand_picked")
    labels = {tuple(g["keys"]): g["label"] for g in _all_groups_for(ctx, filter, group_by)}
    made: AlbumsMade = {"created": [], "updated": [], "photos_added": 0}
    for keys in groups:
        label = labels.get(tuple(keys))
        if label is None:
            raise not_found("group", "/".join(keys))
        key = _slug(label)
        ids, cursor = [], None
        while True:
            page = filters.list_group_photo_ids(ctx, filter, group_by, [keys], cursor=cursor, page_size=1000)
            ids += page["items"]
            cursor = page["next_cursor"]
            if not cursor:
                break
        existing = next((a for a in _children(parent_id) if a.get("holiday_key") == key), None)
        if existing is None:
            album = create_album(ctx, {"name": label, "parent_id": parent_id})
            _albums()[album["album_id"]]["holiday_key"] = key
            made["created"].append(album["album_id"])
            target = album["album_id"]
        else:
            made["updated"].append(existing["album_id"])
            target = existing["album_id"]
        if ids:
            made["photos_added"] += add_to_album(ctx, target, ids)["changed"]
    return made


def _all_groups_for(ctx: RequestContext, f: Filter | None, group_by: list[GroupLevel]) -> list[dict[str, Any]]:
    rows, cursor = [], None
    while True:
        page = filters.list_photo_groups(ctx, f, group_by, cursor=cursor, page_size=1000)["groups"]
        rows += page["items"]
        cursor = page["next_cursor"]
        if not cursor:
            return rows


def _tag_branch(tag_path: str) -> list[str]:
    from core.shared import features
    if not features.is_on(runtime.db(), "tags"):
        raise ServiceError(ErrorCode.NOT_AVAILABLE, "The tags feature is switched off", {"feature": "tags"})
    paths: set[str] = set()
    for p in fakes.library().photos.values():
        for t in p.tags:
            parts = t.split("|")
            for i in range(1, len(parts) + 1):
                sub = "|".join(parts[:i])
                if sub == tag_path or sub.startswith(tag_path + "|"):
                    paths.add(sub)
    if tag_path not in paths:
        raise not_found("tag", tag_path)
    return sorted(paths)


def preview_albums_from_tag(ctx: RequestContext, tag_path: str, mirror_branch: bool) -> TagAlbumsPreview:
    branch = _tag_branch(tag_path) if mirror_branch else _tag_branch(tag_path)[:1]
    return {"albums_to_create": len(branch), "names": [p.replace("|", " > ") for p in branch[:50]]}


def create_albums_from_tag(ctx: RequestContext, tag_path: str, membership: Literal["hand_picked", "filter"],
                           parent_id: AlbumId | None, mirror_branch: bool) -> AlbumsMade:
    branch = _tag_branch(tag_path) if mirror_branch else [tag_path]
    if membership not in ("hand_picked", "filter"):
        raise invalid("membership", "hand_picked or filter")
    if parent_id is not None:
        _album(parent_id)
        _check_parent_kind(parent_id, membership)
    made: AlbumsMade = {"created": [], "updated": [], "photos_added": 0}
    ids_for: dict[str, int | None] = {}
    depth0 = len(tag_path.split("|"))
    for path in branch:
        parts = path.split("|")
        parent = parent_id if len(parts) == depth0 else ids_for.get("|".join(parts[:-1]))
        existing = next((a for a in _children(parent) if a["name"].lower() == parts[-1].lower()), None)
        if existing is not None:
            made["updated"].append(existing["album_id"])
            ids_for[path] = existing["album_id"]
            continue
        rule = {"type": "rule", "kind": "tag", "tag_paths": [path], "include_below": not mirror_branch}
        f: Filter = {"version": filters.FILTER_VERSION, "include_in_review": False,
                     "root": {"type": "group", "negate": False, "items": [{"join": "and", "node": rule}]}}  # type: ignore[typeddict-item]
        if membership == "filter":
            album = create_album(ctx, {"name": parts[-1], "parent_id": parent, "membership": "filter", "rules": f})
        else:
            album = create_album(ctx, {"name": parts[-1], "parent_id": parent})
            ids = _filter_ids(ctx, f)
            if ids:
                made["photos_added"] += add_to_album(ctx, album["album_id"], ids)["changed"]
        made["created"].append(album["album_id"])
        ids_for[path] = album["album_id"]
    return made


def create_folder_tree_album(ctx: RequestContext, session_id: SessionId, original_folder: str,
                             name: str | None = None, add_to: AlbumId | None = None) -> AlbumDetail:
    filters.get_node_filter(ctx, f"session:{session_id}")          # NOT_FOUND for an unknown session
    folder = original_folder.rstrip("/") if isinstance(original_folder, str) else ""
    if not folder:
        raise invalid("original_folder", "the imported top folder is needed")
    existing = _state["folder_trees"].get(folder.lower())
    if existing in _albums():
        return _detail(ctx, _albums()[existing])
    rule = {"type": "rule", "kind": "original_folder", "folder": folder}
    f: Filter = {"version": filters.FILTER_VERSION, "include_in_review": True,
                 "root": {"type": "group", "negate": False, "items": [{"join": "and", "node": rule}]}}  # type: ignore[typeddict-item]
    if not _filter_ids(ctx, f):
        raise not_found("original folder", folder)
    if add_to is not None:                 # CC-064: the operator chose to add these photos to that album
        target = _album(add_to)
        if target["membership"] == "filter":
            both = {**target["rules"], "root": {"type": "group", "negate": False, "items": [
                {"join": "and", "node": target["rules"]["root"]}, {"join": "or", "node": rule}]}}
            update_album(ctx, add_to, {"rules": both})
        else:
            add_to_album(ctx, add_to, _filter_ids(ctx, f))
        _state["folder_trees"][folder.lower()] = add_to
        return _detail(ctx, _albums()[add_to])
    album_name = name.strip() if isinstance(name, str) and name.strip() else folder.split("/")[-1]
    _check_name(album_name, None)
    album = create_album(ctx, {"name": album_name, "membership": "filter", "rules": f,
                               "group_by": ["folder"], "write_tags": True, "tag_mode": "custom",
                               "tag_path": album_name})
    _albums()[album["album_id"]]["is_folder_tree"] = True
    _state["folder_trees"][folder.lower()] = album["album_id"]
    return _detail(ctx, _albums()[album["album_id"]])


def update_album(ctx: RequestContext, album_id: AlbumId, changes: AlbumChange) -> AlbumDetail:
    a = _album(album_id)
    if not isinstance(changes, dict) or set(changes) - SETTING_KEYS:
        raise invalid("changes", "unknown album setting")
    _check_not_protected(album_id)
    kind = _membership(a)
    if kind != "filter" and ({"rules", "group_by"} & set(changes)):
        raise invalid("rules", "only smart albums have rules and grouping")
    if kind == "hand_picked" and changes.get("write_tags") is False:
        raise invalid("write_tags", "hand-picked albums always write tags")
    if changes.get("suggest_filter_id") is not None:
        if kind != "hand_picked":
            raise invalid("suggest_filter_id", "only hand-picked albums have a suggestion filter")
        filters.get_saved_filter(ctx, changes["suggest_filter_id"])
    if "group_by" in changes:
        _check_levels(changes["group_by"])
    if "sort" in changes:
        _check_sort(changes["sort"])
        if kind == "filter" and not changes["sort"]:
            raise invalid("sort", "a smart album sorts by rule only")
    merged = {**a, **changes}
    if merged.get("tag_mode") == "custom" and not merged.get("tag_path"):
        raise invalid("tag_path", "a custom tag target needs a tag")
    if merged.get("target_type") in ("meural", "google_photos") and not merged.get("target_ref"):
        raise invalid("target_ref", "choose the frame or the Google Photos album")
    if merged.get("copy_name_mode") == "template" and not merged.get("copy_name_template"):
        raise invalid("copy_name_template", "a template is needed")
    if "rules" in changes:
        _check_rules(ctx, "filter", changes["rules"], a.get("parent_id"), album_id)
    with fakes.lock():
        new_name = None
        if "name" in changes:
            new_name = _check_name(changes["name"], a.get("parent_id"), other_than=album_id)
        before = _snapshot()
        old_name = a["name"]
        for k, v in changes.items():
            a[k] = new_name if k == "name" else copy.deepcopy(v)
        if new_name is not None and new_name != old_name:
            _record(ctx, album_id, "rename", before, old_name=old_name, new_name=new_name,
                    old_parent=a.get("parent_id"), new_parent=a.get("parent_id"))
    return _detail(ctx, a)


def _check_move(album_id: AlbumId, parent_id: AlbumId | None) -> dict[str, Any]:
    a = _album(album_id)
    if parent_id is not None:
        _album(parent_id)
        if parent_id == album_id or parent_id in _descendants(album_id):
            raise _conflict("an album cannot go inside itself")
    if parent_id == a.get("parent_id"):
        return a
    _check_not_protected(album_id)
    if parent_id is not None and _protected(parent_id):
        raise _conflict("the new parent is protected; switch Protect off first", album_id=parent_id)
    _check_parent_kind(parent_id, _membership(a))
    branch = {album_id, *_descendants(album_id)}
    touched = branch | (set() if parent_id is None else {parent_id, *_ancestors(parent_id)})
    for other in list(_albums().values()):
        oid = other["album_id"]
        named = {x for r in _in_album_rules(other.get("rules")) for x in r.get("album_ids") or []}
        if _membership(other) == "filter" and (oid in branch or named & touched) and _refers_to(
                oid, other.get("rules"), parent_id if oid == album_id else other.get("parent_id"),
                (album_id, parent_id)):
            raise _conflict("the album's rules would take photos from the album itself")
    _check_name(a["name"], parent_id, other_than=album_id)
    return a


def set_album_parent(ctx: RequestContext, album_id: AlbumId, parent_id: AlbumId | None,
                     position: int | None = None) -> AlbumDetail:
    with fakes.lock():
        a = _check_move(album_id, parent_id)
        old_parent = a.get("parent_id")
        before = _snapshot()
        a["parent_id"] = parent_id
        _place(a, position)
        if old_parent != parent_id:
            for i, s in enumerate(_children(old_parent)):
                s["position"] = i
            _record(ctx, album_id, "move", before, old_name=a["name"], new_name=a["name"],
                    old_parent=old_parent, new_parent=parent_id)
    return _detail(ctx, a)


def _counts(ctx: RequestContext, ids: list[int]) -> dict[int, set[int]]:
    return {i: set(_members(ctx, i)) for i in ids if i in _albums()}


def preview_album_move(ctx: RequestContext, album_id: AlbumId, parent_id: AlbumId | None) -> AlbumMoveImpact:
    with fakes.lock():
        a = _check_move(album_id, parent_id)
        moved = [album_id, *_descendants(album_id)]
        tops = {_top(album_id)} | ({_top(parent_id)} if parent_id is not None else set())
        others = {d for t in tops for d in [t, *_descendants(t)]} | set(moved)
        others = {i for i in others if _membership(_albums()[i]) == "filter"}
        before = _counts(ctx, sorted(others))
        old = a.get("parent_id")
        a["parent_id"] = parent_id
        try:
            after = _counts(ctx, sorted(others))
        finally:
            a["parent_id"] = old
    effects: list[AlbumEffect] = []
    for i in sorted(others):
        b, f = before[i], after[i]
        if b != f:
            effects.append({"album_id": i, "path": _path(i), "join": len(f - b), "leave": len(b - f),
                            "before": len(b), "after": len(f)})
    empty = sum(1 for e in effects if e["after"] == 0 and e["before"] > 0)
    return {"albums_moved": len(moved), "albums_changed": len(effects), "become_empty": empty,
            "unchanged": len(set(moved) | others) - len(effects), "effects": effects}


def set_album_membership(ctx: RequestContext, album_id: AlbumId, membership: Membership,
                         rules: Filter | None = None) -> AlbumDetail:
    a = _album(album_id)
    if membership not in ("hand_picked", "filter"):
        raise invalid("membership", "hand_picked or filter")
    rules = _check_rules(ctx, membership, rules, a.get("parent_id"), album_id)
    _check_not_protected(album_id)
    old = _membership(a)
    if old == membership and (membership != "filter" or a.get("rules") == rules):
        return _detail(ctx, a)
    _check_parent_kind(a.get("parent_id"), membership)
    if membership == "filter" and any(_membership(c) != "filter" for c in _children(album_id)):
        raise _conflict("the album holds hand-picked albums, which cannot sit inside a smart album")
    with fakes.lock():
        before = _snapshot()
        members = fakes.library().album_members
        if membership == "hand_picked":
            members[album_id] = _members(ctx, album_id) if old == "filter" else members.get(album_id, [])
        else:
            members.pop(album_id, None)
        a.update({"membership": membership, "rules": rules,
                  "write_tags": True if membership == "hand_picked" else False})
        if membership != "filter":
            a["group_by"] = []
        if membership != "hand_picked":
            a["suggest_filter_id"] = None
        _record(ctx, album_id, "convert", before, old_name=a["name"], new_name=a["name"])
    return _detail(ctx, a)


def set_album_protected(ctx: RequestContext, album_id: AlbumId, protected: bool) -> AlbumDetail:
    a = _album(album_id)
    if bool(a.get("is_protected")) != bool(protected):
        with fakes.lock():
            before = _snapshot()
            a["is_protected"] = bool(protected)
            _record(ctx, album_id, "protect" if protected else "unprotect", before, new_name=a["name"])
    return _detail(ctx, a)


def set_album_pinned(ctx: RequestContext, album_id: AlbumId, pinned: bool) -> AlbumDetail:
    a = _album(album_id)
    a["is_pinned"] = bool(pinned)
    return _detail(ctx, a)


def get_album_cover(ctx: RequestContext, album_id: AlbumId) -> PhotoSummary | None:
    a = _album(album_id)
    own = _members(ctx, album_id)
    chosen = a.get("cover_photo_id")
    lib = fakes.library().photos
    if chosen in lib and (chosen in own or chosen in _members_below(ctx, album_id)):
        return fakes.summary(lib[chosen])
    below = not own and bool(_descendants(album_id))
    first = list_album_photos(ctx, album_id, below, page_size=1)["items"]
    return first[0] if first else None


def set_album_cover(ctx: RequestContext, album_id: AlbumId, photo_id: PhotoId | None) -> PhotoSummary | None:
    a = _album(album_id)
    if photo_id is not None:
        if not isinstance(photo_id, int) or isinstance(photo_id, bool):
            raise invalid("photo_id", "a photo ID, or nothing for the album's first photo")
        if photo_id not in _members(ctx, album_id) and photo_id not in _members_below(ctx, album_id):
            raise invalid("photo_id", "that photo is not in this album")
    a["cover_photo_id"] = photo_id
    return get_album_cover(ctx, album_id)


def set_album_shared_with(ctx: RequestContext, album_id: AlbumId, person_ids: list[PersonId]) -> AlbumDetail:
    a = _album(album_id)
    if not isinstance(person_ids, list) or any(not isinstance(p, int) or isinstance(p, bool) for p in person_ids):
        raise invalid("person_ids", "a list of people")
    ids = [p for p in dict.fromkeys(person_ids) if p != 1]
    if len(ids) > MAX_SHARED_WITH:
        raise invalid("person_ids", f"at most {MAX_SHARED_WITH} people")
    for p in ids:
        if p not in fakes.library().people:
            raise not_found("person", p)
    a["shared_with"] = ids
    return _detail(ctx, a)


def _tag_writers(ctx: RequestContext, ids: list[int]) -> set[int]:
    photos: set[int] = set()
    for i in ids:
        a = _albums()[i]
        if _membership(a) == "hand_picked" or (_membership(a) == "filter" and a.get("write_tags")):
            photos |= set(_members(ctx, i))
    return photos


def preview_delete_album(ctx: RequestContext, album_id: AlbumId) -> AlbumDeletePreview:
    _album(album_id)
    branch = [album_id, *_descendants(album_id)]
    losing = _tag_writers(ctx, branch)
    names = {_albums()[i]["name"].lower() for i in branch}
    elsewhere = [i for i in _albums() if i not in branch and _albums()[i]["name"].lower() in names]
    kept = len(losing & _tag_writers(ctx, elsewhere))
    return {"albums": len(branch), "photos_losing_tags": len(losing), "keywords_kept": kept}


def delete_album(ctx: RequestContext, album_id: AlbumId) -> AlbumDeleteResult:
    a = _album(album_id)
    branch = [album_id, *_descendants(album_id)]
    for i in branch:
        if _albums()[i].get("is_protected"):
            raise _conflict("a protected album would be deleted; switch Protect off first", album_id=i)
    _check_not_protected(album_id)
    losing = _tag_writers(ctx, branch)
    with fakes.lock():
        before = _snapshot()
        for i in branch:
            _albums().pop(i, None)
            fakes.library().album_members.pop(i, None)
        for n, s in enumerate(_children(a.get("parent_id"))):
            s["position"] = n
        _record(ctx, album_id, "delete", before, old_name=a["name"], old_parent=a.get("parent_id"))
    return {"albums_deleted": len(branch), "photos_losing_tags": len(losing)}


def _check_merge(ctx: RequestContext, album_id: AlbumId, into_album_id: AlbumId) -> tuple[dict, dict, int]:  # type: ignore[type-arg]
    a, b = _album(album_id), _album(into_album_id)
    if album_id == into_album_id:
        raise invalid("into_album_id", "an album cannot be merged into itself")
    if _membership(a) != "hand_picked" or _membership(b) != "hand_picked":
        raise _conflict("Merge into is for hand-picked albums only")
    _check_not_protected(album_id)
    if into_album_id in _descendants(album_id):
        raise _conflict("the target is inside the album being merged")
    for c in _children(album_id):
        _check_name(c["name"], into_album_id)
    new = set(_members(ctx, album_id)) - set(_members(ctx, into_album_id))
    return a, b, len(new)


def preview_album_merge(ctx: RequestContext, album_id: AlbumId, into_album_id: AlbumId) -> AlbumMergeResult:
    _, _, n = _check_merge(ctx, album_id, into_album_id)
    return {"photos_added": n, "album_deleted": album_id}


def delete_album_by_merging(ctx: RequestContext, album_id: AlbumId, into_album_id: AlbumId) -> AlbumMergeResult:
    with fakes.lock():
        a, b, n = _check_merge(ctx, album_id, into_album_id)
        before = _snapshot()
        members = fakes.library().album_members
        target = members.setdefault(into_album_id, [])
        target += [p for p in _members(ctx, album_id) if p not in target]
        for c in _children(album_id):
            c["parent_id"] = into_album_id
            _place(c, None)
        _albums().pop(album_id)
        members.pop(album_id, None)
        _record(ctx, album_id, "merge", before, old_name=a["name"], new_name=b["name"],
                old_parent=a.get("parent_id"), new_parent=into_album_id)
    return {"photos_added": n, "album_deleted": album_id}


def undo_album_change(ctx: RequestContext, album_id: AlbumId | None = None) -> AlbumHistoryEntry:
    with fakes.lock():
        stack = [u for u in _state["undo"] if u["user"] == ctx.user_id]
        if not stack:
            raise _conflict("there is nothing to undo")
        last = stack[-1]
        entry, before = last["entry"], last["before"]
        aid = entry["album_id"]
        if album_id is not None and aid != album_id:
            raise _conflict("that change can no longer be undone; nothing was changed")
        restored = before["albums"].get(aid)
        if restored is not None:
            for s in _albums().values():
                if s["album_id"] != aid and s["name"].lower() == restored["name"].lower():
                    raise _conflict(f"another album there is now named {s['name']}")
        _state["undo"].remove(last)
        lib = fakes.library()
        touched = {aid, entry.get("new_parent"), *[k for k in before["albums"] if k not in lib.albums]}
        later = {k: v for k, v in lib.albums.items() if k not in before["albums"] and k != aid}
        lib.albums.clear()
        lib.albums.update(copy.deepcopy(before["albums"]))
        lib.albums.update(later)
        for k in touched:
            if k in before["members"]:
                lib.album_members[k] = list(before["members"][k])
            elif k not in lib.albums:
                lib.album_members.pop(k, None)
        if entry["action"] == "folders":      # a folder-tree album's folders (CC-067)
            _state["places"], _state["made_folders"] = before["places"], before["made_folders"]
            _record(ctx, aid, "folders", None, old_name=entry.get("old_name"),
                    new_name=f"took back: {entry.get('new_name')}", undoable=False)
            return entry
        name = restored["name"] if restored else entry.get("new_name")
        _record(ctx, aid, entry["action"], None, old_name=entry.get("new_name"), new_name=name,
                old_parent=entry.get("new_parent"), new_parent=entry.get("old_parent"), undoable=False)
        return entry


# --- Photos in hand-picked albums ------------------------------------------------------------

def _hand_picked(album_id: AlbumId) -> dict[str, Any]:
    a = _album(album_id)
    if _membership(a) != "hand_picked":
        raise _conflict("photos can be added and removed only in hand-picked albums; a filter decides the rest")
    return a


def _tag_recipe(node: dict[str, Any]) -> list[str] | None:
    from core.albums._targets import tag_recipe
    return tag_recipe(node)


def _how(a: dict[str, Any]) -> tuple[str, list[str], str | None]:
    from core.albums import _targets as t
    from core.shared import features
    if _membership(a) == "hand_picked":
        return "photos", [], None
    if a.get("is_folder_tree"):
        return ("none", [], t.PROTECTED) if _protected(a["album_id"]) else ("folder", [], None)
    rules = a.get("rules")
    if not (rules and rules["root"].get("items")):
        return "none", [], t.EVERY_PHOTO
    tags = _tag_recipe(rules["root"])
    if tags is None:
        return "none", [], t.RULES_WORDS
    if not tags:
        return "none", [], t.EVERY_PHOTO
    if not features.is_on(runtime.db(), "tags"):
        return "none", tags, t.TAGS_OFF
    return "tags", tags, None


def list_album_targets(ctx: RequestContext) -> list[AlbumTarget]:
    with fakes.lock():
        out: list[AlbumTarget] = []

        def walk(parent: int | None, path: list[str]) -> None:
            for a in _children(parent):
                here = [*path, a["name"]]
                add_by, tags, reason = _how(a)
                out.append({"album_id": a["album_id"], "name": a["name"], "parent_id": a.get("parent_id"),
                            "path": here, "depth": len(path), "membership": _membership(a),  # type: ignore[typeddict-item]
                            "is_folder_tree": bool(a.get("is_folder_tree")), "is_protected": bool(a.get("is_protected")),
                            "add_by": add_by, "tags": tags, "reason": reason})  # type: ignore[typeddict-item]
                walk(a["album_id"], here)
        walk(None, [])
        return out


def add_to_album(ctx: RequestContext, album_id: AlbumId, photo_ids: list[PhotoId]) -> BatchResult:
    a = _album(album_id)
    if _membership(a) == "filter":
        add_by, tags, reason = _how(a)
        if add_by == "folder":
            r = _put_in_folder(ctx, album_id, photo_ids, "", only_new=True)
            return {"changed": r["added"], "failed": r["failed"]}
        if add_by != "tags":
            raise _conflict(reason or "its rules decide what it holds", album_id=album_id)
        _check_ids(photo_ids)
        import core.ratings.service as ratings
        lib = fakes.library()
        before = set(_members(ctx, album_id))
        want = [p for p in dict.fromkeys(photo_ids) if p in lib.photos and p not in before]
        if want:
            ratings.add_tags(ctx, want, tags)
        now = set(_members(ctx, album_id))
        failed = [Failure(id=p, code=str(ErrorCode.NOT_FOUND), reason="photo not found")
                  for p in dict.fromkeys(photo_ids) if p not in lib.photos]
        failed += [Failure(id=p, code=str(ErrorCode.CONFLICT), reason="it got the tags but is still waiting in "
                           "Needs review: it shows in the album once reviewed") for p in want if p not in now]
        return {"changed": sum(1 for p in want if p in now), "failed": failed}
    _hand_picked(album_id)
    _check_ids(photo_ids)
    changed, failed = 0, []
    with fakes.lock():
        lib = fakes.library()
        members = lib.album_members.setdefault(album_id, [])
        for pid in dict.fromkeys(photo_ids):
            if pid not in lib.photos:
                failed.append(Failure(id=pid, code=str(ErrorCode.NOT_FOUND), reason="photo not found"))
            elif pid not in members:
                members.append(pid)
                changed += 1
        _state["recent"] = [album_id] + [i for i in _state["recent"] if i != album_id][:19]
    return {"changed": changed, "failed": failed}


def remove_from_album(ctx: RequestContext, album_id: AlbumId, photo_ids: list[PhotoId]) -> BatchResult:
    a = _album(album_id)
    if _membership(a) == "filter" and a.get("is_folder_tree"):
        _check_not_protected(album_id)
        _check_ids(photo_ids)
        with fakes.lock():
            lib = fakes.library()
            placed = _state["places"].get(album_id, {})
            rules = a["rules"] if a["rules"] and a["rules"]["root"].get("items") else filters.get_node_filter(ctx, "library:all")
            by_rules = set(_filter_ids(ctx, rules))
            failed = [Failure(id=p, code=str(ErrorCode.NOT_FOUND), reason="photo not found")
                      for p in dict.fromkeys(photo_ids) if p not in lib.photos]
            failed += [Failure(id=p, code=str(ErrorCode.CONFLICT), reason="it came from the album's folders on the "
                               "drive: move it to another folder instead") for p in dict.fromkeys(photo_ids) if p in by_rules]
            out = [p for p in dict.fromkeys(photo_ids) if p in placed and p not in by_rules]
            if out:
                before = _snapshot()
                for p in out:
                    del placed[p]
                _record(ctx, album_id, "folders", before, old_name=a["name"],
                        new_name=f"took {len(out)} photo{'' if len(out) == 1 else 's'} out")
            return {"changed": len(out), "failed": failed}
    _hand_picked(album_id)
    _check_not_protected(album_id)
    _check_ids(photo_ids)
    changed, failed = 0, []
    with fakes.lock():
        lib = fakes.library()
        members = lib.album_members.setdefault(album_id, [])
        for pid in dict.fromkeys(photo_ids):
            if pid not in lib.photos:
                failed.append(Failure(id=pid, code=str(ErrorCode.NOT_FOUND), reason="photo not found"))
            elif pid in members:
                members.remove(pid)
                changed += 1
    return {"changed": changed, "failed": failed}


def set_album_order(ctx: RequestContext, album_id: AlbumId, photo_ids: list[PhotoId]) -> BatchResult:
    a = _hand_picked(album_id)
    _check_not_protected(album_id)
    _check_ids(photo_ids)
    with fakes.lock():
        members = fakes.library().album_members.setdefault(album_id, [])
        failed = [Failure(id=p, code=str(ErrorCode.NOT_FOUND), reason="the photo is not in the album")
                  for p in dict.fromkeys(photo_ids) if p not in members]
        first = [p for p in dict.fromkeys(photo_ids) if p in members]
        new = first + [p for p in members if p not in first]
        changed = sum(1 for i, p in enumerate(new) if members[i] != p)
        members[:] = new
        a["sort"] = []
    return {"changed": changed, "failed": failed}


# --- Filter albums ---------------------------------------------------------------------------

def _filter_album(album_id: AlbumId) -> dict[str, Any]:
    a = _album(album_id)
    if _membership(a) != "filter":
        raise _conflict("only filter albums are refreshed")
    return a


def _last(ctx: RequestContext, album_id: AlbumId) -> set[int]:
    if album_id not in _state["last_members"]:
        _state["last_members"][album_id] = set(_members(ctx, album_id))
    return _state["last_members"][album_id]


def preview_refresh_filter_album(ctx: RequestContext, album_id: AlbumId) -> RefreshPreview:
    _filter_album(album_id)
    last, now = _last(ctx, album_id), set(_members(ctx, album_id))
    return {"album_id": album_id, "join": len(now - last), "leave": len(last - now), "before": len(last),
            "after": len(now)}


def _refresh_handler(handle) -> dict[str, Any]:  # type: ignore[no-untyped-def]
    ctx = handle.ctx
    ids = handle.params["album_ids"]
    joined = left = changed = 0
    failed: list[Failure] = []
    for n, aid in enumerate(ids):
        if aid not in _albums():
            failed.append(Failure(id=aid, code=str(ErrorCode.NOT_FOUND), reason="album not found"))
            continue
        last, now = set(_last(ctx, aid)), set(_members(ctx, aid))
        joined, left = joined + len(now - last), left + len(last - now)
        changed += int(now != last)
        _state["last_members"][aid] = now
        _albums()[aid]["last_refresh"] = _now()
        handle.progress(n + 1, len(ids))
    return {"changed": changed, "failed": failed, "joined": joined, "left": left}


def _submit_refresh(ctx: RequestContext, album_ids: list[int]) -> JobId:
    runtime.jobs().register("refresh_album", _refresh_handler)
    return runtime.jobs().submit(ctx, "refresh_album", {"album_ids": album_ids})


def start_refresh_filter_album(ctx: RequestContext, album_id: AlbumId) -> JobId:
    _filter_album(album_id)
    _last(ctx, album_id)
    return _submit_refresh(ctx, [album_id])


def start_refresh_filter_albums(ctx: RequestContext) -> JobId:
    ids = sorted(a["album_id"] for a in _albums().values() if _membership(a) == "filter")
    for i in ids:
        _last(ctx, i)
    return _submit_refresh(ctx, ids)


def check_filter_albums_for_photos(ctx: RequestContext, photo_ids: list[PhotoId]) -> FilterAlbumCheck:
    _check_ids(photo_ids)
    ids = {p for p in photo_ids if p in fakes.library().photos}
    joined = left = changed = 0
    for a in list(_albums().values()):
        if _membership(a) != "filter":
            continue
        last, now = _last(ctx, a["album_id"]), set(_members(ctx, a["album_id"])) & ids
        j, l_ = now - last, (last & ids) - now
        if j or l_:
            changed += 1
            joined, left = joined + len(j), left + len(l_)
            _state["last_members"][a["album_id"]] = (last - l_) | j
    return {"photos_checked": len(ids), "albums_changed": changed, "joined": joined, "left": left}


# --- Drafts ----------------------------------------------------------------------------------

def _draft(draft_id: str) -> dict[str, Any]:
    d = _state["drafts"].get(draft_id)
    if d is None:
        raise not_found("album draft", draft_id)
    return d


def create_album_draft(ctx: RequestContext) -> AlbumDraft:
    draft_id = f"draft-{_state['next_draft']}"
    _state["next_draft"] += 1
    _state["drafts"][draft_id] = {"draft_id": draft_id, "changes": [], "created": _now()}
    return copy.deepcopy(_state["drafts"][draft_id])


def list_album_drafts(ctx: RequestContext, cursor: str | None = None,
                      page_size: int | None = None) -> Page[AlbumDraft]:
    rows = sorted(_state["drafts"].values(), key=lambda d: d["created"], reverse=True)
    return _page([copy.deepcopy(d) for d in rows], cursor, page_size)


def get_album_draft(ctx: RequestContext, draft_id: str) -> AlbumDraft:
    return copy.deepcopy(_draft(draft_id))


PAYLOAD_NEEDS = {"create": ("name",), "rename": ("name",), "move": (), "delete": (), "convert": ("membership",),
                 "merge": ("into_ref",), "set_settings": (), "add_photos": ("photo_ids",),
                 "remove_photos": ("photo_ids",), "reorder": ("photo_ids",)}


def _ref_ok(d: dict[str, Any], ref: Any) -> bool:
    if ref is None:
        return True
    if isinstance(ref, str) and ref.startswith("new:"):
        return any(c["change_type"] == "create" and f"new:{c['seq']}" == ref for c in d["changes"])
    return isinstance(ref, str) and ref.isdigit() and int(ref) in _albums()


def add_album_draft_change(ctx: RequestContext, draft_id: str, change: NewDraftChange) -> AlbumDraft:
    d = _draft(draft_id)
    kind = change.get("change_type") if isinstance(change, dict) else None
    if kind not in CHANGE_TYPES:
        raise invalid("change_type", "unknown change type")
    payload = change.get("payload") or {}
    if not isinstance(payload, dict) or any(k not in payload for k in PAYLOAD_NEEDS[kind]):
        raise invalid("payload", f"a {kind} change needs {', '.join(PAYLOAD_NEEDS[kind])}")
    if len(d["changes"]) >= 1000:
        raise invalid("change", "at most 1,000 changes in a draft")
    ref = change.get("album_ref")
    if kind != "create" and ref is None:
        raise invalid("album_ref", "which album does this change?")
    for r in (ref, payload.get("parent_ref"), payload.get("into_ref")):
        if not _ref_ok(d, r):
            raise not_found("album", r)
    seq = max((c["seq"] for c in d["changes"]), default=0) + 1
    d["changes"].append({"seq": seq, "change_type": kind, "album_ref": ref, "payload": copy.deepcopy(payload),
                         "created": _now()})
    return copy.deepcopy(d)


def remove_album_draft_change(ctx: RequestContext, draft_id: str, seq: int) -> AlbumDraft:
    d = _draft(draft_id)
    c = next((c for c in d["changes"] if c["seq"] == seq), None)
    if c is None:
        raise not_found("draft change", seq)
    ref = f"new:{seq}"
    if c["change_type"] == "create" and any(
            ref in (o.get("album_ref"), o["payload"].get("parent_ref"), o["payload"].get("into_ref"))
            for o in d["changes"] if o["seq"] != seq):
        raise _conflict("a later change uses the album this change creates")
    d["changes"].remove(c)
    return copy.deepcopy(d)


def _resolve(ref: Any, made: dict[str, int]) -> int | None:
    if ref is None:
        return None
    if isinstance(ref, str) and ref.startswith("new:"):
        if ref not in made:
            raise not_found("album", ref)
        return made[ref]
    return int(ref)


def _apply_change(ctx: RequestContext, c: dict[str, Any], made: dict[str, int]) -> tuple[int | None, str]:
    p, kind = c["payload"], c["change_type"]
    aid = _resolve(c.get("album_ref"), made)
    if kind == "create":
        spec = {k: v for k, v in p.items() if k != "parent_ref"}
        if "parent_ref" in p:
            spec["parent_id"] = _resolve(p["parent_ref"], made)
        new = create_album(ctx, spec)  # type: ignore[arg-type]
        made[f"new:{c['seq']}"] = new["album_id"]
        return new["album_id"], f"Create {new['name']}"
    assert aid is not None
    name = _album(aid)["name"]
    if kind == "rename":
        update_album(ctx, aid, {"name": p["name"]})
        return aid, f"Rename {name} to {p['name']}"
    if kind == "move":
        parent = _resolve(p.get("parent_ref"), made)
        set_album_parent(ctx, aid, parent, p.get("position"))
        return aid, f"Move {name} under {_album(parent)['name'] if parent else 'the top level'}"
    if kind == "delete":
        delete_album(ctx, aid)
        return None, f"Delete {name}"
    if kind == "convert":
        set_album_membership(ctx, aid, p["membership"], p.get("rules"))
        return aid, f"Make {name} {p['membership'].replace('_', '-')}"
    if kind == "merge":
        into = _resolve(p["into_ref"], made)
        delete_album_by_merging(ctx, aid, into)  # type: ignore[arg-type]
        return into, f"Merge {name} into {_album(into)['name']}"  # type: ignore[arg-type]
    if kind == "set_settings":
        update_album(ctx, aid, p)  # type: ignore[arg-type]
        return aid, f"Change the settings of {name}"
    if kind == "add_photos":
        add_to_album(ctx, aid, p["photo_ids"])
        return aid, f"Add {len(p['photo_ids'])} photos to {name}"
    if kind == "remove_photos":
        remove_from_album(ctx, aid, p["photo_ids"])
        return aid, f"Remove {len(p['photo_ids'])} photos from {name}"
    set_album_order(ctx, aid, p["photo_ids"])
    return aid, f"Reorder {name}"


def _module_snapshot() -> dict[str, Any]:
    return {"lib": _snapshot(), "state": copy.deepcopy({k: v for k, v in _state.items() if k != "drafts"}),
            "next_album": fakes.library().next_ids["album"]}


def _restore(snap: dict[str, Any]) -> None:
    lib = fakes.library()
    lib.albums.clear()
    lib.albums.update(snap["lib"]["albums"])
    lib.album_members.clear()
    lib.album_members.update(snap["lib"]["members"])
    lib.next_ids["album"] = snap["next_album"]
    _state.update(snap["state"])


def preview_album_draft(ctx: RequestContext, draft_id: str, album_ref: str | None = None) -> DraftPreview:
    d = _draft(draft_id)
    if album_ref is not None and not _ref_ok(d, album_ref):
        raise not_found("album", album_ref)
    effects = []
    count, ids = 0, []
    with fakes.lock():
        snap = _module_snapshot()
        made: dict[str, int] = {}
        try:
            for c in d["changes"]:
                before = {i: len(_members(ctx, i)) for i in list(_albums())}
                try:
                    target, text = _apply_change(ctx, c, made)
                    problem = None
                except ServiceError as e:
                    target, text, problem = None, c["change_type"], e.message
                after = {i: len(_members(ctx, i)) for i in list(_albums())}
                effect, knock = "", []
                for i in sorted(set(before) & set(after)):
                    if before[i] != after[i]:
                        diff = after[i] - before[i]
                        e_ = {"album_id": i, "path": _path(i), "join": max(diff, 0), "leave": max(-diff, 0),
                              "before": before[i], "after": after[i]}
                        if i == target:
                            effect = (f"{abs(diff)} photos {'join' if diff > 0 else 'leave'} "
                                      f"({before[i]} to {after[i]})")
                        else:
                            knock.append(e_)
                effects.append({"seq": c["seq"], "description": text, "effect": effect, "knock_on": knock,
                                "problem": problem})
            if album_ref is not None:
                try:
                    aid = _resolve(album_ref, made)
                    if aid in _albums():
                        members = _members(ctx, aid)  # type: ignore[arg-type]
                        count, ids = len(members), members[:50]
                except ServiceError:
                    pass
        finally:
            _restore(snap)
    return {"draft_id": draft_id, "changes": effects, "can_write": all(e["problem"] is None for e in effects),  # type: ignore[typeddict-item]
            "photo_count": count, "photo_ids": ids}


def update_albums_from_draft(ctx: RequestContext, draft_id: str) -> DraftWriteResult:
    d = _draft(draft_id)
    touched: set[int] = set()
    made: dict[str, int] = {}
    with fakes.lock():
        snap = _module_snapshot()
        for c in d["changes"]:
            try:
                target, _ = _apply_change(ctx, c, made)
            except ServiceError as e:
                _restore(snap)
                if e.code is ErrorCode.INVALID_INPUT and "where its filter looks" in e.message:
                    raise
                raise ServiceError(ErrorCode.CONFLICT, f"change {c['seq']}: {e.message}",
                                   {"seq": c["seq"], "problem": e.message, "code": str(e.code)}) from None
            if target is not None:
                touched.add(target)
        del _state["drafts"][draft_id]
    refresh = sorted(i for i in touched if i in _albums() and _membership(_albums()[i]) == "filter")
    job_id = _submit_refresh(ctx, refresh) if refresh else None
    return {"albums_changed": len(touched), "created": made, "job_id": job_id}


def delete_album_draft(ctx: RequestContext, draft_id: str) -> None:
    _draft(draft_id)
    del _state["drafts"][draft_id]


# --- A folder-tree album's own folders (CC-067) -----------------------------------------------

def _tree_album(album_id: AlbumId) -> dict[str, Any]:
    a = _album(album_id)
    if not a.get("is_folder_tree") or _membership(a) != "filter":
        raise invalid("album_id", "an album made from an imported folder tree")
    return a


def _tops(a: dict[str, Any]) -> list[str]:
    out: list[str] = []

    def walk(node: dict[str, Any]) -> None:
        if node.get("type") == "group":
            for item in node.get("items", []):
                walk(item["node"])
        elif node.get("kind") == "original_folder" and node.get("folder"):
            out.append(node["folder"].replace("\\", "/").rstrip("/"))
    walk(a["rules"]["root"])
    return sorted(out, key=len, reverse=True)


def _clean_folder(folder: Any, field: str = "folder") -> str:
    if not isinstance(folder, str):
        raise invalid(field, "a folder of the album, its names joined with /")
    names = [x.strip() for x in folder.replace("\\", "/").split("/") if x.strip()]
    if any("|" in x for x in names):
        raise invalid(field, "a folder name cannot hold |")
    return "/".join(names)


def _clean_folder_name(name: Any) -> str:
    if not isinstance(name, str) or not name.strip() or any(c in name for c in "/\\|") or len(name.strip()) > 100:
        raise invalid("name", "a folder name without / \\ or |, at most 100 characters")
    return name.strip()


def _tree(ctx: RequestContext, album_id: AlbumId) -> tuple[dict[str, Any], dict[int, str], dict[str, str]]:
    """The album, each photo's folder (moved, else its original folder below a top), every folder by key."""
    a = _tree_album(album_id)
    tops = _tops(a)
    moved = _state["places"].get(album_id, {})
    photos = fakes.library().photos
    where: dict[int, str] = {}
    for pid in _members(ctx, album_id):
        if pid in moved:
            where[pid] = moved[pid]
            continue
        f = photos[pid].folder.replace("\\", "/").rstrip("/") if pid in photos else ""
        top = next((t for t in tops if f.lower() == t.lower() or f.lower().startswith(t.lower() + "/")), None)
        where[pid] = "/".join(x for x in f[len(top):].split("/") if x) if top else ""
    folders = {"": ""}
    for f in [*(where[p] for p in sorted(where)), *sorted(_state["made_folders"].get(album_id, set()))]:
        names = f.split("/") if f else []
        for d in range(1, len(names) + 1):
            folders.setdefault("/".join(names[:d]).lower(), "/".join(names[:d]))
    return a, where, folders


def _under(f: str, top: str) -> bool:
    return not top or f.lower() == top.lower() or f.lower().startswith(top.lower() + "/")


def _find_folder(folders: dict[str, str], folder: str) -> str:
    if folder.lower() not in folders:
        raise not_found("folder", folder)
    return folders[folder.lower()]


def list_album_folders(ctx: RequestContext, album_id: AlbumId) -> list[AlbumFolder]:
    with fakes.lock():
        a, where, folders = _tree(ctx, album_id)
        made = {f.lower() for f in _state["made_folders"].get(album_id, set())}
        out: list[AlbumFolder] = []
        for k in sorted(folders, key=lambda k: [x.lower() for x in folders[k].split("/")] if k else []):
            f = folders[k]
            inside = [p for p, w in where.items() if _under(w, f)]
            out.append({"folder": f, "name": f.split("/")[-1] if f else a["name"], "path": f.split("/") if f else [],
                        "depth": len(f.split("/")) if f else 0,
                        "photo_count": sum(1 for w in where.values() if w.lower() == k),
                        "total_count": len(inside), "cover_photo_id": min(inside) if inside else None,
                        "has_children": any(kk != k and (not k or kk.startswith(k + "/")) for kk in folders),
                        "made_here": k in made})
        return out


def list_album_folder_photos(ctx: RequestContext, album_id: AlbumId, folder: str, include_below: bool = False,
                             cursor: str | None = None, page_size: int | None = None) -> Page[PhotoId]:
    with fakes.lock():
        _, where, folders = _tree(ctx, album_id)
        f = _find_folder(folders, _clean_folder(folder))
        ids = [p for p, w in where.items() if w.lower() == f.lower() or (include_below and _under(w, f))]
        return _page(ids, cursor, page_size)


def set_album_folder(ctx: RequestContext, album_id: AlbumId, photo_ids: list[PhotoId], folder: str) -> FolderMoveResult:
    return _put_in_folder(ctx, album_id, photo_ids, folder)


def _put_in_folder(ctx: RequestContext, album_id: AlbumId, photo_ids: list[PhotoId], folder: str,
                   only_new: bool = False) -> FolderMoveResult:
    with fakes.lock():
        _check_ids(photo_ids)
        a, where, folders = _tree(ctx, album_id)
        _check_not_protected(album_id)
        target = _find_folder(folders, _clean_folder(folder))
        before = _snapshot()
        photos = fakes.library().photos
        failed = [Failure(id=p, code=str(ErrorCode.NOT_FOUND), reason="photo not found")
                  for p in dict.fromkeys(photo_ids) if p not in photos]
        joining = [p for p in dict.fromkeys(photo_ids) if p in photos and p not in where]
        moved = [] if only_new else [p for p in dict.fromkeys(photo_ids) if p in where and where[p] != target]
        for p in [*moved, *joining]:
            _state["places"].setdefault(album_id, {})[p] = target
        name = target.split("/")[-1] if target else a["name"]
        if moved or joining:
            _record(ctx, album_id, "folders", before, old_name=a["name"],
                    new_name=f"put {len(moved) + len(joining)} photos in {name}")
        return {"changed": len(moved) + len(joining), "added": len(joining), "failed": failed, "folder": target,
                "name": name}


def create_album_folder(ctx: RequestContext, album_id: AlbumId, parent: str, name: str) -> AlbumFolder:
    with fakes.lock():
        a, _, folders = _tree(ctx, album_id)
        _check_not_protected(album_id)
        under = _find_folder(folders, _clean_folder(parent, "parent"))
        n = _clean_folder_name(name)
        folder = f"{under}/{n}" if under else n
        if folder.lower() in folders:
            raise _conflict(f"that folder already has a folder named {n}", folder=folders[folder.lower()])
        before = _snapshot()
        _state["made_folders"].setdefault(album_id, set()).add(folder)
        _record(ctx, album_id, "folders", before, old_name=a["name"], new_name=f"made the folder {folder}")
    return next(f for f in list_album_folders(ctx, album_id) if f["folder"] == folder)


def update_album_folder(ctx: RequestContext, album_id: AlbumId, folder: str, name: str) -> AlbumFolder:
    with fakes.lock():
        a, where, folders = _tree(ctx, album_id)
        _check_not_protected(album_id)
        old = _find_folder(folders, _clean_folder(folder))
        if not old:
            raise invalid("folder", "the album's top folder is named by the album: rename the album instead")
        n = _clean_folder_name(name)
        parent = old.rsplit("/", 1)[0] if "/" in old else ""
        new = f"{parent}/{n}" if parent else n
        if new.lower() in folders and new.lower() != old.lower():
            raise _conflict(f"a folder beside it is named {n}", folder=folders[new.lower()])
        before = _snapshot()
        for p, w in where.items():
            if _under(w, old):
                _state["places"].setdefault(album_id, {})[p] = new + w[len(old):]
        made = _state["made_folders"].get(album_id, set())
        _state["made_folders"][album_id] = {new + f[len(old):] if _under(f, old) else f for f in made}
        _record(ctx, album_id, "folders", before, old_name=a["name"], new_name=f"renamed the folder {old} to {n}")
    return next(f for f in list_album_folders(ctx, album_id) if f["folder"] == new)


def delete_album_folder(ctx: RequestContext, album_id: AlbumId, folder: str) -> None:
    with fakes.lock():
        a, where, folders = _tree(ctx, album_id)
        _check_not_protected(album_id)
        gone = _find_folder(folders, _clean_folder(folder))
        if not gone:
            raise invalid("folder", "the album's top folder cannot be removed")
        held = [p for p, w in where.items() if _under(w, gone)]
        if held:
            raise _conflict(f"the folder still holds {len(held)} photos: move them to another folder first",
                            folder=gone, photos=len(held))
        before = _snapshot()
        _state["made_folders"][album_id] = {f for f in _state["made_folders"].get(album_id, set()) if not _under(f, gone)}
        _record(ctx, album_id, "folders", before, old_name=a["name"], new_name=f"removed the folder {gone}")
