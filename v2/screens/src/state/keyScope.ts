/**
 * Which window has the keyboard when a top-layer window is open.
 *
 * Settings, Help and the keys window sit on the top layer (--z-top in styles.css), over whatever window
 * is open. While one is open it has the keyboard: the windows underneath ignore their key shortcuts, so
 * Ctrl+Enter typed in Settings never starts an import and D never marks a photo in the grid below.
 * Esc and Ctrl+, are the top windows' own; their listeners come first (useSettingsScreens, useHelp).
 *
 * Every window under the top layer calls topWindowOpen() first in its key handler and returns when it
 * is true, before it stops the event: the top window's own controls must still get the key.
 */
export const TOP_WINDOWS = ".st-window, .hp-window, .kw-window";

/** True while Settings, Help or the keys window is open: a window underneath ignores the key. */
export function topWindowOpen(): boolean {
  return document.querySelector(TOP_WINDOWS) !== null;
}
