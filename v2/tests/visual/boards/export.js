/*
 * Scene export-refresh (not boards): Export to a photo frame's Refresh preview in its two modes (CC-025).
 * Scene export-picture (not boards): the Export dialog's picture choice (CC-029).
 */
'use strict';

const exportWindow = async (ui) => {
  await ui.click({ selector: '.top-tab', name: 'Albums' });
  await ui.click({ selector: 'button', name: 'Export to a photo frame…' });
  await ui.waitFor({ selector: '.ae-right .btn.primary' });
};

/* Quick Fix on the first two photos, then the first four and the video (state_export.one_video)
 * selected, right-click › Export…. */
const exportDialog = async (ui) => {
  await ui.photo(0);
  const ids = await ui.eval(`[...document.querySelectorAll('[role=gridcell]')].slice(0, 4).map((c) => Number(c.dataset.photoId))`);
  await ui.post('edits/add_edit', { photo_ids: ids.slice(0, 2), edit: { kind: 'quick_fix', params: {} } });
  const all = await ui.post('filters/list_photos', { page_size: 1000 });
  const video = (all.items || []).find((p) => p.media_kind === 'video');
  await ui.photo(3, ['shift']);
  if (video) await ui.click({ selector: `[role=gridcell][data-photo-id="${video.photo_id}"]` }, { modifiers: ['control'] });
  else ui.note('state not reachable: no video in the library');
  await ui.eval(`(() => { const c = document.querySelector('[role=gridcell][aria-selected=true]'); const r = c.getBoundingClientRect();
    c.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true, clientX: r.x + 20, clientY: 120 })); })()`);
  await ui.click({ selector: '[role=menuitem], li, button', name: 'Export…' });
  await ui.waitFor({ selector: '.ex-preview p strong' });
  await ui.settle(300);
};

module.exports = {
  async ExportPictureEdited(ui) {
    await exportDialog(ui);
    await ui.click({ selector: '.ex-choices label', name: 'Photos as you see them (with your edits)' });
    await ui.waitFor({ selector: '.ex-summary' });
  },
  async ExportPictureOriginal(ui) {
    await exportDialog(ui);
    await ui.click({ selector: '.ex-choices label', name: 'The original files, without edits' });
    await ui.waitFor({ selector: '.ex-preview .ex-warning' });
    await ui.settle(300);
  },
  // The originals chosen, then Show each photo: each by thumbnail and file name, with only what the summary does not say.
  async ExportPictureOriginalEach(ui) {
    await module.exports.ExportPictureOriginal(ui);
    await ui.click({ selector: '.ex-preview button', name: 'Show each photo' });
    await ui.waitFor({ selector: '.ex-items img' });
    await ui.settle(600);
    const text = await ui.eval(`document.querySelector('.ex-preview').textContent`);
    if (/Photo \d+|photo \d+/.test(text)) ui.note('FAILED: a photo is named by its number');
  },
  async ExportRefreshMirror(ui) {
    await exportWindow(ui);
    await ui.click({ selector: '.ae-right .btn.primary' });
    await ui.waitFor({ selector: '.ae-preview' });
  },
  async ExportRefreshCopiesOnly(ui) {
    await exportWindow(ui);
    await ui.click({ selector: '.ae-main label', name: 'Keep the folder exactly like the album' });
    await ui.click({ selector: '.ae-right .btn.primary' });
    await ui.waitFor({ selector: '.ae-preview' });
  },
};
