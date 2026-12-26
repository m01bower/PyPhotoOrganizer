"""The filter bar in Similar photos (CC-102, owner 26 Dec 2026: every photo window has the filter bar). The
stacks list keeps a stack when at least one of its photos matches the filter; Look-alikes keeps the photos that
match. Matching is asked of the filter engine (filters.list_photos with the filter and the candidates' IDs), a
thousand photos per call, so a rule means here exactly what it means on the grid."""
from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from core.contracts.context import RequestContext

CHUNK = 1000


def is_empty(f: Any) -> bool:
    """No filter, or one with no rules (a filter that is not well formed is not empty: the filter engine says why)."""
    if f is None:
        return True
    root = f.get("root") if isinstance(f, dict) else None
    return isinstance(root, dict) and root.get("type") == "group" and root.get("items") == [] and not root.get("negate")


def matching(ctx: RequestContext, f: Any, ids: Iterable[int]) -> set[int]:
    """The photos among ids the filter finds (photos still in review count too: Similar photos shows them)."""
    import core.filters.service as filters
    want = list(dict.fromkeys(ids))
    if is_empty(f):
        return set(want)
    out: set[int] = set()
    if not want:
        filters.preview_filter(ctx, f)        # a bad filter is said even when there is nothing to match
        return out
    for i in range(0, len(want), CHUNK):
        part = want[i:i + CHUNK]
        both = {"version": f.get("version", filters.FILTER_VERSION) if isinstance(f, dict) else None,
                "include_in_review": True, "root": {"type": "group", "negate": False, "items": [
                    {"join": "and", "node": f.get("root") if isinstance(f, dict) else f},
                    {"join": "and", "node": {"type": "rule", "kind": "photo_ids", "photo_ids": part}}]}}
        cursor: str | None = None
        while True:
            page = filters.list_photos(ctx, both, cursor=cursor, page_size=CHUNK)  # type: ignore[arg-type]
            out.update(p["photo_id"] for p in page["items"])
            cursor = page["next_cursor"]
            if not cursor:
                break
    return out
