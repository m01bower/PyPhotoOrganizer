/**
 * Plain words for the Import window: counts, sizes, times, date folders and date levels.
 */

export function plural(n: number, word: string, many = `${word}s`): string {
  return `${n.toLocaleString()} ${n === 1 ? word : many}`;
}

const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const SHORT = MONTHS.map((m) => m.slice(0, 3));

/** "14 Dec 2026, 09:12" from an ISO 8601 time; the text itself when it is not one. */
export function whenWords(iso: string | null | undefined): string {
  if (!iso) return "Never";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const hh = String(d.getHours()).padStart(2, "0");
  const mm = String(d.getMinutes()).padStart(2, "0");
  return `${d.getDate()} ${SHORT[d.getMonth()]} ${d.getFullYear()}, ${hh}:${mm}`;
}

/** "12 Dec 2026" */
export function dayWords(iso: string | null | undefined): string {
  if (!iso) return "Never";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return `${d.getDate()} ${SHORT[d.getMonth()]} ${d.getFullYear()}`;
}

/** "14:02" */
export function clockWords(iso: string | null | undefined): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
}

/** "took 6 minutes" between two ISO times. */
export function tookWords(start: string, end: string | null): string {
  const secs = tookSeconds(start, end);
  if (secs === null) return "";
  const s = Math.round(secs);
  if (s < 60) return `took ${s} s`;
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const rest = s % 60;
  return h > 0 ? `took ${h} h ${m} min` : `took ${m} min ${rest} s`;
}

/** Whole seconds between two times, or null when unknown. */
export function tookSeconds(start: string, end: string | null): number | null {
  if (!end) return null;
  const ms = new Date(end).getTime() - new Date(start).getTime();
  return Number.isFinite(ms) && ms >= 0 ? ms / 1000 : null;
}

/** "12.4 files a second" over the whole import, for comparing runs. */
export function rateWords(files: number, start: string, end: string | null): string {
  const secs = tookSeconds(start, end);
  if (secs === null || secs < 1 || files <= 0) return "";
  const rate = files / secs;
  return `${rate >= 10 ? Math.round(rate) : rate.toFixed(1)} files a second`;
}

export function sizeWords(bytes: number | null | undefined): string {
  if (bytes === null || bytes === undefined) return "";
  if (bytes < 1024) return `${bytes} bytes`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  if (bytes < 1024 ** 3) return `${(bytes / 1024 ** 2).toFixed(1)} MB`;
  return `${(bytes / 1024 ** 3).toFixed(bytes < 100 * 1024 ** 3 ? 1 : 0)} GB`;
}

/** A date folder as a heading: "14 August 1982", "June 1975", "1975, year only", "No date". */
export function folderWords(folder: string): string {
  const [y, m, d] = folder.split("/");
  if (!y || /^0+$/.test(y)) return "No date";
  const mi = Number(m);
  const di = Number(d);
  if (!mi) return `${y}, year only`;
  if (!di) return `${MONTHS[mi - 1] ?? m} ${y}`;
  return `${di} ${MONTHS[mi - 1] ?? m} ${y}`;
}

/** Date level words (Spec 3, date levels). */
export const LEVEL_WORDS: Record<number, string> = {
  1: "Good",
  2: "Quick review",
  3: "Needs review",
  4: "Problems",
  5: "No idea",
};

export function levelWords(level: number | null | undefined): string {
  return level ? (LEVEL_WORDS[level] ?? `Level ${level}`) : "Not scored";
}

/** Did the key event come from a text field (keys must not act there)? */
export function isTyping(target: EventTarget | null): boolean {
  const el = target as HTMLElement | null;
  if (!el || !el.tagName) return false;
  return el.tagName === "INPUT" || el.tagName === "TEXTAREA" || el.tagName === "SELECT" || el.isContentEditable;
}

/** Why Undo cannot take an import back: said instead of taking back an older change (CC-091). */
export const IMPORT_FINAL = "photos already imported stay in the archive. To take one out, press X on it and then Delete.";
