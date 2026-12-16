'use strict';
// Shows the last menu command, so the menu bar can be tried before the screens exist.
window.addEventListener('pyphoto:menu', (e) => {
  document.getElementById('menu').textContent = 'Menu: ' + e.detail + ' (not built yet)';
});
