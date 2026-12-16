/**
 * The Import window (Spec 7, Import window): four views down the left (New import, Importing,
 * Waiting for approval, Import history) and × at the top right to go back to Photo Review.
 * It follows the import job by asking the engine every second while one runs (the web layer has
 * no push), and shows how many photos wait for approval.
 */
import { useCallback, useEffect, useState } from "react";
import { call } from "../api/client";
import type { Filter, JobStatus, StorageRoot } from "../api/types";
import { useNotices } from "../state/notices";
import { POLL_MS } from "./engine";
import { History } from "./History";
import { isActive, importProgress } from "./progress";
import { Running } from "./Running";
import { StartImport } from "./StartImport";
import { Waiting } from "./Waiting";
import { sizeWords } from "./words";
import "./import.css";

export type ImportView = "start" | "running" | "waiting" | "history";

interface Props {
  initial?: ImportView;
  onClose: () => void;
  /** Show these photos in Photo Review (the window closes). */
  onShowPhotos: (filter: Filter, title: string) => void;
}

export function ImportWindow({ initial = "start", onClose, onShowPhotos }: Props) {
  const { notify } = useNotices();
  const [view, setView] = useState<ImportView>(initial);
  const [job, setJob] = useState<JobStatus | null>(null);
  const [waiting, setWaiting] = useState<number | null>(null);
  const [archive, setArchive] = useState<StorageRoot | null>(null);
  const [historyPick, setHistoryPick] = useState<string | null>(null);

  const refreshWaiting = useCallback(async () => {
    try {
      const page = await call("archive/list_waiting_imports", { page_size: 200 });
      setWaiting(page.items.reduce((n, w) => n + w.waiting, 0));
    } catch {
      setWaiting(null);
    }
  }, []);

  // The newest import job, so a running import shows wherever the window was opened from.
  const findJob = useCallback(async () => {
    try {
      const page = await call("jobs/list_jobs", { job_type: "import", page_size: 1 });
      const newest = page.items[0] ?? null;
      setJob((old) => (old && newest && old.job_id > newest.job_id ? old : newest));
    } catch {
      /* the window still works without it */
    }
  }, []);

  useEffect(() => {
    void refreshWaiting();
    void findJob();
    call("storage/list_storage_roots", { kind: "archive", page_size: 50 })
      .then((p) => setArchive(p.items.find((r) => r.located_here && r.status === "active") ?? p.items[0] ?? null))
      .catch(() => setArchive(null));
  }, [refreshWaiting, findJob]);

  // While the job runs, ask how far it is every second.
  const running = isActive(job);
  useEffect(() => {
    if (!job || !running) return;
    const timer = setInterval(() => {
      call("jobs/get_job", { job_id: job.job_id })
        .then((s) => {
          setJob(s);
          if (!isActive(s)) void refreshWaiting();
        })
        .catch(() => undefined);
    }, POLL_MS);
    return () => clearInterval(timer);
  }, [job?.job_id, running, refreshWaiting]); // eslint-disable-line react-hooks/exhaustive-deps

  const started = (s: JobStatus) => {
    setJob(s);
    setView("running");
  };

  const pct = Math.round(importProgress(job).share * 100);
  const nav: { key: ImportView; icon: string; label: string; badge?: string; amber?: boolean }[] = [
    { key: "start", icon: "⤓", label: "New import" },
    ...(running || view === "running"
      ? [{ key: "running" as const, icon: "▷", label: !running ? "Last import" : job?.state === "paused" ? "Paused" : "Importing", badge: running ? `${pct}%` : undefined }]
      : []),
    { key: "waiting", icon: "◷", label: "Waiting for approval", badge: waiting ? waiting.toLocaleString() : undefined, amber: true },
    { key: "history", icon: "☰", label: "Import history" },
  ];

  return (
    <div className="import-window" role="dialog" aria-label="Import">
      <header className="iw-top">
        <strong>⤓ Import</strong>
        {archive && (
          <span className="muted">
            {archive.name}
            {archive.free_bytes !== null ? ` · ${sizeWords(archive.free_bytes)} free` : ""}
          </span>
        )}
        <span className="spacer" />
        <button className="btn ghost" aria-label="Close the Import window" onClick={onClose}>
          ×
        </button>
      </header>
      <nav className="iw-nav" aria-label="Import views">
        {nav.map((n) => (
          <button
            key={n.key}
            className={`iw-nav-item${view === n.key ? " on" : ""}`}
            aria-current={view === n.key ? "page" : undefined}
            onClick={() => setView(n.key)}
          >
            <span className="iw-icon" aria-hidden="true">
              {n.icon}
            </span>
            <span className="iw-nav-label">{n.label}</span>
            {n.badge && <span className={`iw-badge${n.amber ? " amber" : ""}`}>{n.badge}</span>}
          </button>
        ))}
        <span className="spacer" />
        <div className="iw-utilities">
          Archive location, disks, the folder layout and repair tools are in Utilities.
          <button className="link" onClick={() => notify("The Utilities window is not built in the screens yet.")}>
            ✱ Open Utilities
          </button>
        </div>
      </nav>
      <div className="iw-body">
        {view === "start" && <StartImport archive={archive} running={running ? job : null} onStarted={started} onShowRunning={() => setView("running")} />}
        {view === "running" && (
          <Running
            job={job}
            onJob={setJob}
            onNewImport={() => setView("start")}
            onWaiting={() => {
              void refreshWaiting();
              setView("waiting");
            }}
            onHistory={(sid) => {
              setHistoryPick(sid);
              setView("history");
            }}
            onShowPhotos={onShowPhotos}
          />
        )}
        {view === "waiting" && <Waiting onCountChanged={refreshWaiting} onNewImport={() => setView("start")} />}
        {view === "history" && (
          <History
            pick={historyPick}
            onWaiting={() => setView("waiting")}
            onShowPhotos={onShowPhotos}
            onStarted={(s) => setJob(s)}
          />
        )}
      </div>
    </div>
  );
}
