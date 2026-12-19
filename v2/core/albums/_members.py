"""Which photos an album holds: stored for hand-picked albums, worked out for smart albums.

What: a smart album's photos are its own rules' photos (C8 list_photos); the
self-reference rule; and which smart albums depend on other albums, so a change
to one can be carried to the others.
Why: smart album members are worked out, never stored (Spec 3, How albums are
stored); each smart album owns its rules (CC-018).
Outcome: members(), members_below() and the dependency checks every change uses.

Where a smart album looks: the whole archive, narrowed only by its rules. With no rules yet it
holds every photo, exactly the photos of Photos › All photos (D-47); each rule narrows it. An
in_album rule naming an album ABOVE it, with what is inside ("Album Italy, and
inside it"), is how it looks only among other albums: the album itself is left
out of that rule (C8's compiler skips an album while working it out). Naming
the album itself or an album inside it, or reaching it through a chain of
other smart albums' rules, is refused (CONFLICT).
"""
from __future__ import annotations

import json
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


def check_rules(ctx: RequestContext, rules: Any) -> str:
    """A smart album's rules, checked by C8 (INVALID_INPUT, NOT_AVAILABLE), in their stored form."""
    if not isinstance(rules, dict):
        raise invalid("rules", "a smart album needs its rules")
    filters.preview_filter(ctx, rules)    # type: ignore[arg-type]
    return json.dumps({"version": rules.get("version", filters.FILTER_VERSION),
                       "include_in_review": bool(rules.get("include_in_review", False)), "root": rules["root"]})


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


def own_in_album_filter(album_id: int) -> Filter:
    """The filter "In album <album_id>" for its own photos only (not the albums inside it); the album's own
    rules decide whether photos still in review are in."""
    return {"version": filters.FILTER_VERSION, "include_in_review": True,
            "root": {"type": "group", "negate": False, "items": [
                {"join": "and", "node": {"type": "rule", "kind": "in_album", "album_ids": [album_id],
                                         "include_sub_albums": False}}]}}


# --- Members -----------------------------------------------------------------------------------

def has_rules(f: Filter | None) -> bool:
    """Does a smart album's filter hold at least one rule? (none: every photo, D-47)"""
    return bool(f and f["root"].get("items"))  # type: ignore[typeddict-item]


def own_filter(ctx: RequestContext, a: dict[str, Any]) -> Filter:
    """The filter a smart album's photos are worked out from: its rules, or with no rules yet
    Photos › All photos' own filter (D-47), so the two can never differ."""
    f = st.rules(a)
    return f if has_rules(f) else filters.get_node_filter(ctx, "library:all")  # type: ignore[return-value]


def members(ctx: RequestContext, a: dict[str, Any]) -> list[int]:
    """The album's own photos: manual order for hand-picked albums, the rules' order for smart albums."""
    if a["membership"] == "hand_picked":
        return st.stored_members(a["id"])
    busy: set[int] = getattr(_busy, "ids", set())
    if a["id"] in busy:               # a chain the self-reference rule refuses; never loop
        return []
    _busy.ids = busy | {a["id"]}
    try:
        ids = filter_ids(ctx, own_filter(ctx, a))
        if a.get("is_folder_tree"):
            ids += placed_by_hand(ctx, a, set(ids))
        return ids
    finally:
        _busy.ids = busy


def placed_by_hand(ctx: RequestContext, a: dict[str, Any], have: set[int]) -> list[int]:
    """A folder-tree album's photos put in its folders by hand (CC-069; their AlbumFolderPlaces rows), that its
    rules do not hold: shown as the album shows its photos (not in the vault; in review only when its rules
    include those). C8's in_album and album_folder rules count them the same way."""
    rows = [r[0] for r in st.q("SELECT photo_id FROM AlbumFolderPlaces WHERE album_id = ? ORDER BY photo_id",
                               (a["id"],)) if r[0] not in have]
    if not rows:
        return []
    rules = st.rules(a) or {}
    out: list[int] = []
    for part in st.chunks(rows, 5000):
        out += filter_ids(ctx, {"version": filters.FILTER_VERSION,
                                "include_in_review": bool(rules.get("include_in_review", True)),
                                "root": {"type": "group", "negate": False, "items": [
                                    {"join": "and", "node": {"type": "rule", "kind": "photo_ids", "photo_ids": part}}]}})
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
    return len(members(ctx, a))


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


def referenced(f: Filter | None) -> set[int]:
    """Albums whose photos rules read through their in_album rules (with their branches where asked)."""
    out: set[int] = set()
    for rule in in_album_rules(f) if f else []:
        for aid in rule.get("album_ids") or []:
            out.add(aid)
            if rule.get("include_sub_albums") and st.row(aid) is not None:
                out.update(st.descendants(aid))
    return out


def depends_on(ctx: RequestContext, a: dict[str, Any]) -> set[int]:
    """The albums a smart album's photos are worked out from."""
    return referenced(st.rules(a)) if a["membership"] == "filter" else set()


class _Tree:
    """The album tree for the self-reference rule: as stored, or as it would be after moving the
    branch under `root` to `new_parent` (move = (root, new_parent))."""

    def __init__(self, move: tuple[int, int | None] | None = None):
        self.branch: set[int] = set()
        self.chain: set[int] = set()
        if move is not None:
            root, new_parent = move
            self.branch = {root, *st.descendants(root)}
            self.chain = set() if new_parent is None else {new_parent, *st.ancestors(new_parent)}

    def ancestors(self, aid: int) -> set[int]:
        if aid in self.branch:
            return {x for x in st.ancestors(aid) if x in self.branch} | self.chain
        return set(st.ancestors(aid))

    def descendants(self, aid: int) -> set[int]:
        out = set(st.descendants(aid))
        if self.branch and aid not in self.branch:
            out -= self.branch
            if aid in self.chain:
                out |= self.branch
        return out


def _named(f: Filter | None, above: set[int], tree: _Tree) -> set[int]:
    """The albums rules name, for the self-reference rule: an album above the owner named with what
    is inside it is left out (the owner is skipped there), as is the branch below it."""
    out: set[int] = set()
    for rule in in_album_rules(f) if f else []:
        for aid in rule.get("album_ids") or []:
            if aid in above and rule.get("include_sub_albums"):
                continue
            out.add(aid)
            if rule.get("include_sub_albums") and st.row(aid) is not None:
                out.update(tree.descendants(aid))
    return out


def refers_to_itself(album_id: int | None, rules: Filter | None, parent_id: int | None,
                     move: tuple[int, int | None] | None = None) -> bool:
    """Would the album, with these rules under parent_id, read its own photos: by naming itself or an
    album inside it, or through a chain of other smart albums' rules? album_id None: a new album.
    move: (root, new parent) to check the tree as it would be after moving that branch."""
    if album_id is None:
        return False
    tree = _Tree(move)
    branch = {album_id, *st.descendants(album_id)}
    above = set() if parent_id is None else {parent_id, *tree.ancestors(parent_id)}
    todo, seen = list(_named(rules, above, tree)), set()
    while todo:
        aid = todo.pop()
        if aid in branch:
            return True
        if aid in seen:
            continue
        seen.add(aid)
        other = st.row(aid)
        if other is not None and other["membership"] == "filter":
            todo.extend(_named(st.rules(other), tree.ancestors(aid), tree))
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


def check_filter(filter_id: Any) -> int:
    if not st.saved_filter_exists(filter_id):
        raise not_found("saved filter", filter_id)
    return filter_id
