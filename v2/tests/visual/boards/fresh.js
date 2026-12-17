/*
 * Scene scripts for `--scene fresh-albums` (shoot.py SCENES): the album editor on a fresh library
 * (a real import of made-up photos, no albums, no saved filters of the operator's own), from
 * empty to a written filter album. Every shot starts again from Photo Review; a draft left by
 * the shot before, and any album or filter of the operator's own, are deleted first (albums()).
 */
'use strict';

/** The library fresh again (the shot before may have left a draft, an album or a filter: the shooter
 * clears the page's storage between shots, so Discard cannot know a filter was built for its
 * draft), then Albums. */
async function albums(ui) {
  const items = async (fn, p) => ((await ui.post(fn, p)) || {}).items || [];
  for (const d of await items('albums/list_album_drafts', {})) await ui.post('albums/delete_album_draft', { draft_id: d.draft_id });
  for (const a of await items('albums/list_albums', { include_filter_albums: true })) await ui.post('albums/delete_album', { album_id: a.album_id });
  for (const f of await items('filters/list_saved_filters', { page_size: 1000 })) {
    if (!f.is_system) await ui.post('filters/delete_saved_filter', { filter_id: f.filter_id });
  }
  await ui.menu('Albums', 'Album editor…');
  await ui.waitFor({ selector: '.al-tools' });
  await closeNotices(ui);
}

async function closeNotices(ui) {
  while (await ui.has('Close message')) await ui.click('Close message', { after: 50 });
}

/** + Album, named. */
async function newAlbum(ui, name) {
  await ui.click({ selector: '.al-tools button', name: 'New album' });
  await ui.waitFor({ selector: 'input[aria-label="Album name"]' });
  await ui.fill({ selector: 'input[aria-label="Album name"]' }, name);
  await ui.key('Enter');
}

/** + Album, Filter, + Build a new filter here…, Year 2019 and 2021, Use. */
async function built(ui) {
  await newAlbum(ui, 'Summer trips');
  await ui.click({ selector: '.al-kind', name: 'Filter' });
  await ui.click({ selector: 'button[aria-label="Saved filter"]' });
  await ui.click({ selector: '[role=option]', name: '+ Build a new filter here…' });
  await ui.waitFor({ selector: '.al-fb' });
  await ui.click({ selector: '.al-fb .line-more', name: 'Set Year' });
  await ui.click({ selector: '.al-fb .pill', name: '2019' });
  await ui.click({ selector: '.al-fb .pill', name: '2021' });
}

module.exports = {
  async FreshAlbumsEmpty(ui) {
    await albums(ui);
  },
  async FreshAlbumsHandPicked(ui) {
    await albums(ui);
    await newAlbum(ui, 'Garden');
    await closeNotices(ui);
  },
  async FreshAlbumsNone(ui) {
    await albums(ui);
    await newAlbum(ui, 'Family');
    await ui.click({ selector: '.al-kind', name: 'None' });
    await closeNotices(ui);
  },
  async FreshAlbumsFilter(ui) {
    await albums(ui);
    await newAlbum(ui, 'Summer trips');
    await ui.click({ selector: '.al-kind', name: 'Filter' });
    await closeNotices(ui);
  },
  async FreshAlbumsFilterList(ui) {
    await albums(ui);
    await newAlbum(ui, 'Summer trips');
    await ui.click({ selector: '.al-kind', name: 'Filter' });
    await closeNotices(ui);
    await ui.click({ selector: 'button[aria-label="Saved filter"]' });
  },
  async FreshAlbumsBuild(ui) {
    await albums(ui);
    await built(ui);
    await closeNotices(ui);
  },
  async FreshAlbumsScope(ui) {
    await albums(ui);
    await built(ui);
    await ui.click({ selector: '.al-fb button', name: 'Use for' });
    await ui.waitFor({ within: { selector: '[aria-label="Where its filter looks"]' }, name: 'The whole archive' });
    await closeNotices(ui);
  },
  async FreshAlbumsWritten(ui) {
    await albums(ui);
    await built(ui);
    await ui.click({ selector: '.al-fb button', name: 'Use for' });
    await ui.click({ within: { selector: '[aria-label="Where its filter looks"]' }, name: 'The whole archive' });
    await ui.key('s', ['control']);
    await ui.waitFor({ selector: '.al-thumbs img' });
    await closeNotices(ui);
  },
};
