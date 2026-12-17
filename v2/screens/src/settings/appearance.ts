/**
 * Settings › Appearance beyond the theme: accent colour, marks on photos and text size. Like the
 * theme (D-22) they belong to this device, so they are kept in this browser and applied to the
 * page as data attributes that theme.css-style rules in settings.css read:
 * data-accent (blue, violet, green, amber) and data-text-size (normal, large).
 * Marks on photos is Photo Review's own showMarks state (the View buttons change it too); it is
 * remembered here so it lasts from one start to the next.
 */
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

function read(key: string): string | null {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}

function write(key: string, value: string): void {
  try {
    localStorage.setItem(key, value);
  } catch {
    /* private mode: the choice lasts this visit */
  }
}

export function readAccent(): Accent {
  const v = read(ACCENT_KEY);
  return ACCENTS.some((a) => a.key === v) ? (v as Accent) : "blue";
}

export function readTextSize(): TextSize {
  return read(TEXT_KEY) === "large" ? "large" : "normal";
}

export function readShowMarks(): boolean {
  return read(MARKS_KEY) !== "off";
}

export function saveShowMarks(on: boolean): void {
  write(MARKS_KEY, on ? "on" : "off");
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
  write(ACCENT_KEY, a);
  applyAppearance(a, readTextSize());
}

export function saveTextSize(s: TextSize): void {
  write(TEXT_KEY, s);
  applyAppearance(readAccent(), s);
}
