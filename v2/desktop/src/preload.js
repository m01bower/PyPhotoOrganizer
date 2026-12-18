/*
 * The preload (C18): the only bridge between the page and the desktop.
 *
 * What: exposes window.pyphotoDesktop.pickFolder(options) (the native folder picker),
 * showLogFolder() (opens the app's log folder: Help › Show log folder) and
 * showPickedFolder(folder) (Export's Show folder: opens a folder the picker returned this session).
 * Why: the page runs sandboxed with no Node; anything else it needs from the desktop is added
 * here deliberately, one function at a time (Spec 5, C18).
 * Outcome: window.pyphotoDesktop has exactly these three functions.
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
  /** Open a folder the picker returned this session. Resolves true when opened; anything else is refused. */
  showPickedFolder: (folder) => ipcRenderer.invoke('pyphoto:show-picked-folder', typeof folder === 'string' ? folder : ''),
}));
