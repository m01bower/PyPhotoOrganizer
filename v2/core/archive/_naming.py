"""Date folders and date-based file names (Spec 3: Archive folder layout, Date-based file names).

What: the number folder a date is filed in, the file name the template gives
it, and the -1, -2 suffix that keeps names in one folder apart.
Why: one place decides names and folders, so filing, approval, refiling,
previews and the Rename archive files utility always agree.
Outcome: pure functions over a date value, its precision and the original name.

Rules:
- Folders follow the archive folder pattern (organization_template, Settings ›
  General › Archive folders): {YYYY} {MM} {DD} (also {year} {month} {day}),
  {month_name} {month_sname} {day_name} {day_sname}; the default is
  {YYYY}/{MM}/{DD}. Unknown parts are 00, names included: a photo with no
  month gets 00 for {month_name}, one with no day gets 00 for {day_name}; no
  date at all is 0000/00/00 (or 0000/00, 0000 ...). Names are English.
- Template names fill unknown parts with 00, keep the extension in lower
  case and never hold a character a file name cannot have.
"""
from __future__ import annotations

import re
from collections.abc import Iterable

from core.contracts.errors import invalid
from core.shared import folder_pattern
from core.shared.storage import safe_name

PLACEHOLDERS = ["year", "month", "day", "hour", "minute", "second", "original_name"]
DEFAULT_TEMPLATE = "{year}-{month}-{day}-{hour}{minute}{second}"
_BAD = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_FIELD = re.compile(r"\{([^{}]*)\}")


def check_template(template: object) -> str:
    """The template in normal form, or INVALID_INPUT naming what is wrong."""
    if not isinstance(template, str) or not template.strip():
        raise invalid("template", "a template is needed")
    t = template.strip()
    depth = 0
    for ch in t:
        depth += {"{": 1, "}": -1}.get(ch, 0)
        if depth not in (0, 1):
            raise invalid("template", "braces do not match")
    if depth:
        raise invalid("template", "braces do not match")
    names = _FIELD.findall(t)
    if not names:
        raise invalid("template", "use at least one placeholder, such as {year}")
    for n in names:
        if n not in PLACEHOLDERS:
            raise invalid("template", f"unknown placeholder {{{n}}}")
    if _BAD.search(_FIELD.sub("", t)):
        raise invalid("template", 'a file name cannot hold < > : " / \\ | ? *')
    return t


def date_parts(value: str | None) -> dict[str, str]:
    """Year, month, day, hour, minute and second of an ISO date at any precision; unknown parts are 00."""
    date, _, time = (value or "").partition("T")
    ymd = [p for p in date.split("-") if p] if date else []
    hms = [p for p in time.split(":") if p] if time else []
    ymd = (ymd + ["00", "00"])[:3] if ymd else ["0000", "00", "00"]
    hms = (hms + ["00", "00", "00"])[:3]
    return {"year": ymd[0].zfill(4), "month": ymd[1].zfill(2), "day": ymd[2].zfill(2),
            "hour": hms[0].zfill(2), "minute": hms[1].zfill(2), "second": hms[2][:2].zfill(2)}


def date_folder(value: str | None, layout: str | None) -> str:
    """The folder a date is filed in under the archive folder pattern (core.shared.folder_pattern)."""
    return folder_pattern.date_folder(value, layout)


def layout_year(value: str | None) -> str:
    """The year that decides which disk a photo goes on ("0000" when it has none), whatever the folder pattern."""
    return date_parts(value)["year"]


def split_name(file_name: str) -> tuple[str, str]:
    """(stem, extension with its dot); a name without a dot has no extension."""
    if "." in file_name.strip(".") and not file_name.startswith("."):
        stem, ext = file_name.rsplit(".", 1)
        return stem, "." + ext
    return file_name, ""


def template_stem(template: str, value: str | None, original_name: str) -> str:
    parts = {**date_parts(value), "original_name": split_name(original_name)[0]}
    return safe_name(_FIELD.sub(lambda m: parts[m.group(1)], template))


def archive_name(template: str | None, value: str | None, original_name: str) -> tuple[str, str]:
    """(stem, extension) a photo should have: from the template, or its original name when template is None."""
    stem, ext = split_name(safe_name(original_name))
    if template is None:
        return stem, ext
    return template_stem(template, value, original_name), ext.lower()


def free_name(stem: str, ext: str, used: Iterable[str]) -> str:
    """stem + ext, or stem-1, stem-2 ... when that name is taken (names compared ignoring case)."""
    taken = {u.lower() for u in used}
    name, n = f"{stem}{ext}", 0
    while name.lower() in taken:
        n += 1
        name = f"{stem}-{n}{ext}"
    return name
