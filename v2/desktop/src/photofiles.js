/*
 * Open a photo's files in the system viewer (C18; CC-056): the checks, apart from Electron.
 *
 * What: checkRequest() accepts only { photoId, which: 'original' | 'archive', how: 'open' | 'folder' }
 * from the page; checkedFile() takes the engine's answer (archive/get_photo_files) and returns the
 * file to open only when it is an existing regular file, and for the archive copy only when its real
 * path (symlinks followed) lies inside the disk folder the engine named.
 * Why: the page never hands the desktop a path; the main process asks the engine and checks the
 * disk itself before calling shell (read-only opens: nothing is written, moved or locked).
 * Outcome: main.js's openPhotoFile handler; test/photofiles.test.js. Plain Node, no Electron.
 */
'use strict';

const fs = require('fs');
const path = require('path');

const WHICH = new Set(['original', 'archive']);
const HOW = new Set(['open', 'folder']);

/** The page's request in normal form, or null for anything else. */
function checkRequest(request) {
  if (!request || typeof request !== 'object') return null;
  const { photoId, which, how } = request;
  if (!Number.isSafeInteger(photoId) || photoId <= 0) return null;
  if (!WHICH.has(which) || !HOW.has(how)) return null;
  return { photoId, which, how };
}

function realFile(p) {
  try {
    const real = fs.realpathSync(p);
    return fs.statSync(real).isFile() ? real : null;
  } catch {
    return null;
  }
}

/**
 * The file to open, as { file } (its real path), or { reason }: 'unknown' (no path, or this computer
 * does not know its disk), 'missing' (no regular file there), 'outside' (the archive copy leads out
 * of its disk folder).
 */
function checkedFile(files, which) {
  const entry = files && (which === 'original' ? files.original : files.copy);
  if (!entry || typeof entry.path !== 'string' || !path.isAbsolute(entry.path)) return { reason: 'unknown' };
  const file = realFile(entry.path);
  if (!file) return { reason: 'missing' };
  if (which === 'archive') {
    if (typeof entry.root !== 'string' || !path.isAbsolute(entry.root)) return { reason: 'unknown' };
    let root;
    try {
      root = fs.realpathSync(entry.root);
    } catch {
      return { reason: 'missing' };
    }
    if (!file.startsWith(root.endsWith(path.sep) ? root : root + path.sep)) return { reason: 'outside' };
  }
  return { file };
}

module.exports = { checkRequest, checkedFile };
