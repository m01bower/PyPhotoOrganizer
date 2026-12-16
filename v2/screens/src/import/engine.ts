/**
 * The Import window's ways to the engine beyond single calls: the desktop folder picker, waiting
 * for a job to end, and loading photo summaries for thumbnails.
 */
import { useEffect, useState } from "react";
import { call } from "../api/client";
import type { JobState, JobStatus } from "../api/types";
import { photoStore, usePhotoStoreVersion } from "../state/photoStore";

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
