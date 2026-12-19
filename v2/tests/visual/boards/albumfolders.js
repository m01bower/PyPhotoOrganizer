/*
 * Scene scripts for `--scene album-folders` (shoot.py SCENES, state from scene_imports.album_folders):
 * a folder-tree album's own folders (CC-067). Folders view (path, tiles, the photos directly here), the
 * tree open at every depth in the album list, the List view, and the tree in the Photos sidebar.
 */
'use strict';

async function openAlbum(ui) {
  await ui.click({ selector: '.top-tab', name: 'Albums' });
  await ui.click({ selector: '.al-cover-name', name: 'Family Pictures', last: true }, { dom: true });
  await ui.waitFor({ selector: '.al-folder', name: '1957' });
  await ui.click({ selector: '.al-viewswitch button', name: 'Folders' });   // the album remembers its view
}

module.exports = {
  async AlbumFoldersView(ui) {
    await openAlbum(ui);
    await ui.waitFor({ selector: '.al-tile-name', name: '1957' });
    await ui.settle(1500);
  },
  async AlbumFoldersInside(ui) {
    await openAlbum(ui);
    await ui.click({ selector: '.al-folder', name: '1957' });
    await ui.waitFor({ selector: '.al-tile-name', name: '(07) July' });
    await ui.settle(1500);
  },
  async AlbumFoldersList(ui) {
    await openAlbum(ui);
    await ui.click({ selector: '.al-viewswitch button', name: 'List' });
    await ui.settle(1800);
  },
  async AlbumFoldersSidebar(ui) {
    await ui.click({ selector: '.node-text', name: 'Family Pictures' });
    await ui.waitFor({ selector: '.node-text', name: '1957' });
    await ui.click({ selector: '.node-chev', name: 'Open 1957' });
    await ui.waitFor({ selector: '.node-text', name: '(07) July' });
    await ui.settle(1500);
  },
};
