'use strict';
/**
 * The main window's title: the app's name, never a file path. A page that gives itself a name (none does
 * today) is shown as it says; an address, shown by Chromium before the page has loaded, is not.
 */
const APP_NAME = 'PyPhotoOrganizer';

function windowTitle(pageTitle) {
  const title = String(pageTitle || '').trim();
  return !title || /^(https?:|127\.|localhost|\[?::1)/i.test(title) ? APP_NAME : title;
}

module.exports = { APP_NAME, windowTitle };
