/**
 * Check my library (CC-079): a tick box per check, a big "Check all", "Check" for the ticked ones, and the
 * last run's report in plain words: "All good", or a short list where each finding says what is wrong, with
 * Fix it where the app can mend it and what to do where it cannot. It runs in the background (the window
 * shows its progress with Pause and Stop) and can be scheduled with the checks ticked.
 */
import { AlertTriangle, CheckCircle2, Info, ShieldCheck, Wrench } from "lucide-react";
import { useState } from "react";
import { call } from "../api/client";
import type { JobStatus, LibraryCheck } from "../api/types";
import { useNotices } from "../state/notices";
import type { Options } from "./panes";
import { ACTIVE_STATES } from "./words";

/** The checks, in their order, with what each looks at in plain words. */
export const LIBRARY_CHECKS: { check: LibraryCheck; name: string; words: string }[] = [
  { check: "files", name: "Files are safe", words: "Every photo file is in its place and has not been changed or damaged." },
  { check: "in_files", name: "Your changes are in the files", words: "Dates you accepted, tags and titles are written inside each photo file, so other programs see them too." },
  { check: "live_photos", name: "Live Photos are paired", words: "Each Live Photo still has its short video." },
  { check: "complete", name: "Nothing missing, nothing extra", words: "Every photo has its file, and no file sits in your vault folders that the library does not know." },
  { check: "counts", name: "Counts agree", words: "The numbers beside your albums, folders and review lists match what you see when you open them." },
];

/** One finding of the report (the engine's LibraryFinding). */
export interface LibraryFinding {
  finding_id: string;
  check: LibraryCheck;
  kind: string;
  title: string;
  detail: string;
  count: number;
  photo_ids: number[];
  examples: string[];
  fix: string | null;
  what_to_do: string | null;
}

interface CheckLine {
  check: LibraryCheck;
  name: string;
  outcome: "all_good" | "found" | "not_available";
  summary: string;
}

/** The report a finished run left: its lines and findings, or null when the run is not a Check my library run. */
export function reportOf(job: JobStatus | null): { lines: CheckLine[]; findings: LibraryFinding[]; allGood: boolean } | null {
  const r = job?.result as { checks?: CheckLine[]; findings?: LibraryFinding[]; all_good?: boolean } | null | undefined;
  if (!r || !Array.isArray(r.checks)) return null;
  return { lines: r.checks, findings: r.findings ?? [], allGood: !!r.all_good };
}

export function CheckLibraryPane({ options, setOptions, job, start, onShowPhoto }: {
  options: Options;
  setOptions: (o: Options) => void;
  job: JobStatus | null;
  /** Start the check with these options (the window's Run now). */
  start: (o: Options) => Promise<void>;
  onShowPhoto?: (photoId: number) => void;
}) {
  const { notify } = useNotices();
  const ticked = (options.checks as LibraryCheck[] | undefined) ?? LIBRARY_CHECKS.map((c) => c.check);
  const toggle = (c: LibraryCheck) => setOptions({ ...options, checks: ticked.includes(c) ? ticked.filter((x) => x !== c) : [...ticked, c] });
  const running = job != null && ACTIVE_STATES.includes(job.state);
  const all = () => void start({ ...options, checks: LIBRARY_CHECKS.map((c) => c.check) });
  const some = () => {
    if (!ticked.length) return notify("Tick at least one check first, or click Check all.");
    void start({ ...options, checks: LIBRARY_CHECKS.map((c) => c.check).filter((c) => ticked.includes(c)) });
  };
  const report = job && !running ? reportOf(job) : null;
  return (
    <div className="cl-pane">
      <section className="cl-choices" aria-label="What to check">
        {LIBRARY_CHECKS.map((c) => (
          <label key={c.check} className="cl-choice">
            <input type="checkbox" checked={ticked.includes(c.check)} onChange={() => toggle(c.check)} />
            <span>
              <strong>{c.name}</strong>
              <span className="muted">{c.words}</span>
            </span>
          </label>
        ))}
        <div className="cl-buttons">
          <button className="btn primary cl-big" onClick={all}>
            <ShieldCheck size={20} aria-hidden /> Check all
          </button>
          <button className="btn cl-big" onClick={some}>
            Check
          </button>
          <span className="muted">It only looks. Nothing is changed unless you click Fix it.</span>
        </div>
      </section>
      {report && <Report report={report} jobId={job!.job_id} onShowPhoto={onShowPhoto} />}
    </div>
  );
}

function Report({ report, jobId, onShowPhoto }: { report: NonNullable<ReturnType<typeof reportOf>>; jobId: number; onShowPhoto?: (id: number) => void }) {
  const { notify, fail } = useNotices();
  const [fixing, setFixing] = useState<Record<string, string>>({});
  const fix = async (f: LibraryFinding) => {
    try {
      const done = await call("dates/start_library_fix", { job_id: jobId, finding_id: f.finding_id });
      setFixing((x) => ({ ...x, [f.finding_id]: done.message }));
      notify(done.message, "done", undefined, { final: "the fix is made already. Check again to see how things are now." });
    } catch (e) {
      fail(e, "Fix it");
    }
  };
  return (
    <section className="cl-report" aria-label="What the check found">
      {report.allGood || report.findings.length === 0 ? (
        <p className="cl-all-good" role="status">
          <CheckCircle2 size={28} aria-hidden /> All good
        </p>
      ) : (
        <p className="cl-found" role="status">
          <AlertTriangle size={24} aria-hidden /> {report.findings.length === 1 ? "1 thing to look at" : `${report.findings.length} things to look at`}
        </p>
      )}
      <ul className="cl-lines">
        {report.lines.map((l) => (
          <li key={l.check} className={`cl-line ${l.outcome}`}>
            {l.outcome === "all_good" ? <CheckCircle2 size={18} aria-hidden /> : l.outcome === "found" ? <AlertTriangle size={18} aria-hidden /> : <Info size={18} aria-hidden />}
            <strong>{l.name}</strong>
            <span className="muted">{l.summary}</span>
          </li>
        ))}
      </ul>
      {report.findings.length > 0 && (
        <ul className="cl-findings">
          {report.findings.map((f) => (
            <li key={f.finding_id} className="cl-finding">
              <div className="cl-finding-text">
                <strong>{f.title}</strong>
                <span>{f.detail}</span>
                {f.examples.length > 0 && (
                  <span className="mono cl-examples">
                    {f.examples.join(" · ")}
                    {f.count > f.examples.length ? " …" : ""}
                  </span>
                )}
                {fixing[f.finding_id] ? (
                  <span className="cl-fixing">{fixing[f.finding_id]}</span>
                ) : f.fix ? (
                  <span className="muted">Fix it: {f.fix.charAt(0).toLowerCase() + f.fix.slice(1)}.</span>
                ) : (
                  f.what_to_do && (
                    <span className="cl-what">
                      <strong>What to do:</strong> {f.what_to_do}
                    </span>
                  )
                )}
              </div>
              <div className="cl-finding-buttons">
                {f.fix && !fixing[f.finding_id] && (
                  <button className="btn primary cl-fix" onClick={() => void fix(f)}>
                    <Wrench size={16} aria-hidden /> Fix it
                  </button>
                )}
                {onShowPhoto && f.photo_ids.length > 0 && (
                  <button className="btn" onClick={() => onShowPhoto(f.photo_ids[0])}>
                    {f.photo_ids.length > 1 ? "Show the first photo" : "Show the photo"}
                  </button>
                )}
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
