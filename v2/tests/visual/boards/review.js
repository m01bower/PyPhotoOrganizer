/*
 * Photo Review, the large photo view, comparing copies and similar photos, and the filter bar.
 * The grouping is set on every board: a tab keeps its view in the database between boards.
 */
'use strict';

/**
 * Back to All photos with no filter, whatever an earlier board left in the tab (tabs are kept
 * in the database), then the grouping given.
 */
async function fresh(ui, first = 'No groups', then, view = 'All photos') {
  await ui.click(side(view));
  if (await ui.has({ selector: '.chips-row .chip-wrap' })) await ui.click({ selector: '.filter-bar .btn', name: 'Clear' });
  await groupBy(ui, first, then);
}

/** The grid's group picker: first level, and a second when given ('No groups' for none). */
async function groupBy(ui, first, then) {
  await ui.click({ selector: '.view-bar button', name: '▤' });
  const item = async (name, nth) => {
    const spec = { selector: '.group-picker [role=menuitemradio]', name, nth };
    if (!(await ui.has(spec))) spec.name = `✓${name}`;          // the chosen one starts with its tick
    await ui.click(spec);
  };
  await item(first, 0);
  if (then) await item(then, 1);
  await ui.key('Escape');
}

const side = (name) => ({ selector: '.node-label', name });
const photo = (id) => ({ selector: `[data-photo-id="${id}"]` });
const shortcut = (name) => ({ selector: '.shortcut', name });

/**
 * The filter bar with the boards' chips: Date 14 to 21 June 2019 and Original folder D:. The date
 * range cannot be entered (see DATE_GAP), so the date chip is "after 14 June 2019".
 */
const DATE_GAP = 'state not reachable: Date › Between hides the End field as soon as Start is filled (the '
  + 'mode follows the values), so "14 to 21 June 2019" cannot be entered; "after 14 June 2019" is used';
async function chips(ui) {
  ui.note(DATE_GAP);
  await fresh(ui);
  await ui.click(shortcut('Date'));
  await ui.fill('Start', '2019-06-14');
  await ui.click({ selector: '.popover-foot button', name: 'Done' });
  await ui.click(shortcut('Original folder'));
  await ui.click({ selector: '.pill', name: 'D:' });
  await ui.click({ selector: '.popover-foot button', name: 'Done' });
}

/** Photo 1 is in an open stack of 3 similar photos (similar group 10: photos 1, 2, 3). */
async function openStack(ui) {
  await fresh(ui, 'Day');
  await ui.click(photo(1));
  await ui.key('c');
  await ui.waitFor('Compare side by side');
}

module.exports = {
  async PhotoReview(ui) {
    await fresh(ui, 'Day');
    await ui.click(photo(4));
  },
  async PhotoReviewMany(ui) {
    await fresh(ui, 'Day');
    await ui.click(photo(4));
    await ui.click(photo(6), { modifiers: ['shift'] });
    await ui.key('4');                                   // stars wait in the bar for Apply
  },
  async PhotoReviewGroups(ui) {
    await fresh(ui, 'Location', 'Day');
  },
  async PhotoReviewIssue(ui) {
    await fresh(ui, 'Day', undefined, 'Problems');
    await ui.click(photo(20));                           // two issues: a similar stack and an unset clock
  },
  async PhotoReviewScans(ui) {
    await fresh(ui, 'Day', undefined, 'Needs a date');
    await ui.photo(0);
  },
  async LargePhoto(ui) {
    await fresh(ui, 'Day');
    await ui.click(photo(4));
    await ui.key(' ');
    await ui.waitFor('Large photo view');
  },
  async LargePhotoIssue(ui) {
    await fresh(ui, 'Day', undefined, 'Problems');
    await ui.click(photo(20));
    await ui.key(' ');
    await ui.waitFor('Large photo view');
    await ui.key('i');                                   // details open, the Issues box on top
  },
  async PhotoReviewSimilar(ui) {
    await fresh(ui, 'Day');
    await ui.click(photo(1));
  },
  async ComparePhotos(ui) {
    await openStack(ui);
  },
  async CompareKeep(ui) {
    await openStack(ui);
    await ui.click({ selector: '.compare-actions button', name: 'Keep only this', nth: 1 });  // keep B, the sharpest
  },
  async CompareCopies(ui) {
    await fresh(ui, 'Day');
    await ui.click(photo(7));                            // photos 7 and 8: duplicate group 1, two copies
    await ui.click({ selector: '.issues-box button', name: 'Compare side by side' });
    await ui.waitFor({ selector: '.compare-view' });
    await ui.click({ selector: '.compare-actions button', name: 'Keep only this', nth: 0 });  // keep A, the larger
  },
  async FilterFinal(ui) {
    await chips(ui);
  },
  async FilterFinalMarks(ui) {
    await chips(ui);
    await ui.click(shortcut('Marks'));
  },
  async FilterFinalWindow(ui) {
    await chips(ui);
    await ui.key('f', ['control']);
    await ui.waitFor({ selector: '.filter-window' });
  },
  async FilterFinalAdd(ui) {
    await chips(ui);
    await ui.click('Choose what is on the bar');
  },
};
