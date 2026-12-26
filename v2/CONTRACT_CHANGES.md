# Contract changes

The schema (`core/db/schema.sql`), the shared shapes and errors (`core/contracts/`), the
shared parts (`core/shared/`) and every `core/<module>/service.py` signature are **frozen**
once the operator approves phase 1. A builder who needs one changed does not change it:
they add an entry here and keep building against the current contract or their stand-in.

The architect decides each entry. An approved change is made by the architect in one
commit that updates the contract, the stand-in and the contract tests together, and
names the entry.

## How to ask

Copy this block to the end of the file:

```
### CC-nnn · <short title>
- Asked by: <module>, <date>
- Change: <the exact signature, shape, column, error code or job type>
- Why: <what cannot be built without it>
- Who calls it / who is affected: <modules and screens>
- Status: asked | approved | refused (reason) | done (commit)
```

## Entries

### CC-001 · Engine-only import steps and cross-module calls
- Asked by: the architect, 2026-12-16, before the first builders started
- Change:
  - Engine-only `run_` functions (never published by C17): copies.run_filter_step,
    run_hash_step and run_group_step; dates.run_score_step; merge.run_choose_step and
    run_merge_step; archive.run_file_step, run_finish_step and run_refile_photos;
    images.run_make_thumbnails; filewriter.run_queue_writes.
  - The StepProgress shape.
  - ImportStaging gains the columns `step` and `problem`.
  - `run_` joins the allowed verbs.
  - core/shared/exiftool.py, the one ExifTool wrapper.
- Why: the import job (C1) has to drive steps 3 to 10, which belong to other modules,
  through their service.py. C11, C5 and C12 also need refiling, thumbnails and file
  writes from other modules.
- Who calls it: C1's import job; C5, C11 and C12.
- Status: done

### CC-002 · Rulings from the first merges
- Asked by: C2, C3, C5, C6, C7 and C17, 2026-12-16
- Change:
  - ImportStaging gains `source_root_id` and `source_relative_path`. Steps open source
    files through `storage.resolve`; `source_path` stays as history.
  - ThumbnailCache gains `machine_id`; rows are per machine.
  - `core/shared/exiftool.py` always starts ExifTool with the shipped `exiftool.config`
    (the private XMP section). C6's process-wide EXIFTOOL_HOME workaround is removed.
  - `runtime.open_engine(path, ...)` opens a database and starts the engine, so C17 never
    imports `core.db`.
  - Engine start calls `register(runner)` in every `core/<module>/jobs.py`, and with
    `resume=True` continues interrupted jobs.
  - The filewriter `service.py` imports BatchResult.
  - `pyproject.toml` packages `api` and the config and schema files.
  - Ownership additions in BUILDERS.md:
    - C6 sets `written_to_file` in PhotoTags and PhotoMarks, and adds `tag_write`
      revision rows to UniquePhotos.
    - C2 writes `MetadataEvidence.file_hash`.
    - C3 may update `UnreliableDates.date_score` and `date_level` when it rescores.
  - Confirmed as built:
    - C5 keeps a photo Pending in UnreliableDates after approval while it still needs a look (D-02).
    - C12 calls `images.run_make_thumbnails` after an edit, to raise the version.
    - Only the phone size is WebP.
- Status: done

### CC-003 · Sending photos to the delete vault
- Asked by: vault, ratings and merge, 2026-12-16
- Change:
  - Engine-only `vault.run_send_to_vault(ctx, photo_ids, reason)`, returning BatchResult.
    The reason is one of deleted, red_x, rejected, duplicate or other.
  - Ratings' Delete marked photos and archive's reject send photos to the vault through it.
  - Merge's direct DeletedFiles writes are to switch to it.
  - The sample library gains a backup root (16), where audit exports go (Q-45).
- Status: done (the merge switch is pending)

### CC-004a · Serving map files
- Asked by: places (L3), 2026-12-16
- Change: `places.get_map_file(ctx, relative)` returns `{path, size}` for world.pmtiles,
  area/<id>.pmtiles or fonts/<font>/<range>.pbf. The web layer serves it as GET/HEAD
  /maps/<relative> with range requests, never under /api (api.routes.FILE_FUNCTIONS).
  The web layer keeps importing services only.
- Status: done

### CC-004 · Wave-2 requests and sharing by person (decided 2026-12-16; to build)
Asked by: the wave-2 and later-group builders, and the operator (D-39). Each item names the owning
module. Contracts, stand-ins and the schema change first (one architect pass), then the owners build.

**Sharing by person (D-39)**
1. Schema: new `People(person_id PK, name UNIQUE NOCASE, is_operator, created_timestamp)`, with row 1
   being the operator. `SourceDirectories.owner_id` (default 1). Settings (L8) owns People:
   `list_people`, `add_person`, `update_person`. No logins in version 2.
2. imports: `set_source_owner(ctx, root_id, person_id)`, and the owner is shown on each source.
   archive sets `PhotoIds.owner_id` from the source's owner when it files a photo.
3. archive: `set_photo_owner(ctx, photo_ids, person_id) -> BatchResult`, audited, for photos already in
   the archive.
4. filters: a new rule kind `owner` (is / is not, several people), so "her photos 2020 on" can be an
   album now and shared in version 3.

**Archive calls other modules need**
5. `archive.run_add_revision(ctx, photo_id, root_id, relative_path, reason) -> file_hash` puts a new
   file in place and moves the old one to the Prior Revision Archive. One call serves check-in (L5),
   Apply rotations and straighten (C12), and merge's replace-a-file (C4).
6. `archive.run_move_archive_files(ctx, moves) -> BatchResult` makes pure folder moves without renaming,
   for storage's undo of Move into standard layout (L7).
7. After a refile, archive calls the engine-only `review.run_set_review_status(..., 'Reorganized')`.
8. At its finish step, archive calls `places.run_record_import_places(ctx, session_id)` (camera GPS
   and place names at import). It also calls `similar.start_find_similar(scope='photos', ...)` when
   the after-import setting is on and review is off.

**Read shapes**
9. PhotoSummary gains `has_issue`, `is_edited` and `stack_id` (null when not in a stack).
   `PhotoDetail.issues` becomes `IssueKind[]`.
10. filters: a `photo_ids` rule (for albums' check of filter albums), and `find_next_issue(ctx, after_photo_id)`.

**Ownership grants (BUILDERS.md)**
11. Similar photos (L4) may set `UniquePhotos.perceptual_hash` where it is NULL.
12. Review (C11) may create UnreliableDates rows for photos that have none.
13. Export and check-out (L5) owns its own Sidecars rows (exported / checked_in), its export roots and
    locations, and `DatabaseMetadata.sidecar_formats`. The schema gains `CheckOuts.outcome`,
    `CheckOuts.returned_checksum`, `CheckOutFields(check_out_id, field, sent, returned, conflict)` and
    `ExportLog.pixel_hash`.
14. Album export (L1) keeps its copies in its own FileLocations rows. Its last Refresh and last Rebuild
    come from finished jobs. Export settings may change on a protected album: albums' `update_album`
    lets the export fields through.
15. Merge (C4) writes no DeletedFiles rows itself. It calls `vault.run_send_to_vault` (CC-003).

**Smaller rulings**
16. TriageActions gains `photo_id` and `file_hash` becomes nullable, so a waiting photo can be
    favourited or given a red X.
17. ratings: `set_photo_text(ctx, photo_ids, title, caption)`. Check-in then compares title and
    caption too.
18. edits: engine-only `run_set_underwater(ctx, photo_ids, params)` (C16 stops writing PhotoEdits).
    The drawing maths for Quick Fix, Auto Enhance, red-eye and the underwater fix moves to
    `core/shared/edit_maths.py`, so thumbnails (C7) match the preview.
19. merge: `set_kept_copy` works for waiting photos. Rejecting waiting photos settles their similar
    group. `approve_merge` and `undo_merge` keep the `similar_stack` issue in step.
20. imports: `safe_to_delete_originals` counts a copy in staging (Spec 7). UtilityKey gains `import`
    for Run overnight. The filter reason stays a code, and the screens show it in words.
21. storage: archive and video roots may sit on network shares (Spec 3 allows a server). Only the
    database file must be local. The location's audit row may hold the path, as history only.
22. review: the spot-check status is Pending (C5's rule; the sample library follows). Camera-batch
    groups are camera plus day, per Spec 7.
23. web layer (C17): `GET /oauth/google` passes `state` and `code` on to
    `albumexport.set_google_sign_in_code`. `keyring` joins the dependencies.
24. Accepted as built: albums' Undo history reuses the original action. The red-eye radius is a
    fraction of the width. Every edit raises the thumbnail version. The colour estimate stands in for
    depth until an ONNX runtime is approved. Duplicate pHash and sharpness code moves to
    `core/shared/image_hash.py`.
- Status: decided; see the status after item 30.

**CC-004 additions (Utilities L2 and installer, decided 2026-12-16)**
25. Start calls for utilities. `imports.start_watched_folders`, `dates.start_check_archive` and the
    architect's `shared` database backup (`utilities` hands over to `core.shared.backup.start_backup`)
    each return a JobId. albums: `start_refresh_filter_albums(ctx) -> JobId` covers every filter album.
    UtilityKey gains `import` (Run overnight), handed to `imports.start_import` with the saved sources.
26. The engine starts the in-engine scheduler from `api/__main__` and stops it at shutdown.
27. Two engines on one database: each job records the process that runs it
    (`Jobs.runner_id` = machine_id + process start). `mark_interrupted` marks only jobs whose runner
    is gone. The scheduler heartbeat moves into DatabaseMetadata.
28. `core/shared/exiftool.py` honours a `PYPHOTO_EXIFTOOL` override before PATH. `keyring` joins
    the dependencies (also item 23).
29. Module discovery uses a fixed list in `core/__init__.py` (checked against the folders by an
    architecture test), so the frozen engine need not ship core and api as loose files.
30. The Import window's "Open Utilities" link opens the Utilities window.

**CC-004 status:** contracts, stand-ins and schema done (People with the operator as row 1,
SourceDirectories.owner_id, TriageActions.file_hash nullable, CheckOuts.outcome and
returned_checksum, CheckOutFields, ExportLog.pixel_hash, Jobs.runner_id, the scheduler heartbeat
columns, ChangeLog target `person`; IssueKind and Person in the shared shapes; `core.MODULES`;
`core/shared/backup.py`; the PYPHOTO_EXIFTOOL override; `keyring`). `review.set_review_status` is now
the engine-only `run_set_review_status`. Owners to build:
- settings (L8): add_person, update_person (list_people is built).
- imports (C1): set_source_owner, start_watched_folders; item 20 (staging copies in
  safe_to_delete_originals).
- archive (C5): set_photo_owner, run_add_revision, run_move_archive_files; the owner at filing;
  finish step calls places.run_record_import_places and similar.start_find_similar; refile calls
  review.run_set_review_status.
- filters (C8): the `owner` and `photo_ids` rule kinds (now NotBuilt in _check), find_next_issue.
- every module that builds a PhotoSummary (filters, review, archive, albums, places, similar, vault,
  ratings, edits, underwater, merge, checkout): has_issue, is_edited, stack_id.
- ratings (C10): set_photo_text; favourite and red X for waiting photos (item 16).
- edits (C12): run_set_underwater; underwater (C16) then calls it instead of writing PhotoEdits.
- places (L3): run_record_import_places.
- dates (C3): start_check_archive.
- albums (C9): start_refresh_filter_albums; update_album lets export fields through on a protected album.
- utilities (L2): hand watched_folders, check_archive, refresh_filter_albums and backup_database over
  to their new start functions (Run overnight's `import` is wired); heartbeat into DatabaseMetadata.
- merge (C4), review (C11), storage (L7), checkout (L5), similar (L4), albumexport (L1): items 11-15,
  17 (check-in compares title and caption), 19, 21 and 22 as written.
- web layer (C17): items 23 and 26. Screens: item 30, the owner on sources.
- architect: items 18 and 24's core/shared/edit_maths.py and image_hash.py; item 27's runner_id
  recording and mark_interrupted by runner.

### CC-005 · Rulings from the CC-004 and migration builds (decided 2026-12-16)
1. Review status: a review decision's own refile keeps the decision's status (Corrected /
   Approved). "Reorganized" is set only by the migration, for version 1 rows.
   `review.run_set_review_status` stays engine-only with no caller (CC-004 item 7 dropped).
2. Archive raises `PhotoIds.thumbnail_version` when it adds a revision (ownership grant).
3. `run_move_archive_files` refuses a name clash with CONFLICT, as the contract says. A JPEG turned
   by Apply rotations is re-encoded at quality 100 on a new revision; the original stays in the
   Prior Revision Archive.
4. Migration: Google Photos export starts off after a migration, matching D-16 for new databases.
5. Migration: album copies made by version 1 are recognised by album export when names and sizes
   match, so the first Refresh doesn't make them again (album export, to build). Dropped v1 tables
   get their own TableAction `dropped` (migration, to build).
6. Underwater: `edits.run_set_underwater` gains `params_by_photo` so a fix over several photos is
   one Undo step (edits, to build).
7. Album export: the Google sign-in return address is the engine's own `/oauth/google` on its
   actual port (album export and web layer, to build).
8. `ratings.set_photo_text` on a waiting photo works once archive has its PhotoFields row (done in
   the archive group). The contract keeps NOT_FOUND for unknown photos only.
9. The filter bar gains a `whose` section in `filters.FilterBarShortcuts` (filters, to build).
- Status: decided; items 5-7 and 9 to build.

### CC-006 · Large sidecars kept as files, not database bytes
- Asked by: the architect, 2026-12-16, after the first real import (1,270 photos with 841 `.myb`
  sidecars of 1-73 MB, 6.4 GB in all, put the database at 6.8 GB mid-import)
- Change:
  - Schema version 2. `Sidecars.content` may be NULL; new columns `root_id` (StorageRoots) and
    `relative_path`, with a CHECK that a row has bytes or a place. `open_database` upgrades a
    version 1 database in place (Sidecars rebuilt, every row kept with its bytes).
  - `core/shared/sidecars.py`: `INLINE_LIMIT` (64 KB), `measure`, `path_of`, `read_bytes`.
    A sidecar up to the limit keeps its bytes in content; a larger one of any kind is recorded
    by place, SHA-256 and size, and is never read into memory whole.
  - Imports (C1): the scan records a large sidecar at its source root and relative path
    (unpaired ones too). The read step loads bytes only for `.picasa.ini`.
  - Archive (C5): filing copies a kept file's large sidecars beside its archive file (or in the
    import staging area while it waits) as `<photo's archive stem><own extension>`, read back
    and checked; approval, refiling, Rename archive files and `run_move_archive_files` move them
    with the photo. Archive may update `Sidecars.root_id` and `relative_path` of original rows.
  - Checkout (L5): export copies a large sidecar from its file; exported and checked-in
    versions over the limit are recorded at their place in the export folder.
- Why: the database must stay small and fast whatever companion files a folder holds.
- Who is affected: imports, archive, checkout; any reader of `Sidecars.content`.
- Left for later: the delete vault does not move a photo's large sidecars with it (they stay in
  the archive folder); copies that were not kept keep pointing at their source.
- Status: done
- Reversed in part by CC-058 (2026-12-18): no sidecar is written into the archive any more; the
  archive copies, the moves with the photo and the export copy from a file are gone. Schema 6.

### CC-007 · A revision reason for metadata upgrades
- Asked by: merge (C4), 2026-12-16, building `start_metadata_upgrades`; approved by the architect
- Change: `archive.RevisionReason` gains `metadata_upgrade` (service, stand-in, `REASONS`,
  types.ts). `UniquePhotos.revision_reason` has no CHECK on its values, so the schema stays at
  version 2. `merge.start_metadata_upgrades` files each better copy with it, then submits a
  `dates.start_rescore` job for the upgraded photos (its id is `rescore_job_id` in the job result).
- Why: an upgrade must be told apart from an operator's Keep this one instead (`replace_copy`).
- Who is affected: archive (C5), merge (C4), the screens' generated types.
- Left for later: `start_rescore` skips photos already accepted (not Pending in Needs review), so
  an auto-accepted photo keeps its old score after an upgrade until the dates contract can rescore it.
- Status: done

### CC-008 · What the Import window's boards show
- Asked by: the Import window board-parity build (C15 screens), 2026-12-16; small, made with it
- Change (fields added; nothing removed or renamed):
  - `imports.SourcePreview` gains `album_folders` (folders below the source that become albums
    inside `new_album`) and `bytes` (the size of the photos and videos to import);
    `imports.ImportPreview` gains `bytes` (their sum), for "about 3.2 GB needed".
  - `imports.ImportTotals` gains `dates_to_check`: kept photos of the import with a date level of
    3 or worse (they are in Needs review).
  - `imports.ImportFile` gains `went_to`: the folder (relative to its disk) its photo is in now,
    the date folder once filed or the staging folder while it waits; None when not copied.
  - `archive.WaitingPhoto` gains `staged_in` (the staging folder its copy waits in, relative to its
    disk) and `album` (the folder-tree album it joins, "Source › Sub-album", or None).
  - `imports.DEFAULT_SKIPPED_FOLDERS` (added later the same day): the 15 folder names on the
    ImportStart board (@eaDir, .git, node_modules, $RECYCLE.BIN, Thumbnails, .thumbnails, __MACOSX,
    System Volume Information, .Trash*, cache, tmp, Previews, Lightroom Previews.lrdata,
    .picasaoriginals, Backup*). Spec 3 has no list. `get_import_settings` returns them, and a scan
    skips them, while the stored list is empty and has never been changed (no ChangeLog row for the
    setting), so new and never-edited databases get them; an edited list, even an empty one, stands.
    A name with * or ? matches as a pattern. No schema change: `ignored_directories` stays '[]'.
  Real code, stand-ins, contract tests and types.ts updated together.
- Why: the ImportStart, ImportRunning, ImportHistory and ImportApprove boards show these (the new
  album "with 6 folders", "about 3.2 GB needed", "Dates to check", the Went to column, "Now in"
  and "Album" beside a waiting photo).
- Who is affected: imports (C1), archive (C5), the screens' generated types. No schema change.
- Not done: the boards show each source's folder ("~/Scans/Dad's slides"); D-30 keeps paths from
  coming back out of the contracts, so the row shows the source's kind instead.

### CC-009 · Day headings name their place
- Asked by: the Photo Review board-parity build, 2026-12-16 (boards PhotoReview*, "Friday 14 June 2019 Venice")
- Change: `filters.PhotoGroup` gains `place: NotRequired[str | None]`. A heading at the `day` level
  carries the city most of its photos were taken in (approved PhotoGPS rows; ties by name), or None
  when none of them has a city (also under a country, region or city heading, which already
  names it). Other levels leave it out. Real module, stand-in, contract test
  (`test_day_groups_name_their_place`) and types.ts.
- Why: the boards show the place beside each day heading; the screens cannot work it out from
  the photo summaries.
- Who is affected: filters (C8), the screens' grid headings.
- Status: done

### CC-010 · All photos shows the photos still in Needs review
- Asked by: the architect, 2026-12-16, after the Photo Review board parity (313 archived photos of the
  operator's archive have flagged dates; the PhotoReview board shows their level badges in the grid)
- Change: `filters.get_node_filter("library:all")` returns an empty filter with `include_in_review`
  on (real module and stand-in; contract test `test_all_photos_includes_photos_in_review`). The
  general rule is unchanged: other nodes and filters leave photos in review out unless their switch
  is on. Photo Review starts on All photos with that switch on, and an empty filter that has it on
  is kept when filters are combined (screens `combineFilters`).
- Why: an archived photo whose date waits for review must still be seen, with its level badge.
  Leaving every Pending photo out of every view (tried) breaks about 40 contract and module tests
  that rely on the rule, so only All photos changes.
- Who is affected: filters (C8), the screens' Photo Review. Photos waiting for approval show in
  All photos too.

### CC-011 · The filter window's Library line and Date quality lines
- Asked by: the Filter window board-parity build (C14 screens), 2026-12-16; approved by the architect the same day
- Change (added; nothing removed or renamed):
  - `filters.RuleKind` gains `library` (`root_ids`, a new `FilterRule` field: imported from these sources,
    `ImportStaging.source_root_id`), `date_conflict` (no value: date level 4, the Dates disagree issue, or a
    `DateEvidence` row with `is_conflict` that is not ignored), `date_flag` (`issues`, only those in the new
    `filters.DATE_FLAGS`: midnight, lone date, batch-stamped time, stale sidecar, sidecar date from the modified
    date, unset clock, impossible date, outlier), `folder_reliability` (`number_ranges` 0..100: the original
    folder's `FolderReliability.reliability` in per cent; a folder without a row matches none),
    `folder_photos` (`number_ranges`: dated photos in the same original folder, the photo included, as Needs
    review's related_min counts them), `accepted_by` (`words`: the current revision's `date_source`, or the
    review row's `date_source` or `flag_reason`, any case) and `status_keyword` (`words`: a live tag whose name or
    path is one of them, any case). Spec 3's review filters, on the filter window as its board shows them.
  - Each is checked (INVALID_INPUT naming the node), compiled to SQL, described in preview sentences, and
    served by the stand-in (library by the sample folders' sources; no folder reliability rows).
  Real module, stand-in, contract test (`test_library_and_date_quality_rules`), module tests
  (`tests/modules/filters/test_date_quality.py`) and types.ts.
- Why: the FilterFinalWindow and FilterFinalAdd boards show Where › Library and these Date quality lines.
- Who is affected: filters (C8), the screens' filter window, bar checklist and album filter builder.
  No schema change.

### CC-012 · Delete marked photos says why each photo is marked
- Asked by: the Delete/Utilities/Map/Settings/Help board-parity build, 2026-12-16 (boards
  DeleteMarked, DeleteKept: "Similar shots you decided on · Kept 'X' instead", "Copies of photos
  you keep · Copy of 'X'", "Marked with D in Photo Review · Marked 14 Dec 2026")
- Change: `ratings.RedXList` gains `reasons: list[RedXReason]`, one per item in the same order.
  `RedXReason` = photo_id, reason ("similar" | "copy" | "marked"), kept_photo_id, kept_name,
  title, file_size, marked. "similar"/"copy" when the photo is in a similar or duplicate group
  (SimilarGroups) with a photo that is kept (no red X, not in the vault; the one decided "keep"
  first); otherwise "marked". Real module, stand-in (all "marked"), contract test
  (`test_red_x_list_says_why_each_photo_is_marked`), module tests and types.ts.
- Why: the boards group the photos by why they are marked and name the kept photo and the size.
- Who is affected: ratings (C10), the Delete marked photos window. No schema change.
- Status: done

### CC-013 · Settings › Keys: changed keys are kept
- Asked by: the same build (Spec 7, Settings › Keys: "every key can be changed")
- Change: `settings.get_key_bindings(ctx) -> dict[str, str]` and
  `settings.set_key_bindings(ctx, bindings) -> dict[str, str]`: the action → key map of keys the
  operator changed (empty means every key is standard). Kept under "key_bindings" in
  DatabaseMetadata.photo_review_state, so no schema change; a change is audited once. INVALID_INPUT
  for more than 200 entries, empty or over-long names or keys, or one key given to two actions
  (case ignored). Real module, stand-in, contract tests, module test and types.ts.
- Why: Spec 7 lists a Keys page; no setting held changed keys.
- Who is affected: settings (C14), Photo Review's key handling (the screens pass a changed key on
  as the standard one).
- Status: done

### CC-014 · A migrated archive is read as 3.0's import reads it
- Asked by: the architect, 2026-12-16 (migration follow-up: after a migration from 2.x the 3.0 database had no camera,
  size or date evidence, so dates were not scored by 3.0's rules); decided the same day: Needs review exactly as an
  import (level 2 too), and photos filed under a different date are flagged, never moved by the migration
- Change (added; nothing removed or renamed):
  - `imports.run_read_step(ctx, session_id, limit=100) -> StepProgress` (engine-only): step 2 for files already listed
    in a session (Staged, step 'found'), with the import's read code on the lent worker pool (`core.shared.workers`).
    A file is opened through its source root and relative path and only read; a row without file times takes them
    (and its size) from the file; folder words come from source_path.
  - `archive.run_reread_step(ctx, session_id, limit=100) -> StepProgress` (engine-only): each 'scored' file whose
    file_hash is in UniquePhotos fills its photo's empty PhotoFields (filing's field rules); its current version sets
    the photo's date score, level and precision. A photo that needs a look by filing's own rule (level 2 or worse,
    no date found, before 1900) gets a Pending UnreliableDates row as filing makes it, exactly as an import would;
    so does a photo whose scored date differs from the date its archive copy is filed under (flag_reason "filed
    under a different date"; its review row's level is at least 2, Quick review, because a Pending row at level 1
    waits in no queue). A Pending row it already has takes the new score and suggestion. No file is moved: the
    review decision moves it. A photo whose date the operator corrected or accepted (a review row not Pending, date source
    operator, score 100, or a 2.x date_correction / manual_correction / exif_edit revision) keeps its date, score and
    review rows. Nothing is read, moved or changed on disk. Step 'filed', status Archived.
  - `migration.ArchiveRead` (files, failed, with_camera, with_size, levels [5 counts], to_review, filed_elsewhere,
    kept_dates) and
    `MigrationReport.archive_read: ArchiveRead | None` (None until the read is done).
  - The migration job gains a last, resumable step: it lists every archive file (each version outside the delete
    vault) in an import session of its own ("Archive read after migration", no job_id, so a new migration may still
    replace it), then calls `imports.run_read_step` → `dates.run_score_step` → `archive.run_reread_step` until each
    reports nothing remaining. Progress reads "Reading the archive's files: n of m" in the migration window. The rows
    keep the place each photo was first found (2.x source_path) so the archive's own date folders, made from 2.x's
    date, are never read as evidence. One audit entry (job, archive_read) and a section in the text report.
  Real code, stand-ins, contract tests (`test_read_step_for_a_listed_session`, `test_reread_step_for_a_finished_import`,
  `test_report_counts_the_archive_files_read`), module tests (`tests/modules/migration/test_archive_read.py`) and
  types.ts.
- Why: the brief asks for what 3.0's import would know (camera, pixel size, quality inputs, date evidence) without
  duplicating the import's code; migration may use other modules only through their service.
- Who is affected: imports (C1), archive (C5), migration (L9), the screens' migration window and generated types.
  No schema change.
- Not done: perceptual hashes are left to Find similar photos, which makes every missing one; sharpness is never
  stored (worked out from the file when needed). Camera GPS read here is placed by places' start-up catch-up
  (version-2 cff21b3), not by this step.
- Status: done

### CC-015 · Recent imports show every photo the import brought in
- Asked by: the architect, 2026-12-17 (fresh-library walk: right after a first import of 66 photos the sidebar said
  All photos 66 but Recent imports 62; the 4 photos dated only by their file name wait in Needs review and were left
  out, so the import looked as if it had lost photos)
- Change: `filters.get_node_filter` returns `include_in_review` on for `library:recent` and for each `session:<id>`
  node (real module and stand-in), and `list_tree_nodes` counts a session's photos the same way. Contract test
  `test_recent_imports_include_photos_in_review`; module test `tests/modules/filters/test_fresh_import.py` through a
  real import. No shape, signature or schema change.
- Why: an import's own list must show all it brought in, as All photos does since CC-010; the photos waiting in
  Needs review show there with their level badges.
- Who is affected: filters (C8), the screens' sidebar and the filter window's Import session line.
- Status: done

### CC-016 · A new library groups Photo Review by day
- Asked by: the architect, 2026-12-17 (fresh-library walk: the first All photos tab opened "No groups", while the
  PhotoReview board shows day headings such as "Friday 14 June 2019 Florence")
- Change: `filters.get_filter_defaults` gives `default_group_by` `["day"]` until the operator sets another (real
  module and stand-in); a grouping the operator chose, `[]` (no groups) included, is kept as before. The screens
  already open the first tab with this default. Contract test `test_filter_bar_shortcuts_and_defaults` in
  `tests/contracts/test_filters.py`. No shape, signature or schema change.
- Why: the first open of All photos must look as the boards do.
- Who is affected: filters (C8), the screens' first tab.
- Status: done

### CC-017 · Holidays from any country or religion, and a whole country at once
- Asked by: the operator, 2026-12-17 ("where is Thanksgiving and all the other US holidays? We should be able to
  select which ones ... other country holidays should be addable too"); built by the holidays-page builder.
- Change: two new calls in `core/filters/service.py`, real module and stand-in:
  `list_holiday_calendars(cursor, page_size) -> Page[HolidayCalendar]` (Everywhere, the religions, every country and
  stock market of the catalogue, with how many holidays each offers and how many are in the calendar) and
  `add_calendar_holidays(calendar, include_optional=False) -> CalendarHolidaysAdded` (every public and religious
  holiday of one calendar not in the calendar yet; optional days too when asked). New shapes `HolidayCalendar` and
  `CalendarHolidaysAdded`. The catalogue behind `find_library_holidays` is now the open-source `holidays` library
  (pinned 0.111 in `pyproject.toml`, bundled by `packaging/pyphoto-engine.spec`), as Spec 3 says: library keys are
  `"<calendar>:<name>"` ("US:Thanksgiving Day", "Jewish:Hanukkah"); each year's date is looked up in the library for
  that year. The first catalogue's keys ("thanksgiving_us", "christmas") are still taken, and stored ones are moved
  to the new keys on first use (audited, names kept). No schema change. Contract tests
  `test_holidays_calendar_and_rule` (new key form, old key still taken) and
  `test_holiday_calendars_and_adding_a_whole_calendar` in `tests/contracts/test_filters.py`; types in
  `screens/src/api/types.ts`.
- Why: the catalogue was a short hand-written stand-in (no MLK Day, Juneteenth, Hanukkah, Eid, Diwali), and adding
  a country's holidays one by one is slow; the product may be used worldwide.
- Who is affected: filters (C8), the screens (Settings › Holidays, the Filter window's Holidays rule).
- Amended 2026-12-17 (operator: whole-country adds brought "Christmas Day" and "New Year's Day" beside the starter
  Christmas and New Year): a library holiday that falls on the same day as a library holiday already in the
  calendar in every year from 2020 to 2030, and shares a word of its name, is a copy. `add_calendar_holidays` leaves
  copies out and lists them in the new `CalendarHolidaysAdded.same_days` (`SameDayHoliday`: library_key, name,
  same_as); `add_holiday_from_library` refuses one with CONFLICT, details `same_as`. Own dates never count, and
  holidays that share a day by rule but not a name (Canada's Thanksgiving, the US's Columbus Day) are not copies.
- Status: done

### CC-018 · Two kinds of album; a smart album owns its rules
- Asked by: the operator, through the 3.0 album boards (D-44: hand-picked and smart only; "Who can see it" and the
  rules sit in the album's own right panel); built by the album-engine builder.
- Change: `Albums.membership` is `hand_picked` or `filter` (the screens call it Smart); the third kind `none` (an
  album that only holds albums) is gone: such an album is hand-picked with no photos of its own. A smart album keeps
  its own rules in the new column `Albums.rules_json` (a C8 `Filter`); `filter_id` and `scope` are gone, and "where
  its filter looks" is now an ordinary rule: In album <album>, with what is inside it. In `core/albums/service.py`
  and `core/contracts/shapes.py`: `Album` loses `filter_id` and `scope`; `AlbumDetail`, `NewAlbum` and `AlbumChange`
  gain `rules: Filter | None`; `PhotoAlbum` loses `filter_id` and `scope`;
  `create_album_from_filter(name, filter, parent_id, group_by=None)` (no `scope`) makes a smart album with a copy of
  the filter and no saved filter; `set_album_membership(album_id, membership, rules=None)` (rules needed for smart,
  refused for hand-picked); draft `create`/`convert`/`set_settings` payloads carry `rules`;
  `start_update_filter_albums` is removed. Rules are checked like a filter (INVALID_INPUT, field `rules`). The
  self-reference rule: rules may name an album above the album with what is inside it; naming the album itself or an
  album inside it, or reaching it through other smart albums' rules, is CONFLICT, on create, change, convert and
  move (a move is checked as the tree would be after it). Names stay unique across the archive, case ignored. Real
  module (`_members`, `_ops`, `_make`, `_read`, `_drafts`), stand-in, `core/shared/fakes.py` (Trips hand-picked;
  Venice 2022 and Best of carry their rules) and the C8 compiler (`core/filters/_query.py` reads `rules_json`).
  Contract tests `test_only_two_kinds`, `test_smart_album_owns_its_rules`,
  `test_self_reference_through_in_album_is_refused` and `test_convert_merge_and_save_as_album` (no saved filter
  made) in `tests/contracts/test_albums.py`; module tests `tests/modules/albums/test_smart_rules.py`.
- Why: with a shared saved filter, editing one album's rules silently changed every album using the filter, and
  "where it looks" was a second, hidden filter; the boards show one album, one set of rules.
- Who is affected: albums (C9), filters (C8: `In album` evaluation, saved filter usage), the screens (album editor,
  Save as album), albumexport only through `membership` (unchanged values `hand_picked`/`filter`).
- Status: done

### CC-019 · Who can see an album
- Asked by: the operator, through the album boards' "Who can see it" (shared with Anna and Sam); built by the
  album-engine builder.
- Change: new column `Albums.shared_with` (JSON list of person IDs, default `[]`); `Album` (so `AlbumNode` and
  `AlbumDetail`) gains `shared_with: list[PersonId]`; new call
  `set_album_shared_with(album_id, person_ids) -> AlbumDetail` in `core/albums/service.py`, real module and stand-in:
  the list is kept in order without repeats and without the operator (person 1); every person must exist
  (NOT_FOUND); at most `MAX_SHARED_WITH` (100, INVALID_INPUT); audited; allowed on a protected album (it changes who
  sees, not what is in it). A person later removed drops out of the list as read. Stored only: nothing reads it to
  hide photos yet (the 4.0 server will). Contract test `test_set_album_shared_with` in
  `tests/contracts/test_albums.py`; module tests `tests/modules/albums/test_shared_with.py`.
- Why: the per-person archive views (partner, family) start from albums shared with someone.
- Who is affected: albums (C9), the screens (album right panel).
- Status: done

### CC-020 · Saved filters become smart albums (schema 3)
- Asked by: the operator, with CC-018 (a saved filter is now only a suggestion filter or a system filter).
- Change: schema version 3 (`core/db/schema.sql`, `SCHEMA_VERSION = 3`); `open_database` upgrades a schema 2
  database in place in one transaction (`core/db/upgrade_v3.py`): (a) each filter album gets its own copy of its
  saved filter's rules, its scope folded in as "and In album <parent> (or <top album>), with what is inside it" (a
  top-level album looked everywhere already; a missing saved filter gives rules that match nothing); (b) `none`
  albums become hand-picked (Write as tags on); (c) each of the operator's saved filters that no album used, as its
  filter or suggestion filter, becomes a top-level smart album with the same name ("<name> (smart)",
  "(smart 2)"... when taken), last at the top level, Write as tags off, no grouping; (d) the operator's saved filters
  are deleted except suggestion filters and ones this app cannot read (2.x query formats copied by the migration
  tool); system filters stay; (e) filter-bar shortcuts to a deleted filter are dropped, and a viewer tab on one
  opens the album made from it or the first album that used it. Anything failing leaves the database at schema 2.
  10,000 albums upgrade in well under a second. In C8 (`core/filters/service.py`): `list_filter_usage` and
  `used_in_count` count suggestion use only; `preview_update_saved_filter` returns an empty page after its checks
  and `update_saved_filter` never starts a job (`job_id` always None); `delete_saved_filter` refuses while a
  hand-picked album takes suggestions from it (details `albums`); `find_search_suggestions` offers system filters
  only; `delete_holiday` also refuses while a smart album's rules use the holiday (details `filters`: saved filter
  IDs, `albums`: smart album names). Tests: `tests/modules/albums/test_upgrade_v3.py` (every rule, a failed
  upgrade, 10,000 albums), `tests/contracts/test_filters.py` (`test_saved_filters_system_locked_and_in_use`,
  `test_changing_a_saved_filter_never_changes_an_album`, `test_holidays_calendar_and_rule`),
  `tests/db/test_schema.py`.
- Why: CC-018 leaves a saved filter with no album to drive; the operator's own filters should not be lost, so each
  becomes the smart album it would have been.
- Who is affected: the database (schema 3), filters (C8), albums (C9), the screens (Saved filters page, sidebar).
  The migration tool (L9) is unchanged: it copies 2.x SavedQueries as they are, so after a migration they are left
  as saved filters (step d keeps what it cannot read).
- Status: done

### CC-021 · Every listed album carries its count with what is inside it
- Asked by: the operator, through the album mockup ("Italy 486": an album that only holds albums shows the
  photos inside it); built by the albums builder (D-44).
- Change: `photo_count_with_sub_albums: int` moves from `AlbumDetail` to `AlbumNode`, so `list_albums`,
  `list_pinned_albums`, `list_recent_albums` and `find_albums` carry it: the distinct photos of the album and of
  every album inside it, by the same rule the album's view uses (not in the vault; photos still in review
  count). An album with nothing inside it has the same number as `photo_count`. `AlbumDetail` keeps it
  through `AlbumNode`. A branch of hand-picked albums is counted in one query.
- Why: the cover wall, its group headings and the album list show it; without it an album that only holds
  albums read 0.
- Who is affected: albums (C9, real module and stand-in), the Albums tab.
- Status: done

### CC-025 · Album export: two Refresh modes, set by sync deletions
- Asked by: the operator, 2026-12-17 ("If SYNC is on then I would do the changes 1-3. If Sync is off, then dump and
  ignore what is there"); built by the album-export builder.
- Change, in `core/albumexport/service.py` (real module and stand-in):
  - `ExportPlan` gains `missing: int` (the album's copies gone from the folder or damaged, put back), `extra_files:
    list[str]` (files in the export folder the album did not make, paths below it), `left_alone: list[LeftAlone]`
    and `mirror: bool` (Refresh keeps the folder exactly like the album). New shape `LeftAlone` {path, why:
    "system" | "link" | "other_album"}. Rebuild's plan has `mirror` false and the new lists empty.
  - `start_refresh_export(ctx, album_id, remove_files: list[str] | None = None)`: the preview's `extra_files` the
    operator confirmed. Only those, still there and still not the album's, are removed; INVALID_INPUT when not a
    list of paths. The job result gains `put_back`, `extra_removed` and `extra_kept`.
  - `preview_refresh_export` may answer PRECONDITION_FAILED (sync deletions on and the export folder is not there,
    such as a card not plugged in); it reads the folder, never writes it.
  - Behaviour: sync deletions on reads the folder (a Meural card: only meural1 to meural4), puts back missing or
    damaged copies (size differs from the archive file), removes members that left and the confirmed extra files.
    OS files (dot names, Thumbs.db, desktop.ini, System Volume Information, $RECYCLE.BIN, hidden/system on
    Windows), links (never followed, never removed) and other albums' copies at the same root are left alone;
    a new member's copy already there with the right size is still recognised (CC-005 item 5), not listed.
    Removals and put-backs are recorded through the audit route (fields `export_extra_removed`,
    `export_copy_put_back`). Sync deletions off: copies only, nothing checked or removed. Refresh all exports
    removes no extra file (no preview), counting them in `extra_kept`. Google Photos: the app's copies missing from
    its album are put back during the Refresh (the scope `photoslibrary.readonly.appcreateddata` is added to the
    sign-in; a sign-in made before cannot list the album, which is reported and the rest goes on); photos added
    some other way are left alone (Google does not let the app see or remove them). No schema change; the stored
    setting stays `sync_deletions`.
- Tests: contract tests `test_refresh_has_two_modes_set_by_sync_deletions`, `test_remove_files_must_be_a_list_of_paths`
  and the updated plan shapes in `tests/contracts/test_albumexport.py`; module tests
  `tests/modules/albumexport/test_sync_modes.py`; Vitest in `screens/src/albumexport/ExportWindow.test.tsx`; types
  in `screens/src/api/types.ts`.
- Who is affected: albumexport (L1), the Export to a photo frame window, and the album editor's Export section
  (albums/ExportSection.tsx: its Refresh starts without a preview, so it removes no extra file; it should show
  `RefreshPreview` from albumexport/ExportWindow.tsx and pass `remove_files`, and name the setting with
  `MIRROR_WORDS`).
- Status: done

### CC-026 · Every archive has a delete vault and prior revisions; a place chosen by hand gets its own folder
- Asked by: the operator, 2026-12-17 (on an empty-start install, Delete answered "No photo was moved to the delete
  vault. 2 could not be moved: no delete vault has been set up (and others)"; then "it did not create a top layered
  name, so i got all the years there vs. a DELETE Vault/YYYY"); built by the delete-vault builder, acting for the
  architect.
- Change, in `core/storage/service.py` (real module and stand-in):
  - New shapes `SpecialKind` ("delete_vault" | "prior_revision"), `EnsuredRoot` {root, created, folder_name,
    untidy} and `TidyPreview` {root_id, needed, files, missing, place, folder}.
  - `get_root_in_use(ctx, kind) -> EnsuredRoot`: the first active root of the kind this computer can write to; with
    no active root of the kind, a new one in "<archive folder> - Delete vault" or "<archive folder> - Prior
    revisions" beside the first archive disk's folder, on the same disk (never inside the archive folder, never on
    another disk). PRECONDITION_FAILED with details `needs` "choose_folder" (cannot be made there, or the root in
    use is missing or read-only) or "locate" (this computer does not know where it is; `root_id`).
  - `set_root_place(ctx, kind, location) -> EnsuredRoot`: the place chosen by hand gets the app's own "Delete
    vault" or "Prior revisions" folder inside it (the place itself when it is empty and already has that name, any
    case); it becomes the root in use and the kind's other active roots are retired (their files stay; restore
    works from them). INVALID_INPUT inside an archive or video disk.
  - `preview_root_place(ctx, kind, location) -> str`: the full folder set_root_place would use, shown before saving.
  - `preview_vault_own_folder(ctx, root_id) -> TidyPreview` and `set_vault_own_folder(ctx, root_id) -> TidyPreview`:
    a delete vault whose folder is not its own (its name does not end in "Delete vault") moves only the files it
    recorded (DeletedFiles rows still in the vault, not erased) into "<folder>/Delete vault/" with the same relative
    paths, points the root there, removes year folders it emptied, and puts every file back when anything fails
    (EXTERNAL_FAILED). CONFLICT when already tidy. Each move is recorded (field `vault_tidied` on the photo) and the
    location change on the root.
  - `set_root_location` on an archive disk also makes the delete vault and prior revisions defaults when the kind
    has no active root (silently left for get_root_in_use when they cannot be made).
  - D-30 exception, asked by the operator: `TidyPreview.place`/`folder` and `preview_root_place` return folders the
    operator chose, to show them on screen.
- Engine: `vault` (send) and `archive` (run_add_revision: applied rotations, better copies, check-ins) ask
  `storage.get_root_in_use` instead of failing with "no ... has been set up". The audit purge's "no backup storage"
  message now says where to add one (a backup disk is the operator's choice: never made silently).
  Decided not to make by default: backup disks (a backup on the archive's own disk protects nothing), video disks
  (only when videos are kept apart), album and export folders (chosen per album or export).
- Tests: contract tests `test_root_in_use_and_the_default_beside_the_archive`, `test_a_chosen_place_gets_its_own_folder`,
  `test_a_vault_is_tidied_into_its_own_folder_once` in `tests/contracts/test_storage.py`; module tests
  `tests/modules/storage/test_defaults.py`; archive, edits, ratings and storage module tests updated (storage is real
  where a revision or a delete needs it); Vitest `screens/src/settings/place.test.tsx`, `screens/src/state/failureWords.test.ts`
  and the CC-026 block in `screens/src/delete/delete.test.tsx`; types in `screens/src/api/types.ts`.
- Who is affected: storage (L7), vault, archive (C5), Delete marked photos (asks for a place when the vault cannot be
  made), Settings › Archive and disks (shows the defaults, moves them, tidies a vault), every screen that said
  "(and others)" or showed only the first failure's reason (state/failureWords.ts).

### CC-028 · Crop for me: suggested crops in the edit view
- Asked by: the operator, 2026-12-17 ("Auto crop would be a nice feature"; all three kinds approved); built by
  the crop-suggestions builder.
- Change, in `core/edits/service.py` (real module and stand-in):
  - New function `find_crop_suggestions(ctx, photo_id, kinds: list[CropSuggestionKind] | None = None,
    angle: float | None = None, shape: CropShape | None = None, orientation: CropOrientation | None = None)
    -> CropSuggestions`. Read-only: nothing is saved and no file is written. Errors: NOT_FOUND, INVALID_INPUT (a
    video, an empty or unknown kinds list, angle outside -45..45, an unknown shape or orientation),
    EXTERNAL_FAILED.
  - New shapes `CropSuggestions` {photo_id, angle, suggestions: list[CropSuggestion], notes: list[str]},
    `CropSuggestion` {kind, crop: CropParams, angle: float | None, reason}, `CropParams` {shape, orientation,
    left, top, right, bottom} (a crop instruction's settings, taken by add_edit and update_edit as they are);
    choice lists `CropSuggestionKind` ("corners" | "border" | "framing"), `CropShape`, `CropOrientation`.
  - Kinds: corners (offered whenever the photo is straightened: the largest crop with no empty corner, in the
    photo's shape or the crop shape chosen; exact geometry mirroring `edit_maths.straighten`); border (a scanned
    print's plain white, black or grey border, with `angle` set to the straighten angle that squares the print;
    none on ordinary photos, with the note "No scanner border was found."); framing (the faces, else the most
    eye-catching part, on the thirds or in the centre; a face is never cut; at least 70% of the photo kept
    unless the subject is tiny; the photo's own shape, then 4:3, 3:2, 16:9 and square, a shape the same as the
    photo's own left out).
  - The crop's frame: fractions of the crop tool's picture, the photo upright with every active instruction
    but its crop, straightened by `angle` (the photo's saved straighten when None; a border suggestion's own
    angle for that suggestion). This is how the photo is drawn when its crop comes after its straighten.
  - New dependency `opencv-python-headless==4.14.0.94` (pinned in pyproject.toml; 5.x no longer ships the Haar
    face cascade). Offline: the face detector is OpenCV's own `haarcascade_frontalface_alt2.xml`, bundled by
    `packaging/pyphoto-engine.spec`; saliency is computed with numpy. Frozen engine grows by about 150 MB
    on disk (about 60 MB compressed).
- Tests: contract tests `test_crop_suggestions` and `test_crop_suggestions_refuse_bad_input` in
  `tests/contracts/test_edits.py`; module tests `tests/modules/edits/test_autocrop.py` (corners drawn through
  the engine with no blank pixel, generated scans, ordinary photos with no border, framing, timing, read-only);
  types in `screens/src/api/types.ts`.
- Who is affected: edits (C12), the Edit view (a "Crop for me" button: not built yet).
- Status: done

### CC-029 · Exports look as the photo does in the app
- Asked by: the operator through the editor builder, 2026-12-17 (exports ignored crops and other edits: checkout
  applied only the straighten angle, album copies were the archive file's bytes); built by the export builder,
  acting for the architect.
- Change:
  - `core/images/service.py` (real module and stand-in), engine-only:
    - `run_get_edit_state(ctx, photo_id) -> str`: "" when the photo shows exactly as its file (no edit
      instruction, no turn of its own; videos and RAW files always ""), else a fingerprint of its turn and
      instructions that changes when they change.
    - `run_write_edited_copy(ctx, photo_id, destination: str) -> str`: writes the photo at full size as the app
      shows it to an absolute file path: every instruction and the turn drawn, in the file's own format (JPEG
      quality 95), upright with orientation flag 1, EXIF (dates, GPS, camera) and colour profile kept, embedded
      XMP left out (it may hold the old orientation and the app's own instructions); with state "" the file's
      bytes are copied. INVALID_INPUT (destination not absolute), NOT_FOUND, EXTERNAL_FAILED, PRECONDITION_FAILED.
  - `core/checkout/service.py` (real module and stand-in):
    - New choice list `ExportPicture` ("edited" | "original"); `preview_export` and `start_export` gain
      `picture: ExportPicture = "edited"` (last parameter; INVALID_INPUT for anything else). "original" sends the
      archive file byte for byte, with a warning when the photo has edits.
    - `ExportItemPreview.image_action`: "copy_straightened" is replaced by "copy_edited" (drawn with every edit).
    - Behaviour: quarter turns no longer stay the orientation flag of an edited copy (the copy is upright, flag 1;
      enriched mode writes Orientation 1 into it). Approving a check-in whose picture changed, when the copy went
      out drawn with edits, takes those edit instructions off the photo (edits.remove_edit) and turns it
      (edits.update_orientation) so its new file shows with only the turns made since it went out (mirrored flags
      are left as they are). The check-out audit entry records `edits_drawn` and `orientation_drawn`.
  - `core/albumexport/service.py`: documentation only. Each copy is drawn with the member's edits; Refresh
    replaces a copy whose member's edit state changed since it was copied (counted in `changed`), and "damaged"
    compares with the size of the copy written. The edit state and size of each copy are kept in its
    `export_copy` / `export_copy_put_back` audit entry (`edits`, `size`): no schema change. A Google Photos copy
    replaced on Refresh is now sent under its own name, not its media ID.
- Not a contract change, same work: thumbnails and the screen image of a straightened or cropped photo are drawn
  from a reduced decode (JPEG draft mode; HEIC, PNG and TIFF from a reduced working copy kept in memory for the
  last four files), so saving an edit on a 48 MP photo takes about 0.25 s instead of 2.3 s (JPEG) or 3.4 s (HEIC).
- Tests: contract tests `test_edit_state_and_edited_copy` (tests/contracts/test_images.py) and
  `test_an_edited_photo_goes_out_edited_unless_original_is_asked` (tests/contracts/test_checkout.py); module tests
  tests/modules/images/test_edited_copy.py (with the four-colour photo helper edited_photo.py),
  tests/modules/checkout/test_edited_export.py, tests/modules/albumexport/test_edited_copies.py; the checkout
  module tests now run images for real. Types in `screens/src/api/types.ts`; the preview's words in
  `screens/src/export/words.ts`.
- Who is affected: images (C7), checkout (L5), albumexport (L1), edits (C12, called on approval), the Export
  dialog (offering "original" needs a new choice there: not built), the Check-outs window.
- Status: done

### CC-040 · "Has edits" means the photo's edit state, so a turn alone counts
- Asked by: the operator through the export builder, 2026-12-17 (a photo only turned in the app goes out turned when
  exported "edited" (CC-029), but its grid badge, the Export dialog's "N of these photos have edits" and the
  checkout preview's originals warning missed it); built by the engine builder, acting for the architect.
- Change:
  - `PhotoSummary.is_edited` (core/contracts/shapes.py, documentation only): true when the photo has an active edit
    instruction, or when `images.run_get_edit_state` is not "": a turn or flip that differs from its file's own
    orientation flag. The camera's own flag (6, never turned in the app) is not an edit; a turn turned back is not
    either. For drawable photos this is exactly "edit state not ''"; RAW files and videos keep their badge for an
    active instruction (their edit state is always "", as they go out as they are).
  - Filters (C8): a summary asks images only for a photo with no instruction that was ever turned in the app
    (ChangeLog field orientation or applied_rotation), so a listing reads no file for the rest; a file that cannot
    be read counts as not edited. Once the write job puts the turn into the file's own flag, the photo no longer
    counts (it shows as its file does).
  - Checkout (L5): `preview_export` with picture "original" warns from the edit state, so a turn alone warns.
  - No signature, schema or error change. The stand-ins already agree (the made-up library has no turns).
- Tests: tests/modules/filters/test_edited_badge.py (turn alone, camera flag, turn undone, instruction, unreadable
  file; the summary agrees with run_get_edit_state), tests/modules/checkout/test_edited_export.py (originals warn for
  a turn alone, not for the camera's flag, not after turning back).
- Who is affected: filters (C8), checkout (L5); the grid's Edited badge and the Export dialog's edited count
  (`screens/src/export/picture.ts`, which counts `is_edited`), unchanged on screen.
- Not changed: albums, places, similar, ratings, review and other modules that build a PhotoSummary without
  `is_edited` (the screen reads it as false there); album export already uses the edit state (CC-029).
- Status: done

### CC-041 · Erase and forget completely
- Asked by: the operator through the Trash builder, 2026-12-17 (D-46); built by the Trash builder, acting for the
  architect.
- Change:
  - `vault.start_forget_deleted_photos(ctx, photo_ids) -> JobId` (new). A `purge_vault` job (params
    `{"photo_ids": [...], "forget": true}`), so it never runs beside a purge and is refused with CONFLICT while one
    runs. Per photo in the vault (its file erased or not), in one transaction: the vault file (if still there) and
    its prior revisions' files on a prior-revision disk are renamed aside, every row naming the photo, its staged
    import files or its file hashes is deleted, and the renamed files are erased just before the commit. A file
    that cannot be erased puts the others back and leaves the photo as it was (failed, EXTERNAL_FAILED); a photo
    not in the vault is NOT_FOUND. Result: BatchResult plus bytes_freed, as the purge.
  - Rows removed (core/vault/_forget.py): DeletedFiles, UniquePhotos, PhotoIds, ImportStaging, Sidecars,
    MetadataEvidence, MetadataResolutions, DateEvidence, EventClues, AlbumMembers, AlbumPhotos,
    AlbumCandidateMembers, SimilarGroupMembers (SimilarGroups.pick_photo_id cleared), PhotoGPS (others'
    based_on_photo_id cleared), PhotoLinks, PhotoMarks, PhotoTags, PhotoEdits, PhotoFields, PhotoFolders,
    PhotoIssues, UnderwaterState, PendingFileWrites, TriageActions, UnreliableDates, CheckOuts, CheckOutFields,
    ExportLog, CloudSyncStatus, CloudUploadQueue, FileLocations, FileRenameHistory, PendingOperations,
    MetadataUpgradeHistory, DuplicateMapping, ProcessedFiles, FileProcessingLog; ThumbnailCache through images.
    This is the one write outside the vault's own table that removes other modules' rows; it is allowed here
    because the rows must go in the photo's own transaction.
  - History: ChangeLog entries that name the photo (target photo, the import session's `file <staging id>`
    entries, and entries whose value carries its `photo_id`) are deleted rather than anonymised: an entry with
    the photo blanked out says nothing and cannot be undone. Entries that undid one lose the link. The job
    records one entry, target `job`, field `vault_forgotten`, `{"photos": N, "words": "N photos forgotten
    completely"}`. ImportSession totals are kept.
  - Not removed: Jobs rows (job parameters may list the IDs), and sidecar files filed beside the photo in the
    archive (the archive is never touched); their rows go.
  - `images.run_forget_thumbnails(ctx, file_hashes) -> int` (new, engine-only): deletes the ThumbnailCache rows of
    those files on every machine and this machine's cached files.
  - Stand-ins: vault removes the photo from the made-up vault; images returns 0. Contract test
    `test_forget_removes_the_photo_from_the_vault_list` (stand-in and real); types.ts regenerated.
- Tests: tests/modules/vault/test_forget.py (a vault photo, an erased record, a file that cannot be erased, imported
  again as a new photo, refused while a purge runs; no row left in any table with a photo ID or file hash column).
- Who calls it: the Trash window's "Erase and forget completely…" (screens/src/delete/VaultSection.tsx).

### CC-042 · Album export says when a smart album with no rules holds every photo
- Asked by: the operator through the albums builder, 2026-12-17 (D-47: a smart album with no rules now holds
  every photo, so exporting one by mistake would copy the whole archive to a photo frame); built by the albums
  builder, acting for the architect.
- Change:
  - `core/albumexport/service.py` (real module and stand-in): new shape `AllPhotos` {`photos`: int, `bytes`: int}.
    `AlbumExport` and `ExportPlan` gain `no_rules: AllPhotos | None`: set for a smart album with no rules (its
    rules' root holds no item), with its photo count and its archive files' total size (the newest revision,
    or the copy waiting in review); None for every other album. A warning only: nothing is refused.
  - Behaviour, documentation only (`core/albums/service.py`): a smart album with no rules holds every photo,
    exactly filters.get_node_filter("library:all") (D-47). The real albums module works its photos out from that
    filter, and the filter compiler (C8) treats an Albums rule naming such an album as every photo, so counts,
    grids, sub-album counts, tags and exports agree. The albums stand-in does the same, and lists photos still in
    review (not in the sample library) after the others.
- Tests: contract tests `test_a_smart_album_with_no_rules_warns_it_holds_every_photo`
  (tests/contracts/test_albumexport.py) and `test_a_smart_album_with_no_rules_holds_every_photo`
  (tests/contracts/test_albums.py); module tests tests/modules/albums/test_empty_smart_album.py. Types in
  `screens/src/api/types.ts` (regenerated); the warning's words in `screens/src/albumexport/ExportWindow.tsx`
  (`noRulesWords`, `NoRulesWarning`), shown by the export settings, the Refresh preview and Rebuild in both the
  Export window and the album's right panel.
- Who is affected: albumexport (L1), albums (C9), filters (C8, the compiler's album rule), the Albums tab and both
  export screens.

### CC-043 · A photo brought back from the delete vault rejoins its similar stack undecided
- Asked by: the operator through the compare builder, 2026-12-17 (photos removed by a Similar decision and brought
  back from Trash showed again, but Compare side by side refused them: their stack stayed settled, so the screen
  found no open stack and sent no compare request); built by the compare builder, acting for the architect.
- Change:
  - Similar (L4), `list_similar_groups` and `get_similar_group` (documentation of the first): before answering, a
    settled similar group with a member whose decision is `reject` and that is no longer in the delete vault opens
    again. Every member's decision is cleared, members still in the vault leave the group (they are deleted photos;
    Find similar may group them again once they are back), and the pick is cleared if it left. A group left with
    fewer than two photos stays as it was. PhotoIssues `similar_stack` is put in step, so the grid's stack badge
    shows again. Each restored photo gets one ChangeLog entry (target photo, field `similar_group`, old
    settled/reject, new open), written in the same transaction.
  - Why in L4 and not in the vault: SimilarGroups belong to L4, and the vault module is not changed; L4 puts its own
    groups in step whenever they are listed or opened, which every way into compare does first.
  - No signature, schema, shape or error change; types.ts regenerated (the doc line only). The similar stand-in has
    no vault and is unchanged.
- Tests: tests/modules/similar/test_rejoin_restored.py (decide a stack, restore from the vault: open again, decisions
  cleared, compare opens, badge issue back, audited, decided again; members still in the vault leave; a stack kept
  whole is left alone). Contract tests unchanged: the stand-ins do not model the vault.
- Who is affected: similar (L4) only; merge's `undo_merge` of the first decision afterwards answers CONFLICT for the
  photos already brought back, as it did before.
- Not changed: duplicate groups (kind duplicate, decided through Duplicates); the vault.
- Status: done

### CC-044 · Crop for me finds the print on a desk, and gives its corners
- Asked by: the operator through the print-finder builder, 2026-12-17 ("crop for me ... can't find photos in
  background very well"; "it just guesses and does not find a picture on a desk top with a brown background");
  built by the print-finder builder, acting for the architect.
- Change, in `core/edits/service.py` (real module and stand-in):
  - `CropSuggestion` gains `print_corners: NotRequired[list[list[float]]]`, set on border suggestions only: the
    print's four corners, top left first and clockwise, as [x, y] fractions of the photo upright (before any
    straighten). It may be no rectangle: a print photographed at an angle is given as it is.
  - The border kind now means a print lying on a desk, carpet, fabric, stone or a scanner (core/edits/
    _printfinder.py): the crop is the largest straight box inside the print once squared by `angle`. Reasons:
    "Finds the print and squares it" / "Finds the print and crops to it". Notes: "No print with clear edges was
    found." (none found: never a guess; replaces "No scanner border was found."), "This print is photographed at
    an angle; a perspective fix is not available yet", "N prints were found; splitting them into separate photos
    is not available yet" (the largest is the suggestion).
  - New bundled file `core/edits/models/u2netp.onnx` (U-2-Net-p salient-object model, Apache 2.0, 4.6 MB, licence
    and source in `u2netp.LICENSE.txt`), run by OpenCV's own dnn module: no new dependency, nothing downloaded.
    pyproject.toml package data and `packaging/pyphoto-engine.spec` ship it.
- Tests: contract tests `_check_suggestion` (print_corners on border suggestions only) and
  `test_crop_suggestions_for_a_print` in `tests/contracts/test_edits.py`; module tests in
  `tests/modules/edits/test_autocrop.py` (desk photos on wood and carpet, a print seen at an angle, two prints,
  the notes); the benchmark `tests/modules/edits/print_finder_bench` with `test_print_finder_bench.py` (a fast
  subset in the suite; the whole held-out set when PYPHOTO_SLOW=1); types in `screens/src/api/types.ts`.
- Who is affected: edits (C12); the Edit view's Crop for me (may draw `print_corners`, and its words still say
  "a scanner's border" in places: screens to update).
- Not built: a perspective fix (a new edit kind) and splitting a scan of several prints into separate photos.
- Status: done

### CC-046 · A decided stack counts only its photos left, and opens again on them
- Asked by: the operator through the compare builder, 2026-12-17 ("I review 6 similar photos, remove all but 2, go
  back to Photos: the panel still says compare 6 side by side, and the button gives an error ... I can't see the
  ones left side by side"); built by the compare builder, acting for the architect.
- Why: a stack decision is saved by the merge (C4), which settles the group but cannot clear L4's own stack flag
  (PhotoIssues `similar_stack`); the flag stayed until a Find similar job, so the kept photos still looked stacked,
  their panel kept the old count, and compare refused the settled group (CONFLICT). A photo deleted from an open
  stack made compare refuse the whole stack the same way.
- Change:
  - Similar (L4), `list_similar_groups` and `get_similar_group` (documentation): `count` is the stack's photos
    still in the archive (members in the delete vault are not counted). Before answering, besides CC-043, the
    stack flags are put in step: exactly the photos still in the archive of the open stacks that hold two or more
    of them (`_groups.keep_in_step`; the Find similar job's `sync_issues` uses the same rule). `members` of
    `get_similar_group` still lists the members in the vault (stage in_vault).
  - Merge (C4), `get_merge_view`, `preview_merge`, `approve_merge` on a `similar_group`: the group is its members
    still in the archive, and it opens whether open, settled or kept all; fewer than two left is CONFLICT ("fewer
    than two photos of this stack are left", detail `status`, `left`). Approving decides those photos again:
    members already in the vault keep their decision (reject); the status is `settled` when any member is
    rejected, else `kept_all`. The group's ChangeLog entry holds its real old status and settled time, so Undo of
    a second decision puts back the first one, not an open stack. Duplicate groups are unchanged (settled is still
    CONFLICT). The merge stand-in does the same over its made-up library.
  - No signature, schema, shape or error code change; types.ts regenerated (doc lines only).
- Tests: contract test `test_a_settled_similar_stack_opens_again_on_the_photos_kept` (tests/contracts/test_merge.py,
  stand-in and real); module tests tests/modules/similar/test_compare_again.py (six decided to three: flags cleared,
  live count, compare on the three, a second decision and its Undo; a Delete from an open stack counts and compares
  only the photos left, one left is nothing to compare; a stack kept whole opens again).
- Screens (src/similar): the stack flags are asked for again after every decision, Undo and grid reload; the details
  panel, the Issues box's stack line and the badges reload from the engine when they change; a photo of a decided
  stack shows "You kept these N · Compare these N again", which opens the kept photos marked "You kept this".
  Compare on a selection of two or more (C, the selection bar, right-click) always opens those photos, in a stack
  or not (built from filters.get_photo; nothing merged; Apply sends the photos marked to delete to the delete vault
  with one Undo); "This photo is not in a stack" shows only for one photo's stack, and offers the selection.
- Who is affected: similar (L4), merge (C4); Photo Review's compare, stack badge, Issues box and details panel.

### CC-045 · Schema 4: indexes for a large archive; the places job takes turns; a job's last write is retried
- Asked by: the migration builder's 10,000 and 50,000-photo scale runs (the operator's archive is about 40,000
  photos and growing); built by the scale builder, acting for the architect, 2026-12-17.
- Change:
  - Schema version 4 (`core/db/schema.sql`, `SCHEMA_VERSION = 4`; CC-030's backup identity follows as 4 to 5).
    Five indexes, no table, column or row change:
    `idx_evidence_staging` MetadataEvidence(staging_id), `idx_clues_staging` EventClues(staging_id),
    `idx_gps_photo` PhotoGPS(photo_id, status), `idx_staging_folder` ImportStaging(replace(source_path, '\', '/')),
    `idx_unique_root_path` UniquePhotos(root_id, relative_path).
    `open_database` upgrades a schema 3 database in one transaction with CREATE INDEX IF NOT EXISTS
    (`core/db/upgrade_v4.py`); a failure or a killed process leaves it at schema 3, and the next start upgrades it. Upgrade notes for every step are in `SCHEMA_VERSION`'s docstring (`core/db/connection.py`).
  - `Database.try_write(fn) -> bool` (`core/db/connection.py`): a write made only if no other writer holds the
    database at that moment. Albums (C9) uses it to keep a smart album's count while listing, so `list_albums` never
    waits behind a long job. Albums also builds a page of the tree (`list_albums`, pinned, recent, found) from one
    read of the whole tree and one count query for the page's hand-picked albums, instead of about five queries an
    album: with a job's threads busy in the same process each statement waited its turn for Python's lock (1.6 s
    for 125 albums at 40,000 photos).
  - Job runner (`core/shared/jobs.py`): a job's final state is written with retries and growing waits
    (`FINISH_WAITS`, about a minute); if every try fails the runner keeps it and tries again before its next job and
    at shutdown; if the process ends first, the next start marks the job interrupted (`mark_interrupted`).
  - Places (L3), the `place_photos` job and `run_record_import_places`: camera GPS is placed in transactions of 200
    photos and suggestions are worked out with reads only, then written 200 at a time, with a 100 ms pause between
    batches so the app's writes take their turn; place words are read for a whole batch by index. Progress from the
    first moment: "Placing camera positions" (with its count), then "Working out suggested positions". The
    checkpoint gains `camera`. No signature, shape or error change.
  - Archive (C5), filing: the names taken in an archive folder are found by a range on `idx_unique_root_path`
    instead of reading every archive record of the disk for each file filed.
  - Dates (C3): a folder's reading is kept between step calls and runs while the folder's files and the evidence
    read are unchanged (`core/dates/_data.py`), and found through `idx_staging_folder`.
- Why: without the indexes each lookup of one file's evidence, clues, positions or folder read the whole table, so
  the migration, imports and the places job grew with the square of the archive (10,000 photos: 26 minutes; 50,000:
  the places job alone about 30 minutes, app writes failing as busy while it ran).
- Who is affected: the database (schema 4: an older 3.0 build refuses a schema 4 database), places (L3), dates (C3),
  albums (C9, `cached_count`), the job runner. Screens: none.
- Tests: `tests/db/test_upgrade_v4.py`, `tests/shared/test_jobs_finish.py`,
  `tests/modules/places/test_places_job_shares.py` (a concurrent writer with a 300 ms busy wait never fails while
  the job runs; it fails on the old code), `tests/modules/dates/test_folder_cache.py`; opt-in scale run
  `tests/scale/engine_scale.py` (`PYPHOTO_SCALE_TESTS=1`, `tests/scale/test_engine_scale.py`).
- Status: done

### CC-030 · Backup to a home server: a new module, schema 5, three job types
- Asked by: the operator, 2026-12-17 ("this has to be iron clad … 100% sure it works in rough situations"); built
  by the backup builder, acting for the architect. Decision D-45.
- Change:
  - New module `backup` (`core/backup/service.py`, stand-in, jobs.py; added to `core.MODULES`). Shapes
    `BackupStatus`, `BackupProblem`, `BackupRefusal`, `BackupSettings`, `BackupSettingsChanges`, `BackupEstimate`,
    `BackupSnapshot`, `RestoredFile`, `RestoreCheck`; Literals `BackupState`, `BackupSpeed`, `ProblemKind`,
    `RefusalKind`. Functions: `get_backup_status`, `get_backup_settings`, `set_backup_settings(changes)`,
    `set_backup_folder(location)`, `preview_backup`, `start_backup_now`, `start_backup_check`,
    `list_backup_snapshots(cursor, page_size)`, `start_restore(snapshot_id, location)`,
    `restore_file_from_backup(root_id, relative_path)`, `create_backup_line`. Errors as their docstrings say.
  - D-30 exception (as CC-026): `set_backup_folder` and `start_restore` take a folder the operator chose, and the
    status shows the backup folder back.
  - Schema 5: `DatabaseMetadata.library_id`, `library_generation`, `backup_lineage`, written only by core.backup;
    `core/db/connection.py` upgrades 4 → 5 by adding the columns in one transaction (an interruption leaves
    schema 4). Schema 4 is CC-045's index-only upgrade; a schema 3 database gets one checked safety copy and then
    goes 3 → 4 → 5 in one start (tests/db, the albums v3 and schema 4 upgrade tests now expect 5).
  - Job types `backup_check` and `backup_restore` (core.shared.jobs.JOB_TYPES); `backup_database` is now the
    whole-library backup run, registered by core/backup/jobs.py (resumable) instead of core.shared.backup.
  - `core.shared.backup.start_backup` (Utilities' Back up the database and its schedules) starts the backup module's
    run; a backup disk located on this computer becomes the backup folder when none is chosen; the result is the
    run's (`outcome`, `snapshot_id`, `files_copied`, ...) instead of `relative_path`/`bytes`.
  - `runtime.start_catch_ups` also starts the backup watcher (backs up whenever the folder can be reached).
  - Ownership: core.backup writes DatabaseMetadata library_id, library_generation, backup_lineage and
    last_backup_timestamp/status, and its journal beside the database (`<database file>.backup/`).
- Tests: contract tests `tests/contracts/test_backup.py` (stand-in and real); module tests `tests/modules/backup/`
  (fault-injection harness `faults.py`, `test_faults.py`, `test_property.py`, `test_restore.py`, `test_scale.py`,
  `test_parts.py`); `tests/shared/test_backup.py` rewritten for the hand-over; types in `screens/src/api/types.ts`;
  Vitest for Settings › Backup.
- Who is affected: utilities (Back up the database now backs up the whole library), Settings › Backup (rebuilt), the
  main window (a reminder when the last good backup is old), migration (new columns take their defaults; a migrated
  library gets its ID on its first backup), the 4.0 viewer (reads `_layout.find_latest`).
- Status: done
- Review (2026-12-17): fixes from an independent adversarial review, inside core.backup; no change of shapes.
  `get_backup_status` words say "checked on this computer; the share sends it to the server later" instead of
  "everything checked" on a share that keeps writes in a cache (with a note in `warnings`). Refusal kinds are
  unchanged; "different_database" is now also given where a copy changed elsewhere had a lower generation.
- Review 2 (2026-12-18): again inside core.backup, no change of shapes. New `warnings` texts when the folder is
  on this laptop's own Windows partition; the `folder_read_only` problem says "Windows was not fully shut down
  (hibernated or Fast Startup)." with "Shut Windows down fully or turn off Fast Startup, then reconnect." on a
  read-only NTFS mount (`set_backup_folder` gives the same words); a new problem key `snapshot:<line>:<id>:seal`
  (kind damaged_in_backup) for an older snapshot whose CHECKED.json is damaged.
- Review 3 (2026-12-18): no change of shapes. The `snapshot:<line>:<id>:seal` problem now means a seal and a part
  are damaged; a seal alone damaged is written again and reported once as `snapshot:<line>:<id>:resealed`
  (damaged_in_backup), and the run's result gains `resealed` (IDs). `backup_restore` of a snapshot whose database
  copy fails its checksum fails with EXTERNAL_FAILED, details `{"reason": "database_damaged", "snapshot_id",
  "previous": {"snapshot_id", "made"} | null}`, and words that name the previous backup.
- Review 4 (2026-12-18): `backup_restore` failing at the destination (full, read-only, gone, or the copy reading back
  different) gives EXTERNAL_FAILED with details `{"reason": "destination_failed", "snapshot_id", "folder"}` and words
  that say the backup itself is fine; "database_damaged" is now only for the backup's own bytes.
- Review 5 (2026-12-18): a backup disk or share that drops away during `backup_restore` (ENOTCONN, ENODEV, ESTALE,
  EHOSTDOWN, ETIMEDOUT and the like, or the backup folder itself gone) gives EXTERNAL_FAILED with details
  `{"reason": "backup_unreachable", "folder"}` and "The backup folder <folder> can't be reached right now. Reconnect
  it and restore again."; never "damaged". A folder for a disk's files that cannot be made gives destination_failed.

### CC-048 · The export preview counts each outcome once, and says the Lightroom note only when it applies
- Asked by: the operator through the export builder, 2026-12-17 ("4 photos, 4 files in all ... Photo 970: Copied, with
  the archive's knowledge written in / The date is waiting for review ... Photo 971: ..."): the preview showed internal
  photo numbers, the same lines again for every photo, and the Lightroom catalog note when nothing came from
  Lightroom. Built by the export builder, acting for the architect.
- Why: the preview's `sample` holds only the first 50 photos, so the screen cannot say "12 dates are still waiting for
  review" or "2 of them have edits" for a larger selection; and the Lightroom note was added to every preview.
- Change (checkout L5, `preview_export`):
  - `ExportPreview` gains `images: dict[str, int]` (how many photos go out each way, by `image_action`) and
    `notes: list[ExportNote]` (each photo note once, in the order first met, with `photos`, how many photos it is
    about), both counted over every photo, not only the sample. New shape `ExportNote {text: str, photos: int}`.
  - The Lightroom note ("Edits made in Lightroom with "Automatically write changes into XMP" off stay in its catalog
    and cannot come back") is in `warnings` only when a photo's own XMP sidecar goes out (XMP chosen) and was written
    by Lightroom or Camera Raw (its first 64 KB name Lightroom, or hold the camera-raw-settings namespace). The
    stand-in's made-up sidecars are not Lightroom's, so it never sends the note.
  - `warnings`, `sample` and the per-photo `warnings` are unchanged (an unknown photo is still named in `warnings`; the
    screen shows its file name instead). types.ts regenerated.
- Tests: contract test `test_preview_counts_every_photo_and_says_each_note_once` (stand-in and real); module tests
  tests/modules/checkout/test_preview_notes.py (four photos, three dates waiting: one note counted 3, no Lightroom note;
  the note with a Lightroom XMP, once for the selection, and not when XMP is not chosen).
- Screens (src/export): the preview says, at the top, one line per outcome with its count ("4 photos go out as their
  original files, with the app's dates, keywords and ratings written in." / "2 of them have edits in the app; the edits
  do not go out." / "4 dates are still waiting for review, so they go out as they were imported."), then the export's
  own warnings; "Show each photo" (closed at first) lists each photo by thumbnail and file name with only what the
  summary does not already say for all of them, and its sidecars. No photo number is shown anywhere.
- Who is affected: checkout (L5); the Export dialog.
- Status: done

### CC-053 · Which photos have edits, for every grid's Edited badge; one line a detail in compare's filled-in list; Trash counts
- Asked by: the operator through the screens builder, 2026-12-17 (the Edited badge was missing from albums,
  Similar photos, compare, Needs review, the places panel and Trash; the sidebar's Trash count went stale or
  disagreed with the Trash window; compare's "will be filled in" list repeated its lines). Built by the screens
  builder, acting for the architect.
- Change:
  - `filters.list_edited_photos(ctx, photo_ids: list[PhotoId]) -> list[PhotoId]` (new, published): the IDs
    given that have edits as `PhotoSummary.is_edited` means it (CC-040: an active instruction, or a turn or flip
    of its own), in the order given, each once, whatever their stage (archived, waiting, in the delete vault);
    unknown IDs left out. INVALID_INPUT for anything but a list of photo IDs, or more than 500. Stand-in: the
    made-up library's photos (and vault) with edits. types.ts regenerated.
  - Merge (C4) `get_merge_view` / `preview_merge`: `filled_in` holds one line per detail and value. The plan
    fills each kept photo on its own, so with two kept every line came once per photo. `_plan` (what approve
    writes) is unchanged. Stand-in the same.
  - Vault `list_deleted_photos`: one line per photo, its record in use (the newest open record, as Restore and
    Erase use it); `total` counts photos. A photo with two open records (two copies deleted in 2.x that became
    one photo) was listed and counted twice.
  - Ratings `list_red_x_photos`: a vault record with no restored flag (NULL) counts as in the vault, as filters
    and the vault read it; and only photos the library shows (archived, or waiting for approval) are listed, as
    the grid's "Marked with Red X" counts them. A marked photo whose import was rejected is in no view and cannot
    be deleted.
  - No schema or error change.
- Screens: `components/Thumb.tsx` (Thumb, EditedBadge, the batched edited lookup for summaries that do not carry
  `is_edited`) is used by PhotoCell and by every other grid and strip; the sidebar's Trash lines count from the
  Trash window's own calls (Marked with Red X, Delete vault, and Trash = both) and load again after every change
  and mark; the selection drops photos that leave the view after every grid load (`state/useSelectionPrune.ts`).
- Tests: contract test `test_list_edited_photos_names_only_edited_ones` (stand-in and real); module tests
  tests/modules/filters/test_list_edited.py, tests/modules/merge/test_filled_in_once.py,
  tests/modules/vault/test_vault_count.py, tests/modules/ratings/test_marked_count.py; Vitest
  src/__tests__/editedBadge.test.tsx, src/__tests__/trashAndSelection.test.tsx, src/similar/compareFillIn.test.tsx;
  screenshots: `python -m tests.visual.shoot --scene fixes`.
- Who is affected: filters (C8), merge (C4), vault, ratings (C10); the screens.
- Status: done

### CC-049 · Crop for me squares a print: a perspective crop with the print's four corners
- Asked by: the operator through the print-finder builder, 2026-12-17 ("Crop for me found no borders ... if the photo
  is put on a dark surface it should find it. Like if you scan receipts."); built by the print-finder builder, acting
  for the architect.
- Why: a print photographed on a desk is turned and seen at an angle; a straight crop after a straighten cuts its
  corners off or keeps some desk, and CC-044 could only say "a perspective fix is not available yet". A new edit kind
  would need a schema change (PhotoEdits.kind has a CHECK list), so the crop takes four corners instead.
- Change:
  - `core/edits/service.py` (real module and stand-in): a crop instruction may have `"corners": [[x, y] x 4]`,
    fractions 0..1 of the photo upright with nothing drawn, top left first and clockwise round a convex quad (an
    area of at least 0.04% of the picture). That quad is drawn flat and square: the picture is as wide as the
    quad's longer top or bottom side and as high as its longer left or right side. Its `shape` is "free" and its
    edges are the corners' bounds (the engine sets them). `CropParams` gains `corners: NotRequired[list[list[float]]]`.
    Named "Crop squared". INVALID_INPUT for corners that are not four [x, y] in 0..1, anticlockwise, crossed or a
    sliver.
  - add_edit and update_edit: saving a crop with corners puts it first in the photo's list and takes off the
    straighten and any other crop, in the same Undo step (the squared print is level and is the crop). A straighten
    added later is drawn on the squared picture. Undo puts the straighten and the old crop back; Back to the
    original takes it off; quarter turns turn its corners (the corner now at the top left first).
  - find_crop_suggestions: a border suggestion for a print that is turned or seen at an angle is that perspective
    crop: `crop` has the print's corners (equal to `print_corners`), `angle` is 0.0, the reason "Finds the print and
    squares it". A print lying straight keeps the straight crop ("Finds the print and crops to it"). The note "This
    print is photographed at an angle; a perspective fix is not available yet" is gone.
  - `core/shared/edit_maths.py`: `crop()` draws a crop with corners with the new `perspective()` (Pillow's
    perspective transform, bicubic) and `perspective_size()`; so the preview, thumbnails, the screen image and
    exports (CC-029, images.run_write_edited_copy) all draw it, and the archive file is never written.
  - Not a contract change, same work: the print finder gains a document-scanner path (core/edits/_scanfinder.py:
    multi-channel edges, outlines and straight lines, GrabCut), so a borderless print on dark wood, black cloth, a
    grey desk, granite or a tablecloth is found; still never a guess.
- Tests: contract tests `test_a_perspective_crop_goes_first_in_place_of_the_straighten_and_crop`,
  `test_a_perspective_crop_turns_with_the_photo`, the bad-corner cases of `test_bad_instructions_are_refused` and the
  perspective checks in `_check_suggestion` and `test_crop_suggestions_for_a_print` (tests/contracts/test_edits.py,
  stand-in and real); module tests tests/modules/edits/test_perspective.py (drawn square at its measured size, the
  preview, thumbnail, screen image and export, Undo, Back to the original, the file untouched, quarter turns, Crop for
  me on generated dark prints), test_autocrop.py, test_scanfinder.py and the benchmark (test_print_finder_bench.py);
  Vitest screens/src/edit/squared.test.tsx; types in `screens/src/api/types.ts`.
- Screens (src/edit): a suggestion whose crop has corners opens the crop tool on the photo with no straighten and no
  crop, draws the print's own four corners with its outline and the outside darkened, and each corner drags freely
  (arrow keys move the one chosen; the loupe sits on the pointer); a move that would fold the outline over is not
  made. Crop saves it with one call. Crop opens a squared photo on its corners; choosing a shape goes back to a box.
  What you changed lists it as "Squared · Print found, perspective fixed".
- Who is affected: edits (C12), images (C7) and every export through edit_maths; the Edit view's crop tool. C7's
  reduced decode counts a perspective crop by its bounds, as a crop. The Help page on editing does not mention
  squaring yet.
- Status: done

### CC-058 · No sidecar in the archive: sidecars absorbed, iPhone edits become "From iPhone" edits (reverses CC-006's archive copies)
- Asked by: the operator through the orchestrator, 2026-12-18 ("build it this way regarding sidecars"); built by the
  sidecars builder, acting for the architect.
- Why: the archive must hold images only. CC-006 copied every large sidecar (Mylio's .myb: the photo again, the
  iPhone's edited copy and a Live Photo's video, 1-73 MB each) beside its photo, doubling the archive, and the
  iPhone's edits inside them were never used.
- Change:
  - Schema 6 (`core/db/upgrade_v6.py`, one transaction, behind the checked safety copy): `Sidecars.kind` gains
    'iphone_render' (Apple's edited copy, IMG_E1234.*, paired with IMG_1234); new column `Sidecars.dropped` (what was
    not kept, "3 pictures, 1 video, 8.8 MB, not kept"); the CHECK is content, dropped, or a place. `PhotoIssues.issue`
    gains 'iphone_edits'. New table `IPhoneEdits` (photo_id, record_sha256, quarter_turns, notes, how, waiting,
    session_id, updated_timestamp): the iPhone's own turn, the record last applied and a question waiting.
  - `core/shared/sidecars.py`: `measure`, `path_of` and `read_bytes` are gone; `absorb(path, kind) -> Absorbed(content,
    sha256, size, dropped)`, streamed, never reading a large file whole. A sidecar up to `INLINE_LIMIT` (64 KB) is kept
    byte for byte (an edited copy never: it is a picture). Of a larger zip (.myb) only its metadata parts (.aae,
    Adjustments.plist, .xmp, each up to 1 MB) are kept, in a stored zip, with a note of the rest. A large text sidecar
    (.xmp up to 8 MB) is kept with its embedded pictures (base64) emptied. Anything else keeps only its read fields.
    `kept_parts`, `read_part`, `file_sha256`, `amount`.
  - Archive (C5): filing, approval, refiling, renames, moves, Undo and discards no longer touch sidecars
    (`core/archive/_sidecars.py` removed). Original rows keep their source place only when something was not kept.
  - Imports (C1): IMG_E1234.* beside IMG_1234 (and IMG_O1234.AAE) are sidecars, not photos; the scan pairs them
    locked. The read step reads Apple's record (.aae, or Adjustments.plist in a .myb) into MetadataEvidence (group
    "iPhoneEdit": AdjustmentTimestamp, AdjustmentFormat, AdjustmentEditor; the time stamp is an edit time and never a
    date candidate) and the EXIF dates of the edited copy (FullSizeRender in a .myb, or IMG_E1234) as a sibling's
    dates (CC-057's "a .myb is never used for the date" now has this exception: the edited copy's own camera dates,
    never the record's). A new stage "iphone" ("Reading iPhone edits") calls edits.run_apply_iphone_edits for the
    session's photos with iPhone sidecars, copies already in the archive included (a byte-identical re-import re-reads
    them). `ImportTotals` gains `iphone_edited_copies`, `iphone_edits_updated`, `iphone_edits_to_check`;
    `SidecarInfo.not_kept`; `SidecarKind` 'iphone_render'.
  - Imports, at engine start (`core/imports/_absorb.py`, logged, safe to run again, never stops the engine): every
    Sidecars row recorded by place is read once (its archive copy, else the original source_path when that disk is
    there; only the same SHA-256 counts), absorbed, its photos' iPhone edits made; each archive copy is moved to the
    delete vault under "Sidecars no longer kept/" (checked across disks, never deleted) and the row's place cleared.
    A file gone everywhere keeps its read fields and the note "the file, X, not kept (it was no longer there)".
  - Edits (C12): `run_apply_iphone_edits(ctx, photo_ids, session_id=None) -> IPhoneOutcome{changed, asked, same}`
    (engine-only) and `set_iphone_edits_choice(ctx, photo_ids, use: "iphone" | "mine") -> BatchResult`. Apple's
    record is decoded (raw deflate, zlib or plain JSON): metadata.orientation gives quarter turns from the photo's own
    flag; the Crop adjustment's straightenAngle (radians) becomes a straighten (degrees, clockwise) and its box
    (stored pixels, origin bottom left) a free crop of the straightened picture; perspective (pitch, yaw) and looks
    (Vivid, Light, Colour and others) are only noted. Without a readable record the edited copy is compared with
    the original at a reduced size (four turns, several scales) for the turn and the crop. The instructions carry
    `"source": "iphone"`; `Edit.from_iphone`; the list names them "... · From iPhone"; `EditList.iphone:
    IPhoneEdits{notes, how, question} | None`. A newer record replaces only the From iPhone edits and turn; when the
    operator changed the same kind here (crop, straighten or turn; a squared crop counts as crop and straighten),
    nothing changes and the photo gets PhotoIssues 'iphone_edits' with a plain question until answered. Unchanged
    records change nothing. The original file is never changed.
  - Filters (C9): IssueKind 'iphone_edits' ("iPhone edits to check"); the system filter "iPhone edits" (seeded in
    existing libraries too). Vault: forgetting a photo removes its IPhoneEdits row.
  - Checkout (L5): export writes a sidecar only from what the database keeps. A .myb and an edited copy are never
    written, nor a sidecar that kept nothing; a large .xmp goes out without its embedded pictures. The iPhone edits
    leave as the photo's edits, drawn into an edited export. Exported and checked-in sidecars are absorbed the same
    way (no place recorded).
- Tests: tests/modules/edits/test_iphone_decode.py (crop, straighten, orientation, looks, other apps' records, the
  compared fallback over four turns and two sizes, drawing the decoded edit); tests/modules/imports/test_iphone_edits.py
  (real engine: From iPhone edits at import, IMG_E not a photo, nothing in the archive, originals unchanged, evidence
  without the edit time as a date, a re-import updating only the iPhone edits, the Needs review question and both
  answers, the start-up step with the file in the archive, only at the source and gone everywhere, run twice, the
  database small); tests/modules/archive/test_no_sidecars_in_archive.py; tests/modules/checkout/test_absorbed_sidecars.py;
  Vitest screens/src/components/iphoneEdits.test.tsx and the outcome words in src/import/__tests__/outcome.test.tsx.
  All made-up files.
- Screens: the Issues box's "Edited on the iPhone and here" asks the engine's question with "Use the iPhone's" and
  "Keep mine"; the Details panel says "From iPhone: crop" and "Edited on iPhone: Vivid"; the import outcome adds
  "Updated iPhone edits on N photos already in your archive" and "N iPhone edited copies, used for the edits". Help:
  Importing (Companion files, Photos edited on an iPhone), Export and Where photos are kept.
- Who is affected: imports, archive, edits, checkout, filters, vault; screens (types regenerated).
- Status: done

### CC-057 · Dates found beside a photo whose EXIF was stripped: a timestamp file name and Mylio's display copy
- Asked by: the operator through the orchestrator, 2026-12-18 ("these photos say they have no dates; I do not
  believe that"); built by the date-clues builder, acting for the architect.
- Why: an iPhone's Apple Photos export through Mylio keeps the originals with no EXIF at all, so imports dated them
  by the file date (the export day, date_source 'os'). Their names are often a timestamp (Apple's Core Data seconds
  since 2001, "758995815.870493.jpg"; Unix time, "WYZE_1737914903.312804.jpg") and Mylio keeps a
  "<name>_display.jpeg" beside each with the camera's EXIF.
- Change:
  - `core/dates/service.py` (real module and stand-in): ScoreWeights.standalone gains `sibling_exif` (85): the EXIF
    taken date of a copy beside the original, below camera_exif (90), above filename_full (50) and os_alone (30).
    Saved weights without it take the default.
  - `core/imports/service.py` (real module and stand-in): `run_read_siblings(ctx, photo_ids) -> list[PhotoId]`,
    engine-only: reads the display copy beside each photo's imported files (same folder, read only, once) into
    MetadataEvidence (origin sidecar, group "Sibling", no Sidecars row; DateTimeOriginal, CreateDate,
    OffsetTimeOriginal and SiblingFile, the copy's name); returns the photos that have such dates. INVALID_INPUT
    for a bad list or more than 10,000 IDs.
  - Not a contract change, same work: the import's read step reads the display copy the same way; the scorer gives
    "Date in the file name (Apple Photos time, UTC)" / "(Unix time, UTC)" (filename_full, precision time, only
    2001 to tomorrow, so phone numbers and other IDs are not dates) and "Date from a copy beside the original
    (<name>_display.jpeg)" (family sidecar, sibling_exif). The file's own EXIF still wins (a copy that disagrees is a
    conflict); the file date becomes a limit. A .myb beside the photo stays a sidecar and is never used for the
    date (its timestamps are edit times). The display copy is imported as its own photo exactly as before.
  - The rescore job also gives a photo's Pending Needs review row its new score, level, suggestion and source
    (UnreliableDates date_score, date_level, suggested_*, date_source; audited as field date_suggestion); a
    suggestion that is not the date the photo is filed under waits at Level 2 or worse.
  - At engine start (core/dates/jobs.py, `_found.find`): photos waiting in Needs review dated only by 'os' or by
    nothing, whose scoring has not seen these clues, are looked at (names, and run_read_siblings while the folder is
    reachable); those with a clue are rescored, and the log says "Found dates for N photos from their file names
    and Mylio copies". The archive date is never changed there; operator dates, decided reviews and camera dates
    are never touched. Safe to run again.
- Tests: contract tests `test_a_copy_beside_the_original_has_its_own_weight` (tests/contracts/test_dates.py) and
  `test_read_siblings_of_photos_with_no_display_copy` (tests/contracts/test_imports.py), stand-in and real; module
  tests tests/modules/dates/test_found_dates.py; ScoreWeights' comment in `screens/src/api/types.ts`.
- Who is affected: dates (C3), imports (C1); review (C11) reads the refreshed Pending rows. No schema, job type or
  error change.
### CC-056 · Open a photo's original or archive copy in the system viewer
- Asked by: the operator through the open-files builder, 2026-12-18 ("I want the ability to open original and open
  file location/actual photo in vault in a linux viewer just to check things"; photos said to have no date that he
  took with his phone). Built by the open-files builder, acting for the architect.
- Change:
  - `archive.get_photo_files(ctx, photo_id: PhotoId) -> PhotoFiles` (new, published, read only). `PhotoFiles` is
    `{photo_id, original: PhotoFile, copy: PhotoFile, copy_place: CopyPlace}`; `PhotoFile` is `{path: str | None,
    folder: str | None, exists: bool, root: str | None, disk_name: str | None}`; `CopyPlace` is "archive" | "vault" |
    "waiting". The original is the file the photo was imported from: its import source's disk and relative path
    when this computer knows that disk and the file is there (CC-002), else the recorded `source_path` (history). The
    copy is the current file in the archive, the delete vault copy while the photo is there, or the staging copy while
    it waits for approval; `root` is that disk's folder on this computer (the copy must lie inside it) and
    `disk_name` its name; both `path` and `root` are None when this computer does not know where the disk is.
    `exists` is true only for a regular file there now. NOT_FOUND for an unknown photo or one erased from the vault.
    Stand-in: made-up paths under /media; copies exist, originals do not. types.ts regenerated.
  - An exception to "absolute paths never cross a contract": these paths are for the desktop app's opener and the
    "no longer at …" words only, and are never stored.
  - Desktop (C18): the preload's fourth function `openPhotoFile({photoId, which: "original" | "archive", how:
    "open" | "folder"})`. The page never passes a path: the main process checks the caller (as Show folder does) and
    the request (`src/photofiles.js`), asks the engine for `archive/get_photo_files`, re-checks on disk that the file
    is an existing regular file and that the archive copy's real path (symlinks followed) is inside `root`, then calls
    `shell.openPath` or `shell.showItemInFolder`. Nothing is written, moved or locked. The smoke test's bridge list
    and `scripts/check-security.js` name it.
  - No schema or error change.
- Screens: `components/OpenFiles.tsx`; the shared right-click menu (`PhotoMenu`, one photo) gains Open original, Show
  original in folder, Open archive copy (Open copy in delete vault) and Show archive copy in folder; the Details
  panel's File and camera section gains the same as small links, with a note when the original is not there
  ("The original is no longer at …, or that drive isn't connected."). A click on a file that is not there says so
  and does not call the desktop. In the browser (no desktop bridge) the items are not shown.
- Tests: contract test `test_photo_files_say_where_the_original_and_copy_are` (stand-in and real); module tests
  tests/modules/archive/test_photo_files.py (existing, missing, a folder in place of the file, a disk this computer
  does not know, the original through its source disk, the delete vault and erased, waiting for approval, read only);
  desktop test/photofiles.test.js (requests, missing files, symlink and sibling-folder escapes); Vitest
  src/__tests__/openFiles.test.tsx.
- Who is affected: archive (C5), the desktop wrapper (C18), the screens.
- Status: done

### CC-059 · First-start Setup: one base folder, PhotoVault, VideoVault, PhotoRevisions and DeletedVault
- Asked by: the operator through the orchestrator, 2026-12-18 ("This startup needs to be easy, fast and work"); built by
  the setup builder, acting for the architect.
- Why: on a fresh library the operator chose a folder for the archive in Settings › Add a disk; the desktop folder
  picker answered with the folder above it (the base folder holding the PhotoVault, VideoVault and PriorRevisions
  folders they had made), the screen never showed the path back, the archive was filed straight into that base folder,
  and "<folder> - Delete vault" and "<folder> - Prior revisions" were made beside it unasked.
- Change:
  - `storage.get_setup(base=None) -> SetupState{needed, archived_files, base, folders: [SetupFolderCheck]}`: needed when
    no active archive folder is found on this computer and nothing is archived yet. Then folders are the four defaults
    under base (given, or "PyPhotoOrganizer" in the home Pictures folder, or on another writable local disk with clearly
    more free room; another system's disk and network shares left out). Otherwise the four in use with their places.
  - `storage.preview_setup(folders: [SetupFolder{kind, name, path}]) -> [SetupFolderCheck]`: exists, files, folders,
    counted_all (stops at 100,000), free_bytes, problem in plain words (not a full path, a file, a network share by
    UNC path or mount type, cannot be written to, a bad name, the same folder as another, inside another).
  - `storage.set_up_folders(folders, use_anyway: [SetupKind]) -> [StorageRoot]`: makes each missing folder (and those
    above it), checks each by writing a file, then in one transaction retires earlier roots of the four kinds and
    records the four roots (named as given) with this computer's locations, and turns videos_on_own_disks on, all
    through the audit route. A folder that holds anything needs its kind in use_anyway (PRECONDITION_FAILED, details
    {"needs": "confirm", kind, files, folders}); INVALID_INPUT names the folder with a problem; CONFLICT once the
    library is set up and its archive holds files; EXTERNAL_FAILED when making, writing or recording fails, after
    removing every folder the call made: nothing is recorded and nothing falls back to another place.
  - Setup shows full paths to the operator who chose them: an exception to D-30 the operator asked for (as CC-026's
    tidy preview).
  - A delete vault folder named as its root (DeletedVault) counts as its own folder (CC-026's untidy is false).
  - Imports: start_import's refusal names why (details needs "setup": no archive yet; needs "archive_folder" with
    root_id: "The PhotoVault folder /… isn't there. Connect the disk or choose its place in Settings, Archive and
    disks").
  - Archive filing: choosing a disk names a missing archive folder instead of "no room", and copying never makes a
    disk's own folder again (`dst.mkdir(parents=True)` used to recreate a missing archive folder silently); each file
    fails with the reason.
  - The database's place (asked by the operator the same day): `SetupState.database: DatabasePlace{path, folder,
    suggested, can_move, why_not}`; `storage.preview_database_place(folder, photo_folders=None) -> DatabaseCheck{folder,
    path, exists, free_bytes, problem, same}` and `storage.set_database_place(folder) -> DatabaseMove{path, restarting}`.
    Default: a visible "Database" folder in the base folder (never ~/.config; changed 2026-12-18, below). Refused in
    plain words: inside a photo folder (the four in use or chosen), a network share, a disk that can be unplugged
    (a removable or USB device, a Windows removable drive; by device since 2026-12-18), a sync app's folder (Dropbox, OneDrive, Google Drive,
    Mylio and others), not writable, another database already there. The choice is kept in one place, the pointer
    file `database-location.json` in this computer's settings folder (the Electron userData folder): the desktop app
    (desktop/src/engine.js resolveDb) opens --db, PYPHOTO_DB, the pointer's file, else the default, and tells the
    engine how in PYPHOTO_DB_SOURCE; only a database the app found itself may move. A move writes
    {"database": new, "move_from": old} and the engine exits with 75 (EXIT_RESTART); the desktop app relaunches; at
    that start, before the lock, the safety copy or --create-db, core/storage/_dbplace.finish_move (from
    desktop/python/engine_launcher.py and api/__main__.py) copies with SQLite's backup, runs integrity_check and
    compares every table's row count, renames into place, moves "<file>.backup/" (the backup journal) with it and
    keeps the old file as "<name>.moved". The lock and safety copies are named from the database path, so they follow
    it. A failed copy removes the part file, points back at the old file and stops with the reason.
  - 2026-12-18, decided by the operator after first use: the default base folder is `~/PyPhotoOrganizer` (the home
    folder, not Pictures; another disk only with clearly more room), and the default database folder is a separate
    sibling `<parent of base>/<base name>-DB` (`~/PyPhotoOrganizer-DB`), never inside the base folder, so deleting,
    renaming or syncing the photo folder never takes the database with it; it follows the base folder on the Setup
    screen until the operator chooses a place by hand. A place inside the base folder (not inside a photo folder) is
    allowed with the warning "If you delete, rename or sync this folder, the database goes with it." The Setup row reads
    "Database (kept apart from the photos)". An unpluggable disk is now decided by the device, never the mount path
    (an internal disk is often mounted under /media): udev ID_BUS=usb, a /sys device path through a USB bus, or the
    disk's removable flag refuse it ("This disk can be unplugged; the database must stay on a disk inside this
    computer"); a device that cannot be found is allowed. On Linux a disk formatted for Windows or mounted through
    FUSE (ntfs, ntfs3, fuseblk, exfat, vfat, msdos) is refused for the database ("The database needs a Linux disk…");
    ext4, btrfs, xfs, f2fs and zfs are fine, and photo folders may still go on such disks. The restart a move asks for
    now always ends with exit 75: engine_launcher.py leaves with os._exit once the engine has stopped (the parent-watch
    thread's read of stdin made the interpreter's shutdown abort with SIGABRT); the desktop app also starts again once
    when the engine dies any other way while the pointer still names a move (PYPHOTO_RELAUNCHED_FOR_MOVE stops a loop).
  - Screens: the Setup screen before anything else while needed (src/setup), with the database as a fifth row;
    "Set up my folders…" on the Getting started card, the Import window and Settings › Archive and disks, which also
    lists the four ("Your folders") and the database, with "Move the database…".
- Tests: tests/modules/storage/test_setup.py (real engine: fresh setup, renamed and moved folders, an existing empty
  folder, a non-empty one needing the yes, unwritable, nested, duplicate, relative, network and bad-name folders
  refused, failures part way recording nothing and removing what was made, a gone archive replaced but not one that
  holds photos, import refused and filing failing loudly into a missing archive folder),
  tests/modules/storage/test_dbplace.py (the default place, refusals inside a vault folder, on a network share, an
  unpluggable disk and a sync folder, the pointer and restart, the move finished at start, a failed copy),
  tests/contracts/test_storage.py (stand-in and real); desktop test/engine.test.js (the pointer read at start, a move
  finished by the real engine); Vitest src/setup/setup.test.tsx.
- Status: done (this commit).

### CC-060 · Which photos are checked out, for every grid's Checked out badge
- Asked by: the operator through the later-items builder, 2026-12-18 (a "Checked out" badge on photos out for
  editing in another app, which Settings can turn off; Export's "Check out" tick box stays the only way to check a
  photo out, with no right-click "Edit in another app"). Built by the later-items builder, acting for the architect.
- Why: no PhotoSummary says whether a photo is checked out, and summaries come from many modules (filters, albums,
  similar, places, review, Trash). As for the Edited badge (CC-053), one batched question covers every grid, rather
  than a new field every module would have to fill.
- Change:
  - `checkout.list_checked_out_photos(ctx, photo_ids: list[PhotoId]) -> list[PhotoId]` (new, published, read
    only): the IDs given that have a check-out with status Out, in the order given, each once; unknown IDs left out.
    INVALID_INPUT for anything but a list of photo IDs, or more than 500. Stand-in: its own check-outs (photo 7 is
    Out at the start). types.ts regenerated.
  - No schema, shape or error change. The setting is the device's own (Settings › Appearance, kept in the browser
    like the theme and Marks on photos, D-22), so it needs no settings key.
- Screens: `components/Thumb.tsx` gains `PhotoFlagStore` (EditedStore is now one of them), `checkedOutStore`,
  `useCheckedOut` and `CheckedOutBadge` ("Out" with an icon on small photos, "Checked out" in the large view), drawn
  by Thumb, PhotoCell, the compare grid and the large view; the store is cleared with the Edited answers after each
  change. Settings › Appearance › Photo grid: "Show a Checked out badge on photos out for editing", on by default;
  while it is off the engine is not asked.
- Tests: contract test `test_list_checked_out_photos_names_only_photos_out` (stand-in and real); Vitest
  src/__tests__/checkedOutBadge.test.tsx.
- Who is affected: checkout (L5); the screens.
- Status: done

### CC-061 · Where the last export went, for a lasting "Show folder"
- Asked by: the operator through the later-items builder, 2026-12-18 (Show folder after an export was only a button
  on a notice that fades). Built by the later-items builder, acting for the architect.
- Why: the desktop's showPickedFolder opens only a folder picked with Choose… this session, so the export folder
  could not be opened again later. The engine already records each export's destination (an export root with this
  computer's location), so it can name the folder and the desktop can check it, as Open original does (CC-056).
- Change:
  - `checkout.get_last_export(ctx) -> LastExport | None` (new, published, read only). `LastExport` is `{exported: str,
    destination_name: str, photos: int, folder: str | None, exists: bool}`: the newest ExportLog row's time and root
    name, how many photos its job wrote, the root's location on this computer (None when this computer does not know
    it) and whether a folder is there now. None when nothing was ever exported. An exception to "paths never cross a
    contract", as in CC-056: `folder` is for the desktop's Show folder (and the browser's "the photos are in …"), and
    is never stored by a screen. Stand-in: the made-up folder of its first two exports, then the folder of each
    export it is asked for (it writes no files). types.ts regenerated.
  - Desktop (C18): the preload's fifth function `showLastExportFolder()`, which takes nothing. The main process
    checks the caller, asks the engine for `checkout/get_last_export`, and opens the folder with `shell.openPath`
    only when it is an absolute path whose real path (symlinks followed) is an existing directory
    (`src/photofiles.js` `checkedFolder`). It answers `{ok, reason}`: refused, engine, none, unknown, missing, open.
    `scripts/check-security.js` and the smoke test's bridge list name it; showPickedFolder is unchanged.
  - No schema or error change.
- Screens: `export/LastExport.tsx`, "Last export: <folder> · <day> · <n> photos · Show folder" (the name shown, the
  path only in a tooltip, D-30), at the bottom of the Export window's choices and in Utilities › Refresh all exports;
  a folder that is not there or a computer that does not know it is explained in plain words; in a browser it says
  where the photos are.
- Tests: contract test `test_last_export_names_its_folder_for_show_folder` (stand-in and real); desktop
  test/photofiles.test.js (an existing folder, a symlink, a file, a missing folder, a relative or unknown path);
  Vitest src/export/lastExport.test.tsx.
- Who is affected: checkout (L5), the desktop wrapper (C18), the screens.
- Status: done

### CC-062 · Set as album cover; schema 7
- Asked by: the operator through the later-items builder, 2026-12-18 (an album's cover was always its first
  photo). Built by the later-items builder, acting for the architect.
- Change:
  - Schema 7: `Albums.cover_photo_id INTEGER REFERENCES PhotoIds(photo_id)`, NULL by default. Upgrade 6 to 7
    (`core/db/connection.py` `_upgrade_6_to_7`): one ALTER TABLE in one transaction, after the safety copy every
    upgrade gets; a database whose Albums already has the column only gets its version raised.
  - `albums.set_album_cover(ctx, album_id, photo_id: PhotoId | None) -> PhotoSummary | None` (new, published): the
    photo must be in the album or an album inside it (hand-picked, or matching a smart album's rules); None goes
    back to the first photo. Stored through the album's Op (audited as field cover_photo_id; the same value again
    records nothing); allowed on protected albums, as Pin is; not in AlbumHistory, so Undo album change does not
    take it back. Returns the cover now shown. NOT_FOUND (album), INVALID_INPUT (a photo not in the album, or not a
    photo ID).
  - `albums.get_album_cover(ctx, album_id) -> PhotoSummary | None` (new, published, read only): the chosen cover
    while it is still in the album or an album inside it (not removed, not in the delete vault, still matching the
    rules), else the first photo as list_album_photos orders it, for an album with no photos of its own the first
    photo of the albums inside it, else None. NOT_FOUND.
  - Stand-in: the same rules over its made-up albums. types.ts regenerated. No error change.
- Screens: `albums/covers.tsx` asks get_album_cover for each album (the wall and the album list), again after a cover
  is set; inside an album (hand-picked or smart) the photo menu and the selection bar have Set as album cover, for
  one photo (more than one, or none, is explained), with a notice whose button goes back to the first photo; on the
  cover wall a cover's right-click has Open, Choose its cover… (opens the album and says how) and Use its first
  photo as cover.
- Tests: contract test `test_album_cover_is_chosen_and_falls_back_to_the_first_photo` (stand-in and real); module
  tests tests/modules/albums/test_cover.py (a deleted cover, the audit, a protected album, the 6 to 7 upgrade);
  Vitest src/albums/albumCover.test.tsx.
- Who is affected: albums (C9), the schema (every module opens schema 7), the screens. Another builder changing the
  schema at the same time must take schema 8.
- Status: done

### CC-063 · 1 January dates from 1999 to 2012: an unknown date unless the camera left other details
- Asked by: the operator through the orchestrator; the operator decided the rule on 2026-12-18 ("1 jan 1999 is
  date unknown, unless in the EXIF it has other meta data and it also has Jan 1, 1999 to 2012. if no other meta
  data exists, then its definitely date unknown"; they used 1 January 1999 as their own "unknown date" in older
  software). Built by the dates builder, acting for the architect.
- Why: Spec 3's rule B1 ignored every 1 January, first-hour date from 1999 to 2012 as "camera clock not set",
  even from a camera that left its make, model and exposure (a real New Year photo was lost); and a date written
  with no time (IPTC, XMP, a sidecar) slipped past it.
- Change (behaviour only; no signature, shape, schema, flag or job type changes):
  - Suspect: 1 January of any year 1999 to 2012, 00:00:00 to 00:59:59 (a date with no time counts as 00:00:00; a
    year or month alone never does), from any date the scorer reads from the file or beside it (EXIF, IPTC, XMP,
    video, GPS, sidecars, the copy beside the original, a timestamp file name).
  - Nothing else from the camera (core/dates/_evidence.has_camera_details: no Make, Model, Software,
    ExposureTime, FNumber, ISO, FocalLength, GPS position or lens tag in the file's own metadata; a date with only
    orientation, resolution or colour space has nothing else): the date is ignored as before (role "ignored",
    flag/issue unset_clock), so the photo is undated exactly as one with no date (no_date, Needs review, filed
    as undated) unless another source dates it. The row stays in DateEvidence as evidence with the note
    "1 January 1999 with nothing else from the camera: treated as an unknown date"; it is never offered as an
    answer or used as the taken date.
  - Other camera details: the 1 January date is kept and scored like any other date (a midnight time still counts
    60%, as rule E8).
  - Source order unchanged: a file name, sidecar, sibling or folder date still wins as before.
  - Screens: the details panel's Dates list shows an ignored date's note in place of its value.
  - Not done: RULES_VERSION stays 1, so photos already scored keep their dates until they are rescored.
- Tests: tests/modules/dates/test_placeholder_dates.py (ExifTool-written photos: 1999 alone, a lone date, Make and
  Model, each detail kind, 2005 with only orientation and resolution, the first hour, 2013, a file name date, a
  folder date, 2 January 1999, a year alone); tests/modules/dates/test_rules.py B1 now has no camera details, and
  a new case keeps 2000-01-01 00:03 from a Canon.
- Who is affected: dates (C3) only; review (C11) and filters read the same flags and rows.
- Status: done (this commit).

### CC-064 · "Make an album from its folders": the folder-tree album of Spec 3 is made only when the operator ticks it
- Asked by: the operator through the orchestrator, 2026-12-18, while importing. Decisions of the operator on
  2026-12-18: (1) a source's folders become an album only when they say so ("trees are only important if I SAY
  THEY ARE"): CC-008's automatic folder-tree album is now opt-in, off by default for every source; (2) "The Name
  of the Album in the APP UX must be unique, none of the folder names in the physical tree have to be unique":
  D-23 is unchanged, so a tree makes ONE album and never sub-albums; (3) the album opens as the tree on the drive,
  and its tags are the folder paths from the top folder, every level, dates included ("Xmas|2025",
  "My Homes|NH"), exactly as Spec 3 "Imported folder trees become albums, not folders" and Spec 2 "Folder trees at
  import" say. Built by the import-window builder, acting for the architect.
- Why: a section of an old archive in year/month/day folders must not become an album; a tree of homes, trips or
  holidays must become one, browsable as the tree it was and searchable by path.
- Change:
  - imports.SourceChoice gains `make_album: NotRequired[bool]` (default: the source's remembered choice) and
    `add_to_album: NotRequired[int]`. start_import remembers make_album (SourceDirectories.enable_sub_albums, 1 on,
    0 off; carried from version 1, no schema change; new sources start at 0).
  - imports.ImportSource gains `make_album: bool`. imports.SourcePreview gains `make_album`, `album_name` (the
    source's name, or the name of the album an earlier import of it made) and `album_clash: AlbumClash | None`
    (another album has that name, D-23); `new_album` is None when make_album is off. New shape AlbumClash
    {album_id, name, kind}.
  - start_import refuses a ticked make_album whose name another album has with CONFLICT (details root_id,
    album_id, name) before anything is read, unless add_to_album names that album. The Import window asks first:
    "An album called X already exists. Add these photos to it / Choose another name".
  - The import keeps make_album and add_to_album in ImportSession.notes. archive.run_finish_step makes the album only
    when make_album is true, for the source's own folder, named after the source.
  - albums.create_folder_tree_album gains `add_to: AlbumId | None = None`. It makes exactly one smart album:
    rules "original folder under <the source's folder>", group_by ["folder"], Write as tags on, tag target its own
    name (tag_mode custom), is_folder_tree. A second import of the source finds it by its folder (not its name) and
    adds to it. add_to: a smart album's rules gain "or original folder under <folder>"; a hand-picked album gets
    the photos. No sub-album is ever made.
  - Folder-tree tags: each photo gets the album's tag and every folder name below the top folder: "My Homes|NH",
    "Xmas|2025", "My Homes|Stockholm|Kitchen"; a photo in the top folder gets "My Homes". Written as hierarchical
    keywords (lr:hierarchicalSubject) and plain keywords by the write job, as every album tag.
  - filters: new group level "folder": the original folders as a tree below the photos' common top folder, a
    heading per folder named by its own name only, level = depth, key = the folder; only alone. Shared by the
    module and its stand-in (core/filters/_foldertree.py).
  - filters search: every tag path and the paths above it are search words by their last level and by the whole
    path typed with |, / or › ("My Homes/NH"). A suggestion names the whole path ("Tag: My Homes › NH",
    "Tag: Paintball › NH" are two suggestions). A search run on "NH" matches every path with an NH level; on
    "My Homes/NH" only that path (core/filters/_tagwords.py, shared with the stand-in).
  - With make_album off: no album and no tags from folder names; folder words stay event clues as before.
  - Watched folders imports use each source's remembered choice (a name clash there is reported, not asked).
  - Screens: the Import window's "Becomes an album" cell (big tick box, the album name to click and rename, "with N
    folders", the clash question); the Albums tab shows a folder-tree album's folders under it as a tree (arrows
    to open and close, a folder shows its photos and those below); the search field lists suggestions as you type.
    Help: importing.md.
- Tests: tests/contracts/test_imports.py (make_album off until chosen and remembered; a name clash asked about
  before importing; stand-in and real); tests/modules/imports/test_folder_tree_album.py (Xmas › 2025, 2024, 2023,
  My Homes › Spain, NH, Boston, Stockholm › Kitchen and Paintball › NH, every module real: one album each, the
  trees, the path tags with dates, a folder's photos, NH suggested twice with its paths, My Homes/NH once, a
  second import adds no album and no node; ticked off: no album, no tags); tests/modules/imports/
  test_import_job.py; tests/modules/archive/test_filing.py; tests/modules/albums/test_folder_tree_tags.py;
  Vitest: folderTree.test.tsx, topBarSearch.test.tsx, ImportWindow.test.tsx.
- Who is affected: imports (C1), archive (C5) finish step, albums (C9), filters (C8) grouping and search, the
  Import window, the Albums tab, the search field.
- Status: done (this commit).

### CC-065 · A date decision answers the photo's date questions: review clears C3's date issues, and Undo puts them back
- Asked by: the operator through the orchestrator, 2026-12-18, reviewing old photos dated only by a year or a month
  and year from their folders: "when I select 10 and press the button ... it gives an error: Impossible date and
  does nothing"; "I select ... 1967, month not known (folder name) ... It does nothing and if I click off the photo
  and back on it lost the date I just picked"; "it sets it, but it does not clear it from the grid". Built by a
  builder acting for the architect.
- Why: review.set_taken_date saved every date (each photo's own suggestion, a year-only date found), but the
  photo's date questions in PhotoIssues (partial_date, impossible_date, midnight, lone_date, dates_disagree, ...)
  were written only by the scorer (C3), and the scorer never scores a decided photo again. So a settled photo kept
  its Issues box, its warning sign and its place in Needs a date; the box asked again with the scorer's old
  suggestion picked, which looked like the chosen date was lost, and "Accept date" there put the old suggestion
  back.
- Change (behaviour only; no signature, shape, schema, flag or job type changes):
  - Ownership: review (C11) also writes PhotoIssues rows of C3's date kinds (no_date, partial_date,
    dates_disagree, before_1900, midnight, lone_date, batch_stamped_time, sidecar_date_from_modified, unset_clock,
    impossible_date, outlier) for the photos it decides. C3 still adds and clears them when it scores.
  - A decision (a date typed, a suggestion or a date found accepted, No date, a time shift) clears the photo's
    date issues in the same transaction; they are part of the decision's ChangeLog snapshot ("issues", each with
    its detail and time), so Undo puts them back exactly. Decisions recorded before this change have no "issues"
    in their snapshot: their Undo leaves the issues as they are.
  - use_suggestion on a photo whose date the operator already gave or confirmed changes nothing (not counted,
    not failed); it no longer puts the scorer's suggestion back.
  - At engine start (review's job registration) the date issues of photos already settled before this change
    (date source operator, or No date) are cleared once; it finds nothing afterwards.
  - Screens: a change to a photo (a date set) loads the grid again, so a photo that no longer belongs (Needs a
    date) leaves it at once with the sidebar counts, and the selection moves on to the next photo; several
    photos selected: "Use the suggested dates" asks only for the photos with a date question, each gets its own
    date, and the notice says "Set 8 dates. 2 photos had no suggested date and were left as they were." with
    Undo; the Issues box's own fix also goes into the notices with Undo.
- Tests: tests/modules/review/test_settled_dates.py (a bulk accept of a time, a month and a year with a "before"
  limit and two with nothing: each its own date, the skipped ones untouched, questions cleared and put back by one
  Undo; a year-only folder date chosen, read back twice, filed in 1967/00/00, kept by a later Accept; questions
  left from before cleared); Vitest datesSettle.test.tsx.
- Who is affected: review (C11); filters, the grid, the Issues box and Needs a date read the cleared rows.
- Status: done (this commit).

### CC-066 · The photo's own dates agree: Quick review, not Needs review, and one button accepts them all
- Asked by: the operator through the orchestrator, 2026-12-18: "When you have many dates in the EXIF that basically
  agree (YYYY, MM agree, DD is blank or 1), these are right ... three times, that is enough", then "set them to
  Quick Review and I can select them all, knowing them all, and Approve it. But they all sit in Needs Review and
  that is 746." Built by a builder acting for the architect.
- Why: Spec 3 has no such rule. Its weights count a copy of the same date (IPTC or XMP equal to EXIF) as only
  copy_agree (3 points), a typed date before the digital era as 40, and a named-camera date before 1995 as
  impossible, so scans dated by hand in three fields scored 40-50 and waited in Needs review (Level 3).
- Change (behaviour; no signature, shape, schema, weight or job type changes):
  - core/dates/_score.py rule 6: when two or more of the photo's own date fields from different places (EXIF,
    IPTC, XMP, a sidecar, the file name) agree, that date is the suggestion and the photo waits at most at Quick
    review (score at least level_2_min). A photo the other rules accept (Level 1) is scored exactly as before,
    and the rule never moves a photo to a worse level. The date: exact when every field agrees
    exactly; else the day all that give a day agree on, with their time when every time given agrees, unless that
    day is the 1st; else the month. A day is never made up; a year alone is not an agreement.
  - The agreeing fields' doubts are answered: a named-camera date before the digital era counts as one of them
    (new evidence flag before_digital_era), and their impossible_date, lone_date and midnight issues are not raised.
    A modern date beside an older agreeing group is the copy date (a limit), as Spec 3 says for people-given dates.
  - Unchanged: fields that disagree stay where they were; a 1 January 1999-2012 date with nothing else from the
    camera (CC-063), a sidecar copied from the file's modified date, an app's import name and UTC clocks never
    count; partial_date stays on a month-only date; a conflict from any other source is Level 4.
  - The reason in plain words is the base date's note: "3 dates in the file agree (EXIF, IPTC and XMP)", "4 dates
    in the file and its name agree (...)", shown with the dates found.
  - RULES_VERSION 2 (the dates stand-in too). At engine start (dates' job registration) photos still Pending in
    review whose DateEvidence is from older rules are scored again by a logged rescore job; the rescore never
    touches a photo the operator decided (photo_state 'open' only).
  - Screens: Quick review in the Needs review window has a big "Accept all N suggested dates" button: every photo in
    the list gets its own suggestion in one call (one Undo step), and the notice names the ones with none.
    Several photos selected in a grid: photos waiting in Quick review or Needs review count as date questions
    ("Date waiting for a look"), and with more than 100 selected every selected photo is offered.
- Count on a scratch copy of the operator's library: of 751 photos waiting at Level 3, 664 move to Quick review;
  6 at Level 4 too (their only conflict was the modern copy date).
- Tests: tests/modules/dates/test_agreeing_dates.py (ExifTool-written files: three fields agreeing exactly before
  1995, month with the 1st or blank, the 1st with a time, a real day, a modern copy date, disagreeing fields,
  one field alone, the 1999 marker in every field, a modern camera photo unchanged; the start-up rescore takes
  only waiting photos and leaves a hand-set date alone); Vitest datesSettle.test.tsx (Accept all).
- Who is affected: dates (C3) scoring and start-up; review lists and the Needs review window; the Details panel's
  many-photo summary.
- Status: done (this commit).

### CC-067 · A folder-tree album's own folders: move photos between folders in the album only; schema 8
- Asked by: the operator through the orchestrator, 2026-12-18: "The album view is NOT a folder tree, it's just a big
  long list, so you can't drag things to another folder ... it would be nice to have both views as an option: True
  Tree, or list like this. I like the tree to click into a YEAR and be able to jump around." Built by the album-folders
  builder, acting for the architect.
- Change:
  - Schema 8 (`core/db/upgrade_v8.py`, after the safety copy every upgrade gets, one transaction):
    `AlbumFolderPlaces (album_id → Albums ON DELETE CASCADE, photo_id, folder; PRIMARY KEY (album_id, photo_id))`, a
    photo's place in a folder-tree album after Move to folder, the folder below the album's top folder with `/` ('' the
    top); `AlbumFolders (album_id, folder)`, folders made with New folder here (and folders a move empties), kept while
    empty; AlbumHistory's action may be `folders` (the table rebuilt, rows kept). No foreign key to PhotoIds, so the
    vault's forget needs no change (a forgotten photo's row matches nothing). Writer: albums (C9).
  - A photo's folder in a folder-tree album is its AlbumFolderPlaces row, else where its original folder sits below
    one of the album's top folders (its "original folder under" rules). PhotoFolders is never changed.
  - albums, new and published: `list_album_folders(album_id) -> list[AlbumFolder]` (the top first, then depth first by
    name; AlbumFolder {folder, name, path, depth, photo_count, total_count, cover_photo_id, has_children, made_here});
    `list_album_folder_photos(album_id, folder, include_below=False, cursor, page_size) -> Page[PhotoId]`;
    `set_album_folder(album_id, photo_ids, folder) -> FolderMoveResult` (BatchResult + folder, name; Move to folder);
    `create_album_folder(album_id, parent, name) -> AlbumFolder`; `update_album_folder(album_id, folder, name) ->
    AlbumFolder` (Rename: everything in it moves with it); `delete_album_folder(album_id, folder) -> None` (Remove
    empty folder; CONFLICT while it holds photos). INVALID_INPUT for an album that is not a folder-tree album;
    CONFLICT on protected albums. Each change is one AlbumHistory step `folders` (ChangeLog fields folder_places and
    album_folders), so `undo_album_change` takes back a whole move. A move's album tags follow the folder through the
    album's tag route ("Old Bower Pictures|1957|(07) July" → "Old Bower Pictures|1958") and the write job writes them.
  - A second import of the same tree (create_folder_tree_album finding its album by its folder) brings the album up to
    date: new photos get their tags, moved photos keep their places.
  - filters: new rule kind `album_folder` {album_ids: [one album], folder, include_below}. With such a rule in the
    filter, the group level `folder` is the album's own tree (keys "/" and "/1957/(07) July", the top's photos first
    under the album's name; core/filters/_foldertree.album_tree_groups, shared with the stand-in). The stand-in reads
    the places through albums.list_album_folders and list_album_folder_photos.
  - Stand-ins: both modules, in memory. types.ts regenerated.
- Screens: Albums tab: a folder-tree album has an arrow in the album list and opens its tree (every depth, counts);
  a big Folders | List switch at the top of the album, remembered per album; Folders: the clickable path, a tile per
  folder (cover, name, count), New folder here…, then the photos directly in the folder; List: every photo with a
  bold heading per folder. Photos dragged onto a folder (tree, tile or path) or right-click › Move to folder… (a tree
  picker) move there, with Undo and "Moved 12 photos to 1958"; right-click a folder: Open, New folder here…, Rename
  folder…, Remove empty folder. Photos sidebar: the album opens its folder tree when clicked; a folder shows its photos;
  photos dragged from the grid onto a folder move there. Every group starts open each time an album is opened.
- Tests: contract test `test_a_folder_tree_albums_own_folders` (stand-in and real); tests/modules/albums/
  test_folder_moves.py (a real import of a 3-level tree: moves, tags follow, original folders unchanged, the grid and
  the List headings follow, Undo, New folder kept, Rename, Remove empty folder, a second import keeps the moves);
  Vitest src/albums/folderTree.test.tsx.
- Who is affected: albums (C9), filters (C8) rule and grouping, the schema (every module opens schema 8), the Albums
  tab, the Photos sidebar.
- Status: done

### CC-068 · One definition of "a date to check": every count agrees; settled dates ask nothing; Correct date for many
- Asked by: the operator through the orchestrator, 2026-12-18, after testing the real app: the Photos window said
  "Needs a date 253" in the sidebar, "Needs a date: 389" over the grid and "345 dates to check" in the details panel,
  while Needs review said Quick review 445 and Needs review 507; a photo whose camera, IPTC, XMP, GPS and file name
  dates all agree (only the file's copy date later) showed Accept and Correct; a photo with 4 agreeing dates was under
  Needs a date; Accept date "did not stick"; right-click › Correct date with several photos said it was not built.
  Built by a builder acting for the architect.
- Why: each place counted its own way. Needs a date was the issues no_date and partial_date, so every month-only date
  (CC-066 puts photos whose own fields agree on a month at Quick review) was also "Needs a date"; the sidebar was
  counted once and not again after the start-up rescore (CC-066) changed the issues; the details panel counted every
  undated photo and every level 2+ photo with no review row; the filter engine's level was the archive's, not the
  review list's, and its Pending took any review row and photos still waiting for import approval; a date question
  (midnight, batch-stamped time...) on a photo accepted at import kept its issue badge, its Issues box and its place in
  "Dates that look wrong"; and the details panel showed Accept date and Correct date on every photo.
- Change (behaviour; no signature, schema, weight or job type changes; types.ts unchanged):
  - New shared part `core/shared/date_queue.py`: a photo waits for a date decision when its newest UnreliableDates row
    (one per photo, whatever its revisions) is Pending and it is not only a spot-check pick; while it waits its level
    is the review row's; queues 2 Quick review, 3 Needs review, 4 Problems, 5 No idea. Review's lists and counts and
    the filter engine use it: the `date_level` rule and grouping give a waiting photo its review list's level; the
    `review_status` rule and grouping read the newest review row and no longer call a photo waiting for import
    approval Pending (its PhotoSummary.review_status still says Pending; its stage says where it waits).
  - Needs a date (system filter) is the photos waiting at No idea: nothing usable says when (at most a copy date that
    only says "taken before"). Rules: review status Pending and level 5. A library with the older definition gets the
    new one in place at its next start (`_system.REDEFINED`; same ID, so albums and tabs keep pointing to it; the
    change is in ChangeLog). partial_date stays on month-only dates as before.
  - A date question (C3's issue kinds) is open only until the photo's date is settled: decided in review, a spot-check
    pick, or accepted at import (Level 1 or the operator's date, no review row). Settled photos' date questions are
    left out of the `issue` rule and grouping, PhotoSummary.has_issue (the badge), get_photo's issues (the Issues box)
    and find_next_issue. The rows stay; the Date quality `date_flag` rule still finds what the scorer noticed.
  - review.set_taken_date with use_suggestion queues the date to be written into the files for every photo it decided,
    also when the date itself did not change (a suggestion already filed), as its docstring says.
  - Stand-ins: filters' sample Needs a date, level and review status as above; review unchanged.
- Screens: one rule (PhotoCell `waitingLevel`, the engine's) for the badge, the selection's "N dates to check", the
  Issues summary and the details panel. The details panel asks Accept date / Correct date only while the date waits
  (or for a spot-check pick); a settled date shows "Date settled: nothing to check" and a quiet "Change the date".
  Accept date has Undo and a plain message when it cannot accept. After Accept or Correct the panel, the grid, the
  sidebar and an open Needs review window ask again; a background date job (the start-up rescore, a time shift)
  finishing has them ask again too. Right-click › Correct date… (one or many photos, grids and the map's photo strip):
  the same date picker, one call for all, one Undo; the selection bar's Correct date uses the same code.
- Count on a scratch copy of the operator's library (before → after): sidebar Needs a date 387 → 39 (= No idea 39);
  Quick review 776, Needs review 192, Problems 21, No idea 39 in the sidebar, the grid and the Needs review window
  alike; "Dates that look wrong" 374 → 43 (331 were date questions on photos accepted at import); issue badges on
  photos accepted at import with agreeing dates: gone. The CC-066 rescore puts no photo whose own dates agree (with
  nothing disagreeing) below Quick review.
- Tests: tests/modules/review/test_one_date_queue.py (every count agrees, a two-revision photo counted once; Needs a
  date; the older Needs a date redefined in place; a settled photo asks nothing; Accept sticks and is written into the
  file; Correct date for many is one Undo); contract test `test_one_definition_of_a_date_to_check` (stand-in and
  real); tests/contracts/test_filters.py and tests/modules/filters/test_engine.py updated to the new Needs a date and
  review status; Vitest src/__tests__/oneDateQueue.test.tsx.
- Who is affected: review (C11) lists and decisions, filters (C8) rules, badges and system filters, the details panel,
  the right-click menu, the sidebar and the Needs review window.
- Status: done (2726b80, 2026-12-18; merged to version-2). Status line added by CC-094.
### CC-070 · Videos play; Open in its own window opens one; the sidebar's Map shows every photo; Similar photos in the main area
- Asked by: the operator through the orchestrator, 2026-12-18, after testing the Linux AppImage: "So there is no way to play
  videos? I see them, but I can't play them", "The button in the right bar that shows I can view it in its own window does
  nothing", "Maps says there are no photos with GPS. Yet I know that not to be true", "When I click on the left panel's
  Similar Photos, it does a popup window instead of displaying things in the main window". Built by a builder acting for
  the architect.
- Why (root causes):
  - Videos: nothing served a video's file; the large view drew the video's frame as a still (`<img>`), so there was
    nothing to play.
  - Own window: the button was a link with `target="_blank"`; the desktop refuses every window a page opens by itself
    (`setWindowOpenHandler` → deny, by design), so in the app it did nothing.
  - Map: the engine was right (the operator's library: 570 approved camera positions on the map, 2 more in the delete
    vault). The map always showed only the photos of the list or album shown in Photo Review, without saying so, and when
    those had no position it said "No photo has a position yet". Opened from a list such as Needs a date (no positions),
    it looked as if the library had none, though the sidebar's Map line counted 570.
  - Similar photos: it was built as a pop-up window (`.modal`) while Needs review and Duplicates open in Photo Review's
    own layout (ReviewPane), as Spec 7 and its boards show the Review lists.
- Change:
  - images, new and published: `get_video(photo_id) -> VideoFile {path, size, media_type}`: the video's current file (the
    archive copy, the delete vault copy, or the staging copy while waiting), read only, never converted. Errors:
    NOT_FOUND, INVALID_INPUT (not a video), PRECONDITION_FAILED (no location on this machine), EXTERNAL_FAILED (the file
    is not there: its disk is not connected). The web layer serves it at GET/HEAD `/video/<photo_id>` with range requests
    (`api.routes.VIDEO_FUNCTIONS`), never under /api; like CC-004a's map files, the path is for the web layer only.
    Stand-in: a small frameless container written to the temp folder (not playable). types.ts regenerated (`VIDEO_BASE`,
    `videoPath(photoId)`).
  - Desktop (C18): the preload's seventh function `openPhotoWindow(photoId)`: the main process checks the caller, makes
    the address itself (`security.photoWindowUrl`: `<engine origin>/?photo=<id>`) and opens a second BrowserWindow with
    `security.webPreferences()`, one per photo, closed with the main window. Permissions: still all refused, except
    `fullscreen` for the engine's own pages (`security.isAllowedPermission`), so a video's Full screen button works.
    `scripts/check-security.js` checks both, and the bridge list; the packaged smoke test opens a photo window through
    the bridge and checks it drew the photo in a locked-down window (`SMOKE own window`), and with
    `PYPHOTO_SMOKE_PLAY=<video photo id>` plays and seeks a video in the window (`SMOKE play video`). No CSP change: the
    engine's pages have none; the video comes from the engine's own origin, which the request filter already allows.
  - No schema or error change.
- Screens:
  - `components/VideoPlayer.tsx`: `<video controls>` from `videoPath`, the frame as its poster. A video Chromium cannot
    decode (an error, or sound with no picture: HEVC on Linux) shows "This video can't be played inside the app." with
    "Open in my video player" (CC-056's open archive copy with the system's player), or in a browser "Download the
    video"; a file that is not there says "Is its disk connected?". Never a black box. The large view plays videos
    there (Space and the arrows are the player's while it has the keyboard; Esc still goes back).
  - `viewer/PhotoWindow.tsx`: the page at `/?photo=<id>` (App.tsx): the photo fitted, Full size on a click, Full screen,
    Close and Esc; a video plays. `viewer/ownWindow.ts`: the large view's and the Details panel's "Open in its own
    window" buttons ask the desktop; in a browser they open a tab.
  - Map: the sidebar's Map line opens the whole library (command `view.map.all`), as its count says; M (View › Map)
    still maps the photos shown, and then says so above the map ("Only “Needs a date” · Show all photos"); when those
    have no position but the library has some: "None of these photos has a position ... 570 photos in the library have
    one" with Show all photos on the map. All photos (an empty filter) is the whole library.
  - Suggested area-only places (the 1,561 'place_name' suggestions): not on the map, as Spec 7 says ("Nothing is placed
    without the operator"); they wait in Location review. Approved area-only positions are drawn at their place's middle,
    as before.
  - Similar photos opens in Photo Review's layout like Needs review: "Similar photos" where the tabs are, the stacks in
    the middle, the chosen stack (Compare side by side) in the details column, Stacks | Look-alikes; Back to photos, ×,
    Esc and any other sidebar line go back; the sidebar marks its line while it is shown.
- Tests: contract test `test_a_video_gives_its_own_file_to_stream` (stand-in and real); tests/modules/images/
  test_images_real.py (the file as it is, read only; disk away; a photo); tests/api/test_api.py
  `test_a_video_streams_with_ranges_so_the_player_can_seek` (206 with Content-Range, HEAD, the key, never under /api);
  desktop test/security.test.js (the window address, full screen only); Vitest src/viewer/viewer.test.tsx (player,
  cannot-play and disk-away words, own window from the large view and the Details panel, the ?photo= page),
  src/map/map.test.tsx (a map opened on a list), src/__tests__/sidebarOrder.test.tsx (Similar photos in the main area;
  the Map line's command).
- Who is affected: images (C7), the web layer (C17), the desktop wrapper (C18), the large view, the Details panel, the
  map, Similar photos.
- Status: done (this commit).
### CC-069 · Photos go into every album as into a folder; a count is what opening shows
- Asked by: the operator through the orchestrator, 2026-12-18, testing the app on their library: "it says 2
  photos, but then when you click on the folder, it says No Photos" (a folder of a folder-tree album); "if I want
  to add a photo to a tree album, how do I do that? ... With a tree I drop it right in the folder and it gets all
  the associations"; "Right click on photo, Add to Album. It says no Albums to add to ... I should be able to add
  to either folder type. If I add to a sub folder of a live/dynamic/tag driven, then it just adds those tags".
  Built by the album-fixes builder, acting for the architect.
- Why: (1) a folder's counts (albums.list_album_folders) count the album's photos still in review (the album's
  rules include them), but the Photos sidebar opened a folder or an album with a filter that left them out, so
  a folder showing "(2)" of undated photos opened empty; and a smart album's count in the album list was the count stored at
  its last refresh, so it drifted from what it shows after dates, tags or deletes changed. (2) A folder-tree
  album's photos were only its rules' photos: nothing could be put into one of its folders. (3) Add to album
  listed only hand-picked albums.
- Change:
  - A folder-tree album also holds the photos put into one of its folders by hand: their AlbumFolderPlaces row
    (CC-067) makes them members, as a file put in a folder. No schema change. albums members, filters in_album
    and album_folder (core/filters/_query.py album_own; the stand-ins through albums) all count them; they are
    shown as the album shows its photos (not in the vault; in review only when its rules include those).
  - filters rule album_folder holds only the album's own photos (it now includes in_album of its album), so a
    folder opened anywhere shows exactly what its count counts. The screens open a folder with the rule alone
    and include_in_review on; the Photos sidebar's album, folder and tag lines open with include_in_review on,
    as their counts count those photos; an album's line counts its albums inside too (its pick does).
  - albums.set_album_folder: a photo not yet in the album joins it in that folder (gets the album's tag of that
    folder, like the photos from there; its original folder never changes). FolderMoveResult gains `added: int`
    (of changed, the photos that joined). Per-photo NOT_FOUND now only for an unknown or vaulted photo. One
    album history step: undo_album_change takes them out again.
  - albums.add_to_album works on every album that can take photos: hand-picked as before; a folder-tree album
    takes the photos not in it yet into its top folder (photos already in stay where they are); a smart album
    whose rules tags alone can meet (a tag rule; tags joined with "and"; the first such branch of an "or"; never
    a negated rule or a path under Albums) gives the photos those tags through ratings.add_tags (so
    ratings.undo_last_apply takes them back) and re-checks the smart albums; changed counts the photos that
    joined, and a photo that got the tags but is still waiting in review for an album that leaves those out
    fails with CONFLICT. Any other smart album: CONFLICT with the reason in plain words.
  - albums.remove_from_album on a folder-tree album takes out the photos put in by hand (their place row goes,
    one history step); a photo that came from the album's folders on the drive stays (CONFLICT in failed).
  - New, published, read only: `albums.list_album_targets() -> list[AlbumTarget]`, every album in the tree's
    order (depth first, the operator's order) with how it takes photos. AlbumTarget {album_id, name, parent_id,
    path, depth, membership, is_folder_tree, is_protected, add_by: AddBy, tags, reason}; AddBy "photos" |
    "folder" | "tags" | "none". A protected folder-tree album is "none" ("switch Protect off first"); a smart
    album with no rules holds every photo already; tags off: "none" with its reason.
  - An album's count in the album list (photo_count of a smart album) is worked out again whenever anything
    changed since it was last worked out (the newest ChangeLog row and the newest photo ID are the mark), else
    reused; the stored cached_count stays the baseline Refresh compares with (core/albums/_sync.shown_count).
  - Stand-ins: the same rules over their made-up albums. types.ts regenerated.
- Screens: Add to album… lists every album as the tree (recent first): a folder-tree album opens with its arrow
  to its folders at every depth, pick the album or a folder ("Put 2 photos in Trips › Italy"); a tag-driven
  album names the tag the photos get; an album that can't take photos says "Can't take photos" and, clicked,
  why. Photos dropped on any album in the Albums tab's list, or on any folder of any folder-tree album there or
  in the Photos sidebar, go in the same way, with Undo (albums/putIn.ts). Remove from album in a folder-tree
  album. The Folders view shows the folder tiles in the photos' own scrolling area, above this folder's photos
  (PhotoGrid `lead`). A group heading's tick box pages through every photo of the group, 1000 at a time
  (state/groupIds.ts; it asked for pages of 2000 and 5000: "page size must be 1 to 1000"). Right-click › Tag…
  (components/TagDialog.tsx) adds one or more tags, with the tags already used to pick from, to every chosen
  photo, with Undo; Rotate is in every photo menu (the map's too); the details panel's tag field has Undo.
  Help: albums.md.
- Tests: contract test `test_photos_go_into_every_kind_of_album` (stand-in and real); tests/modules/albums/
  test_put_in_folder.py (a real import: every folder's counts equal what opening it shows, an undated photo in
  review included; a photo from elsewhere put in a folder gets its tag, keeps its original folder, Undo takes it
  out; the album list's count follows a tag added outside the albums; Add to album on a tag album); Vitest
  src/albums/putInAlbums.test.tsx and src/albums/albums.test.tsx (Add to album lists every kind, folders,
  Undo).
- Who is affected: albums (C9), filters (C8) in_album and album_folder, the Add to album picker, the Albums tab,
  the Photos sidebar, the photo menu.
- Status: done
### CC-071 · Titles quick as tags; one tree picker; one right-click menu; X, D, I, T; Expand all / Collapse all
- Asked by: the operator through the orchestrator, 2026-12-19: "In option to Move to Folder (why did you not say
  Album?) The folder tree is a list, it should be exactly as you did in the Left Panel allowing expansion"; "when I
  select multiple I get the photo menu option in text at bottom ... Lets remove it. Right click works always"; "Maybe
  we switch X For Delete. D for Dates, C for Compare?"; "we should have a Expand All/Collapse All button ... give it
  a default viewing when opened Collapsed, Expanded"; "the ability to put a Title (subject) on these quickly. Same as
  Tags". Built by a builder acting for the architect.
- Change:
  - PhotoSummary gains `title: NotRequired[str | None]` and `caption: NotRequired[str | None]` (PhotoFields), given
    by filters' grid lists (list_photos, get_photo's summary, find_photos) and the stand-in, so a grid can show the
    title under each photo and several photos' titles can be compared. Other lists may leave them out. types.ts
    regenerated. No schema change.
  - A photo's title at import (archive `_records._FIELD_TAGS`, merge `_TEXT_TAGS`): Title (XMP-dc), ObjectName
    (IPTC), Headline (XMP-photoshop / IPTC), XPTitle, XPSubject (Windows' Title and Subject), best first. A title
    already in PhotoFields (typed by the operator, or read before) is never replaced (the first write only fills
    an empty PhotoFields; a re-read fills only empty fields), as before. Writes stay ratings.set_photo_text through
    the write job (XMP-dc:Title, IPTC ObjectName; the caption as description).
  - Search: the text chip already searched the title and caption; its words say so: "Title, caption or tag: …".
- Screens:
  - Title & caption: the details panel's top has Title and Caption, edited in place (Enter keeps, Esc puts back,
    Undo in the notice); with several photos chosen, typing sets all of them ("Different titles: type to give all N
    the same title" when they differ). Right-click › Title & caption… (I) for one or many (components/TitleCaption.tsx).
    View › Titles: Under photos / Hidden (kept on this device) shows the title in a strip under each thumbnail in
    every grid. The large view's top bar shows the title (the file name when none), with a Title (I) button.
  - One right-click menu: the text bar under two or more chosen photos (SelectionBar) is gone. Everything it had is
    in the right-click menu for one photo and many: Favourite, Red X, Edit, Compare, Underwater fix, Correct date…,
    Add to album…, Delete marked…, the grid's own actions (Set as album cover, Move to album folder…, Remove from
    album), and Deselect all (Esc). Stars and colours for several photos apply at once with Undo (the many-photo
    details panel's stars and colours too), no Apply step.
  - Keys: X = Red X on or off (was D); D = Dates (one photo: its details open on the date choice, Another date in
    the Issues box for a date question, else Correct date; several: Correct date…); I = Title & caption…; T = Tag…;
    C stays Compare; Ctrl+I = All file information (CC-072); Import moved to Ctrl+Shift+I. The same in the large
    view (C no longer corrects the date there; Details is its button), the map's photo strip, compare (X marks to
    delete) and Waiting for approval (A approve, X reject, D correct date). The desktop's development-only Developer
    Tools moved from Ctrl+Shift+I to F12. Every menu hint, button key, the keys list (help/keys.ts: Settings › Keys,
    the ? window, Help) and the Help pages say the new keys. Settings › Keys: red_x's standard key is X; new
    changeable dates (D), title (I), tag (T), file_info (Ctrl+I); details (I) is gone (compare's I is fixed).
  - One tree picker (albums/PickTree.tsx): Move to album folder… (renamed from Move to folder…) and Add to album…
    show their albums and folders as the left panel shows its tree: closed at first (top level only), opened with
    the ▸ / ▾ arrow, big lines; double-click a line to choose it and go. Add to album… loads a folder-tree album's
    folders when its line opens.
  - Groups: Expand all / Collapse all above every grouped list (Photos, and an album's List view), for every level.
    "When opened: Groups expanded / Groups collapsed" (View in Photos; beside the buttons in an album's List view)
    is kept on this device for the Photos view and per album (state/useGroupFolds.ts); expanded is the standard,
    so CC-067's "every group starts open" stays the default.
- Tests: contract test `test_grid_cells_carry_the_title_and_caption` (stand-in and real); tests/modules/imports/
  test_titles.py (every title field best first, XPTitle and XPSubject; a typed title stays after another import;
  grid cells carry title and caption; the search finds them); Vitest src/__tests__/titlesAndKeys.test.tsx and the
  updated grid, album, compare, import and large-view tests; desktop test/security.test.js (F12).
- Who is affected: filters (C8) PhotoSummary and search words, archive (C5) and merge (C4) title fields, every grid,
  the details panel, the photo menu, the keys, the album pickers, the desktop wrapper's development keys.
- Status: done (this commit).

### CC-072 · All file information: every field in a photo's file, read only
- Asked by: the operator through the orchestrator, 2026-12-19: "is there a way to see all the EXIF/IPTC data in a
  file (Ctrl I). Not just the dates but to inspect the entire data? We need to add this". Built by a builder acting
  for the architect.
- Change:
  - images, new and published: `get_file_info(photo_id) -> FileInfo` {photo_id, file_name, from_file, note,
    groups: [FileInfoGroup {heading, family, rows: [FileInfoRow {name, value}]}]}. The photo's or video's current
    file (archive copy, delete vault copy, or staging copy) read live with the bundled ExifTool (print conversion,
    -G0:1 -a -u), strictly read only. Groups by family under plain headings: Camera (EXIF), IPTC, XMP, GPS, Maker
    notes (<make>), Video (QuickTime), File, Composite (worked out by ExifTool), then any other family; then one
    group per sidecar as read at import ("Sidecar: IMG_1.xmp (as read at import)", from MetadataEvidence). Binary
    values are "(binary data, N bytes)", long values cut with their length; no path or folder of the file is
    returned (SourceFile and Directory are left out). When the disk is not connected (or the root has no location
    here, ExifTool is missing or the file cannot be read) from_file is false, the groups are what was read at
    import, and note says why in plain words. Errors: NOT_FOUND, INVALID_INPUT. No schema change.
  - Stand-in: made-up groups from the sample photo. types.ts regenerated.
- Screens: components/FileInfoWindow.tsx, a large window: the file name, ← → (and buttons) through the chosen
  photos, a box that finds rows by field or value, a heading per group with "Field — value" rows, the note when the
  disk is away, Copy all (plain text). Opened by Ctrl+I in the grids, the large view and the map's strip,
  right-click › All file information…, and the details panel's File and camera section.
- Tests: contract test `test_all_file_information_reads_every_field` (stand-in and real); tests/modules/images/
  test_file_info.py (headings and order, GPS apart from EXIF, binary words, the file unchanged byte for byte and its
  modified time, a sidecar by name only, a video's QuickTime fields, the disk away); Vitest titlesAndKeys.test.tsx
  (the window, its search, Copy all, stepping).
- Who is affected: images (C7), the photo menu, the details panel, the large view, the keys.
- Status: done (this commit).

### CC-073 · The final key map; Title stored three ways; the right panel in order; dragging photos; similar in words; Print
- Asked by: the operator through the orchestrator, 2026-12-19 (decisions on the keys: "Ctrl P for print yes. Title as
  the name in the app ..., Enter for Title. Ctrl H for Home (Photos)"; the right panel's order; dragging in Photos
  dragging the whole screen; "6 of 64" in Similar photos; a print feature). Built by a builder acting for the architect.
- Change (screens, the filewriter and the title reading order; no new service, no schema change):
  - Keys (help/keys.ts, the one list for Settings › Keys, the ? window and Help): Ctrl+I = Import (Ctrl+Shift+I no
    longer does anything in the page; the desktop's development Developer Tools stay on F12), Ctrl+H = Photos tab
    ("Home"), Ctrl+L = Albums, Ctrl+U = Utilities, Ctrl+P = Print…, Ctrl+A stays Select all. I = All file
    information (was Ctrl+I). Enter = Title: with photos chosen in a grid, Enter puts the cursor in the Title in the
    right panel (opening the panel if it was hidden; in the large view it opens its details; the map's strip, which
    has no panel, opens the Title and caption window); type, Enter keeps, Esc puts back. Enter on a focused button,
    link, menu item, tick box or tab keeps its own meaning (Enter was not used by the grids before). T = Tags (Tag…),
    X, D, C, A unchanged. Settings › Keys: title's standard key is Enter, file_info's I, import's Ctrl+I; new
    photos_tab, albums_tab, utilities_tab, print. The name everywhere is "Title" (right-click › Title…).
  - Title storage: XMP dc:title is the master; saving a title writes the same text to XMP-dc:Title, IPTC:ObjectName
    and, in JPEG/TIFF files, Windows' XPTitle (filewriter/_fields.py, through the existing pending-write path).
    Reading at import (archive/_records.py and merge/_fields.py): XMP Title, IPTC ObjectName, XPTitle, then Headline
    and XPSubject. A file is never rewritten only because these differ.
  - The right panel (components/DetailsPanel.tsx), one photo: the photo with the Red X on it, a marks bar right under
    it (stars, colours, Favourite, Red X; the Marks section is gone), Title and Caption, Date (open only while the
    date needs checking, else folded with the date and a tick in its heading), Issues (only with an open issue),
    Quick edits (where it was), then Location, Tags, Albums, Copies and Information (renamed from "File and camera"),
    each folded at first with a summary in its heading, and "All file information…" at the very bottom. Several
    photos: the same order, with marks for all, one Title ("3 of 10 already have a title"; a different title on some
    asks "Replace titles?": Cancel, Only the N without a title, Replace on all N), Date (One date for all N…) and
    Tags (+ Tag for all N).
  - Dragging photos: the whole grid area was draggable (FolderTree.photoDragProps put draggable on the container),
    so the browser dragged a picture of the whole screen. Now each photo cell is draggable (PhotoCell `draggable`,
    PhotoGrid `draggablePhotos`, in Photos and in an album), several chosen go together with an "N photos" badge,
    and the Photos sidebar's album and pinned-album lines take drops as well as a folder-tree album's folders, by
    CC-069's put-in rules (albums/putIn.ts findTarget + putInAlbum).
  - Similar in words (similar/words.ts): never "N of 64 differ". closenessWords: at most 4 differing = "Nearly
    identical", at most 10 = "Very alike", more = "Alike". The "How alike" setting (Settings › Import and Find
    similar photos) is a slider (similar/HowAlike.tsx) with four stops: Only near copies (4), Very alike (7), Alike
    (standard, 10), Loosely alike (14); a value saved before shows at its nearest stop.
  - Print (components/PrintWindow.tsx): right-click › Print… and Ctrl+P in every grid and the large view open a Print
    window: one photo on each page, filling it and turned to its shape (landscape/portrait named @page rules), a
    "Title under each photo" tick box (kept on this device), Cancel and Print…, which draws the full-size pages and
    calls window.print() (the computer's print window); a picture that cannot be read prints its large preview. No
    new window, permission or IPC in the desktop wrapper. Later choices (2/4/6 a page, contact sheet, captions,
    margins) are designed in Spec 7 › Print.
- Tests: tests/modules/filewriter/test_filewriter_files.py `test_a_title_goes_to_xmp_iptc_and_windows_alike`;
  tests/modules/imports/test_titles.py (XPTitle before Headline, IPTC before Windows); Vitest
  src/__tests__/titlesAndKeys.test.tsx (the key map, Enter → Title, "Replace titles?"), panelPrintSidecar.test.tsx
  (panel order and folds, Print, the large view's keys), albums/folderTree.test.tsx (a cell drags, not the grid; a
  sidebar album line takes drops), similar/similar.test.tsx (words, the slider), and the updated grid, album, dates,
  open-files, import and top-bar tests; desktop test/security.test.js (Ctrl+H/L/U/P are the page's).
- Who is affected: every grid, the details panel, the large view, the map's strip, the sidebar, Settings › Import and
  › Keys, Find similar photos, the filewriter (C14) and the title fields of archive (C5) and merge (C4).
- Status: done (this commit).

### CC-074 · The photo and its notes file disagree: what differs, and keep one side per detail (set_sidecar_choice)
- Asked by: the operator through the orchestrator, 2026-12-19: the sidecar issue's "Compare side by side" opened
  copies ("no longer in a group of copies") and never said what differed. Built by a builder acting for the architect.
- Change:
  - merge, new and published: `get_sidecar_conflict(photo_id) -> SidecarConflict` {photo_id, notes_file (the
    file's name only), fields: [SidecarField {field, label, photo_value, notes_value}]}, the details named by the
    photo's open sidecar_conflict issue that still differ, as read at import (nothing is read from disk). Errors:
    NOT_FOUND, CONFLICT (no open sidecar conflict).
  - merge, new and published: `set_sidecar_choice(photo_id, keep: {field: "photo" | "notes_file"}) ->
    SidecarSettled` {merge_id, settled, left}. One write: each "notes_file" choice is set through the merge writers
    (ChangeLog rows, so `undo_merge(merge_id)` takes it back) and queued for the file write job like any merge
    detail; "photo" keeps what is there. The issue's detail keeps the details still open; with none left the issue
    is resolved. `{}` is allowed only when nothing differs any more (it clears the issue). Nothing else is filled in
    from the notes file (approve_merge would also fill empty details, so it is not used). Errors: NOT_FOUND,
    CONFLICT, INVALID_INPUT (an unknown detail or value). No schema change.
  - Stand-in: the sample sidecar gains fields; types.ts regenerated.
- Screens: components/SidecarIssue.tsx in the Issues box: "A notes file is the small .xmp file beside the photo..."
  once; each detail with "The photo says ..." and "The notes file (name) says ..." (dates and stars in words), Keep
  the photo's / Keep the notes file's, and for all when several; a notice with Undo; "Clear this issue" when nothing
  differs any more. With several photos chosen, a sidecar-only selection no longer offers Compare side by side.
- Tests: contract test `test_sidecar_conflict_says_what_differs_and_settles_detail_by_detail` (stand-in and real);
  tests/modules/merge/test_merge_actions.py `test_sidecar_conflict_is_settled_detail_by_detail_and_fills_nothing_else`;
  Vitest panelPrintSidecar.test.tsx.
- Who is affected: merge (C4), the Issues box.
- Status: done (this commit).
### CC-079 · Check my library; Apply rotations under Advanced, with a warning; export upright; copies still recognised after Apply rotations; the straighten note
- Asked by: the operator through the orchestrator, 2026-12-19 (approved list: Check my library with five checks, Fix it, a
  disk that is not connected said plainly; Apply rotations in an Advanced group with a WARNING: label and a warning window;
  Export always upright; later copies still recognised; a note the first time someone straightens). Built by a builder
  acting for the architect.
- Change:
  - dates (C3): `start_check_archive(ctx, checks: list[LibraryCheck] | None = None)`; LibraryCheck "files" | "in_files" |
    "live_photos" | "complete" | "counts" (None: all). Same job type check_archive, now Check my library
    (core/dates/_library.py; Check the archive is its part "files"). Its result keeps changed 0, failed and the totals
    checked, missing, changed_files, unreachable, and adds `checks: list[LibraryCheckLine]` {check, name, outcome
    all_good|found|not_available, summary}, `findings: list[LibraryFinding]` {finding_id, check, kind, title, detail, count,
    photo_ids (at most 50,000), examples (up to 5), fix (button words or None), what_to_do (plain words or None)} and
    `all_good`. Behaviour change: a disk whose folder is not there ("isn't connected") or that this computer has no
    location for is one finding (disk_not_connected / disk_unknown); its files are counted unreachable and no longer
    listed one by one as PRECONDITION_FAILED failures. Errors: CONFLICT (one at a time), INVALID_INPUT (unknown part, none).
  - The parts: files (fingerprints, as CC-004 item 25); in_files: changes waiting (the file writer's summary), accepted
    dates never sent to the files (a date decision newer than the photo's last date write, with no date write waiting:
    before CC-068 an accepted suggestion that did not change the date queued no write), titles never sent, and, where the
    disk is connected and ExifTool is there, each file's date (settled photos only), tags (those marked written) and title
    against the library; live_photos: a module that pairs Live Photos plugs in by adding
    `run_check_live_photo_pairs(ctx) -> list[LibraryFinding]` to its service (found by name; engine-only, never published);
    until one does, "Not available yet"; complete: every current photo's file is there, and no file in an archive or video
    vault folder (outside _Work and _Import; hidden files, Thumbs.db, desktop.ini and the .xmp beside a read-only video
    left out) is unknown; counts: every library and Needs review line against what opening it shows, review's counts
    against the sidebar's Level lines, every album (photo_count_with_sub_albums) and every folder of a folder-tree album
    (total_count) against the same filters the screens open them with (CC-068, CC-069).
  - dates, new and published: `start_library_fix(ctx, job_id, finding_id) -> LibraryFix` {finding_id, done, job_id,
    message}: changes waiting, dates and titles never sent, and files not holding the library's date, tags or title are
    queued (filewriter.run_queue_writes) and written (start_write_to_files, pending); counts_disagree on albums starts
    Refresh filter albums. Errors: NOT_FOUND (job, finding), INVALID_INPUT (not a check run), PRECONDITION_FAILED (the
    app cannot fix it: the message says what to do), NOT_AVAILABLE (write_into_files off). Read only otherwise.
  - filewriter (C6) run_queue_writes takes the field `tags_again`: every current tag of the photos is marked unwritten,
    so the write job writes them again (a file found without its tags). Engine-only; no schema change.
  - utilities (L2): UtilityGroup gains "Advanced" (last). check_archive is named "Check my library" and takes the option
    `checks`; apply_rotations moves to Advanced with the description "WARNING: Makes a new copy of each photo with the
    turn drawn in. Most people never need this." Stand-ins of dates and utilities follow. types.ts regenerated.
  - copies (C2) similar shots at import compare an archived photo by every revision's perceptual hash, a photo counted
    once in a group: after Apply rotations the new file's pixels are turned, while a copy arriving later is usually the
    photo as it was (its hash stays on the prior revision). Exact copies of the old file were already recognised: the
    prior revision keeps its file hash and content hash, which the import matches.
  - Export (verified, unchanged): picture "edited" (the default) draws turns, straightening and every other edit into
    the copy, upright with orientation flag 1; the archive file is only read. A photo with no edit and no turn of its
    own is copied byte for byte, so a camera's own turn stays its orientation flag (CC-029, unchanged).
- Screens: utilities/CheckLibrary.tsx (the Report pane: big tick boxes, Check all, Check, the report with All good, the
  part lines, findings with Fix it / What to do / Show the first photo); utilities/RotationWarning.tsx (Continue / Cancel
  before Run now and Schedule…, with the straightened words when straightened photos are included); UtilitiesWindow
  shows the Advanced group and a WARNING: label; edit/StraightenNote.tsx (first straighten, Got it, the ? beside
  Straighten). Help: utilities.md, editing.md; Spec 7 Utilities window and Edit.
- Tests: tests/modules/dates/test_check_my_library.py (all good; a date accepted without a write found and fixed; a file
  that lost its tags found and written again; missing and unknown files; a disk not connected said once; read only;
  bad choices), tests/modules/dates/test_check_archive.py (updated), contract test
  `test_check_my_library_reports_in_parts_and_fixes_what_it_can` (stand-in and real), tests/contracts/test_utilities.py
  (five groups, Advanced, the WARNING: words), tests/modules/edits/test_copies_after_apply.py (exact copy after Apply
  rotations takes the photo's ID; a similar copy still groups through the prior revision's hash, and fails without the
  change), tests/modules/checkout/test_edited_export.py (a turn alone and a straighten alone exported upright); Vitest
  src/utilities/checkLibrary.test.tsx, src/edit/edit.test.tsx (the straighten note).
- On a scratch copy of the operator's library (photo disk not attached): Files are safe and Nothing missing say the
  PhotoVault and VideoVault disks are not connected (3,321 and 171 photos), nothing reported missing; 3,435 photos have
  changes waiting (album tags for every photo; also 289 dates, 258 original folders and photo numbers, 9 turns and
  edits); 61 accepted dates were never written (15 approved in review with no date write ever, 46 operator dates decided
  after their last date write); Live Photos not available yet; 168 counts compared, all agree.
- Who is affected: dates (C3), filewriter (C6), copies (C2), utilities (L2), the Utilities window, the edit view.
- Status: done (this commit).
- Note (CC-094): "Live Photos not available yet" above was true on that day; the Live Photo check in Check my
  library was built since (CC-084).

### CC-080 · An exported copy's birth certificate, recognised on import; Turn photos upright for old photo frames

- Asked by: the operator through the orchestrator, 2026-12-19 (two approved additions to CC-079). Built by a builder
  acting for the architect. No schema change: ExportLog.pixel_hash (written NULL until now,
  read by nothing) now holds the copy's import content hash; everything else is worked out again from MetadataEvidence,
  ExportLog and UniquePhotos.
- The birth certificate. Every copy export writes carries the private XMP-pyphoto `PhotoID`, `LibraryID` (the library
  ID of D-45) and `Exported` (the export time, the same text as its ExportLog row); core/shared/exiftool.config defines
  the two new tags. Where: in the image when the image is written (an edited copy, drawn upright; or Enriched into a
  JPEG, HEIC, TIFF, PNG or WebP), else in the .xmp that carries the knowledge (RAW files, videos and other kinds:
  the stored XMP sidecar updated, or the companion .xmp). A copy written byte for byte with nothing beside it (Original,
  no edits) carries none: its exact fingerprint already names its photo. Without ExifTool no certificate is written.
  - backup, new, engine-only: `run_get_library_id(ctx) -> str` (given now if the library has none yet).
  - checkout (L5) records an `export_drawn` audit entry {export_id, edits_drawn, orientation_drawn} for each drawn copy.
  - core/shared/image_hash gains `upright_rgb` and `content_hash`, the import's content hash, now used by both the
    import (copies/_hashing, unchanged in result) and export.
- On import (copies C2, group step; core/copies/_exported.py). A file that is not the same file or the same pixels as an
  archived revision (those are exact copies, as before: an exported original is skipped there), whose certificate (its
  own tags first, else its sidecar's) names THIS library and an archived photo N, takes photo N's ID and its current
  file hash as group key (NotKept: never a new photo, never a duplicate to settle; a FileProcessingLog row "exported
  copy" or "exported copy edited elsewhere"; no DuplicateMapping). How it stands: `exported_copy` (its bytes or pixels
  match an ExportLog row of N), `edited_elsewhere` (its pixels changed since), `new_version` (kept as N's check_in
  revision). A certificate from another library, naming no archived photo, or removed: ignored, matched as any file.
  - imports.service: `ExportedKind = Literal["exported_copy", "edited_elsewhere", "new_version"]`; ImportFile gains
    `exported: ExportedKind | None`. copies.service: CopyMember gains `exported`; `ExportedCopy` {file_id, photo_id,
    kind, exported}; new engine-only `run_find_exported_copies(ctx, file_ids) -> list[ExportedCopy]`.
  - checkout, new and published: `approve_new_version(ctx, file_ids: list[FileId]) -> BatchResult` ("Keep as a new
    version of this photo"): the check-in path: archive.run_add_revision(reason check_in), then the edits drawn into
    the copy at export come off the photo and its turn is left as it was shown (the export_drawn entry). Per file
    NOT_FOUND, CONFLICT (not an exported copy edited elsewhere, or already the photo's file), EXTERNAL_FAILED.
- Turn photos upright for old photo frames. checkout `preview_export` and `start_export` take `upright: bool = False`
  (INVALID_INPUT unless true or false). On: a photo with no edits and no turn of its own whose file has a camera
  orientation flag other than 1 is drawn upright with flag 1 (counted as copy_edited), with either picture choice; a
  photo with edits under picture "original" still goes out as its file. Off: as before. images
  `run_get_edit_state(ctx, photo_id, upright=False)` gives "upright:<flag>" for such a photo, and
  `run_write_edited_copy(ctx, photo_id, destination, upright=False)` draws it (engine-only). Stand-ins follow.
  checkout start_export now takes `motion` (CC-075) and `upright` in that order (merged with integration-r3).
- Album and photo-frame exports (albumexport, L1; asked by the orchestrator: the main photo-frame case): AlbumExport
  gains `upright: bool` and AlbumExportChange `upright` (INVALID_INPUT unless true or false). No column holds it: the
  setting is the album's newest audit entry `export_upright` (as copies' edit states already are). On, a member with
  no edits whose file has a camera flag other than 1 gets edit state "upright:<flag>": its copy is drawn upright with
  flag 1, and changing the setting counts those copies as changed, replaced at the next Refresh. Screens: the tick box
  in Export to a photo frame and the album editor's export section; Help albums.md; Spec 7 Export to a photo frame.
  Test: tests/modules/albumexport/test_edited_copies.py (off: bytes; on: drawn upright after Refresh; off again:
  bytes), Vitest ExportWindow.test.tsx.
- Screens: Export dialog tick box "Turn photos upright for old photo frames" (off, remembered in this browser like the
  picture choice); Import history reads "Your exported copy", "Edited elsewhere" (with **Keep as a new version of this
  photo**) and "Kept as a new version"; Waiting for approval › Copies › Already in the archive shows the same with the
  button. types.ts regenerated. Help: export.md, copies.md, import-waiting.md; Spec 7 Waiting for approval, Import
  history, Export.
- Tests: tests/modules/checkout/test_birth_certificate.py (real imports: exported edited copy carries the certificate
  and comes back linked, no new photo; exported original skipped; edited elsewhere offered and kept as a new version by
  the check-in path, its drawn turn taken off; certificate removed or from another library: a new photo),
  tests/modules/checkout/test_edited_export.py (upright draws the camera's flag with either picture; an upright file
  and upright off are copied byte for byte; a bad value refused); Vitest export.test.tsx (the tick box, sent and
  remembered), ImportWindow.test.tsx (Import history words and Keep as a new version).
- Who is affected: checkout (L5), copies (C2), imports (C1 shapes), images (C7), backup (D-45), the Export dialog,
  Import history, Waiting for approval.
- Status: done (a169f05, 2026-12-19; merged to version-2). Status line added by CC-094.


### CC-083 · A renamed base folder found from one folder; folder-tree albums' wording and gaps; names compared without case in every language
- Asked by: the operator through the orchestrator, 2026-12-19 (approved small items). Built by a builder acting for
  the architect.
- Change:
  - storage, new and published: `list_missing_folders() -> list[MissingFolder]` {root_id, kind, name, last_path}: the
    photo archive, videos, prior revisions and delete vault roots (not retired) this computer cannot find now (no
    place here, or the place is not there); `preview_find_folders(folder) -> FolderSearch` and
    `set_found_folders(folder) -> FolderSearch` {folder, folders: [FolderFound {root_id, kind, name, last_path,
    found_path, found_by: FoundBy, problem}], found, still_missing}; FoundBy "marker" | "files" | "name". The search
    looks at the chosen folder and three levels below it (hidden folders and links left out, at most 20,000
    folders). Each missing root is recognised by the library's mark in a folder (`.pyphotoorganizer-folder.json`:
    app, kind, root_id, the root's created time), else by its recorded files (a spread sample of up to 24 of its
    UniquePhotos or DeletedFiles paths, each there with its recorded size; at least half), else, a root with no
    recorded file, by its name (the folder name it had, or the root's name) on the same disk. A mark of another
    root or another library rules a folder out; two equal candidates, or one folder for two roots, are not chosen
    (problem in plain words). set_found_folders stores RootLocations for this machine through the audit route (one
    transaction; new_value carries found_by); a root recognised by mark or files on another disk takes that disk's
    label and serial. Nothing is made, moved or written on disk. Places are shown, as Setup shows them (the CC-059
    exception to D-30). Errors: INVALID_INPUT (not a full path), EXTERNAL_FAILED (not there).
  - storage.set_up_folders writes the mark into each of the four folders it makes (best effort). Folders set up
    before this have no mark: they are recognised by their files or, while empty, their name.
  - albums: deleting an album keeps its AlbumFolderPlaces and AlbumFolders rows in the whole-album record (snapshot
    keys folder_places, album_folders), and undo_album_change puts them back (photos still known only).
  - merge: approving or settling a merge gives the kept photo the AlbumFolderPlaces of the photos merged into it
    for folder-tree albums it is not in yet (by its own place or its original folder), the lowest photo ID first;
    one ChangeLog detail `album_places` ({album_id: folder}, old and new), so undo_merge takes it back.
  - Every database connection (core/db/connection._configure) has the SQL function `casefold(x)` (Python
    str.casefold) and the collation CASEFOLD. SQLite's lower() and NOCASE fold A to Z only, so "Åre" and "åre"
    were two album names. Now casefold is used for: album names (D-23: albums check_name, the tree maker, the
    Import window's name clash), saved filter and people names, original folders (folder-tree album lookup,
    album_folder rule, folder words, the album's folder places), tag words (text rule on title, caption and tag
    paths; status keywords in filters and review), import search (path, evidence) and the paging order of saved
    filters, import sources and the tag tree. The schema is unchanged (the Albums UNIQUE NOCASE stays as it is;
    the app's own check is the one that counts).
- Screens: setup/FindFolders.tsx "We can't find your folders", shown by SetupGate at start (after get_setup, when
  set up) while list_missing_folders is not empty: each folder with what it holds and where it was; Find it… (one
  folder picker; a typed path without the desktop app), the folders found with how they were recognised, Use these
  folders; a folder still missing gets its own Find it…; Try again; Not now. Album settings: a folder-tree album
  shows "Shown as its folders" (opens as the folders it came from on the drive; Folders or List at the top) in
  place of "Group into sub-albums", whose levels it no longer offers (removing Folder would have turned the tree
  off), and "Write its folder names into the photo files". Help: getting-started.md, albums.md.
- Tests: contract test `test_missing_folders_are_found_again_below_one_folder` (stand-in and real);
  tests/modules/storage/test_find_folders.py (renamed base found whole by marks, from the folder above too, nothing
  written; marks gone: found by files, look-alikes with another library's mark or the same name never taken; a
  folder set elsewhere asked for by itself; refusals); tests/modules/storage/test_setup.py (the mark);
  tests/modules/albums/test_folder_undo_delete.py; tests/modules/merge/test_album_places.py; tests/db/
  test_casefold.py (Swedish and French names: album names, tag and folder searches); Vitest
  setup/findFolders.test.tsx, albums/folderTree.test.tsx.
- Who is affected: storage (L7), albums (C9), merge (C4), every module's SQL through the connection, the start of
  the app, the album settings panel. A folder scan that lists the four folders' files (Check my library, backup)
  should leave `.pyphotoorganizer-folder.json` out, as it leaves out .DS_Store and the like.
- Status: done (0599356, 2026-12-19; merged to version-2). Status line added by CC-094.
### CC-081 · Doubts lower a date's score; "Date/time never set"; a date a person set survives a new import; the tool bar
- Asked by: the operator through the orchestrator, 2026-12-19: a 2006 scan date beside 1973 typed fields sat in Quick
  review; a notes file with another date was never doubted; "Clock never set" was unclear; dates set by hand came back
  as 1 January stand-ins after a new import; Quick edits took room in the right panel. Built by a builder acting for
  the architect.
- Change (dates, C3; RULES_VERSION 2 → 3, so every Pending photo is scored again at the next engine start):
  - Rule 7, doubts: a notes file (.xmp sidecar) whose date differs from the photo's own dates never leaves the photo
    at Level 2 (Quick review); a year or more apart is a conflict (Problems). Dates inside the file that disagree
    lower the score in proportion to how many disagree and how strong they are; ten years or more apart is a
    conflict. When an older typed date is in the file, every modern date in the file (scanner, program) is a limit
    — the copy date — and never the taken date. Dates are compared as written, before rule 6 widens them. Title,
    caption and tag differences never touch the date (they stay in the CC-074 notes-file issue). A file system date
    later than the others is never a disagreement (it stays a limit). A waiting photo is never placed at Level 1.
  - File-name dates (YYYY-MM-DD-HHMMSS, YYYYMMDDHHMMSS and the older forms) are read as local time.
  - 1 January 1900, between midnight and 1 a.m., is a stand-in (unset_clock) from any source, unless a person set
    it in this app (CC-082).
  - Rule 8, a person's date: a date a person gives, corrects or accepts is written with a private marker
    (XMP-pyphoto:DateDecided, DateDecidedPrecision, DateDecidedAt; exiftool.config). At a new import, a marker
    that matches the file's date fields makes the photo settled (Level 1, family operator), never a stand-in,
    with year-only and month-only dates kept at their precision. A marker that no longer matches is ignored, with
    the note "decided by a person in this app, but the file's dates were changed since: not used".
  - Words: the issue unset_clock is called "Date/time never set" everywhere, with one line under it in the Issues
    box ("The camera wrote 1 January 2005, 00:01 — a stand-in, not the real date."). No contract shape changes.
  - Photos already at Level 1 are not scored again; a notes-file date that differs on one of them stays listed in
    its notes-file issue (CC-074).
- Screens: DetailsPanel loses Quick edits. New components/ToolBar.tsx under the Photos grid and an album's photos:
  Quick Fix, Red-eye, Straighten, Rotate, Edit, Underwater fix, Title, Tags, Dates, Add to album, Delete mark, using
  the right-click menu's handlers. On by default (localStorage pyphoto.toolBar); its × hides it with the notice
  "Tool bar hidden…" and Undo; View › Tool bar "Show tools"; Ctrl+E (help/keys.ts tool_bar) shows and hides it.
  No new IPC in the desktop wrapper.
- Tests: tests/modules/dates/test_doubts.py; tests/modules/review/test_date_decided.py (a person's 1990-01-01,
  2005-01-01, 1957 and 1957-07 come back settled after a new import; a marker the file no longer matches is
  ignored); Vitest __tests__/dateNeverSet.test.tsx, __tests__/toolBar.test.tsx and the updated parity, edit and
  album tests.
- Who is affected: dates (C3), review (C8), filewriter (C14), the Issues box, the details panel, Photo Review and
  the album view. Spec 3's date rules (docx) still say rules 1–6; this entry and Spec 7 carry rules 7 and 8 until
  the architect folds them in.
- Status: done (this commit).

### CC-082 · Date unknown, decided: Before 1900, Old photo (before 1950), No idea at all
- Asked by: the operator through the orchestrator, 2026-12-19: old photos were dated 1900 by hand so they sit
  together; that should be said on purpose, not look like a stand-in. Built by a builder acting for the architect.
- Change:
  - review, new and published: `set_date_unknown(photo_ids, about: DateUnknown) -> BatchResult`, DateUnknown =
    "before_1900" | "before_1950" | "no_idea". One logged decision (DecisionInfo kind "date_unknown"; Undo works).
    The eras keep the year 1900 (an existing 1900 date is kept as it is); No idea at all has no taken date. The
    photo is settled (score 100, Level 1, date_source unknown_before_1900 / unknown_before_1950 / unknown) and is
    never counted as a date to check (date_queue). Errors as set_taken_date.
  - filters: PhotoSummary gains `date_unknown: DateUnknown | None`. Year, month and day groups use the keys
    "!before_1900" ("Before 1900 · date unknown"), "!before_1950" ("Old photos · date unknown (before 1950)") and
    "~unknown" ("Date unknown"): oldest first they come first, second and last; newest first reverses it. Sort by
    date puts the eras among photos dated 1900 (Before 1900 first, then Old photo, then a real 1900), after any
    real date before 1900; No idea at all sorts with the undated photos, last. The system filter "Before 1900"
    also takes Before 1900 · date unknown.
  - filewriter: the eras write the year 1900 and XMP-pyphoto:DateUnknown; No idea at all leaves the date fields
    alone and writes DateUnknown with DateDecidedFields (the date fields as read at import), so a later change by
    another program is seen. At a new import the marker brings the decision back when the date fields still match.
  - At engine start, a 1900 date a person gave (1900, 1900-01 or 1900-01-01) becomes Old photo (before 1950), once,
    as a logged decision. It queues no file write by itself: the marker goes into the file the next time that
    file is written for any reason (filewriter build adds it whenever the photo has a person's date decision).
  - No schema change: the sources are values of UniquePhotos.date_source. Stand-in: set_date_unknown.
- Screens: DatePicker gains **Date unknown** with "About when?" (three answers); the Issues box, Correct date and
  the details panel use it; the Date section says "Date unknown — old photo (before 1950), decided" and "You said so
  on purpose: it is never asked about again".
- Tests: tests/modules/review/test_date_decided.py (settled, grouped and sorted, round trip through a new import,
  Undo, the 1900 change that queues no write and rides along with the next write); Vitest
  __tests__/dateUnknown.test.tsx (the fourth choice, About when?, the words).
- Who is affected: review (C8), filters, dates (C3), filewriter (C14), the date choice everywhere.
- Status: done (9f9ddb2, 2026-12-19; merged to version-2). The 1 January 1900 stand-in not set by a person is
  settled as "No idea at all" since CC-094 (the decision of 2026-12-19). Status line added by CC-094.
### CC-075 · Live Photos are one item; every video plays (converted on play); a video's length; schema 9
- Asked by: the operator through the orchestrator, 2026-12-19 ("Live Photos and all moving pictures"). Built by a
  builder acting for the architect.
- Why: a Live Photo is two files (Apple's still and a short .MOV sharing a content identifier); the library showed
  the clip as a video of its own, in counts, Duplicates and Needs a date. The app's Chromium cannot play HEVC
  (newer iPhones), AVI or WMV, so those videos only offered "Open in my video player".
- Change:
  - Schema 9 (`core/db/upgrade_v9.py`, one transaction, behind the checked safety copy): new table `LivePhotos`
    (motion_id PK = the clip, photo_id = the still or NULL when not found, content_identifier, how
    'identifier' | 'name_and_time', paired_timestamp); a still has at most one clip (partial unique index).
  - Pairing (`core/images/_live.py`): by Apple's ContentIdentifier read at import (MetadataEvidence, the still's
    maker notes and the clip's QuickTime keys); several stills or clips under one identifier are narrowed by the
    same name and folder, else left alone (ambiguous). Without an identifier, only a clip of at most 4 s with the
    same original folder and name as exactly one still taken within 2 s of it (neither carrying a different
    identifier). A clip with an identifier and no still is kept as "Live Photo motion, photo not found" until the
    still arrives. Run by the import's new last stage "live" ("Pairing Live Photos") through the new engine-only
    `images.run_pair_live_photos(ctx) -> LivePairing{identifier, name_and_time, not_found, ambiguous}`, and once
    at engine start (images/jobs.py) for libraries imported before. Rows are only added; safe to run again.
  - `core/shared/live.py` (new shared part): PAIRED_CLIPS / not_paired_clip (what every list leaves out),
    motion_of, with_motion, only_stills, follow, decorate.
  - Left out (the still stands for both): filters' base (every grid, count, tree, Needs a date), albums' lists and
    counts, the map and places, tag counts, Similar photos, Duplicates (groups holding a clip), the review queue,
    Waiting for approval and its counts, the delete vault list.
  - The clip follows its still in the same call (one Undo): ratings' apply (stars, colours, flags, tags, title and
    caption), archive.set_photo_owner, approve/reject_waiting_photos, vault.run_send_to_vault,
    restore_deleted_photos, start_purge_deleted_photos, start_forget_deleted_photos (forgetting clears the row),
    albums.add_to_album, remove_from_album, set_album_folder. Results count the photos chosen (clips' failures
    are left out; counts are capped at the number chosen).
  - PhotoSummary gains `live_motion_id: NotRequired[PhotoId | None]` (the LIVE badge), `duration_seconds:
    NotRequired[float | None]` (videos), `motion_without_photo: NotRequired[bool]`; given by filters', albums',
    places' and Waiting for approval's cells.
  - checkout.start_export gains `motion: bool = False` ("Photo and motion": the clip right after its still,
    under the still's name; changed counts the Live Photo once). Stand-in takes it.
  - images, new and published: `get_video_playback(photo_id) -> VideoPlayback` {photo_id, media_type with codecs
    (for canPlayType / MediaCapabilities), video_codec, audio_codec, width, height, duration_seconds,
    plays_in_app, can_convert, converted_media_type}, read by ffmpeg (`ffmpeg -i`, read only); and
    `get_converted_video(photo_id, size: VideoSize = "small") -> ConvertedVideo` {media_type, whole, chunks},
    served only at GET/HEAD `/video/<photo_id>/play/<size>` (`api.routes.CONVERTED_VIDEO_FUNCTIONS`,
    `videoPlayPath` in types.ts): H.264/AAC fragmented MP4 streamed while ffmpeg converts (small: at most 720 px
    on the shorter side, full: its own size), kept IN MEMORY ONLY (LRU, about 300 MB; videos over 180 s stream
    without being kept); once whole, served from memory with range requests. Nothing is written to disk; the
    original is never changed. Errors as get_video, plus NOT_AVAILABLE (the computer's ffmpeg is missing
    or cannot convert) and EXTERNAL_FAILED (ffmpeg could not read it).
  - images, new and published: `get_video_converter() -> VideoConverter` {state: "ready" | "not_found" |
    "no_hevc" | "no_h264" | "no_aac", platform: "linux" | "windows" | "mac" | "other"}. ffmpeg is the
    computer's own, never bundled: on the PATH (or PYPHOTO_FFMPEG). Judged at engine start (in the background)
    and when first needed by what it lists, not its version: an HEVC decoder (`-decoders`), an H.264 encoder
    (`-encoders`: libx264 ultrafast, else libopenh264, else a hardware one that encodes a test frame:
    videotoolbox, mf, nvenc, qsv, amf) and AAC. Kept per program file and its time; a missing ffmpeg is looked
    for again on every call, so one installed while the app runs is used without a restart. Stand-in:
    not_found.
  - Packaging: nothing of ffmpeg is bundled (so no ffmpeg licence duties for this project); the .deb
    recommends the ffmpeg package. The packaged smoke test checks no conversion is left running and can play
    the converted copy (PYPHOTO_SMOKE_PLAY_CONVERTED=1) when the computer has ffmpeg.
- Screens: components/livePhoto.tsx: LIVE badge, "▶ 0:42", press and hold (0.3 s) plays the motion in place
  (720p), Space held on a Live Photo plays it (a quick Space still opens the large view), the large view's LIVE
  button (full size); VideoPlayer chooses the original or the converted copy (engine's answer, canPlayType and
  MediaCapabilities in a browser) and tries the converted copy when the original fails before saying it cannot
  play, then offers Open in my video player and "Play it inside the app" (what ffmpeg is, how to get it on
  Linux, Windows or Mac, Check again); Settings › General: Videos, "Video converter: found / not found"; Export asks Photo only / Photo and motion; "Live Photo motion, photo not found" on a lone clip. Help
  (Photo Review, Large view, Export, the keys list) and Spec 7 updated.
- Tests: tests/modules/images/test_live_photos.py (real engine, made-up files: pairing by name and time and by
  identifier, ambiguity, orphans, the grid, the follow rules with one Undo, export with and without motion,
  originals unchanged, HEVC converted in memory with nothing on disk, the LRU, no ffmpeg); tests/db/test_schema.py
  (8 to 9); tests/api/test_api.py (the converted video's address, streaming, ranges, key); Vitest
  src/components/livePhoto.test.tsx (also the converter help and Check again, Settings).
- Who is affected: images (C7), filters (C8/C9), albums, places, ratings, similar, merge, review, archive, vault,
  checkout, imports (one stage), the web layer, the desktop wrapper and packaging, every grid, the large view,
  the video player, Export.
- Status: done (ffc9990, 2026-12-19; merged to version-2). Status line added by CC-094.
### CC-077 · Import is one-time; watched folders are chosen one by one with their own settings (schema 10); "Where should your backup go?" instead of a missing-folder error
- Asked by: the operator through the orchestrator, 2026-12-19 ("Import… one time"; "in the Utility watched folder and
  define part at top"; "it must also follow the wait for Approval"; backup never an error for a folder not chosen
  yet). Built by the watched-folders and backup-place builder, acting for the architect.
- Change:
  - Schema 10 (follows schema 9, owned by another builder): new table `WatchedFolders` (root_id unique → its import
    source; album_mode none | album | folder_tree; album_id; originals copy | move; review_first; run_when
    schedule | manual; enabled; added/last_run timestamps; last_run_words). `core/db/upgrade_v10.py`, one
    transaction after the checked safety copy, adds the table only: every source imported before stays an Import
    source and is NOT watched. `connection._UPGRADES[9]` is the step; until schema 9's step is merged,
    `_UPGRADES[8]` is a bridge to 10 (used only when no 8 → 9 step is registered; it does nothing once it is).
  - imports: `start_watched_folders(ctx, scheduled=False)` no longer picks every enabled source: it looks only at
    watched folders that are on (scheduled: those with run_when schedule; the utilities scheduler passes
    scheduled=True), one session each with that folder's album, Copy or Move, owner and review choice. A folder
    that cannot be reached, waits for approval while Waiting for approval is off (NOT_AVAILABLE, never sent
    straight in) or has an album name clash is skipped and listed in failed. The result gains `words`, one plain
    line per folder ("12 new photos from 'Xmas/2026' added to Old Bower Pictures › Xmas › 2026.", "… are waiting for
    approval (Waiting for approval); once approved they go to …", "Nothing new in 'X'."), also kept as the
    folder's last_run_words. New: `list_watched_folders`, `add_watched_folder(folder, changes=None)` (an existing
    Import source is reused), `update_watched_folder(watch_id, changes)`, `remove_watched_folder(watch_id)` (the
    source and its history stay); shapes `WatchedFolder`, `WatchedFolderChanges`, `WatchedFolders`, Literals
    `WatchedAlbumMode`, `WatchedWhen`. Each change goes through the audit route (fields watched_<column>).
    folder_tree is CC-064's ticked make_album (one album, new subfolders become its folders with path tags; a
    clash is CONFLICT with details album_id/name when set; album_id names the clash album to add to). album:
    the session's photos (waiting ones too) go into the picked album through albums.add_to_album. Move is the
    import's Move: deleted only after read-back verify and after the whole run; photos waiting for approval
    keep their originals in the folder.
  - backup: `get_backup_suggestion` (BackupPlace: a PyPhotoOrganizer-Backup folder at the top of the connected disk
    with the most room that the library is not on), `check_backup_place(location)` (BackupPlaceCheck: same_disk,
    warning, problem), `set_backup_place(location, same_disk_ok=False)` (changed by CC-078; makes the folder, PRECONDITION_FAILED
    needs confirm_same_disk on the library's own disk, then as set_backup_folder; starts nothing),
    `set_backup_later`. BackupStatus gains `folder_asked`; `remind` is also true with no folder once asked
    (Later). The watcher's first backup waits until something is archived and no import is running.
  - Words: every "no backup folder" message says "Choose where your backup goes under Settings › Backup"
    (core.shared.backup, core.backup, audit's export, which now also writes to the backup folder of Settings ›
    Backup, in "PyPhotoOrganizer Audit exports", when no backup disk is located here).
  - Screens: Utilities › Watched folders (src/utilities/WatchedFolders.tsx, a full pane: the folders and Add at the
    top, Run now and the last run below); "Where should your backup go?" (src/settings/BackupWhere.tsx) opened by
    Utilities' Back up the database, Settings › Backup's Back up now and the reminder, as Setup's last step (with
    Later), and once at start for a library without a backup folder.
- Tests: tests/db/test_schema.py (8 or 9 → 10 keeps every source unwatched; the step is one transaction),
  tests/modules/imports/test_watched_folders.py (every module real: a folder dropped into a watched folder-tree
  folder waits for approval, then joins Old Bower Pictures › Xmas › 2026 with path tags once approved; Move
  deletes verified originals; a picked album and owner; scheduled vs manual, paused, unreachable and Import
  sources not looked at; waiting never skipped when Waiting for approval is off; a tree name clash),
  tests/modules/imports/test_owners_and_watched.py, tests/contracts/test_imports.py, tests/modules/backup/
  test_place.py, tests/contracts/test_backup.py, tests/modules/audit/test_audit.py; Vitest
  utilities/watchedFolders.test.tsx, setup/setup.test.tsx, settings/backup.test.tsx. A scratch copy of the real
  library upgraded 8 → 10 with its two sources unwatched.
- Who is affected: imports (C1), utilities (L2, the scheduler's hand-over), backup, audit (export place), the
  Utilities window, Setup, Settings › Backup, the main window's reminder. Help: utilities.md, importing.md,
  where-kept.md; Spec 7.
- Status: done (this commit).

### CC-078 · One folder chooser; the folder chosen is the place (never two levels); system and hidden folders refused
- Asked by: the operator through the orchestrator, 2026-12-19, after the same mistake three times (Setup's
  PhotoVault; a backup chosen at the top of a Windows disk written into "$Windows.~WS/PyPhotoOrganizer Backup";
  a name typed on top of a picked folder making a second level). Built by the watched-folders and backup-place
  builder, acting for the architect.
- Cause: the Linux (GTK) folder picker returns the highlighted subfolder instead of the folder the operator is
  in; set_backup_folder always made its own "PyPhotoOrganizer Backup" inside the folder chosen; the final path
  was never shown before it was used.
- Change:
  - core/shared/places.py: system_folder_reason(path) (a part starting with "$" or ".", System Volume
    Information; Windows, Program Files…, ProgramData, Recovery at the top of a disk; /, /usr, /etc, /proc,
    /sys, /boot, /var…, exactly /home, /media, /mnt, /run) and is_whole_disk(path) (a mount point, a drive's
    top, the home folder). Refused, INVALID_INPUT or the check's problem, in: backup (set_backup_folder,
    check/set_backup_place), storage (preview_setup/set_up_folders, preview_database_place/move,
    set_root_location), imports (add_import_source, add_watched_folder), albumexport (folder), checkout
    (export destination).
  - backup: the folder chosen IS the backup folder: BACKUP.json goes straight into it (_layout.backup_folder);
    "<chosen>/PyPhotoOrganizer Backup" is never made again, and a backup already there in that old layout is
    still found and used (restore, restore_without_the_app.py, root_of all read both). set_backup_folder
    refuses a whole disk. check_backup_place(location) gains backup_here and whole_disk (folder is then
    <disk>/PyPhotoOrganizer-Backup); set_backup_place(location, same_disk_ok=False, make_folder=False) makes a
    folder only for a whole disk with make_folder (exactly one), or the one typed folder whose parent is there.
    get_backup_suggestion gains name and disk.
  - Screens: src/components/FolderChooser.tsx is the only code that reaches the desktop picker (an
    architecture test fails otherwise); every choice shows "Is this the right folder?" with the exact full path
    in large text and Yes, use this folder / Up one level / Choose again / Cancel; nothing is made or saved
    before Yes; system and hidden folders are refused there too (folderRules.ts, the engine's rule); a whole
    disk offers one button, "Make the folder PyPhotoOrganizer-Backup here". The 11 places moved onto it:
    Setup (base, each folder, database), Your folders (database), Settings › Archive and disks, the place
    chooser, Settings › Backup (now set_backup_place, the folder in large text), Restore, Import (two),
    Watched folders, album export (two), Export.
  - Desktop: main.js pickFolder unchanged (it passes defaultPath); the GTK portal was not used: the
    confirmation makes the result right whatever the picker hands back.
- Tests: tests/shared/test_places.py; tests/modules/test_system_folders.py (setup, database place, root
  location, import source, watched folder, album export, checkout export, backup: refused, nothing made);
  tests/modules/backup/test_place.py (BACKUP.json straight in the folder, no second level anywhere; a whole
  disk gets exactly one folder, only with make_folder; a typed folder one level only; the old layout kept);
  the backup suites now use the one-level layout; Vitest components/folderChooser.test.tsx (the architecture
  rule; a GTK-style picker returning "$Windows.~WS"; Up one level; Choose again; a whole disk; nothing before
  Yes) and the confirm step in setup, backup, settings, import, outcome and watched-folder tests.
- Who is affected: backup, storage, imports, albumexport, checkout; every screen that chooses a folder.
  Help: utilities.md, where-kept.md; Spec 7.
- Status: done (this commit).

### CC-084 · What a tester found in a real import: tags from files, the next write run, Live Photos in Check my library, undated scans, Date unknown in every review list, an Original export known again
- Asked by: the operator's test round through the orchestrator, 2026-12-19. Built by a builder acting for the
  architect. No schema change. No spec rule changed: each item makes the code do what Spec 3 says.
- Tags, stars, labels and favourites at import (merge, C4). Spec 3 stores them "with origin imported"; a new photo got
  none (only an archived photo that met another copy did). The merge step (core/merge/_imported.py) now gives the
  photo its settled tags, stars, colour label (Red, Yellow, Green, Blue, Purple; other programs' own label words are
  not a colour) and favourite at once, also while it waits for approval. What the kept file holds already counts as
  written; what came from a sidecar or another copy, and nested tags, are written into the file. Photos imported
  before get theirs at engine start, in the background, once (core/merge/jobs.py start_catch_up, from
  runtime.start_catch_ups); a tag or mark a person gave or took off is never changed. Favourites: Takeout's
  Favorited, Picasa's star, XMP Favorite/Favourite/Pick; Picasa's keywords line is split at its commas.
- The next write run really happens (filewriter, C6). run_queue_writes' small changes made while a write job was active
  stayed waiting until Run now or the schedule. They are noted and written by a job that starts when the active one
  ends (done or cancelled; a paused one keeps them). Asked for by a job (an import, batch by batch), more than the
  immediate-write limit together is a big batch and waits as Spec 3 says. At engine start up to that limit of waiting
  photos are written. A write job interrupted by a stop resumes; shared jobs: a resumable job still queued when the
  app was killed starts again at the next start instead of blocking its kind for ever.
- images, new, engine-only: `run_check_live_photo_pairs(ctx) -> list[LiveFinding]`; LiveFinding is dates'
  LibraryFinding without check. Kinds live_motion_alone (a Live Photo's short video whose photo was never imported),
  live_video_missing and live_photo_missing (one half in the delete vault or gone). dates' Check my library calls it:
  the part "Live Photos are paired" no longer says "Not available yet". Stand-in: [].
- A date that is only a limit is never the filed date (archive, C5). Spec 3, No date at all: a file date that looks like
  a copy date (shared by most files of its folder, or scan details) sends the photo to 0000/00/00. Such photos were
  scored right (Level 5, "taken before") but filed, named and grouped under the copy date. They are now filed undated
  (create_datetime, taken_local, date_source and date_precision NULL); the limit stays in the Needs review row.
  A file date that stands on its own (few files of the folder share it) is still the suggested date, Level 3, as the
  spec says. Photos filed before this change keep their folder until they are given a date.
- Screens: a limit is shown under a photo in Needs review as "before 20 Dec 2026", not as the date it will get.
- Screens: Needs review's date entry (Quick review, Needs review, Problems, No idea, Before 1900, Spot-check) offers
  **Date unknown** with "About when?" and calls review/set_date_unknown for the ticked photos (CC-082 said "the date
  choice everywhere"). **There is no date** stays its own answer (group "No date"), as Spec 3 says.
- An Original export changed in another program (CC-080). It is byte for byte the archive file, which said only its
  PhotoID, so a brightened copy was taken for a new photo. The write job now also writes XMP-pyphoto LibraryID into
  archive files (the library's ID is given then if it has none). This replaces CC-080's "carries none": a
  byte-for-byte copy carries PhotoID and LibraryID, without Exported. The rest is as CC-080: kept as Edited elsewhere,
  offered as a new version. Archive files last written before this change name the library after their next write.
- Tests: tests/modules/merge/test_imported_marks.py, tests/modules/filewriter/test_next_run.py,
  tests/modules/archive/test_undated_filing.py, tests/modules/images/test_live_photos.py,
  tests/modules/checkout/test_birth_certificate.py, tests/contracts/test_images.py; Vitest review/review.test.tsx.
- Who is affected: merge (C4), filewriter (C6), archive (C5), images (C7), dates (C3), shared jobs, Needs review.
- Status: done (merged in a8b31ff, 2026-12-20). Status line added by CC-094.

### CC-085 · An import's counts are photos, a Live Photo once; its own smallest file size is used; "Wait for my approval"
- Asked by: the operator through the orchestrator, 2026-12-19 (a tester ran the built app). Built by the import and
  settings builder, acting for the architect.
- Why: the sidebar said 14 photos waiting and the page 15, and approving 11 answered 12: CC-075 left Live Photo clips
  out of the waiting lists but not out of an import's totals or the approve job's result. "Skip files smaller than"
  was recorded with the import and never read by the photo filter.
- Change (no signature, shape or schema changes; what some values count does):
  - imports `ImportTotals`: added, waiting, already_in_archive, copies_in_import, rejected and dates_to_check count
    photos as the grid shows them, a Live Photo once; found, filtered, skipped, unpaired and failed still count files.
    ImportSession.recent_photo_ids and the state "waiting_for_approval" leave the clips out too.
    `list_import_files` with a status lists one line per photo, so its total agrees; without one every file is listed.
  - archive `approve_waiting_photos`, `reject_waiting_photos`: the job's BatchResult counts a Live Photo as one; a clip
    that could not follow its still is told as a failure of that photo.
  - copies `run_filter_step` uses the import's own min_file_size (ImportRequest, kept in ImportSession.notes) in place
    of the setting; 0 skips no file for its size, null keeps the setting.
  - settings: the feature review_before_archive is named "Wait for my approval" (its key stays), the one name on every
    screen and in Help. The NOT_AVAILABLE message names the feature in plain words and says where to turn it on.
- Stand-ins: the feature's name; no stand-in import holds a Live Photo, so its counts stay as they are.
- Screens: src/state/changes.ts, the one way every screen learns that photos, marks, albums, settings, sources, disks
  or copies changed (from the calls themselves and from jobs that end); it replaces useDateJobsDone and the separate
  feature, holiday, key and backup events.
- Tests: tests/modules/imports/test_counts_and_smallest_size.py (real imports), tests/contracts/test_settings.py (the
  name, stand-in and real); Vitest state/changes.test.tsx.
- Who is affected: imports, archive, copies, settings; the Import window, Settings, Help; Spec 7 (the name only).
- Status: done (this commit).

### CC-087 · Choices that last, the map's missing files told plainly, Just imported shows whole imports
- Asked by: the operator through the orchestrator, 2026-12-19 (a tester ran the built app, findings F1, F2 and F4).
  Built by a screens builder, acting for the architect.
- Why: theme, text size, tool bar and every other choice of the screens were lost at each restart. They were in the
  browser's storage, which belongs to the engine's address, and the engine takes a free port at each start. An installed
  app without the world map showed an empty map and said "Built in, Up to date, 0 bytes". One import of six sources
  showed only the newest five in Just imported.
- Change (no schema change):
  - settings, new: `get_screen_choices(ctx) -> dict[str, str]` and `update_screen_choices(ctx, changes: dict[str, str |
    None]) -> dict[str, str]`. The screens' own names ("pyphoto.theme") and values as text; None forgets one. Kept in
    screen_choices.json in this computer's settings folder, beside the machine ID: per device and never in the library,
    as D-22 says, so nothing goes through the audit route. NOT_AVAILABLE in server mode (source "web"), where each
    device keeps its own in its browser at an address that stays the same.
  - web layer: GET /screen-choices.js, a small script the page runs before it draws, with the kept choices. It needs the
    key like every other address, and is empty in server mode.
  - places: `MapArea.status` gains "missing" (the world map's file is not on this computer). New
    `get_map_data(ctx) -> MapData {world_map, place_names, map_labels, can_add_areas}`.
  - filters: the node library:recent is the newest 5 imports with all their sources (it was the newest 5 sessions, and an
    import has one session for each source).
- Stand-ins: the same file for the screen choices; the stand-in map has every file.
- Screens: src/state/choices.ts is the only way to keep a choice; nothing else writes localStorage (a test checks it).
- Tests: tests/contracts/test_settings.py and test_places.py (stand-in and real), tests/api/test_screen_choices.py,
  tests/modules/places/test_map_data.py, tests/modules/filters/test_fresh_import.py; Vitest state/choices.test.ts,
  map/mapData.test.tsx.
- Who is affected: settings, places, filters, the web layer, every screen that keeps a choice.
- Status: done; merged and pushed in a8b31ff (2026-12-20) without a separate review being recorded. Updated by CC-094.

### CC-088 · Undo puts things back exactly; a file's day is this computer's; dates given while a photo waits
- Asked by: the operator through the orchestrator, 2026-12-19 (a tester walked through the built app). Built by the
  fixes builder, acting for the architect. No schema change; no spec rule changed.
- archive, new, engine-only: `run_back_to_waiting(ctx, photo_id) -> BackToWaiting` ({waiting}). Undo of a rejection, or
  Restore in Trash, puts a photo rejected while it waited back in Waiting for approval; before, it went into the
  archive without approval, its file still under the import staging folder. vault `restore_deleted_photos` returns
  `RestoreResult`: BatchResult plus `waiting`, how many of `changed` went back to wait.
- review `set_taken_date`, `set_no_date`, `set_date_unknown`, `undo_last_decision` work on a photo waiting for approval
  (was CONFLICT). The date lasts through approval and is written into the file then.
- filewriter: a date nobody accepted is never written. After Undo, the file's own date fields are written back as they
  were read at import (MetadataEvidence), and the private marker goes.
- dates: a file's created and modified times are stored as UTC, as before, and become a day on this computer's clock,
  with the daylight saving of that date (they were read as UTC). Change detection compares the stored UTC time: no
  file looks changed. Photos filed before this keep their day; nothing corrects them by itself.
- imports `ImportTotals`: `dates_to_check` is what Needs review lists from this import (in the archive); new
  `dates_to_check_waiting` is the same for photos still waiting. `safe_to_delete_originals` is true only when the import
  finished, nothing failed, and every photo of it is in the archive and not in the delete vault.
- filters: the sidebar's Problems and Before 1900 count only dates still to decide.
- dates Check my library: new kind `titles_from_notes`, without a fix: a title an import took from a notes file or
  another copy, which the app never wrote into the file. `file_title_differs` is now only for a title typed in the app
  or written before.
- shared exiftool: list tags are written with "=" for every item (a tag with levels was written twice); a batch
  ExifTool gives no answer for is read again, then refused, never taken as photos without tags.
- Stand-ins: vault, review, archive, imports (shared fakes `waiting`, `rejected`).
- Screens: Waiting for approval offers Date unknown with "About when?"; the Undo words; safe-to-delete words with the
  reason; Show them opens the photos counted; a message about the same thing replaces the one before it.
- Tests: tests/modules/review/test_undo_and_waiting.py (real imports, four time zones), tests/contracts/test_vault.py,
  test_review.py, test_imports.py; Vitest ImportWindow, outcome, delete, notices, DatePicker.
- Who is affected: archive, vault, review, filewriter, dates, imports, filters; the Import window, Trash, Help.
- Status: done; merged and pushed in a8b31ff (2026-12-20) without a separate review being recorded. Updated by CC-094.

### CC-089 · Nothing a file says is lost; one write list after every catch-up; a file that cannot be read is a problem; Undo is the latest change only
- Asked by: the operator through the orchestrator, 2026-12-19 (a tester's third round, findings F1 to F6, N1 to N6).
  Built by a fixes builder, acting for the architect. No schema change; no spec rule changed.
- filewriter: a field nobody decided is never removed, blanked or changed. The writer reads the file first and leaves out
  each field for which the library has neither a value nor a decision (core/shared/file_values.py asks the change
  history). Title and caption, and stars and label, are judged apart. A label in another program's words, a rating of
  -1 and tags the library does not know stay in the file. A file that already says it all is not rewritten; the library
  ID and the "Written" time alone never cause a write. Unchanged: a decided date without a time removes the EXIF date.
- merge: the catch-up for photos imported earlier works per field. A star, label, tag or favourite the person never touched
  comes from the file's values at import, also beside another mark; what was taken off stays off. It is one resumable
  job, new job type `prepare_library`, result {photos, stars, labels, tags, favourites, lost_marks, waits_for_run_now}.
  New `list_lost_marks(ctx) -> list[LostMark]` ({photo_id, file_name, rating, colour_label, written}): stars or a label an
  earlier version's write took out of a file. It changes nothing.
- runtime.start_catch_ups: no photo file is written until every catch-up has ended; then one list is written. Stopped or
  killed half way, the next start goes on; no file is written twice.
- filewriter, write size (Spec 3: small changes at once, large ones wait for Run now or the schedule): what one background
  job asks for (a whole import, an approval) counts together and is decided when the job ends; before, an import's batches
  of 100 were judged one by one, so 230 photos were written at once. shared jobs: `JobRunner.on_ended(call)`.
- filewriter: marks on a photo waiting for approval are not pending writes until it is approved.
- imports: a file that cannot be read, opened or decoded to the end, a notes file that cannot be read, a link to nothing, and
  a folder that cannot be opened are problems with a plain reason (core/shared/damage.py), and `safe_to_delete_originals`
  is false. A damaged or cut-off photo or video is still imported, as it is, with the warning. `ImportFile` gains
  `can_try_again`; `ImportSession` gains `left_out` ({count, names}): what the import left out on purpose, with folders
  it passed over; `ImportTotals` gains `live_clips`: of `found`, the clips of Live Photos. The file list holds a line
  for a folder that could not be opened or was passed over; its name ends with "/". `start_retry_import_files` takes a
  folder too. preview_import counts a Live Photo (a photo and a .mov of the same name) as one.
- ratings `undo_last_apply` and review `undo_last_decision` gain `photo_ids: list | None = None`: the photos the caller means.
  When the newest change touched none of them: CONFLICT, and nothing is changed.
- filters: an import that brought no photo is not one of the five of library:recent.
- vault: a photo rejected while it waited has reason "rejected" and its original file name.
- Stand-ins: imports, merge, ratings, review, filewriter.
- Screens: "Getting your library ready" with progress, then the result, once (components/LibraryReady.tsx). Undo of an
  approval says it cannot be undone and changes nothing; Waiting for approval uses the app's one undo history, Ctrl+Z
  included. "Safe to delete the originals" names what was left out. A large import says its details wait for Run now.
  The outcome of an import is said only after its last counts are read. Plain words in the write preview.
- Tests: tests/test_upgrade_from_684774b.py with tests/fixtures/library_684774b.zip (a library as that version leaves it, opened
  twice, killed half way); tests/modules/imports/test_problem_files.py; tests/modules/filewriter/test_undecided_fields.py
  and test_next_run.py; tests/modules/review/test_undo_and_waiting.py; tests/contracts/test_merge.py, test_imports.py,
  test_ratings.py, test_review.py; Vitest libraryReady, outcome, ImportWindow.
- Who is affected: filewriter, merge, imports, copies, archive, ratings, review, vault, filters, shared jobs and runtime;
  the Import window, Photo Review, Utilities.
- Status: done (merged in a8b31ff, 2026-12-20). Status line added by CC-094.

### CC-090 · Every change has its own Undo step; the search box finds what the words plainly mean
- Asked by: the operator through the orchestrator, 2026-12-19 (the third walkthrough of the built app). Built by the
  screens fixes builder, acting for the architect. No schema change; no spec rule changed.
- ratings: `toggle_favourite` and `toggle_red_x` are steps of `undo_last_apply`, as stars, colours and tags are (the
  stand-in did this already; the real engine did not, so Ctrl+Z after F or X took back an older change). A step takes
  back only its own kind of value, and leaves a photo whose mark was put back meanwhile. New, engine-only:
  `run_set_red_x(ctx, photo_ids, on)` sets the mark without a step, for archive (a rejection) and vault (Restore).
- vault: `restore_deleted_photos(ctx, photo_ids, keep_red_x=False)`. Undo of a delete passes True: the photos come back
  still marked, as they were just before the delete. Restore in Trash takes the mark off, as before.
- albums: `undo_album_change(ctx, album_id=None)`: with an album, only when the newest change is of that album; else
  CONFLICT and nothing changes.
- edits: `EditList.undo_steps`, how many steps `undo_edit` can take back for the photo. The screens remember it with
  their Undo step and refuse when the photo was changed since.
- filters: `find_photos` reads a year ("2019") and a month with a year ("July 2022", "2022 july") as dates even when a
  folder has that name; a part of a camera's or its maker's name ("canon") is every such camera; what is left is looked
  for anywhere: the `text` rule's new `everywhere: bool` adds the file name (now, and as it came in), camera, place,
  album and folder names to title, caption and tags. The chip reads "Anywhere: sunset" (was "Title, caption or tag:
  sunset"). A `text` rule without `everywhere` works as before, so kept filters and smart albums do not change.
  `find_search_suggestions` puts what Enter opens first, with its count; new kind "month". Tags are left out of both
  while the Tags feature is off.
- Stand-ins: ratings, vault, albums, edits, filters (the words are read by one file, core/filters/_plainwords.py).
- Screens: state/pending.ts (Undo waits for a change still being saved), edit/editUndo.ts (one visit to the Edit or
  Underwater window is one step), albums/albumUndo.ts. A change that cannot be undone is named in the history, so Undo
  says so and takes back nothing older. Ctrl+Z does nothing while a menu is open.
- Tests: tests/contracts/test_ratings.py, test_vault.py, test_albums.py, test_edits.py, test_filters.py (stand-in and
  real), tests/modules/ratings/test_ratings_rules.py, tests/modules/filters/test_engine.py and test_speed.py; Vitest
  undoEverywhere, walkthroughFixes, delete.
- Who is affected: ratings, vault, archive, albums, edits, filters; every screen that changes a photo or an album.
- Joining with CC-089: its `photo_ids` guard on `undo_last_apply` and `undo_last_decision` stays; both touch
  core/ratings/_apply.py, the two service files and state/notices.tsx, undo.ts (the `final` and `NoUndo` parts are the same).
- Status: done; merged and pushed in a8b31ff (2026-12-20) without a separate review being recorded. Updated by CC-094.

### CC-091 · Safe means safe; every changing call has its Undo decision; what Needs review leaves out is said; a safety copy for each new version
- Asked by: the operator through the orchestrator, 2026-12-20 (the last test before a real library, 2026-12-19). Built by
  the ninth-round builder, acting for the architect. No schema change; no spec rule changed.
- imports: `safe_to_delete_originals` is true only when every photo is in the archive AND nothing in the import's folders
  was left out (this replaces CC-089's "says safe and names them"). New on ImportSession: `photos_all_copied` (the old
  meaning), `originals_deleted_damaged`, `originals_left`; `originals_deleted` is now counted from the files (it was
  always 0), also after an interrupted Move. New `list_left_out_files(ctx, session_id, cursor, page_size)`: Page[LeftOutFile]
  (`file_name`, `original_folder`, `why`). A passed-over folder is named when it holds any file that is not hidden.
- archive: a Move removes its originals in the order of their rows (engine-internal; the count after a kill needs it).
- filters: `get_review_counts(ctx, filter)`: LeftOutForReview (`in_review`, `waiting`): the photos that match but are left
  out by CC-010's rule. The rule itself is as it was; `include_in_review` shows them.
- review: `list_made_old(ctx)`: MadeOld, the photos the first start turned from a date of 1900 to "date unknown (before
  1950)"; engine-only `run_find_made_old`.
- filewriter: the write to files cut off by a kill goes on by itself at the next start, as CC-084 says.
- dates: Check my library does not call the app's own 1900 marks dates that were never sent, and compares nested tags too.
- storage: `get_version_copy(ctx)`: VersionCopy (`problem`, `folder`). The first time a build of the app opens its library, core/db/
  safety_copy.py copies the database beside it (`<name>.before-version-<build>-<time>.db`, newest two kept). A build is told
  by a fingerprint of core/ and api/; the last one is noted in the file's `PRAGMA application_id`, which no version reads,
  so an older version opens the database as before. A copy that cannot be made never stops the app: the screens say why.
- Screens: OriginalsNote (F1, F4), InReviewNote (Photos and smart albums), VersionCopyNote, LibraryReady; check-outs,
  "Bring changes back", imports, the move from 2.x, a file put back from the backup and two utilities now say "cannot be
  undone"; Ctrl+Z works while a tick box or choice has the focus. Every changing call made from a screen must be decided in
  src/test/undoDecisions.ts, or state/undoDecisions.test.ts fails.
- Tests: contracts (imports, filters, review, storage), imports/test_problem_files, filewriter/test_next_run,
  dates/test_check_my_library, review/test_date_decided, db/test_safety_copy; screens undoDecisions, outcome, ImportWindow,
  ExportWindow, libraryReady, startAndReviewNotes, albums.
- Who is affected: imports, archive, filters, review, filewriter, dates, storage, db; the screens named above.
- Status: done; merged and pushed in a8b31ff (2026-12-20) without a separate review being recorded. Updated by CC-094.

### CC-092 · Voice typing: speak instead of type in the search box, Title, Caption and Tags
- Asked by: the operator through the orchestrator, 2026-12-24 ("add Whisper to 3.0 so I can use it; I like using voice
  more and more"). Built by a builder acting for the architect. No schema change; no spec rule changed.
- New module `voice` (core.MODULES), with stand-in, contract tests and `jobs.py`; new job type `voice_model_download`.
  - `get_voice_typing(ctx)`: VoiceTyping (`can_run`, `why_not`, `installed` quick|better|null, `installed_bytes`,
    `recommended`, `options`: VoiceModelOption (`size`, `name`, `size_bytes`, `licence`, `host`), `download_job_id`,
    `language`).
  - `start_voice_model_download(ctx, size)`: JobId. INVALID_INPUT, NOT_AVAILABLE (a build without whisper.cpp),
    CONFLICT (that size is there, or a download runs); the job fails EXTERNAL_FAILED.
  - `remove_voice_model(ctx)`: VoiceTyping. CONFLICT while a download runs.
  - `get_spoken_text(ctx, audio)`: SpokenText (`text`, `heard`, `audio_seconds`, `seconds_taken`). audio is a base64
    WAV, 16-bit PCM, mono, 16 kHz, at most 60 s. INVALID_INPUT, PRECONDITION_FAILED (`{"model": "missing"}`),
    NOT_AVAILABLE, EXTERNAL_FAILED. A read: nothing in the library changes, no ChangeLog, no Undo step.
- Engine: whisper.cpp through pywhispercpp 1.5.1 (MIT, a 4.7 MB wheel with its own ggml libraries; pyproject and the
  PyInstaller spec). faster-whisper was not chosen: CTranslate2, PyAV and onnxruntime add about 90 MB to the installer.
  Models (not shipped): whisper.cpp's ggml-base.en-q5_1 (quick, 59.7 MB) and ggml-small.en-q5_1 (better, 190.1 MB) from
  huggingface.co/ggerganov/whisper.cpp at a fixed revision, MIT (OpenAI's Whisper weights: MIT), each checked by its
  SHA-256; into `<settings folder>/models/whisper/`, one at a time. A broken or stopped download keeps its `.part` and
  goes on with a range request; a file whose check fails is deleted. Under pytest the real address is refused.
- Speech: the audio is held in memory for the one call and never written; silence (loudest 20 ms below 0.004 RMS) never
  reaches the model; Whisper's sound notes ([BLANK_AUDIO], (wind)) are taken out. The model is kept loaded for 5 minutes
  after use; one recording at a time; threads min(cores, 16). English (.en models); no language detection.
- Measured on the build computer (32 cores, no GPU), a 4.5 s phrase: quick 0.29 s (16 threads, quiet computer) to 0.6-0.7 s
  (load 20 from other work); better 1.1 s (quiet) to 2.2-2.5 s (load 20). Model load 0.05 s / 0.12 s. `recommended` is
  better with 8 or more cores, else quick.
- Desktop: `security.isAllowedPermission(permission, url, origin, mediaTypes)` gives 'media' to the engine's own pages
  only when every device asked for is audio; never the camera; check-security.js checks it.
- Screens: voice/ (MicButton in TopBar's search, TitleFields, TitleDialog, TagField; VoiceSetup; Settings › General ›
  Voice typing; Help page "Voice typing"); Ctrl+M in such a box (keys.ts, Spec 7's key table); Esc while listening throws
  the sound away. The words are put at the cursor; nothing is searched or saved until Enter.
- Tests: contracts/test_voice (stand-in and real, a fake download server and a fake transcriber), modules/voice;
  screens voice/voice.test.tsx; desktop security.test.js.
- Who is affected: core.MODULES, core/shared/jobs.py JOB_TYPES; the screens and desktop files named above.
- Status: built, waiting for review.

### CC-093 · The right town for a place word; edited pictures are versions; the owner's similar-group corrections kept for 4.0
- Asked by: the owner through the orchestrator, 2026-12-24 (walk-through round 10). Built by the tenth-round builder,
  acting for the architect. Schema 11. An older build refuses a schema 11 library (accepted by the owner).
- places: a place word that names several places ("Salem") is no longer the biggest one: the place nearest the
  camera-GPS photos taken within 3 days of the photo (within 500 km), else the one near the library's approved
  positions or saved places, else the one in a country the library is in, else no suggestion. A single place far from
  that day's camera GPS is not offered either. Only approved positions count as "known" (an open suggestion no longer
  vouches for itself). An open keyword/folder-word suggestion the rule no longer gives is withdrawn (audited) the next
  time Location suggestions or an import's place step runs; approved positions are never touched. Offering the
  candidates to choose from is not built (no screen for it yet): ambiguous gives nothing.
- archive: RevisionReason gains `edited_version`.
- checkout: engine-only `run_keep_edited_versions(ctx, session_id)`: BatchResult, called by the import after the iPhone
  step (new import stage `edited`, "Keeping edited versions"). Apple's IMG_E copy and Mylio's FullSizeRender (in a .myb)
  become the photo's newest version (the original's file goes to Prior revisions, kept); the iPhone's "From iPhone" crop,
  straighten and turn come off (they are in the picture), the photo turned as the picture's own flag says; edits made
  in the app stay. An exported copy that came back edited elsewhere (CC-080) is kept as its photo's new version at once
  (no longer waits for "Keep as a new version"; approve_new_version stays for files from before). New
  `start_find_edited_versions(ctx)`: JobId (job type `find_edited_versions`) and the utility "Find edited versions"
  (UtilityKey `find_edited_versions`): photos imported before whose edited picture is still at its source, unchanged.
  Never guessed: a picture gone, changed since it was read, or already a photo of its own is left (the last in failed).
  A photo waiting for approval is left for Find edited versions. The iPhone step no longer draws edits over a photo
  whose file is its edited version.
- imports: "left out" no longer lists an IMG_E copy kept as a version.
- merge / similar: SimilarGroups.made_with (the settings a group was made with, JSON) and the new SimilarCorrections log:
  keep all, separate, a changed pick and link as edit, each with seconds apart, pHash distance, metres apart (both
  placed), cameras, kinds, the group's settings and today's. Nothing in 3.0 reads it. `take_out` and `add` are in the
  CHECK list for 4.0; 3.0 has no such action. The similar time window may also be 120 or 600 seconds (2 and 10 minutes).
- db: schema 11 (upgrade_v11.py, one transaction, safety copy first as for every step).
- Screens: Settings › Import and Utilities › Find similar photos offer 2 and 10 minutes; Utilities lists Find edited versions.
- Not done: a link made by the merge ("link as edit", PhotoLinks edited_version) is not turned into a version: the two
  photos each have their own ID, details, albums and history, and folding one into the other is not clean; reported.
- Tests: places/test_ambiguous_place_words, merge/test_similar_corrections, similar/test_similar, db/test_upgrade_v11,
  imports/test_iphone_edits, imports/test_problem_files, checkout/test_birth_certificate.
- Who is affected: places, archive, checkout, imports, edits, merge, similar, copies, utilities, db; the screens named above.
- Status: built, waiting for review.

### CC-094 · Audit leftovers of 24 Dec: stamped times on one day, older photos checked again, the 1900 stand-in, a waiting photo's copy, plain words
- Asked by: the operator through the orchestrator, 2026-12-24 ("build everything in 3.0 that is not done", audit report
  of that day). Built by the r11 builder, acting for the architect. No schema change; no new job type.
- dates (C3; RULES_VERSION 3 → 4): the same clock time on 12 or more files in one folder is a stamped time on one day
  too (Spec 3 has no day condition; before, only across 2 or more days). New core/dates/_recheck.py: at engine start,
  photos accepted on their score alone (no person's date, no Date unknown, no Needs review or spot-check row ever, not in
  the delete vault) and scored under older rules are scored again once ("rescore" job with `accepted: true`). The new
  reading is kept as evidence; when it needs a look, or its date or precision differs from the date the photo is filed
  under (a stamped time dropped, a 1 January stand-in), the photo goes to Needs review (Pending, Quick review or worse).
  The filed date and the files are never changed and nothing is queued for writing: a new date reaches the file only
  after a person accepts it, through the usual write. This also reaches photos accepted under the rule before CC-063.
- review: `standin_1900_to_no_idea()` at engine start: a photo whose only date is the 1 January 1900 stand-in (not set by
  a person) is Date unknown, No idea at all (the decision of 2026-12-19), one logged decision each (Undo works; a photo
  once decided or undone is never changed again). Queues no file write. New imports are settled at the next start.
- merge/archive: `set_kept_copy` works for a photo waiting for approval (CC-004 item 19): new engine-only
  `archive.run_replace_waiting_file(ctx, photo_id, copy_id)` copies the chosen original into the staging area, reads it
  back, swaps the kept copy (Queued, keep reason operator; the other NotKept), then removes the app's old staged copy.
  Originals are only read. NotBuilt is gone.
- Screens (plain words): the red X is "Red X" everywhere; the level 3 list is "Not sure" ("Needs review" is only the
  section); filter, status-tag, export-format and "Your own pattern" words are plain; .git, node_modules, @eaDir and the
  like are hidden from the shown skip list but still skipped; a waiting photo with no date says so once; a photo's own
  window stops asking for a deleted photo; the right panel has a resize handle (width remembered, pyphoto.details).
- Tests: tests/modules/dates/test_stamped_and_recheck.py, tests/modules/filewriter/test_many_waiting.py (more than
  immediate_write_limit waiting: nothing written until Run now; default 200), tests/modules/merge/test_waiting_copy.py,
  tests/modules/filters/test_plain_rule_words.py; Vitest plainWording, detailsResize, reviewParity, ImportWindow, viewer.
- Not done: the Set owner "person stays listed" report could not be reproduced (no remove-person call exists); Ctrl+E for
  the tool bar left as is (the operator asked Ctrl+B, which shows the sidebar); the six open decisions and the map files.
- Status: built, waiting for review.

### CC-095 · A date a person set is never drawn for the spot check
- Asked by: the orchestrator, 2026-12-24 (an intermittent failure of "a date a person set comes back settled after a new
  import"). Built by the r13 builder, acting for the architect. No schema change; no new job type.
- archive: filing drew the spot check (1 in `spot_check_rate`, default 200) for every photo that did not need a look,
  including one whose date a person set and that came back by the file's marker at a new import (date_source operator
  or Date unknown, or a person-decided month, year or undated photo). Such a photo got a Pending `spot_check` row and
  showed as waiting. Now the spot check only samples dates the app accepted on its own (as its own words say).
- Tests: tests/modules/review/test_date_decided.py::test_a_date_a_person_set_is_never_picked_for_the_spot_check (rate 1,
  so every draw hits; fails without the fix).
- Status: built, waiting for review.

### CC-096 · No place without a person: worked-out places are only suggestions; No place yet; I don't need places for these
- Asked by: the operator through the orchestrator, 2026-12-24 ("Do NOT EVER put a place into a photo without human
  review"). Built by the r14 builder, acting for the architect. No schema change; no new job type.
- Rule (Spec 3, Map and places; this note updates it): a place (position or place name) becomes the photo's approved
  place, is used on the map and is written to the file only when a person approves it (Accept, Set place…, a merge they
  approve between copies of the same photo, a place they edited in a checked-out file) or when it is the photo's own GPS
  (its file, or a sidecar firmly paired with it: link_strength locked or probable, not stale). Photos before and after,
  location tracks, place words (fields, keywords, folder words) and many photos of a folder with the same GPS are only
  suggestions. Suggestions are optional.
- places: camera GPS from a weak or unpaired, or a stale, sidecar is no longer approved (`_common.OWN_GPS`, used by
  `record_camera_positions` and the start-up catch-up). Google Takeout JSON GPS (group JSON) was and is never used.
- merge: a similar photo's place is never filled into another photo by itself (`_view.plan`); a real difference is still
  offered for the person to choose. Copies of one photo (duplicates, sidecars) still fill a blank place.
- New contract `places.set_places_not_needed(photo_ids, not_needed=True)`: "I don't need places for these" in Location
  review puts the photos' open suggestions away (status rejected, reason "Not needed: " + the old reason, values kept) and
  the job offers them no new one; `not_needed=False` (the screen's Undo) brings them back. Nothing approved, no file write.
- New filter rule kind `has_place` (no value; negate = "No place yet") and built-in sidebar node `library:no_place`
  "No place yet" (listed in the library tree when map_places is on; shown in Review under Location review with its count).
- Upgrade at engine start (`_positions.turn_back_unapproved`, from places' job registration): an approved position with
  method neighbour, track or place_name that no person approved (no standing ChangeLog `place` row from screen, web,
  mcp or test with that method) becomes an open suggestion again with its values; reason starts "Was placed without
  your OK, so it is only a suggestion now."; one ChangeLog row each (field place_suggestion, source job); its waiting
  gps file write is dropped; no file is written. Camera GPS and person-set or person-accepted positions are never
  touched. The engine log says how many; Location review says it once in plain words.
- Screens: Location review header words, the "I don't need places for these" button (Undo), the once-only notice; the
  sidebar's "No place yet" line; the rule's words in the filter line and editor (Place: set / none yet).
- Spec 7 (docs/v2/Spec 7 - Screen design.md, Map and location review): two paragraphs added.
- Tests: tests/modules/places/test_no_place_without_a_person.py, tests/modules/filters/test_no_place_yet.py,
  tests/modules/merge/test_merge_actions.py::test_a_similar_photo_never_gives_its_place_to_another; Vitest map.test.tsx
  (CC-096), sidebarOrder.test.tsx (No place yet).
- Not done: a weakly paired sidecar's GPS is left out rather than offered as a suggestion (the method list has no
  sidecar kind; adding one needs a PhotoGPS table rebuild). A derived place an older version already wrote into a file
  stays in that file (nothing is written for the upgrade); if that file is imported again its GPS would read as the
  file's own.

### CC-097 · Remove a person, with Undo; Left and Right only move between photos in the large view
- Asked by: the owner, 2026-12-24 ("add Edit and Remove person"; "why would you not use left right"). Built by the r15
  builder, acting for the architect. No schema change; no new job type.
- settings: new `get_person_use(person_id)` → `PersonUse` {photos, sources, shared_albums}; new
  `remove_person(person_id, photos_to?)` → `PersonRemoval`; new `restore_person(person_id)` → `Person` (its Undo).
  Removing never deletes a photo. Their photos, import sources, saved filters and viewer tabs go to `photos_to`, or to
  the operator when it is null ("no owner": owner_id cannot be empty, and the operator is whom an unowned photo
  belongs to). They leave every album's shared_with list. The operator is never removed (CONFLICT). One ChangeLog row
  (target person, field "removed", old value = everything moved) plus each photo's owner_id change; restore reads the
  newest such row and gives back only what still sits where it was moved. Restoring refuses (CONFLICT) when the name
  has been taken since. Rename was already `update_person`; the People window now offers Undo for it.
- Not changed: a smart album's "whose photos" rule naming a removed person keeps the ID (it then matches nothing; it
  matches again after Undo).
- Screens: Settings › People has Rename and Remove for each person but you; Remove asks twice when they own photos and
  lets you choose who gets them. Large view: Up and Down no longer move between photos (kept free for opening and
  closing stacks in 4.0).
- Tests: tests/contracts/test_settings.py (removing someone ×5), tests/modules/settings/test_settings.py (audit row and
  album shares), screens people.test.tsx, LargeView test.
- Status: built, waiting for review.

### CC-098 · The world map downloads at first open, after asking; Ctrl+Z asks first on Import, Utilities and Albums; the audit decisions of 24 Dec 2026
- Asked by: the owner, 2026-12-24 (the six audit decisions, "yes to your recommendation"). Built by the r17 builder,
  acting for the architect. No schema change. New job type `world_map_download` (added to JOB_TYPES; resumable).
- places: new `get_world_map_offer()` → `WorldMapOffer` {state: on_computer | not_downloaded | downloading | stopped |
  unavailable, size_bytes, downloaded_bytes, job_id, problem, offline}; new `start_world_map_download()` → JobId
  (CONFLICT when the map is there; the same job when one is running; a paused or interrupted one is resumed;
  EXTERNAL_FAILED when this copy does not say where the map comes from). Stop with jobs.cancel_job. The job
  (core/places/_world.py) writes maps/world.pmtiles.part, goes on from its size with an HTTP Range request
  (starts again when the server cannot), checks SHA-256 and size, then moves it into place; a problem is kept in
  world.pmtiles.problem.json (offline: details.offline, "This computer is not connected to the internet…").
  Where from: PYPHOTO_WORLD_MAP (a manifest file), else maps/world_source.json, else core/places/world_map.json
  (url, size_bytes, sha256). The shipped manifest has size 3.6 GB but **no url/sha256 yet: to be filled in at
  release** (until then the map says this copy cannot download it). Under pytest the shipped manifest is never used.
- Screens: map/WorldMapDownload.tsx on the map: asks once per run ("Download the map?", size, Download / Cancel),
  progress bar, Stop download, Try again, plain offline words; after Cancel a "Download the map…" note.
- Ctrl+Z: `useAskBeforeUndo()` (state/notices.tsx) in ImportWindow, UtilitiesWindow and AlbumsTab: Ctrl+Z asks in the
  app "Undo the last change?" naming it (Undo / Keep it; Esc keeps it). Other screens and the top bar's Undo
  button as before.
- Dates: (2) a file date within 2 days of the photo's own first import day (earliest ImportSession.start_timestamp of its copies; today only during that first import, so a later re-check gives the same answer) is copy-like (IMPORT_DAY_DAYS, core/dates/_evidence.py
  os_dates): the photo goes to No date, the day kept as "older than". (5) a burst keeps its time: 12+ files at one
  clock time are not a stamped time when all are on one day from one camera (Make+Model) and each has its own
  SubSecTimeOriginal (core/dates/_data.py `_burst`; SubSecTimeOriginal added to DATE_TAGS). (1) a stamped time stays
  in the library copy: the date writer leaves the file's own date fields when the time was dropped only as
  batch_stamped_time on the file's own day (core/filewriter/_fields.py `_stamped_same_day`). RULES_VERSION not
  raised: photos already imported are not re-scored by this change.
- Files: (3) a title or caption settled from a sidecar is queued for writing into the library copy after filing
  (core/archive/_filing.py after_filing); the source and sidecar are only read.
- Tests: tests/modules/places/test_world_map_download.py (6, fake opener, no network),
  test_map_and_names.py::test_world_map_first_open_download_through_the_contract,
  test_stamped_and_recheck.py (burst ×2, stamped time stays in the file), test_undated_filing.py::
  test_a_file_date_near_the_import_day_is_no_date, test_imported_marks.py::
  test_a_title_only_in_the_sidecar_is_written_into_the_library_copy_never_the_source; screens
  worldMapDownload.test.tsx (4), state/askBeforeUndo.test.tsx (3); Import and album tests answer the question.
- Status: built, waiting for review.

### CC-099 · The world map is cut from Protomaps' daily build: the whole world to zoom 8 first, more levels when asked
- Asked by: the owner, 2026-12-25. Built by the r17 builder, acting for the architect. No schema change; job type
  `world_map_download` kept (params `{}` = first download, `{"to_zoom": n}` = one more level).
- Source: Protomaps' public daily world build: the newest key in https://build-metadata.protomaps.dev/builds.json,
  file https://build.protomaps.com/<key> (~140 GB, z0-15), read with HTTP Range requests and the User-Agent
  "PyPhotoOrganizer" (the server refuses Python's default). PYPHOTO_WORLD_SOURCE may name another .pmtiles address
  or a local file. Protomaps' docs: the basemap is an ODbL Produced Work (OpenStreetMap attribution required); their
  getting-started guide shows `pmtiles extract https://build.protomaps.com/<day>.pmtiles … --maxzoom=…`; the
  downloads page says build URLs may change and hotlinking is discouraged (copy to your own storage). Each computer
  takes one extract and then works offline. Before release, consider hosting our own copy (see the report).
- New core/places/_pmtiles.py: PMTiles v3 reader/writer (header, gzip directories, leaves, Hilbert tile ids),
  `plan(src, min_zoom, max_zoom, bbox=None)` (only the leaves needed are read; shared tiles kept shared), `write`,
  `check` (reopens and reads every directory and a few tiles), `merge` (two archives of different levels into one).
  The bbox + zoom range is there for a later by-country choice (e.g. USA, Sweden, Spain at zoom 10-11); no
  chooser is built.
- core/places/_world.py rewritten: the first download is zoom 0-8 for the whole world (measured 25 Dec 2026:
  566,246,442 bytes; level 9 1,035,691,362; level 10 2,246,001,204). No SHA-256 (builds change daily): header and
  directories must read, every tile range must come back with its exact length, the finished file must reopen and
  read; the build used is kept in maps/world.pmtiles.json {build, max_zoom, level_bytes, levels[]}. Resume: tiles
  are written in order to <file>.data.part with <file>.progress.json {build, zoom range, bbox, pieces, bytes}; Try
  again goes on with the same build, or the newest when that one is gone (403/404/410). Network errors are retried
  (4 tries, back-off); offline is said plainly. More: the next level is cut into world-z<N>-<N>.pmtiles, merged
  with world.pmtiles into world.pmtiles.new, checked, then put in place. After the first download the sizes of
  levels 9 and 10 are measured from the directories (estimates until then). core/places/world_map.json removed.
- places: `WorldMapOffer` gains max_zoom, build, more: `WorldMapMore` {zoom, size_bytes, state: available |
  downloading | stopped, downloaded_bytes, job_id, problem, offline} | null (null below the map or at zoom 10);
  size_bytes before the first download is 566 MB (was 3.6 GB). `start_world_map_download(more=False)`: with more,
  adds the next level (CONFLICT when there is no map yet or it is at zoom 10). State "unavailable" is no longer
  given.
- Screens: MapCanvas sets the map's maxZoom to the world map's max_zoom (15 when a street-level area is on this
  computer); WorldMapDownload, at the closest zoom, shows "For more detail: Download more map…" at the foot of
  the map, which asks "Download more map?" with the size, then progress/Stop/Try again; when a level is added the
  map may zoom one closer. Credit: "© OpenStreetMap contributors · Protomaps".
- Tests: tests/modules/places/test_world_map_download.py (9: fake HTTP over a small PMTiles with leaf directories,
  no network), test_map_and_names.py::test_world_map_first_open_download_through_the_contract (first + more);
  screens worldMapDownload.test.tsx (+2). Checked by hand against the real build (directories only, and a z0-5
  extract plus a Spain z6-7 bbox extract, both passing `pmtiles verify`).
- Countries in more detail (owner's request 25 Dec 2026, same CC): `get_map_country_choices()` →
  `MapCountryChoices` {items: MapCountry {code (Natural Earth ADM0_A3), name, size_bytes (about, to 10),
  size_bytes_more (to 11), chosen_zoom, area_id}, world_on_computer, world_size_bytes, offline, build};
  `start_map_countries_download(countries: [MapCountryPick {code, max_zoom 10|11}])` → JobId: one
  world_map_download job (params.countries) that cuts the world to zoom 8 when it is missing, then each country
  zoom 9..max_zoom into a map area (areas/<slug>.pmtiles + .json with country, max_zoom, boxes, build; a MapAreas
  row, removable in Map storage). Finished countries are skipped on resume; a stopped or failed job marks its
  remaining countries failed, a new run marks them downloading. `MapArea` gains `max_zoom` (world: its own,
  country 10/11, street-level 15). core/places/countries.json (242 countries, 20 KB) made by
  core/places/make_countries.py from Natural Earth ne_50m_admin_0_countries: one bbox per group of land parts
  (parts within 1° merged). Extracts take only the tiles touching those part boxes (not the polygon itself).
  Sizes: zoom-9 bytes per country read from the build's directory (~4 s, kept in maps/country_sizes.json per
  build) × the world's measured growth (z10 = 2.17 × z9, z11 = 1.92 × z10). Measured 25 Dec: USA ~366 MB to 10,
  ~847 MB to 11; Sweden ~194/449 MB (its box takes in parts of Norway/Finland); Spain ~62/142 MB.
- Screens: map/CountryChooser.tsx (search, sizes, zoom 11 tick, total, Download / Skip for now); shown by
  SetupGate after the Setup screen's folders are done (once), and from Map storage › Add countries…. Areas
  draw from zoom 9 (AREA_FROM_ZOOM 10 → 9). The map's maxZoom is the closest of world and ready areas.
- Tests (countries): test_map_and_names.py::test_countries_in_more_detail_at_setup (fake HTTP, two countries,
  one of two parts, zoom 11 and 10, remove), ::test_country_list_is_natural_earth_with_parts; screens
  countryChooser.test.tsx (2).
- Status: built, waiting for review.

### CC-100 · Similar photos: a date with no time stacks with near copies of its day; 2 minutes standard; details, "Why not stacked?", compare and stack look-alikes
- Asked by: the owner, 2026-12-25, from the real library (7 near-identical photos, pHash 0–2 of 64, dated 2017-05-05
  with no time, never stacked). Built by the r17 builder, release-candidate bug fix.
- Grouping (core/similar/_find.py clusters, _neighbours, _hash_scope): a photo with a date but no time of day is
  compared, by look alone, with every photo of the same day (timed or not) and links only within
  min(threshold, 6) bits (`_common.DATE_ONLY_BITS`); it joins or forms stacks as usual and never links with
  another day. `Shot` gains `day`. find_similar's time window does the same (date-only ↔ same-day near copies).
- Standard time window 2 minutes: schema.sql `similar_time_window DEFAULT 120` (was 10) for new libraries only;
  no upgrade step, no schema version change, an existing library keeps its saved value. Settings › Import and the
  Find similar utility say "2 minutes (standard)". merge `DuplicateRules.similar_seconds` now accepts 2, 10, 60,
  120, 600 (it refused 120/600 although the similar settings allowed them since CC-093; standard 120).
- Shapes: new `SimilarFacts` {has_time, camera (make + model), place (approved PhotoGPS city, region, country)};
  `SimilarPhoto` gains `facts` and `why_not_stacked: str | None` (None when stacked with the photo searched
  from; else in order: "You said these are not alike." (SimilarCorrections take_out/separate), "You already
  looked at these together in a stack.", "It is already in another stack.", no date / no time of day
  (another day, not a near copy, or not grouped yet), "Taken 3 minutes apart, over your 10-second setting.",
  "Less alike than your How alike setting.", "Not compared yet…"); `SimilarMember` gains `facts`.
- New `create_similar_stack(photo_ids) -> SimilarGroup`: the photos join the open stack one of them is in or form
  one (pick the sharpest, closeness to the pick); each photo added is a SimilarCorrections row, action `add`,
  measured against the pick. INVALID_INPUT (<2 photos, no hash, vault, not archived), CONFLICT (two open stacks).
- Screens: SimilarWindow shows under each photo the date and time or "· no time", camera, place, "Nearly
  identical · 2 of 64" (closenessDetail; this reverses CC-073's "never the numbers" on the owner's request).
  Look-alikes: "Why not stacked? …", a Tick box per photo, Compare side by side (the compare view on a selection,
  via new prop onCompareIds, wired in useSimilar) and Stack these; with nothing ticked they say "Tick one or
  more photos first." as a notice. Undo decision (CC-091): final, "the stack stays; open it in Stacks and choose
  Keep all to keep them apart." Facts default when an older engine sends none.
- Tests: tests/modules/similar/test_date_only.py (7: the 7-photo day stacks with a timed shot of that day,
  different pictures of one day do not, never another day, the 6-bit bound, 2-minute standard, facts and why
  words, Stack these + corrections + CONFLICT); defaults updated in test_similar.py, contracts/test_similar.py,
  merge/test_merge_actions.py; screens similar.test.tsx (+1, one updated).
- Status: built, waiting for review.

### CC-101 · Archive folders follow the chosen pattern; month names, decades and screenshot times are read; small pictures are measured by their long side and asked about
- Asked by: the owner, 2026-12-26 (release-candidate fixes "fix all the issues"; found by the owner and by the trial
  import of 25 Dec 2026, PyPhoto-walkthrough/2026-12-25-test-files). Built by r18 builder A.
- Archive folders (no shape change): new core/shared/folder_pattern.py `date_folder(value, layout)` fills every
  placeholder Settings › General offers ({YYYY} {MM} {DD}, {year} {month} {day}, {month_name} {month_sname}
  {day_name} {day_sname}, any case, / or \ between folders, English names, each folder made safe). Unknown parts
  are 00, names included (no month: {month_name} 00; no day: {day_name} 00); no date 0000/00/00 (0000/00-00/00,
  0000/00, 0000). archive._naming.date_folder (filing, waiting list, refile, rename) and storage._layout (Move into
  standard layout: preview and job; `number_folder` takes the pattern instead of a month-layout flag) use it;
  `is_month_layout` is gone. The disk a photo goes on follows its year (`_naming.layout_year`), not the folder text.
  The setting still applies to photos filed from then on. GeneralPage `folderExample` gives the same words.
- Date reading (no shape change, core/dates/_evidence.py): month folders under a year folder may be names (2009/May,
  2009/05-May/14, Jun/June/Sept, any case; a number and a name that disagree give no month) and day folders may carry
  their weekday ("14 Saturday"): every folder the pattern writes is read back to the same date. Two-digit years stay
  unread. A decade (1890s, 1970's) is a FolderDate like a year range (key folder_year_range, start..start+10, "Folder
  name (decade)"). File names YYYY-MM-DD[ _-](at )HH[-.]MM[-.]SS read the time, with AM/PM
  (Screenshot_2018-01-20-10-15-30, "Screenshot 2018-01-20 at 10.15.30", "Screen Shot … 10.15.30 PM").
- Photo filter (shape change): `PhotoFilterSettings` / `PhotoFilterChanges` lose `min_width`, `min_height` and gain
  `min_long_side` (400: a picture whose long side is shorter is left out) and `ask_long_side` (800: shorter, it is
  imported and asked about); `min_file_size` default 20,480 (was 51,200; stored values only hold differences from the
  defaults, so a library that never changed it gets 20 KB; old min_width/min_height values are no longer read). The
  maximum check compares the long and short sides with the larger and smaller maximum. INVALID_INPUT when
  min_long_side is above the maximum. Camera override unchanged (and such a photo is never asked about).
- New issue kind `small_picture` (IssueKind; C2's own): the filter step logs FileProcessingLog operation `kept_small`
  (filter_reason small_picture, details W:…xH:…); the group step raises PhotoIssues 'small_picture' (detail with the
  size) when the file gets a NEW photo ID (never for a copy of an archived photo or an exported copy). Schema 12
  (core/db/upgrade_v12.py): PhotoIssues rebuilt so its CHECK allows the kind, rows kept, one transaction, safety copy
  first. System filter "Small pictures" (added to existing libraries at next start, ADDED_LATER).
- New `copies.set_small_pictures_kept(photo_ids) -> BatchResult`: clears the question, ChangeLog target photo, field
  issue:small_picture, "asked" → "kept"; per photo NOT_FOUND without the question; INVALID_INPUT for no/empty list or
  more than 10,000. Deleting uses the existing flow (ratings.toggle_red_x + delete_red_x_photos).
- Screens: Settings › Import › Photo filter rows "Leave out pictures smaller than [400] pixels" and "Ask about pictures
  smaller than [800] pixels" (long side) replace "Smallest picture width × height"; Smallest file note; Start import's
  "Skip files smaller than" falls back to 20 KB. Issues box "This is a small picture" with Keep it / Delete it
  (SmallPictureIssue.tsx; Keep is final, Delete has Undo). Help › Importing words updated.
- A smaller copy of an archived photo: not a copy (hashes differ); found only as a look-alike when Similar photos is
  on and both are dated (import with review on, or Find similar photos). Not changed: making it a copy is not simple.
- Tests: tests/modules/archive/test_folder_patterns.py (each choice and two own patterns: folders, read-back of every
  layout, real imports for all six, the waiting list and Move into standard layout to a new pattern);
  tests/modules/dates/test_folder_and_name_words.py (month names, two-digit years, screenshot times, decades, a real
  import); tests/modules/copies/test_small_pictures.py (7: tall/wide, 300 px left out, 640×480 and 450×799 asked,
  keep, camera override on/off, under 20 KB, old settings); tests/db/test_upgrade_v12.py (2); updated
  test_storage, test_steps, test_counts_and_smallest_size, contracts test_copies/test_filters, test_upgrade_v11;
  screens smallPictures.test.tsx (6).

### CC-103 · Damaged files on the photo itself; New import names last time's problems; edited copies kept are never "not kept"
- Asked by: the owner, 2026-12-25/26, importing the made-up test files (`2026-12-25-test-files/files/damaged`): a
  cut-off video or photo looked whole in the archive (damage was only on the import record), "06 damaged details,
  good picture" was copied with no warning, and the source row said "1 new photo" for the empty file. Built by r18
  builder C, release-candidate bug fix.
- Damage on the photo (core/shared/damage.py): new `DETAILS_UNREAD` ("This photo's details (date, camera) could not
  be read; the picture itself is fine. It was copied as it is."), `FILE_DAMAGE` (CANNOT_SHOW, CUT_OFF_PHOTO,
  CUT_OFF_VIDEO, DETAILS_UNREAD), `file_damage_sql(pid)` (the kept ImportStaging row's read_error, so photos
  imported before show it too) and `details_damage(tags)`: ExifTool's own Warning/Error about the file with words
  such as malformed, bad, corrupt, truncated, invalid (never a "[minor]" one). imports/_read sets DETAILS_UNREAD
  for a photo with such a warning; copies/_hash lets a damaged-picture message replace it (the worse news).
- Shapes: `IssueKind` gains `damaged_file` (PhotoIssues CHECK too); `PhotoSummary.damaged?: bool` (thumbnail and
  strip mark, stays after Keep); `PhotoDetail.damage?: str | None` (Details' "Damaged file" line).
- New `imports.set_damaged_files_kept(photo_ids, kept=True) -> BatchResult`: Keep it as it is removes the
  'damaged_file' question (ChangeLog photo field `damaged_file`, old = the words); kept=false asks again (Undo).
  NOT_FOUND per photo whose file is not damaged. core/imports/_damaged.py `sync()` adds the question for every kept
  damaged file: after each import session (before it is marked finished) and once at every engine start
  (core/imports/jobs.register), which brings in photos imported before; a photo with any `damaged_file` ChangeLog
  row (the owner answered) is never asked again. New system filter "Damaged files" (`issue` = damaged_file),
  ADDED_LATER.
- No schema version: core/db/issue_kinds.py `widen()` runs in open_database after the version steps, every open,
  and rebuilds PhotoIssues (rows and index kept, one transaction, foreign keys checked) only when the database's
  CHECK lacks a kind schema.sql lists. A read-only database opens as it is. (Another builder adding a kind only
  adds it to schema.sql's CHECK; this step lets it in too.)
- New import (core/imports/_sources.py): `seen_places` tells "in" (brought in: NotKept, Queued, Approved, Archived,
  Rejected) from "not_imported" (no import brought it in and its last failed: step failed, or Filtered as not a
  picture) and "skipped" (its last was Filtered by the photo filter's rules). `ImportSource` gains
  `not_imported_count?`, `skipped_last_time_count?` (int | None, None when not reachable) and
  `last_problems?: LastProblems | None` (new `LastProblems` {session_id, count}: the newest ended session of the
  source, counted as its totals.failed, None when it had none). `SourcePreview` and `ImportPreview` gain
  `not_imported_before?` and `skipped_before?: int`; neither is in photos, videos, to_import or already_imported
  (Filtered files were counted as "already in the archive"). The job: _scan.write_plan passes a failed file by
  while its size is unchanged (`_sources.left_as_before`); a changed one is looked at as new; Try again brings
  one in. A skipped (filtered) file is scanned and checked against the current filter settings on every import
  and imported when it passes (coordinator's change, 26 Dec: Builder A's new size rules must bring in the owner's
  49 pictures filtered last time). Screens: "N files not imported last time" and "N skipped last time; checked
  again with your current settings".
- Edited copies (C5): `ImportTotals.iphone_edited_kept?: int` (IMG_E copies whose SHA-256 is a UniquePhotos file,
  and a .myb's edited picture when its photo has an edited_version revision); `SidecarInfo.kept_as_version?: bool`,
  and `not_kept` is None for an IMG_E copy kept as the version. Import history never listed them as left out
  (CC-093); Running's words now say "1 iPhone edited copy, kept as its photo's edited version." and keep "used
  for the edits" for copies not kept.
- Screens: DetailsPanel "Damaged file" line (and in Information); PhotoCell `DamagedBadge`; LargeView strip
  `strip-damaged`; IssuesBox `damaged_file` (DamagedIssue.tsx: Keep it as it is with Undo, Move to Trash… which
  sends `pyphoto:trash` and PhotoReview opens Trash at Marked to delete offering the photo); StartImport
  `notImportedWords` and the red "Last time: N problems · Show them" (ImportWindow opens History with
  `pickShow="problems"`); History's Why column shows a problem in full (`iw-why-full`, wraps, no tooltip);
  result.ts `iphoneWords`.
- Tests: tests/modules/imports/test_damaged_files.py (9: the owner's damaged folder end to end incl. Keep/Undo and
  start-up, backfill of older imports, New import counts and last problems, a clean source, the next import
  passes unchanged failed ones by, takes a changed one and a skipped one
  the new filter settings let through, edited copy kept and not kept, the minor-warning rule, an older
  library's PhotoIssues widened without a version change); tests/contracts/test_filters.py counts
  len(SYSTEM_FILTERS); screens
  import/__tests__/damaged.test.tsx (5).

### CC-102 · Release-candidate fixes: About, drive not open yet, filter in Similar photos, Stack these, Owners, settings undo, large view, job results
- Asked by: the owner, 2026-12-26, testing the release candidate. Built by r18 builder B.
- About (Help): new `storage.get_about() -> AboutInfo` {version, build_date, database, disks: AboutDisk[]
  {name, kind, location, there}, settings_folder, log_folder, system}. Version and build date come from the desktop
  (engine env PYPHOTO_APP_VERSION, PYPHOTO_BUILD_DATE, PYPHOTO_LOG_FOLDER; desktop/src/engine.js aboutEnv). Help
  starts with "About PyPhotoOrganizer" (help/About.tsx): those, the licence line, the map credit and Copy details
  (plain text, no photo data).
- Drive not open yet (backup, archive disks): new core/shared/automount.py. A missing folder under
  /media/<user>/<label> or /run/media/<user>/<label> is opened by label (lsblk -J, then `udisksctl mount -b <dev>
  --no-user-interaction`, as the person, no root), looked at again after a short wait, one try per drive a minute,
  never unmounted. Used by backup get_status, list_snapshots/restore target, the backup and check jobs, Check my
  library's disk states and storage set_root_location. When still missing: BackupStatus.words "The drive 'X' is not open
  yet. Open it in Files, then click Back up now again. <last line>" (no shape change; state stays unreachable) and
  set_root_location's EXTERNAL_FAILED message names the drive. BackupPage asks for the status again before saying
  so, and its title says "The backup drive is not open yet". Tests: PYPHOTO_NO_AUTOMOUNT=1 in tests/conftest.py,
  and fakes for every command.
- Similar photos filter bar: `find_similar(..., filter: Filter | None = None)` and `list_similar_groups(...,
  filter: Filter | None = None)` (new optional parameter; None or an empty group = everything). Stacks with at least
  one non-vaulted member the filter finds; look-alikes the filter finds. INVALID_INPUT for a bad filter.
- Stack these: right-click on 2+ photos in any grid (ContextActions.stack), a button in CompareWindow on a
  selection, and the on-screen ask "Stack these N photos?" (Stack / Leave them apart) on leaving a compare opened
  from Look-alikes' ticks. Uses CC-100's create_similar_stack (no new shape); final, like CC-100.
- Owners: "People" → "Owners" on every 3.0 screen and Help page (help page id owners; API names people/* kept),
  Owners… in the Utilities list.
- Ctrl+E in the large view or Compare: "The tool bar is on the photo grid. Go back to the photos to use it."
- Settings undo: settings changes on General, Import, Map storage, Backup and Advanced pages are app undo steps
  (settings/parts.tsx offerSettingUndo / useSetting undo arg, settings/settingUndo.ts), named "X A → B", asked
  first on Ctrl+Z (UndoEntry.askFirst), Ctrl+Z works inside the Settings window. Not yet: file-name pattern,
  Features, Keys, Holidays.
- Large view: fetches photos not loaded in the photo store (state/loadPhotos.ts), "Loading…" or "This photo could
  not be found…", never a white stage.
- Job results: jobs/list_jobs read `failed` as a list of Failure dicts only (a stored count is no failures;
  it raised TypeError, 500). dates recheck job now writes `failed: Failure[]` (old int checkpoints read as []).
- Tests: tests/shared/test_automount.py (6), tests/shared/test_jobs.py (+2), tests/contracts/test_storage.py (+1
  about), tests/contracts/test_similar.py (+1 filter), dates recheck asserts; desktop engine.test.js (+1 aboutEnv);
  screens: similar/stackThese.test.tsx (5), settings/settingUndo.test.tsx (3), __tests__/largeViewLoads.test.tsx (2),
  toolBar (+1), help (+1 About), similar (+1 filter), utilities (+1 Owners…), notices (+1, one changed), backup (+1
  driveWords); wording updates for Owners.
- Status: built, waiting for review.
