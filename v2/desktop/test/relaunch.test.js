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

const { appImageRestartCommand, restartApp } = require('../src/engine');
const { spawnSync } = require('node:child_process');

test('inside an AppImage the restart waits for this app to end, then starts the AppImage file', () => {
  const [cmd, args] = appImageRestartCommand({ APPIMAGE: '/apps/P.AppImage' }, ['/tmp/.mount_x/pyphoto', '--a'], 1234);
  assert.strictEqual(cmd, '/bin/sh');
  assert.deepStrictEqual(args.slice(2), ['pyphoto-restart', '1234', '/apps/P.AppImage', '--a']);
});

test('the restart shell really runs the program with its arguments once the process is gone', () => {
  const [cmd, args] = appImageRestartCommand({ APPIMAGE: '/bin/echo' }, ['x', 'hello', 'there'], 999999999);
  const r = spawnSync(cmd, args, { encoding: 'utf8', timeout: 5000 });
  assert.strictEqual(r.stdout, 'hello there\n');
});

test('restartApp spawns a detached shell inside an AppImage and uses relaunch outside one', () => {
  const calls = [];
  const spawn = (c, a, o) => { calls.push(['spawn', c, o.detached]); return { unref() { calls.push(['unref']); } }; };
  const relaunch = (o) => calls.push(['relaunch', o]);
  assert.strictEqual(restartApp({ env: { APPIMAGE: '/a' }, argv: ['x'], pid: 1, spawn, relaunch }), 'appimage');
  assert.strictEqual(restartApp({ env: {}, argv: ['e', '.'], pid: 1, spawn, relaunch }), 'electron');
  assert.deepStrictEqual(calls, [['spawn', '/bin/sh', true], ['unref'], ['relaunch', { args: ['.'] }]]);
});
