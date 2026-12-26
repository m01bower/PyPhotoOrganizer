// Generated from core/*/service.py by `python -m api.typescript`. Do not edit by hand.
/* eslint-disable */

export const API_BASE = "/api/v1";
export const IMAGE_BASE = "/img";
export const VIDEO_BASE = "/video";
export const KEY_HEADER = "X-PyPhoto-Key";

export type ErrorCode = "NOT_FOUND" | "INVALID_INPUT" | "CONFLICT" | "PRECONDITION_FAILED" | "PERMISSION_DENIED" | "BUSY" | "EXTERNAL_FAILED" | "NOT_AVAILABLE";

/** Every failed call answers with this body. INTERNAL_ERROR is a bug in the engine;
 * NOT_BUILT a function whose real code is not written yet. */
export interface ApiError {
  code: ErrorCode | "INTERNAL_ERROR" | "NOT_BUILT";
  message: string;
  details: Record<string, unknown>;
}

export type AddBy = "photos" | "folder" | "tags" | "none";
export type BackupSpeed = "background" | "full";
export type BackupState = "not_set_up" | "never_run" | "running" | "ok" | "problem" | "unreachable" | "refused";
export type CheckInOutcome = "unchanged" | "edit_settings_only" | "metadata_changed" | "pixels_changed" | "conflict";
export type CheckOutStatus = "Out" | "Returned unchanged" | "Returned changed" | "In review" | "Accepted";
export type ClueKind = "tag_or_album" | "gps_nearby" | "folder" | "copies" | "prior_revision";
export type ClueType = "folder_word" | "keyword" | "xmp_event" | "album" | "picasa_event";
export type ColourLabel = "Red" | "Yellow" | "Green" | "Blue" | "Purple";
export type CopyNameMode = "archive" | "template";
export type CopyPlace = "archive" | "vault" | "waiting";
export type CropOrientation = "wide" | "tall";
export type CropShape = "free" | "as_taken" | "square" | "4:3" | "3:2" | "7:5" | "16:9";
export type CropSuggestionKind = "corners" | "border" | "framing";
export type DateFlag = "midnight" | "lone_date" | "batch_stamped_time" | "stale_sidecar" | "sidecar_date_from_modified" | "unset_clock" | "impossible_date" | "outlier";
export type DateSource = "camera" | "iptc" | "xmp" | "video" | "gps" | "sidecar" | "filename" | "folder" | "neighbours" | "os" | "operator";
export type DateUnknown = "before_1900" | "before_1950" | "no_idea";
export type Decision = "keep" | "reject" | "linked_edit" | "separate";
export type DraftChangeType = "create" | "rename" | "move" | "delete" | "convert" | "merge" | "set_settings" | "add_photos" | "remove_photos" | "reorder";
export type DuplicateListKind = "nothing_to_choose" | "needs_operator";
export type EditKind = "quick_fix" | "auto_enhance" | "red_eye" | "straighten" | "crop" | "brightness" | "contrast" | "saturation" | "underwater";
export type EvidenceOrigin = "file" | "sidecar" | "filename" | "folder" | "os";
export type ExportMode = "enriched" | "original";
export type ExportPicture = "edited" | "original";
export type ExportedKind = "exported_copy" | "edited_elsewhere" | "new_version";
export type Feature = "review_before_archive" | "date_names" | "similar_photos" | "map_places" | "holidays" | "ratings_labels" | "tags" | "underwater_fix" | "write_into_files" | "google_photos_export";
export type FileStatus = "Unpaired" | "Skipped" | "Filtered" | "Staged" | "NotKept" | "Queued" | "Approved" | "Archived" | "Rejected";
export type FoundBy = "marker" | "files" | "name";
export type GroupBy = "folder" | "camera_batch" | "tag_or_album" | "import_session" | "duplicate_group" | "time";
export type GroupLevel = "year" | "month" | "day" | "holiday" | "country" | "region" | "city" | "original_folder" | "folder" | "camera" | "import_session" | "album" | "tag" | "rating" | "colour_label" | "date_level" | "issue" | "review_status" | "duplicate_group" | "camera_batch" | "time_cluster";
export type GroupStatus = "open" | "settled" | "kept_all";
export type HistoryAction = "create" | "rename" | "move" | "convert" | "delete" | "merge" | "protect" | "unprotect" | "folders";
export type IPhoneAnswer = "iphone" | "mine";
export type IPhoneHow = "record" | "compared" | "none";
export type ImageSize = "phone" | "small" | "medium" | "large" | "screen" | "full";
export type ImportSpeed = "background" | "normal" | "full";
export type IssueKind = "no_date" | "partial_date" | "dates_disagree" | "sidecar_conflict" | "likely_duplicate" | "similar_stack" | "before_1900" | "places_disagree" | "midnight" | "lone_date" | "batch_stamped_time" | "stale_sidecar" | "sidecar_date_from_modified" | "unset_clock" | "impossible_date" | "outlier" | "metadata_conflict" | "underwater_check" | "iphone_edits" | "small_picture" | "damaged_file";
export type JobState = "queued" | "running" | "paused" | "cancelling" | "succeeded" | "failed" | "cancelled" | "interrupted";
export type JoinWord = "and" | "or";
export type KeepReason = "best_own_date" | "most_metadata" | "only_copy" | "operator";
export type KeepRule = "largest" | "best_quality" | "camera_date" | "most_details" | "preferred_folder" | "sharpest" | "operator";
export type LeftOutWhy = "filtered" | "not_photo" | "video" | "notes" | "big_notes" | "edited_copy" | "folder";
export type LibraryCheck = "files" | "in_files" | "live_photos" | "complete" | "counts";
export type MediaKind = "photo" | "video";
export type Membership = "hand_picked" | "filter";
export type MergeKind = "duplicate_group" | "similar_group" | "sidecar_conflict";
export type Method = "camera" | "neighbour" | "track" | "place_name" | "saved_place" | "area" | "operator";
export type OriginalsMode = "copy" | "move";
export type PhotoStage = "queued" | "archived" | "in_vault";
export type Precision = "year" | "month" | "day" | "time";
export type ProblemKind = "damaged_here" | "damaged_in_backup" | "missing_here" | "changing" | "unreadable" | "disk_not_found" | "folder_unsafe" | "folder_full" | "folder_read_only" | "write_failed" | "backup_old" | "test_restore_failed" | "check_overdue";
export type RefusalKind = "other_library" | "older_database" | "different_database" | "other_computer";
export type Reliability = "high" | "area_only" | "none";
export type ReviewIssue = "dates_disagree" | "clues_only" | "quick_look" | "before_1900" | "nothing_says_when" | "spot_check" | "none";
export type ReviewQueue = "quick_review" | "needs_review" | "problems" | "no_idea" | "before_1900" | "spot_check";
export type ReviewSort = "lowest_score" | "most_reliable_folder";
export type ReviewStatus = "Pending" | "Corrected" | "Reorganized" | "Approved" | "NoDate" | "Archived";
export type RevisionReason = "check_in" | "apply_rotations" | "replace_copy" | "metadata_upgrade" | "edited_version";
export type RootKind = "archive" | "video" | "prior_revision" | "delete_vault" | "album" | "export" | "source" | "backup";
export type RootStatus = "active" | "full" | "retired";
export type RotationKind = "quarter_turns" | "straighten";
export type RuleKind = "date_window" | "duration" | "holidays" | "years" | "gps_area" | "original_folder" | "rating" | "colour_label" | "favourite" | "red_x" | "has_place" | "date_level" | "date_score" | "review_status" | "issue" | "in_album" | "tag" | "camera" | "import_session" | "text" | "owner" | "photo_ids" | "library" | "date_conflict" | "date_flag" | "folder_reliability" | "folder_photos" | "accepted_by" | "status_keyword" | "album_folder";
export type SameStep = "exact" | "normal" | "loose";
export type SessionState = "running" | "paused" | "waiting_for_approval" | "finished" | "failed" | "cancelled" | "interrupted";
export type SetupKind = "archive" | "video" | "prior_revision" | "delete_vault";
export type SidecarKeep = "photo" | "notes_file";
export type SidecarKind = "xmp" | "aae" | "dop" | "cos" | "on1" | "pp3" | "takeout_json" | "picasa_ini" | "myb" | "iphone_render" | "other";
export type SortField = "date_taken" | "date_added" | "file_name" | "rating" | "colour_label" | "date_score" | "file_size" | "original_folder";
export type Source = "screen" | "job" | "import" | "web" | "mcp" | "migration" | "test";
export type SourceKind = "card" | "folder" | "phone";
export type SpecialKind = "delete_vault" | "prior_revision";
export type TableAction = "copy" | "copy_with_photo_ids" | "convert_paths" | "must_be_empty" | "rebuilt" | "dropped";
export type TargetType = "folder" | "meural" | "google_photos";
export type TreeName = "library" | "needs_review" | "archive_folders" | "places" | "original_folders" | "ratings_colours" | "import_sessions";
export type UtilityGroup = "Import" | "Archive maintenance" | "Dates and places" | "Export and backup" | "Advanced";
export type UtilityKey = "import" | "watched_folders" | "import_logs" | "check_archive" | "find_edited_versions" | "find_similar" | "rename_archive_files" | "apply_rotations" | "rebuild_thumbnails" | "purge_audit" | "refresh_filter_albums" | "write_to_files" | "location_suggestions" | "backup_database" | "refresh_all_exports";
export type VaultReason = "deleted" | "red_x" | "rejected" | "duplicate" | "other";
export type VideoConverterState = "ready" | "not_found" | "no_hevc" | "no_h264" | "no_aac";
export type VideoSize = "small" | "full";
export type VoiceModelSize = "quick" | "better";
export type WatchedAlbumMode = "none" | "album" | "folder_tree";
export type WatchedWhen = "schedule" | "manual";
export type WaterType = "blue_ocean" | "green_lake";
export type WriteKind = "tags" | "rating" | "colour_label" | "date" | "orientation" | "favourite" | "albums" | "original_folder" | "photo_id" | "edits" | "gps" | "title_caption";

/** One of the library's folders for Help › About (CC-102). */
export interface AboutDisk {
  name: string;
  kind: RootKind;
  location: string | null;
  there: boolean;
}

/** Help › About PyPhotoOrganizer (CC-102): what to give when reporting a problem; no photo data. */
export interface AboutInfo {
  version: string;
  build_date: string | null;
  database: string;
  disks: AboutDisk[];
  settings_folder: string;
  log_folder: string | null;
  system: string;
}

/** Settings update_album changes; keys not given are kept. Parent, membership, Protect, Pin and who can see it have their own calls. */
export interface AlbumChange {
  name?: string;
  rules?: Filter;
  group_by?: GroupLevel[];
  write_tags?: boolean;
  suggest_filter_id?: number | null;
  sort?: SortKey[];
  tag_mode?: "album_path" | "custom";
  tag_path?: string | null;
  export_enabled?: boolean;
  export_shape?: "one_folder" | "tree";
  target_type?: TargetType | null;
  export_root_id?: number | null;
  target_ref?: string | null;
  copy_name_mode?: CopyNameMode;
  copy_name_template?: string | null;
  sync_deletions?: boolean;
}

/** An album, not made from this source, that already has the name its album would get (CC-064). */
export interface AlbumClash {
  album_id: number;
  name: string;
  kind: Membership;
}

export interface AlbumDeletePreview {
  albums: number;
  photos_losing_tags: number;
  keywords_kept: number;
}

export interface AlbumDeleteResult {
  albums_deleted: number;
  photos_losing_tags: number;
}

/** Everything the Albums tab shows for one album. */
export interface AlbumDetail {
  album_id: number;
  name: string;
  parent_id: number | null;
  membership: Membership;
  group_by: string[];
  write_tags: boolean;
  is_protected: boolean;
  is_pinned: boolean;
  export_enabled: boolean;
  export_shape: "one_folder" | "tree";
  target_type: TargetType | null;
  owner_id: number;
  photo_count: number;
  shared_with: number[];
  has_children: boolean;
  path: string[];
  photo_count_with_sub_albums: number;
  rules: Filter | null;
  suggest_filter_id: number | null;
  sort: SortKey[];
  tag_mode: "album_path" | "custom";
  tag_path: string | null;
  is_folder_tree: boolean;
  holiday_key: string | null;
  export_root_id: number | null;
  target_ref: string | null;
  copy_name_mode: CopyNameMode;
  copy_name_template: string | null;
  sync_deletions: boolean;
  last_refresh: string | null;
}

export interface AlbumDraft {
  draft_id: string;
  changes: DraftChange[];
  created: string;
}

export interface AlbumExport {
  album_id: number;
  enabled: boolean;
  target_type: TargetType | null;
  target_name: string | null;
  shape: "one_folder" | "tree";
  copy_name_mode: CopyNameMode;
  copy_name_template: string | null;
  sync_deletions: boolean;
  new: number;
  changed: number;
  gone: number;
  exported_count: number;
  last_refresh: string | null;
  last_rebuild: string | null;
  no_rules: AllPhotos | null;
  upright: boolean;
}

/** Any subset; keys left out are not changed. */
export interface AlbumExportChange {
  enabled?: boolean;
  target_type?: TargetType;
  folder?: string;
  google_album_title?: string;
  shape?: "one_folder" | "tree";
  copy_name_mode?: CopyNameMode;
  copy_name_template?: string;
  sync_deletions?: boolean;
  upright?: boolean;
}

/** One folder of a folder-tree album (CC-067), as the album shows it. */
export interface AlbumFolder {
  folder: string;
  name: string;
  path: string[];
  depth: number;
  photo_count: number;
  total_count: number;
  cover_photo_id: number | null;
  has_children: boolean;
  made_here: boolean;
}

export interface AlbumHistoryEntry {
  album_id: number;
  action: HistoryAction;
  old_name: string | null;
  new_name: string | null;
  old_parent: number | null;
  new_parent: number | null;
  when: string;
  description: string;
}

export interface AlbumMergeResult {
  photos_added: number;
  album_deleted: number;
}

/** "Moving My Homes (42 albums) under Family: 31 albums change, 6 become empty, 5 unchanged". */
export interface AlbumMoveImpact {
  albums_moved: number;
  albums_changed: number;
  become_empty: number;
  unchanged: number;
  effects: AlbumsAlbumEffect[];
}

/** An album as the tree shows it. */
export interface AlbumNode {
  album_id: number;
  name: string;
  parent_id: number | null;
  membership: Membership;
  group_by: string[];
  write_tags: boolean;
  is_protected: boolean;
  is_pinned: boolean;
  export_enabled: boolean;
  export_shape: "one_folder" | "tree";
  target_type: TargetType | null;
  owner_id: number;
  photo_count: number;
  shared_with: number[];
  has_children: boolean;
  path: string[];
  photo_count_with_sub_albums: number;
}

/** One album in the Add to album picker (CC-069). */
export interface AlbumTarget {
  album_id: number;
  name: string;
  parent_id: number | null;
  path: string[];
  depth: number;
  membership: Membership;
  is_folder_tree: boolean;
  is_protected: boolean;
  add_by: AddBy;
  tags: string[];
  reason: string | null;
}

/** What a change does to one album: "5 photos join (4 to 9)". */
export interface AlbumsAlbumEffect {
  album_id: number;
  path: string[];
  join: number;
  leave: number;
  before: number;
  after: number;
}

export interface AlbumsMade {
  created: number[];
  updated: number[];
  photos_added: number;
}

/** A smart album with no rules holds every photo (D-47): what its export would copy (CC-042). */
export interface AllPhotos {
  photos: number;
  bytes: number;
}

/** What reading the archive's files after the copy gave 3.0 (CC-014). */
export interface ArchiveRead {
  files: number;
  failed: number;
  with_camera: number;
  with_size: number;
  levels: number[];
  to_review: number;
  filed_elsewhere: number;
  kept_dates: number;
}

export interface ArchiveSettings {
  organization_template: string;
  map_download_detail: boolean;
  map_online_detail: boolean;
  neighbour_window_minutes: number;
  neighbour_distance_m: number;
  rotate_pixels: boolean;
  new_album_export_default: boolean;
  album_copies_mode: "live" | "snapshot";
}

/** Any subset of ArchiveSettings; keys left out are not changed. */
export interface ArchiveSettingsChange {
  organization_template?: string;
  map_download_detail?: boolean;
  map_online_detail?: boolean;
  neighbour_window_minutes?: number;
  neighbour_distance_m?: number;
  rotate_pixels?: boolean;
  new_album_export_default?: boolean;
  album_copies_mode?: "live" | "snapshot";
}

export interface AuditPurgePreview {
  cutoff: string;
  changes: number;
  import_log_rows: number;
  oldest: string | null;
}

export interface AuditReminder {
  years: number;
  older_than: string;
  changes: number;
  due: boolean;
}

/** What the next backup would copy, before it starts. */
export interface BackupEstimate {
  files_total: number;
  bytes_total: number;
  files_to_copy: number;
  bytes_to_copy: number;
  seconds: number | null;
  free_bytes: number | null;
  fits: boolean;
  words: string;
}

/** The suggestion of "Where should your backup go?" (CC-077). */
export interface BackupPlace {
  folder: string | null;
  name: string;
  disk: string | null;
  other_disk: boolean;
  free_bytes: number | null;
  words: string;
  why: string;
}

/** Whether a place can hold the backup, before it is chosen. */
export interface BackupPlaceCheck {
  folder: string;
  exists: boolean;
  same_disk: boolean;
  warning: string | null;
  problem: string | null;
  free_bytes: number | null;
  backup_here: boolean;
  whole_disk: boolean;
}

/** One thing that is wrong, in plain words, with what to do. */
export interface BackupProblem {
  kind: ProblemKind;
  words: string;
  what_to_do: string;
  root_id: number | null;
  relative_path: string | null;
  can_restore_file: boolean;
  since: string | null;
}

/** Why backups into the chosen folder are refused, and what can be done. */
export interface BackupRefusal {
  kind: RefusalKind;
  words: string;
  what_to_do: string;
  can_start_new_line: boolean;
}

export interface BackupSettings {
  folder: string | null;
  automatic: boolean;
  every_hours: number;
  speed: BackupSpeed;
  keep_all_days: number;
  keep_daily_days: number;
  keep_monthly_months: number;
  deleted_grace_days: number;
  full_check_days: number;
  remind_after_days: number;
}

export interface BackupSettingsChanges {
  automatic?: boolean;
  every_hours?: number;
  speed?: BackupSpeed;
  keep_all_days?: number;
  keep_daily_days?: number;
  keep_monthly_months?: number;
  deleted_grace_days?: number;
  full_check_days?: number;
  remind_after_days?: number;
}

export interface BackupSnapshot {
  snapshot_id: string;
  line: string;
  generation: number;
  made: string;
  files: number;
  bytes: number;
  checked: boolean;
  full_check: boolean;
  latest: boolean;
  not_stored: number;
}

export interface BackupStatus {
  state: BackupState;
  folder: string | null;
  reachable: boolean;
  words: string;
  last_good: string | null;
  last_good_snapshot: string | null;
  last_attempt: string | null;
  last_outcome: "checked" | "nothing_new" | "stopped" | "failed" | "unreachable" | "refused" | null;
  files: number;
  bytes: number;
  first_backup_done: boolean;
  running_job_id: number | null;
  running_kind: "backup" | "check" | "restore" | null;
  last_full_check: string | null;
  full_check_due: boolean;
  line: string;
  days_since_good: number | null;
  remind: boolean;
  problems: BackupProblem[];
  problem_count: number;
  refusal: BackupRefusal | null;
  warnings: string[];
  folder_asked: boolean;
}

/** Result of every batch change: how many changed, plus any that failed and why. Items that already had the value count as neither changed nor failed. */
export interface BatchResult {
  changed: number;
  failed: Failure[];
}

export interface Blocker {
  table: string;
  rows: number;
  message: string;
}

/** What add_calendar_holidays did (CC-017). */
export interface CalendarHolidaysAdded {
  added: Holiday[];
  already: number;
  same_days: SameDayHoliday[];
}

export interface CameFrom {
  kept_folder: string | null;
  added_folders: string[];
}

/** One audit entry. */
export interface Change {
  change_id: number;
  when: string;
  user_id: number;
  source: Source;
  request_id: string;
  job_id: number | null;
  target_type: "photo" | "album" | "saved_filter" | "import_session" | "storage_root" | "setting" | "holiday" | "place" | "schedule" | "job" | "person";
  target_id: string;
  field: string;
  old_value: string | number | boolean | unknown[] | Record<string, unknown> | null;
  new_value: string | number | boolean | unknown[] | Record<string, unknown> | null;
  undoes_change_id: number | null;
}

export interface CheckInChange {
  field: string;
  old: string | null;
  new: string | null;
  conflict: boolean;
}

export interface CheckOut {
  check_out_id: number;
  photo: PhotoSummary;
  status: CheckOutStatus;
  mode: ExportMode;
  checked_out: string;
  checked_in: string | null;
  destination_name: string;
  outcome: CheckInOutcome | null;
  changes: number;
  has_conflict: boolean;
}

/** Photos from one camera model in one folder that are all off by the same amount. */
export interface ClockShiftBatch {
  batch_id: string;
  camera: string;
  folder: string;
  shift: TimeShift;
  reference: "gps" | "folder";
  photo_count: number;
  sample_photo_ids: number[];
}

/** A video converted to H.264/AAC MP4 for playing (CC-075), for the web layer only: whole is the finished clip from memory (served with range requests), else chunks streams it as it is made (a fragmented MP4, so playback starts at once). */
export interface ConvertedVideo {
  media_type: string;
  whole: Blob | null;
  chunks: unknown | null;
}

export interface CopiesSimilarMember {
  photo_id: number;
  file_name: string;
  in_archive: boolean;
  closeness_bits: number;
  decision: Decision | null;
}

/** One copy of a photo found at import. */
export interface CopyChoice {
  copy_id: number;
  original_folder: string;
  original_filename: string;
  session_id: string;
  kept: boolean;
  keep_reason: KeepReason | null;
  own_date_score: number | null;
  width: number | null;
  height: number | null;
  file_bytes: number | null;
  available: boolean;
}

/** Every copy of one photo, which one went forward and why (the Copies view). */
export interface CopyGroup {
  photo_id: number;
  kept_file_id: number | null;
  keep_reason: KeepReason | null;
  why: string;
  already_in_archive: boolean;
  copy_count: number;
  members: CopyMember[];
}

/** Another copy of this photo found at import. */
export interface CopyInfo {
  original_folder: string;
  original_filename: string;
  session_id: string;
  kept: boolean;
}

/** One copy of a photo, found by some import. */
export interface CopyMember {
  file_id: number;
  session_id: string;
  file_name: string;
  original_folder: string;
  file_size: number | null;
  status: FileStatus;
  is_kept: boolean;
  keep_reason: KeepReason | null;
  own_date_score: number | null;
  same_file: boolean;
  exported: ExportedKind | null;
}

export interface CopyName {
  photo_id: number;
  copy_name: string;
}

export interface CopyNamePreview {
  sample: CopyName[];
  clashes: number;
}

/** A crop instruction's settings, ready for add_edit or update_edit (CC-028). */
export interface CropParams {
  shape: CropShape;
  orientation: CropOrientation;
  left: number;
  top: number;
  right: number;
  bottom: number;
  corners?: number[][];
}

/** One "Crop for me" suggestion (CC-028). */
export interface CropSuggestion {
  kind: CropSuggestionKind;
  crop: CropParams;
  angle: number | null;
  reason: string;
  print_corners?: number[][];
}

export interface CropSuggestions {
  photo_id: number;
  angle: number;
  suggestions: CropSuggestion[];
  notes: string[];
}

/** A folder chosen for the database, looked at without changing anything (CC-059). */
export interface DatabaseCheck {
  folder: string;
  path: string;
  exists: boolean;
  free_bytes: number | null;
  problem: string | null;
  same: boolean;
}

export interface DatabaseMove {
  path: string;
  restarting: boolean;
}

/** Where the library's database file is, and where Setup suggests it (CC-059). */
export interface DatabasePlace {
  path: string;
  folder: string;
  suggested: string;
  can_move: boolean;
  why_not: string | null;
}

/** A date the operator types: '1987', '1987-08' or '1987-08-14' at year, month or day precision. */
export interface DateAnswer {
  value: string;
  precision: "year" | "month" | "day";
}

/** Evidence found on demand; never applied. */
export interface DateClue {
  kind: ClueKind;
  label: string;
  date: TakenDate | null;
  photo_id: number | null;
  warning: string | null;
}

/** The evidence panel's date section for one photo. */
export interface DateEvidence {
  photo_id: number;
  suggested: TakenDate | null;
  date_score: number | null;
  date_level: number | null;
  conflicts: number;
  reasons: string[];
  dates_found: DateEvidenceRow[];
  folder: FolderReliabilityInfo | null;
  rules_version: number;
}

/** One date found, with everything the evidence panel shows about it. */
export interface DateEvidenceRow {
  value: string;
  precision: Precision;
  family: DateSource;
  label: string;
  role: "candidate" | "limit" | "ignored";
  points: number | null;
  is_conflict: boolean;
  note: string | null;
  evidence_id: number;
  writer: "camera" | "typed" | "tool" | null;
  standalone_value: number | null;
  from_copy: boolean;
}

/** One date found for a photo, as the evidence panel shows it. */
export interface DateFound {
  value: string;
  precision: Precision;
  family: DateSource;
  label: string;
  role: "candidate" | "limit" | "ignored";
  points: number | null;
  is_conflict: boolean;
  note: string | null;
}

/** ISO date or date-time, both ends included; None leaves that end open. */
export interface DateRange {
  start: string | null;
  end: string | null;
}

/** Everything the Issues box and evidence panel need to ask about one photo's date. */
export interface DateReview {
  photo: PhotoSummary;
  issue: ReviewIssue;
  question: string;
  why: string;
  suggested: TakenDate | null;
  answers: ReviewAnswer[];
  date_score: number | null;
  date_level: number | null;
  review_status: ReviewStatus | null;
  flags: DateFlag[];
  in_spot_check: boolean;
  sidecars: SidecarLink[];
  evidence: DateEvidence;
  last_decision: DecisionInfo | null;
}

/** The newest decision on a photo. */
export interface DecisionInfo {
  kind: "date" | "suggestion" | "evidence" | "no_date" | "time_shift" | "date_unknown";
  user_id: number;
  decided: string;
  replaced: string;
}

/** One photo in the delete vault. */
export interface DeletedPhoto {
  deleted_id: number;
  photo: PhotoSummary;
  deleted: string;
  reason: VaultReason;
  file_size: number;
  purged: string | null;
}

/** The depth estimate as a picture: light near, dark far, with its scale. */
export interface DepthMap {
  data: Blob;
  media_type: "image/webp" | "image/jpeg";
  width: number;
  height: number;
  near: number;
  far: number;
}

/** One detail under every photo, in the same fixed order for each (date taken, place, stars, favourite, tags, caption, albums, camera, size, original folder). */
export interface DetailRow {
  field: string;
  label: string;
  values: FieldValue[];
  differs: boolean;
}

/** A real difference: the operator must choose; nothing is chosen in advance. */
export interface Difference {
  field: string;
  label: string;
  options: FieldValue[];
  chosen: string | null;
}

/** Underwater photos taken with no gap longer than the dive gap. Never more than a few hundred. */
export interface Dive {
  dive_key: string;
  photo_ids: number[];
  first_taken: string | null;
  last_taken: string | null;
  gap_minutes: number;
}

export interface DraftChange {
  change_type: DraftChangeType;
  album_ref: string | null;
  payload: Record<string, unknown>;
  seq: number;
  created: string;
}

export interface DraftChangeEffect {
  seq: number;
  description: string;
  effect: string;
  knock_on: AlbumsAlbumEffect[];
  problem: string | null;
}

export interface DraftPreview {
  draft_id: string;
  changes: DraftChangeEffect[];
  can_write: boolean;
  photo_count: number;
  photo_ids: number[];
}

export interface DraftWriteResult {
  albums_changed: number;
  created: Record<string, number>;
  job_id: number | null;
}

/** One group in the Duplicates list, with what settling it would do. */
export interface DuplicateGroupSummary {
  group_id: number;
  list_kind: DuplicateListKind;
  step: SameStep;
  photos: PhotoSummary[];
  kept_photo_id: number;
  keep_rule: KeepRule;
  to_vault: number[];
  blanks_filled: number;
  folders_added: number;
  differences: string[];
}

export interface DuplicateRules {
  same_picture: SameStep;
  tie_order: ("best_quality" | "camera_date" | "most_details" | "preferred_folder")[];
  preferred_folder: string | null;
  stars: "ask" | "keep_highest";
  captions: "ask" | "keep_longest";
  similar_seconds: 2 | 10 | 60 | 120 | 600;
}

export interface DuplicateRulesSaved {
  rules: DuplicateRules;
  nothing_to_choose: number;
  needs_operator: number;
}

export interface Edit {
  edit_id: number;
  kind: EditKind;
  name: string;
  position: number;
  params: Record<string, unknown>;
  from_iphone: boolean;
}

/** Everything the edit view's list needs for one photo. */
export interface EditList {
  photo_id: number;
  edits: Edit[];
  quarter_turns: number;
  iphone: IPhoneEdits | null;
  can_undo: boolean;
  can_redo: boolean;
  undo_steps: number;
}

/** The root of a kind in use on this machine (CC-026). */
export interface EnsuredRoot {
  root: StorageRoot;
  created: boolean;
  folder_name: string | null;
  untidy: boolean;
}

export interface EventClue {
  clue_type: ClueType;
  value: string;
  origin: EvidenceOrigin | null;
  photo_id: number | null;
  file_id: number | null;
}

/** One value read at import, verbatim (MetadataEvidence). */
export interface EvidenceLine {
  evidence_id: number;
  origin: EvidenceOrigin;
  tag_group: string | null;
  tag_name: string;
  value: string | null;
  binary_length: number | null;
  binary_sha256: string | null;
  sidecar_id: number | null;
  file_id: number | null;
  file_name: string;
  session_id: string;
  read: string;
}

export interface ExportItemPreview {
  photo_id: number;
  image_action: "copy" | "copy_with_metadata" | "copy_edited" | "copy_raw_untouched";
  sidecars: SidecarAction[];
  warnings: string[];
}

export interface ExportNote {
  text: string;
  photos: number;
}

/** What a Refresh or Rebuild would do, counted in files. */
export interface ExportPlan {
  add: number;
  replace: number;
  remove: number;
  missing: number;
  extra_files: string[];
  left_alone: LeftAlone[];
  mirror: boolean;
  no_rules: AllPhotos | null;
}

export interface ExportPreview {
  photos: number;
  files: number;
  warnings: string[];
  sample: ExportItemPreview[];
  images: Record<string, number>;
  notes: ExportNote[];
}

export interface ExportRecord {
  export_id: number;
  photo_id: number;
  exported: string;
  job_id: number | null;
  destination_name: string;
  mode: ExportMode;
  sidecar_format: string | null;
  file_hash: string;
}

export interface EyePosition {
  x: number;
  y: number;
  radius: number;
  confidence: number;
}

/** One item a batch could not change, and why. */
export interface Failure {
  id: number | string;
  code: string;
  reason: string;
}

/** One switch on the Features page. */
export interface FeatureInfo {
  feature: Feature;
  on: boolean;
  name: string;
  note: string | null;
}

export interface FieldValue {
  source: string;
  value: string | null;
}

/** Every metadata field of a photo's or video's file (CC-072). from_file: read just now from the file; False when the file could not be read (its disk not connected) and the groups are what was read at import, with note saying why in plain words. No path of the file or its folder is ever given. */
export interface FileInfo {
  photo_id: number;
  file_name: string;
  from_file: boolean;
  note: string | null;
  groups: FileInfoGroup[];
}

/** The fields of one family under a plain heading ("Camera (EXIF)", "GPS", "Sidecar: IMG_1.xmp ..."). family is ExifTool's family name ("EXIF", "GPS", "IPTC", "XMP", "MakerNotes", "QuickTime", "File", "Composite", ...) or "Sidecar". */
export interface FileInfoGroup {
  heading: string;
  family: string;
  rows: FileInfoRow[];
}

/** One field of a file, as All file information shows it (CC-072): ExifTool's field name and its value in words (binary data as "(binary data, N bytes)", never its bytes). */
export interface FileInfoRow {
  name: string;
  value: string;
}

export interface FilenameTemplate {
  template: string;
  placeholders: string[];
}

export interface FilledIn {
  field: string;
  label: string;
  value: string;
  source: string;
}

export interface Filter {
  version: number;
  root: FilterGroup;
  include_in_review: boolean;
}

export interface FilterAlbumCheck {
  photos_checked: number;
  albums_changed: number;
  joined: number;
  left: number;
}

/** Shortcut IDs in bar order: "section:<when|where|what|marks|date_quality|whose>", "rule:<RuleKind>" or "filter:<filter_id>" for a saved filter. "section:whose" is Whose photos (the owner rule, CC-005 item 9). */
export interface FilterBarShortcuts {
  shortcuts: string[];
  is_default: boolean;
}

export interface FilterDefaults {
  default_radius_m: number;
  default_holiday_ids: number[];
  default_group_by: GroupLevel[];
  immediate_write_limit: number;
}

export interface FilterDefaultsChange {
  default_radius_m?: number;
  default_holiday_ids?: number[];
  default_group_by?: GroupLevel[];
  immediate_write_limit?: number;
}

export interface FilterGroup {
  type: "group";
  negate: boolean;
  items: FilterItem[];
}

export interface FilterItem {
  join: JoinWord;
  node: FilterGroup | FilterRule;
}

export interface FilterPreview {
  count: number;
  description: string;
}

/** One filter line. Only the fields its kind uses are given. */
export interface FilterRule {
  type: "rule";
  kind: RuleKind;
  negate?: boolean;
  ranges?: DateRange[];
  start?: string;
  hours?: number;
  days?: number;
  holiday_ids?: number[];
  years?: number[];
  area?: GpsArea;
  words?: string[];
  folder?: string;
  number_ranges?: NumberRange[];
  labels?: (ColourLabel | "none")[];
  levels?: number[];
  statuses?: ReviewStatus[];
  issues?: IssueKind[];
  album_ids?: number[];
  include_sub_albums?: boolean;
  tag_paths?: string[];
  include_below?: boolean;
  cameras?: string[];
  session_ids?: string[];
  text?: string;
  everywhere?: boolean;
  person_ids?: number[];
  photo_ids?: number[];
  root_ids?: number[];
}

export interface FilterUsage {
  album_id: number;
  path: string[];
  role: "suggestion";
}

/** What a change does to one album: "4 join (4 to 8)". */
export interface FiltersAlbumEffect {
  album_id: number;
  path: string[];
  join: number;
  leave: number;
  before: number;
  after: number;
}

/** A missing folder and what a search below the chosen folder found for it (CC-083). */
export interface FolderFound {
  root_id: number;
  kind: SetupKind;
  name: string;
  last_path: string | null;
  found_path: string | null;
  found_by: FoundBy | null;
  problem: string | null;
}

/** Move to folder: how many photos moved or joined (photos already there count as neither moved nor failed). */
export interface FolderMoveResult {
  changed: number;
  failed: Failure[];
  added: number;
  folder: string;
  name: string;
}

/** How far the photo's original folder can be trusted for dates. */
export interface FolderReliabilityInfo {
  folder: string;
  matching: number;
  dated: number;
  reliability: number;
  summary: string;
}

export interface FolderSearch {
  folder: string;
  folders: FolderFound[];
  found: number;
  still_missing: number;
}

export interface FoundPhotos {
  chips: SearchChip[];
  filter: Filter;
  photos: Page<PhotoSummary>;
}

/** A generated sub-album of a grouped smart album (shown in italics). */
export interface GeneratedAlbum {
  keys: string[];
  label: string;
  count: number;
  has_children: boolean;
}

export interface GoogleAccount {
  signed_in: boolean;
  email: string | null;
  expires: string | null;
  needs_sign_in_again: boolean;
}

export interface GoogleSignInLink {
  auth_url: string;
  state: string;
  expires: string;
}

/** A point and radius, a box, or a place name from the offline place-name lookup. Missing coordinates and 0,0 never match a radius or box. */
export interface GpsArea {
  shape: "radius" | "box" | "place";
  latitude?: number;
  longitude?: number;
  radius_m?: number;
  south?: number;
  west?: number;
  north?: number;
  east?: number;
  place_level?: "country" | "region" | "city";
  place_name?: string;
  include_estimated?: boolean;
}

export interface Holiday {
  holiday_id: number;
  name: string;
  source: "library" | "custom" | "personal";
  library_key: string | null;
  country: string | null;
  category: "public" | "religious" | "optional" | null;
  religion: string | null;
  month: number | null;
  day: number | null;
  since_year: number | null;
  days_before: number;
  days_after: number;
  start_time: string | null;
  name_template: string;
  default_keywords: string[];
  enabled: boolean;
}

/** One calendar of the holidays library's catalogue (CC-017): everywhere, a religion, a country or a market. */
export interface HolidayCalendar {
  calendar: string;
  name: string;
  kind: "world" | "religion" | "country" | "market";
  holidays: number;
  in_calendar: number;
}

export interface HolidayChange {
  name?: string;
  month?: number;
  day?: number;
  since_year?: number | null;
  days_before?: number;
  days_after?: number;
  start_time?: string | null;
  name_template?: string;
  default_keywords?: string[];
  enabled?: boolean;
}

export interface HolidayDate {
  holiday_id: number;
  year: number;
  label: string;
  start: string;
  end: string;
}

/** What the photo's edits made on an iPhone became (CC-058). */
export interface IPhoneEdits {
  notes: string[];
  how: IPhoneHow;
  question: string | null;
}

/** An image ready to send to a browser. data is the only bytes value in any contract. */
export interface ImageData {
  data: Blob;
  media_type: "image/webp" | "image/jpeg";
  width: number;
  height: number;
  etag: string;
}

/** One file found by an import, as the Import history file list shows it. */
export interface ImportFile {
  file_id: number;
  session_id: string;
  file_name: string;
  original_folder: string;
  media_kind: MediaKind | null;
  file_size: number | null;
  status: FileStatus;
  status_time: string;
  photo_id: number | null;
  is_kept: boolean;
  keep_reason: KeepReason | null;
  own_date_score: number | null;
  already_in_archive: boolean;
  filter_reason: string | null;
  problem: string | null;
  can_try_again: boolean;
  went_to: string | null;
  exported: ExportedKind | null;
}

/** One file an import found that did not become a photo. */
export interface ImportLogRow {
  log_id: number;
  session_id: string;
  file_name: string;
  folder: string;
  outcome: "duplicate" | "filtered" | "skipped" | "error";
  reason: string | null;
  duplicate_of_photo_id: number | null;
  when: string;
}

/** The Ready to import panel. */
export interface ImportPreview {
  sources: SourcePreview[];
  straight_to_archive: number;
  waiting_for_approval: number;
  already_imported: number;
  not_imported_before?: number;
  skipped_before?: number;
  skipped: number;
  to_import: number;
  bytes: number;
}

/** What the Start an import view sends. */
export interface ImportRequest {
  sources: SourceChoice[];
  originals?: OriginalsMode;
  skip_videos?: boolean;
  include_subfolders?: boolean;
  skip_folder_names?: string[];
  min_file_size?: number | null;
  speed?: ImportSpeed;
}

export interface ImportSession {
  session_id: string;
  job_id: number | null;
  source_root_id: number | null;
  source_name: string;
  started: string;
  finished: string | null;
  state: SessionState;
  originals: OriginalsMode;
  review_before_archive: boolean;
  speed: ImportSpeed | "overnight";
  skip_videos: boolean;
  totals: ImportTotals;
  photos_all_copied: boolean;
  safe_to_delete_originals: boolean;
  left_out: LeftOut;
  originals_deleted: number;
  originals_deleted_damaged: number;
  originals_left: number;
  album_id: number | null;
  recent_photo_ids: number[];
}

export interface ImportSettings {
  file_endings: string[];
  sidecar_extensions: string[];
  import_speed: ImportSpeed;
  skipped_folder_names: string[];
}

/** A camera card, folder or phone the operator imports from (a source root, D-09). */
export interface ImportSource {
  root_id: number;
  name: string;
  kind: SourceKind;
  is_reachable: boolean;
  last_imported: string | null;
  new_photo_count: number | null;
  review_first: boolean;
  owner_id: number;
  make_album: boolean;
  not_imported_count?: number | null;
  skipped_last_time_count?: number | null;
  last_problems?: LastProblems | null;
}

/** The totals of an import, as Running and Import history show them. */
export interface ImportTotals {
  found: number;
  added: number;
  waiting: number;
  already_in_archive: number;
  copies_in_import: number;
  similar_shots: number;
  looks_like_archived: number;
  filtered: number;
  skipped: number;
  unpaired: number;
  failed: number;
  rejected: number;
  favourites_found: number;
  dates_to_check: number;
  dates_to_check_waiting: number;
  live_clips: number;
  iphone_edited_copies: number;
  iphone_edits_updated: number;
  iphone_edits_to_check: number;
  iphone_edited_kept?: number;
}

export interface JobStatus {
  job_id: number;
  type: string;
  state: JobState;
  progress_done: number;
  progress_total: number | null;
  message: string | null;
  result: Record<string, unknown> | null;
  errors: Failure[];
  created: string;
  started: string | null;
  finished: string | null;
}

export interface LastExport {
  exported: string;
  destination_name: string;
  photos: number;
  folder: string | null;
  exists: boolean;
}

/** A source's newest ended import and how many problems it had (CC-103): "Last time: 5 problems · Show them". */
export interface LastProblems {
  session_id: string;
  count: number;
}

/** One sample file Move into standard layout would move. Folders are shown as text, relative to the disk. */
export interface LayoutMove {
  photo_id: number;
  file_name: string;
  old_folder: string;
  new_folder: string;
}

export interface LayoutPreview {
  files_to_move: number;
  files_in_place: number;
  roots: number[];
  sample: LayoutMove[];
}

/** A file in the export folder that a Refresh with sync deletions leaves as it is (CC-025). */
export interface LeftAlone {
  path: string;
  why: "system" | "link" | "other_album";
}

/** Files an import left out, and folders it passed over (CC-089): no copy of them is in the archive, so the originals are never "safe to delete" while there are any (CC-091). list_left_out_files gives them all. */
export interface LeftOut {
  count: number;
  names: string[];
}

/** One file of an import's folders that has no copy in the archive (CC-091). */
export interface LeftOutFile {
  file_name: string;
  original_folder: string;
  why: LeftOutWhy;
}

/** The photos a filter finds but leaves out while its include_in_review switch is off (CC-010, CC-091). */
export interface LeftOutForReview {
  in_review: number;
  waiting: number;
}

export interface LevelAccuracy {
  level: number;
  decided: number;
  accepted_unchanged: number;
  rate: number | null;
}

export interface LevelMove {
  from_level: number | null;
  to_level: number;
  count: number;
}

export interface LibraryFix {
  finding_id: string;
  done: boolean;
  job_id: number | null;
  message: string;
}

/** A holiday in the holidays library's catalogue. */
export interface LibraryHoliday {
  library_key: string;
  name: string;
  country: string | null;
  category: "public" | "religious" | "optional" | null;
  religion: string | null;
  in_calendar: boolean;
}

/** One group in the location review window (a day or a trip). */
export interface LocationGroup {
  group_id: string;
  label: string;
  method: Method;
  reliability: Reliability;
  count: number;
  first_taken: string | null;
  last_taken: string | null;
}

export interface LocationSuggestion {
  suggestion_id: number;
  photo: PhotoSummary;
  latitude: number | null;
  longitude: number | null;
  precision: "exact" | "estimated" | "area" | "operator";
  method: Method;
  reliability: Reliability;
  reason: string;
  based_on_photo_ids: number[];
  country: string | null;
  region: string | null;
  city: string | null;
}

/** CC-089: stars or a label the file had at import and an earlier version's write removed. */
export interface LostMark {
  photo_id: number;
  file_name: string;
  rating: string | null;
  colour_label: string | null;
  written: string;
}

/** A photo a person had dated 1900, which the app made Date unknown, old photo (before 1950) at a start. */
export interface MadeOld {
  photo_id: number;
  when: string;
}

/** One map area on disk (Settings › Map storage). */
export interface MapArea {
  area_id: string;
  name: string;
  status: "built_in" | "missing" | "downloaded" | "downloading" | "failed";
  size_bytes: number;
  automatic: boolean;
  job_id: number | null;
  max_zoom: number;
}

/** An area of the map in degrees. west may be greater than east across the date line. */
export interface MapBounds {
  south: number;
  west: number;
  north: number;
  east: number;
}

/** One numbered bubble: the photos of one grid cell at this zoom level. */
export interface MapBubble {
  latitude: number;
  longitude: number;
  count: number;
  photo_id: number | null;
  bounds: MapBounds;
  precision: PrecisionCounts;
}

/** A country that can be downloaded in more detail (CC-099). */
export interface MapCountry {
  code: string;
  name: string;
  size_bytes: number | null;
  size_bytes_more: number | null;
  chosen_zoom: number | null;
  area_id: string | null;
}

export interface MapCountryChoices {
  items: MapCountry[];
  world_on_computer: boolean;
  world_size_bytes: number;
  offline: boolean;
  build: string | null;
}

export interface MapCountryPick {
  code: string;
  max_zoom: number;
}

/** Which of the files the map needs are on this computer (CC-087). */
export interface MapData {
  world_map: boolean;
  place_names: boolean;
  map_labels: boolean;
  can_add_areas: boolean;
}

export interface MapFile {
  path: string;
  size: number;
}

/** The year bar and the panel counts for an area. */
export interface MapSummary {
  years: YearCount[];
  photos_in_view: number;
  no_position_count: number;
}

/** One photo (or the sidecar) in the compare view, lettered A, B, C. */
export interface MergeColumn {
  source: string;
  letter: string;
  photo: PhotoSummary | null;
  width: number | null;
  height: number | null;
  file_bytes: number | null;
  sharpness: number | null;
  original_folder: string | null;
}

export interface MergeResult {
  merge_id: number;
  kept_photo_ids: number[];
  sent_to_vault: number[];
  fields_filled: number;
  folders_added: number;
}

/** What keeping the chosen photos will do, before anything changes. */
export interface MergeView {
  kind: MergeKind;
  target_id: number;
  columns: MergeColumn[];
  suggestion: string | null;
  kept_photo_ids: number[];
  to_vault: number[];
  rows: DetailRow[];
  filled_in: FilledIn[];
  still_blank: string[];
  differences: Difference[];
  came_from: CameFrom;
  other_details: OtherDetails;
  poorer_picture: PoorerPicture | null;
  choices_needed: number;
  can_finish: boolean;
}

export interface MetadataResolution {
  field: string;
  value: string | null;
  source_kind: "file" | "sidecar" | "operator";
  source_label: string;
  rule: "fill_blank" | "same_value" | "longer_text" | "larger_set" | "favourite_any_copy" | "more_precise_gps" | "housekeeping_ignored" | "kept_photo_wins" | "operator";
  decided: string;
}

export interface MigrationCheck {
  old_database_name: string;
  old_schema_version: number | null;
  photos: number;
  revision_chains: number;
  tables: TableCount[];
  blockers: Blocker[];
  can_start: boolean;
}

export interface MigrationReport {
  job_id: number;
  state: JobState;
  finished: string | null;
  old_database_name: string;
  tables: TableReport[];
  sample_files: SampleFile[];
  ok: boolean;
  archive_read: ArchiveRead | null;
}

/** One of the four folders in use that this computer cannot find now (CC-083). */
export interface MissingFolder {
  root_id: number;
  kind: SetupKind;
  name: string;
  last_path: string | null;
}

export interface NamePreview {
  photo_id: number;
  old_name: string;
  new_name: string;
}

export interface NewAlbum {
  name: string;
  parent_id?: number | null;
  membership?: Membership;
  rules?: Filter | null;
  group_by?: GroupLevel[];
  write_tags?: boolean;
  suggest_filter_id?: number | null;
  sort?: SortKey[];
  tag_mode?: "album_path" | "custom";
  tag_path?: string | null;
  is_protected?: boolean;
  is_pinned?: boolean;
  position?: number | null;
}

/** One change waiting in a draft. album_ref is an album ID as text, or "new:<n>" for an album created earlier in the same draft. payload by change_type: create: NewAlbum (its parent_id may be given as payload["parent_ref"]); rename: {name}; move: {parent_ref: str | None, position}; delete: {}; convert: {membership, rules}; merge: {into_ref}; set_settings: AlbumChange; add_photos / remove_photos: {photo_ids}; reorder: {photo_ids}. */
export interface NewDraftChange {
  change_type: DraftChangeType;
  album_ref: string | null;
  payload: Record<string, unknown>;
}

/** An instruction to add, or one entry of a proposed list for preview_edit. */
export interface NewEdit {
  kind: EditKind;
  params: Record<string, unknown>;
}

export interface NewHoliday {
  name: string;
  source: "custom" | "personal";
  month: number;
  day: number;
  since_year?: number | null;
  days_before?: number;
  days_after?: number;
  start_time?: string | null;
  name_template?: string;
  default_keywords?: string[];
}

/** Where to put photos by hand. how says which of the other keys are used: drag: latitude and longitude; saved_place: saved_place_id; area: country, and region and city when known. */
export interface NewPlace {
  how?: "drag" | "saved_place" | "area";
  latitude?: number;
  longitude?: number;
  saved_place_id?: number;
  country?: string;
  region?: string | null;
  city?: string | null;
}

export interface NewViewerTab {
  title: string;
  node_ref?: string | null;
  filter?: Filter | null;
  group_by?: GroupLevel[];
  sort?: SortKey[];
  pinned?: boolean;
}

export interface NumberRange {
  min: number | null;
  max: number | null;
}

export interface OtherDetail {
  field: string;
  value: string | null;
  outcome: "filled_in" | "staying" | "blank_everywhere" | "not_copied" | "kept_on_record";
}

/** 'N other details checked': every remaining field, counted by what happens to it. */
export interface OtherDetails {
  filled_in: number;
  staying: number;
  blank_everywhere: number;
  not_copied: number;
  kept_on_record: number;
  fields: OtherDetail[];
}

/** One page of a list. next_cursor is '' on the last page; total is given when cheap to count. */
export interface Page<T> {
  items: T[];
  next_cursor: string;
  total?: number | null;
}

export interface PendingWrite {
  photo_id: number;
  file_name: string;
  media_kind: MediaKind;
  kinds: WriteKind[];
  queued: string;
}

/** How much work is waiting (Utilities, start-up notice). */
export interface PendingWriteSummary {
  photos: number;
  videos: number;
  by_kind: Record<string, number>;
}

/** Someone whose photos the archive keeps (CC-004, D-39). No logins in version 2: a person is a name that import sources, photos and the filters' owner rule point at. */
export interface Person {
  person_id: number;
  name: string;
  is_operator: boolean;
  created: string;
}

/** What remove_person did (CC-097). */
export interface PersonRemoval {
  person: Person;
  photos_to: number;
  photos_moved: number;
  sources_moved: number;
  change_id: number;
}

/** What a person owns, shown before they are removed (CC-097). */
export interface PersonUse {
  person_id: number;
  photos: number;
  sources: number;
  shared_albums: number;
}

/** Why a photo is in an album, for the details panel. */
export interface PhotoAlbum {
  album_id: number;
  path: string[];
  membership: Membership;
}

/** The summary plus everything the details and evidence panels show. */
export interface PhotoDetail {
  summary: PhotoSummary;
  dates_found: DateFound[];
  date_score: number | null;
  tags: string[];
  albums: number[];
  place: PlaceInfo | null;
  original_folder: string | null;
  also_found_in: string[];
  session_id: string | null;
  camera: string | null;
  lens: string | null;
  width: number | null;
  height: number | null;
  title: string | null;
  caption: string | null;
  edits: string[];
  copies: CopyInfo[];
  issues: IssueKind[];
  damage?: string | null;
}

/** One file of a photo on this computer, for opening it in the system viewer (CC-056). */
export interface PhotoFile {
  path: string | null;
  folder: string | null;
  exists: boolean;
  root: string | null;
  disk_name: string | null;
}

/** A photo's original (where it was imported from) and its copy in the archive or delete vault (CC-056). */
export interface PhotoFiles {
  photo_id: number;
  original: PhotoFile;
  copy: PhotoFile;
  copy_place: CopyPlace;
}

/** Any of the filter settings to change; keys left out keep their value. */
export interface PhotoFilterChanges {
  enabled?: boolean;
  min_file_size?: number;
  min_long_side?: number;
  ask_long_side?: number;
  max_width?: number;
  max_height?: number;
  smallest_square?: number;
  require_exif?: boolean;
  excluded_name_patterns?: string[];
  camera_overrides_size?: boolean;
}

/** The photo filter that leaves out icons, web graphics and thumbnails (step 3). */
export interface PhotoFilterSettings {
  enabled: boolean;
  min_file_size: number;
  min_long_side: number;
  ask_long_side: number;
  max_width: number;
  max_height: number;
  smallest_square: number;
  require_exif: boolean;
  excluded_name_patterns: string[];
  camera_overrides_size: boolean;
}

/** One group heading. keys holds one key per level down to this group. */
export interface PhotoGroup {
  keys: string[];
  label: string;
  level: number;
  count: number;
  place?: string | null;
}

/** Group headings in display order (each heading followed by its own sub-headings). */
export interface PhotoGroups {
  groups: Page<PhotoGroup>;
  photo_count: number;
}

/** What a grid cell needs. Used in every grid and list of photos. */
export interface PhotoSummary {
  photo_id: number;
  file_name: string;
  media_kind: MediaKind;
  taken: TakenDate | null;
  rating: number;
  colour_label: ColourLabel | null;
  favourite: boolean;
  red_x: boolean;
  review_status: ReviewStatus | null;
  date_level: number | null;
  stage: PhotoStage;
  thumbnail_version: number;
  file_hash: string;
  has_issue: boolean;
  is_edited: boolean;
  stack_id: number | null;
  title?: string | null;
  caption?: string | null;
  date_unknown?: DateUnknown | null;
  live_motion_id?: number | null;
  duration_seconds?: number | null;
  motion_without_photo?: boolean;
  damaged?: boolean;
}

export interface PhotoTag {
  tag_path: string;
  origin: "operator" | "imported" | "album";
  album_id: number | null;
}

export interface PlaceInfo {
  latitude: number | null;
  longitude: number | null;
  precision: "exact" | "estimated" | "area" | "operator";
  method: Method;
  country: string | null;
  region: string | null;
  city: string | null;
}

/** One result of the offline place-name lookup. */
export interface PlaceName {
  name: string;
  level: "country" | "region" | "city";
  country: string;
  region: string | null;
  city: string | null;
  latitude: number;
  longitude: number;
  photo_count: number;
}

export interface PoorerPicture {
  kept_photo_id: number;
  better_photo_id: number;
  reason: "smaller" | "less_sharp";
}

export interface PrecisionCounts {
  exact: number;
  estimated: number;
  area: number;
  operator: number;
}

/** A drawn preview. The same shape as core.images.service ImageData, without the etag (a preview is never cached). */
export interface PreviewImage {
  data: Blob;
  media_type: "image/webp" | "image/jpeg";
  width: number;
  height: number;
}

/** The last look before Delete marked photos. */
export interface RedXList {
  photos: Page<PhotoSummary>;
  count: number;
  total_bytes: number;
  reasons: RedXReason[];
}

/** Why one photo has the red X, for grouping the last look (CC-012). */
export interface RedXReason {
  photo_id: number;
  reason: "similar" | "copy" | "marked";
  kept_photo_id: number | null;
  kept_name: string | null;
  title: string | null;
  file_size: number | null;
  marked: string | null;
}

export interface RefreshPreview {
  album_id: number;
  join: number;
  leave: number;
  before: number;
  after: number;
}

/** Photos that clearly belong with a photo just corrected, offered for the same fix. */
export interface RelatedGroup {
  kind: "same_original_folder" | "same_camera_same_day";
  heading: string;
  photo_ids: number[];
  date: DateAnswer | null;
  shift: TimeShift | null;
}

/** What Rename archive files would do. */
export interface RenamePreview {
  files_to_rename: number;
  files_unchanged: number;
  sample: NamePreview[];
}

/** What bringing photos back did (CC-088). */
export interface RestoreResult {
  changed: number;
  failed: Failure[];
  waiting: number;
}

export interface RestoredFile {
  root_id: number;
  relative_path: string;
  damaged_copy: string | null;
}

/** One answer the panel offers: the suggestion or another date found. */
export interface ReviewAnswer {
  evidence_id: number | null;
  date: TakenDate;
  label: string;
  is_suggestion: boolean;
}

/** How many photos wait in each list (a photo can be in more than one). */
export interface ReviewCounts {
  quick_review: number;
  needs_review: number;
  problems: number;
  no_idea: number;
  before_1900: number;
  spot_check: number;
  total: number;
}

/** Needs review filters, combined freely. Every key is optional. */
export interface ReviewFilter {
  queue?: ReviewQueue;
  levels?: number[];
  score_min?: number;
  score_max?: number;
  conflict?: boolean;
  flags?: DateFlag[];
  folder_reliability_min?: number;
  related_min?: number;
  camera?: string;
  source_root_id?: number;
  session_id?: string;
  accepted_by?: string;
  status_keywords?: string[];
  review_statuses?: ReviewStatus[];
  filter_id?: number;
}

/** Photos held together by one clue, settled by one decision. */
export interface ReviewGroup {
  group_id: string;
  group_by: GroupBy;
  heading: string;
  photo_count: number;
  suggested: TakenDate | null;
  question: string;
  lowest_score: number | null;
  folder_reliability: number | null;
  shift: TimeShift | null;
}

/** One photo of an open group, with the date it will get. */
export interface ReviewPhoto {
  photo: PhotoSummary;
  current: TakenDate | null;
  will_get: TakenDate | null;
  date_score: number | null;
  date_level: number | null;
  flags: DateFlag[];
}

/** What Apply rotations would do. */
export interface RotationPreview {
  files: number;
  quarter_turns: number;
  straightens: number;
  sample: PhotoSummary[];
}

/** A holiday add_calendar_holidays left out: it falls on the same days as one already in the calendar (CC-017). */
export interface SameDayHoliday {
  library_key: string;
  name: string;
  same_as: string;
}

export interface SampleFile {
  photo_id: number;
  root_id: number;
  relative_path: string;
  found: boolean;
}

export interface SavedFilter {
  filter_id: number;
  name: string;
  description: string | null;
  is_system: boolean;
  used_in_count: number;
  filter: Filter;
  group_by: GroupLevel[];
  sort: SortKey[];
}

export interface SavedFilterInfo {
  filter_id: number;
  name: string;
  description: string | null;
  is_system: boolean;
  used_in_count: number;
}

export interface SavedFilterSaved {
  saved_filter: SavedFilter;
  job_id: number | null;
}

export interface SavedPlace {
  place_id: number;
  name: string;
  latitude: number;
  longitude: number;
  radius_m: number;
  photo_count: number;
}

/** A new saved place (name, latitude and longitude needed) or the keys to change. */
export interface SavedPlaceSpec {
  name?: string;
  latitude?: number;
  longitude?: number;
  radius_m?: number;
}

export interface Schedule {
  utility: UtilityKey;
  options: Record<string, unknown>;
  time_of_day: string;
  days: number[];
  day_of_month: number | null;
  enabled: boolean;
  schedule_id: number;
  next_run: string | null;
  last_run: string | null;
  last_job_id: number | null;
  last_state: JobState | null;
}

/** Any subset of ScheduleSpec except the utility; keys left out are not changed. */
export interface ScheduleChange {
  options?: Record<string, unknown>;
  time_of_day?: string;
  days?: number[];
  day_of_month?: number | null;
  enabled?: boolean;
}

export interface ScheduleSpec {
  utility: UtilityKey;
  options: Record<string, unknown>;
  time_of_day: string;
  days: number[];
  day_of_month: number | null;
  enabled: boolean;
}

export interface SchedulerStatus {
  running: boolean;
  last_seen: string | null;
  running_job_id: number | null;
  waiting: WaitingWork[];
}

export interface ScoreChangeExample {
  photo: PhotoSummary;
  old_score: number | null;
  new_score: number;
  old_level: number | null;
  new_level: number;
}

export interface ScoreProfile {
  name: string;
  weights: ScoreWeights;
  is_standard: boolean;
}

/** Every number the scorer uses. Keys of standalone (worth on their own, 0 to 100): person_confirmed, camera_exif, tool_exif, video_local_utc, video_alone, gps, iptc, xmp, sidecar, partial_exif, filename_full, folder_day, folder_year_month, filename_year_month, typed_before_digital, folder_year, folder_year_range, sidecar_from_modified, os_copy_date, os_alone, sibling_exif (CC-057: the EXIF date of a copy beside the original, 85). */
export interface ScoreWeights {
  standalone: Record<string, number>;
  agree_max: number;
  disagree_max: number;
  copy_agree: number;
  filename_folder_agree: number;
  folder_reliability_swing: number;
  weak_agree_max: number;
  folder_disagree_max: number;
  after_disk_penalty: number;
  names_cap: number;
  auto_accept: number;
  level_2_min: number;
  level_3_min: number;
  digital_era_year: number;
  needs_person_before: number;
}

export interface ScoreWeightsSaved {
  weights: ScoreWeights;
  rescore_job_id: number | null;
}

/** A piece of plain-words search that was understood ("Place: Italy"). */
export interface SearchChip {
  label: string;
  rule: FilterRule;
}

export interface SearchSuggestion {
  kind: "place" | "year" | "month" | "tag" | "album" | "camera" | "original_folder" | "saved_filter" | "text";
  label: string;
  count: number;
  rule: FilterRule | null;
  filter_id: number | null;
}

export interface SettlePreview {
  groups: DuplicateGroupSummary[];
  photos_kept: number;
  blanks_filled: number;
  folders_added: number;
  copies_deleted: number;
  failed: Failure[];
}

/** One of the four folders as the operator chose it (CC-059). */
export interface SetupFolder {
  kind: SetupKind;
  name: string;
  path: string;
}

/** What a chosen folder is like now; nothing is changed by looking (CC-059). */
export interface SetupFolderCheck {
  kind: SetupKind;
  name: string;
  path: string;
  exists: boolean;
  files: number;
  folders: number;
  counted_all: boolean;
  free_bytes: number | null;
  problem: string | null;
  in_use: boolean;
  there: boolean;
}

/** Whether the first-start setup is needed, and the four folders (CC-059). */
export interface SetupState {
  needed: boolean;
  archived_files: number;
  base: string;
  folders: SetupFolderCheck[];
  database: DatabasePlace;
}

export interface ShiftRow {
  photo_id: number;
  old: TakenDate;
  new: TakenDate;
}

export interface SidecarAction {
  name: string;
  action: "updated" | "copied_unchanged" | "companion_xmp" | "not_exported";
}

/** CC-074: what a photo and its notes file disagree on. notes_file is the file's name only (no folder). */
export interface SidecarConflict {
  photo_id: number;
  notes_file: string | null;
  fields: SidecarField[];
}

/** CC-074: one detail on which a photo and its notes file (sidecar) disagree, both values as display text. */
export interface SidecarField {
  field: string;
  label: string;
  photo_value: string | null;
  notes_value: string | null;
}

export interface SidecarInfo {
  sidecar_id: number;
  kind: SidecarKind;
  file_name: string;
  link_strength: "locked" | "probable" | "weak" | "none";
  is_stale: boolean;
  version_kind: "original" | "exported" | "checked_in";
  size: number;
  sha256: string;
  session_id: string | null;
  read: string;
  not_kept: string | null;
  kept_as_version?: boolean;
}

export interface SidecarLink {
  file_name: string;
  kind: string;
  strength: "locked" | "probable" | "weak";
  stale: boolean;
}

/** CC-074: a settled sidecar conflict. Pass merge_id to undo_merge; left are the details still open. */
export interface SidecarSettled {
  merge_id: number;
  settled: string[];
  left: string[];
}

/** What the Similar photos window shows under each photo (CC-100); the date and time are photo.taken. */
export interface SimilarFacts {
  has_time: boolean;
  camera: string | null;
  place: string | null;
}

/** One stack, as the grid's badge and the stack list show it. */
export interface SimilarGroup {
  group_id: number;
  pick_photo_id: number | null;
  status: GroupStatus;
  count: number;
  first_taken: string | null;
}

/** A stack with its members, closest to the pick first. */
export interface SimilarGroupDetail {
  group_id: number;
  pick_photo_id: number | null;
  status: GroupStatus;
  count: number;
  first_taken: string | null;
  members: SimilarSimilarMember[];
}

export interface SimilarPhoto {
  photo: PhotoSummary;
  closeness_bits: number;
  facts: SimilarFacts;
  why_not_stacked: string | null;
}

export interface SimilarSettings {
  on_import: boolean;
  time_window_seconds: 2 | 10 | 60 | 120 | 600;
  threshold_bits: number;
}

/** Any subset of SimilarSettings; keys left out are not changed. */
export interface SimilarSettingsChange {
  on_import?: boolean;
  time_window_seconds?: 2 | 10 | 60 | 120 | 600;
  threshold_bits?: number;
}

/** A burst or near-copy found in an import waiting for approval (the Similar shots view). */
export interface SimilarShotGroup {
  group_id: number;
  session_id: string;
  suggested_photo_id: number | null;
  looks_like_archived: boolean;
  status: GroupStatus;
  members: CopiesSimilarMember[];
}

export interface SimilarSimilarMember {
  photo: PhotoSummary;
  closeness_bits: number;
  decision: Decision | null;
  facts: SimilarFacts;
}

export interface SortKey {
  field: SortField;
  descending: boolean;
}

export interface SourceChoice {
  root_id: number;
  review_first?: boolean;
  make_album?: boolean;
  add_to_album?: number;
}

export interface SourcePreview {
  root_id: number;
  name: string;
  photos: number;
  videos: number;
  sidecars: number;
  unpaired_sidecars: number;
  skipped: number;
  already_imported: number;
  not_imported_before?: number;
  skipped_before?: number;
  straight_to_archive: number;
  waiting_for_approval: number;
  new_album: string | null;
  album_folders: number;
  make_album: boolean;
  album_name: string;
  album_clash: AlbumClash | null;
  bytes: number;
}

export interface SpokenText {
  text: string;
  heard: boolean;
  audio_seconds: number;
  seconds_taken: number;
}

export interface StorageRoot {
  root_id: number;
  kind: RootKind;
  name: string;
  position: number | null;
  fill_limit_pct: number | null;
  status: RootStatus;
  volume_label: string | null;
  located_here: boolean;
  used_bytes: number | null;
  free_bytes: number | null;
  first_year: number | null;
  last_year: number | null;
}

/** Only the keys given are changed. */
export interface StorageRootChanges {
  name?: string;
  position?: number;
  fill_limit_pct?: number;
  status?: RootStatus;
}

/** A new root. kind is archive, video, prior_revision, delete_vault, backup or favourites. */
export interface StorageRootSpec {
  kind: RootKind;
  name: string;
  position?: number | null;
  fill_limit_pct?: number | null;
}

export interface StraightenAngle {
  angle: number;
  confident: boolean;
}

/** Accept one suggestion; give latitude and longitude when the pin was moved first. */
export interface SuggestionApproval {
  suggestion_id: number;
  latitude?: number;
  longitude?: number;
}

export interface TableCount {
  table: string;
  rows: number;
  action: TableAction;
}

export interface TableReport {
  table: string;
  old_rows: number;
  new_rows: number;
  action: TableAction;
  matches: boolean;
}

export interface TagAlbumsPreview {
  albums_to_create: number;
  names: string[];
}

export interface TagCount {
  tag_path: string;
  name: string;
  count: number;
  has_children: boolean;
}

/** A taken date. value is ISO 8601 at its precision: '2019', '2019-06', '2019-06-14', '2019-06-14T18:32:05'. It is camera local time; utc_offset is given when known. is_limit means the date is only an upper limit ("before <value>"). */
export interface TakenDate {
  value: string;
  precision: Precision;
  utc_offset?: string | null;
  source: DateSource;
  is_limit?: boolean;
}

/** What a screen needs to build a thumbnail address it can cache for ever. */
export interface ThumbnailAddress {
  photo_id: number;
  file_hash: string;
  thumbnail_version: number;
  sizes: ImageSize[];
}

/** This machine's thumbnail cache. */
export interface ThumbnailCacheInfo {
  used_bytes: number;
  files: number;
  limit_mb: number;
}

/** Tidying a delete vault into its own folder (CC-026). place and folder are shown to the operator, who chose the place (an exception to D-30 the operator asked for). */
export interface TidyPreview {
  root_id: number;
  needed: boolean;
  files: number;
  missing: number;
  place: string;
  folder: string;
}

/** An amount to move a date by, each part signed: {"hours": 3} or {"years": -1}. Parts left out are 0; at least one part must be non-zero. */
export interface TimeShift {
  years?: number;
  months?: number;
  days?: number;
  hours?: number;
  minutes?: number;
  seconds?: number;
}

export interface TimeShiftPreview {
  rows: Page<ShiftRow>;
  count: number;
  failed: Failure[];
}

/** A toggle's result: whether the flag was added to all or removed from all. */
export interface ToggleResult {
  changed: number;
  failed: Failure[];
  action: "added" | "removed";
}

export interface TouchupResult {
  changed: number;
  failed: Failure[];
  kept_own: number;
}

export interface Touchups {
  water_type: WaterType;
  depth: number;
  strength: number;
  warmth: number;
  tint: number;
  brightness: number;
  contrast: number;
  saturation: number;
}

/** Any subset of Touchups; keys left out are not changed. */
export interface TouchupsChange {
  water_type?: WaterType;
  depth?: number;
  strength?: number;
  warmth?: number;
  tint?: number;
  brightness?: number;
  contrast?: number;
  saturation?: number;
}

export interface Track {
  name: string;
  kind: "gpx" | "app";
  points: number;
  first: string | null;
  last: string | null;
}

export interface TrackPoint {
  timestamp: string;
  latitude: number;
  longitude: number;
  accuracy_m: number | null;
  track_name: string;
}

/** One sidebar node. node_ref is opaque; get_node_filter turns it into a filter. */
export interface TreeNode {
  node_ref: string;
  label: string;
  count: number;
  has_children: boolean;
}

export interface UnderwaterCheck {
  photo: PhotoSummary;
  reason: string;
}

export interface UnderwaterFix {
  photo_id: number;
  on: boolean;
  recognised: boolean;
  measured: Touchups | null;
  touchups: Touchups | null;
  touched_by_operator: boolean;
  needs_check: boolean;
  check_reason: string | null;
  dive_key: string | null;
  depth_map_ready: boolean;
}

/** Photos given the fix, and the job working out depth maps not yet made (None when all were ready). */
export interface UnderwaterFixResult {
  changed: number;
  failed: Failure[];
  job_id: number | null;
}

export interface UnderwaterModel {
  downloaded: boolean;
  name: string;
  licence: string;
  size_bytes: number;
  download_job_id: number | null;
}

/** A better copy of an archived photo found at import (Upgrade Review). */
export interface UpgradeCandidate {
  candidate_id: number;
  photo: PhotoSummary;
  incoming_file_name: string;
  incoming_folder: string;
  session_id: string;
  current_score: number | null;
  incoming_score: number | null;
  incoming_taken: TakenDate | null;
  date_changes: boolean;
}

/** One utility as the Utilities window lists it. */
export interface Utility {
  utility: UtilityKey;
  name: string;
  group: UtilityGroup;
  description: string;
  owner: string;
  can_run: boolean;
  can_schedule: boolean;
  has_preview: boolean;
  feature: Feature | null;
  last_job_id: number | null;
  last_run: string | null;
  last_state: JobState | null;
  found_problems: boolean;
}

/** What Empty the vault would erase: files not yet purged. */
export interface VaultPurgePreview {
  files: number;
  total_bytes: number;
  oldest_deleted: string | null;
}

/** The safety copy of the database made when a new version of the app first opens it (CC-091). */
export interface VersionCopy {
  problem: string | null;
  folder: string;
}

/** The video converter: the computer's own ffmpeg (nothing is bundled). platform says which computer the engine runs on ("linux", "windows", "mac", "other"), so the screen gives the right way to get it. */
export interface VideoConverter {
  state: VideoConverterState;
  platform: "linux" | "windows" | "mac" | "other";
}

/** A video's own file, for the web layer to stream with range requests (CC-070). */
export interface VideoFile {
  path: string;
  size: number;
  media_type: string;
}

/** How a video can play (CC-075). media_type is the file's type with its codecs ('video/mp4; codecs="hvc1.1.6.L120.90, mp4a.40.2"'), for the screen to ask its browser (canPlayType, MediaCapabilities); plays_in_app says whether the desktop app's own Chromium plays it (never HEVC, AVI or WMV); can_convert whether a playable copy can be made here (the computer's ffmpeg can), served at videoPlayPath(photo_id, size) with converted_media_type. Codecs are ffmpeg's names ("hevc", "h264"); None when unknown (no ffmpeg). */
export interface VideoPlayback {
  photo_id: number;
  media_type: string;
  video_codec: string | null;
  audio_codec: string | null;
  width: number | null;
  height: number | null;
  duration_seconds: number | null;
  plays_in_app: boolean;
  can_convert: boolean;
  converted_media_type: string;
}

export interface ViewerTab {
  tab_id: number;
  title: string;
  node_ref: string | null;
  filter: Filter | null;
  group_by: GroupLevel[];
  sort: SortKey[];
  selection: number[];
  scroll_anchor: number | null;
  pinned: boolean;
  position: number;
}

export interface ViewerTabChange {
  title?: string;
  node_ref?: string | null;
  filter?: Filter | null;
  group_by?: GroupLevel[];
  sort?: SortKey[];
  selection?: number[];
  scroll_anchor?: number | null;
  pinned?: boolean;
  position?: number;
}

export interface VoiceModelOption {
  size: VoiceModelSize;
  name: string;
  size_bytes: number;
  licence: string;
  host: string;
}

export interface VoiceTyping {
  can_run: boolean;
  why_not: string | null;
  installed: VoiceModelSize | null;
  installed_bytes: number | null;
  recommended: VoiceModelSize;
  options: VoiceModelOption[];
  download_job_id: number | null;
  language: string;
}

/** An import with photos waiting for approval (a tab in the Waiting for approval window). */
export interface WaitingImport {
  session_id: string;
  started: string;
  source_name: string | null;
  waiting: number;
}

/** A photo waiting for approval, with where it will go. */
export interface WaitingPhoto {
  photo: PhotoSummary;
  date_folder: string;
  new_file_name: string;
  reason: string | null;
  has_similar: boolean;
  staged_in: string;
  album: string | null;
}

export interface WaitingWork {
  utility: UtilityKey;
  count: number;
}

/** A folder chosen under Utilities › Watched folders, with its own settings (CC-077). */
export interface WatchedFolder {
  watch_id: number;
  root_id: number;
  name: string;
  folder: string | null;
  is_reachable: boolean;
  new_photo_count: number | null;
  album_mode: WatchedAlbumMode;
  album_id: number | null;
  album_name: string | null;
  album_clash: AlbumClash | null;
  originals: OriginalsMode;
  owner_id: number;
  review_first: boolean;
  run_when: WatchedWhen;
  enabled: boolean;
  last_run: string | null;
  last_run_words: string | null;
}

/** Any of a watched folder's settings; keys left out are not changed. */
export interface WatchedFolderChanges {
  name?: string;
  album_mode?: WatchedAlbumMode;
  album_id?: number | null;
  originals?: OriginalsMode;
  owner_id?: number;
  review_first?: boolean;
  run_when?: WatchedWhen;
  enabled?: boolean;
}

/** The Watched folders utility's list and its last run. */
export interface WatchedFolders {
  folders: WatchedFolder[];
  review_available: boolean;
  last_job_id: number | null;
  last_run: string | null;
  last_run_words: string[];
}

/** What new weights would do, before anything changes. */
export interface WeightsPreview {
  photos_rescored: number;
  moves: LevelMove[];
  more_auto_accepted: number;
  examples: ScoreChangeExample[];
}

/** The next zoom level the world map can add, for the whole world (CC-099), up to zoom 10. */
export interface WorldMapMore {
  zoom: number;
  size_bytes: number;
  state: "available" | "downloading" | "stopped";
  downloaded_bytes: number;
  job_id: number | null;
  problem: string | null;
  offline: boolean;
}

/** The world map is downloaded the first time the map is opened, after asking (CC-098, CC-099). */
export interface WorldMapOffer {
  state: "on_computer" | "not_downloaded" | "downloading" | "stopped" | "unavailable";
  size_bytes: number;
  downloaded_bytes: number;
  job_id: number | null;
  problem: string | null;
  offline: boolean;
  max_zoom: number | null;
  build: string | null;
  more: WorldMapMore | null;
}

export interface WriteError {
  photo_id: number;
  file_name: string;
  code: string;
  reason: string;
}

export interface WritePreview {
  files: number;
  videos: number;
  sidecars: number;
  by_kind: Record<string, number>;
}

/** One run of the write job (its log line). */
export interface WriteRun {
  job_id: number;
  state: JobState;
  started: string | null;
  finished: string | null;
  scope: WriteScope;
  files_total: number;
  files_written: number;
  errors: number;
}

/** Which files a write covers: everything pending, chosen photos, or a saved filter's photos. Only pending changes are written in every case. */
export interface WriteScope {
  kind: "pending" | "photo_ids" | "filter_id";
  photo_ids?: number[];
  filter_id?: number;
}

export interface YearCount {
  year: number;
  count: number;
}

/** Each published function, keyed like its address: POST API_BASE/<key> with params as the
 * JSON body. Functions whose result holds `data: Blob` answer with the image bytes as the body
 * and the other values in X-Image-<Name> headers. images/get_thumbnail and images/get_image
 * are served only at imagePath(), as GET; images/get_video only at videoPath(), as GET/HEAD
 * with range requests. */
export interface ApiFunctions {
  /** Begin signing in to Google Photos in Google's own window (OAuth). */
  "albumexport/create_google_sign_in": { params: {  }; result: GoogleSignInLink };
  /** Sign out of Google Photos: the tokens are removed from the keyring. */
  "albumexport/delete_google_sign_in": { params: {  }; result: GoogleAccount };
  /** An album's export settings and how many members are new, changed or gone since the last Refresh. */
  "albumexport/get_album_export": { params: { album_id: number }; result: AlbumExport };
  /** Whether the app is signed in to Google Photos, and as whom (Settings › Accounts). */
  "albumexport/get_google_account": { params: {  }; result: GoogleAccount };
  /** Every album with export on, in album tree order, with its new, changed and gone counts. */
  "albumexport/list_exported_albums": { params: { cursor?: string | null; page_size?: number | null }; result: Page<AlbumExport> };
  /** Show the names copies would get with a naming mode and template, before saving it. */
  "albumexport/preview_copy_names": { params: { album_id: number; mode: CopyNameMode; template?: string | null }; result: CopyNamePreview };
  /** What Rebuild would do: every copy the album made removed, every current member copied again. */
  "albumexport/preview_rebuild_export": { params: { album_id: number }; result: ExportPlan };
  /** What Refresh would do: copies to add and replace and, with sync deletions, copies to put back and remove. */
  "albumexport/preview_refresh_export": { params: { album_id: number }; result: ExportPlan };
  /** Finish signing in with the code Google handed back. */
  "albumexport/set_google_sign_in_code": { params: { state: string; code: string }; result: GoogleAccount };
  /** Delete every copy the album made and export again from its current members (Rebuild). */
  "albumexport/start_rebuild_export": { params: { album_id: number }; result: number };
  /** Refresh every album with export on (the Refresh all exports utility). */
  "albumexport/start_refresh_all_exports": { params: {  }; result: number };
  /** Bring an album's copies up to date (Refresh). */
  "albumexport/start_refresh_export": { params: { album_id: number; remove_files?: string[] | null }; result: number };
  /** Change an album's export settings; keys left out stay as they are. */
  "albumexport/update_album_export": { params: { album_id: number; changes: AlbumExportChange }; result: AlbumExport };
  /** Add a change to the end of a draft. Nothing in the tree changes. */
  "albums/add_album_draft_change": { params: { draft_id: string; change: NewDraftChange }; result: AlbumDraft };
  /** Add photos to an album (key A, the preview window, Import History, the suggestions strip, a drop). */
  "albums/add_to_album": { params: { album_id: number; photo_ids: number[] }; result: BatchResult };
  /** Check changed or newly imported photos against every smart album, never the whole archive. */
  "albums/check_filter_albums_for_photos": { params: { photo_ids: number[] }; result: FilterAlbumCheck };
  /** Make an album anywhere in the tree (New album, New smart album, + New album in the picker). */
  "albums/create_album": { params: { album: NewAlbum }; result: AlbumDetail };
  /** Start a draft: changes collected and applied together on Write (the Albums tab saves at once, D-44). */
  "albums/create_album_draft": { params: {  }; result: AlbumDraft };
  /** New folder here (CC-067): an empty folder inside a folder of a folder-tree album ('' the top). */
  "albums/create_album_folder": { params: { album_id: number; parent: string; name: string }; result: AlbumFolder };
  /** Save as smart album (from the filter bar): a smart album whose own rules are a copy of the filter. */
  "albums/create_album_from_filter": { params: { name: string; filter: Filter; parent_id: number | null; group_by?: GroupLevel[] | null }; result: AlbumDetail };
  /** Make a separate album from a generated sub-album ("Spain 2025, Nerja"). */
  "albums/create_album_from_generated": { params: { album_id: number; keys: string[]; name?: string | null }; result: AlbumDetail };
  /** Create albums for selected groups: one hand-picked album per group, named from the heading ("Christmas 2025" from the holiday's name template). */
  "albums/create_albums_from_groups": { params: { filter: Filter | null; group_by: GroupLevel[]; groups: string[][]; parent_id: number | null }; result: AlbumsMade };
  /** Make album from this tag: a deliberate action, never automatic. */
  "albums/create_albums_from_tag": { params: { tag_path: string; membership: Membership; parent_id: number | null; mirror_branch: boolean }; result: AlbumsMade };
  /** The one album an import makes for a folder tree it brought in, when the operator ticked "Make an album from its folders" (called by C5; CC-008, CC-064). */
  "albums/create_folder_tree_album": { params: { session_id: string; original_folder: string; name?: string | null; add_to?: number | null }; result: AlbumDetail };
  /** Delete an album and every album below it. Photos stay in the archive. */
  "albums/delete_album": { params: { album_id: number }; result: AlbumDeleteResult };
  /** Merge into: add the album's photos to the target album, then delete it. */
  "albums/delete_album_by_merging": { params: { album_id: number; into_album_id: number }; result: AlbumMergeResult };
  /** Discard: throw a draft away; nothing in the tree changes. */
  "albums/delete_album_draft": { params: { draft_id: string }; result: null };
  /** Remove empty folder (CC-067): take away a folder that holds no photo, nor any folder inside it. */
  "albums/delete_album_folder": { params: { album_id: number; folder: string }; result: null };
  /** Albums whose name contains the text, for the picker's search and phone search. */
  "albums/find_albums": { params: { text: string; include_filter_albums?: boolean; cursor?: string | null; page_size?: number | null }; result: Page<AlbumNode> };
  /** One album with every setting and its counts. */
  "albums/get_album": { params: { album_id: number }; result: AlbumDetail };
  /** The photo an album shows as its cover (CC-062), on the cover wall and in the album list. */
  "albums/get_album_cover": { params: { album_id: number }; result: PhotoSummary | null };
  /** One draft with its changes in order. */
  "albums/get_album_draft": { params: { draft_id: string }; result: AlbumDraft };
  /** Drafts not yet written or discarded, newest first, so the editor can reopen one after a restart. */
  "albums/list_album_drafts": { params: { cursor?: string | null; page_size?: number | null }; result: Page<AlbumDraft> };
  /** The photos in one folder of a folder-tree album (and in the folders inside it, with include_below), in the album's order (CC-067). The grid itself uses the filter rule album_folder. */
  "albums/list_album_folder_photos": { params: { album_id: number; folder: string; include_below?: boolean; cursor?: string | null; page_size?: number | null }; result: Page<number> };
  /** A folder-tree album's folders, as a tree, for the album list's tree and the Folders view (CC-067). */
  "albums/list_album_folders": { params: { album_id: number }; result: AlbumFolder[] };
  /** An album's history, newest first, including after it was deleted. */
  "albums/list_album_history": { params: { album_id: number; cursor?: string | null; page_size?: number | null }; result: Page<AlbumHistoryEntry> };
  /** The photos of an album: its own, or with everything below it (the view switch). */
  "albums/list_album_photos": { params: { album_id: number; include_sub_albums?: boolean; sort?: SortKey[] | null; cursor?: string | null; page_size?: number | null }; result: Page<PhotoSummary> };
  /** The suggestions strip: photos that match the album's suggestion filter but are not in it yet. */
  "albums/list_album_suggestions": { params: { album_id: number; cursor?: string | null; page_size?: number | null }; result: Page<PhotoSummary> };
  /** Every album, in the tree's order, with how it takes photos: for the Add to album picker (CC-069). */
  "albums/list_album_targets": { params: {  }; result: AlbumTarget[] };
  /** One level of the album tree, in the operator's order: the top level when parent_id is None. */
  "albums/list_albums": { params: { parent_id?: number | null; include_filter_albums?: boolean; cursor?: string | null; page_size?: number | null }; result: Page<AlbumNode> };
  /** The generated sub-albums of a grouped smart album, one level at a time (keys None is the first). */
  "albums/list_generated_sub_albums": { params: { album_id: number; keys?: string[] | null; cursor?: string | null; page_size?: number | null }; result: Page<GeneratedAlbum> };
  /** Every album a photo is in and why (never more than a few hundred). */
  "albums/list_photo_albums": { params: { photo_id: number }; result: PhotoAlbum[] };
  /** The Pinned section, also shown first on the phone, by name. */
  "albums/list_pinned_albums": { params: { cursor?: string | null; page_size?: number | null }; result: Page<AlbumNode> };
  /** Hand-picked albums photos were most recently added to, newest first (the top of the Add to album window). */
  "albums/list_recent_albums": { params: { cursor?: string | null; page_size?: number | null }; result: Page<AlbumNode> };
  /** Changes waiting: each change with its effect and knock-on effects, any rule it breaks, and the live count and thumbnails for album_ref (the selected album) after the draft. */
  "albums/preview_album_draft": { params: { draft_id: string; album_ref?: string | null }; result: DraftPreview };
  /** What Merge into would do: how many photos are new to the target. */
  "albums/preview_album_merge": { params: { album_id: number; into_album_id: number }; result: AlbumMergeResult };
  /** What a move would change before it is made, including smart albums whose rules see new photos. */
  "albums/preview_album_move": { params: { album_id: number; parent_id: number | null }; result: AlbumMoveImpact };
  /** How many albums Make album from this tag would create, before it does ("This creates 37 albums"). */
  "albums/preview_albums_from_tag": { params: { tag_path: string; mirror_branch: boolean }; result: TagAlbumsPreview };
  /** What deleting an album and its branch would take away, before it is done. */
  "albums/preview_delete_album": { params: { album_id: number }; result: AlbumDeletePreview };
  /** How many photos would join or leave a smart album if it were re-run now. */
  "albums/preview_refresh_filter_album": { params: { album_id: number }; result: RefreshPreview };
  /** Take one change back out of a draft. */
  "albums/remove_album_draft_change": { params: { draft_id: string; seq: number }; result: AlbumDraft };
  /** Take photos out of a hand-picked album, or out of a folder-tree album they were put in (CC-069); they stay in the archive. */
  "albums/remove_from_album": { params: { album_id: number; photo_ids: number[] }; result: BatchResult };
  /** Set as album cover (CC-062): choose the photo the album shows, or None to go back to its first photo. */
  "albums/set_album_cover": { params: { album_id: number; photo_id: number | null }; result: PhotoSummary | null };
  /** Move to folder (CC-067), or put photos in a folder (CC-069): put photos in a folder of a folder-tree album. */
  "albums/set_album_folder": { params: { album_id: number; photo_ids: number[]; folder: string }; result: FolderMoveResult };
  /** Change kind: hand-picked to smart (with its new rules) or smart to hand-picked. */
  "albums/set_album_membership": { params: { album_id: number; membership: Membership; rules?: Filter | null }; result: AlbumDetail };
  /** Use this order: the given photos first, in this order; the album's other photos follow in their old order. */
  "albums/set_album_order": { params: { album_id: number; photo_ids: number[] }; result: BatchResult };
  /** Move an album (and everything below it) under another album, or to the top; position orders it among the siblings. */
  "albums/set_album_parent": { params: { album_id: number; parent_id: number | null; position?: number | null }; result: AlbumDetail };
  /** Pin or unpin an album. Allowed on protected albums. */
  "albums/set_album_pinned": { params: { album_id: number; pinned: boolean }; result: AlbumDetail };
  /** Switch Protect on or off. Recorded in history as protect or unprotect. */
  "albums/set_album_protected": { params: { album_id: number; protected: boolean }; result: AlbumDetail };
  /** Who can see it (CC-019): the people the album is shared with, besides the operator. */
  "albums/set_album_shared_with": { params: { album_id: number; person_ids: number[] }; result: AlbumDetail };
  /** Refresh: re-run a smart album by hand (rules based on the passing of time, or repair). */
  "albums/start_refresh_filter_album": { params: { album_id: number }; result: number };
  /** Refresh every smart album at once (Refresh filter albums utility, CC-004 item 25). */
  "albums/start_refresh_filter_albums": { params: {  }; result: number };
  /** Ctrl+Z on the Albums tab: reverse the newest tree change (move, rename, convert, protect, merge or delete) made by this user. */
  "albums/undo_album_change": { params: { album_id?: number | null }; result: AlbumHistoryEntry };
  /** Rename an album or change its settings (a smart album's rules, grouping, Write as tags, suggestion filter, sort, tag target, export settings). */
  "albums/update_album": { params: { album_id: number; changes: AlbumChange }; result: AlbumDetail };
  /** Rename folder (CC-067): a folder of a folder-tree album gets a new name. */
  "albums/update_album_folder": { params: { album_id: number; folder: string; name: string }; result: AlbumFolder };
  /** Write (Ctrl+S): apply every change of a draft in order, in one transaction, then delete the draft. */
  "albums/update_albums_from_draft": { params: { draft_id: string }; result: DraftWriteResult };
  /** Approve photos waiting for approval: file them into the archive (key A, Approve all Good). */
  "archive/approve_waiting_photos": { params: { photo_ids: number[] }; result: number };
  /** The archive file name template and the placeholders it may use. */
  "archive/get_filename_template": { params: {  }; result: FilenameTemplate };
  /** Where a photo's original and its archive (or delete vault) copy are on this computer (CC-056). */
  "archive/get_photo_files": { params: { photo_id: number }; result: PhotoFiles };
  /** Imports that still have photos waiting for approval, oldest first. */
  "archive/list_waiting_imports": { params: { cursor?: string | null; page_size?: number | null }; result: Page<WaitingImport> };
  /** The photos of one import still waiting for approval, in date-folder order. */
  "archive/list_waiting_photos": { params: { session_id: string; cursor?: string | null; page_size?: number | null }; result: Page<WaitingPhoto> };
  /** Sample names a template would give, before saving it: up to 20 photos, the given ones or a mix. */
  "archive/preview_filename_template": { params: { template: string; photo_ids?: number[] | null }; result: NamePreview[] };
  /** How many archive files Rename archive files would rename to the current template, with a sample. */
  "archive/preview_rename_archive_files": { params: {  }; result: RenamePreview };
  /** Reject photos waiting for approval: they get the red X and go to the delete vault (key D). */
  "archive/reject_waiting_photos": { params: { photo_ids: number[] }; result: number };
  /** Change the archive file name template. */
  "archive/set_filename_template": { params: { template: string }; result: FilenameTemplate };
  /** Say whose photos these are, for photos already in the archive or waiting for approval (CC-004). */
  "archive/set_photo_owner": { params: { photo_ids: number[]; person_id: number }; result: BatchResult };
  /** Rename every archive file to the current template (Rename archive files utility). */
  "archive/start_rename_archive_files": { params: {  }; result: number };
  /** Whether audit entries older than the threshold have built up. */
  "audit/get_audit_reminder": { params: {  }; result: AuditReminder };
  /** One audit entry. */
  "audit/get_change": { params: { change_id: number }; result: Change };
  /** Audit entries, newest first, filtered by photo or album, field, source and dates. */
  "audit/list_changes": { params: { photo_id?: number | null; album_id?: number | null; field?: string | null; source?: Source | null; date_from?: string | null; date_to?: string | null; cursor?: string | null; page_size?: number | null }; result: Page<Change> };
  /** The files an import found that did not become photos, optionally one outcome only. */
  "audit/list_import_log": { params: { session_id: string; outcome?: "duplicate" | "filtered" | "skipped" | "error" | null; cursor?: string | null; page_size?: number | null }; result: Page<ImportLogRow> };
  /** How many audit entries and import log rows are older than a cutoff day. */
  "audit/preview_purge_audit": { params: { cutoff: string }; result: AuditPurgePreview };
  /** Set the reminder threshold in years (1 to 50; two by default). */
  "audit/set_audit_reminder_years": { params: { years: number }; result: AuditReminder };
  /** Export every audit entry and import log row before a cutoff day to a file. */
  "audit/start_export_audit": { params: { cutoff: string }; result: number };
  /** Remove audit entries and import log rows before a cutoff day, after they were exported. */
  "audit/start_purge_audit": { params: { cutoff: string; export_job_id: number }; result: number };
  /** Whether a place can hold the backup, and whether it is on the library's own disk. Never writes. */
  "backup/check_backup_place": { params: { location: string }; result: BackupPlaceCheck };
  /** After a refusal (older or different database): keep everything in the backup folder and back this database up as a separate line of snapshots from now on. */
  "backup/create_backup_line": { params: {  }; result: BackupStatus };
  /** This computer's backup settings (the folder, schedule, speed and history). */
  "backup/get_backup_settings": { params: {  }; result: BackupSettings };
  /** How the backup stands, in plain words. */
  "backup/get_backup_status": { params: {  }; result: BackupStatus };
  /** Where the backup could go: a folder PyPhotoOrganizer-Backup at the top of the connected disk with the most room that is not a disk the library is on (CC-077); made by set_backup_place(disk, make_folder=True) (CC-078). Never writes. */
  "backup/get_backup_suggestion": { params: {  }; result: BackupPlace };
  /** The snapshots in the backup folder, newest first (every line), for Restore…. */
  "backup/list_backup_snapshots": { params: { cursor?: string | null; page_size?: number | null }; result: Page<BackupSnapshot> };
  /** What the next backup would copy, and how long it may take (the first backup's estimate). */
  "backup/preview_backup": { params: {  }; result: BackupEstimate };
  /** Bring back the backup's good copy of one file of this computer that no longer matches its record ("Restore this file from the backup"). The damaged file is kept beside it, renamed. */
  "backup/restore_file_from_backup": { params: { root_id: number; relative_path: string }; result: RestoredFile };
  /** Choose the backup folder (a mounted share of the home server, or a disk). */
  "backup/set_backup_folder": { params: { location: string }; result: BackupStatus };
  /** Later, in "Where should your backup go?": the window is not shown again at start, and the main window's reminder shows (status remind) until a folder is chosen. */
  "backup/set_backup_later": { params: {  }; result: BackupStatus };
  /** Answer "Which folder should the backup be in?": the folder check_backup_place names becomes the backup folder, used exactly as it is (CC-078). The app makes a folder only for a whole disk with make_folder (exactly one: <disk>/PyPhotoOrganizer-Backup), or the one folder typed whose parent is there. Nothing is backed up by this call. */
  "backup/set_backup_place": { params: { location: string; same_disk_ok?: boolean; make_folder?: boolean }; result: BackupStatus };
  /** Change the schedule, speed, history kept, deleted-file grace, check interval or reminder. */
  "backup/set_backup_settings": { params: { changes: BackupSettingsChanges }; result: BackupSettings };
  /** Check the whole backup now: read every file in the backup folder and compare its SHA-256 (job backup_check; resumable). A damaged or missing file is copied again from this computer when it still has it, and reported. */
  "backup/start_backup_check": { params: {  }; result: number };
  /** Back up now, in the background (job backup_database; resumable). */
  "backup/start_backup_now": { params: {  }; result: number };
  /** Restore a snapshot into a new folder (never over the library in use) and prove it (job backup_restore): the database and every file, each checked by its SHA-256; then the copy is opened and its counts, albums, dates and file hashes compared. The result is a RestoreCheck. The restored database finds its files in the new folder. */
  "backup/start_restore": { params: { snapshot_id: string; location: string }; result: number };
  /** Accept the changes of check-outs waiting In review. */
  "checkout/approve_check_in": { params: { check_out_ids: number[] }; result: BatchResult };
  /** Keep an exported copy that came back through an import, edited in another program, as a new version of its photo (CC-080: "Keep as a new version of this photo"). */
  "checkout/approve_new_version": { params: { file_ids: number[] }; result: BatchResult };
  /** One check-out with its status and outcome. */
  "checkout/get_check_out": { params: { check_out_id: number }; result: CheckOut };
  /** Where the newest export went (CC-061), for "Last export: <folder> · Show folder". */
  "checkout/get_last_export": { params: {  }; result: LastExport | null };
  /** The sidecar types written on export (standard XMP by default). */
  "checkout/get_sidecar_formats": { params: {  }; result: string[] };
  /** What came back changed, field by field ("Date: 2013-07-20 → 2014-07-20"), with conflicts flagged. */
  "checkout/list_check_in_changes": { params: { check_out_id: number; cursor?: string | null; page_size?: number | null }; result: Page<CheckInChange> };
  /** Check-outs, newest first, optionally only one status or one photo. */
  "checkout/list_check_outs": { params: { status?: CheckOutStatus | null; photo_id?: number | null; cursor?: string | null; page_size?: number | null }; result: Page<CheckOut> };
  /** Which of these photos are checked out now (CC-060), for the Checked out badge on every grid. */
  "checkout/list_checked_out_photos": { params: { photo_ids: number[] }; result: number[] };
  /** Every export, newest first, optionally for one photo. */
  "checkout/list_export_log": { params: { photo_id?: number | null; cursor?: string | null; page_size?: number | null }; result: Page<ExportRecord> };
  /** What an export would write for each photo: the image and each sidecar, with warnings. */
  "checkout/preview_export": { params: { photo_ids: number[]; mode?: ExportMode; sidecar_formats?: string[] | null; picture?: ExportPicture; upright?: boolean }; result: ExportPreview };
  /** Turn down the changes of check-outs waiting In review. */
  "checkout/reject_check_in": { params: { check_out_ids: number[] }; result: BatchResult };
  /** Choose the sidecar types written on export. */
  "checkout/set_sidecar_formats": { params: { formats: string[] }; result: string[] };
  /** Check photos back in from where they were checked out. */
  "checkout/start_check_in": { params: { check_out_ids: number[] }; result: number };
  /** Export photos with their sidecars to a folder; with check_out, check each one out. */
  "checkout/start_export": { params: { photo_ids: number[]; destination: string; mode?: ExportMode; check_out?: boolean; sidecar_formats?: string[] | null; picture?: ExportPicture; motion?: boolean; upright?: boolean }; result: number };
  /** Find edited versions (Utilities, CC-093): photos imported before whose edited picture is still at its source become their versions, as an import now makes them. */
  "checkout/start_find_edited_versions": { params: {  }; result: number };
  /** Every copy of one photo ever found, kept first (details panel, Copies view). */
  "copies/get_copy_group": { params: { photo_id: number }; result: CopyGroup };
  /** The photo filter's settings, with the camera override (Settings, Import page). */
  "copies/get_photo_filter_settings": { params: {  }; result: PhotoFilterSettings };
  /** Photos found more than once: in one import (the Copies view) or across the whole archive when session_id is None. */
  "copies/list_copy_groups": { params: { session_id?: string | null; already_in_archive?: boolean | null; cursor?: string | null; page_size?: number | null }; result: Page<CopyGroup> };
  /** Similar shots found in an import with review on, including photos that look like one already in the archive (Waiting for approval, Similar shots). */
  "copies/list_import_similar_groups": { params: { session_id: string; cursor?: string | null; page_size?: number | null }; result: Page<SimilarShotGroup> };
  /** Keep small pictures the import asked about (CC-101): their Needs review question "Small picture" goes. */
  "copies/set_small_pictures_kept": { params: { photo_ids: number[] }; result: BatchResult };
  /** Import files the photo filter left out (Import anyway; today's override skip). */
  "copies/start_import_anyway": { params: { session_id: string; file_ids: number[] }; result: number };
  /** Change some of the photo filter's settings; they apply to the next import. */
  "copies/update_photo_filter_settings": { params: { changes: PhotoFilterChanges }; result: PhotoFilterSettings };
  /** Save a set of weights under a name; None saves the weights in use now. */
  "dates/create_score_profile": { params: { name: string; weights?: ScoreWeights | null }; result: ScoreProfile };
  /** Delete a saved profile. The weights in use do not change. */
  "dates/delete_score_profile": { params: { name: string }; result: ScoreProfile };
  /** Find camera batches whose clock was wrong: many photos from one camera model in one folder off by the same amount (one hour, one year) against GPS or a reliable folder. */
  "dates/find_clock_shift_batches": { params: { session_id?: string | null; cursor?: string | null; page_size?: number | null }; result: Page<ClockShiftBatch> };
  /** Everything the evidence panel shows about a photo's date: the suggestion, its score and level, every date found with its source and points, the conflicts and the folder's reliability. */
  "dates/get_date_evidence": { params: { photo_id: number }; result: DateEvidence };
  /** For each level 1 to 5, how often its suggestion was accepted unchanged in review (Level 1 from the spot-check). */
  "dates/get_review_accuracy": { params: {  }; result: LevelAccuracy[] };
  /** The score weights in use (the shipped defaults until the operator changes one). */
  "dates/get_score_weights": { params: {  }; result: ScoreWeights };
  /** Saved scoring profiles by name, the standard profile first. */
  "dates/list_score_profiles": { params: { cursor?: string | null; page_size?: number | null }; result: Page<ScoreProfile> };
  /** Show what new weights would do: how many photos would move between levels, with examples. */
  "dates/preview_score_weights": { params: { weights: ScoreWeights }; result: WeightsPreview };
  /** Save new score weights (the whole set, as get_score_weights returns it) and rescore. */
  "dates/set_score_weights": { params: { weights: ScoreWeights }; result: ScoreWeightsSaved };
  /** Check my library (CC-079; Check the archive, CC-004 item 25, is its part "files"). */
  "dates/start_check_archive": { params: { checks?: LibraryCheck[] | null }; result: number };
  /** Fix it: mend one finding of a Check my library run, where the app can (CC-079). */
  "dates/start_library_fix": { params: { job_id: number; finding_id: string }; result: LibraryFix };
  /** Score photos again under the current weights and rules: every photo not yet approved, or only one import session's, or only the photos given. */
  "dates/start_rescore": { params: { session_id?: string | null; photo_ids?: number[] | null }; result: number };
  /** Add one instruction to the end of each photo's list (key Q Quick Fix, or a tool in the edit view); a perspective crop goes first instead, in place of the straighten and any other crop (CC-049). */
  "edits/add_edit": { params: { photo_ids: number[]; edit: NewEdit }; result: BatchResult };
  /** Back to the original: remove every instruction and quarter turn from the photos. */
  "edits/delete_edits": { params: { photo_ids: number[] }; result: BatchResult };
  /** Crop for me: suggested crops the operator can accept or adjust (CC-028). */
  "edits/find_crop_suggestions": { params: { photo_id: number; kinds?: CropSuggestionKind[] | null; angle?: number | null; shape?: CropShape | null; orientation?: CropOrientation | null }; result: CropSuggestions };
  /** Find red eyes in a photo automatically (the red-eye tool). */
  "edits/find_red_eyes": { params: { photo_id: number; cursor?: string | null; page_size?: number | null }; result: Page<EyePosition> };
  /** The instructions on one photo, its quarter turns, and whether Undo and Redo can act. */
  "edits/get_edits": { params: { photo_id: number }; result: EditList };
  /** Auto Straighten: the angle that levels the horizon or a crooked scan. */
  "edits/get_straighten_angle": { params: { photo_id: number }; result: StraightenAngle };
  /** What Apply rotations would write into the files: how many and a sample. */
  "edits/preview_apply_rotations": { params: { kinds: RotationKind[]; photo_ids?: number[] | null }; result: RotationPreview };
  /** Draw the photo with a proposed list of instructions, while a slider moves. */
  "edits/preview_edit": { params: { photo_id: number; edits: NewEdit[]; size?: ImageSize }; result: PreviewImage };
  /** Take one instruction off a photo (its remove button in the list). */
  "edits/remove_edit": { params: { photo_id: number; edit_id: number }; result: EditList };
  /** Redo: bring back the newest undone change on this photo, on every photo it touched. */
  "edits/restore_edit": { params: { photo_id: number }; result: BatchResult };
  /** Answer Needs review's question about iPhone edits (CC-058). */
  "edits/set_iphone_edits_choice": { params: { photo_ids: number[]; use: IPhoneAnswer }; result: BatchResult };
  /** Write stored rotations into the files themselves (the Apply rotations utility). */
  "edits/start_apply_rotations": { params: { kinds: RotationKind[]; photo_ids?: number[] | null }; result: number };
  /** Undo the newest edit change on this photo (Ctrl+Z), on every photo that change touched. */
  "edits/undo_edit": { params: { photo_id: number }; result: BatchResult };
  /** Change one instruction's settings, such as a slider let go or a crop corner dropped. */
  "edits/update_edit": { params: { photo_id: number; edit_id: number; params: Record<string, unknown> }; result: EditList };
  /** Turn photos by quarter turns clockwise from where each is now (key R: 1; left: 3; half: 2). */
  "edits/update_orientation": { params: { photo_ids: number[]; quarter_turns: number }; result: BatchResult };
  /** How many photos have changes not yet written into their files, by kind. */
  "filewriter/get_pending_writes_summary": { params: {  }; result: PendingWriteSummary };
  /** The photos with changes waiting to be written, oldest change first. */
  "filewriter/list_pending_writes": { params: { cursor?: string | null; page_size?: number | null }; result: Page<PendingWrite> };
  /** The files one write run could not write, and why. */
  "filewriter/list_write_errors": { params: { job_id: number; cursor?: string | null; page_size?: number | null }; result: Page<WriteError> };
  /** Past and running write jobs, newest first: the write log. */
  "filewriter/list_write_runs": { params: { cursor?: string | null; page_size?: number | null }; result: Page<WriteRun> };
  /** How many files a write would touch, before running it. */
  "filewriter/preview_write_to_files": { params: { scope: WriteScope }; result: WritePreview };
  /** Write pending changes into the files: Run now, or a selection or saved filter. */
  "filewriter/start_write_to_files": { params: { scope: WriteScope }; result: number };
  /** Add every holiday of one calendar (a country, a religion, a market, Everywhere) that is not in the operator's calendar yet, each with its default window (CC-017). include_optional adds the calendar's optional days too (Groundhog Day, Halloween); without it only its public and religious holidays are added. A holiday on the same day as a library holiday already in the calendar, in every year from 2020 to 2030 (the United States' Christmas Day when Christianity's Christmas is there), is left out and listed in same_days. */
  "filters/add_calendar_holidays": { params: { calendar: string; include_optional?: boolean }; result: CalendarHolidaysAdded };
  /** Add a library holiday to the calendar, with its default window (Christmas 24 to 26 December, New Year 31 December 18:00 to 1 January, Easter Good Friday to Easter Monday, and so on). */
  "filters/add_holiday_from_library": { params: { library_key: string }; result: Holiday };
  /** Make sure every holiday has its dates for every year in the archive; returns how many were added. */
  "filters/check_holiday_dates": { params: {  }; result: number };
  /** Add a custom or personal date (a birthday, an anniversary) to the calendar. */
  "filters/create_holiday": { params: { holiday: NewHoliday }; result: Holiday };
  /** Save a filter under a name (Save, Save as filter, New). */
  "filters/create_saved_filter": { params: { name: string; filter: Filter; description?: string | null; group_by?: GroupLevel[] | null; sort?: SortKey[] | null }; result: SavedFilter };
  /** Copy any saved filter, system filters included, under a new name. */
  "filters/create_saved_filter_copy": { params: { filter_id: number; name: string }; result: SavedFilter };
  /** Open a tab (a node in a new tab, beside the current one). position None puts it last. */
  "filters/create_viewer_tab": { params: { tab: NewViewerTab; position?: number | null }; result: ViewerTab };
  /** Take a holiday out of the calendar (a library holiday can be added back). */
  "filters/delete_holiday": { params: { holiday_id: number }; result: null };
  /** Delete one of the operator's saved filters. */
  "filters/delete_saved_filter": { params: { filter_id: number }; result: null };
  /** Close a tab. */
  "filters/delete_viewer_tab": { params: { tab_id: number }; result: null };
  /** Search the holidays library by name, country or religion ("Hanukkah", "Sweden", "Islamic"). */
  "filters/find_library_holidays": { params: { text: string; cursor?: string | null; page_size?: number | null }; result: Page<LibraryHoliday> };
  /** The next photo with an issue, for the Next issue button (CC-004). */
  "filters/find_next_issue": { params: { after_photo_id?: number | null }; result: PhotoSummary | null };
  /** Tablet and phone search: read plain words into filter chips and find the photos. */
  "filters/find_photos": { params: { text: string; cursor?: string | null; page_size?: number | null }; result: FoundPhotos };
  /** Suggestions as the operator types: places, years, tags, albums, cameras, original folders and saved filters, each with its photo count. The first is what find_photos opens for the same words when they mean one thing, so its count is the count Enter gives (CC-090). */
  "filters/find_search_suggestions": { params: { text: string; cursor?: string | null; page_size?: number | null }; result: Page<SearchSuggestion> };
  /** The shortcuts on the filter bar, in order (the default five until changed). */
  "filters/get_filter_bar_shortcuts": { params: {  }; result: FilterBarShortcuts };
  /** The filter defaults: radius, holidays, grouping, and the immediate write limit (200). */
  "filters/get_filter_defaults": { params: {  }; result: FilterDefaults };
  /** The filter a sidebar node stands for, to combine with the filter bar or open in a tab. */
  "filters/get_node_filter": { params: { node_ref: string }; result: Filter };
  /** Everything the details panel and evidence panel show for one photo. */
  "filters/get_photo": { params: { photo_id: number }; result: PhotoDetail };
  /** How many photos the filter leaves out because they are in Needs review or wait for approval (CC-091). */
  "filters/get_review_counts": { params: { filter?: Filter | null }; result: LeftOutForReview };
  /** One saved filter with its tree, grouping and sort. */
  "filters/get_saved_filter": { params: { filter_id: number }; result: SavedFilter };
  /** Which of these photos have edits (CC-053), for the Edited badge on screens whose photos come from another module (albums, similar, places, review, Trash). */
  "filters/list_edited_photos": { params: { photo_ids: number[] }; result: number[] };
  /** Used in: every album that takes suggestions from the saved filter (CC-020: none takes its photos from one). */
  "filters/list_filter_usage": { params: { filter_id: number; cursor?: string | null; page_size?: number | null }; result: Page<FilterUsage> };
  /** Every photo ID in the chosen groups, each once. */
  "filters/list_group_photo_ids": { params: { filter: Filter | null; group_by: GroupLevel[]; groups: string[][]; cursor?: string | null; page_size?: number | null }; result: Page<number> };
  /** The catalogue's calendars, for "Add all holidays of ..." (CC-017): Everywhere, then the religions, then the countries and the stock markets by name; each with how many holidays it offers and how many are in the calendar. */
  "filters/list_holiday_calendars": { params: { cursor?: string | null; page_size?: number | null }; result: Page<HolidayCalendar> };
  /** Every enabled holiday's window in one year, in date order. */
  "filters/list_holiday_dates": { params: { year: number; cursor?: string | null; page_size?: number | null }; result: Page<HolidayDate> };
  /** The operator's calendar: every holiday added from the library and every custom and personal date, by name. */
  "filters/list_holidays": { params: { cursor?: string | null; page_size?: number | null }; result: Page<Holiday> };
  /** The group headings for a grouped grid, with their counts. */
  "filters/list_photo_groups": { params: { filter: Filter | null; group_by: GroupLevel[]; newest_first?: boolean; cursor?: string | null; page_size?: number | null }; result: PhotoGroups };
  /** The photos a filter finds, for every grid. filter None means every archived photo. */
  "filters/list_photos": { params: { filter?: Filter | null; group_by?: GroupLevel[] | null; group_keys?: string[] | null; sort?: SortKey[] | null; cursor?: string | null; page_size?: number | null }; result: Page<PhotoSummary> };
  /** The Saved filters window and sidebar list: system filters first, then the operator's own, by name. */
  "filters/list_saved_filters": { params: { cursor?: string | null; page_size?: number | null }; result: Page<SavedFilterInfo> };
  /** One level of a sidebar tree with each node's photo count: the top level when parent_ref is None. */
  "filters/list_tree_nodes": { params: { tree: TreeName; parent_ref?: string | null; cursor?: string | null; page_size?: number | null }; result: Page<TreeNode> };
  /** The open tabs, pinned first, then in tab order, as left at the end of the last session. */
  "filters/list_viewer_tabs": { params: { cursor?: string | null; page_size?: number | null }; result: Page<ViewerTab> };
  /** The live photo count and plain-English sentence for the filter being built. */
  "filters/preview_filter": { params: { filter: Filter }; result: FilterPreview };
  /** What changing a saved filter would do to albums, before saving. */
  "filters/preview_update_saved_filter": { params: { filter_id: number; filter: Filter }; result: Page<FiltersAlbumEffect> };
  /** Choose and order the filter bar shortcuts; None is Back to the default five. */
  "filters/set_filter_bar_shortcuts": { params: { shortcuts: string[] | null }; result: FilterBarShortcuts };
  /** Change some of the filter defaults; keys not given are kept. */
  "filters/set_filter_defaults": { params: { changes: FilterDefaultsChange }; result: FilterDefaults };
  /** Change a holiday's window, name template, keywords or enabled switch (and, for custom and personal dates, the name and day). */
  "filters/update_holiday": { params: { holiday_id: number; changes: HolidayChange }; result: Holiday };
  /** Edit or rename a saved filter. A None argument is left as it is. */
  "filters/update_saved_filter": { params: { filter_id: number; name?: string | null; filter?: Filter | null; description?: string | null; group_by?: GroupLevel[] | null; sort?: SortKey[] | null }; result: SavedFilterSaved };
  /** Keep a tab's filter, grouping, sort, selection, scroll position, pin or place. */
  "filters/update_viewer_tab": { params: { tab_id: number; changes: ViewerTabChange }; result: ViewerTab };
  /** A video, or a Live Photo's motion, converted on play to H.264/AAC MP4 (CC-075). */
  "images/get_converted_video": { params: { photo_id: number; size?: VideoSize }; result: ConvertedVideo };
  /** Every metadata field in a photo's or video's file: All file information (Ctrl+I, CC-072). */
  "images/get_file_info": { params: { photo_id: number }; result: FileInfo };
  /** A photo drawn at screen size for the large view, or at full size when zooming in. */
  "images/get_image": { params: { photo_id: number; size?: "screen" | "full" }; result: ImageData };
  /** A photo's thumbnail at a grid, strip or phone size. */
  "images/get_thumbnail": { params: { photo_id: number; size: ImageSize }; result: ImageData };
  /** The hash and thumbnail version a photo's thumbnail address is built from. */
  "images/get_thumbnail_address": { params: { photo_id: number }; result: ThumbnailAddress };
  /** How much space this machine's thumbnail cache uses, and its limit. */
  "images/get_thumbnail_cache": { params: {  }; result: ThumbnailCacheInfo };
  /** A video's current file, to play in the large view and in its own window (CC-070). */
  "images/get_video": { params: { photo_id: number }; result: VideoFile };
  /** Whether this computer's own ffmpeg can convert videos for playing (CC-075): Settings › General. */
  "images/get_video_converter": { params: {  }; result: VideoConverter };
  /** What a video's file holds and how it can play (CC-075). */
  "images/get_video_playback": { params: { photo_id: number }; result: VideoPlayback };
  /** Set this machine's thumbnail cache limit in megabytes (100 to 1,000,000). */
  "images/set_thumbnail_cache_limit": { params: { limit_mb: number }; result: ThumbnailCacheInfo };
  /** Rebuild thumbnails for some photos, or for the whole archive when photo_ids is None. */
  "images/start_rebuild_thumbnails": { params: { photo_ids?: number[] | null }; result: number };
  /** Add a folder, card or phone to import from, as chosen in the folder picker. */
  "imports/add_import_source": { params: { folder: string; name?: string | null; kind?: SourceKind }; result: ImportSource };
  /** Watch a folder chosen in the folder picker (Add a watched folder), with its settings. */
  "imports/add_watched_folder": { params: { folder: string; changes?: WatchedFolderChanges | null }; result: WatchedFolder };
  /** One import: its choices, state, totals and the "Safe to delete the originals" line. */
  "imports/get_import_session": { params: { session_id: string }; result: ImportSession };
  /** The import settings: media file endings, sidecar endings, speed and folder names to skip. */
  "imports/get_import_settings": { params: {  }; result: ImportSettings };
  /** Folder words, keywords, XMP events and album names found at import, for one photo or one import (used by album suggestions). */
  "imports/list_event_clues": { params: { photo_id?: number | null; session_id?: string | null; clue_type?: ClueType | null; cursor?: string | null; page_size?: number | null }; result: Page<EventClue> };
  /** Every file an import found, whatever became of it (the Import history file list). */
  "imports/list_import_files": { params: { session_id: string; status?: FileStatus | null; text?: string | null; failed_only?: boolean; cursor?: string | null; page_size?: number | null }; result: Page<ImportFile> };
  /** Past and running imports, newest first (Import history; tabs in Waiting for approval). */
  "imports/list_import_sessions": { params: { state?: SessionState | null; source_root_id?: number | null; cursor?: string | null; page_size?: number | null }; result: Page<ImportSession> };
  /** The sources on the Start an import view, in name order, with when each was last imported and how many new photos it has. */
  "imports/list_import_sources": { params: { cursor?: string | null; page_size?: number | null }; result: Page<ImportSource> };
  /** Every file of an import's folders that has no copy in the archive because it was left out, and why (CC-091). */
  "imports/list_left_out_files": { params: { session_id: string; cursor?: string | null; page_size?: number | null }; result: Page<LeftOutFile> };
  /** Every value read for a photo, from every copy and sidecar, verbatim (the evidence panel). */
  "imports/list_metadata_evidence": { params: { photo_id: number; origin?: EvidenceOrigin | null; sidecar_id?: number | null; text?: string | null; cursor?: string | null; page_size?: number | null }; result: Page<EvidenceLine> };
  /** Every sidecar of a photo with its link strength and stale flag, and each version written on export or read on check-in (never more than a few dozen). */
  "imports/list_sidecars": { params: { photo_id: number }; result: SidecarInfo[] };
  /** The watched folders, in name order, with their settings and the last run's result (CC-077). */
  "imports/list_watched_folders": { params: {  }; result: WatchedFolders };
  /** What an import with these choices would find, without importing (Ready to import). */
  "imports/preview_import": { params: { request: ImportRequest }; result: ImportPreview };
  /** Take a source off the list. Its past imports and their history stay. */
  "imports/remove_import_source": { params: { root_id: number }; result: null };
  /** Stop watching a folder. Its import source, past imports and history stay. */
  "imports/remove_watched_folder": { params: { watch_id: number }; result: null };
  /** Needs review › Damaged files: Keep it as it is (stop asking), or with kept false ask again (its Undo) (CC-103). */
  "imports/set_damaged_files_kept": { params: { photo_ids: number[]; kept?: boolean }; result: BatchResult };
  /** Which file endings are media (D-21). Endings are stored lower case with the dot. */
  "imports/set_file_endings": { params: { endings: string[] }; result: string[] };
  /** The default speed: Background, Normal or Full. */
  "imports/set_import_speed": { params: { speed: ImportSpeed }; result: ImportSpeed };
  /** Which file endings the folder walk treats as sidecars (default: every supported type). */
  "imports/set_sidecar_extensions": { params: { endings: string[] }; result: string[] };
  /** Folder names the walk never goes into (What to skip). Blank names are dropped. */
  "imports/set_skipped_folder_names": { params: { names: string[] }; result: string[] };
  /** Say whose photos a source holds, such as a partner's phone (CC-004, D-39). */
  "imports/set_source_owner": { params: { root_id: number; person_id: number }; result: ImportSource };
  /** Start an import from one or more sources (Import 272 photos, Ctrl+Enter). */
  "imports/start_import": { params: { request: ImportRequest }; result: number };
  /** Run the import again for failed files of a session (Try again in Import history). */
  "imports/start_retry_import_files": { params: { session_id: string; file_ids: number[]; which?: "failed" | "filtered" }; result: number };
  /** Import what is new in each watched folder that is on and can be reached now (Watched folders utility). */
  "imports/start_watched_folders": { params: { scheduled?: boolean }; result: number };
  /** Change a watched folder's settings; each change is recorded through the audit route. */
  "imports/update_watched_folder": { params: { watch_id: number; changes: WatchedFolderChanges }; result: WatchedFolder };
  /** Stop a job. A queued or paused job stops at once; a running one after its current batch, keeping everything already saved. */
  "jobs/cancel_job": { params: { job_id: number }; result: JobStatus };
  /** One job's state, progress and result. */
  "jobs/get_job": { params: { job_id: number }; result: JobStatus };
  /** Jobs, newest first, optionally only one state or type. */
  "jobs/list_jobs": { params: { state?: JobState | null; job_type?: string | null; cursor?: string | null; page_size?: number | null }; result: Page<JobStatus> };
  /** Pause a running job that can resume (import, write to files, rename archive files, ...). */
  "jobs/pause_job": { params: { job_id: number }; result: JobStatus };
  /** Continue a paused job, or one interrupted by a restart, from where it stopped. */
  "jobs/resume_job": { params: { job_id: number }; result: JobStatus };
  /** Finish a merge: the kept photos take the filled-in and chosen details, the others go to the delete vault, and the group is settled. Keeping every photo changes nothing and stops the group being flagged again. link_as_edit links two kept photos as original and edited version (the edit shows beside the original and takes its date). For a sidecar conflict the photo takes the chosen values and the flag is cleared. */
  "merge/approve_merge": { params: { kind: MergeKind; target_id: number; kept_photo_ids: number[]; choices: Record<string, string>; link_as_edit?: boolean }; result: MergeResult };
  /** The duplicate rules in use (the standard rules until changed). */
  "merge/get_duplicate_rules": { params: {  }; result: DuplicateRules };
  /** Open the compare view on a duplicate group, a similar group or a sidecar conflict. With kept photos given, it shows what the merge will do to them; with None, only the photos and their details. */
  "merge/get_merge_view": { params: { kind: MergeKind; target_id: number; kept_photo_ids?: number[] | null }; result: MergeView };
  /** CC-074: what a photo and its notes file (the .xmp file beside it, made by programs such as Mylio or Lightroom) disagree on: each detail with the photo's value and the notes file's value, as read at import. */
  "merge/get_sidecar_conflict": { params: { photo_id: number }; result: SidecarConflict };
  /** Every copy of a photo found at import, the kept one first, with why it was kept (never more than a few dozen). */
  "merge/list_copies": { params: { photo_id: number }; result: CopyChoice[] };
  /** Open duplicate groups (copies of the same picture) under the current duplicate rules, split into those with nothing to choose and those that need the operator; None gives both. */
  "merge/list_duplicate_groups": { params: { list_kind?: DuplicateListKind | null; cursor?: string | null; page_size?: number | null }; result: Page<DuplicateGroupSummary> };
  /** Photos whose stars or colour label an earlier version took out of their file (CC-089): the file had them at import, nobody took them off, and a later write for another change removed them. Only reads: the import's record of each file, the change history and the files as they are now; a file that cannot be read is left out. */
  "merge/list_lost_marks": { params: {  }; result: LostMark[] };
  /** Every merge decision for a photo, newest first: which value it took, from where, and by which rule. */
  "merge/list_metadata_resolutions": { params: { photo_id: number; cursor?: string | null; page_size?: number | null }; result: Page<MetadataResolution> };
  /** Better copies of archived photos found at import, waiting for Upgrade Review. */
  "merge/list_upgrade_candidates": { params: { cursor?: string | null; page_size?: number | null }; result: Page<UpgradeCandidate> };
  /** The merge view with the operator's choices so far applied (choices: field -> source). */
  "merge/preview_merge": { params: { kind: MergeKind; target_id: number; kept_photo_ids: number[]; choices: Record<string, string> }; result: MergeView };
  /** Show what settling the ticked groups would do, with totals: photos kept, blanks filled in, original folders added and copies deleted. */
  "merge/preview_settle_duplicates": { params: { group_ids: number[] }; result: SettlePreview };
  /** Back to the standard rules: Normal, best quality > camera's date > most details > preferred folder, ask about stars and captions, similar photos within 10 seconds. */
  "merge/restore_standard_duplicate_rules": { params: {  }; result: DuplicateRulesSaved };
  /** Save the duplicate rules (the whole set). The list counts change at once; nothing is settled. */
  "merge/set_duplicate_rules": { params: { rules: DuplicateRules }; result: DuplicateRulesSaved };
  /** Keep another copy of a photo (Copies view: "the operator can keep another"). */
  "merge/set_kept_copy": { params: { photo_id: number; copy_id: number }; result: CopyChoice[] };
  /** CC-074: settle some or all of a sidecar conflict, detail by detail (keep: field -> "photo" or "notes_file"). The photo's value keeps the photo as it is; the notes file's value goes on the photo and is queued for writing into its file. Nothing else is filled in (unlike approve_merge). When every detail that disagrees is settled the issue is cleared; {} clears an issue with nothing left to choose. */
  "merge/set_sidecar_choice": { params: { photo_id: number; keep: Record<string, SidecarKeep> }; result: SidecarSettled };
  /** Replace archived photos with their better copies (today's upgrade path): the old file goes to the Prior Revision Archive, the photo ID stays, and the change is in MetadataUpgradeHistory. Photos whose date the operator corrected are never replaced. */
  "merge/start_metadata_upgrades": { params: { candidate_ids: number[] }; result: number };
  /** Settle every ticked group with nothing to choose: keep the copy the rules choose, fill in the blanks, add the folders and send the other copies to the delete vault. */
  "merge/start_settle_duplicates": { params: { group_ids: number[] }; result: number };
  /** Undo a finished merge or a whole settle-duplicates run: every photo comes back from the vault and every kept photo's details are restored; the groups open again. */
  "merge/undo_merge": { params: { merge_id: number }; result: BatchResult };
  /** The report of a migration: row counts table by table and the sample file checks. */
  "migration/get_migration_report": { params: { job_id?: number | null }; result: MigrationReport };
  /** Check a version 1 database before migrating it: row counts, what happens to each table, and blockers. */
  "migration/preview_migration": { params: { old_database: string }; result: MigrationCheck };
  /** Migrate a version 1 database into the open version 2 database. */
  "migration/start_migration": { params: { old_database: string }; result: number };
  /** Accept suggestions (Accept group, Accept selected, key A), each where it is or where its pin was moved. */
  "places/approve_location_suggestions": { params: { items: SuggestionApproval[] }; result: BatchResult };
  /** Save a place used often, so a whole selection can be placed there in one go. */
  "places/create_saved_place": { params: { spec: SavedPlaceSpec }; result: SavedPlace };
  /** Add a location track: a GPX file, or phone location history, given as its text content. */
  "places/create_track": { params: { name: string; content: string; kind?: "gpx" | "app" }; result: Track };
  /** Remove a downloaded area and free its disk space. */
  "places/delete_map_area": { params: { area_id: string }; result: null };
  /** Delete a saved place. Photos placed with it keep their position and method. */
  "places/delete_saved_place": { params: { place_id: number }; result: null };
  /** Find place names as the operator types, from the offline lookup (GeoNames data). */
  "places/find_places": { params: { text: string; cursor?: string | null; page_size?: number | null }; result: Page<PlaceName> };
  /** The countries that can be downloaded in more detail, with their sizes (about) (CC-099). */
  "places/get_map_country_choices": { params: {  }; result: MapCountryChoices };
  /** Which of the map's files are on this computer, so the screens can say plainly what is missing. */
  "places/get_map_data": { params: {  }; result: MapData };
  /** The map file at an address below /maps/ (CC-004): world.pmtiles, area/<area_id>.pmtiles, or fonts/<font>/<range>.pbf. */
  "places/get_map_file": { params: { relative: string }; result: MapFile };
  /** The year bar under the map and the panel's counts for an area. */
  "places/get_map_summary": { params: { bounds: MapBounds; query?: Record<string, unknown> | null }; result: MapSummary };
  /** Whether the world map is on this computer and, when not, its size to ask about (CC-098). */
  "places/get_world_map_offer": { params: {  }; result: WorldMapOffer };
  /** The suggestion groups for the location review window, most reliable first. */
  "places/list_location_groups": { params: { method?: Method | null; reliability?: Reliability | null; precision?: "exact" | "estimated" | "area" | "operator" | null; date_from?: string | null; date_to?: string | null; camera?: string | null; cursor?: string | null; page_size?: number | null }; result: Page<LocationGroup> };
  /** The open suggestions of one group: the thumbnails at the bottom and the hollow pins. */
  "places/list_location_suggestions": { params: { group_id: string; cursor?: string | null; page_size?: number | null }; result: Page<LocationSuggestion> };
  /** Map storage: the built-in world map and every downloaded area, with status and size. */
  "places/list_map_areas": { params: { cursor?: string | null; page_size?: number | null }; result: Page<MapArea> };
  /** The numbered bubbles for the visible area at a zoom level. */
  "places/list_map_bubbles": { params: { bounds: MapBounds; zoom: number; query?: Record<string, unknown> | null; year?: number | null; cursor?: string | null; page_size?: number | null }; result: Page<MapBubble> };
  /** The photos with an approved position inside an area: a clicked bubble's cell or the visible map. */
  "places/list_map_photos": { params: { bounds: MapBounds; query?: Record<string, unknown> | null; year?: number | null; cursor?: string | null; page_size?: number | null }; result: Page<PhotoSummary> };
  /** The saved places (NH house, Nerja house, Campton rental), in name order. */
  "places/list_saved_places": { params: { cursor?: string | null; page_size?: number | null }; result: Page<SavedPlace> };
  /** Location track points between two times, oldest first: the dashed line in location review. */
  "places/list_track_points": { params: { date_from: string; date_to: string; cursor?: string | null; page_size?: number | null }; result: Page<TrackPoint> };
  /** Every location track added, newest first. */
  "places/list_tracks": { params: { cursor?: string | null; page_size?: number | null }; result: Page<Track> };
  /** Reject suggestions (key R): they are dropped and never offered again for those photos. */
  "places/reject_location_suggestions": { params: { suggestion_ids: number[] }; result: BatchResult };
  /** Place photos by hand: drop a group on one spot, choose a saved place, or set the area only. */
  "places/set_photo_place": { params: { photo_ids: number[]; place: NewPlace }; result: BatchResult };
  /** "I don't need places for these" in location review (CC-096), and its Undo. */
  "places/set_places_not_needed": { params: { photo_ids: number[]; not_needed?: boolean }; result: BatchResult };
  /** Work out suggested positions for photos with none: the whole archive when photo_ids is None. */
  "places/start_location_suggestions": { params: { photo_ids?: number[] | null }; result: number };
  /** Add an area: download street-level detail for a place to be visited or imported later. */
  "places/start_map_area_download": { params: { name: string; bounds: MapBounds }; result: number };
  /** Download the world map (when it is not here) and the chosen countries, as one job (CC-099). */
  "places/start_map_countries_download": { params: { countries: MapCountryPick[] }; result: number };
  /** Download the world map, after the person said yes (CC-098); more: add the next zoom level (CC-099). */
  "places/start_world_map_download": { params: { more?: boolean }; result: number };
  /** Rename, move or resize a saved place. Photos already placed there keep their position. */
  "places/update_saved_place": { params: { place_id: number; changes: SavedPlaceSpec }; result: SavedPlace };
  /** Add tags to photos. A tag path uses '|' between levels ("Family|Anna"). */
  "ratings/add_tags": { params: { photo_ids: number[]; tag_paths: string[] }; result: BatchResult };
  /** Move photos that have the red X to the delete vault. */
  "ratings/delete_red_x_photos": { params: { photo_ids: number[] }; result: BatchResult };
  /** Find tags as the operator types: by the last level's name, anywhere in the path, or everything under a branch. */
  "ratings/find_tags": { params: { text: string; match?: "name" | "path" | "branch"; cursor?: string | null; page_size?: number | null }; result: Page<TagCount> };
  /** The operator's display name for each colour label ("Red": "To print"); colours with no name are left out. */
  "ratings/get_colour_label_names": { params: {  }; result: Record<string, string> };
  /** Every tag on one photo, for the details panel (never more than a few hundred). */
  "ratings/list_photo_tags": { params: { photo_id: number }; result: PhotoTag[] };
  /** Every photo with the red X, for the last look before deleting (Delete marked photos). */
  "ratings/list_red_x_photos": { params: { cursor?: string | null; page_size?: number | null }; result: RedXList };
  /** The tag tree one level at a time: the top level when parent_path is None. */
  "ratings/list_tags": { params: { parent_path?: string | null; cursor?: string | null; page_size?: number | null }; result: Page<TagCount> };
  /** Remove tags from photos. */
  "ratings/remove_tags": { params: { photo_ids: number[]; tag_paths: string[] }; result: BatchResult };
  /** Give photos a colour label (Red, Yellow, Green, Blue, Purple) or None to remove it. */
  "ratings/set_colour_label": { params: { photo_ids: number[]; label: ColourLabel | null }; result: BatchResult };
  /** Name the colour labels. An empty name removes it. */
  "ratings/set_colour_label_names": { params: { names: Record<string, string> }; result: Record<string, string> };
  /** Give photos a title, a caption or both (CC-004 item 17). */
  "ratings/set_photo_text": { params: { photo_ids: number[]; title?: string | null; caption?: string | null }; result: BatchResult };
  /** Give photos a star rating, 1 to 5, or 0 to remove the stars. */
  "ratings/set_rating": { params: { photo_ids: number[]; rating: number }; result: BatchResult };
  /** Turn favourite on or off for photos, by the selection toggle rule (key F). One step of undo_last_apply (CC-090). */
  "ratings/toggle_favourite": { params: { photo_ids: number[] }; result: ToggleResult };
  /** Turn the red X on or off for photos, by the selection toggle rule (key X). One step of undo_last_apply (CC-090). */
  "ratings/toggle_red_x": { params: { photo_ids: number[] }; result: ToggleResult };
  /** Undo the newest rating, colour label or tag change made by this user. */
  "ratings/undo_last_apply": { params: { photo_ids?: number[] | null }; result: BatchResult };
  /** Look for date clues on demand: photos with the same tag or album, photos taken nearby by GPS, other photos in the original folder, other copies of the picture, or the untouched original in the Prior Revision Archive. */
  "review/find_date_clues": { params: { photo_id: number; kind: ClueKind; cursor?: string | null; page_size?: number | null }; result: Page<DateClue> };
  /** After a photo's date is corrected, find the photos that should get the same fix: other undated photos from the same original folder (the same date), and photos from the same camera on the same day (the same shift). */
  "review/find_related_photos": { params: { photo_id: number; cursor?: string | null; page_size?: number | null }; result: Page<RelatedGroup> };
  /** One photo's date question in plain words, with the suggestion, the other answers and the evidence. */
  "review/get_date_review": { params: { photo_id: number }; result: DateReview };
  /** How many photos wait in each Needs review list, for the sidebar. */
  "review/get_review_counts": { params: {  }; result: ReviewCounts };
  /** The spot-check rate: 1 in N photos approved at import is sampled (200); 0 means off. */
  "review/get_spot_check_rate": { params: {  }; result: number };
  /** The photos dated 1900 by hand that the app made "Date unknown, old photo (before 1950)" when it started (CC-082), and that still are, newest change first (CC-091). */
  "review/list_made_old": { params: {  }; result: MadeOld[] };
  /** Photos needing review, grouped by the clue they share: original folder, camera batch, tag or album, import session, duplicate group or time (the same few hours). */
  "review/list_review_groups": { params: { filter?: ReviewFilter | null; group_by?: GroupBy; sort?: ReviewSort; cursor?: string | null; page_size?: number | null }; result: Page<ReviewGroup> };
  /** The photos of one group (or of the whole filter when group_id is None), each with the date it will get and its current date. */
  "review/list_review_photos": { params: { group_id?: string | null; filter?: ReviewFilter | null; sort?: ReviewSort; cursor?: string | null; page_size?: number | null }; result: Page<ReviewPhoto> };
  /** Show each photo's old and new date for a shift ("add 3 hours", "back one year"). */
  "review/preview_time_shift": { params: { photo_ids: number[]; shift: TimeShift; cursor?: string | null; page_size?: number | null }; result: TimeShiftPreview };
  /** Dismiss photos from the spot-check queue without changing their date; None dismisses the whole queue. */
  "review/remove_from_spot_check": { params: { photo_ids?: number[] | null }; result: BatchResult };
  /** Say the date is not known, on purpose (CC-082): "before_1900" (Before 1900), "before_1950" (Old photo, before 1950) or "no_idea" (No idea at all). */
  "review/set_date_unknown": { params: { photo_ids: number[]; about: DateUnknown }; result: BatchResult };
  /** Say there is no date to find (a scan with nothing written on it, a web image, a graphic). */
  "review/set_no_date": { params: { photo_ids: number[] }; result: BatchResult };
  /** Set the spot-check rate (1 in N; 0 switches it off). Photos already in the queue stay. */
  "review/set_spot_check_rate": { params: { rate: number }; result: number };
  /** Give photos their taken date: a typed date (day, month or year), each photo's own suggestion, or one of the dates found for a single photo (evidence_id). Exactly one of the three. */
  "review/set_taken_date": { params: { photo_ids: number[]; date?: DateAnswer | null; use_suggestion?: boolean; evidence_id?: number | null }; result: BatchResult };
  /** Move photos' dates by the same amount, keeping each photo's own time of day. */
  "review/start_time_shift": { params: { photo_ids: number[]; shift: TimeShift }; result: number };
  /** Undo this user's newest review decision (a date, No date, a time shift or a spot-check dismissal). */
  "review/undo_last_decision": { params: { photo_ids?: number[] | null }; result: BatchResult };
  /** Add someone whose photos the archive keeps, such as a partner whose phone is imported. */
  "settings/add_person": { params: { name: string }; result: Person };
  /** The general archive settings no other module owns. */
  "settings/get_archive_settings": { params: {  }; result: ArchiveSettings };
  /** Every optional feature with its switch, in the Features page's order. */
  "settings/get_features": { params: {  }; result: FeatureInfo[] };
  /** The keys the operator changed in Settings › Keys: screen action name to key (CC-013). */
  "settings/get_key_bindings": { params: {  }; result: Record<string, string> };
  /** How many photos and import sources a person owns, and how many albums are shared with them. */
  "settings/get_person_use": { params: { person_id: number }; result: PersonUse };
  /** The choices this computer's screens keep (theme, text size, tool bar, sidebar, folds...). */
  "settings/get_screen_choices": { params: {  }; result: Record<string, string> };
  /** Everyone whose photos the archive keeps: the operator first, then the others by name. */
  "settings/list_people": { params: {  }; result: Person[] };
  /** Remove someone the archive no longer needs, such as a misspelled extra or a person added by mistake. */
  "settings/remove_person": { params: { person_id: number; photos_to?: number | null }; result: PersonRemoval };
  /** Put back someone removed (Undo of remove_person, CC-097). */
  "settings/restore_person": { params: { person_id: number }; result: Person };
  /** Switch one optional feature on or off. */
  "settings/set_feature": { params: { feature: Feature; on: boolean }; result: FeatureInfo[] };
  /** Replace the changed keys; an empty map puts every key back to its standard (CC-013). */
  "settings/set_key_bindings": { params: { bindings: Record<string, string> }; result: Record<string, string> };
  /** Change some of the general archive settings; keys left out stay as they are. */
  "settings/update_archive_settings": { params: { changes: ArchiveSettingsChange }; result: ArchiveSettings };
  /** Rename a person (the operator too). */
  "settings/update_person": { params: { person_id: number; name: string }; result: Person };
  /** Keep some of this computer's screen choices; None forgets one, names left out stay as they are. */
  "settings/update_screen_choices": { params: { changes: Record<string, string | null> }; result: Record<string, string> };
  /** Stack photos the person chose in Look-alikes ("Stack these", CC-100). */
  "similar/create_similar_stack": { params: { photo_ids: number[] }; result: SimilarGroup };
  /** Photos that look like one photo: shots taken within the time window, or the whole library. */
  "similar/find_similar": { params: { photo_id: number; scope?: "time_window" | "whole_library"; cursor?: string | null; page_size?: number | null; filter?: Filter | null }; result: Page<SimilarPhoto> };
  /** One stack with its members, each with its closeness and decision, and the suggested pick. */
  "similar/get_similar_group": { params: { group_id: number }; result: SimilarGroupDetail };
  /** The similar-photo settings: after import, time window and threshold. */
  "similar/get_similar_settings": { params: {  }; result: SimilarSettings };
  /** The similar groups (stacks), oldest first; only one status, or only the group a photo is in. A photo a stack decision sent to the delete vault and that was brought back rejoins its stack undecided, and the stack is open again (CC-043). count is the stack's photos still in the archive (members in the delete vault are not counted), and the grid's stack flag (issue similar_stack) is put in step first: the photos of open stacks that still hold two (CC-046). With a filter (the window's filter bar, CC-102) only the stacks with at least one photo it finds; total counts those. */
  "similar/list_similar_groups": { params: { status?: GroupStatus | null; photo_id?: number | null; cursor?: string | null; page_size?: number | null; filter?: Filter | null }; result: Page<SimilarGroup> };
  /** Group similar photos over the whole archive, a date range or a selection (the Find similar photos utility). */
  "similar/start_find_similar": { params: { scope?: "archive" | "date_range" | "photos"; date_from?: string | null; date_to?: string | null; photo_ids?: number[] | null }; result: number };
  /** Change some of the similar-photo settings; keys left out stay as they are. */
  "similar/update_similar_settings": { params: { changes: SimilarSettingsChange }; result: SimilarSettings };
  /** Add a storage root, such as another archive disk. */
  "storage/create_storage_root": { params: { spec: StorageRootSpec }; result: StorageRoot };
  /** Help › About PyPhotoOrganizer (CC-102): the version, build date and where the library is. */
  "storage/get_about": { params: {  }; result: AboutInfo };
  /** The delete vault or prior revisions root in use on this machine, made when there is none (CC-026). */
  "storage/get_root_in_use": { params: { kind: SpecialKind }; result: EnsuredRoot };
  /** Whether this library still needs its folders, and the four folders (CC-059). */
  "storage/get_setup": { params: { base?: string | null }; result: SetupState };
  /** One storage root. */
  "storage/get_storage_root": { params: { root_id: number }; result: StorageRoot };
  /** Whether the safety copy of the database, made the first time a new version of the app opens it, went wrong. */
  "storage/get_version_copy": { params: {  }; result: VersionCopy };
  /** Whether videos are stored on their own video disks (off by default). */
  "storage/get_videos_on_own_disks": { params: {  }; result: boolean };
  /** The photo archive, videos, prior revisions and delete vault folders in use that this computer cannot find now (CC-083): no place known here, or the place is not there (a renamed or moved base folder, a disk not connected). Empty when all are there. */
  "storage/list_missing_folders": { params: {  }; result: MissingFolder[] };
  /** The roots in use (not retired) that this machine has no location for. */
  "storage/list_missing_root_locations": { params: { cursor?: string | null; page_size?: number | null }; result: Page<StorageRoot> };
  /** Every storage root, or only one kind, archive and video disks in fill order. */
  "storage/list_storage_roots": { params: { kind?: RootKind | null; cursor?: string | null; page_size?: number | null }; result: Page<StorageRoot> };
  /** Look at a folder chosen for the database without changing anything (CC-059). */
  "storage/preview_database_place": { params: { folder: string; photo_folders?: string[] | null }; result: DatabaseCheck };
  /** Look for every missing folder below the one folder the operator points to, without changing anything (CC-083). */
  "storage/preview_find_folders": { params: { folder: string }; result: FolderSearch };
  /** How many files Move into standard layout would move, with a sample. */
  "storage/preview_move_into_standard_layout": { params: {  }; result: LayoutPreview };
  /** The full folder set_root_place would use, to show before saving (CC-026). */
  "storage/preview_root_place": { params: { kind: SpecialKind; location: string }; result: string };
  /** Look at four chosen folders without changing anything (CC-059). */
  "storage/preview_setup": { params: { folders: SetupFolder[] }; result: SetupFolderCheck[] };
  /** Whether a delete vault's files sit straight in the folder chosen for it, and what tidying moves (CC-026). */
  "storage/preview_vault_own_folder": { params: { root_id: number }; result: TidyPreview };
  /** Move the library's database into a folder, by a checked copy, then switch (CC-059). */
  "storage/set_database_place": { params: { folder: string }; result: DatabaseMove };
  /** Search as preview_find_folders does and use every folder found from now on (CC-083). */
  "storage/set_found_folders": { params: { folder: string }; result: FolderSearch };
  /** Say where a storage root is on this machine (D-30: the one path this module takes). */
  "storage/set_root_location": { params: { root_id: number; location: string }; result: StorageRoot };
  /** Use a place chosen by hand for the delete vault or prior revisions from now on (CC-026). */
  "storage/set_root_place": { params: { kind: SpecialKind; location: string }; result: EnsuredRoot };
  /** Make the four folders and use them from now on (CC-059). */
  "storage/set_up_folders": { params: { folders: SetupFolder[]; use_anyway: SetupKind[] }; result: StorageRoot[] };
  /** Move a delete vault's recorded files into its own "Delete vault" folder inside the chosen one (CC-026). */
  "storage/set_vault_own_folder": { params: { root_id: number }; result: TidyPreview };
  /** Store new videos on their own disks, or with the photos. */
  "storage/set_videos_on_own_disks": { params: { on: boolean }; result: boolean };
  /** Move every file into the number-folder layout (year/month/day). */
  "storage/start_move_into_standard_layout": { params: {  }; result: number };
  /** Undo a finished Move into standard layout run, putting each file back where it was. */
  "storage/undo_move_into_standard_layout": { params: { job_id: number }; result: number };
  /** Rename a root, change its fill order or fill limit, or mark it full or retired. */
  "storage/update_storage_root": { params: { root_id: number; changes: StorageRootChanges }; result: StorageRoot };
  /** Turn the fix on for photos: This photo, the selection, or a whole dive (key U). */
  "underwater/add_underwater_fix": { params: { photo_ids: number[] }; result: UnderwaterFixResult };
  /** Looks right: clear Check this one from photos. */
  "underwater/approve_underwater_checks": { params: { photo_ids: number[] }; result: BatchResult };
  /** Show depth map (key M): the app's distance estimate as a picture, with its scale. */
  "underwater/get_depth_map": { params: { photo_id: number; size?: ImageSize }; result: DepthMap };
  /** The dive a photo belongs to (Whole dive). */
  "underwater/get_dive": { params: { photo_id: number }; result: Dive };
  /** The longest gap, in minutes, between photos of one dive (standard 45). */
  "underwater/get_dive_gap": { params: {  }; result: number };
  /** One photo's fix: on or off, its measurement and touch-ups, and whether it needs a check. */
  "underwater/get_underwater_fix": { params: { photo_id: number }; result: UnderwaterFix };
  /** Whether the depth model is on this computer, and its size and licence. */
  "underwater/get_underwater_model": { params: {  }; result: UnderwaterModel };
  /** Photos marked Check this one, with the reason, oldest first. */
  "underwater/list_underwater_checks": { params: { cursor?: string | null; page_size?: number | null }; result: Page<UnderwaterCheck> };
  /** Take the fix off photos (Remove). */
  "underwater/remove_underwater_fix": { params: { photo_ids: number[] }; result: BatchResult };
  /** Reset this photo: put the touch-ups back to what the app worked out; the fix stays on. */
  "underwater/restore_underwater_touchups": { params: { photo_ids: number[] }; result: BatchResult };
  /** Change the dive gap. Dives are worked out again with it at once. */
  "underwater/set_dive_gap": { params: { minutes: number }; result: number };
  /** Move the sliders: water type, depth, strength, warmth, tint, brightness, contrast, saturation. */
  "underwater/set_underwater_touchups": { params: { photo_ids: number[]; touchups: TouchupsChange }; result: TouchupResult };
  /** Apply these touch-ups to the rest of the dive. */
  "underwater/set_underwater_touchups_for_dive": { params: { photo_id: number }; result: TouchupResult };
  /** Download the depth model, with a progress bar (the first time the fix is used). */
  "underwater/start_underwater_model_download": { params: {  }; result: number };
  /** Schedule a utility: every night, some days of the week, or once a month, at a time. */
  "utilities/create_schedule": { params: { spec: ScheduleSpec }; result: Schedule };
  /** Remove a schedule. Jobs it already started are not touched. */
  "utilities/delete_schedule": { params: { schedule_id: number }; result: null };
  /** One schedule. */
  "utilities/get_schedule": { params: { schedule_id: number }; result: Schedule };
  /** Whether the scheduler service is running, and how much work is waiting. */
  "utilities/get_scheduler_status": { params: {  }; result: SchedulerStatus };
  /** One utility, for the right-hand side of the window. */
  "utilities/get_utility": { params: { utility: UtilityKey }; result: Utility };
  /** The one schedules list: every schedule, or one utility's, by next run. */
  "utilities/list_schedules": { params: { utility?: UtilityKey | null; cursor?: string | null; page_size?: number | null }; result: Page<Schedule> };
  /** Every utility in the window's order (by group), or one group. */
  "utilities/list_utilities": { params: { group?: UtilityGroup | null; cursor?: string | null; page_size?: number | null }; result: Page<Utility> };
  /** Run now: start a utility by handing over to its owner's start_ function. */
  "utilities/start_utility": { params: { utility: UtilityKey; options?: Record<string, unknown> | null }; result: number };
  /** Change a schedule's time, days, options or whether it is on. */
  "utilities/update_schedule": { params: { schedule_id: number; changes: ScheduleChange }; result: Schedule };
  /** The photos in the delete vault, newest deletion first. */
  "vault/list_deleted_photos": { params: { purged?: boolean | null; cursor?: string | null; page_size?: number | null }; result: Page<DeletedPhoto> };
  /** How many files, and how much space, Empty the vault would erase. */
  "vault/preview_purge_vault": { params: {  }; result: VaultPurgePreview };
  /** Bring photos back from the delete vault. */
  "vault/restore_deleted_photos": { params: { photo_ids: number[]; keep_red_x?: boolean }; result: RestoreResult };
  /** Erase and forget completely: chosen vault photos, their files erased or not (CC-041, D-46). */
  "vault/start_forget_deleted_photos": { params: { photo_ids: number[] }; result: number };
  /** Erase the files of chosen photos in the vault (today's Permanently Delete Selected). */
  "vault/start_purge_deleted_photos": { params: { photo_ids: number[] }; result: number };
  /** Empty the vault: erase every file in it that is not yet purged. */
  "vault/start_purge_vault": { params: {  }; result: number };
  /** The words in a short recording: what the operator said into the microphone. */
  "voice/get_spoken_text": { params: { audio: string }; result: SpokenText };
  /** Whether voice typing is ready on this computer: the model downloaded, its size, the choices. */
  "voice/get_voice_typing": { params: {  }; result: VoiceTyping };
  /** Remove the speech model from this computer (and any half-done download). Nothing else changes. */
  "voice/remove_voice_model": { params: {  }; result: VoiceTyping };
  /** Download the speech model of this size, once, with a progress bar; it can be cancelled. */
  "voice/start_voice_model_download": { params: { size: VoiceModelSize }; result: number };
}

export type ApiKey = keyof ApiFunctions;
export type ApiParams<K extends ApiKey> = ApiFunctions[K]["params"];
export type ApiResult<K extends ApiKey> = ApiFunctions[K]["result"];

/** Also served as GET with the params as query parameters. */
export const GET_ALLOWED: readonly ApiKey[] = [
  "albumexport/get_album_export",
  "albumexport/get_google_account",
  "albumexport/list_exported_albums",
  "albums/find_albums",
  "albums/get_album",
  "albums/get_album_cover",
  "albums/get_album_draft",
  "albums/list_album_drafts",
  "albums/list_album_folder_photos",
  "albums/list_album_folders",
  "albums/list_album_history",
  "albums/list_album_suggestions",
  "albums/list_album_targets",
  "albums/list_albums",
  "albums/list_photo_albums",
  "albums/list_pinned_albums",
  "albums/list_recent_albums",
  "archive/get_filename_template",
  "archive/get_photo_files",
  "archive/list_waiting_imports",
  "archive/list_waiting_photos",
  "audit/get_audit_reminder",
  "audit/get_change",
  "audit/list_changes",
  "audit/list_import_log",
  "backup/get_backup_settings",
  "backup/get_backup_status",
  "backup/get_backup_suggestion",
  "backup/list_backup_snapshots",
  "checkout/get_check_out",
  "checkout/get_last_export",
  "checkout/get_sidecar_formats",
  "checkout/list_check_in_changes",
  "checkout/list_check_outs",
  "checkout/list_export_log",
  "copies/get_copy_group",
  "copies/get_photo_filter_settings",
  "copies/list_copy_groups",
  "copies/list_import_similar_groups",
  "dates/find_clock_shift_batches",
  "dates/get_date_evidence",
  "dates/get_review_accuracy",
  "dates/get_score_weights",
  "dates/list_score_profiles",
  "edits/find_red_eyes",
  "edits/get_edits",
  "edits/get_straighten_angle",
  "filewriter/get_pending_writes_summary",
  "filewriter/list_pending_writes",
  "filewriter/list_write_errors",
  "filewriter/list_write_runs",
  "filters/find_library_holidays",
  "filters/find_next_issue",
  "filters/find_photos",
  "filters/find_search_suggestions",
  "filters/get_filter_bar_shortcuts",
  "filters/get_filter_defaults",
  "filters/get_node_filter",
  "filters/get_photo",
  "filters/get_saved_filter",
  "filters/list_filter_usage",
  "filters/list_holiday_calendars",
  "filters/list_holiday_dates",
  "filters/list_holidays",
  "filters/list_saved_filters",
  "filters/list_tree_nodes",
  "filters/list_viewer_tabs",
  "images/get_file_info",
  "images/get_thumbnail_address",
  "images/get_thumbnail_cache",
  "images/get_video_converter",
  "images/get_video_playback",
  "imports/get_import_session",
  "imports/get_import_settings",
  "imports/list_event_clues",
  "imports/list_import_files",
  "imports/list_import_sessions",
  "imports/list_import_sources",
  "imports/list_left_out_files",
  "imports/list_metadata_evidence",
  "imports/list_sidecars",
  "imports/list_watched_folders",
  "jobs/get_job",
  "jobs/list_jobs",
  "merge/get_duplicate_rules",
  "merge/get_sidecar_conflict",
  "merge/list_copies",
  "merge/list_duplicate_groups",
  "merge/list_lost_marks",
  "merge/list_metadata_resolutions",
  "merge/list_upgrade_candidates",
  "migration/get_migration_report",
  "places/find_places",
  "places/get_map_country_choices",
  "places/get_map_data",
  "places/get_world_map_offer",
  "places/list_location_groups",
  "places/list_location_suggestions",
  "places/list_map_areas",
  "places/list_saved_places",
  "places/list_track_points",
  "places/list_tracks",
  "ratings/find_tags",
  "ratings/get_colour_label_names",
  "ratings/list_photo_tags",
  "ratings/list_red_x_photos",
  "ratings/list_tags",
  "review/find_date_clues",
  "review/find_related_photos",
  "review/get_date_review",
  "review/get_review_counts",
  "review/get_spot_check_rate",
  "review/list_made_old",
  "settings/get_archive_settings",
  "settings/get_features",
  "settings/get_key_bindings",
  "settings/get_person_use",
  "settings/get_screen_choices",
  "settings/list_people",
  "similar/get_similar_group",
  "similar/get_similar_settings",
  "storage/get_about",
  "storage/get_root_in_use",
  "storage/get_setup",
  "storage/get_storage_root",
  "storage/get_version_copy",
  "storage/get_videos_on_own_disks",
  "storage/list_missing_folders",
  "storage/list_missing_root_locations",
  "storage/list_storage_roots",
  "underwater/get_depth_map",
  "underwater/get_dive",
  "underwater/get_dive_gap",
  "underwater/get_underwater_fix",
  "underwater/get_underwater_model",
  "underwater/list_underwater_checks",
  "utilities/get_schedule",
  "utilities/get_scheduler_status",
  "utilities/get_utility",
  "utilities/list_schedules",
  "utilities/list_utilities",
  "vault/list_deleted_photos",
  "voice/get_spoken_text",
  "voice/get_voice_typing",
];

/** Answer with image bytes, not JSON. */
export const BINARY_RESULTS: readonly ApiKey[] = [
  "edits/preview_edit",
  "images/get_image",
  "images/get_thumbnail",
  "underwater/get_depth_map",
];

/** The cache-for-ever address of a thumbnail or image (sizes phone, small, medium, large,
 * screen, full); file_hash and thumbnail_version come from PhotoSummary. */
export function imagePath(photoId: number, fileHash: string, thumbnailVersion: number, size: ImageSize): string {
  return `${IMAGE_BASE}/${photoId}/${fileHash}/${thumbnailVersion}/${size}`;
}

/** Where a video's own file streams from, with range requests (CC-070): the <video> element's src. */
export function videoPath(photoId: number): string {
  return `${VIDEO_BASE}/${photoId}`;
}

/** A video converted for playing (CC-075): H.264/AAC MP4, small (at most 720 pixels on its shorter
 * side) or full size; it streams as it is made. */
export function videoPlayPath(photoId: number, size: VideoSize): string {
  return `${VIDEO_BASE}/${photoId}/play/${size}`;
}
