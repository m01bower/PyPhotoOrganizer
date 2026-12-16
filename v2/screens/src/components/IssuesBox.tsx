/**
 * The Issues box (Spec 7): first in the details panel when a photo has a problem, saying what is
 * wrong in plain words. The worst issue comes first and colours the box (red, orange, yellow);
 * a good suggestion is already picked and the button says exactly what it will do. After a fix:
 * a green confirmation with Undo and a button to the next photo with an issue (N).
 * With several photos selected it counts each kind and can apply all the suggested dates at once.
 */
import { useEffect, useState } from "react";
import { call } from "../api/client";
import { issueSeriousness, issueWords, plainDate, sortIssues } from "../api/filters";
import type { DateAnswer, DateReview, PhotoDetail, TakenDate } from "../api/types";
import { useNotices } from "../state/notices";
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

interface SingleProps {
  detail: PhotoDetail;
  onChanged: (ids: number[]) => void;
  onNext: () => void;
}

export function IssuesBox({ detail, onChanged, onNext }: SingleProps) {
  const { fail, notify } = useNotices();
  const issues = sortIssues(detail.issues);
  const worst = issues[0];
  const id = detail.summary.photo_id;
  const [review, setReview] = useState<DateReview | null>(null);
  const [reviewError, setReviewError] = useState<string | null>(null);
  const [choice, setChoice] = useState<string>("suggested");
  const [typed, setTyped] = useState("");
  const [fixed, setFixed] = useState<string | null>(null);

  useEffect(() => {
    setReview(null);
    setReviewError(null);
    setChoice("suggested");
    setTyped("");
    setFixed(null);
    if (!worst || !DATE_ISSUES.has(worst)) return;
    let live = true;
    call("review/get_date_review", { photo_id: id })
      .then((r) => {
        if (!live) return;
        setReview(r);
        const suggested = r.answers.findIndex((a) => a.is_suggestion);
        setChoice(suggested >= 0 ? `a${suggested}` : r.answers.length ? "a0" : "other");
      })
      .catch((e) => live && setReviewError(e?.plain ?? String(e)));
    return () => {
      live = false;
    };
  }, [id, worst]);

  if (!worst) return null;
  const tone = issueSeriousness(worst);

  if (fixed) {
    return (
      <div className="issues-box done" role="region" aria-label="Issues">
        <div className="issues-title">✓ {fixed}</div>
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

  const answers = review?.answers ?? [];
  const pickedIndex = choice.startsWith("a") ? Number(choice.slice(1)) : -1;
  const picked = pickedIndex >= 0 ? answers[pickedIndex] : undefined;
  const typedAnswer = parseAnswer(typed);
  let buttonWords = "";
  if (choice === "nodate") buttonWords = "Mark as No date";
  else if (picked) buttonWords = `Use ${takenWords(picked.date)}`;
  else if (typedAnswer) buttonWords = `Use ${plainDate(typedAnswer.value)}`;
  else buttonWords = "Use this date";

  const apply = async () => {
    try {
      let words: string;
      if (choice === "nodate") {
        await call("review/set_no_date", { photo_ids: [id] });
        words = "Marked as No date";
      } else if (picked) {
        if (picked.is_suggestion) await call("review/set_taken_date", { photo_ids: [id], use_suggestion: true });
        else await call("review/set_taken_date", { photo_ids: [id], evidence_id: picked.evidence_id });
        words = `Date set to ${takenWords(picked.date)}`;
      } else {
        if (!typedAnswer) {
          notify("Type a year, a month or a day, such as 1988, 1988-07 or 1988-07-14.", "info");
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

  return (
    <div className={`issues-box ${tone}`} role="region" aria-label="Issues">
      <div className="issues-head">
        <span>⚠ {issues.length} issue{issues.length === 1 ? "" : "s"} to fix</span>
        <button className="link" onClick={onNext} title="Next photo with an issue (N)">
          Next ›
        </button>
      </div>
      <div className="issues-title">{review?.question ?? issueWords(worst)}</div>
      {review?.why && <div className="issues-why">{review.why}</div>}
      {DATE_ISSUES.has(worst) ? (
        <>
          {reviewError && <div className="issues-why">The date suggestions could not be loaded: {reviewError}</div>}
          <div className="answers" role="radiogroup" aria-label="Which date is right?">
            {answers.map((a, i) => (
              <label key={i} className={`answer${choice === `a${i}` ? " picked" : ""}`}>
                <input type="radio" name={`ans-${id}`} checked={choice === `a${i}`} onChange={() => setChoice(`a${i}`)} />
                <span className="answer-text">
                  <strong>{takenWords(a.date)}</strong>
                  <span className="muted">{a.label}</span>
                </span>
                {a.is_suggestion && <span className="tag-suggested">Suggested</span>}
              </label>
            ))}
            <label className={`answer${choice === "other" ? " picked" : ""}`}>
              <input type="radio" name={`ans-${id}`} checked={choice === "other"} onChange={() => setChoice("other")} />
              <span className="answer-text">
                <strong>Another date</strong>
                {choice === "other" ? (
                  <input
                    className="input"
                    aria-label="Another date"
                    placeholder="1988, 1988-07 or 1988-07-14"
                    value={typed}
                    onChange={(e) => setTyped(e.target.value)}
                    onKeyDown={(e) => e.stopPropagation()}
                  />
                ) : (
                  <span className="muted">Day, month or year</span>
                )}
              </span>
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
          <button className="btn primary wide" onClick={apply}>
            {buttonWords}
          </button>
        </>
      ) : (
        <button
          className="btn wide"
          onClick={() =>
            worst === "similar_stack"
              ? openStack(id)
              : notify("Compare side by side for copies is not built in the screens yet; it comes with Duplicates.", "info")
          }
        >
          Compare side by side
        </button>
      )}
      {issues.length > 1 && (
        <ul className="issues-more">
          {issues.slice(1).map((i) => (
            <li key={i}>
              <span className={`dot ${issueSeriousness(i)}`} /> {issueWords(i)}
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
  return (
    <div className={`issues-box ${tone}`} role="region" aria-label="Issues">
      <div className="issues-head">
        <span>
          ⚠ {counts.withIssues.length} of {ids.length} photos have issues
        </span>
      </div>
      <ul className="issues-counts">
        {counts.byKind.map(([k, n]) => (
          <li key={k}>
            <span className={`dot ${issueSeriousness(k)}`} /> {issueWords(k)} <span className="count">{n}</span>
          </li>
        ))}
      </ul>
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
    </div>
  );
}
