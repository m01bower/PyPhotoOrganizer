"""C6 Write to files: the contract.

What: how much is waiting to be written into the files (tags, ratings,
labels, dates, orientation, album keywords, private XMP), the write job (all
pending, chosen photos, or a saved filter), and its run log and errors.
Why: the database holds every change at once; the files catch up in one
job, now or on a schedule, so other apps see the same tags, stars and dates
(Spec 3, Saving vs writing, When changes are written into files, Rotation;
Spec 7, Utilities > Write changes to files).
Outcome: the Utilities window, the start-up notice and Run now use these
functions. The write straight after a small Apply (up to
immediate_write_limit photos, never videos) is started inside the engine
and has no contract of its own; the schedule is L2's; Apply rotations
(writing turns and straightenings into the pixels) is C12's.

Rules every function here follows:
- ExifTool stays open for the job and writes only changed fields, without
  re-encoding. Fields: IPTC and XMP keywords, lr:hierarchicalSubject,
  xmp:Rating, xmp:Label, the date fields only, the orientation flag, album
  keywords under Albums, GPS (exact, estimated or operator; place names only
  for area positions), and the app's private XMP section (photo ID, original
  folder, album IDs and paths, how a position was set).
- A file is marked written only after its write succeeds, so a stopped job
  resumes where it was. Each written file gets a new hash, recorded as a
  revision with revision_reason tag_write and no prior copy kept; it is undone
  from the ChangeLog.
- A later change makes the file pending again.
- Read-only video formats (AVI, MKV, WEBM, MTS, WMV) get an .xmp sidecar
  beside the file instead.
- Writing needs the write_into_files feature (NOT_AVAILABLE when off; the
  changes stay pending).
- Job results are a BatchResult (changed = files written, failed = files
  that could not be written, with EXTERNAL_FAILED) plus totals.

Phase 1 contract, frozen by the operator. Builders replace the bodies;
signatures, shapes and error codes change only through CONTRACT_CHANGES.md.
"""
from __future__ import annotations

from typing import Literal, NotRequired, TypedDict

from core.contracts.context import RequestContext
from core.contracts.shapes import FilterId, JobId, JobState, MediaKind, Page, PhotoId
from core.shared.runtime import NotBuilt, contract

WriteKind = Literal["tags", "rating", "colour_label", "date", "orientation", "favourite", "albums",
                    "original_folder", "photo_id", "edits", "gps", "title_caption"]


class WriteScope(TypedDict):
    """Which files a write covers: everything pending, chosen photos, or a saved filter's photos.
    Only pending changes are written in every case."""
    kind: Literal["pending", "photo_ids", "filter_id"]
    photo_ids: NotRequired[list[PhotoId]]
    filter_id: NotRequired[FilterId]


class PendingWriteSummary(TypedDict):
    """How much work is waiting (Utilities, start-up notice)."""
    photos: int
    videos: int                    # included in photos; they always wait for the batch job
    by_kind: dict[str, int]        # WriteKind -> photos with that kind waiting


class PendingWrite(TypedDict):
    photo_id: PhotoId
    file_name: str
    media_kind: MediaKind
    kinds: list[WriteKind]
    queued: str                    # ISO 8601, the oldest change waiting


class WritePreview(TypedDict):
    files: int                     # files that would be written
    videos: int
    sidecars: int                  # read-only videos that get an .xmp sidecar
    by_kind: dict[str, int]


class WriteRun(TypedDict):
    """One run of the write job (its log line)."""
    job_id: JobId
    state: JobState
    started: str | None
    finished: str | None
    scope: WriteScope
    files_total: int
    files_written: int
    errors: int


class WriteError(TypedDict):
    photo_id: PhotoId
    file_name: str
    code: str                      # an ErrorCode value, usually EXTERNAL_FAILED
    reason: str


@contract
def get_pending_writes_summary(ctx: RequestContext) -> PendingWriteSummary:
    """How many photos have changes not yet written into their files, by kind."""
    raise NotBuilt("get_pending_writes_summary")


@contract
def list_pending_writes(ctx: RequestContext, cursor: str | None = None,
                        page_size: int | None = None) -> Page[PendingWrite]:
    """The photos with changes waiting to be written, oldest change first.

    Errors: INVALID_INPUT (bad cursor or page size).
    """
    raise NotBuilt("list_pending_writes")


@contract
def preview_write_to_files(ctx: RequestContext, scope: WriteScope) -> WritePreview:
    """How many files a write would touch, before running it.

    Errors: INVALID_INPUT (unknown scope kind, missing or empty photo_ids or
    filter_id, more than 10,000 IDs), NOT_FOUND (no such saved filter),
    NOT_AVAILABLE (write_into_files off).
    """
    raise NotBuilt("preview_write_to_files")


@contract
def start_write_to_files(ctx: RequestContext, scope: WriteScope) -> JobId:
    """Write pending changes into the files: Run now, or a selection or saved filter.

    Outcome: a pausable, resumable job that writes each file's pending fields
    and clears them once written; photos in scope with nothing pending are
    skipped and not counted. Files that fail stay pending and are listed in
    the job's failed and in list_write_errors.
    Errors: as preview_write_to_files, CONFLICT (a write job is already
    running), PRECONDITION_FAILED (ExifTool is missing).
    """
    raise NotBuilt("start_write_to_files")


@contract
def list_write_runs(ctx: RequestContext, cursor: str | None = None,
                    page_size: int | None = None) -> Page[WriteRun]:
    """Past and running write jobs, newest first: the write log.

    Errors: INVALID_INPUT (bad cursor or page size).
    """
    raise NotBuilt("list_write_runs")


@contract
def list_write_errors(ctx: RequestContext, job_id: JobId, cursor: str | None = None,
                      page_size: int | None = None) -> Page[WriteError]:
    """The files one write run could not write, and why.

    Errors: NOT_FOUND (no such job, or not a write job), INVALID_INPUT (bad
    cursor or page size).
    """
    raise NotBuilt("list_write_errors")


# --- Engine-only functions (CC-001) -----------------------------------------
# Called by other engine modules, never by screens: C17 does not publish run_
# functions. Import steps work on one session in batches of `limit` files:
# they take files whose ImportStaging.step is the step before theirs, and set
# it to their own, so a step can be called again after a restart and simply
# continues. The import job (C1) calls each step until remaining is 0.


@contract
def run_queue_writes(ctx: RequestContext, photo_ids: list[PhotoId], fields: list[str]) -> BatchResult:
    """Queue fields to be written into the photos' files (PendingFileWrites); when the change is small (up to the immediate-write limit, videos excluded) the write job starts at once. Fields: date, tags, rating, colour_label, favourite, original_folder, photo_id, edits, place, title, caption, orientation.

    Engine-only (CC-001). Errors: NOT_FOUND (session or photo); per file failures in failed.
    """
    raise NotBuilt("run_queue_writes")
