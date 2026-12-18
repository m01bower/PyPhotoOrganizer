/*
 * Scene script for `--scene import-album-choice` (shoot.py SCENES, state from scene_imports.album_choice):
 * the Import window with a source of event folders, "Make an album from its folders" ticked, beside a
 * source of date folders left off (CC-064). Nothing is imported.
 */
'use strict';

module.exports = {
  async ImportAlbumChoice(ui) {
    await ui.menu('Import', 'Import…');
    await ui.click('Import from Family events');
    await ui.click('Import from Old archive 2015');
    await ui.click('Make an album from the folders of Family events');
    await ui.settle(1500);                    // Ready to import asks again
  },
};
