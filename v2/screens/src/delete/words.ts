/** Plain words shared by the two sections of Trash: Marked to delete and In the delete vault (D-46). */
import type { VaultReason } from "../api/types";

export { sizeWords } from "../import/words";

export function photoWords(n: number): string {
  return `${n.toLocaleString()} photo${n === 1 ? "" : "s"}`;
}

export function fileWords(n: number): string {
  return `${n.toLocaleString()} file${n === 1 ? "" : "s"}`;
}

/**
 * What bringing photos back did (vault.restore_deleted_photos): a photo rejected while it waited for approval
 * waits again, it was never approved (CC-088); the others are back in the library.
 */
export function backFromVaultWords(changed: number, waiting: number): string {
  const home = changed - waiting;
  const parts: string[] = [];
  if (home > 0 || !waiting) parts.push(`${photoWords(home)} brought back to their date folders, with their albums, tags and marks.`);
  if (waiting) parts.push(`${photoWords(waiting)} ${waiting === 1 ? "is" : "are"} back in Waiting for approval, as before. Nothing goes into the archive until you approve it.`);
  return parts.join(" ");
}

/** "14 Dec 2026" from an ISO 8601 time. */
export function dayWords(iso: string | null): string {
  if (!iso) return "";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso.slice(0, 10) : d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
}

export const REASON_WORDS: Record<VaultReason, string> = {
  deleted: "Deleted in Photos",
  red_x: "Marked with X in Photos",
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
