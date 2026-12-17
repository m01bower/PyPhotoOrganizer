/**
 * The Issues box (Spec 7): first in the details panel when a photo has a problem, saying what is
 * wrong in plain words. The worst issue comes first and colours the box (red, orange, yellow);
 * a good suggestion is already picked and the button says exactly what it will do. After a fix:
 * a green confirmation with Undo and a button to the next photo with an issue (N).
 * With several photos selected it counts each kind and can apply all the suggested dates at once.
 */
import { Check, ChevronLeft, ChevronRight, TriangleAlert } from "lucide-react";
import { useEffect, useState } from "react";
import { call } from "../api/client";
import { issueSeriousness, issueWords, plainDate, sortIssues } from "../api/filters";
import type { DateAnswer, DateFlag, DateReview, PhotoDetail, TakenDate } from "../api/types";
import { useNotices } from "../state/notices";
import { openCopies } from "../review/copies";
import { SimilarIssue } from "../similar/SimilarIssue";
import { openStack } from "../similar/stacks";

const DATE_ISSUES = new Set([
  "no_date", "partial_date", "dates_disagree", "before_1900", "midnight", "lone_date", "batch_stamped_time",
  "stale_sidecar", "sidecar_date_from_modified", "unset_clock", "impossible_date", "outlier",
]);

export function takenWords(t: TakenDate | null | undefined): string {
  if (!t) return "No date";
  const day = plainDate(t.value.slice(0, t.precision === "year" ? 4 : t.precision === "month" ? 7 : 10));
  if (t.precision === "year") return `${day}, month not known`;
  if (t.precision === "month") return `${day}, day not known`;
  if (t.precision === "day") return day;
  return `${day}, ${t.value.slice(11, 16)}`;
}

/** "1988", "1988-07" or "1988-07-14" typed by the operator, as a DateAnswer; null if not a date. */
export function parseAnswer(text: string): DateAnswer | null {
  const s = text.trim();
  const m = /^(\d{4})(?:-(\d{1,2}))?(?:-(\d{1,2}))?$/.exec(s);
  if (!m) return null;
  const [, y, mo, d] = m;
  if (mo && (Number(mo) < 1 || Number(mo) > 12)) return null;
  if (d && (Number(d) < 1 || Number(d) > 31)) return null;
  if (d) return { value: `${y}-${mo.padStart(2, "0")}-${d.padStart(2, "0")}`, precision: "day" };
  if (mo) return { value: `${y}-${mo.padStart(2, "0")}`, precision: "month" };
  return { value: y, precision: "year" };
}

/** Where this photo sits among the photos with issues in the view, with steps back and on. */
export interface IssueNav {
  at: number;
  total: number;
  prev: () => void;
  next: () => void;
}

interface SingleProps {
  detail: PhotoDetail;
  onChanged: (ids: number[]) => void;
  onNext: () => void;
  nav?: IssueNav | null;
}

/** The box's heading for each kind of date question (Spec 7, Issues box). */
const REVIEW_TITLES: Record<string, string> = {
  dates_disagree: "The dates disagree",
  quick_look: "This date needs a quick look",
  clues_only: "This photo has no date of its own",
  nothing_says_when: "Nothing says when this was taken",
  before_1900: "This date is before 1900",
  spot_check: "A spot-check of this date",
};

/** Headings for the other issues, which are not date questions. */
const ISSUE_TITLES: Record<string, string> = {
  likely_duplicate: "This looks like a duplicate",
  similar_stack: "Several photos are almost the same",
  sidecar_conflict: "The photo and its notes file disagree",
  metadata_conflict: "The photo's details disagree",
  places_disagree: "The places disagree",
  underwater_check: "The underwater colours need a check",
};

const ISSUE_WHY: Record<string, string> = {
  likely_duplicate: "Another copy of this photo is in the archive. Keep the better one, or keep both.",
  similar_stack: "Shots taken moments apart. Keep all of them, or keep only the best.",
  sidecar_conflict: "The notes file (.xmp) beside the photo says something different from the photo itself.",
  metadata_conflict: "The details in the file and the ones saved for it do not match.",
  places_disagree: "The positions found for this photo are far apart.",
  underwater_check: "This photo was taken under water; its colours may need the underwater fix.",
};

const FLAG_WORDS: Partial<Record<DateFlag, string>> = {
  unset_clock: "Clock never set",
  impossible_date: "Impossible date",
  midnight: "Exactly midnight",
  batch_stamped_time: "Many with one time",
};

type Unit = "day" | "month" | "year";

/** The typed value of the Enter-the-date control, as a DateAnswer (or null when not complete). */
export function enteredAnswer(unit: Unit, value: string): DateAnswer | null {
  if (unit === "year") return /^\d{4}$/.test(value) ? { value, precision: "year" } : null;
  if (unit === "month") return /^\d{4}-\d\d$/.test(value) ? { value, precision: "month" } : null;
  return /^\d{4}-\d\d-\d\d$/.test(value) ? { value, precision: "day" } : null;
}

export function EnterDate({ unit, value, onUnit, onValue }: { unit: Unit; value: string; onUnit: (u: Unit) => void; onValue: (v: string) => void }) {
  return (
    <div className="enter-date">
      <div className="seg" role="group" aria-label="Day, month or year">
        {(["day", "month", "year"] as const).map((u) => (
          <button key={u} className={unit === u ? "on" : ""} aria-pressed={unit === u} onClick={() => onUnit(u)}>
            {u[0].toUpperCase() + u.slice(1)}
          </button>
        ))}
      </div>
      <input
        className="input"
        aria-label="The date"
        type={unit === "day" ? "date" : unit === "month" ? "month" : "number"}
        min={unit === "year" ? 1800 : undefined}
        max={unit === "year" ? 2100 : undefined}
        placeholder={unit === "year" ? "Year" : undefined}
        value={value}
        onChange={(e) => onValue(e.target.value)}
        onKeyDown={(e) => e.stopPropagation()}
      />
    </div>
  );
}

export function IssuesBox({ detail, onChanged, onNext, nav }: SingleProps) {
  const { fail, notify } = useNotices();
  const issues = sortIssues(detail.issues);
  const id = detail.summary.photo_id;
  const [shown, setShown] = useState<string | null>(null);
  const worst = shown && issues.includes(shown) ? shown : issues[0];
  const [review, setReview] = useState<DateReview | null>(null);
  const [reviewError, setReviewError] = useState<string | null>(null);
  const [choice, setChoice] = useState<string>("suggested");
  const [typed, setTyped] = useState("");
  const [unit, setUnit] = useState<Unit>("day");
  const [entered, setEntered] = useState("");
  const [fixed, setFixed] = useState<string | null>(null);

  useEffect(() => {
    setShown(null);
  }, [id]);

  useEffect(() => {
    setReview(null);
    setReviewError(null);
    setChoice("suggested");
    setTyped("");
    setEntered("");
    setFixed(null);
    if (!worst || !DATE_ISSUES.has(worst)) return;
    let live = true;
    call("review/get_date_review", { photo_id: id })
      .then((r) => {
        if (!live) return;
        setReview(r);
        const suggested = r.answers.findIndex((a) => a.is_suggestion);
        setChoice(suggested >= 0 ? `a${suggested}` : r.answers.length ? "a0" : "enter");
      })
      .catch((e) => live && setReviewError(e?.plain ?? String(e)));
    return () => {
      live = false;
    };
  }, [id, worst]);

  if (!worst) return null;
  const tone = issueSeriousness(worst);
  const head = (
    <div className="issues-head">
      <span className="issues-count">
        <TriangleAlert size={15} strokeWidth={2.2} aria-hidden="true" />
        {issues.length} issue{issues.length === 1 ? "" : "s"} to fix
      </span>
      {nav && nav.total > 0 ? (
        <span className="issues-nav">
          <button className="icon-btn" aria-label="Previous photo with an issue" title="Previous photo with an issue" onClick={nav.prev}>
            <ChevronLeft size={14} aria-hidden="true" />
          </button>
          <span>
            {nav.at} of {nav.total}
          </span>
          <button className="icon-btn" aria-label="Next photo with an issue" title="Next photo with an issue (N)" onClick={nav.next}>
            <ChevronRight size={14} aria-hidden="true" />
          </button>
        </span>
      ) : (
        <button className="link" onClick={onNext} title="Next photo with an issue (N)">
          Next <ChevronRight size={13} aria-hidden="true" />
        </button>
      )}
    </div>
  );

  if (fixed) {
    return (
      <div className="issues-box done" role="region" aria-label="Issues">
        <div className="issues-title">
          <Check size={15} aria-hidden="true" /> {fixed}
        </div>
        <div className="row-gap">
          <button
            className="btn"
            onClick={async () => {
              try {
                await call("review/undo_last_decision", {});
                setFixed(null);
                onChanged([id]);
                notify("Undone", "info");
              } catch (e) {
                fail(e, "Undo");
              }
            }}
          >
            Undo
          </button>
          <button className="btn primary" onClick={onNext}>
            Next photo with an issue <span className="kbd">N</span>
          </button>
        </div>
      </div>
    );
  }

  const isDate = DATE_ISSUES.has(worst);
  const answers = review?.answers ?? [];
  const nothingSays = review?.issue === "nothing_says_when" || (isDate && review !== null && answers.length === 0);
  const pickedIndex = choice.startsWith("a") ? Number(choice.slice(1)) : -1;
  const picked = pickedIndex >= 0 ? answers[pickedIndex] : undefined;
  const typedAnswer = choice === "enter" ? enteredAnswer(unit, entered) : parseAnswer(typed);
  let buttonWords = "";
  if (choice === "nodate") buttonWords = "Mark as No date";
  else if (picked) buttonWords = `Use ${takenWords(picked.date)}`;
  else if (typedAnswer) buttonWords = `Use ${plainDate(typedAnswer.value)}`;
  else buttonWords = "Use this date";

  const save = async (kind: "answer" | "nodate") => {
    try {
      let words: string;
      if (kind === "nodate" || choice === "nodate") {
        await call("review/set_no_date", { photo_ids: [id] });
        words = "Marked as No date";
      } else if (picked) {
        if (picked.is_suggestion) await call("review/set_taken_date", { photo_ids: [id], use_suggestion: true });
        else await call("review/set_taken_date", { photo_ids: [id], evidence_id: picked.evidence_id });
        words = `Date set to ${takenWords(picked.date)}`;
      } else {
        if (!typedAnswer) {
          notify(
            choice === "enter" ? "Enter the day, the month or the year first." : "Type a year, a month or a day, such as 1988, 1988-07 or 1988-07-14.",
            "info",
          );
          return;
        }
        await call("review/set_taken_date", { photo_ids: [id], date: typedAnswer });
        words = `Date set to ${plainDate(typedAnswer.value)}`;
      }
      setFixed(words);
      onChanged([id]);
    } catch (e) {
      fail(e, "Fixing the date");
    }
  };

  const flagFor = (label: string, suggestion: boolean): string | null => {
    if (suggestion || !review) return null;
    if (/camera/i.test(label)) {
      for (const f of review.flags) if (FLAG_WORDS[f]) return FLAG_WORDS[f] ?? null;
    }
    return null;
  };

  const title = isDate ? (review ? REVIEW_TITLES[review.issue] ?? issueWords(worst) : issueWords(worst)) : ISSUE_TITLES[worst] ?? issueWords(worst);
  const why = isDate ? review?.why : ISSUE_WHY[worst];
  const question = isDate ? (nothingSays ? "Do you know the date?" : review?.question) : null;

  return (
    <div className={`issues-box ${tone}`} role="region" aria-label="Issues">
      {head}
      <div className="issues-title">{title}</div>
      {why && <div className="issues-why">{why}</div>}
      {question && <div className="issues-question">{question}</div>}
      {isDate ? (
        <>
          {reviewError && <div className="issues-why">The date suggestions could not be loaded: {reviewError}</div>}
          {nothingSays ? (
            <>
              <div className="answers" role="radiogroup" aria-label="Do you know the date?">
                <div className={`answer column${choice === "enter" ? " picked" : ""}`}>
                  <label className="answer-line">
                    <input type="radio" name={`ans-${id}`} checked={choice === "enter"} onChange={() => setChoice("enter")} />
                    <strong>Enter the date</strong>
                  </label>
                  {choice === "enter" && <EnterDate unit={unit} value={entered} onUnit={(u) => { setUnit(u); setEntered(""); }} onValue={setEntered} />}
                </div>
              </div>
              <div className="row-gap">
                {typedAnswer && (
                  <button className="btn primary" onClick={() => void save("answer")}>
                    {buttonWords}
                  </button>
                )}
                <button className="btn" onClick={() => void save("nodate")}>
                  No date
                </button>
              </div>
            </>
          ) : (
            <>
              <div className="answers" role="radiogroup" aria-label={question ?? "Which date is right?"}>
                {answers.map((a, i) => {
                  const flag = flagFor(a.label, a.is_suggestion);
                  return (
                    <label key={i} className={`answer${choice === `a${i}` ? " picked" : ""}`}>
                      <input type="radio" name={`ans-${id}`} checked={choice === `a${i}`} onChange={() => setChoice(`a${i}`)} />
                      <span className="answer-text">
                        <strong>{takenWords(a.date)}</strong>
                        <span className="muted">{a.label}</span>
                      </span>
                      {a.is_suggestion && <span className="tag-suggested">Suggested</span>}
                      {flag && <span className="tag-flag">{flag}</span>}
                    </label>
                  );
                })}
                <label className={`answer${choice === "other" ? " picked" : ""}`}>
                  <input type="radio" name={`ans-${id}`} checked={choice === "other"} onChange={() => setChoice("other")} />
                  <span className="answer-text">
                    <strong>Another date</strong>
                    {choice === "other" && (
                      <input
                        className="input"
                        aria-label="Another date"
                        placeholder="1988, 1988-07 or 1988-07-14"
                        value={typed}
                        onChange={(e) => setTyped(e.target.value)}
                        onKeyDown={(e) => e.stopPropagation()}
                      />
                    )}
                  </span>
                  {choice !== "other" && <span className="answer-hint">Day, month or year</span>}
                </label>
                {(worst === "no_date" || worst === "partial_date") && (
                  <label className={`answer${choice === "nodate" ? " picked" : ""}`}>
                    <input type="radio" name={`ans-${id}`} checked={choice === "nodate"} onChange={() => setChoice("nodate")} />
                    <span className="answer-text">
                      <strong>No date</strong>
                      <span className="muted">Nothing says when it was taken</span>
                    </span>
                  </label>
                )}
              </div>
              <button className="btn primary wide" onClick={() => void save("answer")}>
                {buttonWords}
              </button>
            </>
          )}
        </>
      ) : worst === "similar_stack" ? (
        <SimilarIssue photoId={id} onChanged={() => onChanged([id])} />
      ) : (
        <button
          className="btn primary wide"
          onClick={() =>
            worst === "underwater_check"
              ? window.dispatchEvent(new CustomEvent("pyphoto:menu", { detail: "review.underwater" }))
              : worst === "places_disagree"
                ? window.dispatchEvent(new CustomEvent("pyphoto:menu", { detail: "review.location" }))
                : openCopies(id)
          }
        >
          {worst === "underwater_check" ? "Open the underwater fix" : worst === "places_disagree" ? "Open location review" : "Compare side by side"}
        </button>
      )}
      {issues.length > 1 && (
        <ul className="issues-more">
          {issues
            .filter((i) => i !== worst)
            .map((i) => (
              <li key={i}>
                <span className={`dot ${issueSeriousness(i)}`} /> <span className="grow">{ISSUE_TITLES[i] ?? issueWords(i)}</span>
                <button className="link" onClick={() => setShown(i)}>
                  Show
                </button>
              </li>
            ))}
        </ul>
      )}
    </div>
  );
}

interface ManyProps {
  ids: number[];
  onChanged: (ids: number[]) => void;
}

/** Several photos selected: each kind of issue counted, and the suggested dates applied at once. */
export function IssuesSummary({ ids, onChanged }: ManyProps) {
  const { fail, notify } = useNotices();
  const [counts, setCounts] = useState<{ withIssues: number[]; byKind: [string, number][] } | null>(null);
  const key = ids.join(",");

  useEffect(() => {
    let live = true;
    setCounts(null);
    const some = ids.slice(0, 100);
    Promise.all(some.map((photo_id) => call("filters/get_photo", { photo_id }).catch(() => null))).then((details) => {
      if (!live) return;
      const by = new Map<string, number>();
      const withIssues: number[] = [];
      for (const d of details) {
        if (!d || !d.issues.length) continue;
        withIssues.push(d.summary.photo_id);
        for (const i of d.issues) by.set(i, (by.get(i) ?? 0) + 1);
      }
      setCounts({ withIssues, byKind: sortIssues([...by.keys()]).map((k) => [k, by.get(k) ?? 0]) });
    });
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);

  if (!counts || !counts.withIssues.length) return null;
  const tone = issueSeriousness(counts.byKind[0][0]);
  const hasDateIssue = counts.byKind.some(([k]) => DATE_ISSUES.has(k));
  return (
    <div className={`issues-box ${tone}`} role="region" aria-label="Issues">
      <div className="issues-head">
        <span className="issues-count">
          <TriangleAlert size={15} strokeWidth={2.2} aria-hidden="true" />
          {counts.withIssues.length} of {ids.length} photos have issues
        </span>
      </div>
      <ul className="issues-counts">
        {counts.byKind.map(([k, n]) => (
          <li key={k}>
            <span className={`dot ${issueSeriousness(k)}`} /> {issueWords(k)} <span className="count">{n}</span>
          </li>
        ))}
      </ul>
      {!hasDateIssue ? (
        <button
          className="btn primary wide"
          onClick={() => {
            const stack = counts.byKind.some(([k]) => k === "similar_stack");
            if (stack) openStack(counts.withIssues[0]);
            else openCopies(counts.withIssues[0]);
          }}
        >
          Compare side by side
        </button>
      ) : (
      <button
        className="btn primary wide"
        onClick={async () => {
          try {
            const r = await call("review/set_taken_date", { photo_ids: counts.withIssues, use_suggestion: true });
            notify(
              `Suggested dates used for ${r.changed} photo${r.changed === 1 ? "" : "s"}${r.failed.length ? `; ${r.failed.length} had no suggestion` : ""}`,
              "done",
              {
                label: "Undo",
                run: () => void call("review/undo_last_decision", {}).then(() => onChanged(counts.withIssues)).catch((e) => fail(e, "Undo")),
              },
            );
            onChanged(counts.withIssues);
          } catch (e) {
            fail(e, "Using the suggested dates");
          }
        }}
      >
        Use the suggested dates for {counts.withIssues.length} photo{counts.withIssues.length === 1 ? "" : "s"}
      </button>
      )}
    </div>
  );
}
