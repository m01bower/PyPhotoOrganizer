"""C4 Copy choice and metadata merge: the contract.

What: which copy of a photo is kept, the merge view that shows what keeping
one photo does to its details (for a duplicate group, a similar-photo group
or a file against its sidecar), finishing and undoing a merge, settling many
duplicate groups at once, the duplicate rules, the record of every merge
decision, and the metadata upgrades of archived photos.
Why: keeping one copy must never quietly lose what the others held, and the
operator decides only the real differences (Spec 3, Step 6, Metadata merge,
Sidecar conflicts at import; Spec 7, Compare copies, Settling duplicates
together, Duplicate rules).
Outcome: one merge component behind every compare view and the Duplicates
list; the automatic merge at import (step 6) runs inside the import job and
is not called from screens.

Rules every function here follows:
- The merge is core and always on, with fixed comparisons in Python and no AI.
  Only views of similar-photo groups need the similar_photos feature.
- Gaps fill themselves (a blank takes the filled value; the same value in
  another form matches; the longer of a shortened text wins; tags and albums
  are added together; a favourite on any copy makes the kept photo a
  favourite; the more precise of nearby GPS positions wins; housekeeping
  fields are ignored). MetadataDate never picks a winner.
- Every real difference is the operator's: no value is ever preselected, and
  finishing is refused until each one is chosen. The duplicate rules may
  settle stars (keep highest) and captions (keep longest); dates and places
  that differ always need the operator.
- The original folder is never overwritten: the kept photo keeps its own and
  every other copy's folder is added as "Also found in". Per-file fields
  (pixel size, colour profile, rotation, embedded preview) and maker notes are
  never copied. For similar photos, each keeps its own date, time and camera,
  and single-shot settings are never copied.
- Every photo is shown before any is chosen. Nothing changes until the merge
  is finished; finishing is one action with one Undo, and photos not kept go
  to the delete vault, restorable, with all their details kept on record.
- Similar groups and groups that need the operator are never settled in bulk;
  nothing is settled at import or by itself.
- The suggested keep (the largest copy, the sharpest similar photo) is shown,
  never chosen for the operator.
- Values cross as display text; a source is an opaque key such as "photo:12"
  or "sidecar:5".

Phase 1 contract, frozen by the operator. Builders replace the bodies;
signatures, shapes and error codes change only through CONTRACT_CHANGES.md.
"""
from __future__ import annotations

from typing import Literal, TypedDict

from core.contracts.context import RequestContext
from core.contracts.shapes import BatchResult, Failure, JobId, Page, PhotoId, PhotoSummary, SessionId, TakenDate
from core.shared import runtime
from core.shared.runtime import contract
from core.contracts.shapes import StepProgress  # CC-001
from core.merge import _copies, _imported, _impl, _merge, _rules, _sidecar, _steps, _upgrade

MergeKind = Literal["duplicate_group", "similar_group", "sidecar_conflict"]
"""What a merge view is opened on. Its target_id is the group ID for the two group kinds and the
photo ID for a sidecar conflict."""

DuplicateListKind = Literal["nothing_to_choose", "needs_operator"]
KeepRule = Literal["largest", "best_quality", "camera_date", "most_details", "preferred_folder", "sharpest",
                   "operator"]
SameStep = Literal["exact", "normal", "loose"]


class FieldValue(TypedDict):
    source: str                  # "photo:12", "sidecar:5"
    value: str | None            # display text; None shows as "Blank"


class MergeColumn(TypedDict):
    """One photo (or the sidecar) in the compare view, lettered A, B, C."""
    source: str
    letter: str
    photo: PhotoSummary | None   # None for a sidecar
    width: int | None
    height: int | None
    file_bytes: int | None
    sharpness: float | None
    original_folder: str | None  # history only


class DetailRow(TypedDict):
    """One detail under every photo, in the same fixed order for each (date taken, place, stars,
    favourite, tags, caption, albums, camera, size, original folder)."""
    field: str
    label: str
    values: list[FieldValue]     # one per column, in column order
    differs: bool


class FilledIn(TypedDict):
    field: str
    label: str
    value: str
    source: str


class Difference(TypedDict):
    """A real difference: the operator must choose; nothing is chosen in advance."""
    field: str
    label: str
    options: list[FieldValue]
    chosen: str | None           # the source chosen so far (preview_merge), else None


class CameFrom(TypedDict):
    kept_folder: str | None
    added_folders: list[str]     # shown as "Also found in"


class OtherDetail(TypedDict):
    field: str
    value: str | None
    outcome: Literal["filled_in", "staying", "blank_everywhere", "not_copied", "kept_on_record"]


class OtherDetails(TypedDict):
    """'N other details checked': every remaining field, counted by what happens to it."""
    filled_in: int
    staying: int
    blank_everywhere: int
    not_copied: int
    kept_on_record: int
    fields: list[OtherDetail]


class PoorerPicture(TypedDict):
    kept_photo_id: PhotoId
    better_photo_id: PhotoId
    reason: Literal["smaller", "less_sharp"]


class MergeView(TypedDict):
    """What keeping the chosen photos will do, before anything changes."""
    kind: MergeKind
    target_id: int
    columns: list[MergeColumn]
    suggestion: str | None       # source of the suggested keep; never chosen for the operator
    kept_photo_ids: list[PhotoId]
    to_vault: list[PhotoId]      # go to the delete vault, restorable, details kept on record
    rows: list[DetailRow]
    filled_in: list[FilledIn]    # blank in the kept photo, filled from another
    still_blank: list[str]       # labels no copy has
    differences: list[Difference]
    came_from: CameFrom
    other_details: OtherDetails
    poorer_picture: PoorerPicture | None
    choices_needed: int          # differences not yet chosen ("Choose 1 detail above to finish")
    can_finish: bool


class MergeResult(TypedDict):
    merge_id: int                # pass to undo_merge
    kept_photo_ids: list[PhotoId]
    sent_to_vault: list[PhotoId]
    fields_filled: int
    folders_added: int


SidecarKeep = Literal["photo", "notes_file"]
"""CC-074: which value a detail keeps when a photo and its notes file disagree."""


class SidecarField(TypedDict):
    """CC-074: one detail on which a photo and its notes file (sidecar) disagree, both values as display text."""
    field: str                   # "taken", "caption", "title", "rating", "place", "tags", ...
    label: str                   # "Date taken", "Caption"
    photo_value: str | None
    notes_value: str | None


class SidecarConflict(TypedDict):
    """CC-074: what a photo and its notes file disagree on. notes_file is the file's name only (no folder)."""
    photo_id: PhotoId
    notes_file: str | None
    fields: list[SidecarField]   # empty when nothing differs any more (settling with {} clears the issue)


class SidecarSettled(TypedDict):
    """CC-074: a settled sidecar conflict. Pass merge_id to undo_merge; left are the details still open."""
    merge_id: int
    settled: list[str]
    left: list[str]


class LostMark(TypedDict):
    """CC-089: stars or a label the file had at import and an earlier version's write removed."""
    photo_id: PhotoId
    file_name: str
    rating: str | None             # as the file had it; None: not lost
    colour_label: str | None       # as the file had it (also another program's own word); None: not lost
    written: str                   # when a write last set the file's stars and label (UTC)


class DuplicateGroupSummary(TypedDict):
    """One group in the Duplicates list, with what settling it would do."""
    group_id: int
    list_kind: DuplicateListKind
    step: SameStep               # the closest step at which the copies count as the same picture
    photos: list[PhotoSummary]
    kept_photo_id: PhotoId       # by the rules
    keep_rule: KeepRule          # which rule decided
    to_vault: list[PhotoId]
    blanks_filled: int
    folders_added: int
    differences: list[str]       # labels of the details that need the operator


class SettlePreview(TypedDict):
    groups: list[DuplicateGroupSummary]
    photos_kept: int
    blanks_filled: int
    folders_added: int
    copies_deleted: int
    failed: list[Failure]        # groups that cannot be settled together, and why


class DuplicateRules(TypedDict):
    same_picture: SameStep       # Normal (standard): also copies saved again at lower quality
    tie_order: list[Literal["best_quality", "camera_date", "most_details", "preferred_folder"]]
    preferred_folder: str | None # one of the original folders
    stars: Literal["ask", "keep_highest"]
    captions: Literal["ask", "keep_longest"]
    similar_seconds: Literal[2, 10, 60, 120, 600]


class DuplicateRulesSaved(TypedDict):
    rules: DuplicateRules
    nothing_to_choose: int       # the list counts under these rules
    needs_operator: int


class MetadataResolution(TypedDict):
    field: str
    value: str | None
    source_kind: Literal["file", "sidecar", "operator"]
    source_label: str            # "Copy from F:/Old laptop/Pictures", "IMG_4101.xmp"
    rule: Literal["fill_blank", "same_value", "longer_text", "larger_set", "favourite_any_copy", "more_precise_gps",
                  "housekeeping_ignored", "kept_photo_wins", "operator"]
    decided: str                 # ISO 8601


class CopyChoice(TypedDict):
    """One copy of a photo found at import."""
    copy_id: int
    original_folder: str         # history only
    original_filename: str
    session_id: SessionId
    kept: bool
    keep_reason: Literal["best_own_date", "most_metadata", "only_copy", "operator"] | None
    own_date_score: int | None
    width: int | None
    height: int | None
    file_bytes: int | None
    available: bool              # False when the original file can no longer be read


class UpgradeCandidate(TypedDict):
    """A better copy of an archived photo found at import (Upgrade Review)."""
    candidate_id: int
    photo: PhotoSummary
    incoming_file_name: str
    incoming_folder: str         # history only
    session_id: SessionId
    current_score: int | None
    incoming_score: int | None
    incoming_taken: TakenDate | None
    date_changes: bool


@contract
def list_duplicate_groups(ctx: RequestContext, list_kind: DuplicateListKind | None = None,
                          cursor: str | None = None, page_size: int | None = None) -> Page[DuplicateGroupSummary]:
    """Open duplicate groups (copies of the same picture) under the current duplicate rules, split
    into those with nothing to choose and those that need the operator; None gives both.

    Outcome: each group with the kept copy, the copies going to Trash and what would be filled in.
    Errors: INVALID_INPUT (unknown list kind, bad cursor or page size).
    """
    return _impl.list_duplicate_groups(list_kind, cursor, page_size)  # type: ignore[return-value]


@contract
def get_merge_view(ctx: RequestContext, kind: MergeKind, target_id: int,
                   kept_photo_ids: list[PhotoId] | None = None) -> MergeView:
    """Open the compare view on a duplicate group, a similar group or a sidecar conflict. With kept
    photos given, it shows what the merge will do to them; with None, only the photos and their details.

    A similar group is its photos still in the archive (members in the delete vault are left out), and
    it opens even when settled or kept all, so the kept photos can be compared and decided again;
    the photos already in the vault stay rejected (CC-046).

    Errors: NOT_FOUND, INVALID_INPUT (a kept photo not in the group), CONFLICT (a duplicate group
    already settled; a similar group with fewer than two photos left), NOT_AVAILABLE (similar_group
    with similar_photos off).
    """
    return _impl.merge_view(kind, target_id, kept_photo_ids, None)  # type: ignore[return-value]


@contract
def preview_merge(ctx: RequestContext, kind: MergeKind, target_id: int, kept_photo_ids: list[PhotoId],
                  choices: dict[str, str]) -> MergeView:
    """The merge view with the operator's choices so far applied (choices: field -> source).

    Outcome: nothing changes; can_finish says whether every difference is chosen.
    Errors: as get_merge_view, plus INVALID_INPUT (empty kept list, a choice for a field that is not
    a difference or a source that is not one of its options).
    """
    return _impl.preview_merge(kind, target_id, kept_photo_ids, choices)  # type: ignore[return-value]


@contract
def approve_merge(ctx: RequestContext, kind: MergeKind, target_id: int, kept_photo_ids: list[PhotoId],
                  choices: dict[str, str], link_as_edit: bool = False) -> MergeResult:
    """Finish a merge: the kept photos take the filled-in and chosen details, the others go to the
    delete vault, and the group is settled. Keeping every photo changes nothing and stops the group
    being flagged again. link_as_edit links two kept photos as original and edited version (the
    edit shows beside the original and takes its date). For a sidecar conflict the photo takes the
    chosen values and the flag is cleared.

    Outcome: one action with one Undo (merge_id); every decision is recorded in MetadataResolutions
    and through the audit route; changed details are queued for writing into the file.
    Errors: NOT_FOUND, INVALID_INPUT (as preview_merge; link_as_edit without exactly two kept
    photos), PRECONDITION_FAILED (a difference not chosen), CONFLICT (already settled, or the group
    changed since it was shown), NOT_AVAILABLE (similar_group with similar_photos off).
    """
    return _merge.approve(ctx, kind, target_id, kept_photo_ids, choices, link_as_edit)  # type: ignore[return-value]


@contract
def get_sidecar_conflict(ctx: RequestContext, photo_id: PhotoId) -> SidecarConflict:
    """CC-074: what a photo and its notes file (the .xmp file beside it, made by programs such as Mylio or
    Lightroom) disagree on: each detail with the photo's value and the notes file's value, as read at import.

    Outcome: nothing changes; nothing is read from disk.
    Errors: NOT_FOUND, CONFLICT (the photo has no open sidecar conflict).
    """
    return _sidecar.conflict(photo_id)  # type: ignore[return-value]


@contract
def set_sidecar_choice(ctx: RequestContext, photo_id: PhotoId,
                            keep: dict[str, SidecarKeep]) -> SidecarSettled:
    """CC-074: settle some or all of a sidecar conflict, detail by detail (keep: field -> "photo" or
    "notes_file"). The photo's value keeps the photo as it is; the notes file's value goes on the photo and
    is queued for writing into its file. Nothing else is filled in (unlike approve_merge). When every
    detail that disagrees is settled the issue is cleared; {} clears an issue with nothing left to choose.

    Outcome: one action with one Undo (undo_merge(merge_id)); each choice is recorded in
    MetadataResolutions (rule operator) and through the audit route.
    Errors: NOT_FOUND, CONFLICT (no open sidecar conflict), INVALID_INPUT (a field that does not
    disagree, a value other than photo or notes_file, nothing chosen while details still disagree).
    """
    return _sidecar.settle(ctx, photo_id, keep)  # type: ignore[return-value]


@contract
def list_lost_marks(ctx: RequestContext) -> list[LostMark]:
    """Photos whose stars or colour label an earlier version took out of their file (CC-089): the file had them at
    import, nobody took them off, and a later write for another change removed them. Only reads: the import's
    record of each file, the change history and the files as they are now; a file that cannot be read is left out.

    Outcome: what each file had, so it can be given back with set_rating and set_colour_label (one Undo), as the
    person decides. Nothing is repaired on its own.
    """
    return _imported.lost_marks()  # type: ignore[return-value]


@contract
def undo_merge(ctx: RequestContext, merge_id: int) -> BatchResult:
    """Undo a finished merge or a whole settle-duplicates run: every photo comes back from the vault
    and every kept photo's details are restored; the groups open again.

    Outcome: "changed" counts the photos restored or brought back.
    Errors: NOT_FOUND, CONFLICT (already undone, or a photo has been purged from the vault).
    """
    return _merge.undo(ctx, merge_id)  # type: ignore[return-value]


@contract
def preview_settle_duplicates(ctx: RequestContext, group_ids: list[int]) -> SettlePreview:
    """Show what settling the ticked groups would do, with totals: photos kept, blanks filled in,
    original folders added and copies deleted.

    Outcome: nothing changes. Groups that cannot be settled together are in failed: NOT_FOUND,
    INVALID_INPUT (a similar group), CONFLICT (needs the operator, or already settled).
    Errors: INVALID_INPUT (empty list, more than 10,000 groups).
    """
    return _merge.preview_settle(group_ids)  # type: ignore[return-value]


@contract
def start_settle_duplicates(ctx: RequestContext, group_ids: list[int]) -> JobId:
    """Settle every ticked group with nothing to choose: keep the copy the rules choose, fill in
    the blanks, add the folders and send the other copies to the delete vault.

    Outcome: a settle_duplicates job whose result is a BatchResult (groups) plus merge_id and the
    totals; the whole run is one Undo (undo_merge). Failures as preview_settle_duplicates.
    Errors: INVALID_INPUT (empty list, more than 10,000 groups).
    """
    return _impl.start_settle_duplicates(ctx, group_ids)


@contract
def get_duplicate_rules(ctx: RequestContext) -> DuplicateRules:
    """The duplicate rules in use (the standard rules until changed)."""
    return _rules.get()  # type: ignore[return-value]


@contract
def set_duplicate_rules(ctx: RequestContext, rules: DuplicateRules) -> DuplicateRulesSaved:
    """Save the duplicate rules (the whole set). The list counts change at once; nothing is settled.

    Errors: INVALID_INPUT (a missing or unknown key or value, a tie order that is not the four
    rules once each, a preferred folder that is not an original folder).
    """
    return _impl.save_rules(ctx, _rules.check(rules))  # type: ignore[return-value]


@contract
def restore_standard_duplicate_rules(ctx: RequestContext) -> DuplicateRulesSaved:
    """Back to the standard rules: Normal, best quality > camera's date > most details > preferred
    folder, ask about stars and captions, similar photos within 10 seconds."""
    return _impl.save_rules(ctx, _rules.STANDARD)  # type: ignore[return-value]


@contract
def list_metadata_resolutions(ctx: RequestContext, photo_id: PhotoId, cursor: str | None = None,
                              page_size: int | None = None) -> Page[MetadataResolution]:
    """Every merge decision for a photo, newest first: which value it took, from where, and by which rule.

    Errors: NOT_FOUND (also for photos in the vault: their record stays), INVALID_INPUT (bad cursor or page size).
    """
    return _copies.list_resolutions(photo_id, cursor, page_size)  # type: ignore[return-value]


@contract
def list_copies(ctx: RequestContext, photo_id: PhotoId) -> list[CopyChoice]:
    """Every copy of a photo found at import, the kept one first, with why it was kept
    (never more than a few dozen).

    Errors: NOT_FOUND.
    """
    return _copies.list_copies(photo_id)  # type: ignore[return-value]


@contract
def set_kept_copy(ctx: RequestContext, photo_id: PhotoId, copy_id: int) -> list[CopyChoice]:
    """Keep another copy of a photo (Copies view: "the operator can keep another").

    Outcome: the chosen copy becomes the photo's file (keep reason operator) through a metadata
    merge, the old file goes to the Prior Revision Archive, and the photo ID stays. For a photo still
    waiting for approval, the chosen copy waits in the import staging area in place of the other (CC-094).
    Choosing the copy already kept changes nothing.
    Errors: NOT_FOUND (photo, or a copy not of this photo), CONFLICT (the copy's original file can
    no longer be read).
    """
    return _copies.set_kept_copy(ctx, photo_id, copy_id)  # type: ignore[return-value]


@contract
def list_upgrade_candidates(ctx: RequestContext, cursor: str | None = None,
                            page_size: int | None = None) -> Page[UpgradeCandidate]:
    """Better copies of archived photos found at import, waiting for Upgrade Review.

    Errors: INVALID_INPUT (bad cursor or page size).
    """
    return _copies.list_upgrade_candidates(cursor, page_size)  # type: ignore[return-value]


@contract
def start_metadata_upgrades(ctx: RequestContext, candidate_ids: list[int]) -> JobId:
    """Replace archived photos with their better copies (today's upgrade path): the old file goes to
    the Prior Revision Archive, the photo ID stays, and the change is in MetadataUpgradeHistory.
    Photos whose date the operator corrected are never replaced.

    Outcome: a metadata_upgrade job; unknown candidates are NOT_FOUND and protected photos CONFLICT
    in its failed list.
    Errors: INVALID_INPUT (empty list).
    """
    _impl.check_candidates(candidate_ids)
    _upgrade.register()
    return runtime.jobs().submit(ctx, _upgrade.JOB_TYPE, {"candidate_ids": list(dict.fromkeys(candidate_ids))})


# --- Engine-only functions (CC-001) -----------------------------------------
# Called by other engine modules, never by screens: C17 does not publish run_
# functions. Import steps work on one session in batches of `limit` files:
# they take files whose ImportStaging.step is the step before theirs, and set
# it to their own, so a step can be called again after a restart and simply
# continues. The import job (C1) calls each step until remaining is 0.


@contract
def run_choose_step(ctx: RequestContext, session_id: SessionId, limit: int = 100) -> StepProgress:
    """Step 6: choose the kept copy of each 'scored' group (is_kept, keep_reason; the rest NotKept), setting step 'chosen'.

    Engine-only (CC-001). Errors: NOT_FOUND (session or photo); per file failures in failed.
    """
    return _steps.run_choose_step(ctx, session_id, limit)


@contract
def run_merge_step(ctx: RequestContext, session_id: SessionId, limit: int = 100) -> StepProgress:
    """Step 7: merge metadata from the group's other copies and sidecars into the kept copy (MetadataResolutions; real differences flagged), setting step 'merged'.

    Engine-only (CC-001). Errors: NOT_FOUND (session or photo); per file failures in failed.
    """
    return _steps.run_merge_step(ctx, session_id, limit)
