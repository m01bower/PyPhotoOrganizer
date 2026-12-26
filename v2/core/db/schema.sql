-- PyPhotoOrganizer version 2: the frozen database schema (A1).
--
-- What: every table, column and index of a version 2 database.
-- Why: built from today's live schema (dumped from the version 1 code on
--   15 December 2026) plus the changes in Spec 2 ("Changes to existing schema",
--   "Added schema") and the schema detail in Spec 3. Architect decisions that
--   fill gaps in the specs are marked [D-nn]; each is explained in
--   v2/docs/PHASE1_DECISIONS.md.
-- Outcome: one definition per table (database_schema.py is gone). A new
--   database is made only by core.db.create_database; today's database is
--   only read, by the migration tool (L9).
--
-- Rules:
-- - Standard SQL only: no triggers, no views, no stored procedures.
-- - Every timestamp is ISO 8601 UTC text ("2026-12-15T21:04:05Z") unless a
--   column says it holds camera local time.
-- - Carried tables keep their names, columns and allowed values (Spec 2, rule
--   for schema changes). New allowed values are listed in comments.
-- - CHECK constraints are used only on columns new in version 2.
-- - No column holds an absolute path that is used to find a file. Files are
--   found by a storage root plus a path relative to it (Spec 3, Paths that work
--   on any machine). Columns that keep an absolute path as history are marked
--   "history only".

PRAGMA foreign_keys = ON;

-- =========================================================================
-- 1. Settings and storage
-- =========================================================================

-- DatabaseMetadata: carried. One row (id = 1) holding the archive's settings.
-- Changes: the six location columns moved to StorageRoots (Spec 2 change 3);
-- the partial-hash settings are gone (change 11); new settings added.
CREATE TABLE DatabaseMetadata (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    database_name TEXT NOT NULL,
    description TEXT,
    separate_video_archive INTEGER DEFAULT 0,
    created_date TEXT NOT NULL,
    last_used_date TEXT,
    schema_version INTEGER DEFAULT 1,
    total_photos INTEGER DEFAULT 0,
    organization_template TEXT DEFAULT '{YYYY}/{MM}/{DD}',
    file_type_organization TEXT DEFAULT 'combined',
    user_specified_unreliable_paths TEXT DEFAULT '[]',
    filename_template TEXT DEFAULT '{year}-{month}-{day}-{hour}{minute}{second}',  -- [D-20] date-based names default for new databases
    enable_file_rename INTEGER DEFAULT 1,                                          -- [D-20] mirrors the date_names feature
    ignored_directories TEXT DEFAULT '[]',
    thumbnail_size INTEGER DEFAULT 200,
    preview_window_geometry TEXT,
    preview_window_visible INTEGER DEFAULT 1,
    cache_memory_mb INTEGER DEFAULT 500,
    cache_worker_threads INTEGER DEFAULT 8,
    scroll_speed_percent INTEGER DEFAULT 67,
    photo_review_state TEXT DEFAULT '{}',
    content_hash_enabled INTEGER DEFAULT 1,
    last_backup_timestamp TEXT,
    last_backup_status TEXT,
    metadata_upgrade_enabled INTEGER DEFAULT 1,
    video_content_hash_enabled INTEGER DEFAULT 1,
    storage_config TEXT,
    cloud_sync_enabled INTEGER DEFAULT 0,
    cloud_last_sync TEXT,
    cloud_defaults TEXT,
    -- new in version 2 (Spec 2, Added schema)
    file_endings TEXT NOT NULL DEFAULT '[".jpg",".jpeg",".png",".heic",".tif",".tiff",".webp",".gif",".mov",".mp4",".m4v",".3gp",".avi",".mkv",".webm",".mts",".wmv",".mpg"]',  -- [D-21]
    sidecar_extensions TEXT NOT NULL DEFAULT '[".xmp",".aae",".dop",".cos",".on1",".pp3",".json",".picasa.ini",".myb"]',
    camera_overrides_size INTEGER NOT NULL DEFAULT 1 CHECK (camera_overrides_size IN (0, 1)),
    photo_filter TEXT NOT NULL DEFAULT '{}',          -- JSON: min/max size and dimensions, small squares, name patterns; {} = shipped defaults [D-33]
    score_weights TEXT NOT NULL DEFAULT '{}',          -- JSON; '{}' means the shipped defaults (core.dates owns the keys) [D-22]
    score_profiles TEXT NOT NULL DEFAULT '[]',         -- JSON list of {name, weights} [D-22]
    auto_approve_level INTEGER NOT NULL DEFAULT 5 CHECK (auto_approve_level IN (0, 5)),  -- 5 = Review before archive off, 0 = on [D-16]
    spot_check_rate INTEGER NOT NULL DEFAULT 200 CHECK (spot_check_rate >= 0),           -- 1 in N approved photos; 0 = off [D-22]
    import_speed TEXT NOT NULL DEFAULT 'normal' CHECK (import_speed IN ('background', 'normal', 'full')),  -- overnight is a schedule option [D-22]
    sidecar_formats TEXT NOT NULL DEFAULT '["xmp"]',   -- sidecar types written on export
    filter_defaults TEXT NOT NULL DEFAULT '{}',        -- JSON: default radius, holidays, grouping, immediate_write_limit (200)
    filter_shortcuts TEXT NOT NULL DEFAULT '[]',       -- JSON list of pinned items: 'section:<key>', 'rule:<kind>', 'filter:<id>' (Spec 7) [D-33]
    colour_label_names TEXT NOT NULL DEFAULT '{}',     -- JSON {"Red": "To print", ...}
    similar_on_import INTEGER NOT NULL DEFAULT 1 CHECK (similar_on_import IN (0, 1)),
    similar_time_window INTEGER NOT NULL DEFAULT 120 CHECK (similar_time_window > 0),  -- seconds: 2, 10, 60, 120 or 600
    similar_threshold INTEGER NOT NULL DEFAULT 10 CHECK (similar_threshold BETWEEN 0 AND 64),  -- bits; to be tuned on real libraries
    duplicate_rules TEXT NOT NULL DEFAULT '{}',        -- JSON: step (exact/normal/loose), keep order, preferred folder, stars, captions [D-22]
    enabled_features TEXT NOT NULL DEFAULT '["date_names","similar_photos","map_places","holidays","ratings_labels","tags","underwater_fix","write_into_files"]',  -- [D-16]
    videos_on_own_disks INTEGER NOT NULL DEFAULT 0 CHECK (videos_on_own_disks IN (0, 1)),
    rotate_pixels INTEGER NOT NULL DEFAULT 0 CHECK (rotate_pixels IN (0, 1)),
    neighbour_window_minutes INTEGER NOT NULL DEFAULT 120,
    neighbour_distance_m INTEGER NOT NULL DEFAULT 100,
    map_download_detail INTEGER NOT NULL DEFAULT 1 CHECK (map_download_detail IN (0, 1)),
    map_online_detail INTEGER NOT NULL DEFAULT 1 CHECK (map_online_detail IN (0, 1)),
    dive_gap_minutes INTEGER NOT NULL DEFAULT 45,
    audit_reminder_years INTEGER NOT NULL DEFAULT 2,
    new_album_export_default INTEGER NOT NULL DEFAULT 0 CHECK (new_album_export_default IN (0, 1)),  -- "Behaving like today's app"; migration sets 1
    album_copies_mode TEXT NOT NULL DEFAULT 'live' CHECK (album_copies_mode IN ('live', 'snapshot')),  -- migration sets 'snapshot'
    -- the scheduler's heartbeat (CC-004 item 27; written only by core.utilities' scheduler)
    scheduler_runner_id TEXT,                 -- machine_id + process start of the running scheduler
    scheduler_last_seen TEXT,                 -- ISO 8601 UTC of its last tick
    scheduler_interval_seconds REAL,          -- seconds between its ticks
    scheduler_running_job_id INTEGER,         -- the job it started and is waiting for, if any
    -- the library's identity for its backup (CC-030, D-45; written only by core.backup)
    library_id TEXT,                          -- a UUID given on the first backup, never changed
    library_generation INTEGER NOT NULL DEFAULT 0,  -- raised by one for every backup snapshot, never lowered
    backup_lineage TEXT NOT NULL DEFAULT '[]'  -- JSON: IDs of the snapshots this database made, newest last
);

-- People: new (CC-004 item 1, D-39). Whose photos are whose. Row 1 is the
-- operator, written by core.db.create_database. No logins in version 2: a
-- person is a name that sources, photos and filters can point at. Owned by
-- core.settings (L8).
CREATE TABLE People (
    person_id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE,
    is_operator INTEGER NOT NULL DEFAULT 0 CHECK (is_operator IN (0, 1)),
    created_timestamp TEXT NOT NULL
);
CREATE UNIQUE INDEX idx_people_one_operator ON People(is_operator) WHERE is_operator = 1;

-- StorageRoots: new. Every place the app keeps or reads files (Spec 2 change 3,
-- Spec 3 several disks). A file is found by root + relative path.
CREATE TABLE StorageRoots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL CHECK (kind IN ('archive', 'video', 'prior_revision', 'delete_vault', 'album',
                                        'export', 'source', 'backup')),  -- [D-09]
    name TEXT NOT NULL,
    position INTEGER,                      -- fill order for archive and video disks
    fill_limit_pct INTEGER CHECK (fill_limit_pct IS NULL OR fill_limit_pct BETWEEN 1 AND 100),  -- 90 for archive and video disks
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'full', 'retired')),
    volume_label TEXT,
    volume_serial TEXT,
    created_timestamp TEXT NOT NULL
);
CREATE UNIQUE INDEX idx_roots_kind_position ON StorageRoots(kind, position) WHERE position IS NOT NULL;

-- RootLocations: new. Where a root lives on each machine. The machine ID is a
-- UUID kept in that machine's own app settings file, never in the database [D-10].
CREATE TABLE RootLocations (
    root_id INTEGER NOT NULL REFERENCES StorageRoots(id) ON DELETE CASCADE,
    machine_id TEXT NOT NULL,
    path TEXT NOT NULL,                    -- absolute, native to that machine
    verified_timestamp TEXT,
    PRIMARY KEY (root_id, machine_id)
);

-- =========================================================================
-- 2. Photos
-- =========================================================================

-- PhotoIds: new. One small number per photo, the same on every revision.
-- Allocated when an import forms a new copy group (step 4), so photos waiting
-- for review already have one [D-01]. Migration fills one per revision chain.
CREATE TABLE PhotoIds (
    photo_id INTEGER PRIMARY KEY AUTOINCREMENT,
    first_hash TEXT NOT NULL UNIQUE,       -- the file_hash the chain started with
    owner_id INTEGER NOT NULL DEFAULT 1 REFERENCES People(person_id),  -- whose photo (D-39): set from the source's owner at filing [D-11]
    thumbnail_version INTEGER NOT NULL DEFAULT 1,  -- raised by every edit or turn; part of the thumbnail address [D-12]
    created_timestamp TEXT NOT NULL
);

-- UniquePhotos: carried. "This photo is in the archive": one row per file
-- version, keyed by file_hash, versions linked by revised_photo.
-- Changes: partial_hash and partial_hash_bytes dropped (change 11); new columns.
-- date_source new values: filename, folder, sidecar, gps, neighbours, operator.
-- revision_reason new value: tag_write.
-- file_name is history only (change 7); relative_path + root_id find the file.
CREATE TABLE UniquePhotos (
    file_hash TEXT PRIMARY KEY,
    file_size INTEGER NOT NULL,
    file_name TEXT NOT NULL,               -- history only
    source_path TEXT,                      -- history only
    revised_photo TEXT,
    revision_reason TEXT,
    revision_timestamp TEXT,
    create_datetime TEXT,
    create_year TEXT,
    create_month TEXT,
    create_day TEXT,
    content_hash TEXT,
    relative_path TEXT,
    storage_type TEXT,
    date_source TEXT,
    date_reliable INTEGER DEFAULT 1,
    metadata_quality_score INTEGER DEFAULT 0,
    video_content_hash TEXT,
    -- new in version 2
    photo_id INTEGER NOT NULL REFERENCES PhotoIds(photo_id),
    root_id INTEGER REFERENCES StorageRoots(id),
    date_score INTEGER CHECK (date_score IS NULL OR date_score BETWEEN 0 AND 100),
    date_level INTEGER CHECK (date_level IS NULL OR date_level BETWEEN 1 AND 5),
    date_precision TEXT CHECK (date_precision IS NULL OR date_precision IN ('year', 'month', 'day', 'time')),  -- [D-14]
    perceptual_hash INTEGER,               -- 64-bit pHash stored as a signed integer [D-13]
    import_session_id TEXT REFERENCES ImportSession(session_id),
    cluster_status TEXT NOT NULL DEFAULT 'Not grouped'
        CHECK (cluster_status IN ('Not grouped', 'Candidate', 'Assigned', 'None')),
    cluster_pass INTEGER,
    FOREIGN KEY (revised_photo) REFERENCES UniquePhotos(file_hash),
    CHECK (revised_photo IS NULL OR revision_reason IS NOT NULL)
);
CREATE INDEX idx_unique_content_hash ON UniquePhotos(content_hash);
CREATE INDEX idx_unique_date ON UniquePhotos(create_year, create_month, create_day);
CREATE INDEX idx_unique_revised ON UniquePhotos(revised_photo);
CREATE INDEX idx_unique_source ON UniquePhotos(source_path);
CREATE INDEX idx_unique_storage_type ON UniquePhotos(storage_type);
CREATE INDEX idx_unique_video_content_hash ON UniquePhotos(video_content_hash);
CREATE INDEX idx_unique_year ON UniquePhotos(create_year);
CREATE INDEX idx_file_name_prefix ON UniquePhotos(file_name);
CREATE INDEX idx_unique_photo_id ON UniquePhotos(photo_id);
CREATE INDEX idx_unique_root_year ON UniquePhotos(root_id, create_year);
CREATE INDEX idx_unique_root_path ON UniquePhotos(root_id, relative_path);  -- the files of one archive folder [schema 4]
CREATE INDEX idx_unique_date_level ON UniquePhotos(date_level);
CREATE INDEX idx_unique_import_session ON UniquePhotos(import_session_id);
CREATE INDEX idx_unique_cluster ON UniquePhotos(cluster_status, cluster_pass);

-- PhotoFields: new [D-03]. The searchable fields people filter on (Spec 3 step 2,
-- "Searchable columns"), one row per photo, filled by the metadata merge.
CREATE TABLE PhotoFields (
    photo_id INTEGER PRIMARY KEY REFERENCES PhotoIds(photo_id),
    media_kind TEXT NOT NULL CHECK (media_kind IN ('photo', 'video')),
    title TEXT,
    caption TEXT,
    camera_make TEXT,
    camera_model TEXT,
    lens TEXT,
    width INTEGER,
    height INTEGER,
    software TEXT,
    orientation INTEGER NOT NULL DEFAULT 1 CHECK (orientation BETWEEN 1 AND 8),  -- EXIF orientation flag; quarter turns change it
    duration_seconds REAL,
    taken_local TEXT,                      -- approved taken date, camera local time, at its precision
    taken_utc_offset TEXT                  -- '+02:00' when known
);
CREATE INDEX idx_fields_camera ON PhotoFields(camera_make, camera_model);
CREATE INDEX idx_fields_taken ON PhotoFields(taken_local);

-- PhotoFolders: new [D-04]. The original folder of each photo, and the other
-- folders its copies were found in ("Also found in"). Never overwritten.
CREATE TABLE PhotoFolders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    photo_id INTEGER NOT NULL REFERENCES PhotoIds(photo_id),
    folder_path TEXT NOT NULL,             -- the source folder as read, normalised (forward slashes, NFC); history, never used to find a file
    source_device TEXT,
    is_original INTEGER NOT NULL DEFAULT 0 CHECK (is_original IN (0, 1)),
    import_session_id TEXT REFERENCES ImportSession(session_id),
    added_timestamp TEXT NOT NULL,
    UNIQUE (photo_id, folder_path)
);
CREATE INDEX idx_photofolders_folder ON PhotoFolders(folder_path);
CREATE UNIQUE INDEX idx_photofolders_original ON PhotoFolders(photo_id) WHERE is_original = 1;

-- PhotoLinks: new [D-15]. An edited version shown beside its original
-- ("keep both, linked" in the merge).
CREATE TABLE PhotoLinks (
    photo_id INTEGER NOT NULL REFERENCES PhotoIds(photo_id),
    linked_photo_id INTEGER NOT NULL REFERENCES PhotoIds(photo_id),
    kind TEXT NOT NULL CHECK (kind IN ('edited_version')),
    created_timestamp TEXT NOT NULL,
    PRIMARY KEY (photo_id, linked_photo_id)
);
CREATE INDEX idx_photolinks_linked ON PhotoLinks(linked_photo_id);

-- LivePhotos: [CC-075, schema 9] a Live Photo's still and its motion clip, shown as one item. Apple
-- links them by a shared content identifier (the still's maker notes, the clip's QuickTime keys); a
-- clip without one is paired only by the same name and folder, at most 4 s long and taken within 2 s
-- of the still. A clip whose still was never found keeps a row with photo_id NULL ("Live Photo
-- motion, photo not found") and is shown as a short video. Owned by core.images (_live.py).
CREATE TABLE LivePhotos (
    motion_id INTEGER PRIMARY KEY REFERENCES PhotoIds(photo_id),  -- the motion clip (a video)
    photo_id INTEGER REFERENCES PhotoIds(photo_id),               -- the still; NULL: not found
    content_identifier TEXT,               -- Apple's identifier shared by both, when the files have one
    how TEXT NOT NULL CHECK (how IN ('identifier', 'name_and_time')),
    paired_timestamp TEXT NOT NULL
);
CREATE UNIQUE INDEX idx_livephotos_photo ON LivePhotos(photo_id) WHERE photo_id IS NOT NULL;

-- PhotoIssues: new [D-05]. Everything Needs review and the "date quality"
-- filters ask about, one row per photo per issue, so filters run in SQL.
CREATE TABLE PhotoIssues (
    photo_id INTEGER NOT NULL REFERENCES PhotoIds(photo_id),
    issue TEXT NOT NULL CHECK (issue IN (
        'no_date', 'partial_date', 'dates_disagree', 'sidecar_conflict', 'likely_duplicate',
        'similar_stack', 'before_1900', 'places_disagree', 'midnight', 'lone_date',
        'batch_stamped_time', 'stale_sidecar', 'sidecar_date_from_modified', 'unset_clock',
        'impossible_date', 'outlier', 'metadata_conflict', 'underwater_check',
        'iphone_edits', 'small_picture',   -- iphone_edits: a question about edits made on an iPhone [CC-058]
                                            -- small_picture: a small picture to keep or delete [CC-101]
        'damaged_file')),                  -- damaged_file: copied as it is, part of the file damaged [CC-103]
    detail TEXT,
    created_timestamp TEXT NOT NULL,
    PRIMARY KEY (photo_id, issue)
);
CREATE INDEX idx_issues_issue ON PhotoIssues(issue);

-- PhotoEdits: new [D-06]. Edits saved as instructions, never in the archive
-- file. Ordered per photo; Undo marks the newest active one undone, Redo
-- brings it back, a new edit after Undo removes the undone ones.
CREATE TABLE PhotoEdits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    photo_id INTEGER NOT NULL REFERENCES PhotoIds(photo_id),
    position INTEGER NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('quick_fix', 'auto_enhance', 'red_eye', 'straighten', 'crop',
                                        'brightness', 'contrast', 'saturation', 'underwater')),
    params TEXT NOT NULL DEFAULT '{}',     -- JSON, per kind (core.edits owns the shapes)
    state TEXT NOT NULL DEFAULT 'active' CHECK (state IN ('active', 'undone')),
    request_id TEXT NOT NULL,              -- one change to several photos is one Undo
    created_timestamp TEXT NOT NULL,
    UNIQUE (photo_id, position)
);

-- IPhoneEdits: [CC-058, schema 6] what a photo's edits made on an iPhone (Apple's .AAE, or the
-- Adjustments.plist in Mylio's .myb) became, owned by core.edits. The crop and straighten are
-- PhotoEdits rows whose params have "source": "iphone"; the turn is part of the orientation
-- flag, so it is kept here. A record that changed while the operator edited the same kind waits
-- (waiting) with a PhotoIssues 'iphone_edits' question until the operator answers.
CREATE TABLE IPhoneEdits (
    photo_id INTEGER PRIMARY KEY REFERENCES PhotoIds(photo_id),
    record_sha256 TEXT NOT NULL,           -- the edit record (or edited copy) the edits come from
    quarter_turns INTEGER NOT NULL DEFAULT 0 CHECK (quarter_turns BETWEEN 0 AND 3),  -- the iPhone's turn
    notes TEXT NOT NULL DEFAULT '[]',      -- JSON: looks only noted, ["Vivid", "Light"]
    how TEXT NOT NULL CHECK (how IN ('record', 'compared', 'none')),  -- decoded, worked out from the
                                           -- edited copy, or nothing could be read
    waiting TEXT,                          -- JSON: the iPhone's newer edits held back by a question
    session_id TEXT REFERENCES ImportSession(session_id),  -- the import that last changed them
    updated_timestamp TEXT NOT NULL
);
CREATE INDEX idx_iphone_edits_session ON IPhoneEdits(session_id);

-- UnderwaterState: new [D-07]. Per-photo state of the underwater fix. Depth
-- maps are cache files on each machine, not in the database.
CREATE TABLE UnderwaterState (
    photo_id INTEGER PRIMARY KEY REFERENCES PhotoIds(photo_id),
    recognised INTEGER NOT NULL DEFAULT 0 CHECK (recognised IN (0, 1)),
    measured TEXT,                         -- JSON: the app's own measurement (water type, depth, ...)
    touched_by_operator INTEGER NOT NULL DEFAULT 0 CHECK (touched_by_operator IN (0, 1)),
    needs_check INTEGER NOT NULL DEFAULT 0 CHECK (needs_check IN (0, 1)),
    check_reason TEXT,
    dive_key TEXT,                         -- photos of one dive share it
    updated_timestamp TEXT NOT NULL
);
CREATE INDEX idx_underwater_dive ON UnderwaterState(dive_key);

-- PendingFileWrites: new [D-08]. Changes waiting for the write-to-files job
-- other than tags and ratings (which carry written_to_file themselves):
-- dates, orientation, favourite, original folder, photo ID, edit instructions.
CREATE TABLE PendingFileWrites (
    photo_id INTEGER NOT NULL REFERENCES PhotoIds(photo_id),
    field TEXT NOT NULL CHECK (field IN ('date', 'orientation', 'favourite', 'original_folder',
                                          'photo_id', 'edits', 'gps', 'title_caption')),
    queued_timestamp TEXT NOT NULL,
    PRIMARY KEY (photo_id, field)
);

-- =========================================================================
-- 3. Import
-- =========================================================================

-- ImportSession: carried. New columns describe where the photos came from and
-- the choices made for the import.
CREATE TABLE ImportSession (
    session_id TEXT PRIMARY KEY,
    start_timestamp TEXT NOT NULL,
    end_timestamp TEXT,
    status TEXT NOT NULL DEFAULT 'running',
    source_directories TEXT,
    destination_directory TEXT,
    organization_template TEXT,
    operation_mode TEXT,
    total_files_scanned INTEGER DEFAULT 0,
    total_files_processed INTEGER DEFAULT 0,
    total_unique_files INTEGER DEFAULT 0,
    total_duplicates INTEGER DEFAULT 0,
    total_filtered INTEGER DEFAULT 0,
    total_errors INTEGER DEFAULT 0,
    total_unreliable_dates INTEGER DEFAULT 0,
    total_bytes_processed INTEGER DEFAULT 0,
    scan_duration_seconds REAL DEFAULT 0,
    process_duration_seconds REAL DEFAULT 0,
    organize_duration_seconds REAL DEFAULT 0,
    error_summary TEXT,
    notes TEXT,
    -- new in version 2
    source_device TEXT,
    source_volume_label TEXT,
    source_volume_serial TEXT,
    review_before_archive INTEGER CHECK (review_before_archive IS NULL OR review_before_archive IN (0, 1)),
    originals_mode TEXT CHECK (originals_mode IS NULL OR originals_mode IN ('copy', 'move')),
    import_speed TEXT CHECK (import_speed IS NULL OR import_speed IN ('background', 'normal', 'full', 'overnight')),
    skip_videos INTEGER CHECK (skip_videos IS NULL OR skip_videos IN (0, 1)),
    originals_deleted INTEGER NOT NULL DEFAULT 0,
    job_id INTEGER REFERENCES Jobs(id)
);
CREATE INDEX idx_session_start ON ImportSession(start_timestamp);
CREATE INDEX idx_session_status ON ImportSession(status);

-- ImportStaging: new. One row per file found by an import, every copy included.
-- status: Unpaired (sidecar with no photo), Skipped (not a type the app reads),
--   Filtered (failed the photo filter), Staged (read and hashed, being
--   processed), NotKept (another copy of its group was kept), Queued (waiting
--   for the operator, review on), Approved, Archived, Rejected (sent to the
--   delete vault) [D-02].
CREATE TABLE ImportStaging (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL REFERENCES ImportSession(session_id),
    source_path TEXT NOT NULL,             -- history only: the full path as read
    source_root_id INTEGER REFERENCES StorageRoots(id),  -- the source root the file was found in [CC-002]
    source_relative_path TEXT,             -- its place within that root, forward slashes [CC-002]
    original_filename TEXT NOT NULL,
    media_kind TEXT CHECK (media_kind IS NULL OR media_kind IN ('photo', 'video')),
    file_size INTEGER,
    os_created TEXT,
    os_modified TEXT,
    file_hash TEXT,
    content_hash TEXT,
    perceptual_hash INTEGER,
    group_key TEXT,
    photo_id INTEGER REFERENCES PhotoIds(photo_id),  -- set when the copy group is formed [D-01]
    is_kept INTEGER NOT NULL DEFAULT 0 CHECK (is_kept IN (0, 1)),
    keep_reason TEXT CHECK (keep_reason IS NULL OR keep_reason IN ('best_own_date', 'most_metadata', 'only_copy', 'operator')),
    own_date_score INTEGER CHECK (own_date_score IS NULL OR own_date_score BETWEEN 0 AND 100),
    suggested_date TEXT,
    date_precision TEXT CHECK (date_precision IS NULL OR date_precision IN ('year', 'month', 'day', 'time')),
    date_is_limit INTEGER NOT NULL DEFAULT 0 CHECK (date_is_limit IN (0, 1)),  -- the suggestion reads "before <date>" [D-14]
    date_from_copy INTEGER NOT NULL DEFAULT 0 CHECK (date_from_copy IN (0, 1)),
    date_score INTEGER CHECK (date_score IS NULL OR date_score BETWEEN 0 AND 100),
    date_level INTEGER CHECK (date_level IS NULL OR date_level BETWEEN 1 AND 5),
    conflicts INTEGER NOT NULL DEFAULT 0,  -- number of conflicting date sources
    sidecar_conflict INTEGER NOT NULL DEFAULT 0 CHECK (sidecar_conflict IN (0, 1)),
    read_error TEXT,                       -- ExifTool could not read the file
    staging_root_id INTEGER REFERENCES StorageRoots(id),  -- review on: where the waiting copy is
    staging_relative_path TEXT,
    move_verified INTEGER NOT NULL DEFAULT 0 CHECK (move_verified IN (0, 1)),  -- Move: archive copy read back and matched
    original_deleted INTEGER NOT NULL DEFAULT 0 CHECK (original_deleted IN (0, 1)),
    status TEXT NOT NULL CHECK (status IN ('Unpaired', 'Skipped', 'Filtered', 'Staged', 'NotKept',
                                            'Queued', 'Approved', 'Archived', 'Rejected')),
    status_timestamp TEXT NOT NULL,
    step TEXT NOT NULL DEFAULT 'found' CHECK (step IN ('found', 'read', 'filtered', 'hashed', 'grouped', 'scored',
                                                        'chosen', 'merged', 'filed', 'failed')),  -- last import step done [CC-001]
    problem TEXT                           -- why a step failed for this file [CC-001]
);
CREATE INDEX idx_staging_session_step ON ImportStaging(session_id, step);
CREATE INDEX idx_staging_session_status ON ImportStaging(session_id, status);
CREATE INDEX idx_staging_group ON ImportStaging(group_key);
CREATE INDEX idx_staging_hash ON ImportStaging(file_hash);
CREATE INDEX idx_staging_content ON ImportStaging(content_hash);
CREATE INDEX idx_staging_photo ON ImportStaging(photo_id);
CREATE INDEX idx_staging_queued ON ImportStaging(status) WHERE status = 'Queued';
CREATE INDEX idx_staging_folder ON ImportStaging(replace(source_path, '\', '/'));  -- a folder's files (C3) [schema 4]

-- Sidecars: new [D-17]. Every sidecar absorbed with its pairing strength, including each
-- version written on export or read on check-in. Sidecars are never written into the archive.
-- [CC-058, reversing CC-006's archive copies] Up to core.shared.sidecars.INLINE_LIMIT bytes the
-- whole sidecar is in content and dropped is NULL. A larger one keeps only its metadata parts
-- in content (an .AAE, Adjustments.plist or .xmp, byte for byte; for a zip such as Mylio's .myb,
-- a zip of just those parts), or NULL when it has none, and dropped says what was not kept
-- ("3 pictures, 8.8 MB, not kept"): images in a sidecar are never stored. sha256 and size
-- describe the sidecar as found. root_id + relative_path: where an original sidecar was found
-- (its source), never the archive; NULL once nothing is left to read there.
CREATE TABLE Sidecars (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT REFERENCES ImportSession(session_id),
    staging_id INTEGER REFERENCES ImportStaging(id),
    photo_id INTEGER REFERENCES PhotoIds(photo_id),
    source_path TEXT NOT NULL,             -- history only
    kind TEXT NOT NULL CHECK (kind IN ('xmp', 'aae', 'dop', 'cos', 'on1', 'pp3', 'takeout_json',
                                        'picasa_ini', 'myb', 'iphone_render', 'other')),  -- iphone_render: Apple's
                                                                    -- IMG_E1234.* beside IMG_1234.* [CC-058]
    link_strength TEXT NOT NULL CHECK (link_strength IN ('locked', 'probable', 'weak', 'none')),
    is_stale INTEGER NOT NULL DEFAULT 0 CHECK (is_stale IN (0, 1)),
    version_kind TEXT NOT NULL DEFAULT 'original' CHECK (version_kind IN ('original', 'exported', 'checked_in')),
    content BLOB,                          -- the sidecar, or what was kept of it (see dropped) [CC-058]
    sha256 TEXT NOT NULL,
    size INTEGER NOT NULL,
    read_timestamp TEXT NOT NULL,
    root_id INTEGER REFERENCES StorageRoots(id),   -- where it was found, never the archive [CC-058]
    relative_path TEXT,
    dropped TEXT,                          -- what was not kept of a large sidecar [CC-058, schema 6]
    CHECK (content IS NOT NULL OR dropped IS NOT NULL OR (root_id IS NOT NULL AND relative_path IS NOT NULL))
);
CREATE INDEX idx_sidecars_photo ON Sidecars(photo_id);
CREATE INDEX idx_sidecars_staging ON Sidecars(staging_id);

-- MetadataEvidence: new. Every tag value read, verbatim. Written once, never changed.
CREATE TABLE MetadataEvidence (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL REFERENCES ImportSession(session_id),
    staging_id INTEGER REFERENCES ImportStaging(id),
    photo_id INTEGER REFERENCES PhotoIds(photo_id),
    source_path TEXT NOT NULL,             -- history only
    file_hash TEXT,                        -- filled at step 4
    origin TEXT NOT NULL CHECK (origin IN ('file', 'sidecar', 'filename', 'folder', 'os')),
    sidecar_id INTEGER REFERENCES Sidecars(id),
    sidecar_path TEXT,
    tag_group TEXT,
    tag_name TEXT NOT NULL,
    value TEXT,                            -- NULL only for binary values
    binary_length INTEGER,                 -- binary values: length and hash only
    binary_sha256 TEXT,
    read_timestamp TEXT NOT NULL,
    CHECK (value IS NOT NULL OR binary_sha256 IS NOT NULL)
);
CREATE INDEX idx_evidence_source ON MetadataEvidence(source_path);
CREATE INDEX idx_evidence_hash ON MetadataEvidence(file_hash);
CREATE INDEX idx_evidence_tag ON MetadataEvidence(tag_name);
CREATE INDEX idx_evidence_photo_tag ON MetadataEvidence(photo_id, tag_name);
CREATE INDEX idx_evidence_session ON MetadataEvidence(session_id);
CREATE INDEX idx_evidence_staging ON MetadataEvidence(staging_id);  -- one file's evidence [schema 4]

-- EventClues: new. Folder words, keywords, XMP events and album names per file.
CREATE TABLE EventClues (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    staging_id INTEGER REFERENCES ImportStaging(id),
    photo_id INTEGER REFERENCES PhotoIds(photo_id),
    source_path TEXT NOT NULL,             -- history only
    file_hash TEXT,
    clue_type TEXT NOT NULL CHECK (clue_type IN ('folder_word', 'keyword', 'xmp_event', 'album', 'picasa_event')),
    value TEXT NOT NULL,
    origin TEXT CHECK (origin IS NULL OR origin IN ('file', 'sidecar', 'filename', 'folder', 'os'))
);
CREATE INDEX idx_clues_photo ON EventClues(photo_id);
CREATE INDEX idx_clues_type_value ON EventClues(clue_type, value);
CREATE INDEX idx_clues_staging ON EventClues(staging_id);  -- one file's clues [schema 4]

-- DateEvidence: new. Each date found for a photo, its source and points.
-- Recalculated when the rules change; rules_version says which rules made it.
CREATE TABLE DateEvidence (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    photo_id INTEGER NOT NULL REFERENCES PhotoIds(photo_id),
    group_key TEXT,
    staging_id INTEGER REFERENCES ImportStaging(id),
    source_path TEXT,                      -- history only: which copy supplied it
    family TEXT NOT NULL CHECK (family IN ('camera', 'iptc', 'xmp', 'video', 'gps', 'sidecar', 'filename',
                                            'folder', 'neighbours', 'os', 'operator')),
    source_label TEXT,
    writer TEXT CHECK (writer IS NULL OR writer IN ('camera', 'typed', 'tool')),
    date_value TEXT NOT NULL,
    precision TEXT NOT NULL CHECK (precision IN ('year', 'month', 'day', 'time')),
    role TEXT NOT NULL DEFAULT 'candidate' CHECK (role IN ('candidate', 'limit', 'ignored')),  -- [D-14]
    from_copy INTEGER NOT NULL DEFAULT 0 CHECK (from_copy IN (0, 1)),
    standalone_value INTEGER,
    points REAL,
    is_conflict INTEGER NOT NULL DEFAULT 0 CHECK (is_conflict IN (0, 1)),
    note TEXT,
    rules_version INTEGER NOT NULL
);
CREATE INDEX idx_dateevidence_photo ON DateEvidence(photo_id, rules_version);
CREATE INDEX idx_dateevidence_group ON DateEvidence(group_key);

-- FolderReliability: new. Per original folder: how often its date matches the
-- photos' own reliable dates. One row per folder, recalculated in place.
CREATE TABLE FolderReliability (
    folder_path TEXT PRIMARY KEY,          -- same form as PhotoFolders.folder_path
    matching_refs INTEGER NOT NULL DEFAULT 0,
    dated_refs INTEGER NOT NULL DEFAULT 0,
    reliability REAL NOT NULL DEFAULT 0.5, -- (matching + 1) / (dated + 2)
    rules_version INTEGER NOT NULL,
    computed_timestamp TEXT NOT NULL
);

-- DuplicateMapping: carried as is.
CREATE TABLE DuplicateMapping (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    original_hash TEXT NOT NULL,
    original_path TEXT NOT NULL,
    duplicate_source_path TEXT NOT NULL,
    first_seen_session TEXT NOT NULL,
    first_seen_timestamp TEXT NOT NULL,
    times_seen INTEGER DEFAULT 1,
    last_seen_session TEXT,
    last_seen_timestamp TEXT,
    UNIQUE(original_hash, duplicate_source_path),
    FOREIGN KEY (first_seen_session) REFERENCES ImportSession(session_id)
);
CREATE INDEX idx_dupmap_duplicate_path ON DuplicateMapping(duplicate_source_path);
CREATE INDEX idx_dupmap_original ON DuplicateMapping(original_hash);

-- FileProcessingLog: carried. operation new value: kept_by_camera.
-- partial_hash stays as a column so migrated rows keep their history.
CREATE TABLE FileProcessingLog (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    source_path TEXT NOT NULL,
    destination_path TEXT,
    file_hash TEXT,
    partial_hash TEXT,
    content_hash TEXT,
    operation TEXT NOT NULL,
    status TEXT NOT NULL,
    file_size INTEGER,
    creation_date TEXT,
    date_source TEXT,
    date_reliable INTEGER,
    source_hash_verified INTEGER DEFAULT 0,
    destination_hash_verified INTEGER DEFAULT 0,
    hash_verification_status TEXT,
    process_timestamp TEXT NOT NULL,
    duration_ms INTEGER,
    error_code TEXT,
    error_message TEXT,
    error_traceback TEXT,
    duplicate_of_hash TEXT,
    content_duplicate_of_hash TEXT,
    video_content_duplicate_of_hash TEXT,
    filter_reason TEXT,
    filter_details TEXT,
    album_name TEXT,
    album_path TEXT,
    sub_album_name TEXT,
    FOREIGN KEY (session_id) REFERENCES ImportSession(session_id) ON DELETE CASCADE
);
CREATE INDEX idx_filelog_hash ON FileProcessingLog(file_hash);
CREATE INDEX idx_filelog_operation ON FileProcessingLog(operation);
CREATE INDEX idx_filelog_session ON FileProcessingLog(session_id);
CREATE INDEX idx_filelog_session_timestamp ON FileProcessingLog(session_id, process_timestamp);
CREATE INDEX idx_filelog_status ON FileProcessingLog(status);
CREATE INDEX idx_filelog_timestamp ON FileProcessingLog(process_timestamp);

-- MetadataUpgradeHistory: carried as is. archive_path and prior_revision_path are history only.
CREATE TABLE MetadataUpgradeHistory (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    upgrade_timestamp TEXT NOT NULL,
    session_id TEXT,
    original_file_hash TEXT NOT NULL,
    incoming_file_hash TEXT NOT NULL,
    original_date_source TEXT,
    original_metadata_score INTEGER,
    incoming_date_source TEXT,
    incoming_metadata_score INTEGER,
    original_date TEXT,
    incoming_date TEXT,
    archive_path TEXT NOT NULL,
    prior_revision_path TEXT NOT NULL,
    date_changed INTEGER DEFAULT 0,
    FOREIGN KEY (original_file_hash) REFERENCES UniquePhotos(file_hash)
);
CREATE INDEX idx_metadata_upgrade_original_hash ON MetadataUpgradeHistory(original_file_hash);
CREATE INDEX idx_metadata_upgrade_session ON MetadataUpgradeHistory(session_id);
CREATE INDEX idx_metadata_upgrade_timestamp ON MetadataUpgradeHistory(upgrade_timestamp);

-- MetadataResolutions: new. Each metadata merge decision, automatic or by the operator.
CREATE TABLE MetadataResolutions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    photo_id INTEGER NOT NULL REFERENCES PhotoIds(photo_id),
    field TEXT NOT NULL,
    value_taken TEXT,                      -- JSON
    source_kind TEXT NOT NULL CHECK (source_kind IN ('file', 'sidecar', 'operator')),
    source_staging_id INTEGER REFERENCES ImportStaging(id),
    source_file_hash TEXT,
    sidecar_id INTEGER REFERENCES Sidecars(id),
    rule TEXT NOT NULL CHECK (rule IN ('fill_blank', 'same_value', 'longer_text', 'larger_set',
                                        'favourite_any_copy', 'more_precise_gps', 'housekeeping_ignored',
                                        'kept_photo_wins', 'operator')),
    decided_timestamp TEXT NOT NULL
);
CREATE INDEX idx_resolutions_photo_field ON MetadataResolutions(photo_id, field);

-- SimilarGroups and SimilarGroupMembers: new. Similar photos and same-picture
-- duplicates waiting for the operator [D-18].
CREATE TABLE SimilarGroups (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL CHECK (kind IN ('similar', 'duplicate')),
    session_id TEXT REFERENCES ImportSession(session_id),
    pick_photo_id INTEGER REFERENCES PhotoIds(photo_id),  -- suggestion only, never chosen for the operator
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'settled', 'kept_all')),
    created_timestamp TEXT NOT NULL,
    settled_timestamp TEXT,
    made_with TEXT  -- JSON: the settings the group was made with {"time_window_seconds", "threshold_bits"}; NULL before schema 11 (CC-093)
);
CREATE INDEX idx_similar_status ON SimilarGroups(kind, status);
CREATE TABLE SimilarGroupMembers (
    group_id INTEGER NOT NULL REFERENCES SimilarGroups(id) ON DELETE CASCADE,
    photo_id INTEGER NOT NULL REFERENCES PhotoIds(photo_id),
    closeness_bits INTEGER NOT NULL DEFAULT 0,  -- Hamming distance to the pick
    decision TEXT CHECK (decision IS NULL OR decision IN ('keep', 'reject', 'linked_edit', 'separate')),
    PRIMARY KEY (group_id, photo_id)
);
CREATE INDEX idx_similar_members_photo ON SimilarGroupMembers(photo_id);

-- SimilarCorrections: new in schema 11 (CC-093). Each correction the owner made to a similar or
-- same-picture group, with the numbers that made the two photos look alike, kept for 4.0 learning.
-- Nothing reads it in 3.0; rows are never changed.
CREATE TABLE SimilarCorrections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    group_id INTEGER NOT NULL,            -- no link: the log outlives the group
    group_kind TEXT NOT NULL,             -- similar or duplicate
    action TEXT NOT NULL CHECK (action IN ('take_out', 'add', 'keep_all', 'pick_change', 'separate', 'linked_edit')),
    photo_id INTEGER NOT NULL,            -- the photo the owner moved or chose
    other_photo_id INTEGER,               -- the photo it is measured against (the suggested pick)
    seconds_apart REAL,
    phash_distance INTEGER,
    metres_apart REAL,                    -- only when both have an approved position with coordinates
    same_camera INTEGER CHECK (same_camera IS NULL OR same_camera IN (0, 1)),
    camera TEXT,
    other_camera TEXT,
    media_kind TEXT,
    other_media_kind TEXT,
    made_with TEXT,                       -- JSON: the group's settings when made (NULL if made before schema 11)
    settings_now TEXT NOT NULL,           -- JSON: the similar settings when the owner corrected it
    request_id TEXT,
    created_timestamp TEXT NOT NULL
);
CREATE INDEX idx_similar_corrections_group ON SimilarCorrections(group_id);

-- Auto-import watcher tables: carried as is. Today they sit in a separate file
-- (.autoimport_state.db); version 2 keeps them in the one database [D-19].
CREATE TABLE ProcessedFiles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    file_path TEXT NOT NULL UNIQUE,
    file_size INTEGER,
    file_mtime REAL,
    first_seen TEXT,
    processed_at TEXT,
    status TEXT,
    result_hash TEXT,
    error_message TEXT,
    watch_directory TEXT
);
CREATE INDEX idx_processed_path ON ProcessedFiles(file_path);
CREATE TABLE ImportRuns (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT UNIQUE,
    start_time TEXT,
    end_time TEXT,
    files_scanned INTEGER,
    files_imported INTEGER,
    files_duplicate INTEGER,
    files_filtered INTEGER,
    files_failed INTEGER,
    report_sent INTEGER DEFAULT 0
);

-- SourceDirectories: carried. path replaced by a storage root (change 4).
CREATE TABLE SourceDirectories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    root_id INTEGER NOT NULL UNIQUE REFERENCES StorageRoots(id),
    order_index INTEGER NOT NULL,
    added_date TEXT NOT NULL,
    last_scanned TEXT,
    enabled INTEGER DEFAULT 1,
    album_id INTEGER,
    enable_sub_albums INTEGER DEFAULT 0,
    owner_id INTEGER NOT NULL DEFAULT 1 REFERENCES People(person_id),  -- whose photos the source holds (CC-004, D-39)
    FOREIGN KEY (album_id) REFERENCES Albums(id) ON DELETE SET NULL
);

-- SourceDirectorySubAlbums: carried as is.
CREATE TABLE SourceDirectorySubAlbums (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_directory_id INTEGER NOT NULL,
    parent_album_id INTEGER NOT NULL,
    sub_album_id INTEGER NOT NULL,
    relative_subdir_path TEXT NOT NULL,
    created_timestamp TEXT NOT NULL,
    FOREIGN KEY (source_directory_id) REFERENCES SourceDirectories(id) ON DELETE CASCADE,
    FOREIGN KEY (parent_album_id) REFERENCES Albums(id) ON DELETE CASCADE,
    FOREIGN KEY (sub_album_id) REFERENCES Albums(id) ON DELETE CASCADE,
    UNIQUE(source_directory_id, relative_subdir_path)
);
CREATE INDEX idx_subalbums_parent_album ON SourceDirectorySubAlbums(parent_album_id);
CREATE INDEX idx_subalbums_source_dir ON SourceDirectorySubAlbums(source_directory_id);

-- WatchedFolders: new [CC-077, schema 10]. The folders the operator chose under Utilities › Watched folders,
-- each an import source (root_id), with its own settings. An import source is looked at again only when it is
-- here (or ticked in the Import window): sources imported before schema 10 are not watched.
CREATE TABLE WatchedFolders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    root_id INTEGER NOT NULL UNIQUE REFERENCES StorageRoots(id),
    album_mode TEXT NOT NULL DEFAULT 'none' CHECK (album_mode IN ('none', 'album', 'folder_tree')),
    album_id INTEGER REFERENCES Albums(id) ON DELETE SET NULL,   -- 'album': the album picked; 'folder_tree': one
                                                                -- with the folder's name it adds to (D-23)
    originals TEXT NOT NULL DEFAULT 'copy' CHECK (originals IN ('copy', 'move')),
    review_first INTEGER NOT NULL DEFAULT 1,                    -- 1: new photos wait for approval
    run_when TEXT NOT NULL DEFAULT 'schedule' CHECK (run_when IN ('schedule', 'manual')),
    enabled INTEGER NOT NULL DEFAULT 1,                         -- 0: paused, settings kept
    added_timestamp TEXT NOT NULL,
    last_run_timestamp TEXT,
    last_run_words TEXT                                         -- the last run's result in plain words
);

-- =========================================================================
-- 4. Dates and review
-- =========================================================================

-- UnreliableDates: carried; still the date review queue. archive_path dropped
-- (change 5); original_archive_path now relative to root_id (change 6).
-- flag_reason new values: date_level_2 .. date_level_5, before_1900, spot_check.
-- review_status tracks the review only, never where the file is [D-02]:
--   Pending, Corrected, Reorganized (as today), Approved, NoDate, Archived
--   (review closed and the file filed under its final date).
CREATE TABLE UnreliableDates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    file_hash TEXT NOT NULL,
    source_path TEXT NOT NULL,             -- history only
    original_archive_path TEXT,
    original_date TEXT,
    date_source TEXT,
    flag_reason TEXT,
    corrected_date TEXT,
    correction_timestamp TEXT,
    needs_reorganization INTEGER DEFAULT 0,
    relative_archive_path TEXT,
    -- new in version 2
    photo_id INTEGER REFERENCES PhotoIds(photo_id),
    root_id INTEGER REFERENCES StorageRoots(id),
    date_score INTEGER CHECK (date_score IS NULL OR date_score BETWEEN 0 AND 100),
    date_level INTEGER CHECK (date_level IS NULL OR date_level BETWEEN 1 AND 5),
    suggested_date TEXT,
    suggested_precision TEXT CHECK (suggested_precision IS NULL OR suggested_precision IN ('year', 'month', 'day', 'time')),
    suggested_is_limit INTEGER NOT NULL DEFAULT 0 CHECK (suggested_is_limit IN (0, 1)),
    review_status TEXT NOT NULL DEFAULT 'Pending'
        CHECK (review_status IN ('Pending', 'Corrected', 'Reorganized', 'Approved', 'NoDate', 'Archived')),
    FOREIGN KEY (file_hash) REFERENCES UniquePhotos(file_hash)
);
CREATE INDEX idx_unreliable_hash ON UnreliableDates(file_hash);
CREATE INDEX idx_unreliable_needs_reorg ON UnreliableDates(needs_reorganization);
CREATE INDEX idx_unreliable_photo ON UnreliableDates(photo_id);
CREATE INDEX idx_unreliable_review ON UnreliableDates(review_status, date_level, date_score);
CREATE INDEX idx_unreliable_flag ON UnreliableDates(flag_reason);

-- Holidays and HolidayDates: new. The operator's holiday calendar.
CREATE TABLE Holidays (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    source TEXT NOT NULL CHECK (source IN ('library', 'custom', 'personal')),
    library_key TEXT,
    country TEXT,
    category TEXT CHECK (category IS NULL OR category IN ('public', 'religious', 'optional')),
    religion TEXT,
    days_before INTEGER NOT NULL DEFAULT 0,
    days_after INTEGER NOT NULL DEFAULT 0,
    start_time TEXT,                       -- 'HH:MM'; NULL = whole day
    name_template TEXT NOT NULL DEFAULT '{name} {year}',
    default_keywords TEXT NOT NULL DEFAULT '[]',
    enabled INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
    month INTEGER CHECK (month IS NULL OR month BETWEEN 1 AND 12),   -- personal holidays (birthdays, anniversaries) [D-33]
    day INTEGER CHECK (day IS NULL OR day BETWEEN 1 AND 31),
    since_year INTEGER
);
CREATE UNIQUE INDEX idx_holidays_library ON Holidays(library_key) WHERE source = 'library';
CREATE INDEX idx_holidays_name ON Holidays(name);
CREATE TABLE HolidayDates (
    holiday_id INTEGER NOT NULL REFERENCES Holidays(id) ON DELETE CASCADE,
    year INTEGER NOT NULL,
    start_datetime TEXT NOT NULL,          -- camera local time
    end_datetime TEXT NOT NULL,
    PRIMARY KEY (holiday_id, year)
);
CREATE INDEX idx_holidaydates_window ON HolidayDates(start_datetime, end_datetime);

-- =========================================================================
-- 5. Ratings, tags, flags and writing to files
-- =========================================================================

-- PhotoTags: new. Tags (keywords) per photo. Removal keeps the row until the
-- removal has been written to the file.
CREATE TABLE PhotoTags (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    photo_id INTEGER NOT NULL REFERENCES PhotoIds(photo_id),
    tag TEXT NOT NULL,
    tag_path TEXT NOT NULL,                -- full hierarchy, '|' between levels; equals tag for a flat tag
    origin TEXT NOT NULL CHECK (origin IN ('operator', 'imported', 'album')),
    album_id INTEGER REFERENCES Albums(id) ON DELETE SET NULL,
    added_timestamp TEXT NOT NULL,
    removed_timestamp TEXT,
    written_to_file INTEGER NOT NULL DEFAULT 0 CHECK (written_to_file IN (0, 1))
);
CREATE UNIQUE INDEX idx_tags_photo_path ON PhotoTags(photo_id, tag_path) WHERE removed_timestamp IS NULL;
CREATE INDEX idx_tags_tag ON PhotoTags(tag);
CREATE INDEX idx_tags_path ON PhotoTags(tag_path);
CREATE INDEX idx_tags_album ON PhotoTags(album_id);
CREATE INDEX idx_tags_pending ON PhotoTags(photo_id) WHERE written_to_file = 0;

-- PhotoMarks: new (the spec's table name; contracts say "rating" and "colour label").
CREATE TABLE PhotoMarks (
    photo_id INTEGER PRIMARY KEY REFERENCES PhotoIds(photo_id),
    rating INTEGER NOT NULL DEFAULT 0 CHECK (rating BETWEEN 0 AND 5),  -- 0 = no stars
    color_label TEXT CHECK (color_label IS NULL OR color_label IN ('Red', 'Yellow', 'Green', 'Blue', 'Purple')),
    origin TEXT NOT NULL DEFAULT 'operator' CHECK (origin IN ('operator', 'imported')),
    changed_timestamp TEXT NOT NULL,
    written_to_file INTEGER NOT NULL DEFAULT 0 CHECK (written_to_file IN (0, 1))
);
CREATE INDEX idx_marks_rating ON PhotoMarks(rating);
CREATE INDEX idx_marks_label ON PhotoMarks(color_label);
CREATE INDEX idx_marks_pending ON PhotoMarks(photo_id) WHERE written_to_file = 0;

-- TriageActions: carried. Holds favourite, red X ('delete') and fix date.
-- action_type values as today: 'delete', 'favorite', 'date_correction'.
-- New columns link by photo ID and record where a favourite came from.
-- file_hash is NULL for a photo still waiting for approval (CC-004 item 16):
-- such a photo has a photo_id but no UniquePhotos row yet.
CREATE TABLE TriageActions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    file_hash TEXT,
    action_type TEXT NOT NULL,
    marked_timestamp TEXT NOT NULL,
    unmarked_timestamp TEXT,               -- NULL while set
    notes TEXT,
    photo_id INTEGER REFERENCES PhotoIds(photo_id),
    origin TEXT NOT NULL DEFAULT 'operator' CHECK (origin IN ('operator', 'imported')),
    FOREIGN KEY (file_hash) REFERENCES UniquePhotos(file_hash)
);
CREATE INDEX idx_triage_action_type ON TriageActions(action_type);
CREATE INDEX idx_triage_active ON TriageActions(unmarked_timestamp);
CREATE INDEX idx_triage_file_hash ON TriageActions(file_hash);
CREATE INDEX idx_triage_photo_active ON TriageActions(photo_id, action_type) WHERE unmarked_timestamp IS NULL;

-- FavoritesArchive: not carried [D-19]. An exported filter album replaces it.

-- MarkWriteJobs: new (the spec's name). One row per write-to-files run; its
-- progress and state live in Jobs.
CREATE TABLE MarkWriteJobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER NOT NULL REFERENCES Jobs(id),
    started TEXT,
    finished TEXT,
    scope TEXT NOT NULL,                   -- JSON: {"pending": true} | {"photo_ids": [...]} | {"filter_id": n}
    files_total INTEGER NOT NULL DEFAULT 0,
    files_written INTEGER NOT NULL DEFAULT 0,
    errors INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL                   -- copy of the job state when it finished
);

-- FileRenameHistory: carried as is. Renames are also in the ChangeLog.
CREATE TABLE FileRenameHistory (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    file_hash TEXT NOT NULL,
    original_filename TEXT NOT NULL,
    renamed_filename TEXT NOT NULL,
    rename_timestamp TEXT NOT NULL,
    FOREIGN KEY (file_hash) REFERENCES UniquePhotos(file_hash)
);

-- =========================================================================
-- 6. Filters, albums and the viewer
-- =========================================================================

-- SavedQueries: carried ("saved filters" on screen). query_json gains new keys
-- (core.filters owns the shape). owner_id added for version 3 [D-11].
CREATE TABLE SavedQueries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE,  -- case ignored (operator, phase 1 review)
    description TEXT,
    query_json TEXT NOT NULL,
    is_favorite INTEGER DEFAULT 0,
    is_system INTEGER DEFAULT 0,
    created_date TEXT NOT NULL,
    last_used_date TEXT,
    use_count INTEGER DEFAULT 0,
    owner_id INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX idx_saved_queries_favorite ON SavedQueries(is_favorite);
CREATE INDEX idx_saved_queries_name ON SavedQueries(name);

-- Albums: carried. storage_location replaced by a storage root (change 4).
-- The tree (parent_id) and everything else below "new" is new in version 2.
CREATE TABLE Albums (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    album_name TEXT NOT NULL UNIQUE COLLATE NOCASE,  -- unique across the archive, case ignored [D-23]
    album_description TEXT,
    storage_root_id INTEGER REFERENCES StorageRoots(id),
    created_timestamp TEXT NOT NULL,
    updated_timestamp TEXT,
    photo_count INTEGER DEFAULT 0,
    total_size_bytes INTEGER DEFAULT 0,
    sync_deletions INTEGER DEFAULT 1,
    is_active INTEGER DEFAULT 1,
    sort_order INTEGER DEFAULT 0,
    -- new in version 2
    parent_id INTEGER REFERENCES Albums(id),
    owner_id INTEGER NOT NULL DEFAULT 1,
    membership TEXT NOT NULL DEFAULT 'hand_picked' CHECK (membership IN ('hand_picked', 'filter')),  -- filter: a smart album [CC-018]
    rules_json TEXT,                       -- a smart album's own rules: a C8 Filter as JSON [CC-018]
    shared_with TEXT NOT NULL DEFAULT '[]',  -- who can see it besides the operator: person IDs as JSON [CC-019]
    group_by TEXT,                         -- JSON list, up to 3 grouping levels
    is_folder_tree INTEGER NOT NULL DEFAULT 0 CHECK (is_folder_tree IN (0, 1)),
    holiday_key TEXT,                      -- re-run key of 'Create albums for selected groups' (holiday and year, or the group) [D-33]
    write_tags INTEGER NOT NULL DEFAULT 1 CHECK (write_tags IN (0, 1)),
    suggest_filter_id INTEGER REFERENCES SavedQueries(id),
    is_protected INTEGER NOT NULL DEFAULT 0 CHECK (is_protected IN (0, 1)),
    is_pinned INTEGER NOT NULL DEFAULT 0 CHECK (is_pinned IN (0, 1)),
    sort_json TEXT,
    tag_mode TEXT NOT NULL DEFAULT 'album_path' CHECK (tag_mode IN ('album_path', 'custom')),
    tag_path TEXT,
    export_enabled INTEGER NOT NULL DEFAULT 0 CHECK (export_enabled IN (0, 1)),
    export_shape TEXT NOT NULL DEFAULT 'one_folder' CHECK (export_shape IN ('one_folder', 'tree')),
    target_type TEXT CHECK (target_type IS NULL OR target_type IN ('folder', 'meural', 'google_photos')),
    target_ref TEXT,                       -- folder: the export root's ID; Meural: device; Google Photos: album ID there
    copy_name_mode TEXT NOT NULL DEFAULT 'archive' CHECK (copy_name_mode IN ('archive', 'template')),
    copy_name_template TEXT,
    cached_count INTEGER,
    last_refresh TEXT,
    last_rebuild TEXT,
    cover_photo_id INTEGER REFERENCES PhotoIds(photo_id),  -- the cover chosen (CC-062); NULL, or not in the album now: its first photo
    CHECK (membership <> 'filter' OR rules_json IS NOT NULL)
);
CREATE INDEX idx_albums_active ON Albums(is_active);
CREATE INDEX idx_albums_name ON Albums(album_name);
CREATE INDEX idx_albums_parent ON Albums(parent_id, sort_order);
CREATE INDEX idx_albums_suggest ON Albums(suggest_filter_id);

-- AlbumMembers: new. Members of hand-picked albums that do not export.
CREATE TABLE AlbumMembers (
    album_id INTEGER NOT NULL REFERENCES Albums(id) ON DELETE CASCADE,
    photo_id INTEGER NOT NULL REFERENCES PhotoIds(photo_id),
    position INTEGER,
    added_timestamp TEXT NOT NULL,
    PRIMARY KEY (album_id, photo_id)
);
CREATE INDEX idx_albummembers_photo ON AlbumMembers(photo_id);

-- AlbumPhotos: carried. Members of albums that export, with their copies.
-- album_file_path dropped (change 5); relative_album_path stays.
CREATE TABLE AlbumPhotos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    album_id INTEGER NOT NULL,
    file_hash TEXT NOT NULL,
    added_timestamp TEXT NOT NULL,
    display_order INTEGER DEFAULT 0,       -- now the manual order of hand-picked albums (change 9)
    relative_album_path TEXT,
    photo_id INTEGER REFERENCES PhotoIds(photo_id),
    copied_version TEXT,                   -- file_hash of the revision copied; stale when it differs
    FOREIGN KEY (album_id) REFERENCES Albums(id) ON DELETE CASCADE,
    FOREIGN KEY (file_hash) REFERENCES UniquePhotos(file_hash),
    UNIQUE(album_id, file_hash)
);
CREATE INDEX idx_albumphoto_album ON AlbumPhotos(album_id);
CREATE INDEX idx_albumphoto_album_order ON AlbumPhotos(album_id, display_order);
CREATE INDEX idx_albumphoto_hash ON AlbumPhotos(file_hash);
CREATE INDEX idx_albumphoto_photo ON AlbumPhotos(photo_id);

-- AlbumHistory: new. What happened to each album, kept after the album is deleted.
CREATE TABLE AlbumHistory (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    album_id INTEGER NOT NULL,             -- no foreign key: history outlives the album
    action TEXT NOT NULL CHECK (action IN ('create', 'rename', 'move', 'convert', 'delete', 'merge', 'protect', 'unprotect',
                                           'folders')),  -- folders: a folder-tree album's folders changed [CC-067]
    old_name TEXT,
    new_name TEXT,
    old_parent INTEGER,
    new_parent INTEGER,
    request_id TEXT,
    timestamp TEXT NOT NULL
);
CREATE INDEX idx_albumhistory_album ON AlbumHistory(album_id, timestamp);

-- AlbumFolderPlaces: new [CC-067]. A photo's place in a folder-tree album when the operator moved it there
-- (Move to folder, Rename folder). Only the album's own tree changes: PhotoFolders (where the photo was
-- found at import) is never changed. A photo with no row sits where its original folder puts it.
-- No foreign key to PhotoIds: a photo forgotten by the vault leaves a row that matches nothing.
CREATE TABLE AlbumFolderPlaces (
    album_id INTEGER NOT NULL REFERENCES Albums(id) ON DELETE CASCADE,
    photo_id INTEGER NOT NULL,
    folder TEXT NOT NULL,                  -- below the album's top folder, names joined with '/'; '' is the top itself
    PRIMARY KEY (album_id, photo_id)
);
CREATE INDEX idx_albumfolderplaces_photo ON AlbumFolderPlaces(photo_id);

-- AlbumFolders: new [CC-067]. Folders the operator made in a folder-tree album (New folder here), kept
-- while empty; a folder that holds photos needs no row.
CREATE TABLE AlbumFolders (
    album_id INTEGER NOT NULL REFERENCES Albums(id) ON DELETE CASCADE,
    folder TEXT NOT NULL,                  -- below the album's top folder, names joined with '/'
    PRIMARY KEY (album_id, folder)
);

-- AlbumDrafts: new. Unwritten changes in the album tree editor, applied in order at Write.
CREATE TABLE AlbumDrafts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    draft_id TEXT NOT NULL,
    seq INTEGER NOT NULL,
    change_type TEXT NOT NULL CHECK (change_type IN ('create', 'rename', 'move', 'delete', 'convert',
                                                      'merge', 'set_settings', 'add_photos', 'remove_photos', 'reorder')),
    album_ref TEXT,                        -- an album ID, or 'new:<n>' for an album created in this draft
    payload TEXT NOT NULL DEFAULT '{}',    -- JSON
    created_timestamp TEXT NOT NULL,
    UNIQUE (draft_id, seq)
);

-- AlbumCandidates: new (version 2.5). Albums suggested from time clusters.
CREATE TABLE AlbumCandidates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT,
    start_date TEXT NOT NULL,
    end_date TEXT NOT NULL,
    precision TEXT CHECK (precision IS NULL OR precision IN ('year', 'month', 'day', 'time')),
    parent_candidate_id INTEGER REFERENCES AlbumCandidates(id),
    status TEXT NOT NULL DEFAULT 'Candidate' CHECK (status IN ('Candidate', 'Approved', 'Rejected')),
    score INTEGER CHECK (score IS NULL OR score BETWEEN 0 AND 100),
    rules_version INTEGER NOT NULL,
    album_id INTEGER REFERENCES Albums(id)
);
CREATE INDEX idx_candidates_status ON AlbumCandidates(status);
CREATE TABLE AlbumCandidateMembers (
    candidate_id INTEGER NOT NULL REFERENCES AlbumCandidates(id) ON DELETE CASCADE,
    photo_id INTEGER NOT NULL REFERENCES PhotoIds(photo_id),
    PRIMARY KEY (candidate_id, photo_id)
);

-- ViewerTabs: new. Open tabs, kept between sessions.
CREATE TABLE ViewerTabs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id INTEGER NOT NULL DEFAULT 1,
    title TEXT NOT NULL,
    node_ref TEXT,                         -- sidebar node: 'album:12', 'filter:4', 'folder:<path>', ...
    filter_json TEXT,
    group_by TEXT,
    sort_json TEXT,
    selection TEXT,                        -- JSON list of photo IDs
    scroll_anchor INTEGER,                 -- photo ID at the top of the view
    pinned INTEGER NOT NULL DEFAULT 0 CHECK (pinned IN (0, 1)),
    position INTEGER NOT NULL
);

-- =========================================================================
-- 7. Map and places
-- =========================================================================

-- PhotoGPS: new. Positions per photo. One approved row at most per photo;
-- suggestions and rejected suggestions are kept beside it [D-24].
CREATE TABLE PhotoGPS (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    photo_id INTEGER NOT NULL REFERENCES PhotoIds(photo_id),
    latitude REAL CHECK (latitude IS NULL OR latitude BETWEEN -90 AND 90),
    longitude REAL CHECK (longitude IS NULL OR longitude BETWEEN -180 AND 180),
    altitude REAL,
    gps_datetime TEXT,
    precision TEXT NOT NULL CHECK (precision IN ('exact', 'estimated', 'area', 'operator')),
    status TEXT NOT NULL CHECK (status IN ('suggested', 'approved', 'rejected')),
    method TEXT NOT NULL CHECK (method IN ('camera', 'neighbour', 'track', 'place_name', 'saved_place', 'area', 'operator')),
    based_on_photo_id INTEGER REFERENCES PhotoIds(photo_id),
    saved_place_id INTEGER REFERENCES SavedPlaces(id),  -- [D-33]
    reliability TEXT CHECK (reliability IS NULL OR reliability IN ('high', 'area_only', 'none')),
    reason TEXT,
    country TEXT,
    region TEXT,
    city TEXT,
    created_timestamp TEXT NOT NULL,
    CHECK (precision = 'area' OR (latitude IS NOT NULL AND longitude IS NOT NULL))
);
CREATE UNIQUE INDEX idx_gps_one_approved ON PhotoGPS(photo_id) WHERE status = 'approved';
CREATE INDEX idx_gps_latlon ON PhotoGPS(latitude, longitude);
CREATE INDEX idx_gps_suggested ON PhotoGPS(photo_id) WHERE status = 'suggested';
CREATE INDEX idx_gps_place ON PhotoGPS(country, region, city);
CREATE INDEX idx_gps_photo ON PhotoGPS(photo_id, status);  -- every position of a photo [schema 4]

CREATE TABLE SavedPlaces (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    latitude REAL NOT NULL,
    longitude REAL NOT NULL,
    radius_m REAL NOT NULL DEFAULT 100
);

-- MapAreas: new [D-33]. Map areas downloaded for use without the internet (Settings, Map storage).
CREATE TABLE MapAreas (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    north REAL NOT NULL, south REAL NOT NULL, east REAL NOT NULL, west REAL NOT NULL,
    detail TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'downloading', 'ready', 'failed')),
    size_bytes INTEGER NOT NULL DEFAULT 0,
    job_id INTEGER REFERENCES Jobs(id),
    added_timestamp TEXT NOT NULL
);

-- Tracks: new [D-33]. One imported GPX file or one phone-app recording.
CREATE TABLE Tracks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL CHECK (source IN ('file', 'app')),
    name TEXT NOT NULL,
    point_count INTEGER NOT NULL DEFAULT 0,
    starts TEXT,
    ends TEXT,
    added_timestamp TEXT NOT NULL
);

CREATE TABLE TrackPoints (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    track_id INTEGER REFERENCES Tracks(id) ON DELETE CASCADE,
    source TEXT NOT NULL CHECK (source IN ('file', 'app')),
    source_name TEXT,
    timestamp TEXT NOT NULL,               -- UTC
    latitude REAL NOT NULL,
    longitude REAL NOT NULL,
    accuracy_m REAL
);
CREATE INDEX idx_trackpoints_time ON TrackPoints(timestamp);

-- =========================================================================
-- 8. Export, check-out, delete vault, cloud
-- =========================================================================

CREATE TABLE ExportLog (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    job_id INTEGER REFERENCES Jobs(id),
    photo_id INTEGER NOT NULL REFERENCES PhotoIds(photo_id),
    file_hash TEXT NOT NULL,
    destination_root_id INTEGER REFERENCES StorageRoots(id),
    destination_path TEXT NOT NULL,        -- relative to destination_root_id
    export_mode TEXT NOT NULL CHECK (export_mode IN ('enriched', 'original')),
    sidecar_format TEXT,
    sidecar_document_id TEXT,
    exported_checksum TEXT NOT NULL,
    pixel_hash TEXT                        -- hash of the decoded pixels, to tell a metadata-only change on check-in (CC-004 item 13)
);
CREATE INDEX idx_exportlog_photo ON ExportLog(photo_id);
CREATE INDEX idx_exportlog_checksum ON ExportLog(exported_checksum);

CREATE TABLE CheckOuts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    photo_id INTEGER NOT NULL REFERENCES PhotoIds(photo_id),
    file_hash TEXT NOT NULL,
    export_log_id INTEGER REFERENCES ExportLog(id),
    root_id INTEGER REFERENCES StorageRoots(id),
    relative_path TEXT NOT NULL,
    export_mode TEXT NOT NULL DEFAULT 'enriched' CHECK (export_mode IN ('enriched', 'original')),  -- [D-33]
    checksum_out TEXT NOT NULL,
    checked_out_timestamp TEXT NOT NULL,
    checked_in_timestamp TEXT,
    status TEXT NOT NULL DEFAULT 'Out'
        CHECK (status IN ('Out', 'Returned unchanged', 'Returned changed', 'In review', 'Accepted')),
    outcome TEXT CHECK (outcome IS NULL OR outcome IN ('unchanged', 'metadata_only', 'new_revision', 'rejected')),  -- CC-004 item 13
    returned_checksum TEXT                 -- SHA-256 of the file that came back (CC-004 item 13)
);
CREATE INDEX idx_checkouts_photo ON CheckOuts(photo_id);
CREATE INDEX idx_checkouts_status ON CheckOuts(status);
CREATE INDEX idx_checkouts_checksum ON CheckOuts(checksum_out);

-- CheckOutFields: new (CC-004 item 13). Per check-out, each compared field
-- (date, place, rating, tags, title, caption, ...) as sent, as returned, and
-- whether the archive changed it meanwhile. Values are JSON.
CREATE TABLE CheckOutFields (
    check_out_id INTEGER NOT NULL REFERENCES CheckOuts(id) ON DELETE CASCADE,
    field TEXT NOT NULL,
    sent TEXT,
    returned TEXT,
    conflict INTEGER NOT NULL DEFAULT 0 CHECK (conflict IN (0, 1)),
    PRIMARY KEY (check_out_id, field)
);

-- DeletedFiles: carried. Full-path columns dropped (change 5); purge keeps the
-- row and sets purged_timestamp (change 8). Roots name where each path lives.
CREATE TABLE DeletedFiles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    file_hash TEXT NOT NULL,
    deletion_timestamp TEXT NOT NULL,
    deletion_reason TEXT,
    deleted_by_session TEXT,
    file_size INTEGER,
    creation_date TEXT,
    is_restored INTEGER DEFAULT 0,
    restore_timestamp TEXT,
    relative_archive_path TEXT,
    relative_vault_path TEXT,
    archive_storage_type TEXT,
    -- new in version 2
    photo_id INTEGER REFERENCES PhotoIds(photo_id),
    archive_root_id INTEGER REFERENCES StorageRoots(id),
    vault_root_id INTEGER REFERENCES StorageRoots(id),
    purged_timestamp TEXT,
    FOREIGN KEY (file_hash) REFERENCES UniquePhotos(file_hash)
);
CREATE INDEX idx_deleted_hash ON DeletedFiles(file_hash);
CREATE INDEX idx_deleted_restored ON DeletedFiles(is_restored);
CREATE INDEX idx_deleted_timestamp ON DeletedFiles(deletion_timestamp);
CREATE INDEX idx_deleted_photo ON DeletedFiles(photo_id);

-- PendingOperations: carried as is (crash recovery). Migration requires it empty.
CREATE TABLE PendingOperations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    operation_id TEXT UNIQUE NOT NULL,
    operation_type TEXT NOT NULL,
    source_path TEXT NOT NULL,
    target_path TEXT NOT NULL,
    file_hash TEXT NOT NULL,
    status TEXT NOT NULL,
    created_timestamp TEXT NOT NULL,
    error_message TEXT
);
CREATE INDEX idx_pending_ops_created ON PendingOperations(created_timestamp);
CREATE INDEX idx_pending_ops_status ON PendingOperations(status);

-- QuickBackups: carried as is. backup_path is history only.
CREATE TABLE QuickBackups (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    backup_path TEXT NOT NULL,
    backup_reason TEXT NOT NULL,
    created_timestamp TEXT NOT NULL,
    database_size_bytes INTEGER,
    is_valid INTEGER DEFAULT 1
);
CREATE INDEX idx_quick_backups_created ON QuickBackups(created_timestamp);

-- ThumbnailCache: carried, rebuilt (not migrated). thumbnail_path is relative
-- to this machine's thumbnail cache folder (change 6) [D-09].
CREATE TABLE ThumbnailCache (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    file_hash TEXT NOT NULL,
    thumbnail_path TEXT NOT NULL,
    thumbnail_size INTEGER NOT NULL,
    created_timestamp TEXT NOT NULL,
    last_accessed_timestamp TEXT NOT NULL,
    file_size_bytes INTEGER,
    file_modified_timestamp TEXT NOT NULL DEFAULT '',
    thumbnail_version INTEGER NOT NULL DEFAULT 1,
    machine_id TEXT NOT NULL DEFAULT '',   -- the cache is per machine [CC-002]
    UNIQUE(machine_id, file_hash, thumbnail_size, thumbnail_version)
);
CREATE INDEX idx_thumbnail_cache_accessed ON ThumbnailCache(last_accessed_timestamp);
CREATE INDEX idx_thumbnail_cache_hash ON ThumbnailCache(file_hash);

-- Cloud tables: carried unchanged from database_schema.py (change 2), except
-- CloudUploadQueue.local_path, now relative to root_id (change 6).
CREATE TABLE CloudSyncStatus (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    file_hash TEXT NOT NULL,
    storage_location TEXT NOT NULL,
    cloud_provider TEXT,
    cloud_path TEXT,
    upload_status TEXT DEFAULT 'pending',
    upload_started TEXT,
    upload_completed TEXT,
    cloud_etag TEXT,
    cloud_storage_class TEXT,
    retry_count INTEGER DEFAULT 0,
    last_error TEXT,
    verified_at TEXT,
    FOREIGN KEY (file_hash) REFERENCES UniquePhotos(file_hash),
    UNIQUE (file_hash, storage_location, cloud_provider)
);
CREATE INDEX idx_cloud_sync_hash ON CloudSyncStatus(file_hash);
CREATE INDEX idx_cloud_sync_provider ON CloudSyncStatus(cloud_provider);
CREATE INDEX idx_cloud_sync_status ON CloudSyncStatus(upload_status, storage_location);

CREATE TABLE CloudUploadQueue (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    file_hash TEXT NOT NULL,
    local_path TEXT NOT NULL,
    target_storage TEXT NOT NULL,
    target_path TEXT NOT NULL,
    priority INTEGER DEFAULT 0,
    queued_at TEXT DEFAULT CURRENT_TIMESTAMP,
    attempts INTEGER DEFAULT 0,
    last_attempt TEXT,
    last_error TEXT,
    status TEXT DEFAULT 'queued',
    root_id INTEGER REFERENCES StorageRoots(id),
    FOREIGN KEY (file_hash) REFERENCES UniquePhotos(file_hash)
);
CREATE INDEX idx_upload_queue_hash ON CloudUploadQueue(file_hash);
CREATE INDEX idx_upload_queue_status ON CloudUploadQueue(status, priority);

CREATE TABLE FileLocations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    file_hash TEXT NOT NULL,
    location_type TEXT NOT NULL,
    storage_backend TEXT NOT NULL,
    relative_path TEXT NOT NULL,
    cloud_provider TEXT,
    cloud_bucket TEXT,
    verified_at TEXT,
    FOREIGN KEY (file_hash) REFERENCES UniquePhotos(file_hash),
    UNIQUE (file_hash, location_type, storage_backend)
);
CREATE INDEX idx_file_locations_hash ON FileLocations(file_hash);
CREATE INDEX idx_file_locations_type ON FileLocations(location_type, storage_backend);

-- =========================================================================
-- 9. Jobs, schedules and the change audit
-- =========================================================================

-- Jobs: new. Every piece of long work. A job interrupted by a restart resumes
-- from its checkpoint [D-25].
--   state: queued, running, paused, cancelling, succeeded, failed, cancelled, interrupted
CREATE TABLE Jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    type TEXT NOT NULL,                    -- core.jobs.JOB_TYPES lists the allowed values
    state TEXT NOT NULL DEFAULT 'queued' CHECK (state IN ('queued', 'running', 'paused', 'cancelling',
                                                           'succeeded', 'failed', 'cancelled', 'interrupted')),
    params TEXT NOT NULL DEFAULT '{}',     -- JSON: what the job was asked to do
    checkpoint TEXT,                       -- JSON: where to resume
    progress_done INTEGER NOT NULL DEFAULT 0,
    progress_total INTEGER,
    message TEXT,
    result TEXT,                           -- JSON: {"changed": n, "failed": [{"id":.., "code":.., "reason":..}], ...}
    priority TEXT NOT NULL DEFAULT 'low' CHECK (priority IN ('low', 'normal')),
    user_id INTEGER NOT NULL,
    source TEXT NOT NULL,
    request_id TEXT NOT NULL,
    schedule_id INTEGER REFERENCES Schedules(id),
    created_timestamp TEXT NOT NULL,
    started_timestamp TEXT,
    finished_timestamp TEXT,
    runner_id TEXT                         -- machine_id + process start of the engine running it (CC-004 item 27)
);
CREATE INDEX idx_jobs_state ON Jobs(state);
CREATE INDEX idx_jobs_type_state ON Jobs(type, state);

-- Schedules: new [D-26]. Utilities run by the background service.
CREATE TABLE Schedules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    utility TEXT NOT NULL,
    options TEXT NOT NULL DEFAULT '{}',
    time_of_day TEXT NOT NULL,             -- 'HH:MM' local time
    days TEXT NOT NULL DEFAULT '[0,1,2,3,4,5,6]',  -- JSON, 0 = Monday; ignored when day_of_month is set
    day_of_month INTEGER CHECK (day_of_month IS NULL OR day_of_month BETWEEN 1 AND 31),  -- [D-33]
    enabled INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
    next_run TEXT,
    last_run TEXT,
    last_job_id INTEGER REFERENCES Jobs(id)
);

-- ChangeLog: new. The change audit: every change made through the core, with
-- old and new value, when, who and from where. Only core.audit writes it [D-27].
CREATE TABLE ChangeLog (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    changed_timestamp TEXT NOT NULL,
    user_id INTEGER NOT NULL,
    source TEXT NOT NULL,
    request_id TEXT NOT NULL,              -- one request = one Undo
    job_id INTEGER REFERENCES Jobs(id),
    target_type TEXT NOT NULL CHECK (target_type IN ('photo', 'album', 'saved_filter', 'import_session',
                                                      'storage_root', 'setting', 'holiday', 'place', 'schedule', 'job',
                                                      'person')),  -- person: CC-004
    target_id TEXT NOT NULL,
    field TEXT NOT NULL,
    old_value TEXT,                        -- JSON; NULL when added
    new_value TEXT,                        -- JSON; NULL when removed
    undoes_change_id INTEGER REFERENCES ChangeLog(id)
);
CREATE INDEX idx_changelog_target ON ChangeLog(target_type, target_id, changed_timestamp);
CREATE INDEX idx_changelog_time ON ChangeLog(changed_timestamp);
CREATE INDEX idx_changelog_request ON ChangeLog(request_id);

-- AuditQueue: carried as is (today's queue of audit writes to retry).
CREATE TABLE AuditQueue (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    queue_timestamp TEXT NOT NULL,
    log_type TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    retry_count INTEGER DEFAULT 0,
    last_error TEXT
);
CREATE INDEX idx_audit_queue_retry ON AuditQueue(retry_count, queue_timestamp);

-- AuditRetentionSettings: carried as is (Spec 2 copies it). Version 2 never
-- purges automatically; the values are kept as history [D-27].
CREATE TABLE AuditRetentionSettings (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    retention_mode TEXT DEFAULT 'none',
    retain_session_count INTEGER DEFAULT 50,
    retain_days INTEGER DEFAULT 365,
    auto_cleanup_enabled INTEGER DEFAULT 0,
    last_cleanup_timestamp TEXT,
    preserve_error_logs INTEGER DEFAULT 1,
    preserve_days_for_errors INTEGER DEFAULT 730
);
