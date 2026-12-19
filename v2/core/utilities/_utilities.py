"""The utilities list and Run now (list_utilities, get_utility, start_utility)."""
from __future__ import annotations

from typing import Any

from core.contracts.context import RequestContext
from core.contracts.errors import invalid, not_found
from core.contracts.paging import check_page_size, decode_cursor, encode_cursor
from core.contracts.shapes import Page
from core.shared import features, runtime
from core.utilities._catalogue import BY_KEY, CATALOGUE, GROUPS, UtilityDef


def page(items: list[Any], cursor: str | None, page_size: int | None) -> Page[Any]:
    size = check_page_size(page_size)
    try:
        start = int((decode_cursor(cursor) or {}).get("i", 0))
    except (TypeError, ValueError, AttributeError):
        raise invalid("cursor", "not a cursor from this list")
    if start < 0:
        raise invalid("cursor", "not a cursor from this list")
    nxt = encode_cursor({"i": start + size}) if start + size < len(items) else ""
    return {"items": items[start:start + size], "next_cursor": nxt, "total": len(items)}


def feature_on(u: UtilityDef, enabled: frozenset[str] | None = None) -> bool:
    if u.feature is None:
        return True
    return u.feature in (enabled if enabled is not None else features.enabled_features(runtime.db()))


def entry(utility: Any) -> UtilityDef:
    """The utility, or NOT_FOUND; NOT_AVAILABLE when its feature is off."""
    u = BY_KEY.get(utility) if isinstance(utility, str) else None
    if u is None:
        raise not_found("utility", utility)
    if u.feature is not None:
        features.require_feature(runtime.db(), u.feature)  # type: ignore[arg-type]
    return u


def last_job(ctx: RequestContext, u: UtilityDef) -> dict[str, Any] | None:
    """The owner's latest job of the utility's types, wherever it was started."""
    if not u.job_types:
        return None
    marks = ",".join("?" * len(u.job_types))
    row = runtime.db().query_one(f"SELECT id FROM Jobs WHERE user_id = ? AND type IN ({marks}) ORDER BY id DESC LIMIT 1",
                                 (ctx.user_id, *u.job_types))
    return dict(runtime.jobs().get_job(ctx, row[0])) if row else None


def shape(ctx: RequestContext, u: UtilityDef) -> dict[str, Any]:
    job = last_job(ctx, u)
    return {"utility": u.key, "name": u.name, "group": u.group, "description": u.description, "owner": u.owner,
            "can_run": u.start is not None, "can_schedule": u.can_schedule, "has_preview": u.has_preview,
            "feature": u.feature, "last_job_id": job["job_id"] if job else None,
            "last_run": (job["started"] or job["created"]) if job else None,
            "last_state": job["state"] if job else None,
            "found_problems": bool(job and (job["errors"] or job["state"] == "failed"
                                            or (job["result"] or {}).get("findings")))}   # CC-079: Check my library


def list_utilities(ctx: RequestContext, group: Any, cursor: str | None, page_size: int | None) -> Page[Any]:
    if group is not None and group not in GROUPS:
        raise invalid("group", f"unknown group; one of {', '.join(GROUPS)}")
    on = features.enabled_features(runtime.db())
    chosen = [u for u in CATALOGUE if (group is None or u.group == group) and feature_on(u, on)]
    chosen.sort(key=lambda u: GROUPS.index(u.group))          # stable: keeps the order within a group
    return page([shape(ctx, u) for u in chosen], cursor, page_size)


def check_options(u: UtilityDef, options: Any) -> dict[str, Any]:
    if options is None:
        return {}
    if not isinstance(options, dict):
        raise invalid("options", "must be a dictionary")
    for k in options:
        if k not in u.options:
            raise invalid("options", f"{u.name} does not take the option {k}")
    return dict(options)


def start(ctx: RequestContext, u: UtilityDef, options: Any) -> int:
    if u.start is None:
        raise invalid("utility", f"{u.name} is a view; there is nothing to run")
    return u.start(ctx, check_options(u, options))


def start_utility(ctx: RequestContext, utility: Any, options: Any) -> int:
    return start(ctx, entry(utility), options)
