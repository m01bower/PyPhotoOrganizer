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

/** The grid's View panel: first level, and a second when given ('No groups' for none). */
async function groupBy(ui, first, then) {
  await ui.click({ selector: '.view-btn' });
  const item = (name) => (name === 'No groups' || name === 'No second level'
    ? ui.click({ selector: '.group-picker .view-row .btn', name })
    : ui.click({ selector: '.group-picker [role=menuitemradio]', name }));
  await ui.click({ selector: '.group-picker [role=tab]', name: 'Group by' });
  await item(first);
  await ui.click({ selector: '.group-picker [role=tab]', name: 'Then by' });
  await item(then || 'No second level');
  await ui.key('Escape');
}

/** A sidebar line; All photos is the plain line at the very top, not a tree node. */
const side = (name) => (name === 'All photos' ? { selector: '.side-all .box-toggle', name } : { selector: '.node-label', name });
const photo = (id) => ({ selector: `[data-photo-id="${id}"]` });
const shortcut = (name) => ({ selector: '.shortcut', name });

/** The filter bar with the boards' chips: Date 14 to 21 June 2019 and Original folder 2019 Tuscany. */
async function chips(ui) {
  await fresh(ui);
  await ui.click(shortcut('Date'));
  await ui.fill('Start', '2019-06-14');
  await ui.fill('End', '2019-06-21');
  await ui.click({ selector: '.pop-head button', name: 'Done' });
  await ui.click(shortcut('Original folder'));
  await ui.click('Original folder: 2019 Tuscany');
  await ui.click({ selector: '.pop-head button', name: 'Done' });
}

/**
 * The filter window as its board: Group 1 (the date, and Tags is not Family) and Group 2 (4 stars or
 * more, or Favourite), with the Date line open.
 */
async function filterWindow(ui) {
  await chips(ui);
  await ui.key('f', ['control']);
  await ui.waitFor({ selector: '.filter-window' });
  const win = (spec) => ({ ...(typeof spec === 'string' ? { name: spec } : spec), within: { selector: '.filter-window' } });
  await ui.click(win('Remove Original folder'));
  await ui.click(win('Tags: Family'));
  await ui.click(win({ selector: '.line-name', name: 'Tags' }));
  await ui.click(win({ selector: '.seg button', name: 'is not' }));
  await ui.click(win({ selector: '.line-name', name: 'Tags' }));
  await ui.click(win('Add a group'));
  await ui.click(win('Rating: 4 or more'));
  await ui.click(win('Favourite: Yes'));
  await ui.click(win({ selector: '.group-box .join', name: 'and', nth: 1 }));   // Group 2's
  await ui.click(win({ selector: '.add-here', name: 'Add here' }));
  await ui.click(win({ selector: '.line-name', name: 'Date' }));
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
    await ui.click(photo(1));                            // photos 1-3: a similar stack, so each has an issue
    await ui.click(photo(2), { modifiers: ['control'] });
    await ui.click(photo(3), { modifiers: ['control'] });
    await ui.key('4');                                   // stars wait in the bar for Apply
  },
  async PhotoReviewGroups(ui) {
    await fresh(ui, 'Location', 'Day');
    await ui.photo(0);
    await ui.click({ selector: '.view-btn' });           // the View panel open, as on the board
    await ui.click({ selector: '.group-picker [role=tab]', name: 'Group by' });
  },
  async PhotoReviewIssue(ui) {
    await fresh(ui, 'Day', undefined, 'Dates that look wrong');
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
    await fresh(ui, 'Day', undefined, 'Dates that look wrong');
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
    await filterWindow(ui);
  },
  async FilterFinalAdd(ui) {
    await chips(ui);
    await ui.click('Choose what is on the bar');
  },
};
