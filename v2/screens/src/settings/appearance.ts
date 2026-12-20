/**
 * Settings › Appearance beyond the theme: accent colour, marks on photos and text size. Like the
 * theme (D-22) they belong to this device, so they are kept by state/choices.ts and applied to the
 * page as data attributes that theme.css-style rules in settings.css read:
 * data-accent (blue, violet, green, amber) and data-text-size (normal, large).
 * Marks on photos is Photo Review's own showMarks state (the View buttons change it too); it is
 * remembered here so it lasts from one start to the next.
 * The Checked out badge (on unless turned off) is read by every grid through components/Thumb.tsx,
 * which hears each change at once.
 */
import { keepChoice, onChoice, readChoice } from "../state/choices";

export type Accent = "blue" | "violet" | "green" | "amber";
export type TextSize = "normal" | "large";

export const ACCENTS: { key: Accent; name: string; dark: string; light: string }[] = [
  { key: "blue", name: "Blue", dark: "#8fbfd1", light: "#22677f" },
  { key: "violet", name: "Violet", dark: "#b3b9f0", light: "#4b51a8" },
  { key: "green", name: "Green", dark: "#8fd0a3", light: "#23693a" },
  { key: "amber", name: "Amber", dark: "#e3bf86", light: "#7f5a00" },
];

const ACCENT_KEY = "pyphoto.accent";
const TEXT_KEY = "pyphoto.textSize";
const MARKS_KEY = "pyphoto.marks";
const CHECKED_OUT_KEY = "pyphoto.checkedOutBadge";

export function readAccent(): Accent {
  const v = readChoice(ACCENT_KEY);
  return ACCENTS.some((a) => a.key === v) ? (v as Accent) : "blue";
}

export function readTextSize(): TextSize {
  return readChoice(TEXT_KEY) === "large" ? "large" : "normal";
}

export function readShowMarks(): boolean {
  return readChoice(MARKS_KEY) !== "off";
}

export function saveShowMarks(on: boolean): void {
  keepChoice(MARKS_KEY, on ? "on" : "off");
}

const checkedOutListeners = new Set<() => void>();

/** Show a Checked out badge on photos out for editing (on unless turned off). */
export function readShowCheckedOut(): boolean {
  return readChoice(CHECKED_OUT_KEY) !== "off";
}

export function saveShowCheckedOut(on: boolean): void {
  keepChoice(CHECKED_OUT_KEY, on ? "on" : "off");
  for (const fn of checkedOutListeners) fn();
}

export function subscribeShowCheckedOut(fn: () => void): () => void {
  checkedOutListeners.add(fn);
  return () => checkedOutListeners.delete(fn);
}

/** Put the saved accent and text size on the page (at start, and after each change). */
export function applyAppearance(accent: Accent = readAccent(), size: TextSize = readTextSize()): void {
  const root = document.documentElement;
  if (accent === "blue") delete root.dataset.accent;
  else root.dataset.accent = accent;
  if (size === "large") root.dataset.textSize = "large";
  else delete root.dataset.textSize;
}

export function saveAccent(a: Accent): void {
  keepChoice(ACCENT_KEY, a);
  applyAppearance(a, readTextSize());
}

export function saveTextSize(s: TextSize): void {
  keepChoice(TEXT_KEY, s);
  applyAppearance(readAccent(), s);
}

const TITLES_KEY = "pyphoto.titlesUnderPhotos";
const titleListeners = new Set<() => void>();

/** Show each photo's title under its thumbnail (CC-071; off unless turned on). Every grid hears a change at once. */
export function readShowTitles(): boolean {
  return readChoice(TITLES_KEY) === "on";
}

export function saveShowTitles(on: boolean): void {
  keepChoice(TITLES_KEY, on ? "on" : "off");
  for (const fn of titleListeners) fn();
}

export function subscribeShowTitles(fn: () => void): () => void {
  titleListeners.add(fn);
  return () => titleListeners.delete(fn);
}

const TOOL_BAR_KEY = "pyphoto.toolBar";
const toolBarListeners = new Set<() => void>();

/** The tool bar under the photos (CC-081): on unless turned off, for new and existing users alike. Every grid
 * hears a change at once (the ×, Settings › Appearance, the View choices and the key). */
export function readShowToolBar(): boolean {
  return readChoice(TOOL_BAR_KEY) !== "off";
}

export function saveShowToolBar(on: boolean): void {
  keepChoice(TOOL_BAR_KEY, on ? "on" : "off");
  for (const fn of toolBarListeners) fn();
}

export function subscribeShowToolBar(fn: () => void): () => void {
  toolBarListeners.add(fn);
  return () => toolBarListeners.delete(fn);
}

// Another window of the app changed one of these: this window follows at once.
onChoice([ACCENT_KEY, TEXT_KEY], () => applyAppearance());
onChoice([CHECKED_OUT_KEY], () => checkedOutListeners.forEach((fn) => fn()));
onChoice([TITLES_KEY], () => titleListeners.forEach((fn) => fn()));
onChoice([TOOL_BAR_KEY], () => toolBarListeners.forEach((fn) => fn()));

/** Photo Review's marks on photos, changed in another window. */
export const MARKS_CHOICE = MARKS_KEY;
