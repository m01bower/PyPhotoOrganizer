/**
 * Plain words for what could not be done in a batch: one reason once, however many photos share it,
 * and the different reasons (up to three, each with how many) when they differ. Never "(and others)".
 */
import type { Failure } from "../api/types";

/** "the photo is checked out", or "the file is missing (3); it is in the vault (2)" when the reasons differ. */
export function reasonsWords(failed: Pick<Failure, "reason">[]): string {
  const counts = new Map<string, number>();
  for (const f of failed) counts.set(f.reason, (counts.get(f.reason) ?? 0) + 1);
  if (counts.size <= 1) return failed[0]?.reason ?? "";
  const shown = [...counts].sort((a, b) => b[1] - a[1]).slice(0, 3).map(([why, n]) => `${why} (${n.toLocaleString()})`);
  const more = counts.size - shown.length;
  return `${shown.join("; ")}${more ? `; and ${more} other reason${more === 1 ? "" : "s"}` : ""}`;
}

/**
 * " Both could not be moved: no room on the disk." — the count of the failures with their reasons.
 * `total` is how many were tried: when every one failed it says "Both" or "All 5".
 */
export function failedWords(failed: Pick<Failure, "reason">[], verb: string, total?: number): string {
  const n = failed.length;
  if (!n) return "";
  const who = total === n && n === 2 ? "Both" : total === n && n > 2 ? `All ${n.toLocaleString()}` : n.toLocaleString();
  return ` ${who} could not be ${verb}: ${reasonsWords(failed)}.`;
}
