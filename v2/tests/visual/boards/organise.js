/*
 * Board scripts: Import window, Albums (shot in the Albums tab, D-44) and Add to album (Spec 7).
 * Nothing is written to the boards' library.
 */
'use strict';

const iw = (name) => ({ within: { selector: '.import-window' }, name });

/** Close every message (notice) on screen. */
async function closeNotices(ui) {
  while (await ui.has('Close message')) await ui.click('Close message', { after: 50 });
}

/* The album tree editor and the Saved filters window are gone (D-44): these boards are shot in the
 * Albums tab state that took their place (boards/albums.js draws the approved mockup frame by frame). */
const AL = require('./albums');
const replaced = (ui, by) => ui.note(`board replaced by the approved album mockup (D-44): shot as ${by}`);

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
    ui.note('the running import is held at 166 of 272 (no files really importing), so the time left and photos a second are not shown');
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
    await ui.click({ selector: '.import-window [role=gridcell]', name: 'IMG_5043' });
  },
  async ImportCopies(ui) {
    await ui.menu('Import', 'Waiting for approval');
    await ui.click({ selector: '.import-window [role=tab]', name: 'Copies' });
  },

  // -- Albums (D-44: the Albums tab replaced the album tree editor and Saved filters) ---------
  async AlbumTree(ui) {
    replaced(ui, 'AlbumsPicasa, a smart album');
    await AL.AlbumsPicasa(ui);
  },
  async AlbumChanges(ui) {
    replaced(ui, "AlbumsEditRules: album changes save at once; only a smart album's rules wait for Save rules");
    await AL.AlbumsEditRules(ui);
  },
  async AlbumNew(ui) {
    replaced(ui, 'AlbumsNewSmart');
    await AL.AlbumsNewSmart(ui);
  },
  async AlbumHandPicked(ui) {
    replaced(ui, 'AlbumsHandPicked');
    await AL.AlbumsHandPicked(ui);
  },
  async AlbumGrouped(ui) {
    replaced(ui, 'a smart album, whose right panel groups it into sub-albums');
    await AL.AlbumsPicasa(ui);
  },
  async AlbumExport(ui) {
    replaced(ui, "the album's Set up export…");
    await AL.AlbumsHandPicked(ui);
    await ui.click({ selector: '.al-right button', name: 'Set up export…' });
  },

  // -- Saved filters (now smart albums) and Add to album ------------------------------------
  async FilterList(ui) {
    replaced(ui, 'the cover wall showing smart albums only: a saved search is a smart album now');
    await AL.AlbumsCoverWall(ui);
    await ui.click({ selector: '.al-wall-top button', name: 'Smart' });
  },
  async FilterSystem(ui) {
    ui.note('state not reachable: system filters are no longer listed (D-44); they work behind Needs review');
    await AL.AlbumsCoverWall(ui);
  },
  async FilterEdit(ui) {
    replaced(ui, "AlbumsEditRules: a smart album's rules change on its filter bar");
    await AL.AlbumsEditRules(ui);
  },
  async FilterDelete(ui) {
    replaced(ui, "a smart album's Delete album");
    await AL.AlbumsPicasa(ui);
    await ui.click({ selector: '.al-p-foot button', name: 'Delete album' });
  },
  async AddToAlbum(ui) {
    await ui.photo(0);
    await ui.photo(2, ['control']);
    await ui.photo(5, ['control']);
    await ui.key('a');
    await ui.click({ selector: '.al-pick', name: 'Birthday dinner 2025' });
  },
  async SaveAsAlbum(ui) {
    replaced(ui, "SaveSmartAlbum, the filter bar's Save as smart album");
    return AL.SaveSmartAlbum(ui);
  },
};
