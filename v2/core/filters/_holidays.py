"""The holiday calendar: the operator's holidays (Holidays), picked from the catalogue (_catalogue) or their own,
and their dates per year (HolidayDates), which the holidays rule and the holiday grouping read."""
from __future__ import annotations

import calendar
import json
import re
import sqlite3
from collections.abc import Callable
from datetime import date, timedelta
from typing import Any

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, invalid, not_found
from core.contracts.shapes import Page
from core.filters import _catalogue
from core.filters._check import HHMM, check_text, require, small_page, walk_rules
from core.filters._query import stored_filter
from core.filters.service import (CalendarHolidaysAdded, Holiday, HolidayCalendar, HolidayChange, HolidayDate,
                                  LibraryHoliday, NewHoliday, SameDayHoliday)
from core.shared import runtime
from core.shared.audit_route import record_change


# The catalogue (every country, religion and market of the holidays library, plus a few extras) is in _catalogue.
STARTER = ("Christian:Christmas", "World:New Year", "Christian:Easter")
"""The holidays a new calendar starts with."""


# --- Rows ------------------------------------------------------------------------------------

def _db() -> Any:
    return runtime.db()


def _shape(r: Any) -> Holiday:
    return {"holiday_id": r["id"], "name": r["name"], "source": r["source"], "library_key": r["library_key"],
            "country": r["country"], "category": r["category"], "religion": r["religion"], "month": r["month"],
            "day": r["day"], "since_year": r["since_year"], "days_before": r["days_before"],
            "days_after": r["days_after"], "start_time": r["start_time"], "name_template": r["name_template"],
            "default_keywords": json.loads(r["default_keywords"] or "[]"), "enabled": bool(r["enabled"])}


def _row(holiday_id: Any, conn: sqlite3.Connection | None = None) -> Any:
    sql, args = "SELECT * FROM Holidays WHERE id = ?", (holiday_id,)
    r = conn.execute(sql, args).fetchone() if conn else _db().query_one(sql, args)
    if r is None:
        raise not_found("holiday", holiday_id)
    return r


def window(h: Holiday, year: int) -> tuple[str, str] | None:
    """The holiday's window in one year, camera local time, both ends included; None when it has none."""
    if h["source"] == "library":
        key = _catalogue.resolve(h["library_key"])
        base = _catalogue.day(key, year) if key else None
        if base is None:
            return None
    else:
        if h["since_year"] and year < h["since_year"]:
            return None
        base = date(year, h["month"], min(h["day"], calendar.monthrange(year, h["month"])[1]))  # type: ignore[arg-type]
    start, end = base - timedelta(days=h["days_before"]), base + timedelta(days=h["days_after"])
    return f"{start.isoformat()}T{h['start_time'] or '00:00'}:00", f"{end.isoformat()}T23:59:59"


def label(h: Holiday, year: int) -> str:
    return h["name_template"].replace("{name}", h["name"]).replace("{year}", str(year))


def holiday_years() -> list[int]:
    """The years whose holiday dates are stored: every archive year and the one after it, because a window
    can start in one year and end in the next (New Year: 31 December 18:00 to 1 January)."""
    years = archive_years()
    return sorted(set(years) | {y + 1 for y in years})


def archive_years() -> list[int]:
    """Every year a photo is dated in, walking the taken-date index one year at a time."""
    years, after = [], ""
    while True:
        r = _db().query_one("SELECT MIN(taken_local) FROM PhotoFields WHERE taken_local >= ?", (after,))
        if r is None or r[0] is None:
            return years
        y = int(r[0][:4])
        years.append(y)
        after = f"{y + 1:04d}"


def _store_dates(conn: sqlite3.Connection, h: Holiday, years: list[int]) -> int:
    added = 0
    for y in years:
        w = window(h, y)
        if w is None:
            continue
        cur = conn.execute("INSERT OR IGNORE INTO HolidayDates (holiday_id, year, start_datetime, end_datetime) "
                           "VALUES (?, ?, ?, ?)", (h["holiday_id"], y, w[0], w[1]))
        added += cur.rowcount
    return added


def _insert(ctx: RequestContext, conn: sqlite3.Connection, values: dict[str, Any],
            years: list[int] | None = None) -> Holiday:
    cols = list(values)
    cur = conn.execute(f"INSERT INTO Holidays ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                       [values[c] for c in cols])
    h = _shape(_row(cur.lastrowid, conn))
    record_change(ctx, conn, "holiday", h["holiday_id"], "holiday", None, h)
    _store_dates(conn, h, holiday_years() if years is None else years)
    return h


def _library_values(key: str) -> dict[str, Any]:
    e = _catalogue.catalogue()[key]
    before, after, start = _catalogue.default_window(key)
    return {"name": e["name"], "source": "library", "library_key": key, "country": e["country"],
            "category": e["category"], "religion": e["religion"], "days_before": before, "days_after": after,
            "start_time": start}


def _migrate_old_keys(ctx: RequestContext) -> None:
    """Holidays added with the first catalogue's keys ("thanksgiving_us") take today's ("US:Thanksgiving Day");
    their names and windows stay as the operator has them. A key whose new one is already in the calendar stays
    old: resolve() still finds its dates."""
    old = list(_catalogue.ALIASES)
    marks = ", ".join("?" * len(old))
    if not _db().query_one(f"SELECT 1 FROM Holidays WHERE source = 'library' AND library_key IN ({marks})", old):
        return

    def migrate(conn: sqlite3.Connection) -> None:
        for r in conn.execute(f"SELECT id, library_key FROM Holidays WHERE source = 'library' "
                              f"AND library_key IN ({marks})", old).fetchall():
            new = _catalogue.ALIASES[r["library_key"]]
            if conn.execute("SELECT 1 FROM Holidays WHERE source = 'library' AND library_key = ?",
                            (new,)).fetchone() is None:
                conn.execute("UPDATE Holidays SET library_key = ? WHERE id = ?", (new, r["id"]))
                record_change(ctx, conn, "holiday", r["id"], "library_key", r["library_key"], new)
    _db().write(migrate)


def ensure_calendar(ctx: RequestContext) -> None:
    """A new calendar starts with Christmas, New Year and Easter. Only once: after the operator has changed the
    calendar (the audit has a holiday entry), an empty calendar stays empty."""
    if _db().query_one("SELECT 1 FROM Holidays LIMIT 1") or _db().query_one(
            "SELECT 1 FROM ChangeLog WHERE target_type = 'holiday' LIMIT 1"):
        return

    def seed(conn: sqlite3.Connection) -> None:
        if conn.execute("SELECT 1 FROM Holidays LIMIT 1").fetchone() is None:
            years = holiday_years()
            for key in STARTER:
                _insert(ctx, conn, _library_values(key), years)
    _db().write(seed)


def _ready(ctx: RequestContext) -> None:
    require("holidays")
    ensure_calendar(ctx)
    _migrate_old_keys(ctx)


# --- Checks ----------------------------------------------------------------------------------

def _check_values(values: dict[str, Any]) -> None:
    for k in ("days_before", "days_after"):
        if k in values and (not isinstance(values[k], int) or isinstance(values[k], bool)
                            or not 0 <= values[k] <= 60):
            raise invalid(k, "0 to 60 days")
    if values.get("start_time") is not None and (not isinstance(values["start_time"], str)
                                                 or not HHMM.fullmatch(values["start_time"])):
        raise invalid("start_time", "use HH:MM")
    if "name_template" in values and (not isinstance(values["name_template"], str)
                                      or ("{name}" not in values["name_template"]
                                          and "{year}" not in values["name_template"])):
        raise invalid("name_template", "use {name} or {year}")
    if "default_keywords" in values and (not isinstance(values["default_keywords"], list) or any(
            not isinstance(w, str) or not w.strip() for w in values["default_keywords"])):
        raise invalid("default_keywords", "a list of words")
    if "since_year" in values and values["since_year"] is not None and (
            not isinstance(values["since_year"], int) or not 1800 <= values["since_year"] <= 2200):
        raise invalid("since_year", "a year from 1800 to 2200")
    if "enabled" in values and not isinstance(values["enabled"], bool):
        raise invalid("enabled", "true or false")
    if "month" in values or "day" in values:
        try:
            date(2000, values.get("month"), values.get("day"))  # type: ignore[arg-type]
        except (TypeError, ValueError):
            raise invalid("day", "no such day") from None


def _name(value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise invalid("name", "a holiday needs a name")
    if len(value.strip()) > 100:
        raise invalid("name", "at most 100 characters")
    return value.strip()


# --- Calls -----------------------------------------------------------------------------------

SAME_YEARS = range(2020, 2031)
"""Two library holidays are one holiday when they fall on the same day in every one of these years and their names
share a word: the United States' Christmas Day and Christianity's Christmas. Two that only share a day by chance (once,
or by rule, as Canada's Thanksgiving and the United States' Columbus Day, both the second Monday of October) are not."""
COMMON_WORDS = {"day", "the", "of", "and", "national", "holiday", "s", "eve", "sunday", "monday", "observed"}


def same_days(key: str) -> tuple[Any, ...] | None:
    """The holiday's day in each of SAME_YEARS, or None when it has too few to compare (a new holiday)."""
    days = tuple(_catalogue.day(key, y) for y in SAME_YEARS)
    return days if sum(d is not None for d in days) >= 5 else None


def _words(name: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", name.casefold().replace("'s", ""))) - COMMON_WORDS


def same_as(days: tuple[Any, ...] | None, name: str, taken: dict[tuple[Any, ...], list[str]]) -> str | None:
    """The calendar's holiday this one copies, if any."""
    return next((n for n in taken.get(days, []) if _words(n) & _words(name)), None) if days else None


def _calendar_days(conn: sqlite3.Connection) -> dict[tuple[Any, ...], list[str]]:
    """The days of every library holiday in the calendar -> their names. The operator's own dates are left out: a
    birthday on 25 December does not make Christmas a copy."""
    out: dict[tuple[Any, ...], list[str]] = {}
    for r in conn.execute("SELECT name, library_key FROM Holidays WHERE source = 'library' ORDER BY id").fetchall():
        key = _catalogue.resolve(r["library_key"])
        days = same_days(key) if key else None
        if days:
            out.setdefault(days, []).append(r["name"])
    return out


def _in_calendar() -> set[str]:
    """The catalogue keys of the operator's library holidays (old keys read as today's)."""
    return {k for r in _db().query("SELECT library_key FROM Holidays WHERE source = 'library'")
            if (k := _catalogue.resolve(r[0]))}


def _library_shape(e: dict[str, Any], in_cal: set[str]) -> LibraryHoliday:
    return {"library_key": e["key"], "name": e["name"], "country": e["country"], "category": e["category"],
            "religion": e["religion"], "in_calendar": e["key"] in in_cal}


def find_library_holidays(ctx: RequestContext, text: str, cursor: str | None,
                          page_size: int | None) -> Page[LibraryHoliday]:
    _ready(ctx)
    t = check_text(text, why="type a name, country or religion")
    in_cal = _in_calendar()
    mine = {k.split(":", 1)[0] for k in in_cal}
    rows = [_library_shape(e, in_cal) for e in _catalogue.search(t, mine)]
    return small_page(rows, cursor, page_size)


def list_holiday_calendars(ctx: RequestContext, cursor: str | None, page_size: int | None) -> Page[HolidayCalendar]:
    _ready(ctx)
    mine: dict[str, int] = {}
    for k in _in_calendar():
        mine[k.split(":", 1)[0]] = mine.get(k.split(":", 1)[0], 0) + 1
    rows: list[HolidayCalendar] = [{**c, "in_calendar": mine.get(c["calendar"], 0)}  # type: ignore[typeddict-item]
                                   for c in _catalogue.calendar_list()]
    return small_page(rows, cursor, page_size)


def add_calendar_holidays(ctx: RequestContext, calendar_code: str, include_optional: bool) -> CalendarHolidaysAdded:
    _ready(ctx)
    if not isinstance(calendar_code, str) or not _catalogue.entries_of(calendar_code):
        raise not_found("holiday calendar", calendar_code)
    if not isinstance(include_optional, bool):
        raise invalid("include_optional", "true or false")
    wanted = [e for e in _catalogue.entries_of(calendar_code) if include_optional or e["category"] != "optional"]

    def add(conn: sqlite3.Connection) -> CalendarHolidaysAdded:
        have = {k for r in conn.execute("SELECT library_key FROM Holidays WHERE source = 'library'").fetchall()
                if (k := _catalogue.resolve(r[0]))}
        taken = _calendar_days(conn)
        years = holiday_years()
        added: list[Holiday] = []
        same: list[SameDayHoliday] = []
        for e in wanted:
            if e["key"] in have:
                continue
            days = same_days(e["key"])
            copy_of = same_as(days, e["name"], taken)
            if copy_of:
                same.append({"library_key": e["key"], "name": e["name"], "same_as": copy_of})
                continue
            added.append(_insert(ctx, conn, _library_values(e["key"]), years))
            if days:
                taken.setdefault(days, []).append(e["name"])
        return {"added": added, "already": len(wanted) - len(added) - len(same), "same_days": same}
    return _db().write(add)


def list_holidays(ctx: RequestContext, cursor: str | None, page_size: int | None) -> Page[Holiday]:
    _ready(ctx)
    rows = _db().query("SELECT * FROM Holidays ORDER BY name COLLATE NOCASE, id")
    return small_page([_shape(r) for r in rows], cursor, page_size)


def add_holiday_from_library(ctx: RequestContext, library_key: str) -> Holiday:
    _ready(ctx)
    key = _catalogue.resolve(library_key)
    if key is None:
        raise not_found("library holiday", library_key)

    def add(conn: sqlite3.Connection) -> Holiday:
        old = [o for o, new in _catalogue.ALIASES.items() if new == key]
        if conn.execute(f"SELECT 1 FROM Holidays WHERE source = 'library' AND library_key IN "
                        f"({', '.join('?' * (len(old) + 1))})", (key, *old)).fetchone():
            raise ServiceError(ErrorCode.CONFLICT, "that holiday is already in the calendar", {"library_key": key})
        name = _catalogue.catalogue()[key]["name"]
        copy_of = same_as(same_days(key), name, _calendar_days(conn))
        if copy_of:
            raise ServiceError(ErrorCode.CONFLICT, f"{name} falls on the same days as {copy_of}, which is in your "
                               f"calendar already", {"library_key": key, "same_as": copy_of})
        return _insert(ctx, conn, _library_values(key))
    return _db().write(add)


def create_holiday(ctx: RequestContext, holiday: NewHoliday) -> Holiday:
    _ready(ctx)
    if not isinstance(holiday, dict):
        raise invalid("holiday", "a holiday is needed")
    allowed = {"name", "source", "month", "day", "since_year", "days_before", "days_after", "start_time",
               "name_template", "default_keywords"}
    if set(holiday) - allowed:
        raise invalid("holiday", f"unknown setting {sorted(set(holiday) - allowed)[0]}")
    name = _name(holiday.get("name"))
    if holiday.get("source") not in ("custom", "personal"):
        raise invalid("source", "custom or personal")
    values = dict(holiday)
    values.setdefault("month", None)
    values.setdefault("day", None)
    _check_values(values)
    row = {"name": name, "source": holiday["source"], "month": holiday["month"], "day": holiday["day"],
           "since_year": holiday.get("since_year"), "days_before": holiday.get("days_before", 0),
           "days_after": holiday.get("days_after", 0), "start_time": holiday.get("start_time"),
           "name_template": holiday.get("name_template", "{name} {year}"),
           "default_keywords": json.dumps([w.strip() for w in holiday.get("default_keywords", [])])}
    return _db().write(lambda conn: _insert(ctx, conn, row))


def update_holiday(ctx: RequestContext, holiday_id: int, changes: HolidayChange) -> Holiday:
    _ready(ctx)
    old = _shape(_row(holiday_id))
    allowed = {"name", "month", "day", "since_year", "days_before", "days_after", "start_time", "name_template",
               "default_keywords", "enabled"}
    if not isinstance(changes, dict) or set(changes) - allowed:
        raise invalid("changes", "unknown holiday setting")
    if old["source"] == "library" and {"name", "month", "day", "since_year"} & set(changes):
        raise invalid("changes", "a library holiday's name and day come from the library")
    values = dict(changes)
    if "name" in values:
        values["name"] = _name(values["name"])
    if {"month", "day"} & set(values):
        values = {"month": old["month"], "day": old["day"], **values}
    _check_values(values)
    if "default_keywords" in values:
        values["default_keywords"] = [w.strip() for w in values["default_keywords"]]

    def update(conn: sqlite3.Connection) -> Holiday:
        current = _shape(_row(holiday_id, conn))
        changed = {k: v for k, v in values.items() if current[k] != v}  # type: ignore[literal-required]
        if not changed:
            return current
        for k, v in changed.items():
            stored = json.dumps(v) if k == "default_keywords" else int(v) if k == "enabled" else v
            conn.execute(f"UPDATE Holidays SET {k} = ? WHERE id = ?", (stored, holiday_id))
            record_change(ctx, conn, "holiday", holiday_id, k, current[k], v)  # type: ignore[literal-required]
        new = _shape(_row(holiday_id, conn))
        conn.execute("DELETE FROM HolidayDates WHERE holiday_id = ?", (holiday_id,))
        _store_dates(conn, new, holiday_years())
        return new
    return _db().write(update)


def filters_using(holiday_id: int) -> list[int]:
    out = []
    for r in _db().query("SELECT id, query_json FROM SavedQueries ORDER BY id"):
        if any(x["kind"] == "holidays" and holiday_id in x.get("holiday_ids", [])
               for x in walk_rules(stored_filter(r["query_json"]))):
            out.append(r["id"])
    return out


def albums_using(holiday_id: int) -> list[str]:
    """The names of the smart albums whose own rules use the holiday (CC-020)."""
    return [r["album_name"] for r in _db().query("SELECT album_name, rules_json FROM Albums WHERE rules_json IS NOT NULL "
                                                 "ORDER BY album_name COLLATE NOCASE")
            if any(x["kind"] == "holidays" and holiday_id in x.get("holiday_ids", [])
                   for x in walk_rules(stored_filter(r["rules_json"])))]


def delete_holiday(ctx: RequestContext, holiday_id: int, drop_default: Callable[[sqlite3.Connection, int], None]) -> None:
    _ready(ctx)
    _row(holiday_id)
    users, albums = filters_using(holiday_id), albums_using(holiday_id)
    if users or albums:
        raise ServiceError(ErrorCode.CONFLICT, "saved filters or smart albums use this holiday; change them first",
                           {"filters": users, "albums": albums})

    def delete(conn: sqlite3.Connection) -> None:
        old = _shape(_row(holiday_id, conn))
        conn.execute("DELETE FROM HolidayDates WHERE holiday_id = ?", (holiday_id,))
        conn.execute("DELETE FROM Holidays WHERE id = ?", (holiday_id,))
        record_change(ctx, conn, "holiday", holiday_id, "holiday", old, None)
        drop_default(conn, holiday_id)
    _db().write(delete)


def list_holiday_dates(ctx: RequestContext, year: int, cursor: str | None,
                       page_size: int | None) -> Page[HolidayDate]:
    _ready(ctx)
    if not isinstance(year, int) or isinstance(year, bool) or not 1800 <= year <= 2200:
        raise invalid("year", "1800 to 2200")
    rows: list[HolidayDate] = []
    for r in _db().query("SELECT * FROM Holidays WHERE enabled = 1"):
        h = _shape(r)
        w = window(h, year)
        if w:
            rows.append({"holiday_id": h["holiday_id"], "year": year, "label": label(h, year),
                         "start": w[0], "end": w[1]})
    rows.sort(key=lambda d: (d["start"], d["holiday_id"]))
    return small_page(rows, cursor, page_size)


def check_holiday_dates(ctx: RequestContext) -> int:
    _ready(ctx)
    years = holiday_years()

    def check(conn: sqlite3.Connection) -> int:
        return sum(_store_dates(conn, _shape(r), years) for r in conn.execute("SELECT * FROM Holidays").fetchall())
    return _db().write(check)
