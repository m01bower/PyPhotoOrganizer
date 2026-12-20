"""Plain words into search chips (Spec 7, Search reads what you type; CC-090), shared by the module and its stand-in.

What: read() turns "July 2022 canon" into chips: dates first, then the names search knows, then everything else.
Why: pressing Enter must find what the words plainly mean, and the same photos as the suggestion shown for them.
Outcome: a year is always "Taken in 2019" and a month with a year "Taken in July 2022", even when a folder carries the
same name (the folder stays in the suggestions); a whole name is its place, album, tag, camera or folder; a part of a
camera's name ("canon") is every camera with it; what is left is looked for anywhere on the photo.
"""
from __future__ import annotations

import calendar
import re
from collections.abc import Callable
from typing import Any

YEAR = re.compile(r"(18|19|20|21)\d\d")
MONTHS = {name.casefold(): i for names in (calendar.month_name, calendar.month_abbr)
          for i, name in enumerate(names) if name} | {"sept": 9}
LONGEST_PHRASE = 4
SHORTEST_PART = 3          # "ca" is no camera yet

Entry = tuple[str, str, Any]


def _month(words: list[str]) -> dict[str, Any] | None:
    """(year, month) of "July 2022" or "2022 july"."""
    for month, year in (words, words[::-1]):
        if YEAR.fullmatch(year) and month.rstrip(".").casefold() in MONTHS:
            m = MONTHS[month.rstrip(".").casefold()]
            last = calendar.monthrange(int(year), m)[1]
            return {"label": f"Taken in {calendar.month_name[m]} {year}",
                    "ranges": [{"start": f"{year}-{m:02d}-01", "end": f"{year}-{m:02d}-{last:02d}"}]}
    return None


def read(text: str, vocabulary: list[Entry], make_rule: Callable[..., Any]) -> list[dict[str, Any]]:
    """The chips; vocabulary is (lower-case phrase, kind, chip), each tag phrase already merged, the first one wins."""
    known: dict[str, Any] = {}
    cameras: list[tuple[str, str]] = []
    for phrase, kind, chip in vocabulary:
        known.setdefault(phrase, chip)
        if kind == "camera":
            cameras.append((phrase, chip["rule"]["cameras"][0]))
    words = [w for w in (w.strip(",;") for w in text.split()) if w] or text.split()
    chips: list[dict[str, Any]] = []
    left: list[str] = []

    def add(chip: dict[str, Any]) -> None:
        if chip not in chips:
            chips.append(chip)

    i = 0
    while i < len(words):
        for n in range(min(LONGEST_PHRASE, len(words) - i), 0, -1):
            part = words[i:i + n]
            phrase = " ".join(part).casefold()
            when = _month(part) if n == 2 else None
            if when:
                add({"label": when["label"], "rule": make_rule("date_window", ranges=when["ranges"])})
            elif n == 1 and YEAR.fullmatch(phrase):
                add({"label": f"Taken in {phrase}", "rule": make_rule("years", years=[int(phrase)])})
            elif phrase in known:
                add(known[phrase])
            else:
                names = list(dict.fromkeys(
                    name for low, name in cameras
                    if len(phrase) >= SHORTEST_PART and re.search(rf"(?<!\w){re.escape(phrase)}", low)))
                if not names:
                    continue
                add({"label": f"Camera: {names[0] if len(names) == 1 else ' '.join(part)}",
                     "rule": make_rule("camera", cameras=names)})
            i += n
            break
        else:
            left.append(words[i])
            i += 1
    if left:
        add({"label": f"Anywhere: {' '.join(left)}", "rule": make_rule("text", text=" ".join(left), everywhere=True)})
    return chips


def below_common(folders: list[list[str]]) -> list[list[str]]:
    """Each folder's levels without the top ones every folder shares ("/home", "anna", "Pictures"): those say nothing
    about a photo, so typing "anna" doesn't find everything. A folder's own name always stays."""
    if not folders:
        return []
    shared = 0
    while all(len(f) - 1 > shared and f[shared] == folders[0][shared] for f in folders):
        shared += 1
    return [f[shared:] for f in folders]
