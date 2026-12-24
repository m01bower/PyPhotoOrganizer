/*
 * The wrapper's locked-down security settings (C18; Spec 5: "locked-down security settings
 * with a build check").
 *
 * What: the one set of webPreferences every window uses, and the rule for which addresses a
 * window may load: the engine's own 127.0.0.1 origin and the bundled placeholder page only.
 * Why: the window shows a local web app; it must never run Node, reach the main process
 * except through the preload's folder picker, or load anything from the internet.
 * Outcome: scripts/check-security.js and test/security.test.js fail the build if any of this
 * is loosened. Plain Node (no Electron imports) so the check runs without Electron.
 */
'use strict';

const path = require('path');

const PRELOAD = path.join(__dirname, 'preload.js');
const PLACEHOLDER_DIR = path.join(__dirname, 'placeholder');
/** The bundled pages' own scheme (served by main.js from PLACEHOLDER_DIR only, never file://). */
const APP_SCHEME = 'pyphoto-app';
const PLACEHOLDER_HOST = 'placeholder';
const PLACEHOLDER_FILES = Object.freeze({ '/index.html': 'text/html', '/placeholder.js': 'text/javascript',
                                           '/start.html': 'text/html', '/start.js': 'text/javascript' });

/** The settings the build check requires, exactly. */
const REQUIRED_WEB_PREFERENCES = Object.freeze({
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
});

/** webPreferences for a BrowserWindow: the required settings plus the preload. */
function webPreferences() {
  return { ...REQUIRED_WEB_PREFERENCES, preload: PRELOAD };
}

/** The placeholder page's address. */
function placeholderUrl() {
  return `${APP_SCHEME}://${PLACEHOLDER_HOST}/index.html`;
}

/** The start window's address: the page asking the operator when the database is not there (startup.js). */
function startUrl() {
  return `${APP_SCHEME}://${PLACEHOLDER_HOST}/start.html`;
}

/** The bundled file an app-scheme address names, as { file, type }, or null for anything else. */
function placeholderFile(target) {
  let u;
  try {
    u = new URL(target);
  } catch {
    return null;
  }
  if (u.protocol !== `${APP_SCHEME}:` || u.host !== PLACEHOLDER_HOST) return null;
  const type = Object.prototype.hasOwnProperty.call(PLACEHOLDER_FILES, u.pathname) ? PLACEHOLDER_FILES[u.pathname] : null;
  return type ? { file: path.join(PLACEHOLDER_DIR, u.pathname.slice(1)), type } : null;
}

/**
 * May a window go to this address? Only the engine's origin (http://127.0.0.1:<port>) and the
 * bundled placeholder and start pages; developer tools pages are allowed by the caller only in development.
 */
function isAllowedUrl(target, engineOrigin) {
  let u;
  try {
    u = new URL(target);
  } catch {
    return false;
  }
  if (engineOrigin && u.origin === engineOrigin && u.protocol === 'http:' && u.hostname === '127.0.0.1') {
    return true;
  }
  return u.href === placeholderUrl() || u.href === startUrl();
}

/** May the page load this as a resource (image, script, fetch)? Same rule, plus data: and blob:. */
function isAllowedRequest(target, engineOrigin) {
  if (isAllowedUrl(target, engineOrigin)) return true;
  let u;
  try {
    u = new URL(target);
  } catch {
    return false;
  }
  if (placeholderFile(target)) return true; // the placeholder page's own files, nothing else
  if (u.protocol === 'data:' || u.protocol === 'blob:' || u.protocol === 'devtools:') return true;
  if (u.protocol === 'ws:' && engineOrigin) return u.host === new URL(engineOrigin).host;
  return false;
}

/**
 * The address of a photo's own window (Open in its own window, CC-070): the engine's page with the photo
 * named, or null when the photo ID or the engine origin is not one we accept. The page shows only that
 * photo (or plays that video); the window has the same locked-down settings as the main one.
 */
function photoWindowUrl(engineOrigin, photoId) {
  if (!Number.isSafeInteger(photoId) || photoId <= 0) return null;
  const url = `${engineOrigin}/?photo=${photoId}`;
  return isAllowedUrl(url, engineOrigin) ? url : null;
}

/**
 * May a page have this permission? Only for the engine's own pages, and only two: full screen (a playing
 * video's Full screen button) and the microphone for voice typing (CC-092): 'media' when every device asked
 * for is audio. `mediaTypes`: Electron's details.mediaTypes for a request, [details.mediaType] for a check;
 * without it 'media' is refused. Every other permission (camera, location, notifications, clipboard, screen
 * capture, ...) is always refused.
 */
function isAllowedPermission(permission, requestingUrl, engineOrigin, mediaTypes) {
  const ours = typeof requestingUrl === 'string' && isAllowedUrl(requestingUrl, engineOrigin) &&
    new URL(requestingUrl).origin === engineOrigin;
  if (!ours) return false;
  if (permission === 'fullscreen') return true;
  return permission === 'media' && Array.isArray(mediaTypes) && mediaTypes.length > 0 &&
    mediaTypes.every((t) => t === 'audio');
}

/** The Electron fuses the packaged app is built with (checked by the build check too). */
const REQUIRED_FUSES = Object.freeze({
  runAsNode: false,
  enableNodeOptionsEnvironmentVariable: false,
  enableNodeCliInspectArguments: false,
  enableEmbeddedAsarIntegrityValidation: true,
  onlyLoadAppFromAsar: true,
  grantFileProtocolExtraPrivileges: false,
});

module.exports = { REQUIRED_WEB_PREFERENCES, REQUIRED_FUSES, webPreferences, placeholderUrl, startUrl,
                   isAllowedUrl, isAllowedRequest, placeholderFile, photoWindowUrl, isAllowedPermission, PRELOAD, APP_SCHEME };
