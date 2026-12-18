/*
 * The window watchdog (C18): a stuck or broken window is never silent.
 *
 * What: recentCalls() keeps the last few engine calls the window made (function, status, time);
 * hangWatch() is told when the window stops and starts responding, and once it has stayed stuck
 * for HANG_MS it asks (once per hang) what to do.
 * Why: the editor once seemed to freeze with nothing in the log; now the log names the moment and
 * the calls just before it, and the user is offered a reload instead of having to kill the app.
 * Outcome: plain Node (no Electron imports), so the tests can run it; main.js wires it up.
 */
'use strict';

const HANG_MS = 10000;
const KEEP_CALLS = 8;

/** The last `keep` engine calls: add(url, status) and words() ("edits/get_edits 200 at 19:27:31.177"). */
function recentCalls(keep = KEEP_CALLS, now = () => new Date()) {
  const calls = [];
  return {
    add(url, status) {
      const m = /\/api\/v1\/([\w]+\/[\w]+)/.exec(url);
      if (!m) return;
      calls.push(`${m[1]} ${status} at ${now().toISOString().slice(11, 23)}`);
      if (calls.length > keep) calls.shift();
    },
    words: () => (calls.length ? calls.join('; ') : 'none'),
  };
}

/**
 * Watch one window: unresponsive() starts the clock, responsive() stops it. After `hangMs` still
 * stuck, onLongHang() is called once for that hang.
 */
function hangWatch({ onLongHang, hangMs = HANG_MS, timers = { setTimeout, clearTimeout } }) {
  let timer = null;
  const stop = () => {
    if (timer) timers.clearTimeout(timer);
    timer = null;
  };
  return {
    unresponsive() {
      if (timer) return;
      timer = timers.setTimeout(() => {
        timer = null;
        onLongHang();
      }, hangMs);
    },
    responsive: stop,
    stop,
  };
}

module.exports = { recentCalls, hangWatch, HANG_MS };
