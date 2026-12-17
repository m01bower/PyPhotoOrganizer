/*
 * Scene scripts for `--scene sidebar` (shoot.py SCENES): the sidebar dragged wider by its divider,
 * and hidden with Ctrl+B. Each shot starts from Photo Review with the usual width (the driver
 * clears what the page keeps before each shot).
 */
'use strict';

module.exports = {
  async SidebarWide(ui) {
    await ui.drag({ selector: '.side-resizer' }, 150);
  },
  async SidebarHidden(ui) {
    await ui.key('b', ['control']);
  },
};
