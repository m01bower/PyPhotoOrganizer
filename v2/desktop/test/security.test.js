/* The security build check and the window's own menu: none (C18, D-41). */
'use strict';
const test = require('node:test');
const assert = require('node:assert');
const { checkSecurity } = require('../scripts/check-security');
const fs = require('fs');
const path = require('path');
const { appKey, macAppMenu } = require('../src/menu');

test('the locked-down security settings are unchanged', () => {
  assert.deepStrictEqual(checkSecurity(), []);
});

test('no native menu bar on Linux and Windows; a Mac keeps Quit and Edit (D-41)', () => {
  const main = fs.readFileSync(path.join(__dirname, '../src/main.js'), 'utf8');
  assert.match(main, /setApplicationMenu\(process\.platform === 'darwin' \? Menu\.buildFromTemplate\(macAppMenu\(\)\) : null\)/);
  assert.match(main, /autoHideMenuBar: true/);
  const mac = macAppMenu();
  assert.deepStrictEqual(mac.map((m) => m.label), ['PyPhotoOrganizer', 'Edit']);
  assert.deepStrictEqual(mac[0].submenu.map((i) => i.role), ['quit']);
  assert.ok(['copy', 'paste', 'cut', 'selectAll'].every((r) => mac[1].submenu.some((i) => i.role === r)));
  assert.ok(!mac.flatMap((m) => m.submenu).some((i) => i.click), 'no item sends commands to the page');
});

test('the wrapper keeps only Ctrl+Q, and Reload and Developer Tools in development', () => {
  const down = (key, mods = {}) => ({ type: 'keyDown', key, control: false, meta: false, shift: false, alt: false, ...mods });
  assert.strictEqual(appKey(down('q', { control: true }), false, 'linux'), 'quit');
  assert.strictEqual(appKey(down('Q', { control: true }), false, 'win32'), 'quit');
  assert.strictEqual(appKey(down('q', { meta: true }), false, 'darwin'), null, 'the Mac app menu has Cmd+Q');
  assert.strictEqual(appKey({ ...down('q', { control: true }), type: 'keyUp' }), null);
  assert.strictEqual(appKey(down('q'), false, 'linux'), null, 'typing q is the page\'s');
  for (const k of ['i', 'h', 'l', 'u', 'p', ',', 'f', 'Delete', 'F1']) assert.strictEqual(appKey(down(k, { control: true }), false, 'linux'), null, `Ctrl+${k} is the page's`);
  assert.strictEqual(appKey(down('r', { control: true }), false, 'linux'), null);
  assert.strictEqual(appKey(down('r', { control: true }), true, 'linux'), 'reload');
  assert.strictEqual(appKey(down('I', { control: true, shift: true }), true, 'linux'), null, 'Ctrl+Shift+I is never the developer tools (CC-071; Import is Ctrl+I since CC-073)');
  assert.strictEqual(appKey(down('F12'), true, 'linux'), 'devtools');
  assert.strictEqual(appKey(down('F12'), false, 'linux'), null, 'no developer tools when packaged');
});

test('Open in its own window: the engine page for one photo, made by the main process (CC-070)', () => {
  const security = require('../src/security');
  const origin = 'http://127.0.0.1:41234';
  assert.strictEqual(security.photoWindowUrl(origin, 7), `${origin}/?photo=7`);
  for (const bad of [0, -3, 2.5, '7', '7&x', null, undefined, NaN, Infinity]) assert.strictEqual(security.photoWindowUrl(origin, bad), null);
  assert.strictEqual(security.photoWindowUrl(null, 7), null, 'no engine yet: no window');
  const main = fs.readFileSync(path.join(__dirname, '../src/main.js'), 'utf8');
  const preload = fs.readFileSync(path.join(__dirname, '../src/preload.js'), 'utf8');
  assert.match(preload, /openPhotoWindow: \(photoId\) =>/);
  assert.match(main, /photoWindows\.get\(photoId\)/, 'one window per photo');
  assert.match(main, /for \(const win of photoWindows\.values\(\)\) if \(!win\.isDestroyed\(\)\) win\.close\(\);/, 'they close with the main window');
  assert.match(main, /startChoice,openPhotoWindow"/, 'the smoke test checks the bridge list');
});

test('a playing video may go full screen on the engine page; every other permission stays refused', () => {
  const security = require('../src/security');
  const origin = 'http://127.0.0.1:41234';
  assert.strictEqual(security.isAllowedPermission('fullscreen', `${origin}/?photo=48`, origin), true);
  assert.strictEqual(security.isAllowedPermission('fullscreen', `${origin}/`, origin), true);
  for (const p of ['media', 'geolocation', 'notifications', 'clipboard-read', 'openExternal']) {
    assert.strictEqual(security.isAllowedPermission(p, `${origin}/`, origin), false, p);
  }
  for (const u of ['https://example.com/', 'http://127.0.0.1:41235/', security.placeholderUrl(), undefined]) {
    assert.strictEqual(security.isAllowedPermission('fullscreen', u, origin), false, String(u));
  }
});

test('the microphone alone, for the engine page only: voice typing (CC-092); never the camera', () => {
  const security = require('../src/security');
  const origin = 'http://127.0.0.1:41234';
  assert.strictEqual(security.isAllowedPermission('media', `${origin}/`, origin, ['audio']), true);
  for (const kinds of [undefined, null, [], ['video'], ['audio', 'video'], ['video', 'audio'], ['unknown'], 'audio', [undefined]]) {
    assert.strictEqual(security.isAllowedPermission('media', `${origin}/`, origin, kinds), false, JSON.stringify(kinds));
  }
  for (const u of ['https://example.com/', 'http://127.0.0.1:41235/', 'http://localhost:41234/', security.placeholderUrl(), security.startUrl(), undefined]) {
    assert.strictEqual(security.isAllowedPermission('media', u, origin, ['audio']), false, String(u));
  }
  assert.strictEqual(security.isAllowedPermission('media', `${origin}/`, null, ['audio']), false, 'not before the engine started');
  for (const p of ['geolocation', 'notifications', 'display-capture', 'clipboard-read']) {
    assert.strictEqual(security.isAllowedPermission(p, `${origin}/`, origin, ['audio']), false, p);
  }
  const main = fs.readFileSync(path.join(__dirname, '../src/main.js'), 'utf8');
  assert.match(main, /engineOrigin, details && details\.mediaTypes\)\)\)/, 'a request passes the devices asked for');
  assert.match(main, /details && details\.mediaType \? \[details\.mediaType\] : undefined/, 'a check passes the device kind');
});
