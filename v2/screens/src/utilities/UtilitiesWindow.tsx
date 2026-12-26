/**
 * The Utilities window (Spec 7, Utilities window; Spec 3, Utilities window and Scheduled jobs).
 * A list down the left in four groups, each with its warning mark, "Scheduled" or "Running 42%";
 * the chosen utility on the right with its description, settings, a preview where it has one,
 * Run now, Schedule…, the run in progress (Pause, Stop) and its last run and result. At the foot
 * of the list, Schedules: the one list of every schedule, and whether the scheduler service runs.
 */
import { useLibraryVersion } from "../state/changes";
import { AlertTriangle, Clock, HardDrive, Play, Wrench } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { call, callAll } from "../api/client";
import type { JobStatus, Schedule, SchedulerStatus, StorageRoot, Utility, UtilityGroup, UtilityKey } from "../api/types";
import { useAskBeforeUndo, useNotices } from "../state/notices";
import { IMPORT_FINAL } from "../import/words";
import { UTILITY_PANES, type Options } from "./panes";
import { ScheduleDialog } from "./ScheduleDialog";
import { ACTIVE_STATES, duration, problemParts, resultWords, scheduleWords, schedulesLine, when, plainUtility } from "./words";
import "./utilities.css";
import { BackToPhotos } from "../components/BackToPhotos";
import { windowOver } from "../state/keyScope";
import { CloseButton } from "../components/CloseButton";
import { BackupWhereWindow, needsBackupFolder } from "../settings/BackupWhere";

const GROUPS: UtilityGroup[] = ["Import", "Archive maintenance", "Dates and places", "Export and backup", "Advanced"];
const POLL_MS = 1000;
type Chosen = UtilityKey | "schedules";

/** The utilities that work on the archive's files: with no archive disk yet they have nothing to work on. */
export const NEEDS_ARCHIVE: UtilityKey[] = [
  "import", "check_archive", "find_similar", "rename_archive_files", "apply_rotations", "rebuild_thumbnails",
  "refresh_filter_albums", "write_to_files", "location_suggestions",
];
/** Utilities that change photos or their files and have no undo: what Undo says instead of taking back an older change. */
export const FINAL: Record<string, string> = {
  apply_rotations: "the turns are drawn into new copies of the photos. Press R on a photo to turn it again.",
  rename_archive_files: "the files have their new names.",
  find_edited_versions: "the edited pictures become the photos' newest versions. The originals are kept in Prior revisions.",
  watched_folders: IMPORT_FINAL,
  purge_audit: "entries taken out of the history are only in the exported file.",
};

/** Utilities the engine has that Spec 7's Utilities list does not show. */
const NOT_LISTED: UtilityKey[] = ["import"];
export const NO_ARCHIVE_WORDS =
  "There is no archive disk yet, so there are no photos for this to work on. Add an archive disk under Settings, Archive and disks, then import photos.";

export function UtilitiesWindow({ selectedIds = [], start, onOpenImportHistory, onOpenImport, onOpenDisks, onShowPhoto, onClose }: {
  selectedIds?: number[];
  start?: UtilityKey;
  onOpenImportHistory: () => void;
  /** Close Utilities and open the Import window (Import's own pane). */
  onOpenImport?: () => void;
  /** Close Utilities and open Settings, Archive and disks (with no archive disk yet). */
  onOpenDisks?: () => void;
  /** Show a photo a run found a problem with (the large view over Photo Review). */
  onShowPhoto?: (photoId: number) => void;
  onClose: () => void;
}) {
  const { fail } = useNotices();
  const [utilities, setUtilities] = useState<Utility[] | null>(null);
  useAskBeforeUndo(); // CC-098: Ctrl+Z asks first here
  const [schedules, setSchedules] = useState<Schedule[]>([]);
  const [jobs, setJobs] = useState<Record<number, JobStatus>>({});
  const [chosen, setChosen] = useState<Chosen | null>(start ?? null);
  const [runs, setRuns] = useState<Partial<Record<UtilityKey, number>>>({});
  /** Whether the library has an archive disk (null until known). */
  const [hasArchive, setHasArchive] = useState<boolean | null>(null);
  const version = useLibraryVersion("settings", "copies", "storage", "photos", "albums", "sources");
  useEffect(() => {
    callAll<"storage/list_storage_roots", StorageRoot>("storage/list_storage_roots", { kind: "archive", page_size: 50 })
      .then((roots) => setHasArchive(roots.length > 0))
      .catch(() => setHasArchive(null));
  }, [version]);
  /** A utility's latest run: the one started here, or the owner's latest job. */
  const jobOf = (u: Utility): JobStatus | null => {
    const id = Math.max(runs[u.utility] ?? -1, u.last_job_id ?? -1);
    return jobs[id] ?? null;
  };

  const load = useCallback(async () => {
    try {
      const [u, s] = await Promise.all([
        call("utilities/list_utilities", { page_size: 1000 }),
        call("utilities/list_schedules", { page_size: 1000 }),
      ]);
      setUtilities(u.items.map(plainUtility));
      setSchedules(s.items);
      setChosen((c) => c ?? u.items.find((x) => !NOT_LISTED.includes(x.utility))?.utility ?? "schedules");
      const ids = u.items.map((x) => x.last_job_id).filter((x): x is number => x != null);
      const got = await Promise.all(ids.map((id) => call("jobs/get_job", { job_id: id }).catch(() => null)));
      setJobs((old) => ({ ...old, ...Object.fromEntries(got.filter((j): j is JobStatus => j != null).map((j) => [j.job_id, j])) }));
    } catch (e) {
      fail(e, "Listing the utilities");
      setUtilities((u) => u ?? []);
    }
  }, [fail]);

  useEffect(() => {
    void load();
  }, [load, version]);

  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !windowOver(null)) {
        e.stopPropagation();
        onClose();
      }
    };
    window.addEventListener("keydown", key, true);
    return () => window.removeEventListener("keydown", key, true);
  }, [onClose]);

  /** Follow the active runs until they end, then read the list again. */
  const active = Object.values(jobs).filter((j) => ACTIVE_STATES.includes(j.state));
  const activeKey = active.map((j) => j.job_id).join(",");
  useEffect(() => {
    if (!activeKey) return;
    const t = setTimeout(async () => {
      const ids = activeKey.split(",").map(Number);
      const got = await Promise.all(ids.map((id) => call("jobs/get_job", { job_id: id }).catch(() => null)));
      const fresh = got.filter((j): j is JobStatus => j != null);
      setJobs((old) => ({ ...old, ...Object.fromEntries(fresh.map((j) => [j.job_id, j])) }));
      if (fresh.some((j) => !ACTIVE_STATES.includes(j.state))) void load();
    }, POLL_MS);
    return () => clearTimeout(t);
  }, [activeKey, jobs, load]);

  const started = (key: UtilityKey, job: JobStatus) => {
    setRuns((r) => ({ ...r, [key]: Math.max(r[key] ?? -1, job.job_id) }));
    setJobs((old) => ({ ...old, [job.job_id]: job }));
    void load();
  };

  const u = utilities?.find((x) => x.utility === chosen) ?? null;
  return (
    <div className="ut-window" role="dialog" aria-label="Utilities" aria-modal="true">
      <header className="ut-head">
        <BackToPhotos onBack={onClose} escHint />
        <strong className="ut-name">
          <Wrench size={15} aria-hidden /> Utilities
        </strong>
        <span className="muted">every tool that runs on the whole archive</span>
        <span className="spacer" />
        <CloseButton onClose={onClose} />
      </header>
      <div className="ut-body">
        <nav className="ut-list" aria-label="Utilities list">
          {utilities === null && <p className="muted ut-pad">Loading…</p>}
          {GROUPS.map((g) => {
            // Spec 7's list: Import is started from the Import window (its overnight schedules still show under Schedules).
            const items = (utilities ?? []).filter((x) => x.group === g && !NOT_LISTED.includes(x.utility));
            if (!items.length) return null;
            return (
              <div key={g} className="ut-group">
                <div className="ut-group-name">{g}</div>
                {items.map((x) => (
                  <button key={x.utility} className={`ut-item${x.utility === chosen ? " on" : ""}`} aria-current={x.utility === chosen} onClick={() => setChosen(x.utility)}>
                    <span>{x.name}</span>
                    <ListMark utility={x} job={jobOf(x)} scheduled={schedules.some((s) => s.utility === x.utility && s.enabled)} />
                  </button>
                ))}
              </div>
            );
          })}
          <div className="ut-group">
            <button className={`ut-item${chosen === "schedules" ? " on" : ""}`} aria-current={chosen === "schedules"} onClick={() => setChosen("schedules")}>
              <span>Schedules</span>
              <span className="ut-mark muted">{schedules.length || ""}</span>
            </button>
            {/* Owners… (26 Dec 2026): whose photos the archive keeps, easy to find here too (it opens over this window). */}
            <button className="ut-item ut-owners" onClick={() => window.dispatchEvent(new CustomEvent("pyphoto:menu", { detail: "settings.people" }))}>
              <span>Owners…</span>
              <span className="ut-mark muted">whose photos</span>
            </button>
          </div>
        </nav>
        <main className="ut-main">
          {chosen === "schedules" ? (
            <SchedulesView schedules={schedules} utilities={utilities ?? []} jobs={jobs} onChanged={load} />
          ) : u ? (
            <UtilityView
              key={u.utility}
              utility={u}
              job={jobOf(u)}
              schedules={schedules.filter((s) => s.utility === u.utility)}
              selectedIds={selectedIds}
              onStarted={(j) => started(u.utility, j)}
              onChanged={load}
              onOpenImportHistory={onOpenImportHistory}
              onOpenImport={onOpenImport}
              onOpenDisks={onOpenDisks}
              noArchive={hasArchive === false && NEEDS_ARCHIVE.includes(u.utility)}
              onShowPhoto={onShowPhoto}
            />
          ) : (
            utilities !== null && <p className="muted ut-pad">Choose a utility on the left.</p>
          )}
        </main>
      </div>
    </div>
  );
}

function ListMark({ utility, job, scheduled }: { utility: Utility; job: JobStatus | null; scheduled: boolean }) {
  if (job && ACTIVE_STATES.includes(job.state)) {
    const pct = job.progress_total ? Math.floor((100 * job.progress_done) / job.progress_total) : null;
    return <span className="ut-mark running">Running{pct != null ? ` ${pct}%` : ""}</span>;
  }
  return (
    <span className="ut-mark">
      {utility.found_problems && (
        <span className="ut-dot" title="The last run found problems" aria-label="The last run found problems" />
      )}
      {scheduled && <span className="muted">Scheduled</span>}
    </span>
  );
}

function UtilityView({ utility, job, schedules, selectedIds, onStarted, onChanged, onOpenImportHistory, onOpenImport, onOpenDisks, noArchive = false, onShowPhoto }: {
  utility: Utility;
  onOpenImport?: () => void;
  onOpenDisks?: () => void;
  /** No archive disk yet, and this utility works on the archive. */
  noArchive?: boolean;
  job: JobStatus | null;
  schedules: Schedule[];
  selectedIds: number[];
  onStarted: (j: JobStatus) => void;
  onChanged: () => void;
  onOpenImportHistory: () => void;
  onShowPhoto?: (photoId: number) => void;
}) {
  const { notify, fail } = useNotices();
  const pane = UTILITY_PANES[utility.utility] ?? {};
  const [options, setOptions] = useState<Options>(pane.defaults ?? {});
  const [scheduling, setScheduling] = useState<Schedule | "new" | null>(null);
  /** No backup folder yet: "Where should your backup go?", then the run starts (CC-077). */
  const [askWhere, setAskWhere] = useState(false);
  const starting = useRef(false);
  const running = job != null && ACTIVE_STATES.includes(job.state);

  /** A window to answer first (Apply rotations' warning), then what Continue does. */
  const [confirming, setConfirming] = useState<(() => void) | null>(null);

  const runNow = async (given?: Options, answered = false) => {
    const opts = given ?? options;
    if (!utility.can_run) return notify(`${utility.name} is a view; there is nothing to run.`);
    if (noArchive) return notify(NO_ARCHIVE_WORDS, "warn", onOpenDisks && { label: "Archive and disks", run: onOpenDisks });
    if (running) return notify(`${utility.name} is already running; its progress is shown below.`);
    const why = pane.check?.(opts);
    if (why) return notify(why);
    if (pane.Confirm && !answered) return setConfirming(() => () => void runNow(opts, true));
    if (starting.current) return;
    starting.current = true;
    try {
      if (given) setOptions(given);
      const id = await call("utilities/start_utility", { utility: utility.utility, options: opts });
      onStarted(await call("jobs/get_job", { job_id: id }));
      notify(`${utility.name} started. You can close this window; its progress also shows at the bottom of Photos.`, "done", undefined, FINAL[utility.utility] ? { final: FINAL[utility.utility] } : undefined);
    } catch (e) {
      if (needsBackupFolder(e)) setAskWhere(true);
      else fail(e, `Starting ${utility.name}`);
    } finally {
      starting.current = false;
    }
  };

  const schedule = (answered = false) => {
    if (!utility.can_run) return notify(`${utility.name} is a view; there is nothing to schedule.`);
    if (noArchive) return notify(NO_ARCHIVE_WORDS, "warn", onOpenDisks && { label: "Archive and disks", run: onOpenDisks });
    const why = pane.check?.(options);
    if (why) return notify(why);
    if (pane.Confirm && !answered) return setConfirming(() => () => schedule(true));
    setScheduling(schedules[0] ?? "new");
  };

  const control = async (fn: "jobs/pause_job" | "jobs/cancel_job" | "jobs/resume_job", doing: string) => {
    if (!job) return;
    try {
      onStarted(await call(fn, { job_id: job.job_id }));
    } catch (e) {
      fail(e, doing);
    }
  };

  const result = resultWords(job);
  const problems = job && job.state !== "running" && !pane.Report ? job.errors.slice(0, 20) : [];
  return (
    <div className="ut-pane">
      <div className="ut-title">
        <div>
          <h2>{utility.name}</h2>
          <Description text={utility.description} />
        </div>
        <div className="row-gap">
          {utility.can_schedule && (
            <button className="btn ut-icon-btn" onClick={() => schedule()}>
              <Clock size={14} aria-hidden /> Schedule…
            </button>
          )}
          {!pane.full && !pane.Report && (
            <button className="btn primary ut-icon-btn" onClick={() => void runNow()}>
              <Play size={14} aria-hidden /> Run now
            </button>
          )}
        </div>
      </div>
      {noArchive && (
        <div className="ut-empty" role="note">
          <strong>No archive disk yet</strong>
          <p>{NO_ARCHIVE_WORDS}</p>
          {onOpenDisks && (
            <button className="btn primary ut-icon-btn" onClick={onOpenDisks}>
              <HardDrive size={14} aria-hidden /> Archive and disks…
            </button>
          )}
        </div>
      )}
      {pane.full ? (
        pane.full({ selectedIds, openImportHistory: onOpenImportHistory, openImport: onOpenImport, runNow: () => void runNow(), job, onChanged })
      ) : pane.Report ? (
        <pane.Report options={options} setOptions={setOptions} selectedIds={selectedIds} job={job} start={(o) => runNow(o)} onShowPhoto={onShowPhoto} />
      ) : (
        <>
          {pane.Settings && <pane.Settings options={options} setOptions={setOptions} selectedIds={selectedIds} />}
          {pane.Preview && <pane.Preview options={options} setOptions={setOptions} selectedIds={selectedIds} />}
        </>
      )}
      {job && (job.state === "running" || job.state === "queued" || job.state === "paused" || job.state === "cancelling") && (
        <section className="ut-running" aria-label="Running">
          <div className="row-gap">
            <strong>{job.state === "paused" ? "Paused" : "Running"}</strong>
            <span className="muted">
              {job.message ?? "Working"}
              {job.progress_total ? `: ${job.progress_done.toLocaleString()} of ${job.progress_total.toLocaleString()}` : ""}
            </span>
            <span className="spacer" />
            {job.state === "paused" ? (
              <button className="btn" onClick={() => void control("jobs/resume_job", "Resuming")}>
                Resume
              </button>
            ) : (
              <button className="btn" onClick={() => void control("jobs/pause_job", "Pausing")}>
                Pause
              </button>
            )}
            <button className="btn" onClick={() => void control("jobs/cancel_job", "Stopping")}>
              Stop
            </button>
          </div>
          <div className="ut-bar" role="progressbar" aria-valuenow={job.progress_done} aria-valuemax={job.progress_total ?? undefined}>
            <div style={{ width: `${job.progress_total ? Math.min(100, (100 * job.progress_done) / job.progress_total) : 5}%` }} />
          </div>
          <p className="muted">You can close this window. It keeps running, and its progress also shows at the bottom of Photos.</p>
        </section>
      )}
      {problems.length > 0 && (
        <section aria-label="Found in the last run">
          <strong>Found in the last run</strong>
          <ul className="ut-problems">
            {problems.map((p, i) => {
              const [where, what] = problemParts(p.reason);
              const id = Number(p.id);
              return (
                <li key={`${p.id}-${i}`}>
                  <AlertTriangle size={15} className="ut-warn" aria-hidden />
                  <span className="ut-problem-text">
                    {where && <span className="mono ut-problem-where">{where}</span>}
                    <span className={where ? "muted" : undefined}>{what}</span>
                  </span>
                  {onShowPhoto && Number.isInteger(id) && id > 0 && (
                    <button className="ut-link" onClick={() => onShowPhoto(id)}>
                      Show the photo
                    </button>
                  )}
                </li>
              );
            })}
          </ul>
        </section>
      )}
      <dl className="ut-facts">
        <dt>Last run</dt>
        <dd>
          {when(utility.last_run)}
          {job && duration(job) ? ` · ${duration(job)}` : ""}
        </dd>
        <dt>Result</dt>
        <dd className={`ut-result ${result.tone}`}>{result.text}</dd>
        <dt>Schedule</dt>
        <dd>
          {utility.can_schedule ? schedulesLine(schedules) : "Only when you run it (never scheduled)"}
          {schedules.length > 1 && <span className="muted"> · all of them under Schedules</span>}
        </dd>
      </dl>
      {confirming && pane.Confirm && (
        <pane.Confirm
          options={options}
          onCancel={() => setConfirming(null)}
          onContinue={() => {
            const go = confirming;
            setConfirming(null);
            go();
          }}
        />
      )}
      {askWhere && <BackupWhereWindow onClose={() => setAskWhere(false)} then={() => void runNow()} />}
      {scheduling && (
        <ScheduleDialog
          utility={utility.utility}
          name={utility.name}
          options={options}
          existing={scheduling === "new" ? null : scheduling}
          onDone={() => {
            setScheduling(null);
            onChanged();
          }}
          onClose={() => setScheduling(null)}
        />
      )}
    </div>
  );
}

/** A utility's description; one that starts with "WARNING:" shows that word as a label (Apply rotations, CC-079). */
function Description({ text }: { text: string }) {
  const m = /^WARNING:\s*(.*)$/s.exec(text);
  if (!m) return <p className="muted">{text}</p>;
  return (
    <p className="ut-desc-warning">
      <strong className="ut-warning-label">WARNING:</strong> {m[1]}
    </p>
  );
}

function SchedulesView({ schedules, utilities, jobs, onChanged }: {
  schedules: Schedule[];
  utilities: Utility[];
  jobs: Record<number, JobStatus>;
  onChanged: () => void;
}) {
  const { notify, fail } = useNotices();
  const [status, setStatus] = useState<SchedulerStatus | null>(null);
  const [editing, setEditing] = useState<Schedule | null>(null);
  const name = (k: UtilityKey) => utilities.find((u) => u.utility === k)?.name ?? k;

  useEffect(() => {
    call("utilities/get_scheduler_status", {})
      .then(setStatus)
      .catch((e) => fail(e, "Asking the scheduler"));
  }, [fail]);

  const toggle = async (s: Schedule) => {
    try {
      await call("utilities/update_schedule", { schedule_id: s.schedule_id, changes: { enabled: !s.enabled } });
      notify(`${name(s.utility)}: schedule turned ${s.enabled ? "off" : "on"}.`, "done");
      onChanged();
    } catch (e) {
      fail(e, "Changing the schedule");
    }
  };

  return (
    <div className="ut-pane">
      <div className="ut-title">
        <div>
          <h2>Schedules</h2>
          <p className="muted">Every scheduled utility, by next run. They run one at a time, even when the app&apos;s window is closed.</p>
        </div>
      </div>
      {status && (
        <p className={status.running ? "ut-result fine" : "ut-result warn"} role="status">
          {status.running
            ? `The scheduler service is running (last seen ${when(status.last_seen)}).`
            : `The scheduler service is not running${status.last_seen ? ` (last seen ${when(status.last_seen)})` : ""}: scheduled utilities wait until it runs. Run now still works.`}
        </p>
      )}
      {schedules.length === 0 ? (
        <p className="muted">Nothing is scheduled. Choose a utility on the left and click Schedule….</p>
      ) : (
        <table className="ut-table">
          <thead>
            <tr>
              <th>Utility</th>
              <th>When</th>
              <th>Next run</th>
              <th>Last run</th>
              <th>Result</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {schedules.map((s) => {
              const r = resultWords(s.last_job_id != null ? (jobs[s.last_job_id] ?? null) : null);
              return (
                <tr key={s.schedule_id}>
                  <td>{name(s.utility)}</td>
                  <td>{scheduleWords(s)}</td>
                  <td>{s.enabled ? when(s.next_run) : "Off"}</td>
                  <td>{when(s.last_run)}</td>
                  <td className={`ut-result ${s.last_state ? r.tone : "plain"}`}>{s.last_job_id != null && jobs[s.last_job_id] ? r.text : (s.last_state ?? "—")}</td>
                  <td className="row-gap">
                    <button className="btn" onClick={() => setEditing(s)}>
                      Change…
                    </button>
                    <button className="btn" onClick={() => void toggle(s)}>
                      {s.enabled ? "Turn off" : "Turn on"}
                    </button>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
      {editing && (
        <ScheduleDialog
          utility={editing.utility}
          name={name(editing.utility)}
          options={editing.options}
          existing={editing}
          onDone={() => {
            setEditing(null);
            onChanged();
          }}
          onClose={() => setEditing(null)}
        />
      )}
    </div>
  );
}
