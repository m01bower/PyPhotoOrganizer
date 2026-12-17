"""Bringing an album's tags and cached count up to date.

What: resync() works an album out again and makes its tags (and, for a filter
album, its cached count) match; check() does the same for a filter album and a
few photos only.
Why: a filter album's members change as photos change; Write-as-tags albums
must add or remove their tags, and every filter album's cached count (the
sidebar count and the baseline Refresh compares against) must follow.
Outcome: (joined, left, photos whose tags changed). Callers run these inside
their own write transaction and queue the changed photos for the write job.

Joined and left are exact for albums that write tags (their tags record who
was in). Other filter albums keep only a count, so for them joined and left are
the change in the count.
"""
from __future__ import annotations

import time

from typing import Any

from core.albums import _members as mem
from core.albums import _store as st
from core.albums import _tags as tags
from core.contracts.context import RequestContext
from core.shared import runtime


UNSAVED_FOR_S = 30.0
_unsaved: dict[tuple[str, int], tuple[int, float]] = {}
"""Counts worked out while another writer held the database: (database, album) -> (count, when)."""


def cached_count(ctx: RequestContext, a: dict[str, Any]) -> int:
    """A filter album's count as last worked out; filled in when it has none yet. It is kept only when the
    database is free at once, so a list never waits behind a long job's writes; until it can be kept, the
    count worked out is reused for UNSAVED_FOR_S (Spec 3: sidebar counts may lag a change by moments)."""
    if a["cached_count"] is not None:
        return int(a["cached_count"])
    key = (str(runtime.db().path), a["id"])
    kept = _unsaved.get(key)
    fresh = kept is not None and time.monotonic() - kept[1] < UNSAVED_FOR_S
    n = kept[0] if fresh and kept is not None else len(mem.members(ctx, a))
    if runtime.db().try_write(lambda conn: conn.execute(
            "UPDATE Albums SET cached_count = ? WHERE id = ? AND cached_count IS NULL", (n, a["id"]))):
        _unsaved.pop(key, None)
    elif not fresh:
        _unsaved[key] = (n, time.monotonic())
    return n


def _counted(before: int, after: int) -> tuple[int, int]:
    return max(after - before, 0), max(before - after, 0)


def resync(ctx: RequestContext, a: dict[str, Any]) -> tuple[int, int, set[int]]:
    if a["membership"] != "filter":
        changed = tags.sync(ctx, a["id"], tags.desired(ctx, a))
        return 0, 0, changed
    now = mem.members(ctx, a)
    if a["write_tags"]:
        before = tags.tagged(a["id"])
        changed = tags.sync(ctx, a["id"], tags.desired(ctx, a, ids=now))
        joined, left = len(set(now) - before), len(before - set(now))
    else:
        changed = tags.remove_all(ctx, a["id"])
        joined, left = _counted(a["cached_count"] if a["cached_count"] is not None else len(now), len(now))
    st.conn().execute("UPDATE Albums SET cached_count = ? WHERE id = ?", (len(now), a["id"]))
    return joined, left, changed


def check(ctx: RequestContext, a: dict[str, Any], photos: set[int]) -> tuple[int, int, set[int]]:
    """A filter album against some photos only (their tags), plus its cached count."""
    now = mem.members(ctx, a)
    if a["write_tags"]:
        before = tags.tagged(a["id"], photos)
        inside = set(now) & photos
        changed = tags.sync(ctx, a["id"], tags.desired(ctx, a, only=photos, ids=now), only=photos)
        joined, left = len(inside - before), len(before - inside)
    else:
        changed = set()
        joined, left = _counted(a["cached_count"] if a["cached_count"] is not None else len(now), len(now))
    st.conn().execute("UPDATE Albums SET cached_count = ? WHERE id = ?", (len(now), a["id"]))
    return joined, left, changed
