/*
 * Scene scripts for `--scene turn-heic` (shoot.py SCENES): Turn left on a generated iPhone-style HEIC
 * (tests/visual/scene_turn.py names it in PYPHOTO_TURN_SCENE), in the edit view and in the grid, before
 * and after. Write into files is on, but a turn is never written into a HEIC: the file stays as it is;
 * the edit view is closed and opened again, so its picture is drawn from the file again. The shots run
 * in order on one library: the turn stays for the shots after it.
 */
'use strict';

const DIALOG = { selector: '[role=dialog][aria-label="Edit view"]' };
const PHOTO = JSON.parse(process.env.PYPHOTO_TURN_SCENE || '{}').heic;

async function select(ui) {
  if (!PHOTO) throw new Error('PYPHOTO_TURN_SCENE does not name the photo (run the turn-heic scene)');
  await ui.click({ selector: `[role=gridcell][data-photo-id="${PHOTO}"]` }, { wait: 10000 });
  await ui.settle(800);
}

async function openEdit(ui) {
  await select(ui);
  await ui.key('e');
  await ui.waitFor(DIALOG);
  await ui.waitFor({ selector: '.ed-frame img' }, 15000);
  await ui.settle(1200);
}

const shownSize = (ui) => ui.eval(`(() => { const i = document.querySelector('.ed-frame img');
  return i ? [i.naturalWidth, i.naturalHeight, i.src] : null; })()`);

module.exports = {
  async TurnHeicGridBefore(ui) {
    await select(ui);
    return null;
  },
  async TurnHeicEditBefore(ui) {
    await openEdit(ui);
    return null;
  },
  async TurnHeicEditAfter(ui) {
    await openEdit(ui);
    const before = await shownSize(ui);
    const hashBefore = (await ui.post('filters/get_photo', { photo_id: PHOTO })).summary?.file_hash;
    await ui.click({ selector: '.ed-tools button', name: 'Turn left' }, { after: 1500 });
    await ui.settle(3000);                 // the write job writes the turn into the file meanwhile
    const turned = await shownSize(ui);
    if (!turned || !before || turned[0] === before[0]) ui.note(`the picture did not turn at once: ${JSON.stringify([before, turned])}`);
    const hashAfter = (await ui.post('filters/get_photo', { photo_id: PHOTO })).summary?.file_hash;
    // a turn is never written into a HEIC (other apps show it by its container's turn): the file stays as it is
    if (!hashBefore || hashBefore !== hashAfter) ui.note('the HEIC file was rewritten for a turn (its hash changed)');
    // closed and opened again: drawn from the file the turn was written into
    await ui.key('Escape');
    await ui.settle(500);
    await openEdit(ui);
    const again = await shownSize(ui);
    if (!again || !before || again[0] === before[0]) ui.note(`reopened, the picture is not turned: ${JSON.stringify([before, again])}`);
    return null;
  },
  async TurnHeicGridAfter(ui) {
    await select(ui);
    return null;
  },
};
