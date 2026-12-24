"""L5 Export and check-out: the contract.

What: export photos with their sidecars to a chosen folder, optionally
checking them out; check them back in; review and accept or reject what
came back; the export log; the sidecar formats written on export.
Why: the archive is cold storage with no live link to Lightroom or any other
editor; a photo is edited by checking it out and checking it back in
(Spec 3, Export, check-out and check-in).
Outcome: exported copies carry the archive's approved knowledge, and edits
made outside come back field by field, flagged, never overwriting either side.

Rules every function here follows:
- Two modes: enriched (default: the sidecar as imported plus the archive's
  approved values in standard fields) and original (the sidecar exactly as
  imported, byte for byte).
- Only approved values are written; anything unreviewed or in conflict goes
  out as it was imported. Where the sidecar held another value the approved
  archive value wins, and the old one stays in the history.
- Standard XMP sidecars are updated in place; app-specific sidecars (.AAE,
  .dop, .cos, .on1, .pp3) are never rewritten, the knowledge goes into the
  image or a companion .xmp; RAW files are never written (their sidecar is);
  Google Takeout .json and .picasa.ini are never exported.
- The exported picture looks as the photo does in the app (CC-029): picture
  "edited" (default) draws every edit and turn into the copy at full size,
  upright with orientation flag 1, keeping its EXIF; picture "original" copies
  the archive file byte for byte. A photo with no edits and no turn is always
  copied byte for byte; RAW files and videos always go out untouched. The
  archive file is never changed. Approving a returned edited copy whose picture
  changed takes the edits that went out off the photo (they are in its new
  file) and leaves its turn as it was shown.
- The destination arrives as text from the folder picker (D-30, choosing an
  export folder), is checked and stored as an export root, and never comes
  back out: shapes show the root's name only.
- Check-in reads each copy back from where it was written (root + relative
  path) and recognises it by content hash or sidecar document ID. Outcomes:
  unchanged (closed), edit settings only (new sidecar version, accepted),
  metadata changed (merged field by field; a value that disagrees with an
  approved archive value is a conflict, waiting for approval when Review
  before archive is on), pixels changed (stacked as an edited version), and
  a conflict when the archive copy also changed while checked out. A folder
  of unknown files is an ordinary import (C1), not a check-in.
- Every sidecar version is kept: the one imported, each check-in, and what
  was exported.
- Batch calls never stop on one bad item: each is returned in
  BatchResult.failed with its code. Export and check-out have no feature switch.

Phase 1 contract, frozen by the operator. Builders replace the bodies;
signatures, shapes and error codes change only through CONTRACT_CHANGES.md.
"""
from __future__ import annotations

from typing import Literal, TypedDict

from core.contracts.context import RequestContext
from core.contracts.shapes import BatchResult, JobId, Page, PhotoId, PhotoSummary
from core.imports.service import FileId
from core.shared import runtime
from core.shared.runtime import contract

ExportMode = Literal["enriched", "original"]
ExportPicture = Literal["edited", "original"]      # CC-029
CheckOutStatus = Literal["Out", "Returned unchanged", "Returned changed", "In review", "Accepted"]
CheckInOutcome = Literal["unchanged", "edit_settings_only", "metadata_changed", "pixels_changed", "conflict"]


class SidecarAction(TypedDict):
    name: str                      # in its own app's style: IMG_1234.CR2.xmp, IMG_1234.AAE
    action: Literal["updated", "copied_unchanged", "companion_xmp", "not_exported"]


class ExportItemPreview(TypedDict):
    photo_id: PhotoId
    image_action: Literal["copy", "copy_with_metadata", "copy_edited", "copy_raw_untouched"]  # CC-029
    sidecars: list[SidecarAction]
    warnings: list[str]            # e.g. Lightroom catalog-only edits, Mylio rewrites its sidecars


class ExportNote(TypedDict):      # CC-048
    text: str                      # a note as it is in the photos' own warnings
    photos: int                    # how many of the photos it is about


class ExportPreview(TypedDict):
    photos: int
    files: int                     # images plus sidecars
    warnings: list[str]            # about the export as a whole; the Lightroom note only when it applies (CC-048)
    sample: list[ExportItemPreview]   # the first 50 photos
    images: dict[str, int]         # CC-048: how many photos go out each way (image_action), over every photo
    notes: list[ExportNote]        # CC-048: each photo note once, with its count, over every photo


class CheckOut(TypedDict):
    check_out_id: int
    photo: PhotoSummary
    status: CheckOutStatus
    mode: ExportMode
    checked_out: str
    checked_in: str | None
    destination_name: str          # the export root's name, never a path
    outcome: CheckInOutcome | None
    changes: int                   # fields that came back changed
    has_conflict: bool


class CheckInChange(TypedDict):
    field: str                     # "Date", "Keywords", "Rating", ...
    old: str | None
    new: str | None
    conflict: bool                 # disagrees with an approved archive value


class ExportRecord(TypedDict):
    export_id: int
    photo_id: PhotoId
    exported: str
    job_id: int | None
    destination_name: str
    mode: ExportMode
    sidecar_format: str | None
    file_hash: str                 # the archive revision exported


class LastExport(TypedDict):       # CC-061
    exported: str                  # when the newest export was written (UTC)
    destination_name: str          # the export root's name, as the screens show it
    photos: int                    # photos that export wrote
    folder: str | None             # where it is on this computer, for the desktop's Show folder only; None: not known here
    exists: bool                   # that folder is there now


@contract
def preview_export(ctx: RequestContext, photo_ids: list[PhotoId], mode: ExportMode = "enriched",
                   sidecar_formats: list[str] | None = None, picture: ExportPicture = "edited",
                   upright: bool = False) -> ExportPreview:
    """What an export would write for each photo: the image and each sidecar, with warnings.

    Why: the operator sees before exporting which sidecars are updated, left
    as they are or not exported, and any catalog warnings.
    Outcome: counts, warnings and the first 50 photos in detail; over every photo, how many go
    out each way (images) and each photo note once with how many photos it is about (notes,
    CC-048). The Lightroom catalog note is in warnings only when a photo's XMP sidecar, written
    by Lightroom or Camera Raw, goes out.
    sidecar_formats None means the archive's setting. upright (CC-080): Turn photos upright for old
    photo frames; a photo it draws upright counts as copy_edited.
    Errors: INVALID_INPUT (empty list, more than 10,000 IDs, unknown mode,
    picture or sidecar format, upright not true or false); unknown photos are left out and named in warnings.
    """
    from core.checkout import _export
    return _export.preview(ctx, photo_ids, mode, sidecar_formats, picture, upright)  # type: ignore[return-value]


@contract
def start_export(ctx: RequestContext, photo_ids: list[PhotoId], destination: str,
                 mode: ExportMode = "enriched", check_out: bool = False,
                 sidecar_formats: list[str] | None = None, picture: ExportPicture = "edited",
                 motion: bool = False, upright: bool = False) -> JobId:
    """Export photos with their sidecars to a folder; with check_out, check each one out.

    Why: the way to edit a photo in another app, or to hand copies to someone.
    Outcome: a job ("export_photos") that writes each copy, records it in the
    export log and, with check_out, records a check-out (status Out) with
    where and when. Its result is a BatchResult plus files written; a photo
    that cannot be exported is in failed (NOT_FOUND, EXTERNAL_FAILED).
    Every copy carries its birth certificate (CC-080): the private XMP-pyphoto
    PhotoID, LibraryID and Exported, in the image when the image is written, else
    in the .xmp carrying the knowledge; a byte-for-byte copy with nothing beside
    it carries none. upright (CC-080, Turn photos upright for old photo frames):
    a photo with no edits and no turn of its own whose file has a camera
    orientation flag other than 1 is drawn upright with flag 1; off, as before.
    Errors: INVALID_INPUT (empty list, more than 10,000 IDs, a destination
    that is empty or not absolute, unknown mode, picture or sidecar format,
    motion or upright not true or false), EXTERNAL_FAILED (the folder cannot be reached or written).
    motion (CC-075): "Photo and motion": a Live Photo's motion clip goes out too, right after its photo
    and under the same name (IMG_1234.HEIC, IMG_1234.MOV); False ("Photo only", the standard) exports
    the still alone. changed counts photos, a Live Photo once.
    """
    from core.checkout import _export
    return _export.start(ctx, photo_ids, destination, mode, check_out, sidecar_formats, picture, motion, upright)


@contract
def start_check_in(ctx: RequestContext, check_out_ids: list[int]) -> JobId:
    """Check photos back in from where they were checked out.

    Why: edits made in another app come back into the archive without
    overwriting anything it has approved.
    Outcome: a job ("check_in") that reads each copy back and gives each
    check-out its status: Returned unchanged, Returned changed, In review
    (changes waiting for approval), or Accepted (edit settings only, or
    changes accepted automatically when Review before archive is off and
    nothing conflicts). Its result is a BatchResult; a check-out that is not
    Out is in failed with CONFLICT, an unknown one with NOT_FOUND, a copy that
    cannot be read with EXTERNAL_FAILED.
    Errors: INVALID_INPUT (empty list).
    """
    from core.checkout import _checkin
    return _checkin.start(ctx, check_out_ids)


@contract
def list_check_outs(ctx: RequestContext, status: CheckOutStatus | None = None, photo_id: PhotoId | None = None,
                    cursor: str | None = None, page_size: int | None = None) -> Page[CheckOut]:
    """Check-outs, newest first, optionally only one status or one photo.

    Errors: INVALID_INPUT (unknown status, bad cursor or page size).
    """
    from core.checkout import _query
    return _query.list_check_outs(ctx, status, photo_id, cursor, page_size)  # type: ignore[return-value]


@contract
def list_checked_out_photos(ctx: RequestContext, photo_ids: list[PhotoId]) -> list[PhotoId]:
    """Which of these photos are checked out now (CC-060), for the Checked out badge on every grid.

    Why: a photo out for editing in another app should not be changed here meanwhile; the grids show it.
    Outcome: the IDs given that have a check-out with status Out, in the order given, each once.
    Unknown IDs are left out.
    Errors: INVALID_INPUT (not a list of photo IDs, or more than 500).
    """
    from core.checkout import _query
    return _query.list_checked_out(ctx, photo_ids)


@contract
def get_check_out(ctx: RequestContext, check_out_id: int) -> CheckOut:
    """One check-out with its status and outcome.

    Errors: NOT_FOUND.
    """
    from core.checkout import _query
    return _query.get_check_out(ctx, check_out_id)  # type: ignore[return-value]


@contract
def list_check_in_changes(ctx: RequestContext, check_out_id: int, cursor: str | None = None,
                          page_size: int | None = None) -> Page[CheckInChange]:
    """What came back changed, field by field ("Date: 2013-07-20 → 2014-07-20"), with conflicts flagged.

    Errors: NOT_FOUND, INVALID_INPUT (bad cursor or page size).
    """
    from core.checkout import _query
    return _query.list_check_in_changes(ctx, check_out_id, cursor, page_size)  # type: ignore[return-value]


@contract
def approve_check_in(ctx: RequestContext, check_out_ids: list[int]) -> BatchResult:
    """Accept the changes of check-outs waiting In review.

    Outcome: each change becomes the archive's value (through the metadata
    merge and the audit route); the check-out becomes Accepted.
    Errors: INVALID_INPUT (empty list); per item NOT_FOUND, or CONFLICT when
    it is not In review.
    """
    from core.checkout import _checkin
    return _checkin.decide(ctx, check_out_ids, approve=True)


@contract
def reject_check_in(ctx: RequestContext, check_out_ids: list[int]) -> BatchResult:
    """Turn down the changes of check-outs waiting In review.

    Outcome: the archive keeps its values; the returned sidecar version is
    kept in the history; the check-out becomes Returned changed.
    Errors: INVALID_INPUT (empty list); per item NOT_FOUND, or CONFLICT when
    it is not In review.
    """
    from core.checkout import _checkin
    return _checkin.decide(ctx, check_out_ids, approve=False)


@contract
def run_keep_edited_versions(ctx: RequestContext, session_id: str) -> BatchResult:
    """An import's edited pictures become versions of their photos (CC-093; the import's last steps call it).

    Why: an edit is a version of the same photo, never a photo of its own: Apple's edited copy
    (IMG_E1234 beside IMG_1234), Mylio's edited picture inside a .myb, and an exported copy that came
    back edited in another program (CC-080) are kept, and shown, as the photo's newest version.
    Outcome: for each archived photo of the import with an edited picture not yet kept, the picture
    becomes its file (archive.run_add_revision, reason edited_version; the original goes to the Prior
    Revision Archive untouched), the iPhone's crop, straighten and turn the app had drawn over the
    original come off (they are in the picture), edits made here stay. Each exported copy edited
    elsewhere is kept as approve_new_version does. Running it again changes nothing. A photo waiting for
    approval is left for Find edited versions. Engine-only.
    Errors: NOT_FOUND (no such import session); per photo or file in failed: CONFLICT (the edited
    picture is already a photo of its own, or the photo is in the delete vault), EXTERNAL_FAILED.
    """
    from core.checkout import _edited
    return _edited.keep_session(ctx, session_id)


@contract
def start_find_edited_versions(ctx: RequestContext) -> JobId:
    """Find edited versions (Utilities, CC-093): photos imported before whose edited picture is still at
    its source become their versions, as an import now makes them.

    Why: photos imported before this rule kept only the original; where the iPhone's or Mylio's edited
    picture is still where it was imported from, it can be kept now, as an import keeps it. Nothing is guessed: a picture that
    is gone, changed since, or already a photo of its own is left (the last in failed).
    Outcome: a job ("find_edited_versions") whose result is a BatchResult.
    """
    from core.checkout import _edited
    return _edited.start(ctx)


@contract
def approve_new_version(ctx: RequestContext, file_ids: list[FileId]) -> BatchResult:
    """Keep an exported copy that came back through an import, edited in another program, as a new
    version of its photo (CC-080: "Keep as a new version of this photo").

    Why: an import knows an exported copy by its birth certificate; when its picture changed since
    the app wrote it, it is neither a new photo nor a copy to drop: the operator decides.
    Outcome: as approving a checked-in copy whose picture changed: the file becomes the photo's new
    archive file (archive.run_add_revision, reason check_in; the old one goes to the Prior Revision
    Archive), and the edits drawn into the copy when it was exported are taken off the photo, its
    turn left as it was shown. The import's file is left where it is.
    Errors: INVALID_INPUT (empty list); per file NOT_FOUND (no such import file), CONFLICT (not an
    exported copy edited in another program, or already the photo's file), EXTERNAL_FAILED (the
    file can no longer be read or copied).
    """
    from core.checkout import _returned
    return _returned.approve(ctx, file_ids)


@contract
def get_last_export(ctx: RequestContext) -> LastExport | None:
    """Where the newest export went (CC-061), for "Last export: <folder> · Show folder".

    Why: after the notice with Show folder fades, the operator can still open the folder the photos
    went to, in this session or a later one.
    Outcome: the newest export's folder name, when, how many photos it wrote, and the folder on this
    computer with whether it is there now; None when nothing was ever exported. An exception to
    "paths never cross a contract" (as CC-056): the folder is for the desktop's Show folder, which
    asks for it itself and opens it only if it is an existing folder; it is never stored by a screen.
    Read only.
    """
    from core.checkout import _query
    return _query.get_last_export(ctx)  # type: ignore[return-value]


@contract
def list_export_log(ctx: RequestContext, photo_id: PhotoId | None = None, cursor: str | None = None,
                    page_size: int | None = None) -> Page[ExportRecord]:
    """Every export, newest first, optionally for one photo.

    Errors: INVALID_INPUT (bad cursor or page size).
    """
    from core.checkout import _query
    return _query.list_export_log(ctx, photo_id, cursor, page_size)  # type: ignore[return-value]


@contract
def get_sidecar_formats(ctx: RequestContext) -> list[str]:
    """The sidecar types written on export (standard XMP by default)."""
    from core.checkout import _common
    return _common.get_formats(runtime.db())


@contract
def set_sidecar_formats(ctx: RequestContext, formats: list[str]) -> list[str]:
    """Choose the sidecar types written on export.

    Errors: INVALID_INPUT (empty list, an unknown format, or a read-only
    format: Google Takeout json and picasa.ini are never exported).
    """
    from core.checkout import _common
    return _common.set_formats(ctx, runtime.db(), formats)
