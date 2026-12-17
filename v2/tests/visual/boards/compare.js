/*
 * Scene scripts for `--scene compare-grid` (shoot.py SCENES, D-48): the boards' stack of photo 1
 * grown to twelve similar photos by tests/visual/scene_compare.py, opened with C. Twelve photos fill
 * a grid that fits the window; D on nine leaves three kept; I shows every detail. Nothing is applied.
 */
'use strict';

const cell = (nth) => ({ selector: '.compare-col', nth });

async function openTwelve(ui) {
  await ui.click({ selector: '[role=gridcell][data-photo-id="1"]' });
  await ui.key('c');
  await ui.waitFor({ selector: '.compare-view .compare-col' }, 8000);
  await ui.settle(400);
}

module.exports = {
  async CompareGrid12(ui) {
    await openTwelve(ui);
  },
  async CompareGrid12Marked(ui) {
    await openTwelve(ui);
    for (let i = 0; i < 12; i++) {
      if ([4, 7, 10].includes(i)) continue;              // E, H and K stay unmarked: the keepers
      await ui.click(cell(i));
      await ui.key('d');
    }
    await ui.click(cell(4));
    await ui.settle(400);
  },
  async CompareGrid12Details(ui) {
    await openTwelve(ui);
    await ui.key('i');
    await ui.settle(300);
  },
};
