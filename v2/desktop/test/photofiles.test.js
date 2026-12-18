/* Open a photo's files (CC-056): the page's request and the file on disk are checked before shell opens it. */
'use strict';
const test = require('node:test');
const assert = require('node:assert');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { checkRequest, checkedFile, checkedFolder } = require('../src/photofiles');

test('only a photo ID, which file and how are accepted from the page', () => {
  assert.deepStrictEqual(checkRequest({ photoId: 7, which: 'original', how: 'open' }), { photoId: 7, which: 'original', how: 'open' });
  assert.deepStrictEqual(checkRequest({ photoId: 7, which: 'archive', how: 'folder', path: '/etc/passwd' }),
    { photoId: 7, which: 'archive', how: 'folder' }, 'anything else is dropped');
  for (const bad of [null, 'x', {}, { photoId: '7', which: 'original', how: 'open' }, { photoId: 0, which: 'original', how: 'open' },
    { photoId: 1.5, which: 'original', how: 'open' }, { photoId: 7, which: '/etc/passwd', how: 'open' },
    { photoId: 7, which: 'original', how: 'run' }]) {
    assert.strictEqual(checkRequest(bad), null, JSON.stringify(bad));
  }
});

function place() {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'photofiles-'));
  const archive = path.join(dir, 'archive');
  fs.mkdirSync(path.join(archive, '2019'), { recursive: true });
  const copy = path.join(archive, '2019', 'a.jpg');
  fs.writeFileSync(copy, 'jpeg');
  const original = path.join(dir, 'card', 'IMG_1.JPG');
  fs.mkdirSync(path.dirname(original));
  fs.writeFileSync(original, 'jpeg');
  const outside = path.join(dir, 'secret.txt');
  fs.writeFileSync(outside, 'secret');
  return { dir, archive, copy, original, outside };
}

test('an existing original and archive copy are opened by their real paths', () => {
  const p = place();
  try {
    const files = { original: { path: p.original, root: null }, copy: { path: p.copy, root: p.archive } };
    assert.deepStrictEqual(checkedFile(files, 'original'), { file: fs.realpathSync(p.original) });
    assert.deepStrictEqual(checkedFile(files, 'archive'), { file: fs.realpathSync(p.copy) });
  } finally {
    fs.rmSync(p.dir, { recursive: true, force: true });
  }
});

test('a missing file, a folder, an unknown disk and a relative path are refused', () => {
  const p = place();
  try {
    const gone = { original: { path: path.join(p.dir, 'card', 'gone.jpg') }, copy: { path: path.join(p.archive, 'gone.jpg'), root: p.archive } };
    assert.deepStrictEqual(checkedFile(gone, 'original'), { reason: 'missing' });
    assert.deepStrictEqual(checkedFile(gone, 'archive'), { reason: 'missing' });
    assert.deepStrictEqual(checkedFile({ original: { path: path.join(p.dir, 'card') } }, 'original'), { reason: 'missing' });
    assert.deepStrictEqual(checkedFile({ copy: { path: null, root: null } }, 'archive'), { reason: 'unknown' });
    assert.deepStrictEqual(checkedFile({ original: { path: 'card/IMG_1.JPG' } }, 'original'), { reason: 'unknown' });
    assert.deepStrictEqual(checkedFile({ copy: { path: p.copy, root: null } }, 'archive'), { reason: 'unknown' });
    assert.deepStrictEqual(checkedFile(null, 'original'), { reason: 'unknown' });
  } finally {
    fs.rmSync(p.dir, { recursive: true, force: true });
  }
});

test('an archive copy that leads out of its disk folder is refused', () => {
  const p = place();
  try {
    const link = path.join(p.archive, '2019', 'link.jpg');
    fs.symlinkSync(p.outside, link);
    assert.deepStrictEqual(checkedFile({ copy: { path: link, root: p.archive } }, 'archive'), { reason: 'outside' });
    const sibling = p.archive + '-other';
    fs.mkdirSync(sibling);
    fs.writeFileSync(path.join(sibling, 'b.jpg'), 'jpeg');
    assert.deepStrictEqual(checkedFile({ copy: { path: path.join(sibling, 'b.jpg'), root: p.archive } }, 'archive'), { reason: 'outside' },
      'a folder whose name only starts like the archive is outside it');
    assert.deepStrictEqual(checkedFile({ copy: { path: path.join(p.archive, '..', 'secret.txt'), root: p.archive } }, 'archive'), { reason: 'outside' });
  } finally {
    fs.rmSync(p.dir, { recursive: true, force: true });
  }
});

test('Show last export folder opens only an existing folder the engine named (CC-061)', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'lastexport-'));
  try {
    const out = path.join(dir, 'Lightroom in');
    fs.mkdirSync(out);
    const file = path.join(dir, 'a.jpg');
    fs.writeFileSync(file, 'jpeg');
    const link = path.join(dir, 'link');
    fs.symlinkSync(out, link);
    assert.deepStrictEqual(checkedFolder({ folder: out, destination_name: 'Lightroom in' }), { folder: fs.realpathSync(out) });
    assert.deepStrictEqual(checkedFolder({ folder: link }), { folder: fs.realpathSync(out) }, 'symlinks followed');
    assert.deepStrictEqual(checkedFolder(null), { reason: 'none' });
    assert.deepStrictEqual(checkedFolder({ folder: null }), { reason: 'unknown' });
    assert.deepStrictEqual(checkedFolder({ folder: 'relative/place' }), { reason: 'unknown' });
    assert.deepStrictEqual(checkedFolder({ folder: file }), { reason: 'missing' }, 'a file is never opened');
    assert.deepStrictEqual(checkedFolder({ folder: path.join(dir, 'gone') }), { reason: 'missing' });
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});
