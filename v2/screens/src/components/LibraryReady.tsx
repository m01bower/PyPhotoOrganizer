/**
 * Getting your library ready (CC-089): the first start of a new version gives photos imported earlier the stars,
 * colour labels, tags and favourites their files had. One quiet line above the photos says so while it runs, with how
 * far it is, and says what came of it, once. The photos stay usable all the time. Nothing shows when there was nothing
 * to give. The engine's job is prepare_library (core/merge/jobs.py).
 */
import { useEffect, useState } from "react";
import { CircleCheck, LoaderCircle } from "lucide-react";
import { call } from "../api/client";
import type { Filter, JobStatus, LostMark, MadeOld } from "../api/types";
import { makeFilter } from "../api/filters";
import { keepChoice, readChoice } from "../state/choices";
import { useLibraryVersion } from "../state/changes";
import { CloseButton } from "./CloseButton";

const SEEN = "pyphoto.libraryReadySeen";
const OLD_SEEN = "pyphoto.madeOldSeen";
const POLL_MS = 1000;

interface Given {
  photos?: number;
  stars?: number;
  labels?: number;
  tags?: number;
  favourites?: number;
  lost_marks?: number;
  /** As it was when the job ended: only whether there were any; how many wait is counted now. */
  waits_for_run_now?: number;
}

const photos = (n: number) => `${n.toLocaleString()} photo${n === 1 ? "" : "s"}`;
const have = (n: number) => (n === 1 ? "has" : "have");
const their = (n: number) => (n === 1 ? "its" : "their");

/** "13 photos have their stars back, 2 photos have their colour label back" */
export function readyWords(g: Given, waits = 0): string {
  const parts: string[] = [];
  const add = (n: number | undefined, what: string) => {
    if (n) parts.push(`${photos(n)} ${have(n)} ${their(n)} ${what} back`);
  };
  add(g.stars, "stars");
  add(g.labels, "colour label");
  add(g.tags, "tags");
  add(g.favourites, "favourite heart");
  const later = waits ? ` Changes to ${photos(waits)} wait to be written into the files: Utilities, Write changes to files, Run now.` : "";
  return parts.length || waits ? `Your library is ready.${parts.length ? ` ${parts.join(", ")}. They were in the photo files all along.` : ""}${later}` : "";
}

/** "BEACH.jpg had 4 stars and the label Red" for photos whose file lost them to an earlier version. */
export function lostWords(list: LostMark[]): string {
  return list
    .map((l) => {
      const had = [l.rating && (l.rating === "1" ? "1 star" : /^[2-5]$/.test(l.rating) ? `${l.rating} stars` : `the rating ${l.rating}`), l.colour_label && `the label ${l.colour_label}`].filter(Boolean);
      return `${l.file_name} had ${had.join(" and ")}`;
    })
    .join("; ");
}

/** Said once for the photos the app itself made Date unknown at a start (CC-091). */
export function madeOldWords(n: number): string {
  return n === 1
    ? "1 photo you had dated 1900 is now marked “Date unknown, old photo (before 1950)”. It keeps the date 1900."
    : `${n.toLocaleString()} photos you had dated 1900 are now marked “Date unknown, old photo (before 1950)”. They keep the date 1900.`;
}

export function LibraryReady({ onShowPhotos }: { onShowPhotos: (filter: Filter, title: string) => void }) {
  const [job, setJob] = useState<JobStatus | null>(null);
  const [lost, setLost] = useState<LostMark[]>([]);
  const [closed, setClosed] = useState(false);
  const [old, setOld] = useState<MadeOld[]>([]);
  const [waits, setWaits] = useState(0);
  const version = useLibraryVersion("photos", "marks", "copies");

  // The photos dated 1900, whether or not there were stars and tags to give back.
  useEffect(() => {
    let live = true;
    call("review/list_made_old", {})
      .then((l) => live && setOld(l.filter((p) => p.when > (readChoice(OLD_SEEN) ?? ""))))
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [version]);

  // How many still wait to be written is counted now, never as it was when the library was made ready (CC-091).
  const ready = !!job && !closed && job.state === "succeeded";
  useEffect(() => {
    if (!ready) return;
    let live = true;
    call("filewriter/get_pending_writes_summary", {})
      .then((s) => live && setWaits(s.photos))
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [ready, version]);

  useEffect(() => {
    let live = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const look = async (id?: number) => {
      try {
        const j = id === undefined ? (await call("jobs/list_jobs", { job_type: "prepare_library", page_size: 1 })).items[0] : await call("jobs/get_job", { job_id: id });
        if (!live || !j || readChoice(SEEN) === String(j.job_id)) return;
        if (j.state === "succeeded" && (j.result as Given | null)?.lost_marks) {
          const list = await call("merge/list_lost_marks", {}).catch(() => []);
          if (live) setLost(list);
        }
        if (!live) return;
        setJob(j);
        if (["queued", "running", "cancelling"].includes(j.state)) timer = setTimeout(() => void look(j.job_id), POLL_MS);
      } catch {
        if (live && id !== undefined) timer = setTimeout(() => void look(id), POLL_MS * 5);
      }
    };
    void look();
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, []);

  const running = !!job && !closed && (job.state === "queued" || job.state === "running");
  if (running) {
    const total = job.progress_total ?? 0;
    const pct = total ? Math.round((job.progress_done / total) * 100) : 0;
    return (
      <div className="library-ready" role="status" aria-label="Getting your library ready">
        <LoaderCircle size={15} className="iw-spin" aria-hidden="true" />
        <span>
          <strong>Getting your library ready.</strong> Photos you imported earlier are getting back the stars and tags that were in their files. This happens once. You can look at your photos meanwhile.
          {total > 0 && ` ${job.progress_done.toLocaleString()} of ${photos(total)} looked at.`}
        </span>
        <span className="library-ready-bar" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct} aria-label="Photos looked at">
          <span style={{ width: `${pct}%` }} />
        </span>
      </div>
    );
  }
  // a job that was stopped goes on at the next start, and says its words then
  const result = (job?.result ?? {}) as Given;
  const words = ready ? readyWords(result, result.waits_for_run_now ? waits : 0) : "";
  const lostNow = ready ? lost : [];
  if (!words && !lostNow.length && !old.length) return null;
  const close = () => {
    if (ready) keepChoice(SEEN, String(job.job_id));
    if (old.length) keepChoice(OLD_SEEN, old[0].when);
    setOld([]);
    setClosed(ready);
  };
  return (
    <div className="library-ready done" role="status" aria-label="Your library is ready">
      <CircleCheck size={15} aria-hidden="true" />
      <span>
        {words || "Your library is ready."}
        {old.length > 0 && (
          <>
            {" "}
            {madeOldWords(old.length)}{" "}
            <button className="link" onClick={() => onShowPhotos({ ...makeFilter([{ type: "rule", kind: "photo_ids", photo_ids: old.map((p) => p.photo_id) }]), include_in_review: true }, "Photos dated 1900")}>
              Show {old.length === 1 ? "it" : "them"}
            </button>
          </>
        )}
        {lostNow.length > 0 && (
          <>
            {" "}
            An earlier version took stars or a label out of {lost.length === 1 ? "1 photo file" : `${lost.length.toLocaleString()} photo files`}: {lostWords(lost.slice(0, 5))}
            {lost.length > 5 ? ` and ${(lost.length - 5).toLocaleString()} more` : ""}. Nothing was changed: give them back if you want them.{" "}
            <button className="link" onClick={() => onShowPhotos({ ...makeFilter([{ type: "rule", kind: "photo_ids", photo_ids: lost.map((l) => l.photo_id) }]), include_in_review: true }, "Photos that lost stars or a label")}>
              Show them
            </button>
          </>
        )}
      </span>
      <CloseButton label="Close message" esc={false} onClose={close} />
    </div>
  );
}
