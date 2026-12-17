/** Plain words shared by the two sections of Trash: Marked to delete and In the delete vault (D-46). */
import type { VaultReason } from "../api/types";

export { sizeWords } from "../import/words";

export function photoWords(n: number): string {
  return `${n.toLocaleString()} photo${n === 1 ? "" : "s"}`;
}

export function fileWords(n: number): string {
  return `${n.toLocaleString()} file${n === 1 ? "" : "s"}`;
}

/** "14 Dec 2026" from an ISO 8601 time. */
export function dayWords(iso: string | null): string {
  if (!iso) return "";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso.slice(0, 10) : d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
}

export const REASON_WORDS: Record<VaultReason, string> = {
  deleted: "Deleted in Photo Review",
  red_x: "Marked with D in Photo Review",
  rejected: "Rejected while waiting for approval",
  duplicate: "A copy settled as a duplicate",
  other: "Deleted for another reason",
};

/** " Both could not be moved: …" or "" (state/failureWords.ts). */
export { failedWords } from "../state/failureWords";

/** Split a list into pieces of `size`. */
export function chunks<T>(list: T[], size: number): T[][] {
  const out: T[][] = [];
  for (let i = 0; i < list.length; i += size) out.push(list.slice(i, i + size));
  return out;
}

export const MAX_BATCH = 10000;
