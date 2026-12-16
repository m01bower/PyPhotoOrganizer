"""What a move or a delete would do, worked out before it is made.

What: preview_album_move makes the move in a transaction that is always rolled
back and compares the photos of every album it can affect; preview_delete_album
counts the albums of the branch, the photos that would lose album tags and the
plain keywords that stay because another tag still has that level.
Why: Spec 3, Moving and reusing albums (impact preview) and Deleting filters
and filter albums (a preview comes first).
Outcome: the contract's AlbumMoveImpact and AlbumDeletePreview; nothing changes.
"""
from __future__ import annotations

from typing import Any

from core.albums import _members as mem
from core.albums import _ops as ops
from core.albums import _store as st
from core.albums import _tags as tags
from core.contracts.context import RequestContext
from core.shared import runtime


class _Rollback(Exception):
    """Ends a preview's transaction without keeping anything."""


def _sets(ctx: RequestContext, ids: set[int]) -> dict[int, set[int]]:
    return {i: set(mem.members(ctx, st.album(i))) for i in sorted(ids)}


def move(ctx: RequestContext, album_id: int, parent_id: int | None) -> dict[str, Any]:
    a, _ = ops.check_move(album_id, parent_id)
    branch = {album_id, *st.descendants(album_id)}
    trees: set[int] = set()
    for aid in (album_id, parent_id):
        if aid is not None:
            top = st.top(aid)
            trees |= {top, *st.descendants(top)}
    watch = branch | {i for i in trees if st.album(i)["membership"] == "filter"} | mem.dependents(ctx, branch)
    before = _sets(ctx, watch)
    try:
        with runtime.db().transaction():
            ops.move(ops.Op(ctx, defer_filters=True), album_id, parent_id, None)
            after = _sets(ctx, watch | mem.dependents(ctx, branch))
            paths = {i: st.path(i) for i in after}
            raise _Rollback
    except _Rollback:
        pass
    effects = []
    for i in sorted(after):
        b, f = before.get(i, set()), after[i]
        if b != f:
            effects.append({"album_id": i, "path": paths[i], "join": len(f - b), "leave": len(b - f),
                            "before": len(b), "after": len(f)})
    return {"albums_moved": len(branch), "albums_changed": len(effects),
            "become_empty": sum(1 for e in effects if e["after"] == 0 and e["before"] > 0),
            "unchanged": len(after) - len(effects), "effects": effects}


def _levels(path: str) -> list[str]:
    parts = path.split("|")
    return parts[1:] if parts[0] == tags.ALBUM_ROOT and len(parts) > 1 else parts


def delete(ctx: RequestContext, album_id: int) -> dict[str, Any]:
    st.album(album_id)
    branch = [album_id, *st.descendants(album_id)]
    lost: dict[int, set[str]] = {}
    for aid in branch:
        a = st.album(aid)
        for r in st.q("SELECT photo_id, tag_path FROM PhotoTags WHERE origin = 'album' AND album_id = ? "
                      "AND removed_timestamp IS NULL", (aid,)):
            lost.setdefault(r[0], set()).add(r[1])
        if a["membership"] == "hand_picked":
            for pid in st.stored_members(aid):
                lost.setdefault(pid, set()).add(tags.base_path(a))
    kept = 0
    marks = st.marks(len(branch))
    for pid, paths in lost.items():
        others = st.q(f"SELECT tag_path FROM PhotoTags WHERE photo_id = ? AND removed_timestamp IS NULL "
                      f"AND (album_id IS NULL OR album_id NOT IN ({marks}))", (pid, *branch))
        still = {level for (p,) in others for level in _levels(p)}
        kept += len({level for p in paths for level in _levels(p)} & still)
    return {"albums": len(branch), "photos_losing_tags": len(lost), "keywords_kept": kept}
