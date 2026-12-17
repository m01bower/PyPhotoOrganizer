# Phase 1: architect decisions

The specs leave some gaps and a few contradictions. Phase 1 settles each one here, so the
schema and contracts can be frozen. Each decision says what was decided, why, and what it
changes. The `[D-nn]` marks in `core/db/schema.sql` point here.

Decisions marked **for the operator** change behaviour or go beyond the specs' lists; the
rest are technical choices that follow from the specs.

## Photos and import

**D-01 · Photo IDs are given out at import, before the archive.** When an import forms a
copy group (step 4), the group gets a photo ID straight away; a copy of a photo already in
the archive takes that photo's ID. Why: every contract refers to photos by photo_id, and
photos waiting for approval (Review before archive on) must be shown, rated and approved
like any other. The UniquePhotos row is still made only when the photo is filed (step 10),
as Spec 2 requires. Outcome: one ID for a photo from the moment it is found.

**D-02 · Two separate statuses: where a file is, and where its review is.**
ImportStaging.status says where each found file is: Unpaired, Skipped, Filtered, Staged,
NotKept, Queued, Approved, Archived, Rejected (Skipped, NotKept and Rejected are added to
the spec's list for files the spec says are listed, not kept, or rejected).
UnreliableDates.review_status says where the review is: Pending, Corrected, Reorganized,
Approved, NoDate, Archived. A photo filed with review off but still needing a look stays
Pending; "Archived" means the review is closed and the file sits under its final date.
Why: Spec 3 sets review_status to Archived at step 10 even for photos still needing
review, which would hide them from Needs review. **For the operator.**

**D-03 · Searchable fields live in PhotoFields**, one row per photo: title, caption,
camera, lens, size, software, orientation, video length, and the approved taken date in
camera local time. Why: Spec 3 asks for "searchable columns" but names none.

**D-04 · Original folders live in PhotoFolders**: the photo's original folder and every
other folder a copy was found in ("Also found in"), never overwritten.

**D-05 · Every review flag and issue is a row in PhotoIssues** (no date, partial date,
dates disagree, sidecar conflict, likely duplicate, midnight, lone date, outlier and so on),
so Needs review and the date-quality filters run in SQL with paging.

**D-14 · Precision is year, month, day or time** (Spec 5's TakenDate). "Before <date>" is
not a precision: a date that is only a limit is marked is_limit / role 'limit'.

**D-15 · A kept edited copy is linked to its original in PhotoLinks.**

**D-17 · Sidecars are stored in a Sidecars table**, byte for byte, with link strength
(locked, probable, weak), the stale flag, and every exported and checked-in version.

**D-18 · Same-picture duplicates and similar photos share SimilarGroups**, told apart by kind.

**D-29 · A confirmed month-only or year-only date** gets score 100, level 1, its own
precision, and review status Approved; it stays in a 00 folder. Level 1's "exact to the
day" rule applies to automatic acceptance only. Why: Spec 3 says such a date becomes an
accepted, person-confirmed date, and also that it is never Level 1. **For the operator.**

## Settings and features

**D-16 · Features page keys and defaults.** enabled_features holds: date_names,
similar_photos, map_places, holidays, ratings_labels, tags, underwater_fix,
write_into_files (on by default), and review_before_archive and google_photos_export (off
by default). Review before archive is also mirrored in auto_approve_level (0 when on, 5 when
off), and each import records the choice made for it. Why: Spec 3, Spec 2 and Spec 7 list
different sets; this is their union, with Spec 7's defaults.

**D-20 · Date-based file names reuse today's filename_template and enable_file_rename**,
with the date template and renaming on by default in a new database. The migration keeps
today's values, and never renames.

**D-21 · The widened list of file types is a new setting, file_endings.** Today it lives
in settings.json; version 2 keeps it in the database with the other archive settings.

**D-22 · New settings are columns of DatabaseMetadata**, one per setting, with JSON for
the grouped ones (score_weights, score_profiles, duplicate_rules, filter_defaults). An
empty score_weights means "the shipped defaults", which the date-scoring module owns.
import_speed holds background, normal or full; overnight is an option of a schedule.

**Theme (Match the system, Dark, Light) is kept by each screen**, not in the database,
because it belongs to the device: a phone and a desktop can differ.

## Storage

**D-09 · Storage root kinds**: archive, video, prior_revision, delete_vault, album,
export, source, backup. Each source folder is a root. The thumbnail cache is
not a root: it is per machine and rebuilt, so thumbnail paths are relative to that
machine's cache folder. Tables that keep relative paths name their root (UnreliableDates,
DeletedFiles, CloudUploadQueue, ExportLog, CheckOuts).

**D-10 · A machine is identified by a UUID** made once and kept in that machine's own app
settings folder, never in the database.

**D-11 · Owners**: PhotoIds, Albums, SavedQueries and ViewerTabs carry owner_id (always the
operator, 1, in version 2), so version 3 sharing needs no schema change.

**D-12 · Thumbnail version** is kept per photo in PhotoIds and raised by every edit or turn;
thumbnail addresses are hash plus version, so browsers can keep them forever.

**D-13 · The perceptual hash is stored as a signed 64-bit integer** (SQLite has no
unsigned type); the NumPy scan reads it as unsigned.

**D-19 · Carried tables the spec missed or placed elsewhere.** FavoritesArchive (today's
favourites-copy setting, which no code acted on) is **not** carried: an exported filter album
(favourite = yes) does the same job. The
auto-import watcher's two tables move from their separate file into the one database. The
progress tables of progress_persistence.py are not carried: no part of today's app uses
them, and jobs now hold their own checkpoints. (Operator, 2026-12-16.)

**D-23 · Album names must be unique among their siblings**, not across the whole archive
as today, because albums are now a tree ("Italy" can sit under both 2019 and 2022).
**For the operator.**

## Edits, places and the audit

**D-06 · Edit instructions are rows in PhotoEdits**, in order, each with its kind and
settings as JSON. Undo marks the newest one undone; a new edit after Undo drops the undone
ones. A change to several photos shares one request ID and is one Undo. Quarter turns stay
an orientation flag (PhotoFields.orientation), not an instruction.

**D-07 · Underwater fix state lives in UnderwaterState**: recognised, the app's own
measurement, touched by the operator, needs a check and why, and the dive it belongs to.
Depth maps are cache files on each machine.

**D-08 · Pending writes to files** for anything other than tags, ratings and labels (dates,
orientation, favourite, original folder, photo ID, edits, place, title and caption) are
rows in PendingFileWrites. MarkWriteJobs (the spec's table) records each write run; its
progress lives in Jobs.

**D-24 · A photo has at most one approved position**; suggestions and rejected suggestions
are kept beside it in PhotoGPS.

**D-25 · Job states**: queued, running, paused, cancelling, succeeded, failed, cancelled,
interrupted. A job stopped by a restart is marked interrupted and, if its kind can resume,
continues from its checkpoint.

**D-26 · Schedules are a table** (utility, time, days, next and last run).

**D-27 · ChangeLog is the one change-audit table.** AuditQueue (today's retry queue) and
AuditRetentionSettings are carried as Spec 2 says, but version 2 never purges on its own.

## Contracts

**D-28 · More verbs.** The style guide's verbs cannot say undo, approve, reject, cancel,
pause, resume, restore or check, which the screens need. These eight are added, with the
same rules (ctx first, batch results, jobs for long work). **For the operator.**

**D-30 · Where an absolute path must cross a contract.** Only three kinds of call take a
place on disk: setting where a storage root is on this machine, adding an import source,
and choosing an export folder. Each takes it as text from the folder picker, checks it,
and stores it as a root; it never comes back out. Everything else uses IDs. **For the
operator.**

**D-31 · The import job is owned by C1** (it runs C1 to C5 in order); approving and
rejecting photos waiting in review is owned by C5, which files them.

**D-32 · Version 2 code lives in the v2/ folder** of the repository, beside today's app,
which stays untouched and working until the migration.

## Settled after the module contracts were written

The module builders' questions, answered by the architect.

**D-33 · Schema additions the contracts showed were missing.**
- DatabaseMetadata.photo_filter holds today's photo filter settings (size, dimensions,
  small squares, name patterns).
- filter_shortcuts holds pinned sections, rules and saved filters, not only filter IDs.
- Holidays gains month, day and since_year for personal holidays.
- Schedules gains day_of_month.
- CheckOuts gains export_mode.
- PhotoGPS gains saved_place_id.
- A Tracks table groups TrackPoints.
- A MapAreas table lists downloaded map areas.
- Albums.holiday_key becomes the re-run key for any "Create albums for selected groups".

**D-34 · Job types added:** rebuild_thumbnails, check_archive and backup_database.

**D-35 · Who owns what where two modules met.**
- Choosing another kept copy belongs to C4 (`merge.set_kept_copy`); C2 only lists copy groups.
- Apply rotations belongs to C12 (`edits`), because it turns pixels and keeps the prior file.
- Clock-shift batches are found by C3 and applied through C11 (`review.start_time_shift`).
- The similar-photos time window has one column (similar_time_window). L4's settings own it;
  C4's duplicate rules show and set the same value.
- Retrying failed files and "Import anyway" for filtered files both run C1's import job (D-31).

**D-36 · One Undo for a merge or a whole settle run is its request ID.** Every change a
merge makes is recorded in ChangeLog under that request, so undo_merge reverses all
of them together. A merge_id is that request ID, and needs no table of its own.

**D-37 · Shapes shared by two modules stay with the module that owns them.** The owner
exports them and the other module imports them from the owner's service.py: FileId from
imports, TimeShift from dates, ImageData from images, FilterQuery from filters. They move
into core/contracts/shapes.py only if a third module needs them.

**D-38 · Machine-only settings stay on the machine.** The thumbnail cache limit and
whether the underwater model is downloaded live in that machine's settings folder (D-10),
not in the database.

**Smaller choices the builders made, accepted as written:**
- "Leave for later" stores nothing.
- Typing a date sets Corrected; accepting a found date sets Approved.
- Inside a filter group, AND binds tighter than OR.
- A month-only photo matches a date window only if the window covers its whole month
  (Spec 7 decision 8).
- Protect blocks every change to an album except adding photos and pinning.
- Google sign-in is three calls, not a job.
- A GPX track is sent as text, not a path.
- Write jobs refuse to start while one is already running (CONFLICT).

## The operator's answers (phase 1 review, 2026-12-16)

- **D-02 confirmed.** A photo imported with review required stays Pending until it is approved.
- **D-29 changed.** A month-only or year-only date is never 100%. When the operator
  confirms one, it scores 89, Level 2, and is Approved, so it leaves Needs review.
- **D-23 changed.** Album names are unique across the whole archive, ignoring case.
  The database enforces it.
- **D-28 accepted.** Function names are internal; the operator never sees them. None of
  them is a Python built-in or keyword (checked by a test).
- **D-30 accepted.**
- **Q-45 settled.** The change-history export goes to the backup storage.
- **Saved filter names** are unique ignoring case. The database enforces it.
- **D-19 settled.** The favourites-copy setting is dropped; an exported album does the job.

## Sharing by person (operator, 2026-12-16)

The operator wants family members to see parts of the archive once version 3 adds logins:
a partner sees her own photos, or the whole archive, or a date range such as 2020 to today
from anyone's photos; a former spouse sees only a date range such as 1980 to 2020. This fits
Spec 3's planned album sharing: each case is a shared filter album, and photos with no date
never match a date range.

**D-39 · Version 2 prepares for it with two additions (CC-004):**
- Each import source records whose photos it holds, so photos imported from a partner's
  phone are owned by her from the start (PhotoIds.owner_id).
- Filters gain a "whose photos" condition (owner is / is not), so such albums can be built
  in version 2 and shared once logins exist.

## Release numbers (operator, 2026-12-16)

**D-40 · This app is PyPhotoOrganizer 3.0; the server and sharing release is 4.0.**
The earlier PySide6 app already calls itself "Version 2.1" on its start screen, so the numbering
moves up one:

| In the specs and the code's history | Released as |
|---|---|
| version 1 (the PySide6 app, "Version 2.1" on its splash) | the earlier app, 2.x |
| version 2 (this rebuild, the `v2/` folder, branch `version-2`) | **3.0** |
| version 3 (home server, logins, sharing, MCP) | **4.0** |
| version 3.5 or 4 (edits from phone or web) | 4.5 or 5 |

The folder `v2/` and the branch `version-2` keep their names (internal only). The spec documents
are not edited; read their "version 2" as 3.0 and "version 3" as 4.0. Text people see says
3.0 / 4.0; code comments and docs may keep the spec's names until touched.

**D-41 · One menu bar, five menus (operator, 2026-12-16, after the first real run).**
The packaged app showed two menu bars (the window's own and the page's). Only the page's menu bar
stays, on every system; the window's own menu is removed (a Mac keeps its minimal app menu with
Quit). The top level follows the earlier app's simplicity: **Import, Review, Albums, Settings, Help**.
- Import: Import…, Waiting for approval, Import history, Utilities…, Migrate from 2.x…
- Review: Needs review, Duplicates, Similar photos, Location review, Filter window…, Saved filters…,
  Edit, Underwater fix, Compare side by side, Map, Delete marked photos…, Delete vault
- Albums: Album editor…, New album…, Add to album…, Save as album…, Export to a photo frame…
- Settings: opens the Settings window at each of its pages
- Help: Help, Keyboard shortcuts, Copy or Move: your originals, Show log folder
View choices (grouping, order, thumbnail size, sidebar, details, theme) move to buttons above the
grid. This replaces Spec 7's Menu bar table; keys are unchanged.

**D-42 · Behind photos follows the theme (operator, 2026-12-16).** In the light theme the area
behind photos (grid cells, previews, compare, large view) is a very light grey (#f4f5f7), and the
large view's bars and controls are light too. A black frame around photos in a white app looked
like cropping. Dark keeps its dark grey. Replaces Spec 7's "behind photos stays dark grey" choice.

**D-43 · Tabs, not menus; the sidebar by use (operator, 2026-12-17).** Replaces D-41. For Picasa-like
simplicity and consistency the main window has no drop-down menus. The top bar is plain tabs that
each go to one place: **Photos** (the grid), **Albums** (the album screen), **Import** (which also
holds Waiting for approval, Import history, Checked-out photos and the move over from 2.x), and at
the far right **Utilities**, a gear for Settings and **?** for Help. Everything else lives in one
place each: the left sidebar (Pinned, Library, Folders, Albums, Map, Tags, then Review with Needs
review, Duplicates, Similar photos, Location review and Trash, then Ratings, Saved filters, Original
folders), the right-click menu and the selection bar for photo actions, and their keys. The sidebar
can be resized and hidden (Ctrl+B). The map's photo panel can be resized and browsed in place.
Albums and saved filters are to merge into hand-picked and smart albums; that screen is still being
designed from mockups.

**D-44 · Two kinds of album; saved filters become smart albums (operator, 2026-12-17, from the
approved album mockup).** Completes D-43's merge. There are only **hand-picked** albums (photos put
in by hand or dragged in) and **smart** albums (photos chosen by rules; new photos that match join
by themselves). A smart album owns its rules; no saved filter is shared between albums, and the
"None" kind is gone (an album that only holds albums is a hand-picked album with no photos).
Saved filters are no longer something the operator keeps: Save on the filter bar is **Save as
smart album** (Name, Inside, the rules as one sentence with today's count, Create), and also offers
**Update <album>'s rules** when the bar came from a smart album's **Open in Photos**. The sidebar's
Saved filters section is removed; the system lists stay inside the engine for Needs review and the
bar's checklist ("Review lists"). Contract changes CC-018 to CC-021. An album's count is the photos its
view shows (photos still in review included); an album that holds albums counts every distinct photo inside
it, on the covers, the group headings and the list. A smart album with no rules yet holds no photos (not an
error; amended by D-47: it holds every photo), and rules that are on or off read in plain words (Red X not marked, Favourite marked).
- **The Albums tab** opens on a cover wall grouped by what each album is in (Pinned first, "Not in
  a group" last), with Smart and Shared marks, New album, New smart album, All / Hand-picked /
  Smart and Sort. A cover opens the album view: the album list on the left (cover, kind, count),
  the photos in the middle, the settings on the right. Esc or **All albums** goes back to the wall.
  Dragging an album onto another puts it inside (with Undo); dragging photos onto a hand-picked
  album adds them.
- **A smart album's rules are the same filter bar as Photos**, above its photos. Changing a rule
  says "N will match, M more/fewer than now" with **Save rules** and **Cancel**; nothing changes
  until Save rules. Every other album change saves at once (no draft, no Write). Writing album
  names into photo files keeps its switch (Settings' write-into-files feature and each album's own
  switch) and the immediate-write limit.
- **The right panel**, the same for new and existing albums, top to bottom: Name, Inside, for a
  smart album "Its rules are the bar above the photos" with Group into sub-albums, Who can see it,
  Protect and Pin, Export, then Change kind and Delete album. A new album or smart album is named
  there (empty, with focus) and made by Create album / Create smart album; Cancel goes back.
- **Who can see it** (CC-019): an album keeps a list of people (You always; chips with ×; + Add
  person… from the people known, ending with New person…). It is stored only; sharing to other
  computers and phones starts with version 4.0. Covers say Shared when the list is not empty.
- **Names** stay unique archive-wide ignoring case (stricter than "within the same parent").
- **Moving an existing library over** (schema 3): each album that used a saved filter gets its own
  copy of the rules; "where it looks" becomes an Albums rule (the parent or album, with what is
  inside it); "None" albums become hand-picked; a user saved filter no album used becomes a
  top-level smart album of the same name ("(smart)" added if the name is taken); user saved filters
  are then removed unless an album uses one for its suggestions; sidebar shortcuts to removed
  filters are dropped and open tabs on one show its smart album instead. The upgrade runs once, in
  one transaction, and is quick (10,000 albums in seconds).
- Everything that offered saved filters offers smart albums: the filter window's Albums rule,
  export, album export and Photo Review's "Use the filter from Photo Review".
Replaces Spec 7's Album tree editor and Saved filters boards; the screenshot tool shoots the
mockup's frames (scenes "albums" and "fresh-albums", designs Albums*.jpg and SaveSmartAlbum.jpg).

**D-46 · One Trash window, two ways in; Erase and forget completely (operator, 2026-12-17).** "We
really should not be 2 ways. Just one screen two ways to get to it is fine." Delete marked photos and
the delete vault were two windows that looked unrelated. They are now one window, **Trash**:
- One line at the top: "Delete moves photos to the delete vault. You can bring them back from there
  until you erase them. Erasing removes the file for good but keeps a record."
- **Marked to delete** (board DeleteMarked): the red-X photos, not deleted yet, grouped by why, click
  to unmark, Unmark all, Delete N photos (Ctrl+Del). **In the delete vault** (board DeleteVault): the
  table with ticks, Restore, Erase N files for good…, Erase and forget completely… and Empty the
  vault…, each erase confirmed twice on screen. Both sections are always there; an empty one says so.
- The Delete key, the selection bar, right-click and Ctrl+Del open Trash at Marked to delete; the
  sidebar's Review › Trash › Delete vault opens it at In the delete vault.
- After Delete the window stays open and the photos show in the vault. After any action both
  sections load again from the engine, so the window always shows what a reopen shows.
- Erased records (Erase for good, Empty the vault) stay in the list in a group "Erased files (N):
  records kept, files gone", closed until opened (it opens by itself after an erase).
- **Erase and forget completely** (CC-041), approved the same day: for ticked rows, erased ones too.
  "Erase for good: the file is gone, a record stays so the app can recognise the photo if it turns
  up again. Erase and forget completely: the file and every record are gone; if the photo is
  imported again it comes back as new." Those rows leave the list. The history keeps one entry,
  "N photos forgotten completely", and loses the entries that named the photos; import sessions
  keep their totals.

**D-47 · A smart album with no rules holds every photo (operator, 2026-12-17, after building a new
smart album that showed nothing).** Amends D-44, which had a smart album with no rules hold no
photos. A smart album with no rules holds every photo, exactly as Photos with no filter shows every
photo (All photos, photos still in Needs review included); each rule added narrows it. This keeps
the two the same.
- **Engine:** a smart album whose rules hold no rule is worked out from All photos' own filter
  (filters.get_node_filter "library:all"), everywhere its photos are read: its count on the covers,
  the album list and the sub-album counts (photo_count_with_sub_albums), its grid, an Albums rule
  naming it, its generated sub-albums, Write as tags, album export (folder, Meural, Google Photos)
  and slideshows. A sub-album split off from it starts from All photos too.
- **Albums tab:** an empty smart album shows every photo with its count, and under its rules a
  quiet line: "No rules yet: this album holds all N photos. Add a rule above to narrow it." The
  "Pick what it holds" empty state is gone; a new smart album can be created with no rules, and
  taking every rule away and saving is allowed. Open in Photos opens All photos.
- **Export safety (CC-042):** for a smart album with no rules, album export says plainly, when the
  export is set up, beside the "Keep the folder exactly like the album" setting, and in the Refresh
  and Rebuild previews: "This smart album has no rules, so it holds all N photos (X GB). Add a rule
  first if you only want some." It is a warning only; Refresh and Rebuild still go ahead.

**D-48 · Compare fits the window, and marking says what Apply does (operator, 2026-12-17).** Every
compare view (Compare, key C; Similar photos; Duplicates' Compare copies; Waiting for approval's
Similar shots, Side by side) is the one compare screen, and behaves the same:
- **Layout.** Two to four photos side by side, as the boards show. Five or more fill a grid that
  fits the window, the columns and rows chosen so each photo is as big as it can be; it never
  scrolls sideways. **Side by side / Grid** (key G) overrides the choice and is remembered.
- **Details.** Side by side shows every detail under each photo. The grid shows one short line
  (when, how big, and what this photo has that the others lack: larger, sharpest, has GPS; smaller
  as a warning). **Details** (I) shows every detail for all photos; the photo under the mouse, or
  the chosen one, shows its details on the right.
- **Marks.** K keeps, D marks to delete and D again unmarks, Enter or O keeps only this one (every
  other photo marked to delete), arrows move, Space opens it large, Esc goes back, Ctrl+Z takes back
  a mark, Ctrl+Enter applies. Right-click: Keep this one, Keep only this one, Mark to delete, Unmark,
  Open large. Once photos are marked with D, the unmarked ones are the keepers ("D all but three");
  while only keepers are chosen, the others go. A mark never flips another photo the operator can
  see. The red X, the Trash button and the status line read one outcome, so they always agree.
- **Apply.** A quiet line says exactly what Apply does ("Keeping 3, 9 marked to delete"); long
  lists of letters become counts, the names on hover. Nothing changes until Apply, which is one
  action with one Undo: the group's own merge (`merge.approve_merge`: the keepers kept, the others to
  the delete vault). Every photo marked says "All 12 are marked to delete — nothing will be kept"
  and asks once more on screen; then the photos go through the Delete flow (red X, Delete marked
  photos; Waiting for approval rejects its own), with Undo.
- **Brought back.** A photo a stack decision sent to the delete vault rejoins its stack undecided
  when brought back, so it can be compared again (CC-043).
