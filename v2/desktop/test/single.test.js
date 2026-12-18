/* One app per user (C18): the single-instance lock with a stand-in Electron app, and the plain
   start-up error when another engine already has the library open. */
'use strict';
const test = require('node:test');
const assert = require('node:assert');
const { singleInstance } = require('../src/single');
const engine = require('../src/engine');

function fakeApp(gotLock) {
  const handlers = {};
  return {
    quits: 0,
    handlers,
    requestSingleInstanceLock: () => gotLock,
    quit() { this.quits++; },
    on(name, fn) { handlers[name] = fn; },
  };
}

function fakeWindow({ minimized = false, visible = true } = {}) {
  const calls = [];
  return {
    calls,
    isDestroyed: () => false,
    isMinimized: () => minimized,
    isVisible: () => visible,
    restore: () => calls.push('restore'),
    show: () => calls.push('show'),
    focus: () => calls.push('focus'),
  };
}

test('a second launch quits at once and starts nothing', () => {
  const app = fakeApp(false);
  assert.strictEqual(singleInstance(app, () => null), false);
  assert.strictEqual(app.quits, 1);
  assert.deepStrictEqual(Object.keys(app.handlers), [], 'it listens for nothing');
});

test('the first app keeps running and brings its window back when launched again', () => {
  const app = fakeApp(true);
  let win = null;
  assert.strictEqual(singleInstance(app, () => win), true);
  assert.strictEqual(app.quits, 0);
  app.handlers['second-instance'](); // before the window exists: nothing to do, no error
  win = fakeWindow({ minimized: true, visible: false });
  app.handlers['second-instance']();
  assert.deepStrictEqual(win.calls, ['restore', 'show', 'focus']);
  win = fakeWindow();
  app.handlers['second-instance']();
  assert.deepStrictEqual(win.calls, ['focus']);
});

test('the start-up error shows the plain words when the library is already open', () => {
  const words = 'PyPhotoOrganizer is already open on this library. Switch to that window, or close it first.';
  const tail = ['some log line', words, '(the library lock /x/a.db.lock is held by: pid 1, host h)'];
  const err = engine.startupError(engine.EXIT_ALREADY_OPEN, null, tail);
  err.engineOutput = tail.join('\n');
  assert.strictEqual(err.message, words);
  assert.strictEqual(engine.errorDetail(err), words, 'the dialog shows only the plain words');

  const other = engine.startupError(1, null, ['cannot open /x/a.db: no database at that place']);
  other.engineOutput = 'cannot open /x/a.db: no database at that place';
  assert.match(other.message, /stopped before it was ready \(exit 1\)/);
  assert.match(engine.errorDetail(other), /no database at that place$/);
});

test('a second real engine on the same library is refused with the plain words', { timeout: 120_000 }, async () => {
  const fs = require('fs');
  const os = require('os');
  const path = require('path');
  const engineDir = engine.resolveEngineDir([], {});
  const python = engine.resolvePython(engineDir, [], process.env);
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'pyphoto-single-'));
  const dbPath = path.join(dir, 'lib.db');
  const first = await engine.startEngine({ python, engineDir, dbPath, createDb: true, standins: 'all' });
  try {
    await assert.rejects(engine.startEngine({ python, engineDir, dbPath, createDb: true, standins: 'all' }),
      (e) => e.plain === true && /already open on this library/.test(engine.errorDetail(e)));
    const res = await fetch(`${first.ready.origin}/api/v1/jobs/list_jobs`, { method: 'POST',
      headers: { 'content-type': 'application/json', 'X-PyPhoto-Key': first.ready.key }, body: '{}' });
    assert.strictEqual(res.status, 200, 'the first engine keeps working');
  } finally {
    await first.stop();
    fs.rmSync(dir, { recursive: true, force: true });
  }
});
