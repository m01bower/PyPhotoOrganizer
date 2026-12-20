/**
 * Restore… (Settings › Backup): pick one backup (backup.list_backup_snapshots, newest first), an
 * empty new folder, and start (backup.start_restore). The restore's job is asked how far it is
 * every two seconds; at the end its proof (RestoreCheck) is shown: the database opens and passes
 * its integrity check, the counts match, every file is the same as in the backup, and any file names this
 * disk could not hold as they were. The library in use is never touched.
 */
import { Check, CircleCheck, FolderOpen, TriangleAlert, X } from "lucide-react";
import { useEffect, useState } from "react";
import { ApiCallError, call } from "../api/client";
import type { BackupSnapshot, JobStatus } from "../api/types";
import { Modal } from "../components/Dialogs";
import { ENDED } from "../import/engine";
import { chooseFolderPath, hasFolderPicker } from "../components/FolderChooser";
import { BACKUP_POLL_MS, bytesWords, dayWords, lineWords } from "./backupWords";

const plain = (e: unknown): string => (e instanceof ApiCallError ? e.plain : e instanceof Error ? e.message : String(e));

interface RestoreProof {
  folder?: string;
  database?: string;
  files_restored?: number;
  files_failed?: number;
  renamed?: { from: string; to: string }[];
  integrity?: boolean;
  counts_match?: boolean;
  hashes_match?: boolean;
  photos?: number;
  albums?: number;
  words?: string;
}

export function RestorePicker({ onClose, onStarted }: { onClose: () => void; onStarted: () => void }) {
  const pick = hasFolderPicker();
  const [snapshots, setSnapshots] = useState<BackupSnapshot[] | null>(null);
  const [listError, setListError] = useState<string | null>(null);
  const [chosen, setChosen] = useState<string | null>(null);
  const [folder, setFolder] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [jobId, setJobId] = useState<number | null>(null);
  const [job, setJob] = useState<JobStatus | null>(null);

  useEffect(() => {
    call("backup/list_backup_snapshots", { page_size: 200 })
      .then((p) => {
        setSnapshots(p.items);
        setChosen(p.items.find((s) => s.latest)?.snapshot_id ?? p.items[0]?.snapshot_id ?? null);
      })
      .catch((e) => setListError(plain(e)));
  }, []);

  useEffect(() => {
    if (jobId === null) return;
    let stop = false;
    const tick = async () => {
      try {
        const j = await call("jobs/get_job", { job_id: jobId });
        if (stop) return;
        setJob(j);
        if (ENDED.includes(j.state)) {
          stop = true;
          onStarted();
        }
      } catch {
        /* asked again at the next tick */
      }
    };
    void tick();
    const t = setInterval(() => !stop && void tick(), BACKUP_POLL_MS);
    return () => {
      stop = true;
      clearInterval(t);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [jobId]);

  const chooseFolder = async () => {
    if (!pick) return;
    try {
      const f = await chooseFolderPath({ lead: "The restore will go into this folder:", title: "Choose an empty folder to restore into" });
      if (f) setFolder(f);
    } catch (e) {
      setError(`The folder picker did not open: ${plain(e)}.`);
    }
  };

  const start = async () => {
    setError(null);
    if (jobId !== null && job && !ENDED.includes(job.state)) return setError("The restore is running; its progress is shown below.");
    if (!chosen) return setError("Pick a backup from the list first.");
    if (!folder.trim()) return setError("Choose an empty folder to restore into first. A restore never writes into a folder that has anything in it.");
    try {
      const id = await call("backup/start_restore", {
        snapshot_id: chosen,
        location: folder.trim(),
      });
      setJob(null);
      setJobId(id);
      onStarted();
    } catch (e) {
      const why = e instanceof ApiCallError ? e.message.replace(/\.$/, "") : plain(e);
      setError(
        e instanceof ApiCallError && e.code === "INVALID_INPUT"
          ? `That folder cannot be used: ${why}.`
          : e instanceof ApiCallError && e.code === "CONFLICT"
            ? `A backup or check is running now (${why}). Restore when it has finished.`
            : `The restore did not start: ${why}.`,
      );
    }
  };

  const proof = (job?.state === "succeeded" ? job.result : null) as RestoreProof | null;
  const running = jobId !== null && (!job || !ENDED.includes(job.state));

  return (
    <Modal
      title="Restore from the backup"
      onClose={onClose}
      className="bk-restore"
      foot={
        <>
          <span className="muted">The library you are using now is not changed.</span>
          <span className="spacer" />
          <button className="btn" onClick={onClose}>
            {proof ? "Close" : "Cancel"}
          </button>
          {!proof && (
            <button className="btn primary" onClick={() => void start()}>
              Restore into this folder
            </button>
          )}
        </>
      }
    >
      <p className="st-note">1. Pick the backup to bring back. Every backup listed was read back and checked when it was made.</p>
      {listError ? (
        <p className="st-error" role="alert">
          The backups cannot be listed: {listError}
        </p>
      ) : snapshots === null ? (
        <p className="muted">Reading the backup folder…</p>
      ) : !snapshots.length ? (
        <p className="muted">There is no checked backup yet. When the first backup has finished, it can be restored here.</p>
      ) : (
        <div className="bk-snapshots" role="radiogroup" aria-label="Backups">
          <table className="table">
            <thead>
              <tr>
                <th />
                <th>Made</th>
                <th>Files</th>
                <th>Size</th>
                <th>Checks</th>
                <th>Line</th>
              </tr>
            </thead>
            <tbody>
              {snapshots.map((s) => (
                <tr key={s.snapshot_id} className={`st-row${chosen === s.snapshot_id ? " on" : ""}`} onClick={() => setChosen(s.snapshot_id)}>
                  <td>
                    <input
                      type="radio"
                      name="bk-snapshot"
                      aria-label={`Backup made ${dayWords(s.made)}`}
                      checked={chosen === s.snapshot_id}
                      onChange={() => setChosen(s.snapshot_id)}
                    />
                  </td>
                  <td>{dayWords(s.made)}</td>
                  <td>
                    {s.files.toLocaleString()}
                    {s.not_stored > 0 && <span className="muted"> ({s.not_stored.toLocaleString()} not in it)</span>}
                  </td>
                  <td>{bytesWords(s.bytes)}</td>
                  <td className="bk-badges">
                    {s.latest && <span className="bk-badge latest">Latest</span>}
                    {s.checked && (
                      <span className="bk-badge">
                        <Check size={12} aria-hidden /> Checked
                      </span>
                    )}
                    {s.full_check && (
                      <span className="bk-badge">
                        <Check size={12} aria-hidden /> Whole check passed
                      </span>
                    )}
                  </td>
                  <td className="muted">{lineWords(s.line)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <p className="st-note">2. Choose an empty new folder. The restored library (its database and every photo file) goes there.</p>
      <div className="st-place">
        <input
          className="input wide"
          aria-label="Empty folder to restore into"
          placeholder="The full path of an empty folder, such as /home/me/Restored photos"
          value={folder}
          onChange={(e) => setFolder(e.target.value)}
        />
        {pick && (
          <button className="btn" onClick={() => void chooseFolder()}>
            <FolderOpen size={15} aria-hidden /> Choose…
          </button>
        )}
      </div>
      {error && (
        <p className="st-error" role="alert">
          {error}
        </p>
      )}
      {jobId !== null && !proof && (
        <div className="bk-progress" aria-label="Restore progress">
          {job?.state === "failed" || job?.state === "cancelled" || job?.state === "interrupted" ? (
            <p className="st-error" role="alert">
              The restore stopped: {job.errors[0]?.reason ?? job.message ?? "see the engine's log"}. The library in use was not changed; restore again into a
              new empty folder.
            </p>
          ) : (
            <>
              <progress max={job?.progress_total ?? 1} value={job?.progress_total ? job.progress_done : undefined} />
              <span className="muted">
                {job?.message ?? "Starting…"}
                {job?.progress_total ? ` · ${job.progress_done.toLocaleString()} of ${job.progress_total.toLocaleString()}` : ""}
              </span>
            </>
          )}
        </div>
      )}
      {running && <p className="muted small">You can close this window: the restore carries on, and its progress shows on the Backup page.</p>}
      {proof && <RestoreResult proof={proof} />}
    </Modal>
  );
}

function Tick({ ok, children }: { ok: boolean | undefined; children: string }) {
  return (
    <li className={ok ? "ok" : "bad"}>
      {ok ? <CircleCheck size={15} aria-label="yes" /> : <X size={15} aria-label="no" />} {children}
    </li>
  );
}

function RestoreResult({ proof }: { proof: RestoreProof }) {
  const all = proof.integrity && proof.counts_match && proof.hashes_match && !proof.files_failed;
  return (
    <section className={`bk-proof${all ? " ok" : " bad"}`} aria-label="Restore check">
      <strong>
        {all ? <CircleCheck size={16} aria-hidden /> : <TriangleAlert size={16} aria-hidden />}{" "}
        {proof.words ?? (all ? "Restored and checked." : "Restored, with problems.")}
      </strong>
      <ul className="bk-ticks">
        <Tick ok={proof.integrity}>The database opens and passes its integrity check</Tick>
        <Tick
          ok={proof.counts_match}
        >{`Photo and album counts match the backup (${(proof.photos ?? 0).toLocaleString()} photos, ${(proof.albums ?? 0).toLocaleString()} albums)`}</Tick>
        <Tick
          ok={proof.hashes_match}
        >{`Every file is the same as in the backup (${(proof.files_restored ?? 0).toLocaleString()} restored${proof.files_failed ? `, ${proof.files_failed.toLocaleString()} failed` : ""})`}</Tick>
      </ul>
      {proof.folder && (
        <p className="st-note">
          The restored library is in <span className="mono">{proof.folder}</span>
          {proof.database ? (
            <>
              {" "}
              (its database: <span className="mono">{proof.database}</span>)
            </>
          ) : null}
          .
        </p>
      )}
      {!!proof.renamed?.length && (
        <>
          <p className="st-note">This disk could not hold these names as they were, so they were renamed:</p>
          <ul className="bk-renamed">
            {proof.renamed.map((r) => (
              <li key={r.from}>
                <span className="mono">{r.from}</span> → <span className="mono">{r.to}</span>
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}
