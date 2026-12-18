/* Scene settings-on-top (not boards): Settings, from the top bar's gear, over every place, and the
 * windows Settings opens over it. Each shot notes which window is in front at the middle of the
 * screen and where the gear is, so a gear that opens Settings underneath, or moves, shows in the
 * results. */
'use strict';

const FRONT = `(() => {
  const at = document.elementFromPoint(800, 500);
  const win = at && at.closest('.st-window, .hp-window, .kw-window, .modal-back, .al-window, .import-window, .ut-window, .map-overlay, .ed-view');
  const gear = document.querySelector('.top-icon[aria-label="Settings"]');
  const r = gear ? gear.getBoundingClientRect() : null;
  return 'in front: ' + (win ? win.className.split(' ')[0] : 'the photo grid') +
    (r ? '; the gear at x ' + Math.round(r.left) : '');
})()`;

const front = async (ui) => ui.note(await ui.eval(FRONT));
const tab = (ui, name) => ui.click({ selector: '.top-tab', name });
const gear = (ui) => ui.click({ selector: '.top-icon', name: 'Settings' }, { after: 300 });

const place = (name, ready) => async (ui) => {
  await tab(ui, name);
  await ui.waitFor({ selector: ready }, 8000);
  await ui.settle(300);
  await front(ui);
  await gear(ui);
  await ui.waitFor({ selector: '.st-window' });
  await front(ui);
};

module.exports = {
  SettingsOverAlbums: place('Albums', '.al-window'),
  SettingsOverImport: place('Import', '.import-window'),
  SettingsOverUtilities: place('Utilities', '.ut-window'),
  async ImportGearPlace(ui) {
    await tab(ui, 'Import');
    await ui.waitFor({ selector: '.import-window' }, 8000);
    await ui.settle(300);
    await front(ui);
  },
  async SettingsOverMap(ui) {
    await ui.click({ selector: '.sidebar .box-toggle', name: 'Map' });
    await ui.waitFor({ selector: '.map-overlay' }, 8000);
    await ui.key(',', ['control']);
    await ui.waitFor({ selector: '.st-window' });
    await front(ui);
  },
  async SettingsOverEditor(ui) {
    await ui.photo(0);
    await ui.key('e');
    await ui.waitFor({ selector: '.ed-view' }, 8000);
    await ui.settle(300);
    await ui.key(',', ['control']);
    await ui.waitFor({ selector: '.st-window' });
    await front(ui);
  },
  async SettingsPeople(ui) {
    await tab(ui, 'Albums');
    await ui.waitFor({ selector: '.al-window' }, 8000);
    await gear(ui);
    await ui.click({ selector: '.st-nav-item', name: 'People…' });
    await ui.waitFor({ selector: '.people-window' });
    await front(ui);
  },
};
