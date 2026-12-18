/*
 * The start-up decision (C18): which database the app opens, decided before the engine opens anything.
 *
 * What: decideStart() reads the pointer file the Setup screen writes (CC-059) and looks at the disk;
 * it returns one case. Only a true first start ('first-start') or a database named on the command line
 * ('given') may make a new database. A database the pointer names that is not there ('missing'), or a
 * pointer that cannot be read ('unreadable'), is never replaced by an empty one: the app asks the
 * operator (src/placeholder/start.html). The helpers change the pointer file only for a choice the
 * operator made, and keep a copy of what they replace.
 * Why: the operator's rule: "it must be able to start fresh or not at all". Before this, a pointer naming
 * a database on a disk that was not connected made a new, empty library there (and an unreadable pointer
 * fell back to the settings folder's default file), so the app looked like every photo was gone.
 * Outcome: main.js starts the engine only for 'given', 'first-start', 'default', 'pointer', 'move-done'
 * and 'move-pending', and passes createDb only for 'given' and 'first-start'.
 * Plain Node (no Electron imports), so node --test covers every case.
 */
'use strict';

const fs = require('fs');
const path = require('path');
const { argValue, DEFAULT_DB_NAME, POINTER_NAME } = require('./engine');

/** Cases that start the engine; the rest wait for the operator's choice. */
const STARTS = Object.freeze(['given', 'first-start', 'default', 'pointer', 'move-done', 'move-pending']);

/** A regular file there now? A disk that is gone or cannot be read counts as not there. */
function fileThere(file, fsys = fs) {
  try {
    return fsys.statSync(file).isFile();
  } catch {
    return false;
  }
}

/**
 * The start-up case. Returns { case, path, source, pending, createDb, pointerFile, moveFrom?, problem?,
 * pointerText? }:
 *   given        --db or PYPHOTO_DB: as before (made when missing; development and servers)
 *   first-start  no pointer file and no default database: make it, Setup runs (case 1)
 *   default      no pointer file, the default database is there: start (case 2)
 *   pointer      the pointer's database is there: start (case 2)
 *   move-done    a move whose source is gone but whose target is there: clear move_from, start (case 4)
 *   move-pending a move whose source is there: the engine runs the move (case 4)
 *   missing      the pointer's database is not there (and no move can make it): ask (cases 3 and 4)
 *   unreadable   the pointer file cannot be read or makes no sense: ask (case 5)
 */
function decideStart(argv = [], env = process.env, userDataDir, fsys = fs) {
  const given = argValue(argv, '--db') || env.PYPHOTO_DB;
  if (given) return { case: 'given', path: path.resolve(given), source: 'given', pending: false, createDb: true, pointerFile: null };
  if (!userDataDir) throw new Error('no database given and no user-data folder to put one in');
  const pointerFile = path.join(userDataDir, POINTER_NAME);
  const defaultDb = path.join(userDataDir, DEFAULT_DB_NAME);
  const unreadable = (problem, pointerText = null) => ({ case: 'unreadable', path: null, source: 'pointer', pending: false,
    createDb: false, pointerFile, problem, pointerText });

  let text = null;
  try {
    text = fsys.readFileSync(pointerFile, 'utf8');
  } catch (e) {
    if (e.code !== 'ENOENT') return unreadable(`The file could not be opened (${e.code || e.message}).`);
  }
  if (text === null) {
    const there = fileThere(defaultDb, fsys);
    return { case: there ? 'default' : 'first-start', path: defaultDb, source: 'default', pending: false,
             createDb: !there, pointerFile };
  }
  let data;
  try {
    data = JSON.parse(text);
  } catch {
    return unreadable(text.trim() ? 'The file is damaged: it is not written the way PyPhotoOrganizer writes it.'
      : 'The file is empty.', text);
  }
  if (!data || typeof data !== 'object' || Array.isArray(data) || typeof data.database !== 'string' ||
      !path.isAbsolute(data.database)) {
    return unreadable('The file does not name a database.', text);
  }
  if (data.move_from !== undefined && data.move_from !== null &&
      (typeof data.move_from !== 'string' || !path.isAbsolute(data.move_from))) {
    return unreadable('The file names a move it cannot finish.', text);
  }
  const db = path.resolve(data.database);
  const base = { path: db, source: 'pointer', pending: false, createDb: false, pointerFile };
  if (data.move_from) {
    const from = path.resolve(data.move_from);
    if (fileThere(from, fsys)) return { ...base, case: 'move-pending', pending: true, moveFrom: from };
    if (fileThere(db, fsys)) return { ...base, case: 'move-done', moveFrom: from };
    return { ...base, case: 'missing', moveFrom: from };
  }
  return { ...base, case: fileThere(db, fsys) ? 'pointer' : 'missing' };
}

/** Does this case start the engine (true), or wait for the operator (false)? */
function starts(decision) {
  return STARTS.includes(decision.case);
}

/** The one log line saying which case applied. */
function startLogLine(d) {
  switch (d.case) {
    case 'given': return `start-up: given: the database was named with --db or PYPHOTO_DB: ${d.path}`;
    case 'first-start': return `start-up: case 1, first start: no pointer file and no database; making ${d.path}, Setup runs`;
    case 'default': return `start-up: case 2, the default database is there: ${d.path}`;
    case 'pointer': return `start-up: case 2, the pointer's database is there: ${d.path}`;
    case 'move-done': return `start-up: case 4, the move already happened (${d.moveFrom} is gone, ${d.path} is there); clearing move_from`;
    case 'move-pending': return `start-up: case 4, a move is pending from ${d.moveFrom} to ${d.path}; the engine moves it`;
    case 'missing': return d.moveFrom
      ? `start-up: case 4, both missing (${d.moveFrom} and ${d.path}); treated as case 3, nothing is made, asking the operator`
      : `start-up: case 3, the pointer's database is missing: ${d.path}; nothing is made, asking the operator`;
    case 'unreadable': return `start-up: case 5, the pointer file ${d.pointerFile} cannot be read (${d.problem}); asking the operator`;
    default: return `start-up: ${d.case}`;
  }
}

/** A time stamp for kept copies: 20261218-145211. */
function stamp(now = new Date()) {
  const p = (n) => String(n).padStart(2, '0');
  return `${now.getFullYear()}${p(now.getMonth() + 1)}${p(now.getDate())}-${p(now.getHours())}${p(now.getMinutes())}${p(now.getSeconds())}`;
}

/** Write the pointer file whole (a .part file renamed into place), as the engine does. */
function writePointer(pointerFile, data, fsys = fs) {
  fsys.mkdirSync(path.dirname(pointerFile), { recursive: true });
  const part = `${pointerFile}.part`;
  fsys.writeFileSync(part, JSON.stringify(data, null, 2) + '\n', 'utf8');
  fsys.renameSync(part, pointerFile);
}

/**
 * Keep a copy of an unreadable pointer file beside it (database-location.json.unreadable-<time>), once:
 * an identical copy already kept is reused. Returns the copy's path, or null when there is nothing to copy.
 */
function keepBadPointer(pointerFile, fsys = fs, now = new Date()) {
  let bytes;
  try {
    bytes = fsys.readFileSync(pointerFile);
  } catch {
    return null;
  }
  const dir = path.dirname(pointerFile);
  const prefix = `${path.basename(pointerFile)}.unreadable-`;
  for (const name of fsys.readdirSync(dir).filter((n) => n.startsWith(prefix)).sort()) {
    try {
      if (fsys.readFileSync(path.join(dir, name)).equals(bytes)) return path.join(dir, name);
    } catch { /* look at the next */ }
  }
  const copy = path.join(dir, prefix + stamp(now));
  fsys.writeFileSync(copy, bytes, { flag: 'wx' });
  return copy;
}

/**
 * Set the pointer file aside for the operator's "Start a new, empty library": renamed to
 * database-location.json.before-new-<time> (kept, never deleted), so the next decision is a first start.
 * Returns the kept file's path, or null when there was no pointer file.
 */
function setAsidePointer(pointerFile, fsys = fs, now = new Date()) {
  if (!fsys.existsSync(pointerFile)) return null;
  const kept = `${pointerFile}.before-new-${stamp(now)}`;
  fsys.renameSync(pointerFile, kept);
  return kept;
}

// The files that belong to a database: SQLite's -wal and -shm, the library lock and the backup journal
// folder. They move with it under the same new name, so the kept database still opens with its WAL.
const COMPANIONS = ['-wal', '-shm', '.lock', '.backup'];

/** The default database in the settings folder (beside the pointer file), when one is there. */
function defaultDbThere(pointerFile, fsys = fs) {
  const db = path.join(path.dirname(pointerFile), DEFAULT_DB_NAME);
  return fileThere(db, fsys) ? db : null;
}

/**
 * "Start a new, empty library" must really start empty: a database already at the default place is
 * renamed to <name>.before-new-<time> together with its companions (each keeps its suffix after the new
 * name). Rename only, nothing deleted; if any rename fails, the ones done are put back and it throws.
 * Returns the kept database's path, or null when there was none.
 */
function setAsideDefaultDb(pointerFile, fsys = fs, now = new Date()) {
  const db = defaultDbThere(pointerFile, fsys);
  if (!db) return null;
  const kept = `${db}.before-new-${stamp(now)}`;
  const moves = [[db, kept], ...COMPANIONS.map((c) => [db + c, kept + c]).filter(([from]) => fsys.existsSync(from))];
  const done = [];
  try {
    for (const [from, to] of moves) {
      if (fsys.existsSync(to)) throw new Error(`${to} is already there`);
      fsys.renameSync(from, to);
      done.push([from, to]);
    }
  } catch (e) {
    for (const [from, to] of done.reverse()) {
      try { fsys.renameSync(to, from); } catch { /* left under its kept name; nothing is lost */ }
    }
    throw new Error(`The old database could not be set aside (${e.message}). Nothing was changed.`);
  }
  return kept;
}

/** Point at a database the operator found ("Find it..."); the old pointer file, if any, is kept first. */
function pointAt(pointerFile, database, fsys = fs, now = new Date()) {
  let kept = null;
  if (fsys.existsSync(pointerFile)) {
    kept = `${pointerFile}.before-find-${stamp(now)}`;
    fsys.copyFileSync(pointerFile, kept);
  }
  writePointer(pointerFile, { database: path.resolve(database) }, fsys);
  return kept;
}

/** Case 4, the move already happened: the pointer names only the database. */
function clearMoveFrom(decision, fsys = fs) {
  writePointer(decision.pointerFile, { database: decision.path }, fsys);
}

/** What the start window shows for a case that waits for the operator (plain words; no engine needed). */
function startView(d, now = new Date()) {
  const keeps = freshKeeps(d, fs, now);
  if (d.case === 'unreadable') {
    return { freshKeeps: keeps, kind: 'unreadable', path: null, pointerFile: d.pointerFile, problem: d.problem,
             pointerText: d.pointerText === null || d.pointerText === undefined ? null : String(d.pointerText).slice(0, 600),
             keptCopy: d.keptCopy || null, moveFrom: null };
  }
  return { freshKeeps: keeps, kind: 'missing', path: d.path, pointerFile: d.pointerFile, problem: null, pointerText: null,
           keptCopy: null, moveFrom: d.moveFrom || null };
}

/** For the "start over" confirm: the database a new library would set aside, as { name, folder }, or null. */
function freshKeeps(d, fsys = fs, now = new Date()) {
  const db = d.pointerFile ? defaultDbThere(d.pointerFile, fsys) : null;
  return db ? { name: `${path.basename(db)}.before-new-${stamp(now)}`, folder: path.dirname(db) } : null;
}

module.exports = { decideStart, starts, startLogLine, startView, writePointer, keepBadPointer, setAsidePointer,
                   pointAt, clearMoveFrom, fileThere, stamp, STARTS, setAsideDefaultDb, freshKeeps, COMPANIONS };
