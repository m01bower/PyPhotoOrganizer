/*
 * Scene scripts for `--scene crop-for-me` (shoot.py SCENES): Crop for me on a print lying on a brown
 * desk (flat, and seen at an angle), on a crooked scanned print and on an ordinary photo with one clear subject, each with its suggestion shown and then accepted, and the
 * corners crop offered live while a square-cropped photo is straightened by hand. The two photos are
 * painted by tests/visual/scene_crop.py, which names them in PYPHOTO_CROP_SCENE. A shot that changes a
 * photo returns a clean-up that takes every change off again.
 */
'use strict';

const DIALOG = { selector: '[role=dialog][aria-label="Edit view"]' };
const PHOTOS = JSON.parse(process.env.PYPHOTO_CROP_SCENE || '{}');

async function openEdit(ui, which) {
  const id = PHOTOS[which];
  if (!id) throw new Error('PYPHOTO_CROP_SCENE does not name the photos (run the crop-for-me scene)');
  await ui.click({ selector: `[role=gridcell][data-photo-id="${id}"]` });
  await ui.key('e');
  await ui.waitFor(DIALOG);
  await ui.waitFor({ selector: '.ed-frame img' }, 8000);
  await ui.settle(300);
  return id;
}

function cleanup(ui, id) {
  return async () => {
    await ui.post('edits/delete_edits', { photo_ids: [id] });
  };
}

async function cropForMe(ui) {
  await ui.key('C', ['shift']);
  await ui.waitFor({ selector: '.ed-crop' }, 15000);
  await ui.settle(800);
}

async function accept(ui) {
  await ui.key('Enter');
  await ui.settle(1200);
}

module.exports = {
  async CropForMeDeskLooking(ui) {
    const id = await openEdit(ui, 'desk');
    // The engine's answer (about half a second) is held back in the page, so the shot, taken once
    // the page is quiet, catches the waiting state; the page is loaded afresh for the next shot.
    await ui.eval(`(() => { const real = window.fetch; window.fetch = (u, init) => String(u).includes('find_crop_suggestions')
      ? new Promise((ok) => setTimeout(() => ok(real(u, init)), 60000)) : real(u, init); return true; })()`);
    await ui.eval(`document.body.dispatchEvent(new KeyboardEvent('keydown', { key: 'C', shiftKey: true, bubbles: true })), true`);
    await ui.waitFor({ selector: '.ed-looking' }, 3000);
    return null;
  },
  async CropForMeDesk(ui) {
    const id = await openEdit(ui, 'desk');
    await cropForMe(ui);
    if (!(await ui.has({ selector: '.ed-outline' }))) ui.note('no print outline drawn');
    return cleanup(ui, id);
  },
  async CropForMeDeskDone(ui) {
    const id = await openEdit(ui, 'desk');
    await cropForMe(ui);
    await accept(ui);
    return cleanup(ui, id);
  },
  async CropForMeAngled(ui) {
    const id = await openEdit(ui, 'angled');
    await cropForMe(ui);
    if (!(await ui.has({ selector: '.ed-outline-note' }))) ui.note('no note beside the outline');
    return cleanup(ui, id);
  },
  async CropForMeOrdinary(ui) {
    const id = await openEdit(ui, 'subject');
    await cropForMe(ui);
    return cleanup(ui, id);
  },
  // A corner of Crop for me's box dragged a little outward on the print on the desk, the mouse still
  // down: the loupe magnifies the corner from the full-size picture, away from the pointer.
  async CropLoupe(ui) {
    const id = await openEdit(ui, 'desk');
    await cropForMe(ui);
    const r = await ui.eval(`(() => { const b = document.querySelector('.ed-corner.tl').getBoundingClientRect();
      return { x: b.left + 2, y: b.top + 2 }; })()`);
    ui.mouse('mouseMove', r.x, r.y);
    ui.mouse('mouseDown', r.x, r.y);
    for (let i = 1; i <= 10; i++) {
      ui.mouse('mouseMove', r.x - i, r.y - i);
      await ui.sleep(16);
    }
    await ui.waitFor({ selector: '.ed-loupe' }, 3000);
    await ui.settle(600);
    return async () => {
      ui.mouse('mouseUp', r.x - 10, r.y - 10);
      await ui.post('edits/delete_edits', { photo_ids: [id] });
    };
  },
  // The edit view's top bar for a photo with no changes ("Not edited", Show: No changes yet), then
  // after Quick Fix ("Edited", Show: With changes).
  async EditStateUnedited(ui) {
    const id = await openEdit(ui, 'subject');
    return cleanup(ui, id);
  },
  async EditStateEdited(ui) {
    const id = await openEdit(ui, 'subject');
    await ui.key('q');
    await ui.settle(1200);
    return cleanup(ui, id);
  },
  async CropForMeNothing(ui) {
    const id = await openEdit(ui, 'plain');
    await cropForMe(ui);
    if (!(await ui.has({ selector: '.ed-found-none' }))) ui.note('the nothing-found note is not on the picture');
    return cleanup(ui, id);
  },
  async CropForMeScan(ui) {
    const id = await openEdit(ui, 'scan');
    await cropForMe(ui);
    return cleanup(ui, id);
  },
  async CropForMeScanDone(ui) {
    const id = await openEdit(ui, 'scan');
    await cropForMe(ui);
    await accept(ui);
    return cleanup(ui, id);
  },
  async CropForMeSubject(ui) {
    const id = await openEdit(ui, 'subject');
    await cropForMe(ui);
    return cleanup(ui, id);
  },
  async CropForMeSubjectNext(ui) {
    const id = await openEdit(ui, 'subject');
    await cropForMe(ui);
    if (await ui.has({ selector: 'button', name: 'Next suggestion' })) await ui.click({ selector: 'button', name: 'Next suggestion' });
    else ui.note('only one suggestion for this photo');
    await ui.settle(800);
    return cleanup(ui, id);
  },
  async CropForMeSubjectDone(ui) {
    const id = await openEdit(ui, 'subject');
    await cropForMe(ui);
    await accept(ui);
    return cleanup(ui, id);
  },
  async CropForMeCorners(ui) {
    const id = await openEdit(ui, 'subject');
    await ui.key('c');
    await ui.click({ selector: '.ed-shapes button', name: 'Square' });
    await accept(ui);
    // the Angle slider dragged a little to the right and let go
    const r = await ui.eval(`(() => { const e = document.querySelector('input[aria-label=Angle]');
      const b = e.getBoundingClientRect(); return { x: b.left, y: b.top + b.height / 2, w: b.width }; })()`);
    const x0 = r.x + r.w / 2;
    ui.mouse('mouseMove', x0, r.y);
    ui.mouse('mouseDown', x0, r.y);
    for (let i = 1; i <= 20; i++) {
      ui.mouse('mouseMove', x0 + (r.w * 0.08 * i) / 20, r.y);
      await ui.sleep(16);
    }
    ui.mouse('mouseUp', x0 + r.w * 0.08, r.y);
    await ui.settle(1200);
    if (!(await ui.has({ selector: 'button', name: 'Show it' }))) ui.note('the corners crop was not offered');
    return cleanup(ui, id);
  },
  // The freeze of 17 Dec: Turn, Straighten for me, Crop for me in another shape, Crop, then
  // Straighten for me again (the same angle) must leave the editor drawn and working.
  async StraightenAgain(ui) {
    const id = await openEdit(ui, 'scan');
    await ui.key('r');
    await ui.settle(1200);
    await ui.key('s');
    await ui.settle(1500);
    await cropForMe(ui);
    await ui.click({ selector: '.ed-shapes button', name: '4 : 3' });
    await ui.settle(1500);
    await accept(ui);
    await ui.key('s');
    await ui.settle(2000);
    if (!(await ui.has({ selector: '.ed-frame img' })) || !(await ui.has({ selector: 'button', name: 'Straighten for me' }))) {
      ui.note('FAILED: the editor is no longer drawn');
    }
    return cleanup(ui, id);
  },
  async CropForMeCornersDone(ui) {
    const id = PHOTOS.subject;
    await module.exports.CropForMeCorners(ui);
    await ui.click({ selector: 'button', name: 'Show it' });
    await ui.settle(800);
    await accept(ui);
    return cleanup(ui, id);
  },
};
