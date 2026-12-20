"""C11 Review: the contract.

What: Needs review: the queues and their counts, photos grouped by the clue
they share, one photo's date question, and the decisions: give a date (day,
month or year), accept the suggestion or one of the dates found, No date,
shift a camera's clock, the same fix for related photos, on-demand date
clues, the spot-check, and Undo.
Why: one decision settles a whole group, not photo by photo, and the operator
decides with every date and its source in view (Spec 3, Step 9; Spec 7,
Needs review and Issues box).
Outcome: one set of functions for the Needs review lists, the Issues box and
the evidence panel, on the desktop, in a browser and on phones.

Rules every function here follows:
- Two statuses (D-02): review_status says where the review is (Pending,
  Corrected, Reorganized, Approved, NoDate, Archived), never where the file
  is. A photo filed with review off but still needing a look stays Pending.
- A date the operator gives or confirms scores 100, Level 1, date source
  operator, and is written to every taken-date field by the write job (C6);
  the photo is moved to its new date folder (C5) when the folder changes.
  A confirmed month-only or year-only date keeps its precision, stays in
  its 00 folder, and leaves Needs review, but is never 100% or Level 1: it
  scores 89, Level 2 (D-29). Accepting a date already found sets Approved; typing
  another date sets Corrected.
- Only the date changes: tags, ratings and everything else are untouched.
- No date is only ever set by the operator: it clears the flag, the photo
  stays in (or goes to) 0000/00/00, and giving a date later undoes it.
- Time shifts keep each photo's own time of day and precision; an approved
  shift counts as person-confirmed.
- Related photos and date clues are offered, never applied: nothing changes
  until the operator approves.
- Batch calls never stop on one bad photo: each is returned in failed with its
  code. A decision a photo already has is neither counted nor recorded.
- One call (or one time-shift job) is one decision and one Undo step (its
  request ID); each decision records who, when and what it replaced.
- "Leave for later" is screen-only: the screen moves to the next group and
  the photos stay Pending, so nothing is stored.
- Before 1900, at any score, always needs a person.
- Review is core: no feature switch, except find_date_clues by GPS, which
  needs map_places.

Phase 1 contract, frozen by the operator. Builders replace the bodies;
signatures, shapes and error codes change only through CONTRACT_CHANGES.md.
"""
from __future__ import annotations

from typing import Literal, TypedDict

from core.contracts.context import RequestContext
from core.contracts.shapes import (BatchResult, DateUnknown, Failure, FilterId, JobId, Page, PhotoId, PhotoSummary,
                                   ReviewStatus, RootId, SessionId, TakenDate)
from core.dates.service import DateEvidence, TimeShift
from core.review import _clues, _decide, _query
from core.shared.runtime import contract

ReviewQueue = Literal["quick_review", "needs_review", "problems", "no_idea", "before_1900", "spot_check"]
"""The Needs review sidebar lists: Levels 2 to 5 by name, before 1900 and the spot-check."""

GroupBy = Literal["folder", "camera_batch", "tag_or_album", "import_session", "duplicate_group", "time"]
ReviewSort = Literal["lowest_score", "most_reliable_folder"]
DateFlag = Literal["midnight", "lone_date", "batch_stamped_time", "stale_sidecar", "sidecar_date_from_modified",
                   "unset_clock", "impossible_date", "outlier"]
ClueKind = Literal["tag_or_album", "gps_nearby", "folder", "copies", "prior_revision"]
ReviewIssue = Literal["dates_disagree", "clues_only", "quick_look", "before_1900", "nothing_says_when",
                      "spot_check", "none"]
"""The Issues box rows for dates: Dates disagree, No date of its own (clues only), Date needs a quick
look, Before 1900, Nothing says when it was taken, a spot-check, or nothing to ask."""


class ReviewFilter(TypedDict, total=False):
    """Needs review filters, combined freely. Every key is optional."""
    queue: ReviewQueue
    levels: list[int]                       # 1 to 5
    score_min: int
    score_max: int
    conflict: bool                          # True: only with a conflict; False: only without
    flags: list[DateFlag]                   # any of these
    folder_reliability_min: float           # 0 to 1
    related_min: int                        # at least this many dated photos in the folder
    camera: str
    source_root_id: RootId                  # the library it was imported from
    session_id: SessionId
    accepted_by: str                        # the rule or override that accepted it
    status_keywords: list[str]              # tags such as "Wrong Dates" or "To Be Indexed"
    review_statuses: list[ReviewStatus]     # default: Pending only
    filter_id: FilterId                     # narrow further by a saved filter


class DateAnswer(TypedDict):
    """A date the operator types: '1987', '1987-08' or '1987-08-14' at year, month or day precision."""
    value: str
    precision: Literal["year", "month", "day"]


class ReviewCounts(TypedDict):
    """How many photos wait in each list (a photo can be in more than one)."""
    quick_review: int
    needs_review: int
    problems: int
    no_idea: int
    before_1900: int
    spot_check: int
    total: int                              # photos in any list, each counted once


class ReviewGroup(TypedDict):
    """Photos held together by one clue, settled by one decision."""
    group_id: str                           # opaque; pass to list_review_photos
    group_by: GroupBy
    heading: str                            # what holds the group together: "Lake house 1987", "iPhone 13, 2 May 2022"
    photo_count: int
    suggested: TakenDate | None             # the date most of the group would get
    question: str                           # "Is August 1987 right?"
    lowest_score: int | None
    folder_reliability: float | None
    shift: TimeShift | None                 # for a camera batch: the correction found


class ReviewPhoto(TypedDict):
    """One photo of an open group, with the date it will get."""
    photo: PhotoSummary
    current: TakenDate | None               # shown crossed out when it changes
    will_get: TakenDate | None              # the suggestion, or None when there is none
    date_score: int | None
    date_level: int | None
    flags: list[DateFlag]


class ReviewAnswer(TypedDict):
    """One answer the panel offers: the suggestion or another date found."""
    evidence_id: int | None                 # pass to set_taken_date; None for a suggestion with no single row
    date: TakenDate
    label: str                              # "Camera date", "Folder name"
    is_suggestion: bool


class SidecarLink(TypedDict):
    file_name: str
    kind: str                               # xmp, aae, takeout_json, ...
    strength: Literal["locked", "probable", "weak"]
    stale: bool


class DecisionInfo(TypedDict):
    """The newest decision on a photo."""
    kind: Literal["date", "suggestion", "evidence", "no_date", "time_shift", "date_unknown"]
    user_id: int
    decided: str                            # ISO 8601
    replaced: str                           # the rule or value it replaced, in plain words


class DateReview(TypedDict):
    """Everything the Issues box and evidence panel need to ask about one photo's date."""
    photo: PhotoSummary
    issue: ReviewIssue
    question: str                           # in plain words: "Which date is right?"
    why: str                                # why it is asked
    suggested: TakenDate | None             # already picked in the panel when good
    answers: list[ReviewAnswer]
    date_score: int | None
    date_level: int | None
    review_status: ReviewStatus | None      # None: never in Needs review
    flags: list[DateFlag]
    in_spot_check: bool
    sidecars: list[SidecarLink]
    evidence: DateEvidence
    last_decision: DecisionInfo | None


class MadeOld(TypedDict):
    """A photo a person had dated 1900, which the app made Date unknown, old photo (before 1950) at a start."""
    photo_id: PhotoId
    when: str


class ShiftRow(TypedDict):
    photo_id: PhotoId
    old: TakenDate
    new: TakenDate


class TimeShiftPreview(TypedDict):
    rows: Page[ShiftRow]
    count: int                              # photos that would change
    failed: list[Failure]                   # NOT_FOUND, or CONFLICT (no date, or too coarse for the shift)


class RelatedGroup(TypedDict):
    """Photos that clearly belong with a photo just corrected, offered for the same fix."""
    kind: Literal["same_original_folder", "same_camera_same_day"]
    heading: str                            # "4 other undated photos from Lake house 1987"
    photo_ids: list[PhotoId]                # at most 1,000
    date: DateAnswer | None                 # the same date (same_original_folder)
    shift: TimeShift | None                 # the same shift (same_camera_same_day)


class DateClue(TypedDict):
    """Evidence found on demand; never applied."""
    kind: ClueKind
    label: str                              # "Tagged Christmas 2005", "Same place, 40 m away"
    date: TakenDate | None
    photo_id: PhotoId | None                # the photo it comes from, when it is one
    warning: str | None                     # "This tag is on photos from 6 different years"


@contract
def get_review_counts(ctx: RequestContext) -> ReviewCounts:
    """How many photos wait in each Needs review list, for the sidebar.

    Why: the operator sees at a glance what is left.
    """
    return _query.counts()  # type: ignore[return-value]


@contract
def list_review_groups(ctx: RequestContext, filter: ReviewFilter | None = None, group_by: GroupBy = "folder",
                       sort: ReviewSort = "lowest_score", cursor: str | None = None,
                       page_size: int | None = None) -> Page[ReviewGroup]:
    """Photos needing review, grouped by the clue they share: original folder, camera batch, tag or
    album, import session, duplicate group or time (the same few hours).

    Why: one decision settles a whole group.
    Outcome: groups with their heading, count, suggested date and question; lowest score first,
    or the most reliable folder first. Filtering and paging run in SQL.
    Errors: INVALID_INPUT (unknown filter key or value, bad cursor or page size).
    """
    return _query.list_groups(ctx, filter, group_by, sort, cursor, page_size)


@contract
def list_review_photos(ctx: RequestContext, group_id: str | None = None, filter: ReviewFilter | None = None,
                       sort: ReviewSort = "lowest_score", cursor: str | None = None,
                       page_size: int | None = None) -> Page[ReviewPhoto]:
    """The photos of one group (or of the whole filter when group_id is None), each with the date it
    will get and its current date.

    Outcome: the open group's photos; the screen ticks them all and the operator unticks any.
    Errors: NOT_FOUND (group no longer exists), INVALID_INPUT (bad group ID, filter, cursor or page size).
    """
    return _query.list_photos(ctx, group_id, filter, sort, cursor, page_size)


@contract
def get_date_review(ctx: RequestContext, photo_id: PhotoId) -> DateReview:
    """One photo's date question in plain words, with the suggestion, the other answers and the evidence.

    Why: the Issues box asks exactly what is wrong ("Which date is right?", "Is this year right?").
    Outcome: works for any photo, in Needs review or not.
    Errors: NOT_FOUND.
    """
    return _query.date_review(ctx, photo_id)  # type: ignore[return-value]


@contract
def set_taken_date(ctx: RequestContext, photo_ids: list[PhotoId], date: DateAnswer | None = None,
                   use_suggestion: bool = False, evidence_id: int | None = None) -> BatchResult:
    """Give photos their taken date: a typed date (day, month or year), each photo's own suggestion,
    or one of the dates found for a single photo (evidence_id). Exactly one of the three.

    Why: the operator's word is final; a whole group is approved in one step.
    Outcome: each photo gets the date with score 100 and Level 1 (a month-only or year-only date: score 89,
    Level 2, D-29), date
    source operator, review status Approved (a date found) or Corrected (another date), and leaves
    Needs review and the spot-check. The date is queued for writing into the file and the photo is
    refiled when its folder changes.
    Errors: INVALID_INPUT (not exactly one choice, a malformed or future date, a year before 1000,
    evidence_id with more than one photo, an empty list or more than 10,000 IDs), NOT_FOUND
    (evidence_id not one of the photo's dates); per photo NOT_FOUND, or CONFLICT (no suggestion,
    or the suggestion is only a "before" limit) in failed.
    A photo waiting for approval can be given a date too (CC-088): its folder there changes, and the date is filed
    and written into the file when it is approved. The same holds for set_no_date and set_date_unknown.
    """
    return _decide.set_taken_date(ctx, photo_ids, date, use_suggestion, evidence_id)


@contract
def set_no_date(ctx: RequestContext, photo_ids: list[PhotoId]) -> BatchResult:
    """Say there is no date to find (a scan with nothing written on it, a web image, a graphic).

    Outcome: review status NoDate, the flag is cleared, the photo leaves Needs review and sits in
    0000/00/00. It can be given a date at any time.
    Errors: INVALID_INPUT (empty list); per photo NOT_FOUND, or CONFLICT (it has a date the operator
    confirmed: use Undo or give another date) in failed.
    """
    return _decide.set_no_date(ctx, photo_ids)


@contract
def set_date_unknown(ctx: RequestContext, photo_ids: list[PhotoId], about: DateUnknown) -> BatchResult:
    """Say the date is not known, on purpose (CC-082): "before_1900" (Before 1900), "before_1950" (Old photo,
    before 1950) or "no_idea" (No idea at all).

    Why: the operator dates old photos 1900 so they sit together as the oldest; a decided unknown date must
    never come back as a date to check.
    Outcome: the photo is settled (score 100, Level 1, date source unknown_before_1900, unknown_before_1950 or
    unknown): it leaves Needs review, the spot-check and every count of dates to check, and its date
    questions are answered. Before 1900 and Old photo keep the date 1900 at year precision (a 1900 date the
    operator gave keeps its own precision); No idea at all keeps no date (review status NoDate). The date
    and the private marker are queued for writing into the file (No idea at all: only the marker; the
    file's own date fields are left alone). One Undo step (undo_last_decision).
    Errors: INVALID_INPUT (an unknown answer, an empty list or more than 10,000 IDs); per photo NOT_FOUND in
    failed. A photo waiting for approval is settled the same way and keeps it when it is approved (CC-088).
    """
    return _decide.set_date_unknown(ctx, photo_ids, about)


@contract
def preview_time_shift(ctx: RequestContext, photo_ids: list[PhotoId], shift: TimeShift,
                       cursor: str | None = None, page_size: int | None = None) -> TimeShiftPreview:
    """Show each photo's old and new date for a shift ("add 3 hours", "back one year").

    Outcome: nothing changes. A photo whose date is coarser than the shift (hours on a day-only
    date) or that has no date is in failed with CONFLICT.
    Errors: INVALID_INPUT (empty list, an all-zero or unknown shift part).
    """
    return _decide.preview_time_shift(ctx, photo_ids, shift, cursor, page_size)  # type: ignore[return-value]


@contract
def start_time_shift(ctx: RequestContext, photo_ids: list[PhotoId], shift: TimeShift) -> JobId:
    """Move photos' dates by the same amount, keeping each photo's own time of day.

    Why: a camera with a wrong clock is fixed in one step; the shifted dates count as
    person-confirmed (score 100, Level 1, status Corrected).
    Outcome: a time_shift job; its result is a BatchResult with failures as preview_time_shift.
    The whole run is one Undo step.
    Errors: INVALID_INPUT (as preview_time_shift).
    """
    return _decide.start_time_shift(ctx, photo_ids, shift)


@contract
def find_related_photos(ctx: RequestContext, photo_id: PhotoId, cursor: str | None = None,
                        page_size: int | None = None) -> Page[RelatedGroup]:
    """After a photo's date is corrected, find the photos that should get the same fix: other
    undated photos from the same original folder (the same date), and photos from the same camera
    on the same day (the same shift).

    Outcome: groups to tick; nothing changes. Apply with set_taken_date or start_time_shift.
    Errors: NOT_FOUND, CONFLICT (the photo has no date decision yet).
    """
    return _clues.find_related(ctx, photo_id, cursor, page_size)


@contract
def find_date_clues(ctx: RequestContext, photo_id: PhotoId, kind: ClueKind, cursor: str | None = None,
                    page_size: int | None = None) -> Page[DateClue]:
    """Look for date clues on demand: photos with the same tag or album, photos taken nearby by GPS,
    other photos in the original folder, other copies of the picture, or the untouched original in
    the Prior Revision Archive.

    Outcome: evidence only, never applied; a tag or album that recurs across years carries a warning.
    Errors: NOT_FOUND, INVALID_INPUT (unknown kind), NOT_AVAILABLE (gps_nearby with map_places off).
    """
    return _clues.find_clues(ctx, photo_id, kind, cursor, page_size)


@contract
def get_spot_check_rate(ctx: RequestContext) -> int:
    """The spot-check rate: 1 in N photos approved at import is sampled (200); 0 means off."""
    return _decide.get_spot_check_rate()


@contract
def set_spot_check_rate(ctx: RequestContext, rate: int) -> int:
    """Set the spot-check rate (1 in N; 0 switches it off). Photos already in the queue stay.

    Errors: INVALID_INPUT (negative, over 100,000, not a whole number).
    """
    return _decide.set_spot_check_rate(ctx, rate)


@contract
def remove_from_spot_check(ctx: RequestContext, photo_ids: list[PhotoId] | None = None) -> BatchResult:
    """Dismiss photos from the spot-check queue without changing their date; None dismisses the
    whole queue.

    Errors: INVALID_INPUT (an empty list); per photo NOT_FOUND in failed. A photo not in the queue is
    not counted.
    """
    return _decide.remove_from_spot_check(ctx, photo_ids)


@contract
def run_set_review_status(ctx: RequestContext, photo_ids: list[PhotoId],
                          status: Literal["Reorganized", "Archived"]) -> BatchResult:
    """Close a decided review once the photo is filed (called by the archive writer, C5, after a refile).

    Why: only the archive writer knows when the file has moved; screens never set these statuses,
    so this is engine-only (CC-004 item 7; it was set_review_status).
    Outcome: Reorganized when the file has moved to its new date folder; Archived when the review
    is closed and the file sits under its final date.
    Engine-only. Errors: INVALID_INPUT (another status, empty list); per photo NOT_FOUND, or
    CONFLICT (still Pending: an undecided photo never becomes Archived, D-02) in failed.
    """
    return _decide.set_review_status(ctx, photo_ids, status)


@contract
def list_made_old(ctx: RequestContext) -> list[MadeOld]:
    """The photos dated 1900 by hand that the app made "Date unknown, old photo (before 1950)" when it started
    (CC-082), and that still are, newest change first (CC-091).

    Why: the app changed them by itself, so it says so once, with a way to see them.
    """
    return _decide.made_old()


@contract
def run_find_made_old(ctx: RequestContext) -> list[MadeOld]:
    """list_made_old for other modules (Check my library, C3)."""
    return _decide.made_old()


@contract
def undo_last_decision(ctx: RequestContext, photo_ids: list[PhotoId] | None = None) -> BatchResult:
    """Undo this user's newest review decision (a date, No date, a time shift or a spot-check dismissal).

    Outcome: every photo it touched gets back its date, score, level and status, recorded as a
    change that undoes it; "changed" counts the photos. The file gets back the date fields it had at import,
    never a guess nobody accepted (CC-088).
    photo_ids: the photos the caller means; when the newest decision that can be undone touched none of them
    (theirs was settled by an approval), nothing is changed (CC-089).
    Errors: CONFLICT (nothing to undo, not these photos, or a later change has touched the same photos' dates).
    """
    return _decide.undo_last_decision(ctx, photo_ids)
