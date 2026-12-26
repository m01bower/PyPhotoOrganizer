/*
 * The Electron main process (C18, bare wrapper).
 *
 * What: starts the engine (src/engine.js), opens one locked-down window at the engine's launch
 * address (which hands the window the key cookie), with no menu of its own (menu.js), and stops the
 * engine when the app quits, the window crashes or the window closes.
 * Why: the desktop app is the same web UI as a browser, in a native window, with the engine
 * started and stopped for the user (Spec 5, C18; Stack decisions SD-15).
 * Outcome: `npm start -- [--db FILE] [--python PATH] [--standins all] [--engine-dir DIR]`.
 *
 * Arguments (or environment): --db (PYPHOTO_DB), --python (PYPHOTO_PYTHON), --engine-dir
 * (PYPHOTO_ENGINE_DIR), --engine-exe (PYPHOTO_ENGINE_EXE, a frozen engine), --exiftool-dir
 * (PYPHOTO_EXIFTOOL_DIR), --screens (PYPHOTO_SCREENS), --standins (PYPHOTO_DESKTOP_STANDINS),
 * --smoke-test (open hidden, check the page loaded, quit; exit code 0 when it worked),
 * --log-dir (PYPHOTO_LOG_DIR; default the app's logs folder, app.getPath('logs')).
 *
 * Log: every main-process message, every engine output line, window and helper-process
 * crashes, uncaught errors and the engine's exit go to main.log (src/log.js, about 5 MB x 3).
 * Crash dumps (minidumps, never uploaded) go to app.getPath('crashDumps'). Help > Show log
 * folder opens the folder.
 *
 * Start-up (startup.js): before the engine opens anything, the app decides which database to open. A
 * database the pointer file names that is not there, or a pointer file that cannot be read, is never
 * replaced by a new one: a start window (placeholder/start.html, no engine) asks the operator to Try again,
 * Find it..., Start a new, empty library (confirmed twice) or Quit. One log line says which case applied.
 */
'use strict';

const { app, BrowserWindow, Menu, crashReporter, dialog, ipcMain, protocol, session, shell } = require('electron');
const fs = require('fs');
const path = require('path');
const engineLauncher = require('./engine');
const startup = require('./startup');
const { createLog } = require('./log');
const security = require('./security');
const photoFiles = require('./photofiles');
const { appKey, macAppMenu } = require('./menu');
const { recentCalls, hangWatch, HANG_MS } = require('./watchdog');
const { singleInstance } = require('./single');
const { APP_NAME, windowTitle } = require('./title');

const argv = process.argv.slice(app.isPackaged ? 1 : 2);
const isDev = !app.isPackaged;
const smokeTest = argv.includes('--smoke-test');

let engine = null; // the one engine this app started
let engineOrigin = null;
let mainWindow = null;
let startScreen = null; // { window, decision, done, finish } while the start window asks the operator
let found = null; // which engine program this app runs (engine.js resolveEngine)
const START_ACTIONS = ['details', 'try-again', 'find', 'start-new', 'quit'];
let quitting = false;
let exitCode = 0;
const calls = recentCalls(); // the window's last engine calls, for the log when it gets stuck

// The log first, so everything after it is kept, then crash dumps for crashes no log can catch.
const printLine = console.log.bind(console); // the terminal only (development engine output)
const logDir = engineLauncher.argValue(argv, '--log-dir') || process.env.PYPHOTO_LOG_DIR || appLogsPath();
const log = createLog(logDir);
log.captureConsole(console);
for (const stream of [process.stdout, process.stderr]) stream.on('error', () => {}); // no terminal (EPIPE)
crashReporter.start({ uploadToServer: false });
log.write('info', `PyPhotoOrganizer ${app.getVersion()} starting (Electron ${process.versions.electron}, ` +
  `${process.platform} ${process.arch}, ${app.isPackaged ? 'packaged' : 'development'}, pid ${process.pid})`);
process.on('uncaughtException', (error) => {
  log.write('error', 'uncaught exception:', error && error.stack ? error.stack : error);
  if (!smokeTest && app.isReady()) dialog.showErrorBox('PyPhotoOrganizer hit an error', String(error && error.message));
});
process.on('unhandledRejection', (reason) => {
  log.write('error', 'unhandled rejection:', reason && reason.stack ? reason.stack : reason);
});
app.on('child-process-gone', (_event, details) => {
  log.write(details.reason === 'clean-exit' ? 'info' : 'error', 'helper process gone:', details);
});
app.on('render-process-gone', (_event, _contents, details) => {
  log.write('error', 'window process gone:', details);
});

function appLogsPath() {
  try { return app.getPath('logs'); } catch { return path.join(app.getPath('userData'), 'logs'); }
}

app.enableSandbox();
protocol.registerSchemesAsPrivileged([
  { scheme: security.APP_SCHEME, privileges: { standard: true, secure: true } },
]);

// One app per user: a second launch (the AppImage too: the lock lives in the user-data folder,
// not the mounted image) shows the first window and quits before starting any engine.
if (singleInstance(app, () => mainWindow)) {
  app.whenReady().then(start).catch((e) => fatal('PyPhotoOrganizer could not start', e));
} else {
  log.write('info', 'PyPhotoOrganizer is already running; showing its window instead');
}

/** Every web contents: no navigation away, no new windows, no webviews (security.js rules). */
app.on('web-contents-created', (_event, contents) => {
  const guard = (event, url) => {
    if (!security.isAllowedUrl(url, engineOrigin)) {
      event.preventDefault();
      console.warn(`blocked navigation to ${url}`);
    }
  };
  contents.on('will-navigate', guard);
  contents.on('will-redirect', guard);
  contents.on('will-frame-navigate', (event) => {
    if (!security.isAllowedUrl(event.url, engineOrigin)) event.preventDefault();
  });
  contents.on('will-attach-webview', (event) => event.preventDefault());
  contents.setWindowOpenHandler(({ url }) => {
    console.warn(`blocked a new window for ${url}`);
    return { action: 'deny' };
  });
});

/**
 * A stuck or broken window is never silent (watchdog.js): its errors, stops and crashes go to the
 * log with the last engine calls; stuck for HANG_MS, the user may reload it. Saved changes are in
 * the engine, so a reload loses only a slider still moving.
 */
function watchWindow(win) {
  const contents = win.webContents;
  let reloading = false;
  const hang = hangWatch({
    onLongHang: async () => {
      log.write('warn', `the window has not responded for ${HANG_MS / 1000} s; last engine calls: ${calls.words()}`);
      const { response } = await dialog.showMessageBox(win, { type: 'warning', title: 'PyPhotoOrganizer',
        message: 'PyPhotoOrganizer is not responding',
        detail: 'Your saved changes are kept. Reload the window to carry on, or wait a little longer.',
        buttons: ['Reload the window', 'Wait'], defaultId: 0, cancelId: 1 });
      if (response !== 0 || win.isDestroyed()) return;
      log.write('info', 'reloading the stuck window');
      reloading = true;
      contents.forcefullyCrashRenderer(); // a stuck page cannot reload itself
      contents.reload();
    },
  });
  win.on('unresponsive', () => {
    log.write('warn', `the window stopped responding; last engine calls: ${calls.words()}`);
    hang.unresponsive();
  });
  win.on('responsive', () => {
    log.write('info', 'the window responds again');
    hang.responsive();
  });
  win.on('closed', hang.stop);
  contents.on('render-process-gone', (_e, details) => {
    log.write('error', `the window process went away (${details.reason}); last engine calls: ${calls.words()}`);
    if (reloading) reloading = false;
    else fatal('The window stopped unexpectedly', new Error(`${details.reason} (exit ${details.exitCode})`));
  });
  // The page's own errors (a screen that failed to draw) are kept too.
  contents.on('console-message', (event) => {
    if (event.level === 'error') log.write('error', `window: ${String(event.message).slice(0, 2000)}`);
  });
}

function lockSession(ses) {
  // Every permission is refused, except for the engine's own pages: full screen (a video's Full screen button)
  // and the microphone alone for voice typing (CC-092); never the camera.
  ses.setPermissionRequestHandler((_wc, permission, callback, details) =>
    callback(security.isAllowedPermission(permission, details && details.requestingUrl, engineOrigin, details && details.mediaTypes)));
  ses.setPermissionCheckHandler((_wc, permission, requestingOrigin, details) =>
    security.isAllowedPermission(permission, (details && details.requestingUrl) || requestingOrigin, engineOrigin,
      details && details.mediaType ? [details.mediaType] : undefined));
  ses.webRequest.onBeforeRequest((details, callback) => {
    const ok = security.isAllowedRequest(details.url, engineOrigin) ||
      (isDev && details.url.startsWith('devtools://'));
    if (!ok) console.warn(`blocked request to ${details.url}`);
    callback({ cancel: !ok });
  });
  const mine = (url) => engineOrigin && url.startsWith(`${engineOrigin}/api/v1/`);
  ses.webRequest.onCompleted((d) => mine(d.url) && calls.add(d.url, d.statusCode));
  ses.webRequest.onErrorOccurred((d) => mine(d.url) && calls.add(d.url, d.error));
}

async function start() {
  // Packaged: the frozen engine and ExifTool shipped in the app's resources; otherwise the
  // repository's v2/ with its .venv (engine.js resolveEngine).
  found = engineLauncher.resolveEngine(argv, process.env,
    { isPackaged: app.isPackaged, resourcesPath: process.resourcesPath });
  const { screensDir } = found;
  const standins = engineLauncher.argValue(argv, '--standins') || process.env.PYPHOTO_DESKTOP_STANDINS;
  const exiftool = engineLauncher.checkExiftool(found.exiftoolDir);
  if (exiftool.message) console.warn(exiftool.message);
  lockSession(session.defaultSession);
  // The bundled placeholder page, from inside the app (file:// is never used).
  protocol.handle(security.APP_SCHEME, (request) => {
    const found = security.placeholderFile(request.url);
    if (!found) return new Response('not found', { status: 404 });
    return new Response(fs.readFileSync(found.file), {
      headers: { 'content-type': found.type, 'content-security-policy':
        "default-src 'none'; style-src 'unsafe-inline'; script-src 'self'" },
    });
  });
  ipcMain.handle('pyphoto:pick-folder', pickFolder);
  ipcMain.handle('pyphoto:show-log-folder', (event) => {
    if (security.isAllowedUrl(event.senderFrame.url, engineOrigin)) return showLogFolder();
    return undefined;
  });
  ipcMain.handle('pyphoto:show-picked-folder', showPickedFolder);
  ipcMain.handle('pyphoto:open-photo-file', openPhotoFile);
  ipcMain.handle('pyphoto:open-photo-window', openPhotoWindow);
  ipcMain.handle('pyphoto:show-last-export-folder', showLastExportFolder);
  ipcMain.handle('pyphoto:start-choice', startChoice);
  // No native menu: the page's top bar has the tabs; a Mac keeps its app menu (Quit, Edit roles).
  Menu.setApplicationMenu(process.platform === 'darwin' ? Menu.buildFromTemplate(macAppMenu()) : null);

  // Which database, decided before the engine opens anything: start fresh or not at all (startup.js).
  let decision = decide();
  if (smokeTest) console.log(`SMOKE start: ${decision.case} ${decision.path || decision.pointerFile}`);
  if (!startup.starts(decision)) {
    if (smokeTest) {
      console.log('SMOKE start: nothing was made; the start window would ask the operator');
      exitCode = 2;
      app.quit();
      return;
    }
    decision = await askOperator(decision);
    if (!decision) {
      log.write('info', 'start-up: the operator chose Quit');
      app.quit();
      return;
    }
  }
  if (decision.case === 'move-done') startup.clearMoveFrom(decision);
  const dbPath = decision.path;
  const firstRun = decision.createDb && !fs.existsSync(dbPath);
  log.write('info', `engine: ${found.kind} ${found.kind === 'frozen' ? found.exe : found.engineDir}; ` +
    `database: ${dbPath}${firstRun ? ' (new)' : ''}; exiftool: ${exiftool.use ? exiftool.version : 'system'}`);
  if (smokeTest) {
    console.log(`SMOKE engine: ${found.kind} ${found.kind === 'frozen' ? found.exe : found.engineDir}`);
    console.log(`SMOKE exiftool: ${exiftool.use ? `bundled ${exiftool.version}` : 'system'}`);
    console.log(`SMOKE database: ${dbPath}${firstRun ? ' (new)' : ''}`);
  }

  engine = await engineLauncher.startEngine({
    python: found.python, exe: found.kind === 'frozen' ? found.exe : undefined, engineDir: found.engineDir,
    dbPath, dbSource: decision.source, createDb: decision.createDb, standins, screensDir, exiftoolDir: exiftool.use ? found.exiftoolDir : null,
    about: { version: app.getVersion(), buildDate: appBuildDate(), logFolder: logDir },
    onLog: (line) => {
      log.write('engine', line);
      if (isDev) printLine(`[engine] ${line}`);
    },
  });
  engineOrigin = engine.ready.origin;
  log.write('info', `engine ready at ${engineOrigin} (pid ${engine.child.pid})`);
  engine.exited.then(({ code, signal }) => {
    log.write(quitting && code === 0 ? 'info' : 'error', `engine exited: code ${code}, signal ${signal}`);
    const next = quitting ? null : engineLauncher.afterExit({ code, signal },
      engineLauncher.readPointer(app.getPath('userData')));
    if (next) {
      // The operator moved the database (CC-059): start again; the engine finishes the move first.
      // An engine that died instead of asking ('recover') still left the move to finish: start
      // again once, marked so that the next start never does this again by itself.
      log.write('info', next === 'restart' ? 'restarting to move the database'
        : 'the engine stopped while a database move was pending; starting again once to finish it');
      if (next === 'recover') process.env[engineLauncher.RELAUNCHED_ENV] = '1';
      quitting = true;
      const how = engineLauncher.restartApp({ env: process.env, argv: process.argv, pid: process.pid,
        spawn: require('child_process').spawn, relaunch: (o) => app.relaunch(o) });
      log.write('info', `starting again (${how})`);
      app.exit(0);
      return;
    }
    if (!quitting) fatal('The engine stopped unexpectedly', new Error(`exit ${code === null ? signal : code}`));
  });

  mainWindow = new BrowserWindow({
    width: 1400,
    height: 900,
    show: false,
    backgroundColor: '#1e1f22',
    autoHideMenuBar: true,
    title: APP_NAME,
    webPreferences: security.webPreferences(),
  });
  // The title is the app's name; which database is open is in Settings › Archive and disks and in the log.
  mainWindow.on('page-title-updated', (event, pageTitle) => {
    event.preventDefault();
    mainWindow.setTitle(windowTitle(pageTitle));
  });
  mainWindow.once('ready-to-show', () => {
    if (smokeTest) return;
    mainWindow.show();
    const notices = [];
    // A first run goes straight to the Setup screen, which also says where the database goes (CC-059).
    if (exiftool.message) notices.push(exiftool.message);
    if (notices.length) {
      dialog.showMessageBox(mainWindow, { type: exiftool.message && !exiftool.use ? 'warning' : 'info',
        title: 'PyPhotoOrganizer', message: 'ExifTool',
        detail: notices.join('\n\n'), buttons: ['OK'] });
    }
  });
  mainWindow.on('closed', () => {
    mainWindow = null;
    for (const win of photoWindows.values()) if (!win.isDestroyed()) win.close(); // they go with the main window
  });
  if (startScreen) startScreen.window.destroy(); // the main window takes over from the start window
  // With no native menu, the wrapper keeps Ctrl+Q (and in development Reload and Developer Tools).
  mainWindow.webContents.on('before-input-event', (event, input) => {
    const key = appKey(input, isDev);
    if (!key) return;
    event.preventDefault();
    if (key === 'quit') app.quit();
    else if (key === 'reload') mainWindow.webContents.reload();
    else mainWindow.webContents.toggleDevTools();
  });
  watchWindow(mainWindow);

  if (screensDir) {
    await mainWindow.loadURL(engine.ready.launchUrl); // sets the key cookie, then goes to '/'
  } else {
    await mainWindow.loadURL(security.placeholderUrl());
  }

  if (smokeTest) {
    const title = await mainWindow.webContents.executeJavaScript('document.title + " | " + document.body.innerText.slice(0, 60)');
    const locked = await mainWindow.webContents.executeJavaScript(
      'typeof require === "undefined" && typeof process === "undefined" && ' +
      'Object.keys(window.pyphotoDesktop).join(",") === "pickFolder,showLogFolder,showPickedFolder,openPhotoFile,showLastExportFolder,startChoice,openPhotoWindow"');
    console.log(`SMOKE page: ${title}`);
    console.log(`SMOKE title: ${mainWindow.getTitle()}`);
    console.log(`SMOKE locked: ${locked}`);
    const apiOk = await smokeApi(engine.ready);
    const ownWindowOk = await smokeOwnWindow();
    const playOk = await smokePlay();
    exitCode = locked && apiOk && ownWindowOk && playOk ? 0 : 1;
    app.quit();
  }
}

/** The start-up decision now, logged in one line; an unreadable pointer file is copied aside first (kept). */
function decide() {
  const d = startup.decideStart(argv, process.env, app.getPath('userData'));
  log.write('info', startup.startLogLine(d));
  if (d.case === 'unreadable') {
    try {
      d.keptCopy = startup.keepBadPointer(d.pointerFile);
      if (d.keptCopy) log.write('info', `start-up: a copy of the unreadable pointer file is kept at ${d.keptCopy}`);
    } catch (e) {
      log.write('warn', `start-up: could not keep a copy of the unreadable pointer file: ${e.message}`);
    }
  }
  return d;
}

/**
 * The start window: the library's database is not there, or the pointer file cannot be read. No engine
 * runs. Resolves the decision to start with (the operator found it, it came back, or a new library), or
 * null for Quit (or the window closed). The window stays until the main window takes over.
 */
function askOperator(decision) {
  return new Promise((resolve) => {
    const win = new BrowserWindow({
      width: 900,
      height: 760,
      backgroundColor: '#1e1f22',
      autoHideMenuBar: true,
      title: 'PyPhotoOrganizer',
      webPreferences: security.webPreferences(),
    });
    const screen = { window: win, decision, done: false,
      finish: (d) => { if (screen.done) return; screen.done = true; resolve(d); } };
    startScreen = screen;
    win.on('closed', () => {
      screen.finish(null);
      if (startScreen === screen) startScreen = null;
    });
    win.webContents.on('before-input-event', (event, input) => {
      if (appKey(input, isDev) === 'quit') { event.preventDefault(); screen.finish(null); }
    });
    win.loadURL(security.startUrl()).catch((e) => log.write('error', `start window: ${e.message}`));
  });
}

/**
 * The start window's buttons (preload startChoice). Only the start window may ask, with one word from
 * START_ACTIONS. The pointer file changes only here, for the operator's own choice, and what it replaces
 * is kept (startup.js). Resolves { starting: true } or { starting: false, view, message }.
 */
async function startChoice(event, action) {
  if (!startScreen || event.sender !== startScreen.window.webContents || event.senderFrame.url !== security.startUrl()) return null;
  if (!START_ACTIONS.includes(action)) return null;
  const s = startScreen;
  if (s.done) return { starting: true };
  // The confirm names the kept file with the time of the last 'details' (asked just before it is shown).
  if (action === 'details' || !s.freshAt) s.freshAt = new Date();
  const waiting = (message) => ({ starting: false, view: startup.startView(s.decision, s.freshAt), message });
  const startWith = (d) => { s.finish(d); return { starting: true }; };
  if (action === 'details') return waiting('');
  if (action === 'quit') {
    s.finish(null);
    return waiting('Closing…');
  }
  if (action === 'try-again') {
    const again = decide();
    if (startup.starts(again)) return startWith(again);
    s.decision = again;
    return waiting(again.case === 'missing'
      ? "It still isn't there. Check that the disk is connected and switched on, then press Try again."
      : "The note still can't be read. Press Find it… if you know where your database is.");
  }
  if (action === 'find') {
    const near = s.decision.path ? path.dirname(s.decision.path) : app.getPath('home');
    const pick = await dialog.showOpenDialog(s.window, {
      title: "Find your photo library's database",
      defaultPath: fs.existsSync(near) ? near : app.getPath('home'),
      buttonLabel: 'Use this database',
      filters: [{ name: 'PyPhotoOrganizer database', extensions: ['db'] }, { name: 'All files', extensions: ['*'] }],
      properties: ['openFile'],
    });
    if (pick.canceled || pick.filePaths.length === 0) return waiting('');
    const file = pick.filePaths[0];
    const checked = await engineLauncher.checkDatabaseFile(found, file);
    if (!checked.ok) {
      log.write('info', `start-up: the operator picked ${file}, which is not usable: ${checked.problem}`);
      return waiting(`That file can't be used. ${checked.problem}`);
    }
    const kept = startup.pointAt(s.decision.pointerFile, file);
    log.write('info', `start-up: the operator found the database at ${file} (schema ${checked.user_version}); ` +
      `pointer file written${kept ? `, the old one kept at ${kept}` : ''}`);
    const again = decide();
    if (startup.starts(again)) return startWith(again);
    s.decision = again;
    return waiting('That file could not be opened. Try again, or pick another file.');
  }
  // 'start-new', confirmed on the page: a database at the default place is renamed (kept, with its -wal,
  // -shm, .lock and .backup), then the pointer file is set aside (kept), so this is a true first start.
  let keptDb;
  try {
    keptDb = startup.setAsideDefaultDb(s.decision.pointerFile, fs, s.freshAt);
  } catch (e) {
    log.write('warn', `start-up: Start a new library refused: ${e.message}`);
    return waiting(e.message);
  }
  const kept = startup.setAsidePointer(s.decision.pointerFile);
  log.write('info', 'start-up: the operator chose Start a new, empty library' +
    (keptDb ? `; the old default database is kept as ${keptDb}` : '') +
    (kept ? `; the pointer file is kept at ${kept}` : ''));
  const fresh = decide();
  if (fresh.case !== 'first-start') {
    return waiting('A new library could not be started here. Nothing was changed. Press Quit and ask for help.');
  }
  return startWith(fresh);
}

/**
 * Smoke test only: the engine answers with its key and refuses without it; with
 * PYPHOTO_SMOKE_IMPORT=<folder> and PYPHOTO_SMOKE_ARCHIVE=<empty folder> also makes an archive
 * disk and imports the folder (ExifTool reads every file; start the app with every module but
 * imports and storage on stand-ins) and counts the ExifTool processes running.
 */
async function smokeApi(ready) {
  const call = async (fn, body, key = ready.key) => {
    const res = await fetch(`${ready.origin}/api/v1/${fn}`, { method: 'POST',
      headers: { 'content-type': 'application/json', ...(key ? { 'X-PyPhoto-Key': key } : {}) },
      body: JSON.stringify(body) });
    return { status: res.status, body: await res.json().catch(() => null) };
  };
  const jobs = await call('jobs/list_jobs', {});
  const refused = await call('jobs/list_jobs', {}, null);
  let ok = jobs.status === 200 && Array.isArray(jobs.body && jobs.body.items) && refused.status === 403;
  console.log(`SMOKE list_jobs: ${jobs.status} (without the key: ${refused.status})`);
  const folder = process.env.PYPHOTO_SMOKE_IMPORT;
  if (folder) {
    // An archive disk to import into (storage must not be on its stand-in), then the source.
    const archive = process.env.PYPHOTO_SMOKE_ARCHIVE;
    if (archive) {
      const root = await call('storage/create_storage_root', { spec: { kind: 'archive', name: 'Archive', fill_limit_pct: 100 } });
      const at = root.status === 200 &&
        await call('storage/set_root_location', { root_id: root.body.root_id, location: archive });
      if (!at || at.status !== 200) console.log(`SMOKE archive disk: ${JSON.stringify(at || root)}`);
    }
    const src = await call('imports/add_import_source', { folder });
    const started = src.status === 200 &&
      await call('imports/start_import', { request: { sources: [{ root_id: src.body.root_id }] } });
    // ExifTool runs only while the import job's threads do: watch for it while polling.
    let job = null;
    const seen = new Set();
    for (let i = 0; started && started.status === 200 && i < 600; i++) {
      findExiftoolServers().forEach((c) => seen.add(c));
      job = (await call('jobs/get_job', { job_id: started.body })).body;
      if (job && !['queued', 'running', 'cancelling'].includes(job.state)) break;
      await new Promise((r) => setTimeout(r, 100));
    }
    const exiftools = [...seen];
    const bundled = exiftools.filter((c) => c.includes(process.resourcesPath)).length;
    console.log(`SMOKE import: ${job ? job.state : JSON.stringify(started || src)}, ` +
      `result ${job ? JSON.stringify(job.result) : '-'}, errors ${job ? JSON.stringify(job.errors) : '-'}`);
    console.log(`SMOKE exiftool processes seen during the import: ${exiftools.length} (${bundled} from this app's resources)`);
    exiftools.forEach((c) => console.log(`SMOKE   ${c.slice(0, 160)}`));
    ok = ok && !!job && job.state === 'succeeded' && exiftools.length > 0 && (!app.isPackaged || bundled > 0);
  }
  return ok;
}

/**
 * Smoke test only: the page's Open in its own window (the preload's openPhotoWindow, as the right panel's
 * button calls it) opens a second locked-down window on the engine's page for that photo, which draws it.
 * PYPHOTO_SMOKE_PHOTO names the photo (default 1, the stand-ins' first photo).
 */
async function smokeOwnWindow() {
  const photoId = Number(process.env.PYPHOTO_SMOKE_PHOTO || 1);
  const before = new Set(BrowserWindow.getAllWindows());
  const answer = await mainWindow.webContents.executeJavaScript(`window.pyphotoDesktop.openPhotoWindow(${photoId})`);
  const win = BrowserWindow.getAllWindows().find((w) => !before.has(w));
  let drawn = '';
  if (win) {
    for (let i = 0; i < 100 && !drawn; i++) {
      await new Promise((r) => setTimeout(r, 100));
      if (win.webContents.isLoading()) continue;
      drawn = await win.webContents.executeJavaScript(
        `(() => { const w = document.querySelector('.photo-window'); if (!w) return '';
          const m = w.querySelector('img, video'); return m ? m.tagName.toLowerCase() + ' ' + w.getAttribute('data-state') : ''; })()`,
      ).catch(() => '');
    }
  }
  const prefs = win ? win.webContents.getLastWebPreferences() : {};
  const locked = !!win && prefs.sandbox === true && prefs.contextIsolation === true && prefs.nodeIntegration === false;
  console.log(`SMOKE own window: ${JSON.stringify(answer)}, ${win ? win.webContents.getURL().replace(/^.*\//, '/') : 'none'}, ` +
    `drawn: ${drawn || 'nothing'}, locked: ${locked}`);
  if (win) win.close();
  return !!(answer && answer.ok && win && drawn && locked);
}

/**
 * Smoke test only, with PYPHOTO_SMOKE_PLAY=<photo id of a video>: the main window's page plays the video
 * from the engine (/video/<id>, range requests) and seeks in it, as the large view's player does. With
 * PYPHOTO_SMOKE_PLAY_CONVERTED=1 it plays the copy converted on play instead (/video/<id>/play/small, CC-075):
 * an HEVC video the app's Chromium cannot decode itself.
 */
async function smokePlay() {
  const photoId = Number(process.env.PYPHOTO_SMOKE_PLAY || 0);
  if (!photoId) return true;
  const src = `/video/${photoId}${process.env.PYPHOTO_SMOKE_PLAY_CONVERTED === '1' ? '/play/small' : ''}`;
  const got = await mainWindow.webContents.executeJavaScript(`new Promise((resolve) => {
    const v = document.createElement('video');
    v.muted = true;
    v.preload = 'auto';
    const done = (r) => { v.remove(); resolve(r); };
    v.addEventListener('error', () => done({ ok: false, error: v.error && v.error.code, why: v.error && v.error.message }));
    v.addEventListener('loadeddata', () => {
      const size = v.videoWidth + 'x' + v.videoHeight;
      v.addEventListener('seeked', () => done({ ok: v.videoWidth > 0, size, duration: v.duration, at: v.currentTime }), { once: true });
      v.currentTime = Math.min(1, v.duration / 2);
    }, { once: true });
    setTimeout(() => done({ ok: false, error: 'timeout' }), 15000);
    v.src = ${JSON.stringify(src)};
    document.body.appendChild(v);
  })`);
  console.log(`SMOKE play video ${src}: ${JSON.stringify(got)}`);
  return !!got.ok;
}

/** Command lines of running ExifTool servers (perl .../exiftool ... -stay_open), Linux only. */
function findExiftoolServers() {
  if (process.platform !== 'linux') return [];
  return fs.readdirSync('/proc').filter((d) => /^\d+$/.test(d)).map((pid) => {
    try { return fs.readFileSync(`/proc/${pid}/cmdline`, 'utf8').split('\0'); } catch { return []; }
  }).filter((args) => args.slice(0, 2).some((a) => /(^|\/)exiftool$/.test(a)) && args.includes('-stay_open'))
    .map((args) => args.join(' '));
}

/** Help › Show log folder: open the log folder in the file manager, or say why it cannot. */
/** Help › About (CC-102): the date the app's own files were made (the packaged app.asar), YYYY-MM-DD; null in
 * development, where the engine says "from source". */
function appBuildDate() {
  if (!app.isPackaged) return null;
  try {
    return fs.statSync(app.getAppPath()).mtime.toISOString().slice(0, 10);
  } catch {
    return null;
  }
}

function showLogFolder() {
  return shell.openPath(logDir).then((problem) => {
    if (problem) dialog.showErrorBox('Show log folder', `${logDir}\n\n${problem}`);
  });
}

/** Folders the folder picker returned this session: the only ones Show folder may open. */
const pickedFolders = new Set();

/**
 * Export's "Show folder": open a folder in the file manager, only if the operator chose it with
 * the folder picker this session and it is still a folder (never a file, never a typed path).
 * Resolves true when opened, false when refused or it cannot be opened.
 */
async function showPickedFolder(event, folder) {
  if (!security.isAllowedUrl(event.senderFrame.url, engineOrigin)) return false;
  if (typeof folder !== 'string' || !pickedFolders.has(folder)) return false;
  try {
    if (!fs.statSync(folder).isDirectory()) return false;
  } catch {
    return false;
  }
  return (await shell.openPath(folder)) === '';
}

/**
 * Open original, Show original in folder, Open archive copy, Show archive copy in folder (CC-056).
 * The page names only the photo, which file and how; the path comes from the engine and is checked
 * on disk here (photofiles.js) before shell opens it. Read only: nothing is written, moved or locked.
 * Resolves { ok: true }, or { ok: false, reason: 'refused' | 'engine' | 'unknown' | 'missing' |
 * 'outside' | 'open' } for the page to explain.
 */
async function openPhotoFile(event, request) {
  if (!security.isAllowedUrl(event.senderFrame.url, engineOrigin)) return { ok: false, reason: 'refused' };
  const ask = photoFiles.checkRequest(request);
  if (!ask || !engine) return { ok: false, reason: 'refused' };
  let files;
  try {
    const res = await fetch(`${engine.ready.origin}/api/v1/archive/get_photo_files`, { method: 'POST',
      headers: { 'content-type': 'application/json', 'X-PyPhoto-Key': engine.ready.key },
      body: JSON.stringify({ photo_id: ask.photoId }) });
    if (res.status !== 200) return { ok: false, reason: 'engine' };
    files = await res.json();
  } catch {
    return { ok: false, reason: 'engine' };
  }
  const checked = photoFiles.checkedFile(files, ask.which);
  if (!checked.file) return { ok: false, reason: checked.reason };
  if (ask.how === 'folder') {
    shell.showItemInFolder(checked.file);
    return { ok: true };
  }
  const problem = await shell.openPath(checked.file);
  if (problem) log.write('warn', `open photo file: ${problem}`);
  return problem ? { ok: false, reason: 'open' } : { ok: true };
}

/** The photo windows open now, by photo ID: one window per photo (asking again brings it to the front). */
const photoWindows = new Map();

/**
 * Open in its own window (CC-070): a second window on the engine's page for one photo, with the same
 * locked-down settings as the main window. The page names only the photo; the address is made here
 * (security.photoWindowUrl). A video plays there with its controls. Resolves { ok: true } or
 * { ok: false, reason: 'refused' }.
 */
async function openPhotoWindow(event, photoId) {
  if (!security.isAllowedUrl(event.senderFrame.url, engineOrigin)) return { ok: false, reason: 'refused' };
  const url = engine ? security.photoWindowUrl(engineOrigin, photoId) : null;
  if (!url) return { ok: false, reason: 'refused' };
  const open = photoWindows.get(photoId);
  if (open && !open.isDestroyed()) {
    if (open.isMinimized()) open.restore();
    open.focus();
    return { ok: true };
  }
  const win = new BrowserWindow({
    width: 1200,
    height: 850,
    show: !smokeTest,
    backgroundColor: '#1e1f22',
    autoHideMenuBar: true,
    title: 'PyPhotoOrganizer',
    webPreferences: security.webPreferences(),
  });
  photoWindows.set(photoId, win);
  win.on('closed', () => { if (photoWindows.get(photoId) === win) photoWindows.delete(photoId); });
  win.webContents.on('before-input-event', (e, input) => {
    if (appKey(input, isDev) === 'quit') { e.preventDefault(); app.quit(); }
  });
  win.webContents.on('console-message', (e) => {
    if (e.level === 'error') log.write('error', `photo window: ${String(e.message).slice(0, 2000)}`);
  });
  win.loadURL(url).catch((e) => log.write('error', `photo window: ${e.message}`));
  return { ok: true };
}

/**
 * Show last export folder (CC-061): open the folder the newest export went to, in any session. The
 * page passes nothing; the folder comes from the engine (checkout/get_last_export, an export root it
 * recorded) and is checked here to be an existing directory (photofiles.js) before shell opens it.
 * Resolves { ok: true }, or { ok: false, reason: 'refused' | 'engine' | 'none' | 'unknown' | 'missing' | 'open' }.
 */
async function showLastExportFolder(event) {
  if (!security.isAllowedUrl(event.senderFrame.url, engineOrigin)) return { ok: false, reason: 'refused' };
  if (!engine) return { ok: false, reason: 'refused' };
  let last;
  try {
    const res = await fetch(`${engine.ready.origin}/api/v1/checkout/get_last_export`, { method: 'POST',
      headers: { 'content-type': 'application/json', 'X-PyPhoto-Key': engine.ready.key }, body: '{}' });
    if (res.status !== 200) return { ok: false, reason: 'engine' };
    last = await res.json();
  } catch {
    return { ok: false, reason: 'engine' };
  }
  const checked = photoFiles.checkedFolder(last);
  if (!checked.folder) return { ok: false, reason: checked.reason };
  const problem = await shell.openPath(checked.folder);
  if (problem) log.write('warn', `show last export folder: ${problem}`);
  return problem ? { ok: false, reason: 'open' } : { ok: true };
}

async function pickFolder(event, options) {
  if (!security.isAllowedUrl(event.senderFrame.url, engineOrigin)) return null;
  const win = BrowserWindow.fromWebContents(event.sender);
  const result = await dialog.showOpenDialog(win, {
    title: options && options.title,
    defaultPath: options && options.defaultPath,
    properties: ['openDirectory', 'createDirectory'],
  });
  if (result.canceled || result.filePaths.length === 0) return null;
  pickedFolders.add(result.filePaths[0]);
  return result.filePaths[0];
}

function fatal(title, error) {
  if (quitting) return; // a window or engine going away while the app quits is expected
  console.error(`${title}: ${error.message}${error.engineOutput ? '\n' + error.engineOutput : ''}`);
  if (!smokeTest) {
    dialog.showErrorBox(title, engineLauncher.errorDetail(error));
  }
  exitCode = 1;
  app.quit();
}

app.on('window-all-closed', () => app.quit());

/** Stop the engine this app started before the app goes; nothing else is touched. */
app.on('before-quit', (event) => {
  if (!quitting) log.write('info', `quitting (exit code ${exitCode})`);
  quitting = true;
  if (!engine) {
    if (exitCode) { event.preventDefault(); app.exit(exitCode); }
    return;
  }
  event.preventDefault();
  const running = engine;
  engine = null;
  running.stop().finally(() => app.exit(exitCode));
});

for (const signal of ['SIGINT', 'SIGTERM']) {
  process.on(signal, () => app.quit());
}
