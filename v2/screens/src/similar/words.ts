/**
 * Plain words and small rules of the compare view, kept apart from the components so they can be
 * tested on their own (Spec 7, Compare copies and similar photos).
 */
import type { MergeColumn, MergeView } from "../api/types";

export type Decision = "keep" | "trash";

/** "A", "A and B", "A, B and C". */
export function letters(list: string[]): string {
  if (list.length <= 1) return list[0] ?? "";
  return `${list.slice(0, -1).join(", ")} and ${list[list.length - 1]}`;
}

/**
 * What happens to each column (D-48): its own mark; else, once any photo is marked to delete, the
 * photos not marked are kept; while only keepers are marked, the others go to Trash; else undecided.
 */
export function outcome(col: MergeColumn, decisions: Record<number, Decision>): "keep" | "trash" | null {
  const id = col.photo?.photo_id;
  if (id === undefined) return null;
  const own = decisions[id];
  if (own) return own;
  const marks = Object.values(decisions);
  if (marks.includes("trash")) return "keep";
  if (marks.includes("keep")) return "trash";
  return null;
}

export function letterOf(view: Pick<MergeView, "columns">, source: string | number | null | undefined): string {
  const key = typeof source === "number" ? `photo:${source}` : source;
  return view.columns.find((c) => c.source === key || (c.photo && `photo:${c.photo.photo_id}` === key))?.letter ?? "?";
}

/** The finish button: says exactly what it will do, or which choice is still needed. */
export function finishWords(view: MergeView | null, keptLetters: string[], trashLetters: string[]): string {
  if (!keptLetters.length) return "Choose a photo to keep";
  if (view && view.choices_needed > 0) {
    return `Choose ${view.choices_needed} detail${view.choices_needed === 1 ? "" : "s"} above to finish`;
  }
  if (!trashLetters.length) return keptLetters.length > 1 ? `Keep all ${keptLetters.length}` : `Keep ${keptLetters[0]}`;
  // many photos: counts, so the button stays one line
  const kept = keptLetters.length > 4 ? `${keptLetters.length} photos` : letters(keptLetters);
  const gone = trashLetters.length > 4 ? `${trashLetters.length} photos` : letters(trashLetters);
  return `Keep ${kept}, move ${gone} to Trash`;
}

export function titleWords(count: number): string {
  return `${count} photo${count === 1 ? "" : "s"} that are almost the same`;
}

export const OUTCOME_WORDS: Record<string, string> = {
  filled_in: "filled in",
  staying: "stay as they are",
  blank_everywhere: "blank in every copy",
  not_copied: "belong to each file and are not copied",
  kept_on_record: "kept on record",
};

/** "10 stay as they are, 1 blank in every copy, …" */
export function otherDetailsWords(o: MergeView["other_details"]): string {
  const parts = (["staying", "filled_in", "blank_everywhere", "not_copied", "kept_on_record"] as const)
    .filter((k) => o[k] > 0)
    .map((k) => `${o[k]} ${OUTCOME_WORDS[k]}`);
  return parts.length ? `${parts.join(", ")}.` : "Nothing else differs.";
}

export function closenessWords(bits: number): string {
  if (bits === 0) return "Looks identical";
  if (bits <= 4) return "Almost identical";
  return `${bits} of 64 differ`;
}

const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];

/** "2019-06-14T20:41:06" as "14 June 2019, 20:41:06"; a day, month or year as far as it goes. */
export function dateTimeWords(iso: string): string {
  const m = /^(\d{4})(?:-(\d\d))?(?:-(\d\d))?(?:[T ](\d\d:\d\d(?::\d\d)?))?/.exec(iso);
  if (!m) return iso;
  const [, y, mo, d, time] = m;
  if (!mo) return y;
  const month = MONTHS[Number(mo) - 1] ?? mo;
  if (!d) return `${month} ${y}`;
  return `${Number(d)} ${month} ${y}${time ? `, ${time}` : ""}`;
}

/** A folder or album path with the boards' separator: "Laptop › Photos › Italy 2019". */
export function pathWords(path: string): string {
  return path.replace(/^([A-Za-z]):[\\/]/, "$1: › ").replace(/\s*[|\\/]\s*/g, " › ");
}

/** "3000 × 2000, 2.8 MB" from a column's size. */
export function sizeWords(col: Pick<MergeColumn, "width" | "height" | "file_bytes">, fallback: string | null): string | null {
  const dims = col.width && col.height ? `${col.width} × ${col.height}` : fallback?.replace(" x ", " × ") ?? null;
  if (!dims) return null;
  if (!col.file_bytes) return dims;
  const mb = col.file_bytes / 1_000_000;
  if (mb < 1) return `${dims}, ${Math.max(1, Math.round(col.file_bytes / 1000))} KB`;
  return `${dims}, ${mb >= 10 ? mb.toFixed(0) : mb.toFixed(1)} MB`;
}

/** The plain words of a compare value (as the engine gives it) for one field; null shows as Blank. */
export function showValue(field: string, value: string | null, col?: Pick<MergeColumn, "width" | "height" | "file_bytes">): string | null {
  if (field === "favourite") return value ? "Yes" : "No";
  if (field === "size") return col ? sizeWords(col, value) : value?.replace(" x ", " × ") ?? null;
  if (value === null || value === "") return null;
  if (field === "taken") return dateTimeWords(value);
  if (field === "rating") return /^\d$/.test(value) ? `${value} star${value === "1" ? "" : "s"}` : value;
  if (field === "tags") return value.split(/\s*,\s*/).map((t) => t.split("|").pop()).join(", ");
  if (field === "folder") return pathWords(value);
  if (field === "albums") return value.split(/\s*,\s*/).map(pathWords).join(", ");
  return value;
}

/** The row's label on the screen: the original folder is where the photo "Came from". */
export function rowLabel(field: string, label: string): string {
  return field === "folder" ? "Came from" : label;
}

/** "Date taken, stars, albums and camera": labels as one phrase. */
export function labelList(labels: string[]): string {
  const low = labels.map((l, i) => (i === 0 ? l : l.toLowerCase()));
  return low.length <= 1 ? low[0] ?? "" : `${low.slice(0, -1).join(", ")} and ${low[low.length - 1]}`;
}
