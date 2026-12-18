/*
 * One app per user (C18): Electron's single-instance lock.
 *
 * What: singleInstance(app, getWindow) takes the lock. The first app keeps it and, when the user
 * launches the app again, restores and focuses its window. A second app gets false and quits
 * at once, before it starts an engine.
 * Why: two engines on one library could confuse it; the engine refuses a second opening too
 * (api/library_lock.py), but a second launch should simply bring back the window already open.
 * Outcome: true when this app is the one to run.
 */
'use strict';

function singleInstance(app, getWindow) {
  if (!app.requestSingleInstanceLock()) {
    app.quit();
    return false;
  }
  app.on('second-instance', () => {
    const win = getWindow();
    if (!win || win.isDestroyed()) return;
    if (win.isMinimized()) win.restore();
    if (!win.isVisible()) win.show();
    win.focus();
  });
  return true;
}

module.exports = { singleInstance };
