"""Every date found for one copy of a photo, read from its stored evidence (Spec 3, Step 5).

What: turns one copy's MetadataEvidence values (EXIF, IPTC, XMP, GPS, QuickTime,
sidecars), its file name, its folder and its file-system dates into date
candidates, limits and ignored dates. Pure functions: no database, no files.
Why: raw evidence is never changed; scores are recalculated from it whenever
the rules or weights change.
Outcome: a list of Cand, each with the weight key it is worth on its own.

Two more clues date photos whose EXIF was stripped (an Apple Photos export
through Mylio): a timestamp file name (Apple's seconds since 2001, or Unix
time) and the EXIF of a copy beside the original ("<name>_display.jpeg"),
which core.imports reads into MetadataEvidence group "Sibling".

File name and folder patterns carry over today's date_extraction.py patterns
(IMG_/VID_/PXL_ camera names, WhatsApp IMG-YYYYMMDD-WA, screenshots,
YYYY-MM-DD, YYYYMMDD, /YYYY/MM/DD/ paths; YYYY-MM-DD-HHMMSS and YYYYMMDDHHMMSS too, CC-081), widened as Spec 3 asks: any year in
a folder name counts (before 1900 too), year-month folders give month
precision, year ranges, decades (1890s) and holidays are read, and an app's date-plus-sequence
name is only the import date.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

from core.shared import date_unknown

FIRST_PHOTO_YEAR = 1826
"""No photograph is older; a smaller 4-digit number in a name is not a year."""

UTC_SLACK = timedelta(hours=14)
"""A UTC clock (GPS, a video's own clock) may sit up to 14 hours from local time."""

PRECISION_RANK = {"year": 0, "month": 1, "day": 2, "time": 3}

EXIF_GROUPS = {"ExifIFD", "IFD0", "EXIF", "SubIFD"}
VIDEO_UTC_TAGS = {"CreateDate", "MediaCreateDate", "TrackCreateDate"}
VIDEO_LOCAL_TAGS = {"CreationDate", "DateTimeOriginal", "ContentCreateDate"}
XMP_DATE_TAGS = {"DateTimeOriginal", "CreateDate", "DateCreated"}
SCANNER = re.compile(r"scan|coolscan|perfection|plustek|reflecta|pacific ?image|filmscan|epson v\d", re.I)


@dataclass
class Cand:
    """One date found. role: candidate (may be the photo's date), limit ("taken before"), ignored."""
    family: str
    label: str
    value: str                      # ISO 8601 at its precision
    precision: str
    start: datetime                 # the span the date covers, as local wall-clock time
    end: datetime
    key: str | None = None          # its ScoreWeights.standalone key
    role: str = "candidate"
    writer: str | None = None
    note: str | None = None
    flags: set[str] = field(default_factory=set)
    embedded: bool = False          # written inside the photo or its sidecar (copies of one another)
    factor: float = 1.0             # a midnight time is worth 60%
    reliability: float | None = None  # folder dates: the folder's reliability R
    utc_offset: str | None = None
    staging_id: int | None = None
    source_path: str | None = None
    # filled in by the scorer
    standalone: int | None = None
    points: float | None = None
    is_conflict: bool = False
    from_copy: bool = False
    own: tuple[str, datetime, datetime] | None = None   # (value, start, end) as written, before rule 6 widened it

    @property
    def ident(self) -> tuple[str, str, str, str]:
        return (self.family, self.label, self.value, self.role)


@dataclass
class Copy:
    """One file of a photo's copy group, with everything read for it at import."""
    staging_id: int
    source_path: str
    filename: str
    media_kind: str | None
    os_created: str | None
    os_modified: str | None
    tags: dict[tuple[str, str], str]            # (group, tag) -> value, origin 'file'
    sidecar_tags: list[tuple[str, str, str]]     # (group, tag, value), origin 'sidecar'
    first_imported: date | None = None           # the photo's own first import day (None: its first import is now)


@dataclass
class FolderDate:
    """The date in a folder's path (the nearest folder with one) and how far that folder is trusted."""
    value: str
    precision: str
    start: datetime
    end: datetime
    key: str
    label: str
    note: str | None = None


@dataclass
class FolderInfo:
    folder: str
    date: FolderDate | None
    matching: int = 0
    dated: int = 0
    os_copy_days: set[str] = field(default_factory=set)   # file dates most of the folder shares
    stamped_times: set[str] = field(default_factory=set)  # one time on many files: set by a tool
    files: int = 0
    import_day: date | None = None                        # the day of the import, for file dates made by copying

    @property
    def reliability(self) -> float:
        return (self.matching + 1) / (self.dated + 2)


# -- small date helpers ----------------------------------------------------------


def span(d: datetime, precision: str) -> tuple[datetime, datetime]:
    if precision == "year":
        return datetime(d.year, 1, 1), datetime(d.year + 1, 1, 1)
    if precision == "month":
        nxt = datetime(d.year + (d.month == 12), d.month % 12 + 1, 1)
        return datetime(d.year, d.month, 1), nxt
    day = datetime(d.year, d.month, d.day)
    return day, day + timedelta(days=1)


def iso(d: datetime, precision: str) -> str:
    return {"year": f"{d.year:04d}", "month": f"{d.year:04d}-{d.month:02d}",
            "day": d.strftime("%Y-%m-%d"), "time": d.strftime("%Y-%m-%dT%H:%M:%S")}[precision]


def make(family: str, label: str, d: datetime, precision: str, *, utc: bool = False, **kw) -> Cand:  # type: ignore[no-untyped-def]
    if utc:
        start, end = d - UTC_SLACK, d + UTC_SLACK
    else:
        start, end = span(d, "day" if precision == "time" else precision)
    return Cand(family=family, label=label, value=iso(d, precision), precision=precision, start=start, end=end, **kw)


_DT = re.compile(r"^\s*(\d{4})(?:[:\-/](\d{1,2})(?:[:\-/](\d{1,2})(?:[ T](\d{1,2}):(\d{2})(?::(\d{2}))?(?:\.\d+)?)?)?)?"
                 r"\s*(Z|[+\-]\d{2}:?\d{2})?\s*$")


@dataclass
class Parsed:
    dt: datetime
    precision: str          # year, month, day or time
    offset: str | None


def parse(value: str | None) -> Parsed | None:
    """An EXIF, XMP, IPTC or ISO date text, at the precision it gives; None if it is not a date."""
    if not value:
        return None
    m = _DT.match(str(value))
    if not m:
        return None
    y, mo, d, hh, mi, ss, off = m.groups()
    try:
        if hh is not None:
            dt, prec = datetime(int(y), int(mo), int(d), int(hh), int(mi), int(ss or 0)), "time"
        elif d is not None:
            dt, prec = datetime(int(y), int(mo), int(d)), "day"
        elif mo is not None:
            dt, prec = datetime(int(y), int(mo), 1), "month"
        else:
            dt, prec = datetime(int(y), 1, 1), "year"
    except ValueError:
        return None
    if dt.year < 1800:          # 0000:00:00 and QuickTime's 1904 zero
        return None
    if off and off != "Z" and ":" not in off:
        off = off[:3] + ":" + off[3:]
    return Parsed(dt, prec, off)


def on_this_computer(p: Parsed) -> datetime:
    """The clock time a file time had on this computer, with the daylight saving of that date (F2, CC-088).

    A file's created and modified times are recorded at import in UTC ("2018-07-05T02:00:00Z"); the person who
    saved the file saw their own clock (4 July, 10 in the evening), so that day is the file's date. A time
    with no zone is taken as it stands."""
    off = offset_delta(p.offset)
    if p.precision != "time" or off is None:
        return p.dt
    try:
        return (p.dt - off).replace(tzinfo=timezone.utc).astimezone().replace(tzinfo=None)
    except (OverflowError, OSError, ValueError):     # a time the system's clock rules do not reach
        return p.dt


def offset_delta(off: str | None) -> timedelta | None:
    if not off:
        return None
    if off == "Z":
        return timedelta(0)
    sign = -1 if off[0] == "-" else 1
    return sign * timedelta(hours=int(off[1:3]), minutes=int(off[4:6]))


PLACEHOLDER_YEARS = range(1999, 2013)
"""1 January of these years, just after midnight, is the date a camera with its clock never set
gives, and the date older software (and people) used for "date unknown"."""

CAMERA_DETAIL_TAGS = frozenset({
    "Make", "Model", "Software",
    "ExposureTime", "FNumber", "ISO", "ISOSpeedRatings", "PhotographicSensitivity", "FocalLength",
    "GPSLatitude", "GPSLongitude", "GPSAltitude",
    "LensModel", "LensMake", "LensInfo", "Lens", "LensID", "LensType", "LensSerialNumber"})
"""Details only a camera or a photo program writes. A date alone, or a date with orientation,
resolution or colour space, says nothing about where the photo came from."""

_NOT_THE_FILES_OWN = ("System", "File", "Composite", "ExifTool")


def has_camera_details(tags: dict[tuple[str, str], str]) -> bool:
    """True when the file's own metadata holds a camera or program detail besides its dates (user's rule,
    2026-12-18): a Make or Model, a Software tag, exposure fields, a GPS position or a lens."""
    return any(n in CAMERA_DETAIL_TAGS and g not in _NOT_THE_FILES_OWN and str(v or "").strip()
               for (g, n), v in tags.items())


STANDIN_1900 = 1900
"""1 January 1900 just after midnight: the stand-in older software writes for "no date" (CC-082). A 1900 a
person gave in this app carries the marker (decided_date) and is never taken for it."""


def is_placeholder(d: datetime) -> bool:
    """1 January 1999 to 2012, or 1900, in the first hour of the day (00:00:00 included): a suspect date."""
    return d.month == 1 and d.day == 1 and d.hour == 0 and (d.year in PLACEHOLDER_YEARS or d.year == STANDIN_1900)


def says_a_day(p: Parsed) -> bool:
    """A year or a month alone ("2005") is not a 1 January date, so never a placeholder."""
    return p.precision in ("day", "time")


def placeholder_note(d: datetime) -> str:
    return f"1 January {d.year} with nothing else from the camera: treated as an unknown date"


def _named_standin(c: Cand, d: datetime) -> Cand:
    """A file name dated 1 January 1900 just after midnight (1900-01-01-000000): the stand-in (CC-082)."""
    if d.year == STANDIN_1900 and c.precision in ("day", "time") and is_placeholder(d):
        c.role, c.note = "ignored", f"1 January {d.year} in the file name: a stand-in, treated as an unknown date"
        c.flags.add("unset_clock")
    return c


def _impossible(c: Cand, d: datetime, today: date, details: bool = False) -> Cand:
    """Hard facts: a date in the future, a placeholder date or a GPS clock at zero is ignored and flagged.

    details: the copy's own metadata holds camera or program details (has_camera_details). Then a
    1 January date from 1999 to 2012 is kept as the taken date; without them it is an unknown date:
    kept as evidence, never the taken date.
    """
    if d.date() > today or d.year < FIRST_PHOTO_YEAR:
        c.role, c.note = "ignored", f"impossible date {c.value} ignored"
        c.flags.add("impossible_date")
    elif is_placeholder(d) and not details:
        c.role, c.note = "ignored", placeholder_note(d)
        c.flags.add("unset_clock")
    elif c.family == "gps" and d.date() == date(1970, 1, 1):
        c.role, c.note = "ignored", "GPS clock at zero (1970-01-01)"
        c.flags.add("unset_clock")
    return c


def _typed_precision(p: Parsed) -> str:
    """A typed date on the 1st (or January 1st) with no real time usually means "sometime that month (year)"."""
    if p.precision in ("time", "day") and p.dt.day == 1 and p.dt.hour == p.dt.minute == p.dt.second == 0:
        return "year" if p.dt.month == 1 else "month"
    return p.precision


# -- names ---------------------------------------------------------------------

_Y = r"(1[89]\d\d|20\d\d)"
_FILENAME = [   # (pattern, precision, writer, label, flag)
    (re.compile(r"(?:IMG|VID|PXL|MVIMG|SAVE|PANO|BURST|Screenshot)[_-]?" + _Y + r"(\d{2})(\d{2})[_-](\d{2})(\d{2})(\d{2})", re.I),
     "time", "camera", "Date in the file name (camera style)", None),
    (re.compile(r"(?:IMG|VID|AUD|PTT)-" + _Y + r"(\d{2})(\d{2})-WA\d*", re.I),
     "day", "tool", "Date in the file name (WhatsApp)", None),
    (re.compile(r"^" + _Y + r"[-_](\d{2})[-_](\d{2})[-_ ]\d{3,5}$"),
     "day", "tool", "Date in the file name (app sequence)", "app_renamed"),
    (re.compile(r"(?<!\d)" + _Y + r"(\d{2})(\d{2})[_-](\d{2})(\d{2})(\d{2})(?!\d)"),
     "time", "camera", "Date in the file name", None),
    # Screenshot_2018-01-20-10-15-30 (Android), "Screenshot 2018-01-20 at 10.15.30" and "Screen Shot ... at
    # 10.15.30 PM" (Mac), 2018-01-20_10-15-30
    (re.compile(r"(?<!\d)" + _Y + r"-(\d{2})-(\d{2})[ _-](?:at )?(\d{1,2})[-.](\d{2})[-.](\d{2})(?!\d)"
                r"(?:\s?(?P<ampm>[ap])\.?m\b\.?)?", re.I),
     "time", "tool", "Date in the file name", None),
    (re.compile(r"(?<!\d)" + _Y + r"-(\d{2})-(\d{2})[-_ ](\d{2})(\d{2})(\d{2})(?!\d)"),
     "time", "tool", "Date in the file name", None),
    (re.compile(r"(?<!\d)" + _Y + r"(\d{2})(\d{2})(\d{2})(\d{2})(\d{2})(?!\d)"),
     "time", "tool", "Date in the file name", None),
    (re.compile(r"(?<!\d)" + _Y + r"[-_.](\d{2})[-_.](\d{2})(?!\d)"), "day", "tool", "Date in the file name", None),
    (re.compile(r"(?<!\d)" + _Y + r"(\d{2})(\d{2})(?!\d)"), "day", "tool", "Date in the file name", None),
    (re.compile(r"(?<!\d)" + _Y + r"[-_](\d{2})(?![-_.]?\d)"), "month", "typed", "Year and month in the file name", None),
]


def _ymd(groups: tuple[str, ...], today: date) -> datetime | None:
    nums = [int(g) for g in groups]
    nums += [1] * (3 - len(nums)) if len(nums) < 3 else []
    try:
        d = datetime(*nums)  # type: ignore[arg-type]
    except ValueError:
        return None
    return d if FIRST_PHOTO_YEAR <= d.year <= today.year else None


APPLE_EPOCH = datetime(2001, 1, 1)
UNIX_EPOCH = datetime(1970, 1, 1)
FIRST_TIMESTAMP_YEAR = 2001
_APPLE_NAME = re.compile(r"(?<![\d.])(\d{9})\.(\d{6})(?![\d.])")
"""An Apple Photos export name: Core Data seconds since 2001-01-01 UTC, "758995815.870493"."""
_UNIX_NAME = re.compile(r"^(?:[A-Za-z][A-Za-z0-9]*[_-])?(\d{10})(?:\.\d{1,9})?$")
"""A Unix time name, alone or after a prefix: "1737914903.312804", "WYZE_1737914903.312804"."""


def timestamp_name_date(stem: str, today: date) -> tuple[datetime, str] | None:
    """(UTC time, kind) of a phone or camera app's timestamp name, or None. Only times from 2001 to
    tomorrow count, so a phone number or another long number is not taken for a date."""
    found: list[tuple[datetime, str]] = []
    m = _APPLE_NAME.search(stem)
    if m:
        found.append((APPLE_EPOCH + timedelta(seconds=int(m.group(1))), "Apple Photos"))
    m = _UNIX_NAME.match(stem)
    if m:
        found.append((UNIX_EPOCH + timedelta(seconds=int(m.group(1))), "Unix"))
    latest = datetime.combine(today, datetime.min.time()) + timedelta(days=2)
    return next(((d, k) for d, k in found if FIRST_TIMESTAMP_YEAR <= d.year and d < latest), None)


def filename_dates(name: str, today: date) -> list[Cand]:
    """The date in a file name. A written-out date and time (IMG_20201114_094717, 2020-11-14-094717) is the
    local time where the photo was taken, as the camera's clock showed it, never UTC (CC-081); only a
    timestamp name (seconds since 1970 or 2001) is a UTC clock."""
    stem = name.rsplit(".", 1)[0]
    stamp = timestamp_name_date(stem, today)
    if stamp is not None:
        d, kind = stamp
        c = make("filename", f"Date in the file name ({kind} time, UTC)", d, "time", utc=True, key="filename_full",
                 writer="camera", utc_offset="Z", note="the time the phone saved the photo, in UTC")
        return [_impossible(c, d, today)]
    for rx, precision, writer, label, flag in _FILENAME:
        m = rx.search(stem)
        if not m:
            continue
        groups = list(m.groups())
        ampm = groups.pop(rx.groupindex["ampm"] - 1) if "ampm" in rx.groupindex else None
        d = _ymd(tuple(groups), today)
        if d is None:
            continue
        if ampm and 1 <= d.hour <= 12:          # a 12-hour clock: 12.05.00 AM is just after midnight
            d = d.replace(hour=d.hour % 12 + (12 if ampm.lower() == "p" else 0))
        key = "filename_year_month" if precision == "month" else "filename_full"
        c = make("filename", label, d, precision, key=key, writer=writer)
        if flag:
            c.flags.add(flag)
            c.note = "an app's date-plus-sequence name: the import date"
        return [_named_standin(c, d)]
    return []


_MONTHS = {m: i + 1 for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct",
                                            "nov", "dec"])}
_F_DAY = re.compile(r"(?<!\d)" + _Y + r"[-_. ](\d{1,2})[-_. ](\d{1,2})(?!\d)|(?<!\d)" + _Y + r"(\d{2})(\d{2})(?!\d)")
_F_RANGE = re.compile(r"(?<!\d)(\d{4})\s*[-–]\s*(\d{4})(?!\d)")
_F_DECADE = re.compile(r"(?<![\d'])(\d{3}0)['’]?s\b", re.I)
"""A decade: 1890s, 1970's (a year range of ten years, like 1990-1995)."""
_F_MONTH = re.compile(r"(?<!\d)(\d{4})[-_. ](\d{1,2})(?!\d)")
_F_MONTH_NAME = re.compile(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?[ ,_-]+(\d{4})(?!\d)|"
                           r"(?<!\d)(\d{4})[ ,_-]+(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\b", re.I)
_F_YEAR = re.compile(r"(?<!\d)(\d{4})(?!\d)")


def _year(text: str, today: date) -> int | None:
    y = int(text)
    return y if FIRST_PHOTO_YEAR <= y <= today.year else None


def _folder_name_date(name: str, today: date) -> FolderDate | None:
    """The date one folder name gives, at the precision it gives."""
    m = _F_DAY.search(name)
    if m:
        g = [x for x in m.groups() if x is not None]
        d = _ymd(tuple(g), today)
        if d:
            return FolderDate(iso(d, "day"), "day", *span(d, "day"), "folder_day", "Folder name")
    m = _F_RANGE.search(name)
    if m:
        a, b = _year(m.group(1), today), _year(m.group(2), today)
        if a and b and a < b:
            return FolderDate(f"{a:04d}", "year", datetime(a, 1, 1), datetime(b + 1, 1, 1), "folder_year_range",
                              "Folder name (year range)", f"the folder spans {a} to {b}")
    m = _F_DECADE.search(name)
    if m and _year(m.group(1), today):
        a = int(m.group(1))
        return FolderDate(f"{a:04d}", "year", datetime(a, 1, 1), datetime(min(a + 10, today.year + 1), 1, 1),
                          "folder_year_range", "Folder name (decade)", f"the folder spans the {a}s")
    m = _F_MONTH.search(name)
    if m and _year(m.group(1), today) and 1 <= int(m.group(2)) <= 12:
        d = datetime(int(m.group(1)), int(m.group(2)), 1)
        return FolderDate(iso(d, "month"), "month", *span(d, "month"), "folder_year_month", "Folder name")
    m = _F_MONTH_NAME.search(name)
    if m:
        mon, yr = (m.group(1), m.group(2)) if m.group(1) else (m.group(4), m.group(3))
        if _year(yr, today):
            d = datetime(int(yr), _MONTHS[mon.lower()[:3]], 1)
            return FolderDate(iso(d, "month"), "month", *span(d, "month"), "folder_year_month", "Folder name")
    for m in _F_YEAR.finditer(name):
        y = _year(m.group(1), today)
        if y:
            d = datetime(y, 1, 1)
            return FolderDate(iso(d, "year"), "year", *span(d, "year"), "folder_year", "Folder name")
    return None


_MONTH_WORDS = {name: i + 1 for i, full in enumerate(["january", "february", "march", "april", "may", "june", "july",
                                                      "august", "september", "october", "november", "december"])
                for name in (full, full[:3])} | {"sept": 9}
_DAY_WORDS = "|".join(sorted({w for d in ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
                              for w in (d, d[:3])} | {"tues", "thur", "thurs"}, key=len, reverse=True))
_MONTH_WORD = "|".join(sorted(_MONTH_WORDS, key=len, reverse=True))
_F_MONTH_PART = re.compile(r"(?:(\d{1,2})[-_. ]*)?(" + _MONTH_WORD + r")\.?|(\d{1,2})", re.I)
"""A month folder: 07, 7, May, june, Jun, Sept., 05-May (the app's own "month with its name" layout)."""
_F_DAY_PART = re.compile(r"(\d{1,2})(?:[-_. ]+(?:" + _DAY_WORDS + r")\.?)?|(?:" + _DAY_WORDS + r")\.?[-_. ]+(\d{1,2})", re.I)
"""A day folder: 14, 4, "14 Saturday", "14-Sat", "Sat 14" (the day folders an own folder pattern can write)."""


def _month_of(text: str) -> int | None:
    """The month a month folder names, or None; a number and a name that disagree ("05-June") name none."""
    m = _F_MONTH_PART.fullmatch(text.strip())
    if not m:
        return None
    if m.group(3) is not None:
        n = int(m.group(3))
    else:
        n = _MONTH_WORDS[m.group(2).lower()]
        if m.group(1) is not None and int(m.group(1)) != n:
            return None
    return n if 1 <= n <= 12 else None


def _day_of(text: str) -> int | None:
    m = _F_DAY_PART.fullmatch(text.strip())
    return int(m.group(1) or m.group(2)) if m else None


def _nested_numeric(parts: list[str], i: int, today: date) -> FolderDate | None:
    """/2005/07/14/ and /2005/07/ under a year folder, with the month as a number or a name (2009/May,
    2009/05-May/14) and the day perhaps with its weekday ("14 Saturday"): every layout the archive folder
    pattern can write is read back to its date. A two-digit year (09/Jun/12) is never read."""
    day = _day_of(parts[i])
    if day is not None and i >= 2 and re.fullmatch(r"\d{4}", parts[i - 2].strip()):
        month = _month_of(parts[i - 1])
        if month is not None:
            d = _ymd((parts[i - 2].strip(), str(month), str(day)), today)
            if d:
                return FolderDate(iso(d, "day"), "day", *span(d, "day"), "folder_day", "Folder path")
    month = _month_of(parts[i])
    if month is not None and i >= 1 and re.fullmatch(r"\d{4}", parts[i - 1].strip()) and _year(parts[i - 1], today):
        d = datetime(int(parts[i - 1]), month, 1)
        return FolderDate(iso(d, "month"), "month", *span(d, "month"), "folder_year_month", "Folder path")
    return None


def normalise_folder(path: str) -> str:
    """The folder part of a source path in PhotoFolders form: forward slashes, Unicode NFC."""
    p = unicodedata.normalize("NFC", path.replace("\\", "/")).rstrip("/")
    return p.rsplit("/", 1)[0] if "/" in p else ""


def folder_date(folder: str, today: date, holidays: dict[str, dict[int, date]] | None = None,
                stop_at: int = 0) -> FolderDate | None:
    """The nearest folder with a date (Spec 3: folder and path are one source).

    stop_at: how many leading path parts sit above the import source (not looked at).
    holidays: holiday name (lower case) -> {year: day}, when the holidays feature is on.
    """
    parts = [p for p in folder.split("/") if p]
    found_year: int | None = None
    holiday_name: str | None = None
    result: FolderDate | None = None
    for i in range(len(parts) - 1, max(stop_at - 1, 0) - 1, -1):
        name = parts[i]
        if holidays and holiday_name is None:
            low = name.lower()
            holiday_name = next((h for h in holidays if re.search(r"\b" + re.escape(h) + r"\b", low)), None)
        fd = _nested_numeric(parts, i, today) or _folder_name_date(name, today)
        if fd is None:
            continue
        result = fd
        found_year = int(fd.value[:4]) if fd.precision == "year" and fd.key == "folder_year" else None
        break
    if result and holiday_name and found_year and found_year in holidays[holiday_name]:  # type: ignore[index]
        d = datetime.combine(holidays[holiday_name][found_year], datetime.min.time())  # type: ignore[index]
        return FolderDate(iso(d, "day"), "day", *span(d, "day"), "folder_day", "Holiday in folder name",
                          f"{holiday_name.title()} {found_year}")
    return result


# -- one copy ------------------------------------------------------------------


def tag(tags: dict[tuple[str, str], str], groups: set[str] | None, *names: str) -> str | None:
    for (g, n), v in tags.items():
        if n in names and (groups is None or g in groups) and v not in (None, ""):
            return v
    return None


def _exif(cp: Copy, folder: FolderInfo, era: int, today: date) -> list[Cand]:
    t = cp.tags
    make_, model = tag(t, {"IFD0"}, "Make"), tag(t, {"IFD0"}, "Model")
    software = tag(t, {"IFD0"}, "Software") or ""
    source = tag(t, {"ExifIFD"}, "FileSource")
    is_scan = bool(SCANNER.search(f"{make_ or ''} {model or ''} {software}")) or source in ("1", "2")
    pt = parse(tag(t, EXIF_GROUPS, "DateTimeOriginal"))
    pd = parse(tag(t, EXIF_GROUPS, "CreateDate"))
    offset = tag(t, EXIF_GROUPS, "OffsetTimeOriginal")
    details = has_camera_details(t)
    out: list[Cand] = []

    def cand(p: Parsed, label: str, **kw) -> Cand:  # type: ignore[no-untyped-def]
        c = make("camera", label, p.dt, p.precision, embedded=True, utc_offset=offset, **kw)
        return _impossible(c, p.dt, today, details or not says_a_day(p))

    if is_scan:
        for p, which in ((pt, "Taken"), (pd, "Digitized")):
            if p is None:
                continue
            typed = which == "Taken" and p.dt.year < era and (pd is None or pd.dt != p.dt)
            if typed:
                out.append(cand(p, "Typed date in EXIF", key="typed_before_digital", writer="typed",
                                note="typed date on a scan"))
            else:
                c = cand(p, f"Scanner date (EXIF {which})", writer="tool",
                         note="the scan date: the photo was taken before")
                c.role = "limit" if c.role == "candidate" else c.role
                out.append(c)
        return out

    def finish(c: Cand, p: Parsed) -> Cand:
        if c.role != "candidate":
            return c
        if make_ and model and p.dt.year < era:
            c.role, c.note = "ignored", f"a camera date before the digital era ({era})"
            c.flags |= {"impossible_date", "before_digital_era"}
            return c
        if p.precision == "time" and p.dt.strftime("%H:%M:%S") in folder.stamped_times:
            c.precision, c.value, c.writer = "day", iso(p.dt, "day"), "tool"
            c.note = "the same time is stamped on many files: the time is ignored"
            c.flags.add("batch_stamped_time")
        return c

    def midnight(p: Parsed) -> bool:
        return p.precision == "time" and p.dt.hour == p.dt.minute == p.dt.second == 0

    if pt and pd and pt.dt == pd.dt:
        if midnight(pt):
            c = cand(pt, "EXIF Taken (midnight)", key="partial_exif", writer="typed", factor=0.6,
                     note="midnight time")
            c.precision, c.value = "day", iso(pt.dt, "day")
            c.flags.add("midnight")
        elif make_:
            c = cand(pt, "EXIF (complete camera)", key="camera_exif", writer="camera")
        else:
            prec = _typed_precision(pt) if pt.dt.day == 1 else pt.precision
            c = make("camera", "EXIF (complete, set by tool)", pt.dt, prec, key="tool_exif", writer="tool",
                     embedded=True, utc_offset=offset, note=f"edited by {software}" if software else None)
            c = _impossible(c, pt.dt, today, details)
        out.append(finish(c, pt))
        return out
    for p, which, other in ((pt, "Taken", pd), (pd, "Digitized", pt)):
        if p is None:
            continue
        label = f"EXIF {which} (lone)" if other is None else f"EXIF {which} (differs)" if which == "Digitized" \
            else "EXIF Taken (partial)"
        c = cand(p, label, key="partial_exif", writer="tool" if other is not None else "typed",
                 note="lone EXIF date" if other is None else "only some date fields changed")
        if other is None:
            c.flags.add("lone_date")
        if midnight(p):
            c.factor, c.writer, c.precision, c.value = 0.6, "typed", "day", iso(p.dt, "day")
            c.flags.add("midnight")
            c.note = (c.note or "") + "; midnight time"
        out.append(finish(c, p))
    return out


def _typed(family: str, label: str, key: str, raw: str | None, time_raw: str | None, era: int, today: date,
           details: bool = False, **kw) -> Cand | None:  # type: ignore[no-untyped-def]
    p = parse(raw)
    if p is None:
        return None
    if time_raw and p.precision == "day":
        pt = parse(f"{p.dt:%Y:%m:%d} {time_raw}")
        p = pt or p
    prec = _typed_precision(p)
    if p.dt.year < era:
        key, label = "typed_before_digital", f"{label} (typed, before {era})"
    c = make(family, label, p.dt, prec, key=key, writer="typed", embedded=True, utc_offset=p.offset, **kw)
    return _impossible(c, p.dt, today, details or not says_a_day(p))


def _video(cp: Copy, today: date) -> list[Cand]:
    local = utc = None
    for (g, n), v in cp.tags.items():
        if g in EXIF_GROUPS or g.startswith("XMP") or g in ("System", "File", "Composite", "ExifTool"):
            continue
        p = parse(v)
        if p is None or p.precision != "time":
            continue
        if n in VIDEO_LOCAL_TAGS and local is None:
            local = p
        elif n in VIDEO_UTC_TAGS and utc is None and g in ("QuickTime", "Track1", "Track2", "Track3"):
            utc = p
    out: list[Cand] = []
    details = has_camera_details(cp.tags)
    if local and utc:
        off = offset_delta(local.offset)
        gap = abs((local.dt - (off or timedelta(0))) - utc.dt) if off is not None else abs(local.dt - utc.dt)
        if gap <= (timedelta(minutes=2) if off is not None else UTC_SLACK):
            c = make("video", "Video date (local and UTC agree)", local.dt, "time", key="video_local_utc",
                     writer="camera", embedded=True, utc_offset=local.offset)
            return [_impossible(c, local.dt, today, details)]
    if local:
        out.append(_impossible(make("video", "Video date (local)", local.dt, "time", key="video_alone",
                                    writer="camera", embedded=True, utc_offset=local.offset), local.dt, today, details))
    if utc:
        out.append(_impossible(make("video", "Video date (UTC)", utc.dt, "time", utc=True, key="video_alone",
                                    writer="camera", utc_offset="Z"), utc.dt, today, details))
    return out


def _gps(cp: Copy, today: date) -> list[Cand]:
    ds = tag(cp.tags, {"GPS"}, "GPSDateStamp")
    if not ds:
        return []
    ts = tag(cp.tags, {"GPS"}, "GPSTimeStamp")
    p = parse(f"{ds} {ts}" if ts else ds)
    if p is None:
        return []
    c = make("gps", "GPS date (UTC)", p.dt, p.precision, utc=p.precision == "time", key="gps", utc_offset="Z")
    return [_impossible(c, p.dt, today, has_camera_details(cp.tags))]


SIBLING_GROUP = "Sibling"
"""MetadataEvidence group of the dates read from a copy beside the original (core.imports._siblings)."""


def _sibling(cp: Copy, today: date) -> list[Cand]:
    """The taken date of a copy beside the original (Mylio's "<name>_display.jpeg"), whose EXIF the
    original lost: nearly as good as the camera's own, as the copy was made from the photo."""
    tags = {n: v for g, n, v in cp.sidecar_tags if g == SIBLING_GROUP}
    p = parse(tags.get("DateTimeOriginal")) or parse(tags.get("CreateDate"))
    if p is None:
        return []
    name = tags.get("SiblingFile") or "a copy"
    c = make("sidecar", f"Date from a copy beside the original ({name})", p.dt, p.precision, key="sibling_exif",
             writer="camera", embedded=True, utc_offset=tags.get("OffsetTimeOriginal") or p.offset)
    return [_impossible(c, p.dt, today, has_camera_details(cp.tags))]


def _sidecars(cp: Copy, era: int, today: date) -> list[Cand]:
    out: list[Cand] = _sibling(cp, today)
    modified = parse(cp.os_modified)
    details = has_camera_details(cp.tags)
    for g, n, v in cp.sidecar_tags:
        if g == SIBLING_GROUP:
            continue
        if n == "PhotoTakenTimeTimestamp":
            try:
                d = datetime(1970, 1, 1) + timedelta(seconds=int(float(v)))
            except (ValueError, OverflowError):
                continue
            c = make("sidecar", "Google Takeout date (UTC)", d, "time", utc=True, key="sidecar", writer="tool",
                     embedded=True, utc_offset="Z")
            out.append(_impossible(c, d, today, details))
        elif n in XMP_DATE_TAGS:
            typed = _typed("sidecar", f"Sidecar {n}", "sidecar", v, None, era, today, details)
            if typed is None:
                continue
            p = parse(v)
            if modified and p and p.precision == "time" and min(
                    abs(p.dt - on_this_computer(modified)), abs(p.dt - modified.dt)) < timedelta(minutes=1):
                typed.key, typed.note = "sidecar_from_modified", "copied by an app from the file's modified date"
                typed.flags.add("sidecar_date_from_modified")
            out.append(typed)
    return out


IMPORT_DAY_DAYS = 2
"""A file date within this many days of the import day is the copy's date (CC-098). The import day is the photo's
own first import (the earliest import session of any of its copies), so a re-check months later gives the same
answer; only during that first import, before the photo has one, is it today."""


def os_dates(cp: Copy, folder: FolderInfo, is_scan: bool) -> list[Cand]:
    dates = [d for d in (on_this_computer(p) for p in (parse(cp.os_created), parse(cp.os_modified)) if p)
             if d.year > 1980]
    if not dates:
        return []
    d = min(dates)
    c = make("os", "File date (earliest of created and modified)", d, "day", writer=None)
    if is_scan or iso(d, "day") in folder.os_copy_days or folder.files < 3:
        c.flags.add("os_copy_like")
    elif (day := cp.first_imported or folder.import_day) is not None and abs((d.date() - day).days) <= IMPORT_DAY_DAYS:
        # Owner's decision 24 Dec 2026 (CC-098): a file date this close to the import day is the copy, not the
        # photo: the photo goes to No date, with that day kept only as "older than".
        c.flags.add("os_copy_like")
        c.note = "the file date is the day it was copied for this import, so the photo is older"
    return [c]


def decided_date(tags: dict[tuple[str, str], str], today: date) -> Cand | None:
    """The date a person set or decided in this app, from the marker written into the file with it (CC-081,
    CC-082), or None.

    A candidate worth person_confirmed only while every taken-date field of the file still holds what was
    written; when another program changed them since, it is kept as ignored evidence with a note. A Date
    unknown answer is flagged unknown_<answer>; No idea at all carries no date (the 1900 here is a place
    holder the scorer never suggests)."""
    m = date_unknown.read_marker(tags)
    if m is None:
        return None
    if m.value is not None:
        p = parse(m.value)
        if p is None or p.dt.date() > today:
            return None
        d, precision = p.dt, m.precision or p.precision
    else:
        d, precision = datetime(int(date_unknown.ERA_YEAR), 1, 1), "year"
    label = date_unknown.LABELS[m.kind] if m.kind else "Date set by a person (saved in the file)"
    c = make("operator", label, d, precision, key="person_confirmed", writer="typed", embedded=True,
             note="set or decided by a person in this app")
    if m.kind:
        c.flags.add(f"unknown_{m.kind}")
    if not m.holds:
        c.role, c.key = "ignored", None
        c.note = "decided by a person in this app, but the file's dates were changed since: not used"
    return c


def given_date(value: str, precision: str, label: str) -> Cand | None:
    """A date a person gave to a photo waiting for approval, read back from its DateEvidence row (CC-088)."""
    p = parse(value.replace("-", ":", 2).replace("T", " "))
    if p is None:
        return None
    c = make("operator", label, p.dt, precision, key="person_confirmed", writer="typed", note="decided by a person")
    kind = date_unknown.KIND_OF_LABEL.get(label)
    if kind:
        c.flags.add(f"unknown_{kind}")
    return c


def _person_decided(out: list[Cand], person: Cand) -> None:
    """The file's own dates (and its name) that hold a person's date are that date, never a stand-in or an
    impossible one."""
    for c in out:
        if c.family in ("camera", "iptc", "xmp", "sidecar", "filename") and c.role == "ignored" \
                and c.start == person.start \
                and c.flags & {"unset_clock", "before_digital_era", "impossible_date"}:
            c.role, c.note = "candidate", "the date a person set"
            c.flags -= {"unset_clock", "before_digital_era", "impossible_date"}


def extract(cp: Copy, folder: FolderInfo, era: int, today: date) -> list[Cand]:
    """Every date found for one copy, each tagged with the copy it came from."""
    out = _exif(cp, folder, era, today)
    is_scan = any(c.label.startswith("Scanner") or c.label == "Typed date in EXIF" for c in out)
    details = has_camera_details(cp.tags)
    iptc = _typed("iptc", "IPTC Date Created", "iptc", tag(cp.tags, {"IPTC"}, "DateCreated"),
                  tag(cp.tags, {"IPTC"}, "TimeCreated"), era, today, details)
    out += [iptc] if iptc else []
    for (g, n), v in cp.tags.items():
        if g.startswith("XMP") and n in XMP_DATE_TAGS:
            c = _typed("xmp", f"XMP {n}", "xmp", v, None, era, today, details)
            out += [c] if c else []
    out += _video(cp, today) + _gps(cp, today) + _sidecars(cp, era, today)
    out += filename_dates(cp.filename, today)
    if folder.date:
        fd = folder.date
        out.append(Cand(family="folder", label=fd.label, value=fd.value, precision=fd.precision, start=fd.start,
                        end=fd.end, key=fd.key, writer="typed", note=fd.note, reliability=folder.reliability))
    out += os_dates(cp, folder, is_scan)
    person = decided_date(cp.tags, today) or decided_date(
        {(g, n): v for g, n, v in cp.sidecar_tags if g.startswith("XMP")}, today)
    if person is not None:
        if person.role == "candidate":
            _person_decided(out, person)
        out.append(person)
    for c in out:
        c.staging_id, c.source_path = cp.staging_id, cp.source_path
    return out


def strong_own_date(cands: list[Cand]) -> Cand | None:
    """A reliable date of the photo's own (not a name, not a file date), for folder reliability."""
    strong = [c for c in cands if c.role == "candidate" and c.key in
              ("camera_exif", "tool_exif", "video_local_utc", "video_alone", "gps", "iptc", "xmp", "sidecar",
               "sibling_exif")
              and c.precision in ("day", "time")]
    return strong[0] if strong else None
