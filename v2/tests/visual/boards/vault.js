/* Scenes fresh-delete, vault-by-hand and vault-unplugged (CC-026): Delete always has a delete vault to go to.
   Scene trash (D-46): one Trash window, two ways in. */
'use strict';

async function closeNotices(ui) {
  while (await ui.has('Close message')) await ui.click('Close message', { after: 50 });
}

/** Select the first n photos and press the Delete key: the Delete window offers to mark and delete them. */
async function deleteKey(ui, n = 2) {
  await ui.photo(0);
  for (let i = 1; i < n; i++) await ui.photo(i, ['control']);
  await ui.key('Delete');
  await ui.waitFor({ selector: '.dl-window' });
}

async function markAndDelete(ui, n = 2) {
  await deleteKey(ui, n);
  await ui.click({ selector: '.dl-window button', name: `Mark these ${n} photos and delete` }, { after: 600 });
}

async function disks(ui, open) {
  await ui.menu('Settings', 'Archive and disks');
  await ui.waitFor({ selector: '.st-disks' });
  if (open) await ui.click({ selector: '.st-disks button.link', name: open }, { after: 500 });
}

async function waitJob(ui, type) {
  for (let i = 0; i < 120; i++) {
    const jobs = ((await ui.post('jobs/list_jobs', { page_size: 20 })) || {}).items || [];
    if (!jobs.some((j) => j.type === type && ['queued', 'running'].includes(j.state))) return;
    await new Promise((r) => setTimeout(r, 500));
  }
}

async function openVault(ui) {
  await closeNotices(ui);
  await ui.menu('Review', 'Delete vault');
  await ui.waitFor({ selector: '.dl-window' });
  await ui.settle(600);
}

async function tickAndAsk(ui, button) {
  await openVault(ui);
  await ui.click({ selector: 'input[aria-label^="Tick "]', nth: 0 });
  await ui.click({ selector: '.dl-bar button', name: button }, { after: 300 });
}

module.exports = {
  // trash (D-46): the same window from the Delete key and from the sidebar, in this order
  async TrashEmpty(ui) { await openVault(ui); },
  async TrashFromDelete(ui) { await deleteKey(ui, 3); },
  async TrashAfterDelete(ui) {
    await markAndDelete(ui, 3);
    await ui.settle(800);
  },
  async TrashFromVault(ui) {
    for (const n of [0, 1]) {
      await ui.photo(n);
      await ui.key('d');
    }
    await openVault(ui);
  },
  async TrashErased(ui) {
    await tickAndAsk(ui, 'Erase 1 file for good…');
    await ui.click({ selector: '.dl-confirm button', name: 'Yes, erase 1 file for good' }, { after: 1500 });
    await waitJob(ui, 'purge_vault');
    await ui.settle(800);
  },
  async TrashForgetAsk(ui) { await tickAndAsk(ui, 'Erase and forget completely…'); },

  // fresh-delete: the fresh library has an archive but no delete vault yet (the user's database)
  async FreshDeleteKey(ui) { await deleteKey(ui); },
  async FreshDeleteMoved(ui) { await markAndDelete(ui); },
  async FreshDeleteInVault(ui) { await closeNotices(ui); await ui.menu('Review', 'Delete vault'); },
  async FreshDeleteDisks(ui) { await disks(ui, 'Delete vault'); },
  async FreshRotateApplied(ui) {
    await ui.photo(0);
    await ui.key('r');
    await closeNotices(ui);
    await ui.menu('Import', 'Utilities…');
    await ui.click({ within: 'Utilities list', selector: '.ut-item', name: 'Apply rotations' });
    await ui.click({ selector: 'button', name: 'Run now' }, { after: 500 });
    await waitJob(ui, 'apply_rotations');
    await ui.settle(800);
  },
  async FreshPriorDisks(ui) { await disks(ui, 'Prior revisions'); },

  // vault-by-hand: a vault added by hand before CC-026, its year folders among the operator's own files
  async VaultByHandDelete(ui) { await markAndDelete(ui); },
  async VaultByHandTidy(ui) { await disks(ui, 'Delete vault'); await ui.waitFor({ selector: '.st-tidy' }); },
  async VaultByHandTidied(ui) {
    await disks(ui, 'Delete vault');
    await ui.click({ selector: '.st-tidy button', name: 'Tidy the delete vault into its own folder' }, { after: 800 });
  },

  // vault-unplugged: the vault's folder is gone, so Delete asks where deleted photos go
  async VaultUnpluggedDelete(ui) { await markAndDelete(ui); await ui.waitFor({ selector: '.dl-novault' }); },
  async VaultUnpluggedChoose(ui) {
    await markAndDelete(ui);
    await ui.click({ selector: '.dl-novault button', name: 'Choose where deleted photos go…' }, { after: 400 });
    await ui.waitFor({ selector: '.st-place-confirm' });
  },
  async VaultUnpluggedDone(ui) {
    await markAndDelete(ui);
    await ui.click({ selector: '.dl-novault button', name: 'Choose where deleted photos go…' }, { after: 400 });
    await ui.click({ selector: '.st-place-confirm button', name: 'Use this place' }, { after: 800 });
  },
};
