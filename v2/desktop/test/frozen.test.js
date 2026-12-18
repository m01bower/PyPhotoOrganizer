/*
 * The frozen engine and bundled ExifTool (C18 installer): where the wrapper finds them, the
 * Perl check, and the real frozen engine from v2/packaging/dist when it has been built.
 */
'use strict';
const test = require('node:test');
const assert = require('node:assert');
const fs = require('fs');
const os = require('os');
const path = require('path');
const engine = require('../src/engine');

const PACKAGING_DIST = path.resolve(__dirname, '..', '..', 'packaging', 'dist');
const FROZEN = path.join(PACKAGING_DIST, 'engine', engine.ENGINE_EXE_NAME);
const built = fs.existsSync(FROZEN);

function fakeResources() {
  const res = fs.mkdtempSync(path.join(os.tmpdir(), 'pyphoto-res-'));
  fs.mkdirSync(path.join(res, 'engine', '_internal', 'screens'), { recursive: true });
  fs.writeFileSync(path.join(res, 'engine', '_internal', 'screens', 'index.html'), '<html></html>');
  fs.writeFileSync(path.join(res, 'engine', engine.ENGINE_EXE_NAME), '', { mode: 0o755 });
  fs.mkdirSync(path.join(res, 'exiftool'));
  return res;
}

test('packaged: the bundled engine, its screens and ExifTool are used', () => {
  const res = fakeResources();
  try {
    const found = engine.resolveEngine([], {}, { isPackaged: true, resourcesPath: res });
    assert.strictEqual(found.kind, 'frozen');
    assert.strictEqual(found.exe, path.join(res, 'engine', engine.ENGINE_EXE_NAME));
    assert.strictEqual(found.screensDir, path.join(res, 'engine', '_internal', 'screens'));
    assert.strictEqual(found.exiftoolDir, path.join(res, 'exiftool'));
    // An explicit source engine still wins (debugging an installed app against a checkout).
    const dev = engine.resolveEngine(['--engine-dir', '/x/v2', '--python', '/p/py'], {}, { isPackaged: true, resourcesPath: res });
    assert.deepStrictEqual([dev.kind, dev.python, dev.engineDir], ['python', '/p/py', path.resolve('/x/v2')]);
  } finally {
    fs.rmSync(res, { recursive: true, force: true });
  }
});

test('not packaged: the repository engine and .venv, or a frozen engine named with --engine-exe', () => {
  const dev = engine.resolveEngine([], {}, { isPackaged: false, resourcesPath: '/nowhere' });
  assert.strictEqual(dev.kind, 'python');
  assert.strictEqual(dev.engineDir, path.resolve(__dirname, '..', '..'));
  assert.strictEqual(dev.exiftoolDir, null);
  const frozen = engine.resolveEngine([], { PYPHOTO_ENGINE_EXE: FROZEN }, {});
  assert.strictEqual(frozen.kind, 'frozen');
  assert.strictEqual(frozen.exiftoolDir, built ? path.join(PACKAGING_DIST, 'exiftool') : null);
});

test('ExifTool that cannot run (no Perl) falls back to the system one or says what to install', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'pyphoto-et-'));
  try {
    fs.writeFileSync(path.join(dir, 'exiftool'), '#!/no/such/perl\n', { mode: 0o755 });
    const none = engine.checkExiftool(dir, { PATH: path.join(dir, 'empty') });
    assert.strictEqual(none.use, false);
    assert.match(none.message, /needs Perl.*install the "perl" package/i);
    const sys = fs.mkdtempSync(path.join(os.tmpdir(), 'pyphoto-sys-'));
    fs.writeFileSync(path.join(sys, 'exiftool'), '#!/bin/sh\n', { mode: 0o755 });
    const fallback = engine.checkExiftool(dir, { PATH: sys });
    assert.strictEqual(fallback.use, false);
    assert.match(fallback.message, /using .*exiftool instead/);
    fs.rmSync(sys, { recursive: true, force: true });
    assert.deepStrictEqual(engine.checkExiftool(null), { use: false, version: null, message: null });
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test('the frozen engine starts, answers with its key, finds the bundled ExifTool and stops',
  { timeout: 120_000, skip: built ? false : 'build it first: python ../packaging/build_engine.py' }, async () => {
    const found = engine.resolveEngine(['--engine-exe', FROZEN], {}, {});
    const exiftool = engine.checkExiftool(found.exiftoolDir);
    assert.ok(exiftool.use, exiftool.message || 'bundled ExifTool runs');
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'pyphoto-frozen-'));
    const dbPath = path.join(dir, 'new', 'archive.db');
    try {
      const s = await engine.startEngine({ exe: found.exe, dbPath, createDb: true, standins: 'all',
                                           screensDir: found.screensDir, exiftoolDir: found.exiftoolDir });
      try {
        assert.ok(fs.existsSync(dbPath), 'the frozen engine created the database');
        const jobs = await fetch(`${s.ready.origin}/api/v1/jobs/list_jobs`, { method: 'POST',
          headers: { 'content-type': 'application/json', 'X-PyPhoto-Key': s.ready.key }, body: '{}' });
        assert.strictEqual(jobs.status, 200);
        const page = await fetch(s.ready.url, { headers: { 'X-PyPhoto-Key': s.ready.key } });
        assert.match(await page.text(), /<html/i, 'the bundled screens are served');
      } finally {
        const result = await s.stop();
        assert.strictEqual(result.code, 0, 'stopped cleanly');
      }
      // Killed wrapper: closing stdin alone stops the frozen engine too.
      const k = await engine.startEngine({ exe: found.exe, dbPath, standins: 'all' });
      k.child.stdin.end();
      const r = await Promise.race([k.exited, new Promise((res) => setTimeout(() => res('timeout'), 15_000))]);
      assert.notStrictEqual(r, 'timeout');
    } finally {
      fs.rmSync(dir, { recursive: true, force: true });
    }
  });

test('the frozen engine exits with 75 after a database move is chosen, and the next start finishes it (CC-059)',
  { timeout: 120_000, skip: built ? false : 'build it first: python ../packaging/build_engine.py' }, async () => {
    const found = engine.resolveEngine(['--engine-exe', FROZEN], {}, {});
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'pyphoto-frozen-move-'));
    const settings = path.join(dir, 'config', 'PyPhotoOrganizer');
    const oldDb = path.join(settings, 'PyPhotoOrganizer.pyphoto.db');
    const folder = path.join(dir, 'PyPhotoOrganizer', 'Database');
    const saved = process.env.XDG_CONFIG_HOME;
    process.env.XDG_CONFIG_HOME = path.join(dir, 'config');
    try {
      const a = await engine.startEngine({ exe: found.exe, dbPath: oldDb, dbSource: 'default', createDb: true });
      const r = await fetch(`${a.ready.origin}/api/v1/storage/set_database_place`, { method: 'POST',
        headers: { 'content-type': 'application/json', 'X-PyPhoto-Key': a.ready.key }, body: JSON.stringify({ folder }) });
      assert.strictEqual(r.status, 200);
      const result = await Promise.race([a.exited, new Promise((res) => setTimeout(() => res('timeout'), 30_000))]);
      assert.deepStrictEqual(result, { code: engine.EXIT_RESTART, signal: null }, 'a clean exit 75, never SIGABRT');
      const db = engine.resolveDb([], {}, settings);
      const b = await engine.startEngine({ exe: found.exe, dbPath: db.path, dbSource: db.source, createDb: true });
      assert.strictEqual((await b.stop()).code, 0);
      assert.ok(fs.existsSync(path.join(folder, 'PyPhotoOrganizer.pyphoto.db')) && fs.existsSync(oldDb + '.moved'));
    } finally {
      if (saved === undefined) delete process.env.XDG_CONFIG_HOME;
      else process.env.XDG_CONFIG_HOME = saved;
      fs.rmSync(dir, { recursive: true, force: true });
    }
  });
