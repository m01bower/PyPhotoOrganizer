/* Scene export-refresh (not boards): Export to a photo frame's Refresh preview in its two modes (CC-025). */
'use strict';

const exportWindow = async (ui) => {
  await ui.click({ selector: '.top-tab', name: 'Albums' });
  await ui.click({ selector: 'button', name: 'Export to a photo frame…' });
  await ui.waitFor({ selector: '.ae-right .btn.primary' });
};

module.exports = {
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
