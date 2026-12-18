/*
 * Scene scripts for `--scene crop-for-me` (shoot.py SCENES): Crop for me on a print lying on a brown
 * desk (flat, and seen at an angle), on a borderless dark print on dark wood (squared by a perspective
 * crop, CC-049: its own corners drawn, dragged one by one), on a crooked scanned print and on an ordinary photo with one clear subject, each with its suggestion shown and then accepted, and the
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

/** The first corner to drag: the print's top left corner when it is squared (CC-049), else the box's. */
const FIRST_CORNER = `(() => { const q = document.querySelector('.ed-quad-corner');
  const el = q || document.querySelector('.ed-corner.tl'); const b = el.getBoundingClientRect();
  return q ? { x: b.left + b.width / 2, y: b.top + b.height / 2 } : { x: b.left + 2, y: b.top + 2 }; })()`;

async function quadShown(ui) {
  const n = await ui.eval(`document.querySelectorAll('.ed-quad-corner').length`);
  if (n !== 4) ui.note(`FAILED: the print's four corners are not drawn (${n})`);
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
    await quadShown(ui);
    return cleanup(ui, id);
  },
  async CropForMeAngledDone(ui) {
    const id = await openEdit(ui, 'angled');
    await cropForMe(ui);
    await accept(ui);
    return cleanup(ui, id);
  },
  async CropForMeDark(ui) {
    const id = await openEdit(ui, 'dark');
    await cropForMe(ui);
    await quadShown(ui);
    return cleanup(ui, id);
  },
  async CropForMeDarkDone(ui) {
    const id = await openEdit(ui, 'dark');
    await cropForMe(ui);
    await accept(ui);
    return cleanup(ui, id);
  },
  // The dark print's bottom right corner dragged on its own, the mouse still down: the corner follows
  // the pointer freely, the loupe sits on the pointer.
  async CropForMeDarkDrag(ui) {
    const id = await openEdit(ui, 'dark');
    await cropForMe(ui);
    await quadShown(ui);
    const r = await ui.eval(`(() => { const b = document.querySelectorAll('.ed-quad-corner')[2].getBoundingClientRect();
      return { x: b.left + b.width / 2, y: b.top + b.height / 2 }; })()`);
    ui.mouse('mouseMove', r.x, r.y);
    ui.mouse('mouseDown', r.x, r.y);
    for (let i = 1; i <= 12; i++) {
      ui.mouse('mouseMove', r.x - i * 3, r.y + i);
      await ui.sleep(16);
    }
    await ui.waitFor({ selector: '.ed-loupe' }, 3000);
    await ui.settle(600);
    const l = await ui.eval(`(() => { const b = document.querySelector('.ed-loupe').getBoundingClientRect();
      const c = document.querySelectorAll('.ed-quad-corner')[2].getBoundingClientRect();
      return { x: b.left + b.width / 2, y: b.top + b.height / 2, cx: c.left + c.width / 2, cy: c.top + c.height / 2 }; })()`);
    if (Math.abs(l.x - (r.x - 36)) > 1 || Math.abs(l.y - (r.y + 12)) > 1) ui.note(`FAILED: the loupe is not on the pointer (${JSON.stringify(l)})`);
    if (Math.abs(l.cx - (r.x - 36)) > 2 || Math.abs(l.cy - (r.y + 12)) > 2) ui.note(`FAILED: the corner did not follow the pointer (${JSON.stringify(l)})`);
    return async () => {
      ui.mouse('mouseUp', r.x - 36, r.y + 12);
      await ui.post('edits/delete_edits', { photo_ids: [id] });
    };
  },
  // The crooked scanned print straightened and saved first, then Crop for me: the crop tool keeps the
  // photo straightened, the print's corners drawn where it is on that picture (they are saved on the
  // photo upright, so the squared result is the same).
  async CropForMeStraightened(ui) {
    const sid = PHOTOS.scan;
    await ui.post('edits/add_edit', { photo_ids: [sid], edit: { kind: 'straighten', params: { angle: -3 } } });
    const id = await openEdit(ui, 'scan');
    await cropForMe(ui);
    const asked = await ui.eval(`document.querySelectorAll('.ed-quad-corner').length`);
    if (asked !== 4) ui.note(`the print's corners are not drawn (${asked}); the box is shown instead`);
    return cleanup(ui, id);
  },
  async CropForMeOrdinary(ui) {
    const id = await openEdit(ui, 'subject');
    await cropForMe(ui);
    return cleanup(ui, id);
  },
  // A corner of Crop for me's box dragged a little outward on the print on the desk, the mouse still
  // down: the loupe sits right on the pointer, its cross on the point under it, magnified.
  async CropLoupe(ui) {
    const id = await openEdit(ui, 'desk');
    await cropForMe(ui);
    const r = await ui.eval(FIRST_CORNER);
    ui.mouse('mouseMove', r.x, r.y);
    ui.mouse('mouseDown', r.x, r.y);
    for (let i = 1; i <= 10; i++) {
      ui.mouse('mouseMove', r.x - i, r.y - i);
      await ui.sleep(16);
    }
    await ui.waitFor({ selector: '.ed-loupe' }, 3000);
    await ui.settle(600);
    const l = await ui.eval(`(() => { const b = document.querySelector('.ed-loupe').getBoundingClientRect();
      return { x: b.left + b.width / 2, y: b.top + b.height / 2, place: document.querySelector('.ed-loupe').dataset.place,
        events: getComputedStyle(document.querySelector('.ed-loupe')).pointerEvents }; })()`);
    if (l.place !== 'pointer' || Math.abs(l.x - (r.x - 10)) > 1 || Math.abs(l.y - (r.y - 10)) > 1) {
      ui.note(`FAILED: the loupe is not centred on the pointer (${JSON.stringify(l)}, pointer ${r.x - 10},${r.y - 10})`);
    }
    if (l.events !== 'none') ui.note('FAILED: the loupe takes pointer events');
    return async () => {
      ui.mouse('mouseUp', r.x - 10, r.y - 10);
      await ui.post('edits/delete_edits', { photo_ids: [id] });
    };
  },
  // The bottom right corner dragged into the stage's bottom right corner: the loupe shifts just
  // enough to stay whole, as near the pointer as it can be.
  async CropLoupeEdge(ui) {
    const id = await openEdit(ui, 'desk');
    await ui.key('c');
    await ui.waitFor({ selector: '.ed-crop' });
    const r = await ui.eval(`(() => { const b = document.querySelector('.ed-corner.br').getBoundingClientRect();
      const s = document.querySelector('.ed-stage').getBoundingClientRect();
      return { x: b.right - 3, y: b.bottom - 3, sx: s.right, sy: Math.min(s.bottom, innerHeight) }; })()`);
    ui.mouse('mouseMove', r.x, r.y);
    ui.mouse('mouseDown', r.x, r.y);
    for (let i = 1; i <= 6; i++) {
      ui.mouse('mouseMove', r.x - i, r.y - i);
      await ui.sleep(16);
    }
    await ui.waitFor({ selector: '.ed-loupe' }, 3000);
    await ui.settle(600);
    const l = await ui.eval(`(() => { const e = document.querySelector('.ed-loupe'); const b = e.getBoundingClientRect();
      return { right: b.right, bottom: b.bottom, place: e.dataset.place }; })()`);
    if (l.place !== 'shifted' || l.right > r.sx + 0.5 || l.bottom > r.sy + 0.5) ui.note(`FAILED: the loupe is not kept whole at the edge (${JSON.stringify(l)}, stage ${r.sx},${r.sy})`);
    return async () => {
      ui.mouse('mouseUp', r.x - 6, r.y - 6);
      await ui.post('edits/delete_edits', { photo_ids: [id] });
    };
  },
  // Crop for me on the print, zoomed in to 300%, then Space held and the photo dragged over the box
  // until its top left corner is in view, then a little with the middle button: the photo moves both
  // times, the box stays, and Space does not press the Cancel button that has the focus.
  async CropZoomPan(ui) {
    const id = await openEdit(ui, 'desk');
    await cropForMe(ui);
    for (let i = 0; i < 3; i++) await ui.key('=', ['control']);
    await ui.settle(800);
    await ui.focus({ selector: 'button', name: 'Cancel' });
    const box = () => ui.eval(`document.querySelector('.ed-crop') && document.querySelector('.ed-crop').getAttribute('style')`);
    const scroll = () => ui.eval(`(() => { const f = document.querySelector('.ed-frame.fitted').parentElement; return [f.scrollLeft, f.scrollTop]; })()`);
    const before = await box();
    const s0 = await scroll();
    const c = await ui.eval(`(() => { const b = document.querySelector('.ed-stage').getBoundingClientRect();
      return { x: b.left + b.width / 2, y: b.top + Math.min(b.height, innerHeight - b.top) / 2 }; })()`);
    ui.keyDown(' ');
    await ui.sleep(50);
    ui.keyDown(' ');                       // the key's own repeat
    await ui.settle(200);
    if (!(await ui.has({ selector: '.ed-fit.grab' }))) ui.note('FAILED: no grab hand while Space is held');
    // drag the box's top left corner (off screen at 300%) toward the middle of the stage
    for (let pass = 0; pass < 3; pass++) {           // a few drags, as a hand would
      const k = await ui.eval(FIRST_CORNER);
      const dx = Math.max(-450, Math.min(450, c.x - k.x - 200));
      const dy = Math.max(-350, Math.min(350, c.y - k.y - 150));
      if (Math.abs(dx) < 5 && Math.abs(dy) < 5) break;
      ui.mouse('mouseMove', c.x - dx / 2, c.y - dy / 2);
      ui.mouse('mouseDown', c.x - dx / 2, c.y - dy / 2);
      for (let i = 1; i <= 12; i++) {
        ui.mouse('mouseMove', c.x - dx / 2 + (dx * i) / 12, c.y - dy / 2 + (dy * i) / 12);
        await ui.sleep(16);
      }
      ui.mouse('mouseUp', c.x + dx / 2, c.y + dy / 2);
      await ui.settle(150);
    }
    ui.keyUp(' ');
    await ui.settle(400);
    const s1 = await scroll();
    if (!(await ui.has({ selector: '.ed-crop' }))) ui.note('FAILED: Space pressed the focused Cancel button: the crop tool closed');
    if (s1[0] === s0[0] && s1[1] === s0[1]) ui.note(`FAILED: Space + drag did not move the zoomed photo (${s0} -> ${s1})`);
    if ((await box()) !== before) ui.note('FAILED: Space + drag changed the crop box');
    // the middle button, back the other way
    ui.mouse('mouseMove', c.x, c.y);
    ui.mouse('mouseDown', c.x, c.y, 'middle');
    for (let i = 1; i <= 6; i++) {
      ui.mouse('mouseMove', c.x + 5 * i, c.y + 3 * i, 'middle');
      await ui.sleep(16);
    }
    ui.mouse('mouseUp', c.x + 30, c.y + 18, 'middle');
    await ui.settle(400);
    const s2 = await scroll();
    if (s2[0] === s1[0] && s2[1] === s1[1]) ui.note(`FAILED: the middle button did not move the zoomed photo (${s1} -> ${s2})`);
    if ((await box()) !== before) ui.note('FAILED: the middle button changed the crop box');
    ui.note(`scrolled ${s0} -> ${s1} (Space) -> ${s2} (middle button)`);
    return cleanup(ui, id);
  },
  // At Fit, Space held and a drag on the picture: nothing to move, so the picture says to zoom in first.
  async CropPanAtFit(ui) {
    const id = await openEdit(ui, 'desk');
    await ui.key('c');
    await ui.waitFor({ selector: '.ed-crop' });
    const c = await ui.eval(`(() => { const b = document.querySelector('.ed-frame').getBoundingClientRect();
      return { x: b.left + b.width / 2, y: b.top + b.height / 2 }; })()`);
    ui.keyDown(' ');
    ui.mouse('mouseMove', c.x, c.y);
    ui.mouse('mouseDown', c.x, c.y);
    ui.mouse('mouseMove', c.x - 30, c.y - 20);
    await ui.settle(200);
    if (!(await ui.has({ selector: '.ed-pan-hint' }))) ui.note('FAILED: no "Zoom in first" hint at Fit');
    return async () => {
      ui.mouse('mouseUp', c.x - 30, c.y - 20);
      ui.keyUp(' ');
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
