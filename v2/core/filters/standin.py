"""C8 stand-in: the filter engine, saved filters, trees, holidays and tabs served from the shared sample library.

Follows every rule in service.py (AND before OR, partial dates against narrower
windows, review switch, locked system filters, filters in use, feature
switches) but keeps its own data in memory and writes no audit rows. Album
membership comes from core.albums.service.
"""
from __future__ import annotations

import calendar
import copy
import math
import re
from datetime import date, datetime, timedelta
from typing import Any, get_args

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, invalid, not_found
from core.contracts.paging import check_page_size, decode_cursor, encode_cursor
from core.contracts.shapes import FilterId, Page, PhotoDetail, PhotoId, PhotoSummary
from core.filters.service import (DATE_FLAGS, DEFAULT_SHORTCUTS, FILTER_VERSION, CalendarHolidaysAdded, Filter,
                                  FilterBarShortcuts, FilterDefaults, FilterDefaultsChange, FilterPreview, FilterRule,
                                  FilterUsage, FoundPhotos, GroupLevel, Holiday, HolidayCalendar, HolidayChange,
                                  HolidayDate, IssueKind, LibraryHoliday,
                                  NewHoliday, NewViewerTab, PhotoGroups, RuleKind, SavedFilter, SavedFilterInfo,
                                  LeftOutForReview, SavedFilterSaved, SearchChip, SearchSuggestion, SortField, SortKey, TreeName,
                                  TreeNode, ViewerTab, ViewerTabChange, AlbumEffect)
from core.shared import fakes

COLOURS = ("Red", "Yellow", "Green", "Blue", "Purple")
KINDS = set(get_args(RuleKind))
ISSUES = set(get_args(IssueKind))
LEVELS = set(get_args(GroupLevel))
SORT_FIELDS = set(get_args(SortField))
TREES = set(get_args(TreeName))
STATUSES = {"Pending", "Corrected", "Reorganized", "Approved", "NoDate", "Archived"}
SECTIONS = {"when", "where", "what", "marks", "date_quality", "whose"}
FEATURE_OF_KIND = {"holidays": "holidays", "tag": "tags", "rating": "ratings_labels", "colour_label": "ratings_labels"}
FEATURE_OF_LEVEL = {"holiday": "holidays", "tag": "tags", "rating": "ratings_labels", "colour_label": "ratings_labels"}
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December"]

SESSIONS = {   # original folder -> import session, for the sample library
    "D:/Cards/2019 Tuscany": "2019-06-20T18:00:00_card",
    "Phone/DCIM/100APPLE": "2022-05-10T08:00:00_phone",
    "E:/Scans/Lake house 1987": "2024-01-05T10:00:00_scans",
    "F:/Old laptop/Pictures": "2025-11-30T20:00:00_laptop",
}


LIBRARIES = {"D:/Cards": 11, "Phone/": 12}   # original folder start -> source root; the rest came from 13
FOLDER_RELIABILITY: dict[str, int] = {}     # original folder -> reliability in per cent; the sample has none


def _library(p: fakes.FakePhoto) -> int:
    return next((rid for start, rid in LIBRARIES.items() if p.folder.startswith(start)), 13)


def _in_ranges(v: int, ranges: list[dict[str, Any]]) -> bool:
    return any((rg.get("min") is None or v >= rg["min"]) and (rg.get("max") is None or v <= rg["max"]) for rg in ranges)


def _rule(kind: str, **kw: Any) -> FilterRule:
    return {"type": "rule", "kind": kind, **kw}  # type: ignore[return-value, typeddict-item]


def _filter(*rules: FilterRule, include_in_review: bool = False, join: str = "and") -> Filter:
    return {"version": FILTER_VERSION, "include_in_review": include_in_review,
            "root": {"type": "group", "negate": False,
                     "items": [{"join": join, "node": r} for r in rules]}}  # type: ignore[typeddict-item]


SAMPLE_QUERIES: dict[int, Filter] = {
    # Needs a date (CC-068): waiting in review with nothing that says when (No idea)
    1: _filter(_rule("review_status", statuses=["Pending"]), _rule("date_level", levels=[5]), include_in_review=True),
    2: _filter(_rule("gps_area", area={"shape": "place", "place_level": "city", "place_name": "Venice"})),
    3: _filter(_rule("rating", number_ranges=[{"min": 4, "max": None}])),
}


# --- Library holiday catalogue (a few entries of the holidays library) -----------------------

def _easter(y: int) -> date:
    a, b, c = y % 19, y // 100, y % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l_ = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l_) // 451
    month = (h + l_ - 7 * m + 114) // 31
    return date(y, month, (h + l_ - 7 * m + 114) % 31 + 1)


def _nth_weekday(y: int, month: int, weekday: int, n: int) -> date:
    d = date(y, month, 1)
    d += timedelta(days=(weekday - d.weekday()) % 7)
    return d + timedelta(weeks=n - 1)


def _lib(name: str, day: Any, country: str | None = None, category: str = "public", religion: str | None = None,
         before: int = 0, after: int = 0, start: str | None = None) -> dict[str, Any]:
    return {"name": name, "country": country, "category": category, "religion": religion, "day": day,
            "days_before": before, "days_after": after, "start_time": start}


# Keys as the real catalogue's, "<calendar>:<name>" (CC-017).
LIBRARY: dict[str, dict[str, Any]] = {
    "Christian:Christmas": _lib("Christmas", lambda y: date(y, 12, 25), None, "religious", "Christian", 1, 1),
    "World:New Year": _lib("New Year", lambda y: date(y, 1, 1), before=1, start="18:00"),
    "Christian:Easter": _lib("Easter", _easter, None, "religious", "Christian", 2, 1),
    "US:Thanksgiving Day": _lib("Thanksgiving Day", lambda y: _nth_weekday(y, 11, 3, 4), "US", after=3),
    "US:Independence Day": _lib("Independence Day", lambda y: date(y, 7, 4), "US"),
    "US:Christmas Day": _lib("Christmas Day", lambda y: date(y, 12, 25), "US", before=1, after=1),
    "SE:Midsummer Eve": _lib("Midsummer Eve",
                             lambda y: date(y, 6, 19) + timedelta(days=(4 - date(y, 6, 19).weekday()) % 7),
                             "SE", after=1),
    "IT:Assumption Of Mary Day": _lib("Assumption Of Mary Day", lambda y: date(y, 8, 15), "IT"),
    "IT:Republic Day": _lib("Republic Day", lambda y: date(y, 6, 2), "IT"),
    "Jewish:Hanukkah": _lib("Hanukkah", lambda y: {2019: date(2019, 12, 22), 2020: date(2020, 12, 10),
                                                   2021: date(2021, 11, 28), 2022: date(2022, 12, 18)}.get(y),
                            None, "religious", "Jewish", after=7),
}
CALENDARS = {"World": ("Everywhere", "world"), "Christian": ("Christian", "religion"),
             "Jewish": ("Jewish", "religion"), "IT": ("Italy", "country"), "SE": ("Sweden", "country"),
             "US": ("United States", "country")}
COUNTRY_NAMES = {k: v[0] for k, v in CALENDARS.items() if v[1] == "country"}
ALIASES = {"christmas": "Christian:Christmas", "new_year": "World:New Year", "easter": "Christian:Easter",
           "thanksgiving_us": "US:Thanksgiving Day", "independence_day_us": "US:Independence Day",
           "midsommar_se": "SE:Midsummer Eve", "ferragosto_it": "IT:Assumption Of Mary Day",
           "festa_della_repubblica_it": "IT:Republic Day"}
"""The first catalogue's keys, still taken."""


def _calendar_of(key: str) -> str:
    return key.split(":", 1)[0]


def _same_days(key: str) -> tuple[Any, ...] | None:
    """The holiday's day in 2020 to 2030, as the real module compares two library holidays (CC-017)."""
    days = tuple(LIBRARY[key]["day"](y) for y in range(2020, 2031))
    return days if sum(d is not None for d in days) >= 5 else None


def _calendar_days() -> dict[tuple[Any, ...], list[str]]:
    out: dict[tuple[Any, ...], list[str]] = {}
    for h in sorted(_state["holidays"].values(), key=lambda h: h["holiday_id"]):
        days = _same_days(ALIASES.get(h["library_key"], h["library_key"])) if h["source"] == "library" else None
        if days:
            out.setdefault(days, []).append(h["name"])
    return out


def _copy_of(days: tuple[Any, ...] | None, name: str, taken: dict[tuple[Any, ...], list[str]]) -> str | None:
    """Same days and a shared word in the names, as the real module decides (CC-017)."""
    def words(n: str) -> set[str]:
        return set(re.findall(r"[a-z0-9]+", n.lower().replace("'s", ""))) - {"day", "the", "of", "and", "national",
                                                                              "holiday", "s", "eve", "sunday", "monday"}
    return next((n for n in taken.get(days, []) if words(n) & words(name)), None) if days else None


# --- Module state ----------------------------------------------------------------------------

def _fresh_state() -> dict[str, Any]:
    return {"shortcuts": None, "defaults": {"default_radius_m": 100, "default_holiday_ids": [],
                                            "default_group_by": ["day"], "immediate_write_limit": 200},
            "holidays": {}, "stored_dates": set(), "next_holiday": 1, "tabs": {}, "next_tab": 1}


_state: dict[str, Any] = _fresh_state()


def _reset() -> None:
    global _state
    _state = _fresh_state()
    for key in ("Christian:Christmas", "World:New Year", "Christian:Easter"):
        _new_holiday_from_library(key)
    _add_system_filters()


def _add_system_filters() -> None:
    """The sample library's saved filters hold one system filter; add the rest of the shipped list, as the
    real module seeds it, so both list the same system filters (IDs after the sample's own)."""
    from core.filters._system import SYSTEM_FILTERS
    saved = fakes.library().saved_filters
    names = {sf["name"].lower() for sf in saved.values()}
    for name, description, f in SYSTEM_FILTERS:
        if name.lower() not in names:
            fid = fakes.next_id("filter")
            saved[fid] = {"filter_id": fid, "name": name, "is_system": True, "query": copy.deepcopy(f),
                          "description": description, "group_by": [], "sort": []}


fakes.on_reset(_reset)


# --- Small helpers ---------------------------------------------------------------------------

def _page(items: list, cursor: str | None, page_size: int | None) -> Page:  # type: ignore[type-arg]
    size = check_page_size(page_size)
    start = int((decode_cursor(cursor) or {}).get("i", 0))
    chunk = items[start:start + size]
    nxt = encode_cursor({"i": start + size}) if start + size < len(items) else ""
    return {"items": chunk, "next_cursor": nxt, "total": len(items)}


def _feature_on(feature: str) -> bool:
    from core.shared import features, runtime
    return features.is_on(runtime.db(), feature)  # type: ignore[arg-type]


def _require(feature: str) -> None:
    if not _feature_on(feature):
        raise ServiceError(ErrorCode.NOT_AVAILABLE, f"The {feature} feature is switched off", {"feature": feature})


def _bad(node: str, why: str) -> ServiceError:
    return ServiceError(ErrorCode.INVALID_INPUT, f"filter: {why}", {"field": "filter", "node": node})


def _iso(value: Any, node: str, end: bool = False) -> str:
    if not isinstance(value, str):
        raise _bad(node, "a date must be ISO 8601 text")
    try:
        if len(value) == 10:
            date.fromisoformat(value)
            return value + ("T23:59:59" if end else "T00:00:00")
        return datetime.fromisoformat(value).strftime("%Y-%m-%dT%H:%M:%S")
    except ValueError:
        raise _bad(node, f"{value!r} is not an ISO 8601 date") from None


def _ranges_ok(ranges: Any, lo: int, hi: int, node: str) -> None:
    if not isinstance(ranges, list) or not ranges:
        raise _bad(node, "at least one range is needed")
    for r in ranges:
        for k in ("min", "max"):
            v = r.get(k) if isinstance(r, dict) else 0
            if v is not None and (not isinstance(v, int) or isinstance(v, bool) or not lo <= v <= hi):
                raise _bad(node, f"range ends must be {lo} to {hi}")


def _list_of(value: Any, node: str, what: str, allowed: set | None = None) -> None:  # type: ignore[type-arg]
    if not isinstance(value, list) or not value:
        raise _bad(node, f"at least one {what} is needed")
    if allowed is not None and any(v not in allowed for v in value):
        raise _bad(node, f"unknown {what}")


def _check_rule(r: Any, node: str) -> None:
    kind = r.get("kind")
    if kind not in KINDS:
        raise _bad(node, f"unknown rule kind {kind!r}")
    if kind in FEATURE_OF_KIND:
        _require(FEATURE_OF_KIND[kind])
    if kind == "date_window":
        _list_of(r.get("ranges"), node, "date range")
        for rg in r["ranges"]:
            s = _iso(rg["start"], node) if rg.get("start") is not None else None
            e = _iso(rg["end"], node, end=True) if rg.get("end") is not None else None
            if s is None and e is None:
                raise _bad(node, "a date range needs a start or an end")
            if s and e and s > e:
                raise _bad(node, "a date range ends before it starts")
    elif kind == "duration":
        _iso(r.get("start"), node)
        if (r.get("hours") is None) == (r.get("days") is None) or (r.get("hours") or r.get("days") or 0) <= 0:
            raise _bad(node, "give hours or days, more than 0")
    elif kind == "holidays":
        _list_of(r.get("holiday_ids"), node, "holiday")
    elif kind == "years":
        _list_of(r.get("years"), node, "year")
    elif kind == "gps_area":
        a = r.get("area") or {}
        shape = a.get("shape")
        need = {"radius": ("latitude", "longitude", "radius_m"), "box": ("south", "west", "north", "east"),
                "place": ("place_level", "place_name")}.get(shape)
        if need is None or any(a.get(k) is None for k in need):
            raise _bad(node, "the area is not complete")
    elif kind == "original_folder":
        if not r.get("words") and not r.get("folder"):
            raise _bad(node, "give words or a folder")
    elif kind == "rating":
        _ranges_ok(r.get("number_ranges"), 0, 5, node)
    elif kind == "date_score":
        _ranges_ok(r.get("number_ranges"), 0, 100, node)
    elif kind == "colour_label":
        _list_of(r.get("labels"), node, "colour label", set(COLOURS) | {"none"})
    elif kind == "date_level":
        _list_of(r.get("levels"), node, "level", {1, 2, 3, 4, 5})
    elif kind == "review_status":
        _list_of(r.get("statuses"), node, "review status", STATUSES)
    elif kind == "issue":
        _list_of(r.get("issues"), node, "issue", ISSUES)
    elif kind == "in_album":
        if not isinstance(r.get("album_ids"), list):
            raise _bad(node, "album_ids must be a list (empty for 'in no album')")
    elif kind == "tag":
        _list_of(r.get("tag_paths"), node, "tag")
    elif kind == "camera":
        _list_of(r.get("cameras"), node, "camera")
    elif kind == "import_session":
        _list_of(r.get("session_ids"), node, "import session")
    elif kind == "text":
        if not isinstance(r.get("text"), str) or not r["text"].strip():
            raise _bad(node, "type some words")
    elif kind == "library":
        ids = r.get("root_ids")
        if not isinstance(ids, list) or not ids or any(not isinstance(i, int) or isinstance(i, bool) for i in ids):
            raise _bad(node, "at least one library is needed")
    elif kind == "date_flag":
        _list_of(r.get("issues"), node, "date flag", set(DATE_FLAGS))
    elif kind == "folder_reliability":
        _ranges_ok(r.get("number_ranges"), 0, 100, node)
    elif kind == "folder_photos":
        _ranges_ok(r.get("number_ranges"), 0, 10_000_000, node)
    elif kind in ("accepted_by", "status_keyword"):
        words = r.get("words")
        if not isinstance(words, list) or not words or any(not isinstance(w, str) or not w.strip() for w in words):
            raise _bad(node, "give at least one word")
    elif kind == "album_folder":
        ids, folder = r.get("album_ids"), r.get("folder", "")
        if not isinstance(ids, list) or len(ids) != 1 or not isinstance(ids[0], int) or isinstance(ids[0], bool):
            raise _bad(node, "album_ids must name exactly one album")
        if not isinstance(folder, str) or "|" in folder:
            raise _bad(node, "folder must be a folder below the album's top folder")
    elif kind in ("owner", "photo_ids"):
        key = "person_ids" if kind == "owner" else "photo_ids"
        ids = r.get(key)
        if not isinstance(ids, list) or not ids or any(not isinstance(i, int) or isinstance(i, bool) for i in ids):
            raise _bad(node, f"{key} must be a list of IDs")


def _check_group(g: Any, node: str) -> None:
    if not isinstance(g, dict) or g.get("type") != "group" or not isinstance(g.get("items"), list):
        raise _bad(node, "a group needs type 'group' and a list of items")
    for i, item in enumerate(g["items"]):
        here = f"{node}.items[{i}]"
        if not isinstance(item, dict) or item.get("join") not in ("and", "or"):
            raise _bad(here, "join must be 'and' or 'or'")
        child = item.get("node")
        if isinstance(child, dict) and child.get("type") == "group":
            _check_group(child, here + ".node")
        elif isinstance(child, dict) and child.get("type") == "rule":
            _check_rule(child, here + ".node")
        else:
            raise _bad(here, "each item holds a group or a rule")


def _check_filter(f: Any) -> Filter:
    if f is None:
        return _filter()
    if not isinstance(f, dict) or f.get("version") != FILTER_VERSION:
        raise _bad("filter", f"a filter needs version {FILTER_VERSION}")
    _check_group(f.get("root"), "root")
    return f  # type: ignore[return-value]


def _check_levels(group_by: Any, most: int = 3, allow_empty: bool = False) -> list[str]:
    if group_by is None:
        group_by = []
    if not isinstance(group_by, list) or (not group_by and not allow_empty):
        raise invalid("group_by", "choose at least one grouping")
    if len(group_by) > most:
        raise invalid("group_by", f"at most {most} grouping levels")
    if len(set(group_by)) != len(group_by) or any(g not in LEVELS for g in group_by):
        raise invalid("group_by", "unknown or repeated grouping level")
    if "folder" in group_by and len(group_by) > 1:
        raise invalid("group_by", "the folder tree is the only grouping when it is used")
    for g in group_by:
        if g in FEATURE_OF_LEVEL:
            _require(FEATURE_OF_LEVEL[g])
    return group_by


def _check_sort(sort: Any) -> list[SortKey]:
    if sort is None:
        return []
    if not isinstance(sort, list) or len(sort) > 3 or any(
            not isinstance(k, dict) or k.get("field") not in SORT_FIELDS for k in sort):
        raise invalid("sort", "up to 3 sort keys, each a known field")
    return sort


# --- Photo facts -----------------------------------------------------------------------------

def _span(p: fakes.FakePhoto) -> tuple[str, str] | None:
    if not p.taken:
        return None
    if p.precision == "year":
        return f"{p.taken[:4]}-01-01T00:00:00", f"{p.taken[:4]}-12-31T23:59:59"
    if p.precision == "month":
        y, m = int(p.taken[:4]), int(p.taken[5:7])
        return f"{p.taken[:7]}-01T00:00:00", f"{p.taken[:7]}-{calendar.monthrange(y, m)[1]:02d}T23:59:59"
    if len(p.taken) == 10:
        return p.taken + "T00:00:00", p.taken + "T23:59:59"
    return p.taken, p.taken


def _issues(p: fakes.FakePhoto) -> list[str]:
    return list(fakes.issues(p))


def _session(p: fakes.FakePhoto) -> str:
    return SESSIONS.get(p.folder, "2025-12-01T00:00:00_other")


# The review stand-in's sample has photo 20 Pending (an unset camera clock) though fakes gives it no review
# status; the shared sample library stores it Pending, so it is in review here too.
REVIEW_PENDING = {20}


REVIEW_LEVEL = {20: 4}
"""The review stand-in's level for its extra Pending photo (the level the Needs review lists count it at)."""


def _level(p: fakes.FakePhoto) -> int | None:
    """The photo's date level; while it waits in review, its review list's level (CC-068)."""
    return REVIEW_LEVEL.get(p.photo_id, p.date_level) if _review_status(p) == "Pending" else p.date_level


def _review_status(p: fakes.FakePhoto) -> str | None:
    """The review status the rules and groupings see: a photo waiting for import approval has no review yet
    (CC-068); the review stand-in's extra Pending photo is Pending."""
    if p.stage == "queued":
        return None
    return "Pending" if p.photo_id in REVIEW_PENDING else p.review_status


def _in_review(p: fakes.FakePhoto) -> bool:
    return p.review_status == "Pending" or p.stage == "queued" or p.photo_id in REVIEW_PENDING


def _waiting_photos(ctx: RequestContext) -> list[fakes.FakePhoto]:
    """Photos waiting for approval (C5, through its service): in review, so seen only with include_in_review."""
    import core.archive.service as archive
    out: list[fakes.FakePhoto] = []
    for imp in _all_pages(lambda c: archive.list_waiting_imports(ctx, cursor=c)):
        for w in _all_pages(lambda c: archive.list_waiting_photos(ctx, imp["session_id"], cursor=c)):
            s, taken = w["photo"], w["photo"]["taken"] or {}
            out.append(fakes.FakePhoto(photo_id=s["photo_id"], file_name=s["file_name"], taken=taken.get("value"),
                                       precision=taken.get("precision"), place=None, latlon=None, camera=None,
                                       folder="", media_kind=s["media_kind"], rating=s["rating"],
                                       colour_label=s["colour_label"], favourite=s["favourite"], red_x=s["red_x"],
                                       date_level=s["date_level"], review_status=s["review_status"],
                                       stage="queued", file_hash=s["file_hash"]))
    return out


def _all_pages(fetch: Any) -> list[Any]:
    items, cursor = [], None
    while True:
        page = fetch(cursor)
        items += page["items"]
        cursor = page["next_cursor"]
        if not cursor:
            return items


def _haversine(a: tuple[float, float], b: tuple[float, float]) -> float:
    la1, lo1, la2, lo2 = map(math.radians, (*a, *b))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 6_371_000 * 2 * math.asin(math.sqrt(h))


def _holiday_window(h: dict[str, Any], year: int) -> tuple[str, str] | None:
    if h["source"] == "library":
        base = LIBRARY[ALIASES.get(h["library_key"], h["library_key"])]["day"](year)
        if base is None:
            return None
    else:
        if h.get("since_year") and year < h["since_year"]:
            return None
        day = min(h["day"], calendar.monthrange(year, h["month"])[1])
        base = date(year, h["month"], day)
    start = base - timedelta(days=h["days_before"])
    end = base + timedelta(days=h["days_after"])
    return f"{start.isoformat()}T{h['start_time'] or '00:00'}:00", f"{end.isoformat()}T23:59:59"


def _holiday_label(h: dict[str, Any], year: int) -> str:
    return h["name_template"].replace("{name}", h["name"]).replace("{year}", str(year))


class _Eval:
    """Evaluates one filter over the sample library, caching album membership for the call."""

    def __init__(self, ctx: RequestContext):
        self.ctx = ctx
        self.albums: dict[tuple[int, bool], set[int]] = {}
        self.any_album: set[int] | None = None
        self._waiting: list[fakes.FakePhoto] | None = None
        self._places: dict[int, dict[int, str]] = {}
        self.tree_album: int | None = None    # the album of the filter's first album_folder rule (CC-067)

    def places(self, album_id: int) -> dict[int, str]:
        """Each photo's folder in a folder-tree album (CC-067), as the albums module gives it."""
        if album_id not in self._places:
            import core.albums.service as albums
            out: dict[int, str] = {}
            try:
                for f in albums.list_album_folders(self.ctx, album_id):
                    cursor = None
                    while True:
                        page = albums.list_album_folder_photos(self.ctx, album_id, f["folder"], False, cursor, 1000)
                        out.update(dict.fromkeys(page["items"], f["folder"]))
                        cursor = page["next_cursor"]
                        if not cursor:
                            break
            except ServiceError as e:
                if e.code not in (ErrorCode.NOT_FOUND, ErrorCode.INVALID_INPUT):
                    raise
            self._places[album_id] = out
        return self._places[album_id]

    def album_ids(self, album_id: int, below: bool) -> set[int]:
        key = (album_id, below)
        if key not in self.albums:
            import core.albums.service as albums
            ids: set[int] = set()
            try:
                cursor = None
                while True:
                    page = albums.list_album_photos(self.ctx, album_id, include_sub_albums=below, cursor=cursor,
                                                    page_size=1000)
                    ids |= {p["photo_id"] for p in page["items"]}
                    cursor = page["next_cursor"]
                    if not cursor:
                        break
            except ServiceError as e:
                if e.code is not ErrorCode.NOT_FOUND:
                    raise
            self.albums[key] = ids
        return self.albums[key]

    def in_any_album(self) -> set[int]:
        if self.any_album is None:
            self.any_album = set()
            for a in fakes.library().albums.values():
                if a.get("parent_id") is None:
                    self.any_album |= self.album_ids(a["album_id"], True)
        return self.any_album

    def rule(self, r: dict[str, Any], p: fakes.FakePhoto) -> bool:
        k = r["kind"]
        span = _span(p)
        if k == "date_window":
            if span is None:
                return False
            for rg in r["ranges"]:
                s = _iso(rg["start"], "") if rg.get("start") else "0000"
                e = _iso(rg["end"], "", end=True) if rg.get("end") else "9999"
                if s <= span[0] and span[1] <= e:
                    return True
            return False
        if k == "duration":
            if span is None:
                return False
            s = datetime.fromisoformat(_iso(r["start"], ""))
            e = s + (timedelta(hours=r["hours"]) if r.get("hours") else timedelta(days=r["days"]))
            return s.strftime("%Y-%m-%dT%H:%M:%S") <= span[0] and span[1] <= e.strftime("%Y-%m-%dT%H:%M:%S")
        if k == "holidays":
            if span is None:
                return False
            for hid in r["holiday_ids"]:
                h = _state["holidays"].get(hid)
                if h is None or not h["enabled"]:
                    continue
                for year in (r.get("years") or [int(span[0][:4])]):
                    w = _holiday_window(h, year)
                    if w and w[0] <= span[0] and span[1] <= w[1]:
                        return True
            return False
        if k == "years":
            return p.taken is not None and int(p.taken[:4]) in r["years"]
        if k == "gps_area":
            a = r["area"]
            if a["shape"] == "place":
                if not p.place:
                    return False
                idx = {"country": 0, "region": 1, "city": 2}[a["place_level"]]
                return p.place[idx].lower() == a["place_name"].lower()
            if not p.latlon or p.latlon == (0.0, 0.0):
                return False
            if a["shape"] == "box":
                return a["south"] <= p.latlon[0] <= a["north"] and a["west"] <= p.latlon[1] <= a["east"]
            return _haversine((a["latitude"], a["longitude"]), p.latlon) <= a["radius_m"]
        if k == "original_folder":
            if r.get("folder"):
                f = r["folder"].rstrip("/")
                return p.folder == f or p.folder.startswith(f + "/")
            return any(w.lower() in p.folder.lower() for w in r["words"])
        if k in ("rating", "date_score"):
            v = p.rating if k == "rating" else p.date_score
            return v is not None and any((x.get("min") is None or v >= x["min"]) and
                                         (x.get("max") is None or v <= x["max"]) for x in r["number_ranges"])
        if k == "colour_label":
            return (p.colour_label or "none") in r["labels"]
        if k == "favourite":
            return p.favourite
        if k == "red_x":
            return p.red_x
        if k == "has_place":
            return p.latlon is not None or p.place is not None
        if k == "date_level":
            return _level(p) in r["levels"]
        if k == "review_status":
            return _review_status(p) in r["statuses"]
        if k == "issue":
            return bool(set(_issues(p)) & set(r["issues"]))
        if k == "in_album":
            if not r["album_ids"]:
                return p.photo_id not in self.in_any_album()
            below = r.get("include_sub_albums", False)
            return any(p.photo_id in self.album_ids(a, below) for a in r["album_ids"])
        if k == "tag":
            below = r.get("include_below", True)
            return any(t == path or (below and t.startswith(path + "|")) for path in r["tag_paths"] for t in p.tags)
        if k == "camera":
            return p.camera is not None and p.camera.lower() in {c.lower() for c in r["cameras"]}
        if k == "import_session":
            return _session(p) in r["session_ids"]
        if k == "text":
            hay = " ".join([*p.tags, *(t.split("|")[-1] for t in p.tags), p.title or "", p.caption or ""]).lower()
            if r.get("everywhere"):
                from core.filters import _plainwords
                folders = sorted({x.folder for x in fakes.library().photos.values()})
                own = dict(zip(folders, _plainwords.below_common([f.split("/") for f in folders])))
                albums = [a["name"] for a in fakes.library().albums.values()
                          if p.photo_id in self.album_ids(a["album_id"], True)]
                hay = " ".join([hay, p.file_name, p.camera or "", *(p.place or ()), *albums, *own[p.folder]]).lower()
            return all(w in hay for w in r["text"].lower().split())
        if k == "owner":
            return p.owner_id in r["person_ids"]
        if k == "photo_ids":
            return p.photo_id in r["photo_ids"]
        if k == "library":
            return _library(p) in r["root_ids"]
        if k == "date_conflict":
            return _level(p) == 4 or "dates_disagree" in _issues(p)
        if k == "date_flag":
            return bool(set(_issues(p)) & set(r["issues"]))
        if k == "folder_reliability":
            pct = FOLDER_RELIABILITY.get(p.folder)
            return pct is not None and _in_ranges(pct, r["number_ranges"])
        if k == "folder_photos":
            n = sum(1 for q in fakes.library().photos.values() if q.folder == p.folder and q.taken)
            return n > 0 and _in_ranges(n, r["number_ranges"])
        if k == "accepted_by":
            return fakes.summary(p)["taken"] is not None and \
                fakes.summary(p)["taken"]["source"] in {w.strip().lower() for w in r["words"]}  # type: ignore[index]
        if k == "album_folder":
            rel = self.places(r["album_ids"][0]).get(p.photo_id)
            folder = "/".join(x.strip() for x in r.get("folder", "").replace("\\", "/").split("/") if x.strip()).lower()
            if rel is None:
                return False
            return rel.lower() == folder or (bool(r.get("include_below")) and (not folder or rel.lower().startswith(folder + "/")))
        if k == "status_keyword":
            words = {w.strip().lower() for w in r["words"]}
            return any(t.lower() in words or t.split("|")[-1].lower() in words for t in p.tags)
        return False

    def group(self, g: dict[str, Any], p: fakes.FakePhoto) -> bool:
        # AND binds tighter than OR: split into runs joined by "or", each run all-"and".
        runs: list[list[dict[str, Any]]] = []
        for i, item in enumerate(g["items"]):
            if i == 0 or item["join"] == "or":
                runs.append([])
            runs[-1].append(item["node"])
        result = not runs or any(all(self.node(n, p) for n in run) for run in runs)
        return result != bool(g.get("negate"))

    def node(self, n: dict[str, Any], p: fakes.FakePhoto) -> bool:
        if n["type"] == "group":
            return self.group(n, p)
        return self.rule(n, p) != bool(n.get("negate"))

    def photos(self, f: Filter) -> list[fakes.FakePhoto]:
        self.tree_album = _first_album_folder(f["root"])  # type: ignore[arg-type]
        if not f.get("include_in_review"):
            return [p for p in fakes.library().photos.values()
                    if not _in_review(p) and self.group(f["root"], p)]  # type: ignore[arg-type]
        if self._waiting is None:
            self._waiting = _waiting_photos(self.ctx)
        return [p for p in [*fakes.library().photos.values(), *self._waiting]
                if self.group(f["root"], p)]  # type: ignore[arg-type]


def _first_album_folder(node: dict[str, Any]) -> int | None:
    if node.get("type") == "group":
        for item in node.get("items", []):
            found = _first_album_folder(item["node"])
            if found is not None:
                return found
        return None
    return node["album_ids"][0] if node.get("kind") == "album_folder" else None


def _matching(ctx: RequestContext, f: Filter | None) -> list[fakes.FakePhoto]:
    return _Eval(ctx).photos(_check_filter(f))


def _sorted(photos: list[fakes.FakePhoto], sort: list[SortKey]) -> list[fakes.FakePhoto]:
    out = sorted(photos, key=lambda p: (p.taken is None, p.taken or "", p.photo_id))
    for key in reversed(sort):
        field, desc = key["field"], key.get("descending", False)
        getter = {
            "date_taken": lambda p: p.taken or "", "date_added": lambda p: p.photo_id,
            "file_name": lambda p: p.file_name.lower(), "rating": lambda p: p.rating,
            "colour_label": lambda p: COLOURS.index(p.colour_label) if p.colour_label else 9,
            "date_score": lambda p: p.date_score or 0, "file_size": lambda p: len(p.file_name),
            "original_folder": lambda p: p.folder.lower(),
        }[field]
        out.sort(key=getter, reverse=desc)
    return out


# --- Grouping --------------------------------------------------------------------------------

MISSING = {"year": "No date", "month": "No date", "day": "No date", "holiday": "No holiday",
           "country": "No location", "region": "No location", "city": "No location",
           "original_folder": "No original folder", "folder": "No original folder", "camera": "No camera", "import_session": "No import session",
           "album": "No album", "tag": "No tags", "rating": "Not rated", "colour_label": "No colour label",
           "date_level": "No level", "issue": "No issues", "review_status": "Not in review",
           "duplicate_group": "No duplicates", "camera_batch": "No camera", "time_cluster": "No date"}


def _group_values(ev: _Eval, level: str, p: fakes.FakePhoto) -> list[tuple[str, str]]:
    t, prec = p.taken, p.precision
    if level == "year":
        return [(t[:4], t[:4])] if t else []
    if level == "month":
        if not t:
            return []
        if prec == "year":
            return [(t[:4], f"{t[:4]}, month not known")]
        return [(t[:7], f"{MONTHS[int(t[5:7]) - 1]} {t[:4]}")]
    if level == "day":
        if not t:
            return []
        if prec == "year":
            return [(t[:4], f"{t[:4]}, month not known")]
        if prec == "month":
            return [(t[:7], f"{MONTHS[int(t[5:7]) - 1]} {t[:4]}, day not known")]
        return [(t[:10], f"{int(t[8:10])} {MONTHS[int(t[5:7]) - 1]} {t[:4]}")]
    if level in ("time_cluster", "camera_batch"):
        if not t or prec in ("year", "month"):
            return []
        return [(t[:10] + (f" {p.camera}" if level == "camera_batch" else ""), t[:10])] if (
            level == "time_cluster" or p.camera) else []
    if level == "holiday":
        span = _span(p)
        out = []
        if span:
            for h in _state["holidays"].values():
                w = _holiday_window(h, int(span[0][:4])) if h["enabled"] else None
                if w and w[0] <= span[0] and span[1] <= w[1]:
                    out.append((f"{h['holiday_id']}-{span[0][:4]}", _holiday_label(h, int(span[0][:4]))))
        return out
    if level in ("country", "region", "city"):
        if not p.place:
            return []
        i = {"country": 0, "region": 1, "city": 2}[level]
        return [(p.place[i], p.place[i])]
    if level == "folder" and ev.tree_album is not None:     # inside a folder-tree album (CC-067)
        rel = ev.places(ev.tree_album).get(p.photo_id)
        return [] if rel is None else [("/" + rel, rel.split("/")[-1])]
    if level in ("original_folder", "folder"):
        return [(p.folder, p.folder)]
    if level == "camera":
        return [(p.camera, p.camera)] if p.camera else []
    if level == "import_session":
        return [(_session(p), _session(p)[:10])]
    if level == "album":
        return [(str(a["album_id"]), a["name"]) for a in sorted(fakes.library().albums.values(),
                                                                key=lambda a: a["album_id"])
                if p.photo_id in ev.album_ids(a["album_id"], False)]
    if level == "tag":
        return [(tag, tag.replace("|", " > ")) for tag in sorted(p.tags)]
    if level == "rating":
        return [(str(p.rating), f"\u2605{p.rating}")] if p.rating else []
    if level == "colour_label":
        return [(p.colour_label, p.colour_label)] if p.colour_label else []
    if level == "date_level":
        return [(str(_level(p)), f"Level {_level(p)}")] if _level(p) else []
    if level == "issue":
        return [(i, i.replace("_", " ").capitalize()) for i in _issues(p)]
    if level == "review_status":
        return [(_review_status(p), _review_status(p))] if _review_status(p) else []
    return []   # duplicate_group: the sample library has none


def _values_or_missing(ev: _Eval, level: str, p: fakes.FakePhoto) -> list[tuple[str, str]]:
    return _group_values(ev, level, p) or [("none", MISSING[level])]


def _tree_of_groups(ev: _Eval, photos: list[fakes.FakePhoto], group_by: list[str], newest_first: bool):
    """Return [(keys, label, level, photo_ids)] in display order."""
    out: list[tuple[list[str], str, int, set[int]]] = []

    def walk(prefix: list[str], items: list[fakes.FakePhoto], depth: int) -> None:
        if depth == len(group_by):
            return
        groups: dict[str, tuple[str, list[fakes.FakePhoto]]] = {}
        for p in items:
            for key, label in _values_or_missing(ev, group_by[depth], p):
                groups.setdefault(key, (label, []))[1].append(p)
        keys = sorted((k for k in groups if k != "none"), reverse=newest_first)
        if "none" in groups:
            keys.append("none")
        for k in keys:
            label, members = groups[k]
            out.append((prefix + [k], label, depth + 1, {p.photo_id for p in members}))
            walk(prefix + [k], members, depth + 1)

    walk([], photos, 0)
    return out


def _in_group(ev: _Eval, p: fakes.FakePhoto, group_by: list[str], keys: list[str]) -> bool:
    return all(keys[i] in {k for k, _ in _values_or_missing(ev, group_by[i], p)} for i in range(len(keys)))


# --- Photos ----------------------------------------------------------------------------------

def list_photos(ctx: RequestContext, filter: Filter | None = None, group_by: list[GroupLevel] | None = None,
                group_keys: list[str] | None = None, sort: list[SortKey] | None = None,
                cursor: str | None = None, page_size: int | None = None) -> Page[PhotoSummary]:
    sort_keys = _check_sort(sort)
    check_page_size(page_size)
    ev = _Eval(ctx)
    photos = ev.photos(_check_filter(filter))
    if group_keys is not None:
        levels = _check_levels(group_by)
        if not group_keys or len(group_keys) > len(levels):
            raise invalid("group_keys", "give one key per grouping level, at most")
        photos = [p for p in photos if _in_group(ev, p, levels, group_keys)]
    elif group_by:
        _check_levels(group_by)
    return _page([fakes.summary(p) for p in _sorted(photos, sort_keys)], cursor, page_size)


def list_photo_groups(ctx: RequestContext, filter: Filter | None, group_by: list[GroupLevel],
                      newest_first: bool = False, cursor: str | None = None,
                      page_size: int | None = None) -> PhotoGroups:
    levels = _check_levels(group_by)
    ev = _Eval(ctx)
    photos = ev.photos(_check_filter(filter))
    by_id = {p.photo_id: p for p in photos}
    if levels == ["folder"] and ev.tree_album is not None:   # a folder-tree album's own tree (CC-067)
        import core.albums.service as albums
        from core.filters._foldertree import album_tree_groups
        places = ev.places(ev.tree_album)
        by_folder: dict[str, int] = {}
        for p in photos:
            if p.photo_id in places:
                by_folder[places[p.photo_id]] = by_folder.get(places[p.photo_id], 0) + 1
        name = albums.get_album(ctx, ev.tree_album)["name"]
        tree = album_tree_groups(by_folder, name, sum(1 for p in photos if p.photo_id not in places), MISSING["folder"])
        return {"groups": _page(tree, cursor, page_size), "photo_count": len(photos)}
    if levels == ["folder"]:                   # the folder tree (CC-064)
        from core.filters._foldertree import folder_tree_groups
        counts: dict[str, int] = {}
        for p in photos:
            if p.folder:
                counts[p.folder] = counts.get(p.folder, 0) + 1
        tree = folder_tree_groups(counts, sum(1 for p in photos if not p.folder), MISSING["folder"])
        return {"groups": _page(tree, cursor, page_size), "photo_count": len(photos)}
    rows = []
    for keys, label, level, ids in _tree_of_groups(ev, photos, levels, newest_first):
        row: dict = {"keys": keys, "label": label, "level": level, "count": len(ids)}
        if levels[level - 1] == "day" and not {"city", "region", "country"} & set(levels):  # most common city (CC-009)
            cities = sorted(c for c in (by_id[i].place[2] if by_id[i].place else None for i in ids) if c)
            row["place"] = max(sorted(set(cities)), key=cities.count) if cities else None
        rows.append(row)
    return {"groups": _page(rows, cursor, page_size), "photo_count": len(photos)}


def list_group_photo_ids(ctx: RequestContext, filter: Filter | None, group_by: list[GroupLevel],
                         groups: list[list[str]], cursor: str | None = None,
                         page_size: int | None = None) -> Page[PhotoId]:
    levels = _check_levels(group_by)
    if not groups or any(not g or len(g) > len(levels) for g in groups):
        raise invalid("groups", "choose at least one group, one key per level at most")
    ev = _Eval(ctx)
    photos = [p for p in ev.photos(_check_filter(filter)) if any(_in_group(ev, p, levels, g) for g in groups)]
    return _page([p.photo_id for p in _sorted(photos, [])], cursor, page_size)


def get_photo(ctx: RequestContext, photo_id: PhotoId) -> PhotoDetail:
    p = fakes.get_photo(photo_id)
    import core.albums.service as albums
    album_ids = [a["album_id"] for a in albums.list_photo_albums(ctx, photo_id)]
    s = fakes.summary(p)
    dates = []
    if p.taken:
        dates.append({"value": p.taken, "precision": p.precision or "day",
                      "family": "camera" if p.camera else "folder",
                      "label": "Camera date" if p.camera else "Folder name", "role": "candidate",
                      "points": float(p.date_score or 0), "is_conflict": False, "note": None})
    place = None
    if p.place or p.latlon:
        place = {"latitude": p.latlon[0] if p.latlon else None, "longitude": p.latlon[1] if p.latlon else None,
                 "precision": "exact" if p.latlon else "area", "method": "camera" if p.latlon else "place_name",
                 "country": p.place[0] if p.place else None, "region": p.place[1] if p.place else None,
                 "city": p.place[2] if p.place else None}
    return {"summary": s, "dates_found": dates, "date_score": p.date_score, "tags": sorted(p.tags),  # type: ignore[typeddict-item]
            "albums": album_ids, "place": place, "original_folder": p.folder, "also_found_in": [],
            "session_id": _session(p), "camera": p.camera, "lens": None, "width": 4000, "height": 3000,
            "title": p.title, "caption": p.caption, "edits": [e.get("kind", "edit") for e in p.edits], "copies": [],
            "issues": _issues(p)}


def list_edited_photos(ctx: RequestContext, photo_ids: list[PhotoId]) -> list[PhotoId]:
    if not isinstance(photo_ids, list) or any(not isinstance(i, int) or isinstance(i, bool) for i in photo_ids):
        raise ServiceError(ErrorCode.INVALID_INPUT, "a list of photo IDs is needed", {"field": "photo_ids"})
    if len(photo_ids) > 500:
        raise ServiceError(ErrorCode.INVALID_INPUT, "at most 500 photos at a time", {"field": "photo_ids"})
    lib = fakes.library()
    known = {**lib.photos, **lib.vault}
    return [i for i in dict.fromkeys(photo_ids) if i in known and known[i].edits]


def find_next_issue(ctx: RequestContext, after_photo_id: PhotoId | None = None) -> PhotoSummary | None:
    after = after_photo_id if isinstance(after_photo_id, int) else 0
    photos = sorted([*fakes.library().photos.values(), *_waiting_photos(ctx)], key=lambda p: p.photo_id)
    nxt = next((p for p in photos if p.photo_id > after and fakes.issues(p)), None)
    return None if nxt is None else fakes.summary(nxt)


def _describe_rule(r: dict[str, Any]) -> str:
    k, neg = r["kind"], bool(r.get("negate"))
    no = "not " if neg else ""
    if k == "date_window":
        parts = []
        for rg in r["ranges"]:
            if rg.get("start") and rg.get("end"):
                parts.append(f"{rg['start']} to {rg['end']}")
            else:
                parts.append(f"from {rg['start']}" if rg.get("start") else f"until {rg['end']}")
        return f"{'Not taken' if neg else 'Taken'} {' or '.join(parts)}"
    if k == "years":
        return f"{'Not taken' if neg else 'Taken'} in {' or '.join(map(str, r['years']))}"
    if k == "rating":
        rg = r["number_ranges"][0]
        text = f"{rg['min']} stars or more" if rg.get("max") is None else f"{rg.get('min') or 0} to {rg['max']} stars"
        return no + text
    if k == "tag":
        return f"{no}tagged {' or '.join(t.split('|')[-1] for t in r['tag_paths'])}"
    if k == "favourite":
        return "Not favourite" if neg else "Favourite"
    if k == "red_x":
        return "No red X" if neg else "Red X"
    if k == "has_place":
        return "No place yet" if neg else "Has a place"
    if k == "gps_area" and r["area"]["shape"] == "place":
        return f"{no}in {r['area']['place_name']}"
    if k in ("issue", "date_flag"):
        what = "issue" if k == "issue" else "date flag"
        return f"{no}with {what} {' or '.join(i.replace('_', ' ') for i in r['issues'])}"
    if k == "date_conflict":
        return "Dates agree" if neg else "Dates disagree"
    if k == "album_folder":
        return f"{no}in the folder {r.get('folder') or 'at the top'} of album {r['album_ids'][0]}"
    if k == "in_album":
        return f"{no}in no album" if not r["album_ids"] else f"{no}in album {', '.join(map(str, r['album_ids']))}"
    if k == "owner":
        people = fakes.library().people
        names = [people[i]["name"] if i in people else f"person {i}" for i in r["person_ids"]]
        return f"{'Not' if neg else ''} {' or '.join(names)}'s photos".strip()
    if k == "photo_ids":
        return f"{no}one of {len(r['photo_ids'])} chosen photos"
    return f"{no}{k.replace('_', ' ')}"


def _describe_group(g: dict[str, Any], top: bool) -> str:
    parts = []
    for i, item in enumerate(g["items"]):
        n = item["node"]
        text = _describe_group(n, False) if n["type"] == "group" else _describe_rule(n)
        parts.append(text if i == 0 else f"{item['join']} {text[0].lower() + text[1:]}")
    joined = ", ".join(parts) if len(parts) > 2 else " ".join(parts) if len(parts) == 2 else "".join(parts)
    if not parts:
        joined = "All photos"
    if not top:
        joined = f"({joined})"
    return f"not {joined}" if g.get("negate") else joined


def preview_filter(ctx: RequestContext, filter: Filter) -> FilterPreview:
    f = _check_filter(filter)
    return {"count": len(_matching(ctx, f)), "description": _describe_group(f["root"], True)}  # type: ignore[arg-type]


def get_review_counts(ctx: RequestContext, filter: Filter | None = None) -> LeftOutForReview:
    f = _check_filter(filter)
    if f.get("include_in_review"):
        return {"in_review": 0, "waiting": 0}
    left = [p for p in _matching(ctx, {**f, "include_in_review": True}) if _in_review(p)]
    waiting = sum(p.stage == "queued" for p in left)
    return {"in_review": len(left) - waiting, "waiting": waiting}


# --- Plain-words search ----------------------------------------------------------------------

def _vocabulary() -> list[tuple[str, str, SearchChip]]:
    """(lowercase phrase, kind, chip) for everything search can understand, places first."""
    lib = fakes.library()
    vocab: list[tuple[str, str, SearchChip]] = []
    seen: set[tuple[str, str]] = set()

    def add(phrase: str, kind: str, label: str, rule: FilterRule) -> None:
        if (phrase.lower(), kind) not in seen:
            seen.add((phrase.lower(), kind))
            vocab.append((phrase.lower(), kind, {"label": label, "rule": rule}))
    for p in lib.photos.values():
        if p.place:
            for level, name in zip(("country", "region", "city"), p.place):
                add(name, "place", f"Place: {name}", _rule("gps_area", area={"shape": "place", "place_level": level,
                                                                              "place_name": name}))
    for a in lib.albums.values():
        add(a["name"], "album", f"Album: {a['name']}", _rule("in_album", album_ids=[a["album_id"]],
                                                              include_sub_albums=True))
    for p in lib.photos.values():
        if p.camera:
            add(p.camera, "camera", f"Camera: {p.camera}", _rule("camera", cameras=[p.camera]))
        last = p.folder.rstrip("/").split("/")[-1]
        add(last, "original_folder", f"Original folder: {last}", _rule("original_folder", words=[last]))
    from core.filters import _tagwords                 # each tag path its own word (CC-064)
    paths = [t for p in lib.photos.values() for t in p.tags] if _feature_on("tags") else []
    for phrase, _path, chip in _tagwords.entries(paths, _rule):
        vocab.append((phrase, "tag", chip))  # type: ignore[arg-type]
    return vocab


def _read_words(text: str) -> list[SearchChip]:
    from core.filters import _plainwords, _tagwords
    vocab = _vocabulary()
    tags = _tagwords.merged([(ph, c["rule"]["tag_paths"][0], c) for ph, kind, c in vocab if kind == "tag"], _rule)  # type: ignore[typeddict-item]
    return _plainwords.read(text, [(ph, kind, tags[ph] if kind == "tag" else c) for ph, kind, c in vocab],
                            _rule)  # type: ignore[return-value]


def find_photos(ctx: RequestContext, text: str, cursor: str | None = None,
                page_size: int | None = None) -> FoundPhotos:
    if not isinstance(text, str) or not text.strip():
        raise invalid("text", "type something to search for")
    chips = _read_words(text.strip())
    f = _filter(*[c["rule"] for c in chips])
    return {"chips": chips, "filter": f, "photos": list_photos(ctx, f, cursor=cursor, page_size=page_size)}


def find_search_suggestions(ctx: RequestContext, text: str, cursor: str | None = None,
                            page_size: int | None = None) -> Page[SearchSuggestion]:
    if not isinstance(text, str) or not text.strip():
        raise invalid("text", "type something to search for")
    t = text.strip().lower()
    ev = _Eval(ctx)
    rows: list[SearchSuggestion] = []
    listed: set[tuple[str, str]] = set()
    for phrase, kind, chip in _vocabulary():
        if t in phrase and (kind, chip["label"]) not in listed:
            listed.add((kind, chip["label"]))
            n = len(ev.photos(_filter(chip["rule"])))
            rows.append({"kind": kind, "label": chip["label"], "count": n, "rule": chip["rule"],  # type: ignore[typeddict-item]
                         "filter_id": None})
    if re.fullmatch(r"\d{1,4}", t):
        for y in sorted({int(p.taken[:4]) for p in fakes.library().photos.values() if p.taken}):
            if str(y).startswith(t):
                r = _rule("years", years=[y])
                rows.append({"kind": "year", "label": f"Taken in {y}", "count": len(ev.photos(_filter(r))),
                             "rule": r, "filter_id": None})
    for sf in sorted(fakes.library().saved_filters.values(), key=lambda s: s["filter_id"]):
        if sf["is_system"] and t in sf["name"].lower():     # CC-020: only system filters
            rows.append({"kind": "saved_filter", "label": sf["name"], "count": len(ev.photos(_query(sf))),
                         "rule": None, "filter_id": sf["filter_id"]})
    chips = _read_words(text.strip())
    if len(chips) == 1:         # what Enter opens comes first (CC-090)
        from core.filters._search import KIND_OF_RULE
        rule = chips[0]["rule"]
        first = next((r for r in rows if r["rule"] == rule), None)
        if first is None and rule["kind"] == "tag":
            return _page(rows, cursor, page_size)   # each place in the tag tree is its own line (CC-064)
        first = first or {
            "kind": KIND_OF_RULE[rule["kind"]], "label": chips[0]["label"],  # type: ignore[typeddict-item]
            "count": len(ev.photos(_filter(rule))), "rule": rule, "filter_id": None}
        rows = [first, *[r for r in rows if r is not first]]
    return _page(rows, cursor, page_size)


# --- Sidebar trees ---------------------------------------------------------------------------

def _node(ref: str, label: str, count: int, has_children: bool) -> TreeNode:
    return {"node_ref": ref, "label": label, "count": count, "has_children": has_children}


def list_tree_nodes(ctx: RequestContext, tree: TreeName, parent_ref: str | None = None,
                    cursor: str | None = None, page_size: int | None = None) -> Page[TreeNode]:
    if tree not in TREES:
        raise invalid("tree", f"unknown tree {tree!r}")
    ev = _Eval(ctx)
    visible = ev.photos(_filter())

    def count(ref: str) -> int:
        return len(ev.photos(get_node_filter(ctx, ref)))
    rows: list[TreeNode] = []
    prefix = {"library": "library:", "needs_review": "filter:", "archive_folders": "date:", "places": "place:",
              "original_folders": "folder:", "ratings_colours": "", "import_sessions": "session:"}[tree]
    if parent_ref is not None and prefix and not parent_ref.startswith(prefix):
        raise invalid("parent_ref", f"{parent_ref} is not a node of the {tree} tree")
    if tree == "library":
        if parent_ref is None:
            rows = [_node("library:all", "All photos", count("library:all"), False),
                    _node("library:recent", "Recent imports", len(SESSIONS), True),
                    _node("library:undated", "Undated", count("library:undated"), False)]
        elif parent_ref == "library:recent":
            return list_tree_nodes(ctx, "import_sessions", None, cursor, page_size)
        else:
            raise not_found("node", parent_ref)
    elif tree == "import_sessions":
        if parent_ref is not None:
            raise not_found("node", parent_ref)
        for folder, sid in sorted(SESSIONS.items(), key=lambda kv: kv[1], reverse=True):
            rows.append(_node(f"session:{sid}", f"{sid[:10]} {folder.split('/')[-1]}", count(f"session:{sid}"), False))
    elif tree == "needs_review":
        if parent_ref is not None:
            raise not_found("node", parent_ref)
        for sf in sorted(fakes.library().saved_filters.values(), key=lambda s: s["filter_id"]):
            if sf["is_system"]:
                rows.append(_node(f"filter:{sf['filter_id']}", sf["name"], count(f"filter:{sf['filter_id']}"), False))
    elif tree == "archive_folders":
        value = parent_ref[5:] if parent_ref else ""
        if len(value) >= 10:
            raise not_found("node", parent_ref)
        width = {0: 4, 4: 7, 7: 10}[len(value)]
        precise = {4: ("year", "month", "day", "time"), 7: ("month", "day", "time"), 10: ("day", "time")}[width]
        keys = sorted({p.taken[:width] for p in visible
                       if p.taken and p.taken.startswith(value) and p.precision in precise})
        if parent_ref and not keys:
            raise not_found("node", parent_ref)
        for k in keys:
            label = k if width == 4 else MONTHS[int(k[5:7]) - 1] if width == 7 else str(int(k[8:10]))
            rows.append(_node(f"date:{k}", label, count(f"date:{k}"), width < 10))
    elif tree == "places":
        parts = parent_ref[6:].split("|") if parent_ref else []
        if len(parts) >= 3:
            raise not_found("node", parent_ref)
        keys = sorted({p.place[len(parts)] for p in visible if p.place and list(p.place[:len(parts)]) == parts})
        if parent_ref and not keys:
            raise not_found("node", parent_ref)
        for k in keys:
            ref = "place:" + "|".join(parts + [k])
            rows.append(_node(ref, k, count(ref), len(parts) < 2))
    elif tree == "original_folders":
        base = parent_ref[7:].split("/") if parent_ref else []
        folders = {p.folder for p in fakes.library().photos.values()}
        keys = sorted({f.split("/")[len(base)] for f in folders
                       if f.split("/")[:len(base)] == base and len(f.split("/")) > len(base)})
        if parent_ref and not keys and parent_ref[7:] not in folders:
            raise not_found("node", parent_ref)
        for k in keys:
            path = "/".join(base + [k])
            ref = f"folder:{path}"
            rows.append(_node(ref, k, count(ref), any(f.startswith(path + "/") for f in folders)))
    elif tree == "ratings_colours":
        if parent_ref is not None:
            raise not_found("node", parent_ref)
        if _feature_on("ratings_labels"):
            rows += [_node(f"rating:{n}", f"\u2605{n}", count(f"rating:{n}"), False) for n in range(5, 0, -1)]
            names = fakes.library().colour_label_names
            rows += [_node(f"colour:{c}", names.get(c, c), count(f"colour:{c}"), False) for c in COLOURS]
        rows += [_node("flag:favourite", "Favourite", count("flag:favourite"), False),
                 _node("flag:red_x", "Red X", count("flag:red_x"), False)]
    return _page(rows, cursor, page_size)


def get_node_filter(ctx: RequestContext, node_ref: str) -> Filter:
    if not isinstance(node_ref, str) or ":" not in node_ref:
        raise invalid("node_ref", "not a sidebar node")
    kind, _, value = node_ref.partition(":")
    if kind == "library" and value in ("all", "recent", "undated", "no_place"):
        if value == "undated":
            return _filter(_rule("issue", issues=["no_date"]), include_in_review=True)
        if value == "no_place":     # CC-096
            return _filter({**_rule("has_place"), "negate": True}, include_in_review=True)
        if value == "recent":
            return _filter(_rule("import_session", session_ids=sorted(SESSIONS.values())[-2:]), include_in_review=True)  # CC-015
        return _filter(include_in_review=True)   # All photos: those still in Needs review too (CC-010)
    if kind == "filter":
        return get_saved_filter(ctx, int(value) if value.isdigit() else -1)["filter"]
    if kind == "date" and re.fullmatch(r"\d{4}(-\d\d){0,2}", value):
        if len(value) == 4:
            return _filter(_rule("years", years=[int(value)]))
        y, m = int(value[:4]), int(value[5:7])
        end = value if len(value) == 10 else f"{value}-{calendar.monthrange(y, m)[1]:02d}"
        start = value if len(value) == 10 else f"{value}-01"
        return _filter(_rule("date_window", ranges=[{"start": start, "end": end}]))
    if kind == "place" and value:
        parts = value.split("|")
        level = ("country", "region", "city")[min(len(parts), 3) - 1]
        return _filter(_rule("gps_area", area={"shape": "place", "place_level": level, "place_name": parts[-1]}))
    if kind == "folder" and value:
        return _filter(_rule("original_folder", folder=value))
    if kind == "rating" and value in "12345" and len(value) == 1:
        return _filter(_rule("rating", number_ranges=[{"min": int(value), "max": int(value)}]))
    if kind == "colour" and value in COLOURS:
        return _filter(_rule("colour_label", labels=[value]))
    if kind == "flag" and value in ("favourite", "red_x"):
        return _filter(_rule(value))
    if kind == "session" and value:
        if value not in SESSIONS.values():
            raise not_found("import session", value)
        return _filter(_rule("import_session", session_ids=[value]), include_in_review=True)   # CC-015
    raise invalid("node_ref", f"{node_ref} is not a sidebar node")


# --- Saved filters ---------------------------------------------------------------------------

def _query(sf: dict[str, Any]) -> Filter:
    q = sf.get("query") or {}
    if "root" not in q:
        q = SAMPLE_QUERIES.get(sf["filter_id"], _filter())
        sf["query"] = copy.deepcopy(q)
    return sf["query"]


def _saved(filter_id: FilterId) -> dict[str, Any]:
    sf = fakes.library().saved_filters.get(filter_id)
    if sf is None:
        raise not_found("saved filter", filter_id)
    return sf


def _album_path(album_id: int) -> list[str]:
    albums, path, seen = fakes.library().albums, [], set()
    a = albums.get(album_id)
    while a is not None and a["album_id"] not in seen:
        seen.add(a["album_id"])
        path.insert(0, a["name"])
        a = albums.get(a.get("parent_id"))  # type: ignore[arg-type]
    return path


def _usage(filter_id: FilterId) -> list[FilterUsage]:
    out: list[FilterUsage] = []
    for a in sorted(fakes.library().albums.values(), key=lambda a: a["album_id"]):
        if a.get("suggest_filter_id") == filter_id:
            out.append({"album_id": a["album_id"], "path": _album_path(a["album_id"]), "role": "suggestion"})
    return out


def _info(sf: dict[str, Any]) -> SavedFilterInfo:
    return {"filter_id": sf["filter_id"], "name": sf["name"], "description": sf.get("description"),
            "is_system": bool(sf["is_system"]), "used_in_count": len(_usage(sf["filter_id"]))}


def _full(sf: dict[str, Any]) -> SavedFilter:
    return {**_info(sf), "filter": copy.deepcopy(_query(sf)), "group_by": list(sf.get("group_by", [])),  # type: ignore[typeddict-item]
            "sort": list(sf.get("sort", []))}


def _check_name(name: Any, other_than: int | None = None) -> str:
    if not isinstance(name, str) or not name.strip():
        raise invalid("name", "a saved filter needs a name")
    if len(name.strip()) > 100:
        raise invalid("name", "at most 100 characters")
    for sf in fakes.library().saved_filters.values():
        if sf["name"].lower() == name.strip().lower() and sf["filter_id"] != other_than:
            raise ServiceError(ErrorCode.CONFLICT, f"a saved filter is already named {name.strip()}",
                               {"filter_id": sf["filter_id"]})
    return name.strip()


def _holiday_ids_used(f: Filter) -> set[int]:
    out: set[int] = set()

    def walk(g: dict[str, Any]) -> None:
        for item in g["items"]:
            n = item["node"]
            if n["type"] == "group":
                walk(n)
            elif n["kind"] == "holidays":
                out.update(n["holiday_ids"])
    walk(f["root"])  # type: ignore[arg-type]
    return out


def list_saved_filters(ctx: RequestContext, cursor: str | None = None,
                       page_size: int | None = None) -> Page[SavedFilterInfo]:
    rows = sorted(fakes.library().saved_filters.values(), key=lambda s: (not s["is_system"], s["name"].lower()))
    return _page([_info(s) for s in rows], cursor, page_size)


def get_saved_filter(ctx: RequestContext, filter_id: FilterId) -> SavedFilter:
    return _full(_saved(filter_id))


def create_saved_filter(ctx: RequestContext, name: str, filter: Filter, description: str | None = None,
                        group_by: list[GroupLevel] | None = None,
                        sort: list[SortKey] | None = None) -> SavedFilter:
    f = _check_filter(filter)
    levels = _check_levels(group_by, most=2, allow_empty=True)
    keys = _check_sort(sort)
    with fakes.lock():
        clean = _check_name(name)
        fid = fakes.next_id("filter")
        fakes.library().saved_filters[fid] = {"filter_id": fid, "name": clean, "is_system": False,
                                              "query": copy.deepcopy(f), "description": description,
                                              "group_by": levels, "sort": keys}
        return _full(fakes.library().saved_filters[fid])


def create_saved_filter_copy(ctx: RequestContext, filter_id: FilterId, name: str) -> SavedFilter:
    src = _full(_saved(filter_id))
    return create_saved_filter(ctx, name, src["filter"], src["description"], src["group_by"], src["sort"])


def preview_update_saved_filter(ctx: RequestContext, filter_id: FilterId,
                                filter: Filter) -> Page[AlbumEffect]:
    """No album follows a saved filter any more (CC-018): always an empty page after the checks."""
    sf = _saved(filter_id)
    if sf["is_system"]:
        raise ServiceError(ErrorCode.CONFLICT, "system filters cannot be edited, only copied")
    _check_filter(filter)
    return _page([], None, None)


def update_saved_filter(ctx: RequestContext, filter_id: FilterId, name: str | None = None,
                        filter: Filter | None = None, description: str | None = None,
                        group_by: list[GroupLevel] | None = None,
                        sort: list[SortKey] | None = None) -> SavedFilterSaved:
    sf = _saved(filter_id)
    if sf["is_system"]:
        raise ServiceError(ErrorCode.CONFLICT, "system filters cannot be edited or renamed, only copied")
    f = _check_filter(filter) if filter is not None else None
    levels = _check_levels(group_by, most=2, allow_empty=True) if group_by is not None else None
    keys = _check_sort(sort) if sort is not None else None
    with fakes.lock():
        clean = _check_name(name, other_than=filter_id) if name is not None else None
        tree_changed = f is not None and f != _query(sf)
        if clean is not None:
            sf["name"] = clean
        if description is not None:
            sf["description"] = description
        if levels is not None:
            sf["group_by"] = levels
        if keys is not None:
            sf["sort"] = keys
        if tree_changed:
            sf["query"] = copy.deepcopy(f)
    return {"saved_filter": _full(sf), "job_id": None}


def delete_saved_filter(ctx: RequestContext, filter_id: FilterId) -> None:
    sf = _saved(filter_id)
    if sf["is_system"]:
        raise ServiceError(ErrorCode.CONFLICT, "system filters cannot be deleted")
    users = _usage(filter_id)
    if users:
        raise ServiceError(ErrorCode.CONFLICT, "albums suggest photos with this filter; change them first",
                           {"albums": sorted({u["album_id"] for u in users})})
    with fakes.lock():
        del fakes.library().saved_filters[filter_id]
        if _state["shortcuts"]:
            _state["shortcuts"] = [s for s in _state["shortcuts"] if s != f"filter:{filter_id}"]


def list_filter_usage(ctx: RequestContext, filter_id: FilterId, cursor: str | None = None,
                      page_size: int | None = None) -> Page[FilterUsage]:
    _saved(filter_id)
    return _page(_usage(filter_id), cursor, page_size)


# --- Filter bar settings ---------------------------------------------------------------------

def get_filter_bar_shortcuts(ctx: RequestContext) -> FilterBarShortcuts:
    current = _state["shortcuts"]
    return {"shortcuts": list(current if current is not None else DEFAULT_SHORTCUTS),
            "is_default": current is None or current == DEFAULT_SHORTCUTS}


def set_filter_bar_shortcuts(ctx: RequestContext, shortcuts: list[str] | None) -> FilterBarShortcuts:
    if shortcuts is None:
        _state["shortcuts"] = None
        return get_filter_bar_shortcuts(ctx)
    if not isinstance(shortcuts, list) or len(set(shortcuts)) != len(shortcuts):
        raise invalid("shortcuts", "a list with each shortcut once")
    for s in shortcuts:
        kind, _, value = str(s).partition(":")
        if kind == "section" and value in SECTIONS or kind == "rule" and value in KINDS:
            continue
        if kind == "filter" and value.isdigit():
            _saved(int(value))
            continue
        raise invalid("shortcuts", f"{s} is not a section, rule or saved filter")
    _state["shortcuts"] = list(shortcuts)
    return get_filter_bar_shortcuts(ctx)


def get_filter_defaults(ctx: RequestContext) -> FilterDefaults:
    return copy.deepcopy(_state["defaults"])


def set_filter_defaults(ctx: RequestContext, changes: FilterDefaultsChange) -> FilterDefaults:
    allowed = {"default_radius_m", "default_holiday_ids", "default_group_by", "immediate_write_limit"}
    if not isinstance(changes, dict) or set(changes) - allowed:
        raise invalid("changes", "unknown filter default")
    if "default_radius_m" in changes and not (isinstance(changes["default_radius_m"], int)
                                              and 1 <= changes["default_radius_m"] <= 100_000):
        raise invalid("default_radius_m", "1 m to 100 km")
    if "immediate_write_limit" in changes and not (isinstance(changes["immediate_write_limit"], int)
                                                   and 0 <= changes["immediate_write_limit"] <= 10_000):
        raise invalid("immediate_write_limit", "0 to 10,000 photos")
    if "default_group_by" in changes:
        _check_levels(changes["default_group_by"], most=2, allow_empty=True)
    for hid in changes.get("default_holiday_ids", []):
        if hid not in _state["holidays"]:
            raise not_found("holiday", hid)
    _state["defaults"].update(copy.deepcopy(changes))
    return get_filter_defaults(ctx)


# --- Holiday calendar ------------------------------------------------------------------------

def _archive_years() -> set[int]:
    return {int(p.taken[:4]) for p in fakes.library().photos.values() if p.taken}


def _holiday_shape(h: dict[str, Any]) -> Holiday:
    return copy.deepcopy(h)  # type: ignore[return-value]


def _store_dates(h: dict[str, Any]) -> int:
    added = 0
    for y in _archive_years():
        if (h["holiday_id"], y) not in _state["stored_dates"] and _holiday_window(h, y):
            _state["stored_dates"].add((h["holiday_id"], y))
            added += 1
    return added


def _new_holiday_from_library(key: str) -> dict[str, Any]:
    entry = LIBRARY[key]
    hid = _state["next_holiday"]
    _state["next_holiday"] += 1
    h = {"holiday_id": hid, "name": entry["name"], "source": "library", "library_key": key,
         "country": entry["country"], "category": entry["category"], "religion": entry["religion"],
         "month": None, "day": None, "since_year": None, "days_before": entry["days_before"],
         "days_after": entry["days_after"], "start_time": entry["start_time"], "name_template": "{name} {year}",
         "default_keywords": [], "enabled": True}
    _state["holidays"][hid] = h
    _store_dates(h)
    return h


def _holiday(holiday_id: int) -> dict[str, Any]:
    h = _state["holidays"].get(holiday_id)
    if h is None:
        raise not_found("holiday", holiday_id)
    return h


def _check_window(values: dict[str, Any]) -> None:
    for k in ("days_before", "days_after"):
        if k in values and (not isinstance(values[k], int) or not 0 <= values[k] <= 60):
            raise invalid(k, "0 to 60 days")
    if values.get("start_time") is not None and not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", values["start_time"]):
        raise invalid("start_time", "use HH:MM")
    if "name_template" in values and ("{name}" not in values["name_template"]
                                      and "{year}" not in values["name_template"]):
        raise invalid("name_template", "use {name} or {year}")
    if "month" in values or "day" in values:
        m, d = values.get("month"), values.get("day")
        try:
            date(2000, m, d)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            raise invalid("day", "no such day") from None


def find_library_holidays(ctx: RequestContext, text: str, cursor: str | None = None,
                          page_size: int | None = None) -> Page[LibraryHoliday]:
    _require("holidays")
    if not isinstance(text, str) or not text.strip():
        raise invalid("text", "type a name, country or religion")
    words = text.strip().lower().split()
    in_cal = {h["library_key"] for h in _state["holidays"].values()}
    rows = []
    for key, e in sorted(LIBRARY.items(), key=lambda kv: kv[1]["name"]):
        hay = " ".join(filter(None, [e["name"], e["country"], COUNTRY_NAMES.get(e["country"] or ""),
                                     e["religion"], "hebrew" if e["religion"] == "Jewish" else None])).lower()
        if all(w in hay for w in words):
            rows.append({"library_key": key, "name": e["name"], "country": e["country"], "category": e["category"],
                         "religion": e["religion"], "in_calendar": key in in_cal})
    return _page(rows, cursor, page_size)


def list_holidays(ctx: RequestContext, cursor: str | None = None,
                  page_size: int | None = None) -> Page[Holiday]:
    _require("holidays")
    rows = sorted(_state["holidays"].values(), key=lambda h: (h["name"].lower(), h["holiday_id"]))
    return _page([_holiday_shape(h) for h in rows], cursor, page_size)


def add_holiday_from_library(ctx: RequestContext, library_key: str) -> Holiday:
    _require("holidays")
    key = ALIASES.get(library_key, library_key) if isinstance(library_key, str) else None
    if key not in LIBRARY:
        raise not_found("library holiday", library_key)
    if any(h["library_key"] == key for h in _state["holidays"].values()):
        raise ServiceError(ErrorCode.CONFLICT, "that holiday is already in the calendar")
    same_as = _copy_of(_same_days(key), LIBRARY[key]["name"], _calendar_days())
    if same_as:
        raise ServiceError(ErrorCode.CONFLICT, f"{LIBRARY[key]['name']} falls on the same days as {same_as}, which is "
                           f"in your calendar already", {"library_key": key, "same_as": same_as})
    return _holiday_shape(_new_holiday_from_library(key))


def list_holiday_calendars(ctx: RequestContext, cursor: str | None = None,
                           page_size: int | None = None) -> Page[HolidayCalendar]:
    _require("holidays")
    mine = [_calendar_of(h["library_key"]) for h in _state["holidays"].values() if h["source"] == "library"]
    order = {"world": 0, "religion": 1, "country": 2, "market": 3}
    rows: list[HolidayCalendar] = [
        {"calendar": code, "name": name, "kind": kind,  # type: ignore[typeddict-item]
         "holidays": sum(_calendar_of(k) == code for k in LIBRARY), "in_calendar": mine.count(code)}
        for code, (name, kind) in sorted(CALENDARS.items(), key=lambda kv: (order[kv[1][1]], kv[1][0]))]
    return _page(rows, cursor, page_size)


def add_calendar_holidays(ctx: RequestContext, calendar: str, include_optional: bool = False) -> CalendarHolidaysAdded:
    _require("holidays")
    keys = [k for k in sorted(LIBRARY, key=lambda k: LIBRARY[k]["name"]) if _calendar_of(k) == calendar]
    if not keys:
        raise not_found("holiday calendar", calendar)
    if not isinstance(include_optional, bool):
        raise invalid("include_optional", "true or false")
    keys = [k for k in keys if include_optional or LIBRARY[k]["category"] != "optional"]
    have = {h["library_key"] for h in _state["holidays"].values()}
    taken = _calendar_days()
    added, same = [], []
    for k in keys:
        if k in have:
            continue
        days = _same_days(k)
        copy_of = _copy_of(days, LIBRARY[k]["name"], taken)
        if copy_of:
            same.append({"library_key": k, "name": LIBRARY[k]["name"], "same_as": copy_of})
            continue
        added.append(_holiday_shape(_new_holiday_from_library(k)))
        if days:
            taken.setdefault(days, []).append(LIBRARY[k]["name"])
    already = len(keys) - len(added) - len(same)
    return {"added": added, "already": already, "same_days": same}  # type: ignore[typeddict-item]


def create_holiday(ctx: RequestContext, holiday: NewHoliday) -> Holiday:
    _require("holidays")
    if not isinstance(holiday.get("name"), str) or not holiday["name"].strip():
        raise invalid("name", "a holiday needs a name")
    if holiday.get("source") not in ("custom", "personal"):
        raise invalid("source", "custom or personal")
    _check_window(dict(holiday))
    hid = _state["next_holiday"]
    _state["next_holiday"] += 1
    h = {"holiday_id": hid, "name": holiday["name"].strip(), "source": holiday["source"], "library_key": None,
         "country": None, "category": None, "religion": None, "month": holiday["month"], "day": holiday["day"],
         "since_year": holiday.get("since_year"), "days_before": holiday.get("days_before", 0),
         "days_after": holiday.get("days_after", 0), "start_time": holiday.get("start_time"),
         "name_template": holiday.get("name_template", "{name} {year}"),
         "default_keywords": list(holiday.get("default_keywords", [])), "enabled": True}
    _state["holidays"][hid] = h
    _store_dates(h)
    return _holiday_shape(h)


def update_holiday(ctx: RequestContext, holiday_id: int, changes: HolidayChange) -> Holiday:
    _require("holidays")
    h = _holiday(holiday_id)
    allowed = {"name", "month", "day", "since_year", "days_before", "days_after", "start_time", "name_template",
               "default_keywords", "enabled"}
    if not isinstance(changes, dict) or set(changes) - allowed:
        raise invalid("changes", "unknown holiday setting")
    if h["source"] == "library" and {"name", "month", "day", "since_year"} & set(changes):
        raise invalid("changes", "a library holiday's name and day come from the library")
    if "name" in changes and (not isinstance(changes["name"], str) or not changes["name"].strip()):
        raise invalid("name", "a holiday needs a name")
    merged = {**h, **changes}
    _check_window({k: merged[k] for k in changes} | ({"month": merged["month"], "day": merged["day"]}
                                                    if {"month", "day"} & set(changes) else {}))
    h.update(copy.deepcopy(changes))
    _state["stored_dates"] = {(i, y) for i, y in _state["stored_dates"] if i != holiday_id}
    _store_dates(h)
    return _holiday_shape(h)


def delete_holiday(ctx: RequestContext, holiday_id: int) -> None:
    _require("holidays")
    _holiday(holiday_id)
    users = sorted(sf["filter_id"] for sf in fakes.library().saved_filters.values()
                   if holiday_id in _holiday_ids_used(_query(sf)))
    smart = sorted(a["name"] for a in fakes.library().albums.values()
                   if a.get("membership") == "filter" and a.get("rules")
                   and holiday_id in _holiday_ids_used(a["rules"]))
    if users or smart:
        raise ServiceError(ErrorCode.CONFLICT, "saved filters or smart albums use this holiday",
                           {"filters": users, "albums": smart})
    del _state["holidays"][holiday_id]
    _state["stored_dates"] = {(i, y) for i, y in _state["stored_dates"] if i != holiday_id}
    _state["defaults"]["default_holiday_ids"] = [i for i in _state["defaults"]["default_holiday_ids"]
                                                 if i != holiday_id]


def list_holiday_dates(ctx: RequestContext, year: int, cursor: str | None = None,
                       page_size: int | None = None) -> Page[HolidayDate]:
    _require("holidays")
    if not isinstance(year, int) or not 1800 <= year <= 2200:
        raise invalid("year", "1800 to 2200")
    rows: list[HolidayDate] = []
    for h in _state["holidays"].values():
        w = _holiday_window(h, year) if h["enabled"] else None
        if w:
            rows.append({"holiday_id": h["holiday_id"], "year": year, "label": _holiday_label(h, year),
                         "start": w[0], "end": w[1]})
    rows.sort(key=lambda r: (r["start"], r["holiday_id"]))
    return _page(rows, cursor, page_size)


def check_holiday_dates(ctx: RequestContext) -> int:
    _require("holidays")
    return sum(_store_dates(h) for h in _state["holidays"].values())


# --- Viewer tabs -----------------------------------------------------------------------------

def _tab(tab_id: int) -> dict[str, Any]:
    t = _state["tabs"].get(tab_id)
    if t is None:
        raise not_found("viewer tab", tab_id)
    return t


def _ordered_tabs() -> list[dict[str, Any]]:
    return sorted(_state["tabs"].values(), key=lambda t: t["position"])


def _place_tab(tab: dict[str, Any], position: int | None) -> None:
    others = [t for t in _ordered_tabs() if t["tab_id"] != tab["tab_id"]]
    at = len(others) if position is None else max(0, min(position, len(others)))
    others.insert(at, tab)
    for i, t in enumerate(others):
        t["position"] = i


def _check_tab_values(values: dict[str, Any]) -> None:
    if "title" in values and (not isinstance(values["title"], str) or not values["title"].strip()):
        raise invalid("title", "a tab needs a title")
    if values.get("filter") is not None:
        _check_filter(values["filter"])
    if "group_by" in values:
        _check_levels(values["group_by"], most=2, allow_empty=True)
    if "sort" in values:
        _check_sort(values["sort"])
    if "selection" in values and (not isinstance(values["selection"], list) or len(values["selection"]) > 10_000):
        raise invalid("selection", "at most 10,000 photos")


def list_viewer_tabs(ctx: RequestContext, cursor: str | None = None,
                     page_size: int | None = None) -> Page[ViewerTab]:
    rows = sorted(_state["tabs"].values(), key=lambda t: (not t["pinned"], t["position"]))
    return _page([copy.deepcopy(t) for t in rows], cursor, page_size)


def create_viewer_tab(ctx: RequestContext, tab: NewViewerTab, position: int | None = None) -> ViewerTab:
    if not isinstance(tab, dict):
        raise invalid("tab", "a tab is needed")
    _check_tab_values({"title": tab.get("title"), **{k: v for k, v in tab.items() if k != "title"}})
    tid = _state["next_tab"]
    _state["next_tab"] += 1
    t = {"tab_id": tid, "title": tab["title"].strip(), "node_ref": tab.get("node_ref"),
         "filter": copy.deepcopy(tab.get("filter")), "group_by": list(tab.get("group_by", [])),
         "sort": list(tab.get("sort", [])), "selection": [], "scroll_anchor": None,
         "pinned": bool(tab.get("pinned", False)), "position": 0}
    _state["tabs"][tid] = t
    _place_tab(t, position)
    return copy.deepcopy(t)  # type: ignore[return-value]


def update_viewer_tab(ctx: RequestContext, tab_id: int, changes: ViewerTabChange) -> ViewerTab:
    t = _tab(tab_id)
    allowed = {"title", "node_ref", "filter", "group_by", "sort", "selection", "scroll_anchor", "pinned", "position"}
    if not isinstance(changes, dict) or set(changes) - allowed:
        raise invalid("changes", "unknown tab setting")
    _check_tab_values(dict(changes))
    for k, v in changes.items():
        if k != "position":
            t[k] = v.strip() if k == "title" else copy.deepcopy(v)
    if "position" in changes:
        _place_tab(t, changes["position"])
    return copy.deepcopy(t)  # type: ignore[return-value]


def delete_viewer_tab(ctx: RequestContext, tab_id: int) -> None:
    _tab(tab_id)
    del _state["tabs"][tab_id]
    for i, t in enumerate(_ordered_tabs()):
        t["position"] = i


_reset()
