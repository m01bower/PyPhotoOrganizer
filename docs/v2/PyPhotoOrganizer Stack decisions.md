# PyPhotoOrganizer · Stack decisions

What this document is. The record of every technology choice for version 2: the options that were weighed, why the winner won, why the others lost, the downsides accepted, and the outcome. Why: a stack choice is expensive to reverse, so the reasoning is kept where anyone who asks "why not X?" can find the answer. Outcome: each choice can be defended or revisited from the facts, not from memory.

This document records stack decisions only. Feature changes stay in the Enhancement list and the spec.

Status: all entries approved by the operator on 15 December 2026 unless marked otherwise. Updated later on 15 December 2026 after a review with Claude Code: SD-05, SD-07, SD-10 and SD-11 changed, and SD-12 to SD-16 added. All of these were approved by the operator the same day and are written into specs 2 to 6 and the Enhancement list.

## The stack at a glance

| Layer                | Choice                                                                                             |
|----------------------|----------------------------------------------------------------------------------------------------|
| Engine               | Python (Rust held in reserve for proven slow spots)                                                |
| Database             | SQLite                                                                                             |
| Screens              | One web UI: React with TypeScript                                                                  |
| Desktop              | Pure web app first, then a thin Electron wrapper                                                   |
| Network layer        | FastAPI, used in every mode, local included                                                        |
| Delivery             | Frozen engine plus Electron Builder installers (Windows, Mac, Linux); Docker image for server mode |
| Default mode         | Local only: everything on the one computer, reachable only from it                                 |
| Similar-photo search | NumPy scan over the perceptual hash (FAISS later, with AI search)                                  |
| Phone import         | A sync app sends the original files to the server                                                  |
| Local security       | Engine reachable only from its own computer, with a secret key made at each start                  |
| Photos on screen     | Always WebP or JPEG versions made by the engine, never the original file                           |

How the pieces fit: the screens never touch the database or the files. They call the engine's service functions through FastAPI. On a desktop, the engine and FastAPI run on the same machine and listen only to it; in server mode the same engine runs on a server and the screens reach it over the network. The code is the same in both; only the address changes.

## SD-01 · Engine: Python

Decision. The engine (import, hashing, date scoring, thumbnails, ExifTool, edits, the underwater fix and other image models, the service layer) stays in Python.

Options weighed.

| Option             | Strengths                                                                                               | Why it lost                                                                                                   |
|--------------------|---------------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------|
| Python             | Today's app is Python, so date logic and import code carry over; the image and AI world lives in Python | Chosen                                                                                                        |
| TypeScript on Node | One language and one runtime with the screens                                                           | Thinner image and AI tools; heavy work blocks Node's main thread; none of today's code carries over           |
| Go                 | One small, fast program; easy install                                                                   | Thinner image and AI tools; nothing carries over                                                              |
| Rust               | Fastest; memory safe; single program                                                                    | Roughly 1.5 to 2 times longer to build each module; fewer ready-made image and AI parts; nothing carries over |

Why. Python's own share of the work is about a millisecond per photo. The slow parts (reading files, decoding images, hashing, running models) already run in compiled libraries, so another language would save perhaps 10 to 20 percent overall.

Downsides accepted. Python must be packaged with the app (see SD-07). Raw Python loops are slow, so heavy loops use compiled libraries.

Rule. Rust is held in reserve: build in Python, measure on real photos, and rewrite only a part that proves slow, plugged in behind the same function.

Outcome. Today's engine code is reused, and the heaviest work stays in the best-supported ecosystem.

## SD-02 · Database: SQLite

Decision. SQLite stays, carried over from today's app.

Why. No case was made that a change brings enough benefit. In server mode only the server program opens the database; screens send requests, writes are handled one after another, and write-ahead logging means reading never waits. Long jobs commit in batches of about 100 with a busy wait-and-retry, so a tag edit never stalls for more than a moment.

Downsides accepted. Writes are one at a time; that only matters with many people writing at once. Two people changing the same photo is an app rule (last change wins, the change audit keeps both), not a database problem. The database must never be opened over a network share.

Outcome. No migration of the database engine; Postgres stays possible later if many users ever write at once.

## SD-03 · Screens: one web UI

Decision. Every screen is built once, as web pages. PySide6 (Qt) is dropped.

Options weighed.

| Option                                                             | Strengths                                                         | Why it lost                                                                                                                     |
|--------------------------------------------------------------------|-------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------|
| One web UI                                                         | Built once for desktop, browser, tablet and phone                 | Chosen                                                                                                                          |
| PySide6 desktop plus a separate web viewer (the Lightroom pattern) | One language; mature; strong with large grids; direct file access | The hardest screens (grid, filter bar, preview, tagging) are needed on both sides, so they would be built twice and drift apart |
| Flutter                                                            | True native apps on every platform; smooth grids                  | Weak in the browser (draws on a canvas, heavy first load); adds Dart; native phone apps are not wanted                          |

Why. Phones and tablets use the browser, not app-store apps. Their scope is view, browse, tag and push-import (photos pushed into the waiting area, every decision made later on the desktop). Those shared screens are the most complex ones, so one codebase wins even though the phone uses only some of it. Every screen is being redesigned and rewritten anyway, so dropping PySide6 loses little.

Downsides accepted. Today's screens are rewritten, not reused. A second language (TypeScript) sits beside Python.

Outcome. A feature reaches every device by being built once; the phone shows fewer screens in a smaller layout.

## SD-04 · Framework: React with TypeScript

Decision. The screens use React with TypeScript.

Options weighed.

| Option             | Strengths                                                                                                                      | Why it lost                                                                                 |
|--------------------|--------------------------------------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------|
| React + TypeScript | Largest pool of ready-made parts (virtual photo grids, maps, image tools); strongest Claude Code support; safest long-term bet | Chosen                                                                                      |
| Svelte             | Lighter, faster, less code                                                                                                     | Much smaller ecosystem; its latest version changed a lot, so examples are often out of date |
| Vue                | Clean, easy, a solid middle ground                                                                                             | Beats React at nothing that matters here; fewer ready-made parts                            |

Downsides accepted. Libraries change often and need updating (handled by an update bot, see SD-08). A large photo grid must draw only what is on screen (a virtual list).

Outcome. The Claude Design mockups are already web pages, so they turn into real screens almost directly.

## SD-05 · Desktop: pure web first, then a thin Electron wrapper

Decision. The app is built first as a pure web app, served by the local engine and installable as its own window. A thin Electron wrapper is then added for the desktop.

Build order. A bare version of the wrapper and a working installer are built in the first weeks, alongside the pure web app, to prove packaging early (see SD-07). The desktop polish (menus, drag and drop, the native folder picker) lands later.

What the wrapper adds. A native window and menu bar, the computer's own folder picker, drag and drop from the file manager, keys the browser would otherwise take (such as Ctrl+F), and starting and stopping the engine. It is a small program of a few hundred lines. The screens get one small switch: the native folder dialog inside Electron, the engine's own folder picker in a plain browser. No screen is rebuilt.

Options weighed.

| Option            | Strengths                                                                                                              | Why it lost                                                                                                                                                                           |
|-------------------|------------------------------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Electron          | Ships its own Chromium, so it looks and behaves the same on Windows, Mac and Linux; proven by VS Code, Slack and Figma | Chosen as the wrapper                                                                                                                                                                 |
| Tauri             | Small download, low memory                                                                                             | Uses the computer's own browser engine; on Linux that is WebKitGTK, which is slower and lags behind, a risk for large photo grids on the operator's own Linux machine; adds some Rust |
| Pure browser only | Nothing extra to ship or patch                                                                                         | Cannot pick folders on disk, take drag and drop from the file manager, or own browser keys; kept as the first step, not the end state                                                 |

Why. Electron adds no speed: the engine does the heavy work either way and the screens reach it over local HTTP in both cases. It adds only desktop polish, which a world-class desktop app needs.

Downsides accepted. A download of about 150 MB and a few hundred MB of memory. Two runtimes (Node in Electron, plus the Python engine). Electron must be locked down (pages kept away from the system) and patched regularly. Both are set once and automated (SD-08).

Outcome. Server mode and phones work from the first build, and the desktop gets its polish as one small step on top.

## SD-06 · Network layer: FastAPI

Decision. FastAPI is the small web server in front of the engine. Each service function becomes a web address the screens call. It runs in every mode: on a desktop it listens only to that machine; in server mode it serves the network.

Options weighed.

| Option   | Strengths                                                                                                                                                                    | Why it lost                                         |
|----------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|-----------------------------------------------------|
| FastAPI  | Modern Python standard; checks every request's inputs (fits the contract rules); writes the API documentation; generates TypeScript types so screens and engine always agree | Chosen                                              |
| Flask    | Older, simpler                                                                                                                                                               | No input checking or documentation built in         |
| Django   | All-in-one                                                                                                                                                                   | Far more than needed; brings its own database layer |
| Litestar | Similar to FastAPI                                                                                                                                                           | Smaller and less known                              |

Downsides accepted. Largely maintained by one person, though very widely used. Long work (import, rebuilds) must run as background jobs, never inside a request; the job runner already does this.

Outcome. Local and server mode use the same path, so it is built and tested once. This brings the network layer into version 2; the earlier plan had it in version 3.

## SD-07 · Packaging and delivery

Decision.

- The Python engine and ExifTool are frozen into a standalone program, so nobody installs Python.
- Electron Builder makes normal installers: an .exe for Windows, a .dmg for Mac, an AppImage or .deb for Linux.
- Server mode ships as a Docker image.
- GitHub Actions builds every installer on real Windows, Mac and Linux machines for each release, so no Windows or Mac machine is needed locally.
- Large models (the underwater fix's depth model) are an optional download the first time the feature is used, keeping the installer small.
- The default install is local only: engine, database, screens and archive on the one computer, with the engine reachable only from that computer.

Downsides accepted. Packaging Python for three systems is the fiddliest part of the stack, so a working installer is built early, not at the end. On Windows, frozen Python programs sometimes trip antivirus false alarms; code signing mostly fixes this.

Signing. Signing is needed only when the desktop app is handed to other people (costs are in the licensing and cost notes).

- Mac: the Apple Developer membership ($99 a year) covers both parts, code signing and Apple's security check (notarization). Without it, Macs block the app, and Electron's auto-updater does not work on Mac.
- Windows: signing is optional but strongly advised. An unsigned app still installs and updates, but Windows shows a "Windows protected your PC" warning, and antivirus false alarms are more likely.
- Linux: no signing is needed.

Outcome. People install one normal program and run it with no setup.

## SD-08 · Patching and security, automated

Decision. Updates and security settings are automated rather than left to anyone's memory.

- Electron's auto-updater installs new versions quietly in the background.
- An update bot (such as Renovate) opens a change for review whenever Electron or a library has a fix; the operator reviews a diff.
- Electron's security settings are fixed in the app's starting template, and a build check fails if anyone turns them off (an architecture guard, not a policy note).

Outcome. Staying patched is routine. No stack reaches zero maintenance; this makes it a reviewed diff instead of a chore.

## SD-09 · Hashing: SHA-256 kept, partial hash dropped

Decision. The full file hash stays SHA-256. The partial hash (first 16 KB) and its column are dropped from the version 2 schema, and the migration skips them. Each file is read once, and that one read produces the full hash, the content hash, the thumbnail and the perceptual hash.

Options weighed. BLAKE3 is several times faster in software and as safe, but a BLAKE3 hash can never be compared with a SHA-256 hash, so every photo in the existing archive would have to be rehashed. The disk is usually the real limit, so the gain would be small.

Why drop the partial hash. It only skipped reading a file that turned out to be new, and every new file is read in full anyway (copied into the archive, thumbnailed and content-hashed). Finding a hash in the archive was never the slow part: an ordinary database index makes it instant.

Outcome. One hash type across old and new photos, one read per file, and one less rule to explain.

## SD-10 · Import across several cores, politely

Decision. Import runs as a pool of worker processes, one file per worker. Database writes stay in one place, in batches of about 100. The number of workers is set by both cores and free memory, whichever allows fewer, because one worker can need a few hundred MB for a large photo. The import screen offers three speeds, all at low priority so the operator's own work always comes first. Scheduled overnight batches use as much of the machine as they can.

| Speed            | Cores used             | Priority |
|------------------|------------------------|----------|
| Background       | About 25%              | Low      |
| Normal (default) | About 50%              | Low      |
| Full             | All but one            | Low      |
| Overnight batch  | All, memory permitting | Normal   |

An overnight batch runs at normal priority rather than high: with nothing else running, priority does not change its speed, and normal priority keeps the computer usable if someone sits down at it.

Sources. Most sources are SSDs and memory cards, which handle many reads at once well. For a spinning hard drive or a network share, the engine uses fewer workers, because many reads at once make such a drive jump between files and slow it down.

Why. Today's import handles one file at a time on one core. Percentages scale to the machine (leaving two cores free is a lot on a 4-core laptop and very little on a 16-core desktop). Low priority keeps the computer responsive; the cap limits heat, fan noise and battery drain.

Outcome. Roughly 5 to 7 times faster on an 8-core machine, until the disk becomes the limit, without freezing the operator out. This is an estimate: a real batch is timed early in the build.

## SD-11 · Find similar: a NumPy scan over the perceptual hash

Decision. "Find similar" searches the whole library, not only photos taken close together in time, so the same photo under a different date (a WhatsApp copy, a print scan, a copy with a wrong date) is found. The search is a NumPy scan over the perceptual_hash column the spec already adds. There is one "find similar" service function, and the database stays the source of truth.

Status. Approved 15 December 2026: NumPy now, FAISS later.

Options weighed.

| Option     | Strengths                                                                    | Why it lost                                                                                                                                                |
|------------|------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------|
| NumPy scan | Already present; nothing extra to install or keep in step; fast at this size | Chosen                                                                                                                                                     |
| FAISS      | Fast at any size; serves AI "photos like this" search                        | Large dependency for the installers; a second index file beside the database; not needed for 8-byte fingerprints at this size. Added later, with AI search |
| BK-tree    | Tiny and simple                                                              | Rebuilt in memory at each start; no faster than NumPy here                                                                                                 |
| sqlite-vec | Everything inside the one database                                           | Young, not yet version 1.0; speed close to a plain scan                                                                                                    |

Why. Each perceptual hash is 8 bytes. 500,000 photos take 4 MB of memory, and one search scans them in a few milliseconds. Grouping a whole 38,000-photo library compares every pair (about 700 million comparisons), which NumPy does in seconds. AI "photos like this" search uses a different, much larger kind of fingerprint, and that is where FAISS earns its place.

Outcome. The fastest option to build and ship now. Because the search sits behind one service function and reads the same column, adding FAISS later never touches the database or the screens.

## SD-12 · Live edit previews: drawn by the engine, no refresh button

Decision. While a slider moves, the engine draws a screen-sized preview (not the full photo) and sends it to the screen. The screen asks for a new one about every 150 ms while dragging, and once more when the slider is let go. Only the newest request counts; older ones are dropped. There is no refresh button: the picture keeps up by itself. The full-size file is made only when the edit is saved.

Why. There is one set of edit maths, in Python, so the preview and the saved file always agree. Expected delay per preview (estimates, to be timed):

| Where                                    | Delay                            |
|------------------------------------------|----------------------------------|
| Desktop, engine on the same computer     | About 30 to 80 ms, close to live |
| Laptop to the server on the home network | About 50 to 150 ms               |
| Over the internet                        | A few hundred ms                 |

Phones do not edit, so a slow mobile connection never affects editing.

Fallback. If timing shows lag, the browser draws a rough version of the simple sliders (brightness, contrast, saturation, crop) instantly while dragging, and the engine's exact preview replaces it a moment later. The rough version does not have to match exactly, so the edit maths is still written only once.

Underwater fix. The depth map is worked out once per photo, with a progress bar, the first time the photo is opened in the fix (a few seconds). After that its sliders reuse the depth map and respond like any other slider.

Rule. The preview delay is timed in the first weeks of the build, on real photos (C12).

Outcome. Editing feels live on the desktop, with one set of edit maths.

## SD-13 · Thumbnails in the grid

Decision.

- The grid loads only the thumbnails on screen, plus a row or two ahead.
- Each thumbnail's address includes the photo's hash, so the browser keeps it permanently and never downloads it twice.
- On the desktop, Electron reads thumbnails straight from disk through its own file channel, not over local HTTP.
- Server mode uses HTTP/2 (Cloudflare provides it), which sends many thumbnails over one connection.
- Phones get smaller thumbnails (WebP, about 10 KB) to suit their smaller grid cells.

Why. A screen can show 100 or more thumbnails at once. Over plain HTTP the browser fetches only about 6 files at a time from one address. On one computer that is still quick, but over a network every round trip adds delay, and on a slow mobile connection 100 thumbnails of 25 KB each is 2.5 MB.

Outcome. The grid fills quickly on the desktop, scrolling back is instant everywhere, and phones download as little as possible.

## SD-14 · Phone import: a sync app sends the originals

Decision. Phones send photos with a sync app (such as PhotoSync on iPhone). It copies the original files to the server, over rsync, SFTP or a network share, into an import folder. The engine picks them up as an import source with Review first on, so they land in the waiting area, and every decision is made later on the desktop. Uploading from the phone's browser stays for sending a few photos at a time.

Why. A sync app sends the original files untouched: HEIC stays HEIC, and the date, time and location stay inside. A browser upload from an iPhone can turn HEIC into JPEG and may leave out the location, and the date scoring depends on that information. A browser also cannot keep sending in the background, while a sync app sends only the photos it has not sent before.

To check.

- The sync app must be set to send originals, not "most compatible" copies.
- With iCloud's "Optimize iPhone Storage" on, the originals are in iCloud, and the app has to fetch them first.
- iPhones cannot run rsync themselves, so it is always done through an app.
- Test one batch early: compare the date, location and file type before and after.

Outcome. Phone photos arrive as originals, with everything the date scoring needs.

## SD-15 · Local security: a secret key at each start

Decision. The engine listens only to its own computer, on a free port chosen when it starts. On top of that it:

- makes a random secret key each time it starts and refuses any request without it. The Electron wrapper hands the key to the screens. A plain browser gets it once, when the engine opens the app's page, and keeps it in a cookie no other site can read.
- refuses any request whose Host header is not its own address. This stops an outside site from disguising itself as local (DNS rebinding).
- refuses requests that come from any other web page's origin.

Server mode keeps these checks and adds its own sign-in (Cloudflare Access in version 3).

Why. Listening only to the same computer is not enough. Any web page open in the operator's browser can send requests to a program on that computer. Without these checks, a harmful website could tag, move or delete photos through the engine.

Downsides accepted. A few hours of work, and the key has to be passed to the screens at start.

Outcome. Nothing outside the app can reach the engine, with no setup and no password.

## SD-16 · Photos on screen: display versions, never the original

Decision. The engine always sends the screens a version every browser can show: WebP for thumbnails, and WebP or JPEG at screen size for the preview and large view, with a full-size JPEG made on demand when zooming in. The colour profile is kept, so Display P3 photos from iPhones show their real colours. The original file is sent only for export and download.

Why. Chromium, and so Electron and every browser the app runs in, cannot show HEIC (iPhone photos) or TIFF (many scans). Sending display versions also keeps downloads small on phones.

To check. Video playback in Chromium differs by system: HEVC videos from iPhones play on Windows and Mac with hardware support but often not on Linux, and AVI, WMV and older MKV videos do not play at all. In the first weeks, test one video of each kind. A video that does not play may need a playable preview made by the engine, which would add ffmpeg as a dependency.

Outcome. Every photo displays everywhere, whatever its file type.

## Licensing and cost notes

- Free for any use, with only licence notices to keep: Python, React, TypeScript, Electron (with Chromium), FastAPI, SQLite, NumPy, FAISS (later), ONNX Runtime, PyTorch, Pillow, imagehash.
- Depth model for the underwater fix: only freely licensed models are used. In Depth Anything V2, only the Small model is free for any use (Apache 2.0); Base and Large are non-commercial (CC-BY-NC-4.0).
- ExifTool: free under Perl's licence; bundling is fine with its licence text included.
- HEIC reading (libheif, LGPL): fine as a separate library with its notice. HEVC (behind HEIC) and H.264 (video playback in Chromium) are patent-covered; this matters only if the app is ever sold, and needs a legal check then. The same check applies to the Sea-thru method behind the underwater fix.
- Costs only when the desktop app is handed to other people: Mac code signing and notarization $99 a year (one Apple Developer membership covers both); Windows code signing about $10 a month through Microsoft's signing service, or a few hundred dollars a year for a certificate; Linux free. The browser side needs only a normal HTTPS certificate, which is free. Cloudflare Access is free up to 50 users.
