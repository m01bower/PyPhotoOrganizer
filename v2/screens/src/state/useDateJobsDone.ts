/**
 * Background jobs that change dates (the start-up rescore under new date rules, a time shift): when one
 * finishes, every count and list of dates to check is fetched again, so the sidebar, the grid and Needs
 * review never show counts from before the job (CC-068).
 */
import { useEffect, useRef } from "react";
import { call } from "../api/client";

export const DATE_JOB_TYPES = ["rescore", "time_shift"] as const;
const BUSY = new Set(["queued", "running", "paused", "cancelling"]);
/** How often to look: often while a date job runs, rarely otherwise. */
export const LOOK_BUSY_MS = 2000;
export const LOOK_IDLE_MS = 15000;

export function useDateJobsDone(onDone: () => void): void {
  const done = useRef(onDone);
  done.current = onDone;
  useEffect(() => {
    let live = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let busy = new Set<number>();
    const look = async () => {
      let wait = LOOK_IDLE_MS;
      try {
        const pages = await Promise.all(DATE_JOB_TYPES.map((job_type) => call("jobs/list_jobs", { job_type, page_size: 5 })));
        if (!live) return;
        const running = new Set(pages.flatMap((p) => p.items).filter((j) => BUSY.has(j.state)).map((j) => j.job_id));
        const finished = [...busy].some((id) => !running.has(id));
        busy = running;
        if (finished) done.current();
        if (running.size) wait = LOOK_BUSY_MS;
      } catch {
        /* the engine is busy or gone: look again later */
      }
      if (live) timer = setTimeout(() => void look(), wait);
    };
    void look();
    return () => {
      live = false;
      if (timer) clearTimeout(timer);
    };
  }, []);
}
