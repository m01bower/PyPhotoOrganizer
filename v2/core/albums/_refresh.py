"""Keeping filter albums up to date: Refresh, a changed saved filter, and changed photos.

What: the refresh_album job (one or many filter albums worked out again, their
tags and counts brought up to date, last_refresh set), its preview, and the
check of a few changed photos against every filter album.
Why: Spec 3, Keeping filter albums up to date.
Outcome: the job result {changed, failed, joined, left}; tag changes are queued
for the write job (C6).
"""
from __future__ import annotations

from typing import Any

from core.albums import _members as mem
from core.albums import _ops as ops
from core.albums import _store as st
from core.albums import _sync
from core.albums import _tags as tags
from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, not_found
from core.contracts.shapes import Failure
from core.db.connection import utc_now
from core.shared import runtime
from core.shared.jobs import JobHandle

JOB_TYPE = "refresh_album"


def filter_album(album_id: int) -> dict[str, Any]:
    a = st.album(album_id)
    if a["membership"] != "filter":
        raise st.conflict("only filter albums are refreshed")
    return a


def preview(ctx: RequestContext, album_id: int) -> dict[str, Any]:
    a = filter_album(album_id)
    now = set(mem.members(ctx, a))
    if a["write_tags"]:
        before = tags.tagged(album_id)
        return {"album_id": album_id, "join": len(now - before), "leave": len(before - now),
                "before": len(before), "after": len(now)}
    count = _sync.cached_count(ctx, a)
    return {"album_id": album_id, "join": max(len(now) - count, 0), "leave": max(count - len(now), 0),
            "before": count, "after": len(now)}


def filter_album_ids() -> list[int]:
    """Every filter album, for Refresh filter albums (CC-004 item 25)."""
    return [r[0] for r in st.q("SELECT id FROM Albums WHERE membership = 'filter' ORDER BY id")]


def submit(ctx: RequestContext, album_ids: list[int]) -> int:
    return runtime.jobs().submit(ctx, JOB_TYPE, {"album_ids": album_ids})


def handler(handle: JobHandle) -> dict[str, Any]:
    ctx = handle.ctx
    ids: list[int] = handle.params["album_ids"]
    state = handle.checkpoint or {"next": 0, "changed": 0, "joined": 0, "left": 0, "failed": []}
    for n in range(state["next"], len(ids)):
        if handle.should_stop():
            return {k: v for k, v in state.items() if k != "next"}
        aid = ids[n]
        op = ops.Op(ctx)
        with runtime.db().transaction() as conn:
            a = st.row(aid)
            if a is None or a["membership"] != "filter":
                state["failed"].append(Failure(id=aid, code=str(ErrorCode.NOT_FOUND),
                                               reason="no filter album with this ID"))
                joined = left = 0
            else:
                joined, left, op.write = _sync.resync(ctx, a)
                conn.execute("UPDATE Albums SET last_refresh = ? WHERE id = ?", (utc_now(), aid))
        ops.flush(op)
        state.update(next=n + 1, changed=state["changed"] + int(bool(joined or left)),
                     joined=state["joined"] + joined, left=state["left"] + left)
        handle.save_checkpoint(state)
        handle.progress(n + 1, len(ids))
    return {k: v for k, v in state.items() if k != "next"}


def start_for_filter(ctx: RequestContext, filter_id: Any) -> int:
    if not st.saved_filter_exists(filter_id):
        raise not_found("saved filter", filter_id)
    ids = [r[0] for r in st.q("SELECT id FROM Albums WHERE membership = 'filter' AND filter_id = ? ORDER BY id",
                              (filter_id,))]
    return submit(ctx, ids)


def check_photos(ctx: RequestContext, photo_ids: Any) -> dict[str, int]:
    ids = st.check_ids(photo_ids)
    known = st.known_photos(ids, vault_too=True)
    totals = {"photos_checked": len(known), "albums_changed": 0, "joined": 0, "left": 0}
    op = ops.Op(ctx)
    with runtime.db().transaction():
        for a in mem.filter_albums():
            joined, left, changed = _sync.check(ctx, a, known)
            op.write |= changed
            totals["albums_changed"] += int(bool(joined or left))
            totals["joined"] += joined
            totals["left"] += left
    ops.flush(op)
    return totals
