/*
 * The board scripts: board name -> async (ui) => { ... } that drives the app from a fresh start
 * (Photo Review, nothing selected) into the board's state, the way a person would (ui: see
 * driver.js). A board whose state the app cannot reach takes the closest state and says why
 * with ui.note('state not reachable: <why>'). One file per Spec 7 canvas area in boards/.
 */
'use strict';
const fs = require('fs');
const path = require('path');

const all = {};
for (const f of fs.readdirSync(path.join(__dirname, 'boards')).sort()) {
  if (f.endsWith('.js')) Object.assign(all, require(path.join(__dirname, 'boards', f)));
}
module.exports = all;
