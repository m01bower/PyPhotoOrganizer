/*
 * The engine launcher (C18): starts the Python engine as a child process, waits for its one
 * ready line and stops it again.
 *
 * What: plain Node (no Electron imports) so the tests can run it against the real engine.
 * Why: the desktop app and the engine are separate processes that meet only at the engine's
 * 127.0.0.1 address (Stack decisions SD-15); the wrapper must start exactly one engine and
 * stop exactly the one it started.
 * Outcome: startEngine() resolves to { ready, stop, child } once the engine listens.
 */
'use strict';

const fs = require('fs');
const path = require('path');
const { spawn } = require('child_process');

const DESKTOP_DIR = path.resolve(__dirname, '..');
// Python cannot read inside app.asar; the packaged app unpacks python/ next to it (asarUnpack).
const LAUNCHER = path.join(DESKTOP_DIR, 'python', 'engine_launcher.py')
  .replace(`app.asar${path.sep}`, `app.asar.unpacked${path.sep}`);
const DEFAULT_DB_NAME = 'PyPhotoOrganizer.pyphoto.db';
const READY_TIMEOUT_MS = 60_000;
const STOP_TIMEOUT_MS = 10_000;

/** Parse one line of engine output; returns the ready event, or null for any other line. */
function parseReadyLine(line) {
  const text = String(line).trim();
  if (!text.startsWith('{')) return null;
  let msg;
  try {
    msg = JSON.parse(text);
  } catch {
    return null;
  }
  if (!msg || msg.event !== 'ready') return null;
  for (const k of ['url', 'port', 'key', 'launch_url']) {
    if (msg[k] === undefined || msg[k] === null || msg[k] === '') {
      throw new Error(`engine ready line is missing "${k}"`);
    }
  }
  const url = new URL(msg.url);
  const launch = new URL(msg.launch_url);
  if (url.hostname !== '127.0.0.1' || launch.origin !== url.origin) {
    throw new Error(`engine ready line names an address that is not this computer: ${msg.url}`);
  }
  return { url: msg.url, port: Number(msg.port), key: String(msg.key), launchUrl: msg.launch_url,
           origin: url.origin };
}

/** Read "--name value" or "--name=value" from an argument list. */
function argValue(argv, name) {
  for (let i = 0; i < argv.length; i++) {
    if (argv[i] === name && i + 1 < argv.length) return argv[i + 1];
    if (argv[i].startsWith(name + '=')) return argv[i].slice(name.length + 1);
  }
  return undefined;
}

/** The engine folder (v2/): --engine-dir, PYPHOTO_ENGINE_DIR, else this repository's v2/. */
function resolveEngineDir(argv = [], env = process.env) {
  const given = argValue(argv, '--engine-dir') || env.PYPHOTO_ENGINE_DIR;
  return path.resolve(given || path.join(DESKTOP_DIR, '..'));
}

/** The Python to run: --python, PYPHOTO_PYTHON, else the nearest .venv above the engine, else python3. */
function resolvePython(engineDir, argv = [], env = process.env) {
  const given = argValue(argv, '--python') || env.PYPHOTO_PYTHON;
  if (given) return given;
  const rel = process.platform === 'win32' ? path.join('.venv', 'Scripts', 'python.exe') : path.join('.venv', 'bin', 'python');
  let dir = path.resolve(engineDir);
  for (;;) {
    const candidate = path.join(dir, rel);
    if (fs.existsSync(candidate)) return candidate;
    const up = path.dirname(dir);
    if (up === dir) break;
    dir = up;
  }
  return process.platform === 'win32' ? 'python' : 'python3';
}

/** The database file: --db, PYPHOTO_DB, else a default file in the app's user-data folder. */
function resolveDbPath(argv = [], env = process.env, userDataDir) {
  const given = argValue(argv, '--db') || env.PYPHOTO_DB;
  if (given) return path.resolve(given);
  if (!userDataDir) throw new Error('no database given and no user-data folder to put one in');
  return path.join(userDataDir, DEFAULT_DB_NAME);
}

/** The built screens folder (v2/screens/dist), or null when the screens are not built yet. */
function resolveScreensDir(engineDir, argv = [], env = process.env) {
  const given = argValue(argv, '--screens') || env.PYPHOTO_SCREENS;
  const dir = path.resolve(given || path.join(engineDir, 'screens', 'dist'));
  return fs.existsSync(path.join(dir, 'index.html')) ? dir : null;
}

/**
 * Start the engine and wait for its ready line.
 *
 * opts: python, engineDir, dbPath, createDb (make the database if missing), standins ('all' or
 * a comma list), screensDir (or null), port (0 = free), timeoutMs, onLog(line) for engine output.
 * Resolves to { ready, child, stop(), exited } where exited is a promise of { code, signal }.
 */
function startEngine(opts) {
  const { python, engineDir, dbPath, createDb = false, standins, screensDir, port = 0,
          timeoutMs = READY_TIMEOUT_MS, onLog = () => {} } = opts;
  const engineArgs = ['--db', dbPath, '--port', String(port)];
  if (standins) engineArgs.push('--standins', standins);
  if (screensDir) engineArgs.push('--screens', screensDir);
  const args = ['-u', LAUNCHER, '--watch-stdin'];
  if (createDb) args.push('--create-db');
  args.push('--', ...engineArgs);

  const env = { ...process.env, PYTHONUNBUFFERED: '1', PYTHONDONTWRITEBYTECODE: '1' };
  delete env.PYPHOTO_STANDINS; // only the --standins argument decides
  const child = spawn(python, args, { cwd: engineDir, env, stdio: ['pipe', 'pipe', 'pipe'],
                                      windowsHide: true });

  const exited = new Promise((resolve) => {
    child.once('exit', (code, signal) => resolve({ code, signal }));
  });
  const tail = [];
  const remember = (line) => {
    tail.push(line);
    if (tail.length > 40) tail.shift();
    onLog(line);
  };

  let stopping = null;
  function stop() {
    if (stopping) return stopping;
    stopping = (async () => {
      if (child.exitCode !== null || child.signalCode !== null) return exited;
      // Ask nicely: closing stdin makes the launcher stop the engine like Ctrl+C, which runs
      // runtime.stop_engine(). If that does not work, SIGINT (Ctrl+C) itself after a grace
      // period; not SIGTERM, which uvicorn re-raises after its shutdown with the default action,
      // killing the process before runtime.stop_engine() runs. SIGKILL is the last resort.
      try { child.stdin.end(); } catch { /* already closed */ }
      const alive = () => child.exitCode === null && child.signalCode === null;
      const term = setTimeout(() => { if (alive()) child.kill(process.platform === 'win32' ? undefined : 'SIGINT'); }, STOP_TIMEOUT_MS / 2);
      const timer = setTimeout(() => { if (alive()) child.kill('SIGKILL'); }, STOP_TIMEOUT_MS);
      const result = await exited;
      clearTimeout(term);
      clearTimeout(timer);
      return result;
    })();
    return stopping;
  }

  return new Promise((resolve, reject) => {
    let settled = false;
    let buffered = '';
    const fail = (err) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      stop();
      err.engineOutput = tail.join('\n');
      reject(err);
    };
    const timer = setTimeout(() => fail(new Error(`the engine did not start within ${timeoutMs / 1000} s`)),
                             timeoutMs);

    child.stdout.setEncoding('utf8');
    child.stdout.on('data', (chunk) => {
      buffered += chunk;
      let nl;
      while ((nl = buffered.indexOf('\n')) >= 0) {
        const line = buffered.slice(0, nl);
        buffered = buffered.slice(nl + 1);
        if (settled) { remember(line); continue; }
        let ready;
        try {
          ready = parseReadyLine(line);
        } catch (e) {
          fail(e);
          return;
        }
        if (ready) {
          settled = true;
          clearTimeout(timer);
          resolve({ ready, child, stop, exited });
        } else {
          remember(line);
        }
      }
    });
    child.stderr.setEncoding('utf8');
    child.stderr.on('data', (chunk) => chunk.split('\n').filter(Boolean).forEach(remember));
    child.once('error', (e) => fail(new Error(`cannot run ${python}: ${e.message}`)));
    child.once('exit', (code, signal) => fail(new Error(
      `the engine stopped before it was ready (exit ${code === null ? signal : code})` +
      (tail.length ? `:\n${tail.slice(-10).join('\n')}` : ''))));
  });
}

module.exports = { parseReadyLine, argValue, resolveEngineDir, resolvePython, resolveDbPath,
                   resolveScreensDir, startEngine, DEFAULT_DB_NAME, LAUNCHER };
