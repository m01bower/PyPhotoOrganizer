/* The desktop log (C18): it rotates at its size limit, keeps a fixed number of files, and splits
   child output into lines with a bounded buffer. */
'use strict';
const test = require('node:test');
const assert = require('node:assert');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { createLog, lineSplitter } = require('../src/log');

function tmpDir() {
  return fs.mkdtempSync(path.join(os.tmpdir(), 'pyphoto-log-'));
}

test('the log rotates at its size limit and keeps three files', () => {
  const dir = tmpDir();
  try {
    const log = createLog(dir, { maxBytes: 1000, keep: 3 });
    for (let i = 0; i < 200; i++) log.write('info', `line ${i} ${'x'.repeat(40)}`);
    log.close();
    const files = fs.readdirSync(dir).sort();
    assert.deepStrictEqual(files, ['main.log', 'main.log.1', 'main.log.2']);
    for (const f of files) assert.ok(fs.statSync(path.join(dir, f)).size <= 1000, `${f} stays under the limit`);
    assert.match(fs.readFileSync(path.join(dir, 'main.log'), 'utf8'), /line 199 x+\n$/);
    const again = createLog(dir, { maxBytes: 1000, keep: 3 }); // a restart continues the same file
    again.write('error', 'after restart', { code: 5 });
    again.close();
    assert.match(fs.readFileSync(path.join(dir, 'main.log'), 'utf8'), /error +after restart \{ code: 5 \}\n$/);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test('console output is copied into the log and still printed', () => {
  const dir = tmpDir();
  try {
    const log = createLog(dir);
    const printed = [];
    const fake = { log: (...a) => printed.push(a.join(' ')), info() {}, warn: (...a) => printed.push(a.join(' ')),
                   error() {}, debug() {} };
    log.captureConsole(fake);
    fake.log('SMOKE page: ok');
    fake.warn('blocked request to x');
    log.close();
    assert.deepStrictEqual(printed, ['SMOKE page: ok', 'blocked request to x']);
    const text = fs.readFileSync(log.file, 'utf8');
    assert.match(text, /info +SMOKE page: ok/);
    assert.match(text, /warn +blocked request to x/);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test('a log folder that cannot be made never stops the app', () => {
  const dir = tmpDir();
  try {
    const blocker = path.join(dir, 'file');
    fs.writeFileSync(blocker, '');
    const log = createLog(path.join(blocker, 'logs'));
    log.write('info', 'dropped');
    log.close();
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test('child output becomes lines and an endless line cannot grow the buffer', () => {
  const lines = [];
  const split = lineSplitter((l) => lines.push(l), 10);
  split.push('one\r\ntw');
  split.push('o\n');
  split.push('x'.repeat(25));
  split.end();
  assert.deepStrictEqual(lines, ['one', 'two', 'x'.repeat(10), 'x'.repeat(10), 'x'.repeat(5)]);
});
