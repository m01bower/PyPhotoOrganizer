/**
 * The Issues box (Spec 7): first in the details panel when a photo has a problem, saying what is
 * wrong in plain words. The worst issue comes first and colours the box (red, orange, yellow);
 * a good suggestion is already picked and the button says exactly what it will do. After a fix:
 * a green confirmation with Undo and a button to the next photo with an issue (N).
 * With several photos selected it counts each kind and can apply all the suggested dates at once.
 */
import { Check, ChevronLeft, ChevronRight, TriangleAlert } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { call } from "../api/client";
import { dateSourceWords } from "../api/dateWords";
import { issueSeriousness, issueWords, plainDate, sortIssues, standInLine, UNKNOWN_WORDS } from "../api/filters";
import type { DateAnswer, DateFlag, DateReview, DateUnknown, PhotoDetail, TakenDate } from "../api/types";
import { useNotices } from "../state/notices";
import { DatePicker, type DatePrecision } from "./DatePicker";
import { openCopies } from "../review/copies";
import { SimilarIssue } from "../similar/SimilarIssue";
import { IPhoneIssue } from "./IPhoneIssue";
import { SmallPictureIssue } from "./SmallPictureIssue";
import { DAMAGED_WHY, DamagedIssue } from "./DamagedIssue";
import { SidecarIssue } from "./SidecarIssue";
import { openStack } from "../similar/stacks";
import { waitingLevel } from "./PhotoCell";
import { photoStore } from "../state/photoStore";

export const DATE_ISSUES = new Set([
  "no_date", "partial_date", "dates_disagree", "before_1900", "midnight", "lone_date", "batch_stamped_time",
  "stale_sidecar", "sidecar_date_from_modified", "unset_clock", "impossible_date", "outlier", "date_waiting",
]);
/** Several photos selected: a date waiting in Quick review or Needs review with no other issue. */
const WAITING_WORDS = "Date waiting for a look";

export function takenWords(t: TakenDate | null | undefined): string {
  if (!t) return "No date";
  const day = plainDate(t.value.slice(0, t.precision === "year" ? 4 : t.precision === "month" ? 7 : 10));
  if (t.precision === "year") return `${day}, month not known`;
  if (t.precision === "month") return `${day}, day not known`;
  if (t.precision === "day") return day;
  return `${day}, ${t.value.slice(11, 16)}`;
}

/** A photo's date in words: a date a person decided is unknown says so (CC-082). */
export function photoDateWords(p: { taken: TakenDate | null; date_unknown?: DateUnknown | null } | null | undefined): string {
  if (!p) return "";
  return p.date_unknown ? UNKNOWN_WORDS[p.date_unknown] : takenWords(p.taken);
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
  /** Changes when D (Dates) is pressed: the date question opens on Another date (or Enter the date). */
  otherToken?: number;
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
  iphone_edits: "Edited on the iPhone and here",
  small_picture: "This is a small picture",
  damaged_file: "This file is damaged",
};

const ISSUE_WHY: Record<string, string> = {
  likely_duplicate: "Another copy of this photo is in the archive. Keep the better one, or keep both.",
  similar_stack: "Shots taken moments apart. Keep all of them, or keep only the best.",
  sidecar_conflict: "The notes file beside the photo says something different from the photo itself. Choose which to keep for each detail.",
  metadata_conflict: "The details in the file and the ones saved for it do not match.",
  places_disagree: "The positions found for this photo are far apart.",
  underwater_check: "This photo was taken under water; its colours may need the underwater fix.",
  iphone_edits: "Its iPhone edits changed since it was imported, and you changed the same thing here. Nothing was changed yet.",
  small_picture: "It was imported because it may be a real photo. Pictures this small are often thumbnails or copies sent by a messaging app.",
  damaged_file: DAMAGED_WHY,
};

const FLAG_WORDS: Partial<Record<DateFlag, string>> = {
  unset_clock: "Date/time never set",
  impossible_date: "Impossible date",
  midnight: "Exactly midnight",
  batch_stamped_time: "Many with one time",
};

type Unit = DatePrecision;

/** The typed value of the Enter-the-date control, as a DateAnswer (or null when not complete). */
export function enteredAnswer(unit: Unit, value: string): DateAnswer | null {
  if (unit === "year") return /^\d{4}$/.test(value) ? { value, precision: "year" } : null;
  if (unit === "month") return /^\d{4}-\d\d$/.test(value) ? { value, precision: "month" } : null;
  return /^\d{4}-\d\d-\d\d$/.test(value) ? { value, precision: "day" } : null;
}

export function IssuesBox({ detail, onChanged, onNext, nav, otherToken = 0 }: SingleProps) {
  const { fail, notify, forgetUndo } = useNotices();
  const issues = sortIssues(detail.issues);
  const id = detail.summary.photo_id;
  const [shown, setShown] = useState<string | null>(null);
  const worst = shown && issues.includes(shown) ? shown : issues[0];
  const [review, setReview] = useState<DateReview | null>(null);
  const [reviewError, setReviewError] = useState<string | null>(null);
  const [choice, setChoice] = useState<string>("suggested");
  const [unit, setUnit] = useState<Unit>("day");
  const [entered, setEntered] = useState("");
  const [unknown, setUnknown] = useState<DateUnknown | null>(null);
  const [fixed, setFixed] = useState<string | null>(null);
  /** D was pressed: open Another date once the suggestions are in. */
  const wantOther = useRef(false);
  const boxRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    setShown(null);
  }, [id]);

  useEffect(() => {
    setReview(null);
    setReviewError(null);
    setChoice("suggested");
    setEntered("");
    setUnknown(null);
    setFixed(null);
    if (!worst || !DATE_ISSUES.has(worst)) return;
    let live = true;
    call("review/get_date_review", { photo_id: id })
      .then((r) => {
        if (!live) return;
        setReview(r);
        const suggested = r.answers.findIndex((a) => a.is_suggestion);
        if (wantOther.current) {
          wantOther.current = false;
          setChoice(r.answers.length ? "other" : "enter");
        } else setChoice(suggested >= 0 ? `a${suggested}` : r.answers.length ? "a0" : "enter");
      })
      .catch((e) => live && setReviewError(e?.plain ?? String(e)));
    return () => {
      live = false;
    };
  }, [id, worst]);

  // D (Dates): the same choice as clicking Another date, the box brought into view.
  useEffect(() => {
    if (!otherToken) return;
    boxRef.current?.scrollIntoView?.({ block: "nearest" });
    if (review) setChoice(review.answers.length ? "other" : "enter");
    else wantOther.current = true;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [otherToken]);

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
                await call("review/undo_last_decision", { photo_ids: [id] });
                forgetUndo(`date.${id}`); // taken back here, so never twice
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
  const typedAnswer = enteredAnswer(unit, entered);
  let buttonWords = "";
  if (choice === "nodate") buttonWords = "Mark as No date";
  else if (picked) buttonWords = `Use ${takenWords(picked.date)}`;
  else if (unknown) buttonWords = "Date unknown";
  else if (typedAnswer) buttonWords = `Use ${plainDate(typedAnswer.value)}`;
  else buttonWords = "Use this date";

  const save = async (kind: "answer" | "nodate") => {
    try {
      let words: string;
      if (kind === "nodate" || choice === "nodate") {
        await call("review/set_no_date", { photo_ids: [id] });
        words = "Marked as No date";
      } else if (!picked && unknown) {
        await call("review/set_date_unknown", { photo_ids: [id], about: unknown });
        words = UNKNOWN_WORDS[unknown];
      } else if (picked) {
        if (picked.is_suggestion) await call("review/set_taken_date", { photo_ids: [id], use_suggestion: true });
        else await call("review/set_taken_date", { photo_ids: [id], evidence_id: picked.evidence_id });
        words = `Date set to ${takenWords(picked.date)}`;
      } else {
        if (!typedAnswer) {
          notify(
"Choose the day, the month or the year first, or type it, such as 1988, 1988-07 or 1988-07-14.", "info",
          );
          return;
        }
        await call("review/set_taken_date", { photo_ids: [id], date: typedAnswer });
        words = `Date set to ${plainDate(typedAnswer.value)}`;
      }
      setFixed(words);
      // The box goes once the date is settled; the confirmation and its Undo stay in the notices.
      notify(words, "done", {
        label: "Undo",
        run: () => call("review/undo_last_decision", { photo_ids: [id] }).then(() => onChanged([id])),
      }, { key: `date.${id}` });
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
  const why = isDate ? review?.why : worst === "damaged_file" && detail.damage ? `${detail.damage} Keep it as it is, or move it to Trash.` : ISSUE_WHY[worst];
  const question = isDate ? (nothingSays ? "Do you know the date?" : review?.question) : null;

  return (
    <div ref={boxRef} className={`issues-box ${tone}`} role="region" aria-label="Issues">
      {head}
      <div className="issues-title">{title}</div>
      {why && <div className="issues-why">{why}</div>}
      {isDate && review?.flags?.includes("unset_clock") && (
        <div className="issues-standin">
          <strong>Date/time never set</strong>
          {standInLine(review.evidence?.dates_found) && <div className="issues-why">{standInLine(review.evidence?.dates_found)}</div>}
        </div>
      )}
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
                  {choice === "enter" && <DatePicker precision={unit} value={entered} near={detail.summary.taken?.value} onChange={(v, p) => { setEntered(v); setUnit(p); }} unknown={unknown} onUnknown={setUnknown} />}
                </div>
              </div>
              <div className="row-gap">
                {(typedAnswer || unknown) && (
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
                        <span className="muted">{dateSourceWords(a.label)}</span>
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
                  </span>
                  {choice !== "other" && <span className="answer-hint">Day, month, year or unknown</span>}
                </label>
                {choice === "other" && (
                  <DatePicker
                    className="in-answers"
                    precision={unit}
                    value={entered}
                    near={review?.suggested?.value ?? detail.summary.taken?.value}
                    onChange={(v, p) => {
                      setEntered(v);
                      setUnit(p);
                    }}
                    unknown={unknown}
                    onUnknown={setUnknown}
                  />
                )}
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
      ) : worst === "damaged_file" ? (
        <DamagedIssue photoId={id} onChanged={() => onChanged([id])} />
      ) : worst === "iphone_edits" ? (
        <IPhoneIssue photoId={id} onChanged={() => onChanged([id])} />
      ) : worst === "small_picture" ? (
        <SmallPictureIssue photo={detail.summary} width={detail.width} height={detail.height} onChanged={() => onChanged([id])} />
      ) : worst === "sidecar_conflict" ? (
        <SidecarIssue photoId={id} onChanged={() => onChanged([id])} />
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
  /** Changes when the photos changed in the engine, so their issues are counted again. */
  refresh?: number;
}

const plural = (n: number, one: string, many: string) => (n === 1 ? one : many);

/** What "Use the suggested dates" did, in plain words: "Set 8 dates. 2 photos had no suggested date and
 * were left as they were." */
export function suggestedWords(changed: number, failed: { reason: string }[]): string {
  const none = failed.filter((f) => /suggest|limit/i.test(f.reason)).length;
  const other = failed.length - none;
  const words = [`Set ${changed} ${plural(changed, "date", "dates")}.`];
  if (none) words.push(`${none} ${plural(none, "photo had no suggested date and was left as it was", "photos had no suggested date and were left as they were")}.`);
  if (other) words.push(`${other} ${plural(other, "photo could not be changed", "photos could not be changed")}.`);
  return words.join(" ");
}

/** How many of the chosen photos have an issue: only the first 100 are looked into for their kinds, so with more
 * the photos' own marks are counted. */
function issuesCount(ids: number[], looked: number): number {
  if (ids.length <= 100) return looked;
  return ids.filter((id) => {
    const p = photoStore.get(id);
    return !!p && (p.has_issue || waitingLevel(p) !== null);
  }).length;
}

/** Several photos selected: each kind of issue counted, and the suggested dates applied at once. */
export function IssuesSummary({ ids, onChanged, refresh = 0 }: ManyProps) {
  const { fail, notify } = useNotices();
  const [counts, setCounts] = useState<{ withIssues: number[]; withDateIssues: number[]; byKind: [string, number][] } | null>(null);
  const key = `${ids.join(",")}|${refresh}`;

  useEffect(() => {
    let live = true;
    setCounts(null);
    const some = ids.slice(0, 100);
    Promise.all(some.map((photo_id) => call("filters/get_photo", { photo_id }).catch(() => null))).then((details) => {
      if (!live) return;
      const by = new Map<string, number>();
      const withIssues: number[] = [];
      const withDateIssues: number[] = [];
      for (const d of details) {
        if (!d?.summary) continue;
        // A date waiting in Quick review or Needs review is a date question too, with or without an issue.
        const waiting = waitingLevel(d.summary) !== null;
        if (waiting || d.issues.some((i) => DATE_ISSUES.has(i))) withDateIssues.push(d.summary.photo_id);
        if (waiting && !d.issues.length) by.set("date_waiting", (by.get("date_waiting") ?? 0) + 1);
        if (!d.issues.length && !waiting) continue;
        withIssues.push(d.summary.photo_id);
        for (const i of d.issues) by.set(i, (by.get(i) ?? 0) + 1);
      }
      // More selected than were looked at (100): every selected photo is offered; the engine skips the
      // ones already decided and names the ones with no suggestion.
      if (ids.length > some.length && withDateIssues.length) withDateIssues.splice(0, withDateIssues.length, ...ids);
      setCounts({ withIssues, withDateIssues, byKind: sortIssues([...by.keys()]).map((k) => [k, by.get(k) ?? 0]) });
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
          {issuesCount(ids, counts.withIssues.length).toLocaleString()} of {ids.length.toLocaleString()} photos have issues
        </span>
      </div>
      <ul className="issues-counts">
        {counts.byKind.map(([k, n]) => (
          <li key={k}>
            <span className={`dot ${issueSeriousness(k)}`} /> {k === "date_waiting" ? WAITING_WORDS : issueWords(k)} <span className="count">{n}</span>
          </li>
        ))}
      </ul>
      {!hasDateIssue && !counts.byKind.some(([k]) => k === "similar_stack" || k === "likely_duplicate") ? (
        // the notes-file and other questions are answered one photo at a time (CC-074)
        <div className="issues-why">Click one of these photos to see what needs a look and choose what to keep.</div>
      ) : !hasDateIssue ? (
        <button
          className="btn primary wide"
          onClick={() => {
            const stack = counts.byKind.find(([k]) => k === "similar_stack");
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
          // Each photo gets its own suggested date (a day, a month or a year), in one step that one Undo takes back.
          const dated = counts.withDateIssues;
          try {
            const r = await call("review/set_taken_date", { photo_ids: dated, use_suggestion: true });
            notify(
              suggestedWords(r.changed, r.failed),
              r.changed ? "done" : "info",
              r.changed
                ? { label: "Undo", run: () => call("review/undo_last_decision", { photo_ids: dated }).then(() => onChanged(dated)) }
                : undefined,
            );
            onChanged(dated);
          } catch (e) {
            fail(e, "Using the suggested dates");
          }
        }}
      >
        Use the suggested dates for {counts.withDateIssues.length} photo{counts.withDateIssues.length === 1 ? "" : "s"}
      </button>
      )}
    </div>
  );
}
