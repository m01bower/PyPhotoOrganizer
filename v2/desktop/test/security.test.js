/* The security build check and the menu skeleton (C18). */
'use strict';
const test = require('node:test');
const assert = require('node:assert');
const { checkSecurity } = require('../scripts/check-security');
const { MENU, buildMenuTemplate } = require('../src/menu');

test('the locked-down security settings are unchanged', () => {
  assert.deepStrictEqual(checkSecurity(), []);
});

test('the menu bar has Spec 7 menus and every item sends its command', () => {
  assert.deepStrictEqual(MENU.map(([label]) => label), ['File', 'Filter', 'View', 'Actions', 'Albums', 'Help']);
  const sent = [];
  let quit = 0;
  let logs = 0;
  const template = buildMenuTemplate({ send: (c) => sent.push(c), quit: () => quit++, showLogFolder: () => logs++,
                                       isDev: false, platform: 'linux' });
  const items = template.flatMap((m) => m.submenu).filter((i) => i.click);
  items.forEach((i) => i.click());
  const commands = MENU.flatMap(([, list]) => list.map(([, c]) => c));
  assert.deepStrictEqual(sent, commands);
  assert.strictEqual(quit, 1);
  assert.strictEqual(logs, 1, 'Help > Show log folder opens the log folder');
  assert.ok(template.find((m) => m.label === '&Help').submenu.some((i) => i.id === 'app.show-log-folder'));
  assert.ok(!items.some((i) => i.role), 'no developer items outside development');
  const dev = buildMenuTemplate({ send() {}, quit() {}, isDev: true, platform: 'linux' }).flatMap((m) => m.submenu);
  assert.deepStrictEqual(dev.filter((i) => i.role).map((i) => i.role), ['reload', 'toggleDevTools']);
  const single = items.filter((i) => i.accelerator && !/CmdOrCtrl|F1/.test(i.accelerator));
  assert.ok(single.every((i) => i.registerAccelerator === false), 'single keys never steal typing');
});
