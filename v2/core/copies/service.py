"""C2 Filter, hash and copy groups: the contract.

What: the photo filter's settings (with the camera override), the copy groups
an import forms (which copy is kept and why), the similar shots found in an
import waiting for approval, and importing a filtered file anyway.
Why: Spec 3 steps 3 and 4 filter out icons and thumbnails and group every copy
of a photo instead of skipping it; the Import window's Copies and Similar shots
views and Import history's Import anyway (today's override skip) show and act
on that work (Spec 7, Waiting for approval, Import history).
Outcome: the operator sees every copy found, which one went forward and why,
and can bring back a file the filter left out.

Rules every function here follows:
- Filtering and hashing are steps of the import job (C1, D-31); they have no
  functions here. Only what screens and other modules call is listed.
- A copy group is named by its photo_id: the group gets a photo ID when it is
  formed, and a copy of a photo already in the archive takes that photo's ID
  (D-01). Copies are files (file_id, an ImportStaging row).
- Group key: the archived photo's file hash when it is already archived (or,
  CC-080, when its birth certificate names this library and an archived photo:
  an exported copy is never a new photo); otherwise the content hash shared
  by copies in this import; otherwise the file's own hash. Identical files and identical pixels form one group;
  different pixels never do (they may be similar shots).
- Choosing another kept copy (Keep this one instead) belongs to C4, Copy choice
  and metadata merge (set_kept_copy); here groups are only listed.
- Settling similar shots (Keep only the sharpest, Keep all) belongs to the
  approval of waiting photos (C5) and L4 Similar photos; here they are only
  listed. Similar shots are grouped at import only for imports with review
  on, and need the similar_photos feature (NOT_AVAILABLE when off).
- Camera override: with camera_overrides_size on, a file with an EXIF Make or
  Model skips the name-pattern, minimum size, minimum dimension and
  small-square checks (and is never asked about as small); the maximum
  dimension and require-EXIF checks still apply. Videos never go through the
  filter.
- Sizes (CC-101): a picture is turned before it is measured, so its long side
  decides: under min_long_side (400) it is left out; under ask_long_side (800)
  it is imported and asked about in Needs review (PhotoIssues 'small_picture',
  C2's own kind; set_small_pictures_kept answers "keep").
- Settings: setting a value it already has is not a change.

Phase 1 contract, frozen by the operator. Builders replace the bodies;
signatures, shapes and error codes change only through CONTRACT_CHANGES.md.
"""
from __future__ import annotations

from typing import Literal, TypedDict

from core.contracts.context import RequestContext
from core.contracts.shapes import BatchResult, JobId, Page, PhotoId, SessionId
from core.imports.service import ExportedKind, FileId, FileStatus
from core.copies import _anyway, _exported, _filter, _group, _hash, _query, _settings, _small
from core.shared import runtime
from core.shared.runtime import contract
from core.contracts.shapes import StepProgress  # CC-001

KeepReason = Literal["best_own_date", "most_metadata", "only_copy", "operator"]


class PhotoFilterSettings(TypedDict):
    """The photo filter that leaves out icons, web graphics and thumbnails (step 3)."""
    enabled: bool
    min_file_size: int               # bytes (20 KB, CC-101): smaller files are empty or broken
    min_long_side: int               # pixels (400, CC-101): a picture whose long side is shorter is left out
    ask_long_side: int               # pixels (800, CC-101): shorter, it is kept and asked about in Needs review
    max_width: int                   # pixels (50,000)
    max_height: int
    smallest_square: int             # squares smaller than this are taken for icons (400)
    require_exif: bool
    excluded_name_patterns: list[str]  # parts of a file name: "favicon", "thumb"
    camera_overrides_size: bool      # the camera override (on)


class PhotoFilterChanges(TypedDict, total=False):
    """Any of the filter settings to change; keys left out keep their value."""
    enabled: bool
    min_file_size: int
    min_long_side: int
    ask_long_side: int
    max_width: int
    max_height: int
    smallest_square: int
    require_exif: bool
    excluded_name_patterns: list[str]
    camera_overrides_size: bool


class CopyMember(TypedDict):
    """One copy of a photo, found by some import."""
    file_id: FileId
    session_id: SessionId
    file_name: str
    original_folder: str             # history only
    file_size: int | None
    status: FileStatus
    is_kept: bool
    keep_reason: KeepReason | None
    own_date_score: int | None       # the score of this copy's own evidence
    same_file: bool                  # identical file; False: identical pixels, different metadata
    exported: ExportedKind | None    # CC-080: a copy this library exported, known by its birth certificate


class CopyGroup(TypedDict):
    """Every copy of one photo, which one went forward and why (the Copies view)."""
    photo_id: PhotoId
    kept_file_id: FileId | None      # None: the archived photo was kept and no new copy went forward
    keep_reason: KeepReason | None
    why: str                         # in plain words: "Kept: its own date is best (95 against 50)"
    already_in_archive: bool         # the photo was in the archive before this import
    copy_count: int
    members: list[CopyMember]        # every copy, kept first


class ExportedCopy(TypedDict):
    """An import file that is a copy this library exported (CC-080)."""
    file_id: FileId
    photo_id: PhotoId                # the photo its birth certificate names (it is filed with it)
    kind: ExportedKind
    exported: str | None             # when the copy was written (UTC), from the certificate


class SimilarMember(TypedDict):
    photo_id: PhotoId
    file_name: str
    in_archive: bool                 # an archived photo this import's photo looks like
    closeness_bits: int              # perceptual-hash distance to the suggestion
    decision: Literal["keep", "reject", "linked_edit", "separate"] | None


class SimilarShotGroup(TypedDict):
    """A burst or near-copy found in an import waiting for approval (the Similar shots view)."""
    group_id: int
    session_id: SessionId
    suggested_photo_id: PhotoId | None  # the sharpest, a suggestion only, never chosen for the operator
    looks_like_archived: bool        # a re-sent smaller copy of an archived photo
    status: Literal["open", "settled", "kept_all"]
    members: list[SimilarMember]


@contract
def get_photo_filter_settings(ctx: RequestContext) -> PhotoFilterSettings:
    """The photo filter's settings, with the camera override (Settings, Import page)."""
    return _settings.get_settings(runtime.db())


@contract
def update_photo_filter_settings(ctx: RequestContext, changes: PhotoFilterChanges) -> PhotoFilterSettings:
    """Change some of the photo filter's settings; they apply to the next import.

    Outcome: the settings as they are now. Files already filtered stay
    Filtered; bring one back with start_import_anyway.
    Errors: INVALID_INPUT (unknown key, a negative number, a minimum above its
    maximum, an empty name pattern).
    """
    return _settings.update_settings(ctx, runtime.db(), changes)


@contract
def list_copy_groups(ctx: RequestContext, session_id: SessionId | None = None,
                     already_in_archive: bool | None = None, cursor: str | None = None,
                     page_size: int | None = None) -> Page[CopyGroup]:
    """Photos found more than once: in one import (the Copies view) or across the whole
    archive when session_id is None.

    Why: files found twice show which copy is kept and why; files already in
    the archive are listed and not imported again.
    Outcome: groups with two or more copies (with session_id: groups with a
    copy in that import, including copies of archived photos), in photo_id
    order; already_in_archive picks only one kind. Each group lists all its
    copies from every import.
    Errors: NOT_FOUND (no such session), INVALID_INPUT (bad cursor or page size).
    """
    return _query.list_copy_groups(runtime.db(), session_id, already_in_archive, cursor, page_size)


@contract
def get_copy_group(ctx: RequestContext, photo_id: PhotoId) -> CopyGroup:
    """Every copy of one photo ever found, kept first (details panel, Copies view).

    Outcome: a photo found once has one member with keep_reason "only_copy".
    Errors: NOT_FOUND.
    """
    return _query.get_copy_group(runtime.db(), photo_id)


@contract
def list_import_similar_groups(ctx: RequestContext, session_id: SessionId, cursor: str | None = None,
                               page_size: int | None = None) -> Page[SimilarShotGroup]:
    """Similar shots found in an import with review on, including photos that look like
    one already in the archive (Waiting for approval, Similar shots).

    Outcome: groups in the order taken; an import with review off has none.
    Errors: NOT_AVAILABLE (similar_photos off), NOT_FOUND (no such session),
    INVALID_INPUT (bad cursor or page size).
    """
    return _query.list_import_similar_groups(runtime.db(), session_id, cursor, page_size)


@contract
def start_import_anyway(ctx: RequestContext, session_id: SessionId, file_ids: list[FileId]) -> JobId:
    """Import files the photo filter left out (Import anyway; today's override skip).

    Why: the filter can be wrong about a small real photo; the operator
    decides.
    Outcome: the override is recorded and the import job (C1) runs steps 4 to
    10 for these files, past the filter. The job's result is a BatchResult:
    each file imported counts as changed; per file NOT_FOUND (not in this
    session) or CONFLICT (not Filtered).
    Errors: NOT_FOUND (no such session), INVALID_INPUT (empty list), CONFLICT
    (the session's import is still running).
    """
    return _anyway.start(ctx, runtime.db(), session_id, file_ids)


@contract
def set_small_pictures_kept(ctx: RequestContext, photo_ids: list[PhotoId]) -> BatchResult:
    """Keep small pictures the import asked about (CC-101): their Needs review question "Small picture" goes.

    Why: a picture whose long side is under the filter's ask_long_side (800 pixels) is imported and asked
    about (PhotoIssues 'small_picture'); to delete one instead, the usual delete flow is used.
    Outcome: each photo's question is cleared and the answer recorded (ChangeLog, field
    issue:small_picture). Per photo NOT_FOUND when it has no such question.
    Errors: INVALID_INPUT (no list, an empty list, more than 10,000 photos).
    """
    return _small.keep(ctx, runtime.db(), photo_ids)


# --- Engine-only functions (CC-001) -----------------------------------------
# Called by other engine modules, never by screens: C17 does not publish run_
# functions. Import steps work on one session in batches of `limit` files:
# they take files whose ImportStaging.step is the step before theirs, and set
# it to their own, so a step can be called again after a restart and simply
# continues. The import job (C1) calls each step until remaining is 0.


@contract
def run_filter_step(ctx: RequestContext, session_id: SessionId, limit: int = 100) -> StepProgress:
    """Step 3: check files from 'read' against the photo filter (Filtered status for icons and thumbnails; videos pass), setting step 'filtered'.

    Engine-only (CC-001). Errors: NOT_FOUND (session or photo); per file failures in failed.
    """
    return _filter.run(ctx, runtime.db(), session_id, limit)


@contract
def run_hash_step(ctx: RequestContext, session_id: SessionId, limit: int = 100) -> StepProgress:
    """Step 4a: SHA-256 and content hash (and the perceptual hash when Similar photos is on) from one read of each 'filtered' file, setting step 'hashed'.

    Engine-only (CC-001). Errors: NOT_FOUND (session or photo); per file failures in failed.
    """
    return _hash.run(ctx, runtime.db(), session_id, limit)


@contract
def run_group_step(ctx: RequestContext, session_id: SessionId, limit: int = 100) -> StepProgress:
    """Step 4b: once no file of the session is before 'hashed', form copy groups across the session and the archive, give each group its photo_id (D-01; a copy of an archived photo takes its ID), group similar shots when review is on, setting step 'grouped'.

    Engine-only (CC-001). Errors: NOT_FOUND (session or photo); per file failures in failed.
    """
    return _group.run(ctx, runtime.db(), session_id, limit)


@contract
def run_find_exported_copies(ctx: RequestContext, file_ids: list[FileId]) -> list[ExportedCopy]:
    """Which of these import files are copies this library exported, filed with the photo their birth
    certificate names (CC-080), and how each stands; files that are not are left out.

    Why: Import history, the Copies view and checkout.approve_new_version tell an exported copy from
    an ordinary copy of an archived photo, and offer an edited one as a new version.
    Engine-only. Errors: none (unknown files are left out).
    """
    return list(_exported.find(runtime.db().connection(), list(file_ids)).values())  # type: ignore[arg-type]
