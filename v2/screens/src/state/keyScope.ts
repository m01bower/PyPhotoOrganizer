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

/**
 * Controls that keep their own keys (the date picker: arrows move in its calendar, Enter picks, Esc
 * closes it). A window's key handler returns at once when the key was typed in one, before it stops
 * the event; the control stops the key itself, so the windows underneath never see it.
 */
export const OWN_KEYS = ".date-picker";

/** True when the key was typed inside a control that keeps its own keys. */
export function keepsOwnKeys(e: Event): boolean {
  const t = e.target;
  return t instanceof Element && t.closest(OWN_KEYS) !== null;
}

/**
 * Windows with an undo of their own: Ctrl+Z there takes back the window's own last step (a mark in
 * compare, a decision in Waiting for approval, an edit in the editor) instead of the newest change in
 * the app's undo history (state/undo.ts, the Undo button in the top bar).
 */
export const OWN_UNDO = ".compare-view, .iw-waiting, .ed-view";

/** True while a window with an undo of its own is open: the app's Ctrl+Z leaves the key to it. */
export function ownsUndo(): boolean {
  return document.querySelector(OWN_UNDO) !== null;
}

/**
 * Ctrl+P (CC-073): the grids, the map's strip and the large view mark the key press they answered, so the
 * app-wide fallback ("choose photos first") speaks only when none of them did, whichever heard it first.
 */
const printKeys = new WeakSet<Event>();
export function tookPrintKey(e: Event): void {
  printKeys.add(e);
}
export function printKeyTaken(e: Event): boolean {
  return printKeys.has(e);
}
