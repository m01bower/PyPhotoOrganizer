/*
 * The engine launcher against the real engine (C18): start with --standins all on a temp
 * database, parse the ready line, call /api/v1/jobs/list_jobs with the key, stop it.
 */
'use strict';
const test = require('node:test');
const assert = require('node:assert');
const fs = require('fs');
const os = require('os');
const path = require('path');
const engine = require('../src/engine');

const engineDir = engine.resolveEngineDir([], {});
const python = engine.resolvePython(engineDir, [], process.env);

test('parseReadyLine reads the ready event and ignores other lines', () => {
  assert.strictEqual(engine.parseReadyLine('INFO: started'), null);
  assert.strictEqual(engine.parseReadyLine('{"event": "other"}'), null);
  assert.strictEqual(engine.parseReadyLine('{not json'), null);
  const r = engine.parseReadyLine(JSON.stringify({ event: 'ready', url: 'http://127.0.0.1:5000/', port: 5000,
    key: 'k', launch_url: 'http://127.0.0.1:5000/launch/t' }));
  assert.deepStrictEqual(r, { url: 'http://127.0.0.1:5000/', port: 5000, key: 'k',
    launchUrl: 'http://127.0.0.1:5000/launch/t', origin: 'http://127.0.0.1:5000' });
  assert.throws(() => engine.parseReadyLine('{"event":"ready","url":"http://127.0.0.1:1/","port":1}'), /missing/);
  assert.throws(() => engine.parseReadyLine(JSON.stringify({ event: 'ready', url: 'http://evil.example/', port: 1,
    key: 'k', launch_url: 'http://evil.example/launch/t' })), /not this computer/);
});

test('database, python and screens are found from flags, environment, then defaults', () => {
  assert.strictEqual(engine.resolveDbPath(['--db', '/x/a.db'], {}, '/u'), path.resolve('/x/a.db'));
  assert.strictEqual(engine.resolveDbPath(['--db=/x/b.db'], { PYPHOTO_DB: '/y.db' }, '/u'), path.resolve('/x/b.db'));
  assert.strictEqual(engine.resolveDbPath([], { PYPHOTO_DB: '/y.db' }, '/u'), path.resolve('/y.db'));
  assert.strictEqual(engine.resolveDbPath([], {}, '/u'), path.join('/u', engine.DEFAULT_DB_NAME));
  assert.strictEqual(engine.resolvePython(engineDir, ['--python', '/p/py'], {}), '/p/py');
  assert.strictEqual(engine.resolvePython(engineDir, [], { PYPHOTO_PYTHON: '/q/py' }), '/q/py');
  assert.strictEqual(engine.resolveScreensDir(engineDir, ['--screens', os.tmpdir() + '/no-such-screens'], {}), null);
});

test('the real engine starts, answers with its key, and stops', { timeout: 120_000 }, async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'pyphoto-desktop-'));
  const dbPath = path.join(dir, 'sub', 'test.db');
  try {
    const started = await engine.startEngine({ python, engineDir, dbPath, createDb: true, standins: 'all' });
    try {
      const { ready } = started;
      assert.match(ready.url, /^http:\/\/127\.0\.0\.1:\d+\/$/);
      assert.ok(ready.port > 0);
      assert.ok(ready.key.length >= 20);
      assert.ok(ready.launchUrl.startsWith(ready.origin + '/launch/'));
      assert.ok(fs.existsSync(dbPath), 'the database was created');

      const call = (headers) => fetch(`${ready.origin}/api/v1/jobs/list_jobs`, {
        method: 'POST', headers: { 'content-type': 'application/json', ...headers }, body: '{}' });
      const ok = await call({ 'X-PyPhoto-Key': ready.key });
      assert.strictEqual(ok.status, 200);
      const body = await ok.json();
      assert.ok(Array.isArray(body.items), 'list_jobs answers with items');
      const refused = await call({});
      assert.strictEqual(refused.status, 403, 'no key, no answer');
    } finally {
      const result = await started.stop();
      assert.notStrictEqual(result.signal, 'SIGKILL', 'the engine stopped cleanly, not killed');
      assert.ok(started.child.exitCode !== null || started.child.signalCode !== null);
    }
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test('an existing database is opened, not replaced; a bad python fails clearly', { timeout: 120_000 }, async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'pyphoto-desktop-'));
  const dbPath = path.join(dir, 'test.db');
  try {
    const a = await engine.startEngine({ python, engineDir, dbPath, createDb: true, standins: 'all' });
    await a.stop();
    const size = fs.statSync(dbPath).size;
    const b = await engine.startEngine({ python, engineDir, dbPath, createDb: true, standins: 'all' });
    await b.stop();
    assert.ok(fs.statSync(dbPath).size >= size);
    await assert.rejects(engine.startEngine({ python: path.join(dir, 'no-python'), engineDir, dbPath }),
                         /cannot run|stopped before/);
    await assert.rejects(engine.startEngine({ python, engineDir, dbPath: path.join(dir, 'missing.db') }),
                         /stopped before it was ready/);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test('closing the wrapper side of stdin stops the engine (no orphan when the wrapper dies)', { timeout: 120_000 }, async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'pyphoto-desktop-'));
  try {
    const s = await engine.startEngine({ python, engineDir, dbPath: path.join(dir, 't.db'), createDb: true, standins: 'all' });
    s.child.stdin.end();
    const result = await Promise.race([s.exited, new Promise((r) => setTimeout(() => r('timeout'), 15_000))]);
    assert.notStrictEqual(result, 'timeout');
    assert.strictEqual(result.code, 0);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test('progress lines keep the start-up wait open; a quiet engine still times out', { timeout: 30_000 }, async (t) => {
  if (process.platform === 'win32') return t.skip('uses a shell script as the engine');
  assert.ok(engine.isProgressLine('progress: safety copy before the schema 5 update: 40% (4 of 10 pages)'));
  assert.ok(!engine.isProgressLine('making a safety copy: progress: 1%'));
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'pyphoto-desktop-'));
  try {
    // A stand-in engine: a slow start-up step that reports every 0.3 s for 1.5 s, then the ready line.
    const slow = path.join(dir, 'slow-python');
    fs.writeFileSync(slow, '#!/bin/sh\nfor i in 1 2 3 4 5; do echo "progress: safety copy: $i" >&2; sleep 0.3; done\n' +
      'echo \'{"event":"ready","url":"http://127.0.0.1:1/","port":1,"key":"k","launch_url":"http://127.0.0.1:1/launch/t"}\'\n' +
      'sleep 5\n', { mode: 0o755 });
    const started = await engine.startEngine({ python: slow, engineDir: dir, dbPath: path.join(dir, 'x.db'),
                                               timeoutMs: 1000 });
    assert.strictEqual(started.ready.port, 1);
    await started.stop();

    const quiet = path.join(dir, 'quiet-python');
    fs.writeFileSync(quiet, '#!/bin/sh\necho "working, no progress" >&2\nsleep 5\n', { mode: 0o755 });
    await assert.rejects(engine.startEngine({ python: quiet, engineDir: dir, dbPath: path.join(dir, 'x.db'),
                                              timeoutMs: 1000 }), /did not start within 1 s/);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test('the pointer file the Setup screen writes names the database at every start (CC-059)', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'pyphoto-pointer-'));
  try {
    assert.deepStrictEqual(engine.resolveDb([], {}, dir), { path: path.join(dir, engine.DEFAULT_DB_NAME), source: 'default', pending: false });
    fs.writeFileSync(path.join(dir, engine.POINTER_NAME), JSON.stringify({ database: '/photos/Database/PyPhotoOrganizer.pyphoto.db' }));
    assert.deepStrictEqual(engine.resolveDb([], {}, dir), { path: path.resolve('/photos/Database/PyPhotoOrganizer.pyphoto.db'), source: 'pointer', pending: false });
    fs.writeFileSync(path.join(dir, engine.POINTER_NAME), JSON.stringify({ database: '/photos/Database/x.db', move_from: '/old/x.db' }));
    assert.strictEqual(engine.resolveDb([], {}, dir).pending, true);
    assert.strictEqual(engine.resolveDb(['--db', '/given.db'], {}, dir).source, 'given');        // a name given wins
    fs.writeFileSync(path.join(dir, engine.POINTER_NAME), '{not json');
    assert.strictEqual(engine.resolveDb([], {}, dir).source, 'default');                      // unreadable: the default
    fs.writeFileSync(path.join(dir, engine.POINTER_NAME), JSON.stringify({ database: 'relative.db' }));
    assert.strictEqual(engine.resolveDb([], {}, dir).source, 'default');
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test('a database move is finished at the next start, before anything opens it (CC-059)', { timeout: 120_000 }, async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'pyphoto-move-'));
  const config = path.join(dir, 'config');
  const settings = path.join(config, 'PyPhotoOrganizer');
  const oldDb = path.join(dir, 'old', 'PyPhotoOrganizer.pyphoto.db');
  const newDb = path.join(dir, 'Base', 'Database', 'PyPhotoOrganizer.pyphoto.db');
  const saved = process.env.XDG_CONFIG_HOME;
  process.env.XDG_CONFIG_HOME = config;
  try {
    const a = await engine.startEngine({ python, engineDir, dbPath: oldDb, createDb: true, standins: 'all' });
    await a.stop();
    fs.mkdirSync(settings, { recursive: true });
    fs.writeFileSync(path.join(settings, engine.POINTER_NAME), JSON.stringify({ database: newDb, move_from: oldDb }));
    const found = engine.resolveDb([], {}, settings);
    assert.deepStrictEqual(found, { path: newDb, source: 'pointer', pending: true });
    const b = await engine.startEngine({ python, engineDir, dbPath: found.path, dbSource: found.source, createDb: true, standins: 'all' });
    await b.stop();
    assert.ok(fs.existsSync(newDb), 'the database is in its new place');
    assert.ok(!fs.existsSync(oldDb) && fs.existsSync(oldDb + '.moved'), 'the old file is kept, renamed');
    assert.deepStrictEqual(JSON.parse(fs.readFileSync(path.join(settings, engine.POINTER_NAME), 'utf8')), { database: newDb });
    assert.ok(fs.existsSync(newDb + '.lock'), 'the lock follows the database');
  } finally {
    if (saved === undefined) delete process.env.XDG_CONFIG_HOME;
    else process.env.XDG_CONFIG_HOME = saved;
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test('after a set_database_place the engine exits with 75 (not a signal), and the next start finishes the move (CC-059)', { timeout: 120_000 }, async () => {
  // The shape of a first Setup: the database in the settings folder, moved to <base>/Database.
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'pyphoto-restart-'));
  const config = path.join(dir, 'config');
  const settings = path.join(config, 'PyPhotoOrganizer');
  const oldDb = path.join(settings, 'PyPhotoOrganizer.pyphoto.db');
  const folder = path.join(dir, 'PyPhotoOrganizer', 'Database');
  const newDb = path.join(folder, 'PyPhotoOrganizer.pyphoto.db');
  const saved = process.env.XDG_CONFIG_HOME;
  process.env.XDG_CONFIG_HOME = config;
  try {
    for (let round = 0; round < 2; round += 1) {               // twice: the abort was not every time
      fs.rmSync(dir, { recursive: true, force: true });
      const a = await engine.startEngine({ python, engineDir, dbPath: oldDb, dbSource: 'default', createDb: true });
      const r = await fetch(`${a.ready.origin}/api/v1/storage/set_database_place`, { method: 'POST',
        headers: { 'content-type': 'application/json', 'X-PyPhoto-Key': a.ready.key }, body: JSON.stringify({ folder }) });
      assert.strictEqual(r.status, 200);
      assert.strictEqual((await r.json()).restarting, true);
      const result = await Promise.race([a.exited, new Promise((res) => setTimeout(() => res('timeout'), 30_000))]);
      assert.deepStrictEqual(result, { code: engine.EXIT_RESTART, signal: null }, 'a clean exit 75, never SIGABRT');
    }
    const pointer = engine.readPointer(settings);
    assert.deepStrictEqual(pointer, { database: newDb, move_from: oldDb });
    assert.ok(!fs.existsSync(newDb) && fs.existsSync(oldDb), 'nothing is copied until the next start');
    assert.strictEqual(engine.afterExit({ code: null, signal: 'SIGABRT' }, pointer, {}), 'recover');

    const found = engine.resolveDb([], {}, settings);
    const b = await engine.startEngine({ python, engineDir, dbPath: found.path, dbSource: found.source, createDb: true });
    const s = await b.stop();
    assert.strictEqual(s.code, 0);
    assert.ok(fs.existsSync(newDb), 'copied and checked into its new place');
    assert.ok(!fs.existsSync(oldDb) && fs.existsSync(oldDb + '.moved'), 'the old file is kept as .moved');
    assert.deepStrictEqual(engine.readPointer(settings), { database: newDb });
  } finally {
    if (saved === undefined) delete process.env.XDG_CONFIG_HOME;
    else process.env.XDG_CONFIG_HOME = saved;
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test('an engine that dies with a move pending is started again once, never in a loop (CC-059)', () => {
  const pending = { database: '/b/Database/x.db', move_from: '/a/x.db' };
  assert.strictEqual(engine.afterExit({ code: 75, signal: null }, null, {}), 'restart');
  assert.strictEqual(engine.afterExit({ code: null, signal: 'SIGABRT' }, pending, {}), 'recover');
  assert.strictEqual(engine.afterExit({ code: 1, signal: null }, pending, {}), 'recover');
  assert.strictEqual(engine.afterExit({ code: null, signal: 'SIGABRT' }, pending, { [engine.RELAUNCHED_ENV]: '1' }), null);
  assert.strictEqual(engine.afterExit({ code: null, signal: 'SIGABRT' }, { database: '/b/x.db' }, {}), null);
  assert.strictEqual(engine.afterExit({ code: null, signal: 'SIGABRT' }, null, {}), null);
  assert.strictEqual(engine.afterExit({ code: 0, signal: null }, pending, {}), null);
});

test('the bundled ffmpeg folder is found beside the frozen engine only when it holds the program (CC-075)', () => {
  const fsMod = require('node:fs');
  const os = require('node:os');
  const pathMod = require('node:path');
  const { bundledFfmpegDir } = require('../src/engine');
  const res = fsMod.mkdtempSync(pathMod.join(os.tmpdir(), 'pyphoto-ffmpeg-'));
  const exe = pathMod.join(res, 'engine', 'pyphoto-engine');
  fsMod.mkdirSync(pathMod.join(res, 'ffmpeg'), { recursive: true });
  assert.equal(bundledFfmpegDir(exe), null);          // only the note: the computer's own ffmpeg is used
  fsMod.writeFileSync(pathMod.join(res, 'ffmpeg', 'ffmpeg'), '');
  assert.equal(bundledFfmpegDir(exe), pathMod.join(res, 'ffmpeg'));
  fsMod.rmSync(res, { recursive: true, force: true });
});
