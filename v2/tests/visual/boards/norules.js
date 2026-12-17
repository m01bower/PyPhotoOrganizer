/*
 * Scene empty-smart-album (not boards; D-47, CC-042): a smart album with no rules holds every photo.
 * On the fresh library: New smart album with no rules (every photo, as All photos), named and created
 * with no rules (the quiet line above its photos), then its export set up to a folder (the warning by
 * the settings) and Refresh (the warning in the preview). Each shot builds on the one before.
 */
'use strict';

async function closeNotices(ui) {
  while (await ui.has('Close message')) await ui.click('Close message', { after: 50 });
}

async function wall(ui) {
  await ui.click({ selector: '.top-tab', name: 'Albums' });
  await ui.waitFor({ selector: '.al-wall, .al-empty' });
  await closeNotices(ui);
}

/** The smart album "Everything", made with no rules the first time, opened after. */
async function everything(ui) {
  const list = ((await ui.post('albums/list_albums', { include_filter_albums: true })) || {}).items || [];
  const made = list.find((a) => a.name === 'Everything');
  await wall(ui);
  if (made) {
    await ui.click({ selector: '.al-cover-name', name: 'Everything', last: true }, { dom: true });
  } else {
    await ui.click({ selector: 'button', name: 'New smart album', last: true });
    await ui.fill({ selector: '.al-right input[aria-label="Name"]' }, 'Everything');
    await ui.click({ selector: '.al-strip button', name: 'Create smart album' });
  }
  await ui.waitFor({ selector: '.al-norules' });
  await ui.waitFor({ selector: '.al-grid [role=gridcell]' });
  await closeNotices(ui);
}

/** Its export, from the right panel: set up to a folder (the driver's folder picker). */
async function exportSetUp(ui) {
  await everything(ui);
  await ui.click({ selector: '.al-right button', name: 'Set up export…' });
  await ui.waitFor({ selector: '.al-export-dialog' });
  if (await ui.has({ selector: '.al-export-dialog button', name: 'Set up export…' })) {
    await ui.click({ selector: '.al-export-dialog button', name: 'Set up export…' });
    await ui.click({ selector: '.al-export-dialog [role=radio]', name: 'Folder' });
  }
  await ui.waitFor({ selector: '.al-export-dialog .ae-norules' });
  await ui.waitFor({ selector: '.al-export-dialog .al-mirror' });
  await closeNotices(ui);
}

module.exports = {
  async NoRulesNewSmart(ui) {
    await wall(ui);
    await ui.click({ selector: 'button', name: 'New smart album', last: true });
    await ui.waitFor({ selector: '.al-grid [role=gridcell]' });
    await ui.settle(300);
  },
  async NoRulesAlbum(ui) {
    await everything(ui);
    await ui.settle(300);
  },
  async NoRulesExportSetUp(ui) {
    await exportSetUp(ui);
    await ui.settle(300);
  },
  async NoRulesExportRefresh(ui) {
    await exportSetUp(ui);
    await ui.click({ selector: '.al-export-dialog .al-refresh button', name: 'Refresh' });
    await ui.waitFor({ selector: '.ae-preview .ae-norules' });
    await ui.settle(300);
  },
};
