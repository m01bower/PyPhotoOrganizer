"""L4 Similar photos: the contract.

What: finding photos that look nearly the same (bursts, format conversions,
resized or recompressed copies, the same photo under another date), the
similar groups (stacks) they form, and the similar-photo settings.
Why: today's app finds only exact duplicates; ten burst shots are ten
unrelated photos. Version 2 groups them so the operator can pick the keepers
(Spec 3, Similar photos: bursts and near-duplicates; SD-11).
Outcome: one find_similar function serves both the time-window grouping and
the whole-library search; stacks show in Photo Review with each photo's
closeness and a suggested pick.

Rules every function here follows:
- Every function needs the similar_photos feature (NOT_AVAILABLE when off).
  The groups are kept when it is off; with it off no grouping runs after
  import.
- Never automatic: similar groups are never merged or deleted by the app,
  and the suggested pick (the sharpest, a plain calculation with no AI) is
  never chosen for the operator.
- Decisions (keep, reject to the delete vault, keep both linked as an edit,
  keep both separate, keep all) are made in the compare view and saved by
  the metadata merge (core.merge, C4) as one action with one Undo. Similar
  groups are never settled in a batch.
- Closeness is the Hamming distance in bits between perceptual hashes (64-bit
  pHash): 0 is identical; groups hold photos within similar_threshold bits.
- The time window and the threshold are settings; the time-window grouping
  links shots taken within the window, and the whole-library search ignores
  dates.

Phase 1 contract, frozen by the operator. Builders replace the bodies;
signatures, shapes and error codes change only through CONTRACT_CHANGES.md.
"""
from __future__ import annotations

from typing import Literal, TypedDict

from core.contracts.context import RequestContext
from core.contracts.shapes import JobId, Page, PhotoId, PhotoSummary
from core.shared.runtime import contract
from core.filters.service import Filter
from core.similar import _common, _filter, _find, _groups, _search, _settings

GroupStatus = Literal["open", "settled", "kept_all"]
Decision = Literal["keep", "reject", "linked_edit", "separate"]


class SimilarFacts(TypedDict):
    """What the Similar photos window shows under each photo (CC-100); the date and time are photo.taken."""
    has_time: bool               # False: a date with no time of day
    camera: str | None           # make and model, as the camera wrote them
    place: str | None            # the approved place's name (city, region, country), else None


class SimilarPhoto(TypedDict):
    photo: PhotoSummary
    closeness_bits: int          # Hamming distance to the photo searched from
    facts: SimilarFacts
    why_not_stacked: str | None  # plain words; None when it is in a stack with the photo searched from


class SimilarGroup(TypedDict):
    """One stack, as the grid's badge and the stack list show it."""
    group_id: int
    pick_photo_id: PhotoId | None   # the suggested pick; only a suggestion
    status: GroupStatus
    count: int
    first_taken: str | None


class SimilarMember(TypedDict):
    photo: PhotoSummary
    closeness_bits: int          # Hamming distance to the suggested pick
    decision: Decision | None    # set by the merge (C4); None while undecided
    facts: SimilarFacts


class SimilarGroupDetail(SimilarGroup):
    """A stack with its members, closest to the pick first."""
    members: list[SimilarMember]


class SimilarSettings(TypedDict):
    on_import: bool              # "Find similar photos after import"
    time_window_seconds: Literal[2, 10, 60, 120, 600]
    threshold_bits: int          # 0 to 64: the most bits two hashes may differ by


class SimilarSettingsChange(TypedDict, total=False):
    """Any subset of SimilarSettings; keys left out are not changed."""
    on_import: bool
    time_window_seconds: Literal[2, 10, 60, 120, 600]
    threshold_bits: int


@contract
def find_similar(ctx: RequestContext, photo_id: PhotoId,
                 scope: Literal["time_window", "whole_library"] = "time_window",
                 cursor: str | None = None, page_size: int | None = None,
                 filter: Filter | None = None) -> Page[SimilarPhoto]:
    """Photos that look like one photo: shots taken within the time window, or the whole library.

    Why: the time window finds bursts and format conversions; the whole
    library finds the same photo under another date (a WhatsApp copy, a print
    scan, a copy with a wrong date). One function serves both (SD-11).
    Outcome: photos within the threshold, closest first; the photo itself is
    left out. A photo with no perceptual hash yet gives an empty page. The time
    window also reaches the photos already stacked with it (a burst links shot
    by shot, so a stack can be longer than one window). A photo with a date but
    no time of day finds, in the time window, the photos of the same day that
    are near copies (min(threshold, 6) bits, CC-100), and a timed photo finds
    the date-only near copies of its day. Photos in the delete vault are left
    out. Each photo comes with its facts (time or not, camera, approved place)
    and, when it is not stacked with the photo searched from, why not in plain
    words (CC-100). With a filter (the window's filter bar, CC-102) only the
    photos it finds are listed; the photo searched from need not match it.
    Errors: NOT_FOUND (unknown photo), INVALID_INPUT (unknown scope, bad cursor
    or page size, a bad filter), NOT_AVAILABLE (similar_photos off, a rule of a
    switched-off feature).
    """
    _common.on()
    keep = None if _filter.is_empty(filter) else (lambda ids: _filter.matching(ctx, filter, ids))
    return _search.find(photo_id, scope, cursor, page_size, keep)  # type: ignore[return-value]


@contract
def create_similar_stack(ctx: RequestContext, photo_ids: list[PhotoId]) -> SimilarGroup:
    """Stack photos the person chose in Look-alikes ("Stack these", CC-100).

    Why: the app missed them (no time of day, too far apart, less alike than
    the setting) and the person can see they belong together.
    Outcome: the photos join the open stack one of them is already in, or form
    a new open stack; the suggested pick is the sharpest, closeness is to the
    pick. Each photo added is written down as the person's correction
    (SimilarCorrections, action add, measured against the pick). Returns the stack.
    Errors: INVALID_INPUT (fewer than two photos, a photo with no perceptual
    hash yet, in the delete vault or not in the archive), CONFLICT (the photos
    are in two different open stacks), NOT_AVAILABLE (similar_photos off).
    """
    _common.on()
    return _groups.stack_photos(ctx, photo_ids)  # type: ignore[return-value]


@contract
def start_find_similar(ctx: RequestContext, scope: Literal["archive", "date_range", "photos"] = "archive",
                       date_from: str | None = None, date_to: str | None = None,
                       photo_ids: list[PhotoId] | None = None) -> JobId:
    """Group similar photos over the whole archive, a date range or a selection (the Find similar photos utility).

    Why: the utility in Archive maintenance, run when the operator chooses or
    on a schedule (L2); the import option runs the same grouping after import.
    Outcome: a job (type find_similar) that first works out any missing
    perceptual hashes, then forms or extends open groups; groups the operator
    settled or kept all are not offered again. Its result counts hashes made
    and groups found.
    Errors: INVALID_INPUT (date_range without both ISO dates or with from after
    to, photos without photo_ids, more than 10,000 IDs, dates or IDs given for
    another scope), NOT_AVAILABLE (similar_photos off).
    """
    _common.on()
    return _find.start(ctx, scope, date_from, date_to, photo_ids)


@contract
def list_similar_groups(ctx: RequestContext, status: GroupStatus | None = None, photo_id: PhotoId | None = None,
                        cursor: str | None = None, page_size: int | None = None,
                        filter: Filter | None = None) -> Page[SimilarGroup]:
    """The similar groups (stacks), oldest first; only one status, or only the group a photo is in.
    A photo a stack decision sent to the delete vault and that was brought back rejoins its stack
    undecided, and the stack is open again (CC-043). count is the stack's photos still in the
    archive (members in the delete vault are not counted), and the grid's stack flag (issue
    similar_stack) is put in step first: the photos of open stacks that still hold two (CC-046).
    With a filter (the window's filter bar, CC-102) only the stacks with at least one photo it finds;
    total counts those.

    Errors: INVALID_INPUT (bad cursor or page size, a bad filter), NOT_AVAILABLE (similar_photos off, a
    rule of a switched-off feature).
    """
    _common.on()
    _groups.keep_in_step(ctx)
    keep = None if _filter.is_empty(filter) else (lambda ids: _filter.matching(ctx, filter, ids))
    return _groups.list_groups(status, photo_id, cursor, page_size, keep)  # type: ignore[return-value]


@contract
def get_similar_group(ctx: RequestContext, group_id: int) -> SimilarGroupDetail:
    """One stack with its members, each with its closeness and decision, and the suggested pick.

    Why: the compare view opens a stack side by side; the decisions are then
    saved through the merge (C4). members still lists those in the delete vault (stage in_vault,
    decision reject); count and the compare view hold only the others (CC-046). A settled or kept-all
    stack with two or more photos left opens in compare again, so the operator can look at the
    kept ones and change their mind (merge, CC-046).
    Errors: NOT_FOUND, NOT_AVAILABLE (similar_photos off).
    """
    _common.on()
    _groups.keep_in_step(ctx)
    return _groups.get_group(group_id)  # type: ignore[return-value]


@contract
def get_similar_settings(ctx: RequestContext) -> SimilarSettings:
    """The similar-photo settings: after import, time window and threshold.

    Errors: NOT_AVAILABLE (similar_photos off).
    """
    _common.on()
    return _settings.get()


@contract
def update_similar_settings(ctx: RequestContext, changes: SimilarSettingsChange) -> SimilarSettings:
    """Change some of the similar-photo settings; keys left out stay as they are.

    Outcome: the new values apply to the next grouping; existing groups are
    kept. Returns every setting.
    Errors: INVALID_INPUT (an unknown key, a time window other than 2, 10 or
    60 seconds or 2 or 10 minutes (new libraries start at 2 minutes, CC-100), a threshold outside 0..64, on_import not a bool),
    NOT_AVAILABLE (similar_photos off).
    """
    _common.on()
    return _settings.update(ctx, changes)
