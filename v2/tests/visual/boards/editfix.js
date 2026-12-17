/*
 * Scene scripts for `--scene edit-turn` (shoot.py SCENES): the Edit view before and after Turn, a crop
 * before and after Turn, and the Straighten slider in the middle of a drag and after it. Each shot
 * opens the first photo in the Edit view; a shot that changes the photo returns a clean-up that takes
 * every change off again, so the next shot starts from the photo as imported.
 */
'use strict';

const DIALOG = { selector: '[role=dialog][aria-label="Edit view"]' };

async function openEdit(ui) {
  await ui.photo(0);
  await ui.key('e');
  await ui.waitFor(DIALOG);
  await ui.waitFor({ selector: '.ed-frame img' }, 8000);
  await ui.settle(300);
}

/** The photo now open in the Edit view, from its name in the strip or the title. */
async function openId(ui) {
  return ui.eval(`Number(document.querySelector('[role=gridcell][aria-selected=true]')?.dataset.photoId
    || document.querySelector('[role=gridcell]')?.dataset.photoId)`);
}

function cleanup(ui, id) {
  return async () => {
    await ui.post('edits/delete_edits', { photo_ids: [id] });
  };
}

/** Watch the page while the slider moves: preview requests, the longest gap between frames, and
 * frames where the photo was not on screen. */
const WATCH = `(() => {
  const w = { previews: 0, blank: 0, frames: 0, worst: 0 };
  const real = window.fetch;
  window.fetch = (u, o) => { if (String(u).includes('preview_edit')) w.previews++; return real(u, o); };
  let last = performance.now();
  const tick = () => {
    const now = performance.now();
    w.worst = Math.max(w.worst, now - last);
    last = now;
    w.frames++;
    const img = document.querySelector('.ed-frame img');
    if (!img || !img.complete || !img.naturalWidth) w.blank++;
    if (!w.stop) requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
  window.__watch = w;
  return true;
})()`;

/** Press the Angle slider in its middle and move it right by `to` of its width in `steps` steps. */
async function dragAngle(ui, to, steps, release) {
  const r = await ui.eval(`(() => { const e = document.querySelector('input[aria-label=Angle]');
    const b = e.getBoundingClientRect(); return { x: b.left, y: b.top + b.height / 2, w: b.width }; })()`);
  const x0 = r.x + r.w / 2;
  ui.mouse('mouseMove', x0, r.y);
  ui.mouse('mouseDown', x0, r.y);
  for (let i = 1; i <= steps; i++) {
    ui.mouse('mouseMove', x0 + (r.w * to * i) / steps, r.y);
    await ui.sleep(16);
  }
  if (release) ui.mouse('mouseUp', x0 + r.w * to, r.y);
  return { x: x0 + r.w * to, y: r.y };
}

async function report(ui, what) {
  const w = await ui.eval(`(() => { window.__watch.stop = true;
    return { ...window.__watch, look: document.querySelector('.ed-frame img').style.transform || 'as drawn' }; })()`);
  ui.note(`${what}: ${w.previews} preview requests, ${w.blank} of ${w.frames} frames without the photo, ` +
          `longest frame ${Math.round(w.worst)} ms, the photo on screen: ${w.look}`);
}

module.exports = {
  async EditTurnBefore(ui) {
    await openEdit(ui);
  },
  async EditTurnAfter(ui) {
    await openEdit(ui);
    const id = await openId(ui);
    await ui.click({ selector: '.ed-tools button', name: 'Turn R' });
    await ui.settle(600);
    return cleanup(ui, id);
  },
  async EditCropBeforeTurn(ui) {
    await openEdit(ui);
    const id = await openId(ui);
    await ui.key('c');
    await ui.click({ selector: '.ed-shapes button', name: '4 : 3' });
    // a smaller crop on the top left of the photo: drag the bottom-right corner up and left
    const p = await ui.eval(`(() => { const b = document.querySelector('.ed-corner.br').getBoundingClientRect();
      const f = document.querySelector('.ed-frame').getBoundingClientRect();
      return { x: b.left + b.width / 2, y: b.top + b.height / 2, w: f.width, h: f.height, fx: f.left, fy: f.top }; })()`);
    ui.mouse('mouseMove', p.x, p.y);
    ui.mouse('mouseDown', p.x, p.y);
    for (let i = 1; i <= 8; i++) {
      ui.mouse('mouseMove', p.x - (p.w * 0.45 * i) / 8, p.y - (p.h * 0.45 * i) / 8);
      await ui.sleep(20);
    }
    ui.mouse('mouseUp', p.x - p.w * 0.45, p.y - p.h * 0.45);
    await ui.settle(200);
    // and move it to the top left corner
    const c = await ui.eval(`(() => { const b = document.querySelector('.ed-crop').getBoundingClientRect();
      const f = document.querySelector('.ed-frame').getBoundingClientRect();
      return { x: b.left + b.width / 2, y: b.top + b.height / 2, dx: f.left - b.left, dy: f.top - b.top }; })()`);
    ui.mouse('mouseMove', c.x, c.y);
    ui.mouse('mouseDown', c.x, c.y);
    for (let i = 1; i <= 6; i++) {
      ui.mouse('mouseMove', c.x + (c.dx * i) / 6, c.y + (c.dy * i) / 6);
      await ui.sleep(20);
    }
    ui.mouse('mouseUp', c.x + c.dx, c.y + c.dy);
    await ui.settle(200);
    await ui.key('Enter');
    await ui.settle(600);
    await ui.key('c');                         // the crop box open again, on the saved crop
    await ui.settle(300);
    return cleanup(ui, id);
  },
  async EditCropAfterTurn(ui) {
    await module.exports.EditCropBeforeTurn(ui);
    const id = await openId(ui);
    await ui.key('Escape');                    // close the crop box, then turn
    await ui.click({ selector: '.ed-tools button', name: 'Turn R' });
    await ui.settle(600);
    await ui.key('c');
    await ui.settle(300);
    return cleanup(ui, id);
  },
  async EditStraightenDrag(ui) {
    await openEdit(ui);
    const id = await openId(ui);
    await ui.eval(WATCH);
    const at = await dragAngle(ui, 0.12, 40, false);
    await report(ui, 'during the drag');
    return async () => {
      ui.mouse('mouseUp', at.x, at.y);
      await ui.settle(600);
      await cleanup(ui, id)();
    };
  },
  async EditStraightenEnd(ui) {
    await openEdit(ui);
    const id = await openId(ui);
    await ui.eval(WATCH);
    await dragAngle(ui, 0.12, 40, true);
    await ui.settle(800);
    await report(ui, 'drag and release');
    return cleanup(ui, id);
  },
};
