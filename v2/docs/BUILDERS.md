# Building a module: rules for builder sessions

Read `../README.md` first. This page covers what the README does not: who writes
which table, how the import steps hand work to each other, test data, and how
your work comes back.

## Your branch

- You work in your own git worktree on a branch made from `version-2`. The
  architect merges it.
- Commit in your worktree when your module is done. Never push, and never touch
  another module's folder.
- The commit gate wants the commit message to end with
  `[reviewed: <what you tested, what you verified, what you cleaned up>]`,
  followed by the line `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
  Say what you really did; never bypass the gate.
- **Frozen files you must not edit:**
  - `core/contracts/*`, `core/shared/*` and `core/db/*`
  - every `service.py` signature (yours included)
  - `tests/conftest.py`, `tests/architecture/*` and other modules' tests
  - `README.md`, `CONTRACT_CHANGES.md` and `docs/*`

  If you need a change to one of these, put it under "Requests to the architect" in
  your final report with the exact change and why. Meanwhile, keep building around it.
- **What you may change:**
  - everything in `core/<your module>/`
  - your module's `standin.py` (keep it matching the contract)
  - `tests/contracts/test_<your module>.py` (add tests; don't weaken them)
  - new tests under `tests/modules/<your module>/`

## Who writes which table

Any module may **read** any table with SQL; the filter engine (C8) has to.
Only the owner **writes** a table. To change another module's data, call its
`service.py`. "Shared, own rows" means each module writes only the rows or
columns it creates and says so in its code.

| Owner | Writes |
|---|---|
| imports (C1) | ImportSession, ImportStaging (creating rows; columns up to step 'read'; `problem`), Sidecars (rows of version_kind original; at engine start the absorbed bytes, `dropped` and cleared places of any row recorded as a file, CC-058), MetadataEvidence, EventClues, SourceDirectories (owner_id too, CC-004), SourceDirectorySubAlbums, ProcessedFiles, ImportRuns |
| copies (C2) | MetadataEvidence.file_hash (CC-002); ImportStaging hash, group and photo_id columns, step filtered/hashed/grouped, status Filtered; PhotoIds (allocating new IDs); DuplicateMapping; SimilarGroups and SimilarGroupMembers rows of kind similar from an import |
| dates (C3) | DateEvidence, FolderReliability; ImportStaging date columns, step scored; UniquePhotos date_score, date_level and date_precision, and UnreliableDates date_score and date_level, on rescore (CC-002) |
| merge (C4) | ImportStaging is_kept, keep_reason, status NotKept, sidecar_conflict, steps chosen/merged; MetadataResolutions, MetadataUpgradeHistory |
| archive (C5) | UniquePhotos (new rows, file location, revisions through run_add_revision), PhotoFields (but title and caption), PhotoFolders, PhotoLinks; PhotoIds.owner_id (at filing and set_photo_owner, CC-004); PhotoIds.thumbnail_version (raised on a revision, CC-004); UnreliableDates (new rows); ImportStaging staging and Move columns, statuses Queued/Approved/Archived/Rejected (back to Queued through run_back_to_waiting, CC-088), step filed; FileRenameHistory |
| filewriter (C6) | PendingFileWrites, MarkWriteJobs; PhotoTags/PhotoMarks.written_to_file; UniquePhotos tag_write revision rows (CC-002) |
| images (C7) | ThumbnailCache, PhotoIds.thumbnail_version |
| filters (C8) | SavedQueries, Holidays, HolidayDates, ViewerTabs |
| albums (C9) | Albums, AlbumMembers, AlbumPhotos, AlbumHistory, AlbumDrafts, AlbumCandidates, AlbumCandidateMembers; PhotoTags rows with origin album |
| ratings (C10) | PhotoMarks, TriageActions (by photo_id; file_hash NULL while waiting, CC-004), PhotoTags rows with origin operator or imported; PhotoFields.title and caption (set_photo_text, CC-004) |
| review (C11) | UnreliableDates (review columns, and new rows for photos that have none, CC-004); UniquePhotos taken date and date columns after a decision |
| edits (C12) | PhotoEdits (the underwater rows too, through run_set_underwater, CC-004); PhotoFields.orientation; IPhoneEdits and PhotoIssues of kind iphone_edits (CC-058) |
| audit (C13) | AuditQueue, AuditRetentionSettings (ChangeLog is written only through core.shared.audit_route) |
| underwater (C16) | UnderwaterState (its fix goes into PhotoEdits through edits.run_set_underwater) |
| vault | DeletedFiles |
| storage (L7) | StorageRoots, RootLocations |
| places (L3) | PhotoGPS, SavedPlaces, MapAreas, Tracks, TrackPoints |
| similar (L4) | SimilarGroups and SimilarGroupMembers (library-wide); UniquePhotos.perceptual_hash where it is NULL (CC-004) |
| checkout (L5) | ExportLog (pixel_hash too), CheckOuts (outcome, returned_checksum), CheckOutFields; its own Sidecars rows (version_kind exported, checked_in); its export roots (StorageRoots kind export) and their RootLocations; DatabaseMetadata.sidecar_formats (CC-004) |
| albumexport (L1) | CloudSyncStatus, CloudUploadQueue, FileLocations (its own copies' rows, CC-004) |
| utilities (L2) | Schedules; DatabaseMetadata scheduler_* heartbeat columns (CC-004) |
| migration (L9) | Writes everything, once, into an empty database |
| settings (L8) | People (CC-004; row 1, the operator, is written by core.db.create_database); its own DatabaseMetadata settings |
| backup (D-45, CC-030) | DatabaseMetadata library_id, library_generation, backup_lineage and last_backup_*; its journal beside the database (`<database file>.backup/`); the backup folder |
| shared (architect) | Jobs (the runner; runner_id, CC-004), ChangeLog (the audit route), DatabaseMetadata (each module may update only its own settings columns; last_backup_* by core.backup since CC-030), PendingOperations, QuickBackups |
| Shared, own rows | PhotoIssues (each module adds and clears only its own issue kinds); FileProcessingLog (each import step appends its own rows) |

## How an import runs (CC-001)

`imports.start_import` creates the session and submits an `import` job. The job:

1. Scans the sources and makes an ImportStaging row per file (step `found`).
2. Reads metadata with `core.shared.exiftool` (step `read`).
3. Calls each step until it reports nothing remaining:
   `copies.run_filter_step` → `copies.run_hash_step` → `copies.run_group_step` →
   `dates.run_score_step` → `merge.run_choose_step` → `merge.run_merge_step` →
   `archive.run_file_step` → `archive.run_finish_step`.
4. Between calls it checks `should_stop()` and saves a checkpoint of the step it
   has reached. Steps pick up rows by `ImportStaging.step`, so a resumed job just
   calls the current step again.

A file that fails a step gets step `failed` and a `problem` text, and the step
reports it in `failed`. A failure is never fatal for the rest of the import.

`run_` functions are engine-only. C17 never publishes them.

Source files are opened through `ImportStaging.source_root_id` and `source_relative_path` with
`storage.resolve`; `source_path` is history (CC-002).

## Jobs

Put your job handler registration in `core/<module>/jobs.py` as `def register(runner)`. The
engine calls it at start, so a job interrupted by a restart resumes even before anyone calls
your module again (CC-002).

**Source files are read-only.** No step writes, renames or deletes a source file. The
one exception is Move (`originals_mode = 'move'`): `archive.run_finish_step` deletes an
original only after its archive copy was read back and its SHA-256 matched
(`move_verified`), and only after every file of the session is done. This is the
v2 carve-out from the rule in the repository's CLAUDE.md, approved by the operator.

## Test data

- `tests/photo_factory.py` makes real small JPEG, PNG and HEIC files with chosen
  EXIF dates, cameras, GPS, sizes and names, plus sidecars. Use it in tests; never
  read the operator's own photos.
- Contract tests' real runs use the sample library: the 48 photos of
  `core.shared.fakes`, written into the database. The integration builder writes
  that loader. Until it merges, a real run that fails only because the sample photos
  are not in the database is expected. Say so in your report, and cover your rules
  with your own tests under `tests/modules/<module>/`.
- The sample library (`tests/sample_library.py`) is loaded into every real run. It holds
  real files: photo 6's file is read-only (a write to it must fail), and test videos are
  minimal MP4/MOV files that ExifTool can read and write but nothing can play. Its
  `NOT_STORED` list names stand-in data the schema cannot hold.
- Every test's thumbnail cache and machine ID live in its temp folder (`tests/conftest.py`).
- Run tests with `../.venv/bin/python -m pytest -q -p no:cacheprovider` from `v2/` (the repository's own virtual environment)
  from your worktree's `v2/` folder.

## Done means

- Every contract function is built (no `NotBuilt` left in your service.py), or listed in
  your report as deliberately left for later with the reason.
- Your contract tests pass against both the stand-in and your real code.
- Your module tests pass, and the full suite passes apart from the expected sample-data runs.
- Your code is simple, with no dead code, and every change goes through the audit route.
- Your report (under 400 words): what you built, what is left, what you tested, and
  your requests to the architect.
