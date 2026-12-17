/* Scenes backup, backup-problem and backup-refused (CC-030): Settings › Backup with the real engine. */
'use strict';

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function openBackup(ui) {
  await ui.menu('Settings', 'Backup');
  await ui.waitFor({ selector: '.bk-status' }, 8000);
  await ui.settle(300);
}

/** Wait until no backup, check or restore runs (the engine's own status). */
async function idle(ui, seconds = 240) {
  for (let i = 0; i < seconds * 2; i++) {
    const s = await ui.post('backup/get_backup_status', {});
    if (!s || s.state !== 'running') return s;
    await sleep(500);
  }
  ui.note('the backup was still running after the wait');
  return null;
}

async function run(ui, fn) {
  await idle(ui);
  await ui.post(fn, {});
  await sleep(500);
  return idle(ui);
}

module.exports = {
  // backup: the library has no backup folder yet, then the home server's folder is chosen
  async BackupNotSetUp(ui) { await openBackup(ui); },
  async BackupNeverRun(ui) {
    await openBackup(ui);
    await ui.click({ selector: '.st-row-control button', name: 'Choose' }, { after: 400 });
    await ui.waitFor({ selector: '.bk-estimate-words' }, 30000);
    await ui.scroll('.st-pad', 0);
  },
  async BackupRunning(ui) {
    await openBackup(ui);
    await ui.click({ selector: '.bk-status button', name: 'Back up now' }, { after: 200 });
    for (let i = 0; i < 80; i++) {
      const text = await ui.eval(`(document.querySelector('.bk-progress .muted') || {}).textContent || ''`);
      if (/· [1-9]\d%/.test(text)) break;   // well under way: 10% or more
      await sleep(250);
    }
    await ui.settle(200);
    return () => idle(ui);
  },
  async BackupAllGood(ui) {
    await idle(ui);
    await ui.post('ratings/set_rating', { photo_ids: [1, 2], rating: 5 });   // something new for a second backup
    await run(ui, 'backup/start_backup_now');
    await run(ui, 'backup/start_backup_check');
    await openBackup(ui);
  },
  async BackupRestorePicker(ui) {
    await openBackup(ui);
    await ui.click({ selector: '.st-row-control button', name: 'Restore…' }, { after: 400 });
    await ui.waitFor({ selector: '.bk-snapshots' }, 10000);
  },
  async BackupRestoreDone(ui) {
    await openBackup(ui);
    const share = await ui.eval(`(document.querySelector('.bk-folder') || {}).textContent || ''`);
    const into = share.split('/').slice(0, -2).join('/') + '/Restored library';
    await ui.click({ selector: '.st-row-control button', name: 'Restore…' }, { after: 400 });
    await ui.waitFor({ selector: '.bk-snapshots' }, 10000);
    await ui.click({ selector: '.bk-snapshots input[type=radio]', nth: 1 });
    await ui.fill({ selector: '.bk-restore input.input' }, into);
    await ui.click({ selector: '.modal-foot button', name: 'Restore into this folder' }, { after: 400 });
    await ui.waitFor({ selector: '.bk-proof' }, 180000);
    await ui.settle(300);
  },

  // backup-problem: a damaged photo and a disk that is not connected
  async BackupProblem(ui) { await openBackup(ui); },
  async BackupProblemRestored(ui) {
    await openBackup(ui);
    await ui.click({ selector: '.bk-problem button', name: 'Restore this file from the backup' }, { after: 800 });
  },

  // backup-refused: an older copy of the database put back
  async BackupRefused(ui) { await openBackup(ui); },
  async BackupRefusedConfirm(ui) {
    await openBackup(ui);
    await ui.click({ selector: '.bk-refusal button', name: 'Start a separate line of backups' }, { after: 300 });
  },
};
