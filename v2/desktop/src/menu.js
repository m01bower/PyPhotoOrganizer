/*
 * The window's own menu (C18): none. The page has no menus either (operator, 2026-12-17, replacing
 * D-41's menu bar): its top bar has plain tabs (Photos, Albums, Import, Utilities, the Settings
 * gear and Help), each going to one place.
 *
 * What: Linux and Windows show no native menu bar.
 * A Mac keeps its minimal app menu with Quit and the
 * standard Edit roles, so copy and paste work in text fields. The keys the old native menu
 * handled are the page's (Ctrl+I Import, Ctrl+H, Ctrl+L, Ctrl+U, Ctrl+P Print, Ctrl+, , Ctrl+F, Ctrl+Delete,
 * F1; CC-073); the wrapper keeps only Ctrl+Q (Quit) and, in development, Reload (Ctrl+R) and Toggle Developer
 * Tools (F12, never Ctrl+Shift+I: the page's keys stay the page's). Print… uses the page's own window.print(),
 * which opens the computer's print window: no other window or permission is needed.
 * Why: the packaged app showed two menu bars; the page owns every place, action and key.
 * Outcome: macAppMenu() for Menu.buildFromTemplate on a Mac; appKey(input, isDev) names the
 * wrapper's own key, if any, for a webContents 'before-input-event'.
 */
'use strict';

/** The Mac's app menu: Quit, and Edit with the standard roles. */
function macAppMenu() {
  return [
    { label: 'PyPhotoOrganizer', submenu: [{ role: 'quit', id: 'app.quit' }] },
    { label: 'Edit', submenu: [
      { role: 'undo' }, { role: 'redo' }, { type: 'separator' },
      { role: 'cut' }, { role: 'copy' }, { role: 'paste' }, { role: 'selectAll' },
    ] },
  ];
}

/**
 * The wrapper's own key for a keyDown input ('quit', 'reload', 'devtools'), or null when the
 * page handles it. On a Mac the app menu's Quit already has Cmd+Q.
 */
function appKey(input, isDev = false, platform = process.platform) {
  if (!input || input.type !== 'keyDown') return null;
  const ctrl = platform === 'darwin' ? input.meta : input.control;
  const key = String(input.key || '').toLowerCase();
  if (ctrl && !input.shift && !input.alt && key === 'q' && platform !== 'darwin') return 'quit';
  if (isDev && ctrl && !input.alt && key === 'r' && !input.shift) return 'reload';
  if (isDev && key === 'f12' && !ctrl && !input.alt) return 'devtools';
  return null;
}

module.exports = { macAppMenu, appKey };
