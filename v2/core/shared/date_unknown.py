"""Date unknown, decided by a person (CC-082): the photo's date is not known, and a person said so on purpose.

What: the three answers ("Before 1900", "Old photo (before 1950)", "No idea at all"), how each is stored
(UniquePhotos.date_source, no schema change), the SQL that finds a date a person decided, and the private
marker written into the file so a later import brings the decision back.
Why: the operator dates old photos 1900 so they sit together as the oldest; a stand-in rule or a review
queue must never take that for a date to check, and every count must treat it as settled.
Outcome: plain constants and pure functions; shared by review (C11), dates (C3), filters (C8), the archive
and the file writer, so all read one definition.

Rules:
- Before 1900 and Old photo keep the date 1900 at year precision (other programs sort them oldest, the
  operator's own practice); No idea at all keeps no date.
- A photo whose date a person set or decided (date_source 'operator' or one of the unknown sources) is
  settled: never in Needs review, Needs a date or any count of dates to check.
- The marker (XMP-pyphoto): DateUnknown (the answer), DateDecided and DateDecidedPrecision (the date the
  file holds, for the two eras and for any date a person set), DateDecidedFields (No idea at all: the date
  fields the file held, so a later change by another program is seen), DateDecidedAt (when, UTC).
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from core.contracts.shapes import DateUnknown  # noqa: F401 - the answers, as the contract names them

KINDS: tuple[str, ...] = ("before_1900", "before_1950", "no_idea")
SOURCE = {"before_1900": "unknown_before_1900", "before_1950": "unknown_before_1950", "no_idea": "unknown"}
"""UniquePhotos.date_source of each answer."""
KIND_OF_SOURCE = {v: k for k, v in SOURCE.items()}
PERSON_SOURCES: tuple[str, ...] = ("operator", *SOURCE.values())
"""date_source values of a date a person set or decided."""
ERA_YEAR = "1900"
"""The date written for Before 1900 and Old photo."""

WORDS = {"before_1900": "Before 1900", "before_1950": "Old photo (before 1950)", "no_idea": "No idea at all"}
"""The picker's words for each answer."""
PANEL_WORDS = {"before_1900": "Date unknown — before 1900, decided",
               "before_1950": "Date unknown — old photo (before 1950), decided",
               "no_idea": "Date unknown — no idea at all, decided"}
LABELS = {"before_1900": "Date unknown, decided by a person (before 1900)",
          "before_1950": "Date unknown, decided by a person (old photo, before 1950)",
          "no_idea": "Date unknown, decided by a person (no idea at all)"}
"""DateEvidence.source_label of the marker read at import: the archive reads the answer back from it."""
KIND_OF_LABEL = {v: k for k, v in LABELS.items()}

GROUP_KEYS = {"before_1900": "!before_1900", "before_1950": "!before_1950", "no_idea": "~unknown"}
"""Year, month and day group keys: '!' sorts before every year (oldest first), '~' after."""
GROUP_LABELS = {"!before_1900": "Before 1900 · date unknown",
                "!before_1950": "Old photos · date unknown (before 1950)",
                "~unknown": "Date unknown"}

MARKER_GROUP = "XMP-pyphoto"
MARKER_TAGS = ("DateUnknown", "DateDecided", "DateDecidedPrecision", "DateDecidedFields", "DateDecidedAt")


GIVEN_LABEL = "Date you gave while the photo waited for approval"
"""DateEvidence.source_label of a date a person gave to a photo waiting for approval (CC-088)."""


def given_row(e: str) -> str:
    """SQL: the DateEvidence row (alias e) holds what a person decided while the photo waited for approval
    (CC-088): family operator and no file of its own (a marker read from a file names that file). Its label is
    one of LABELS for a Date unknown answer, else GIVEN_LABEL."""
    return f"({e}.family = 'operator' AND {e}.staging_id IS NULL AND {e}.source_path IS NULL)"


def given(conn: Any, photo_id: int) -> tuple[str, str, str] | None:
    """(value, precision, label) a person decided while the photo waited for approval, or None."""
    r = conn.execute(f"SELECT e.date_value, e.precision, e.source_label FROM DateEvidence e WHERE e.photo_id = ? "
                     f"AND {given_row('e')} ORDER BY e.id DESC LIMIT 1", (photo_id,)).fetchone()
    return (r[0], r[1], r[2]) if r is not None else None


def given_source(label: str) -> str:
    """The date_source of a decision given while waiting, from its label."""
    kind = KIND_OF_LABEL.get(label)
    return SOURCE[kind] if kind else "operator"


def person_set(column: str) -> str:
    """SQL: the date_source column holds a date a person set or decided."""
    return f"{column} IN ({', '.join(repr(s) for s in PERSON_SOURCES)})"


def unknown_source(column: str) -> str:
    """SQL: the date_source column holds a Date unknown answer."""
    return f"{column} IN ({', '.join(repr(s) for s in SOURCE.values())})"


def kind_of(source: str | None) -> str | None:
    """The answer a date_source holds, or None."""
    return KIND_OF_SOURCE.get(source or "")


def group_key_sql(taken: str, source_sql: str, plain: str) -> str:
    """SQL for a date group key: an unknown answer's own key (the source looked up only for photos dated
    1900 or undated, so the date index still serves the rest), else `plain`."""
    cases = " ".join(f"WHEN '{s}' THEN '{GROUP_KEYS[k]}'" for k, s in SOURCE.items())
    return (f"(CASE WHEN {taken} IS NULL OR substr({taken}, 1, 4) = '{ERA_YEAR}' THEN "
            f"COALESCE(CASE {source_sql} {cases} END, {plain}) ELSE {plain} END)")


# -- the marker in the file ---------------------------------------------------------

_FIELD = re.compile(r"^\s*(\d{4})(?:[:\-](\d{2}))?(?:[:\-](\d{2}))?(?:[ T](\d{2}):(\d{2})(?::(\d{2}))?)?")
_EXIF_GROUPS = {"ExifIFD", "IFD0", "EXIF", "SubIFD"}
_XMP_DATE_TAGS = {"DateTimeOriginal", "CreateDate", "DateCreated"}


def field_iso(raw: Any) -> str | None:
    """A date field's text as ISO at the precision it holds; IPTC's 00 for an unknown month or day counts as
    left out ("1990:00:00" is the year 1990)."""
    m = _FIELD.match(str(raw or ""))
    if not m:
        return None
    y, mo, d, hh, mi, ss = m.groups()
    if mo in (None, "00"):
        return y
    if d in (None, "00"):
        return f"{y}-{mo}"
    if hh is None:
        return f"{y}-{mo}-{d}"
    return f"{y}-{mo}-{d}T{hh}:{mi}:{ss or '00'}"


def date_fields(tags: dict[tuple[str, str], Any]) -> list[str]:
    """The taken-date fields the app writes (EXIF, IPTC, XMP) that a file holds, as ISO texts."""
    out = []
    for (g, n), v in tags.items():
        if (g in _EXIF_GROUPS and n in ("DateTimeOriginal", "CreateDate")) or (g == "IPTC" and n == "DateCreated") \
                or (g.startswith("XMP") and g != MARKER_GROUP and n in _XMP_DATE_TAGS):
            text = field_iso(v)
            if text:
                out.append(text)
    return out


@dataclass
class Marker:
    """A decision read back from a file: the date (value at precision) or None, the Date unknown answer or
    None, and whether the file's date fields still hold what was written."""
    value: str | None
    precision: str | None
    kind: str | None
    holds: bool


def read_marker(tags: dict[tuple[str, str], Any]) -> Marker | None:
    """The marker a file carries (its own tags, or a sidecar's), or None when it has none."""
    get = {n: str(v) for (g, n), v in tags.items() if g == MARKER_GROUP and v not in (None, "")}
    value, precision = get.get("DateDecided"), get.get("DateDecidedPrecision")
    kind = get.get("DateUnknown") if get.get("DateUnknown") in KINDS else None
    fields = date_fields(tags)
    if value and precision in ("year", "month", "day", "time"):
        value = field_iso(value)
        if value is None:
            return None
        holds = bool(fields) and all(f == value or (len(f) == 10 and value.startswith(f + "T")) for f in fields)
        return Marker(value, precision, kind, holds)
    if kind == "no_idea":
        return Marker(None, None, kind, (",".join(sorted(fields)) or "none") == get.get("DateDecidedFields"))
    return None
