# 2 · Changes by step

The import keeps today's scan, filter, hash and copy; four steps are inserted, and the copy into the archive moves to the end, after approval.

## A near one-for-one upgrade

Version 2 has its own database, built as a near one-for-one copy of today's schema. A one-time migration tool copies an existing database into it; the original is only read, never changed, and stays the way back. Every difference from today's schema is listed with its reason under Changes to existing schema; everything else is under Added schema. After migration every setting starts at today's behaviour, so new behaviour is switched on step by step. The full guarantee is in tab 3, Schema and migration guarantee.

## Rule for schema changes

Every existing table, column and allowed value keeps its name and meaning unless a change has a strong reason, stated under Changes to existing schema. Nothing is renamed for taste. New things are new tables, new columns or new allowed values, listed under Added schema.

- No existing field changes what it means or how today's code fills it; date_reliable and metadata_quality_score are still set exactly as now, and the Date Score sits beside them.

- The migration tool is the only way from today's database to version 2. Version 2 does not open a database from today's app directly, and today's app does not open a version 2 database.

- A UniquePhotos row keeps meaning "this photo is in the archive", and `file_hash` stays its key, one row per file version; photos waiting for review live in the new ImportStaging table until step 10.

- UnreliableDates stays the date review queue, so adding score, level and status columns keeps its purpose.

## Step 1 · Scan folders (changed)

**What changes.** get_file_list() builds two lists instead of one: media files from the existing file-endings setting (its default widened to every format the spec handles, MPG included; RAW later), and sidecar files from a new sidecar_extensions setting. Each sidecar is paired with its photo by base name and folder (.picasa.ini with its whole folder). A sidecar with no photo is logged and not imported. The Import window offers one file-type choice, Skip videos. Every other file that is not a photo or video the app can read (documents, Thumbs.db, and RAW files until a later version) is always skipped and listed in the import history.

**Why.** Adding sidecar endings to the media list would send them into the filter, which opens every file as an image and drops whatever fails to open.

**Module.** get_file_list() in DuplicateFileDetection.py.

**Schema added.** DatabaseMetadata gets sidecar_extensions.

## Step 2 · Read all metadata (new)

**What changes.** Before anything is filtered or hashed, one ExifTool call per batch reads every tag group (EXIF, IPTC, XMP, MakerNotes, QuickTime) from each file, plus its paired sidecars, its filename and its folder path. Every value is stored verbatim with its group and where it came from. Folder words, keywords and album names are also stored as clues for the later album-suggestion tool. Sidecars are read here and never copied anywhere afterwards.

**Why.** Today metadata is read only for the one copy that is kept, after the filter and dedup have already thrown files away. Reading first means a filtered or duplicate file still contributes what it knows, and nothing that existed at intake is lost.

**Module.** New metadata reader, called from the import worker before the filter.

**Schema added.** New tables MetadataEvidence and EventClues.

## Step 3 · Filter non-photos (changed)

**What changes.** photo_filter.py runs after the read and uses the stored width and height instead of opening each file with Pillow. A file with a camera Make or Model in its metadata passes the size, square and name-pattern rules. Videos still bypass the filter, and the rules themselves are unchanged for files with no camera information.

**Why.** Early digital cameras and scans produce small files that the size rules drop as web graphics; camera information shows they are real photos.

**Module.** PhotoFilter in photo_filter.py.

**Schema added.** Setting camera_overrides_size (on by default); FileProcessingLog operation gets a new value for files the override kept.

## Step 4 · Hash and group copies (changed)

**What changes.** find_duplicates() keeps the SHA-256 full hash and the content hash; the partial-hash stage is removed, and one read of each file produces the full hash, the content hash, the thumbnail and the perceptual hash. When a match is found, in this import or already in the database, the copy joins that photo's group in ImportStaging with all its evidence, instead of being skipped. DuplicateMapping is still written exactly as today.

**Why.** The first copy found is often not the one with the best date; a copy skipped today may be the only one that still carries its camera EXIF or a sidecar.

**Module.** find_duplicates() in DuplicateFileDetection.py.

**Schema added.** New table ImportStaging, one row per copy found.

## Step 5 · Score the date (new)

**What changes.** A new scorer replaces the fixed priority in get_creation_date(). For each group of copies it weighs every date found (camera EXIF, tool-set EXIF, IPTC, XMP, video, GPS, sidecars, the photo's own filename, the folder and other dated photos in that folder) and produces a suggested date, its precision, a Date Score from 0 to 100, a level from 1 to 5 and any conflicts. Folder reliability is worked out from how many of a folder's well-dated photos agree with it.

**Why.** The fixed order trusts the first date it finds. The trial showed EXIF stamped by import tools, folders with the wrong month and renamed files; only weighing all the evidence catches these.

**Module.** New scorer; get_creation_date() stays in the code for videos and as a fallback, but no longer decides the date for imports.

**Schema added.** New tables DateEvidence and FolderReliability; setting score_weights.

## Step 6 · Choose the copy to keep (new)

**What changes.** From each group the better picture is kept. When the pixels are identical, the copy with the camera-written date is kept. When they differ (a downsized or edited copy), both are imported; with Similar photos on they are grouped as a flagged stack for the operator to decide. Every import then runs the metadata merge: tags, GPS, captions, ratings and every other field from all copies are merged into the kept photo, gaps automatically and real differences flagged, so no metadata is thrown away with a copy. Every other copy stays recorded.

**Why.** "First found wins" could keep a small re-save and drop the camera original, or keep the right picture with the wrong date.

**Module.** New step in the import worker between scoring and the archive copy.

**Schema added.** ImportStaging records which copy is kept and why.

## Step 7 · Metadata upgrade (unchanged)

**What it does.** perform_metadata_upgrades() and the Upgrade Review dialog stay as they are. When a later import brings a better copy of a photo already in the archive, it is offered as an upgrade, as today.

**Why it stays.** Steps 5 and 6 handle copies within one import; only a later import can bring a better copy of a photo already archived.

**Schema added.** None.

## Step 8 · Auto-approve or queue (new)

**Default.** Review before archive is off by default, so every photo is approved at import and goes into the archive, as today; doubtful dates, conflicts and likely duplicates are flagged for fixing at any time. A later date fix moves the file, unseen by the operator, who finds photos through the app. The queue described below applies only when the operator switches Review before archive on.

**What changes.** With review on, every photo waits in the import staging area for the operator, Good (Level 1: score 90 or more, day precision, no conflict) ones included; the operator chooses which photos to work on and in what order. Every photo gets a row in the review queue with its score, level and suggested date. With review on, similar shots are also grouped during the import, and the approval screen shows the photos three ways: By date; Similar shots, where the operator keeps the best of each burst and decides on any photo that looks like one already in the archive (a smaller or re-sent copy); and Copies, which lists files found twice in the import, with the copy kept and why, and files already in the archive, which are not imported again. Rejected photos go to the delete vault and never reach the archive.

**Why.** The operator spends time only on photos whose evidence is uncertain or in conflict; in the trial that was about 22% of photos.

**Module.** New step in the import worker.

**Schema added.** Setting auto_approve_level; ImportStaging status values Staged, Queued, Approved, Archived.

## Step 9 · Review and approve dates (changed)

**What changes.** Date review moves into Photo Review: the Needs review sidebar section lists the photos and the filter bar narrows them, building on the date correction Photo Review already has today (unreliable-date filters, status badges, the batch Date Correction dialog and Reorganize Marked Files). Added:

- **Filters:** the four existing flag checkboxes stay; five level checkboxes and a Date Score range slider are added.

- **Group by:** folder, duplicate group, camera batch, time cluster.

- **Evidence panel:** the collapsible-section panel from the Photo Review window (FileDetailsPanel), filled from the database instead of re-reading the file: the score breakdown, every date found and its source, conflicts, all copies and which was kept, absorbed sidecars (keywords, description, people tags, ratings), camera and GPS.

- **Shared group information:** what related photos say about this one, such as "18 of 20 photos in this folder say 2015-07-12", the folder's reliability, and the dates of neighbours in time, by camera and by GPS.

- **Batch dialog:** adds "accept suggested date" and "apply to the whole group".

- **Statuses:** Approved and Archived are added after Pending, Corrected and Reorganized.

- **Scale:** filtering moves from in-memory Python lists into the SQL query, so review works with hundreds of thousands of rows.

**Why.** The operator decides with all the evidence in view, and one decision covers a whole group rather than one photo at a time.

**Module.** New React screens for Needs review, the evidence panel and Correct date (C11, C14), carrying over what photo_review/query_panel.py, review_window.py and date_correction_dialog.py do today; the evidence panel follows today's FileDetailsPanel layout. The unused date_corrections_tab.py, unreliable_dates_grid_model.py and unreliable_dates_grid_view.py, left from the Import GUI's removed Date Corrections tab, are not carried over.

**Schema added.** UnreliableDates gets date_score, date_level, suggested_date and review_status; flag_reason gets new values for the levels.

## Step 10 · Write approved photos into the archive (changed)

**What changes.** organize_files() runs during the import as today: for every photo when Review before archive is off (the default), and, when it is on, it first copies every photo into the import staging area and moves it into the archive once approved. It copies the kept image (never sidecars) into the date folder for its approved date and creates its UniquePhotos row with the new date columns. Corrected dates are written with ExifTool, date fields only, replacing (exif_writer.write_exif_date), which re-encoded the image and dropped XMP and IPTC.

**Why.** Photos are in the archive at once, filed under the best date known (or 0000/00/00 and partial-date folders), and a later date fix moves the file; an operator who wants nothing archived before review switches Review before archive on.

**Consequence.** With Review before archive on, photos wait in the import staging area inside the archive root (_Import/\<import session\>/), never in their source folders, so the source can be deleted safely as soon as the import finishes. Each import can switch review on or off for itself. Inside the staging area photos are laid out in the same date folders as the archive, on the disk currently being filled, so approving a photo is a move to the matching spot within one disk. Imported folder trees are never kept on disk: each becomes a folder-tree album (see Viewer). Date-based file names, when on, are given at import wherever a file lands.

**Module.** organize_files() in DuplicateFileDetection.py; exif_writer.py replaced by the ExifTool writer.

**Schema added.** UniquePhotos gets date_score, date_level and date_precision; date_source gets new values (filename, folder, sidecar, GPS, operator).

## Tools (run any time on photos in the archive)

These run after import and work only on archived photos, so they can rely on approved dates.

### Export (new)

**What changes.** Exports photos together with sidecars rebuilt from the database, in the formats the operator picks, using approved archive data. Today's exports are reports and lists, and albums are a one-way copy.

**Why.** Sidecars no longer exist as files once absorbed; other apps still need them.

**Schema added.** New table ExportLog; setting sidecar_formats.

### Check-out and check-in (new)

**What changes.** A checked-out photo is copied out with its checksum recorded. On check-in, a changed file or edited sidecar goes through the same read, scoring and metadata merge as any import and follows the Review before archive setting: off (the default), changes go straight in and anything doubtful is flagged; on, they wait for approval. The original stays in the Prior Revision Archive.

**Why.** Edits made in other tools reach the archive through the same rules as every import. Today the archive change scanner accepts pixel changes automatically and ignores metadata-only edits.

**Schema added.** New table CheckOuts (path, checksum, status).

### Suggest albums from time clusters (utility, version 2.5)

**What changes.** A utility in Archive Maintenance, planned for version 2.5 and not part of Photo Review, that the operator starts; it runs in three stages on archived photos:

1.  **Build candidates** from the clues captured at step 2 (folder words, keywords, sidecar albums), time gaps between photos, GPS clusters and a holiday calendar (24–26 December is Christmas, Swedish "Jul" included).

2.  **Review:** candidates appear in the utility's own suggestions list; the operator merges, splits, names, places them in the album tree and approves them.

3.  **Create:** each approved candidate becomes a hand-picked album, and the write job writes its tags into the files.

Each photo records whether it has been grouped (Not grouped, Candidate, Assigned, None) and which rules version grouped it. A later run touches only photos that are Not grouped or were grouped by older rules.

**Why.** Events matter as much as date, GPS and people, and an event is simply an album; grouping by time is only reliable once dates are approved.

**Schema added.** New table AlbumCandidates (each candidate's name, dates, score, status and the album made from it); UniquePhotos gets cluster_status and cluster_pass.

### Filter bar: find, rate and tag (new)

**What changes.** Photo Review becomes the one screen for finding photos in the archive and rating, labelling, tagging and flagging them for later finding and culling. It already has a search builder, saved searches and a details panel; this adds new filters, ratings, colour labels and one-action tagging. Photo Review's existing triage flags (delete, favorite, fix date) and their keys are the model for applying ratings, colour labels and tags, and carry over unchanged; there is no separate Triage window.

**Filters (any combination):**

- **Date and time period:** from and to (Monday 10 June to Friday 14 June), or a start and a duration (Tuesday 16:00 for the next 24 hours). With or without GPS, this covers trips and any run of photos.

- **Holiday:** any holiday from any country or religion, found by search; every Christmas across all years, grouped by year; one action creates an album per year ("Christmas 2000" to "Christmas 2025"), or pick only Christmas 2025.

- **Location:** a GPS area on its own, or with a period.

- **Original folder or path:** where the photo, or any copy of it, was before it came into the archive.

- **Already given:** tags, albums, colour, rating, flags.

- **Date quality:** level and Date Score.

- **Person:** later, with the people module.

Filters combine with AND by default, and the operator can switch any join to OR and group rules (Spec 3, How filters combine); within one filter several values match any of them (Anna or Ben); every range can be open-ended (from 1 July 2025 onward) and can hold several ranges, matching any. Results sort by year, month, day, original folder or album, and group by year, month, day, holiday, location, original folder, camera, import session, album, tag, rating, colour label, date level, issue, duplicate group, camera batch or time cluster, with an optional second level (Location, then Day; see Results and grouping in Spec 3). A whole group can be selected at once.

**Ratings, colour labels, tags and flags:**

- **Tags:** any number of keywords per photo; albums write theirs the same way.

- **Colour label:** red, yellow, green, blue or purple.

- **Rating:** 1 to 5 stars.

- **Flags:** the existing triage flags (favorite, delete, fix date).

Ratings, colour labels and tags use the standard fields other photo apps read (XMP rating, XMP label, IPTC and XMP keywords), so they survive export and are understood elsewhere. Ratings, colour labels and keywords already in files and sidecars are read at import: in the trial dumps about 10,500 files and sidecars carried keywords and about 4,800 carried people names, while ratings were rare (79) and no colour labels were found.

**Where and how ratings, colours and tags are saved.** Ratings, colours and tags can be set and cleared in every window that shows photos, with the same keys and menu everywhere. A change on one photo saves to the database immediately; changes to hundreds of selected photos are staged and saved with one Apply button. Writing them into the image files takes about 20–30 ms per photo in testing, so selections of up to 200 photos are written straight after Apply, in the background; larger ones, which can reach tens of thousands of files, go to a batch job with progress, pause and resume.

**Dropped from the earlier draft.** Camera search, "more like this", and automatic trips, big days, sessions, seasons and repeat places; the period, holiday and location filters cover them. "More like this" would need visual similarity, which the app cannot do today; it belongs later, next to face recognition.

**Why.** One filter screen with ratings, colour labels, tags and flags replaces folder browsing: find by time, place, holiday or origin, rate, label or tag once, and find the same photos again later or hand them to culling, export or the album tools.

**Module.** The filter bar and grid overlays (rating, colour and flag) are new React screens (C14) over the query engine (C8), which builds on photo_review/query_builder.py; the existing SavedQueries table; Triage's flagging pattern and its TriageActions table, unchanged.

**Schema added.** New tables PhotoTags, PhotoMarks, PhotoGPS, Holidays, HolidayDates and MarkWriteJobs; new keys in SavedQueries.query_json; UniquePhotos.revision_reason gets the new value tag_write.

**Scheduled jobs.** One background service, built on today's auto-import service and its scheduler and started by the system (systemd on Linux), runs every scheduled job one at a time, even with Photo Review closed. Every utility where a schedule makes sense (the write job, Rename archive files, Apply rotations, Find similar photos, filter album Refresh, auto-import, and album suggestions in version 2.5) gets a Schedule option next to Run now; album exports stay manual. One schedules list shows next run, last run and result.

### Storage and browsing (principle)

**What changes.** Files on disk stay in plain date folders and never move for organising; every other way of organising lives in the database as a tree the operator can browse: archive folders, original folders, tags, albums, ratings and colours, and saved filters, with people later; places are found through the map, the place filter and grouping by place. Any tree can be combined with the filter bar, and any saved filter can become a filter tree that updates itself, such as Trip to Spain 2025 › July, August, each month with its photos.

**Why.** Each photo has one home on disk, but can sit in many trees at once, with no copies. Reorganising tags, albums or folders never moves a file. Because tags, album tags, ratings and colour labels are also written into the files, the organisation survives even without the database.

**Module.** A browse sidebar in Photo Review built from existing and new tables; the archive layout keeps the existing organization_template setting, limited to number folders (year/month/day by default, or year/month); a migrated archive keeps its own layout until Move into standard layout is run. Date-based file names default to year-month-day-time with dashes (2025-07-14-153000).

**Archive on several disks.** The operator lists the storage locations the archive may use and can add more later; the archive fills them in order up to a fill limit (90% by default), never splits a year folder across disks, and never moves files already stored. Videos can optionally have their own disks (off by default), filled the same way, because videos can be massive and are often backed up on a different schedule. Today's app has one location per vault and fails an import when its disk is full. Each disk is a storage root (StorageRoots); UniquePhotos gets root_id.

**Schema added.** None: the trees are read from the tables above and the original paths the app already keeps.

### Viewer: albums, trees and tabs (changed)

**What changes.** Photo Review gets a new layout: a sidebar of everything the operator can browse, and a main area where each node opens in its own tab, each with its own filter bar and grid.

**One kind of album.** Albums, the app's one existing grouping feature, become the only grouping: events, single-level and tree albums, and internal and external albums are no longer separate kinds. Each album gets its photos by hand (hand-picked), from a named saved filter (filter album), or not at all (it only holds other albums). Any album can have sub-albums, each making the same choice for itself; a filter album can sit under a hand-picked album, never the reverse, and hand-picked albums hold photos at every level. An event is an album named after something that happened, kept for example under a pinned, protected Events album.

**Filter albums.** Each points to a named saved filter and has its own album name; the operator must choose where it looks (within the parent, within the whole album, or the whole archive). It can group itself by date, place, tag, colour, rating, review status and issue type, or original folder, up to three levels. New and changed photos are checked against filter albums at once; saving a changed filter runs a batch job with a preview, and a Refresh button covers the rest. Write as tags, off by default, lets a filter album write tags like a hand-picked one; it is on for the folder-tree albums import creates.

**Saved filters and system filters.** One Saved filters window (New, Edit, Copy, Rename, Delete, Used in). The review lists become locked system filters that can be copied in full and changed. A filter an album uses cannot be deleted; removing a filter album removes only the tags it wrote, after a preview.

**Suggestion filter.** A hand-picked album can show photos matching an attached filter, for the operator to tick in; nothing is added on its own.

**Protect and Pin.** A protected album cannot be deleted or lose its sub-albums or tags until it is unprotected; pinned albums sit at the top of the sidebar and are shown first on the phone.

**Export settings.** Any album can also be copied out, to a folder, a Meural card layout or a Google Photos album, named with archive names or a template, as one folder (the default, as today) or keep the tree, and updated only when the operator presses **Refresh** (add new, replace stale, remove departed) or **Rebuild** (delete the album's copies and export again). Members are linked by photo ID, never copied inside the app; today a photo in three albums is four files and edits never reach the copies, and Refresh fixes that. There is no separate Photo Frames album: a frame is fed by any album exported as one folder.

**Define, then write.** The operator builds the tree and the albums visually as a draft in Manage Albums, now the album tree editor, with a live preview; one Write saves it. Dragging moves an album, which always has one parent; every move shows its impact first and can be undone. Photo Review's filter bar offers Save as filter and Save as album; a selection offers Add to album at any level, also in the preview window and Import History.

**Albums and tags.** Tags are the main way to organise and find ("Kitchen" finds every kitchen in every branch). Hand-picked albums always tag their photos with the album's path under Albums ›, each level also as a plain keyword; filter albums only with Write as tags on; tags never create albums unless the operator chooses "Make album from this tag". Every photo's details show its albums and tags, and the write job writes the albums into the file, as a keyword tree other apps can read and in a private XMP section the app reads back exactly. Videos are handled the same way: MP4, MOV, M4V and 3GP are written inside the file; AVI, MKV, WEBM, MTS and WMV keep this in the database and get an .xmp sidecar on export.

**Order.** Filter albums sort by two or three fields; hand-picked albums can also be ordered by hand, using the existing but unused display_order column.

**Existing albums carry on.** After migration every existing album is a hand-picked album with export settings (its copy folder), import sub-albums show as its children, and an optional action turns long names such as "My Homes - Spain - Kitchen renovation" into a real tree. Today's app keeps working on its own, untouched database.

**Folder trees at import, and acting like today.** Import no longer creates sub-albums and never keeps a folder tree on disk. When it brings in a folder tree, it creates one folder-tree album: a filter album named after the top folder (My Homes), whose filter is "original folder under My Homes", grouped by original folder, with Write as tags on, so it shows My Homes › Spain › Kitchen and writes that path as keywords. Why: the operator is importing a structure that physically exists today and is used for searching and navigating; once the physical folders are gone, it must exist virtually, as an album to browse and as keywords to search. Sub-albums today's app already made stay as they are. Settings restore today's behaviour for new albums (with export settings), album copies (snapshots) and import approval (straight into the archive); a migrated database starts with today's behaviour, a new one with the new.

**Storage.** Each photo gets a small whole-number ID; hand-picked albums without export settings list their photos in a lean new table. Measured at 1,000,000 album rows: 23 MB instead of 426 MB, about 3 ms to open a 10,000-photo album.

**Sidebar sections:** Pinned; Library (all photos, recent imports, undated); Needs review; Archive folders; Original folders; Albums; Saved filters; Tags; Ratings and colours; People (later); Map; Trash and duplicates.

**Flags and keys.** The separate Triage tool is retired and its flags move into Photo Review: F toggles favourite, D toggles the red X (flagged for deletion), Delete deletes now after one confirmation to the delete vault, and C opens Correct date (it was D). On a selection, the key removes the flag when every photo has it and adds it otherwise. Delete marked photos reviews every red X and moves them to the delete vault in one batch. Favourite is a filter condition, so a filter album can hold only favourites; favourites found at import (a Picasa star, Google Takeout's favorited, a digiKam or Lightroom pick, other sidecars) become the favourite flag, and a five-star rating never does. Today favourites and the red X exist only in the Triage tool, and nothing there ever deletes the marked photos.

**Exports to Google Photos.** Google Photos is the one direct upload target in version 2, after one sign-in in Google's window, with its tokens in the system keyring. Amazon, Apple and other services get a folder export that their own sync app picks up.

**Why.** One kind of album instead of four kinds plus events means one set of rules to learn and to build; one place to browse by date, folder, album, tag, person or rule; no duplicate files inside the app; and folders for frames and sharing that are correct whenever the operator refreshes them.

**Module.** New React screens for the sidebar, tabs and one grid per tab (C14), replacing today's Qt windows; albums, export, refresh and rebuild in the engine (C9, L1), building on album_manager.py and album_worker.py.

**Schema added.** New table ViewerTabs; new columns on Albums (how it gets its photos, saved filter and where it looks, grouping, Write as tags, suggestion filter, Protect, Pin, export settings, refresh and rebuild times), AlbumPhotos (photo ID, copied version) and SavedQueries (system flag).

### Map and locations (new)

**What changes.** A map view, in Photo Review and the web and phone apps, shows photos as bubbles that split as you zoom; the visible area can become part of a filter. Photos without GPS are placed by group (drag a day or album onto a spot, or pick a saved place such as "Nerja house"), and the app suggests positions from GPS-tagged photos taken minutes apart, from a phone location track, or from place words in the original folder path, file name or keywords, ranked below camera GPS, sidecar GPS and the metadata's place fields, with disagreements flagged as "places disagree". Every position records its precision (exact, estimated, area only, or set by the operator) and, when it did not come from the camera, how it was set: by association with another photo, which it names, from a track, a saved place, or by hand, so it is never mistaken for camera GPS.

**Location review window.** Suggestions are grouped by day or trip, most reliable first. The map shows known positions as solid pins and suggestions as hollow pins; the operator accepts a group or a selection, drags a pin to correct it, sets a saved place or area only, or rejects, with A, R and N keys. Area-only positions are written into files as place names, never as coordinates.

**Why.** Many older photos have no GPS, and placing 300 photos one at a time takes an evening; by group and by batch it takes minutes.

**Module.** A web map page (MapLibre reading self-hosted Protomaps map files) shared by browser, phone and the desktop app's web view; an offline place-name lookup for place filters and area-only positions. There is no Places tree: the map is the way to browse by place, and it stays light because only the bubbles in view are computed and drawn.

**Schema added.** New tables SavedPlaces and TrackPoints; PhotoGPS gets precision, status, method, reliability, reason and place name.

## Version 2 foundations

**What changes.** Version 2 runs on Windows, Mac and Linux, and is built so a home server can take over in version 3 without another migration:

- **Paths.** Every file location is stored as a root (each archive disk, each optional video disk, prior revision archive, delete vault, album folders, sources, export targets) plus a relative path with forward slashes. Each machine records where each root lives, so one database works on a Windows desktop and a Linux server. File names the app creates are safe on both systems.

- **Core separate from screens.** Import, metadata, scoring, queries and albums live in the Python engine, which contains no screen code, enforced by a test. The screens are one web UI in React with TypeScript, the same on the desktop, in a browser and on phones, and reach the engine only through the FastAPI layer. Long work runs as background jobs with progress kept in the database.

- **Stack.** A Python engine, SQLite, one web UI in React with TypeScript, FastAPI in every mode, an Electron wrapper for the desktop, and installers for Windows, Mac and Linux; PySide6 is dropped. The reasons are in the Stack decisions document.

- **Import speed.** Import runs on several cores at once: Background, Normal (the default) or Full, all at low priority; a scheduled overnight batch uses the whole machine. The number of workers follows both cores and free memory, and is lower for spinning drives and network shares.

**Originals: Copy or Move.** Today's Copy or Move setting stays, with Copy the default, but Move changes: an original is deleted only after its archive copy is read back and matches, and only once the whole import has finished; failed, skipped and waiting files stay where they were (Spec 3, Originals: Copy or Move).

- **Metadata tools.** Pillow stays for image work. ExifTool, bundled on Windows, reads all metadata at import and writes dates, tags, ratings, colour labels, GPS, the original folder and the photo ID without re-encoding the image; it runs in batch mode so import stays fast. piexif is dropped.

- **Sidecar conflicts.** At intake the XMP inside each file is compared with its sidecar. Gaps and same-value-different-form cases resolve automatically; anything else sets one flag per photo, and the review shows the differences when opened.

- **Delete vault.** The two existing permanent-delete actions stay but erase only the file; the photo's records and import data are kept, marked purged.

- **Phone photos.** Phone import is version 4.5, not version 2; tab 3 records how it will work (PhotoSync sending originals into a watched Inbox, imported following the Review before archive setting). In version 2 a sync tool copying files into a watched folder is simply more files in a folder.

- **Ready for remote edits.** Every change goes through one core path that records it in a change log, so phone and web edits in version 3.5 or 4 can be applied on the PC.

- **Similar photos.** Each photo gets a perceptual hash; bursts, near-duplicates and format conversions taken close in time are grouped into stacks for culling, never merged automatically. Find similar also searches the whole library, whatever the dates, with a NumPy scan over the perceptual hash, so a WhatsApp copy, a print scan or a copy with a wrong date is found. Runs as an import option (a background job after import, can be turned off) or as a utility in Archive Maintenance at any time. For an import with Review before archive on, it runs during the import itself, so the groups are ready on the approval screen.

- **Features page.** One switch per optional feature (similar photos, map, holidays, ratings and colour labels, tags), all on by default. Utilities such as export have no switch. Off hides the feature in every window and stops its background work; its data is kept and returns when switched back on. Culling stays simple: stacks with a suggested pick, no AI culling module.

- **Metadata merge.** A fixed step of every import, always on. One shared step settles metadata differences wherever copies meet: identical copies with different EXIF, IPTC or XMP, similar stacks, and file against sidecar. Gaps fill automatically; real differences are shown side by side for the operator; every copy's original metadata stays in the database. Before one photo is kept, the operator sees all of them side by side, what will be filled in from the others, and each real difference as a choice.

<!-- -->

- **Service layer.** Screens call only service functions; only those touch the database, enforced by a test. Every function takes who is asking first, uses plain data, stable IDs, pages and defined error codes, and keeps no hidden state, and the FastAPI layer puts each one at a web address in every mode, local included; version 3's MCP server wraps the same functions with no rewrite. Today 13 screen files query the database directly.

- **SQLite only.** Standard SQL only, no triggers or database-specific features, so PostgreSQL can be added later. Required for the background jobs: WAL always on, saves in batches of about 100, and a wait-and-retry when the database is busy.

- **Security preparation.** No logins in version 2; who is asking on every call, an owner on every photo and album, and every secret in the system keyring with no insecure fallback. The engine listens only to its own computer by default and refuses any request without the secret key it makes at each start, so web pages open in the browser cannot reach it.

- **Change audit.** Every change after import is recorded once, with old and new value, when and who; rollback screens come later. An import is one audit entry, and each photo stores its import session ID. Per-file log rows only for files that did not become photos. Purge is manual only, with a preview and an export first; today's automatic log retention is removed.

- **Edits saved as instructions.** Quick Fix, red-eye, straighten, crop, the colour sliders and Underwater fix are stored as instructions in the database and the file's private XMP, never written into the archive file; thumbnails, the full view and exports show the edited photo. This replaces today's Edit dialog, which rewrites the file. Underwater fix is part of the core build and works on one photo or a whole dive.

- **Utilities window.** Every utility in one window, grouped down the left, with Run now and Schedule on the right, in Photo Review's look.

**Why (these additions).** Server readiness, traceable changes and safe, fast edits, decided while the version 2 design was reviewed; each is detailed in tab 3.

**Why.** The operator plans a Windows release and later a server with web and phone access; full Windows paths in the database would force another migration. Keeping every import record matches the rule that nothing that came in is ever lost.

**Module.** New core package (the Python engine); path_resolver.py extended to roots and machines; new metadata reader around ExifTool; deletion code in database_metadata.py changed to keep records, and the deleted-files screen rebuilt in React.

**Schema added.** New tables StorageRoots, RootLocations, Jobs, MetadataResolutions, ChangeLog, SimilarGroups and SimilarGroupMembers; UniquePhotos gets perceptual_hash; sidecar_conflict on ImportStaging; DeletedFiles gets purged_timestamp.

## Changes to existing schema

Version 2 keeps today's live schema almost exactly. These are the only differences, each with its reason. Today's live schema is the one created by database_metadata.py, DuplicateFileDetection.py, audit_manager.py, progress_persistence.py, the auto-import watcher, the triage module and the cloud sync manager.

| #  | Object                                                                                                                                                                        | Today                                                                                                                                                                                                                                   | Version 2                                                                                                                                                                                                                                                | Why                                                                                                                                                                 |
|-----|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| 1   | The database                                                                                                                                                                  | Upgraded in place by each new version                                                                                                                                                                                                   | A new version 2 database, filled once by the migration tool; the old database is only read                                                                                                                                                               | Start clean without carrying old definitions; the untouched old database is the way back                                                                            |
| 2   | database_schema.py                                                                                                                                                            | A second definition of every table. Only the cloud tables are created from it, and many of its definitions differ from the live ones (for example ArchiveMetadata instead of DatabaseMetadata, detection_reason instead of flag_reason) | Removed; one definition per table. The cloud tables move into it unchanged                                                                                                                                                                               | Two definitions that disagree mislead every developer who reads them                                                                                                |
| 3   | DatabaseMetadata location columns: archive_location, video_archive_location, prior_revision_archive_location, delete_vault_location, backup_location, thumbnail_cache_dir     | Full paths, valid on one machine only                                                                                                                                                                                                   | Moved to the new StorageRoots and RootLocations tables (one location per root per machine)                                                                                                                                                               | The same database must work on Windows, Linux and the future server                                                                                                 |
| 4   | SourceDirectories.path, Albums.storage_location                                                                                                                               | Full paths                                                                                                                                                                                                                              | A reference to a storage root                                                                                                                                                                                                                            | Same as 3                                                                                                                                                           |
| 5   | Full-path columns that already have a relative twin: AlbumPhotos.album_file_path, UnreliableDates.archive_path, DeletedFiles.original_archive_path and delete_vault_path      | Both the full path and the relative twin (relative_album_path, relative_archive_path, relative_vault_path) are kept                                                                                                                     | The full-path column is dropped; the relative twin stays                                                                                                                                                                                                 | The twin already holds the same information; one source of truth, and it works on any machine                                                                       |
| 6   | Other columns that locate files: UnreliableDates.original_archive_path, ThumbnailCache.thumbnail_path, CloudUploadQueue.local_path                                            | Full paths                                                                                                                                                                                                                              | Relative to a storage root                                                                                                                                                                                                                               | Same as 3                                                                                                                                                           |
| 7   | UniquePhotos.file_name                                                                                                                                                        | Holds a source path or an archive path, depending on history                                                                                                                                                                            | Kept as is, as history; never used to find a file (relative_path and storage_type do that)                                                                                                                                                               | Its mixed meaning is a known trap in today's code                                                                                                                   |
| 8   | DeletedFiles rows                                                                                                                                                             | Removed by Permanently Purge Vault and Permanently Delete Selected                                                                                                                                                                      | Kept, with purged_timestamp set; only the file is erased                                                                                                                                                                                                 | Nothing that came in is ever lost                                                                                                                                   |
| 9   | AlbumPhotos.display_order                                                                                                                                                     | Exists and is indexed, never set                                                                                                                                                                                                        | Holds the manual order of hand-picked albums                                                                                                                                                                                                             | The column was already there for this                                                                                                                               |
| 10  | New allowed values in existing fields                                                                                                                                         | —                                                                                                                                                                                                                                       | UnreliableDates.flag_reason: date_level_2 to date_level_5, before_1900, spot_check. UniquePhotos.date_source: filename, folder, sidecar, gps, neighbours, operator. UniquePhotos.revision_reason: tag_write. FileProcessingLog.operation: kept_by_camera | New features record what they did in the fields that already exist for it                                                                                           |
| 11  | UniquePhotos.partial_hash and partial_hash_bytes, the index idx_unique_partial_hash, and the settings partial_hash_enabled, partial_hash_bytes and partial_hash_min_file_size | A SHA-256 of the first 16 KB of a file, used to skip reading a file that turns out to be new                                                                                                                                            | Dropped; the migration does not copy them                                                                                                                                                                                                                | Every new file is read in full anyway, and finding a full hash is instant with an index; one read of each file now gives every hash. A column removal, not a rename |

**Not changed.** UniquePhotos keeps file_hash as its key, one row per file version linked by revised_photo; the new photo_id is an added column shared by all versions of a photo. Every other table, column and value is copied with its name and meaning.

### Migration, table by table

The migration tool reads today's database and writes a new one. It never writes to the old database.

| What the tool does                                    | Tables                                                                                                                                                                                                                                                             |
|-------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Copies as is                                          | SourceDirectorySubAlbums, FileRenameHistory, SavedQueries, AuditQueue, QuickBackups, MetadataUpgradeHistory, ImportSession, FileProcessingLog, DuplicateMapping, AuditRetentionSettings, ProcessedFiles, ImportRuns, TriageActions, CloudSyncStatus, FileLocations |
| Copies and assigns photo IDs                          | UniquePhotos: one photo_id per revision chain, following revised_photo; the same ID is filled into AlbumPhotos and the other tables that gain photo_id                                                                                                             |
| Copies and converts paths (changes 3 to 6)            | DatabaseMetadata (locations become storage roots for this machine), SourceDirectories, Albums, AlbumPhotos, UnreliableDates, DeletedFiles                                                                                                                          |
| Requires empty first, and stops with a message if not | PendingOperations (unfinished crash recovery), CloudUploadQueue (uploads still waiting)                                                                                                                                                                            |
| Does not copy; rebuilt by version 2                   | ThumbnailCache (thumbnails are made again), HashCache, ProgressSessions, ScannedDirectories, ProcessingCheckpoints (state of an unfinished import, so imports are finished or cancelled first)                                                                     |

After copying, the tool compares row counts table by table and spot-checks that sample files resolve to existing paths, then reports the result. It can be run again from scratch at any time.

## Added schema

Twenty-eight new tables, new columns on existing tables, and new keys in one JSON field. New allowed values in existing fields are listed under Changes to existing schema.

| Object                      | Kind of change          | Added                                                                                                                                 | Step                           |
|-----------------------------|-------------------------|---------------------------------------------------------------------------------------------------------------------------------------|--------------------------------|
| DatabaseMetadata            | New columns (settings)  | sidecar_extensions, camera_overrides_size, score_weights, auto_approve_level, sidecar_formats, filter_defaults                        | 1, 3, 5, 8, Export, Filter bar |
| MetadataEvidence            | New table               | Every tag value, verbatim, per file and sidecar                                                                                       | 2                              |
| EventClues                  | New table               | Folder words, keywords and albums per file                                                                                            | 2                              |
| FileProcessingLog.operation | New value               | File kept by the camera override                                                                                                      | 3                              |
| ImportStaging               | New table               | One row per copy: group, kept flag and reason, status                                                                                 | 4, 6, 8                        |
| DateEvidence                | New table               | Each date found, its source, precision and points                                                                                     | 5                              |
| FolderReliability           | New table               | Per folder: matching and dated reference photos, reliability                                                                          | 5                              |
| UnreliableDates             | New columns, new values | date_score, date_level, suggested_date, review_status; new flag_reason values                                                         | 9                              |
| UniquePhotos                | New columns, new values | date_score, date_level, date_precision; new date_source values                                                                        | 10                             |
| UniquePhotos                | New columns, new value  | cluster_status, cluster_pass; revision_reason value tag_write                                                                         | Album suggestions, Filter bar  |
| AlbumCandidates             | New tables              | Album candidates found from time clusters, and the album made from each                                                               | Album suggestions              |
| PhotoTags                   | New table               | Tags (keywords) per photo                                                                                                             | Filter bar                     |
| PhotoMarks                  | New table               | Rating and colour label per photo                                                                                                     | Filter bar                     |
| PhotoGPS                    | New table               | Numeric latitude and longitude per photo, indexed for location filters                                                                | Filter bar                     |
| Holidays, HolidayDates      | New tables              | The operator's holiday calendar from any country or religion, and each holiday's dates per year                                       | Filter bar                     |
| MarkWriteJobs               | New table               | Each write-to-files job: scope, totals, errors, status                                                                                | Filter bar                     |
| SavedQueries.query_json     | New keys                | Date window or duration, holidays and years, GPS area, original folder, ratings, colour labels and flags, date quality, tree grouping | Filter bar                     |
| ExportLog                   | New table               | What was exported, when, with which sidecars                                                                                          | Export                         |
| CheckOuts                   | New table               | Path, checksum, status of each checked-out photo                                                                                      | Check-out                      |

Unchanged: DuplicateMapping, MetadataUpgradeHistory, TriageActions, and the existing date_reliable and metadata_quality_score columns.

Added for the viewer:

| Object      | Kind of change | Added                                                                                                                                                                                                                                                                                                                                                                                                                    | Step   |
|-------------|----------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|--------|
| Albums      | New columns    | membership (hand-picked, filter, none), filter_id, scope, group_by, write_tags, suggest_filter_id, is_protected, is_pinned, sort_json, tag_mode, tag_path, export_enabled, export_shape, target_type, target_ref, copy_name_mode, copy_name_template, cached_count, last_refresh, last_rebuild; new tables AlbumDrafts, AlbumMembers, AlbumHistory and PhotoIds; UniquePhotos gets photo_id; SavedQueries gets is_system | Viewer |
| AlbumPhotos | New columns    | photo_id, copied_version; the existing display_order is now used for the manual order                                                                                                                                                                                                                                                                                                                                    | Viewer |
| ViewerTabs  | New table      | Open tabs, their node and filter, kept between sessions                                                                                                                                                                                                                                                                                                                                                                  | Viewer |

Added for the version 2 foundations:

| Object                             | Kind of change | Added                                                                                                                                                                                                                                                                                   | Step                   |
|------------------------------------|----------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|------------------------|
| StorageRoots, RootLocations        | New tables     | Each storage root (each archive disk with its position, fill limit and status; each optional video disk; the vaults, album and export folders), and where it lives on each machine; UniquePhotos gets root_id. One table for all locations, replacing a separate ArchiveLocations table | Foundations            |
| SavedPlaces, TrackPoints           | New tables     | Places used often (name, position, radius), and location-track points (source, time, position, accuracy)                                                                                                                                                                                | Map and locations      |
| PhotoGPS                           | New columns    | Precision, status, method (camera, association with another photo, which it names, track, saved place, area, operator), reliability, reason and place name                                                                                                                              | Map and locations      |
| Jobs                               | New table      | Background work: type, progress, status, result                                                                                                                                                                                                                                         | Foundations            |
| MetadataResolutions                | New table      | Each metadata merge decision, automatic or by the operator: photo, field, value taken, source copy or sidecar, rule                                                                                                                                                                     | 2, Foundations         |
| ImportStaging                      | New column     | sidecar_conflict                                                                                                                                                                                                                                                                        | 2, 9                   |
| DeletedFiles                       | New column     | purged_timestamp; records are no longer deleted on purge                                                                                                                                                                                                                                | Foundations            |
| ChangeLog                          | New table      | Every change made through the core: what, to which photo, old and new value, where it came from                                                                                                                                                                                         | Foundations            |
| SimilarGroups, SimilarGroupMembers | New tables     | Similar groups with their pick and status; each member's closeness and keep or reject                                                                                                                                                                                                   | Import option, utility |
| UniquePhotos, DatabaseMetadata     | New columns    | perceptual_hash; settings similar_on_import, similar_time_window, similar_threshold, enabled_features                                                                                                                                                                                   | Import option, utility |
