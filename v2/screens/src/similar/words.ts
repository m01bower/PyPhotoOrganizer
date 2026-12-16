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

/** What happens to each column: kept, going to Trash (chosen, or not kept once one is kept), or undecided. */
export function outcome(col: MergeColumn, decisions: Record<number, Decision>, keptCount: number): "keep" | "trash" | null {
  const id = col.photo?.photo_id;
  if (id === undefined) return null;
  if (decisions[id] === "keep") return "keep";
  if (decisions[id] === "trash" || keptCount > 0) return "trash";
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
  return `Keep ${letters(keptLetters)}, move ${letters(trashLetters)} to Trash`;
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
