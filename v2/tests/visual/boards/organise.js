/*
 * Board scripts: Import window, Album tree editor, Saved filters and Add to album (Spec 7).
 * The album boards share one database, so each starts by discarding the draft an earlier
 * board left (AlbumChanges, AlbumNew make unwritten changes; nothing is ever written).
 */
'use strict';

const iw = (name) => ({ within: { selector: '.import-window' }, name });
const side = (name) => ({ within: { selector: '.sidebar' }, name });

/** Close every message (notice) on screen. */
async function closeNotices(ui) {
  while (await ui.has('Close message')) await ui.click('Close message', { after: 50 });
}

/** The album editor, with no draft left from an earlier board, on the n-th album of the tree. */
async function albums(ui, down = 0) {
  await ui.menu('Albums', 'Album editor…');
  await ui.waitFor({ selector: '.al-tree' });
  if (await ui.has({ selector: '.al-change-list' })) {
    await ui.click({ selector: '.al-changes button', name: 'Discard' });
    await closeNotices(ui);
  }
  // Rows are draggable, so a click on one does not select it here; the arrow keys do.
  for (let i = 0; i < down; i += 1) await ui.key('Down');
}
const TREE = { Trips: 0, 'Tuscany 2019': 1, 'Venice 2022': 2, 'Best of': 3 };

/** Saved filters window; click a row's button (rows: 12 system filters, then Four stars and up, Venice). */
async function savedFilters(ui) {
  await ui.menu('Review', 'Saved filters…');
  await ui.waitFor({ selector: '.saved-window tr' });
}

module.exports = {
  // -- Import window ------------------------------------------------------------------------
  async ImportStart(ui) {
    await ui.menu('Import', 'Import…');
    await ui.waitFor(iw('New import'));
  },
  async ImportRunning(ui) {
    await ui.menu('Import', 'Import…');
    await ui.click({ within: { selector: '.iw-nav' }, name: 'Importing' });
    await ui.waitFor({ selector: '.iw-bar' });
    ui.note('state not reachable: the running import is a Jobs row held at 166 of 272 (no files really importing), so "Just copied" and the eight totals are empty');
  },
  async ImportApprove(ui) {
    await ui.menu('Import', 'Waiting for approval');
    await ui.click({ selector: '.import-window [role=gridcell]', nth: 2 });
  },
  async ImportHistory(ui) {
    await ui.menu('Import', 'Import history');
    await ui.click({ selector: '.iw-sessions [role=option]', name: '10 May 2022' });
  },
  async ImportSimilar(ui) {
    await ui.menu('Import', 'Waiting for approval');
    await ui.click({ selector: '.import-window [role=tab]', name: 'Similar shots' });
    await ui.click({ selector: '.import-window [role=gridcell]', nth: 0 });
    ui.note('state not reachable: the sample library has one waiting pair of similar shots, no burst, no "looks like one in the archive" group');
  },
  async ImportCopies(ui) {
    await ui.menu('Import', 'Waiting for approval');
    await ui.click({ selector: '.import-window [role=tab]', name: 'Copies' });
    ui.note('state not reachable: no waiting import in the sample library has copies or files already in the archive');
  },

  // -- Album tree editor --------------------------------------------------------------------
  async AlbumTree(ui) {
    await albums(ui, TREE['Best of']);
  },
  async AlbumChanges(ui) {
    await albums(ui, TREE['Venice 2022']);
    await ui.click({ within: { selector: '[aria-label="Where its filter looks"]' }, name: 'The whole archive' });
    await ui.key('Down');
    await ui.click('Write as tags');
    await closeNotices(ui);
    ui.note('state not reachable: no move or add-photos change is made (moving needs drag or the Move to list); the draft holds a scope change and a Write as tags change');
  },
  async AlbumNew(ui) {
    await albums(ui, TREE['Trips']);
    await ui.click({ selector: '.al-tools button', name: '+ Album' });
    await ui.click({ selector: '.al-kind', name: 'Filter' });
    await closeNotices(ui);
  },
  async AlbumHandPicked(ui) {
    await albums(ui, TREE['Tuscany 2019']);
    ui.note('state not reachable: the editor has no Suggest photos switch, no suggestions row and no In the album / Find photos to add views');
  },
  async AlbumGrouped(ui) {
    await albums(ui, TREE['Venice 2022']);
    ui.note('state not reachable: the editor has no Group into sub-albums (levels), so no generated sub-albums in the tree');
  },
  async AlbumExport(ui) {
    await albums(ui, TREE['Tuscany 2019']);
    await ui.click({ selector: '.al-settings button', name: 'Set up export…' });
    ui.note('state not reachable: export is set up in a separate Export window, not inline in the album settings as on the board');
  },

  // -- Saved filters and Add to album -------------------------------------------------------
  async FilterList(ui) {
    await savedFilters(ui);
    ui.note('state not reachable: Saved filters is a table dialog; no filter list with a chosen filter, its conditions, matches and the albums that use it');
  },
  async FilterSystem(ui) {
    await savedFilters(ui);
    await ui.click({ selector: '.saved-window button', name: 'Rename', nth: 0 });
    ui.note('state not reachable: no detail pane for a locked system filter; shown is the message when renaming one');
  },
  async FilterEdit(ui) {
    await savedFilters(ui);
    await ui.key('Escape');
    await ui.key('f', ['control']);
    ui.note('state not reachable: a saved filter cannot be changed in place, nor shows what a change does to its albums; shown is the filter window');
  },
  async FilterDelete(ui) {
    await savedFilters(ui);
    await ui.click({ selector: '.saved-window button', name: 'Delete', nth: 12 });
    ui.note('state not reachable: deleting a filter that albums use is refused with a message; no window listing the albums and what happens to them');
  },
  async AddToAlbum(ui) {
    await ui.photo(0);
    await ui.photo(2, ['control']);
    await ui.photo(5, ['control']);
    await ui.key('a');
  },
  async SaveAsAlbum(ui) {
    await ui.click(side('Saved filters'));
    // Ctrl+click opens the filter in a new tab, so the first tab (which later boards start on) keeps All photos.
    await ui.click(side('Four stars and up'), { modifiers: ['control'] });
    await ui.menu('Albums', 'Save as album…');
    await ui.click({ selector: '.al-chip', name: 'Trips' });
    return async () => {           // after the shot: close the dialog and the new tab, kept in the database
      await ui.key('Escape');
      await ui.click('Close Four stars and up');
    };
  },
};
