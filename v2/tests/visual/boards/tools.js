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
  // Scene map-browse (not boards): the photos beside the map given more room.
  async MapBrowseDefault(ui) {
    await map(ui);
    await ui.wheel({ selector: '.map-bubble' }, 8);
  },
  async MapBrowsePicked(ui) {
    await map(ui);
    await ui.wheel({ selector: '.map-bubble' }, 8);
    await ui.click({ selector: '.map-bubble', name: '16' }, { after: 600 });
  },
  async MapBrowsePhotos(ui) {
    await map(ui);
    await ui.wheel({ selector: '.map-bubble' }, 8);
    await ui.click({ selector: '.map-bubble', name: '16' }, { after: 600 });
    await ui.click({ selector: 'button[aria-label="Mostly photos, small map"]' }, { after: 800 });
    await ui.click({ selector: '.map-thumbs .cell' });
    await ui.key('Right', ['shift']);
  },
  async MapBrowseBack(ui) {
    await module.exports.MapBrowsePhotos(ui);
    await ui.key(' ');
    await ui.waitFor({ selector: '.large-view' });
    await ui.key('Escape');
  },
  async MapLocations(ui) {
    await ui.menu('Review', 'Location review');
    NO_WORLD.forEach((n) => ui.note(n));
  },

  async SettingsAppearance(ui) { await ui.menu('Settings', 'Appearance'); },
  async SettingsFeatures(ui) { await ui.menu('Settings', 'Features'); },
  async SettingsMap(ui) {
    await ui.menu('Settings', 'Map storage');
    await ui.waitFor({ selector: '.storage-table tbody tr' }, 8000);
  },

  async HelpHome(ui) { await ui.menu('Help', 'Help'); },
  async HelpArticle(ui) { await ui.menu('Help', 'Copy or Move: your originals'); },
  async HelpKeys(ui) { await ui.key('?'); },
};
