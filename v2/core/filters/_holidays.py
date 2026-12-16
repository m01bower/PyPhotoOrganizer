"""The holiday calendar: a built-in catalogue, the operator's holidays (Holidays) and their dates per year
(HolidayDates), which the holidays rule and the holiday grouping read."""
from __future__ import annotations

import calendar
import json
import sqlite3
from collections.abc import Callable
from datetime import date, timedelta
from typing import Any

from core.contracts.context import RequestContext
from core.contracts.errors import ErrorCode, ServiceError, invalid, not_found
from core.contracts.shapes import Page
from core.filters._check import HHMM, check_text, require, small_page, walk_rules
from core.filters._query import stored_filter
from core.filters.service import Holiday, HolidayChange, HolidayDate, LibraryHoliday, NewHoliday
from core.shared import runtime
from core.shared.audit_route import record_change


# --- The catalogue ---------------------------------------------------------------------------
# The spec's source is the open-source "holidays" library, which is not installed yet; until it is, this
# catalogue covers the common Christian, public and family holidays with their default windows.

def easter(y: int) -> date:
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


def orthodox_easter(y: int) -> date:
    a, b, c = y % 4, y % 7, y % 19
    d = (19 * c + 15) % 30
    e = (2 * a + 4 * b - d + 34) % 7
    month = (d + e + 114) // 31
    julian = date(y, month, (d + e + 114) % 31 + 1)
    return julian + timedelta(days=y // 100 - y // 400 - 2)


def nth_weekday(y: int, month: int, weekday: int, n: int) -> date:
    """The n-th weekday (Monday 0) of a month; n = -1 is the last one."""
    if n < 0:
        d = date(y, month, calendar.monthrange(y, month)[1])
        return d - timedelta(days=(d.weekday() - weekday) % 7)
    d = date(y, month, 1)
    return d + timedelta(days=(weekday - d.weekday()) % 7, weeks=n - 1)


def _fixed(month: int, day: int) -> Callable[[int], date]:
    return lambda y: date(y, month, day)


def _from_easter(days: int) -> Callable[[int], date]:
    return lambda y: easter(y) + timedelta(days=days)


def _entry(name: str, day: Callable[[int], date], country: str | None = None, category: str = "public",
           religion: str | None = None, before: int = 0, after: int = 0, start: str | None = None) -> dict[str, Any]:
    return {"name": name, "day": day, "country": country, "category": category, "religion": religion,
            "days_before": before, "days_after": after, "start_time": start}


LIBRARY: dict[str, dict[str, Any]] = {
    "christmas": _entry("Christmas", _fixed(12, 25), category="religious", religion="Christian", before=1, after=1),
    "new_year": _entry("New Year", _fixed(1, 1), before=1, start="18:00"),
    "easter": _entry("Easter", easter, category="religious", religion="Christian", before=2, after=1),
    "good_friday": _entry("Good Friday", _from_easter(-2), category="religious", religion="Christian"),
    "ash_wednesday": _entry("Ash Wednesday", _from_easter(-46), category="religious", religion="Christian"),
    "carnival": _entry("Carnival", _from_easter(-47), category="optional", religion="Christian"),
    "ascension": _entry("Ascension Day", _from_easter(39), category="religious", religion="Christian"),
    "pentecost": _entry("Pentecost", _from_easter(49), category="religious", religion="Christian", after=1),
    "orthodox_easter": _entry("Orthodox Easter", orthodox_easter, category="religious", religion="Orthodox",
                              before=2, after=1),
    "epiphany": _entry("Epiphany", _fixed(1, 6), category="religious", religion="Christian"),
    "all_saints": _entry("All Saints' Day", _fixed(11, 1), category="religious", religion="Catholic"),
    "assumption": _entry("Assumption of Mary", _fixed(8, 15), category="religious", religion="Catholic"),
    "valentines": _entry("Valentine's Day", _fixed(2, 14), category="optional"),
    "halloween": _entry("Halloween", _fixed(10, 31), category="optional"),
    "thanksgiving_us": _entry("Thanksgiving", lambda y: nth_weekday(y, 11, 3, 4), country="US", after=3),
    "independence_day_us": _entry("Independence Day", _fixed(7, 4), country="US"),
    "memorial_day_us": _entry("Memorial Day", lambda y: nth_weekday(y, 5, 0, -1), country="US", before=2),
    "labor_day_us": _entry("Labor Day", lambda y: nth_weekday(y, 9, 0, 1), country="US", before=2),
    "mothers_day_us": _entry("Mother's Day", lambda y: nth_weekday(y, 5, 6, 2), country="US", category="optional"),
    "fathers_day_us": _entry("Father's Day", lambda y: nth_weekday(y, 6, 6, 3), country="US", category="optional"),
    "thanksgiving_ca": _entry("Thanksgiving", lambda y: nth_weekday(y, 10, 0, 2), country="CA", before=2),
    "canada_day": _entry("Canada Day", _fixed(7, 1), country="CA"),
    "mothering_sunday_gb": _entry("Mothering Sunday", _from_easter(-21), country="GB", category="optional"),
    "bonfire_night_gb": _entry("Bonfire Night", _fixed(11, 5), country="GB", category="optional"),
    "st_patricks_ie": _entry("St Patrick's Day", _fixed(3, 17), country="IE"),
    "midsommar_se": _entry("Midsommar", lambda y: date(y, 6, 19) + timedelta(days=(4 - date(y, 6, 19).weekday()) % 7),
                           country="SE", after=1),
    "bastille_day_fr": _entry("Bastille Day", _fixed(7, 14), country="FR"),
    "kings_day_nl": _entry("King's Day", _fixed(4, 27), country="NL"),
    "german_unity_de": _entry("German Unity Day", _fixed(10, 3), country="DE"),
    "ferragosto_it": _entry("Ferragosto", _fixed(8, 15), country="IT"),
    "festa_della_repubblica_it": _entry("Festa della Repubblica", _fixed(6, 2), country="IT"),
    "australia_day": _entry("Australia Day", _fixed(1, 26), country="AU"),
    "anzac_day": _entry("Anzac Day", _fixed(4, 25), country="AU"),
}
COUNTRY_NAMES = {"US": "United States", "CA": "Canada", "GB": "United Kingdom", "IE": "Ireland", "SE": "Sweden",
                 "FR": "France", "NL": "Netherlands", "DE": "Germany", "IT": "Italy", "AU": "Australia"}
STARTER = ("christmas", "new_year", "easter")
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
        entry = LIBRARY.get(h["library_key"] or "")
        if entry is None:
            return None
        base = entry["day"](year)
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


def _insert(ctx: RequestContext, conn: sqlite3.Connection, values: dict[str, Any]) -> Holiday:
    cols = list(values)
    cur = conn.execute(f"INSERT INTO Holidays ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                       [values[c] for c in cols])
    h = _shape(_row(cur.lastrowid, conn))
    record_change(ctx, conn, "holiday", h["holiday_id"], "holiday", None, h)
    _store_dates(conn, h, holiday_years())
    return h


def _library_values(key: str) -> dict[str, Any]:
    e = LIBRARY[key]
    return {"name": e["name"], "source": "library", "library_key": key, "country": e["country"],
            "category": e["category"], "religion": e["religion"], "days_before": e["days_before"],
            "days_after": e["days_after"], "start_time": e["start_time"]}


def ensure_calendar(ctx: RequestContext) -> None:
    """A new calendar starts with Christmas, New Year and Easter. Only once: after the operator has changed the
    calendar (the audit has a holiday entry), an empty calendar stays empty."""
    if _db().query_one("SELECT 1 FROM Holidays LIMIT 1") or _db().query_one(
            "SELECT 1 FROM ChangeLog WHERE target_type = 'holiday' LIMIT 1"):
        return

    def seed(conn: sqlite3.Connection) -> None:
        if conn.execute("SELECT 1 FROM Holidays LIMIT 1").fetchone() is None:
            for key in STARTER:
                _insert(ctx, conn, _library_values(key))
    _db().write(seed)


def _ready(ctx: RequestContext) -> None:
    require("holidays")
    ensure_calendar(ctx)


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

def find_library_holidays(ctx: RequestContext, text: str, cursor: str | None,
                          page_size: int | None) -> Page[LibraryHoliday]:
    _ready(ctx)
    t = check_text(text, why="type a name, country or religion").casefold()
    in_cal = {r[0] for r in _db().query("SELECT library_key FROM Holidays WHERE source = 'library'")}
    rows = []
    for key, e in sorted(LIBRARY.items(), key=lambda kv: (kv[1]["name"], kv[0])):
        hay = " ".join(filter(None, [e["name"], e["country"], COUNTRY_NAMES.get(e["country"] or ""),
                                     e["religion"], e["category"]])).casefold()
        if t in hay:
            rows.append({"library_key": key, "name": e["name"], "country": e["country"], "category": e["category"],
                         "religion": e["religion"], "in_calendar": key in in_cal})
    return small_page(rows, cursor, page_size)


def list_holidays(ctx: RequestContext, cursor: str | None, page_size: int | None) -> Page[Holiday]:
    _ready(ctx)
    rows = _db().query("SELECT * FROM Holidays ORDER BY name COLLATE NOCASE, id")
    return small_page([_shape(r) for r in rows], cursor, page_size)


def add_holiday_from_library(ctx: RequestContext, library_key: str) -> Holiday:
    _ready(ctx)
    if not isinstance(library_key, str) or library_key not in LIBRARY:
        raise not_found("library holiday", library_key)

    def add(conn: sqlite3.Connection) -> Holiday:
        if conn.execute("SELECT 1 FROM Holidays WHERE source = 'library' AND library_key = ?",
                        (library_key,)).fetchone():
            raise ServiceError(ErrorCode.CONFLICT, "that holiday is already in the calendar",
                               {"library_key": library_key})
        return _insert(ctx, conn, _library_values(library_key))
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


def delete_holiday(ctx: RequestContext, holiday_id: int, drop_default: Callable[[sqlite3.Connection, int], None]) -> None:
    _ready(ctx)
    _row(holiday_id)
    users = filters_using(holiday_id)
    if users:
        raise ServiceError(ErrorCode.CONFLICT, "saved filters use this holiday; change them first",
                           {"filters": users})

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
