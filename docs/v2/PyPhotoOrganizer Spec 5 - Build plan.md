# 5 · Build plan

How version 2 is built: one architect session freezes the schema and the service contracts, then about eighteen Claude Code sessions build modules side by side, each in its own git worktree, against those contracts. This tab holds the contract style guide and the module breakdown for the operator to review. Nothing here changes the spec; where they differ, tabs 2 and 3 win.

**Status:** the build approach, the contract style guide and the module breakdown (A1, A2, C1 to C15, and the later group L1 to L9 with migration last) were approved by the operator on 13 December 2026. On 14 December 2026 the operator moved Underwater fix from the later group (it was L6) into core, as C16. The other numbers stay as they were. The exact order of the later group is chosen once the core is in daily use. The contracts themselves are written and frozen in phase 1, after the design is complete. On 15 December 2026 the operator approved the version 2 stack, recorded with its reasons in the Stack decisions document: a Python engine, SQLite, one web UI in React with TypeScript, a FastAPI layer in every mode and an Electron wrapper for the desktop, with PySide6 dropped. This adds C17 and C18, and C14, C15 and L2 become React screens.

**Screens.** The screen modules (C14, C15, L2 and L3) build to Spec 7 – Screen design: layout, keys, menu bar and wording as approved on 15 December 2026.

## How the build runs

**What it is.** Four steps:

1.  **Freeze the foundation (phase 1).** The architect session builds the schema from the spec and writes every module's service contract, following the style guide below. The operator reviews both and freezes them.

2.  **Launch the builders.** Each builder session owns one module, works in its own git worktree on the version 2 branch, and builds against the frozen contracts. Until a module it depends on lands, it uses a stand-in: a fake that follows the same contract and returns sample data.

3.  **Integrate in waves.** Finished modules are merged together, and the full test suite runs, including every contract test.

4.  **Change contracts only through the architect.** A builder that needs a contract change logs a request in the contract change log. Only the architect session edits contracts; every builder picks up the change from the log.

**Why.** Eighteen sessions working at once invent eighteen ways to call each other unless the calls are fixed first. One author for every contract gives every module the same feel. The change log worked well on DriveFS, which was built in waves by eight agents.

**Outcome.** Parallel work with no clashes at the seams, a usable app early, and a written record of every contract change.

**Early proof.** In the first weeks, alongside the first usable slice, a bare Electron wrapper and a working installer (C18) are built for Windows, Mac and Linux, and two timings are taken on real photos: an import batch (C1, C2) and the edit preview delay (C12). Why: packaging Python with Electron is the riskiest part of the stack, and the timings settle the speed estimates before more is built on them. Outcome: no late surprise in packaging or speed.

## Contract style guide

**What it is.** The house rules every service contract follows. The architect session writes all contracts against this page in one pass.

**Why.** Every module should look and behave the same to its caller, whether that caller is a screen on the desktop, in a browser or on a phone, or an MCP server later.

**Outcome.** Any developer, or any Claude session, can call any module without learning a new style.

### Where contracts live

- Each module is a package under core/ with one public file, service.py, holding its service functions. Nothing else in the module is imported from outside it.

- Each contract is a function signature with type hints and a docstring stating what it does, why it exists and the outcome, plus its error codes.

- Shared shapes, error codes and the request context live in core/contracts/, owned by the architect.

- Screens never import engine code: they call service functions through the FastAPI layer (C17), with TypeScript types generated from the contracts. Inside the engine, C17 imports only core.\<module\>.service, never module internals and never the database. A test enforces both rules.

### Naming

| Verb                           | Use                             | Example                                |
|--------------------------------|---------------------------------|----------------------------------------|
| get_                          | One item by ID                  | get_photo(ctx, photo_id)               |
| list_                         | Many items, always paged        | list_photos(ctx, filter, page)         |
| find_                         | Search by text or rule          | find_places(ctx, text)                 |
| set_                          | Replace one value               | set_rating(ctx, photo_ids, rating)     |
| add_ / remove_               | Membership                      | add_to_album(ctx, album_id, photo_ids) |
| create_ / update_ / delete_ | Whole objects                   | create_album(ctx, spec)                |
| toggle_                       | Flags that switch on and off    | toggle_favourite(ctx, photo_ids)       |
| start_                        | Long work, returns a job        | start_import(ctx, request)             |
| preview_                      | Show the effect before doing it | preview_purge_audit(ctx, cutoff)       |

- Names are plain English, lower case with underscores, and use the spec's terms (tab 4): album, saved filter, favourite, red X, original folder. The word "mark" is not used.

- Every function takes the request context first, then its own inputs by name.

### Request context

- ctx holds **who is asking** (user_id), a request ID for the audit, and where the call came from (screen, job, import, web, MCP).

- In version 2 user_id is always the operator. Every function filters by it anyway, so version 3 sharing needs no change.

### Data shapes

- Inputs and outputs are plain data: strings, numbers, booleans, lists and dictionaries, with ISO 8601 dates. Each shape is a typed dictionary in core/contracts/shapes.py, so it converts straight to JSON.

- No database rows, file handles or file paths cross a contract. The engine, meaning every module except the screens (C14, C15 and L2) and the Electron wrapper (C18), contains no screen code, because the same engine runs on the desktop and on a server. The screens are one web UI in React with TypeScript, used on the desktop, in a browser, on tablets and on phones, in a layout that adapts to the screen (Stack decisions, SD-03). A test fails the build if an engine module imports screen code. A photo is referred to by photo_id, an album by album_id, a saved filter by filter_id, a job by job_id.

- Shared shapes, defined once:

  - **PhotoSummary:** photo ID, file name, taken date, rating, colour label, favourite, red X, review status and thumbnail version. Used in grids.

  - **PhotoDetail:** the summary plus every date found with its source, Date Score and level, tags, albums, location with how it was set, original folder, import session, edit instructions and copies.

  - **Album:** album ID, name, parent, how it gets its photos, saved filter and where it looks, grouping, export settings, Protect, Pin, owner and photo count.

  - **TakenDate:** value, precision (year, month, day or time), time zone if known, and source.

  - **Page:** items, a cursor for the next page (empty on the last), and the total when it is cheap to count.

  - **JobStatus:** job ID, type, state, progress, result and errors.

- Images and thumbnails come from their own calls, get_thumbnail(ctx, photo_id, size) and get_image(ctx, photo_id). They return the image bytes and type, with edit instructions already applied, always in a format every browser shows (WebP or JPEG, keeping the colour profile), never the original file, because browsers cannot show HEIC or TIFF (Stack decisions, SD-16). A thumbnail's address includes the photo's hash and thumbnail version, so a browser keeps it permanently (SD-13). The live edit preview has its own call, drawn at screen size while a slider moves (SD-12).

### Lists and pages

- Every list_ and find_ call returns a Page, 200 items by default and 1,000 at most, with a cursor for the next page. Nothing returns an unbounded list.

### Changes

- Every change goes through the audit module's one route, with the old value, new value, when, who and source. A module never writes the audit table itself.

- Batch changes take a list of IDs and return how many changed, plus any that failed and why. One bad photo never stops the rest.

- Setting a value it already has is not an error and writes no audit entry.

- Long work is a job: start_ returns a job ID at once, the work runs in the background, and saves happen in batches of about 100 photos.

### Errors

Functions never crash on expected problems. They raise one error type with a code, a plain message and details. Each code maps to a web code in the FastAPI layer (C17):

| Code                | Meaning                                                                       | Web code |
|---------------------|-------------------------------------------------------------------------------|----------|
| NOT_FOUND           | The ID does not exist, or who is asking may not see it                        | 404      |
| INVALID_INPUT       | A missing or wrong input                                                      | 400      |
| CONFLICT            | The change clashes with the current state, such as deleting a protected album | 409      |
| PRECONDITION_FAILED | Something must happen first, such as signing in to Google                     | 412      |
| PERMISSION_DENIED   | Who is asking may not do this                                                 | 403      |
| BUSY                | The database stayed busy after the wait-and-retry                             | 503      |
| EXTERNAL_FAILED     | ExifTool, Google or a disk failed                                             | 502      |
| NOT_AVAILABLE       | The feature is switched off on the Features page                              | 409      |

### Tests

- Every contract has contract tests: given inputs, the expected shape and error codes. Both the real module and its stand-in must pass them.

- Tests use a throwaway SQLite database built from the frozen schema, with sample photos.

### Changing a contract

- A builder logs a request in CONTRACT_CHANGES.md: which function, what change, and why.

- The architect accepts or refuses it, edits the contract and its tests, and adds the change to the log with a date. Every builder reads the log at the start of each work session.

## Module breakdown

**What it is.** Version 2 split into modules, each with one owner, a boundary, what it depends on, and its build group. Core is built first; Later starts only when core is in use.

**Why.** Clear boundaries let sessions work in parallel. The order follows the operator's priorities: import, Photo Review with the preview window, filters and albums first; utilities, exports, the scheduler, the map and migration last.

**Outcome.** A usable app for import, review, filters and albums as early as possible, with the rest landing behind it.

### Phase 1 · architect session

| #  | Module                     | Owns                                                                                                                                                      | Notes                                             |
|-----|----------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------|---------------------------------------------------|
| A1  | Schema                     | Every table, column and index from tabs 2 and 3, SQLite settings (WAL, busy wait), the data access layer                                                  | Built from the spec; frozen before builders start |
| A2  | Contracts and shared parts | core/contracts/ (shapes, errors, request context), every module's service.py signatures, stand-ins, contract tests, the job runner, the audit write route | The one place builders cannot edit                |

### Core · built in parallel after phase 1

| #  | Module                         | Owns                                                                                                                                                                                                                                                                                                                                                                                                        | Depends on                                           |
|-----|--------------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|------------------------------------------------------|
| C1  | Import scan and sidecars       | Steps 1 and 2: folder walk, sidecar pairing (Picasa, Takeout, XMP), ExifTool read, evidence, favourites found at import; the import worker pool and speed choice (Background, Normal, Full, Overnight), with workers set by cores and free memory and fewer for spinning drives and network shares                                                                                                          | A1, A2                                               |
| C2  | Filter, hash and copy groups   | Steps 3 and 4: photo filter, hashing (SHA-256 and content hash from one read of each file; no partial hash), duplicate grouping, import session records, perceptual hash and similar grouping for imports with review on                                                                                                                                                                                    | A1, A2                                               |
| C3  | Date scoring                   | Step 5: Date Score, levels, folder reliability, place evidence ranking                                                                                                                                                                                                                                                                                                                                      | C1 shapes                                            |
| C4  | Copy choice and metadata merge | Steps 6 and 7: kept copy, merge rules, metadata upgrade                                                                                                                                                                                                                                                                                                                                                     | C1, C2                                               |
| C5  | Archive writer                 | Steps 8 and 10: number folders, date-based names, original folder, import ID on the photo, staging when review is on, folder-tree albums at import                                                                                                                                                                                                                                                          | C2, C3, C4, C9                                       |
| C6  | Write to files                 | ExifTool writer: dates, tags, ratings, colour labels, favourite, album keywords, private XMP (photo ID, original folder, edit instructions)                                                                                                                                                                                                                                                                 | A2                                                   |
| C7  | Thumbnails and images          | Thumbnail cache, the thumbnail sizes (smaller ones for phones), full images with edit instructions applied, display versions in WebP or JPEG for every format including HEIC and TIFF, thumbnail addresses that include the hash                                                                                                                                                                            | A2                                                   |
| C8  | Filter bar and saved filters   | Query engine behind every filter condition, saved and system filters, grouping                                                                                                                                                                                                                                                                                                                              | A1, A2                                               |
| C9  | Albums                         | Hand-picked, filter and holder albums, where a filter looks, grouping, tags written by albums, Protect, Pin, album tree editor service                                                                                                                                                                                                                                                                      | C8                                                   |
| C10 | Ratings, tags and flags        | Ratings, colour labels, tags, favourite, red X, Delete marked photos, the selection toggle rule                                                                                                                                                                                                                                                                                                             | A2                                                   |
| C11 | Review                         | Needs review lists, evidence panel data, correct date, batch date dialog, approval when review is on                                                                                                                                                                                                                                                                                                        | C3, C8                                               |
| C12 | Edits                          | Edit instructions, undo and revert, Quick Fix, red-eye, straighten and Auto Straighten, the live edit preview drawn at screen size (its delay timed in the first weeks)                                                                                                                                                                                                                                     | C7                                                   |
| C13 | Change audit                   | Audit reads, import logs, purge with preview and export, the reminder check                                                                                                                                                                                                                                                                                                                                 | A2                                                   |
| C14 | Photo Review screens           | React with TypeScript. Main window: sidebar, tabs, a virtual grid that loads only what is on screen, preview window, evidence panel, keys (F, D, Delete, C, R, Space, 1 to 5 stars, Ctrl + and Ctrl − thumbnail size), built to the Claude Design look, with a smaller layout for tablets and phones                                                                                                        | Service contracts only                               |
| C15 | Import screens                 | React with TypeScript. Import window: sources, settings, the speed choice, progress, import history, staging approval with By date, Similar shots and Copies views                                                                                                                                                                                                                                          | Service contracts only                               |
| C16 | Underwater fix                 | Local depth model (Depth Anything V2 Small, an optional download on first use), per-photo measurement and correction as edit instructions, grouping photos into a dive, the depth map, flagging doubtful photos                                                                                                                                                                                             | C7, C12                                              |
| C17 | FastAPI layer                  | One web address per service function, in every mode; input checks; TypeScript types generated from the contracts; long work started as jobs, never inside a request; local only by default; the secret key made at each start, with Host and origin checks (Stack decisions, SD-15); HTTP/2 and permanent caching for thumbnails in server mode                                                             | A2                                                   |
| C18 | Electron wrapper and packaging | Native window and menu bar, folder picker, drag and drop, browser-key clashes, starting and stopping the engine, the thumbnail file channel, locked-down security settings with a build check, auto-updater; frozen engine with ExifTool, Electron Builder installers for Windows, Mac and Linux, GitHub Actions release builds, the Docker image for server mode, signing when the app is handed to others | C17; a bare version and installer in the first weeks |

### Later · after core is in use

| #  | Module                                      | Owns                                                                                                                                                                                                                                                 |
|-----|---------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| L1  | Album export                                | Refresh and Rebuild, folder, Meural and Google Photos targets, Google sign-in with tokens in the keyring                                                                                                                                             |
| L2  | Utilities window and scheduler              | The Utilities window (React with TypeScript), the background service, schedules, Run now                                                                                                                                                             |
| L3  | Map and locations                           | Map view, placing photos without GPS, location review window                                                                                                                                                                                         |
| L4  | Similar photos                              | Stacks in Photo Review, culling across the archive, the Find similar photos utility, the whole-library search (a NumPy scan over the perceptual hash, finding look-alikes whatever their dates) (similar grouping at import with review on is in C2) |
| L5  | Export and check-out                        | Photo export with sidecars, check-out and check-in                                                                                                                                                                                                   |
| L7  | Several disks and Move into standard layout | Storage roots for archive and video disks, fill limit, the move utility                                                                                                                                                                              |
| L8  | Features page and settings                  | Feature switches, behaving like today's app                                                                                                                                                                                                          |
| L9  | Migration                                   | The migration tool for the existing database, built last; it skips the partial-hash columns                                                                                                                                                          |

### Order of arrival

1.  **Phase 1:** A1 and A2, reviewed and frozen by the operator.

2.  **First usable slice:** C1, C2, C5 and C7 with a basic C14 grid, served through C17, plus the bare C18 wrapper and installer. Real photos go in and can be browsed in the app's own window.

3.  **Core in parallel:** C3, C4, C6, C8 to C13, C16, C17, the full C14 and C15, and the full C18 wrapper. Each builder works against stand-ins until the real module merges.

4.  **Later group:** L1 to L8, in the order the operator picks once core is in daily use.

5.  **Last:** L9, migration.

Nineteen builders cover the core list (C1 to C18) plus one for integration and test fixes; the later modules take the same sessions as core work finishes.

## Before the builders start

- The Claude Design pass (tab 6) sets the look that C14, C15 and L2 build to.

- The schema review by Claude Code happens once the design is complete, as A1.

- The operator reviews this style guide and the module list, and freezes the contracts.
