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

/** The album editor, with no draft left from an earlier board, on the named album of the tree. */
async function albums(ui, name) {
  await ui.menu('Albums', 'Album editor…');
  await ui.waitFor({ selector: '.al-tree' });
  if (await ui.has({ selector: '.al-change-list' })) {
    await ui.click({ selector: '.al-changes button', name: 'Discard' });
    await closeNotices(ui);
  }
  if (name) await pick(ui, name);
}
/** Choose an album in the tree (rows are draggable, so the click goes to the element itself). */
async function pick(ui, name) {
  await ui.click({ selector: '.al-tree .al-row-label', name }, { dom: true });
}
const ALBUM_ID = { Trips: '1' };

/** Saved filters window, on the named filter of its list. */
async function savedFilters(ui, name) {
  await ui.menu('Review', 'Saved filters…');
  await ui.waitFor({ selector: '.sf-row' });
  if (name) await ui.click({ selector: '.sf-row', name });
  await ui.waitFor({ selector: '.sf-title' });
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
    await albums(ui, 'Best of');
  },
  async AlbumChanges(ui) {
    await albums(ui, 'Venice 2022');
    await ui.click({ within: { selector: '[aria-label="Where its filter looks"]' }, name: 'Within the parent' });
    await pick(ui, 'Best of');
    await ui.fill({ selector: 'select[aria-label="Move to"]' }, ALBUM_ID.Trips);
    await pick(ui, 'Tuscany 2019');
    await ui.click({ selector: '.al-views button', name: 'Find photos to add' });
    await ui.waitFor({ selector: '.al-find .al-tick' });
    await ui.click({ selector: '.al-find .al-tick', nth: 0 }, { dom: true });
    await ui.click({ selector: '.al-find .al-tick', nth: 1 }, { dom: true });
    await ui.click({ selector: '.al-find button', name: 'Add 2 photos' });
    await ui.click({ selector: '.al-views button', name: 'In the album' });
    await pick(ui, 'Best of');
    await closeNotices(ui);
  },
  async AlbumNew(ui) {
    await albums(ui, 'Tuscany 2019');
    await ui.click({ selector: '.al-tools button', name: 'New album' });
    await ui.waitFor({ selector: '.al-row.on .al-name', name: 'New album' });
    await ui.click({ selector: '.al-kind', name: 'Filter' });
    await ui.fill({ selector: '.al-settings select[aria-label="Saved filter"]' }, '3');
    await closeNotices(ui);
  },
  async AlbumHandPicked(ui) {
    await albums(ui, 'Tuscany 2019');
    await ui.waitFor({ selector: '.al-suggest .al-tick' });
  },
  async AlbumGrouped(ui) {
    await albums(ui, 'Four stars by year');
    await ui.waitFor({ selector: '.al-gen' });
    await ui.click({ selector: '.al-gen .al-chev', nth: 0 }, { dom: true });
  },
  async AlbumExport(ui) {
    await albums(ui, 'Tuscany 2019');
    await ui.scroll('.al-settings', 2000);
  },

  // -- Saved filters and Add to album -------------------------------------------------------
  async FilterList(ui) {
    await savedFilters(ui, 'Four stars and up');
  },
  async FilterSystem(ui) {
    await savedFilters(ui, 'Needs a date');
  },
  async FilterEdit(ui) {
    await savedFilters(ui, 'Four stars and up');
    await ui.click({ selector: '.sf-head button', name: 'Edit' });
    await ui.click({ selector: '.sf-cond .sf-value' });
    await ui.click({ selector: '.sf-conds .pill', name: '3 or more' });
    await ui.waitFor({ selector: '.sf-use .al-amber' });
  },
  async FilterDelete(ui) {
    await savedFilters(ui, 'Venice');
    await ui.click({ selector: '.sf-head button[aria-label="Delete"]' });
  },
  async AddToAlbum(ui) {
    await ui.photo(0);
    await ui.photo(2, ['control']);
    await ui.photo(5, ['control']);
    await ui.key('a');
    await ui.click({ selector: '.al-pick', name: 'Birthday dinner 2025' });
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
