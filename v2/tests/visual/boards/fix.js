/*
 * Needs review, Duplicates, the Edit view, the Underwater fix and Delete marked photos.
 * The grid starts oldest first: photo 1 (with the edits of state_fix.py) is the first cell.
 * Newest first puts the two dives first: dive-2 (photos 32..26), then dive-1 (25..19).
 * state_fix.py adds the edits, three more Red X marks and the depth model record; state_clock.py
 * the two camera batches with a wrong clock that Needs review › Problems shows.
 */
'use strict';
const side = (name) => ({ selector: '.sidebar .node-label', name });

/**
 * Review › Needs review, then the list chosen in the sidebar's Needs review section: the first of
 * names the sidebar has (the boards' names, then the system filters' names).
 */
async function needsReview(ui, names) {
  await ui.menu('Review', 'Needs review');
  await ui.waitFor({ selector: '.rv-pane' });
  for (const name of names) {
    if (await ui.has(side(name))) {
      await ui.click(side(name));
      return;
    }
  }
  ui.note(`state not reachable: the sidebar has none of ${names.join(', ')}`);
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
    await needsReview(ui, ['3Needs review', '3 Needs review', 'Level 3 dates']);
  },
  async ReviewProblems(ui) {
    await needsReview(ui, ['4Problems', '4 Problems', 'Level 4 dates']);
  },
  async ReviewDuplicates(ui) {
    await ui.menu('Review', 'Duplicates');
  },
  async ReviewNoIdea(ui) {
    await needsReview(ui, ['5No idea', '5 No idea', 'Level 5 dates']);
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
  },
  async DeleteKept(ui) {
    await ui.menu('Review', 'Delete marked photos…');
    await ui.click({ selector: '.dl-cell[aria-label$=": delete"]', nth: 1 });
    await ui.click({ selector: '.dl-cell[aria-label$=": delete"]', nth: -1 });
  },
  // Trash (D-46): the board's vault is section 2 of the one Trash window, its erased row in the Erased files group
  async DeleteVault(ui) {
    await ui.menu('Review', 'Delete vault');
    await ui.waitFor({ selector: '.dl-table' });
    if (await ui.has({ selector: '.dl-erased-toggle' })) await ui.click({ selector: '.dl-erased-toggle' });
    await ui.click({ selector: 'input[aria-label^="Tick "]', nth: 0 });
    await ui.click({ selector: 'input[aria-label^="Tick "]', nth: 1 });
  },
};
