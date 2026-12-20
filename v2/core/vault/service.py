"""Delete vault: the contract.

What: the photos deleted from the archive (by Delete, Delete marked photos,
a rejection while waiting for approval, or a settled duplicate), bringing
them back, and erasing their files for good (Empty the vault, Permanently
delete selected).
Why: deleting is one click with Undo because the vault can bring photos
back; erasing frees disk space but must not break history (Spec 3, Delete
vault: purge keeps the record; Spec 7, Delete marked photos).
Outcome: one list of deleted photos, purged or not, with restore and erase.

Rules every function here follows:
- Erasing removes only the file. The DeletedFiles record, the photo's record,
  its history and import data stay, with purged_timestamp set, so history and
  import logs still make sense. The one exception is Erase and forget
  completely (CC-041, D-46), which removes the file and every record.
- A photo whose file was erased can never be restored (CONFLICT).
- Restoring puts the photo back in its date folder with its albums, tags,
  ratings and flags, and records the change through the audit route. A photo
  rejected while waiting for approval was never in the archive: it goes back
  to Waiting for approval, exactly as it was (CC-088).
- Both erase actions ask twice on screen (as today); the contract erases when
  called. Erasing is a job; restoring is a batch call.
- Batch calls never stop on one bad photo: each bad ID is returned in failed.
  A photo already in the requested state (already purged) counts as neither
  changed nor failed.
- The vault is core: no Features page switch.

Phase 1 contract, frozen by the operator. Builders replace the bodies;
signatures, shapes and error codes change only through CONTRACT_CHANGES.md.
"""
from __future__ import annotations

from typing import Literal, TypedDict

from core.contracts.context import RequestContext
from core.contracts.shapes import BatchResult, JobId, Page, PhotoId, PhotoSummary
from core.shared import live, runtime
from core.shared.runtime import contract
from core.vault import _purge, _vault


class DeletedPhoto(TypedDict):
    """One photo in the delete vault."""
    deleted_id: int              # the DeletedFiles record
    photo: PhotoSummary          # stage 'in_vault'
    deleted: str                 # ISO 8601, when it was deleted
    reason: Literal["deleted", "red_x", "rejected", "duplicate", "other"]
    file_size: int
    purged: str | None           # ISO 8601, when its file was erased; None while it can be restored


class RestoreResult(BatchResult):
    """What bringing photos back did (CC-088)."""
    waiting: int                 # of changed: photos rejected from an import, which wait for approval again


class VaultPurgePreview(TypedDict):
    """What Empty the vault would erase: files not yet purged."""
    files: int
    total_bytes: int
    oldest_deleted: str | None


@contract
def list_deleted_photos(ctx: RequestContext, purged: bool | None = None, cursor: str | None = None,
                        page_size: int | None = None) -> Page[DeletedPhoto]:
    """The photos in the delete vault, newest deletion first.

    Why: the vault window lists what can be restored or erased; purged ones
    stay listed so their history still makes sense.
    Outcome: purged None lists all, False only those still restorable, True
    only those whose file was erased.
    Errors: INVALID_INPUT (bad cursor or page size).
    """
    return _vault.list_deleted(ctx, purged, cursor, page_size)


@contract
def restore_deleted_photos(ctx: RequestContext, photo_ids: list[PhotoId],
                           keep_red_x: bool = False) -> RestoreResult:
    """Bring photos back from the delete vault.

    Why: deleting is one click with Undo; restore is how it is undone, any time
    before the vault is purged.
    Outcome: each photo is back in its date folder (on its own disk) with its
    albums, tags, ratings and flags; the red X is cleared, or with keep_red_x
    stays as it was: Undo of the delete, not Restore (CC-090). A photo rejected
    from an import waits for approval again instead, with its date, tags and
    marks as they were; waiting says how many (CC-088).
    Errors: INVALID_INPUT (empty list, more than 10,000 IDs); per photo
    NOT_FOUND (not in the vault), CONFLICT (its file was erased), EXTERNAL_FAILED
    (the disk failed) in failed.
    """
    return live.follow(runtime.db().connection(), photo_ids,     # a Live Photo's clip comes back too (CC-075)
                       lambda ids: _vault.restore(ctx, ids, keep_red_x))


@contract
def preview_purge_vault(ctx: RequestContext) -> VaultPurgePreview:
    """How many files, and how much space, Empty the vault would erase.

    Why: the first of the two confirmations shows what will go.
    """
    return _vault.preview_purge(ctx)  # type: ignore[return-value]


@contract
def start_purge_vault(ctx: RequestContext) -> JobId:
    """Empty the vault: erase every file in it that is not yet purged.

    Why: frees disk space (today's Permanently Purge Vault).
    Outcome: a job that erases each file and sets its purged_timestamp; records
    are kept. The result is a BatchResult (changed = files erased) plus
    bytes_freed; a file that could not be erased is in failed (EXTERNAL_FAILED)
    and stays restorable.
    Errors: CONFLICT (a vault purge is already running).
    """
    return _purge.start_all(ctx)


@contract
def start_purge_deleted_photos(ctx: RequestContext, photo_ids: list[PhotoId]) -> JobId:
    """Erase the files of chosen photos in the vault (today's Permanently Delete Selected).

    Outcome: a job like start_purge_vault for these photos only. In its result,
    photos already purged count as neither changed nor failed; unknown ones are
    in failed with NOT_FOUND.
    Errors: INVALID_INPUT (empty list, more than 10,000 IDs), CONFLICT (a vault
    purge is already running).
    """
    return _purge.start_selected(ctx, live.with_motion(runtime.db().connection(), photo_ids)[0])


@contract
def start_forget_deleted_photos(ctx: RequestContext, photo_ids: list[PhotoId]) -> JobId:
    """Erase and forget completely: chosen vault photos, their files erased or not (CC-041, D-46).

    Why: Erase for good keeps a record so the app knows the photo if it turns up again; the operator
    also wants to leave nothing behind.
    Outcome: a job that, per photo in one transaction, erases its vault file (if still there) and its
    prior revisions' files, then removes every record of it (its photo rows, albums, tags, marks,
    places, edits, similar groups, sidecar and import-file rows, and the history entries that name
    it), so the photo is gone from the vault list and a file imported again comes in as a new photo.
    Import sessions keep their totals. The history gets one entry, "N photos forgotten completely".
    The result is a BatchResult (changed = photos forgotten) plus bytes_freed; a photo whose file
    cannot be erased stays as it was and is in failed (EXTERNAL_FAILED); one not in the vault is in
    failed with NOT_FOUND.
    Errors: INVALID_INPUT (empty list, more than 10,000 IDs), CONFLICT (a vault purge is already running).
    """
    return _purge.start_forget(ctx, live.with_motion(runtime.db().connection(), photo_ids)[0])


VaultReason = Literal["deleted", "red_x", "rejected", "duplicate", "other"]


# --- Engine-only (CC-003) ----------------------------------------------------


@contract
def run_send_to_vault(ctx: RequestContext, photo_ids: list[PhotoId], reason: VaultReason) -> BatchResult:
    """Move archived photos into the delete vault (DeletedFiles; files moved, never erased; record and
    history kept; restorable until purged). Called by ratings (Delete marked photos), merge and archive.

    Engine-only (CC-003). A photo already in the vault is neither changed nor failed. Errors: INVALID_INPUT
    (empty list, unknown reason), PRECONDITION_FAILED (no delete vault and none can be made
    beside the archive, CC-026: details needs choose_folder or locate); per photo NOT_FOUND (not in
    the archive) or EXTERNAL_FAILED (the move failed) in failed.
    """
    return live.follow(runtime.db().connection(), photo_ids,     # a Live Photo's clip goes too (CC-075)
                       lambda ids: _vault.send(ctx, ids, reason))

