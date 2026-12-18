/*
 * Scene scripts for `--scene fresh-start` and `--scene fresh-all` (shoot.py SCENES): every area as a
 * new user meets it, on the very first start (no archive disk, no photos) and right after the first
 * import of made-up phone photos (tests/visual/fresh.py: nothing marked, reviewed or saved). Each
 * shot starts again from Photo Review; the last shots of fresh-all change the library (Red X marks,
 * a second import), in order.
 */
'use strict';

const side = (name) => ({ selector: '.sidebar .node-label', name });

async function closeNotices(ui) {
  while (await ui.has('Close message')) await ui.click('Close message', { after: 50 });
}

const util = async (ui, name) => {
  await ui.menu('Import', 'Utilities…');
  await ui.click({ within: 'Utilities list', selector: '.ut-item', name });
};

/** The first start shows Setup before anything else (CC-059): these shots look around first. */
async function notNow(ui) {
  if (await ui.has({ selector: '.setup-card' })) {
    await ui.click({ selector: '.setup-later' });
    await ui.waitFor({ selector: '.top-tab' }, 8000);
  }
}

const settings = (label) => async (ui) => { await ui.menu('Settings', label); };

/** The second card added as a source and imported; waits until the import is done. */
async function importAgain(ui) {
  await ui.menu('Import', 'Import…');
  await ui.click({ selector: '.import-window button', name: 'Add camera, card or phone…' });
  await ui.click({ selector: '[role=dialog] button', name: 'Choose…' });
  await ui.click({ selector: '[role=dialog] button', name: 'Add camera card' });
  await closeNotices(ui);
  await ui.click({ selector: '.iw-go button' });
  for (let i = 0; i < 120; i++) {           // up to a minute
    const jobs = ((await ui.post('jobs/list_jobs', { page_size: 20 })) || {}).items || [];
    if (!jobs.some((j) => j.type === 'import' && ['queued', 'running'].includes(j.state))) break;
    await new Promise((r) => setTimeout(r, 500));
  }
  await ui.settle(600);
}

module.exports = {
  // -- the very first start ---------------------------------------------------------------------
  async FreshStart(ui) { await notNow(ui); },
  async FreshStartImport(ui) { await notNow(ui); await ui.menu('Import', 'Import…'); },
  async FreshStartDisks(ui) { await notNow(ui); await ui.menu('Settings', 'Archive and disks'); },
  async FreshStartHolidays(ui) { await notNow(ui); await ui.menu('Settings', 'Holidays'); await ui.settle(400); },
  async FreshStartReview(ui) { await notNow(ui); await ui.menu('Review', 'Needs review'); },
  async FreshStartMap(ui) { await notNow(ui); await ui.menu('Review', 'Map'); },
  async FreshStartUtilities(ui) { await notNow(ui); await ui.menu('Import', 'Utilities…'); },

  // -- after the first import ---------------------------------------------------------------------
  async FreshReview(ui) { await ui.photo(0); },
  async FreshReviewFilterBar(ui) { await ui.click({ selector: '.shortcut', name: 'Date' }); },
  async FreshReviewWindow(ui) {
    await ui.key('f', ['control']);
    await ui.waitFor({ selector: '.filter-window' });
  },
  async FreshNeedsReview(ui) { await ui.menu('Review', 'Needs review'); },
  async FreshNeedsReviewDates(ui) {
    await ui.menu('Review', 'Needs review');
    for (const name of ['3Needs review', '3 Needs review', 'Level 3 dates']) {
      if (await ui.has(side(name))) {
        await ui.click(side(name));
        await ui.click({ selector: '.rv-thumb img', nth: 2 });   // the photo dated by its file name
        return;
      }
    }
    ui.note('state not reachable: no Level 3 list in the sidebar');
  },
  async FreshDuplicates(ui) { await ui.menu('Review', 'Duplicates'); },
  async FreshSimilar(ui) { await ui.menu('Review', 'Similar photos'); },
  async FreshMap(ui) {
    await ui.menu('Review', 'Map');
    await ui.waitFor({ selector: '.map-bubble' }, 8000);
    await ui.settle(1500);
  },
  async FreshLocations(ui) { await ui.menu('Review', 'Location review'); await ui.settle(1500); },
  async FreshEdit(ui) {
    await ui.photo(0);
    await ui.key('e');
    await ui.waitFor({ selector: '[role=dialog][aria-label="Edit view"]' });
  },
  async FreshUnderwater(ui) {
    await ui.photo(0);
    await ui.key('u');
    await ui.settle(400);
  },
  async FreshDeleteNone(ui) { await ui.menu('Review', 'Delete marked photos…'); },
  async FreshVault(ui) { await ui.menu('Review', 'Delete vault'); },
  async FreshUtilities(ui) { await util(ui, 'Rename archive files'); },
  async FreshUtilCheck(ui) { await util(ui, 'Check the archive'); },
  async FreshUtilSimilar(ui) { await util(ui, 'Find similar photos'); },
  FreshSettingsGeneral: settings('General'),
  FreshSettingsAppearance: settings('Appearance'),
  FreshSettingsDisks: settings('Archive and disks'),
  FreshSettingsImport: settings('Import'),
  async FreshSettingsMap(ui) { await ui.menu('Settings', 'Map storage'); await ui.settle(800); },
  async FreshSettingsHolidays(ui) { await ui.menu('Settings', 'Holidays'); await ui.settle(400); },
  async FreshSettingsHolidaysFind(ui) {
    await ui.menu('Settings', 'Holidays');
    await ui.fill('Search the holidays', 'Diwali');
    await ui.settle(800);
    await ui.scroll('.st-pad', 380);
  },
  FreshSettingsFeatures: settings('Features'),
  FreshSettingsKeys: settings('Keys'),
  FreshSettingsAccounts: settings('Accounts'),
  FreshSettingsBackup: settings('Backup'),
  FreshSettingsAdvanced: settings('Advanced'),
  FreshSettingsPeople: settings('People…'),
  async FreshImportNewPerson(ui) {
    await ui.menu('Import', 'Import…');
    await ui.fill({ selector: '.import-window select[aria-label^="Whose photos"]' }, 'new');
    await ui.focus("New person's name");
    await ui.type('Anna');
  },
  async FreshHelp(ui) { await ui.menu('Help', 'Help'); },
  async FreshHelpKeys(ui) { await ui.key('?'); },

  // -- these change the library ----------------------------------------------------------------
  async FreshSettingsHolidaysUS(ui) {
    await ui.menu('Settings', 'Holidays');
    await ui.fill('Country or religion', 'US');
    await ui.click({ selector: '.st-page button', name: 'Add all holidays of United States' }, { after: 600 });
    await closeNotices(ui);
    await ui.click({ within: { selector: '.hd-item', name: 'Thanksgiving Day' }, name: 'Change…' }, { after: 300 });
    await ui.scroll('.st-pad', 700);
  },
  async FreshDeleteMarked(ui) {
    for (const n of [0, 1, 2]) {
      await ui.photo(n);
      await ui.key('d');
    }
    await closeNotices(ui);
    await ui.menu('Review', 'Delete marked photos…');
  },
  async FreshImportAgain(ui) { await ui.menu('Import', 'Import…'); },
  async FreshImportAgainDone(ui) { await importAgain(ui); },
  async FreshImportAgainReview() {},
};
