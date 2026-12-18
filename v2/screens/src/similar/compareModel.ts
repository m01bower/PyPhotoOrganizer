/**
 * The rules of keeping and deleting in compare (D-48), and the grid's shape, kept apart from the
 * component so they can be tested on their own.
 *
 * Marks: a photo is marked to keep, marked to delete, or not marked. A photo not marked follows
 * the others: once any photo is marked to delete, the ones not marked are the keepers ("D all but
 * three"); while only keepers are marked, the others go ("select one = keep it"); with nothing
 * marked nothing is decided. A change never flips another photo the operator can see: a photo whose
 * outcome would change only because of the rule is pinned to what it showed.
 */
import type { FilledIn, MergeColumn, MergeView } from "../api/types";
import { type Decision, outcome } from "./words";

export type Mark = "keep" | "delete" | "only" | "unmark";
export type Layout = "side" | "grid";

const LAYOUT_KEY = "pyphoto.compare.layout";

function ids(columns: MergeColumn[]): number[] {
  return columns.flatMap((c) => (c.photo ? [c.photo.photo_id] : []));
}

/** The marks after one action on the photo `id`: K keeps, D marks or unmarks, Enter/O keeps only it. */
export function applyMark(columns: MergeColumn[], decisions: Record<number, Decision>, id: number, mark: Mark): Record<number, Decision> {
  const all = ids(columns);
  if (mark === "only") return Object.fromEntries(all.map((p) => [p, p === id ? "keep" : "trash"]));
  const col = columns.find((c) => c.photo?.photo_id === id);
  if (!col) return decisions;
  const next: Record<number, Decision> = { ...decisions };
  if (mark === "keep") next[id] = "keep";
  else if (mark === "unmark") delete next[id];
  else if (outcome(col, decisions) !== "trash") next[id] = "trash";
  else {
    delete next[id];
    if (outcome(col, next) === "trash") next[id] = "keep"; // D again: no longer going
  }
  for (const c of columns) {
    const p = c.photo?.photo_id;
    if (p === undefined || p === id) continue;
    const before = outcome(c, decisions);
    const after = outcome(c, next);
    if (before && after && before !== after) next[p] = before;
  }
  return next;
}

export interface Tally {
  keep: number[];
  trash: number[];
  undecided: number;
  total: number;
}

export function tally(columns: MergeColumn[], decisions: Record<number, Decision>): Tally {
  const keep: number[] = [];
  const trash: number[] = [];
  let undecided = 0;
  for (const c of columns) {
    if (!c.photo) continue;
    const o = outcome(c, decisions);
    if (o === "keep") keep.push(c.photo.photo_id);
    else if (o === "trash") trash.push(c.photo.photo_id);
    else undecided += 1;
  }
  return { keep, trash, undecided, total: keep.length + trash.length + undecided };
}

/** The quiet status line: exactly what Apply will do. */
export function statusWords(t: Tally, off = 0): string {
  const x = off ? ` The Red X comes off ${off} photo${off === 1 ? "" : "s"}.` : "";
  if (!t.keep.length && !t.trash.length) return off ? x.trim() : "Nothing marked yet. D marks a photo to delete; Enter keeps only that one. Right-click a photo for more.";
  if (!t.keep.length) return `All ${t.total} are marked to delete — nothing will be kept.`;
  if (!t.trash.length) return (t.total === 1 ? "Keeping it." : `Keeping all ${t.total}.`) + x;
  return `Keeping ${t.keep.length}, ${t.trash.length} marked to delete.${x}`;
}

/** Side by side for two to four photos, a grid for five or more, unless the operator chose one. */
export function chooseLayout(count: number, remembered: Layout | null): Layout {
  return remembered ?? (count >= 5 ? "grid" : "side");
}

export function rememberedLayout(): Layout | null {
  try {
    const v = window.localStorage.getItem(LAYOUT_KEY);
    return v === "side" || v === "grid" ? v : null;
  } catch {
    return null;
  }
}

export function rememberLayout(l: Layout): void {
  try {
    window.localStorage.setItem(LAYOUT_KEY, l);
  } catch {
    /* private window: chosen for now only */
  }
}

export interface GridShape {
  cols: number;
  rows: number;
  /** Each cell's height in pixels, or 0 when the area is not measured yet. */
  cellHeight: number;
}

/**
 * The columns and rows that make every photo as big as possible in a width × height area, with no
 * sideways scrolling: each cell holds the photo plus `chrome` pixels (its heading and short line).
 */
export function gridShape(count: number, width: number, height: number, aspect = 1.5, chrome = 58, gap = 10): GridShape {
  const n = Math.max(1, count);
  if (width <= 0 || height <= 0) {
    const cols = Math.ceil(Math.sqrt(n));
    return { cols, rows: Math.ceil(n / cols), cellHeight: 0 };
  }
  let best: GridShape | null = null;
  let bestSize = -1;
  for (let cols = 1; cols <= n; cols++) {
    const rows = Math.ceil(n / cols);
    const cellW = (width - gap * (cols - 1)) / cols;
    const cellH = (height - gap * (rows - 1)) / rows;
    const photoW = Math.min(cellW, (cellH - chrome) * aspect);
    if (photoW > bestSize + 0.5) {
      bestSize = photoW;
      best = { cols, rows, cellHeight: Math.floor(cellH) };
    }
  }
  if (!best || bestSize < 40) {
    // too small to fit: as square as possible, the rows scroll up and down (never sideways)
    const cols = Math.min(n, Math.max(1, Math.floor((width + gap) / (160 + gap))));
    return { cols, rows: Math.ceil(n / cols), cellHeight: Math.round(160 / aspect) + chrome };
  }
  return best;
}

/** The photos' usual shape, from their sizes (3 : 2 when unknown). */
export function usualAspect(columns: MergeColumn[]): number {
  const r = columns.filter((c) => c.width && c.height).map((c) => c.width! / c.height!);
  if (!r.length) return 1.5;
  return Math.min(3, Math.max(0.5, r.reduce((a, b) => a + b, 0) / r.length));
}

const HAS_WORDS: Record<string, string> = {
  place: "has GPS",
  rating: "has stars",
  favourite: "favourite",
  tags: "has tags",
  caption: "has caption",
  title: "has title",
  albums: "in albums",
};

function blank(field: string, v: string | null | undefined): boolean {
  if (field === "favourite") return !v;
  return v === null || v === undefined || v === "" || v === "0";
}

export interface ShortLine {
  /** Date and size: "20:41:08 · 3000 × 2000, 2.8 MB". */
  text: string;
  /** What this photo has that others lack: "larger", "sharpest", "has GPS"; "smaller" is a warning. */
  better: string[];
  worse: string[];
}

/** One short line under a photo: when, how big, and what makes it differ from the others. */
export function shortLine(view: Pick<MergeView, "columns" | "rows">, index: number, timeOf: (v: string) => string, sizeOf: (c: MergeColumn) => string | null): ShortLine {
  const col = view.columns[index];
  const taken = view.rows.find((r) => r.field === "taken")?.values[index]?.value ?? null;
  const size = sizeOf(col);
  const text = [taken ? timeOf(taken) : null, size].filter(Boolean).join(" · ") || "No details";
  const better: string[] = [];
  const worse: string[] = [];
  const photos = view.columns.filter((c) => c.photo);
  if (col.photo && photos.length > 1) {
    const px = photos.map((c) => (c.width ?? 0) * (c.height ?? 0));
    const mine = (col.width ?? 0) * (col.height ?? 0);
    const most = Math.max(...px);
    if (mine > 0 && mine === most && px.filter((p) => p === most).length === 1) better.push(photos.length > 2 ? "largest" : "larger");
    else if (mine > 0 && mine < most) worse.push("smaller");
    const sharp = photos.map((c) => c.sharpness ?? -1);
    const top = Math.max(...sharp);
    if (col.sharpness !== null && col.sharpness === top && top >= 0 && sharp.filter((s) => s === top).length === 1) better.push(photos.length > 2 ? "sharpest" : "sharper");
  }
  for (const row of view.rows) {
    const word = HAS_WORDS[row.field];
    if (!word || !row.differs) continue;
    const mine = row.values[index]?.value ?? null;
    // only what sets it apart: fewer than half of the photos have it (else every photo says so)
    const having = row.values.filter((v, i) => view.columns[i]?.photo && !blank(row.field, v.value)).length;
    if (!blank(row.field, mine) && having * 2 <= photos.length && having < photos.length) better.push(word);
  }
  return { text, better: better.slice(0, 3), worse };
}

/** The items without repeats, the first of each kept, in order. */
export function once<T>(items: T[], key: (item: T) => string): T[] {
  const seen = new Set<string>();
  return items.filter((it) => {
    const k = key(it);
    if (seen.has(k)) return false;
    seen.add(k);
    return true;
  });
}

/**
 * "B is missing these N. They will be filled in": one line per detail and value. With two photos kept the
 * engine fills each on its own, and every line came twice (CC-053 fixes the engine; this keeps the screen
 * right whatever it is sent).
 */
export function filledOnce(list: FilledIn[]): FilledIn[] {
  return once(list, (f) => `${f.field}\u001f${f.value}`);
}

/**
 * The marks compare opens with: a photo that already has the Red X in the grid starts marked to
 * delete, so compare shows it the way the grid does (the operator's report: the X vanished in compare).
 */
export function startingMarks(columns: MergeColumn[]): Record<number, Decision> {
  return Object.fromEntries(columns.flatMap((c) => (c.photo?.red_x ? [[c.photo.photo_id, "trash" as Decision]] : [])));
}

/** Photos that had the Red X when compare opened and are no longer going: Apply takes the X off. */
export function redXOff(columns: MergeColumn[], decisions: Record<number, Decision>): number[] {
  return columns.flatMap((c) => (c.photo?.red_x && outcome(c, decisions) !== "trash" ? [c.photo.photo_id] : []));
}

/** Whether any photo would end differently from how it was when compare opened. */
export function changedSince(columns: MergeColumn[], start: Record<number, Decision>, now: Record<number, Decision>): boolean {
  return columns.some((c) => c.photo && outcome(c, start) !== outcome(c, now));
}

/** The Apply button's words: exactly what it will do ("Apply: keep 1, move 3 to the delete vault"). */
export function applyWords(t: Tally, off: number): string {
  const parts: string[] = [];
  if (t.trash.length && !t.keep.length) parts.push(`move all ${t.total} to the delete vault`);
  else if (t.keep.length) {
    parts.push(!t.trash.length && t.keep.length > 1 ? `keep all ${t.keep.length}` : `keep ${t.keep.length}`);
    if (t.trash.length) parts.push(`move ${t.trash.length} to the delete vault`);
  }
  if (off) parts.push(`take the Red X off ${off} photo${off === 1 ? "" : "s"}`);
  return parts.length ? `Apply: ${parts.join(", ")}` : "Apply";
}

/** What Apply says when nothing is marked: it never greys out, it explains. */
export const NOTHING_TO_APPLY = "Nothing to apply yet: no photo is marked. D marks a photo to delete, K keeps it, Enter keeps only that one.";
