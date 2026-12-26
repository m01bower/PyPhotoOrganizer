/**
 * Settings › Backup (CC-030, D-45): a one-way, checked backup of the whole library into one folder
 * on the home server (a mounted share) or a disk. The page shows how the backup stands in the
 * engine's own words (backup.get_backup_status), what is wrong and what to do, the folder, the
 * first backup's estimate, the schedule, the history kept, the whole-backup check and Restore….
 * While a backup, check or restore runs, its job is asked how far it is every two seconds.
 * Nothing here ever copies from the backup to this computer by itself: only "Restore this file
 * from the backup" (one damaged file, checked against its record) and Restore… (into a new,
 * empty folder) do, and only when clicked.
 */
import { useLibraryVersion } from "../state/changes";
import {
  Ban,
  CircleCheck,
  Clock,
  FolderOpen,
  FolderPlus,
  HardDriveDownload,
  Info,
  LoaderCircle,
  RotateCcw,
  ShieldCheck,
  TriangleAlert,
  WifiOff,
} from "lucide-react";
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { ApiCallError, call } from "../api/client";
import type { BackupEstimate, BackupProblem, BackupSettings, BackupSettingsChanges, BackupState, BackupStatus, JobStatus } from "../api/types";
import { chooseFolder, confirmFolder, hasFolderPicker, type Chosen } from "../components/FolderChooser";
import { ENDED } from "../import/engine";
import { BACKUP_FOLDER_OPTIONS } from "./BackupWhere";
import { useNotices } from "../state/notices";
import { offerSettingUndo, Page, plainValue, Radios, Row, SaveOnBlur, Section, SwitchLine, type SettingUndo } from "./parts";
import { BACKUP_POLL_MS, bytesWords, dayWords, durationWords } from "./backupWords";
import { RestorePicker } from "./RestorePicker";
import { BackupWhereWindow } from "./BackupWhere";
import "./backup.css";

const plain = (e: unknown): string => (e instanceof ApiCallError ? e.plain : e instanceof Error ? e.message : String(e));

/** Each state's look: its icon and a short heading above the engine's words. */
export const STATE_LOOK: Record<
  BackupState,
  {
    icon: ReactNode;
    title: string;
    tone: "ok" | "warn" | "bad" | "busy" | "idle";
  }
> = {
  ok: {
    icon: <CircleCheck size={22} aria-hidden />,
    title: "Backed up",
    tone: "ok",
  },
  problem: {
    icon: <TriangleAlert size={22} aria-hidden />,
    title: "Something needs you",
    tone: "warn",
  },
  running: {
    icon: <LoaderCircle size={22} aria-hidden className="bk-spin" />,
    title: "Working",
    tone: "busy",
  },
  unreachable: {
    icon: <WifiOff size={22} aria-hidden />,
    title: "The backup folder cannot be reached",
    tone: "warn",
  },
  not_set_up: {
    icon: <FolderPlus size={22} aria-hidden />,
    title: "Not set up",
    tone: "idle",
  },
  never_run: {
    icon: <Clock size={22} aria-hidden />,
    title: "Ready for the first backup",
    tone: "idle",
  },
  refused: {
    icon: <Ban size={22} aria-hidden />,
    title: "Backups are stopped",
    tone: "bad",
  },
};

/** What a failed Choose… means, in plain words (set_backup_folder's errors). */
export function folderErrorWords(e: unknown): string {
  if (!(e instanceof ApiCallError)) return `That folder cannot be used: ${plain(e)}.`;
  const why = e.message ? e.message.replace(/\.$/, "") : "";
  switch (e.code) {
    case "CONFLICT": {
      const name = typeof e.details.library_name === "string" && e.details.library_name ? ` ("${e.details.library_name}")` : "";
      return `That folder already holds the backup of another library${name}. One backup folder holds one library: choose another folder, or make a new one inside it.`;
    }
    case "EXTERNAL_FAILED":
      return `That folder cannot be reached${why ? `: ${why}` : ""}. If it is on your home server, connect to the server first, then choose it again.`;
    case "PRECONDITION_FAILED":
      return `That folder does not keep files safely${why ? `: ${why}` : ""}. Choose a folder on another share or disk.`;
    case "INVALID_INPUT":
      return `That folder cannot be used${why ? `: ${why}` : ""}.`;
    default:
      return `That folder cannot be used: ${plain(e)}.`;
  }
}

/** The settings' ranges (the engine checks them too), with their names in plain words. */
const LIMITS: Record<Exclude<keyof BackupSettingsChanges, "automatic" | "speed">, [number, number, string]> = {
  every_hours: [1, 168, "Hours between backups"],
  keep_all_days: [0, 365, "Days with every backup kept"],
  keep_daily_days: [0, 3650, "Days with one backup a day"],
  keep_monthly_months: [0, 1200, "Months with one backup a month"],
  deleted_grace_days: [1, 3650, "Days deleted photos stay"],
  full_check_days: [1, 365, "Days between whole-backup checks"],
  remind_after_days: [1, 365, "Days before the reminder"],
};

/** Backup settings in the app's undo history (CC-102): "Hours between backups 12 → 24". */
const BACKUP_UNDO: SettingUndo<BackupSettings> = {
  name: (k) => (k === "automatic" ? "Back up whenever the folder can be reached" : k === "speed" ? "Backup speed" : LIMITS[k as keyof typeof LIMITS]?.[2]),
  words: (k, v) => (k in LIMITS ? String(v) : plainValue(v)),
  restore: (old) => call("backup/set_backup_settings", { changes: old as BackupSettingsChanges }),
};

export function BackupPage() {
  const { notify, fail } = useNotices();
  const [status, setStatus] = useState<BackupStatus | null>(null);
  const [settings, setSettings] = useState<BackupSettings | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [job, setJob] = useState<JobStatus | null>(null);
  const [estimate, setEstimate] = useState<BackupEstimate | "working" | string | null>(null);
  const [restoreOpen, setRestoreOpen] = useState(false);
  /** "Where should your backup go?", opened by Back up now while no folder is chosen (CC-077). */
  const [askWhere, setAskWhere] = useState(false);
  const alive = useRef(true);
  useEffect(() => () => void (alive.current = false), []);

  const load = useCallback(async () => {
    try {
      const [s, st] = await Promise.all([call("backup/get_backup_status", {}), call("backup/get_backup_settings", {})]);
      if (!alive.current) return null;
      setStatus(s);
      setSettings(st);
      setLoadError(null);
      return s;
    } catch (e) {
      if (alive.current) setLoadError(plain(e));
      return null;
    }
  }, []);

  const version = useLibraryVersion("copies", "storage");
  useEffect(() => {
    void load();
  }, [load, version]);

  // The first backup's estimate: once a folder is chosen and nothing has been backed up yet.
  const wantsEstimate = !!status?.folder && !status.first_backup_done && status.state !== "running" && status.state !== "refused";
  useEffect(() => {
    if (!wantsEstimate) return;
    setEstimate("working");
    call("backup/preview_backup", {})
      .then((e) => alive.current && setEstimate(e))
      .catch((e) => alive.current && setEstimate(plain(e)));
  }, [wantsEstimate, status?.folder]);

  // A running backup, check or restore: its progress every two seconds, then the status again.
  const runningId = status?.running_job_id ?? null;
  useEffect(() => {
    if (runningId === null) {
      setJob(null);
      return;
    }
    let stop = false;
    const tick = async () => {
      try {
        const j = await call("jobs/get_job", { job_id: runningId });
        if (stop || !alive.current) return;
        setJob(j);
        if (ENDED.includes(j.state)) {
          stop = true;
          const s = await load();
          if (j.state === "failed")
            notify(`The ${status?.running_kind === "check" ? "check" : "backup"} stopped: ${j.errors[0]?.reason ?? "see the words above"}`, "error");
          else if (s && s.state === "ok") notify(s.words, "done");
        }
      } catch {
        /* the next tick asks again */
      }
    };
    void tick();
    const t = setInterval(() => !stop && void tick(), BACKUP_POLL_MS);
    return () => {
      stop = true;
      clearInterval(t);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [runningId, load]);

  const change = async (changes: BackupSettingsChanges) => {
    for (const [key, value] of Object.entries(changes)) {
      const limit = LIMITS[key as keyof typeof LIMITS];
      if (limit && (!Number.isInteger(value) || (value as number) < limit[0] || (value as number) > limit[1])) {
        notify(`${limit[2]}: type a whole number from ${limit[0]} to ${limit[1]}.`, "warn");
        setSettings((s) => (s ? { ...s } : s)); // put the shown value back
        return;
      }
    }
    try {
      const after = await call("backup/set_backup_settings", { changes });
      if (settings) offerSettingUndo(notify, BACKUP_UNDO, settings, after, (v) => {
        setSettings(v);
        void load();
      });
      setSettings(after);
      void load();
    } catch (e) {
      fail(e, "Saving the backup setting");
    }
  };

  const startNow = async (first: boolean) => {
    try {
      await call("backup/start_backup_now", {});
      notify(
        first
          ? "The first backup started. You can keep working, close the app or take the laptop away: it carries on next time."
          : "Backing up. You can keep working; it runs in the background.",
        "done",
      );
      void load();
    } catch (e) {
      fail(e, "Backing up");
    }
  };

  const backUpNow = async () => {
    if (!status) return;
    if (status.state === "not_set_up") return setAskWhere(true);
    if (status.state === "running")
      return notify("A backup, check or restore is running now; its progress is shown at the top. Back up now again when it has finished.", "warn");
    if (status.state === "refused") return notify("Backups into this folder are stopped; the red box says why and what to do.", "warn");
    if (status.state === "unreachable") {
      // Asked again first (CC-102): the engine opens a drive of this computer that is not open yet, then looks again.
      let fresh: BackupStatus;
      try {
        fresh = await call("backup/get_backup_status", {});
        setStatus(fresh);
      } catch (e) {
        return fail(e, "Looking for the backup folder");
      }
      if (fresh.state === "unreachable")
        return notify(driveWords(fresh) ?? "The backup folder cannot be reached now. Connect to your home network (or the VPN), then click Back up now again.", "warn");
      if (fresh.state !== "ok" && fresh.state !== "never_run" && fresh.state !== "problem") return void load();
      await startNow(!fresh.first_backup_done);
      return;
    }
    if (estimate && typeof estimate === "object" && !estimate.fits)
      notify("The backup folder looks too small; the backup starts anyway and stops cleanly if it fills up.", "warn");
    await startNow(!status.first_backup_done);
  };

  const checkNow = async () => {
    if (!status) return;
    if (status.state === "not_set_up") return notify("Choose a backup folder first: there is nothing to check yet.", "warn");
    if (!status.first_backup_done) return notify("There is nothing to check yet: the first backup has not finished.", "warn");
    if (status.state === "running") return notify("A backup, check or restore is running now. Check again when it has finished.", "warn");
    if (status.state === "unreachable") return notify("The backup folder cannot be reached now. Connect to your home network, then check again.", "warn");
    try {
      await call("backup/start_backup_check", {});
      notify("Checking the whole backup: every file in it is read and compared. It runs in the background.", "done");
      void load();
    } catch (e) {
      fail(e, "Checking the backup");
    }
  };

  const openRestore = () => {
    if (!status) return;
    if (status.state === "not_set_up") return notify("Choose a backup folder first: there is no backup to restore from yet.", "warn");
    if (!status.reachable)
      return notify("The backup folder cannot be reached now. Connect to your home network (or the disk), then click Restore… again.", "warn");
    if (status.state === "running") return notify("A backup, check or restore is running now. Restore when it has finished.", "warn");
    setRestoreOpen(true);
  };

  if (!status || !settings) {
    return (
      <Page title="Backup" note={NOTE}>
        {loadError ? (
          <Row label="The backup cannot be read" note={loadError}>
            <button className="btn" onClick={() => void load()}>
              Try again
            </button>
          </Row>
        ) : (
          <p className="muted">Loading…</p>
        )}
      </Page>
    );
  }

  return (
    <>
      <Page title="Backup" note={NOTE}>
        <StatusBox status={status} job={job} onBackUp={() => void backUpNow()} />
        {status.warnings.length > 0 && (
          <ul className="bk-warnings" aria-label="Notes about the backup folder">
            {status.warnings.map((w) => (
              <li key={w}>
                <Info size={14} aria-hidden /> {w}
              </li>
            ))}
          </ul>
        )}
        {status.refusal && <RefusalBox status={status} onChanged={setStatus} />}
        {status.problems.length > 0 && <Problems status={status} onChanged={() => void load()} />}

        <Section
          title="Backup folder"
          note="One folder on your home server (a shared folder this computer has connected to) or on a disk. The backup goes straight into the folder you choose. If you choose a whole disk, the app makes one folder for it there, PyPhotoOrganizer-Backup."
        >
          <FolderChooser status={status} onChosen={(s) => setStatus(s)} />
        </Section>

        {wantsEstimate && <EstimateBox estimate={estimate} speed={settings.speed} onBackUp={() => void backUpNow()} />}

        <Section
          title="Schedule"
          note="Backups run in the background while the app is open. They pick up where they stopped if the laptop sleeps, leaves home or is shut down."
        >
          <SwitchLine
            on={settings.automatic}
            label="Back up whenever the folder can be reached"
            note="At home (or on the VPN) the backup runs by itself; away from home it waits, and nothing is lost."
            onToggle={() => void change({ automatic: !settings.automatic })}
          />
          <Row label="At most every (hours)" note="The shortest time between two backups.">
            <SaveOnBlur
              type="number"
              label="At most every how many hours"
              value={String(settings.every_hours)}
              onSave={(v) => void change({ every_hours: Number(v) })}
            />
          </Row>
          <span className="st-row-label">Speed</span>
          <Radios
            name="bk-speed"
            label="Speed"
            value={settings.speed}
            onPick={(v) => void change({ speed: v })}
            options={[
              [
                "background",
                <span key="b">
                  Background: <span className="muted">gentle on the computer and the network, so you can keep working</span>
                </span>,
              ],
              [
                "full",
                <span key="f">
                  Full: <span className="muted">as fast as the network and disks allow</span>
                </span>,
              ],
            ]}
          />
        </Section>

        <Section title="Keep history" note="Older backups are thinned out as they age; the newest checked backup is always kept.">
          <Row label="Keep every backup for (days)">
            <SaveOnBlur
              type="number"
              label="Keep every backup for how many days"
              value={String(settings.keep_all_days)}
              onSave={(v) => void change({ keep_all_days: Number(v) })}
            />
          </Row>
          <Row label="Then one a day for (days)">
            <SaveOnBlur
              type="number"
              label="Then one a day for how many days"
              value={String(settings.keep_daily_days)}
              onSave={(v) => void change({ keep_daily_days: Number(v) })}
            />
          </Row>
          <Row label="Then one a month for (months)">
            <SaveOnBlur
              type="number"
              label="Then one a month for how many months"
              value={String(settings.keep_monthly_months)}
              onSave={(v) => void change({ keep_monthly_months: Number(v) })}
            />
          </Row>
          <Row
            label="Deleted photos stay in the backup for (days)"
            note={`Deleted photos stay in the backup for ${settings.deleted_grace_days} ${settings.deleted_grace_days === 1 ? "day" : "days"} after the delete vault is emptied.`}
          >
            <SaveOnBlur
              type="number"
              label="Deleted photos stay in the backup for how many days"
              value={String(settings.deleted_grace_days)}
              onSave={(v) => void change({ deleted_grace_days: Number(v) })}
            />
          </Row>
          <Row label="Remind me after (days)" note="The main window reminds you when the last good backup is older than this.">
            <SaveOnBlur
              type="number"
              label="Remind after how many days without a good backup"
              value={String(settings.remind_after_days)}
              onSave={(v) => void change({ remind_after_days: Number(v) })}
            />
          </Row>
        </Section>

        <Section
          title="Whole-backup check"
          note="Every file in the backup is read and checked against what was saved, so a disk going bad is found early. A bad file is copied again from this computer."
        >
          <Row
            label="Last check"
            note={status.full_check_due ? <span className="bk-due">Due now</span> : status.last_full_check ? "Every file was read and compared" : undefined}
          >
            <span>{status.last_full_check ? dayWords(status.last_full_check) : "Not checked yet"}</span>
            <button className="btn" onClick={() => void checkNow()}>
              <ShieldCheck size={15} aria-hidden /> Check the whole backup now
            </button>
          </Row>
          <Row label="Check every (days)">
            <SaveOnBlur
              type="number"
              label="Check the whole backup every how many days"
              value={String(settings.full_check_days)}
              onSave={(v) => void change({ full_check_days: Number(v) })}
            />
          </Row>
        </Section>

        <Section
          title="Restore"
          note="Bring back the library as it was at one backup, into a new empty folder. The library you are using now is never changed."
        >
          <Row label="Restore the whole library" note="Pick a backup, then an empty folder; every file is checked as it is restored.">
            <button className="btn" onClick={openRestore}>
              <HardDriveDownload size={15} aria-hidden /> Restore…
            </button>
          </Row>
        </Section>
      </Page>
      {/* outside the page's column, so the window covers the whole Settings window */}
      {askWhere && (
        <BackupWhereWindow
          onClose={() => {
            setAskWhere(false);
            void load();
          }}
          then={(s) => {
            setStatus(s);
            void startNow(true);
          }}
        />
      )}
      {restoreOpen && <RestorePicker onClose={() => setRestoreOpen(false)} onStarted={() => void load()} />}
    </>
  );
}

const NOTE =
  "A copy of the whole library, the database and every photo file, in one folder on your home server or a disk. It only goes one way: from this computer to the backup. Every file is read back and checked, and older backups are kept, so a mistake can always be undone.";

/** The engine's words for a backup folder on a drive of this computer that is not open yet (CC-102). */
export function driveWords(status: Pick<BackupStatus, "state" | "words">): string | null {
  if (status.state !== "unreachable" || !status.words.startsWith("The drive '")) return null;
  return status.words.replace(/ (Last backup|No backup yet)[^]*$/, "");
}

function StatusBox({ status, job, onBackUp }: { status: BackupStatus; job: JobStatus | null; onBackUp: () => void }) {
  const look = driveWords(status) ? { ...STATE_LOOK.unreachable, title: "The backup drive is not open yet" } : STATE_LOOK[status.state];
  const total = job?.progress_total ?? null;
  const pct = total ? Math.min(100, Math.round(((job?.progress_done ?? 0) / total) * 100)) : null;
  return (
    <section className={`bk-status bk-${look.tone}`} aria-label="How the backup stands" data-state={status.state}>
      <div className="bk-status-icon">{look.icon}</div>
      <div className="bk-status-words">
        <strong>{look.title}</strong>
        <span className="bk-status-line" role="status">
          {status.state === "refused" && status.refusal
            ? "Nothing was written to the backup folder. The red box below says why, and what you can do."
            : status.words}
        </span>
        {status.state === "running" && (
          <div className="bk-progress">
            <progress max={total ?? 1} value={total ? (job?.progress_done ?? 0) : undefined} aria-label="Progress" />
            <span className="muted">
              {job?.message ?? "Starting…"}
              {total ? (job?.message ? ` · ${pct}%` : ` · ${(job?.progress_done ?? 0).toLocaleString()} of ${total.toLocaleString()} (${pct}%)`) : ""}
            </span>
          </div>
        )}
        {status.first_backup_done && status.state !== "running" && (
          <span className="muted">
            The newest backup holds {status.files.toLocaleString()} {status.files === 1 ? "file" : "files"}, {bytesWords(status.bytes)}.
            {status.last_attempt && status.last_outcome && status.last_outcome !== "checked" && status.last_outcome !== "nothing_new"
              ? ` Last try ${dayWords(status.last_attempt)}: ${OUTCOME[status.last_outcome]}.`
              : ""}
          </span>
        )}
      </div>
      <button className="btn primary" onClick={onBackUp}>
        <RotateCcw size={15} aria-hidden /> Back up now
      </button>
    </section>
  );
}

const OUTCOME: Record<NonNullable<BackupStatus["last_outcome"]>, string> = {
  checked: "checked",
  nothing_new: "nothing new",
  stopped: "stopped cleanly, nothing checked was lost",
  failed: "it failed",
  unreachable: "the folder could not be reached",
  refused: "refused",
};

function RefusalBox({ status, onChanged }: { status: BackupStatus; onChanged: (s: BackupStatus) => void }) {
  const { notify, fail } = useNotices();
  const [asking, setAsking] = useState(false);
  const refusal = status.refusal!;
  const startLine = async () => {
    try {
      onChanged(await call("backup/create_backup_line", {}));
      setAsking(false);
      notify("A separate line of backups was started. Everything already in the backup folder is kept as it was.", "done");
    } catch (e) {
      fail(e, "Starting a separate line of backups");
    }
  };
  return (
    <section className="bk-box bk-refusal" aria-label="Why backups are stopped">
      <Ban size={18} aria-hidden />
      <div className="bk-box-words">
        <strong>{refusal.words}</strong>
        <span>{refusal.what_to_do}</span>
        {refusal.can_start_new_line && !asking && (
          <div>
            <button className="btn" onClick={() => setAsking(true)}>
              Start a separate line of backups
            </button>
          </div>
        )}
        {asking && (
          <div className="bk-confirm" role="group" aria-label="Start a separate line of backups?">
            <p>
              Nothing in the backup folder is changed or removed: every backup already there stays, and can still be restored. From now on this library is
              backed up beside them, as a separate line.
            </p>
            <div className="bk-buttons">
              <button className="btn primary" onClick={() => void startLine()}>
                Start a separate line
              </button>
              <button className="btn" onClick={() => setAsking(false)}>
                Cancel
              </button>
            </div>
          </div>
        )}
      </div>
    </section>
  );
}

function fileName(p: BackupProblem): string {
  return p.relative_path ? p.relative_path.split("/").pop() || p.relative_path : "the file";
}

function Problems({ status, onChanged }: { status: BackupStatus; onChanged: () => void }) {
  const { notify, fail } = useNotices();
  const [busy, setBusy] = useState<string | null>(null);
  const restore = async (p: BackupProblem) => {
    if (p.root_id === null || !p.relative_path) return notify("This problem is not about one file, so there is nothing to restore here.", "warn");
    const key = `${p.root_id}:${p.relative_path}`;
    if (busy) return notify("One file is being restored now; try again when it has finished.", "warn");
    setBusy(key);
    try {
      const r = await call("backup/restore_file_from_backup", {
        root_id: p.root_id,
        relative_path: p.relative_path,
      });
      notify(
        `${fileName(p)} was brought back from the backup and checked.${r.damaged_copy ? ` The damaged file is kept beside it as ${r.damaged_copy.split("/").pop()}.` : ""}`,
        "done",
        undefined,
        { final: "the good copy from the backup is in its place." },
      );
      onChanged();
    } catch (e) {
      fail(e, `Restoring ${fileName(p)}`);
    } finally {
      setBusy(null);
    }
  };
  const more = status.problem_count - status.problems.length;
  return (
    <section className="st-section" aria-label="Problems">
      <h3 className="st-h">{status.problem_count === 1 ? "1 problem" : `${status.problem_count.toLocaleString()} problems`}</h3>
      <ul className="bk-problems">
        {status.problems.map((p, i) => (
          <li key={`${p.kind}:${p.root_id}:${p.relative_path}:${i}`} className={`bk-problem${SERIOUS.has(p.kind) ? " bad" : ""}`}>
            <TriangleAlert size={16} aria-hidden />
            <div className="bk-box-words">
              <strong>{p.words}</strong>
              <span className="muted">{p.what_to_do}</span>
              {p.since && <span className="muted small">Since {dayWords(p.since)}</span>}
            </div>
            {p.can_restore_file && (
              <button className="btn" onClick={() => void restore(p)}>
                <HardDriveDownload size={15} aria-hidden /> {busy === `${p.root_id}:${p.relative_path}` ? "Restoring…" : "Restore this file from the backup"}
              </button>
            )}
          </li>
        ))}
      </ul>
      {more > 0 && <p className="st-note">And {more.toLocaleString()} more like these; fix the ones above first.</p>}
    </section>
  );
}

const SERIOUS = new Set(["damaged_here", "damaged_in_backup", "test_restore_failed", "folder_unsafe", "missing_here"]);

function FolderChooser({ status, onChosen }: { status: BackupStatus; onChosen: (s: BackupStatus) => void }) {
  const chosen = status.folder;
  const { notify } = useNotices();
  const pick = hasFolderPicker();
  const [typed, setTyped] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [sameDisk, setSameDisk] = useState<{ chosen: Chosen; warning: string } | null>(null);
  // Nothing is saved before Yes in "Is this the right folder?" (CC-078); the folder is used as it is.
  const use = async (folder: Chosen | null, sameDiskOk = folder?.warned ?? false) => {
    if (!folder) return;
    setError(null);
    setSameDisk(null);
    setBusy(true);
    try {
      const s = await call("backup/set_backup_place", { location: folder.folder, same_disk_ok: sameDiskOk, make_folder: folder.makeFolder });
      onChosen(s);
      setTyped("");
      notify(chosen === s.folder ? "That is already the backup folder." : `Backups will go to ${s.folder}.`, "done");
    } catch (e) {
      if (e instanceof ApiCallError && e.details.needs === "confirm_same_disk") setSameDisk({ chosen: folder, warning: e.message });
      else setError(folderErrorWords(e));
    } finally {
      setBusy(false);
    }
  };
  const choose = async () => {
    if (busy) return;
    if (!pick) {
      if (!typed.trim()) setError("Type the full path of the folder first, such as /mnt/homeserver/photos-backup or \\\\SERVER\\Backup.");
      else await use(await confirmFolder(typed.trim(), BACKUP_FOLDER_OPTIONS));
      return;
    }
    try {
      await use(await chooseFolder(BACKUP_FOLDER_OPTIONS));
    } catch (e) {
      setError(`The folder picker did not open: ${plain(e)}.`);
    }
  };
  const button = (
    <button className="btn" onClick={() => void choose()}>
      <FolderOpen size={15} aria-hidden /> {busy ? "Checking the folder…" : chosen ? "Choose another…" : "Choose…"}
    </button>
  );
  return (
    <>
      <Row
        label={chosen ? <span className="bk-folder-big">{chosen}</span> : "No folder chosen yet"}
        note={
          chosen
            ? status.reachable
              ? "Can be reached now"
              : "Cannot be reached now: away from home, or the server or disk is off"
            : "Choose where backups go."
        }
      >
        {pick && button}
      </Row>
      {!pick && (
        <div className="bk-chooser">
          <input
            className="input wide"
            aria-label="Backup folder on this computer"
            placeholder="The full path, such as /mnt/homeserver/photos-backup"
            value={typed}
            onChange={(e) => setTyped(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && void choose()}
          />
          {button}
        </div>
      )}
      {sameDisk && (
        <div className="bk-where-warn" role="alert">
          <div className="bk-where-words">
            <strong>Same disk as your photos</strong>
            <span>{sameDisk.warning}</span>
            <span className="bk-folder-big">{sameDisk.chosen.final}</span>
            <div className="bk-buttons">
              <button className="btn bk-where-go" onClick={() => void use(sameDisk.chosen, true)}>
                Use it anyway
              </button>
              <button className="btn primary bk-where-go" onClick={() => void choose()}>
                Choose another place…
              </button>
            </div>
          </div>
        </div>
      )}
      {error && (
        <p className="st-error" role="alert">
          {error}
        </p>
      )}
    </>
  );
}

function EstimateBox({ estimate, speed, onBackUp }: { estimate: BackupEstimate | "working" | string | null; speed: string; onBackUp: () => void }) {
  return (
    <Section title="The first backup" note="It copies everything once; later backups copy only what changed.">
      {estimate === null || estimate === "working" ? (
        <p className="muted">Working out what the first backup copies…</p>
      ) : typeof estimate === "string" ? (
        <p className="st-note">What it copies cannot be worked out now: {estimate}</p>
      ) : (
        <>
          <p className="bk-estimate-words">{estimate.words}</p>
          <dl className="st-facts bk-facts">
            <dt>The library</dt>
            <dd>
              {bytesWords(estimate.bytes_total)} in {estimate.files_total.toLocaleString()} files
            </dd>
            <dt>To copy</dt>
            <dd>
              {bytesWords(estimate.bytes_to_copy)} in {estimate.files_to_copy.toLocaleString()} files
            </dd>
            <dt>Time</dt>
            <dd>
              {estimate.seconds !== null
                ? `${durationWords(estimate.seconds)} at ${speed === "full" ? "full" : "background"} speed`
                : "Known after the first few minutes (the folder's speed is measured then)"}
            </dd>
            <dt>Free space</dt>
            <dd>{estimate.free_bytes !== null ? `${bytesWords(estimate.free_bytes)} free in the backup folder` : "Not known"}</dd>
          </dl>
          {!estimate.fits && (
            <p className="bk-wontfit" role="alert">
              <TriangleAlert size={15} aria-hidden /> It won't fit: {bytesWords(estimate.bytes_to_copy)} must be copied and the backup folder has
              {estimate.free_bytes !== null ? ` only ${bytesWords(estimate.free_bytes)}` : " too little"} free. Free some space there, or choose a bigger
              folder.
            </p>
          )}
          <div>
            <button className="btn primary" onClick={onBackUp}>
              Start the first backup
            </button>
          </div>
        </>
      )}
    </Section>
  );
}
