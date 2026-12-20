/**
 * "An import was interrupted. Carry on?" as soon as the app opens (operator, first real use: it was
 * only offered under the Import window's Importing view). Asks once per app start when the newest
 * import job is interrupted (the app or computer stopped while it ran). Carry on resumes the job
 * where it stopped and shows its progress; Not now leaves it for the Import window.
 */
import { useEffect, useState } from "react";
import { call } from "../api/client";
import type { ImportSession, JobStatus } from "../api/types";
import { Modal } from "../components/Dialogs";
import { useNotices } from "../state/notices";
import { originalsStay } from "./OriginalsNote";
import { importProgress } from "./progress";
import { IMPORT_FINAL, dayWords, clockWords } from "./words";

export function InterruptedImport({ onShow }: { onShow: () => void }) {
  const { notify, fail } = useNotices();
  const [job, setJob] = useState<JobStatus | null>(null);
  const [sessions, setSessions] = useState<ImportSession[]>([]);

  useEffect(() => {
    let live = true;
    call("jobs/list_jobs", { job_type: "import", page_size: 1 })
      .then((page) => {
        const newest = page.items[0];
        if (!live || newest?.state !== "interrupted") return;
        setJob(newest);
        // what a Move had removed already, said exactly (it said "nothing is deleted", CC-091)
        return call("imports/list_import_sessions", { page_size: 50 }).then((p) => live && setSessions(p.items.filter((s) => s.job_id === newest.job_id)));
      })
      .catch(() => undefined); // the question is a convenience: the Import window still offers Resume
    return () => {
      live = false;
    };
  }, []);

  if (!job) return null;
  const progress = importProgress(job);
  const moved = sessions.some((s) => s.originals_deleted > 0);
  const pct = Math.round(progress.share * 100);

  const carryOn = async () => {
    setJob(null);
    try {
      await call("jobs/resume_job", { job_id: job.job_id });
      notify("The import carries on.", "info", undefined, { final: IMPORT_FINAL });
      onShow();
    } catch (e) {
      fail(e, "Carry on with the import");
    }
  };

  return (
    <Modal
      title="An import was interrupted. Carry on?"
      onClose={() => setJob(null)}
      foot={
        <>
          <span className="spacer" />
          <button className="btn" onClick={() => setJob(null)}>
            Not now
          </button>
          <button className="btn primary" onClick={() => void carryOn()}>
            Carry on
          </button>
        </>
      }
    >
      <p>
        The import{progress.source ? ` from ${progress.source}` : ""}
        {job.started ? ` started ${dayWords(job.started)} at ${clockWords(job.started)}` : ""} stopped at {pct}% when the app or the computer closed.
      </p>
      <p>
        Carry on picks up where it stopped. Everything already copied stays.
        {sessions.length > 0 && ` ${originalsStay(sessions)}`}
        {moved && " Carry on goes on with the rest the same way, and then says if any were left where they were."}
      </p>
      <p className="muted">Not now leaves it as it is: carry on later from the Import tab, under Interrupted.</p>
    </Modal>
  );
}
