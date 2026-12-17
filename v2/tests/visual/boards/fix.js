/*
 * Needs review, Duplicates, the Edit view, the Underwater fix and Delete marked photos.
 * The grid starts oldest first: photo 1 (with the edits of state_fix.py) is the first cell.
 * Newest first puts the two dives first: dive-2 (photos 32..26), then dive-1 (25..19).
 * state_fix.py adds the edits, three more Red X marks and the depth model record.
 */
'use strict';
const list = (name) => ({ selector: '.rv-list-item', name });

async function needsReview(ui, queue) {
  await ui.menu('Review', 'Needs review');
  await ui.click(list(queue));
}

/** Edit view on photo 1, with the whole grid selected (Edit … n of N). */
async function edit(ui) {
  await ui.photo(15);
  await ui.photo(0, ['shift']);
  await ui.key('e');
  await ui.waitFor({ selector: '[role=dialog][aria-label="Edit view"]' });
}

/** Photo Review, newest first, the seven photos of dive-1 selected. */
async function selectDive(ui) {
  await ui.click({ selector: 'button.view-btn' });
  await ui.click({ selector: '[aria-label=Order] button', name: 'Newest first' });
  await ui.key('Escape');
  await ui.click({ selector: '[role=gridcell][data-photo-id="25"]' });
  await ui.click({ selector: '[role=gridcell][data-photo-id="19"]' }, { modifiers: ['shift'] });
}

async function underwater(ui) {
  await selectDive(ui);
  await ui.key('u');
  await ui.waitFor({ selector: '[role=dialog][aria-label="Underwater fix"]' });
}

module.exports = {
  async ReviewFolders(ui) {
    await needsReview(ui, 'Needs review');
    ui.note('differs: Needs review opens as a window over Photo Review, not as a tab beside the sidebar');
  },
  async ReviewProblems(ui) {
    await needsReview(ui, 'Problems');
    ui.note('state not reachable: no camera batch with a clock that was never set in the sample library, '
      + 'so there is no "Move all of them by the same amount" group');
  },
  async ReviewDuplicates(ui) {
    await ui.menu('Review', 'Duplicates');
  },
  async ReviewNoIdea(ui) {
    await needsReview(ui, 'No idea');
    await ui.click('Another date');
  },
  async DuplicateRules(ui) {
    await ui.menu('Review', 'Duplicate rules…');
  },
  async EditView(ui) {
    await edit(ui);
  },
  async EditCrop(ui) {
    await edit(ui);
    await ui.key('c');
    await ui.click({ selector: '.ed-shapes button', name: '4 : 3' });
  },
  async EditBeforeAfter(ui) {
    await edit(ui);
    await ui.click({ selector: '[aria-label=Show] button', name: 'Side by side' });
  },
  async UnderwaterStart(ui) {
    await selectDive(ui);
  },
  async UnderwaterDive(ui) {
    await underwater(ui);
  },
  async UnderwaterPhoto(ui) {
    await underwater(ui);
    await ui.click({ selector: '.uw-tile', nth: 0 });
  },
  async UnderwaterDepth(ui) {
    await underwater(ui);
    await ui.click({ selector: '.uw-tile', nth: 3 });
    await ui.key('m');
  },
  async DeleteMarked(ui) {
    await ui.menu('Review', 'Delete marked photos…');
    ui.note('differs: one list of marked photos, not grouped by why they were marked (similar shots, copies, marked with D)');
  },
  async DeleteKept(ui) {
    await ui.menu('Review', 'Delete marked photos…');
    await ui.click({ selector: '[aria-label="Marked photos"] [aria-label$=": delete"]', nth: 0 });
    await ui.click({ selector: '[aria-label="Marked photos"] [aria-label$=": delete"]', nth: -1 });
  },
  async DeleteVault(ui) {
    await ui.menu('Review', 'Delete vault');
    await ui.click({ selector: 'input[aria-label^="Tick "]', nth: 0 });
    await ui.click({ selector: 'input[aria-label^="Tick "]', nth: 1 });
  },
};
