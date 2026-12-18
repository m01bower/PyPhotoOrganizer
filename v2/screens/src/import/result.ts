/**
 * What an import came to, in one plain sentence: never silent. Used by the Running view once the
 * import has ended, by the notice that follows every import, and by Just imported when it is empty.
 * - "No photos found in Scans. Looked for .jpg, .heic, .png and 9 more."
 * - "37 photos found; all 37 are already in your archive. Nothing new to import."
 * - "12 new photos imported, 25 already in your archive, 3 skipped (too small to be photos)."
 */
import { call } from "../api/client";
import { makeFilter } from "../api/filters";
import type { Filter, ImportFile, ImportSession, ImportTotals, JobState, Page } from "../api/types";
import { plural } from "./words";

export interface ImportOutcome {
  text: string;
  tone: "done" | "info" | "warn" | "error";
  /** What "Show them" shows: the new photos, or the archive photos the files were copies of. */
  show: "new" | "already" | null;
}

const ZERO: ImportTotals = {
  found: 0, added: 0, waiting: 0, already_in_archive: 0, copies_in_import: 0, similar_shots: 0, looks_like_archived: 0,
  filtered: 0, skipped: 0, unpaired: 0, failed: 0, rejected: 0, favourites_found: 0, dates_to_check: 0,
  iphone_edited_copies: 0, iphone_edits_updated: 0, iphone_edits_to_check: 0,
};

function sum(sessions: ImportSession[]): ImportTotals {
  const t = { ...ZERO };
  for (const s of sessions) for (const k of Object.keys(t) as (keyof ImportTotals)[]) t[k] += s.totals[k];
  return t;
}

/** ".jpg, .heic, .png and 9 more" */
export function endingsWords(endings: string[] | null | undefined): string {
  if (!endings?.length) return "photos and videos";
  const shown = endings.slice(0, 5).join(", ");
  return endings.length > 5 ? `${shown} and ${endings.length - 5} more` : endings.length > 1 ? shown.replace(/, ([^,]*)$/, " and $1") : shown;
}

function names(sessions: ImportSession[]): string {
  const list = [...new Set(sessions.map((s) => s.source_name).filter(Boolean))];
  return list.length ? list.join(" and ") : "the folder";
}

/** "25 already in your archive", "3 skipped (too small to be photos)" and so on: what did not come in. */
function otherParts(t: ImportTotals): string[] {
  const others: string[] = [];
  if (t.already_in_archive) others.push(`${t.already_in_archive.toLocaleString()} already in your archive`);
  if (t.copies_in_import) others.push(`${t.copies_in_import.toLocaleString()} found twice in this import`);
  if (t.filtered) others.push(`${t.filtered.toLocaleString()} skipped (too small to be photos)`);
  if (t.skipped + t.unpaired) others.push(`${(t.skipped + t.unpaired).toLocaleString()} skipped (not photos or videos)`);
  if (t.failed) others.push(`${t.failed.toLocaleString()} could not be read`);
  return others;
}

/**
 * Which originals note an import shows (Running and Import history, Copy imports).
 * - "safe": the green "Safe to delete the originals". The import found at least one photo or video, and the
 *   engine says every file has a checked copy (safe_to_delete_originals: the import finished, nothing failed,
 *   no file is still without a copy in the archive or in staging).
 * - "nothing": an import that ended having found no photo or video has no originals to delete, so neither note
 *   shows (the engine's "every file has a copy" is true of no files at all).
 * - "not_yet": anything else, the amber "Don't delete the originals yet".
 */
export function originalsNote(sessions: ImportSession[]): "safe" | "not_yet" | "nothing" {
  const t = sum(sessions);
  const media = t.found - t.skipped - t.unpaired;
  const ended = sessions.length > 0 && sessions.every((s) => ENDED.includes(s.state));
  if (media <= 0) return ended ? "nothing" : "not_yet";
  return sessions.every((s) => s.safe_to_delete_originals) ? "safe" : "not_yet";
}

const ENDED: ImportSession["state"][] = ["finished", "waiting_for_approval", "cancelled", "failed"];

/**
 * What the import did with edits made on an iPhone (CC-058): "Updated iPhone edits on 3 photos already in your
 * archive. 2 iPhone edited copies, used for the edits." Empty when there were none.
 */
export function iphoneWords(t: ImportTotals): string {
  const parts: string[] = [];
  if (t.iphone_edits_updated) parts.push(`Updated iPhone edits on ${plural(t.iphone_edits_updated, "photo")} already in your archive.`);
  if (t.iphone_edits_to_check) {
    parts.push(`${plural(t.iphone_edits_to_check, "photo")} edited both on the iPhone and here: ${t.iphone_edits_to_check === 1 ? "it waits" : "they wait"} for your choice in Needs review.`);
  }
  if (t.iphone_edited_copies) {
    parts.push(`${t.iphone_edited_copies.toLocaleString()} iPhone edited ${t.iphone_edited_copies === 1 ? "copy" : "copies"}, used for the edits.`);
  }
  return parts.join(" ");
}

/** The sentence for an import that ended (state succeeded, cancelled or failed). */
export function importOutcome(sessions: ImportSession[], state: JobState, endings: string[] | null): ImportOutcome {
  const out = outcomeOf(sessions, state, endings);
  const iphone = iphoneWords(sum(sessions));
  return iphone ? { ...out, text: `${out.text} ${iphone}` } : out;
}

function outcomeOf(sessions: ImportSession[], state: JobState, endings: string[] | null): ImportOutcome {
  const t = sum(sessions);
  const from = names(sessions);
  const media = t.found - t.skipped - t.unpaired;
  const brought = t.added + t.waiting;
  const others = otherParts(t);

  if (state === "cancelled") {
    const kept = brought ? `${plural(brought, "new photo")} came in before it stopped` : "Nothing new came in before it stopped";
    return {
      text: `Import stopped. ${kept}${others.length ? `; ${others.join(", ")}` : ""}. Files it had not reached are found again by the next import.`,
      tone: "warn",
      show: brought ? "new" : null,
    };
  }
  const failed = state === "failed" ? "The import did not finish. " : "";
  if (t.found === 0) {
    return { text: `${failed}No photos found in ${from}. Looked for ${endingsWords(endings)}, in sub-folders too unless they are skipped.`, tone: "warn", show: null };
  }
  if (media <= 0) {
    return {
      text: `${failed}No photos found in ${from}: ${plural(t.found, "file")} there ${t.found === 1 ? "is" : "are"} not photos or videos. Looked for ${endingsWords(endings)}.`,
      tone: "warn",
      show: null,
    };
  }
  if (!brought) {
    if (t.already_in_archive && t.already_in_archive + t.copies_in_import === media && !t.failed) {
      const all = media === 1 ? "it is" : `all ${media.toLocaleString()} are`;
      return { text: `${failed}${plural(media, "photo")} found in ${from}; ${all} already in your archive. Nothing new to import.`, tone: "info", show: "already" };
    }
    return {
      text: `${failed}Nothing new imported from ${from}: ${plural(media, "photo")} found${others.length ? `, ${others.join(", ")}` : ", none of them new"}.`,
      tone: failed || t.failed ? "warn" : "info",
      show: t.already_in_archive ? "already" : null,
    };
  }
  const first = t.added ? `${plural(t.added, "new photo")} imported` : `${plural(t.waiting, "new photo")} waiting for your approval`;
  const waiting = t.added && t.waiting ? [`${t.waiting.toLocaleString()} waiting for your approval`] : [];
  return {
    text: `${failed}${[first, ...waiting, ...others].join(", ")}.`,
    tone: failed || t.failed ? "warn" : "done",
    show: "new",
  };
}

/** The archive photos that files of these imports were copies of ("Show them"). */
export async function alreadyFilter(sessionIds: string[]): Promise<Filter | null> {
  const ids = new Set<number>();
  for (const sid of sessionIds) {
    let cursor: string | null = null;
    do {
      const page: Page<ImportFile> = await call("imports/list_import_files", { session_id: sid, status: "NotKept", cursor, page_size: 500 });
      page.items.forEach((f) => f.already_in_archive && f.photo_id !== null && ids.add(f.photo_id));
      cursor = page.next_cursor || null;
    } while (cursor && ids.size < 10000);
  }
  if (!ids.size) return null;
  return makeFilter([{ type: "rule", kind: "photo_ids", photo_ids: [...ids] }]);
}

/** The file endings the import looks for (null when they cannot be read). */
export async function lookedFor(): Promise<string[] | null> {
  try {
    return (await call("imports/get_import_settings", {})).file_endings;
  } catch {
    return null;
  }
}

/** Why Just imported is empty, from the newest import's sessions (newest first in `sessions`). */
export function justImportedWords(sessions: ImportSession[], endings: string[] | null): string {
  if (!sessions.length) return "No import yet: photos you import show here.";
  const last = sessions.filter((s) => s.job_id === sessions[0].job_id);
  const t = sum(last);
  const from = names(last);
  if (t.added + t.waiting > 0) return "The photos of your recent imports are no longer here: they were deleted, or are hidden by a filter.";
  const media = t.found - t.skipped - t.unpaired;
  let why: string;
  if (last.some((s) => s.state === "cancelled")) {
    const parts = otherParts(t);
    return `Your last import, from ${from}, was stopped before any new photo came in${parts.length ? ` (${parts.join(", ")})` : ""}.`;
  }
  if (t.found === 0) why = `no photos were found in ${from} (looked for ${endingsWords(endings)})`;
  else if (media <= 0) why = `the ${plural(t.found, "file")} in ${from} ${t.found === 1 ? "is" : "are"} not photos or videos`;
  else if (t.already_in_archive && t.already_in_archive + t.copies_in_import === media)
    why = `${media === 1 ? "the 1 photo it found was" : `the ${media.toLocaleString()} photos it found were all`} already in the archive`;
  else {
    const parts = otherParts(t);
    why = `of the ${plural(media, "photo")} it found in ${from}, ${parts.length ? parts.join(", ") : "none was new"}`;
  }
  return `Your last import added no new photos: ${why}.`;
}
