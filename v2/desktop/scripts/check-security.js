#!/usr/bin/env node
/*
 * The security build check (Spec 5, C18: "locked-down security settings with a build check").
 *
 * What: fails (exit 1) if the wrapper's locked-down settings change: the webPreferences in
 * src/security.js, every BrowserWindow using them, the navigation and new-window guards, the
 * permission refusals (full screen and the microphone alone, for the engine's own pages, are the only permissions
 * given), the preload
 * exposing only the folder picker, Show log folder, Show folder, open photo file and open photo window (each
 * handler checking its caller), and the Electron fuses in the electron-builder config.
 * Why: these settings are what keep a local web page from becoming a way into the computer;
 * loosening one must be a deliberate change to this check, never an accident.
 * Outcome: run by `npm run check:security`, `npm test` and before every `npm run dist`.
 */
'use strict';

const fs = require('fs');
const path = require('path');

const ROOT = path.resolve(__dirname, '..');
const read = (rel) => fs.readFileSync(path.join(ROOT, rel), 'utf8');

/** Settings the check insists on; a change here is a security decision. */
const EXPECTED_WEB_PREFERENCES = {
  contextIsolation: true,
  nodeIntegration: false,
  nodeIntegrationInWorker: false,
  nodeIntegrationInSubFrames: false,
  sandbox: true,
  webSecurity: true,
  allowRunningInsecureContent: false,
  experimentalFeatures: false,
  webviewTag: false,
  navigateOnDragDrop: false,
  spellcheck: false,
  safeDialogs: true,
};
const EXPECTED_FUSES = {
  runAsNode: false,
  enableNodeOptionsEnvironmentVariable: false,
  enableNodeCliInspectArguments: false,
  enableEmbeddedAsarIntegrityValidation: true,
  onlyLoadAppFromAsar: true,
  grantFileProtocolExtraPrivileges: false,
};
const LOOSENING = [
  [/nodeIntegration\w*\s*:\s*true/, 'turns on Node in a page'],
  [/contextIsolation\s*:\s*false/, 'turns off context isolation'],
  [/sandbox\s*:\s*false/, 'turns off the sandbox'],
  [/webSecurity\s*:\s*false/, 'turns off web security'],
  [/allowRunningInsecureContent\s*:\s*true/, 'allows insecure content'],
  [/webviewTag\s*:\s*true/, 'allows <webview>'],
  [/enableRemoteModule/, 'uses the remote module'],
  [/--no-sandbox|no-sandbox/, 'turns off the sandbox from the command line'],
  [/disable-web-security/, 'turns off web security from the command line'],
  [/action\s*:\s*['"]allow['"]/, 'allows a new window'],
  [/\bshell\.openExternal\b/, 'opens outside addresses (needs its own check first)'],
  [/exposeInMainWorld\(\s*['"](?!pyphotoDesktop['"])/, 'exposes another bridge to the page'],
];

function checkSecurity() {
  const problems = [];
  const security = require(path.join(ROOT, 'src', 'security.js'));

  // 1. The settings themselves.
  const prefs = security.webPreferences();
  for (const [k, v] of Object.entries(EXPECTED_WEB_PREFERENCES)) {
    if (prefs[k] !== v) problems.push(`webPreferences.${k} is ${prefs[k]}, must be ${v}`);
  }
  if (prefs.preload !== security.PRELOAD) problems.push('webPreferences.preload is not src/preload.js');
  for (const k of Object.keys(prefs)) {
    if (!(k in EXPECTED_WEB_PREFERENCES) && k !== 'preload') problems.push(`webPreferences has an unchecked setting: ${k}`);
  }
  if (!Object.isFrozen(security.REQUIRED_WEB_PREFERENCES)) problems.push('REQUIRED_WEB_PREFERENCES is not frozen');

  // 2. The address rule: only the engine's 127.0.0.1 origin and the placeholder.
  const origin = 'http://127.0.0.1:41234';
  const allowed = [`${origin}/`, `${origin}/launch/x`, `${origin}/api/v1/jobs/list_jobs`, security.placeholderUrl()];
  const refused = ['https://example.com/', 'http://localhost:41234/', 'http://127.0.0.1:41235/',
                   `https://127.0.0.1:41234/`, 'file:///etc/passwd', 'javascript:alert(1)', 'about:blank',
                   'http://127.0.0.1.example.com:41234/', 'pyphoto-app://placeholder/../main.js',
                   'pyphoto-app://placeholder/main.js', 'pyphoto-app://other/index.html',
                   'file:///home/', 'ws://example.com/'];
  for (const u of allowed) if (!security.isAllowedUrl(u, origin)) problems.push(`isAllowedUrl refuses ${u}`);
  for (const u of refused) {
    if (security.isAllowedUrl(u, origin)) problems.push(`isAllowedUrl allows ${u}`);
    if (u !== 'about:blank' && security.isAllowedRequest(u, origin)) problems.push(`isAllowedRequest allows ${u}`);
  }
  if (security.isAllowedUrl(`${origin}/`, null)) problems.push('isAllowedUrl allows an engine address before the engine started');

  // 2b. Permissions: full screen and the microphone alone (voice typing, CC-092) for the engine's own pages
  // only; never the camera; nothing else, for anyone.
  if (!security.isAllowedPermission('media', `${origin}/`, origin, ['audio'])) problems.push('isAllowedPermission refuses the microphone to the engine page');
  for (const kinds of [undefined, [], ['video'], ['audio', 'video'], ['unknown'], 'audio']) {
    if (security.isAllowedPermission('media', `${origin}/`, origin, kinds)) problems.push(`isAllowedPermission allows media ${JSON.stringify(kinds)}`);
  }
  for (const u of [...refused, security.placeholderUrl(), security.startUrl()]) {
    if (security.isAllowedPermission('media', u, origin, ['audio'])) problems.push(`isAllowedPermission allows the microphone to ${u}`);
  }
  if (!security.isAllowedPermission('fullscreen', `${origin}/?photo=1`, origin)) problems.push('isAllowedPermission refuses full screen to the engine page');
  for (const p of ['media', 'geolocation', 'notifications', 'clipboard-read', 'clipboard-sanitized-write', 'openExternal',
                   'pointerLock', 'midi', 'hid', 'serial', 'usb', 'display-capture', 'fileSystem', 'unknown']) {
    if (security.isAllowedPermission(p, `${origin}/`, origin)) problems.push(`isAllowedPermission allows ${p}`);
  }
  for (const u of [...refused, security.placeholderUrl(), security.startUrl()]) {
    if (security.isAllowedPermission('fullscreen', u, origin)) problems.push(`isAllowedPermission allows full screen to ${u}`);
  }
  if (security.isAllowedPermission('fullscreen', `${origin}/`, null)) problems.push('isAllowedPermission allows full screen before the engine started');

  // 2c. The photo window's address: the engine's page and a photo ID, nothing else.
  if (security.photoWindowUrl(origin, 12) !== `${origin}/?photo=12`) problems.push('photoWindowUrl does not make the engine page address');
  for (const bad of [0, -1, 1.5, '12', '12&x=1', null, undefined, {}, 2 ** 60]) {
    if (security.photoWindowUrl(origin, bad) !== null) problems.push(`photoWindowUrl accepts ${JSON.stringify(bad)}`);
  }
  if (security.photoWindowUrl(null, 12) !== null) problems.push('photoWindowUrl makes an address before the engine started');

  // 3. The source: every window uses the settings, the guards are installed, nothing loosens them.
  const srcDir = path.join(ROOT, 'src');
  const sources = fs.readdirSync(srcDir).filter((f) => f.endsWith('.js'));
  for (const f of sources) {
    const text = read(path.join('src', f));
    const windows = text.match(/new BrowserWindow\(/g) || [];
    const secured = text.match(/webPreferences:\s*security\.webPreferences\(\)/g) || [];
    if (windows.length !== secured.length) problems.push(`src/${f}: a BrowserWindow without security.webPreferences()`);
    if (/new BrowserView\(|new WebContentsView\(/.test(text)) problems.push(`src/${f}: creates a view outside the check`);
    for (const [re, why] of LOOSENING) if (re.test(text)) problems.push(`src/${f} ${why}`);
  }
  const main = read('src/main.js');
  const mustHave = [
    ['app.enableSandbox()', 'sandbox for every renderer'],
    ["contents.on('will-navigate'", 'navigation guard'],
    ["contents.on('will-redirect'", 'redirect guard'],
    ["contents.on('will-attach-webview'", 'webview refusal'],
    ["setWindowOpenHandler", 'new-window refusal'],
    ["action: 'deny'", 'new windows denied'],
    ['setPermissionRequestHandler((_wc, permission, callback, details) =>\n    callback(security.isAllowedPermission(permission, details && details.requestingUrl, engineOrigin, details && details.mediaTypes)))', 'permission refusal (only full screen and the microphone, engine pages)'],
    ['setPermissionCheckHandler((_wc, permission, requestingOrigin, details) =>\n    security.isAllowedPermission(', 'permission check (only full screen and the microphone, engine pages)'],
    ["details && details.mediaType ? [details.mediaType] : undefined", 'permission check passes the device kind'],
    ["ipcMain.handle('pyphoto:open-photo-window', openPhotoWindow)", 'open photo window handler'],
    ['webRequest.onBeforeRequest', 'request filter (no remote content)'],
    ["ipcMain.handle('pyphoto:pick-folder', pickFolder)", 'folder picker handler'],
    ["ipcMain.handle('pyphoto:show-log-folder', (event) => {\n    if (security.isAllowedUrl(event.senderFrame.url, engineOrigin))", 'Show log folder checks the caller'],
    ["ipcMain.handle('pyphoto:show-picked-folder', showPickedFolder)", 'Show folder handler'],
    ["ipcMain.handle('pyphoto:open-photo-file', openPhotoFile)", 'open photo file handler'],
    ["ipcMain.handle('pyphoto:show-last-export-folder', showLastExportFolder)", 'Show last export folder handler'],
    ['security.placeholderFile(request.url)', 'app scheme serving only the placeholder files'],
  ];
  for (const [needle, what] of mustHave) if (!main.includes(needle)) problems.push(`src/main.js lost its ${what} (${needle})`);

  if (!/async function pickFolder\(event, options\) \{\n\s*if \(!security\.isAllowedUrl\(event\.senderFrame\.url, engineOrigin\)\)/.test(main)) {
    problems.push('src/main.js folder picker no longer checks the caller (senderFrame.url)');
  }
  if (!/async function showPickedFolder\(event, folder\) \{\n\s*if \(!security\.isAllowedUrl\(event\.senderFrame\.url, engineOrigin\)\) return false;\n\s*if \(typeof folder !== 'string' \|\| !pickedFolders\.has\(folder\)\) return false;/.test(main)) {
    problems.push('src/main.js Show folder no longer checks the caller and opens only folders the picker returned');
  }

  if (!/async function openPhotoFile\(event, request\) \{\n\s*if \(!security\.isAllowedUrl\(event\.senderFrame\.url, engineOrigin\)\) return \{ ok: false, reason: 'refused' \};\n\s*const ask = photoFiles\.checkRequest\(request\);/.test(main) ||
      !main.includes('photoFiles.checkedFile(files, ask.which)')) {
    problems.push('src/main.js open photo file no longer checks the caller, the request and the file on disk');
  }

  if (!main.includes("ipcMain.handle('pyphoto:start-choice', startChoice)") ||
      !/async function startChoice\(event, action\) \{\n\s*if \(!startScreen \|\| event\.sender !== startScreen\.window\.webContents \|\| event\.senderFrame\.url !== security\.startUrl\(\)\) return null;\n\s*if \(!START_ACTIONS\.includes\(action\)\) return null;/.test(main)) {
    problems.push('src/main.js start window choice no longer checks the caller (only the start window) and the word');
  }

  if (!/async function showLastExportFolder\(event\) \{\n\s*if \(!security\.isAllowedUrl\(event\.senderFrame\.url, engineOrigin\)\) return \{ ok: false, reason: 'refused' \};/.test(main) ||
      !main.includes('photoFiles.checkedFolder(last)')) {
    problems.push('src/main.js Show last export folder no longer checks the caller and the folder on disk');
  }

  if (!/async function openPhotoWindow\(event, photoId\) \{\n\s*if \(!security\.isAllowedUrl\(event\.senderFrame\.url, engineOrigin\)\) return \{ ok: false, reason: 'refused' \};\n\s*const url = engine \? security\.photoWindowUrl\(engineOrigin, photoId\) : null;/.test(main)) {
    problems.push('src/main.js open photo window no longer checks the caller and makes the address itself');
  }

  // 4. The preload exposes the folder picker, Show log folder, Show folder, open photo file and Show last
  // export folder, and nothing else.
  const preload = read('src/preload.js');
  const exposed = preload.match(/exposeInMainWorld\(/g) || [];
  if (exposed.length !== 1 || !/exposeInMainWorld\('pyphotoDesktop'/.test(preload)) {
    problems.push('src/preload.js must expose exactly one bridge, pyphotoDesktop');
  }
  const bridgeFns = (preload.match(/^\s{2}(\w+)\s*:/gm) || []).map((s) => s.trim().replace(/\s*:$/, ''));
  const BRIDGE = 'pickFolder,showLogFolder,showPickedFolder,openPhotoFile,showLastExportFolder,startChoice,openPhotoWindow';
  if (bridgeFns.join(',') !== BRIDGE) {
    problems.push(`src/preload.js bridge has ${bridgeFns.join(',') || 'nothing'}, must be ${BRIDGE} only`);
  }
  if (!/openPhotoWindow: \(photoId\) => ipcRenderer\.invoke\('pyphoto:open-photo-window', Number\.isSafeInteger\(photoId\) \? photoId : 0\)/.test(preload)) {
    problems.push('src/preload.js openPhotoWindow must pass only a photo ID');
  }
  if (!/showLastExportFolder: \(\) => ipcRenderer\.invoke\('pyphoto:show-last-export-folder'\)/.test(preload)) {
    problems.push('src/preload.js showLastExportFolder must pass nothing from the page');
  }
  if (!/showLogFolder: \(\) => ipcRenderer\.invoke\('pyphoto:show-log-folder'\)/.test(preload)) {
    problems.push('src/preload.js showLogFolder must pass nothing from the page');
  }
  if (!/openPhotoFile: \(request\) => ipcRenderer\.invoke\('pyphoto:open-photo-file', \{\n\s*photoId: request && request\.photoId,\n\s*which: request && request\.which,\n\s*how: request && request\.how,\n\s*\}\)/.test(preload)) {
    problems.push('src/preload.js openPhotoFile must pass only the photo, which file and how (never a path)');
  }
  if (!/startChoice: \(action\) => ipcRenderer\.invoke\('pyphoto:start-choice', typeof action === 'string' \? action : ''\)/.test(preload)) {
    problems.push('src/preload.js startChoice must pass only one word');
  }
  if (/ipcRenderer\.(send|sendSync)\(/.test(preload)) problems.push('src/preload.js sends raw IPC');

  // 5. The packaged app's fuses.
  const pkg = JSON.parse(read('package.json'));
  const fuses = (pkg.build && pkg.build.electronFuses) || {};
  for (const [k, v] of Object.entries(EXPECTED_FUSES)) {
    if (fuses[k] !== v) problems.push(`build.electronFuses.${k} is ${fuses[k]}, must be ${v}`);
    if (security.REQUIRED_FUSES[k] !== v) problems.push(`security.REQUIRED_FUSES.${k} is ${security.REQUIRED_FUSES[k]}, must be ${v}`);
  }
  return problems;
}

module.exports = { checkSecurity };

if (require.main === module) {
  const problems = checkSecurity();
  if (problems.length) {
    console.error('Security check FAILED:\n  ' + problems.join('\n  '));
    process.exit(1);
  }
  console.log('Security check passed.');
}
