/*
 * The desktop app's own log file (C18).
 *
 * What: a rotating log, main.log in the app's logs folder (app.getPath('logs')), kept to about
 * MAX_BYTES per file and KEEP files (main.log, main.log.1, main.log.2). Lines are written
 * synchronously, so whatever was logged before a crash is on disk. captureConsole() copies
 * console.log/warn/error into it as well, while they still print as before.
 * Why: the packaged app crashed mid-import with nothing to look at afterwards; every
 * main-process message, engine output line, crash and exit code now lands here.
 * Outcome: plain Node (no Electron imports), so the tests can run it.
 */
'use strict';

const fs = require('fs');
const path = require('path');
const util = require('util');

const MAX_BYTES = 5 * 1024 * 1024;
const KEEP = 3;
const MAX_LINE = 16 * 1024; // one runaway line never fills the file

/**
 * Open (or continue) the log in dir. Returns { file, write(level, ...parts), captureConsole(console), close() }.
 * A log that cannot be written (disk full, no folder) never stops the app: writes are dropped.
 */
function createLog(dir, { name = 'main.log', maxBytes = MAX_BYTES, keep = KEEP, now = () => new Date() } = {}) {
  const file = path.join(dir, name);
  let fd = null;
  let size = 0;

  function open() {
    try {
      fs.mkdirSync(dir, { recursive: true });
      fd = fs.openSync(file, 'a');
      size = fs.fstatSync(fd).size;
    } catch {
      fd = null;
    }
  }

  function rotate() {
    try { fs.closeSync(fd); } catch { /* already closed */ }
    fd = null;
    try {
      fs.rmSync(`${file}.${keep - 1}`, { force: true });
      for (let i = keep - 2; i >= 1; i--) {
        if (fs.existsSync(`${file}.${i}`)) fs.renameSync(`${file}.${i}`, `${file}.${i + 1}`);
      }
      if (keep > 1) fs.renameSync(file, `${file}.1`);
      else fs.rmSync(file, { force: true });
    } catch { /* keep writing to whatever is there */ }
    open();
  }

  function write(level, ...parts) {
    if (fd === null) return;
    let text = parts.map((p) => (typeof p === 'string' ? p : util.inspect(p, { depth: 4, breakLength: Infinity })))
      .join(' ');
    if (text.length > MAX_LINE) text = `${text.slice(0, MAX_LINE)}… (${text.length} characters)`;
    const line = `${now().toISOString()} ${level.padEnd(5)} ${text.replace(/\r?\n/g, '\n    ')}\n`;
    const bytes = Buffer.byteLength(line);
    if (size > 0 && size + bytes > maxBytes) rotate();
    if (fd === null) return;
    try {
      fs.writeSync(fd, line);
      size += bytes;
    } catch { /* dropped */ }
  }

  /** Copy console.log/info/warn/error/debug into the log; they still print to the terminal. */
  function captureConsole(target = console) {
    for (const [method, level] of [['log', 'info'], ['info', 'info'], ['warn', 'warn'], ['error', 'error'],
      ['debug', 'debug']]) {
      const original = target[method].bind(target);
      target[method] = (...args) => {
        write(level, ...args);
        try { original(...args); } catch { /* no terminal */ }
      };
    }
  }

  function close() {
    if (fd !== null) {
      try { fs.closeSync(fd); } catch { /* already closed */ }
      fd = null;
    }
  }

  open();
  return { file, write, captureConsole, close };
}

/**
 * Split a stream's text into lines for onLine, holding at most maxPending characters of an
 * unfinished line (a longer one is passed on in pieces), so a child that never prints a
 * newline cannot grow the buffer without bound. Returns { push(chunk), end() }.
 */
function lineSplitter(onLine, maxPending = 64 * 1024) {
  let pending = '';
  return {
    push(chunk) {
      pending += chunk;
      let nl;
      while ((nl = pending.indexOf('\n')) >= 0) {
        const line = pending.slice(0, nl).replace(/\r$/, '');
        pending = pending.slice(nl + 1);
        onLine(line);
      }
      while (pending.length > maxPending) {
        onLine(pending.slice(0, maxPending));
        pending = pending.slice(maxPending);
      }
    },
    end() {
      if (pending) onLine(pending);
      pending = '';
    },
  };
}

module.exports = { createLog, lineSplitter, MAX_BYTES, KEEP };
