/*
 * Scene scripts for `--scene import-outcomes` (shoot.py SCENES, state from scene_imports.py): an
 * import of a folder whose photos are all in the archive already, of an empty folder, stopping an
 * import while it reads, and Just imported after imports that added nothing. In this order.
 */
'use strict';

async function closeNotices(ui) {
  while (await ui.has('Close message')) await ui.click('Close message', { after: 50 });
}

async function importOnly(ui, name) {
  await ui.menu('Import', 'Import…');
  await ui.click(`Import from ${name}`);
  await ui.settle(600);                       // Ready to import asks again
  await ui.click({ selector: '.iw-go button' });
}

async function untilEnded(ui) {
  for (let i = 0; i < 240; i++) {             // up to two minutes
    const jobs = ((await ui.post('jobs/list_jobs', { page_size: 20 })) || {}).items || [];
    if (!jobs.some((j) => j.type === 'import' && ['queued', 'running', 'cancelling'].includes(j.state))) break;
    await new Promise((r) => setTimeout(r, 500));
  }
  await ui.settle(2500);                      // the view and the notice catch up
}

module.exports = {
  async ImportAllDuplicates(ui) {
    await importOnly(ui, 'Trip duplicates');
    await untilEnded(ui);
  },
  async ImportEmptyFolder(ui) {
    await importOnly(ui, 'Empty folder');
    await untilEnded(ui);
  },
  async ImportStopping(ui) {
    await importOnly(ui, 'Old drive');
    await ui.waitFor({ selector: '.iw-steps li.now' }, 20000);
    await ui.settle(1200);
    await ui.click({ selector: '.iw-running button', name: 'Stop' });
    await ui.click({ selector: '[role=dialog] button', name: 'Stop the import' }, { after: 0 });
  },
  async ImportStopped(ui) {
    await ui.menu('Import', 'Import…');
    await untilEnded(ui);
    await closeNotices(ui);
    await ui.click({ selector: '.iw-nav-item', name: 'Last import' });
    await ui.settle(1500);
  },
  async JustImportedExplained(ui) {
    await ui.click({ selector: '.sidebar .node-label', name: 'Just imported' });
    await ui.settle(1500);
  },
};
