/**
 * The Find similar photos utility (Spec 7, Utilities window › Archive maintenance; Spec 3, Similar
 * photos › Utility): its settings, Run now over the whole archive, a date range or the selected
 * photos, and the run's progress and result. It first makes any missing look-alike fingerprints
 * (perceptual hashes), then groups shots taken within the time window.
 *
 * For L2: the Utilities window shows this as the right-hand pane of "find_similar". It needs only
 * the selected photo IDs from Photo Review (may be empty). Schedules are L2's own.
 */
import { useEffect, useRef, useState } from "react";
import { call } from "../api/client";
import type { JobStatus, SimilarSettings } from "../api/types";
import { useNotices } from "../state/notices";
import "./similar.css";

type Scope = "archive" | "date_range" | "photos";
const WINDOWS: { value: 2 | 10 | 60; words: string }[] = [
  { value: 2, words: "2 seconds" },
  { value: 10, words: "10 seconds (standard)" },
  { value: 60, words: "1 minute" },
];
const POLL_MS = 1000;

export function FindSimilarUtility({ selectedIds = [] }: { selectedIds?: number[] }) {
  const { notify, fail } = useNotices();
  const [settings, setSettings] = useState<SimilarSettings | null>(null);
  const [scope, setScope] = useState<Scope>("archive");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [job, setJob] = useState<JobStatus | null>(null);
  const [threshold, setThreshold] = useState("");
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    call("similar/get_similar_settings", {})
      .then((s) => {
        setSettings(s);
        setThreshold(String(s.threshold_bits));
      })
      .catch((e) => fail(e, "Reading the similar-photo settings"));
    return () => {
      if (timer.current) clearTimeout(timer.current);
    };
  }, [fail]);

  const change = async (c: Partial<SimilarSettings>) => {
    try {
      setSettings(await call("similar/update_similar_settings", { changes: c }));
    } catch (e) {
      fail(e, "Saving the setting");
    }
  };

  const poll = (id: number) => {
    call("jobs/get_job", { job_id: id })
      .then((j) => {
        setJob(j);
        if (j.state === "queued" || j.state === "running") timer.current = setTimeout(() => poll(id), POLL_MS);
      })
      .catch((e) => fail(e, "Following the run"));
  };

  const run = async () => {
    if (job && (job.state === "queued" || job.state === "running")) {
      notify("Find similar photos is already running; its progress is shown below.");
      return;
    }
    if (scope === "date_range" && (!from || !to)) {
      notify("Choose both dates of the range first.");
      return;
    }
    if (scope === "photos" && !selectedIds.length) {
      notify("Select some photos in Photo Review first, or choose the whole archive.");
      return;
    }
    try {
      const id = await call("similar/start_find_similar", {
        scope,
        date_from: scope === "date_range" ? from : null,
        date_to: scope === "date_range" ? to : null,
        photo_ids: scope === "photos" ? selectedIds.slice(0, 10_000) : null,
      });
      poll(id);
    } catch (e) {
      fail(e, "Starting Find similar photos");
    }
  };

  const result = job?.result as { hashes_made?: number; groups_found?: number } | null | undefined;
  return (
    <div className="utility-pane find-similar">
      <h2>Find similar photos</h2>
      <p className="muted">
        Groups bursts and near-copies into stacks you can compare and cull. Photos without a look-alike fingerprint get one first. Nothing is
        merged or deleted: you decide each stack yourself.
      </p>
      <fieldset className="util-group">
        <legend>Look at</legend>
        <label className="check-line">
          <input type="radio" name="fs-scope" checked={scope === "archive"} onChange={() => setScope("archive")} /> The whole archive
        </label>
        <label className="check-line">
          <input type="radio" name="fs-scope" checked={scope === "date_range"} onChange={() => setScope("date_range")} /> Photos taken from{" "}
          <input className="input" type="date" aria-label="From" value={from} onChange={(e) => (setFrom(e.target.value), setScope("date_range"))} onFocus={() => setScope("date_range")} /> to{" "}
          <input className="input" type="date" aria-label="To" value={to} onChange={(e) => (setTo(e.target.value), setScope("date_range"))} onFocus={() => setScope("date_range")} />
        </label>
        <label className="check-line">
          <input type="radio" name="fs-scope" checked={scope === "photos"} onChange={() => setScope("photos")} /> The {selectedIds.length} selected photo
          {selectedIds.length === 1 ? "" : "s"}
        </label>
      </fieldset>
      {settings && (
        <fieldset className="util-group">
          <legend>Settings</legend>
          <label className="check-line">
            <input type="checkbox" checked={settings.on_import} onChange={(e) => void change({ on_import: e.target.checked })} /> Find similar photos after
            import
          </label>
          <label className="check-line">
            Shots taken within{" "}
            <select className="input" value={settings.time_window_seconds} onChange={(e) => void change({ time_window_seconds: Number(e.target.value) as 2 | 10 | 60 })}>
              {WINDOWS.map((w) => (
                <option key={w.value} value={w.value}>
                  {w.words}
                </option>
              ))}
            </select>
          </label>
          <label className="check-line">
            How alike: at most{" "}
            <input
              className="input narrow"
              type="number"
              min={0}
              max={64}
              aria-label="Most bits that may differ"
              value={threshold}
              onChange={(e) => setThreshold(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()}
              onBlur={() => {
                const n = Number(threshold);
                if (threshold !== "" && Number.isInteger(n) && n >= 0 && n <= 64) {
                  if (n !== settings.threshold_bits) void change({ threshold_bits: n });
                } else {
                  notify("Choose a number from 0 (identical) to 64.");
                  setThreshold(String(settings.threshold_bits));
                }
              }}
            />{" "}
            of 64 fingerprint bits differ <span className="muted">(10 is standard; lower finds only closer copies)</span>
          </label>
        </fieldset>
      )}
      <div className="row-gap">
        <button className="btn primary" onClick={() => void run()}>
          Run now
        </button>
        {job && (
          <span className="muted" role="status">
            {job.state === "running" || job.state === "queued"
              ? `${job.message ?? "Working"}${job.progress_total ? ` (${job.progress_done} of ${job.progress_total})` : ""}`
              : job.state === "succeeded"
                ? `Done: ${result?.hashes_made ?? 0} fingerprints made, ${result?.groups_found ?? 0} stacks found or grown.`
                : `Stopped: ${job.state}.`}
          </span>
        )}
      </div>
    </div>
  );
}
