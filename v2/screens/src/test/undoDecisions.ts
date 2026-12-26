/**
 * What Undo does after every call a screen makes that changes something (CC-091).
 *
 * A change with no step of its own made Ctrl+Z take back an older change of another photo (a check-out did). So each
 * such call, in each file that makes it, is decided here; undoDecisions.test.ts looks through the screens and fails
 * when one is new, gone, or made once more than written here. To add one, decide first:
 *
 * - undo: the screen gives an Undo step (notify with { label: "Undo", run }), also for what its Undo itself calls;
 * - final: the screen says it cannot be undone (notify with { final }), so Undo says so and changes nothing;
 * - own: a window with its own Undo button; when it closes, the whole visit is one step (edit/editUndo.ts);
 * - undoes: the call is itself the taking back;
 * - elsewhere: the step is added by the screen that calls this file (ELSEWHERE says which);
 * - setting: how the app works, changed back where it was changed; no photo, album or date is touched;
 * - outside: copies outside the library (exports, backups, map pictures), or a whole new library folder;
 * - suggests: makes suggestions only; using one is a change with its own step;
 * - job: pauses, resumes or stops work whose start had its step;
 * - view: what is on the screen.
 *
 * " x2": the file names the call twice.
 */
export type Decision = "undo" | "final" | "own" | "undoes" | "elsewhere" | "setting" | "outside" | "suggests" | "job" | "view";

export const UNDO_DECISIONS: Record<string, Partial<Record<Decision, string>>> = {
  "PhotoReview.tsx": { view: "filters/create_viewer_tab x2 filters/delete_viewer_tab filters/update_viewer_tab x2" },
  "albumexport/ExportWindow.tsx": { outside: "albumexport/start_rebuild_export albumexport/start_refresh_all_exports albumexport/start_refresh_export", setting: "albumexport/create_google_sign_in albumexport/delete_google_sign_in albumexport/set_google_sign_in_code", undo: "albumexport/update_album_export x2" },
  "albums/AlbumPanel.tsx": { undo: "albums/delete_album albums/set_album_membership albums/set_album_parent albums/set_album_pinned x2 albums/set_album_protected albums/set_album_shared_with x2 albums/update_album x5" },
  "albums/AlbumsTab.tsx": { undo: "albums/create_album albums/set_album_cover albums/set_album_membership albums/set_album_parent albums/set_album_shared_with albums/update_album x4" },
  "albums/ExportSection.tsx": { outside: "albumexport/start_rebuild_export albumexport/start_refresh_export", undo: "albumexport/update_album_export x2" },
  "albums/FolderView.tsx": { undo: "albums/create_album_folder albums/delete_album_folder albums/set_album_folder albums/update_album_folder" },
  "albums/NewAlbumDialog.tsx": { undo: "albums/create_album" },
  "albums/SaveSmartAlbum.tsx": { undo: "albums/create_album_from_filter albums/update_album x2" },
  "albums/WhoCanSee.tsx": { setting: "settings/add_person" },
  "albums/albumUndo.ts": { undoes: "albums/undo_album_change" },
  "albums/putIn.ts": { undo: "albums/add_to_album x2 albums/remove_from_album albums/set_album_folder", undoes: "albums/undo_album_change ratings/undo_last_apply" },
  "albums/takeOut.ts": { undo: "albums/add_to_album albums/remove_from_album", undoes: "albums/undo_album_change" },
  "components/CorrectDates.tsx": { undo: "review/set_date_unknown review/set_taken_date", undoes: "review/undo_last_decision x2" },
  "components/DamagedIssue.tsx": { undo: "imports/set_damaged_files_kept x2" },
  "components/DetailsPanel.tsx": { undo: "edits/add_edit edits/update_orientation ratings/add_tags x2 ratings/remove_tags review/set_taken_date x2", undoes: "ratings/undo_last_apply x3 review/undo_last_decision x2" },
  "components/FilterBar.tsx": { setting: "filters/set_filter_bar_shortcuts" },
  "components/FilterBuilder.tsx": { setting: "filters/set_filter_bar_shortcuts" },
  "components/FilterWindow.tsx": { undo: "albums/create_album_from_filter" },
  "components/IPhoneIssue.tsx": { final: "edits/set_iphone_edits_choice" },
  "components/IssuesBox.tsx": { undo: "review/set_date_unknown review/set_no_date review/set_taken_date x4", undoes: "review/undo_last_decision x3" },
  "components/SmallPictureIssue.tsx": { final: "copies/set_small_pictures_kept" },
  "components/SidecarIssue.tsx": { undo: "merge/set_sidecar_choice", undoes: "merge/undo_merge" },
  "components/TagDialog.tsx": { undo: "ratings/add_tags", undoes: "ratings/undo_last_apply" },
  "components/TitleCaption.tsx": { undo: "ratings/set_photo_text", undoes: "ratings/undo_last_apply" },
  "delete/MarkedSection.tsx": { setting: "storage/set_root_location", undo: "ratings/delete_red_x_photos ratings/toggle_red_x x2 vault/restore_deleted_photos", undoes: "ratings/undo_last_apply x3" },
  "delete/VaultSection.tsx": { final: "vault/restore_deleted_photos vault/start_forget_deleted_photos vault/start_purge_deleted_photos vault/start_purge_vault" },
  "edit/EditView.tsx": { own: "edits/add_edit x3 edits/delete_edits edits/remove_edit x2 edits/restore_edit edits/undo_edit edits/update_edit edits/update_orientation" },
  "edit/UnderwaterView.tsx": { own: "edits/delete_edits edits/remove_edit edits/undo_edit underwater/add_underwater_fix underwater/approve_underwater_checks underwater/remove_underwater_fix underwater/restore_underwater_touchups underwater/set_dive_gap underwater/set_underwater_touchups x2 underwater/set_underwater_touchups_for_dive underwater/start_underwater_model_download" },
  "edit/cropForMe.ts": { own: "edits/add_edit x2 edits/remove_edit x3 edits/update_edit x3" },
  "edit/editUndo.ts": { own: "edits/restore_edit edits/undo_edit x2" },
  "export/CheckOutsWindow.tsx": { final: "checkout/approve_check_in checkout/reject_check_in checkout/start_check_in" },
  "export/ExportDialog.tsx": { final: "checkout/start_export", setting: "checkout/set_sidecar_formats" },
  "import/History.tsx": { final: "copies/start_import_anyway imports/start_retry_import_files" },
  "import/InterruptedImport.tsx": { final: "jobs/resume_job" },
  "import/Running.tsx": { final: "jobs/resume_job", job: "jobs/cancel_job jobs/pause_job" },
  "import/StartImport.tsx": { elsewhere: "imports/start_import", setting: "copies/update_photo_filter_settings imports/add_import_source imports/remove_import_source imports/set_skipped_folder_names imports/set_source_owner storage/update_storage_root utilities/create_schedule" },
  "import/Waiting.tsx": { final: "archive/approve_waiting_photos merge/set_kept_copy", undo: "archive/reject_waiting_photos merge/approve_merge review/set_date_unknown review/set_taken_date vault/restore_deleted_photos", undoes: "merge/undo_merge review/undo_last_decision" },
  "import/engine.ts": { suggests: "similar/start_find_similar" },
  "import/exported.ts": { elsewhere: "checkout/approve_new_version" },
  "map/LocationReview.tsx": { final: "places/approve_location_suggestions places/reject_location_suggestions places/set_photo_place", undo: "places/set_places_not_needed x2" },
  "map/CountryChooser.tsx": { outside: "places/start_map_countries_download" },
  "map/MapStorage.tsx": { outside: "places/delete_map_area places/start_map_area_download" },
  "map/WorldMapDownload.tsx": { outside: "places/start_world_map_download x2", job: "jobs/cancel_job" },
  "map/useFindPositions.ts": { suggests: "utilities/start_utility" },
  "migration/MigrationWindow.tsx": { final: "migration/start_migration" },
  "people/NewPerson.tsx": { setting: "settings/add_person" },
  "people/PeopleWindow.tsx": { setting: "settings/add_person", undo: "settings/remove_person settings/update_person x2", undoes: "settings/restore_person" },
  "people/SetOwnerDialog.tsx": { undo: "archive/set_photo_owner x2" },
  "review/DuplicateRules.tsx": { setting: "merge/restore_standard_duplicate_rules merge/set_duplicate_rules" },
  "review/DuplicatesWindow.tsx": { undo: "merge/start_settle_duplicates", undoes: "merge/undo_merge" },
  "review/NeedsReviewWindow.tsx": { undo: "review/remove_from_spot_check review/set_date_unknown review/set_no_date review/set_taken_date x5 review/start_time_shift", undoes: "review/undo_last_decision" },
  "settings/ArchiveDisks.tsx": { setting: "storage/create_storage_root storage/set_root_location x2 storage/set_vault_own_folder storage/update_storage_root" },
  "settings/BackupPage.tsx": { final: "backup/restore_file_from_backup", outside: "backup/create_backup_line backup/start_backup_check backup/start_backup_now", setting: "backup/set_backup_place", undo: "backup/set_backup_settings x2" },
  "settings/BackupWhere.tsx": { setting: "backup/set_backup_later backup/set_backup_place" },
  "settings/FeaturesPage.tsx": { setting: "settings/set_feature" },
  "settings/GeneralPage.tsx": { setting: "archive/set_filename_template x2", undo: "settings/update_archive_settings" },
  "settings/HolidaysPage.tsx": { setting: "filters/add_calendar_holidays filters/add_holiday_from_library filters/create_holiday filters/delete_holiday filters/update_holiday x2" },
  "settings/ImportPage.tsx": { undo: "copies/update_photo_filter_settings imports/set_file_endings x2 imports/set_import_speed imports/set_sidecar_extensions x2 imports/set_skipped_folder_names x3 review/set_spot_check_rate similar/update_similar_settings x3" },
  "settings/KeysPage.tsx": { setting: "settings/set_key_bindings" },
  "settings/MorePages.tsx": { setting: "albumexport/create_google_sign_in albumexport/delete_google_sign_in", undo: "audit/set_audit_reminder_years checkout/set_sidecar_formats images/set_thumbnail_cache_limit underwater/set_dive_gap" },
  "settings/settingUndo.ts": { undoes: "audit/set_audit_reminder_years checkout/set_sidecar_formats copies/update_photo_filter_settings images/set_thumbnail_cache_limit imports/set_file_endings imports/set_import_speed imports/set_sidecar_extensions imports/set_skipped_folder_names review/set_spot_check_rate settings/update_archive_settings similar/update_similar_settings underwater/set_dive_gap" },
  "settings/PlaceChooser.tsx": { setting: "storage/set_root_place" },
  "settings/RestorePicker.tsx": { outside: "backup/start_restore" },
  "setup/FindFolders.tsx": { setting: "storage/set_found_folders" },
  "setup/SetupScreen.tsx": { setting: "backup/set_backup_later storage/set_database_place storage/set_up_folders" },
  "setup/YourFolders.tsx": { setting: "storage/set_database_place" },
  "similar/CompareWindow.tsx": { undo: "merge/approve_merge ratings/delete_red_x_photos ratings/toggle_red_x x2 vault/restore_deleted_photos", undoes: "merge/undo_merge ratings/undo_last_apply x2" },
  "similar/SimilarWindow.tsx": { final: "similar/create_similar_stack" },
  "similar/stacks.ts": { final: "similar/create_similar_stack" },
  "similar/SimilarIssue.tsx": { undo: "merge/approve_merge", undoes: "merge/undo_merge" },
  "state/choices.ts": { view: "settings/update_screen_choices" },
  "state/useMarks.ts": { undo: "ratings/set_colour_label ratings/set_rating ratings/toggle_favourite x2 ratings/toggle_red_x x2", undoes: "ratings/undo_last_apply" },
  "utilities/CheckLibrary.tsx": { final: "dates/start_library_fix" },
  "utilities/ScheduleDialog.tsx": { setting: "utilities/create_schedule utilities/delete_schedule utilities/update_schedule" },
  "utilities/UtilitiesWindow.tsx": { final: "utilities/start_utility", job: "jobs/cancel_job x2 jobs/pause_job x2 jobs/resume_job x2", setting: "utilities/update_schedule" },
  "utilities/WatchedFolders.tsx": { setting: "imports/add_watched_folder imports/remove_watched_folder imports/update_watched_folder" },
  "utilities/panes.tsx": { setting: "archive/set_filename_template similar/update_similar_settings" },
  "utilities/useUtilitiesScreens.tsx": { final: "utilities/start_utility" },
  "voice/VoiceSettings.tsx": { setting: "voice/remove_voice_model" },
  "voice/VoiceSetup.tsx": { setting: "voice/start_voice_model_download", job: "jobs/cancel_job" },
};

/** The file that adds the step, for "elsewhere". */
export const ELSEWHERE: Record<string, string> = {
  "import/StartImport.tsx": "import/ImportWindow.tsx",
  "import/exported.ts": "import/History.tsx",
};

/** The utilities Run now starts that change no photo, album or date: the rest say why they cannot be undone (FINAL in
 * utilities/UtilitiesWindow.tsx). Write changes to files puts into the files what was changed before, with its step. */
export const UTILITIES_WITHOUT_STEP = [
  "import_logs", "check_archive", "find_similar", "rebuild_thumbnails", "refresh_filter_albums", "write_to_files",
  "location_suggestions", "backup_database", "refresh_all_exports",
];
