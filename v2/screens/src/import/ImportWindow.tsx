/**
 * The Import window (Spec 7, Import window): four views down the left (New import, Importing,
 * Waiting for approval, Import history) and × at the top right to go back to Photo Review. Below
 * them: Checked-out photos (to check them back in) and "Move over from PyPhotoOrganizer 2.x…" (the
 * migration). It is the top bar's Import tab.
 * It follows the import job by asking the engine every second while one runs (the web layer has
 * no push), and shows how many photos wait for approval.
 */
import { useCallback, useEffect, useState, type ReactNode } from "react";
import { ArrowRightLeft, Clock, Download, HardDrive, List, LogIn, Play, Settings, Wrench, X } from "lucide-react";
import { call } from "../api/client";
import type { Filter, JobStatus, StorageRoot } from "../api/types";
import type { SettingsPage } from "../settings/SettingsWindow";
import { afterImport, POLL_MS, type AfterImport } from "./engine";
import { useNotices } from "../state/notices";
import { History } from "./History";
import { isActive, importProgress } from "./progress";
import { Running, sessionFilter } from "./Running";
import { StartImport } from "./StartImport";
import { Waiting } from "./Waiting";
import { sizeWords } from "./words";
import "./import.css";
import { BackToPhotos } from "../components/BackToPhotos";

export type ImportView = "start" | "running" | "waiting" | "history";

interface Props {
  initial?: ImportView;
  onClose: () => void;
  /** Show these photos in Photo Review (the window closes). */
  onShowPhotos: (filter: Filter, title: string) => void;
  /** Open the Utilities window (the window closes; CC-004 item 30). */
  onOpenUtilities: () => void;
  /** Open the Settings window at a page (the window closes). */
  onOpenSettings?: (page: SettingsPage) => void;
  /** Move over from PyPhotoOrganizer 2.x… (the migration window opens over this one). */
  onOpenMigration?: () => void;
  /** Checked-out photos: check them back in (its window opens over this one). */
  onOpenCheckOuts?: () => void;
}

export function ImportWindow({ initial = "start", onClose, onShowPhotos, onOpenUtilities, onOpenSettings, onOpenMigration, onOpenCheckOuts }: Props) {
  const [view, setView] = useState<ImportView>(initial);
  const [job, setJob] = useState<JobStatus | null>(null);
  const [waiting, setWaiting] = useState<number | null>(null);
  /** The archive disk on this computer: undefined while asking, null when there is none yet. */
  const [archive, setArchive] = useState<StorageRoot | null | undefined>(undefined);
  const [photos, setPhotos] = useState<number | null>(null);
  const [historyPick, setHistoryPick] = useState<string | null>(null);

  const refreshWaiting = useCallback(async () => {
    try {
      const page = await call("archive/list_waiting_imports", { page_size: 200 });
      setWaiting(page.items.reduce((n, w) => n + w.waiting, 0));
    } catch {
      setWaiting(null);
    }
  }, []);

  // The photos in the archive, as Photo Review's All photos counts them.
  const countPhotos = useCallback(async () => {
    try {
      const page = await call("filters/list_tree_nodes", { tree: "library", parent_ref: null, page_size: 50 });
      setPhotos(page.items.find((n) => n.node_ref === "library:all")?.count ?? null);
    } catch {
      setPhotos(null);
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
      .catch(() => setArchive(undefined));
    void countPhotos();
  }, [refreshWaiting, findJob, countPhotos]);

  // While the job runs, ask how far it is every second.
  const running = isActive(job);
  useEffect(() => {
    if (!job || !running) return;
    const timer = setInterval(() => {
      call("jobs/get_job", { job_id: job.job_id })
        .then((s) => {
          setJob(s);
          if (!isActive(s)) {
            void refreshWaiting();
            void countPhotos();
          }
        })
        .catch(() => undefined);
    }, POLL_MS);
    return () => clearInterval(timer);
  }, [job?.job_id, running, refreshWaiting, countPhotos]); // eslint-disable-line react-hooks/exhaustive-deps

  const { notify } = useNotices();
  const started = (s: JobStatus, after: AfterImport) => {
    setJob(s);
    setView("running");
    void afterImport(s.job_id, after, { notify, onShowPhotos: (ids) => onShowPhotos(sessionFilter(ids), "The new photos"), onShowFilter: onShowPhotos });
  };

  const pct = Math.round(importProgress(job).share * 100);
  const runningLabel = !running ? "Last import" : job?.state === "paused" ? "Paused" : job?.state === "interrupted" ? "Interrupted" : "Importing";
  const nav: { key: ImportView; icon: ReactNode; label: string; badge?: string; amber?: boolean }[] = [
    { key: "start", icon: <Download size={15} />, label: "New import" },
    // Last import stays reachable once it has ended, so what it came to can always be read again.
    ...(running || view === "running" || job ? [{ key: "running" as const, icon: <Play size={15} />, label: runningLabel, badge: running ? `${pct}%` : undefined }] : []),
    { key: "waiting", icon: <Clock size={15} />, label: "Waiting for approval", badge: waiting ? waiting.toLocaleString() : undefined, amber: true },
    { key: "history", icon: <List size={15} />, label: "Import history" },
  ];

  return (
    <div className="import-window" role="dialog" aria-label="Import">
      <header className="iw-top">
        <BackToPhotos onBack={onClose} />
        <strong className="iw-head">
          <Download size={15} aria-hidden="true" /> Import
        </strong>
        {archive && (
          <span className="muted">
            {archive.name}
            {photos !== null ? ` · ${photos.toLocaleString()} ${photos === 1 ? "photo" : "photos"} in the archive` : ""}
            {archive.free_bytes !== null ? ` · ${sizeWords(archive.free_bytes)} free` : ""}
          </span>
        )}
        {archive === null && (
          <span className="iw-no-archive">
            <HardDrive size={14} aria-hidden="true" /> No archive disk yet
            {onOpenSettings && (
              <button className="link" onClick={() => onOpenSettings("disks")}>
                Choose where the archive goes
              </button>
            )}
          </span>
        )}
        <span className="spacer" />
        <button className="btn ghost" aria-label="Close the Import window" onClick={onClose}>
          <X size={16} aria-hidden="true" />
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
        {(onOpenCheckOuts || onOpenMigration) && <div className="iw-nav-sep" role="separator" />}
        {onOpenCheckOuts && (
          <button className="iw-nav-item" onClick={onOpenCheckOuts}>
            <span className="iw-icon" aria-hidden="true">
              <LogIn size={15} />
            </span>
            <span className="iw-nav-label">Checked-out photos</span>
          </button>
        )}
        {onOpenMigration && (
          <button className="iw-nav-item" onClick={onOpenMigration}>
            <span className="iw-icon" aria-hidden="true">
              <ArrowRightLeft size={15} />
            </span>
            <span className="iw-nav-label">Move over from PyPhotoOrganizer 2.x…</span>
          </button>
        )}
        <span className="spacer" />
        <div className="iw-utilities">
          Where the archive goes and its disks are in Settings.
          {onOpenSettings && (
            <button className="link" onClick={() => onOpenSettings("disks")}>
              <Settings size={13} aria-hidden="true" /> Archive and disks in Settings
            </button>
          )}
          The folder layout and repair tools are in Utilities.
          <button className="link" onClick={onOpenUtilities}>
            <Wrench size={13} aria-hidden="true" /> Open Utilities
          </button>
        </div>
      </nav>
      <div className="iw-body">
        {view === "start" && (
          <StartImport
            archive={archive ?? null}
            noArchive={archive === null}
            running={running ? job : null}
            onStarted={started}
            onShowRunning={() => setView("running")}
            onOpenDisks={onOpenSettings && (() => onOpenSettings("disks"))}
          />
        )}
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
