/*
 * Scene scripts for `--scene folder-trees` (shoot.py SCENES, state from scene_imports.folder_trees):
 * folder trees imported with "Make an album from its folders" ticked (CC-064). The Albums tab shows the
 * My Homes album as the tree on the drive, a folder chosen; the search field suggests each NH with its path.
 */
'use strict';

module.exports = {
  async AlbumFolderTree(ui) {
    await ui.click({ selector: '.top-tab', name: 'Albums' });
    await ui.click({ selector: '.al-cover-name', name: 'My Homes', last: true }, { dom: true });
    await ui.waitFor({ selector: '.al-folder', name: 'NH' });
    await ui.click({ selector: '.al-folder', name: 'NH' });
    await ui.settle(1500);                    // the folder's photos and their thumbnails
  },
  async TagSuggestionsNH(ui) {
    await ui.focus({ selector: '#search-box' });
    await ui.type('NH');
    await ui.waitFor({ selector: '.search-suggest-item' });
    await ui.settle(500);
  },
};
