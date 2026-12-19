"""The Duplicates list, the compare view calls, the rules' list counts and the settle job.

What: thin functions behind service.py that page, validate and start jobs, using _view,
_rules and _merge.
Why: keeps service.py to signatures and docstrings.
Outcome: each returns the contract's shape.
"""
from __future__ import annotations

from typing import Any

from core.contracts.context import RequestContext
from core.contracts.errors import invalid
from core.contracts.paging import check_page_size, decode_cursor, encode_cursor
from core.merge import _merge, _rules, _view
from core.shared import live, runtime


def _summaries(rules: dict[str, Any], after: int = 0):  # type: ignore[no-untyped-def]
    conn = runtime.db().connection()
    # A group holding a Live Photo's motion clip is not listed: the clip follows its still (CC-075).
    for g in conn.execute("SELECT * FROM SimilarGroups g WHERE kind = 'duplicate' AND status = 'open' AND id > ? "
                          "AND NOT EXISTS (SELECT 1 FROM SimilarGroupMembers m WHERE m.group_id = g.id "
                          f"AND m.photo_id IN ({live.PAIRED_CLIPS})) ORDER BY id", (after,)).fetchall():
        if _view.listed(conn, g, rules):
            s = _view.group_summary(conn, g["id"], rules)
            yield {k: v for k, v in s.items() if not k.startswith("_")}


def list_duplicate_groups(list_kind: str | None, cursor: str | None, page_size: int | None) -> dict[str, Any]:
    if list_kind not in (None, "nothing_to_choose", "needs_operator"):
        raise invalid("list_kind", "nothing_to_choose, needs_operator or None")
    size = check_page_size(page_size)
    pos = decode_cursor(cursor) or {}
    after = pos.get("after", 0)
    if not isinstance(after, int):
        raise invalid("cursor", "the page cursor is not valid")
    items = []
    for s in _summaries(_rules.get(), after):
        if list_kind is None or s["list_kind"] == list_kind:
            items.append(s)
            if len(items) > size:
                break
    nxt = encode_cursor({"after": items[size - 1]["group_id"]}) if len(items) > size else ""
    return {"items": items[:size], "next_cursor": nxt}


def merge_view(kind: str, target_id: int, kept: list[int] | None, choices: dict[str, str] | None) -> dict[str, Any]:
    conn = runtime.db().connection()
    t = _view.target(conn, kind, target_id)
    return _view.public(_view.view(conn, t, kept, choices, _rules.get()))


def preview_merge(kind: str, target_id: int, kept: list[int], choices: dict[str, str]) -> dict[str, Any]:
    if not isinstance(kept, list) or not kept:
        raise invalid("kept_photo_ids", "keep at least one photo")
    return merge_view(kind, target_id, kept, choices if choices is not None else {})


def save_rules(ctx: RequestContext, rules: dict[str, Any]) -> dict[str, Any]:
    _rules.save(ctx, rules)
    now = _rules.get()
    kinds = [s["list_kind"] for s in _summaries(now)]
    return {"rules": now, "nothing_to_choose": kinds.count("nothing_to_choose"),
            "needs_operator": kinds.count("needs_operator")}


def start_settle_duplicates(ctx: RequestContext, group_ids: list[int]) -> int:
    ids = _merge.check_groups(group_ids)
    runtime.jobs().register("settle_duplicates", _merge.settle_handler)
    return runtime.jobs().submit(ctx, "settle_duplicates", {"group_ids": ids})


def check_candidates(candidate_ids: Any) -> None:
    if not isinstance(candidate_ids, list) or not candidate_ids:
        raise invalid("candidate_ids", "choose at least one candidate")
