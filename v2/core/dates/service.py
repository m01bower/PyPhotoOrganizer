"""C3 Date scoring: the contract.

What: the Date Score (0 to 100) and level (1 to 5) of every photo, the
evidence behind them, the score weights and saved profiles, rescoring, the
camera batches whose clock was wrong, how often each level's suggestion
turned out right, and Check the archive (CC-004).
Why: every date found is a witness of different worth; the score says how
sure the app is and the level says what the operator must do (Spec 3, Step 5
Date Score; Step 9, Settings panel and Learning from review).
Outcome: the evidence panel, the Needs review lists and the scoring settings
read one set of functions. Scoring itself runs inside the import job (C1) and
the rescore job; nothing here re-reads a file.

Rules every function here follows:
- Levels: 1 Good = score 90+ at an exact day with no conflict (auto-accept);
  2 Quick review = 70-89, or a month or year only; 3 Needs review = 30-69;
  4 Problems = any conflict, at any score; 5 No idea = under 30. They are
  checked in this order: conflict (4), then 1, then 2, 3, 5. A month-only or
  year-only date is never Level 1, even when the operator confirms it: a
  confirmed one scores 89, Level 2, keeps its precision and is Approved (D-29).
- A date the operator confirms, and an approved batch clock shift, score 100.
- Raw evidence is never changed; scores are recalculated under the current
  rules version, which every evidence row carries.
- Changing the weights rescores only photos not yet approved (review status
  Pending); approved and operator-dated photos keep their score.
- Every weight is a setting; an empty setting means the shipped defaults
  (D-22). Date scoring is core: no feature switch. Holidays in folder names
  count only while the holidays feature is on.
- Evidence lines, profiles and clock-shift batches are plain data; a folder
  is named by its original-folder text (history only, never used to reach a
  file).

Phase 1 contract, frozen by the operator. Builders replace the bodies;
signatures, shapes and error codes change only through CONTRACT_CHANGES.md.
"""
from __future__ import annotations

from typing import Literal, TypedDict

from core.contracts.context import RequestContext
from core.contracts.shapes import DateFound, JobId, Page, PhotoId, PhotoSummary, SessionId, TakenDate
from core.contracts.errors import invalid
from core.shared import runtime
from core.shared.runtime import contract
from core.contracts.shapes import StepProgress  # CC-001


class TimeShift(TypedDict, total=False):
    """An amount to move a date by, each part signed: {"hours": 3} or {"years": -1}.
    Parts left out are 0; at least one part must be non-zero."""
    years: int
    months: int
    days: int
    hours: int
    minutes: int
    seconds: int


class DateEvidenceRow(DateFound):
    """One date found, with everything the evidence panel shows about it."""
    evidence_id: int
    writer: Literal["camera", "typed", "tool"] | None   # looks camera-written, typed or set by a tool
    standalone_value: int | None                        # worth on its own, 0 to 100
    from_copy: bool                                     # found only in another copy of the photo


class FolderReliabilityInfo(TypedDict):
    """How far the photo's original folder can be trusted for dates."""
    folder: str              # the original folder as read at import (history only)
    matching: int            # dated photos in it whose own date matches the folder's date
    dated: int               # photos in it with a reliable date of their own
    reliability: float       # (matching + 1) / (dated + 2)
    summary: str             # "This folder matches 97% of its 312 photos"


class DateEvidence(TypedDict):
    """The evidence panel's date section for one photo."""
    photo_id: PhotoId
    suggested: TakenDate | None     # None: nothing to suggest; is_limit True reads "before <value>"
    date_score: int | None
    date_level: int | None
    conflicts: int                  # number of conflicting sources
    reasons: list[str]              # each point added or taken away, in plain words
    dates_found: list[DateEvidenceRow]
    folder: FolderReliabilityInfo | None
    rules_version: int


class ScoreWeights(TypedDict):
    """Every number the scorer uses. Keys of standalone (worth on their own, 0 to 100):
    person_confirmed, camera_exif, tool_exif, video_local_utc, video_alone, gps, iptc, xmp,
    sidecar, partial_exif, filename_full, folder_day, folder_year_month, filename_year_month,
    typed_before_digital, folder_year, folder_year_range, sidecar_from_modified, os_copy_date,
    os_alone, sibling_exif (CC-057: the EXIF date of a copy beside the original, 85)."""
    standalone: dict[str, int]
    agree_max: int                  # a second independent source on the same day adds up to this (15)
    disagree_max: int               # a strong disagreeing source takes away up to this (15)
    copy_agree: int                 # copies of the same date add only this (3)
    filename_folder_agree: int      # file name and folder agree (5)
    folder_reliability_swing: int   # a folder date alone moves this much with R (5)
    weak_agree_max: int             # a weak own date agreeing with the folder gains up to this x R (15)
    folder_disagree_max: int        # a folder disagreeing costs up to this x R^4 (20)
    after_disk_penalty: int         # a date after the file existed on disk (20)
    names_cap: int                  # names alone never score above this (60)
    auto_accept: int                # Level 1 from this score (90)
    level_2_min: int                # Level 2 from this score (70)
    level_3_min: int                # Level 3 from this score; below is Level 5 (30)
    digital_era_year: int           # typed dates before this year are scans (1995)
    needs_person_before: int        # dates before this year always need a person (1900)


class ScoreWeightsSaved(TypedDict):
    weights: ScoreWeights
    rescore_job_id: JobId | None    # the rescore it started; None when nothing changed


class LevelMove(TypedDict):
    from_level: int | None          # None: the photo had no level yet
    to_level: int
    count: int


class ScoreChangeExample(TypedDict):
    photo: PhotoSummary
    old_score: int | None
    new_score: int
    old_level: int | None
    new_level: int


class WeightsPreview(TypedDict):
    """What new weights would do, before anything changes."""
    photos_rescored: int            # photos not yet approved, the only ones a change touches
    moves: list[LevelMove]          # only pairs with count > 0
    more_auto_accepted: int         # change in Level 1 photos ("1,240 more photos would be auto-accepted")
    examples: list[ScoreChangeExample]   # at most 12


class ScoreProfile(TypedDict):
    name: str
    weights: ScoreWeights
    is_standard: bool               # the shipped defaults; cannot be deleted


class ClockShiftBatch(TypedDict):
    """Photos from one camera model in one folder that are all off by the same amount."""
    batch_id: str                   # opaque and stable while the photos do not change
    camera: str
    folder: str                     # original folder (history only)
    shift: TimeShift                # the correction that would put them right
    reference: Literal["gps", "folder"]   # what they were checked against
    photo_count: int
    sample_photo_ids: list[PhotoId]  # at most 6


class LevelAccuracy(TypedDict):
    level: int
    decided: int                    # suggestions the operator has decided on
    accepted_unchanged: int
    rate: float | None              # accepted_unchanged / decided; None before any decision


@contract
def get_date_evidence(ctx: RequestContext, photo_id: PhotoId) -> DateEvidence:
    """Everything the evidence panel shows about a photo's date: the suggestion, its score and
    level, every date found with its source and points, the conflicts and the folder's reliability.

    Why: the operator decides from the evidence, and every point added or taken away is shown in
    plain words (Spec 3, Step 9, What each photo shows).
    Outcome: the evidence as last scored, under the current rules version.
    Errors: NOT_FOUND.
    """
    from core.dates import _query
    return _query.get_date_evidence(photo_id)


@contract
def get_score_weights(ctx: RequestContext) -> ScoreWeights:
    """The score weights in use (the shipped defaults until the operator changes one)."""
    from core.dates import _weights
    return _weights.current()


@contract
def preview_score_weights(ctx: RequestContext, weights: ScoreWeights) -> WeightsPreview:
    """Show what new weights would do: how many photos would move between levels, with examples.

    Why: a change is previewed before anything changes ("1,240 more photos would be auto-accepted").
    Outcome: counts only; nothing is saved.
    Errors: INVALID_INPUT (a key missing or unknown, a value out of range, level edges not in
    order auto_accept > level_2_min > level_3_min).
    """
    from core.dates import _run, _weights
    return _run.preview(ctx, _weights.check(weights))


@contract
def set_score_weights(ctx: RequestContext, weights: ScoreWeights) -> ScoreWeightsSaved:
    """Save new score weights (the whole set, as get_score_weights returns it) and rescore.

    Why: every weight is a setting, tuned per archive database.
    Outcome: the weights are saved (audited as one setting change) and a rescore job starts for
    photos not yet approved. Saving the weights already in use changes nothing and starts no job.
    Errors: INVALID_INPUT (as preview_score_weights).
    """
    from core.dates import _run, _weights
    new = _weights.check(weights)
    if not runtime.db().write(lambda conn: _weights.save(ctx, conn, new)):
        return {"weights": new, "rescore_job_id": None}
    return {"weights": new, "rescore_job_id": _run.submit_rescore(ctx, None, None)}


@contract
def list_score_profiles(ctx: RequestContext, cursor: str | None = None,
                        page_size: int | None = None) -> Page[ScoreProfile]:
    """Saved scoring profiles by name, the standard profile first.

    Why: the rules are stored per archive with saved profiles; applying one is set_score_weights
    with its weights.
    Errors: INVALID_INPUT (bad cursor or page size).
    """
    from core.dates import _query
    return _query.list_profiles(cursor, page_size)


@contract
def create_score_profile(ctx: RequestContext, name: str, weights: ScoreWeights | None = None) -> ScoreProfile:
    """Save a set of weights under a name; None saves the weights in use now.

    Errors: INVALID_INPUT (empty name, over 60 characters, bad weights), CONFLICT (the name is
    already used, case ignored).
    """
    from core.dates import _query
    return _query.create_profile(ctx, name, weights)


@contract
def delete_score_profile(ctx: RequestContext, name: str) -> ScoreProfile:
    """Delete a saved profile. The weights in use do not change.

    Outcome: the deleted profile is returned.
    Errors: NOT_FOUND, CONFLICT (the standard profile).
    """
    from core.dates import _query
    return _query.delete_profile(ctx, name)


@contract
def start_rescore(ctx: RequestContext, session_id: SessionId | None = None,
                  photo_ids: list[PhotoId] | None = None) -> JobId:
    """Score photos again under the current weights and rules: every photo not yet approved, or
    only one import session's, or only the photos given.

    Why: after a rules or weights change, or when new evidence arrives (a copy, a holiday).
    Outcome: a rescore job (type "rescore"). Approved and operator-dated photos are skipped and
    counted in the result as skipped; unknown photos are in its failed list. A photo waiting in
    Needs review takes the new score, level and suggestion on its review row, at Level 2 or worse
    while the suggestion is not the date it is filed under (CC-057).
    Errors: INVALID_INPUT (both session_id and photo_ids, an empty list), NOT_FOUND (session).
    """
    from core.dates import _run
    if session_id is not None and photo_ids is not None:
        raise invalid("session_id", "give a session or photos, not both")
    if photo_ids is not None:
        if not isinstance(photo_ids, list) or not photo_ids:
            raise invalid("photo_ids", "at least one photo is needed")
        photo_ids = list(dict.fromkeys(photo_ids))
    if session_id is not None:
        _run.check_session(session_id)
    return _run.submit_rescore(ctx, session_id, photo_ids)


LibraryCheck = Literal["files", "in_files", "live_photos", "complete", "counts"]
"""The parts of Check my library (CC-079): Files are safe, Your changes are in the files, Live Photos
are paired, Nothing missing nothing extra, Counts agree."""


class LibraryFinding(TypedDict):
    """One thing Check my library found, in plain words (CC-079)."""
    finding_id: str                 # unique in its run, for start_library_fix
    check: LibraryCheck
    kind: str                       # disk_not_connected, disk_unknown, missing_files, changed_files, unreadable_files,
                                    # changes_waiting, dates_not_sent, titles_not_sent, file_date_differs,
                                    # file_tags_differs, file_title_differs, titles_from_notes (CC-088), extra_files, counts_disagree, or a
                                    # Live Photos module's own
    title: str                      # "289 photos have changes waiting to be written into the files"
    detail: str
    count: int
    photo_ids: list[PhotoId]        # the photos it is about (at most 50,000), [] when it is not about photos
    examples: list[str]             # up to 5 files or lines, to show
    fix: str | None                 # the Fix it button's words; None when the app cannot fix it
    what_to_do: str | None          # plain words when it cannot


class LibraryCheckLine(TypedDict):
    """One part's line in the report."""
    check: LibraryCheck
    name: str
    outcome: Literal["all_good", "found", "not_available"]
    summary: str


class LibraryFix(TypedDict):
    finding_id: str
    done: bool
    job_id: JobId | None            # the job Fix it started, if any
    message: str


@contract
def start_check_archive(ctx: RequestContext, checks: list[LibraryCheck] | None = None) -> JobId:
    """Check my library (CC-079; Check the archive, CC-004 item 25, is its part "files").

    Why: the operator asks one question, "is my library all right?", now or on a schedule.
    Outcome: a pausable, resumable check_archive job that changes nothing, running the parts
    given (None: all, in the order of LibraryCheck). Its result keeps the BatchResult (changed 0;
    failed lists each photo whose file is missing, NOT_FOUND, or differs from its file_hash,
    CONFLICT) and the totals checked, missing, changed_files and unreachable, and adds checks
    (list[LibraryCheckLine]), findings (list[LibraryFinding]) and all_good. A disk that is not
    connected, or that this computer has no location for, is one finding; its files are counted
    unreachable and not listed one by one.
    Errors: CONFLICT (a check is already running), INVALID_INPUT (an unknown part, or none).
    """
    from core.dates import _check
    return _check.start(ctx, checks)


@contract
def start_library_fix(ctx: RequestContext, job_id: JobId, finding_id: str) -> LibraryFix:
    """Fix it: mend one finding of a Check my library run, where the app can (CC-079).

    Why: the report says what is wrong; where the app can mend it, one button does.
    Outcome: changes waiting, accepted dates and titles never sent, and files that do not hold
    the library's date, tags or title are queued and written into the files (the file writer's
    queue and write job); album counts are worked out again (Refresh filter albums). Returns the
    job started and what it does, in plain words.
    Errors: NOT_FOUND (job or finding), INVALID_INPUT (not a Check my library run),
    PRECONDITION_FAILED (the app cannot fix this one: the message says what to do),
    NOT_AVAILABLE (writing into files is switched off), and the write job's own errors.
    """
    from core.dates import _library
    return _library.fix(ctx, job_id, finding_id)  # type: ignore[return-value]


@contract
def find_clock_shift_batches(ctx: RequestContext, session_id: SessionId | None = None,
                             cursor: str | None = None, page_size: int | None = None) -> Page[ClockShiftBatch]:
    """Find camera batches whose clock was wrong: many photos from one camera model in one folder
    off by the same amount (one hour, one year) against GPS or a reliable folder.

    Why: one correction fixes the whole batch, and once approved (C11 start_time_shift) the
    shifted dates count as person-confirmed.
    Outcome: batches with the shift that would correct them, largest first; nothing changes.
    Errors: NOT_FOUND (session), INVALID_INPUT (bad cursor or page size).
    """
    from core.dates import _query
    return _query.clock_batches(session_id, cursor, page_size)


@contract
def get_review_accuracy(ctx: RequestContext) -> list[LevelAccuracy]:
    """For each level 1 to 5, how often its suggestion was accepted unchanged in review
    (Level 1 from the spot-check).

    Why: shown beside the settings so the operator sees where the auto-accept line can safely move.
    Outcome: five entries, Level 1 first.
    """
    from core.dates import _query
    return _query.review_accuracy()


# --- Engine-only functions (CC-001) -----------------------------------------
# Called by other engine modules, never by screens: C17 does not publish run_
# functions. Import steps work on one session in batches of `limit` files:
# they take files whose ImportStaging.step is the step before theirs, and set
# it to their own, so a step can be called again after a restart and simply
# continues. The import job (C1) calls each step until remaining is 0.


@contract
def run_score_step(ctx: RequestContext, session_id: SessionId, limit: int = 100) -> StepProgress:
    """Step 5: score every date found for each 'grouped' group (DateEvidence rows, suggested date, precision, score, level, conflicts; folder reliability updated), setting step 'scored'.

    Engine-only (CC-001). Errors: NOT_FOUND (session or photo); per file failures in failed.
    """
    from core.dates import _run
    return _run.run_score_step(ctx, session_id, limit)
