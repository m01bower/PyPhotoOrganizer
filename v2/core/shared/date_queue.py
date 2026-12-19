"""The date review queue: which photos wait for a date decision, and at which level (CC-068).

What: the SQL pieces every count and every list of photos "with a date to check" is built from:
review's queues, counts and lists, the filter engine's review status, date level and issue rules
(so the sidebar's Needs review lists, the grid and its issue badge), and Needs a date.
Why: the sidebar, the grid, the Needs review window and the details panel counted dates to check
in different ways and disagreed; one definition makes every count agree.
Outcome: plain SQL text; nothing here reads or writes the database itself.

Rules:
- A photo waits for a date decision when its newest UnreliableDates row (one row per photo,
  whatever its revisions) is Pending and it is not only picked for the spot-check (flag
  spot_check, not yet checked). A photo in the delete vault is never counted (each caller's own
  base condition leaves the vault out).
- While a photo waits, its level is the scorer's (UnreliableDates.date_level), else its current
  revision's. The queues: 2 Quick review, 3 Needs review, 4 Problems, 5 No idea.
- Needs a date is the photos that wait with nothing usable that says when: Level 5 (No idea),
  where at most a copy date remains that only says "taken before". Photos whose own dates agree
  (CC-066) wait at Quick review at worst, never here; a month-only date is a date.
- A date question (no date, a month only, dates that disagree, midnight and the other doubts C3
  raises) is open until the photo's date is settled. A settled photo (accepted at import at
  Level 1, or decided by the operator) has no date question: it shows no prompt and is counted
  nowhere. Photos still waiting for import approval are not settled.
"""
from __future__ import annotations

from core.shared import date_unknown

DATE_QUESTIONS = ("no_date", "partial_date", "dates_disagree", "before_1900", "midnight", "lone_date",
                  "batch_stamped_time", "sidecar_date_from_modified", "unset_clock", "impossible_date", "outlier")
"""The date questions C3 puts in PhotoIssues (its own kinds); a decision answers them all (CC-065)."""

QUEUE_LEVEL = {"quick_review": 2, "needs_review": 3, "problems": 4, "no_idea": 5}
WAITING_LEVELS = (2, 3, 4, 5)
NEEDS_A_DATE_LEVEL = 5


def newest(ud: str) -> str:
    """The UnreliableDates row (alias ud) is its photo's newest: the review that counts."""
    return f"{ud}.id = (SELECT MAX(x.id) FROM UnreliableDates x WHERE x.photo_id = {ud}.photo_id)"


def in_spot(ud: str) -> str:
    """The row is a spot-check pick not yet checked (0 or 1)."""
    return f"({ud}.flag_reason = 'spot_check' AND {ud}.correction_timestamp IS NULL)"


def waiting_row(ud: str) -> str:
    """The UnreliableDates row (alias ud) makes its photo wait for a date decision."""
    return f"({ud}.review_status = 'Pending' AND {newest(ud)} AND NOT {in_spot(ud)})"


WAITING_IDS = ("SELECT w.photo_id FROM UnreliableDates w WHERE w.photo_id IS NOT NULL AND "
               + waiting_row("w"))
"""The photo IDs that wait for a date decision (vault not left out)."""

PENDING_IDS = ("SELECT w.photo_id FROM UnreliableDates w WHERE w.photo_id IS NOT NULL "
               "AND w.review_status = 'Pending' AND " + newest("w"))
"""The photo IDs whose newest review is Pending: waiting, or picked for the spot-check."""


def waiting_level(pid: str) -> str:
    """The scorer's level of a waiting photo (pid an SQL expression), NULL when it does not wait or the
    review row has no level of its own."""
    return (f"(SELECT w.date_level FROM UnreliableDates w WHERE w.photo_id = {pid} AND {waiting_row('w')})")


SETTLED_IDS = ("SELECT s.photo_id FROM UnreliableDates s WHERE s.photo_id IS NOT NULL AND " + newest("s")
               + " AND NOT " + waiting_row("s")
               + " UNION SELECT u.photo_id FROM UniquePhotos u WHERE (u.date_level = 1 OR "
               + date_unknown.person_set("u.date_source") + ") "
               "AND NOT EXISTS (SELECT 1 FROM UnreliableDates s2 WHERE s2.photo_id = u.photo_id)")
"""The photo IDs whose date is settled: decided in review (or only picked for the spot-check), or accepted
at import (Level 1, or a date the operator gave) without ever going to review."""


def open_issue(issue: str, pid: str) -> str:
    """The PhotoIssues row (its issue and photo ID as SQL expressions) is open: any issue that is not a
    date question, and a date question unless the photo's date is settled."""
    marks = ", ".join(f"'{k}'" for k in DATE_QUESTIONS)
    return f"({issue} NOT IN ({marks}) OR {pid} NOT IN ({SETTLED_IDS}))"
