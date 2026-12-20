'use strict';
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const { windowTitle } = require('../src/title');

test('the window is called PyPhotoOrganizer, whatever Chromium shows while the page loads', () => {
  assert.strictEqual(windowTitle('PyPhotoOrganizer'), 'PyPhotoOrganizer');
  assert.strictEqual(windowTitle(''), 'PyPhotoOrganizer');
  assert.strictEqual(windowTitle(undefined), 'PyPhotoOrganizer');
  assert.strictEqual(windowTitle('127.0.0.1:40123/launch/abc'), 'PyPhotoOrganizer');
  assert.strictEqual(windowTitle('http://127.0.0.1:40123/'), 'PyPhotoOrganizer');
});

test('no window title is made from the database path', () => {
  const main = fs.readFileSync(path.join(__dirname, '../src/main.js'), 'utf8');
  for (const line of main.split('\n')) {
    if (/\btitle:|setTitle\(/.test(line)) assert.ok(!line.includes('dbPath'), line.trim());
  }
  const page = fs.readFileSync(path.join(__dirname, '../../screens/index.html'), 'utf8');
  assert.match(page, /<title>PyPhotoOrganizer<\/title>/);
});
