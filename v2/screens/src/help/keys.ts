/**
 * Every Photo Review key, by task (board HelpKeys): the ? window, Help's Keyboard shortcuts page and
 * Settings › Keys all show this list. A key with an `id` is a single key that Settings › Keys can
 * change (CC-013); `std` is its standard key in the words the screens show ("Ctrl+F", "X").
 * CC-071: X is the red X (it was D), D is Dates, T is Tag….
 * CC-073 (the operator's final key map): Ctrl+I is Import again; Ctrl+H the Photos tab ("Home"), Ctrl+L the
 * Albums tab, Ctrl+U Utilities, Ctrl+P Print; I (no Ctrl) is All file information; Enter puts the cursor in
 * the Title in the right panel. X, D, C, A, T and Ctrl+A are unchanged.
 */
import type { Feature } from "../api/types";

export interface KeyItem {
  keys: string;
  words: string;
  /** The action's name when its key can be changed. */
  id?: string;
  std?: string;
  /** Not listed while this feature is off (Settings › Features). */
  feature?: Feature;
}

export const KEY_GROUPS: { group: string; items: KeyItem[] }[] = [
  {
    group: "Moving around",
    items: [
      { keys: "Arrow keys", words: "Move between photos in the grid" },
      { keys: "Left and right arrows", words: "Next or previous photo in the large view" },
      { keys: "Click, Ctrl+click, Shift+click", words: "Select one, add one, select a range" },
      { keys: "Space, double-click", words: "Large view, and back" },
      { keys: "Hold Space, or press and hold", words: "A Live Photo moves while you hold it" },
      { keys: "Esc", words: "Clear the selection, or go back" },
      { keys: "N", words: "Next photo with an issue", id: "next_issue", std: "N" },
      { keys: "Ctrl + and Ctrl −", words: "Thumbnail size; zoom in the large view" },
      { keys: "Ctrl 0", words: "Medium thumbnails; fit to screen" },
      { keys: "Ctrl+A", words: "Select every photo of the list shown", id: "select_all", std: "Ctrl+A" },
    ],
  },
  {
    group: "Marking photos",
    items: [
      { keys: "1–5, 0", words: "Stars, or clear them" },
      { keys: "F", words: "Favourite on or off", id: "favourite", std: "F" },
      { keys: "X", words: "Red X on or off (delete later)", id: "red_x", std: "X" },
      { keys: "D", words: "Dates: the date choice for one photo (Another date or Correct date in the details); Correct date… for several", id: "dates", std: "D" },
      { keys: "Enter", words: "Title: the cursor goes to the Title in the right panel (type, Enter keeps it, Esc puts it back); several photos get the same title", id: "title", std: "Enter" },
      { keys: "T", words: "Tags: Tag… for the chosen photos", id: "tag", std: "T", feature: "tags" },
      { keys: "A", words: "Add to album", id: "add_to_album", std: "A" },
      { keys: "Enter", words: "Accept the suggested fix (Needs review)" },
    ],
  },
  {
    group: "Windows",
    items: [
      { keys: "Ctrl+H", words: "Photos: the Photos tab, your home (also the tab at the top)", id: "photos_tab", std: "Ctrl+H" },
      { keys: "Ctrl+L", words: "Albums: the Albums tab (also the tab at the top)", id: "albums_tab", std: "Ctrl+L" },
      { keys: "Ctrl+I", words: "Import: the Import tab (also the tab at the top)", id: "import", std: "Ctrl+I" },
      { keys: "Ctrl+U", words: "Utilities: the Utilities tab (also the tab at the top)", id: "utilities_tab", std: "Ctrl+U" },
      { keys: "Ctrl+P", words: "Print the chosen photos, one on each page (also on right-click)", id: "print", std: "Ctrl+P" },
      { keys: "Ctrl+F", words: "Filter window (also the Filter button on the filter bar)", id: "filter_window", std: "Ctrl+F" },
      { keys: "Ctrl+K", words: "Search", id: "search", std: "Ctrl+K" },
      { keys: "I", words: "All file information: everything written in the photo's file (also on right-click and at the bottom of the right panel)", id: "file_info", std: "I" },
      { keys: "M", words: "Map (also Map in the sidebar)", id: "map", std: "M" },
      { keys: "Ctrl+B", words: "Show or hide the sidebar", id: "sidebar", std: "Ctrl+B" },
      { keys: "Ctrl+E", words: "Show or hide the tool bar under the photos (also in Settings › Appearance and the View choices)", id: "tool_bar", std: "Ctrl+E" },
      { keys: "E", words: "Edit the photo (also on right-click)", id: "edit", std: "E" },
      { keys: "U", words: "Underwater fix (also on right-click)", id: "underwater", std: "U" },
      { keys: "C", words: "Compare side by side (also on right-click)", id: "compare", std: "C" },
      { keys: "Ctrl+,", words: "Settings (also the gear at the top right)", id: "settings", std: "Ctrl+," },
      { keys: "F1, ?", words: "Help (also ? at the top right), and this list of keys" },
    ],
  },
  {
    group: "Changing things",
    items: [
      { keys: "Ctrl+Z", words: "Undo the newest change: marks, dates, titles, tags, albums, deleting (also Undo at the top right; again for the one before)", id: "undo", std: "Ctrl+Z" },
      { keys: "R", words: "Turn a quarter to the right (Photos, the large view and the Edit view)" },
      { keys: "Ctrl+Del", words: "Trash: delete the marked photos", id: "delete_marked", std: "Ctrl+Delete" },
      { keys: "Delete", words: "Trash: delete the marked or selected photos (asks first)" },
      { keys: "Ctrl+Enter", words: "Start the import (Import tab)" },
      { keys: "Ctrl+M", words: "Voice typing in the box you are typing in (search, Title, Caption, Tags): speak, then pause or press Ctrl+M again; Esc throws it away" },
    ],
  },
  {
    group: "Edit view",
    items: [
      { keys: "Q", words: "Quick Fix (Edit view)" },
      { keys: "C", words: "Crop by hand (Edit view)" },
      { keys: "Shift+C", words: "Crop for me: finds a print on a desk, carpet or scanner, or suggests a crop (Edit view)" },
      { keys: "Up and Down arrows", words: "Step through Crop for me's suggestions" },
      { keys: "Enter, Esc", words: "Crop as shown, or cancel the crop (Edit view)" },
      { keys: "Arrow keys, Shift+arrow", words: "Move the crop corner, side or box grabbed last by 1 screen dot, or 10 (crop tool)" },
      { keys: "Ctrl+wheel, Space+drag", words: "Zoom in or out, and move around a zoomed photo (crop tool; the middle button or a drag outside the box moves it too)" },
      { keys: "S", words: "Straighten for me (Edit view)" },
    ],
  },
  {
    group: "Review and compare",
    items: [
      { keys: "A, X, D", words: "Approve, reject, correct the date (Waiting for approval)" },
      { keys: "K, X, O", words: "Keep, Trash, keep only this (compare)" },
      { keys: "X again", words: "Unmark it (compare); once photos are marked to delete, the unmarked ones are kept" },
      { keys: "Enter, O", words: "Keep only this one: every other photo is marked to delete (compare)" },
      { keys: "Ctrl+Enter", words: "Apply: keep and delete as the status line says (compare)" },
      { keys: "Ctrl+Z", words: "Undo the last mark (compare; Waiting for approval and the Edit view undo their own last step)" },
      { keys: "G", words: "Side by side or grid (compare)" },
      { keys: "Right-click", words: "Keep this one, Keep only this one, Red X, Unmark, Open large (compare)" },
      { keys: "L", words: "Leave this group for later (Needs review)" },
      { keys: "I", words: "Show or hide details (compare)" },
    ],
  },
];

/** The groups without the keys of features that are off. */
export function keyGroupsFor(on: (f: Feature) => boolean): typeof KEY_GROUPS {
  return KEY_GROUPS.map((g) => ({ ...g, items: g.items.filter((i) => !i.feature || on(i.feature)) }));
}

/** Every key as [keys, words], in order. */
export const KEY_LIST: [string, string][] = KEY_GROUPS.flatMap((g) => g.items.map((i) => [i.keys, i.words] as [string, string]));

export const CHANGEABLE: KeyItem[] = KEY_GROUPS.flatMap((g) => g.items.filter((i) => i.id));

export interface KeySpec {
  key: string;
  ctrl: boolean;
  alt: boolean;
  shift: boolean;
}

/** "Ctrl+Shift+F" → its parts; the key in lower case for letters. */
export function parseKey(spec: string): KeySpec {
  const parts = spec.split("+");
  // "Ctrl++" ends with an empty part: the key is "+".
  const last = spec.endsWith("++") ? "+" : (parts.pop() ?? "");
  const mods = new Set(parts.map((p) => p.toLowerCase()));
  return { key: last.length === 1 ? last.toLowerCase() : last, ctrl: mods.has("ctrl"), alt: mods.has("alt"), shift: mods.has("shift") };
}

/** The words for a key press, as Settings › Keys saves it: "Ctrl+Shift+F", "G", "F5"; null for a modifier alone. */
export function keyWords(e: Pick<KeyboardEvent, "key" | "ctrlKey" | "metaKey" | "altKey" | "shiftKey">): string | null {
  if (["Control", "Shift", "Alt", "Meta", "OS"].includes(e.key)) return null;
  const key = e.key === " " ? "Space" : e.key.length === 1 ? e.key.toUpperCase() : e.key;
  const mods = [e.ctrlKey || e.metaKey ? "Ctrl" : "", e.altKey ? "Alt" : "", e.shiftKey && e.key.length > 1 ? "Shift" : ""].filter(Boolean);
  return [...mods, key].join("+");
}

/** Whether a key press is this key. */
export function matches(spec: KeySpec, e: Pick<KeyboardEvent, "key" | "ctrlKey" | "metaKey" | "altKey" | "shiftKey">): boolean {
  const key = e.key.length === 1 ? e.key.toLowerCase() : e.key;
  return key === spec.key && (e.ctrlKey || e.metaKey) === spec.ctrl && e.altKey === spec.alt && (spec.key.length === 1 || e.shiftKey === spec.shift);
}
