/**
 * Running (Spec 7, Import window): a progress bar, the steps in plain words, eight totals and the
 * photos just copied. Pause, and Stop, which asks first. A note says not to delete the originals
 * until every file has a copy (Copy), and turns green when it is safe.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { Check, CircleCheck, LoaderCircle, TriangleExclamationPoint } from "lucide-react";
import { call, photoImage } from "../api/client";
import type { Filter, ImportSession, ImportTotals, JobStatus } from "../api/types";
import { makeFilter } from "../api/filters";
import { Modal } from "../components/Dialogs";
import { photoStore } from "../state/photoStore";
import { useNotices } from "../state/notices";
import { usePhotoSummaries } from "./engine";
import { IMPORT_STEPS, importProgress, isActive, type ImportProgress } from "./progress";
import { alreadyFilter, importOutcome, lookedFor, originalsNote } from "./result";
import { clockWords, plural } from "./words";

const SESSION_POLL_MS = 2000;

interface Props {
  job: JobStatus | null;
  onJob: (job: JobStatus) => void;
  onNewImport: () => void;
  onWaiting: () => void;
  onHistory: (sessionId: string) => void;
  onShowPhotos: (filter: Filter, title: string) => void;
}

export function sumTotals(sessions: ImportSession[]): ImportTotals {
  const zero: ImportTotals = {
    found: 0, added: 0, waiting: 0, already_in_archive: 0, copies_in_import: 0, similar_shots: 0, looks_like_archived: 0,
    filtered: 0, skipped: 0, unpaired: 0, failed: 0, rejected: 0, favourites_found: 0, dates_to_check: 0,
  iphone_edited_copies: 0, iphone_edits_updated: 0, iphone_edits_to_check: 0,
  };
  for (const s of sessions) for (const k of Object.keys(zero) as (keyof ImportTotals)[]) zero[k] += s.totals[k];
  return zero;
}

export function sessionFilter(ids: string[]): Filter {
  return makeFilter([{ type: "rule", kind: "import_session", session_ids: ids }]);
}

interface Sample {
  at: number;
  share: number;
  step: number;
  done: number;
}

/** "About 1 minute left · 38 photos a second", from how fast the job moved while this view watched it. */
export function paceWords(first: Sample | null, now: Sample): string {
  if (!first || now.at - first.at < 3000) return "";
  const secs = (now.at - first.at) / 1000;
  const parts: string[] = [];
  const shareRate = (now.share - first.share) / secs;
  if (shareRate > 0 && now.share < 1) {
    const left = (1 - now.share) / shareRate;
    parts.push(left < 90 ? "About 1 minute left" : left < 3600 ? `About ${Math.round(left / 60)} minutes left` : `About ${(left / 3600).toFixed(1)} hours left`);
  }
  if (first.step === now.step && now.done > first.done) {
    const rate = (now.done - first.done) / secs;
    parts.push(`${rate >= 10 ? Math.round(rate) : rate.toFixed(1)} photos a second`);
  }
  return parts.join(" · ");
}

/** The detail line under each step: counts once the step has run, its plain words before. */
function stepDetail(i: number, state: string, t: ImportTotals, sources: number, reviewOn: boolean): string {
  if (state === "later") return "Waiting";
  const s = IMPORT_STEPS[i];
  const skipped = t.filtered + t.skipped + t.unpaired;
  switch (s.label) {
    case "Looking for files":
      return t.found ? `${plural(sources, "source")}, ${plural(t.found, "file")}` : s.detail;
    case "Filtering":
      return state === "done" ? (skipped ? `${skipped.toLocaleString()} skipped` : "Nothing skipped") : s.detail;
    case "Finding copies":
      return t.already_in_archive || t.copies_in_import
        ? `${t.already_in_archive.toLocaleString()} already in the archive, ${t.copies_in_import.toLocaleString()} twice in this import`
        : s.detail;
    case "Grouping copies":
      return reviewOn ? (t.similar_shots ? `${plural(t.similar_shots, "group")} of similar shots, because Review first is on` : "Similar shots too, because Review first is on") : s.detail;
    case "Judging dates":
      return t.dates_to_check ? `${t.dates_to_check.toLocaleString()} doubtful so far` : s.detail;
    default:
      return s.detail;
  }
}

function names(list: ImportSession[]): string {
  return list.map((s) => s.source_name).join(" and ");
}

export function Running({ job, onJob, onNewImport, onWaiting, onHistory, onShowPhotos }: Props) {
  const { notify, fail } = useNotices();
  const [sessions, setSessions] = useState<ImportSession[]>([]);
  const [asking, setAsking] = useState(false);
  const [endings, setEndings] = useState<string[] | null>(null);
  const active = isActive(job);
  useEffect(() => {
    void lookedFor().then(setEndings);
  }, []);

  const loadSessions = useCallback(async () => {
    if (!job) return;
    try {
      const page = await call("imports/list_import_sessions", { page_size: 50 });
      setSessions(page.items.filter((s) => s.job_id === job.job_id).reverse());
    } catch {
      /* the totals wait for the next try */
    }
  }, [job?.job_id]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    void loadSessions();
    if (!active) return;
    const timer = setInterval(() => void loadSessions(), SESSION_POLL_MS);
    return () => clearInterval(timer);
  }, [loadSessions, active, job?.state]); // eslint-disable-line react-hooks/exhaustive-deps

  const recent = sessions.flatMap((s) => s.recent_photo_ids).slice(0, 12);
  usePhotoSummaries(recent);

  // How fast it goes: the first sample this view saw of the job, against the latest.
  const firstSample = useRef<Sample | null>(null);
  const [sample, setSample] = useState<Sample | null>(null);
  useEffect(() => {
    if (!job || !isActive(job) || job.state !== "running") {
      firstSample.current = null;
      return;
    }
    const p: ImportProgress = importProgress(job);
    const now = { at: Date.now(), share: p.share, step: p.step, done: job.progress_done };
    if (!firstSample.current || firstSample.current.step !== now.step) firstSample.current = now;
    setSample(now);
  }, [job]);

  if (!job) {
    return (
      <div className="iw-main iw-empty">
        <h2 className="iw-title">No import is running</h2>
        <p className="muted">Start one from New import. Its progress shows here.</p>
        <button className="btn primary" onClick={onNewImport}>
          New import
        </button>
      </div>
    );
  }

  const progress = importProgress(job);
  const totals = sumTotals(sessions);
  const pct = Math.round(progress.share * 100);
  const reviewOn = sessions.some((s) => s.review_before_archive);
  const straight = sessions.filter((s) => !s.review_before_archive && s.totals.added);
  const held = sessions.filter((s) => s.review_before_archive);
  const moving = sessions.some((s) => s.originals === "move");
  const note = originalsNote(sessions);
  const safe = note === "safe";
  const sessionIds = sessions.map((s) => s.session_id);
  const ended = !active && sessions.length > 0 && ["succeeded", "cancelled", "failed"].includes(job.state);
  const outcome = ended ? importOutcome(sessions, job.state, endings) : null;
  const showAlready = () =>
    void alreadyFilter(sessionIds).then((f) => (f ? onShowPhotos(f, "Already in your archive") : notify("Those photos are no longer in the archive.", "info")));

  const pause = async () => {
    try {
      onJob(job.state === "paused" || job.state === "interrupted" ? await call("jobs/resume_job", { job_id: job.job_id }) : await call("jobs/pause_job", { job_id: job.job_id }));
    } catch (e) {
      fail(e, job.state === "paused" ? "Resume" : "Pause");
    }
  };

  const stop = async () => {
    setAsking(false);
    try {
      onJob(await call("jobs/cancel_job", { job_id: job.job_id }));
      notify("Stopping: it ends within a few seconds, once the files in hand are done. Everything already copied stays.", "info");
    } catch (e) {
      fail(e, "Stop");
    }
  };

  const media = totals.found - totals.skipped - totals.unpaired;
  const title = active
    ? `${job.state === "paused" ? "Paused" : job.state === "interrupted" ? "Interrupted" : "Importing"}${media > 0 ? ` ${plural(media, "photo")}` : ""}`
    : job.state === "succeeded"
      ? "Import finished"
      : job.state === "cancelled"
        ? "Import stopped"
        : "The import did not finish";

  const boxes: { n: number; title: string; note: string; tone?: string; go?: () => void; goWords?: string }[] = [
    { n: totals.added, title: "Added to the archive", note: straight.length ? `From ${names(straight)}, by date` : "Filed by date", tone: "green", go: () => onShowPhotos(sessionFilter(sessionIds), "This import"), goWords: "Show in Photo Review" },
    { n: totals.waiting, title: "Waiting for approval", note: held.length ? `From ${names(held)}, in staging` : "In staging, from sources with Review first", tone: "orange", go: onWaiting, goWords: "Open" },
    { n: totals.already_in_archive, title: "Already in the archive", note: "Not copied again; new details added" },
    { n: totals.copies_in_import, title: "Copies in this import", note: "The best copy of each kept" },
    { n: totals.similar_shots, title: "Similar shots", note: held.length ? `Groups in ${names(held)} to pick from` : "Groups to pick from", tone: "accent" },
    { n: totals.looks_like_archived, title: "Looks like one in the archive", note: held.length ? `In ${names(held)}: you decide` : "You decide", tone: "accent" },
    { n: totals.skipped + totals.filtered + totals.unpaired, title: "Skipped", note: totals.filtered ? `Not photos: ${plural(totals.filtered, "small icon file")} and the like` : "Not photos, or too small to be one" },
    { n: totals.failed, title: "Problems", note: "Files that could not be read", tone: totals.failed ? "red" : undefined },
  ];

  return (
    <div className="iw-main iw-running">
      <div className="row-split">
        <div>
          <h2 className="iw-title">{title}</h2>
          <div className="muted">
            {sessions.length ? `From ${names(sessions)}` : "Starting"}
            {job.started ? ` · started ${clockWords(job.started)}` : ""}
            {!active && job.finished ? ` · ended ${clockWords(job.finished)}` : ""}
          </div>
        </div>
        <div className="row-gap">
          {active ? (
            <>
              <button className="btn" onClick={() => void pause()}>
                {job.state === "paused" || job.state === "interrupted" ? "Resume" : "Pause"}
              </button>
              <button className="btn" onClick={() => (job.state === "cancelling" ? notify("Already stopping: it ends within a few seconds, once the files in hand are done. Nothing half-copied is left.") : setAsking(true))}>
                Stop
              </button>
            </>
          ) : (
            <>
              {sessionIds[0] && (
                <button className="btn" onClick={() => onHistory(sessionIds[0])}>
                  Import history
                </button>
              )}
              <button className="btn primary" onClick={onNewImport}>
                New import
              </button>
            </>
          )}
        </div>
      </div>
      {outcome && (
        <div className={`iw-outcome ${outcome.tone}`} role="status" aria-label="What the import came to">
          <span>{outcome.text}</span>
          {outcome.show === "new" && (
            <button className="link" onClick={() => onShowPhotos(sessionFilter(sessionIds), "The new photos")}>
              Show the new photos
            </button>
          )}
          {outcome.show === "already" && (
            <button className="link" onClick={showAlready}>
              Show them
            </button>
          )}
        </div>
      )}
      {job.state === "cancelling" && (
        <div className="iw-outcome warn" role="status">
          <span>Stopping: the files in hand are finished first, which takes a few seconds. Nothing is left half-copied.</span>
        </div>
      )}
      <div className="iw-bar" role="progressbar" aria-label="Import progress" aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct}>
        <div style={{ width: `${pct}%` }} className={job.state === "failed" ? "bad" : ""} />
      </div>
      <div className="row-split">
        <span>
          {active && job.progress_total ? (
            <strong>
              {job.progress_done.toLocaleString()} of {plural(job.progress_total, "photo")}
            </strong>
          ) : (
            <strong>{active ? "Waiting to start" : job.state === "succeeded" ? "Done" : (job.message ?? job.state)}</strong>
          )}{" "}
          <span className="muted">{pct}%</span>
        </span>
        {job.state === "interrupted" ? (
          <span className="iw-warn-text">Interrupted by a restart: Resume carries on from where it stopped.</span>
        ) : (
          sample && <span className="muted">{paceWords(firstSample.current, sample)}</span>
        )}
      </div>

      <div className="iw-run-grid">
        <ol className="iw-steps" aria-label="Steps">
          {IMPORT_STEPS.map((s, i) => {
            const state = i < progress.step || job.state === "succeeded" ? "done" : i === progress.step && active ? "now" : "later";
            return (
              <li key={s.label} className={state}>
                <span className="iw-step-mark" aria-hidden="true">
                  {state === "done" ? <Check size={13} strokeWidth={3} /> : state === "now" ? <LoaderCircle size={18} className="iw-spin" /> : <span className="iw-dot" />}
                </span>
                <div>
                  <strong>{s.title}</strong>
                  <div className="muted small">{stepDetail(i, state, totals, sessions.length, reviewOn)}</div>
                </div>
              </li>
            );
          })}
        </ol>
        <div className="col iw-run-right">
          <div className="iw-totals">
            {boxes.map((b) => (
              <div key={b.title} className="iw-total">
                <div className={`iw-total-n ${b.tone ?? ""}`}>{b.n.toLocaleString()}</div>
                <strong>{b.title}</strong>
                <div className="muted small">{b.note}</div>
                {b.go && b.n > 0 && (
                  <button className="link small" onClick={b.go}>
                    {b.goWords}
                  </button>
                )}
              </div>
            ))}
          </div>
          <div className="box">
            <div className="box-head">
              <span className="box-toggle">Just copied</span>
              <span className="spacer" />
              {totals.dates_to_check > 0 && <span className="muted small">Dates to check so far: {totals.dates_to_check.toLocaleString()}, shown in Needs review</span>}
            </div>
            <div className="iw-strip">
              {recent.length === 0 && <span className="muted small">Photos show here as they are copied.</span>}
              {recent.map((id) => {
                const p = photoStore.get(id);
                return (
                  <div key={id} className="iw-thumb">
                    {p && <img src={photoImage(p, "small")} alt={p.file_name} />}
                    {p?.stage === "queued" && <span className="badge iw-corner">Waiting</span>}
                  </div>
                );
              })}
            </div>
          </div>
          {moving ? (
            <div className={`iw-callout ${safe ? "green" : "amber"}`}>
              <strong>Move:</strong> each original is deleted only after its copy is read back and matches, and only once the whole import has finished.
              {sessions.some((s) => s.originals_deleted) ? ` ${plural(sessions.reduce((n, s) => n + s.originals_deleted, 0), "original")} deleted so far.` : ""}
            </div>
          ) : note === "nothing" ? null : safe ? (
            <div className="iw-callout green">
              <CircleCheck size={16} aria-hidden="true" /> <span><strong>Safe to delete the originals.</strong> Every file from this import has a copy in the archive or in staging.</span>
            </div>
          ) : (
            <div className="iw-callout amber">
              <TriangleExclamationPoint size={16} aria-hidden="true" /> <span><strong>Don't delete the originals yet.</strong> Once every file has a copy in the archive or staging, this turns green and says so.</span>
            </div>
          )}
          {active && <p className="muted small">You can close this window and keep working in Photo Review. The import carries on; Import › Import… shows how far it is.</p>}
          {job.state === "failed" && job.errors.length > 0 && (
            <ul className="iw-error">
              {job.errors.slice(0, 5).map((e, i) => (
                <li key={i}>{e.reason}</li>
              ))}
            </ul>
          )}
        </div>
      </div>

      {asking && (
        <Modal
          title="Stop the import?"
          onClose={() => setAsking(false)}
          foot={
            <>
              <span className="spacer" />
              <button className="btn" onClick={() => setAsking(false)}>
                Keep importing
              </button>
              <button className="btn primary" onClick={() => void stop()}>
                Stop the import
              </button>
            </>
          }
        >
          <p>It stops within a few seconds, once the files in hand are done. Everything already copied stays, nothing is left half-copied, and nothing is deleted from your originals.</p>
          <p className="muted">To carry on later instead, use Pause.</p>
        </Modal>
      )}
    </div>
  );
}
