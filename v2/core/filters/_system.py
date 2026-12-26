"""The Needs review lists, shipped as locked saved filters (Spec 3, System filters).

Shared by the real module, its stand-in and the sample library loader, so all three list the same
system filters in the same order (the order the Needs review tree shows them in).
"""
from __future__ import annotations

from core.filters._check import make_filter, rule
from core.filters.service import Filter
from core.shared.date_queue import NEEDS_A_DATE_LEVEL


def _issues(*issues: str) -> Filter:
    return make_filter(rule("issue", issues=list(issues)), include_in_review=True)


def _date_questions(*issues: str) -> Filter:
    """Photos of the archive with one of these date questions still open. A photo waiting for approval has its
    date looked at there, not here, so it is in neither the count nor the list (F7, CC-088)."""
    return make_filter(rule("issue", issues=list(issues)), rule("review_status", statuses=["Pending"]),
                       include_in_review=True)


def _before_1900() -> Filter:
    """Dates before 1900 to check, or a date a person decided is unknown, before 1900 (CC-082)."""
    f = make_filter(rule("accepted_by", words=["unknown_before_1900"]), include_in_review=True)
    f["root"]["items"].append({"join": "or", "node": _date_questions("before_1900")["root"]})
    return f


def _pending_level(level: int) -> Filter:
    return make_filter(rule("review_status", statuses=["Pending"]), rule("date_level", levels=[level]),
                       include_in_review=True)


SYSTEM_FILTERS: list[tuple[str, str, Filter]] = [
    ("Needs a date", "Photos with nothing that says when they were taken", _pending_level(NEEDS_A_DATE_LEVEL)),
    ("Level 2 dates", "Waiting for review: probably right", _pending_level(2)),
    ("Level 3 dates", "Waiting for review: a fair guess", _pending_level(3)),
    ("Level 4 dates", "Waiting for review: weak clues", _pending_level(4)),
    ("Level 5 dates", "Waiting for review: no real clue", _pending_level(5)),
    ("Before 1900", "Dates before 1900, and photos whose date is unknown from before 1900", _before_1900()),
    ("Problems", "Dates that disagree or look wrong",
     _date_questions("dates_disagree", "midnight", "lone_date", "batch_stamped_time", "unset_clock",
                     "impossible_date", "outlier", "sidecar_date_from_modified")),
    ("Places disagree", "Positions that disagree", _issues("places_disagree")),
    ("Notes files disagree", "Sidecar files that disagree with the photo",
     _issues("sidecar_conflict", "stale_sidecar", "metadata_conflict")),
    ("Duplicates", "Likely duplicates", _issues("likely_duplicate")),
    ("Similar photos", "Similar-photo stacks", _issues("similar_stack")),
    ("Underwater check", "Underwater photos to check", _issues("underwater_check")),
    ("iPhone edits", "Edited on the iPhone and here: which to keep", _issues("iphone_edits")),
    ("Small pictures", "Small pictures: keep them or delete them", _issues("small_picture")),
    ("Damaged files", "Photos and videos copied as they are, part of the file damaged", _issues("damaged_file")),
]
ADDED_LATER = ("iPhone edits", "Small pictures", "Damaged files")
"""System filters a library made before them gets at its next start (CC-058, CC-101; Damaged files CC-103)."""
REDEFINED = ("Needs a date", "Before 1900", "Problems")
"""System filters whose shipped rules changed: a library that has an older copy gets the new rules and words at its
next start (CC-068: Needs a date is the photos waiting with nothing that says when, not every month-only date;
CC-082: Before 1900 also lists the photos a person said are from before 1900, date unknown; CC-088: the date lists
leave out photos still waiting for approval)."""
"""The Needs review lists, shipped as locked saved filters (Spec 3, System filters)."""
