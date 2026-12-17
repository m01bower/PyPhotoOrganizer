/*
 * Scene scripts for the Albums tab as the approved mockup draws it (D-44; shoot.py SCENES "albums"
 * on the boards' library and "fresh-albums" on a fresh one): the cover wall, a smart album,
 * changing its rules, a new smart album empty and built, a hand-picked album, Save as smart album
 * from Photos and no albums yet. Nothing here writes to the boards' library: the new smart album
 * is shot before Create. The fresh scene deletes the albums an earlier shot made.
 */
'use strict';

async function closeNotices(ui) {
  while (await ui.has('Close message')) await ui.click('Close message', { after: 50 });
}

/** The Albums tab on its cover wall. */
async function wall(ui) {
  await ui.click({ selector: '.top-tab', name: 'Albums' });
  await ui.waitFor({ selector: '.al-wall, .al-empty' });
  await closeNotices(ui);
}

/** Open an album from the cover wall (covers can be dragged, so the click goes to the element). */
async function open(ui, name) {
  await wall(ui);
  // the last match: "Venice" also starts "Venice weekend 2019", which comes first on the wall
  await ui.click({ selector: '.al-cover-name', name, last: true }, { dom: true });
  await ui.waitFor({ selector: '.al-right' });
}

/** A rule from the filter bar's Marks drop-down, then Done: the Albums tab's bar when it is open (Photos
 * stays drawn beneath it), else the Photos bar. */
async function marks(ui, pick, done = true) {
  const bar = (await ui.has({ selector: '.al-tab .filter-bar' })) ? '.al-tab .filter-bar' : '.filter-bar';
  await ui.click({ selector: `${bar} .shortcut`, name: 'Marks' });
  await ui.click({ selector: `${bar} .popover button`, name: pick });
  if (done) await ui.click({ selector: `${bar} .popover button`, name: 'Done' });
}

/** The fresh library with no albums again: what an earlier shot made goes. */
async function noAlbums(ui) {
  const items = async (fn, p) => ((await ui.post(fn, p)) || {}).items || [];
  for (let round = 0; round < 3; round++) {
    for (const a of await items('albums/list_albums', { include_filter_albums: true })) {
      await ui.post('albums/delete_album', { album_id: a.album_id });
    }
  }
}

module.exports = {
  // -- the boards' library (frames 2 to 8) ---------------------------------------------------
  async AlbumsCoverWall(ui) {
    await wall(ui);
  },
  async AlbumsPicasa(ui) {
    await open(ui, 'Best of Italy');
  },
  async AlbumsEditRules(ui) {
    await open(ui, 'Best of Italy');
    await marks(ui, 'Rating: 3 or more', false);
    await ui.waitFor({ selector: '.al-strip' });
    ui.note('the bar\'s Marks drop-down stands in for the mockup\'s Rating list (Rating is not one of the default five shortcuts)');
  },
  async AlbumsNewSmartEmpty(ui) {
    await wall(ui);
    await ui.click({ selector: '.al-wall-top button', name: 'New smart album' });
    await ui.waitFor({ selector: '.al-right input' });
  },
  async AlbumsNewSmart(ui) {
    await wall(ui);
    await ui.click({ selector: '.al-wall-top button', name: 'New smart album' });
    await marks(ui, 'Rating: 4 or more');
    await ui.fill({ selector: '.al-right input[aria-label="Name"]' }, 'Beach days');
    await ui.waitFor({ selector: '.al-strip' });
  },
  async AlbumsHandPicked(ui) {
    await open(ui, 'Venice');
  },
  async SaveSmartAlbum(ui) {
    await marks(ui, 'Rating: 4 or more');
    await ui.click({ selector: '.filter-bar button', name: 'Save as smart album' });
    await ui.waitFor({ selector: '.al-save' });
    return async () => {           // after the shot: nothing made, the bar cleared
      await ui.key('Escape');
      await ui.click({ selector: '.filter-bar button', name: 'Clear' });
    };
  },

  // -- a fresh library (frame 9, then the first albums) --------------------------------------
  async FreshAlbumsEmpty(ui) {
    await noAlbums(ui);
    await wall(ui);
  },
  async FreshAlbumsNewSmart(ui) {
    await noAlbums(ui);
    await wall(ui);
    await ui.click({ selector: '.al-left-tools button', name: 'New smart album' });
    await ui.waitFor({ selector: '.al-right input' });
  },
  async FreshAlbumsSmartMade(ui) {
    await noAlbums(ui);
    await wall(ui);
    await ui.click({ selector: '.al-left-tools button', name: 'New smart album' });
    await marks(ui, 'Favourite: Yes');
    await ui.fill({ selector: '.al-right input[aria-label="Name"]' }, 'Favourites');
    await ui.click({ selector: '.al-strip button', name: 'Create smart album' });
    await ui.waitFor({ selector: '.al-li.on' });
    await closeNotices(ui);
  },
  async FreshAlbumsHandPicked(ui) {
    await noAlbums(ui);
    await wall(ui);
    await ui.click({ selector: '.al-left-tools button', name: 'New album' });
    await ui.fill({ selector: '.al-right input[aria-label="Name"]' }, 'Garden');
    await ui.click({ selector: '.al-strip button', name: 'Create album' });
    await ui.waitFor({ selector: '.al-hand-line' });
    await closeNotices(ui);
  },
  async FreshSaveSmartAlbum(ui) {
    await noAlbums(ui);
    await marks(ui, 'Favourite: Yes');
    await ui.click({ selector: '.filter-bar button', name: 'Save as smart album' });
    await ui.waitFor({ selector: '.al-save' });
    return async () => {
      await ui.key('Escape');
      await ui.click({ selector: '.filter-bar button', name: 'Clear' });
    };
  },
};
