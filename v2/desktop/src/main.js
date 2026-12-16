/*
 * The Electron main process (C18, bare wrapper).
 *
 * What: starts the engine (src/engine.js), opens one locked-down window at the engine's launch
 * address (which hands the window the key cookie), adds the native menu bar, and stops the
 * engine when the app quits, the window crashes or the window closes.
 * Why: the desktop app is the same web UI as a browser, in a native window, with the engine
 * started and stopped for the user (Spec 5, C18; Stack decisions SD-15).
 * Outcome: `npm start -- [--db FILE] [--python PATH] [--standins all] [--engine-dir DIR]`.
 *
 * Arguments (or environment): --db (PYPHOTO_DB), --python (PYPHOTO_PYTHON), --engine-dir
 * (PYPHOTO_ENGINE_DIR), --screens (PYPHOTO_SCREENS), --standins (PYPHOTO_DESKTOP_STANDINS),
 * --smoke-test (open hidden, check the page loaded, quit; exit code 0 when it worked).
 */
'use strict';

const { app, BrowserWindow, Menu, dialog, ipcMain, protocol, session } = require('electron');
const fs = require('fs');
const engineLauncher = require('./engine');
const security = require('./security');
const { buildMenuTemplate } = require('./menu');

const argv = process.argv.slice(app.isPackaged ? 1 : 2);
const isDev = !app.isPackaged;
const smokeTest = argv.includes('--smoke-test');

let engine = null; // the one engine this app started
let engineOrigin = null;
let mainWindow = null;
let quitting = false;
let exitCode = 0;

app.enableSandbox();
protocol.registerSchemesAsPrivileged([
  { scheme: security.APP_SCHEME, privileges: { standard: true, secure: true } },
]);

if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on('second-instance', () => {
    if (mainWindow) {
      if (mainWindow.isMinimized()) mainWindow.restore();
      mainWindow.focus();
    }
  });
  app.whenReady().then(start).catch((e) => fatal('PyPhotoOrganizer could not start', e));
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

function lockSession(ses) {
  ses.setPermissionRequestHandler((_wc, _permission, callback) => callback(false));
  ses.setPermissionCheckHandler(() => false);
  ses.webRequest.onBeforeRequest((details, callback) => {
    const ok = security.isAllowedRequest(details.url, engineOrigin) ||
      (isDev && details.url.startsWith('devtools://'));
    if (!ok) console.warn(`blocked request to ${details.url}`);
    callback({ cancel: !ok });
  });
}

async function start() {
  const engineDir = engineLauncher.resolveEngineDir(argv);
  const python = engineLauncher.resolvePython(engineDir, argv);
  const dbPath = engineLauncher.resolveDbPath(argv, process.env, app.getPath('userData'));
  const screensDir = engineLauncher.resolveScreensDir(engineDir, argv);
  const standins = engineLauncher.argValue(argv, '--standins') || process.env.PYPHOTO_DESKTOP_STANDINS;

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
  Menu.setApplicationMenu(Menu.buildFromTemplate(buildMenuTemplate({
    send: (command) => {
      if (mainWindow && !mainWindow.isDestroyed()) mainWindow.webContents.send('pyphoto:menu', command);
    },
    quit: () => app.quit(),
    isDev,
  })));

  engine = await engineLauncher.startEngine({
    python, engineDir, dbPath, createDb: true, standins, screensDir,
    onLog: (line) => { if (isDev) console.log(`[engine] ${line}`); },
  });
  engineOrigin = engine.ready.origin;
  engine.exited.then(({ code, signal }) => {
    if (!quitting) fatal('The engine stopped unexpectedly', new Error(`exit ${code === null ? signal : code}`));
  });

  mainWindow = new BrowserWindow({
    width: 1400,
    height: 900,
    show: false,
    backgroundColor: '#1e1f22',
    title: 'PyPhotoOrganizer',
    webPreferences: security.webPreferences(),
  });
  mainWindow.once('ready-to-show', () => { if (!smokeTest) mainWindow.show(); });
  mainWindow.on('closed', () => { mainWindow = null; });
  mainWindow.webContents.on('render-process-gone', (_e, details) => {
    fatal('The window stopped unexpectedly', new Error(details.reason));
  });

  if (screensDir) {
    await mainWindow.loadURL(engine.ready.launchUrl); // sets the key cookie, then goes to '/'
  } else {
    await mainWindow.loadURL(security.placeholderUrl());
  }

  if (smokeTest) {
    const title = await mainWindow.webContents.executeJavaScript('document.title + " | " + document.body.innerText.slice(0, 60)');
    const locked = await mainWindow.webContents.executeJavaScript(
      'typeof require === "undefined" && typeof process === "undefined" && ' +
      'Object.keys(window.pyphotoDesktop).join(",") === "pickFolder"');
    console.log(`SMOKE page: ${title}`);
    console.log(`SMOKE locked: ${locked}`);
    exitCode = locked ? 0 : 1;
    app.quit();
  }
}

async function pickFolder(event, options) {
  if (!security.isAllowedUrl(event.senderFrame.url, engineOrigin)) return null;
  const win = BrowserWindow.fromWebContents(event.sender);
  const result = await dialog.showOpenDialog(win, {
    title: options && options.title,
    defaultPath: options && options.defaultPath,
    properties: ['openDirectory', 'createDirectory'],
  });
  return result.canceled || result.filePaths.length === 0 ? null : result.filePaths[0];
}

function fatal(title, error) {
  if (quitting) return; // a window or engine going away while the app quits is expected
  console.error(`${title}: ${error.message}${error.engineOutput ? '\n' + error.engineOutput : ''}`);
  if (!smokeTest) {
    dialog.showErrorBox(title, `${error.message}${error.engineOutput ? '\n\n' + error.engineOutput.slice(-2000) : ''}`);
  }
  exitCode = 1;
  app.quit();
}

app.on('window-all-closed', () => app.quit());

/** Stop the engine this app started before the app goes; nothing else is touched. */
app.on('before-quit', (event) => {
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
