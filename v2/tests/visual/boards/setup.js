/*
 * Scene scripts for `--scene setup` (shoot.py SCENES, CC-059): the first-start Setup screen on a new
 * database. The folder picker answers with the scene's "Family" folder, whose PhotoVault already holds
 * 1,234 made-up files (tests/visual/scene_setup.py).
 */
'use strict';

const card = { selector: '.setup-card' };

module.exports = {
  async Setup(ui) { await ui.waitFor(card); await ui.settle(500); },
  async SetupChange(ui) {
    await ui.waitFor(card);
    await ui.click({ selector: '.setup button', name: 'Change names or places' });
    await ui.fill({ selector: 'input', name: 'Name of the photo archive folder' }, 'Family photos');
    await ui.click({ selector: '.setup-folder[aria-label^="VideoVault"] button', name: 'Put it somewhere else…' });
    await ui.settle(600);
  },
  async SetupAsk(ui) {
    await ui.waitFor(card);
    await ui.click({ selector: '.setup-base button', name: 'Choose…' });
    await ui.settle(600);
    await ui.click({ selector: '.setup button', name: 'Set up and start' });
    await ui.waitFor({ selector: '.setup-ask' });
  },
  async SetupProblem(ui) {
    await ui.waitFor(card);
    await ui.fill({ selector: 'input', name: 'Base folder' }, '/proc/PyPhotoOrganizer');
    await ui.settle(600);
    await ui.click({ selector: '.setup button', name: 'Set up and start' });
    await ui.waitFor({ selector: '.setup-error' });
  },
  async SetupDone(ui) {
    // last: the app then closes and opens again to move the database, which ends this engine
    await ui.waitFor(card);
    await ui.click({ selector: '.setup-base button', name: 'Choose…' });
    await ui.settle(600);
    await ui.click({ selector: '.setup button', name: 'Set up and start' });
    await ui.click({ selector: '.setup-ask button', name: 'Use it anyway' });
    await ui.waitFor({ selector: '.setup-card[role=status]' }, 8000);
  },
};
