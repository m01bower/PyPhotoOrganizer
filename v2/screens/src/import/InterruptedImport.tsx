/**
 * "An import was interrupted. Carry on?" as soon as the app opens (operator, first real use: it was
 * only offered under the Import window's Importing view). Asks once per app start when the newest
 * import job is interrupted (the app or computer stopped while it ran). Carry on resumes the job
 * where it stopped and shows its progress; Not now leaves it for the Import window.
 */
import { useEffect, useState } from "react";
import { call } from "../api/client";
import type { JobStatus } from "../api/types";
import { Modal } from "../components/Dialogs";
import { useNotices } from "../state/notices";
import { importProgress } from "./progress";
import { dayWords, clockWords } from "./words";

export function InterruptedImport({ onShow }: { onShow: () => void }) {
  const { fail } = useNotices();
  const [job, setJob] = useState<JobStatus | null>(null);

  useEffect(() => {
    let live = true;
    call("jobs/list_jobs", { job_type: "import", page_size: 1 })
      .then((page) => {
        const newest = page.items[0];
        if (live && newest?.state === "interrupted") setJob(newest);
      })
      .catch(() => undefined); // the question is a convenience: the Import window still offers Resume
    return () => {
      live = false;
    };
  }, []);

  if (!job) return null;
  const progress = importProgress(job);
  const pct = Math.round(progress.share * 100);

  const carryOn = async () => {
    setJob(null);
    try {
      await call("jobs/resume_job", { job_id: job.job_id });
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
      <p>Carry on picks up where it stopped. Everything already copied stays, and nothing is deleted from your originals.</p>
      <p className="muted">Not now leaves it as it is: carry on later from Import › Import…, under Interrupted.</p>
    </Modal>
  );
}
