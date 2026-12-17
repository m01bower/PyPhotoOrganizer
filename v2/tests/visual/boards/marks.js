/*
 * Scene scripts for `--scene red-x` (shoot.py SCENES): the red X (D) on the grid and on the large
 * view, one drawing that grows with the photo, and a burst of D presses that shows one message.
 * Each shot takes its marks off again afterwards.
 */
'use strict';

const cell = (id) => ({ selector: `[role=gridcell][data-photo-id="${id}"]` });

async function allPhotos(ui) {
  await ui.click({ selector: '.side-all .box-toggle', name: 'All photos' });
  if (await ui.has({ selector: '.chips-row .chip-wrap' })) await ui.click({ selector: '.filter-bar .btn', name: 'Clear' });
}

/** Marks photos with D, one by one, then rests the pointer on another photo. */
async function mark(ui, ids, restOn) {
  for (const id of ids) {
    await ui.click(cell(id));
    await ui.key('d');
  }
  await ui.click(cell(restOn));
}

function unmark(ui, ids) {
  return async () => {
    await ui.post('ratings/toggle_red_x', { photo_ids: ids });
  };
}

module.exports = {
  async RedXGrid(ui) {
    await allPhotos(ui);
    await mark(ui, [4, 5], 1);
    await ui.settle(400);
    return unmark(ui, [4, 5]);
  },
  async RedXLarge(ui) {
    await allPhotos(ui);
    await mark(ui, [4], 4);
    await ui.key(' ');
    await ui.waitFor('Large photo view');
    await ui.settle(600);
    return unmark(ui, [4]);
  },
  async RedXKeyBurst(ui) {
    await allPhotos(ui);
    await ui.click(cell(4));
    for (let i = 0; i < 5; i++) await ui.key('d');   // on, off, on, off, on: one message that follows
    await ui.settle(300);
    return unmark(ui, [4]);
  },
};
