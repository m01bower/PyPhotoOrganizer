/*
 * The preload (C18): the only bridge between the page and the desktop.
 *
 * What: exposes window.pyphotoDesktop.pickFolder(options) (the native folder picker) and
 * showLogFolder() (opens the app's log folder: Help › Show log folder), and passes menu bar
 * commands to the page as a DOM event, `pyphoto:menu` with the command in detail.
 * Why: the page runs sandboxed with no Node; anything else it needs from the desktop is added
 * here deliberately, one function at a time (Spec 5, C18).
 * Outcome: window.pyphotoDesktop has exactly these two functions; menu commands arrive as events.
 */
'use strict';
const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('pyphotoDesktop', Object.freeze({
  /** Ask for one folder. Resolves to its path, or null when cancelled. options: { title, defaultPath } */
  pickFolder: (options) => ipcRenderer.invoke('pyphoto:pick-folder', {
    title: options && typeof options.title === 'string' ? options.title : undefined,
    defaultPath: options && typeof options.defaultPath === 'string' ? options.defaultPath : undefined,
  }),
  /** Open the folder holding the app's log (main.log) in the file manager. Takes nothing. */
  showLogFolder: () => ipcRenderer.invoke('pyphoto:show-log-folder'),
}));

ipcRenderer.on('pyphoto:menu', (_event, command) => {
  if (typeof command === 'string') {
    window.dispatchEvent(new CustomEvent('pyphoto:menu', { detail: command }));
  }
});
