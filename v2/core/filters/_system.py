"""The Needs review lists, shipped as locked saved filters (Spec 3, System filters).

Shared by the real module, its stand-in and the sample library loader, so all three list the same
system filters in the same order (the order the Needs review tree shows them in).
"""
from __future__ import annotations

from core.filters._check import make_filter, rule
from core.filters.service import Filter


def _issues(*issues: str) -> Filter:
    return make_filter(rule("issue", issues=list(issues)), include_in_review=True)


def _pending_level(level: int) -> Filter:
    return make_filter(rule("review_status", statuses=["Pending"]), rule("date_level", levels=[level]),
                       include_in_review=True)


SYSTEM_FILTERS: list[tuple[str, str, Filter]] = [
    ("Needs a date", "Photos with no date, or only a month or year", _issues("no_date", "partial_date")),
    ("Level 2 dates", "Waiting for review: probably right", _pending_level(2)),
    ("Level 3 dates", "Waiting for review: a fair guess", _pending_level(3)),
    ("Level 4 dates", "Waiting for review: weak clues", _pending_level(4)),
    ("Level 5 dates", "Waiting for review: no real clue", _pending_level(5)),
    ("Before 1900", "Dates before 1900", _issues("before_1900")),
    ("Problems", "Dates that disagree or look wrong",
     _issues("dates_disagree", "midnight", "lone_date", "batch_stamped_time", "unset_clock", "impossible_date",
             "outlier", "sidecar_date_from_modified")),
    ("Places disagree", "Positions that disagree", _issues("places_disagree")),
    ("Notes files disagree", "Sidecar files that disagree with the photo",
     _issues("sidecar_conflict", "stale_sidecar", "metadata_conflict")),
    ("Duplicates", "Likely duplicates", _issues("likely_duplicate")),
    ("Similar photos", "Similar-photo stacks", _issues("similar_stack")),
    ("Underwater check", "Underwater photos to check", _issues("underwater_check")),
    ("iPhone edits", "Edited on the iPhone and here: which to keep", _issues("iphone_edits")),
]
ADDED_LATER = ("iPhone edits",)
"""System filters a library made before them gets at its next start (CC-058)."""
"""The Needs review lists, shipped as locked saved filters (Spec 3, System filters)."""
