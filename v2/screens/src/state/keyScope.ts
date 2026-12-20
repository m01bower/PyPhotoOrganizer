/**
 * Which window has the keyboard: always the one in front.
 *
 * Every window that can lie over another is in WINDOWS, in the order of the layers in styles.css, lowest first.
 * A key handler asks windowOver(its own window) first and returns when something lies over it, before it stops the
 * event: the window in front must still get the key. So a key never acts on the screen behind an open window.
 * Before (until 2026-12-19) each handler had a list of its own, and each list missed some windows: Ctrl+Z pressed
 * with "Add to album" open took photos out of the album behind it. windowKeys.test.tsx checks that every window
 * of the app is listed here, and the keys with each kind of window open.
 *
 * The top bar's places (Albums, Import, Utilities) are not windows: they are the screen itself.
 * Settings, Help and the keys window are the top windows; Esc and Ctrl+, are their own, and their listeners
 * come first (useSettingsScreens, useHelp).
 */
const WINDOWS: readonly string[] = [
  ".setup-ask-back",
  ".al-pop-back",
  ".map-overlay, .map-window, .ae-window",
  ".rv-pane",
  ".similar-pane",
  ".compare-view",
  ".ed-view",
  ".uw-view",
  ".large-view",
  ".modal-back",
  ".st-window, .hp-window, .kw-window",
  ".modal-back.over-top",
];
/** Menus and drop-downs: over the window they are drawn in. */
const MENUS = ".popover";
const ANY_WINDOW = WINDOWS.join(", ");
const ANY = `${ANY_WINDOW}, ${MENUS}`;

function layer(el: Element): number {
  if (el.matches(MENUS)) return WINDOWS.length;
  let found = -1;
  WINDOWS.forEach((w, i) => {
    if (el.matches(w)) found = i;
  });
  return found;
}

/** The windows an element is drawn in, the outermost first, itself last when it is one. */
function around(el: Element | null): Element[] {
  const out: Element[] = [];
  for (let at = el?.closest(ANY) ?? null; at; at = at.parentElement?.closest(ANY) ?? null) out.unshift(at);
  return out;
}

/** True when `a` lies over `b`: the first window they do not share decides, by its layer, then by its place in the page. */
function over(a: Element, b: Element | null): boolean {
  const pa = around(a);
  const pb = around(b);
  let i = 0;
  while (i < pa.length && pa[i] === pb[i]) i++;
  if (i >= pa.length) return false;
  if (i >= pb.length) return true;
  const la = layer(pa[i]);
  const lb = layer(pb[i]);
  return la !== lb ? la > lb : !!(pb[i].compareDocumentPosition(pa[i]) & Node.DOCUMENT_POSITION_FOLLOWING);
}

/**
 * True while a window or a menu lies over `mine`: its keys wait. `mine` is the window's own element or the selector
 * that finds it; null is the screen itself (the photo grid, or a place of the top bar).
 */
export function windowOver(mine: Element | string | null): boolean {
  const own = typeof mine === "string" ? [...document.querySelectorAll(mine)].pop() ?? null : mine;
  return [...document.querySelectorAll(ANY)].some((w) => w !== own && over(w, own));
}

/** The window in front, or null when only the screen itself shows. Menus are part of what they are drawn in. */
export function frontWindow(): Element | null {
  return [...document.querySelectorAll(ANY_WINDOW)].reduce<Element | null>((front, w) => (front === null || over(w, front) ? w : front), null);
}

/** True while a menu or drop-down is open. */
export function menuOpen(): boolean {
  return document.querySelector(MENUS) !== null;
}

/** Every window open now. */
export function openWindows(): Element[] {
  return [...document.querySelectorAll(ANY_WINDOW)];
}

/** True while Import or Utilities covers the grid and its sidebar: keys for those wait. */
export function gridCovered(): boolean {
  return document.querySelector(".import-window, .ut-window") !== null;
}

/** Settings, Help and the keys window, on the top layer (--z-top in styles.css). */
export const TOP_WINDOWS = ".st-window, .hp-window, .kw-window";

/** True while Settings, Help or the keys window is open. */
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
 * compare, an edit in the editor or the underwater fix) instead of the
 * newest change in the app's undo history (state/undo.ts, the Undo button in the top bar).
 */
export const OWN_UNDO = ".compare-view, .ed-view, .uw-view";

/** True while what is in front has an undo of its own: the app's Ctrl+Z leaves the key to it. */
export function ownsUndo(): boolean {
  const front = frontWindow();
  return !!front?.matches(OWN_UNDO);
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
