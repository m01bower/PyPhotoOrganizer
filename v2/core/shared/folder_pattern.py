"""The archive folder pattern (Spec 3: Archive folder layout; Settings › General › Archive folders).

What: the folders a photo's date is filed in under organization_template.
Why: filing, the waiting list, refiling after a date fix and Move into standard
layout must all give the same folder, and the date reader must read it back.
Outcome: pure functions over an ISO date at any precision.

Rules:
- Placeholders: {YYYY} {MM} {DD} (also {year} {month} {day}), {month_name}
  (March), {month_sname} (Mar), {day_name} (Saturday), {day_sname} (Sat), in
  any case. Names are English. The default pattern is {YYYY}/{MM}/{DD}.
- Unknown parts are 00, names included: {month_name} of a photo with no month
  is 00, {day_name} of a photo with no day is 00; no date at all gives
  0000/00/00 (0000/00-00/00, 0000 ...). Text outside { } is kept as written.
- "/" and "\\" both separate folders; each folder name is made safe on
  Windows, Mac and Linux; an empty folder is left out.
"""
from __future__ import annotations

import datetime
import re

from core.shared.storage import safe_name

DEFAULT_LAYOUT = "{YYYY}/{MM}/{DD}"
MONTH_NAMES = ["January", "February", "March", "April", "May", "June", "July", "August", "September",
               "October", "November", "December"]
DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
_LAYOUT_FIELD = re.compile(r"\{([^{}]*)\}")


def folder_parts(value: str | None) -> dict[str, str]:
    """Every folder pattern placeholder (lower case) for a date at any precision; unknown parts are 00."""
    p = date_parts(value)
    y, m, d = (int(p[k]) if p[k].isdigit() else 0 for k in ("year", "month", "day"))
    month = MONTH_NAMES[m - 1] if 1 <= m <= 12 else ""
    weekday = ""
    if y and month and d:
        try:
            weekday = DAY_NAMES[datetime.date(y, m, d).weekday()]
        except ValueError:
            weekday = ""
    return {"yyyy": p["year"], "year": p["year"], "mm": p["month"], "month": p["month"],
           "dd": p["day"], "day": p["day"],
           "month_name": month or "00", "month_sname": month[:3] or "00",
           "day_name": weekday or "00", "day_sname": weekday[:3] or "00"}


def date_folder(value: str | None, layout: str | None) -> str:
    """The folder a date is filed in under the folder pattern: "2019/06/14", "2019/06-Jun/14", "2019",
    "1987/08/00", "0000/00/00". Each folder name is made safe on every system; "/" and "\\" both part folders."""
    parts = folder_parts(value)
    template = (layout or "").strip() or DEFAULT_LAYOUT

    def fill(m: re.Match[str]) -> str:
        return parts.get(m.group(1).lower(), m.group(0))
    folders = [safe_name(_LAYOUT_FIELD.sub(fill, seg).strip()) for seg in re.split(r"[\\/]", template)]
    return "/".join(f for f in folders if f.strip("_")) or parts["yyyy"]


def date_parts(value: str | None) -> dict[str, str]:
    """Year, month and day of an ISO date at any precision; unknown parts are 00 (0000 for the year)."""
    date = (value or "").partition("T")[0]
    ymd = [p for p in date.split("-") if p] if date else []
    ymd = (ymd + ["00", "00"])[:3] if ymd else ["0000", "00", "00"]
    return {"year": ymd[0].zfill(4), "month": ymd[1].zfill(2), "day": ymd[2].zfill(2)}
