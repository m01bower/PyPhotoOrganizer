'use strict';
const test = require('node:test');
const assert = require('node:assert');
const { relaunchOptions } = require('../src/engine');

test('inside an AppImage the app starts the AppImage file again, not its temporary mount', () => {
  const opts = relaunchOptions({ APPIMAGE: '/apps/PyPhotoOrganizer.AppImage' }, ['/tmp/.mount_x/pyphoto', '--flag']);
  assert.deepStrictEqual(opts, { execPath: '/apps/PyPhotoOrganizer.AppImage', args: ['--flag'] });
});

test('outside an AppImage Electron starts the same program with the same arguments', () => {
  assert.deepStrictEqual(relaunchOptions({}, ['/usr/bin/electron', '.', '--x']), { args: ['.', '--x'] });
});
