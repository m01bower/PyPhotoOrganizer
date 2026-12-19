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
const { spawn, spawnSync } = require('child_process');
const { lineSplitter } = require('./log');

const DESKTOP_DIR = path.resolve(__dirname, '..');
// Python cannot read inside app.asar; the packaged app unpacks python/ next to it (asarUnpack).
const LAUNCHER = path.join(DESKTOP_DIR, 'python', 'engine_launcher.py')
  .replace(`app.asar${path.sep}`, `app.asar.unpacked${path.sep}`);
const DEFAULT_DB_NAME = 'PyPhotoOrganizer.pyphoto.db';
// The frozen engine (v2/packaging) inside the packaged app: <resources>/engine/pyphoto-engine,
// its screens in <resources>/engine/_internal/screens, ExifTool in <resources>/exiftool.
const ENGINE_EXE_NAME = process.platform === 'win32' ? 'pyphoto-engine.exe' : 'pyphoto-engine';
// The wait for the ready line restarts whenever the engine reports progress ("progress: ..." on its
// output), so a long start-up step such as the safety copy before a schema update never times out
// while it still moves; an engine that goes quiet for this long is given up on.
const READY_TIMEOUT_MS = 60_000;
const STOP_TIMEOUT_MS = 10_000;
// The engine's exit code when another engine already has the library open (api/library_lock.py
// EXIT_ALREADY_OPEN); its first line of standard error is then the plain reason for the user.
const EXIT_ALREADY_OPEN = 3;
// The engine's exit code asking the app to start again: the operator moved the database
// (core/storage/_dbplace.py EXIT_RESTART); the move is finished at the next start.
const EXIT_RESTART = 75;
// The pointer file in the app's settings folder naming the database chosen on the Setup screen
// (CC-059; written by the engine, core/storage/_dbplace.py). The one place that choice is kept.
const POINTER_NAME = 'database-location.json';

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

/** Is this engine output line a progress report from a start-up step that is still working? */
function isProgressLine(line) {
  return /^progress: /.test(String(line));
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

/** The pointer file's content ({ database, move_from }), or null when there is none or it cannot be read. */
function readPointer(userDataDir) {
  if (!userDataDir) return null;
  try {
    const data = JSON.parse(fs.readFileSync(path.join(userDataDir, POINTER_NAME), 'utf8'));
    return data && typeof data.database === 'string' && path.isAbsolute(data.database) ? data : null;
  } catch (e) {
    return null;
  }
}

// Set in the environment of an app started again after an engine died with a database move pending,
// so that start never starts again by itself a second time (no relaunch loop).
const RELAUNCHED_ENV = 'PYPHOTO_RELAUNCHED_FOR_MOVE';

/**
 * What the app does when its engine exits on its own: 'restart' for EXIT_RESTART (a database move,
 * CC-059); 'recover' when it died some other way while the pointer file still names a move to finish
 * and this app was not itself started by such a recovery (the move is finished at the next start, so
 * starting again is the safe way out, once); otherwise null (the engine stopped unexpectedly).
 */
function afterExit({ code }, pointer, env = process.env) {
  if (code === EXIT_RESTART) return 'restart';
  if (code !== 0 && pointer && pointer.move_from && !env[RELAUNCHED_ENV]) return 'recover';
  return null;
}

/** Where the database is and how it was found (low level; the start-up decision is startup.js decideStart): --db or PYPHOTO_DB ("given"), the pointer file the
 * Setup screen wrote ("pointer", CC-059), else a default file in the app's user-data folder ("default").
 * pending: a move the engine finishes at this start (the file is not there yet, which is not a first run). */
function resolveDb(argv = [], env = process.env, userDataDir) {
  const given = argValue(argv, '--db') || env.PYPHOTO_DB;
  if (given) return { path: path.resolve(given), source: 'given', pending: false };
  if (!userDataDir) throw new Error('no database given and no user-data folder to put one in');
  const pointer = readPointer(userDataDir);
  if (pointer) return { path: path.resolve(pointer.database), source: 'pointer', pending: !!pointer.move_from };
  return { path: path.join(userDataDir, DEFAULT_DB_NAME), source: 'default', pending: false };
}

/** The database file: --db, PYPHOTO_DB, the pointer file, else a default file in the app's user-data folder. */
function resolveDbPath(argv = [], env = process.env, userDataDir) {
  return resolveDb(argv, env, userDataDir).path;
}

/** The built screens folder (v2/screens/dist), or null when the screens are not built yet. */
function resolveScreensDir(engineDir, argv = [], env = process.env, defaultRel = path.join('screens', 'dist')) {
  const given = argValue(argv, '--screens') || env.PYPHOTO_SCREENS;
  const dir = path.resolve(given || path.join(engineDir, defaultRel));
  return fs.existsSync(path.join(dir, 'index.html')) ? dir : null;
}

/**
 * Which engine to run: the frozen one or Python with the engine's source folder.
 *
 * Order: --engine-exe / PYPHOTO_ENGINE_EXE (a frozen engine program); then --engine-dir,
 * --python or their variables (the source engine, as in development); then, in the packaged
 * app, the frozen engine shipped in resourcesPath; else this repository's v2/ with its .venv.
 * Returns { kind: 'frozen', exe, engineDir, screensDir, exiftoolDir } or
 * { kind: 'python', python, engineDir, screensDir, exiftoolDir: null }.
 */
function resolveEngine(argv = [], env = process.env, { isPackaged = false, resourcesPath = null } = {}) {
  const explicitExe = argValue(argv, '--engine-exe') || env.PYPHOTO_ENGINE_EXE;
  const explicitSource = argValue(argv, '--engine-dir') || env.PYPHOTO_ENGINE_DIR ||
    argValue(argv, '--python') || env.PYPHOTO_PYTHON;
  const bundled = isPackaged && resourcesPath ? path.join(resourcesPath, 'engine', ENGINE_EXE_NAME) : null;
  let exe = null;
  if (explicitExe) exe = path.resolve(explicitExe);
  else if (!explicitSource && bundled && fs.existsSync(bundled)) exe = bundled;
  if (exe) {
    const engineDir = path.dirname(exe);
    const given = argValue(argv, '--exiftool-dir') || env.PYPHOTO_EXIFTOOL_DIR;
    const exiftoolDir = given ? path.resolve(given)
      : path.join(exe === bundled ? resourcesPath : path.dirname(engineDir), 'exiftool');
    return { kind: 'frozen', exe, engineDir,
             screensDir: resolveScreensDir(path.join(engineDir, '_internal'), argv, env, 'screens'),
             exiftoolDir: fs.existsSync(exiftoolDir) ? exiftoolDir : null };
  }
  const engineDir = resolveEngineDir(argv, env);
  return { kind: 'python', python: resolvePython(engineDir, argv, env), engineDir,
           screensDir: resolveScreensDir(engineDir, argv, env), exiftoolDir: null };
}

/**
 * Can the bundled ExifTool run here? It is the Perl distribution, so it needs the system perl.
 *
 * Returns { use, version, message }: use is true when the engine should find the bundled copy
 * first on its PATH. When it cannot run, message says what to do; the system exiftool, if
 * there is one, is used instead.
 */
function checkExiftool(exiftoolDir, env = process.env) {
  if (!exiftoolDir) return { use: false, version: null, message: null };
  const script = path.join(exiftoolDir, process.platform === 'win32' ? 'exiftool.exe' : 'exiftool');
  const run = spawnSync(script, ['-ver'], { encoding: 'utf8', timeout: 15_000, windowsHide: true,
                                             env: { ...env, LD_LIBRARY_PATH: '' } });
  const version = run.status === 0 ? run.stdout.trim() : null;
  if (version) return { use: true, version, message: null };
  const system = whichOnPath('exiftool', env);
  if (system) {
    return { use: false, version: null,
             message: `The bundled ExifTool cannot run here (it needs Perl); using ${system} instead.` };
  }
  return { use: false, version: null,
           message: 'ExifTool cannot run: it needs Perl, which is not installed. Install the "perl" ' +
                    'package (for example `sudo apt install perl`) and start PyPhotoOrganizer again. ' +
                    'Until then, imports and writing photo details will not work.' };
}

function whichOnPath(name, env = process.env) {
  for (const dir of String(env.PATH || '').split(path.delimiter)) {
    if (!dir) continue;
    const candidate = path.join(dir, name);
    try {
      fs.accessSync(candidate, fs.constants.X_OK);
      return candidate;
    } catch { /* not here */ }
  }
  return null;
}

/**
 * Is this file a PyPhotoOrganizer database? Asks the engine program (--check-db: opened read only,
 * user_version and a known table checked; nothing written), for the start window's "Find it...".
 * found: resolveEngine()'s answer. Resolves { ok: true, user_version } or { ok: false, problem }.
 */
function checkDatabaseFile(found, file, timeoutMs = 60_000) {
  const env = { ...process.env, PYTHONUNBUFFERED: '1', PYTHONDONTWRITEBYTECODE: '1' };
  if (found.kind === 'frozen') {
    for (const k of ['PYTHONHOME', 'PYTHONPATH', 'PYTHONSTARTUP', 'PYTHONUSERBASE']) delete env[k];
  }
  const [command, args, cwd] = found.kind === 'frozen'
    ? [found.exe, ['--check-db', file], path.dirname(found.exe)]
    : [found.python, ['-u', LAUNCHER, '--check-db', file], found.engineDir];
  return new Promise((resolve) => {
    let out = '';
    let child;
    try {
      child = spawn(command, args, { cwd, env, stdio: ['ignore', 'pipe', 'pipe'], windowsHide: true });
    } catch (e) {
      resolve({ ok: false, problem: `The file could not be checked (${e.message}).` });
      return;
    }
    const timer = setTimeout(() => child.kill('SIGKILL'), timeoutMs);
    child.stdout.setEncoding('utf8');
    child.stdout.on('data', (c) => { out += c; });
    child.stderr.on('data', () => {});
    child.once('error', (e) => { clearTimeout(timer); resolve({ ok: false, problem: `The file could not be checked (${e.message}).` }); });
    child.once('close', () => {
      clearTimeout(timer);
      const line = out.split('\n').map((l) => l.trim()).filter((l) => l.startsWith('{')).pop();
      try {
        const r = JSON.parse(line);
        resolve(r && r.ok === true ? { ok: true, user_version: r.user_version }
          : { ok: false, problem: String((r && r.problem) || 'The file could not be checked.') });
      } catch {
        resolve({ ok: false, problem: 'The file could not be checked.' });
      }
    });
  });
}

/**
 * Start the engine and wait for its ready line.
 *
 * opts: python and engineDir (the source engine), or exe (the frozen engine program, run from
 * its own folder); dbPath, createDb (make the database if missing), standins ('all' or a comma
 * list), screensDir (or null), exiftoolDir (put first on the engine's PATH, or null), port
 * (0 = free), timeoutMs (restarted by each progress line), onLog(line) for engine output.
 * Resolves to { ready, child, stop(), exited } where exited is a promise of { code, signal }.
 */
/** <resources>/ffmpeg when it holds the ffmpeg program (the frozen engine is <resources>/engine/<exe>), else null. */
function bundledFfmpegDir(exe) {
  const dir = path.join(path.dirname(path.dirname(exe)), 'ffmpeg');
  return fs.existsSync(path.join(dir, process.platform === 'win32' ? 'ffmpeg.exe' : 'ffmpeg')) ? dir : null;
}

function startEngine(opts) {
  const { python, exe, engineDir, dbPath, dbSource = null, createDb = false, standins, screensDir, exiftoolDir = null,
          port = 0, timeoutMs = READY_TIMEOUT_MS, onLog = () => {} } = opts;
  const engineArgs = ['--db', dbPath, '--port', String(port)];
  if (standins) engineArgs.push('--standins', standins);
  if (screensDir) engineArgs.push('--screens', screensDir);
  const args = exe ? ['--watch-stdin'] : ['-u', LAUNCHER, '--watch-stdin'];
  if (createDb) args.push('--create-db');
  args.push('--', ...engineArgs);
  const command = exe || python;

  const env = { ...process.env, PYTHONUNBUFFERED: '1', PYTHONDONTWRITEBYTECODE: '1' };
  delete env.PYPHOTO_STANDINS; // only the --standins argument decides
  // How the database was found (CC-059): only one the app found itself may be moved by the engine.
  if (dbSource) env.PYPHOTO_DB_SOURCE = dbSource;
  else delete env.PYPHOTO_DB_SOURCE;
  if (exe) {
    // The frozen engine must not pick up a Python installation's settings.
    for (const k of ['PYTHONHOME', 'PYTHONPATH', 'PYTHONSTARTUP', 'PYTHONUSERBASE']) delete env[k];
  }
  if (exiftoolDir) env.PATH = [exiftoolDir, env.PATH].filter(Boolean).join(path.delimiter);
  // The bundled ffmpeg (CC-075: videos converted on play, video thumbnails), beside the frozen engine's folder:
  // first on its PATH when the build carried one; else the computer's own ffmpeg, if any, is used.
  const ffmpegDir = exe ? bundledFfmpegDir(exe) : null;
  if (ffmpegDir) env.PATH = [ffmpegDir, env.PATH].filter(Boolean).join(path.delimiter);
  const child = spawn(command, args, { cwd: exe ? path.dirname(exe) : engineDir, env,
                                       stdio: ['pipe', 'pipe', 'pipe'], windowsHide: true });
  // Closing stdin of an engine that already died raises EPIPE on the stream; unhandled, that
  // would be an uncaught exception in the Electron main process.
  child.stdin.on('error', () => {});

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
    const fail = (err) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      stop();
      err.engineOutput = tail.join('\n');
      reject(err);
    };
    let timer = null;
    const wait = () => {
      clearTimeout(timer);
      timer = setTimeout(() => fail(new Error(`the engine did not start within ${timeoutMs / 1000} s`)),
                         timeoutMs);
    };
    wait();
    const heard = (line) => { if (!settled && isProgressLine(line)) wait(); };

    // Output is split into lines with a bounded buffer: a long job's output never piles up here.
    const out = lineSplitter((line) => {
      if (settled) { remember(line); return; }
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
        heard(line);
        remember(line);
      }
    });
    const err = lineSplitter((line) => { if (line) { heard(line); remember(line); } });
    child.stdout.setEncoding('utf8');
    child.stdout.on('data', (chunk) => out.push(chunk));
    child.stdout.on('end', () => out.end());
    child.stderr.setEncoding('utf8');
    child.stderr.on('data', (chunk) => err.push(chunk));
    child.stderr.on('end', () => err.end());
    child.once('error', (e) => fail(new Error(`cannot run ${command}: ${e.message}`)));
    child.once('exit', (code, signal) => fail(startupError(code, signal, tail)));
  });
}

/**
 * Why the engine stopped before it was ready. The library already open elsewhere is said in the
 * engine's own plain words (error.plain: show only the message); anything else names the exit
 * and the last lines of output.
 */
function startupError(code, signal, tail) {
  if (code === EXIT_ALREADY_OPEN) {
    const reason = tail.find((line) => line.startsWith('PyPhotoOrganizer is already open'));
    if (reason) return Object.assign(new Error(reason), { plain: true });
  }
  return new Error(`the engine stopped before it was ready (exit ${code === null ? signal : code})` +
    (tail.length ? `:\n${tail.slice(-10).join('\n')}` : ''));
}

/** The text of a start-up error dialog: plain errors alone, others with the engine's last output. */
function errorDetail(error) {
  if (error.plain || !error.engineOutput) return error.message;
  return `${error.message}\n\n${error.engineOutput.slice(-2000)}`;
}

// Starting the app again (CC-059's database move). Inside an AppImage, Electron's app.relaunch()
// cannot work: it hands the restart to a helper copy of the app's own binary, which lives in the
// AppImage's temporary mount, and that mount disappears when this app exits, taking the helper
// with it. So inside an AppImage the restart is a small detached shell that waits for this
// process to end, then starts the AppImage file (APPIMAGE) again with the same arguments.
// Outside an AppImage, app.relaunch() is used as before.
function relaunchOptions(env, argv) {
  const args = argv.slice(1);
  if (env.APPIMAGE) return { execPath: env.APPIMAGE, args };
  return { args };
}

const WAIT_THEN_START = 'while kill -0 "$1" 2>/dev/null; do sleep 0.2; done; shift; exec "$@"';

// The shell command that restarts an AppImage: [program, args] for child_process.spawn.
function appImageRestartCommand(env, argv, pid) {
  const { execPath, args } = relaunchOptions(env, argv);
  return ['/bin/sh', ['-c', WAIT_THEN_START, 'pyphoto-restart', String(pid), execPath, ...args]];
}

// Start the app again after it exits. spawn and relaunch are passed in so tests can watch them.
function restartApp({ env, argv, pid, spawn, relaunch }) {
  if (env.APPIMAGE) {
    const [cmd, cmdArgs] = appImageRestartCommand(env, argv, pid);
    const child = spawn(cmd, cmdArgs, { detached: true, stdio: 'ignore', env });
    child.unref();
    return 'appimage';
  }
  relaunch(relaunchOptions(env, argv));
  return 'electron';
}

module.exports = { checkDatabaseFile, relaunchOptions, appImageRestartCommand, restartApp, startupError, errorDetail, EXIT_ALREADY_OPEN, EXIT_RESTART, POINTER_NAME, RELAUNCHED_ENV, afterExit, parseReadyLine, isProgressLine, argValue, resolveEngineDir, resolvePython, resolveDbPath, resolveDb, readPointer,
                   resolveScreensDir, resolveEngine, checkExiftool, startEngine, bundledFfmpegDir, DEFAULT_DB_NAME,
                   ENGINE_EXE_NAME, LAUNCHER };
