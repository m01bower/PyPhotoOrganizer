/**
 * "Look for positions now": runs the Location suggestions utility from the map and Location review
 * themselves (the Utilities window opens behind the map window), follows its run, and says what it
 * found. Used where no photo has a position yet, or no suggestion is waiting.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { call } from "../api/client";
import type { JobStatus } from "../api/types";
import { useNotices } from "../state/notices";

const POLL_MS = 1000;
const ACTIVE = ["queued", "running", "paused", "cancelling"];

/** What a finished Location suggestions run found, in plain words. */
export function foundWords(job: JobStatus): { text: string; tone: "done" | "warn" | "info" } {
  if (job.state !== "succeeded") return { text: `Location suggestions stopped: ${job.errors[0]?.reason ?? job.state}.`, tone: "warn" };
  const n = typeof job.result?.suggested === "number" ? (job.result.suggested as number) : 0;
  if (n > 0) return { text: `Location suggestions found ${n.toLocaleString()} suggested position${n === 1 ? "" : "s"}; they wait in Location review.`, tone: "done" };
  return {
    text: "Location suggestions found no clue to where the photos without a position were taken (no phone track, no photo with a position taken just before or after, no place name in a folder).",
    tone: "info",
  };
}

export function useFindPositions(onFinished?: () => void): { running: boolean; start: () => void } {
  const { notify, fail } = useNotices();
  const [jobId, setJobId] = useState<number | null>(null);
  const done = useRef(onFinished);
  done.current = onFinished;

  useEffect(() => {
    if (jobId === null) return;
    let live = true;
    const t = window.setInterval(() => {
      call("jobs/get_job", { job_id: jobId })
        .then((job) => {
          if (!live || ACTIVE.includes(job.state)) return;
          setJobId(null);
          const w = foundWords(job);
          notify(w.text, w.tone);
          done.current?.();
        })
        .catch((e) => {
          setJobId(null);
          fail(e, "Following Location suggestions");
        });
    }, POLL_MS);
    return () => {
      live = false;
      window.clearInterval(t);
    };
  }, [jobId, notify, fail]);

  const start = useCallback(() => {
    if (jobId !== null) {
      notify("Location suggestions is already looking; it says what it found when it ends.");
      return;
    }
    call("utilities/start_utility", { utility: "location_suggestions", options: {} })
      .then((id) => {
        setJobId(id);
        notify("Looking for positions: Location suggestions is running.", "info");
      })
      .catch((e) => fail(e, "Starting Location suggestions"));
  }, [jobId, notify, fail]);

  return { running: jobId !== null, start };
}
