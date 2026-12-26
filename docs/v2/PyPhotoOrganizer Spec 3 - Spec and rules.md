# 3 · Spec and rules

Dec 9, 2026

Every photo's original taken date is chosen by weighing evidence from independent sources into a Date Score from 0 to 100. Agreement raises it, disagreement and impossible dates lower it, and only Level 1 (90 or more, exact to the day, no conflict) is accepted without review by default. Dates before 1900 always need a person to confirm them.

This tab holds the rules and schema detail behind each step, in the same order as the flow: steps 1 to 10, then the tools, then items that cut across all steps.

**Screens.** How each screen looks and behaves, with its keys and wording, is in Spec 7 – Screen design, approved on 15 December 2026. Where a screen decision changed a rule, this tab has been updated to match.

## Schema and migration guarantee

Version 2 has its own database, a near one-for-one copy of today's schema, filled once by a migration tool. It must not lose or alter any existing data or file. Every difference from today's schema is listed with its reason in tab 2, Changes to existing schema.

| Area              | Guarantee                                                                                                                                                                                                                                                                            |
|-------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Database          | A new version 2 database. The migration tool reads the old database and writes the new one; it never writes to the old one, which stays the way back                                                                                                                                 |
| Schema            | Every table, column and allowed value keeps its name and meaning unless tab 2 lists a change with its reason. Nothing is renamed for taste                                                                                                                                           |
| Existing data     | Photos, dates, hashes, albums, sub-albums, triage flags, saved filters and import history are all copied. Photo IDs are assigned during migration, one per revision chain                                                                                                            |
| Source files      | Never modified, as today                                                                                                                                                                                                                                                             |
| Archive files     | Not touched by the migration. Changed only by actions the operator starts, through the existing revision chain                                                                                                                                                                       |
| Behaviour         | After migration, every setting starts at today's behaviour: new albums with export settings, album copies as snapshots, imports straight into the archive. Every feature except Review before archive is on after migration, and each has its own on/off switch on the Features page |
| Existing features | Import GUI, Photo Review (where date correction already lives), Manage Albums, metadata upgrades, the archive change scanner, cloud sync and auto-import are all carried over; their screens are rebuilt in React, and new features extend them rather than replace them             |
| Safety            | The tool stops if crash recovery or cloud uploads are unfinished. After copying it compares row counts table by table and checks that sample files resolve; it can be run again from scratch at any time                                                                             |
| Older app version | Keeps working on its own database, which the migration leaves untouched. It cannot open a version 2 database                                                                                                                                                                         |
| Testing           | The migration is run first on a copy of a real database. Existing tests pass unchanged except where a listed change requires an update                                                                                                                                               |

# Step 1 · Scan folders

One walk of the source folders produces two lists: media files from the existing file-endings setting (default widened in version 2 to every format the spec handles: photos JPG, JPEG, PNG, HEIC, TIF, TIFF, WEBP and GIF; videos MOV, MP4, M4V, 3GP, AVI, MKV, WEBM, MTS, WMV and MPG; today's default is only JPG, JPEG, PNG, HEIC, TIF, MOV and MP4; RAW files stay for a later version), and sidecars from sidecar_extensions (default: every type in the supported-sidecars table below). The Import window offers one file-type choice, Skip videos. Every other file that is not a photo or video the app can read (documents, Thumbs.db, and RAW files until a later version) is always skipped and listed in the import history.

- **Pairing, in order:** same folder and same base name (IMG_1234.xmp); full name plus extension (IMG_1234.CR2.xmp, IMG_1234.JPG.json); Google Takeout's shortened names by prefix; .picasa.ini to every photo in its folder; Capture One's settings subfolder to the photos above it.

- Hidden files are included when they are sidecars, since .picasa.ini is hidden.

- A sidecar with no photo gets an ImportStaging row with status Unpaired and is not imported.

- Sidecars never reach the filter.

**Schema detail.** DatabaseMetadata.sidecar_extensions TEXT, a JSON list, default the supported list.

**Supported sidecars.** Three levels of support. Every level stores the file byte for byte, so nothing is lost.

| Sidecar                             | Written by                              | Naming next to the image                                                        | Import                                              | Export                                                        |
|-------------------------------------|-----------------------------------------|---------------------------------------------------------------------------------|-----------------------------------------------------|---------------------------------------------------------------|
| .xmp                                | Lightroom, Camera Raw/Photoshop, Bridge | IMG_1234.xmp (RAW only; for JPEG, TIFF and DNG they write into the file itself) | Full: stored and parsed                             | Enriched with approved archive data, or original              |
| .xmp                                | darktable, digiKam                      | IMG_1234.CR2.xmp                                                                | Full: stored and parsed                             | Enriched or original                                          |
| .AAE                                | Apple Photos / iPhone                   | IMG_1234.AAE (edited copy often IMG_E1234)                                      | Stored and parsed                                   | Unchanged; archive data goes in the image or a companion .xmp |
| .dop                                | DxO PhotoLab                            | IMG_1234.CR2.dop                                                                | Stored and parsed                                   | Unchanged + companion .xmp                                    |
| .cos                                | Capture One                             | In a CaptureOne/Settings… subfolder                                             | Stored and parsed                                   | Unchanged + companion .xmp                                    |
| .on1                                | ON1 Photo RAW                           | IMG_1234.on1                                                                    | Stored and parsed                                   | Unchanged + companion .xmp                                    |
| .pp3                                | RawTherapee                             | IMG_1234.CR2.pp3                                                                | Stored and parsed                                   | Unchanged + companion .xmp                                    |
| .json                               | Google Takeout                          | IMG_1234.JPG.json (newer exports use a longer suffix; long names cut short)     | Stored and parsed, often the only date left         | Not exported                                                  |
| .picasa.ini                         | Picasa (one per folder)                 | .picasa.ini in the folder                                                       | Stored and parsed against the folder and its photos | Not exported                                                  |
| Anything else with the image's name | Unknown apps                            | Same base name                                                                  | Stored only, kept for a future reader               | Copied unchanged                                              |

# Step 2 · Read all metadata

Every media file and its paired sidecars are read once, before the filter and before hashing, and everything read is stored.

- **Command:** exiftool -json -G1 -a -s -n on batches of files, the same options as the trial dumps: -G1 keeps each tag's group, -a keeps repeated tags.

- **Stored:** every tag with a value, verbatim, with its group and origin (file, sidecar, filename, folder). Empty tags are not stored. Binary values (embedded thumbnails and previews) are stored as length and hash only; the image keeps the binary itself.

- **OS times:** created and modified times are stored now, because copying the file loses them.

- **Event clues:** folder words left after removing date parts, IPTC and XMP keywords, XMP event, and album names from Mylio and Picasa sidecars.

- **Failures:** a file ExifTool cannot read still gets its filename, folder and OS evidence, and the failure is recorded.

**Schema detail.**

| Table            | Columns                                                                                                                                                                                                        |
|------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| MetadataEvidence | id, session_id, source_path, file_hash (filled at step 4), origin (file, sidecar, filename, folder, os), sidecar_path, tag_group, tag_name, value, read_timestamp; indexed on source_path, file_hash, tag_name |
| EventClues       | id, source_path, file_hash, clue_type (folder word, keyword, XMP event, album), value, origin                                                                                                                  |

**Intake: capture everything, interpret later**

- For every copy of every file, duplicates included, store at import: the full metadata dump (every EXIF, IPTC, XMP, MakerNote, GPS and video tag, as ExifTool reads it, without embedded thumbnails), the original source path split into folders, the original filename, the source file's OS dates, size, hashes and import session.

- Keep three layers apart: raw evidence (written once, never changed), scores (recalculated whenever rules change, with the rule version recorded), and decisions (who approved or corrected what, and when).

- Add sidecar formats (RAW files are left for a later version) to the file types the import scans.

- Searchable columns for the fields people filter on: title, caption, keywords, people, rating, place names, GPS, camera, lens, dimensions, software.

**Sidecars**

- Match each sidecar to its image in place, before anything moves, and record the link strength (locked, probable, weak).

- Store each sidecar byte for byte plus its parsed fields; treat a sidecar that disagrees on many fields as stale.

- Mylio: read its own fields (date ranges, undated flag, keywords, faces); treat dates Mylio copied from the file's modified date as weak; store .myb bundles in the database with their photo; test whether Mylio's catalog overwrites corrected sidecars.

- Picasa: read .picasa.ini per folder and Picasa's event categories (Events.Graduation…).

- Sidecars are absorbed, not copied: once read and stored in the database (byte for byte plus parsed fields), they are not written into the archive. The archive holds images only, so nothing can be separated from its photo and lost. A sidecar is recreated only on export.

- RAW files are out of scope for now. If they are added later, their edits (crop, exposure) live only in the absorbed sidecar, so viewing a RAW needs those settings: either the app builds the sidecar on demand when the image is opened or exported, or a rendered preview is stored at import. Until then, any RAW sidecar found is still captured in the database so nothing is lost.

**Why read before removing duplicates.** Duplicates are often the same picture with different metadata: the camera original with full EXIF, and a copy from Facebook, WhatsApp or an editor with the dates stripped. Removing duplicates first throws away the copy that knew the date.

**Cost.** Reading metadata is one extra pass, but ExifTool in batch mode reads hundreds of files a second and the import already reads every file to hash it. ExifTool becomes a new dependency beside Pillow; piexif is dropped.

# Step 3 · Filter non-photos

The filter keeps its checks and their order; what changes is when it runs and what it reads.

- Runs on media files after step 2, using the width and height read there instead of opening each file with Pillow.

- **Camera override:** when camera_overrides_size is on and the file has an EXIF Make or Model, the name-pattern, minimum file size, minimum dimension and small-square checks are skipped, and the photo is never asked about as small. The maximum dimension and the optional require-EXIF check still apply.

- **Sizes: the long side decides (CC-101, 26 December 2026).** A picture is turned before it is measured, so a tall picture (738 × 1600) and a wide one (1600 × 738) are treated alike; the old width-and-height rule (narrower than 800 or lower than 600) left out 28 tall iPhone pictures of the owner's. Only what is clearly a thumbnail or an icon is left out: a long side under **400 pixels** (min_long_side), a small square (smallest_square, 400), a name pattern, or a file under **20 KB** (min_file_size, the safety net for empty and broken files; it was 50 KB, and a library that never changed it gets 20 KB; the import's own "Skip files smaller than" starts from it too). A picture whose long side is from 400 up to 799 pixels (under ask_long_side, 800) is **imported and asked about**: once its copy group gives it a new photo ID it gets the Needs review question **Small picture** (PhotoIssues 'small_picture'): "This picture is only 640 × 480 pixels. It may be a thumbnail, or a copy a messaging app made smaller. Keep it, or delete it?" **Keep it** clears the question (copies.set_small_pictures_kept, recorded in ChangeLog); **Delete it** uses the usual delete flow (Red X, then the delete vault, with Undo). The sidebar's Needs review has a **Small pictures** list. A copy of a photo already in the archive, or a copy this library exported, is filed with that photo and never asked about. The old min_width and min_height values are no longer read. **Why:** a real photo sent through a messaging app is often 640 to 800 pixels on its long side; leaving it out silently lost it, while true thumbnails are far smaller. **Outcome:** nothing that may be a photo is left out without the owner seeing it; thumbnails and icons still stay out.

- **A smaller copy of a photo already in the archive** is not treated as a copy (its file and pixel hashes differ). It is found as a look-alike only when Similar photos is on and both have a date close together: at import with Wait for my approval on, or by Find similar photos later. A small picture with no date of its own is asked about as a Small picture like any other.

- Videos bypass the filter, as today.

- A filtered file keeps its evidence rows and gets an ImportStaging row with status Filtered.

**Schema detail.** DatabaseMetadata.camera_overrides_size INTEGER, default 1. FileProcessingLog.operation new values kept_by_camera and kept_small (CC-101: a small picture kept to be asked about, filter_reason small_picture). Schema 12 (CC-101): PhotoIssues.issue may be 'small_picture'.

# Step 4 · Hash and group copies

Hashing keeps the SHA-256 full hash, the content hash for pixels and the video content hash. The partial-hash stage (a hash of the first 16 KB) is removed: it only skipped reading files that turned out to be new, and every new file is read in full anyway. One read of each file produces the full hash, the content hash, the thumbnail and the perceptual hash. The other change is that a match joins a group instead of being skipped.

**Three hash layers:** SHA-256 finds identical files; the content hash finds identical pixels with different metadata; the perceptual hash, searched with a NumPy scan over the whole library, finds photos that look the same (Similar photos).

**Import speed.** Import runs as a pool of worker processes, one file per worker, with database writes kept in one place in batches of about 100. The import screen offers Background (about 25% of cores), Normal (about 50%, the default) and Full (all but one core), all at low priority so the operator's own work comes first. A scheduled overnight batch uses all cores, memory permitting, at normal priority. The worker count is the lower of what the cores and the free memory allow, because one worker can need a few hundred MB for a large photo, and it is lower for spinning drives and network shares, where many reads at once slow the drive down. Setting: import_speed. Expected: roughly 5 to 7 times faster on an 8-core machine, to be timed on a real batch early in the build.

**Originals: Copy or Move.** The Import window offers Copy (the default) or Move for the originals. Copy leaves them where they are. Move deletes an original only after its copy in the archive has been read back and matches its fingerprint, and deletes nothing until the whole import has finished; any file that failed, was skipped or waits in review stays where it was, and locked cards and read-only folders are only copied. Why: the operator wants cards and inbox folders emptied, but today's Move moves the file first and checks afterwards, so a failed check loses the original. Outcome: Move is as safe as Copy, and Import history still shows "Safe to delete the originals" for Copy imports.

- **Group key:** the file hash of the matching UniquePhotos row when the photo is already archived; otherwise the content hash shared by copies in this import; otherwise the file's own hash.

- Every copy gets an ImportStaging row, including copies of archived photos. DuplicateMapping is written exactly as today.

- A copy of an archived photo keeps its evidence with that photo's group, where it can support or challenge the archived date in review, and goes through the metadata merge so its tags and other fields fill the archived photo's gaps.

**Schema detail.** ImportStaging: id, session_id, source_path, file_hash, content_hash, group_key, is_kept, keep_reason, suggested_date, date_precision, date_score, date_level, conflicts, status (Unpaired, Filtered, Staged, Queued, Approved, Archived), status_timestamp.

**Duplicate copies.** Every copy found (same file hash, or same content hash) adds its evidence to the photo's pool. A scan with a folder year and a downloaded copy with a typed IPTC date support each other. The same value carried by several copies counts once, because it is one source copied, not several witnesses.

# Step 5 · Score the date

The scorer runs once per group from step 4, on the evidence stored at step 2. Below come the plain-language description, the current rules from the four-library trial, the settings, the schema and the test cases.

## How your photo dates are judged

Most photos need nothing from you. In a trial on 42,678 photos from four libraries, 78% were dated with full confidence automatically, and only about 1 in 100 had dates that genuinely contradicted each other. Every photo gets a Date Score from 0 to 100 and one of five review levels. Here is what puts a photo at each level, starting with the most certain.

**Level 1 · Good (score 90–100): accepted automatically. 78% of the trial.** The photo carries a complete date written by the camera or phone that took it: the moment it was taken, matching fields, the camera's name, nothing edited. Scores reach the top when a second independent source agrees, such as the phone's GPS clock. A date a person confirmed is always 100.

**Level 2 · Quick review (70–89): a glance. 3%.** One solid date with nothing to back it up, such as a video's own date, a GPS date alone or a captioned IPTC date. Old photos whose date only gives a month or a year land here too, since the exact day isn't known.

**Level 3 · Needs review (30–69): weak evidence only. 14%.** The photo has no reliable date of its own. The suggestion comes from things around it: the folder it sits in, its file name, a date someone typed in later, or an app that filled in a date. These are often right, but they are hints, not proof. Photos are grouped by folder, so one look usually settles many at once.

**Level 4 · Problems: dates that disagree. 1%.** Two real dates contradict each other: the camera says one year and a reliable folder says another, the file existed on disk before the date it claims, or an app changed a date after the photo was filed. A person decides which is right.

**Level 5 · No idea (under 30): nothing to go on. 3%.** No date in the file, its name or its folder, such as old slide scans or images saved from websites. At most a computer file date remains that looks like a copy date (shared by most files in the folder, or the file says it is a scan), so it only says "taken before". A file date that stands on its own is a clue instead and puts the photo at Needs review.

### What lowers a score

- **Dates inside the photo that disagree:** the Taken date and the Digitized date differ, EXIF and IPTC or XMP give different days, or two copies of the same photo carry different dates.

- **Signs a date was typed or set by a tool:** a time of exactly midnight; the same time stamped on dozens of files; a date on the 1st of a month or on January 1st (usually meaning "sometime that month or year"); a lone Taken date with none of the other fields a camera writes beside it; only some of the date fields changed.

- **Sidecar problems:** a sidecar date that disagrees with its photo; a sidecar date an app simply copied from the file's modified date (often the day it was imported); a sidecar that differs from its photo on many fields, which is treated as out of date and stops counting either way; a sidecar only weakly linked to its photo (by name alone, with other files of that name nearby).

- **Dates that cannot be true:** a year in the future; a camera clock that was never set (such as 2000-01-01); a GPS clock at zero (1970-01-01); a date written by a named camera (a camera make and model, and the file does not say it is a scan) before the digital era began (a setting, default 1995).

- **A file older than its date:** the file was already on disk before the date it claims.

- **A second clock that disagrees:** the GPS time or the video's own clock points to a different day.

- **One camera out of step:** every photo from one camera is off by the same amount compared with other cameras at the same event; these are grouped so one correction fixes them all.

- **Names that disagree:** a folder, path, file name or keyword date that doesn't match. A folder only carries weight once most of its own camera-dated photos prove it right, and a photo far from a folder that almost all its neighbours agree with is flagged.

- **Limits rather than penalties:** a scanner's date is the scan date, and a modern date on an old print is the copy date; both only say "taken before this".

- **Ceilings:** a date from names alone never goes above 60, and a date that only gives a month or a year is not accepted automatically.

### Settings you can change

- The score needed for automatic acceptance (default 90).

- The edges of each level (70, 30).

- How much each kind of date is worth.

- The year before which a person must always confirm (default 1900). When the digital era began (default 1995): named-camera dates before it count as impossible, typed dates before it score 40, and a modern date on an older print is a copy date.

- How much a folder or file name may add on its own (default: never above 60).

The more photos are scored and checked, the more these settings can be trusted or tuned.

### Looking ahead

New photos are the easy part: today's phones record the date, the time zone and a GPS clock, so almost all will land in Level 1. The risk is in what happens afterwards: photos passed through other apps, sidecar files that drift out of step with their image, and tools that rewrite or strip dates on import or export. That is where the rules look hardest, and where review is still needed.

## Current rules (after the four-library trial)

These rules were tested on 42,678 photos and videos from four libraries (My Homes, Old Bower, Importing, Fjällskog). This is the only date scoring model; the Test cases section below shows what it gives. Every number is a setting the operator can change. The values are locked as the shipped defaults, since they were already tested on the libraries above; the operator can still change any of them in the settings, and the test cases are rerun whenever a default changes.

**Dates written by editing tools.** **What it is:** a date stored inside a photo counts the same whoever wrote it, a camera or an EXIF tool. A tool's name in the Software field never lowers the score on its own; a date scores lower only for what the photo itself shows, such as one date field changed while the others still disagree, a midnight time, or a conflict with other evidence. **Why:** many tools change the dates without leaving their name, so the app usually cannot tell a corrected date from a camera date, and the operator's own past corrections should not be marked down for the tool used. **Outcome:** one simple rule, no list of tools to keep, and past corrections keep the weight they deserve.

**Principle.** The rules must hold for hundreds of thousands of photos, not one library, so they err toward lower confidence. Few rules, each one a formula, no chains of special cases.

**1. Each date found is worth a fixed amount on its own (Date Score 0–100).**

| Date found                                                                      | Alone                                                                                                                                                                     |
|---------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Person confirmed it                                                             | 100                                                                                                                                                                       |
| Complete camera EXIF (Taken = Digitized, camera Make, real time)                | 90                                                                                                                                                                        |
| Complete EXIF set by a tool, including old dates (tagged "set by tool")         | 90 at day precision; month or year precision if the date is the 1st or Jan 1                                                                                              |
| Video local + UTC dates agree                                                   | 90                                                                                                                                                                        |
| Video date alone, GPS date                                                      | 80                                                                                                                                                                        |
| IPTC Taken                                                                      | 75                                                                                                                                                                        |
| XMP or sidecar Taken                                                            | 70                                                                                                                                                                        |
| Partial or lone EXIF date                                                       | 50                                                                                                                                                                        |
| Own filename full date                                                          | 50                                                                                                                                                                        |
| Folder (path) full date                                                         | 45–55                                                                                                                                                                     |
| Folder year-month                                                               | 40–50                                                                                                                                                                     |
| Own filename year-month                                                         | 40                                                                                                                                                                        |
| Typed date on an old photo or scan (before the digital era began, default 1995) | 40, at the precision it implies                                                                                                                                           |
| Folder year                                                                     | 30–40                                                                                                                                                                     |
| Folder year range                                                               | 25                                                                                                                                                                        |
| Sidecar date copied from the file's modified date                               | 30                                                                                                                                                                        |
| OS file date                                                                    | 10 when it looks like a copy date (shared by the folder, or a scan): a limit only, never counts against anything; 30 when it stands on its own, as a clue at Needs review |

**2. Agreement adds, disagreement subtracts.** A second independent source on the same day adds up to 15. A strong source that disagrees subtracts up to 15 and marks a conflict. Copies of the same date (IPTC or sidecar equal to EXIF) add only a few points.

**3. Names (folder, path, filename, keyword) are hints.**

- Folder and path are one source: the nearest folder with a date.

- Each folder gets a reliability R: the share of its photos with a reliable date of their own that match the folder date, as (matches + 1) / (dated photos + 2).

- A folder date alone scores by precision (table above), ±5 for R. Nothing from names alone goes above 60, so it stays in Needs review.

- Filename and folder agreeing adds a little (+5).

- A weak date of the photo's own that agrees with the folder gains up to 15 × R.

- A folder disagreeing costs 20 × R⁴, scaled by how far off (nothing within a month, full at 4 months). Only a reliable folder can pull a date down. A camera-dated photo far from a folder that 90%+ of its photos match is flagged as an outlier.

**4. Hard facts, no weighing.**

- Impossible years (after this year) are ignored and flagged.

- A camera clock never set (Jan 1, midnight hour, 1999–2012) and a GPS date of 1970-01-01 are ignored.

- A date after the file already existed on disk costs 20 and marks a conflict.

- A scanner's Digitized date is the scan date: a limit only. A digital-era date on a photo whose people-given dates are before the digital era began (default 1995) is a copy date: a limit only. A camera date before the digital era counts as impossible only when the file names a camera make and model and does not say it is a scan, so a date the operator set on a scan is never thrown out.

- The same time stamped on many files means a tool set it; the time is ignored.

- Before 1900 always needs a person.

**5. Levels.**

| Level          | Rule                                           |
|----------------|------------------------------------------------|
| 1 Good         | Score 90+, exact day, no conflict: auto-accept |
| 2 Quick review | 70–89, or month/year only                      |
| 3 Needs review | 30–69: weak evidence only                      |
| 4 Problems     | A conflict, at any score                       |
| 5 No idea      | Under 30                                       |

**Trial result.**

| Library   | Files  | Good   | Quick review | Needs review | Problems | No idea |
|-----------|--------|--------|--------------|--------------|----------|---------|
| My Homes  | 2,116  | 1,594  | 284          | 181          | 17       | 40      |
| Old Bower | 1,632  | 259    | 586          | 752          | 35       | 0       |
| Importing | 12,406 | 10,511 | 51           | 1,717        | 127      | 0       |
| Fjällskog | 26,524 | 21,079 | 490          | 3,348        | 244      | 1,363   |

Of the 164 photos the operator had tagged "Wrong Dates", none was auto-accepted (157 Needs review, 6 Problems, 1 Quick review).

**Not yet tested:** GPS disagreeing with EXIF, a camera batch shifted by a constant amount, Google Takeout JSON, Apple AAE, Live Photo pairs, duplicates across libraries, pre-1900 photos, events and people.

**Settings and tuning**

- Store the rules per archive database, with saved profiles.

- Preview before applying a change ("1,240 more photos would be auto-accepted").

- Rescore only photos not yet approved.

- Learn from corrections: track how often each level's suggestion was right, and spot-check a small random sample of auto-accepted photos.

**Schema detail.**

| Table or column                | Detail                                                                                                                                                                                                         |
|--------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| DateEvidence                   | id, group_key, source_path, family (camera, IPTC, XMP, video, GPS, sidecar, filename, folder, neighbours, OS), source_label, date_value, precision, standalone_value, points, is_conflict, note, rules_version |
| FolderReliability              | folder_path, matching_refs, dated_refs, reliability = (matching + 1) / (dated + 2), rules_version, computed_timestamp                                                                                          |
| DatabaseMetadata.score_weights | TEXT, JSON of the standalone values, agreement and conflict points, caps and level edges; changing it rescores only photos not yet approved                                                                    |

## Test cases

**What it is.** 53 cases run through the trial scorer itself (score_v3.py, the same code that scored the 42,678-file trial), with no changes to its rules. Each case is a synthetic ExifTool record; folder reliability and same-folder dated photos are applied as the scorer applies them. They become the first unit tests.

**Why.** The spec must describe one scoring model only, the 0 to 100 Date Score and its five levels; the earlier draft model and its 0 to 2.0 points are removed.

**Outcome.** Every case shows the score and level the current rules actually give.

| ID  | Situation                                                                                     | Suggested date | Date Score | Level          | Why                                                                                                                                                                                 |
|-----|-----------------------------------------------------------------------------------------------|----------------|------------|----------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| A1  | Phone photo; EXIF, IPTC and OS time agree; GPS same day                                       | 2019-07-14     | 100        | 1 Good         | EXIF (complete camera) + GPS date                                                                                                                                                   |
| A2  | EXIF, IPTC and OS time all identical, no GPS                                                  | 2019-07-14     | 93         | 1 Good         | EXIF (complete camera)                                                                                                                                                              |
| A3  | Complete camera EXIF only; OS time is a later copy date                                       | 2016-04-02     | 90         | 1 Good         | EXIF (complete camera)                                                                                                                                                              |
| A4  | Lone EXIF date (Digitized missing) + 6 same-day photos in folder                              | 2013-10-19     | 71         | 2 Quick review | 6 dated photos in folder (same day) + EXIF (partial/lone) (lone/partial EXIF)                                                                                                       |
| A5  | Complete camera EXIF + folder day verified by its photos                                      | 2016-06-11     | 100        | 1 Good         | EXIF (complete camera) + folder (92% reliable)                                                                                                                                      |
| A6  | Complete camera EXIF + IPTC typed by a person (same day, different time)                      | 2012-02-18     | 93         | 1 Good         | EXIF (complete camera)                                                                                                                                                              |
| A7  | Complete camera EXIF + own camera filename (same clock) + OS exact                            | 2021-09-03     | 100        | 1 Good         | EXIF (complete camera) + filename (camera style)                                                                                                                                    |
| A8  | Time zone: EXIF 22:30 local, GPS next day 03:30 UTC                                           | 2018-12-31     | 100        | 1 Good         | EXIF (complete camera) + GPS date                                                                                                                                                   |
| A9  | Video: QuickTime UTC date + own local VID_ filename                                          | 2020-07-05     | 95         | 1 Good         | Video creation date + filename (camera style)                                                                                                                                       |
| B1  | Camera clock never set (2000-01-01 00:03) + folder /2006/                                     | 2006           | 35         | 3 Needs review | folder (camera clock not set (2000-01-01))                                                                                                                                          |
| B2  | Camera clock off by a year; GPS disagrees                                                     | 2011-08-03     | 75         | 4 Problems     | EXIF (complete camera); conflict: GPS date (UTC) says 2012-08-03                                                                                                                    |
| B3  | EXIF date is after the file already existed                                                   | 2016-05-01     | 70         | 4 Problems     | EXIF (complete camera); conflict: file existed (2015-01-10) before its date                                                                                                         |
| B4  | Complete camera EXIF 2014 in an unverified folder /2009/                                      | 2014-06-01     | 89         | 2 Quick review | EXIF (complete camera) (folder '2009' says 2009 (50% reliable, 1613 days off, -1))                                                                                                  |
| B5  | Lone EXIF date in an import-dated folder its own photos contradict                            | 2017-08-20     | 50         | 3 Needs review | EXIF (partial/lone) (lone/partial EXIF; folder '2019-05-12' says 2019-05-12 (8% reliable, 630 days off, -0))                                                                        |
| B7  | Complete camera EXIF and GPS agree; verified year folder disagrees                            | 2015-08-09     | 91         | 4 Problems     | EXIF (complete camera) + GPS date; conflict: outlier: folder '2013' says 2013 and 92% of its photos agree                                                                           |
| C1  | No EXIF; own Pixel-style filename only                                                        | 2022-03-18     | 50         | 3 Needs review | filename (camera style)                                                                                                                                                             |
| C2  | No EXIF; own filename + 4 same-day photos in folder                                           | 2022-03-18     | 70         | 2 Quick review | 4 dated photos in folder (same day) + filename (camera style)                                                                                                                       |
| C4  | No date at all; 6 dated photos in folder, same day                                            | 2013-10-19     | 56         | 3 Needs review | 6 dated photos in folder (same day)                                                                                                                                                 |
| C5  | No date; folder '2013-10-19 Anna birthday' verified by its photos + 4 same-day photos         | 2013-10-19     | 69         | 3 Needs review | folder + 4 dated photos in folder (same day)                                                                                                                                        |
| C6  | No date; folder photos span 2011-2015                                                         | 2020-02-02     | 10         | 5 No idea      | OS modified date only                                                                                                                                                               |
| C7  | No date; '/2008/Midsummer Stockholm/'                                                         | 2008           | 35         | 3 Needs review | folder                                                                                                                                                                              |
| C8  | Only the OS file date (probably the copy date)                                                | 2024-01-15     | 10         | 5 No idea      | OS modified date only                                                                                                                                                               |
| C9  | WhatsApp IMG-20210305-WA0012, no EXIF, OS same day                                            | 2021-03-05     | 50         | 3 Needs review | filename                                                                                                                                                                            |
| C10 | Own name Screenshot_20230415-123456.png                                                       | 2023-04-15     | 50         | 3 Needs review | filename (camera style)                                                                                                                                                             |
| C12 | Folder month '/2005/2005-07 Cape Cod/' only                                                   | 2005           | 35         | 3 Needs review | folder                                                                                                                                                                              |
| D1  | Scanned print: scanner EXIF 2008-11-02, folder '/Scans/1975 Summer/'                          | 2008-11-02     | 39         | 3 Needs review | Typed date in EXIF (day) (scanned: Digitized date is the scan date (limit only); typed date on a scan; folder '1975 Summer' says 1975 (50% reliable, 11995 days off, -1))           |
| D2  | Scanned print: folder '/Family/1888 Wedding/'                                                 | 2008-11-02     | 10         | 5 No idea      | OS modified date only                                                                                                                                                               |
| D4  | Nothing at all: no metadata, generic name, no folder hints, no OS date                        | -             | 0          | 5 No idea      | none                                                                                                                                                                                |
| E1  | All EXIF dates identical, Software says a metadata tool, no camera Make, nothing else         | 2011-05-05     | 90         | 1 Good         | EXIF (complete, set by tool, day) (edited by Exifutils; date set by tool)                                                                                                           |
| E4  | Tool-set EXIF agrees with a verified folder day and 6 same-day photos                         | 2014-09-07     | 100        | 1 Good         | EXIF (complete, set by tool, day) + folder (92% reliable) (edited by Picasa; date set by tool)                                                                                      |
| E6  | Only DateTimeOriginal changed; Digitized still says the old day                               | 2013-03-04     | 35         | 4 Problems     | EXIF (partial/lone); conflict: EXIF Digitized (differs) says 2013-03-02 (lone/partial EXIF)                                                                                         |
| E7  | Camera Make present, all dates stripped, 4 same-day photos in folder                          | 2015-05-05     | 55         | 3 Needs review | 4 dated photos in folder (same day)                                                                                                                                                 |
| E8  | EXIF Taken and Digitized both 2010-06-12 00:00:00, nothing else                               | 2010-06-12     | 30         | 3 Needs review | EXIF (midnight) (midnight time)                                                                                                                                                     |
| E9  | EXIF 2010-06-12 00:00:00; folder 2010-06-12 verified by its photos                            | 2010-06-12     | 60         | 3 Needs review | folder + EXIF (midnight) (midnight time)                                                                                                                                            |
| E10 | EXIF 2010-06-12 00:00:00; 6 dated photos in the folder all on 2010-06-19                      | 2010-06-19     | 56         | 3 Needs review | 6 dated photos in folder (same day) (midnight time; weak EXIF Taken (midnight) says 2010-06-12)                                                                                     |
| F1  | Scanned print, folder /1987 Christmas/, every file a scan (folder unverified)                 | 1987           | 35         | 3 Needs review | folder                                                                                                                                                                              |
| F2  | Folder /2004/; 3 dated photos in it, all in August 2004 (20-day spread)                       | 2004-08        | 57         | 3 Needs review | 3 dated photos in folder (within 20 days) + folder (80% reliable)                                                                                                                   |
| F5  | Folder /Unsorted/, dated photos span 2009-2017, earliest copy on disk 2018-03-02              | 2018-03-02     | 10         | 5 No idea      | OS modified date only                                                                                                                                                               |
| F6  | Folder /Mom's photos/ with only one dated photo                                               | 2014-01-01     | 10         | 5 No idea      | OS modified date only                                                                                                                                                               |
| F7  | Own name IMG-20210305-WA0012, 3 dated photos in folder on 2021-03-05                          | 2021-03-05     | 70         | 2 Quick review | 3 dated photos in folder (same day) + filename                                                                                                                                      |
| F8  | Video, no metadata, own name VID_20150704_201500, folder 2015-07-04 Fireworks verified        | 2015-07-04     | 85         | 2 Quick review | 5 dated photos in folder (same day) + filename (camera style), folder (92% reliable)                                                                                                |
| G1  | Camera clock reset: EXIF 2005-01-01 00:14; folder 2009 Thanksgiving                           | 2009           | 35         | 3 Needs review | folder (camera clock not set (2005-01-01))                                                                                                                                          |
| G2  | Camera clock one year slow: EXIF 2013-07-20; folder 2014-07 Cape Cod verified by phone photos | 2013-07-20     | 76         | 4 Problems     | EXIF (complete camera); conflict: outlier: folder '2014-07 Cape Cod' says 2014 and 92% of its photos agree                                                                          |
| G3  | Camera left on Boston time in Nerja: EXIF 2019-06-10 23:30, GPS 2019-06-11 (UTC)              | 2019-06-10     | 100        | 1 Good         | EXIF (complete camera) + GPS date                                                                                                                                                   |
| G5  | Clock set to the future: EXIF 2031-03-01, earliest copy on disk 2016-03-02                    | 2016-03-02     | 10         | 5 No idea      | OS modified date only (impossible date 2031:03:01 ignored)                                                                                                                          |
| G7  | Scanned slide: scanner EXIF 2006, typed IPTC 1968-08-10, folder /1968 Lake Winnipesaukee/     | 1968-08-10     | 40         | 4 Problems     | IPTC Date Created (typed) + folder (50% reliable); conflict: Typed date in EXIF (day) says 2006-04-04 (scanned: Digitized date is the scan date (limit only); typed date on a scan) |
| G8  | Same scan but folder /1888 Wedding/ and no IPTC                                               | 2006-04-04     | 40         | 3 Needs review | Typed date in EXIF (day) (scanned: Digitized date is the scan date (limit only); typed date on a scan)                                                                              |
| H1  | Lone EXIF 2012-07-04 14:22; own name IMG_20120709_101500; OS 2019-02-11                       | 2012-07-04     | 49         | 3 Needs review | EXIF (partial/lone) (lone/partial EXIF; filename date 2012-07-09 is off (-1))                                                                                                       |
| H2  | Lone EXIF 2012-07-04 14:22; name DSC_0045.jpg; OS 2019-02-11                                  | 2012-07-04     | 50         | 3 Needs review | EXIF (partial/lone) (lone/partial EXIF)                                                                                                                                             |
| H3  | Lone EXIF 2014-05-01; OS created 2013-11-20                                                   | 2014-05-01     | 30         | 4 Problems     | EXIF (partial/lone); conflict: file existed (2013-11-20) before its date (lone/partial EXIF)                                                                                        |
| H4  | Complete camera EXIF; app renamed it 2019-02-11_0001.jpg; OS 2019-02-11                       | 2016-08-08     | 80         | 2 Quick review | EXIF (complete camera) (filename date 2019-02-11 is off (-10))                                                                                                                      |
| H5  | Lone EXIF 2012-07-04; app name 2012-07-04_0012.jpg; OS 2019-02-11                             | 2012-07-04     | 65         | 3 Needs review | EXIF (partial/lone) + filename (lone/partial EXIF)                                                                                                                                  |
| H6  | Same as H1 but the EXIF time is 00:00:00                                                      | 2012-07-09     | 50         | 3 Needs review | filename (camera style) (midnight time)                                                                                                                                             |

**Where the scorer does not yet do what the rules say.** Running the cases found these gaps; the rules are right, the scorer must be fixed:

- **Years before 1900 in folder names (D2, G8).** The scorer reads only years from 1900 on, so /1888 Wedding/ is not seen and the photo is not sent to a person. Rule: any year in a folder name counts, and before 1900 always needs a person.

- **Scanner dates as limits only (D1, G7, G8).** The scanner's date is kept as a typed date: D1 and G8 suggest the scan date, and G7 shows a false conflict with the typed 1968 date. Rule: a scanner's date is a limit only, never a candidate or a conflict.

- **App-renamed files (H4).** A name such as 2019-02-11_0001.jpg is read as a dated filename that disagrees (−10). Rule: an app's date-plus-sequence name is the import date and is ignored when anything else exists.

- **Future dates (G5).** The impossible 2031 date is ignored correctly, but the OS date is then suggested as an exact day. Rule: when only a limit is left, the suggestion reads "before 2016-03-02".

- **Year-month folder names (C12).** A folder named 2005-07 Cape Cod is read only as the year 2005. Rule: a year-month folder name gives month precision.

- **Month names, decades and screenshot times (CC-101, 26 December 2026).** A month folder under a year folder may be named, not numbered: 2009/May is May 2009, and 2009/05-May/14 (the app's own "month with its name" layout) is 14 May 2009; Jun, June, Sept, 05-May are read in any case (English names); a number and a name that disagree (05-June) give no month; a day folder may carry its weekday (14 Saturday). Every folder the archive folder pattern can write is read back to the same date. A two-digit year (05/06/07, 09/Jun/12) is never read, so such a photo stays No date or goes to Needs review. A decade (1890s, 1970's) is a ten-year range like "1990-1995 scans": the first year, least sure (Folder year range). A screenshot's name keeps its time: Screenshot_2018-01-20-10-15-30 and the Mac's "Screenshot 2018-01-20 at 10.15.30" (with AM or PM too) give 20 Jan 2018 10:15:30.

- **Video UTC dates (A9).** A video's UTC date after midnight gives the next day; the local day from its own filename should win when the two are within 14 hours.

**Date evidence added in version 2.** **What it is:** four kinds of evidence the trial scorer does not use yet, built into version 2:

- **Person-confirmed date.** A date the operator confirms scores 100, Level 1, whatever else the photo says, and is written to all taken-date fields.

- **Dates from duplicate copies.** The metadata merge brings every copy's dates together; a date found only in another copy (its IPTC, sidecar or filename) counts as evidence for the photo. The same value carried by several copies counts once, because it is one source copied, not several witnesses.

- **Holidays in folder names.** A folder name holding a holiday and a year ("Christmas 2005", "Midsummer Stockholm" under /2008/) gives that holiday's day, worked out from the holiday table, and scores as a folder day, weighted by the folder's reliability like any folder date.

- **Batch clock shifts.** When many photos from one camera model in one folder are off by the same amount (exactly one year, one hour) against GPS or a verified folder, the app offers one correction for the whole batch; once the operator approves it, the shifted dates count as person-confirmed.

**Why:** each fixes a common real case: the operator's own word is final; a date stripped from one copy survives in another; family folders are often named by holiday; and a camera with a wrong clock produces hundreds of photos wrong by the same amount. **Outcome:** cases C7, F1 and G1 can reach a day instead of a year, B2 and G2 can be fixed for the whole batch in one step, and confirmed dates never need review again.

**Later, not in version 2:** the camera maker's second date inside the MakerNote block, camera model release dates as an earliest-possible limit, and shutter-count neighbours. They need extra data (a release-date table, per-maker parsing) and help only rare cases.

**Testing.** Test rules on a read-only ExifTool dump of a folder (exiftool -r -json -G1 -a -s -n -ext '\*' .), never on the photos. Still to test on real files: GPS disagreeing with EXIF, a constant camera clock shift, Google Takeout JSON, Apple AAE, Live Photo pairs, duplicates across libraries, pre-1900 photos.

# Step 6 · Choose the copy to keep

One copy per group goes forward to the archive; every other copy stays recorded with its evidence.

- **Identical pixels** (same content hash): keep the copy whose own evidence scores highest; on a tie, the one with the most metadata tags.

- The kept copy takes the group's suggested date from step 5, whichever copy supplied it; a date carried from another copy is marked as coming from a duplicate.

- keep_reason records why: best own date, most metadata, only copy, or operator choice.

- **Different pixels** (a downsized or edited copy) do not share a hash. They are both imported as separate photos. With Similar photos on, the perceptual hash links them into a flagged stack, and the operator decides which to keep and which date to use.

**Which copy wins.** When the pixels are identical (same content hash), the copy with the camera-written date is kept and the undated copy is recorded but not archived. When the pixels differ (a downsized or edited copy), nothing is decided at import: both are imported, and with Similar photos on they appear as a flagged stack, where the operator keeps one, both, or copies a date across. A smaller or re-saved copy of the same picture then shows in the Duplicates list, where the operator can settle it (see Duplicate rules).

**Metadata merge.** Before any copy is set aside, step 6 runs the metadata merge (see Version 2 foundations): every field from every copy, not only the date, is merged into the kept photo, gaps automatically and real differences flagged for the operator.

# Step 7 · Metadata upgrade

No change. When step 4 finds a better copy of a photo already in the archive, it follows today's upgrade-candidate path (perform_metadata_upgrades(), the Upgrade Review dialog, MetadataUpgradeHistory). The copy's dates stay in DateEvidence for that photo's group.

# Step 8 · Auto-approve or queue

**Default: straight in, flagged.** Review before archive is off by default, for new installs and migrated databases. Every photo is approved at import and copied into the archive, as today's app does; photos below Level 1, date conflicts, sidecar conflicts and likely duplicates are flagged and fixed whenever the operator chooses, in Photo Review's Needs review section. A corrected date moves the file to its new date folder, which the operator never sees, because photos are found through the app, not the folders. The rules below apply when the operator turns Review before archive on, which holds doubtful photos back until approved.

**Import staging area.** **What it is:** with Review before archive on, every photo of that import is first copied into a staging folder inside the archive root, outside the date folders (_Import/\<import session\>/), and hashed and recorded like any archived photo. Every photo of that import, Good (Level 1) ones included, waits in staging until the operator approves it. Inside the staging folder photos are laid out in the same year/month/day (or year/month) folders as the archive, so approving a photo moves it to the matching spot in the archive; a rejected photo goes to the delete vault. The staging folder sits on the archive disk currently being filled, so approval is a move within one disk. Review before archive is set on the Features page as the default for every import, and each import shows it as a checkbox already set to that default, so one batch (old scans) can go through review while another (a camera card) goes straight in. With it off, every photo goes straight into the archive. **Why:** leaving photos in their source folders until approved is unsafe: people believe the import is finished, delete the source, and the photos are lost. **Outcome:** the moment an import finishes, the app holds a copy of every file, so deleting the source is always safe, and with review on nothing reaches the archive folders unapproved.

**Imported folder trees become albums, not folders.** **What it is:** every photo goes into the date folders; there is no option to keep an imported folder tree on disk. Each photo's original folder (the folder it was in before import) is saved in the database at import and written into the file, in the app's private XMP section (in an .xmp sidecar for video formats that cannot be written). When an import brings in a folder tree and the operator ticks Make an album from its folders (off by default; changed by CC-064, see Changes since 15 December), the import creates a filter album named after the top folder (for example My Homes), whose saved filter is "original folder under My Homes", grouped by original folder, with Write as tags on, so it shows My Homes › Spain › Kitchen and writes that path as keywords. Year-only photos go into partial-date folders (1975/00/00) and undated ones into 0000/00/00; the album still shows them in their old place. **Why:** the operator is importing something that physically exists today and is used for searching and navigating; when the physical structure is removed, the virtual structure must be created, not only as a filter album but also as keywords that can be searched. One layout on disk also keeps staging, several disks and date fixes simple. **Outcome:** the old tree is browsable at once as an album and searchable by keyword, it stays up to date as photos arrive, and it can be rebuilt from the files even if the database is lost. Write as tags stays off by default for every other filter album.

- With review on, no photo is approved automatically: every photo waits in staging for the operator, Good (Level 1) ones included, and the operator chooses which photos to work on and in what order. The approval screen shows the import three ways. By date: the date layout, with approve, reject and correct date. Similar shots: bursts and near-duplicates in the import, and any photo that looks like one already in the archive shown beside that archive photo; the operator settles one group at a time with every photo in view, the sharpest marked as a suggestion and never chosen for them. Copies: identical files found twice in the import, with the kept copy and why (the operator can keep another), and files already in the archive, which are not imported again and have their details merged. Rejected photos go to the delete vault, so they never reach the archive.

- Dates before 1900 always go to a person.

- With review off, photos approved at import are sampled for spot-checking at the spot-check rate (1 in 200 by default, or off).

- Every other photo gets a row in UnreliableDates: detected_date holds the suggested date as today, and the new columns hold score, level and review status.

**Schema detail.** DatabaseMetadata.auto_approve_level INTEGER: 5 when Review before archive is off (every level approved at import), 0 when it is on (nothing approved automatically). UnreliableDates.flag_reason new values date_level_2 to date_level_5, before_1900 and spot_check.

# Step 9 · Review and approve dates

Date review moves into Photo Review's Needs review section; the list below describes it as designed, and the changes to existing code follow it.

**Review window**

**One viewer for review.** **What it is:** date review happens inside Photo Review, not in a separate window: the Needs review sidebar section lists the photos, the same filter bar narrows them, and an evidence panel beside the photo shows everything below with the review actions. Today's app already moved date correction into Photo Review (its unreliable-date filters, the Date Correction dialog and Reorganize Marked Files); version 2 builds on that. **Why:** the operator browses, tags and reviews in one place with one filter bar, instead of switching between two viewers. **Outcome:** one viewer, not two; any photo can be reviewed wherever it is found.

- **Built on what exists:** Photo Review's date correction (its unreliable-date filters over the review queue in UnreliableDates, the Date Correction dialog, status badges and Reorganize Marked Files), the Upgrade Review dialog, and Photo Review's filter builder and saved filters. Today's statuses Pending, Corrected and Reorganized stay; Approved and Archived are added.

- **Photo lifecycle:** Discovered → Metadata read → Scored → In review → Approved → Archived, plus Checked out. With Review before archive off (the default), photos are filed at import in their date folder (or 0000/00/00 and partial-date folders) and move when their date is fixed; with it on, they wait in the import staging area until approved.

- **What each photo shows:** suggested date with its precision (day, month, year or "before" a date), Date Score and level, the reasons in plain words (each point added or taken away), every date found with its source and whether it looks camera-written, typed or tool-set, any conflicts, the sidecar and how strongly it is linked, and the folder's reliability ("this folder matches 97% of its 312 photos").

- **Filters, combined freely:** level; Date Score range; conflict or no conflict; flags (midnight, lone date, batch-stamped time, stale sidecar, sidecar date from the modified date, unset clock, impossible date, outlier in its folder); folder reliability; number of related photos in the folder; camera; library; import session; the rule or override that accepted it; status keywords such as "Wrong Dates" or "To Be Indexed". Example: "40–60, with a conflict, in folders with 20+ dated photos".

- **Grouped views so one decision covers many:** by folder (all undated photos in a folder at once), by camera batch shift (every photo from one camera off by the same amount), by tag or album, by import session, by duplicate group (all copies of one photo side by side).

- **Sorting:** lowest score first, or most reliable folder first.

- **Actions:** approve as suggested; correct the date, at day, month or year precision; pick one of the conflicting dates; approve a whole group; shift a camera batch; accept a year-only or month-only date (the photo stays in its 00 folder); No date; leave for later. No date is a button the operator chooses after deciding there is nothing to go on (a scan with nothing written on it, an image saved from the web, a graphic): it clears the flag, the photo stays in 0000/00/00 and leaves Needs review, and it can still be given a date at any time. The app never sets No date by itself.

- **Same fix for related photos:** after a date is corrected, the panel offers the same fix to photos that clearly belong with it, shown as a group to tick: other undated photos from the same original folder (where they were imported from, not the archive folder) get the same date; photos from the same camera on the same day get the same time shift ("add 3 hours", "back one year"), so each keeps its own time of day. Only the date changes; tags, ratings and everything else are untouched, and nothing changes until the operator approves the group. Why: one person's correction usually applies to a whole batch. Outcome: a batch is fixed in one step, with nothing applied behind the operator's back.

- **On-demand analysis, shown as evidence and never applied automatically:** other photos with the same tag or album and their dates (with a warning when it recurs across years), photos from the same place by GPS, other photos in the folder, other copies of the same picture, the untouched original from the Prior Revision Archive.

- **When the operator is certain:** the date is written to every taken-date field (EXIF, IPTC, XMP and the sidecar) so they align, and the photo becomes Verified (100). Original values stay recoverable from the raw layer. Each decision records who, when and which rule or override it replaced.

- **Separate queues:** dates before 1900 (always a person); Problems; a spot-check queue: a random sample of photos the app accepted on its own, so the operator can confirm the scoring still gets dates right. The rate is a setting, 1 in 200 by default, and the queue can be switched off or dismissed at any time.

<!-- -->

- **One decision for each group.** The lists show groups, not single photos. Photos are put together by the clue they share: the same original folder, the same camera with the same clock error, the same album or the same few hours. The heading says what holds the group together.

- **The open group.** One group is open at a time and shows all its photos, each ticked, with the date it will get underneath; when the date changes, the old date is shown crossed out. Unticking a photo leaves it out, and it stays in the list for its own decision.

- **The panel beside it.** The question in plain words, why it is asked, the suggested answer and the others with their sources, Another date (day, month or year), There is no date, Leave for later, and the evidence with the Date Score. The button says what it will do and to how many photos. After a decision the next group opens, and Undo is offered.

- **Keys.** Up and down change group, left and right change photo, Enter accepts, L leaves the group for later, Esc closes the list.

- **Full view from everywhere (required).** Wherever a photo is shown (grid, preview, every review list, duplicates, similar photos and the compare view), Space or a double-click opens the large view, and Space or Esc returns to the same place. The large view steps through the photos of the group it was opened from. Opened from duplicates or similar photos, it also has Keep, Trash and Keep only this.

<!-- -->

- **Learning from review:** count, per level, how often the suggestion was accepted unchanged, and show it beside the settings so the operator can see where the auto-accept line can safely move.

- **Settings panel:** change weights, level edges and overrides with a preview ("1,240 more photos would be auto-accepted", with examples) before anything changes; only photos not yet approved are rescored.

**Additions to existing code.**

- Needs review filters (a new React screen, C14): today's unreliable-date filters from photo_review/query_panel.py are carried over and gain five level checkboxes, a Date Score range slider, a group-by selector and Approved and Archived status checkboxes. ui/date_corrections_tab.py and its unreliable_dates_grid_model.py and unreliable_dates_grid_view.py are left over from the Import GUI's removed Date Corrections tab and are no longer opened by anything; they are not carried over.

- Move filtering from the in-memory record list into the SQL query, with paging, so the Needs review section stays responsive at hundreds of thousands of rows.

- The evidence panel is a new React screen following the layout of today's FileDetailsPanel and CollapsibleSection in photo_review/review_window.py, with sections filled from MetadataEvidence, DateEvidence, FolderReliability and ImportStaging instead of re-reading the file.

- Correct date (a new React dialog carrying over date_correction_dialog.py): add "accept suggested date" and "apply to the whole group"; existing single and batch correction stay.

**Schema detail.** UnreliableDates new columns: date_score INTEGER, date_level INTEGER, suggested_date TEXT, review_status TEXT (Pending, Corrected, Reorganized as today, plus the new Approved and Archived; the existing correction_applied and reorganize_needed keep their meaning).

# Step 10 · Write approved photos into the archive

- organize_files() runs for every photo when Review before archive is off (the default), flagged ones included; when it is on, every photo is first copied into the import staging area and moved from there into the archive once approved. It files the kept image (never a sidecar) in the date folder for its date.

- The UniquePhotos row is created here, with the existing columns filled as today and the new date columns from ImportStaging.

- A corrected date is written by the write job (now or on its schedule) with ExifTool, into the date fields only, without re-encoding the image; it replaces today's exif_writer.write_exif_date.

- ImportStaging status moves to Archived; UnreliableDates review_status moves to Archived.

**Schema detail.** UniquePhotos new columns: date_score INTEGER, date_level INTEGER, date_precision TEXT. date_source new values filename, folder, sidecar, gps, neighbours, operator.

**Date-based file names.** **What it is:** a feature on the Features page, on by default, that names every archive file from its approved date and time with the archive's filename template; the default template is {year}-{month}-{day}-{hour}{minute}{second}, giving names such as 2019-07-14-153012.jpg. While it is on, every file is named at import wherever it lands (the staging area or a date folder), and a date fix renames the archive file as well as moving it to its new date folder; the switch alone decides, and sidecars recreated on export take the new name. Dashes keep the date readable as a date, not one long number. The original name is kept in the database, not in the default name, and the template can add it. Two files that would get the same name are told apart with -1, -2. When only the year or month is known, the unknown parts are written as 00, matching their archive folder (for example 1975-00-00-000000.jpg in 1975/00/00). When the feature is off, archive files keep their original names and a date fix only moves them. **Why:** anyone who opens the archive folders directly, outside the app, sees the photos of each folder in the order they were taken, and a file's name never disagrees with the folder it sits in. Today's app can rename only at import, with renaming off by default, and never renames after a date is corrected. **Outcome:** with the feature on, name, folder and approved date always agree. Renaming changes only the archive copy, never a source file, and the stored relative path is updated in the same step. A rename changes neither the file hash nor the pixel hash, both of which come from the contents, and leaves the photo ID untouched; the original name stays recorded from import. A name the app gave a file is never read back as filename date evidence, because it only repeats the approved date.

**Year- and month-only dates.** **What it is:** a photo whose date is known only to the year goes into 1975/00/00, and one known only to the month into 1975/07/00. Such a date is never Level 1, so the photo is flagged for review until a person confirms it. When the operator confirms a year or month as the best date there is (an old print marked only "July 1982"), it becomes an accepted, person-confirmed date with that precision: the flag is cleared and the photo stays in its 00 folder (1982/07/00). With Review before archive off (the default) it goes straight into the archive under that folder; with it on, it waits for approval like any other flagged photo. When the operator later sets a full date, the file moves to its real day folder (and is renamed, if Date-based file names is on). **Why:** today's app always forces a full day, using the scan or copy date when nothing better exists, so a 1975 print scanned in 2008 lands in 2008/11/02 and looks dated when it is not. **Outcome:** 00 is plainly not a real day, the photos sort just before the first real month or day of that year, nothing is held out of the archive by default, a date fix puts each photo in its correct place whenever the operator chooses, and a confirmed month or year stops being flagged without anyone inventing a day.

**No date at all, and dates before 1900.** **What it is:** the app never makes up a date. A photo with no date evidence at all, or whose only date is an operating-system file date that looks like a copy date (Level 5, No idea), goes into 0000/00/00, named like 0000-00-00-000000.jpg when Date-based file names is on; that file date is kept only as an outer limit ("taken before 2016-03-02"). It is always flagged and moves as soon as the operator gives it any date. The app cannot know why a file has its date, so it judges only by facts it can check. A file date looks like a copy date when it is shared by most files in the same folder (a bulk copy or import), or when the file's own metadata says it is a scan (a scanner make or model, or scanning software), in which case the date is the scan date. A clock-reset default (exactly 1 January 1970 or 1 January 1980, written when a computer's clock battery has died) is junk and is ignored altogether. There is no cutoff year. Otherwise the file date stands on its own (for example a file that has sat on a computer since 1983), whatever its year, and was probably kept or set for a reason, so it is suggested as the photo's date at Level 3, Needs review, and the photo is filed under it, flagged. Either way the file date is always stored and shown to whoever corrects the photo. Any date before 1900, from any source, always needs a person to confirm it, at any score. **Why:** today's app files these photos under their copy date as if it were exact, or under 1000/01/01 when reading fails, both of which look like real days; and its 1990 floor wrongly flags correctly dated film scans from the 1970s and 1980s. **Outcome:** 0000/00/00 plainly means "no date" and sorts at the top; no photo is ever shown under a date nobody claimed; old scans from 1900 on are scored like any other photo, and only claims older than 1900 wait for a person.

**Rename archive files (utility).** **What it is:** a utility in Archive Maintenance that renames every file already in the archive to the current template, in a background job that can be paused and resumed, with a preview of how many files will change and a sample of old and new names first. **Why:** files imported before the feature was switched on, files migrated from today's app, and files imported under an earlier template keep their old names until their date changes; this brings the whole archive to one standard when the operator chooses. **Outcome:** every archive file follows the current template; each rename is logged in the ChangeLog so it can be undone, and album copies are untouched until their next Rebuild. Like every utility, it has no Features page switch and is always available: it renames every file in the archive whether Date-based file names is on or off. The feature only decides whether a date fix renames the file; migration never renames anything, since it does not touch the files.

# Tools

The tools run on archived photos at any time.

## Export, check-out and check-in

**Export, sidecars, check-out and check-in**

- **The archive is cold storage.** Inside it there is no live link to Lightroom, Photoshop or any other editor; a photo is edited by checking it out. This is a deliberate trade-off and must be stated plainly to users.

- **Export (check-out)** writes the image plus its sidecars to a chosen folder, marks each photo Checked out with where and when, applies stored straightenings to the exported copy (quarter turns stay as the orientation flag, and the archive file is not changed), and offers two modes:

  - **Enriched (default):** the sidecar as imported, plus the archive's approved knowledge written into standard fields: all taken-date fields aligned, keywords, place names, GPS, people with face regions, rating, title and caption.

  - **Original:** the sidecar exactly as it was imported, byte for byte.

- **Only approved values are written.** Anything unreviewed or in conflict is exported as it was imported, so the archive never pushes out a value it has not confirmed. Where the sidecar already held a different value, the approved archive value wins and the old one stays in the history.

- **Where archive knowledge goes:**

  - Standard XMP sidecars (Lightroom, Camera Raw, Bridge, darktable, digiKam, Mylio): standard fields updated in place; edit settings left untouched.

  - App-specific formats (Apple .AAE, DxO .dop, Capture One .cos, ON1 .on1, RawTherapee .pp3): exported unchanged, with archive knowledge in the image itself or a companion .xmp.

  - RAW + sidecar: written into the sidecar, never into the RAW file.

  - JPEG, HEIC, TIFF without a sidecar: written into the file.

  - Google Takeout .json and Picasa .picasa.ini: read on import only, never exported.

- **Naming:** each sidecar is named in its own app's style (IMG_1234.xmp, IMG_1234.CR2.xmp, IMG_1234.AAE) and renamed in step if the image is renamed, or the editing app will not find it.

- **Mylio specifics:** set all taken-date fields to the approved date, clear Mylio's "undated" flag and approximate date range when an exact date is approved, and update the metadata date. Test first whether Mylio's own catalog rewrites a corrected sidecar on its next sync; if it does, corrections must go through Mylio or a Mylio re-import.

- **Face regions** are written against the correct image size and orientation, or the boxes land on the wrong faces.

- **Lightroom catalog warning:** edits made with "Automatically write changes into XMP" switched off live only in Lightroom's catalog and never reach a sidecar, so the archive cannot capture them.

- **Re-import (check-in)** recognises a returning photo by its content hash or the document ID in its sidecar, and compares it field by field:

| What came back                                     | Handling                                                                                                                                                                                                       |
|----------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Image and sidecar unchanged                        | Close the check-out, no review                                                                                                                                                                                 |
| Only edit settings changed in the sidecar          | Store as a new sidecar version; accept automatically unless the operator wants to see these                                                                                                                    |
| Dates, faces or keywords changed (sidecar or file) | Metadata merge, field by field ("Date: 2013-07-20 → 2014-07-20"); a value that disagrees with an approved archive value is flagged as a conflict, and waits for approval only when Review before archive is on |
| Pixels changed but still linked                    | Stacked with the original as an edited version; the original stays unchanged                                                                                                                                   |
| No link found                                      | Treated as a new import                                                                                                                                                                                        |

- **Conflicts while checked out:** if the archive copy also changed during check-out, check-in flags it rather than overwriting either side.

- **Every sidecar version is kept:** the original from import, each check-in, and what was exported, so any step can be traced or recovered.

- **Reuse:** the archive change scanner's preserve-and-link logic, extended to metadata-only changes, videos and sidecars, with its automatic accept replaced by the normal import rules (flagged, or held for approval when Review before archive is on).

Export always uses standard XMP for archive knowledge (dates, tags, places, people, rating). App-specific formats are never rewritten.

**Schema detail.**

| Table                            | Columns                                                                                                                                                          |
|----------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| ExportLog                        | id, timestamp, destination, file_hash, sidecar_format, exported_checksum                                                                                         |
| CheckOuts                        | id, file_hash, checkout_path, checksum_out, checked_out_timestamp, checked_in_timestamp, status (Out, Returned unchanged, Returned changed, In review, Accepted) |
| DatabaseMetadata.sidecar_formats | TEXT, JSON list of sidecar types to write on export                                                                                                              |

## Suggest albums from time clusters (utility, version 2.5)

A utility in Archive Maintenance, like Rename archive files and Apply rotations, planned for version 2.5. It is not part of Photo Review, it runs only when the operator starts it, and it never creates anything without approval. It runs on archived photos in three stages, and only on photos not yet grouped by the current rules. Events are albums (see Viewer and albums), so what this tool proposes are hand-picked albums.

1.  **Build candidates:** cluster photos by time gaps within approved dates, then name and split clusters using clues (folder words, keywords, albums), GPS clusters and the holiday calendar (24–26 December as Christmas, including Swedish "Jul"). Each candidate gets a score, built the same way as the Date Score.

2.  **Review:** candidates appear in the utility's own suggestions list; the operator merges, splits, names, nests (a wedding day inside a trip), chooses where each goes in the album tree (for example under Events) and approves them, or marks photos as belonging to none.

3.  **Create:** each approved candidate becomes a hand-picked album, and the write job writes its tags into the files like any album's.

**Grouping status per photo:** cluster_status is Not grouped, Candidate, Assigned or None; cluster_pass is the rules version that last grouped it. A run skips photos whose cluster_pass is current, unless the operator asks for a regroup.

**Schema detail.**

| Table or column | Detail                                                                                                                                                              |
|-----------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| AlbumCandidates | id, name, start_date, end_date, precision, parent_candidate_id, status (Candidate, Approved, Rejected), score, rules_version, album_id (the album made on approval) |
| UniquePhotos    | cluster_status TEXT default Not grouped, cluster_pass INTEGER                                                                                                       |

**Dates from albums and tags.** **What it is:** any album or tag that carries a date is a clue for the undated photos in it. The date can be a date in its name ("Anna's birthday 2014", "Christmas 2005") or the dates its dated photos agree on. The clue is offered as a suggested date at Needs review, shown with its source ("from the album Anna's birthday 2014"), and is never applied without the operator's approval. **Why:** most groupings come from tags and albums, and a tag or album that is clearly about one day or year says a lot about the undated photos in it. **Outcome:** undated photos inside a dated grouping get a sensible suggestion, the operator accepts it in one step, and nothing changes behind their back.

**Places and people (separate modules)**

- Folders are the starting point for album suggestions; in libraries a tool has re-filed by date, the old event names survive only as keywords ("2011 April Trip to Cleveland").

- Album names are not dates: recurring ones such as "July 4th weekend" span many years.

- GPS is for places and grouping, not for dates.

- People: face regions in the file (MWG and Microsoft formats), Picasa face data, name lists; Apple and Google keep most face data in their own databases.

- Status keywords such as "Wrong Dates", "To Be Indexed" and "Import Files" are captured, and can feed the review system filters.

- Write albums, places and people back into standard fields (keywords, IPTC location, face regions) so any future system can read them.

## Filter bar: find, rate and tag

Photo Review is extended into the one screen for finding archived photos and rating, labelling, tagging and flagging them; nothing is rated, labelled, tagged or flagged unless the operator selects it.

**Which photos.** Archived photos, by approved date in the camera's local time. Original paths come from ImportStaging for new imports and from FileProcessingLog and DuplicateMapping, which the app already keeps, for earlier ones. Photos archived before this change need the step 2 read run once over the archive (read-only, resumable folder by folder) to fill PhotoGPS and pick up ratings, colour labels and keywords already in the files; until then they filter by date and path only. Photos still waiting for review are not shown by default: they sit in the Needs review sidebar section, and a filter bar switch includes them when the operator wants to see everything.

### Filters

| Filter                                   | Inputs                                                                                                                                                                  | Rule                                                                                                                                                                                                                                    |
|------------------------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Date and time period                     | From and to date and time, or a start and a duration in hours or days; whole days when no time is given                                                                 | Approved date and time inside the window; photos dated only to the month or year that overlap it are shown as "may match", unticked                                                                                                     |
| Holiday                                  | One or more holidays; all years or chosen years                                                                                                                         | Each holiday's window, computed per year from the calendar; results grouped by year, newest first                                                                                                                                       |
| Location                                 | A point and radius, or a box, typed or taken from a selected photo's GPS; or a place name (country, region or city) from the offline place-name lookup; optional period | GPS inside the area: a box filter on the indexed coordinates, then exact distance; missing coordinates and 0,0 ignored. A place name matches photos whose looked-up country, region or city is that name, including area-only positions |
| Original folder or path                  | Words, or a folder picked from a tree of original paths                                                                                                                 | Any copy's original path matches                                                                                                                                                                                                        |
| Tags, albums, ratings, colours and flags | Tags; In album (a chosen album, or in no album); colour; rating; flags                                                                                                  | Current tags, albums, ratings, colour labels and flags                                                                                                                                                                                  |
| Date quality                             | Level, score range, review status, issue type (no date, partial date, dates disagree, sidecar conflict, likely duplicate, similar-photo stack, before 1900)             | From the review columns                                                                                                                                                                                                                 |
| Person                                   | Later, with the people module                                                                                                                                           | —                                                                                                                                                                                                                                       |

**How filters combine.** **What it is:** filters combine with AND unless the operator chooses otherwise. In the filter window the word between two rules can be switched to OR, and rules can be put in groups (brackets) for mixed logic, such as June 2019 and not tagged Family, and (4 stars or more, or Favourite); there is no limit on groups. Within one filter, several values match any of them: People set to Anna and Ben finds photos with Anna or Ben, and the same holds for tags, albums, colours, places and cameras. Every range filter (date and time, rating, Date Score) can leave either end open ("from 1 July 2025" with no end means that date onward; no start means everything before it) and can hold several ranges, matching any of them (20–31 December 2019 or 1–14 August 2021). Any filter can be negated ("not tagged Christmas"), and a filter is saved in SavedQueries as a tree of rules and groups, each join marked AND or OR. **Why:** albums such as a grandchildren frame need "any of these people", and many searches are open-ended (everything since a move) or span separate periods. **Outcome:** AND between filters by default, OR within a filter, and OR or groups between filters whenever the operator chooses them.

### Results and grouping

- Sort by year, month, day, original folder or album; a group header selects the whole group.

- Group by, chosen in the View menu. When: year, month, day or holiday. Where: location (country, region or city), original folder, camera or import session. What: album or tag. Marks: rating or colour label. Date quality: date level, issue, duplicate group, camera batch or time cluster.

- Then by: an optional second level from the same list, shown as smaller headings inside each group (Location, then Day; Year, then Album). The grid has two levels at most; a filter album's own grouping keeps up to three, as described under Grouping in Viewer and albums.

- A photo that belongs in several groups, such as one with two tags or in two albums, appears under each of them but is still one photo: it counts once in the total, and selecting it in one group selects it in all of them.

- Photos with no value for the chosen grouping go in one last group named for what is missing (No tags, No location, Not rated).

- Holiday groups take their names from the calendar's template ("Christmas 2025"). "Create albums for selected groups" makes one hand-picked album per group in one action.

- Re-running finds the albums it made before by their grouping key (christmas-2025) and adds only new photos, so nothing is duplicated.

### Ratings, colour labels, tags and flags

| Field        | Values                                                       | Stored in               | Written to the file as                                    |
|--------------|--------------------------------------------------------------|-------------------------|-----------------------------------------------------------|
| Tag          | Free text, many per photo, optional hierarchy (Family\|Anna) | PhotoTags               | IPTC Keywords, XMP dc:subject, XMP lr:hierarchicalSubject |
| Colour label | Red, Yellow, Green, Blue, Purple                             | PhotoMarks              | XMP xmp:Label                                             |
| Rating       | 1 to 5 stars, 0 for none                                     | PhotoMarks              | XMP xmp:Rating                                            |
| Flags        | Favorite, delete, fix date (existing)                        | TriageActions, as today | Not written                                               |

- **Where ratings, colour labels, tags and flags are set and cleared:** in every window that shows photos: the Photo Review grid and preview, its Needs review evidence panel, the detachable preview window, and the duplicate comparison and upgrade review dialogs. One shared component for ratings, colour labels, tags and flags (keys, right-click menu, thumbnail overlay) is added to each, so they behave the same everywhere. In the large preview the marks also sit on the photo itself, in the same corners as in the grid: date level and issue top left, favourite and red X top right, stars bottom left, colour label, edited and stack bottom right. They can be clicked there. Marks that are not set appear only while the pointer is over the photo.

- **Keys:** 1 to 5 set the rating and 0 clears it; 6 to 9 set red, yellow, green and blue, as in Lightroom (purple from the menu); pressing a photo's current colour again clears it; T opens the tag box, where tags are added or removed; the existing D, F and C flags stay.

- **At import:** ratings, labels and keywords already in files or sidecars are read at step 2 and stored with origin "imported".

- **Kept through revisions:** ratings, colour labels, tags and album memberships are keyed to the photo's first hash in its revision chain, so a rotation, date correction or file write, which each give the file a new hash, never orphans them.

### Saving and writing ratings, colours and tags

Saving a rating, colour label or tag and writing it into the image file are two separate actions.

| Action                                   | Scope                                              | When                                                                                                                                       | Goes to                                                    |
|------------------------------------------|----------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------|------------------------------------------------------------|
| Rate, label or tag one photo             | One photo                                          | Immediately                                                                                                                                | Database                                                   |
| Rate, label or tag a selection or groups | Two or more photos                                 | Staged in the window, then the Apply button, with a count to confirm ("Tag 412 photos Christmas 2015?")                                    | Database, in one transaction; the last Apply can be undone |
| Write to files                           | Everything pending, a selection, or a saved filter | When the operator starts it, at its scheduled time, or straight after Apply for small selections (see When changes are written into files) | The image files in the archive                             |

**The write-to-files job.**

- Pending work is every rating, colour label and tag (album tags included), corrected date and orientation flag, added, changed or removed, whose file has not been written since it changed.

- It runs in the background like an import, with progress, pause and cancel. It can resume after a crash, because a file is marked written only after its write succeeds.

- ExifTool stays open for the whole job and writes only the changed fields, without re-encoding the image.

- Each written file (tags, ratings, labels, dates or the orientation flag) keeps no copy of its prior file, since the picture is unchanged, and is undone from the ChangeLog; it gets a new hash, recorded in the revision chain with revision_reason tag_write.

- A job can touch tens of thousands of files and take a long time; the job log records totals, files written and errors. The time per file will be measured on the trial libraries.

- A rating, colour label or tag changed after its file was written simply makes that file pending again.

**How this relates to today's writes.** The app has no batch job for metadata today. Its only metadata write is the date correction: the Date Correction dialog loops through the chosen photos on screen, with a cancel button, calling write_exif_date for each file at the moment of Apply. It writes EXIF dates only, never IPTC, and its re-save drops XMP and IPTC. So:

- The write-to-files job is new: a background worker modelled on the existing BatchEditWorker and RotateWorker, not on the date dialog.

- The date writer uses ExifTool and writes only the date fields, so tags, ratings, colour labels and album tags already written into a file are kept when its date is corrected.

**Speed, and when files are written.** Timed on 50 test photos of 12 megapixels (about 6 MB each), with the files already in memory, so a slow or network disk will be slower:

| Step per photo                                             | Time per photo | 50 photos |
|------------------------------------------------------------|----------------|-----------|
| Metadata-only rewrite, no re-encode                        | 19 ms          | 1.0 s     |
| New fingerprint (SHA-256)                                  | 6 ms           | 0.3 s     |
| Full prior copy kept                                       | 4 ms           | 0.2 s     |
| Today's date writer, for comparison (re-encodes the image) | 195 ms         | 9.7 s     |

ExifTool could not be installed in the test environment, so its own time is still to be measured; kept open for the whole job, it avoids its start-up cost per file. On these figures, tagging 50 photos should take a few seconds, not minutes. So:

- **Small selections are written at once:** after Apply, when the selection is at most immediate_write_limit photos (default 200, in filter_defaults), the files are written straight away in the background while the operator keeps working.

- **Large selections go to the write-to-files job**, along with anything that failed or was set back to pending.

### Holiday calendar

Holidays from any country or religion, found by search. The catalogue comes from the open-source holidays Python library ([PyPI](https://pypi.org/project/holidays/0.102/), MIT licence), which covers about 250 countries and religious categories including Christian, Catholic, Orthodox, Hebrew, Islamic and Hindu holidays. The operator can also add custom and personal dates (birthdays, anniversaries).

- **Find:** search by name, country or religion ("Hanukkah", "Diwali", "Sweden", "Islamic"); a chosen holiday is added to the operator's calendar.

- **Dates per year:** holidays that move every year (Easter, Thanksgiving, Hanukkah, Eid, Diwali) have their dates generated from the library for every year in the archive and stored in HolidayDates; fixed dates (Christmas, Fourth of July) work the same way.

- **Window and name:** each holiday has an editable window (days before and after, start time) and a name template such as "{name} {year}".

| Holiday            | Default window                      |
|--------------------|-------------------------------------|
| Christmas          | 24 to 26 December                   |
| New Year           | 31 December from 18:00 to 1 January |
| Easter             | Good Friday to Easter Monday        |
| Thanksgiving (US)  | Thursday to Sunday                  |
| Midsommar (Sweden) | Friday and Saturday                 |
| Hanukkah           | All eight days                      |
| Other holidays     | The day itself                      |

Example: the Christmas filter with all years shows every Christmas photo grouped by year; selecting all groups and choosing "Create albums" makes "Christmas 2000" to "Christmas 2025" in one action, or the operator selects only the 2025 group.

### Schema detail

| Table or column                                   | Detail                                                                                                                                                                                                      |
|---------------------------------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| PhotoTags                                         | photo_id (the photo's number in PhotoIds), tag, tag_path (hierarchy), origin (operator, imported, album; bookkeeping only, every tag behaves the same), added_timestamp, removed_timestamp, written_to_file |
| PhotoMarks                                        | photo_id (key), rating, color_label, origin, changed_timestamp, written_to_file                                                                                                                             |
| PhotoGPS                                          | photo_id, latitude REAL, longitude REAL, altitude REAL, gps_datetime, source; indexed on (latitude, longitude)                                                                                              |
| Holidays                                          | id, name, source (library, custom, personal), library_key, country, category (public, religious, optional), religion, days_before, days_after, start_time, name_template, default_keywords, enabled         |
| HolidayDates                                      | holiday_id, year, start_datetime, end_datetime; generated for every year in the archive                                                                                                                     |
| MarkWriteJobs                                     | id, started, finished, scope, files_total, files_written, errors, status                                                                                                                                    |
| Albums (added to the design in Viewer and albums) | group_by (the album's grouping, also used so a re-run of a holiday grouping finds the albums it made; no separate grouping key)                                                                             |
| SavedQueries.query_json                           | New keys: date_window, duration, holidays, years, gps_area, source_path, marks, date_quality, negate, group_by, show_in_tree                                                                                |
| UniquePhotos.revision_reason                      | New value tag_write                                                                                                                                                                                         |
| DatabaseMetadata.filter_defaults                  | JSON: default radius, default holidays, default grouping                                                                                                                                                    |

**Decisions for the filter bar.**

Decided: ratings, colour labels and tags on one photo save to the database immediately; changes to a selection or groups save with the Apply button; writing into image files happens straight after Apply for selections up to `immediate_write_limit` and otherwise in the batch job; holidays come from any country or religion, by search.

- [x] Settled: the separate Triage tool is retired; its favourite, delete and fix-date flags move into Photo Review (see Flags and keys), with the new keys for ratings, colour labels and tags.

- [x] Decided: colour labels keep Lightroom's five colours (Red, Yellow, Green, Blue, Purple), so other apps read them correctly, and the operator can rename what each one means in the app (for example Red = To print).

**Undoing tag, rating and label changes.** **What it is:** writing tags, ratings or labels into a file keeps no copy of the old file. Each change is one small row in the ChangeLog (what changed, old and new value, when), and the full original metadata read at import is stored permanently and never changes. Quarter and half turns set only the orientation flag and are logged the same way (see Rotation); changes to the pixels still keep the prior file in the Prior Revision Archive. **Why:** the picture is identical before and after a tag change, so a full copy would double the space for nothing, and hundreds of tag edits would mean hundreds of copies. **Outcome:** any tag, rating or label change can be undone from the ChangeLog, the original metadata can always be restored, and the archive does not grow with every edit.

**Rotation.** **What it is:** a 90° or 180° turn sets only the photo's orientation flag, written by ExifTool and logged in the ChangeLog like a tag; no copy is kept. A setting, Rotate the pixels (off by default), turns the picture itself instead, losslessly, for older viewers that ignore the flag, and keeps the prior file in the Prior Revision Archive. Any other angle, such as straightening by 5°, cannot be done losslessly on a JPEG and has no standard flag, so it is stored as an instruction (the angle), logged in the ChangeLog, shown straightened in the app, and applied on export so exported photos come out straight everywhere; the original file is untouched. Quarter turns stay a flag on export too, since nearly all apps read it. Writing rotations into the file itself is manual: while viewing, the operator chooses Apply rotations on a photo or a selection, which turns quarter turns losslessly and saves straightening at maximum quality, keeping the prior file in the Prior Revision Archive; the Rotate the pixels setting does this automatically and is off by default. Import never rotates anything: a file that arrives with an orientation flag is stored exactly as it is. No rotation in version 2 ever re-saves an image at 95% as today's app does: quarter turns are always lossless, and straightening is re-saved only when the operator applies it, at maximum quality with the original kept. **Why:** today's app always turns the pixels and re-saves the JPEG at 95% quality, so every rotation loses a little quality and changes the content hash; and turning the pixels at import would stop an identical second copy from matching as a duplicate. **Outcome:** quarter turns are lossless, instant and undoable, and the content hash and duplicate matching are unaffected.

**Apply rotations (utility).** **What it is:** a utility in Archive Maintenance, also in the viewer's right-click menu, that writes stored rotations into the files themselves. The operator picks what to apply (small-angle straightenings, quarter turns, or both) and where (the current selection or the whole archive). It runs as a background job that can be paused and resumed, shows a preview first (how many files will change and a sample), turns quarter turns losslessly, saves straightenings at maximum quality, keeps every prior file in the Prior Revision Archive and logs each change so it can be undone. Like every utility it has no Features page switch. **Why:** stored rotations show correctly in the app and on export, but some people want the files themselves fixed for other viewers, and doing that one photo at a time is impractical. **Outcome:** any or all rotations can be made permanent in one run, by kind, and every change can be undone.

**When changes are written into files.** **What it is:** the job that writes tags, ratings, labels and dates into the image files can run now, with a Run now button that is always there, or on a schedule at a quiet time the operator chooses (for example every night at 2 a.m.). Small selections still write straight after Apply, up to immediate_write_limit. The database always holds the change at once, so the app shows it immediately whether or not the file has been written yet. **Why:** writing into tens of thousands of files takes time and disk activity, which is better done while nobody is using the computer. **Outcome:** big batches never slow the operator down, nothing waits longer than the next quiet time, and Run now is always available.

**Scheduled jobs.** **What it is:** one background service runs every scheduled job, built on today's auto-import service and its scheduler (which already runs at set intervals or set times). On Linux the system starts it (systemd), so jobs run even when Photo Review is closed and nobody is logged in to the app. Every utility where a schedule makes sense has a Schedule option in its own settings, next to Run now: the write-to-files job, Rename archive files, Apply rotations, Find similar photos, Refresh of filter albums (for time-based filters such as "last 30 days"), auto-import as today, and Suggest albums from time clusters when it arrives in version 2.5. The operator picks the time and the days (every night at 2 a.m.). Album exports are the exception and stay manual, as decided, because the export folder is a staging place loaded by hand. The service runs one job at a time, so two jobs never touch the same file at once, and one schedules list shows each job's next run, last run and result. If the service is not running, the app says so at its next start, with how much work is waiting and Run now. **Why:** big jobs belong at quiet times, and separate cron entries per utility would be scattered, invisible to the app, could overlap, and work only on Linux. **Outcome:** every schedulable utility can run unattended, all schedules are seen and managed in one place, and jobs never collide.

## Storage and browse views

**Principle.** The archive on disk is a plain date layout, plus the import staging area when review is on; organisation lives in the database and, through the write job, inside the files. Files in date folders move only when their approved date changes.

- **Archive layout:** the archive folder pattern (organization_template, Settings › General › Archive folders), year/month/day by default (CC-101: every choice and own pattern is followed exactly); a migrated archive keeps its own layout until Move into standard layout is run (see below).

**Browse trees.** One sidebar in Photo Review; picking a node shows its photos, and every tree works together with the filter bar.

| Tree                 | Built from                                                                        | Levels                                                                                                                   |
|----------------------|-----------------------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------|
| Archive folders      | Approved dates                                                                    | Year › month › day                                                                                                       |
| Original folders     | Original paths of every copy (ImportStaging, FileProcessingLog, DuplicateMapping) | Each photo's original folder hierarchy, under its source device; a photo with copies in two folders appears in both      |
| Tags                 | PhotoTags tag_path                                                                | The tag hierarchy, such as Places › 12 Elm St › Kitchen                                                                  |
| Ratings and colours  | PhotoMarks and TriageActions                                                      | Rating, colour, flags                                                                                                    |
| Albums               | Albums, AlbumMembers, AlbumPhotos and saved filters                               | The album tree: hand-picked, filter and holder albums, with generated sub-albums under filter albums                     |
| Saved filters        | SavedQueries                                                                      | A plain list: system filters first, then the operator's own; filter albums, with their grouping, live in the Albums tree |
| Map (no Places tree) | PhotoGPS and a place lookup                                                       | Country › city › place                                                                                                   |
| People (later)       | People module                                                                     | Person                                                                                                                   |

**Filter trees.** A filter album shows its saved filter as its own branch in the sidebar, with grouping levels the operator chooses. The branch is worked out from the filter each time it is opened, so new photos appear in it without anyone tagging them.

| Filter tree        | Filter                       | Grouped by   | Shows                                                         |
|--------------------|------------------------------|--------------|---------------------------------------------------------------|
| Trip to Spain 2025 | Location: Spain; dates: 2025 | Month        | Trip to Spain 2025 › July, August … each with its photo count |
| Spain              | Location: Spain              | Year › month | Spain › 2025 › July …                                         |
| 12 Elm St          | Tag: Places › 12 Elm St      | Year › month | 12 Elm St › 2019 › June …                                     |
| Five-star          | Rating 5                     | Year         | Five-star › 2025 …                                            |
| Still to review    | Date level 3 to 5            | Issue type   | Still to review › No date, Dates disagree …                   |

A filter tree suits rules that are complete on their own: every photo taken in Spain in 2025 belongs to that trip. A holiday is not such a rule, because a Christmas window also catches photos that are not of Christmas; the holiday filter finds candidates, and a person picks them into a hand-picked album.

"Location: Spain" uses the offline place-name lookup; a location can also be a drawn box on the map or a radius, such as around Nerja.

- **Grouping levels:** date, place, tag level, colour, rating, or review status and issue type, up to three levels in any order, as described under Grouping in Viewer and albums.

- **From a node to an album or tag:** right-click a node ("Trip to Spain 2025"), or select several, open them in the preview, tick what belongs, and create the album or tag; the grouping key keeps a re-run from making duplicates.

- **Speed:** node counts are cached and refreshed after each import or file write; the photos in a node are fetched only when it is opened.

**Branch to tags.** From the Original folders tree, the operator picks a branch, chooses which levels to keep (dropping drive names, "Pictures", "Import 2019") and can rename them; the photos are tagged with that hierarchy in one action, for example /media/drive/Pictures/My Homes/12 Elm St/Kitchen Remodel becomes Places › 12 Elm St › Kitchen Remodel.

**Scale.** The Original folders tree is built from distinct folder paths, not per photo, so it stays fast at hundreds of thousands of photos; counts per node are cached and refreshed after each import.

**Where the tree starts.** **What it is:** the Original folders tree shows each photo's full original path from the top of its disk (/ on Linux, each drive letter on Windows, each removable card or drive by its name), not just from the folder that was imported. **Why:** the levels above an import folder often carry meaning (/media/drive/Pictures/My Homes/...), and two imports from different disks stay clearly apart. **Outcome:** every photo can be traced to exactly where it came from; levels with a single child can be collapsed in the view so the tree stays short.

**Source device.** **What it is:** every import records which device the files came from: the computer's name, and for a memory card or external drive its volume name and serial number. The device is the top level of the Original folders tree, for example Laptop › /home/… or Card EOS_DIGITAL › DCIM › 100CANON. Photos imported before version 2 have no device recorded and sit under Unknown device. Schema: new ImportSession columns source_device, source_volume_label and source_volume_serial. **Why:** a path such as /home/user/Pictures looks the same on every computer, so the path alone cannot say that a photo came from the laptop rather than the desktop or a card. **Outcome:** the operator sees at a glance which computer, card or drive each photo came from, and two devices with the same folder names never mix in the tree.

**Archive folder layout.** **What it is:** new photos are filed in the folders the archive folder pattern gives (Settings › General › Archive folders, CC-101 of 26 December 2026): **Year, month and day** {YYYY}/{MM}/{DD} (the default, 2015/03/14), **Year, month with its name, and day** {YYYY}/{MM}-{month_sname}/{DD} (2015/03-Mar/14), **Year and month** {YYYY}/{MM} (2015/03), **Year only** {YYYY} (2015), or **Your own pattern** with {YYYY} {MM} {DD} (also {year} {month} {day}), {month_name} (March), {month_sname} (Mar), {day_name} (Saturday) and {day_sname} (Sat), in any case, with / (or \\) between folders; names are English and each folder name is made safe on every system. Filing, the waiting list's "where it will go", refiling after a date fix and Move into standard layout all give the same folder. **Unknown parts are 00, names included:** a year-only photo goes in 1975/00/00 (1975/00-00/00, 1975/00, 1975), an undated one in 0000/00/00 (0000/00-00/00, 0000/00, 0000); {month_name} of a photo with no month is 00 and {day_name} of one with no day is 00 (2015/03/00 00). The disk a photo goes on follows its year, whatever the pattern. A change applies to photos filed from then on; photos filed before stay where they are until Move into standard layout runs. File names always carry the full date (1975-00-00-…), so nothing is lost when a level is not used. **Why:** day folders make a single day easy to find when browsing the archive directly, while some people prefer fewer, larger folders or month names. **Outcome:** each operator gets the layout they chose, and the no-date and partial-date rules work the same in all of them.

**Migrated archives and Move into standard layout (utility).** **What it is:** an archive migrated from today's app keeps its existing folder tree exactly as it is, whatever template it used, and date-fix moves keep using that old layout, so nothing is ever split between two layouts. When the operator chooses, a one-time utility in Archive Maintenance, Move into standard layout, moves every file into the folders the archive folder pattern gives (CC-101). It runs in the background with a preview first and undo, moves each file only within its own disk (a rename, so no extra space is needed), and updates each file's relative path in the database. Partial dates found after migration go into 0000-style number folders at the top of the archive until the utility is run. **Why:** migration itself only reads the old database and never touches files, and an existing archive, such as one of about 40,000 photos, may use month names or other layouts that cannot hold partial dates. **Outcome:** an existing archive works unchanged from day one, and can be brought to the standard layout in one run whenever the operator wants.

**Archive on several disks.** **What it is:** when the archive is set up, the operator lists the storage locations (disks or folders) it may use, in order, and can add more later; the operator never picks a location for a photo. The archive fills them in order: it uses the first until a fill limit the operator sets (90% by default), then the next. A year already started stays on its disk, so a year folder is never split, and the fill limit leaves room for late photos of those years. Files already stored are never moved by the app. Videos can optionally have their own storage locations, off by default: when on, videos go to their own disk or disks, filled in order with the same date layout and fill limit, while photos and videos stay together in the app and only their storage differs. The reason is backup: videos can be massive, so they are often backed up on a different schedule or to different storage than photos. Each archive disk and each video disk is a storage root (see Paths that work on any machine). The database records which location holds each file, beside its relative path, so browsing, albums and filters work the same whatever disk a photo is on. Today's app has one location per vault and never checks free space, so an import fails when its disk fills. **Why:** a growing archive outgrows one disk, and assigning years to disks by hand would need constant re-planning, because nobody knows how big a year will be. **Outcome:** the archive grows across disks on its own, each disk holds a clean run of years (for example disk A 1990 to 2015, disk B 2016 onward), and the operator browses one archive. Schema: each disk is a storage root in StorageRoots, of kind archive or video, with position, fill_limit_pct (default 90) and status; every photo stores its root and its relative path (UniquePhotos gets root_id), so there is one table for all locations.

**Decisions for storage.**

None open. Settled: the archive folder pattern, year/month/day by default with the other choices and own patterns followed exactly (CC-101), and date-based file names with dashes (2025-07-14-153000); a migrated archive keeps its layout until Move into standard layout is run; with review on, the import staging area mirrors the date layout on the disk currently being filled; imported folder trees become filter albums, never folders on disk; the archive spreads over several disks in order, with an optional separate location for videos; the Original folders tree starts at the top of each disk, under its source device.

## Viewer and albums

Photo Review is the one viewer; with it go the detachable preview window and the Import History tab of the Import GUI. The separate Triage tool is retired: its flags (favourite, delete, fix date), which today live only there, move into Photo Review (see Flags and keys). Photo Review gains a sidebar and tabs, and its Manage Albums dialog grows into the album tree editor.

### Vocabulary

| Word         | Meaning                                                                                                                                                                                                    |
|--------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Filter bar   | Photo Review's panel where conditions are set; it builds a filter                                                                                                                                          |
| Filter       | The conditions themselves (place Spain and tag Sunset); nothing is stored yet                                                                                                                              |
| Saved filter | A filter saved under a name in the Saved filters window, usable in Photo Review and by any number of albums (called saved queries in today's app). System filters are saved filters that come with the app |
| Album        | A node of the album tree. There is one kind of album; a sub-album is an album inside another. "Folder" means only a folder on disk: a source folder, an archive folder, or an album's export folder        |

### Sidebar

| Section              | Contents                                                                                                         |
|----------------------|------------------------------------------------------------------------------------------------------------------|
| Pinned               | Albums the operator has pinned, such as an Events album holding every event; shown first on the phone too        |
| Library              | All photos, recent imports (by import session), undated                                                          |
| Needs review         | The review system filters: dates by level, dates before 1900, Problems, spot-check, location review              |
| Archive folders      | The archive's date folders: year › month › day (today's "Archive Folders")                                       |
| Original folders     | The original folder hierarchy of every copy                                                                      |
| Tags                 | The tag hierarchy: the main way to organise and find                                                             |
| Albums               | The album tree; albums with export settings carry an export badge and their copy status, protected albums a lock |
| Saved filters        | A plain list: system filters first, then the operator's own                                                      |
| Ratings and colours  | Ratings, colours, flags                                                                                          |
| People               | Later, with the people module                                                                                    |
| Trash and duplicates | The delete vault and duplicate groups                                                                            |

Every node shows its photo count; counts are cached and refreshed after each import, file write or album change.

### Tabs

- Opening a node opens it in a tab; a node can also open in a new tab beside the current one, to compare or drag between them.

- Each tab has its own filter bar, sort, grouping and selection, so "Trip to Spain 2025" and "Grandkids" can be open side by side.

- Tabs can be pinned; open tabs, their filters and scroll position are kept between sessions.

### Flags and keys

**What it is.** The flags from today's separate Triage tool move into Photo Review, and the Triage tool is retired; its TriageActions table is kept. The same keys work in the grid, the preview and every other view, on one photo or a whole selection:

| Key    | Action                                                             |
|--------|--------------------------------------------------------------------|
| F      | Toggle favourite                                                   |
| D      | Toggle the red X, flagged for deletion                             |
| Delete | Delete now, after one confirmation, to the delete vault (as today) |
| C      | Correct date (was D)                                               |

- **Selections:** if every selected photo already has the flag, F or D removes it from all of them; otherwise it adds it to all of them. That is also how flags are cleared: filter to the flagged photos, select them and press the key. There is no separate Clear menu.

- **Delete marked photos:** shows every photo with the red X for a last look, then moves them all to the delete vault in one batch.

- **Favourite everywhere:** favourite is one flag across the whole app and a filter condition, so a filter album can hold only favourites. It is written into the file with the other flags.

- **Favourites found at import:** every known favourite marking becomes the favourite flag, with origin imported: a Picasa star, Google Takeout's favorited field, a digiKam or Lightroom pick written in XMP, other apps' favourite fields in sidecars, and the app's own favourite in its private XMP section. A five-star rating never counts as a favourite; ratings and favourites stay separate. Apple Photos and Samsung Gallery keep favourites in their own databases, so those cannot be read.

**Why.** Today favourites exist only in the separate Triage tool, and Photo Review can only delete at once. In Triage, D puts on a red X but nothing ever deletes the marked photos; the only action is exporting a text list. Culling needs a quick flag now and a bulk delete later, while deleting one known photo stays immediate. The Triage tool's other extras are not carried over: its export of a text list of flagged files, and its 512-pixel thumbnail size, because Space already opens the full photo.

**How the red X looks.** A photo with the red X is dimmed and has a large red X across the whole picture, corner to corner, wherever it appears: the grid, the preview, the large preview and the strip of small photos. Pointing at the photo fades the X so the picture can be checked. There is no small red X badge.

**Outcome.** One viewer with one set of keys for favourites, culling and date fixes, and nothing important lost from the Triage tool.

### What an album is

**One kind of album.** **What it is:** every album is the same kind of thing. When an album is created, the operator chooses how it gets its photos: **Hand-picked** (a person adds them), **Filter** (a named saved filter decides them) or **None** (it only holds other albums, such as My Homes). Any album can be given sub-albums at any time, and each sub-album makes the same choice for itself, so whether an album is a tree depends only on whether it has sub-albums. There are no album types: no separate events, no single-level or tree albums, no internal or external albums; export, protection and pinning are settings any album can have. **Why:** events, single-level albums and external albums each behaved like an album with one extra setting, and keeping them as separate kinds meant separate rules, screens and tag branches for the same thing. **Outcome:** one concept to learn, one tree, and every album feature available on every album.

- **Never both in one album:** an album is hand-picked or filter, never both. If a photo matched an album's filter and the operator removed it by hand, it would come straight back; with one source per album, membership is always clear.

- **Filter under hand-picked, never the reverse:** a filter album can sit under a hand-picked album, but nothing hand-picked can sit inside a filter album, because a filter album's contents are worked out, not kept. Trying to add one shows a message saying why.

- **Hand-picked albums hold photos at every level, the top included:** a general Italy photo goes straight into Italy, a Rome photo into Italy › Rome. Opening an album shows its own photos, with a switch to include everything below it. A top level that could only hold sub-albums would force albums such as "Italy › General", and with them junk tags.

- **Events are albums:** an event is an album named after something that happened. The operator can keep them together under one top-level album, such as Events, pinned and protected.

- Place and person are filter conditions, so "Anna in Spain in December" is a filter album.

- **Why is this photo here:** a photo's details say which album put it there and, for a filter album, which filter matched and where it searched.

| Example                        | Gets its photos by                                        |
|--------------------------------|-----------------------------------------------------------|
| Events › Daughter's dance 2019 | Hand-picked                                               |
| Italy › Rome                   | Hand-picked at both levels                                |
| Italy › Best of                | Filter "4 stars or more", within the whole album          |
| My Homes                       | None: it holds the albums inside it                       |
| Import problems                | Filter (a copy of a system filter), grouped by issue type |

### Album tree

Events (none; pinned, protected)  
├─ Daughter's dance 2019 (hand-picked)  
└─ Christmas (hand-picked)  
├─ 2014 (hand-picked)  
└─ 2015 (hand-picked)  
Italy (hand-picked)  
├─ Rome (hand-picked)  
└─ Best of (filter: 4 stars or more, within the whole album)  
My Homes (none)  
└─ Nerja home (hand-picked; suggestion filter: within 50 m of the house)  
Spain 2025 (filter: place Spain, year 2025, whole archive; grouped by city, then month)  
├─ Nerja (generated)  
│ └─ July (generated)  
└─ Madrid (generated)

### Filter albums

**Filter albums point to saved filters.** **What it is:** a filter album does not hold conditions of its own; it points to one named saved filter in the Saved filters window. There are no filters private to an album. The album has its own name, which starts out as the filter's name and can be changed, so the filter "4 stars or more" can appear as "Best of" under Italy and as "Favourites" under Christmas. **Why:** one filter can be reused under many albums instead of being rebuilt each time, and the Saved filters window shows everywhere it is used. **Outcome:** one list of filters, reusable anywhere, with album names that read the way the operator wants.

**Where a filter looks.** **What it is:** when a filter album is created, the operator must choose where its filter searches, from three choices with none selected: **within the parent** (only the photos of the album directly above it), **within the whole album** (every photo anywhere in its top-level album's tree) or **the whole archive**. The album cannot be saved until one is chosen; the choice can be changed later. **Why:** "Best of" under a trip should look only inside the trip, while "Rome" filed under Italy may need to search everything; any default would quietly give some albums the wrong photos. **Outcome:** every filter album searches exactly where the operator meant it to.

**Grouping.** **What it is:** a filter album can group its results into generated sub-albums, up to three levels, from: date (year, month, day); place (country, region, city, from the offline place-name lookup described under Map and locations); tag (the next level of a tag branch); colour label; rating; and review status or issue type (date level, no date, dates disagree, partial date, likely duplicate, similar photos and the other flags the review uses). Generated sub-albums show in italics without an album icon and cannot be moved on their own; "Make a separate album from this" creates a new filter album with that limit added ("Spain 2025, Nerja"). Other groupings, such as camera, device or import session, are on the enhancement list for later. Original folder is also a grouping: it rebuilds the folder tree from the imported top folder down, without the drive or root part (My Homes › Spain › Kitchen), which is how the folder-tree albums that import creates show an imported tree; it is also offered in Photo Review's results for working through imports. **Why:** grouping turns one filter into a browsable tree ("Spain 2025 › Nerja › July") with no hand work. **Outcome:** a filter album builds its own tree, and the tree stays right as photos arrive.

**Keeping filter albums up to date.** **What it is:** every newly imported photo, and every photo that changes (a new GPS position, a date fix, a rating, a tag), is checked straight away against the filter albums, starting from the ChangeLog entry the change already makes; only those photos are checked, never the whole archive. Saving a changed filter runs a background job that works out which photos join or leave each album using it, shows a preview first ("120 photos join, 15 leave") and applies it once confirmed. Each filter album also has a **Refresh** button that re-runs it by hand, for the rare cases nothing else catches: filters based on the passing of time ("last 30 days"), and repair if anything is ever out of step. **Why:** filter albums must stay right without the operator remembering to refresh them, while a changed filter can move thousands of photos and deserves a look first. **Outcome:** filter albums are always current, large changes are previewed, and nothing rescans the whole archive after every edit.

**Suggestion filter for hand-picked albums.** **What it is:** a hand-picked album can have a saved filter attached as its suggestion filter, such as "within 50 metres of the Nerja house". When the album is open, a suggestions strip shows photos that match but are not in the album yet, new imports included, and the operator ticks the ones to add. Nothing is ever added on its own. **Why:** some albums, such as a home, cannot be a filter, because phone GPS (often accurate only to 10 to 30 metres) cannot tell a house from the neighbour's; but finding new candidates by hand every time is slow. **Outcome:** hand-picked albums stay exact, and photos that probably belong are offered in one place, with the neighbour's photos kept out.

### Saved filters

**Saved filters window.** **What it is:** the one place where filters are kept, with **New** and **Edit**; **Copy**, for any filter, system filters included; **Rename**; **Delete**, for the operator's own filters only; and **Used in**, listing every album that points to the filter. **Why:** with every filter album pointing to a saved filter, the operator needs one place to see, reuse and change filters, and to know what an edit will affect before making it. **Outcome:** filters are managed in one window, and editing one never changes albums the operator did not expect.

**System filters.** **What it is:** the review lists become saved filters that ship with the app: the Needs review levels, dates before 1900, Problems, the spot-check queue, location review, and the import issues (no date, dates disagree, partial dates, likely duplicates, similar-photo stacks). They use the same filter engine, filter bar and grouping as any other filter, and every condition they use is also a filter-bar condition (issue type, In album, original folder and the rest), so any system filter can be rebuilt or changed by hand. They are locked: they cannot be edited, renamed or deleted, but they can be copied in full and the copy changed, for example into an "Import problems" album grouped by issue type. **Why:** these lists were built into the review screen, but they are filters; one mechanism instead of two means anything the review screen shows can also be an album. **Outcome:** the operator can build their own problem albums from the same rules the review uses, and a photo drops out of them by itself once it is fixed.

**Deleting filters and filter albums.** **What it is:** a saved filter that any album uses cannot be deleted; the message lists the albums to remove it from first. Removing a filter album takes away the tags it wrote only if its Write as tags switch was on, and each plain keyword stays while anything else still wants it, such as a hand-picked album with the same name; a preview comes first, the write job then updates the files, and the change can be undone. A filter no album uses never wrote tags, so deleting it changes no file. **Why:** deleting a filter must never quietly strip tags from thousands of files. **Outcome:** filters can be tidied freely, and tags only go when the operator has seen what will change.

### Protected and pinned albums

**Protected albums.** **What it is:** a Protect switch on any album. A protected album cannot be deleted, its sub-albums cannot be removed, and the tags it wrote cannot be taken out, until Protect is switched off. **Why:** some albums, such as a hundred events built up over years, hold work that must never vanish by accident. **Outcome:** important albums are safe from a slip, and a real change is one switch away.

**Pinned albums.** **What it is:** any album can be pinned. Pinned albums get their own section at the top of the sidebar and are the first thing shown on the phone. **Why:** the albums used most, such as an Events album holding every event, should be one step away. **Outcome:** the operator goes straight to Events › Daughter's dance from any device.

### Moving and reusing albums

- **Dragging moves.** The moved album then lives only inside its new parent; an album always has exactly one parent and never exists in two places. Moving a branch changes only the parent of the album dragged: everything below comes along with its names, filters and photos untouched.

- **Impact preview:** every move is a draft that shows what would change before Write: "Moving My Homes (42 albums) under Family: 31 albums change, 6 become empty, 5 unchanged."

- **A moved filter album keeps where it looks.** If that is within the parent or within the whole album, the impact preview shows how its photos change under the new parent.

- **Undo** reverses the last tree change in one step; every move, rename, conversion and delete is kept in the album history, so an album can show "previously the album NH Sunsets at the top level", and moving it back out restores its name and place.

- **Reuse:** the same saved filter can be used by any number of filter albums, each with its own name and place in the tree; editing the filter changes all of them, as Used in shows.

- **"In album" condition:** a filter can say "is in album Kitchen renovation", so an album can show exactly another album's photos, combined with other conditions. An album cannot refer to itself, directly or through a chain; Write refuses it and says why.

- **Merge into…** (hand-picked albums only): adds the photos to the target album and deletes the merged album after confirmation.

### Creating albums

- **In Photo Review, from the filter bar:** **Save as filter** names the current filter; **Save as album** saves it as a filter and creates a filter album pointing to it, asking for its name, its place in the tree and where it looks.

- **In Photo Review, from a selection** of 1 or 100 photos: **Add to album** opens a tree picker with **+ Album**, to choose an existing hand-picked album or create one at any level. The same picker is in the preview window and in Import History.

- **In Manage Albums,** now the album tree editor:

  - **Left:** the tree, with + Album, rename, drag to move, delete, Protect and Pin.

  - **Right:** the selected album's settings: how it gets its photos (hand-picked, filter or none), its saved filter and where it looks, grouping, Write as tags, suggestion filter, export settings, sort and tag target.

  - **Find pane:** the filter bar and grid, to tick or drag photos into a hand-picked album.

  - **Bottom:** a live preview with the count and thumbnails, worked out from the draft.

  - **Write** and **Discard** for the whole draft; changes are visual only until Write.

- Find-first in Photo Review and define-first in Manage Albums give the same album; photos can be added later from either, or from any window that shows photos.

### Sorting and order

| Album             | Sort                                                                                                                                                                                                                                                             |
|-------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Filter album      | By rule only: two or three fields, each ascending or descending, from date taken, date added, file name, rating, colour, Date Score, file size. No manual order, because members change; to order by hand, select its photos and add them to a hand-picked album |
| Hand-picked album | By rule, or by hand: arrange in the preview window, then **Use this order**                                                                                                                                                                                      |

Today's AlbumPhotos table already has a display_order column, indexed and used for sorting, but nothing sets it, so albums show in the order photos were added. The manual order is stored there for existing albums. An album whose export copy-name template starts with {order:04d} numbers its copies (0001_IMG_1234.jpg) so frames that play by file name keep the order (see Copy names).

### Albums and tags

With good tags, most trees need no albums: the Tags section is itself a tree, built from the tags alone, written into the files and read by other apps.

| Search                              | Finds                                             |
|-------------------------------------|---------------------------------------------------|
| By name: Kitchen                    | Every Kitchen in every branch: NH, Spain, Campton |
| By path: My Homes › Spain › Kitchen | Only that one                                     |
| By branch: under My Homes › Spain   | The whole Spain house                             |

**All tags are the same.** **What it is:** there is one kind of tag. A tag the operator adds by hand (Bear, on one photo or fifteen) and the tags an album writes are all ordinary tags; they differ only in where they sit in the tag tree. The operator never picks a tag type. An album's path is written into the file as a hierarchical keyword under the Albums branch (Albums › Italy › Rome), and each of its levels also as a plain keyword (Italy, Rome). **Why:** one tag system is simpler to use, to search and to write into files, and other apps read every tag the same way. **Outcome:** any tag can be searched, filtered, renamed or removed the same way. The app keeps only one piece of bookkeeping: which album made a tag, so removing a photo from an album, or changing or deleting the album, removes or updates just the tags it made. When a photo leaves an album, its full path (Albums › Bear) is removed, and each plain keyword (Bear) stays as long as anything else still wants it: the operator's own tag or another album. The app keeps that count per photo in the database and writes the album IDs into its own section of the file's XMP, so a rebuilt database can still tell them apart.

- **Hand-picked albums always write tags:** adding or removing a photo adds or removes the tag; renaming or moving the album retags its photos. Per album the tag can point to a descriptive tag instead of the Albums branch. The Albums branch is the default so that an album such as "Kitchen top 30" never lands in the descriptive tag tree as if it were a room.

- **Write as tags on filter albums.** **What it is:** a switch on each filter album, off by default, except on the folder-tree albums that import creates, where it is on so an imported tree is searchable as keywords at once. When it is on, the album writes its path and each level, generated sub-albums included, exactly as a hand-picked album does, using the album's own names, not the filter's. When a photo starts or stops matching, its tags change in the database at once and the write job updates the file, now or on its schedule. **Why:** some filter trees, such as Italy grouped by city, are worth carrying in the files, while most are not worth the extra file writes as photos move in and out. **Outcome:** the operator chooses per album which filter trees travel with the files.

- **Tags never create albums by themselves.** "Make album from this tag" is a deliberate action, hand-picked or filter, optionally mirroring the tag branch as sub-albums, with a count first ("This creates 37 albums").

- **Albums add what tags cannot:** a manual order, export to frames and folders, protection and pinning. A chosen subset can also be a tag; selections are best kept under their own branch (Selects › Kitchen top 30) so they do not mix with descriptions.

- **Suggested build order:** tags with hierarchy, saved filters and hand-picked albums first; deep filter-album trees later, if real use calls for them.

### Exporting albums

**Export settings on any album.** **What it is:** any album can also be copied out of the archive. Export is a group of settings on the album, not a kind of album: **where** (a target: a folder such as a frame's SD card or a shared drive, a Meural card layout, or a Google Photos album; see Export targets), **names** (archive names or a template; see Copy names), **shape** (**one folder**, the default, which puts the album and everything below it into a single flat folder, each photo copied once even when it is in two sub-albums; or **keep the tree**, with each sub-album in its own subfolder) and **when** (only when the operator presses Refresh or Rebuild). There is no separate Photo Frames album: a frame is fed by any album exported as one folder. **Why:** today's albums are ordinary albums with a flat copy folder, so making export a setting removes the internal and external split, keeps today's flat copies as the default, and serves frames without a special kind of album. **Outcome:** any album can feed a frame or a folder; it exports flat unless keep the tree is chosen.

How exports behave today: membership is in the database (AlbumPhotos), and the album's folder holds an extra flat copy of each photo. A search such as "all photos from September 2025" reads the archive and finds each photo once. A photo in three exported albums has four files: one in the archive and one in each album folder. Copies are snapshots: edits in the archive do not reach them, and only deletions are passed on, when sync deletions is on.

- **Refresh** (quick): copies in new members, replaces copies whose photo was revised since it was copied, and removes members that left if sync deletions is on.

- **Rebuild** (full): deletes every copy the album made in its folder and exports again from the current members, hand-picked or filter. For when the folder was changed by hand or the copies are in doubt.

- Both touch only files the album itself made, as recorded in AlbumPhotos; anything else in the folder is left alone.

**When copies update.** **What it is:** exported copies change only when the operator presses Refresh or Rebuild, as in today's app; never after each import and never on a schedule. This applies to hand-picked and filter albums alike, even though a filter album's members change as photos change. **Why:** the export folder is a staging place, not the device itself; most photo frames are loaded from it by hand, so copies changing on their own add nothing and could change the folder halfway through loading a frame. **Outcome:** the folder stays exactly as the operator last made it, and the album shows how many members are new, changed or gone since the last Refresh, so the operator knows when one is worth pressing.

**Copy names.** **What it is:** each exported album chooses how its copies are named: **Archive names** (the default; each copy has the same name as its archive file) or **Template**, using the same placeholders as the archive's filename template (date and time parts, original name, folder names, counter) plus {order}, the photo's place in the album. Two members that would get the same name are told apart with _1, _2, as in the archive. **Why:** many devices only show or sort by file name, and some people want names such as Cape Cod 2014 - 007.jpg on a frame without renaming anything in the archive. **Outcome:** the archive is never renamed for an export; a frame that plays by file name keeps the album's order when the template starts with {order:04d}; changing the template takes effect at the next Rebuild.

### Export targets

**Google Photos directly, everything else by folder.** **What it is:** Google Photos is the one service the app uploads to directly in version 2. The operator signs in once in Google's own window (OAuth); the app never sees the password, and its access and refresh tokens are kept in the system keyring. The app is registered with Google once by the operator; until Google verifies it, users see an unverified-app warning and the app is limited to 100 users. If the sign-in is revoked or expires, the app asks the operator to sign in again instead of failing silently. Every other service, such as Amazon Photos and Apple iCloud Photos, is a plain folder export that the service's own sync app picks up (the Amazon Photos desktop app, iCloud for Windows). **Why:** Google offers an upload API; Amazon and Apple do not offer one to outside apps. Today's app has no Google Photos or Google sign-in code; its only working cloud backup is Amazon S3. **Outcome:** a Google Photos album, for example one feeding a Google TV screensaver, is updated with Refresh, and every other service still gets the photos through its own sync.

Each album with export settings sends its copies to one target. A frame is not a separate kind of album: any album exported as one folder, the default, can feed one, hand-picked or filter, with or without sub-albums.

| Target                                               | Reaches                                                              |
|------------------------------------------------------|----------------------------------------------------------------------|
| Folder (USB stick, SD card, network share)           | Offline frames, Pix-Star, Frameo import, Raspberry Pi frame software |
| Meural card layout (folders meural1 to meural4)      | Meural Canvas                                                        |
| Google Photos album the app creates and keeps filled | Nest Hub, Google TV, Aura                                            |
| Amazon Photos                                        | No public upload route found: export a folder and upload by hand     |

- File names keep a manual order only on frames that read folders; Google and Amazon displays and Frameo shuffle or sort by date, and Google also leaves out photos it judges poor.

Why one folder is the default: Google and Amazon displays only show cloud albums, which cannot be nested; among frames that read folders, some read subfolders and many read only the top folder or one fixed level. One flat folder works on all of them, and it is how today's albums are copied.

### How albums are stored

| What                                  | Stored as                                                                                                                                                                                                                                                   |
|---------------------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Each album                            | One row in Albums: name, parent, place among its siblings (the existing sort_order), how it gets its photos, saved filter and where it looks, grouping, Write as tags, suggestion filter, Protect, Pin, export settings, sort, tag target                   |
| Hand-picked album members             | One row per photo in AlbumMembers: album number, photo number, position                                                                                                                                                                                     |
| Members and copies of exported albums | AlbumPhotos, as today: one row per photo with its copy path; the existing display_order holds the manual order                                                                                                                                              |
| Filter album members                  | Not stored: worked out when the album opens. An exported filter album keeps AlbumPhotos rows only for the copies it made, so Refresh knows what to add, replace or remove; tags it writes with Write as tags on are kept in PhotoTags with its album number |
| Photo ID                              | A small whole number per photo in PhotoIds, mapped to the first hash of its revision chain, and stored on every revision in UniquePhotos, so every link (album, tag, rating, colour label, flag) finds the current version in one step                      |
| Album history                         | One row per move, rename, conversion and delete, for undo and "previously"                                                                                                                                                                                  |
| Drafts                                | Pending changes in AlbumDrafts, applied in order at Write                                                                                                                                                                                                   |

Measured with 100 albums of 10,000 photos each (1,000,000 rows): today's table shape with long text fingerprints and copy paths takes 426 MB; numbers only take 23 MB; opening a 10,000-photo album takes about 3 ms either way. Hence the photo number and the lean AlbumMembers table. Turning an album's export on or off moves its rows between AlbumMembers and AlbumPhotos at Write.

The app currently has two definitions of the album tables (database_schema.py and database_metadata.py) that do not match; the one that creates databases is database_metadata.py, with display_order and added_timestamp, and the design follows it.

### Which albums a photo is in

**In the app.** The evidence panel of every photo shows an Albums section: every hand-picked album it is in and every filter album it matches, each as its full path (My Homes › Spain › Kitchen renovation), plus its tags. Clicking a path opens that album in a new tab. Filter-album matches are worked out when the panel opens, against cached album rules.

**In the file.** So that every photo eventually carries its groups with it, the write-to-files job also writes album membership, in two forms:

- **Readable by other apps:** a hierarchical keyword under a reserved root, Albums › My Homes › Spain › Kitchen renovation, written to XMP lr:hierarchicalSubject, with each level also in IPTC and XMP keywords. Lightroom, digiKam and others show it as a keyword tree.

- **Exact, for this app:** a private XMP namespace for PyPhotoOrganizer holding the photo ID, the original folder and the album IDs and paths, so a re-import or a rebuilt database can restore memberships exactly. ExifTool writes custom namespaces through a small configuration file shipped with the app.

Hand-picked albums, and filter albums with Write as tags on, are written into files. Other filter-album membership comes from a rule and changes as photos arrive, so it is shown in the app only; turning on Write as tags makes it travel with the file. Renaming or moving an album marks its photos pending, so the next write updates their keywords.

### Videos

Videos are photos to every part of this design: they get a photo ID, ratings, colour labels, flags, tags and albums, and appear in every filter and tree. Writing into the file depends on the format; according to ExifTool's list of supported types:

| Formats                           | ExifTool support | What is written                                                                                                                                                               |
|-----------------------------------|------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| MP4, MOV, M4V, 3GP                | Read and write   | Everything, as XMP inside the file                                                                                                                                            |
| AVI, MKV, WEBM, MTS/M2TS, WMV/ASF | Read only        | Nothing inside the file: kept in the database and in an .xmp sidecar beside the video in the archive (flagged for review later), and written as an .xmp sidecar when exported |

- Writing into a video rewrites the whole file, so the time grows with its size; videos always go to the batch write job, and the immediate write after Apply counts megabytes, not files.

- The video content hash the app already uses is based on the picture, so it still recognises the video after its metadata changes.

### Existing albums after migration

The album design only adds columns, so a database from today's app keeps working and its albums carry on as they are.

- **Every existing album becomes a hand-picked album with export settings:** its copy folder becomes the export folder, with archive names, and its members and sync deletions setting are unchanged.

- **Import sub-albums appear as children** of their parent album in the tree, because they already point to it through the existing parent link; they stay as they are, but import no longer makes new ones: a folder-tree filter album replaces them (see Folder trees at import).

- **One-time fill:** the migration tool fills the photo ID on every existing album member from its file hash, so the links follow later edits.

- **Long names into a tree:** an optional action splits albums named like "My Homes - Spain - Kitchen renovation" at the separator into albums (My Homes › Spain › Kitchen renovation), previewed as a draft before Write. The export folders on disk are not moved unless the operator asks.

- **Old database untouched:** the migration tool only reads the old database, which stays as it was. Today's app keeps working on it; only version 2 opens the new database.

**Open for the migration utility review (must be reviewed in full detail; not every nuance is caught yet).** What to do with today's album copy folders on disk. Today's album copies are snapshots: edits do not reach them, only deletions are passed on (with sync deletions), and deleting a copy by hand never deletes the archive photo; exports are push-only and never read back.

- **Option A, the operator's current leaning:** ignore the old album folders entirely. A photo would only be there and not in the archive through a mistake, and ignoring them keeps migration simple.

- **Option B:** a read-only scan of every album copy folder that reports, per album, five groups: unchanged copies; out-of-date copies (the archive photo was revised later); hand-edited copies (hash differs); stray files the app never made; and members whose copy is missing. Edited copies and strays would come in through the normal import (dedupe links true copies), out-of-date copies are fixed by Refresh, and for missing copies the operator chooses remove from album or keep. Nothing is decided automatically.

Sub-albums made at import by today's app are kept as they are, flat, in migrated archives.

### Folder trees at import

**What it is:** import no longer creates sub-albums from subfolders, and the sub-album setting on source folders is gone for new imports. Instead, when an import brings in a folder tree, it automatically creates one filter album named after the top folder (My Homes), with the saved filter "original folder under My Homes", grouped by original folder and with Write as tags on, so it shows My Homes › Spain › Kitchen and writes that path into the files as keywords (see Imported folder trees become albums, under the import staging area). Sub-albums that today's app already made at import are kept as they are after migration. **Why:** the folder tree is how the operator found photos before; it must exist at once as a browsable album and as searchable keywords, and a filter album stays current as photos arrive, which fixed sub-albums do not. **Outcome:** every imported tree can be browsed and searched the way it was organised on disk, with no extra setting per source folder. **Schema:** the existing SourceDirectories.enable_sub_albums column keeps today's values for migrated source folders and gains no new value.

### Behaving like today's app

Each new behaviour that changes what the operator is used to has a setting that restores today's behaviour, so the new app can be adopted step by step.

| Setting         | New behaviour (default for new databases)                                                                                                                                                                            | Today's behaviour (default after migrating an existing database)                        |
|-----------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|-----------------------------------------------------------------------------------------|
| New albums      | No export settings                                                                                                                                                                                                   | Export settings, with an export folder required                                         |
| Album exports   | Refresh and Rebuild bring copies up to date when pressed                                                                                                                                                             | Snapshots; only deletions passed on                                                     |
| Import approval | Everything goes straight into the archive; doubtful dates, conflicts and likely duplicates flagged for fixing at any time. Review before archive (off by default) holds them back in the import staging area instead | Everything goes straight into the archive, flagged dates listed for correction as today |

The last setting maps to auto_approve_level = 5 (approve every level); the scoring still runs, so the review screen shows the Date Scores for later checking.

### People and places in albums

Person (from the people module, later) and place (GPS area now, place names from the offline lookup) are conditions of the filter bar like any other. There is no separate "people group": a frame of the grandchildren is easiest as a hand-picked album, or as a filter album whose saved filter matches any of several children; a single filter suits rules such as "Sunsets in NH" (tag Sunset, place New Hampshire).

### Schema detail

| Table or column | Detail                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
|-----------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Albums          | New columns membership (hand-picked, filter, none; default hand-picked), filter_id (the saved filter a filter album points to), scope (parent, album, archive; no default, required for filter albums), group_by (JSON, up to three levels), write_tags (always on for hand-picked; default off for filter, on for the folder-tree albums import creates), suggest_filter_id, is_protected, is_pinned, sort_json (two or three fields), tag_mode (album path, custom; default album path), tag_path, export_enabled, export_shape (tree, one folder; default one folder), target_type (folder, Meural, Google Photos), target_ref, copy_name_mode (archive, template; default archive), copy_name_template, cached_count, last_refresh, last_rebuild. Existing columns keep their meaning: parent_id the parent, sort_order the place among siblings, storage_location the export folder (empty when export is off) |
| AlbumMembers    | album_id, photo_id, position; key (album_id, photo_id), indexed on photo_id. Members of hand-picked albums without export settings                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| AlbumPhotos     | New columns photo_id and copied_version (the revision that was copied; a newer current revision means the copy is stale). display_order (existing, unused today) holds the manual order; album_file_path keeps its meaning                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| PhotoIds        | photo_id INTEGER key, first_hash unique                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| UniquePhotos    | New column photo_id, indexed, the same on every revision of a photo                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| AlbumHistory    | id, album_id, action (create, rename, move, convert, delete, merge, protect), old_name, new_name, old_parent, new_parent, timestamp                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| AlbumDrafts     | id, draft_id, seq, change_type, album_ref, payload_json, created_timestamp                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| PhotoTags       | New columns, as this is a new table: album_id for tags an album made, origin value "album"                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| ViewerTabs      | id, title, node_ref, filter_json, sort_json, pinned, position                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| SavedQueries    | New column is_system (locked system filters). query_json new keys in_album and sort; later people and people_match (any, all)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |

**Decisions for albums.**

- [x] There is one kind of album: separate events, single-level and tree albums, and internal and external albums are gone.

- [x] Each album gets its photos by hand, by filter or not at all, never both; nothing hand-picked sits inside a filter album; hand-picked albums can hold photos at every level.

- [x] Filter albums point to named saved filters, have their own names, must have where they look chosen, and write tags only with Write as tags on (off by default).

- [x] Hand-picked albums always write tags; tags never create albums by themselves. Import turns each imported folder tree into a filter album grouped by original folder, with Write as tags on; import no longer creates sub-albums, and there is no Freeze action (select the photos and add them to a hand-picked album instead).

- [x] Dragging moves; an album has one parent; reuse goes through saved filters.

- [x] Export is a setting on any album, updated only by Refresh or Rebuild, with one folder (the default) or keep the tree; there is no separate Photo Frames album.

- [x] System filters, the Saved filters window, Protect and Pin are part of version 2.

## Map and locations

### Map view

- A world map in Photo Review and in the web and phone apps, with photos grouped into numbered bubbles that split as the operator zooms in, down to single thumbnails. Clicking a bubble shows its photos in the grid.

- The visible area can become the location part of the current filter, so "this part of the map, 2018–2020, tag Sunset" is one search, savable as a saved filter or a filter album.

- A date slider under the map shows where photos were taken over time.

- Built once as a web page (MapLibre reading self-hosted Protomaps map files; see Map files), shown in the browser, on the phone, and inside the desktop app, as part of the one web UI.

- The server groups photos into grid cells per zoom level in the database and sends only the bubbles, so the map stays fast at any library size.

- Place names (country, region, city) come from an offline lookup (GeoNames data or the reverse_geocoder library). There is no separate Places tree: the map is the way to browse by place.

**Map files.** **What it is:** the map comes from OpenStreetMap data packed into single Protomaps files that the app reads directly, with no map server, account, key or fee. The world map is not bundled with the app: it is downloaded the first time the map is opened, after the app asks with the size (Cancel downloads nothing), and says plainly when the computer is offline (CC-098). It is cut from Protomaps' public daily world build (the newest in its list of builds; ~140 GB, zoom 0 to 15) by range requests, fetching only the tiles wanted: first the whole world to zoom 8 (about 0.57 GB); then, when asked at the closest zoom, one more level for the whole world at a time up to zoom 10 (level 9 about 1.0 GB, level 10 about 2.2 GB), merged into the same file. The map zooms no closer than what is downloaded. A build changes daily, so no single checksum can be pinned: the header and directories must read, every tile must come back with its exact length, and the finished file must open and read again before it is kept; the build used is recorded. A stopped download goes on from where it ended, with the same build while it is still published (CC-099). At the first start the person may also choose countries in more detail (zoom 9 to 10, or 11), from Natural Earth's country list (public domain): each country is cut by its parts' bounding boxes (the USA's lower 48, Alaska and Hawaii; Spain and the Canary Islands), only the tiles touching them, into a map area; the world and the chosen countries download as one resumable job; sizes are estimates read from the build's directory (CC-099); street-level detail is an optional download per region (a few hundred megabytes each, for example New Hampshire, Massachusetts or Andalusia). In version 3 and later the same files sit on the server, which sends phones and browsers only the small pieces for the area on screen, cached on the device; the server can hold the full street-level world, since disk space there is cheap. The map shows "© OpenStreetMap contributors", as the data licence (ODbL) requires, and credits Protomaps. **Why:** hosted providers need a key and limit their free plans to personal use, and Google and Apple need billing accounts and stricter terms; self-hosted files have no licensing cost for an app given to others, and work offline. **Outcome:** a map with no ongoing licensing, a few gigabytes on the laptop, nothing large on the phone, and one set of files for desktop, web and phone.

**Map detail where the photos are.** Street-level regions are not chosen by hand: the app looks at where the operator's photos were taken and downloads street-level detail for those regions once, in the background. When the computer is online, an area without a downloaded region can load detail live from a server that holds the full street-level files (the version 3 server or a hosted copy); this is optional and can be switched off. A Map storage page in Settings lists the downloaded regions with their size, with Remove and Add an area. A full street-level world is about 100 GB, which is why it is not installed by default. Outcome: photos anywhere in the world show on the map at once, and the places the operator has been show every street.

**Light on the computer.** The map stays cheap at any library size. Each photo's position is read once at import into the indexed PhotoGPS table. When the view changes, the map waits until zooming or panning stops (about 0.2 seconds) and then runs one query: photos inside the visible area, grouped into cells for that zoom level, typically tens of milliseconds on 100,000 photos. So 19 quick clicks on + usually cost one or two queries. Results are kept per zoom level and area, so going back is instant. Only the few hundred bubbles in view are drawn. No precomputed cell codes are stored: at this scale the simple query is fast enough and less to build. The place-name lookup runs once per photo at import, in milliseconds, from a local file.

### Placing photos without GPS

Placing photos one by one does not scale, so placement works by group, and the app proposes positions that the operator accepts in batches.

- **Drop a group:** select a day, folder or album and drag it onto one spot.

- **Saved places:** a short list of places used often (NH house, Nerja house, Campton rental); choosing one places the whole selection.

- **Suggestions**, each with a reliability:

| Method                                                                                                    | Reliability               | Example                                           |
|-----------------------------------------------------------------------------------------------------------|---------------------------|---------------------------------------------------|
| Time neighbour: GPS-tagged photos taken shortly before and after, in the same place (see Time neighbours) | High                      | 212 photos within 30 minutes of GPS-tagged photos |
| Location track: phone location history or a GPX file, matched by time                                     | High                      | The position at the moment each photo was taken   |
| Place word in the original folder path, file name or keywords (Nerja, Spain 2019)                         | Area only: town or region | 1,400 photos placed in Nerja, marked town-level   |
| Nothing to go on                                                                                          | None                      | Left without a position                           |

**Where place evidence comes from.** **What it is:** at import the app looks for a location in six places, ranked strongest first: (1) the camera's GPS in the file; (2) GPS in the XMP sidecar; (3) the city, region and country fields in the metadata, used as they are; (4) keywords in the file or its sidecar; (5) the original folder path saved at import (the folders on disk are now date folders only); (6) the file name. The highest one present wins. Words from sources 4 to 6 are checked against the offline place list and give only an area-only place-name label, never coordinates, and only ever as a suggestion for the operator to approve, because words such as Nice or Reading are also ordinary words. If two GPS positions are more than a short distance apart, or a place word clearly contradicts the GPS (a folder saying Stockholm, GPS in Nerja), the photo goes to Needs review with the issue "places disagree"; nothing is overwritten automatically. **Why:** a photo can carry several location clues that do not agree, and a fixed order with a flag for real conflicts avoids both silent guesses and endless review. **Outcome:** every clue is used in order of trust, and only genuine disagreements reach the operator.

- **Precision is recorded with every position:** exact (from the camera), estimated (neighbour or track), area (town or region only), or set by the operator. Estimated and area positions look different on the map, and the filter bar can include or exclude them.

- **Writing into files:** exact, estimated and operator positions are written as GPS coordinates with the other metadata; area-only positions are written only as place names (city, region, country), never as coordinates, so a town-level guess is never passed off as an exact spot.

**Positions set by hand.**

- Only the coordinates are written; the GPS date and time fields are never filled for a hand-set position, because a made-up GPS time would be read as strong date evidence.

- Date scoring ignores GPS date and time on any position whose method is not camera, so placing a photo never changes its Date Score.

- Every position that did not come from the camera records how it was set in the app's private XMP section: assigned by association with another photo (naming that photo), from a location track, a saved place, area only, or set by the operator. A re-import or another library then knows it was assigned by association or by a person, never by the camera or the program, so it is never mistaken for camera GPS or used as an anchor for further suggestions.

- Hand-set positions are not used as anchors for time-neighbour suggestions; suggestions come only from camera GPS and location tracks.

**Time neighbours.** **What it is:** a photo without GPS gets a suggested position when GPS-tagged photos (camera GPS or a location track) were taken both before and after it, each within the time window, and those two positions are within 100 metres of each other; the suggestion is that place, marked estimated. The time window defaults to 2 hours and can be set from 1 hour to 1 day; the distance defaults to 100 metres and can be set from 20 metres to 1 kilometre (below about 20 metres, ordinary GPS error alone would reject photos taken in the same spot). With a GPS photo on one side only, nothing is suggested automatically; it shows only as evidence when the operator places the photo by hand. **Why:** the tight distance is what proves the photographer stayed in one place (a house, a beach, a restaurant), so the time window can be long; if the two positions are far apart the person was moving and any position between them would be a guess. **Outcome:** many more photos get a reliable suggested position, photos taken while travelling are never placed on a guess, and every suggestion still waits for the operator's approval in the location review window.

### Location review window

Suggested positions are never applied without the operator, and are reviewed in their own window, opened from Needs review › Location review or from any group's right-click menu.

- **Left:** suggestion groups (by day or trip), each showing its method, reliability and photo count, most reliable first.

- **Centre:** the map, with the group's known positions as solid pins, the suggested positions as hollow pins, the photos the suggestion was based on, and the location track as a line when one was used.

- **Bottom:** the group's thumbnails, each ticked by default, with its suggested spot and the reason ("14 minutes after IMG_2041, 120 m away").

- **Actions:**

  - **Accept group** or **Accept selected**: positions become approved, with their precision.

  - **Move**: drag a hollow pin to correct it before accepting.

  - **Set to saved place** or **Set area only** for the selection.

  - **Reject**: the suggestion is dropped and not offered again for those photos.

  - **Skip** to the next group.

- **Keys:** A accept, R reject, N next group, so a day of 300 photos is typically "accept 250, drop 50 on Nerja house".

- **Filters:** method, reliability, precision, date range, camera.

### Schema detail

| Table or column                      | Detail                                                                                                                                                                                  |
|--------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| PhotoGPS (added to the design above) | precision (exact, estimated, area, operator), status (suggested, approved, rejected), method (camera, neighbour, track, place name, saved place, drag), reliability, reason, place_name |
| SavedPlaces                          | id, name, latitude, longitude, radius_m                                                                                                                                                 |
| TrackPoints                          | id, source (file or app), timestamp, latitude, longitude, accuracy_m                                                                                                                    |

**Open decisions for locations.**

None. Settled: self-hosted Protomaps map files; time neighbours within 2 hours and 100 metres; the six place sources in their ranked order, with "places disagree" flagged for review; every non-camera position records how it was set. For a later version: a "how it was placed" option in the Location filter (camera, association, track, saved place, area, by hand).

# Version 2 foundations

Version 2 runs on Windows, Mac and Linux desktops, and its database and core code must move unchanged to a home server in version 3. The rules below make that possible without another migration later.

## Paths that work on any machine

Today's app stores archive files as a relative path with forward slashes (relative_path plus storage_type). Many other columns still hold full paths: UniquePhotos.file_name, the archive and delete vault locations in DatabaseMetadata, album storage_location, source folders, logs and history. A Windows path such as D:\Photos\2024\img.jpg means nothing on a Linux server.

| Rule                                | Detail                                                                                                                                                                                                                                                                                |
|-------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Root plus relative path, everywhere | Every stored file location is a root plus a path relative to that root. Roots are each archive disk, each optional video disk, prior revision archive, delete vault, each album's storage folder, each source folder and each export target.                                          |
| Roots stored per machine            | New table StorageRoots (root id, kind, name) and RootLocations (root id, machine id, absolute path). The same database finds the archive at D:\Archive on the Windows desktop and at /srv/photos/archive on the server. A machine with no location for a root asks the operator once. |
| One path format                     | Forward slashes, Unicode NFC, no leading slash, no ... Case is kept as written; duplicate-name checks ignore case, because Windows treats IMG.jpg and img.jpg as one file.                                                                                                            |
| Names safe on both systems          | File and folder names the app creates avoid the characters Windows forbids (\< \> : " \| ? \*), trailing dots and spaces, and reserved names such as CON and NUL. Long paths use Windows long-path support.                                                                           |
| Source paths kept as history        | The full path a file came from is stored exactly as read, in the import record, and is never used to find a file.                                                                                                                                                                     |
| Apostrophes                         | Today's known failure with apostrophes in paths is fixed by always passing paths as query parameters, with tests.                                                                                                                                                                     |
| Existing full-path columns          | Dropped or converted by the migration tool; see tab 2, Changes to existing schema, rows 3 to 6.                                                                                                                                                                                       |

## Core separate from the screens

- Import, hashing, metadata reading and writing, date scoring, conflict checks, queries and album membership live in the Python engine, which contains no screen code. The screens are one web UI in React with TypeScript and reach the engine only through the FastAPI layer, on the desktop and from a server alike (Stack decisions, SD-03 and SD-06).

- A test fails the build if any engine module imports screen code, so the separation cannot erode.

- Long work runs as a background job with a record in the database (type, progress, status, result). A window, a server or a phone can then show progress, and a job resumes after a restart. New table: Jobs.

## Service layer: the API inside the app

**What it is.** Every screen calls only the service layer: ordinary Python functions that take and return plain data. Only the service layer touches the database. A test fails the build if any screen module runs a database query or imports the database library, just as a test fails it if the engine imports screen code. FastAPI puts each service function at a web address in every mode: on a desktop it listens only to that computer; in server mode it serves the network. The screens call those addresses, so local and server mode use the same path, built and tested once. Long work runs as a background job, never inside a request. FastAPI checks every request's inputs and generates TypeScript types from the contracts, so the screens and the engine always agree.

Every service function follows five rules:

1.  **Plain data only:** text, numbers, lists and standard dates, so every result converts straight to JSON.

2.  **Stable IDs, never file paths:** a photo is asked for by its photo ID; images and thumbnails come through their own call, because a remote client cannot read the disk. They always arrive in a format every browser shows (WebP or JPEG, keeping the colour profile so Display P3 photos look right), never as the original file, because browsers cannot show HEIC or TIFF. Each thumbnail's address includes the photo's hash and thumbnail version, so a browser keeps it permanently; phones get smaller thumbnails.

3.  **Pages for big lists:** results come in pages (for example 200 at a time), never 40,000 at once.

4.  **No hidden state:** each call carries everything it needs, so it behaves the same from a screen, a browser or a script.

5.  **Defined error codes:** a function returns a clear error instead of crashing; the codes map onto web error codes in the FastAPI layer.

The first input of every service function is **who is asking**. In version 2 it is always the operator.

**Why.** The app is heading toward a server, a web browser and phones, so it is cheaper to build the API shape now than to retrofit it. Today 13 of the 61 screen files query the database directly (the database selector with 12 queries, the rotate, edit and recovery workers, and Photo Review's query builder), so nothing could reuse them as an API. The screens are web pages, which cannot call Python directly, so even local use goes through HTTP. A local call adds about a millisecond, and on the desktop the Electron wrapper reads thumbnails straight from disk, so grid scrolling never waits on HTTP (Stack decisions, SD-13).

**Outcome.** A server-ready API from day one at almost no cost in speed or build time; the web API exists from version 2, and version 3's MCP server becomes a thin wrapper with no rewrite.

## Local only by default

**What it is.** The default install puts the engine, database, screens and archive on one computer, and the engine listens only to that computer, on a free port chosen when it starts. Server mode is an optional extra. Listening only to the same computer is not enough on its own, because any web page open in the operator's browser can send requests to it. So the engine also makes a random secret key each time it starts and refuses any request without it (the Electron wrapper hands the key to the screens; a plain browser gets it once, when the engine opens the app's page, and keeps it in a cookie no other site can read); refuses any request whose Host header is not its own address, which stops an outside site from disguising itself as local (DNS rebinding); and refuses requests from any other web page's origin.

**Why.** Without these checks, a harmful website the operator happens to visit could tag, move or delete photos through the engine. They cost a few hours now and are hard to add later.

**Outcome.** Nothing outside the app can reach the engine, with no setup and no password (Stack decisions, SD-15).

## Database: SQLite only

**What it is.** Version 2 uses SQLite only, as today. The database layer uses standard SQL only, with no rules, triggers, stored procedures or other database-specific features, so PostgreSQL can be added later if it is ever needed. Because many background jobs write while the operator works, and SQLite allows one writer at a time, three rules are required:

- Write-ahead logging (WAL) is always on, so reading never waits for a write.

- Background jobs save in small batches (about 100 photos per transaction), never in one long write.

- Every connection waits and retries briefly when the database is busy, so a screen waits a moment instead of failing.

**Why.** 100,000 photos is small for SQLite; images and thumbnails stay on disk; family use is mostly viewing. One database means no dual testing and no installer question. Logic kept in the service layer, not in database triggers, stays easy to see, test and change. PostgreSQL becomes worth it only for many separate users or a database on its own machine; database rules and triggers are a later discussion.

**Outcome.** A simple install with no database server, fast enough for a lifetime archive, and a path to PostgreSQL that needs no redesign.

## Security preparation for version 3

**What it is.** Version 2 has no logins: it is one operator at one desktop. Three things are built now so version 3 needs no retrofit:

- **Who is asking** is the first input of every service function (see Service layer).

- **An owner on every photo and album** (owner_id, set to the operator by default), so album sharing in version 3 needs no migration. The sharing table itself waits for version 3.

- **Secrets only in the system keyring:** Google sign-in tokens, cloud storage keys, the email password and any future database login. There is no insecure fallback: if the keyring is not available, the app says so and does not save the secret. Today the cloud settings fall back to storing keys insecurely with only a warning.

**Why.** The operator keeps every secret in the system keyring in all his apps, and the version 3 server will need owners and identities. These three items cost a few hours now and save a painful change later.

**Outcome.** No passwords or keys in files or the database, and every record already knows its owner.

## Change audit

**What it is.** One audit module, with its own service functions, records every change after import through one route, in one fixed format: what changed, which photo or album, the old value, the new value, when, who was asking, and where the change came from. Reading the audit is limited by who is asking. It is always on and is new in version 2; it builds on the ChangeLog described under Ready for remote edits later. Version 2 records everything needed for rollback; the rollback screens and tools are designed but built later.

- **Imports:** an import is one audit entry, the import session with its totals. Every photo record stores the ID of the import session that brought it in (UniquePhotos gets import_session_id). Today the photo record has no import ID; the only link is the per-file import log. Per-file log rows are kept only for files that did not become photos: skipped duplicates, filtered files and errors. The import ID is not written into the image file; the photo ID and the original folder in the file are enough to rebuild.

- **Purge, manual only:** a Purge audit history utility asks for a cutoff date, shows how many entries will go, exports them to a file and only then removes them. Old import logs go through the same utility. Today's optional automatic retention for import logs is removed. A scheduled check only reminds the operator when entries older than a threshold (two years by default) have built up; it never purges by itself. Changes before a purge cutoff can no longer be rolled back. Photos and their history in the database are never touched by a purge.

**Why.** Every change should be traceable and reversible. Rolling automatic retention (keep one year) routinely deletes history and could remove something needed later, so the operator decides when to purge. An import of 50,000 photos should not write 50,000 audit rows when the photo record already says where it came from.

**Outcome.** Who changed what and when is always known, any change since the last purge can be reversed, and nothing disappears silently.

## Metadata tools

| Tool           | Job in version 2                                                                                                                                                                                     |
|----------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Pillow (kept)  | Image work: thumbnails, the pixel-only content hash, the size filter, rotation                                                                                                                       |
| ExifTool (new) | All metadata: reads everything at import (EXIF, IPTC, XMP, maker notes, videos); writes dates, tags, ratings, colour labels, GPS, the original folder and the photo ID without re-encoding the image |
| piexif         | Dropped; ExifTool covers it                                                                                                                                                                          |

- ExifTool runs in stay-open batch mode and is handed files in chunks of a few hundred, so import pays no start-up cost per file. Estimate: 5 to 20 ms per file, to be measured on real files before settling.

- ExifTool is free and its licence allows bundling. The Windows build ships with the app; on Linux the system package is used.

- Today's app reads with Pillow and writes dates with piexif plus a Pillow re-save. No reason is recorded; Pillow was already needed for image work and installs with pip.

## Sidecar conflicts at import

At intake the app compares the XMP inside each file with the sidecar beside it, field by field. Today's app reads neither sidecars nor embedded XMP for this, so the whole check is new.

**Resolved automatically**, each recorded with the rule that decided it:

- Filled on one side, blank on the other: take the filled value.

- Same value in another form (capitals or spacing, seconds or a time zone added, rating 0 versus none, a flat versus a nested keyword such as NH and Places › NH): counts as matching; the more detailed form wins.

- One title or caption is the other cut short: take the longer.

- One keyword set contains all of the other: take the larger.

- GPS positions a few metres apart: take the more precise.

- Housekeeping fields written by tools (software name, document IDs, MetadataDate): ignored, never a conflict.

**Everything else** sets one flag on the photo: file and sidecar disagree. There is no per-field conflict table: both versions are already stored, and Photo Review's evidence panel works out the differences when opened. Each side's MetadataDate is shown for information only. It never picks a winner, because it dates the whole record, not the field that changed.

- A disagreement on the date also counts in date scoring, so the photo lands in Problems.

- All rules are fixed comparisons in Python, with no AI. Matches by meaning, such as Nerja versus Nerja, Spain, are left to the operator.

- The checks take microseconds per photo; import time is set by reading files from disk.

- Schema: a sidecar_conflict flag on the photo's import record; decisions go in MetadataResolutions, shared with the metadata merge below.

## Delete vault: purge keeps the record

Today "Permanently Purge Vault" (Archive Maintenance tab) and "Permanently Delete Selected" (Deleted Files dialog) erase the files and their DeletedFiles records. The user guide gives freeing disk space as the reason.

- Version 2 keeps both actions and their double confirmation, but they erase only the file.

- The DeletedFiles record, the photo's record and all import data stay, marked purged with the date and time.

- Schema: DeletedFiles gets purged_timestamp.

## Getting photos in from phones (version 4.5)

Phone import is a version 4.5 feature, not part of version 2; this section records how it will work. In version 2, a sync tool that copies files into a folder is simply more files in a folder: the existing auto-import service watches that folder and imports it like any other. In version 4.5, phone photos arrive through an existing upload app that drops files into a watched Inbox folder on the PC, and the auto-import service imports them following the Review before archive setting like any other import: into the archive with doubtful ones flagged when it is off (the default), or into the import staging area when it is on.

**Recommended route: PhotoSync, from the beginning.** One route covers both the first full transfer and every new photo after it. PhotoSync keeps its own record of what it has sent, so nothing goes twice, and a transfer that stops partway carries on where it left off. It sends the original files untouched over rsync, SFTP or a network share (iPhones cannot run rsync themselves). Uploading from the phone's browser is kept for a few photos at a time, because an iPhone browser upload can convert HEIC to JPEG and may leave out the location (Stack decisions, SD-14).

| Stage               | How the operator sets it up                                                                                                                                                                                                                                                                                                                          |
|---------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| First full transfer | Send **originals**, not edited versions. If the phone uses Optimize iPhone Storage, PhotoSync fetches each original from iCloud as it goes, which is slow but complete. Keep the phone plugged in, on Wi-Fi, with the app open, because iPhones pause background work. Send in batches, by year or month, so a failure only means redoing one batch. |
| From then on        | Turn on automatic transfer of new photos to the same Inbox folder.                                                                                                                                                                                                                                                                                   |
| On the PC           | Point the auto-import service at the Inbox folder. Imports follow the Review before archive setting.                                                                                                                                                                                                                                                 |

**Other routes, and why they are not the default:**

| Route                                       | Limits                                                                                                                                                                                                                                               |
|---------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| iCloud download tool on the PC (icloudpd)   | Sign-ins expire every couple of months and it stops silently; large libraries often fail partway or are throttled                                                                                                                                    |
| iCloud.com download                         | 1,000 photos at a time                                                                                                                                                                                                                               |
| Apple data copy request (privacy.apple.com) | Complete originals for a one-off export, but slow; not a continuous sync                                                                                                                                                                             |
| USB import to a folder                      | Free and reliable, but manual                                                                                                                                                                                                                        |
| Google Photos                               | Only through a Google Takeout bulk export since the 2025 API change; each photo's JSON file is read like a sidecar. Photos stored with Storage saver are recompressed, so they are matched by capture time and camera, with review as the safety net |

**Starting with a USB import, then PhotoSync.** The quickest first transfer is a one-off USB import of the whole phone into a folder, followed by PhotoSync for new photos:

1.  On the iPhone, under Settings › Photos › Transfer to Mac or PC, choose **Keep Originals**. Otherwise USB converts HEIC photos to JPEG, their hashes will not match the originals PhotoSync sends later, and they turn up as look-alike duplicates for review.

2.  Import everything over USB into the Inbox folder.

3.  In PhotoSync, mark all photos already on the phone as transferred, or set it to send only photos newer than the USB import date.

4.  Turn on automatic transfer. If PhotoSync resends some photos anyway, the import's duplicate check recognises them by hash and skips them.

**Photos already imported.** A photo sent again (rotated, re-sent after a reinstall, or coming back through another device) is caught by the normal duplicate checks. A rotation that changes only the orientation flag keeps the same content hash, so it is recognised as the same photo. A rotation or edit that rewrites the pixels changes both hashes; it is then matched by capture time and camera and sent to review as a likely duplicate, never imported automatically.

**Tags added on the phone** (Apple Photos, Samsung Gallery) are kept in the phone's own library, not in the file, so they do not reach the app in version 2.

## Ready for remote edits later

Edits from the phone or web arrive in version 3.5 or 4. Version 2 prepares for them: every change (tag, rating, colour label, date, GPS, album membership) goes through one place in the core code, which also records it in a change log. Remote edits then become entries in that same log, applied on the PC. New table: ChangeLog.

## Similar photos: bursts and near-duplicates

Today's app finds only exact duplicates: identical files, or identical pixels with different metadata. Ten burst shots are ten slightly different pictures, so it treats them as ten unrelated photos. It already uses the imagehash library for videos, but combines the frame hashes into one SHA-256, so it matches only videos that look identical, not close ones.

Version 2 groups photos that look nearly the same, so the operator can pick the keepers.

- **Perceptual hash.** Each photo gets a perceptual hash (pHash from imagehash, already a dependency), computed from the thumbnail being made anyway and stored as a 64-bit number. It summarises what the picture looks like, so a HEIC photo and its JPEG conversion, or a resized or recompressed copy, get nearly the same value.

- **Grouping.** Photos taken within a short time window of each other, whose hashes differ by no more than a set number of bits, form a similar group. Capture time and camera also link format conversions of the same shot. The time window and the closeness are settings; the time window is 2 minutes as standard for a new library (2 seconds, 10 seconds, 1 minute, 2 minutes or 10 minutes; a library keeps the value it already has).

- **A date with no time of day.** A photo with a date but no time of day (a scan, a copy that lost its time) cannot sit in any time window. It is compared, by look alone, with the photos of the same day, with and without a time, and goes with them only as a near copy: its hash differs by at most 6 bits, or by the How alike setting when that is stricter. It then joins or forms a stack as usual. It is never stacked with a photo of another day. **Why:** an owner's seven near-identical photos of one day, all without a time, were never stacked. **Outcome:** near copies of one day stack; different pictures of that day do not (CC-100).

- **Look-alikes.** Searching from one photo shows, under each look-alike, when it was taken (or "no time"), the camera, the approved place and how alike in words and number ("Nearly identical · 2 of 64"), and a "Why not stacked?" line in plain words: no time of day, taken minutes apart over the time window setting, less alike than the How alike setting, already in another stack, or "you said these are not alike" (a stack correction). The person ticks look-alikes and presses Compare side by side (the compare view on those photos and the one searched from) or Stack these, which puts them in one stack and is written down as the person's correction (SimilarCorrections, add) (CC-100).

- **Stack these anywhere, and the filter bar (CC-102).** Stack these is also on the right-click menu of any grid for two or more photos, and in Compare side by side on a selection; opened from Look-alikes' ticks, leaving that compare without stacking or applying asks "Stack these N photos?" (Stack / Leave them apart). Photos in two different open stacks are refused (CONFLICT) in plain words. The Similar photos window has the filter bar: the stacks listed are those with at least one photo (still in the archive) that the filter finds, and Look-alikes lists only the photos it finds; the photo searched from need not match. A rule means the same as on the grid (the filter engine decides).

- **Whole library.** Find similar also searches the whole library, whatever the dates, so the same photo under a different date (a WhatsApp copy, a print scan, a copy with a wrong date) is found. The time-window grouping finds bursts and format conversions; the whole-library search finds the rest. One "find similar" service function serves both, and the database stays the source of truth.

- **Never automatic.** Exact duplicates are still handled as today. Similar groups are never merged or deleted; they show as stacks, with each photo's closeness and a suggested pick (the sharpest, a plain calculation with no AI).

- **Speed.** A few milliseconds per photo to make the hash, spread over several CPU cores. The search is a NumPy scan over the perceptual hashes: each is 8 bytes, so 500,000 photos take 4 MB and one search takes a few milliseconds, and grouping a 38,000-photo library takes seconds. There is no separate index to keep in step. FAISS is added later, with AI "photos like this" search (Stack decisions, SD-11).

**Two ways to run it:**

| Way           | How it works                                                                                                                                                                                                                                                                                                                                                                              |
|---------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Import option | "Find similar photos after import", on or off. When on, grouping runs as a background job straight after the import finishes, so the import never waits; stacks appear a little later. With Review before archive on, grouping runs during the import instead, over that import's photos and archive photos taken within the time window, so the groups are ready on the approval screen. |
| Utility       | "Find similar photos" in Archive Maintenance, run whenever the operator chooses, over the whole archive, a date range or a selection. It first computes any missing perceptual hashes, like today's backfill button for video content hashes.                                                                                                                                             |

**Culling.** Stacks show in Photo Review: open a stack, compare side by side with zoom locked across the photos, keep or reject with single keys. Rejects go to the delete vault. The view this opens, and the warnings it must show, are set out under Comparing before choosing.

**No AI culling module.** The app is for everyday users, not professional photographers. Stacks with a suggested pick are enough; anyone who wants eyes, smiles and focus judged by AI uses a dedicated culling tool before importing. Those tools write their picks as ratings, flags or colour labels, which the import already reads, so their choices carry over. Culling a stack while photos wait in staging means rejects never reach the archive.

**Schema.** UniquePhotos gets perceptual_hash; new tables SimilarGroups (group, pick, status) and SimilarGroupMembers (group, photo ID, closeness, keep or reject); settings similar_on_import, similar_time_window and similar_threshold.

## Metadata merge: one rule for every set of copies

**What it is.** One shared merge step that settles metadata differences wherever several versions of the same photo meet: identical copies (same pixels) whose EXIF, IPTC or XMP differ, a similar-photo stack (a downsized, recompressed or edited copy), and a file against its sidecar.

**Why.** Copies often disagree: one has no metadata, one has everything, a third has a slightly different date or caption. Keeping one copy must never quietly lose what the others held.

**How it works.**

- **Gaps fill themselves.** A field filled in one copy and blank in the others is taken automatically, by the same fixed rules as sidecar conflicts: same value in another form counts as matching, the longer of a shortened text wins, tags and album memberships are added together so none is lost, a favourite on any copy makes the kept photo a favourite, GPS a few metres apart takes the more precise, housekeeping fields are ignored.

- **Real differences are the operator's.** Fields with two genuinely different values are flagged and shown side by side, one column per copy; the operator picks the value the kept photo takes. Nothing is chosen by MetadataDate.

- **Nothing is lost.** Every copy's metadata, as read at import, stays in the database with its import record, including copies that go to the delete vault.

- **Stack choices.** For a similar stack the operator can keep one (the others go to the delete vault after the merge), keep both linked as original and edited version (the edit shows beside the original and takes its date), or keep both as separate photos.

- **Same component everywhere.** The duplicate group at import, the similar-photo stack and the sidecar conflict review all open the same merge view.

**Every import runs it.** The merge is a fixed step of every import (step 6), always on and never a feature switch: dates are not accepted while other metadata is thrown away. It runs for copies found within one import and for a new copy of a photo already in the archive, whose gaps are filled into the archived photo and whose conflicts are flagged.

**Every field is covered (required).** The metadata merge looks at every field in every copy, not only the ones shown on screen. What happens depends on what the field describes:

- **Written by a person.** Title, caption, tags, people, place, stars, colour label, favourite, photographer, copyright and the like: blanks are filled in, lists are added together, and real differences are the operator's choice.

- **Recorded by the camera.** Date taken, time zone, camera, lens, shutter, aperture, ISO, flash, white balance, serial number, GPS height and the like: filled in between copies of the same picture. For similar photos, the settings of a single shot (shutter, aperture, ISO, focal length, flash, white balance) are never copied from a neighbour, even when they are blank.

- **Came from.** The original folder is never overwritten and never asked about. The kept photo keeps its own original folder, and the original folder of every other copy is added to it, shown as Also found in. All of them can be searched, and all of them are written to the private XMP section of the kept file, so they survive a rebuilt database. A similar photo is its own shot, so it keeps only its own folder; the folder of a deleted similar photo stays with that photo's record.

- **Describing one file.** Pixel size, file size, colour profile, rotation, compression and the embedded small preview belong to the picture they sit in and are never copied, because copying them can turn the kept photo on its side or give it the wrong colours.

- **Private notes.** Camera maker notes and the editing history of other programs are not copied into another file, because they can be damaged by it. They stay on record in the database.

- **Fields the app does not know.** Filled in when blank, as any other field. When the copies differ, the kept photo keeps its own value, the other stays on record, and the list of other details says so.

**Comparing before choosing (required).** Whenever the app asks the operator to choose between copies or similar photos, it must show every one of them first. It never offers to keep one photo while the others are out of sight.

- **Every photo in view.** The Issues box shows a small picture of each photo, lettered A, B, C, and clicking one shows it in the preview. Compare opens all of them side by side. It also opens from the stack badge, the right-click menu, the Copies section and the large preview. More than four photos scroll sideways.

- **Locked zoom.** Zooming or dragging one photo moves all of them together, so the same spot can be checked in each.

- **Details under each photo.** Date taken, place, stars, favourite, tags, caption, albums, camera, size and original folder, in the same order for every photo. Rows that differ are highlighted, and a blank says Blank.

- **Single keys.** Left and right move between photos, K keeps, D sends to the delete vault (Trash), O keeps only this one, I hides the details and Enter finishes. A photo going to the delete vault gets the large red X. The sharpest similar photo, or the largest copy, is marked as a suggestion and never chosen for the operator.

- **Nothing changes until the operator finishes.** Finishing is one action with one Undo, which brings the photos back and restores the kept photo's details.

**What the operator is told before finishing (required).** As soon as one photo is chosen to keep, the view shows what the metadata merge will do to it:

- **Missing in the kept photo.** Every detail that is blank in the kept photo and filled in from another one, with the value and the photo it comes from. Details that no copy has are listed as still blank.

- **Different values.** Each real difference is shown as a choice between the values, with the photo each one comes from. No value is chosen in advance, and the finish button appears only when every choice is made.

- **Came from.** The original folder of the kept photo and every folder added from the other copies.

- **Every other detail.** One line that counts the remaining fields (filled in, staying, blank in every copy, not copied, kept on record), with a list that opens to show each field, its value and what happens to it.

- **A poorer picture.** A warning when the kept photo is smaller or less sharp than one being deleted, with a button to keep the better one instead.

- **What is deleted.** Which photos go to the delete vault, that they can be brought back, and that all their details stay on record.

**Copies and similar photos differ in one rule.** Copies of the same picture share one moment, so a different date or camera is a real difference to settle. Similar photos are separate shots, so each keeps its own date, time and camera details, and a blank date, time or camera model is filled in from a neighbour; a date filled in this way is marked as coming from another photo.

**Keeping more than one.** Each kept photo keeps its own details, and only blanks are filled in from the photos being deleted. Keeping all of them changes nothing and stops the group being flagged again. When two copies are kept, the operator can link them as original and edited version.

**Settling duplicates together (required).** The Duplicates list splits the groups in two: groups with nothing to choose, and groups that need the operator. One button settles all the ticked groups of the first kind.

- **What counts as nothing to choose.** The copies are the same picture under the Duplicate rules below, every difference is a blank or a list that can be added together, and the kept copy is not smaller than any copy being deleted. If one detail has two different values, the group needs the operator, unless a rule below settles it.

- **Never for similar photos.** Similar photos are separate shots, so they are only ever settled one group at a time, in the compare view or, for photos waiting for approval, on the approval screen with every photo of the group in view.

- **Shown before it runs.** Every group shows the kept copy, the copies going to the delete vault with the red X, and what will be filled in. A summary gives the totals: photos kept, blanks filled in, original folders added and copies deleted. Any group can be unticked or opened in the compare view first.

- **One Undo.** Settling is one action. Undo brings back every copy and every detail. It never runs by itself at import.

**Duplicate rules (required).** A Rules button on the Duplicates and Similar photos lists opens the rules. The counts in the lists change at once, and nothing is settled until the operator presses the button. Back to the standard rules resets them.

- **Always on, not adjustable.** The same file (same SHA-256) and the same pixels (same content hash) are always duplicates, whatever the file name, folder or metadata.

- **What counts as the same picture.** Three steps, set by how close the perceptual hashes are. Exact: only the size or the file type is different. Normal (standard): also copies saved again at a lower quality. Loose: also small crops and colour changes; these always need the operator and are never settled together. The copies must also have the same capture time, or one of them must have none. The hash distances behind the steps are to be set by testing on real photos.

- **Which copy to keep.** The largest picture always comes first, so a smaller copy is never kept by rule. When the sizes are equal, the operator sets the order of: best quality file, camera-written date, most details, preferred folder. The preferred folder is chosen from the original folders. The list says which rule decided.

- **When details are different.** Stars: ask, or keep the highest. Captions: ask, or keep the longest. The standard is to ask. Dates and places that differ always need the operator.

- **Similar photos.** Shots taken within 2 seconds, 10 seconds, 1 minute, 2 minutes (standard) or 10 minutes are grouped (similar_time_window). Similar photos are never settled together.

**Outcome.** Whichever copy survives carries the best of every copy's metadata, and the operator decides only the true conflicts.

**Schema.** New table MetadataResolutions (photo ID, field, value taken, source copy or sidecar, rule or operator), replacing the sidecar-only SidecarResolutions; SimilarGroupMembers' decision gains the value "linked edit".

## Edits saved as instructions

**What it is.** Every edit is saved as a list of instructions and never written into the archive file, the way Picasa worked: Quick Fix, red-eye, straighten, crop, brightness, contrast, saturation, Auto Enhance and Underwater fix. The instructions are kept in the database and in the photo's private XMP section, so they survive even if the database is lost. When an edit is made or undone, the app applies the instructions to the original and rebuilds the small and medium thumbnails; the full-size view is drawn from the original plus the instructions each time it opens; export produces the edited version. Undo and Revert to original simply remove instructions. This replaces today's Edit dialog, which rewrites the archive file and moves the original to the prior revision archive.

**Quick edits**, each one click or one key on the preview and on a selection in the grid, with Undo always available:

- **The edit view.** E opens the photo large with all tools in one panel. It lists every change by name, each with its own remove button, and has Undo, Redo, Back to the original, and Edited, Original or Side by side. Changes are saved as they are made, so there is no Save button. Crop shapes: free, as taken, square, 4:3, 3:2, 7:5 and 16:9, wide or tall. Keys: Q Quick Fix, C crop, R turn, S straighten, B original, Ctrl+Z undo, Esc done.

- **Live preview.** While a slider moves, the engine draws a screen-sized preview about every 150 ms, and once more when the slider is let go; only the newest request counts, and there is no refresh button. Expected delay: 30 to 80 ms on the desktop and 50 to 150 ms from a laptop to a home server (estimates, timed in the first weeks of the build). If it lags, the screen draws a rough version of the simple sliders while dragging and the exact preview replaces it a moment later, so the edit maths is still written only once (Stack decisions, SD-12).

<!-- -->

- **Quick Fix:** auto levels, contrast and colour together, like Picasa's I'm Feeling Lucky. Today's Auto Enhance sits inside the Edit dialog (open, click, save) and writes into the file.

- **Red-eye:** finds red eyes automatically; the operator can click any it missed. Aimed at older flash photos and scans.

- **Straighten:** a slider for small tilts that crops away the angled edges, plus an Auto Straighten button that levels a horizon or a crooked scan.

- **Underwater fix:** for scuba photos. It measures each photo's colour cast and estimates the distance to each part of the photo from the image itself (a Sea-thru-style correction with a local depth-estimation model), restoring the reds and oranges that water absorbs. It works on one photo or a whole dive, each photo getting its own correction, since subject distance changes from shot to shot; a depth slider and the colour sliders allow touch-ups. It runs locally, with no Photoshop and no language model doing pixel work. It is part of the core build (module C16).

<!-- -->

- **Underwater fix, where it is.** Key U, and a button wherever the other edit tools are: the grid, the preview, the large view, the edit view and right-click. The button shows for photos the app recognises as underwater; right-click offers it on any photo. On one photo it opens the edit view with the fix on. On several it opens them together.

- **This photo or Whole dive.** A dive is the underwater photos taken with no gap longer than 45 minutes (dive_gap, adjustable); photos taken above water are left out. If the operator selected photos first, the selection is used instead. Whole dive turns the fix on for every photo, each measured by itself, and shows them all at once. The sliders then move all of them, except photos the operator touched up, which keep their own settings. Clicking a photo opens it on its own. Every change to several photos is one Undo.

- **Touch-ups.** Water type: Blue ocean or Green lake, the starting point, suggested from the photo. Depth, 0 to 100, standard 50: how much extra colour things farther away get back. Strength, 0 to 100 percent, standard 100: the whole correction. Warmth and Tint, −100 to 100, standard 0, for a green or blue cast that stays. Brightness, contrast and saturation work on top.

- **Apply these touch-ups to the rest of the dive.** Copies water type, depth, strength, warmth, tint, brightness, contrast and saturation to the other photos of the dive. Each photo keeps its own measurement, crop, straighten and turn. Photos the operator touched up keep theirs, and the app says how many.

- **Reset this photo.** Puts the touch-ups back to what the app worked out, and keeps the fix on. Remove takes the fix off.

- **Show depth map.** Key M. Shows the app's distance estimate in place of the photo, light for near and dark for far, with a scale. It also works side by side with the original.

- **Photos to check.** When the estimate is doubtful, such as mostly open water, the photo is marked Check this one with the reason. Looks right clears the mark.

- **Depth model.** Depth Anything V2 Small is the first choice: about 100 MB, Apache 2.0 licence, and it runs on the processor without a graphics card. The correction itself has to be tuned and tested on real dive photos, with and without a strobe.

- **Depth model download.** The depth model is an optional download, fetched with a progress bar the first time the fix is used, so the installer stays small. Only freely licensed models are used: the Base and Large versions of Depth Anything V2 are non-commercial, so they are not. The depth map is worked out once per photo; after that the fix's sliders respond like any other slider.

**Why.** Picasa's quick, non-destructive fixes were fast and safe, and many people still miss them. Underwater colour correction takes the operator about 20 minutes per photo in Photoshop today. Keeping edits as instructions means the archive file is never altered and any edit can be changed or removed later.

**Outcome.** Typical fixes take one click, underwater photos take a quick review instead of 20 minutes, the original is always intact, and every view and export shows the edited photo.

## Utilities window

**What it is.** One Utilities window holds every standalone utility: a list down the left, grouped as Import, Archive maintenance, Dates and places, and Export and backup; the selected utility opens on the right with its Run now and Schedule buttons. It uses the same layout, colours, controls and keys as Photo Review and its preview window.

**Why.** Utilities are scattered today, and tabs get crowded past about seven; one window can keep growing.

**Outcome.** One place to find, run and schedule every utility, and it feels like the same app.

## Features page: switch optional features on or off

Today's app has on/off settings (content hashing, video content hashing, metadata upgrades), but they change only what the import does; every window looks the same either way. Version 2 adds a Features page so an everyday user can keep the screens simple.

- **One switch per optional feature.** Turning a feature off hides everything that belongs to it, in every window: its menu items, toolbar buttons, sidebar sections, filters, badges and utilities. Turning it on brings it all back.

- **Hiding never deletes.** The feature's data stays in the database, untouched, and is there again when the feature is switched back on.

- **Background work follows the switch.** A feature that is off does no work of its own; for example, with Similar photos off, no grouping runs after import.

- **Saved filters keep working.** A saved filter that uses a hidden feature's condition still runs; the condition shows with a note that its feature is off.

- **Fits the never-disabled rule.** Controls are hidden with their feature, never shown greyed out.

| Feature                   | What it hides when off                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
|---------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Similar photos            | Stacks and their badges, the import option, the Find similar photos utility                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| Map and locations         | The map view, place filters, the location review window, GPS placement                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| Holidays                  | Holiday filters and holiday groupings                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| Ratings and colour labels | Star and colour controls and their filters                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| Tags                      | The tag tree, tag filters and tag editing                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| Review before archive     | Off by default. The review step: when off, every import goes straight into the archive (auto_approve_level = 5, as in Behaving like today's app); dates are still scored and problem dates still listed for correction, and the Needs review section stays visible, because doubtful dates, places that disagree, file and sidecar conflicts and location review apply either way; only the staging and approval items are hidden. When on, every import first lands in the import staging area; each import can change the setting for itself |
| Date-based file names     | On by default. When off: archive files keep their original names, a date fix only moves the file. The Rename archive files utility stays available either way                                                                                                                                                                                                                                                                                                                                                                                  |

**Defaults.** Every feature except Review before archive is on by default, for a new install and after migration; the operator turns off what they do not use. Feature switches control only what is shown. Behaviour settings, such as imports straight into the archive, still start at today's behaviour after migration.

**No switch.** Utilities that sit in a menu and add nothing to everyday screens, such as export and check-out, are always available. Always on, because the app depends on them: import, duplicate detection, date review and approval, the archive, albums, the delete vault, the sidecar conflict check and the metadata merge.

**Schema.** DatabaseMetadata gets enabled_features, a JSON list of the features switched on.

## Open decisions

None. Settled: a clean version 2 schema with a migration tool; the date writer switched to ExifTool; simple stack review with no AI culling; all features on by default.

## Planned for version 3 and later

These are decided now so that version 2 is built ready for them; none is built in version 2.

- **Album sharing (version 3).** **What it is:** every photo and album has an owner; the operator gives a person access to an album, view only or allowed to add, and they see only those photos. Sharing a filter album shares whatever matches it in future (handy for Grandkids, risky for a broad filter); a hand-picked album gives tight control. **Why:** family members, such as the operator's daughter, should see chosen albums and nothing else. **Outcome:** sharing by album, filtered by who is asking in the service layer.

- **Security through Cloudflare (version 3).** **What it is:** Cloudflare Tunnel means the server opens no ports; Cloudflare Access asks people to log in at the edge (Google login or an emailed code), so strangers never reach the app. Cloudflare passes a signed identity token; the app checks the signature and uses it as who is asking. There is no password system in the app, and the database is never exposed: only the service layer on the same machine talks to it. **Why:** the operator protects all his apps with Cloudflare and fights attackers outside the server, not at the database. **Outcome:** denial of service and scanning stop at Cloudflare, with one login and no second password.

- **Claude connection through MCP (version 3).** **What it is:** an MCP server in front of the same service functions as the web API, so Claude tools can search, tag, rate, favourite, build albums and run utilities, with the same security as the web API. **Why:** the service layer already uses plain data, stable IDs, pages, defined errors and who is asking, so it costs little. **Outcome:** Claude can work directly with the archive.

- **AI help on images (version 3).** **What it is:** the app can send a photo to Claude or another vision model, or to a local model for privacy, to suggest captions and keywords, a date or place for old scans, blurry or near-duplicate shots, or search by content (find a bear with no tags). Everything returned is a suggestion the operator approves; nothing is applied silently. Photos leave the machine when a cloud model is used. **Why:** content search and tagging help for untagged photos. **Outcome:** faster tagging and search, always under the operator's control. The core date and merge rules stay free of AI.

- **Rollback screens (later).** The change audit records everything needed; the screens and tools to roll changes back come later.

- **Phones and tablets (version 3 and later).** What it is: the same web screens in a smaller layout, covering view, browse, search, tag and sending photos in. Photos sent in wait in the import staging area, and every decision is made later on the desktop. Why: the heavy, decision-making work stays on the desktop. Outcome: a smaller layout of the same screens, not a second app.

- **Scheduled refresh for Google Photos exports (later).** So a Google Photos album such as the last four years of the operator's daughter keeps itself current for a TV screensaver. In version 2, exports update only when Refresh is pressed.

# Across all steps

**Gaps found in the existing app**

- The live date function ignores filename and folder dates; date_extraction.py, which has them, is only used by tests.

- A fixed 1990 floor marks correctly dated older scans unreliable; the human-review floor should be 1900 and the camera floor about 1995.

- The unreliable-folders setting is stored but never used during import.

- The archive copy does not keep the source's OS dates, so they must be recorded at intake.

- The date writer re-saves the whole JPEG, which recompresses the image and drops XMP, IPTC and colour profiles; the image modifier can drop EXIF entirely when a write fails. Version 2 replaces it with ExifTool, which writes only the date fields and leaves the image and all other metadata untouched.

- The archive change scanner only compares pixels, ignores videos and sidecars, and accepts changes automatically.

- There is no photo export; albums are the only one-way copy out.

## Open decisions for the operator

- [x] **Review/edit window: settled.** Review happens inside Photo Review (One viewer for review), with the evidence panel, the same fix offered for related photos, the No date button, accepted month- and year-only dates, a spot-check queue at a settable rate (1 in 200 by default), and learning from review kept beside the settings.

<!-- -->

- [x] **Check-out and check-in: settled.** **What it is:** check-out is an export that marks photos Checked out and writes each image with its sidecars, either Enriched (approved archive dates and tags written in) or Original (exactly as imported). A returning file goes through the normal import with three additions: it is linked to the photo it was checked out from, even if its hash has changed; an edited picture is kept beside the original as a stack, as original-plus-edited copies already are; and changed tags and dates go through the metadata merge, with conflicts flagged. Review before archive applies here as everywhere: off (the default), returning changes go straight in and anything doubtful is flagged; on, they wait for approval. The archive change scanner's preserve-and-link logic is reused and extended to metadata-only changes, videos and sidecars. **Why:** the app has no photo export today, and a check-in with its own separate approval step would contradict the one import path and the Review before archive switch. **Outcome:** photos can go out to other apps and come back without losing their history, through the same rules as every other import.

<!-- -->

- [x] **Sidecars at import: settled.** **What it is:** sidecar files are added to the file types scanned at import. Each sidecar is matched to its image in place, before anything moves, with its link strength recorded (locked, probable, weak), and stored byte for byte with its parsed fields, including folder-level files such as .picasa.ini. A sidecar that disagrees with its image on many fields is treated as stale and carries no weight either way. Sidecars are not copied into the archive: the database keeps each one, and export recreates it beside its image when needed. One exception, flagged for review later: video formats that cannot hold metadata (AVI, MKV, WEBM, MTS/M2TS, WMV/ASF) get an .xmp sidecar beside the video in the archive, with the same name (2025-07-14-153000.mkv and 2025-07-14-153000.xmp), moved and renamed with it, so their original folder, tags and albums survive even if the database is lost. RAW files are left for a later version. **Why:** today's app ignores sidecars, so dates, tags and edits kept in them are lost at import. **Outcome:** everything a sidecar knows is captured at intake, and the archive holds images only, so nothing can be separated from its photo.

# Changes since 15 December

Decided by the operator from 18 to 20 December 2026 and built in 3.0. Where this section and older text above differ, this section wins. The CC numbers are in v2/CONTRACT_CHANGES.md.

## Dates

- **1 January 1999 to 2012 (CC-063):** a date of 1 January in those years, in the first hour (or with no time), is an unknown date when the file has nothing else from the camera (no make, model, exposure, lens or GPS). With other camera details it is scored as any date. This replaces rule B1's wording.

- **Rule 6, dates that agree (CC-066):** when two or more of the photo's own date fields agree (EXIF, IPTC, XMP, notes file, file name), that date is suggested and the photo waits at most at Quick review. A day is never made up; a year alone is not an agreement.

- **Rule 7, doubts lower the score (CC-081):** a notes file whose date differs never leaves the photo at Quick review; a year or more apart is a Problem. Dates inside the file that disagree lower the score; ten years or more apart is a Problem. Next to an older typed date, every modern date (scanner, program) is only a limit, the copy date.

- **Rule 8, a person's date survives a new import (CC-081):** a date a person gives, corrects or accepts is written with a private marker (XMP-pyphoto DateDecided). At a new import, a marker that still matches the file's dates makes the photo settled. If the dates were changed since, the marker is not used.

- **1 January 1900, first hour (CC-081):** a stand-in from any source, called "Date/time never set", unless a person set it in this app.

- **Date unknown (CC-082):** a person can say Date unknown with "About when?": Before 1900, Old photo (before 1950), or No idea at all. The two eras keep the year 1900; No idea has no date. The photo is settled and never asked about again. At the first start of 3.0, a 1900 date a person gave becomes Old photo (before 1950), once, logged.

- **One meaning of "a date to check" (CC-065, CC-068):** a photo waits only while its newest review row is Pending. Needs a date is the No idea level only. A date decision clears the photo's date questions; Undo puts them back.

- **A limit is never the filed date (CC-084):** a file date that looks like a copy date files the photo undated (0000/00/00); the limit stays as "taken before".

- **File dates (CC-088):** a file's created and modified times are read as a day on this computer's clock, with that date's daylight saving. A file-name date is read as local time (CC-081).

- **Stamped times:** the same clock time on 12 or more files is treated as stamped and ignored for sorting; **decided 24 Dec 2026 (CC-098): it stays in the file** (the library copy keeps its date and time; the source is never changed). A burst is not a stamped time: 12 or more shots on one day from one camera, each with its own sub-second time, keep their time.
- **File dates near the import day (CC-098):** a file date within 2 days of the day the photo was first imported (never the day of a later re-check) is the date the file was copied, so the photo goes to No date (that day is kept only as "taken before").
- **Titles in notes files (CC-098):** a title or caption found only in a sidecar is written into the library copy, never into the source or the sidecar.
- **Cut-off photos:** copied as they are, with the warning "This photo is damaged or cut off…" (core/shared/damage.py).

- **Open:** whether a file date close to the import day should count as No date is not decided.

## Import

- **Folder-tree albums (CC-064, CC-067, CC-069, CC-083):** a source's folders become an album only when "Make an album from its folders" is ticked (off by default). It makes one album, never sub-albums. The album opens as real folders (Folders or List): photos can be moved between its folders and put into them. Tags are the folder paths ("Xmas\|2025"). This replaces "the import automatically creates a filter album" above.

- **Import is one time; watched folders (CC-077):** Import is a one-time import. Watched folders are chosen one by one in Utilities, each with its own album, Copy or Move, and approval choice.

- **Wait for my approval (CC-085):** the new name of Review before archive. Counts are photos; a Live Photo counts once. An import's own smallest file size is used.

- **Tags and marks from files (CC-084, CC-089):** tags, stars, colour labels and favourites are taken from files at import. A field nobody decided is never removed or changed in the file.

- **Damaged files (CC-089):** a file that cannot be read is a problem with a plain reason. A cut-off photo or video is still imported as it is, with a warning. Open: whether to copy cut-off photos with a warning is not finally decided.

- **A damaged file is told on the photo itself (CC-103, 26 Dec 2026):** a photo or video copied as it is although part of its file is damaged (cut off, cannot be shown, or a photo whose details block is broken while the picture is fine: "This photo's details (date, camera) could not be read; the picture itself is fine. It was copied as it is.") carries those words on the photo: a "Damaged file" line in Details, a red mark on its thumbnail and in the large view's strip, and a question in Needs review › **Damaged files** with **Keep it as it is** (stop asking, with Undo) or **Move to Trash** (the usual Trash window). The line and the mark stay after Keep: the file is still damaged. Photos imported before get it at the next start, from their import records; a photo the owner answered is never asked about again. Details are called broken when ExifTool reports its own warning or error about them (never a "[minor]" one); a cut-off picture's words win over broken details. The new question kind is let into older libraries by rebuilding the one table at start, with no new schema version.

- **Files not imported last time (CC-103):** New import never counts as a new photo a file that no import brought in and whose last import did not bring it in. A file that **could not be imported** (an empty file, a file that is not a picture, one that could not be read) reads "3 files not imported last time"; the import passes it by while it is unchanged (the same size), and a file that changed since is looked at as new; Try again in Import history still brings one in. A file the photo filter **skipped** (What to skip, the size rules) reads "49 skipped last time; checked again with your current settings": every import checks it again with the settings of that import and imports it when it passes now. Neither is in the Import button's count. Each source also names its last import's problems: "Last time: 5 problems · Show them" opens that import on its Problems list.

- **iPhone edited copies kept as versions (CC-103):** once the import's last step has kept Apple's edited copy (IMG_E1234 beside IMG_1234) as the photo's edited version, it is never called "not kept": the import's words say "kept as its photo's edited version"; only a copy not kept (the photo waits for approval, or the step failed) reads "used for the edits".

- **Safe to delete the originals (CC-091):** only when every photo is in the archive and nothing was left out.

- **Exported copies (CC-080, CC-084):** every exported copy carries a "birth certificate" (PhotoID, LibraryID, export time). When it comes back, it is known: the same copy, edited elsewhere (offered as a new version), never a new photo.

## Live Photos and video

- **Live Photos (CC-075):** the still and its short movie are one item everywhere (counts, albums, review, Duplicates). Paired by Apple's content identifier, else by name and time.

- **Video (CC-070, CC-075):** videos play in the app. Those the app cannot play are converted while playing, in memory only, by the computer's own ffmpeg. ffmpeg is never bundled.

## Titles

- **Title stored three ways (CC-071, CC-073):** XMP dc:title is the master; saving also writes IPTC ObjectName and Windows XPTitle. At import: XMP Title, IPTC ObjectName, XPTitle, then Headline and XPSubject. A typed title is never replaced.

- **Open:** whether titles found only in notes files should be written into the photo is not decided (Check my library lists them, CC-088).

## Folders, backup and safety

- **One folder chooser (CC-078):** every folder choice shows the full path and asks "Is this the right folder?". System and hidden folders are refused. The folder chosen is the place; no second level is made.

- **Backup asks where (CC-077):** "Where should your backup go?" in place of a missing-folder error.

- **Renamed base folder (CC-083):** "We can't find your folders" finds them from one folder, by a mark file, the files, or the name.

- **Safety copy for each new version (CC-091):** the first time a new build opens the library, the database is copied beside it (newest two kept).

- **A drive of this computer not open yet (CC-102):** a backup folder, or an archive disk being located or checked, under /media/<user>/<label> or /run/media/<user>/<label> that is missing is first opened by its label (lsblk, then udisksctl mount -b <device>, as the person, with no root and no password prompt), then looked at again after a short wait; one try per drive a minute; nothing is ever unmounted. Only then is it reported, naming the drive: "The drive 'Windows-SSD' is not open yet. Open it in Files, then click Back up now again." **Why:** the owner's backup folder on the laptop's Windows partition was reported unreachable, then backed up fine once the partition had been opened. **Outcome:** a local drive no longer looks missing just because nothing has opened it yet.

- **200-change limit at first start:** when more than 200 changes wait to be written into files at the first start, nothing is written until you press Run now (or the schedule runs). Built; not yet covered by a test.

## Check my library, export and rotations

- **Check my library (CC-079, CC-084):** replaces Check the archive. Five checks: files are safe, your changes are in the files, Live Photos are paired, the library is complete, counts agree. Fix it where the app can.

- **Apply rotations (CC-079):** moved under Advanced with a WARNING. Copies are still recognised afterwards.

- **Export (CC-079, CC-080):** always upright for edited copies. New choice "Turn photos upright for old photo frames".

## Albums and other

- Set as album cover (CC-062), Checked out badge (CC-060), last export folder (CC-061), choices kept on this computer (CC-087), Undo for every change (CC-088, CC-090, CC-091).

- **Settings changes are undone like any other change (CC-102):** a change on the Settings pages (General, Import, Map storage, Backup, Advanced) is a step in the app's undo history, named "Shots taken within 10 minutes → 2 minutes"; Ctrl+Z asks first, naming it, and Undo sends the old value back (recorded again in the ChangeLog as a setting change). **Why:** Ctrl+Z skipped the owner's change of "Shots taken within" and took back the change before it. Not yet undoable this way: the file-name pattern, Features, Keys and Holidays.

- **Owners, not People (CC-102):** in 3.0 the people whose photos the archive keeps are called Owners on every screen and in Help (Settings › Owners…, also in the Utilities list); the API keeps its people/person names. "People" is kept for the 4.0 face feature.

- **About PyPhotoOrganizer (CC-102):** Help starts with the version, build date, the library's database and folders on this computer, the licence line and the map credit, and Copy details for reporting a problem (no photo data).

- **Job results (CC-102):** every job's result lists its failures as a list of {id, code, reason} under "failed"; a stored count (the date recheck job wrote "failed": 0) is read as no failures, and never stops the job list. **Why:** that count made every jobs/list_jobs call fail, so the import's progress could not be seen.

## Still open

- **Decided (CC-098, CC-099):** the map is downloaded at first open, the whole world to zoom 8 (about 0.57 GB), with more levels when asked.

- **Open:** should Ctrl+Z on Import and Utilities ask first.
