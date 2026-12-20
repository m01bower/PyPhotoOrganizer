/**
 * How far an import job is, from its JobStatus. The import job (core/imports/_job.py) reports
 * "<source>: <step label>" with done and total for the step it is on, so the whole import's share
 * is the steps behind it plus the share of the current one.
 */
import type { JobStatus } from "../api/types";

export interface ImportStep {
  /** The job's label for the step (its message after the source name). */
  label: string;
  /** What the Running view calls it. */
  title: string;
  detail: string;
}

export const IMPORT_STEPS: ImportStep[] = [
  { label: "Looking for files", title: "Find the files", detail: "Every source and sub-folder" },
  { label: "Reading metadata", title: "Read every detail", detail: "Dates, camera, place, tags and captions" },
  { label: "Filtering", title: "Skip what isn't a photo", detail: "Icons, thumbnails and web graphics" },
  { label: "Finding copies", title: "Find copies", detail: "Already in the archive, or twice in this import" },
  { label: "Grouping copies", title: "Group copies and similar shots", detail: "Similar shots only for sources that wait for your approval" },
  { label: "Judging dates", title: "Work out each date", detail: "Doubtful ones go to Needs review" },
  { label: "Choosing copies", title: "Choose the best copy", detail: "The best copy of each photo is kept" },
  { label: "Merging metadata", title: "Bring the details together", detail: "Blanks are filled from the other copies" },
  { label: "Filing", title: "Copy the photos", detail: "Into the archive, or kept aside for your approval; each copy is checked" },
  { label: "Finishing", title: "Finish", detail: "The new album, and with Move the originals" },
];

export interface ImportProgress {
  /** Index into IMPORT_STEPS of the step running now; -1 before the first report. */
  step: number;
  /** The source being imported now, as the job names it. */
  source: string | null;
  /** 0..1 for the whole import. */
  share: number;
}

export function importProgress(job: JobStatus | null): ImportProgress {
  if (!job) return { step: -1, source: null, share: 0 };
  if (job.state === "succeeded") return { step: IMPORT_STEPS.length, source: null, share: 1 };
  const msg = job.message ?? "";
  const cut = msg.lastIndexOf(": ");
  const label = cut >= 0 ? msg.slice(cut + 2) : msg;
  const source = cut >= 0 ? msg.slice(0, cut) : null;
  const step = IMPORT_STEPS.findIndex((s) => s.label === label);
  if (step < 0) return { step: -1, source, share: 0 };
  const within = job.progress_total ? Math.min(1, job.progress_done / job.progress_total) : 0;
  return { step, source, share: (step + within) / IMPORT_STEPS.length };
}

export const ACTIVE_STATES = ["queued", "running", "paused", "cancelling", "interrupted"] as const;

export function isActive(job: JobStatus | null): boolean {
  return !!job && (ACTIVE_STATES as readonly string[]).includes(job.state);
}
