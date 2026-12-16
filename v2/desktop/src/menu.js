/*
 * The native menu bar skeleton (C18), as in Spec 7, Menu bar (approved 15 December 2026).
 *
 * What: a menu template whose items send a command name to the page (the screens act on it);
 * the wrapper itself only does Quit, Help > Show log folder, and Reload and Toggle Developer Tools
 * in development.
 * Why: the screens own every action and key; the native menu only names them and passes them on.
 * Outcome: buildMenuTemplate() for Menu.buildFromTemplate; MENU lists every command.
 *
 * Single-letter keys (Space, M, E, C, U, A, ?) are shown but not registered with the system
 * (registerAccelerator: false), so typing in a text field never fires a menu item; the screens
 * handle those keys themselves. The design-canvas-only View items (Light mode, Tablet layout,
 * Phone layout) are left out: Spec 7 says they exist only on the design canvas.
 */
'use strict';

/** [label, command, accelerator?, registered?] per menu, in Spec 7 order. */
const MENU = Object.freeze([
  ['File', [
    ['Import…', 'file.import', 'CmdOrCtrl+I'],
    ['Waiting for approval', 'file.waiting-for-approval'],
    ['Import history', 'file.import-history'],
    ['Utilities…', 'file.utilities'],
    ['Delete vault', 'file.delete-vault'],
    ['Settings…', 'file.settings', 'CmdOrCtrl+,'],
  ]],
  ['Filter', [
    ['Filter window…', 'filter.window', 'CmdOrCtrl+F'],
    ['Saved filters…', 'filter.saved'],
    ['Save as album…', 'filter.save-as-album'],
  ]],
  ['View', [
    ['Photo grid', 'view.grid'],
    ['Group by place then day', 'view.group-place-day'],
    ['Large photo', 'view.large-photo', 'Space', false],
    ['Map', 'view.map', 'M', false],
  ]],
  ['Actions', [
    ['Edit', 'actions.edit', 'E', false],
    ['Compare side by side', 'actions.compare', 'C', false],
    ['Underwater fix', 'actions.underwater-fix', 'U', false],
    ['Add to album…', 'actions.add-to-album', 'A', false],
    ['Needs review', 'actions.needs-review'],
    ['Duplicates', 'actions.duplicates'],
    ['Duplicate rules…', 'actions.duplicate-rules'],
    ['Location review', 'actions.location-review'],
    ['Delete marked photos…', 'actions.delete-marked', 'CmdOrCtrl+Delete'],
  ]],
  ['Albums', [
    ['Album editor…', 'albums.editor'],
    ['New album…', 'albums.new'],
    ['Export to a photo frame…', 'albums.export-frame'],
  ]],
  ['Help', [
    ['Help', 'help.help', 'F1'],
    ['Keyboard shortcuts', 'help.shortcuts', 'Shift+/', false],
    ['Copy or Move: your originals', 'help.copy-or-move'],
  ]],
]);

/**
 * The template. send(command) passes a command to the page; quit() ends the app;
 * showLogFolder() opens the app's log folder (Help); isDev adds Reload and Toggle Developer Tools.
 */
function buildMenuTemplate({ send, quit, showLogFolder = () => {}, isDev = false, platform = process.platform }) {
  const template = MENU.map(([label, items]) => ({
    label: platform === 'darwin' ? label : `&${label}`,
    submenu: items.map(([itemLabel, command, accelerator, registered = true]) => ({
      label: itemLabel,
      id: command,
      ...(accelerator ? { accelerator, registerAccelerator: registered } : {}),
      click: () => send(command),
    })),
  }));
  const help = template.find((m) => m.label.replace('&', '') === 'Help');
  help.submenu.push({ type: 'separator' },
    { label: 'Show log folder', id: 'app.show-log-folder', click: () => showLogFolder() });
  const quitItem = { label: 'Quit', id: 'app.quit', accelerator: 'CmdOrCtrl+Q', click: () => quit() };
  if (platform === 'darwin') {
    template.unshift({ label: 'PyPhotoOrganizer', submenu: [quitItem] });
  } else {
    template[0].submenu.push({ type: 'separator' }, quitItem);
  }
  if (isDev) {
    const view = template.find((m) => m.label.replace('&', '') === 'View');
    view.submenu.push({ type: 'separator' },
      { label: 'Reload', id: 'dev.reload', role: 'reload' },
      { label: 'Toggle Developer Tools', id: 'dev.devtools', role: 'toggleDevTools' });
  }
  return template;
}

module.exports = { MENU, buildMenuTemplate };
