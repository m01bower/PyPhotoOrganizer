/*
 * The window's own menu (C18): none, as decided in D-41 (one menu bar, five menus).
 *
 * What: the page's menu bar (Import, Review, Albums, Settings, Help) is the app's only menu bar.
 * Linux and Windows get no application menu; a Mac keeps its minimal app menu with Quit and the
 * standard Edit roles, so copy and paste work in text fields. The keys the old native menu
 * handled are the page's (Ctrl+I, Ctrl+, , Ctrl+F, Ctrl+Delete, F1); the wrapper keeps only
 * Ctrl+Q (Quit) and, in development, Reload and Toggle Developer Tools.
 * Why: the packaged app showed two menu bars; the page owns every action and key.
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
  if (isDev && ctrl && input.shift && !input.alt && key === 'i') return 'devtools';
  return null;
}

module.exports = { macAppMenu, appKey };
