"""Small shared parts of review: input checks, dates in plain words, time shifts."""
from __future__ import annotations

import calendar
import re
from datetime import date as _date, datetime, timedelta
from typing import Any

from core.contracts.errors import ErrorCode, invalid
from core.contracts.paging import check_page_size, decode_cursor, encode_cursor
from core.contracts.shapes import Failure, Page

MAX_IDS = 10_000
MAX_RELATED = 1_000
QUEUE_LEVEL = {"quick_review": 2, "needs_review": 3, "problems": 4, "no_idea": 5}
QUEUES = (*QUEUE_LEVEL, "before_1900", "spot_check")
GROUP_BYS = ("folder", "camera_batch", "tag_or_album", "import_session", "duplicate_group", "time")
SORTS = ("lowest_score", "most_reliable_folder")
FLAGS = ("midnight", "lone_date", "batch_stamped_time", "stale_sidecar", "sidecar_date_from_modified",
         "unset_clock", "impossible_date", "outlier")
DATE_ISSUES = ("no_date", "partial_date", "dates_disagree", "before_1900", "midnight", "lone_date",
               "batch_stamped_time", "sidecar_date_from_modified", "unset_clock", "impossible_date", "outlier")
"""The date questions C3 puts in PhotoIssues; a decision answers them all, so it clears them and Undo
puts them back (CC-065)."""
CLUE_KINDS = ("tag_or_album", "gps_nearby", "folder", "copies", "prior_revision")
STATUSES = ("Pending", "Corrected", "Reorganized", "Approved", "NoDate", "Archived")
DATE_SOURCES = ("camera", "iptc", "xmp", "video", "gps", "sidecar", "filename", "folder", "neighbours", "os",
                "operator")
SHIFT_PARTS = ("years", "months", "days", "hours", "minutes", "seconds")
ALLOWED_PARTS = {"year": {"years"}, "month": {"years", "months"}, "day": {"years", "months", "days"},
                 "time": set(SHIFT_PARTS)}
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December")


def check_ids(photo_ids: Any) -> list[int]:
    if not isinstance(photo_ids, list) or not photo_ids:
        raise invalid("photo_ids", "at least one photo is needed")
    if len(photo_ids) > MAX_IDS:
        raise invalid("photo_ids", f"at most {MAX_IDS} photos per call")
    if any(not isinstance(i, int) or isinstance(i, bool) for i in photo_ids):
        raise invalid("photo_ids", "photo IDs are whole numbers")
    return list(dict.fromkeys(photo_ids))


def fail(pid: int, code: ErrorCode, reason: str) -> Failure:
    return {"id": pid, "code": str(code), "reason": reason}


def page(items: list[Any], cursor: str | None, page_size: int | None) -> Page[Any]:
    """A page of a short list worked out in full (related groups, clues, a shift preview)."""
    size = check_page_size(page_size)
    pos = decode_cursor(cursor) or {}
    start = pos.get("i", 0)
    if not isinstance(start, int) or start < 0:
        raise invalid("cursor", "the page cursor is not valid")
    nxt = encode_cursor({"i": start + size}) if start + size < len(items) else ""
    return {"items": items[start:start + size], "next_cursor": nxt, "total": len(items)}


def precision_of(value: str | None, precision: str | None) -> str | None:
    if not value:
        return None
    return precision or ("time" if "T" in value else {4: "year", 7: "month"}.get(len(value), "day"))


def taken(value: str | None, precision: str | None, source: str | None, is_limit: bool = False,
          offset: str | None = None) -> dict[str, Any] | None:
    """A TakenDate, or None for no date."""
    if not value:
        return None
    t: dict[str, Any] = {"value": value, "precision": precision_of(value, precision),
                         "source": source if source in DATE_SOURCES else "camera"}
    if offset:
        t["utc_offset"] = offset
    if is_limit:
        t["is_limit"] = True
    return t


def pretty(value: str, precision: str | None) -> str:
    """'1987', 'August 1987', '14 August 1987', '14 August 1987, 10:05'."""
    p = precision_of(value, precision)
    if p == "year" or len(value) < 7:
        return value[:4]
    month = f"{MONTHS[int(value[5:7]) - 1]} {value[:4]}"
    if p == "month" or len(value) < 10:
        return month
    day = f"{int(value[8:10])} {month}"
    return f"{day}, {value[11:16]}" if p == "time" and len(value) >= 16 else day


def question(value: str | None, precision: str | None, is_limit: bool) -> str:
    if not value:
        return "When was it taken? Enter a day, a month or a year, or No date"
    if is_limit:
        return f"It was taken before {pretty(value, precision)}. Is one of these clues right?"
    return f"Is {pretty(value, precision)} right?"


def folder_name(folder: str | None) -> str:
    return folder.rstrip("/").rsplit("/", 1)[-1] if folder else "No original folder"


# -- typed dates ------------------------------------------------------------------


def check_answer(d: Any) -> dict[str, str]:
    if not isinstance(d, dict) or set(d) - {"value", "precision"} or d.get("precision") not in ("year", "month", "day") \
            or not isinstance(d.get("value"), str):
        raise invalid("date", "give a value at year, month or day precision")
    pattern = {"year": r"\d{4}", "month": r"\d{4}-\d{2}", "day": r"\d{4}-\d{2}-\d{2}"}[d["precision"]]
    v = d["value"].strip()
    if not re.fullmatch(pattern, v):
        raise invalid("date", f"{v} is not a {d['precision']}")
    y, m, dd = int(v[:4]), int(v[5:7]) if len(v) > 4 else 1, int(v[8:10]) if len(v) > 7 else 1
    try:
        when = _date(y, m, dd)
    except ValueError:
        raise invalid("date", f"{v} is not a real date") from None
    if y < 1000:
        raise invalid("date", "the year must be 1000 or later")
    if when > _date.today():
        raise invalid("date", "the date is in the future")
    return {"value": v, "precision": d["precision"]}


# -- time shifts -------------------------------------------------------------------


def check_shift(shift: Any) -> dict[str, int]:
    if not isinstance(shift, dict) or set(shift) - set(SHIFT_PARTS):
        raise invalid("shift", "parts are years, months, days, hours, minutes and seconds")
    for k, v in shift.items():
        if not isinstance(v, int) or isinstance(v, bool):
            raise invalid(f"shift.{k}", "must be a whole number")
        if abs(v) > 100_000_000:
            raise invalid(f"shift.{k}", "too large")
    if not any(shift.values()):
        raise invalid("shift", "the shift moves nothing")
    return {k: v for k, v in shift.items() if v}


def shift_value(value: str, precision: str, shift: dict[str, int]) -> str:
    """Move a date by a shift at its own precision, keeping its own time of day.
    ValueError when the shift is finer than the date or leaves the calendar."""
    if set(shift) - ALLOWED_PARTS[precision]:
        raise ValueError(f"the date is only a {precision}, too coarse for this shift")
    y, m = int(value[:4]), int(value[5:7]) if len(value) > 4 else 1
    d = int(value[8:10]) if len(value) > 7 else 1
    hh, mm, ss = (int(value[11:13]), int(value[14:16]), int(value[17:19] or 0)) if precision == "time" else (0, 0, 0)
    total = y * 12 + (m - 1) + shift.get("years", 0) * 12 + shift.get("months", 0)
    y, m = divmod(total, 12)
    m += 1
    if not 1 <= y <= 9999:
        raise ValueError("the shifted date leaves the calendar")
    d = min(d, calendar.monthrange(y, m)[1])
    try:
        dt = datetime(y, m, d, hh, mm, ss) + timedelta(days=shift.get("days", 0), hours=shift.get("hours", 0),
                                                       minutes=shift.get("minutes", 0), seconds=shift.get("seconds", 0))
    except OverflowError:
        raise ValueError("the shifted date leaves the calendar") from None
    if dt.year < 1000:
        raise ValueError("the shifted date is before the year 1000")
    if dt.date() > _date.today():
        raise ValueError("the shifted date is in the future")
    out = {"year": f"{dt:%Y}", "month": f"{dt:%Y-%m}", "day": f"{dt:%Y-%m-%d}", "time": f"{dt:%Y-%m-%dT%H:%M:%S}"}
    return out[precision]
