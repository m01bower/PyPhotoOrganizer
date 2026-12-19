"""C13 Change audit: the contract for reading, exporting and purging the audit.

What: the list of every change made after import (what changed, which photo
or album, old and new value, when, who, where from), the per-file import log
of files that did not become photos, the Purge audit history utility (preview,
export, then purge), and the reminder that old entries have built up.
Why: every change should be traceable and reversible, and the operator, not
a rolling retention rule, decides when history goes (Spec 3, Change audit;
Spec 5, Changes; Spec 7, Utilities > Purge audit history).
Outcome: one place to read the audit, and a safe, manual way to trim it.

Rules every function here follows:
- Changes are written only by the audit route (core.shared.audit_route),
  never by this contract. These functions read, export and purge.
- Reading is limited by who is asking (ctx.user_id).
- An import is one entry (target import_session) with its totals. Per-file
  import log rows exist only for files that did not become photos: copies
  already in the archive or found twice, filtered files, skipped files and
  errors.
- Purge is manual only: preview the count for a cutoff date, export those
  entries, and only then purge; start_purge_audit refuses without a finished
  export of the same cutoff (PRECONDITION_FAILED). Old import log rows go
  with it. Photos and their records are never touched. Changes before the
  cutoff can no longer be undone.
- A scheduled check only reminds when entries older than the threshold (two
  years by default) have built up; nothing ever purges by itself (D-27).
- Dates are ISO 8601; a cutoff is a day ("2024-01-01") and means "before that day".
- The audit is core: no Features page switch.

Phase 1 contract, frozen by the operator. Builders replace the bodies;
signatures, shapes and error codes change only through CONTRACT_CHANGES.md.
"""
from __future__ import annotations

from typing import Literal, TypedDict

from core.audit import _purge, _read
from core.contracts.context import RequestContext, Source
from core.contracts.shapes import AlbumId, JobId, Page, PhotoId, SessionId
from core.shared.runtime import contract

JsonValue = str | int | float | bool | list | dict | None
TargetType = Literal["photo", "album", "saved_filter", "import_session", "storage_root", "setting", "holiday",
                     "place", "schedule", "job", "person"]


class Change(TypedDict):
    """One audit entry."""
    change_id: int
    when: str                      # ISO 8601, UTC
    user_id: int
    source: Source
    request_id: str                # changes sharing it were one action (one Undo)
    job_id: int | None
    target_type: TargetType
    target_id: str                 # photo_id, album_id ... as text; session_id for imports
    field: str                     # rating, colour_label, tags, taken_date, gps, album_membership, file_name, import ...
    old_value: JsonValue           # None when added
    new_value: JsonValue           # None when removed
    undoes_change_id: int | None


class ImportLogRow(TypedDict):
    """One file an import found that did not become a photo."""
    log_id: int
    session_id: SessionId
    file_name: str
    folder: str                    # the folder as it was read (history only, never used to find a file)
    outcome: Literal["duplicate", "filtered", "skipped", "error"]
    reason: str | None
    duplicate_of_photo_id: PhotoId | None
    when: str


class AuditPurgePreview(TypedDict):
    cutoff: str
    changes: int                   # entries before the cutoff
    import_log_rows: int
    oldest: str | None


class AuditReminder(TypedDict):
    years: int                     # the threshold
    older_than: str                # today minus the threshold, ISO date
    changes: int                   # entries older than that
    due: bool                      # true when there are any


@contract
def list_changes(ctx: RequestContext, photo_id: PhotoId | None = None, album_id: AlbumId | None = None,
                 field: str | None = None, source: Source | None = None, date_from: str | None = None,
                 date_to: str | None = None, cursor: str | None = None,
                 page_size: int | None = None) -> Page[Change]:
    """Audit entries, newest first, filtered by photo or album, field, source and dates.

    Why: shows what happened to a photo or album and when, and is what later
    rollback screens build on.
    Outcome: entries matching every filter given; date_from and date_to are
    inclusive days.
    Errors: INVALID_INPUT (both photo_id and album_id, a date that is not ISO
    8601, date_from after date_to, unknown source, bad cursor or page size).
    """
    return _read.list_changes(ctx, photo_id, album_id, field, source, date_from, date_to, cursor, page_size)


@contract
def get_change(ctx: RequestContext, change_id: int) -> Change:
    """One audit entry.

    Errors: NOT_FOUND (no such entry, purged, or another user's).
    """
    return _read.get_change(ctx, change_id)


@contract
def list_import_log(ctx: RequestContext, session_id: SessionId,
                    outcome: Literal["duplicate", "filtered", "skipped", "error"] | None = None,
                    cursor: str | None = None, page_size: int | None = None) -> Page[ImportLogRow]:
    """The files an import found that did not become photos, optionally one outcome only.

    Why: Import history shows skipped, filtered and failed files (with Try
    again and Import anyway); photos themselves are found by their import
    session instead.
    Errors: NOT_FOUND (no such import), INVALID_INPUT (unknown outcome, bad
    cursor or page size).
    """
    return _read.list_import_log(ctx, session_id, outcome, cursor, page_size)


@contract
def preview_purge_audit(ctx: RequestContext, cutoff: str) -> AuditPurgePreview:
    """How many audit entries and import log rows are older than a cutoff day.

    Why: the Purge audit history utility shows what will go before anything goes.
    Errors: INVALID_INPUT (not an ISO date, or a day after today).
    """
    return _purge.preview(ctx, cutoff)


@contract
def start_export_audit(ctx: RequestContext, cutoff: str) -> JobId:
    """Export every audit entry and import log row before a cutoff day to a file.

    Why: entries are exported before they are purged, so nothing is lost for good.
    Outcome: a job that writes one JSON Lines file into the backup storage
    root, or else into "PyPhotoOrganizer Audit exports" in the backup folder
    chosen under Settings › Backup (CC-077); its result holds cutoff, changes,
    import_log_rows and file_name. Its job ID is what start_purge_audit needs.
    Errors: INVALID_INPUT (not an ISO date, or after today), PRECONDITION_FAILED
    (no backup root located on this machine and no backup folder: details reason
    no_backup_folder, or backup_unreachable); the job fails with
    EXTERNAL_FAILED when the file cannot be written.
    """
    return _purge.start_export(ctx, cutoff)


@contract
def start_purge_audit(ctx: RequestContext, cutoff: str, export_job_id: JobId) -> JobId:
    """Remove audit entries and import log rows before a cutoff day, after they were exported.

    Outcome: a job that deletes them in batches; its result holds changes and
    import_log_rows removed. Photos and their records are untouched.
    Errors: INVALID_INPUT (not an ISO date, or after today), PRECONDITION_FAILED
    (export_job_id is not a finished export of this same cutoff).
    """
    return _purge.start_purge(ctx, cutoff, export_job_id)


@contract
def get_audit_reminder(ctx: RequestContext) -> AuditReminder:
    """Whether audit entries older than the threshold have built up.

    Why: the scheduled check and the Utilities window remind the operator;
    nothing is purged by itself.
    """
    return _purge.get_reminder(ctx)


@contract
def set_audit_reminder_years(ctx: RequestContext, years: int) -> AuditReminder:
    """Set the reminder threshold in years (1 to 50; two by default).

    Errors: INVALID_INPUT (outside 1..50).
    """
    return _purge.set_reminder_years(ctx, years)

