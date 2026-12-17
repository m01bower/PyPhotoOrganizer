"""L9 Migration from version 1: the contract.

What: check a version 1 database before migrating, migrate it into the open
version 2 database as a job, and report the result table by table.
Why: version 2 has a clean schema filled once by a migration tool that must
not lose or alter any data (Spec 2, Migration, table by table; Spec 3,
Schema and migration guarantee).
Outcome: the operator sees what will be copied and what blocks the
migration, runs it, and gets a report with row counts and sample file
checks; the old database stays the way back.

Rules every function here follows:
- The old database is only ever read, never written; the archive files are
  not touched.
- The old database's place on disk crosses the contract as text (the one
  D-30 exception this module has, from the file picker); it is never
  stored or returned: shapes show its file name only.
- Tables are copied as is; UniquePhotos gets one photo_id per revision chain
  (following revised_photo), filled into AlbumPhotos and every table that
  gains photo_id; the location columns of DatabaseMetadata, SourceDirectories,
  Albums, AlbumPhotos, UnreliableDates and DeletedFiles become storage roots
  for this machine plus relative paths; ThumbnailCache, HashCache,
  ProgressSessions, ScannedDirectories and ProcessingCheckpoints are not
  copied (rebuilt); FavoritesArchive and tables version 2 does not know are
  not carried over (dropped); partial-hash columns are dropped.
- PendingOperations (unfinished crash recovery) and CloudUploadQueue
  (uploads waiting) must be empty: otherwise the migration stops before it
  starts (PRECONDITION_FAILED), naming them.
- After migration every feature except Review before archive is on, and
  behaviour settings keep today's behaviour: new albums with export
  settings, album copies as snapshots, imports straight into the archive
  (auto_approve_level 5); file names are never changed.
- It can be run again from scratch: a rerun replaces what the earlier
  migration wrote.

Phase 1 contract, frozen by the operator. Builders replace the bodies;
signatures, shapes and error codes change only through CONTRACT_CHANGES.md.
"""
from __future__ import annotations

from typing import Literal, TypedDict

from core.contracts.context import RequestContext
from core.contracts.shapes import JobId, JobState, PhotoId, RootId
from core.shared.runtime import contract

TableAction = Literal["copy", "copy_with_photo_ids", "convert_paths", "must_be_empty", "rebuilt", "dropped"]
"""rebuilt: version 2 makes it again; dropped: not carried over at all (FavoritesArchive, and tables
version 2 does not know), CC-005 item 5."""


class TableCount(TypedDict):
    table: str
    rows: int
    action: TableAction


class Blocker(TypedDict):
    table: str                     # PendingOperations or CloudUploadQueue
    rows: int
    message: str                   # "Finish the crash recovery in today's app first"


class MigrationCheck(TypedDict):
    old_database_name: str         # the file name only
    old_schema_version: int | None
    photos: int                    # UniquePhotos rows (file versions)
    revision_chains: int           # photo IDs the migration will give out
    tables: list[TableCount]       # one per table in the old database (about 40; not paged)
    blockers: list[Blocker]
    can_start: bool                # no blockers


class TableReport(TypedDict):
    table: str
    old_rows: int
    new_rows: int
    action: TableAction
    matches: bool                  # the counts agree for this action (rebuilt and dropped tables: new_rows 0)


class SampleFile(TypedDict):
    photo_id: PhotoId
    root_id: RootId
    relative_path: str
    found: bool                    # the file resolves to an existing file on this computer


class ArchiveRead(TypedDict):
    """What reading the archive's files after the copy gave 3.0 (CC-014)."""
    files: int                     # archive files read: every version of every photo outside the delete vault
    failed: int                    # files that could not be read (not there, or unreadable)
    with_camera: int               # photos that now have a camera make or model
    with_size: int                 # photos that now have a width and height
    levels: list[int]              # photos at date levels 1 to 5 (five counts; dates the operator set not counted)
    to_review: int                 # photos put in Needs review by the read (as an import would, or filed elsewhere)
    filed_elsewhere: int           # of those, photos whose 3.0 date differs from the date they are filed under
    kept_dates: int                # photos whose date the operator corrected or accepted in 2.x: kept as they are


class MigrationReport(TypedDict):
    job_id: JobId
    state: JobState
    finished: str | None
    old_database_name: str
    tables: list[TableReport]
    sample_files: list[SampleFile]  # a fixed-size sample (100 files)
    ok: bool                       # every table matches and every sample file was found
    archive_read: ArchiveRead | None  # None until the archive's files are read (CC-014)


@contract
def preview_migration(ctx: RequestContext, old_database: str) -> MigrationCheck:
    """Check a version 1 database before migrating it: row counts, what happens to each table, and blockers.

    Why: the operator sees what will be copied and what must be finished in
    today's app first, before anything is written.
    Outcome: the counts and blockers; nothing is written anywhere.
    Errors: INVALID_INPUT (not an absolute place on disk, or not a version 1
    database), NOT_FOUND (no file there), EXTERNAL_FAILED (the file cannot be
    read).
    """
    from core.migration import _run
    return _run.preview(ctx, old_database)  # type: ignore[return-value]


@contract
def start_migration(ctx: RequestContext, old_database: str) -> JobId:
    """Migrate a version 1 database into the open version 2 database.

    Outcome: a job ("migration") that copies, converts and checks table by
    table, then sets the settings to today's behaviour, then reads every
    archive file (only reads it) the way 3.0's import does: camera, size and
    the other searchable fields, and the dates found, scored by 3.0's rules
    (CC-014); its result is the MigrationReport. A rerun replaces the
    earlier migration.
    Errors: as preview_migration, plus PRECONDITION_FAILED (PendingOperations
    or CloudUploadQueue is not empty; details name the tables) and CONFLICT
    (the version 2 database already holds photos imported after a
    migration, or a migration is running).
    """
    from core.migration import _run
    return _run.start(ctx, old_database)


@contract
def get_migration_report(ctx: RequestContext, job_id: JobId | None = None) -> MigrationReport:
    """The report of a migration: row counts table by table and the sample file checks.

    Outcome: the report of the given migration job, or of the newest one
    when job_id is None. While the job runs, state says so and the lists
    hold what is done so far.
    Errors: NOT_FOUND (no migration has run, or job_id is not a migration job).
    """
    from core.migration import _report
    return _report.get(ctx, job_id)  # type: ignore[return-value]
