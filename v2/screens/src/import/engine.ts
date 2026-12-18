/**
 * The Import window's ways to the engine beyond single calls: the desktop folder picker, waiting
 * for a job to end, and loading photo summaries for thumbnails.
 */
import { useEffect, useState } from "react";
import { ApiCallError, call } from "../api/client";
import type { Filter, ImportFile, ImportSession, JobState, JobStatus, Page } from "../api/types";
import { photoStore, usePhotoStoreVersion } from "../state/photoStore";
import { alreadyFilter, importOutcome, lookedFor } from "./result";

interface DesktopBridge {
  pickFolder?: (options?: { title?: string; defaultPath?: string }) => Promise<string | null>;
}

/** The desktop wrapper's folder picker (v2/desktop preload), or null in a browser. */
export function desktopFolderPicker(): DesktopBridge["pickFolder"] | null {
  const bridge = (window as unknown as { pyphotoDesktop?: DesktopBridge }).pyphotoDesktop;
  return bridge && typeof bridge.pickFolder === "function" ? bridge.pickFolder : null;
}

/** A job that will not move on by itself any more. */
export const ENDED: readonly JobState[] = ["succeeded", "failed", "cancelled", "interrupted", "paused"];

/** How often to ask a running job how far it is (ms). The web layer has no push. */
export const POLL_MS = 1000;

/** Wait for a job to end (or pause), asking every `every` ms. */
export async function waitForJob(jobId: number, every = 500, onTick?: (s: JobStatus) => void): Promise<JobStatus> {
  for (;;) {
    const s = await call("jobs/get_job", { job_id: jobId });
    onTick?.(s);
    if (ENDED.includes(s.state)) return s;
    await new Promise((r) => setTimeout(r, every));
  }
}

/** Failures in a finished job's BatchResult, in plain words. */
export function jobFailures(s: JobStatus): string[] {
  const failed = (s.result?.failed as { id: number; reason: string }[] | undefined) ?? [];
  return [...failed.map((f) => f.reason), ...s.errors.map((e) => e.reason)];
}

const asking = new Set<number>();

/** Load the summaries of these photos into the shared store (for thumbnails); re-renders as they arrive. */
export function usePhotoSummaries(ids: number[]): void {
  usePhotoStoreVersion();
  const key = ids.join(",");
  const [, setTick] = useState(0);
  useEffect(() => {
    const missing = ids.filter((id) => !photoStore.get(id) && !asking.has(id));
    if (!missing.length) return;
    missing.forEach((id) => asking.add(id));
    let live = true;
    void Promise.all(
      missing.map((id) =>
        call("filters/get_photo", { photo_id: id })
          .then((d) => d.summary)
          .catch(() => null)
          .finally(() => asking.delete(id)),
      ),
    ).then((found) => {
      photoStore.put(found.filter((p): p is NonNullable<typeof p> => p !== null));
      if (live) setTick((t) => t + 1);
    });
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
}

/** What to do once an import ends (Start an import, After the import). */
export interface AfterImport {
  /** Group similar photos among the new ones from sources without Review first. */
  findSimilar: boolean;
  /** Show the new photos in Photo Review, as a filter on this import. */
  showPhotos: boolean;
}

interface AfterHooks {
  notify: (text: string, tone?: "info" | "done" | "warn" | "error", action?: { label: string; run: () => void }) => void;
  onShowPhotos: (sessionIds: string[]) => void;
  /** Show any photos (the archive photos an import's files were copies of). */
  onShowFilter?: (filter: Filter, title: string) => void;
}

/**
 * Watch an import until it ends, then do the After the import choices. It runs outside any
 * screen, so it carries on when the Import window is closed: the import itself never waits for it.
 * Every import that ends says what it came to (never silent): new photos, nothing found, or all
 * already in the archive, with a way to show them.
 */
export const afterTiming = { every: 2000 };

export async function afterImport(jobId: number, after: AfterImport, hooks: AfterHooks, every = afterTiming.every): Promise<void> {
  let end: JobStatus;
  try {
    end = await waitForJob(jobId, every);
    while (end.state === "paused") {
      await new Promise((r) => setTimeout(r, every * 5));
      end = await waitForJob(jobId, every);
    }
  } catch {
    return;
  }
  if (end.state === "interrupted") return; // the app asks to carry on when it opens again
  const sessionIds = ((end.result?.session_ids as string[] | undefined) ?? []).filter(Boolean);
  if (!sessionIds.length) {
    if (end.state === "failed") hooks.notify(`The import did not finish: ${jobFailures(end)[0] ?? "it stopped with a problem"}.`, "error");
    return;
  }
  let sessions: ImportSession[] = [];
  try {
    sessions = await Promise.all(sessionIds.map((sid) => call("imports/get_import_session", { session_id: sid })));
  } catch {
    /* the sentence says less, but something is still said */
  }
  const outcome = importOutcome(sessions, end.state, await lookedFor());
  if (end.state === "succeeded" && after.findSimilar && outcome.show === "new") await findSimilarAfter(sessionIds, hooks);
  const inWindow = !!document.querySelector(".import-window");
  if (outcome.show === "new") {
    if (after.showPhotos && !inWindow && end.state === "succeeded") {
      hooks.onShowPhotos(sessionIds);
      hooks.notify(`${outcome.text} They are shown.`, outcome.tone);
    } else hooks.notify(outcome.text, outcome.tone, { label: "Show the new photos", run: () => hooks.onShowPhotos(sessionIds) });
  } else if (outcome.show === "already" && hooks.onShowFilter) {
    const show = hooks.onShowFilter;
    hooks.notify(outcome.text, outcome.tone, {
      label: "Show them",
      run: () =>
        void alreadyFilter(sessionIds).then((f) => (f ? show(f, "Already in your archive") : hooks.notify("Those photos are no longer in the archive.", "info"))),
    });
  } else hooks.notify(outcome.text, outcome.tone);
}

async function findSimilarAfter(sessionIds: string[], hooks: AfterHooks): Promise<void> {
  try {
    const ids: number[] = [];
    for (const sid of sessionIds) {
      const s = await call("imports/get_import_session", { session_id: sid });
      if (s.review_before_archive) continue; // Review first sources had their similar shots grouped for approval
      let cursor: string | null = null;
      do {
        const page: Page<ImportFile> = await call("imports/list_import_files", {
          session_id: sid,
          status: "Archived",
          cursor,
          page_size: 500,
        });
        page.items.forEach((f) => f.is_kept && f.photo_id !== null && ids.push(f.photo_id));
        cursor = page.next_cursor || null;
      } while (cursor && ids.length < 10000);
    }
    if (!ids.length) return;
    await call("similar/start_find_similar", { scope: "photos", photo_ids: ids.slice(0, 10000) });
    hooks.notify("Finding similar photos among the new ones, in the background.", "info");
  } catch (e) {
    hooks.notify(`Similar photos were not looked for after the import: ${e instanceof ApiCallError ? e.plain : String(e)}`, "warn");
  }
}
