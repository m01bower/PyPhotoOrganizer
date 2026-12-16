/* Boards of the Utilities window, the map, Settings and Help. */
'use strict';

const NO_WORLD = process.env.PYPHOTO_BOARDS_WORLD_MAP ? [] :
  ['no base map: the test data has no world.pmtiles (set PYPHOTO_BOARDS_WORLD_MAP to one to draw it)'];

const util = async (ui, name) => {
  await ui.menu('Import', 'Utilities…');
  await ui.click({ within: 'Utilities list', selector: '.ut-item', name });
};

const map = async (ui) => {
  await ui.menu('Review', 'Map');
  await ui.waitFor({ selector: '.map-bubble' }, 8000);
  NO_WORLD.forEach((n) => ui.note(n));
};

module.exports = {
  async UtilRename(ui) { await util(ui, 'Rename archive files'); },
  async UtilCheck(ui) { await util(ui, 'Check the archive'); },
  async UtilRunning(ui) { await util(ui, 'Find similar photos'); },

  async MapItaly(ui) {
    await map(ui);
    await ui.wheel({ selector: '.map-bubble' }, 8);
  },
  async MapTuscany(ui) {
    await map(ui);
    await ui.wheel({ selector: '.map-bubble' }, 8);
    await ui.wheel({ selector: '.map-bubble', name: '16' }, 14);
    await ui.click({ selector: '.map-bubble' }, { after: 400 });
  },
  async MapLocations(ui) {
    await ui.menu('Review', 'Location review');
    NO_WORLD.forEach((n) => ui.note(n));
  },

  async SettingsAppearance(ui) { await ui.menu('Settings', 'Appearance'); },
  async SettingsFeatures(ui) {
    await ui.menu('Settings', 'Features');
    ui.note('state not reachable: Settings › Features says "This page is not built yet"');
  },
  async SettingsMap(ui) {
    await ui.menu('Settings', 'Map storage');
    ui.note('state not reachable: Settings › Map storage says "This page is not built yet"; '
      + 'the map window\'s Map storage dialog is shown instead');
    await ui.click('Close Settings');
    await map(ui);
    await ui.click('Map storage');
  },

  async HelpHome(ui) { await ui.menu('Help', 'Help'); },
  async HelpArticle(ui) { await ui.menu('Help', 'Copy or Move: your originals'); },
  async HelpKeys(ui) { await ui.key('?'); },
};
