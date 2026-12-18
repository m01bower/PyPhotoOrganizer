"""2.x saved searches (SavedQueries.query_json) turned into 3.0 filter rules.

What: convert(filters, archive_places) gives the 3.0 Filter for a 2.x search when every field it
uses maps cleanly, or None and the reason in plain words when one does not. builtin(row) says
whether the row is one of the searches 2.x made itself.
Why: 2.x stored its photo_review query panel's fields (photo_review/query_panel.py
get_current_filters, database_metadata.initialize_system_queries); 3.0 cannot read them, so a copy
would leave unusable saved filters. What maps becomes a smart album; the rest is named in the report.
Outcome: plain data, no database access.

How the 2.x fields map (photo_review/query_builder.py gives their meaning):
- creation_date_from / _to: the date 2.x filed the photo under, which 3.0 takes as the date taken
  -> a date_window rule.
- folder_path: an archive (or video archive) folder; a year, year/month or year/month/day folder
  holds the photos 2.x filed under that date -> a date_window rule. Other folders do not map.
- has_unreliable_date, has_corrected_date, needs_reorganization: where the date review stands
  -> a review_status rule (D-02: corrected and waiting to move is Corrected, moved is Reorganized).
- version_filter 'current' (the default): 3.0 shows each photo once anyway.
Nothing else maps: file name and path searches, correction and import dates, revisions, hiding
videos, other versions and flag reasons have no 3.0 rule.
"""
from __future__ import annotations

import calendar
import json
import re
from typing import Any

from core.filters.service import FILTER_VERSION
from core.migration import _rows

REASONS = {
    "search_text": "it searches file names and paths, which 3.0 filters cannot",
    "filename_pattern": "it searches file names, which 3.0 filters cannot",
    "correction_date_from": "it uses the date a date was corrected, which 3.0 does not filter on",
    "correction_date_to": "it uses the date a date was corrected, which 3.0 does not filter on",
    "import_date_from": "it uses the date photos were imported, which 3.0 does not filter on",
    "import_date_to": "it uses the date photos were imported, which 3.0 does not filter on",
    "has_revisions": "it looks for photos with earlier versions, which 3.0 does not filter on",
    "hide_videos": "it hides videos, which 3.0 filters cannot do",
    "flag_reasons": "it uses 2.x's reasons for doubting a date, which 3.0 replaced with its own",
}
BUILTIN = {"Recent Imports (Last 7 Days)", "Unreliable Dates - Pending", "Needs Reorganization", "Photos This Year",
           "All Photos"}
"""The searches 2.x made itself (is_system = 1); 3.0 has its own Recent imports and Needs review."""
YMD = re.compile(r"^(\d{4})(?:/(\d{2})(?:/(\d{2}))?)?$")


def builtin(row: dict[str, Any]) -> bool:
    return bool(row.get("is_system")) and row.get("name") in BUILTIN


def _rule(kind: str, **values: Any) -> dict[str, Any]:
    return {"type": "rule", "kind": kind, **values}


def _span(y: str, m: str | None, d: str | None) -> dict[str, str] | None:
    try:
        if d:
            calendar.weekday(int(y), int(m or 0), int(d))
            return {"start": f"{y}-{m}-{d}", "end": f"{y}-{m}-{d}"}
        if m:
            last = calendar.monthrange(int(y), int(m))[1]
            return {"start": f"{y}-{m}-01", "end": f"{y}-{m}-{last:02d}"}
    except (ValueError, calendar.IllegalMonthError):
        return None
    return {"start": f"{y}-01-01", "end": f"{y}-12-31"}


def _date(value: Any) -> str | None:
    return value if isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value) else None


def convert(query_json: str | None, archive_places: list[str]) -> tuple[dict[str, Any] | None, str]:
    """(the 3.0 Filter, "") or (None, why it cannot be converted)."""
    try:
        f = json.loads(query_json or "{}")
    except ValueError:
        return None, "its saved search cannot be read"
    if not isinstance(f, dict):
        return None, "its saved search cannot be read"
    f = {k: v for k, v in f.items() if v not in (None, "", [], False) or k == "has_corrected_date"}
    for key in f:
        if key in REASONS:
            return None, REASONS[key]
    rules: list[dict[str, Any]] = []
    unknown = set(f) - {"creation_date_from", "creation_date_to", "folder_path", "has_unreliable_date",
                        "has_corrected_date", "needs_reorganization", "version_filter"}
    if unknown:
        return None, f"it uses {', '.join(sorted(unknown))}, which 3.0 does not know"
    if f.get("version_filter", "current") != "current":
        return None, "it shows earlier versions of photos, which 3.0 filters do not"
    if "creation_date_from" in f or "creation_date_to" in f:
        start, end = _date(f.get("creation_date_from")), _date(f.get("creation_date_to"))
        if (f.get("creation_date_from") and not start) or (f.get("creation_date_to") and not end):
            return None, "its dates cannot be read"
        rules.append(_rule("date_window", ranges=[{"start": start, "end": end}]))
    if "folder_path" in f:
        rel = next((r for r in (_rows.relative_to(str(f["folder_path"]), p) for p in archive_places) if r), None)
        m = YMD.match(rel or "")
        span = _span(*m.groups()) if m else None
        if span is None:
            return None, "it looks in a folder that is not a year, month or day of the archive"
        rules.append(_rule("date_window", ranges=[span]))
    statuses = None
    if f.get("needs_reorganization"):
        statuses = ["Corrected"]
    elif f.get("has_unreliable_date") or "has_corrected_date" in f:
        corrected = f.get("has_corrected_date")
        statuses = ["Pending"] if corrected is False else ["Corrected", "Reorganized"] if corrected else \
            ["Pending", "Corrected", "Reorganized"]
    if statuses:
        rules.append(_rule("review_status", statuses=statuses))
    if not rules:
        return None, "it has no conditions: it shows every photo"
    root = {"type": "group", "negate": False, "items": [{"join": "and", "node": r} for r in rules]}
    return {"version": FILTER_VERSION, "root": root, "include_in_review": bool(statuses)}, ""


def smart_name(name: str, used: set[str]) -> str:
    """The name, or 'name (smart)' (then 'name (smart 2)'...) when taken ignoring case (D-23). used: lower case."""
    out, n = name, 1
    while out.lower() in used:
        out = f"{name} (smart)" if n == 1 else f"{name} (smart {n})"
        n += 1
    return out
