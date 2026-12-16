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

Phase 1 contract, frozen by the operator. Builders replace the bodies;
signatures, shapes and error codes change only through CONTRACT_CHANGES.md.
"""
from __future__ import annotations

from typing import TypedDict

from core.contracts.context import RequestContext
from core.contracts.shapes import JobId, Page, PhotoId, PhotoSummary, SessionId
from core.shared.runtime import contract
from core.contracts.shapes import StepProgress  # CC-001
from core.contracts.shapes import BatchResult
from core.archive import _filing, _names, _waiting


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


class FilenameTemplate(TypedDict):
    template: str                  # "{year}-{month}-{day}-{hour}{minute}{second}"
    placeholders: list[str]        # the placeholders a template may use


class NamePreview(TypedDict):
    photo_id: PhotoId
    old_name: str
    new_name: str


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
    BatchResult; per photo NOT_FOUND, CONFLICT (no longer waiting) or
    EXTERNAL_FAILED (the disk failed) in failed.
    Errors: INVALID_INPUT (empty list, more than 10,000 IDs).
    """
    return _waiting.submit(ctx, photo_ids, approve=True)


@contract
def reject_waiting_photos(ctx: RequestContext, photo_ids: list[PhotoId]) -> JobId:
    """Reject photos waiting for approval: they get the red X and go to the delete vault (key D).

    Outcome: a job like approve_waiting_photos; rejected photos can be restored
    from the vault until it is purged.
    Errors: INVALID_INPUT (empty list, more than 10,000 IDs).
    """
    return _waiting.submit(ctx, photo_ids, approve=False)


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
def run_refile_photos(ctx: RequestContext, photo_ids: list[PhotoId]) -> BatchResult:
    """Move archived photos whose approved date changed to their new date folder, renamed if Date-based file names is on (C11 calls this after a date decision).

    Engine-only (CC-001). Errors: NOT_FOUND (session or photo); per file failures in failed.
    """
    return _names.refile(ctx, photo_ids)
