# Desktop wrapper (C18, bare version)

The Electron app that starts the engine, shows the screens in one native window and stops
the engine again. This is the bare wrapper and first Linux installer from Spec 5 ("a bare
Electron wrapper and a working installer are built in the first weeks").

## Running it

```bash
cd v2/desktop
npm ci                     # once; also fetches the Electron runtime (scripts/install-electron.js)
npm start                  # default database in the app's user-data folder
npm start -- --db /path/to/archive.db --standins all
npm test                   # engine launcher against the real engine + security check + no native menu
npm run check:security     # the security build check on its own
npm run smoke              # opens a hidden window, checks the page and the lock-down, quits
npm run dist               # security + bundle checks, then dist/*.AppImage and dist/*.deb
npm run dist:appimage      # the AppImage only
npm run smoke:packaged     # the packaged app, hidden: see "Installers" below
```

Tooling runs on Node 18. Electron 40 and later download their runtime with an ESM-only
package their own `install.js` cannot load on Node 18; `postinstall` runs
`scripts/install-electron.js`, which does the same download with a dynamic import. On Node 22
it finds the runtime already there and does nothing.

### Options (flag, or environment variable)

| Flag | Environment | Default |
|------|-------------|---------|
| `--db FILE` | `PYPHOTO_DB` | `<user data>/PyPhotoOrganizer.pyphoto.db` (`~/.config/PyPhotoOrganizer/` on Linux, or `$XDG_CONFIG_HOME`), created with `core.db.create_database` if missing |
| `--python PATH` | `PYPHOTO_PYTHON` | the nearest `.venv/bin/python` above `v2/`, else `python3` |
| `--engine-dir DIR` | `PYPHOTO_ENGINE_DIR` | this repository's `v2/`; the installed app uses its frozen engine instead |
| `--engine-exe FILE` | `PYPHOTO_ENGINE_EXE` | packaged: `<resources>/engine/pyphoto-engine`; not packaged: none (Python) |
| `--exiftool-dir DIR` | `PYPHOTO_EXIFTOOL_DIR` | with a frozen engine: the `exiftool` folder beside `engine/` |
| `--screens DIR` | `PYPHOTO_SCREENS` | `v2/screens/dist`, or the frozen engine's `_internal/screens`, when it has an `index.html` |

Which engine runs: `--engine-exe` first; then `--engine-dir`/`--python` (or their variables),
which make even the installed app run a source checkout; then, packaged, the frozen engine in
the app; else this repository's `v2/` with its `.venv`.

The window title always ends with the open database's path. When the database did not exist
yet (first run), it is created in the user-data folder and a notice says where; a screen for
choosing the database is later work.
| `--standins LIST` | `PYPHOTO_DESKTOP_STANDINS` | none (`all` serves every module from its stand-in) |

## How it works

- Start fresh or not at all (`src/startup.js`): before the engine opens anything, the app decides
  which database to open from the pointer file `database-location.json` in its settings folder
  (CC-059) and logs one `start-up:` line naming the case. Only a true first start (no pointer file,
  no default database) or a database named with `--db` / `PYPHOTO_DB` may be made new. When the
  pointer names a database that is not there (a disk not connected, or a move whose two ends are
  both gone), or the pointer file cannot be read (a copy is kept beside it as
  `database-location.json.unreadable-<time>`), no engine starts: a start window
  (`src/placeholder/start.html`) offers Try again, Find it... (the file is checked read only by
  `engine_launcher.py --check-db`: a SQLite file with `user_version` >= 1 and the `DatabaseMetadata`
  table), Start a new, empty library (asked twice, naming the file it keeps; a database already at the
  default place is renamed to `<name>.before-new-<time>` with its `-wal`, `-shm`, `.lock` and `.backup`,
  nothing deleted, and the pointer file is kept as `.before-new-<time>`, so Setup runs on an empty
  library) and Quit. A move whose source is gone but whose target is there just has its
  `move_from` cleared. With `--smoke-test` the start window is not shown: the app exits with code 2.
- `src/engine.js` (plain Node, tested without Electron) runs
  `python python/engine_launcher.py --watch-stdin [--create-db] -- --db <file> --port 0 [...]`
  from `v2/`. With `--create-db` (first start only) the launcher creates the database if it is missing; then runs `python -m api`'s
  `main` in-process, so the output is the engine's one ready line
  `{"event":"ready","url","port","key","launch_url"}`. The wrapper never edits `v2/api` or `core`.
- The window opens `launch_url`, which hands it the key cookie and redirects to `/`. When the
  screens are not built, the engine's `/` only answers JSON, so the window shows a bundled
  placeholder page instead (`src/placeholder/`, served on the app's own `pyphoto-app://` scheme).
- Stopping: the wrapper closes the engine's standard input; the launcher then sends itself
  SIGINT (Ctrl+C), so uvicorn shuts down and `runtime.stop_engine()` runs. SIGINT again after
  5 s, SIGKILL after 10 s. Never SIGTERM: uvicorn re-raises it after shutdown with the default
  action, which ends the process before `stop_engine()`. Because the engine watches its stdin,
  it also stops when the wrapper is killed outright (tested). Only the child the wrapper started
  is ever signalled.
- The engine is stopped when the app quits, the window closes, or the window's renderer
  crashes; if the engine itself stops, the app shows the reason and quits.
- One copy at a time (`src/single.js`): Electron's single-instance lock, kept in the user-data
  folder (so an AppImage, mounted at a new place each launch, is covered too). A second launch
  restores and focuses the first window and quits before it starts an engine.
- One engine per library (`v2/api/library_lock.py`): before it opens the database, the engine
  takes an exclusive OS lock on `<database>.lock` (flock; LockFile on Windows), writes its pid,
  host and start time there, and holds it until it ends; the OS drops it on a crash. Another
  engine on the same library, however it was started, exits with code 3 and the plain words
  "PyPhotoOrganizer is already open on this library. ..." which the window shows alone. A lock
  file whose holder has gone is simply locked again; it is never deleted.

## Security (locked down, with a build check)

`src/security.js` holds the one set of `webPreferences` (contextIsolation on, nodeIntegration
off everywhere, sandbox on, webSecurity on, no webview, no insecure content), the address rule
(navigation, redirects and every request only to the engine's `http://127.0.0.1:<port>` origin
and the placeholder's own files; new windows opened by a page and webviews refused; all
permission requests refused except full screen for the engine's own pages, so a playing video's
Full screen button works, CC-070) and the Electron fuses for the packaged app (no `ELECTRON_RUN_AS_NODE`, no
`NODE_OPTIONS`, no inspector flags, asar only with integrity check, no extra file:// rights).
The preload exposes exactly seven functions, `window.pyphotoDesktop.pickFolder({title,
defaultPath})`, `showLogFolder()`, `showPickedFolder(folder)` (Export's Show folder; the
main process opens only a folder the picker returned this session, and only if it is still a
folder) and `openPhotoFile({photoId, which, how})` (Open original, Show original in folder,
Open archive copy, Show archive copy in folder, CC-056: the page names the photo and never a
path; the main process asks the engine (`archive/get_photo_files`) for the path, checks it is
an existing regular file and, for the archive copy, that its real path lies inside its disk
folder, then opens it read only with the system viewer or file manager; `src/photofiles.js`)
and `showLastExportFolder()` (Export's "Show folder" for the last export, in any session, CC-061:
the page passes nothing; the main process asks the engine (`checkout/get_last_export`) where the
newest export went and opens it only if that is an existing folder now), and `startChoice(action)`
(the start window's buttons: one word from a fixed list, answered only for the start window's own
page `pyphoto-app://placeholder/start.html`), and `openPhotoWindow(photoId)` (Open in its own
window, CC-070: the page names one photo; the main process makes the address itself,
`<engine origin>/?photo=<id>` (`security.photoWindowUrl`), and opens a second window with the same
locked-down settings, one per photo; they close with the main window).

`scripts/check-security.js` fails if any of these change; it runs in `npm test` and before
every `npm run dist`.

## Menu bar

One menu bar (D-41): the page's (Import, Review, Albums, Settings, Help). The window has no menu
of its own on Linux and Windows (`Menu.setApplicationMenu(null)`, `autoHideMenuBar`); a Mac keeps
its app menu with Quit and the standard Edit roles (`src/menu.js`). The page handles every key
(Ctrl+I, Ctrl+Shift+I, Ctrl+, , Ctrl+F, Ctrl+Delete, F1, the single letters); the wrapper keeps only Ctrl+Q
(Quit), plus Ctrl+R (Reload) and F12 (Developer Tools) when not packaged, through the
window's `before-input-event`.

## Log and crash dumps

The app always keeps `main.log` in its logs folder (`app.getPath('logs')`, on Linux
`~/.config/PyPhotoOrganizer/logs/`; `--log-dir` or `PYPHOTO_LOG_DIR` to change it): every
main-process message, every engine output line, window and helper-process crashes
(`render-process-gone`, `child-process-gone`), uncaught errors and the engine's exit code.
Lines are written straight to disk, so a crash cannot lose them. It rotates at about 5 MB and
keeps three files (`main.log`, `.1`, `.2`; `src/log.js`). A crash of Electron itself also leaves
a minidump in `app.getPath('crashDumps')` (never uploaded). Help › Show log folder opens it.

A stuck or broken window is never silent (`src/watchdog.js`): the page's own errors, the window
stopping and starting to respond, and the window's process going away are logged with its last
eight engine calls. A window stuck for more than 10 s offers "Reload the window" (saved changes
are in the engine, so only a slider still moving is lost).

## Installers (Linux)

```bash
v2/packaging/build-linux.sh            # everything below, then the packaged smoke test
v2/packaging/build-linux.sh --appimage-only --no-smoke
```

Step by step (from `v2/`; the build Python is the repository's `.venv` with the build extra,
`../.venv/bin/python -m pip install -e '.[build]'`, which adds PyInstaller there only):

1. `(cd screens && npm ci && npm run build)`: the screens, `screens/dist`.
2. `../.venv/bin/python packaging/build_engine.py`: PyInstaller (`packaging/pyphoto-engine.spec`,
   one-folder mode for start-up speed) freezes `desktop/python/engine_launcher.py` with `core`,
   `api`, `core/db/schema.sql`, `core/shared/exiftool.config` and the screens into
   `packaging/dist/engine/` (about 130 MB); then fetches Image-ExifTool (pinned version and
   SHA-256 in `build_engine.py`) into `packaging/dist/exiftool/` (about 21 MB).
   `core` and `api` stay plain `.py` files on disk because the engine finds its modules by
   listing folders (`core/*/service.py`, `core/*/jobs.py`).
3. `cd desktop && npm run dist`: electron-builder copies both folders in as `extraResources`
   (`resources/engine`, `resources/exiftool`); `scripts/check-bundle.js` refuses to build without
   them. AppImage about 180 MB, .deb about 145 MB (430 MB installed).
4. `npm run smoke:packaged [APP] [PHOTO_FOLDER]`: runs the AppImage (or any packaged
   `pyphotoorganizer`) hidden with a fresh user-data folder and checks that the engine came from
   the bundle, the ready line parsed, `/api/v1/jobs/list_jobs` answers with the key (403
   without), the screens page loads locked down, the database was created in the user-data
   folder, an import of the photos ran through the bundled ExifTool, and that no engine or
   ExifTool process is left after quitting.

Nothing built is committed: `packaging/dist`, `packaging/build`, `desktop/dist`, `screens/dist`,
`*.AppImage` and `*.deb` are in `.gitignore`.

**ExifTool on Linux: bundled, run by the system perl.** The installer carries the Image-ExifTool
distribution (the `exiftool` script and its `lib/`, licence in its README), so every install
uses the same tested ExifTool version, and most desktops do not have the exiftool package but do
have perl. The wrapper puts `resources/exiftool` first on the engine's `PATH`, which is where
`core/shared/exiftool.py` looks (`shutil.which`). At start it runs `exiftool -ver`; if that fails
(no perl), it uses a system exiftool if there is one, else shows a notice saying to install the
`perl` package (imports and writing photo details do not work until then). The .deb depends on
`perl`.

**ffmpeg: bundled (LGPL build), else the system's (CC-075).** `build_engine.py` fetches the pinned
LGPL static build of ffmpeg for 64-bit Linux from the FFmpeg-Builds project (BtbN; SHA-256 pinned in
`build_engine.py`) and puts only the `ffmpeg` program, its `LICENSE.txt` (LGPL 3) and a `README.txt`
(what it is for, where it came from, where FFmpeg's source is) into `packaging/dist/ffmpeg/`, shipped as
`resources/ffmpeg`. It has no GPL parts: no libx264 or libx265; H.264 is written with OpenH264 (BSD),
sound with ffmpeg's own AAC encoder. About 136 MB unpacked (it compresses in the AppImage). The wrapper
puts `resources/ffmpeg` first on the frozen engine's `PATH`; the engine also looks there itself
(`core/images/_playback.py`, or `PYPHOTO_FFMPEG`). With `--skip-ffmpeg` (or `PYPHOTO_BUILD_SKIP_FFMPEG=1`)
only the note is shipped and the computer's own ffmpeg is used, which converts faster (libx264
ultrafast); with no ffmpeg at all, videos the app cannot play say "Open in my video player". The
daily FFmpeg-Builds releases are kept for a few weeks only: when the pinned URL is gone, pin a newer
`*-linux64-lgpl-8.1.tar.xz` with its checksum, or give a copy with `PYPHOTO_FFMPEG_TARBALL`. The images
module also makes video thumbnails with whichever ffmpeg is on the `PATH`. The frozen engine hands its children the session's own `LD_LIBRARY_PATH`
(`packaging/hooks/rthook_subprocess_env.py`), so the system perl and ffmpeg never load the
bundled libraries.

## What is left (later C18 work)

- **First-run database chooser screen** (today: flag, environment or the default file, with
  the path in the title and a first-run notice).
- **Windows**: PyInstaller must run on Windows (no cross-freezing); bundle the exiftool.org
  Windows build (`exiftool-<ver>_64.zip`, a standalone `exiftool.exe` with its
  `exiftool_files/`) instead of the Perl distribution; `core/shared/exiftool.py` uses
  `libc.so.6` prctl only on Linux, fine. The stop path needs a replacement for SIGINT (the stdin
  watch works). ffmpeg would have to be bundled or downloaded. Antivirus false alarms: sign.
- **macOS**: freeze on macOS per architecture (or universal2); the Perl distribution works with
  the system perl today, but Apple has said scripting runtimes may go, so the
  `ExifTool-<ver>.pkg` content or a bundled perl is safer; sign and notarize both the Electron
  app and every binary in `resources/engine` (hardened runtime, entitlements for the Python
  libraries), or Gatekeeper blocks the engine.
- GitHub Actions release builds on all three systems.
- Signing, the auto-updater, the Docker image for server mode.
- Drag and drop, browser-key clashes, the thumbnail file channel.
- An app icon and `.desktop` details; the default Electron icon is used.
- The installed AppImage/deb's Chromium sandbox depends on the distribution's user-namespace
  policy (Ubuntu 24.04+ AppArmor); electron-builder ships an AppArmor profile in the deb.
