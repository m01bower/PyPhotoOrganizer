/*
 * Scene scripts for `--scene fixes` (shoot.py SCENES): the Edited badge in albums, Similar photos, compare and
 * Trash (photos given edits by tests/visual/scene_fixes.py); the sidebar's Trash counts and the selection bar
 * after a delete; compare's details with two photos kept (each filled-in detail once).
 */
'use strict';

async function closeNotices(ui) {
  while (await ui.has('Close message')) await ui.click('Close message', { after: 50 });
}

async function album(ui, name) {
  await ui.click({ selector: '.top-tab', name: 'Albums' });
  await ui.waitFor({ selector: '.al-wall, .al-empty' });
  await closeNotices(ui);
  await ui.click({ selector: '.al-cover-name', name, last: true }, { dom: true });
  await ui.waitFor({ selector: '.al-right' });
  await ui.settle(600);
}

/** The sidebar's Trash line unfolded: Marked with Red X and Delete vault with their counts. */
async function trashOpen(ui) {
  if (!(await ui.has({ selector: '.sidebar button', name: 'Delete vault' }))) await ui.click({ selector: '.sidebar button', name: 'Trash' });
  await ui.waitFor({ selector: '.sidebar button', name: 'Delete vault' });
}

/**
 * Four photos selected and marked with D; in Trash two of them are unticked (kept: their red X goes), then
 * Delete: the two kept stay selected, the deleted ones leave the view and the selection.
 */
async function deleteTwoOfFour(ui) {
  await ui.click({ selector: '.sidebar button', name: 'All photos' });
  await trashOpen(ui);
  await ui.photo(0);
  for (const n of [1, 2, 3]) await ui.photo(n, ['control']);
  await ui.key('d');
  await ui.settle(500);
  const ids = await ui.eval("[...document.querySelectorAll('[role=gridcell][aria-selected=true]')].map((e) => e.dataset.photoId)");
  await ui.key('Delete', ['control']);
  await ui.waitFor({ selector: '.dl-cell' }, 8000);
  for (const id of ids.slice(2)) await ui.click({ selector: `.dl-cell:has([data-thumb="${id}"])` });
  await ui.click({ selector: '.dl-bar-actions button', name: 'Delete' });
  await ui.waitFor({ selector: '.dl-switch-part', name: 'Marked to delete · 0' }, 8000);
  await ui.settle(800);
}

module.exports = {
  async FixEditedHandPicked(ui) {
    await album(ui, 'Venice');
  },
  async FixEditedSmart(ui) {
    await album(ui, 'Best of Italy');
  },
  async FixEditedSimilar(ui) {
    await ui.menu('Review', 'Similar photos');
    await ui.waitFor({ selector: '.stack-strip img' }, 8000);
    await ui.settle(800);
  },
  async FixEditedTrash(ui) {
    await ui.menu('Review', 'Delete vault');
    await ui.waitFor({ selector: '.dl-table' }, 8000);
    await ui.click({ selector: '.dl-switch-part', name: 'Marked to delete' });
    await ui.settle(800);
  },
  async FixCompareDetails(ui) {
    await ui.click({ selector: '.sidebar button', name: 'All photos' });
    await ui.click({ selector: '[data-photo-id="1"]' });
    await ui.key('c');
    await ui.waitFor({ selector: '.compare-view .compare-col' }, 8000);
    await ui.click({ selector: '.compare-col', nth: 2 });
    await ui.key('d');                                   // C goes; A and B are kept and filled in from it
    await ui.waitFor({ selector: '.keep-box.filled' }, 8000);
    await ui.settle(600);
  },
  async FixDeleteWindow(ui) {
    await deleteTwoOfFour(ui);
    await closeNotices(ui);
  },
  async FixDeleteGrid(ui) {
    await deleteTwoOfFour(ui);
    await ui.key('Escape');
    await ui.waitFor({ selector: '.selection-bar' }, 8000);
    await closeNotices(ui);
    await ui.scroll('.sidebar', 10000);                  // the Trash lines at the foot of the sidebar
    await ui.settle(1000);
  },
};
