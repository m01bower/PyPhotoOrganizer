/* The window watchdog (C18): the last engine calls for the log, and one offer to reload a window
   stuck for longer than HANG_MS. */
'use strict';
const test = require('node:test');
const assert = require('node:assert');
const { recentCalls, hangWatch } = require('../src/watchdog');

test('keeps the last engine calls, named by function, and ignores other addresses', () => {
  const calls = recentCalls(2, () => new Date('2026-12-17T19:27:31.177Z'));
  assert.strictEqual(calls.words(), 'none');
  calls.add('http://127.0.0.1:4000/api/v1/edits/get_edits', 200);
  calls.add('http://127.0.0.1:4000/img/1/abc/1/small', 200);
  calls.add('http://127.0.0.1:4000/api/v1/edits/preview_edit', 200);
  calls.add('http://127.0.0.1:4000/api/v1/edits/get_straighten_angle', 'net::ERR_ABORTED');
  assert.strictEqual(calls.words(),
    'edits/preview_edit 200 at 19:27:31.177; edits/get_straighten_angle net::ERR_ABORTED at 19:27:31.177');
});

test('offers a reload once when the window stays stuck, and not when it recovers in time', () => {
  const pending = new Map();
  let id = 0;
  const timers = { setTimeout: (fn) => { pending.set(++id, fn); return id; }, clearTimeout: (t) => pending.delete(t) };
  let offers = 0;
  const watch = hangWatch({ onLongHang: () => offers++, timers });
  watch.unresponsive();
  watch.responsive(); // back in time
  assert.strictEqual(pending.size, 0);
  watch.unresponsive();
  watch.unresponsive(); // the same hang
  assert.strictEqual(pending.size, 1);
  [...pending.values()][0]();
  assert.strictEqual(offers, 1);
  watch.stop();
});
