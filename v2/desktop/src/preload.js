/*
 * The preload (C18): the only bridge between the page and the desktop.
 *
 * What: exposes window.pyphotoDesktop.pickFolder(options) (the native folder picker),
 * showLogFolder() (opens the app's log folder: Help › Show log folder) and
 * showPickedFolder(folder) (Export's Show folder: opens a folder the picker returned this session) and
 * openPhotoFile({ photoId, which, how }) (open a photo's original or archive copy in the system viewer,
 * or show it in its folder, CC-056: the page names the photo, never a path; the main process asks the
 * engine for the path and checks it) and showLastExportFolder() (Export's "Show folder" for the last
 * export, any session, CC-061: takes nothing; the main process asks the engine where it went and checks it)
 * and startChoice(action) (the start window's buttons when the library's database is not where the app
 * expects it: one word from a fixed list; answered only for the start window, src/startup.js).
 * Why: the page runs sandboxed with no Node; anything else it needs from the desktop is added
 * here deliberately, one function at a time (Spec 5, C18).
 * and openPhotoWindow(photoId) (Open in its own window, CC-070: the page names one photo; the main process
 * makes the engine address and opens a second locked-down window on it).
 * Outcome: window.pyphotoDesktop has exactly these seven functions.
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
  /** Open a photo's file read only. which: 'original' | 'archive'; how: 'open' | 'folder'. Resolves { ok, reason }. */
  openPhotoFile: (request) => ipcRenderer.invoke('pyphoto:open-photo-file', {
    photoId: request && request.photoId,
    which: request && request.which,
    how: request && request.how,
  }),
  /** Open the folder of the newest export in the file manager. Takes nothing. Resolves { ok, reason }. */
  showLastExportFolder: () => ipcRenderer.invoke('pyphoto:show-last-export-folder'),
  /** The start window's buttons: 'details' | 'try-again' | 'find' | 'start-new' | 'quit'. Resolves the window's state. */
  startChoice: (action) => ipcRenderer.invoke('pyphoto:start-choice', typeof action === 'string' ? action : ''),
  /** Open one photo (or video) in a window of its own. Resolves { ok, reason }. */
  openPhotoWindow: (photoId) => ipcRenderer.invoke('pyphoto:open-photo-window', Number.isSafeInteger(photoId) ? photoId : 0),
}));
