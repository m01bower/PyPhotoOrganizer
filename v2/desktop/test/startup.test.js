/*
 * The start-up decision (startup.js): start fresh or not at all. Every case, the pointer helpers, and the
 * real engine never making a database the pointer names but cannot find.
 */
'use strict';
const test = require('node:test');
const assert = require('node:assert');
const fs = require('fs');
const os = require('os');
const path = require('path');
const engine = require('../src/engine');
const startup = require('../src/startup');

const engineDir = engine.resolveEngineDir([], {});
const python = engine.resolvePython(engineDir, [], process.env);

function settingsDir(t) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'pyphoto-start-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const settings = path.join(dir, 'config', 'PyPhotoOrganizer');
  fs.mkdirSync(settings, { recursive: true });
  return { dir, settings, pointer: path.join(settings, engine.POINTER_NAME), defaultDb: path.join(settings, engine.DEFAULT_DB_NAME) };
}
const touch = (file) => { fs.mkdirSync(path.dirname(file), { recursive: true }); fs.writeFileSync(file, 'x'); };
const point = (s, data) => fs.writeFileSync(s.pointer, typeof data === 'string' ? data : JSON.stringify(data));
const listing = (dir) => fs.readdirSync(dir).sort();

test('given: --db or PYPHOTO_DB wins and is made when missing, as before', (t) => {
  const s = settingsDir(t);
  point(s, '{broken');
  const d = startup.decideStart(['--db', '/x/given.db'], {}, s.settings);
  assert.deepStrictEqual([d.case, d.path, d.source, d.createDb], ['given', path.resolve('/x/given.db'), 'given', true]);
  assert.strictEqual(startup.decideStart([], { PYPHOTO_DB: '/y.db' }, s.settings).case, 'given');
  assert.ok(startup.starts(d));
});

test('case 1: no pointer and no default database is a true first start (made, Setup runs)', (t) => {
  const s = settingsDir(t);
  const d = startup.decideStart([], {}, s.settings);
  assert.deepStrictEqual([d.case, d.path, d.source, d.createDb, d.pending], ['first-start', s.defaultDb, 'default', true, false]);
  assert.ok(startup.starts(d));
  assert.match(startup.startLogLine(d), /^start-up: case 1, first start/);
});

test('case 2: the database is there: start normally, nothing is made', (t) => {
  const s = settingsDir(t);
  touch(s.defaultDb);
  let d = startup.decideStart([], {}, s.settings);
  assert.deepStrictEqual([d.case, d.createDb], ['default', false]);
  const db = path.join(s.dir, 'Photos-DB', 'PyPhotoOrganizer.pyphoto.db');
  touch(db);
  point(s, { database: db });
  d = startup.decideStart([], {}, s.settings);
  assert.deepStrictEqual([d.case, d.path, d.source, d.createDb], ['pointer', db, 'pointer', false]);
  assert.ok(startup.starts(d));
  assert.match(startup.startLogLine(d), /^start-up: case 2/);
});

test('case 3: the pointer names a missing database: nothing is made, the operator is asked', (t) => {
  const s = settingsDir(t);
  const db = path.join(s.dir, 'unplugged-disk', 'Photos-DB', 'PyPhotoOrganizer.pyphoto.db');
  touch(s.defaultDb); // even a default database beside it is not opened instead
  point(s, { database: db });
  const d = startup.decideStart([], {}, s.settings);
  assert.deepStrictEqual([d.case, d.path, d.createDb], ['missing', db, false]);
  assert.ok(!startup.starts(d));
  assert.match(startup.startLogLine(d), /^start-up: case 3, .*nothing is made/);
  const at = new Date(2026, 11, 18, 10, 0, 0);
  assert.deepStrictEqual(startup.startView(d, at), { kind: 'missing', path: db, pointerFile: s.pointer, problem: null,
    pointerText: null, keptCopy: null, moveFrom: null,
    freshKeeps: { name: `${engine.DEFAULT_DB_NAME}.before-new-20261218-100000`, folder: s.settings } });
  assert.ok(!fs.existsSync(path.dirname(db)), 'deciding made nothing');
  // A directory where the file should be is not a database either.
  fs.mkdirSync(db, { recursive: true });
  assert.strictEqual(startup.decideStart([], {}, s.settings).case, 'missing');
});

test('case 4: a pending move: done, still to run, or both ends missing', (t) => {
  const s = settingsDir(t);
  const from = path.join(s.dir, 'old', 'x.db');
  const to = path.join(s.dir, 'new', 'x.db');
  point(s, { database: to, move_from: from });
  let d = startup.decideStart([], {}, s.settings);
  assert.deepStrictEqual([d.case, d.moveFrom, d.createDb], ['missing', from, false], 'both missing: case 3');
  assert.match(startup.startLogLine(d), /case 4, both missing .* treated as case 3/);
  assert.strictEqual(startup.startView(d).moveFrom, from);

  touch(from);
  d = startup.decideStart([], {}, s.settings);
  assert.deepStrictEqual([d.case, d.pending, d.createDb, d.path], ['move-pending', true, false, to], 'source there: the move runs');
  assert.ok(startup.starts(d));

  fs.rmSync(from);
  touch(to);
  d = startup.decideStart([], {}, s.settings);
  assert.deepStrictEqual([d.case, d.pending, d.createDb], ['move-done', false, false], 'target there, source gone');
  assert.ok(startup.starts(d));
  startup.clearMoveFrom(d);
  assert.deepStrictEqual(JSON.parse(fs.readFileSync(s.pointer, 'utf8')), { database: to });
  assert.strictEqual(startup.decideStart([], {}, s.settings).case, 'pointer');
  assert.ok(!fs.existsSync(s.pointer + '.part'));
});

test('case 5: an unreadable pointer is asked about, shown in plain words, copied once and never overwritten', (t) => {
  const s = settingsDir(t);
  touch(s.defaultDb); // the old fallback: an unreadable pointer used to open (or make) this
  for (const [text, problem] of [['{"database": "/a/b.db"', /damaged/], ['', /empty/],
    [JSON.stringify({ database: 'relative.db' }), /does not name a database/], [JSON.stringify([1]), /does not name/],
    [JSON.stringify({ database: '/a.db', move_from: 7 }), /move/]]) {
    point(s, text);
    const d = startup.decideStart([], {}, s.settings);
    assert.strictEqual(d.case, 'unreadable', text);
    assert.match(d.problem, problem);
    assert.strictEqual(d.pointerText, text);
    assert.strictEqual(d.path, null);
    assert.ok(!startup.starts(d));
    assert.match(startup.startLogLine(d), /^start-up: case 5/);
  }
  point(s, '{"database": "/photos/db');
  const now = new Date(2026, 11, 18, 14, 52, 11);
  const copy = startup.keepBadPointer(s.pointer, fs, now);
  assert.strictEqual(path.basename(copy), `${engine.POINTER_NAME}.unreadable-20261218-145211`);
  assert.strictEqual(startup.keepBadPointer(s.pointer, fs, new Date(2026, 11, 18, 15, 0, 0)), copy, 'the same text is kept once');
  assert.strictEqual(fs.readFileSync(s.pointer, 'utf8'), '{"database": "/photos/db', 'the pointer itself is untouched');
  const view = startup.startView({ ...startup.decideStart([], {}, s.settings), keptCopy: copy });
  assert.deepStrictEqual([view.kind, view.pointerText, view.keptCopy], ['unreadable', '{"database": "/photos/db', copy]);
});

test('a pointer file that cannot be opened is case 5 too (not a first start)', (t) => {
  if (process.getuid && process.getuid() === 0) return t.skip('root reads anything');
  const s = settingsDir(t);
  fs.mkdirSync(s.pointer); // EISDIR: there, but not readable as a file
  const d = startup.decideStart([], {}, s.settings);
  assert.strictEqual(d.case, 'unreadable');
  assert.match(d.problem, /could not be opened/);
});

test('Find it and Start a new library change the pointer only by the operator\'s choice, keeping the old one', (t) => {
  const s = settingsDir(t);
  const now = new Date(2026, 11, 18, 9, 0, 0);
  const found = path.join(s.dir, 'found', 'Lib.pyphoto.db');
  touch(found);
  point(s, '{broken');
  const kept = startup.pointAt(s.pointer, found, fs, now);
  assert.strictEqual(fs.readFileSync(kept, 'utf8'), '{broken');
  assert.deepStrictEqual(JSON.parse(fs.readFileSync(s.pointer, 'utf8')), { database: found });
  assert.strictEqual(startup.decideStart([], {}, s.settings).case, 'pointer');

  point(s, { database: path.join(s.dir, 'gone.db') });
  const aside = startup.setAsidePointer(s.pointer, fs, now);
  assert.strictEqual(path.basename(aside), `${engine.POINTER_NAME}.before-new-20261218-090000`);
  assert.ok(!fs.existsSync(s.pointer));
  const d = startup.decideStart([], {}, s.settings);
  assert.deepStrictEqual([d.case, d.createDb], ['first-start', true], 'Setup runs');
  assert.strictEqual(startup.setAsidePointer(s.pointer, fs, now), null);
  assert.deepStrictEqual(listing(s.settings), [engine.POINTER_NAME + '.before-find-20261218-090000', path.basename(aside)]);
});

test('the engine checks a found file read only: a PyPhotoOrganizer database, or plain words why not', { timeout: 120_000 }, async (t) => {
  const s = settingsDir(t);
  const db = path.join(s.dir, 'lib', 'PyPhotoOrganizer.pyphoto.db');
  const started = await engine.startEngine({ python, engineDir, dbPath: db, createDb: true, standins: 'all' });
  await started.stop();
  const before = fs.statSync(db).mtimeMs;
  const where = { kind: 'python', python, engineDir };
  const good = await engine.checkDatabaseFile(where, db);
  assert.strictEqual(good.ok, true);
  assert.ok(good.user_version >= 1);
  assert.strictEqual(fs.statSync(db).mtimeMs, before, 'nothing written');

  const text = path.join(s.dir, 'notes.db');
  fs.writeFileSync(text, 'hello');
  assert.deepStrictEqual(await engine.checkDatabaseFile(where, text), { ok: false, problem: 'This file is not a PyPhotoOrganizer database.' });
  const other = path.join(s.dir, 'other.db');
  require('child_process').execFileSync(python, ['-c', 'import sqlite3,sys; c=sqlite3.connect(sys.argv[1]); c.execute("create table t(x)"); c.commit()', other]);
  assert.match((await engine.checkDatabaseFile(where, other)).problem, /not a PyPhotoOrganizer one/);
  assert.match((await engine.checkDatabaseFile(where, path.join(s.dir, 'none.db'))).problem, /no file there/);
});

test('the real engine never makes a database the pointer names but cannot find', { timeout: 120_000 }, async (t) => {
  const s = settingsDir(t);
  const config = path.dirname(s.settings);
  const saved = process.env.XDG_CONFIG_HOME;
  process.env.XDG_CONFIG_HOME = config;
  t.after(() => { if (saved === undefined) delete process.env.XDG_CONFIG_HOME; else process.env.XDG_CONFIG_HOME = saved; });

  // Case 3: what main.js would pass if it started the engine anyway (createDb false): refused, nothing made.
  const db = path.join(s.dir, 'disk', 'Photos-DB', 'PyPhotoOrganizer.pyphoto.db');
  point(s, { database: db });
  const d = startup.decideStart([], {}, s.settings);
  assert.deepStrictEqual([d.case, d.createDb], ['missing', false]);
  await assert.rejects(engine.startEngine({ python, engineDir, dbPath: db, dbSource: d.source, createDb: d.createDb, standins: 'all' }),
                       /stopped before it was ready/);
  assert.ok(!fs.existsSync(db) && !fs.existsSync(path.dirname(db)), 'no database and no folder made');

  // A move with both ends missing: the launcher refuses even with --create-db, nothing made either end.
  const from = path.join(s.dir, 'old', 'x.db');
  point(s, { database: db, move_from: from });
  await assert.rejects(engine.startEngine({ python, engineDir, dbPath: db, dbSource: 'pointer', createDb: true, standins: 'all' }),
                       /not there either\. Nothing was made/);
  assert.ok(!fs.existsSync(db) && !fs.existsSync(from));
});

test('Start a new library really starts empty: a default database is renamed with its companions, nothing deleted', (t) => {
  const s = settingsDir(t);
  const now = new Date(2026, 11, 18, 16, 5, 9);
  const keptName = `${engine.DEFAULT_DB_NAME}.before-new-20261218-160509`;
  point(s, { database: path.join(s.dir, 'unplugged', 'x.db') });
  for (const [suffix, text] of [['', 'db'], ['-wal', 'wal'], ['-shm', 'shm'], ['.lock', 'lock']]) fs.writeFileSync(s.defaultDb + suffix, text);
  fs.mkdirSync(s.defaultDb + '.backup');
  fs.writeFileSync(path.join(s.defaultDb + '.backup', 'journal'), 'j');

  // The confirm names the file it will keep, and where.
  const d = startup.decideStart([], {}, s.settings);
  assert.strictEqual(d.case, 'missing');
  assert.deepStrictEqual(startup.startView(d, now).freshKeeps, { name: keptName, folder: s.settings });

  const kept = startup.setAsideDefaultDb(s.pointer, fs, now);
  assert.strictEqual(kept, path.join(s.settings, keptName));
  for (const [suffix, text] of [['', 'db'], ['-wal', 'wal'], ['-shm', 'shm'], ['.lock', 'lock']]) {
    assert.strictEqual(fs.readFileSync(kept + suffix, 'utf8'), text, `kept${suffix}`);
    assert.ok(!fs.existsSync(s.defaultDb + suffix), `nothing left at the default place${suffix}`);
  }
  assert.strictEqual(fs.readFileSync(path.join(kept + '.backup', 'journal'), 'utf8'), 'j');
  startup.setAsidePointer(s.pointer, fs, now);
  const fresh = startup.decideStart([], {}, s.settings);
  assert.deepStrictEqual([fresh.case, fresh.createDb], ['first-start', true], 'Setup runs on an empty library');
  assert.strictEqual(startup.startView(fresh, now).freshKeeps, null, 'nothing to name when there is no file');
  assert.strictEqual(startup.setAsideDefaultDb(s.pointer, fs, now), null);

  // A rename that cannot be done puts back the ones already done: nothing changes.
  fs.writeFileSync(s.defaultDb, 'db2');
  fs.writeFileSync(s.defaultDb + '-wal', 'wal2');
  const later = new Date(2026, 11, 18, 16, 6, 0);
  fs.writeFileSync(`${s.defaultDb}.before-new-20261218-160600-wal`, 'in the way');
  assert.throws(() => startup.setAsideDefaultDb(s.pointer, fs, later), /could not be set aside.*Nothing was changed/);
  assert.strictEqual(fs.readFileSync(s.defaultDb, 'utf8'), 'db2');
  assert.strictEqual(fs.readFileSync(s.defaultDb + '-wal', 'utf8'), 'wal2');
  assert.ok(!fs.existsSync(`${s.defaultDb}.before-new-20261218-160600`));
});
