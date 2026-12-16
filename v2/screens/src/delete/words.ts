/** Plain words shared by Delete marked photos and the delete vault. */
import type { Failure, VaultReason } from "../api/types";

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

/** " 2 could not be: the photo is checked out" or "". */
export function failedWords(failed: Failure[], verb: string): string {
  if (!failed.length) return "";
  return ` ${failed.length.toLocaleString()} could not be ${verb}: ${failed[0].reason}${failed.length > 1 ? " (and others)" : ""}.`;
}

/** Split a list into pieces of `size`. */
export function chunks<T>(list: T[], size: number): T[][] {
  const out: T[][] = [];
  for (let i = 0; i < list.length; i += size) out.push(list.slice(i, i + size));
  return out;
}

export const MAX_BATCH = 10000;
