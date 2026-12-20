"""Input checks for C8: filter trees, grouping levels, sort keys, and the feature switches they need."""
from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any, get_args

from core.contracts.errors import ErrorCode, ServiceError, invalid
from core.contracts.paging import check_page_size, decode_cursor, encode_cursor
from core.contracts.shapes import Page
from core.filters.service import (DATE_FLAGS, FILTER_VERSION, Filter, FilterRule, GroupLevel, IssueKind, RuleKind,
                                  SortField, SortKey)
from core.shared import features, runtime

COLOURS = ("Red", "Yellow", "Green", "Blue", "Purple")
KINDS = frozenset(get_args(RuleKind))
ISSUES = frozenset(get_args(IssueKind))
LEVELS = frozenset(get_args(GroupLevel))
SORT_FIELDS = frozenset(get_args(SortField))
STATUSES = frozenset({"Pending", "Corrected", "Reorganized", "Approved", "NoDate", "Archived"})
FEATURE_OF_KIND = {"holidays": "holidays", "tag": "tags", "rating": "ratings_labels", "colour_label": "ratings_labels"}
FEATURE_OF_LEVEL = {"holiday": "holidays", "tag": "tags", "rating": "ratings_labels", "colour_label": "ratings_labels"}


def rule(kind: str, **kw: Any) -> FilterRule:
    return {"type": "rule", "kind": kind, **kw}  # type: ignore[return-value, typeddict-item]


def make_filter(*rules: FilterRule, include_in_review: bool = False) -> Filter:
    """Rules joined with "and"."""
    return {"version": FILTER_VERSION, "include_in_review": include_in_review,
            "root": {"type": "group", "negate": False,
                     "items": [{"join": "and", "node": r} for r in rules]}}  # type: ignore[typeddict-item]


def feature_on(feature: str) -> bool:
    return features.is_on(runtime.db(), feature)  # type: ignore[arg-type]


def require(feature: str) -> None:
    features.require_feature(runtime.db(), feature)  # type: ignore[arg-type]


def bad(node: str, why: str) -> ServiceError:
    return ServiceError(ErrorCode.INVALID_INPUT, f"filter: {why}", {"field": "filter", "node": node})


def moment(value: Any, node: str, end: bool = False) -> datetime:
    """An ISO date or date-time as a datetime. A date alone is the start of the day, or its last second for an end."""
    if not isinstance(value, str):
        raise bad(node, "a date must be ISO 8601 text")
    try:
        if len(value) == 10:
            d = date.fromisoformat(value)
            return datetime(d.year, d.month, d.day, 23, 59, 59) if end else datetime(d.year, d.month, d.day)
        return datetime.fromisoformat(value).replace(tzinfo=None, microsecond=0)
    except ValueError:
        raise bad(node, f"{value!r} is not an ISO 8601 date") from None


def _int_ranges(ranges: Any, lo: int, hi: int, node: str) -> None:
    if not isinstance(ranges, list) or not ranges:
        raise bad(node, "at least one range is needed")
    for r in ranges:
        if not isinstance(r, dict):
            raise bad(node, "a range has min and max")
        for k in ("min", "max"):
            v = r.get(k)
            if v is not None and (not isinstance(v, int) or isinstance(v, bool) or not lo <= v <= hi):
                raise bad(node, f"range ends must be {lo} to {hi}")
        if r.get("min") is not None and r.get("max") is not None and r["min"] > r["max"]:
            raise bad(node, "a range ends before it starts")


def _list_of(value: Any, node: str, what: str, allowed: frozenset | set | None = None,  # type: ignore[type-arg]
             of: type | None = None) -> None:
    if not isinstance(value, list) or not value:
        raise bad(node, f"at least one {what} is needed")
    if allowed is not None and any(v not in allowed for v in value):
        raise bad(node, f"unknown {what}")
    if of is not None and any(not isinstance(v, of) or isinstance(v, bool) for v in value):
        raise bad(node, f"each {what} must be a {of.__name__}")


def _number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _check_area(a: Any, node: str) -> None:
    if not isinstance(a, dict):
        raise bad(node, "the area is not complete")
    need = {"radius": ("latitude", "longitude", "radius_m"), "box": ("south", "west", "north", "east"),
            "place": ("place_level", "place_name")}.get(a.get("shape"))
    if need is None or any(a.get(k) is None for k in need):
        raise bad(node, "the area is not complete")
    if a["shape"] == "place":
        if a["place_level"] not in ("country", "region", "city") or not isinstance(a["place_name"], str):
            raise bad(node, "a place needs a level (country, region or city) and a name")
        return
    if any(not _number(a[k]) for k in need):
        raise bad(node, "coordinates must be numbers")
    if a["shape"] == "radius" and (not -90 <= a["latitude"] <= 90 or not -180 <= a["longitude"] <= 180
                                   or a["radius_m"] <= 0):
        raise bad(node, "a point needs a latitude, a longitude and a radius over 0")
    if a["shape"] == "box" and (a["south"] > a["north"] or not -90 <= a["south"] <= 90 or not -90 <= a["north"] <= 90):
        raise bad(node, "a box needs south below north")


def check_rule(r: dict[str, Any], node: str) -> None:
    kind = r.get("kind")
    if kind not in KINDS:
        raise bad(node, f"unknown rule kind {kind!r}")
    if "negate" in r and not isinstance(r["negate"], bool):
        raise bad(node, "negate must be true or false")
    if kind in FEATURE_OF_KIND:
        require(FEATURE_OF_KIND[kind])
    if kind == "date_window":
        _list_of(r.get("ranges"), node, "date range")
        for rg in r["ranges"]:
            if not isinstance(rg, dict):
                raise bad(node, "a date range has a start and an end")
            s = moment(rg["start"], node) if rg.get("start") is not None else None
            e = moment(rg["end"], node, end=True) if rg.get("end") is not None else None
            if s is None and e is None:
                raise bad(node, "a date range needs a start or an end")
            if s and e and s > e:
                raise bad(node, "a date range ends before it starts")
    elif kind == "duration":
        moment(r.get("start"), node)
        hours, days = r.get("hours"), r.get("days")
        if (hours is None) == (days is None) or not _number(hours if hours is not None else days) \
                or (hours if hours is not None else days) <= 0:
            raise bad(node, "give hours or days, more than 0")
    elif kind == "holidays":
        _list_of(r.get("holiday_ids"), node, "holiday", of=int)
        if r.get("years") is not None:
            _list_of(r["years"], node, "year", of=int)
    elif kind == "years":
        _list_of(r.get("years"), node, "year", of=int)
    elif kind == "gps_area":
        _check_area(r.get("area"), node)
    elif kind == "original_folder":
        words, folder = r.get("words"), r.get("folder")
        if not (isinstance(folder, str) and folder.strip()) and not (
                isinstance(words, list) and words and all(isinstance(w, str) and w.strip() for w in words)):
            raise bad(node, "give words or a folder")
    elif kind == "rating":
        _int_ranges(r.get("number_ranges"), 0, 5, node)
    elif kind == "date_score":
        _int_ranges(r.get("number_ranges"), 0, 100, node)
    elif kind == "colour_label":
        _list_of(r.get("labels"), node, "colour label", set(COLOURS) | {"none"})
    elif kind == "date_level":
        _list_of(r.get("levels"), node, "level", {1, 2, 3, 4, 5})
    elif kind == "review_status":
        _list_of(r.get("statuses"), node, "review status", STATUSES)
    elif kind == "issue":
        _list_of(r.get("issues"), node, "issue", ISSUES)
    elif kind == "in_album":
        ids = r.get("album_ids")
        if not isinstance(ids, list) or any(not isinstance(a, int) or isinstance(a, bool) for a in ids):
            raise bad(node, "album_ids must be a list of album IDs (empty for 'in no album')")
    elif kind == "album_folder":
        ids, folder = r.get("album_ids"), r.get("folder", "")
        if not isinstance(ids, list) or len(ids) != 1 or not isinstance(ids[0], int) or isinstance(ids[0], bool):
            raise bad(node, "album_ids must name exactly one album")
        if not isinstance(folder, str) or "|" in folder:
            raise bad(node, "folder must be a folder below the album's top folder")
        if "include_below" in r and not isinstance(r["include_below"], bool):
            raise bad(node, "include_below must be true or false")
    elif kind == "tag":
        _list_of(r.get("tag_paths"), node, "tag", of=str)
    elif kind == "camera":
        _list_of(r.get("cameras"), node, "camera", of=str)
    elif kind == "import_session":
        _list_of(r.get("session_ids"), node, "import session", of=str)
    elif kind == "text":
        if not isinstance(r.get("text"), str) or not r["text"].strip():
            raise bad(node, "type some words")
        if not isinstance(r.get("everywhere", False), bool):
            raise bad(node, "everywhere must be true or false")
    elif kind == "owner":
        _list_of(r.get("person_ids"), node, "person", of=int)
    elif kind == "photo_ids":
        _list_of(r.get("photo_ids"), node, "photo ID", of=int)
    elif kind == "library":
        _list_of(r.get("root_ids"), node, "library", of=int)
    elif kind == "date_flag":
        _list_of(r.get("issues"), node, "date flag", set(DATE_FLAGS))
    elif kind == "folder_reliability":
        _int_ranges(r.get("number_ranges"), 0, 100, node)
    elif kind == "folder_photos":
        _int_ranges(r.get("number_ranges"), 0, 10_000_000, node)
    elif kind in ("accepted_by", "status_keyword"):
        words = r.get("words")
        if not isinstance(words, list) or not words or any(not isinstance(w, str) or not w.strip() for w in words):
            raise bad(node, "give at least one word")


def _check_group(g: Any, node: str, depth: int) -> None:
    if depth > 50:
        raise bad(node, "groups are nested too deeply")
    if not isinstance(g, dict) or g.get("type") != "group" or not isinstance(g.get("items"), list):
        raise bad(node, "a group needs type 'group' and a list of items")
    if not isinstance(g.get("negate", False), bool):
        raise bad(node, "negate must be true or false")
    for i, item in enumerate(g["items"]):
        here = f"{node}.items[{i}]"
        if not isinstance(item, dict) or item.get("join") not in ("and", "or"):
            raise bad(here, "join must be 'and' or 'or'")
        child = item.get("node")
        if isinstance(child, dict) and child.get("type") == "group":
            _check_group(child, here + ".node", depth + 1)
        elif isinstance(child, dict) and child.get("type") == "rule":
            check_rule(child, here + ".node")
        else:
            raise bad(here, "each item holds a group or a rule")


def check_filter(f: Any) -> Filter:
    """A valid filter (None is every photo), or INVALID_INPUT naming the node; NOT_AVAILABLE for a switched-off rule."""
    if f is None:
        return make_filter()
    if not isinstance(f, dict) or f.get("version") != FILTER_VERSION:
        raise bad("filter", f"a filter needs version {FILTER_VERSION}")
    if not isinstance(f.get("include_in_review", False), bool):
        raise bad("filter", "include_in_review must be true or false")
    _check_group(f.get("root"), "root", 0)
    return f  # type: ignore[return-value]


def check_levels(group_by: Any, most: int = 3, allow_empty: bool = False) -> list[str]:
    if group_by is None:
        group_by = []
    if not isinstance(group_by, list) or (not group_by and not allow_empty):
        raise invalid("group_by", "choose at least one grouping")
    if len(group_by) > most:
        raise invalid("group_by", f"at most {most} grouping levels")
    if len(set(map(str, group_by))) != len(group_by) or any(g not in LEVELS for g in group_by):
        raise invalid("group_by", "unknown or repeated grouping level")
    if "folder" in group_by and len(group_by) > 1:
        raise invalid("group_by", "the folder tree is the only grouping when it is used")
    for g in group_by:
        if g in FEATURE_OF_LEVEL:
            require(FEATURE_OF_LEVEL[g])
    return list(group_by)


def check_sort(sort: Any) -> list[SortKey]:
    if sort is None:
        return []
    if not isinstance(sort, list) or len(sort) > 3 or any(
            not isinstance(k, dict) or k.get("field") not in SORT_FIELDS
            or not isinstance(k.get("descending", False), bool) for k in sort):
        raise invalid("sort", "up to 3 sort keys, each a known field")
    if len({k["field"] for k in sort}) != len(sort):
        raise invalid("sort", "a sort field is used twice")
    return sort


def check_text(text: Any, field: str = "text", why: str = "type something to search for") -> str:
    if not isinstance(text, str) or not text.strip():
        raise invalid(field, why)
    return text.strip()


def walk_rules(f: Filter) -> list[dict[str, Any]]:
    """Every rule in a filter tree, depth first."""
    out: list[dict[str, Any]] = []

    def walk(g: dict[str, Any]) -> None:
        for item in g.get("items", []):
            n = item["node"]
            if n.get("type") == "group":
                walk(n)
            else:
                out.append(n)
    walk(f["root"])  # type: ignore[arg-type]
    return out


HHMM = re.compile(r"([01]\d|2[0-3]):[0-5]\d")


def small_page(items: list[Any], cursor: str | None, page_size: int | None) -> Page[Any]:
    """A page of a short list worked out whole for each call (sidebar levels, the calendar, tabs, suggestions)."""
    size = check_page_size(page_size)
    start = (decode_cursor(cursor) or {}).get("i", 0)
    if not isinstance(start, int) or isinstance(start, bool) or start < 0:
        raise invalid("cursor", "the page cursor is not valid")
    nxt = encode_cursor({"i": start + size}) if start + size < len(items) else ""
    return {"items": items[start:start + size], "next_cursor": nxt, "total": len(items)}
