/**
 * Migrate from version 1 (L9): pick today's database, see what happens to each table and what blocks
 * the migration, start it, follow its progress, and read the report (row counts table by table and
 * the sample file checks). Today's database is only read; the place typed here goes to the engine
 * and only the file's name comes back (D-30).
 */
import { useState } from "react";
import { call } from "../api/client";
import type { ArchiveRead, JobStatus, MigrationCheck, MigrationReport, TableAction } from "../api/types";
import { Modal } from "../components/Dialogs";
import { waitForJob } from "../import/engine";
import { useNotices } from "../state/notices";
import "./migration.css";

export const ACTION_WORDS: Record<TableAction, string> = {
  copy: "Copied as it is",
  copy_with_photo_ids: "Copied, with photo IDs",
  convert_paths: "Copied, places turned into storage roots",
  must_be_empty: "Must be empty first",
  rebuilt: "Not copied (made again by 3.0)",
  dropped: "Not carried over",
};

export function MigrationWindow({ onClose }: { onClose: () => void }) {
  const { notify, fail } = useNotices();
  const [place, setPlace] = useState("");
  const [check, setCheck] = useState<MigrationCheck | null>(null);
  const [progress, setProgress] = useState<JobStatus | null>(null);
  const [report, setReport] = useState<{ report: MigrationReport; job: JobStatus } | null>(null);
  const busy = progress !== null && report === null;

  const preview = async () => {
    if (!place.trim()) {
      notify("Type the full path of today's database file first (work on a copy), such as /media/Photos/PhotoDB.db.", "warn");
      return;
    }
    try {
      setReport(null);
      setCheck(await call("migration/preview_migration", { old_database: place.trim() }));
    } catch (e) {
      fail(e, "Reading today's database");
    }
  };

  const start = async () => {
    if (busy) {
      notify("The migration is running. Wait for it to finish.");
      return;
    }
    if (!check) {
      notify("Choose Check first, to see what will be copied.", "warn");
      return;
    }
    if (!check.can_start) {
      notify("The migration cannot start until the blockers listed are finished in today's app.", "warn");
      return;
    }
    try {
      const jobId = await call("migration/start_migration", { old_database: place.trim() });
      notify("Moving over started.", "info", undefined, { final: "moving over again replaces what this one brought in." });
      const job = await waitForJob(jobId, 1000, setProgress);
      setReport({ report: await call("migration/get_migration_report", { job_id: jobId }), job });
    } catch (e) {
      fail(e, "Moving over");
      setProgress(null);
    }
  };

  return (
    <Modal
      title="Move over from PyPhotoOrganizer 2.x"
      className="migration-window"
      onClose={onClose}
      back
      foot={
        <>
          <span className="muted small">
            {busy
              ? progressText(progress)
              : "Today's database and the archive files are only read. Moving over again replaces the last one."}
          </span>
          <span className="spacer" />
          <button className="btn" onClick={onClose}>
            Close
          </button>
          <button className="btn primary" onClick={() => void start()}>
            Start migration
          </button>
        </>
      }
    >
      <div className="col">
        <label className="col">
          Today's database
          <div className="row-gap">
            <input
              className="input wide"
              aria-label="Today's database"
              placeholder="The full path, such as /media/Photos/PhotoDB-copy.db"
              value={place}
              onChange={(e) => setPlace(e.target.value)}
            />
            <button className="btn" onClick={() => void preview()}>
              Check
            </button>
          </div>
        </label>
        {report ? <Report {...report} /> : check ? <Check check={check} /> : (
          <p className="muted">Check today's database to see what will be copied.</p>
        )}
      </div>
    </Modal>
  );
}

/** "Copying: n of m rows. Copying UniquePhotos" while tables are copied, then each archive step by name:
 * "Reading the archive's files: n of m" (CC-014). */
export function progressText(progress: JobStatus | null): string {
  const done = progress?.progress_done ?? 0;
  const total = progress?.progress_total ?? "?";
  const message = progress?.message ?? "";
  if (!message || message.startsWith("Copying")) return `Copying: ${done} of ${total} rows. ${message}`;
  return `${message}: ${done} of ${total}`;
}

function ArchiveReadText({ read }: { read: ArchiveRead }) {
  return (
    <p className="small">
      Archive files read: {read.files}{read.failed ? ` (${read.failed} could not be read)` : ""}. {read.with_camera} photos
      have a camera and {read.with_size} a size. Dates scored by 3.0's rules: {read.levels
        .map((n, i) => `level ${i + 1}: ${n}`).join(", ")}. {read.to_review} photos were put in Needs review ({read.filed_elsewhere} filed under a different date); {read.kept_dates}{" "}
      dates you corrected or accepted in 2.x were kept.
    </p>
  );
}

function Check({ check }: { check: MigrationCheck }) {
  return (
    <>
      <p>
        <strong>{check.old_database_name}</strong>: {check.photos} file versions of {check.revision_chains} photos.
      </p>
      {check.blockers.map((b) => (
        <p key={b.table} className="mg-blocker" role="note">
          {b.table} has {b.rows} {b.rows === 1 ? "row" : "rows"}. {b.message}.
        </p>
      ))}
      <div className="mg-list">
        <table className="mg-tables">
          <thead>
            <tr><th>Table</th><th>Rows</th><th>What happens</th></tr>
          </thead>
          <tbody>
            {check.tables.map((t) => (
              <tr key={t.table}>
                <td>{t.table}</td>
                <td className="num">{t.rows}</td>
                <td>{ACTION_WORDS[t.action]}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}

function Report({ report, job }: { report: MigrationReport; job: JobStatus }) {
  const found = report.sample_files.filter((s) => s.found).length;
  const file = job.result?.report_file as string | undefined;
  return (
    <>
      <p className={report.ok ? "" : "mg-bad"}>
        {report.state !== "succeeded"
          ? `The migration ${report.state}: ${job.message ?? job.errors.map((e) => e.reason).join("; ")}`
          : report.ok
            ? "Everything matches and every sampled file was found."
            : "Something needs a look: see the tables marked below and the report file."}
      </p>
      {report.archive_read && <ArchiveReadText read={report.archive_read} />}
      <p className="muted small">
        Sample of {report.sample_files.length} files: {found} found.
        {file && ` The full report is "${file}", beside the PyPhotoOrganizer 3.0 database.`}
      </p>
      {job.errors.slice(0, 10).map((e) => (
        <p key={String(e.id)} className="mg-bad small">
          Not migrated: {e.id}: {e.reason}
        </p>
      ))}
      <div className="mg-list">
        <table className="mg-tables">
          <thead>
            <tr><th>Table</th><th>Old rows</th><th>New rows</th><th>What happened</th></tr>
          </thead>
          <tbody>
            {report.tables.map((t) => (
              <tr key={t.table} className={t.matches ? "" : "mg-bad"}>
                <td>{t.table}</td>
                <td className="num">{t.old_rows}</td>
                <td className="num">{t.new_rows}</td>
                <td>{ACTION_WORDS[t.action]}{t.matches ? "" : " (does not match)"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}
