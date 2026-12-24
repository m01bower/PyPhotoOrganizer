"""C5 Archive writer: the contract.

What: the photos waiting for approval when Review before archive is on
(listing them, approving them into the archive, rejecting them to the delete
vault), the archive file name template, and the Rename archive files utility.
Filing itself (step 10: copying into the date folders, folder-tree albums,
removing originals after a Move, refiling after a date fix) runs inside the
import job and other modules' work and has no contract of its own.
Why: with review on, nothing reaches the archive until the operator approves
it; and archive file names follow one template the operator chooses (Spec 3,
Steps 8 and 10, Date-based file names, Rename archive files; Spec 7, Waiting
for approval, Utilities; D-31).
Outcome: the Waiting for approval window and the file name settings and
utility call these functions; approving and rejecting run as jobs.

Rules every function here follows:
- Photos waiting for approval already have a photo_id (D-01) and stage
  'queued'. They sit in the import staging area (_Import/<session>/) on the
  disk being filled, in the date-folder layout.
- Approving moves each photo within its disk into its date folder (renamed by
  the template while Date-based file names is on), creates its archive record
  and closes its staging row (Approved, then Archived). Rejecting gives it the
  red X and moves it to the delete vault (staging status Rejected).
- Approve and reject are jobs, with a BatchResult in the job result: a photo
  not found is NOT_FOUND, one no longer waiting is CONFLICT; one bad photo
  never stops the rest. Approving keeps no automatic approval: only the IDs
  given are approved.
- Folders: year/month/day; a month-only date goes in YYYY/MM/00, a year-only
  one in YYYY/00/00, no date in 0000/00/00.
- File names: the template's unknown parts are 00; a clash gets -1, -2; the
  extension is kept (lower case); the original name stays in the database;
  a rename keeps the photo ID and hashes and is recorded through the audit route.
- The template applies at import and on a date fix only while Date-based file
  names (feature date_names) is on. Rename archive files ignores the switch:
  it is a utility and always available. Album copies are untouched until
  their album is rebuilt. The migration never renames.
- Owners (CC-004, D-39): filing gives a photo its source's owner
  (SourceDirectories.owner_id into PhotoIds.owner_id); set_photo_owner
  changes it later. At its finish step the archive also records import
  places (places.run_record_import_places) and, when the after-import
  setting is on and review is off, finds similar photos
  (similar.start_find_similar with scope 'photos'). After a refile it closes
  the review (review.run_set_review_status, 'Reorganized').
- Revisions (CC-004): a new file for an archived photo goes in through
  run_add_revision only; the file it replaces moves to the Prior Revision
  Archive and stays linked (UniquePhotos.revised_photo).

Phase 1 contract, frozen by the operator. Builders replace the bodies;
signatures, shapes and error codes change only through CONTRACT_CHANGES.md.
"""
from __future__ import annotations

from typing import Literal, TypedDict

from core.contracts.context import RequestContext
from core.contracts.shapes import JobId, Page, PersonId, PhotoId, PhotoSummary, RootId, SessionId
from core.shared import live, runtime
from core.shared.runtime import contract
from core.contracts.shapes import StepProgress  # CC-001
from core.contracts.shapes import BatchResult
from core.archive import _filing, _names, _revisions, _waiting
from core.archive import _files  # CC-056


class WaitingImport(TypedDict):
    """An import with photos waiting for approval (a tab in the Waiting for approval window)."""
    session_id: SessionId
    started: str                   # ISO 8601
    source_name: str | None        # the card or device, as the import recorded it
    waiting: int


class WaitingPhoto(TypedDict):
    """A photo waiting for approval, with where it will go."""
    photo: PhotoSummary            # stage 'queued'
    date_folder: str               # the folder it will be filed in: "2019/06/14", "1987/08/00", "0000/00/00"
    new_file_name: str             # its name in the archive
    reason: str | None             # why it needs a look ("dates disagree", "no date") or None
    has_similar: bool              # has similar shots: Approve all Good leaves it out until one is picked
    staged_in: str                 # the staging folder its copy waits in, on its disk: "_Import/2024-07-01_090000" (CC-008)
    album: str | None              # the folder-tree album it joins: "Grandma's albums › Tuscany 1982" (CC-008)


class BackToWaiting(TypedDict):
    """What run_back_to_waiting did (CC-088)."""
    waiting: bool                  # the photo waits for approval again
    red_x: bool                    # it had the red X before it was rejected: it keeps it


class FilenameTemplate(TypedDict):
    template: str                  # "{year}-{month}-{day}-{hour}{minute}{second}"
    placeholders: list[str]        # the placeholders a template may use


class NamePreview(TypedDict):
    photo_id: PhotoId
    old_name: str
    new_name: str


RevisionReason = Literal["check_in", "apply_rotations", "replace_copy", "metadata_upgrade", "edited_version"]
"""Why a photo gets a new file (UniquePhotos.revision_reason): a checked-in file (L5), turns and
straightening written into the pixels (C12), a better copy chosen by the merge (C4), a copy
with a better date taken by a metadata upgrade (C4, CC-007), or the phone's or Mylio's edited
picture of the same photo (L5, CC-093: an edit is a version, never a photo of its own)."""


class ArchiveMove(TypedDict):
    """One pure folder move for run_move_archive_files: the photo's file keeps its name and its disk."""
    photo_id: PhotoId
    folder: str                    # the new folder, relative to the photo's archive root: "2019/06/14"


CopyPlace = Literal["archive", "vault", "waiting"]
"""Where a photo's copy is (CC-056): in the archive, in the delete vault, or waiting for approval in staging."""


class PhotoFile(TypedDict):
    """One file of a photo on this computer, for opening it in the system viewer (CC-056).

    Paths here are for the desktop app's Open and Show in folder only; they are never stored."""
    path: str | None               # the full path on this computer; None when there is no record of it, or
                                   # this computer does not know where its disk is
    folder: str | None             # the folder it is (or was) in, for "no longer at ..."
    exists: bool                   # a regular file is there now
    root: str | None               # the copy's disk folder (archive, vault or staging root) it must lie inside;
                                   # None for the original
    disk_name: str | None          # the copy's disk as the operator named it; None for the original


class PhotoFiles(TypedDict):
    """A photo's original (where it was imported from) and its copy in the archive or delete vault (CC-056)."""
    photo_id: PhotoId
    original: PhotoFile
    copy: PhotoFile
    copy_place: CopyPlace


class RenamePreview(TypedDict):
    """What Rename archive files would do."""
    files_to_rename: int
    files_unchanged: int
    sample: list[NamePreview]      # up to 20


@contract
def list_waiting_imports(ctx: RequestContext, cursor: str | None = None,
                         page_size: int | None = None) -> Page[WaitingImport]:
    """Imports that still have photos waiting for approval, oldest first.

    Why: the Waiting for approval window has a tab for each.
    Errors: INVALID_INPUT (bad cursor or page size).
    """
    return _waiting.list_imports(cursor, page_size)


@contract
def list_waiting_photos(ctx: RequestContext, session_id: SessionId, cursor: str | None = None,
                        page_size: int | None = None) -> Page[WaitingPhoto]:
    """The photos of one import still waiting for approval, in date-folder order.

    Why: the By date view groups them by the folder they will go into, with
    their date level and reason (similar shots and copies views come from C2).
    Errors: NOT_FOUND (no such import), INVALID_INPUT (bad cursor or page size).
    """
    return _waiting.list_photos(session_id, cursor, page_size)


@contract
def approve_waiting_photos(ctx: RequestContext, photo_ids: list[PhotoId]) -> JobId:
    """Approve photos waiting for approval: file them into the archive (key A, Approve all Good).

    Outcome: a job that moves each photo into its date folder on the same
    disk, under its archive name, and records it as archived. Its result is a
    BatchResult counting a Live Photo as one (CC-085); per photo NOT_FOUND, CONFLICT (no longer waiting) or
    EXTERNAL_FAILED (the disk failed) in failed.
    Errors: INVALID_INPUT (empty list, more than 10,000 IDs).
    """
    ids = live.with_motion(runtime.db().connection(), photo_ids)[0]     # a Live Photo's clip goes with it (CC-075)
    return _waiting.submit(ctx, ids, approve=True)


@contract
def reject_waiting_photos(ctx: RequestContext, photo_ids: list[PhotoId]) -> JobId:
    """Reject photos waiting for approval: they get the red X and go to the delete vault (key D).

    Outcome: a job like approve_waiting_photos; rejected photos can be restored
    from the vault until it is purged.
    Errors: INVALID_INPUT (empty list, more than 10,000 IDs).
    """
    ids = live.with_motion(runtime.db().connection(), photo_ids)[0]     # a Live Photo's clip goes with it (CC-075)
    return _waiting.submit(ctx, ids, approve=False)


@contract
def get_filename_template(ctx: RequestContext) -> FilenameTemplate:
    """The archive file name template and the placeholders it may use."""
    return _names.get_template()


@contract
def set_filename_template(ctx: RequestContext, template: str) -> FilenameTemplate:
    """Change the archive file name template.

    Outcome: new imports and date fixes use it (while Date-based file names is
    on); files already in the archive keep their names until Rename archive
    files is run.
    Errors: INVALID_INPUT (empty, unknown placeholder, unbalanced braces, no
    placeholder at all, a character not allowed in file names).
    """
    return _names.set_template(ctx, template)


@contract
def preview_filename_template(ctx: RequestContext, template: str,
                              photo_ids: list[PhotoId] | None = None) -> list[NamePreview]:
    """Sample names a template would give, before saving it: up to 20 photos, the given ones or a mix.

    Errors: INVALID_INPUT (as set_filename_template; more than 20 IDs); unknown
    photos are left out.
    """
    return _names.preview_template(template, photo_ids)


@contract
def preview_rename_archive_files(ctx: RequestContext) -> RenamePreview:
    """How many archive files Rename archive files would rename to the current template, with a sample."""
    return _names.preview_rename()


@contract
def start_rename_archive_files(ctx: RequestContext) -> JobId:
    """Rename every archive file to the current template (Rename archive files utility).

    Outcome: a pausable, resumable job that renames in batches, updating each
    relative path and recording each rename; its result is a BatchResult
    (changed = files renamed).
    Errors: CONFLICT (a rename run is already going).
    """
    return _names.start_rename(ctx)


@contract
def set_photo_owner(ctx: RequestContext, photo_ids: list[PhotoId], person_id: PersonId) -> BatchResult:
    """Say whose photos these are, for photos already in the archive or waiting for approval (CC-004).

    Why: a source's owner applies from the next import on; photos imported
    before, or a mixed card, are put right here (D-39).
    Outcome: each photo's owner (PhotoIds.owner_id) is the person, recorded
    through the audit route as one Undo step; photos that already had that
    owner count as neither changed nor failed.
    Errors: INVALID_INPUT (empty list, more than 10,000 photos), NOT_FOUND (no
    such person); per photo NOT_FOUND (unknown, or in the delete vault) in failed.
    """
    return live.follow(runtime.db().connection(), photo_ids,              # and a Live Photo's clip (CC-075)
                       lambda ids: _revisions.set_photo_owner(ctx, ids, person_id))


@contract
def get_photo_files(ctx: RequestContext, photo_id: PhotoId) -> PhotoFiles:
    """Where a photo's original and its archive (or delete vault) copy are on this computer (CC-056).

    Why: the operator opens the files in the system viewer "just to check things" (the desktop app's
    Open original, Show original in folder, Open archive copy, Show archive copy in folder).
    Outcome: read only; nothing is written, moved or locked. The original is the file the photo was
    imported from (its import source's disk and path when this computer knows that disk, else the
    recorded path, which is history); the copy is the photo's current file in the archive, in the
    delete vault while it is there, or in the staging folder while it waits for approval. `exists`
    says whether a regular file is there now.
    Errors: NOT_FOUND (no such photo, or it was erased from the delete vault).
    """
    return _files.photo_files(ctx, photo_id)


# --- Engine-only functions (CC-001) -----------------------------------------
# Called by other engine modules, never by screens: C17 does not publish run_
# functions. Import steps work on one session in batches of `limit` files:
# they take files whose ImportStaging.step is the step before theirs, and set
# it to their own, so a step can be called again after a restart and simply
# continues. The import job (C1) calls each step until remaining is 0.


@contract
def run_file_step(ctx: RequestContext, session_id: SessionId, limit: int = 100) -> StepProgress:
    """Steps 8 and 10: file each 'merged' kept copy: review off, into its date folder (UniquePhotos, PhotoFields, PhotoFolders, UnreliableDates when it needs a look; Archived); review on, into staging (Queued). Copy or Move: originals are never touched here. Sets step 'filed'.

    Engine-only (CC-001). Errors: NOT_FOUND (session or photo); per file failures in failed.
    """
    return _filing.file_step(ctx, session_id, limit)


@contract
def run_finish_step(ctx: RequestContext, session_id: SessionId) -> StepProgress:
    """End of import: the folder-tree album (through C9), Move's deletion of originals (only those whose archive copy was read back and matched, and only after every file is done), session totals and its one audit entry.

    Engine-only (CC-001). Errors: NOT_FOUND (session or photo); per file failures in failed.
    """
    return _filing.finish_step(ctx, session_id)


@contract
def run_reread_step(ctx: RequestContext, session_id: SessionId, limit: int = 100) -> StepProgress:
    """For files read again where they are in the archive (a migration from 2.x, CC-014): each 'scored' file whose file_hash is in UniquePhotos fills its photo's empty PhotoFields from what was read; the photo's current version also sets its date score, level and precision. A photo that needs a look by filing's rule (level 2 or worse, no date found, before 1900) gets a Pending UnreliableDates row as filing makes one, and so does a photo whose scored date differs from the date it is filed under (flag_reason "filed under a different date", review level at least 2); a Pending row it already has takes the new score and suggestion instead. A photo whose date the operator corrected or accepted keeps its date, score and review rows. No file is read, moved or changed. Sets step 'filed', status Archived.

    Engine-only. Errors: NOT_FOUND (session); per file failures in failed (NOT_FOUND: the file is not in the archive).
    """
    from core.archive import _reread
    return _reread.reread_step(ctx, session_id, limit)


@contract
def run_back_to_waiting(ctx: RequestContext, photo_id: PhotoId) -> BackToWaiting:
    """Put a rejected photo back in Waiting for approval, once its file is back in the import staging area
    (the delete vault calls this while it brings the photo back, CC-088).

    Why: Undo of a rejection must never put a photo nobody approved into the archive.
    Outcome: waiting True: the archive record the rejection made is gone, the photo waits in its import again
    with its date, tags and marks as they were, and the history records it. waiting False: the photo was not
    rejected from an import; nothing was changed. Joins the caller's transaction.
    Engine-only.
    """
    return _waiting.back_to_waiting(ctx, photo_id)


@contract
def run_refile_photos(ctx: RequestContext, photo_ids: list[PhotoId]) -> BatchResult:
    """Move archived photos whose approved date changed to their new date folder, renamed if Date-based file names is on (C11 calls this after a date decision).

    Engine-only (CC-001). Errors: NOT_FOUND (session or photo); per file failures in failed.
    """
    return _names.refile(ctx, photo_ids)


@contract
def run_replace_waiting_file(ctx: RequestContext, photo_id: PhotoId, copy_id: int) -> None:
    """Another copy of a photo still waiting for approval becomes the copy that waits (merge's set_kept_copy,
    CC-004 item 19, CC-094). Engine-only. Errors: NOT_FOUND (copy), CONFLICT (no longer waiting, original gone)."""
    from core.archive import _filing
    _filing.replace_waiting_file(ctx, photo_id, copy_id)


@contract
def run_add_revision(ctx: RequestContext, photo_id: PhotoId, root_id: RootId, relative_path: str,
                     reason: RevisionReason) -> str:
    """Put a new file in place for an archived photo; the old one moves to the Prior Revision Archive (CC-004).

    Why: check-in (L5), Apply rotations and straighten (C12) and merge's
    replace-a-file (C4) all change an archive file, and only the archive
    writer moves archive files.
    Outcome: the file at root_id/relative_path is copied, read back and
    checked into the photo's archive folder under its current name; the file
    it replaces moves to the Prior Revision Archive; a new UniquePhotos row
    links to the old one (revised_photo, revision_reason) and keeps the
    photo ID; the thumbnail version goes up. The given file is left where it
    was. Returns the new file_hash; a file identical to the current one
    changes nothing and returns the current hash.
    Engine-only. Errors: NOT_FOUND (photo, root or file), CONFLICT (the photo
    is waiting for approval or in the delete vault), INVALID_INPUT (a
    relative_path that is absolute or has '..'), PRECONDITION_FAILED (a disk
    with no location on this machine), EXTERNAL_FAILED (the copy did not read
    back the same).
    """
    return _revisions.add_revision(ctx, photo_id, root_id, relative_path, reason)


@contract
def run_move_archive_files(ctx: RequestContext, moves: list[ArchiveMove]) -> BatchResult:
    """Move archive files to other folders on the same disk, keeping their names (CC-004).

    Why: storage's undo of Move into standard layout (L7) puts files back
    where they were, without the renaming a refile would do.
    Outcome: each file moves, its relative path is updated and the move is
    recorded through the audit route (FileRenameHistory too); a file already
    in that folder counts as neither changed nor failed.
    Engine-only. Errors: INVALID_INPUT (empty list); per photo NOT_FOUND,
    INVALID_INPUT (an absolute folder or one with '..'), CONFLICT (another
    file already has that name there) in failed.
    """
    return _revisions.move_files(ctx, moves)

