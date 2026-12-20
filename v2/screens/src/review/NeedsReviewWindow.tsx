/**
 * Needs review (Spec 7): one decision settles a whole group, not photo by photo. It opens in Photo
 * Review's own layout (ReviewPane): the sidebar's Needs review lists choose the list (Quick review,
 * Needs review, Problems, No idea, Before 1900, Spot-check, Notes files disagree), a tab names it,
 * the groups take the middle and the decision takes the details column.
 *
 * The open group shows every photo ticked, with the date it will get (a moved date shows the old
 * one crossed out above the new one); untick a photo and it stays in the list for its own decision.
 * Closed groups show a strip of their first photos, what holds them together and the suggestion.
 * The decision column shows the photo, the question with its answers (the suggestion already
 * picked, the button saying exactly what it does) and what the app found, with each date's points.
 * A camera batch whose clock was wrong is moved by one amount, each photo keeping its own time.
 *
 * Keys: up and down change group, Enter accepts, L leaves the group for later (screen only: the
 * photos stay waiting), N goes to the next group, Space opens the large view, Esc goes back.
 * Every decision is one Undo step. Controls are never greyed out: one that cannot act says why.
 */
import { dateSourceWords, sureWords } from "../api/dateWords";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ArrowDown, ArrowUp, ChevronDown, ChevronRight, Images, Maximize2 } from "lucide-react";
import { call, photoImage } from "../api/client";
import { Thumb } from "../components/Thumb";
import { UNKNOWN_CHOICES, plainDate } from "../api/filters";
import type { DateAnswer, DateReview, DateUnknown, GroupBy, PhotoSummary, ReviewCounts, ReviewGroup, ReviewPhoto, ReviewQueue, ShiftRow, TreeNode } from "../api/types";
import { suggestedWords, takenWords } from "../components/IssuesBox";
import { jobFailures, waitForJob } from "../import/engine";
import { useNotices } from "../state/notices";
import { EmptyState, runMenu, useLibraryCount } from "./EmptyState";
import { KeyHint, ReviewPane } from "./ReviewPane";
import { FLAG_WORDS, GROUP_BY, GROUP_BY_WORDS, QUEUES, foundVerdict, plural, shiftShort, shiftWords, shortDate, sourceWords, tabWords } from "./words";
import "./review.css";
import { reasonsWords } from "../state/failureWords";
import { keepsOwnKeys, windowOver } from "../state/keyScope";
import { DatePicker } from "../components/DatePicker";

/** The other Needs review lists, by the name the engine gives them (Spec 3, System filters). */
export type OtherList = "Places disagree" | "Notes files disagree" | "Duplicates" | "Similar photos" | "Underwater check";

/** Closed groups shown below the open one before "and N more groups". */
const SHOWN = 6;

interface Props {
  /** The list shown; null: the first list with photos waiting. */
  queue?: ReviewQueue | null;
  /** Notes files disagree instead of a date list. */
  sidecars?: boolean;
  /** A list was chosen here (the list picker, shown when the sidebar is hidden, or the first list on opening). */
  onQueue?: (q: ReviewQueue) => void;
  /** Show a list picker in the heading: the sidebar, which normally chooses the list, is hidden. */
  showLists?: boolean;
  onClose: () => void;
  /** Another list chosen in the picker: Photo Review opens its own view for it. */
  onOther: (list: OtherList, node: TreeNode | null) => void;
  /** Compare a photo with its notes file (merge view of kind sidecar_conflict). */
  onCompareSidecar: (photoId: number) => void;
  onOpenLarge: (ids: number[], start: number) => void;
  /** Dates changed: Photo Review reloads its grid. */
  onChanged: () => void;
  /** Bumped by Photo Review after a compare finishes, to reload the lists. */
  refreshToken?: number;
}

type Choice = "suggested" | "shift" | "other" | `a${number}`;
type Exactness = "day" | "month" | "year";

function defaultChoice(g: ReviewGroup | undefined): Choice {
  if (g?.shift) return "shift";
  if (g?.suggested && !g.suggested.is_limit) return "suggested";
  return "other";
}

/** A found date as a typed answer, for giving it to several photos at once. */
function answerOf(value: string, precision: string): DateAnswer {
  if (precision === "year") return { value: value.slice(0, 4), precision: "year" };
  if (precision === "month") return { value: value.slice(0, 7), precision: "month" };
  return { value: value.slice(0, 10), precision: "day" };
}

/** The typed date as an answer, or null while it is not a whole day, month or year. */
export function typedAnswer(exact: Exactness, text: string): DateAnswer | null {
  const s = text.trim();
  if (exact === "year") return /^\d{4}$/.test(s) ? { value: s, precision: "year" } : null;
  if (exact === "month") return /^\d{4}-\d\d$/.test(s) ? { value: s, precision: "month" } : null;
  return /^\d{4}-\d\d-\d\d$/.test(s) ? { value: s, precision: "day" } : null;
}

export function NeedsReviewWindow({ queue: wanted = null, sidecars = false, onQueue, showLists = false, onClose, onOther, onCompareSidecar, onOpenLarge, onChanged, refreshToken = 0 }: Props) {
  const { notify, fail } = useNotices();
  const [counts, setCounts] = useState<ReviewCounts | null>(null);
  const [firstQueue, setFirstQueue] = useState<ReviewQueue | null>(null);
  const queue = wanted ?? firstQueue;
  const [groupBy, setGroupBy] = useState<GroupBy>(queue === "problems" ? "camera_batch" : "folder");
  const [groups, setGroups] = useState<ReviewGroup[] | null>(null);
  const [total, setTotal] = useState<number | null>(null);
  const [later, setLater] = useState<Set<string>>(new Set());
  const [index, setIndex] = useState(0);
  const [photos, setPhotos] = useState<ReviewPhoto[] | null>(null);
  const [moved, setMoved] = useState<Map<number, ShiftRow>>(new Map());
  const [strips, setStrips] = useState<Record<string, PhotoSummary[]>>({});
  const [unticked, setUnticked] = useState<Set<number>>(new Set());
  const [focusId, setFocusId] = useState<number | null>(null);
  const [review, setReview] = useState<DateReview | null>(null);
  const [choice, setChoice] = useState<Choice>("other");
  const [exact, setExact] = useState<Exactness>("day");
  const [typed, setTyped] = useState("");
  // "Date unknown" chosen in the date picker (CC-082): Before 1900, Old photo or No idea at all.
  const [unknown, setUnknown] = useState<DateUnknown | null>(null);
  const [busy, setBusy] = useState(false);
  const [token, setToken] = useState(0);

  // How many wait in each list; on opening with no list chosen, the first list with photos.
  useEffect(() => {
    let live = true;
    call("review/get_review_counts", {})
      .then((c) => {
        if (!live) return;
        setCounts(c);
        setFirstQueue((q) => q ?? QUEUES.find((x) => c[x.key] > 0)?.key ?? "needs_review");
      })
      .catch((e) => {
        if (!live) return;
        setFirstQueue((q) => q ?? "needs_review");
        fail(e, "Counting what needs review");
      });
    return () => {
      live = false;
    };
  }, [token, refreshToken, fail]);

  useEffect(() => {
    if (!wanted && firstQueue) onQueue?.(firstQueue);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [firstQueue]);

  // A new list starts at its first group, grouped the way its photos usually belong together.
  useEffect(() => {
    setIndex(0);
    setLater(new Set());
    setGroupBy(queue === "problems" ? "camera_batch" : "folder");
  }, [queue]);

  // The groups of the chosen list.
  const listed = useRef("");
  useEffect(() => {
    if (!queue || sidecars) return;
    let live = true;
    // Another list, or an answer given here, starts anew; a change elsewhere leaves the open group as it is.
    const key = JSON.stringify([queue, groupBy, token]);
    if (listed.current !== key) setGroups(null);
    listed.current = key;
    call("review/list_review_groups", { filter: { queue }, group_by: groupBy, page_size: 200 })
      .then((p) => {
        if (!live) return;
        setGroups(p.items);
        setTotal(p.total ?? null);
      })
      .catch((e) => {
        if (!live) return;
        setGroups([]);
        fail(e, "Listing the groups");
      });
    return () => {
      live = false;
    };
  }, [queue, sidecars, groupBy, token, refreshToken, fail]);

  // Groups left for later go to the end.
  const ordered = useMemo(() => {
    const all = groups ?? [];
    return [...all.filter((g) => !later.has(g.group_id)), ...all.filter((g) => later.has(g.group_id))];
  }, [groups, later]);
  const at = Math.min(index, Math.max(0, ordered.length - 1));
  const current = ordered[at] as ReviewGroup | undefined;
  const currentId = current?.group_id ?? null;
  const shown = ordered.slice(0, Math.max(SHOWN + 1, at + 1));

  // The open group's photos, all ticked; a camera batch also gets each photo's moved date.
  useEffect(() => {
    setPhotos(null);
    setMoved(new Map());
    setUnticked(new Set());
    setTyped("");
    setUnknown(null);
    if (!currentId) return;
    let live = true;
    const shift = current?.shift ?? null;
    call("review/list_review_photos", { group_id: currentId, filter: queue ? { queue } : undefined, page_size: 500 })
      .then(async (p) => {
        if (!live) return;
        setPhotos(p.items);
        setFocusId(p.items[0]?.photo.photo_id ?? null);
        if (shift && p.items.length) {
          const pv = await call("review/preview_time_shift", { photo_ids: p.items.map((x) => x.photo.photo_id), shift, page_size: 500 });
          if (live) setMoved(new Map(pv.rows.items.map((r) => [r.photo_id, r])));
        }
      })
      .catch((e) => {
        if (!live) return;
        setPhotos((ph) => ph ?? []);
        fail(e, "Opening the group");
      });
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [currentId, queue, token, fail]);

  // A strip of photos for each closed group shown.
  const stripKey = shown.map((g) => g.group_id).join(",");
  useEffect(() => {
    const need = shown.filter((g) => g.group_id !== currentId && !strips[g.group_id]);
    if (!need.length) return;
    let live = true;
    Promise.all(
      need.map((g) =>
        call("review/list_review_photos", { group_id: g.group_id, filter: queue ? { queue } : undefined, page_size: 5 })
          .then((p) => [g.group_id, p.items.map((x) => x.photo)] as const)
          .catch(() => [g.group_id, [] as PhotoSummary[]] as const),
      ),
    ).then((got) => live && setStrips((s) => ({ ...s, ...Object.fromEntries(got) })));
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [stripKey, currentId]);
  useEffect(() => setStrips({}), [token, refreshToken, queue, groupBy]);

  // eslint-disable-next-line react-hooks/exhaustive-deps -- the same group read again keeps the answer being chosen
  useEffect(() => setChoice(defaultChoice(current)), [currentId, token]);

  // What the app found for the focused photo: its dates and their sources.
  useEffect(() => {
    setReview(null);
    if (focusId === null) return;
    let live = true;
    call("review/get_date_review", { photo_id: focusId })
      .then((r) => live && setReview(r))
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [focusId]);

  const ticked = useMemo(() => (photos ?? []).map((p) => p.photo.photo_id).filter((id) => !unticked.has(id)), [photos, unticked]);
  const answers = useMemo(
    () => (current?.shift ? [] : (review?.answers ?? []).filter((a) => !a.is_suggestion && a.date.value !== current?.suggested?.value)),
    [review, current],
  );
  const typedDate = typedAnswer(exact, typed);
  // A group whose photos each get a different date (a folder of phone photos, each dated by its own
  // file name): the suggestion is each photo's own date, never one date for all.
  const ownDates = !current?.shift && !!current?.suggested && !current.suggested.is_limit && !!photos?.some((p) => p.will_get?.value !== current.suggested?.value);
  const n = ticked.length;
  const forN = `for ${plural(n, "photo")}`;
  const noIdea = queue === "no_idea" && !current?.shift && !(current?.suggested && !current.suggested.is_limit) && !answers.length;
  const cameraClash = review?.evidence?.dates_found?.some((d) => d.family === "camera" && d.is_conflict) ?? false;

  let buttonWords: string;
  if (choice === "suggested")
    buttonWords = current?.suggested ? `${current.shift ? "Keep the camera dates" : ownDates ? "Use each photo's own date" : `Use ${shortDate(current.suggested)}`} ${forN}` : "Use the suggested date";
  else if (choice === "shift") buttonWords = `Move ${plural(n, "photo")}`;
  else if (choice === "other") buttonWords = unknown ? `Date unknown ${forN}` : typedDate ? `Use ${plainDate(typedDate.value)} ${forN}` : "Use this date";
  else {
    const a = answers[Number(choice.slice(1))];
    buttonWords = a ? `Use ${shortDate(a.date)} ${forN}` : "Use this date";
  }

  const goTo = useCallback((i: number) => setIndex(Math.max(0, Math.min(i, Math.max(0, ordered.length - 1)))), [ordered.length]);

  const leaveForLater = useCallback(() => {
    if (!current) {
      notify("There is no group to leave for later.", "info");
      return;
    }
    setLater((s) => new Set(s).add(current.group_id));
    notify(`${current.heading} is left for later; its photos stay in the list.`, "info");
  }, [current, notify]);

  const undo = useCallback(async (ids: number[]) => {
    await call("review/undo_last_decision", { photo_ids: ids });
    onChanged();
    setToken((t) => t + 1);
  }, [onChanged]);

  const settle = useCallback(
    async (run: () => Promise<{ changed: number; failed: { reason: string }[] }>, done: string, ids: number[]) => {
      setBusy(true);
      try {
        const r = await run();
        const failedWords = r.failed.length ? `; ${plural(r.failed.length, "photo")} could not: ${reasonsWords(r.failed)}` : "";
        notify(`${done} for ${plural(r.changed, "photo")}${failedWords}`, r.failed.length ? "warn" : "done", r.changed ? { label: "Undo", run: () => undo(ids) } : undefined);
        onChanged();
        setToken((t) => t + 1);
      } catch (e) {
        fail(e, "Settling the group");
      } finally {
        setBusy(false);
      }
    },
    [notify, fail, onChanged, undo],
  );

  /** Quick review: every photo in the list takes its own suggested date, in one step that one Undo takes back. */
  const acceptAll = useCallback(async () => {
    if (busy) return;
    setBusy(true);
    try {
      const ids: number[] = [];
      let cursor: string | null = null;
      do {
        const page: { items: ReviewPhoto[]; next_cursor: string } = await call("review/list_review_photos", { filter: { queue: "quick_review" }, cursor, page_size: 1000 });
        ids.push(...page.items.map((p) => p.photo.photo_id));
        cursor = page.next_cursor || null;
      } while (cursor);
      if (!ids.length) {
        notify("Nothing waits in Quick review.", "info");
        return;
      }
      let changed = 0;
      const failed: { reason: string }[] = [];
      for (let i = 0; i < ids.length; i += 10_000) {
        const r = await call("review/set_taken_date", { photo_ids: ids.slice(i, i + 10_000), use_suggestion: true });
        changed += r.changed;
        failed.push(...r.failed);
      }
      notify(suggestedWords(changed, failed), changed ? "done" : "info", changed ? { label: "Undo", run: () => undo(ids) } : undefined);
      onChanged();
      setToken((t) => t + 1);
    } catch (e) {
      fail(e, "Accepting the suggested dates");
    } finally {
      setBusy(false);
    }
  }, [busy, notify, fail, onChanged, undo]);

  const noDate = useCallback(() => {
    if (busy) return;
    if (!current || !n) {
      notify(current ? "Every photo is unticked. Tick the photos that have no date." : "Nothing waits in this list.", "info");
      return;
    }
    void settle(() => call("review/set_no_date", { photo_ids: ticked }), "Marked as No date", ticked);
  }, [busy, current, n, ticked, settle, notify]);

  const accept = useCallback(async () => {
    if (busy) return;
    if (!current) {
      notify("Nothing waits in this list. Choose another list in the sidebar.", "info");
      return;
    }
    if (!n) {
      notify("Every photo is unticked. Tick the photos this answer is for.", "info");
      return;
    }
    if (choice === "suggested") {
      if (!current.suggested) {
        notify("This group has no suggested date. Choose another answer or enter a date.", "info");
        return;
      }
      if (queue === "spot_check") return settle(() => call("review/remove_from_spot_check", { photo_ids: ticked }), "Checked", ticked);
      return settle(() => call("review/set_taken_date", { photo_ids: ticked, use_suggestion: true }), ownDates ? "Each photo's own date used" : `${takenWords(current.suggested)} used`, ticked);
    }
    if (choice === "shift") {
      if (!current.shift) {
        notify("No clock correction was found for this group. Choose another answer.", "info");
        return;
      }
      const shift = current.shift;
      return settle(async () => {
        const end = await waitForJob(await call("review/start_time_shift", { photo_ids: ticked, shift }));
        if (end.state !== "succeeded") throw new Error(jobFailures(end)[0] ?? `The move ended: ${end.state}`);
        const r = end.result as { changed?: number } | null;
        return { changed: r?.changed ?? 0, failed: jobFailures(end).map((reason) => ({ reason })) };
      }, shiftWords(shift).replace(/^Move/, "Moved"), ticked);
    }
    if (choice === "other") {
      if (unknown) {
        const words = UNKNOWN_CHOICES.find((c) => c.about === unknown)?.words ?? "";
        return settle(() => call("review/set_date_unknown", { photo_ids: ticked, about: unknown }), `Date unknown (${words.toLowerCase()})`, ticked);
      }
      if (!typedDate) {
        notify(exact === "year" ? "Enter a year, such as 1988." : exact === "month" ? "Choose a month and year." : "Choose a day, or switch to Month or Year.", "info");
        return;
      }
      return settle(() => call("review/set_taken_date", { photo_ids: ticked, date: typedDate }), `${plainDate(typedDate.value)} used`, ticked);
    }
    const a = answers[Number(choice.slice(1))];
    if (!a) return;
    if (n === 1 && a.evidence_id !== null) return settle(() => call("review/set_taken_date", { photo_ids: ticked, evidence_id: a.evidence_id }), `${takenWords(a.date)} used`, ticked);
    return settle(() => call("review/set_taken_date", { photo_ids: ticked, date: answerOf(a.date.value, a.date.precision) }), `${takenWords(a.date)} used`, ticked);
  }, [busy, current, n, choice, queue, ticked, typedDate, exact, unknown, answers, notify, settle]);

  const openLarge = useCallback(() => {
    const ids = (photos ?? []).map((p) => p.photo.photo_id);
    if (!ids.length) {
      notify("Open a group first; Space shows its photos large.", "info");
      return;
    }
    onOpenLarge(ids, focusId ?? ids[0]);
  }, [photos, focusId, onOpenLarge, notify]);

  const keyState = useRef({ goTo, index: at, accept, leaveForLater, openLarge, onClose });
  keyState.current = { goTo, index: at, accept, leaveForLater, openLarge, onClose };
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (keepsOwnKeys(e) || windowOver('.rv-pane[aria-label="Needs review"]')) return;
      const t = e.target as HTMLElement | null;
      const typing = !!t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT");
      const st = keyState.current;
      e.stopPropagation(); // Photo Review's grid keys wait while Needs review is open
      if (typing && !(e.key === "Enter" && t?.getAttribute("type") !== "checkbox") && e.key !== "Escape") return;
      const k = e.key.toLowerCase();
      let handled = true;
      if (e.ctrlKey || e.metaKey || e.altKey) handled = false;
      else if (e.key === "Escape") st.onClose();
      else if (e.key === "ArrowDown" || k === "n") st.goTo(st.index + 1);
      else if (e.key === "ArrowUp") st.goTo(st.index - 1);
      else if (e.key === "Enter") void st.accept();
      else if (k === "l") st.leaveForLater();
      else if (e.key === " ") st.openLarge();
      else handled = false;
      if (handled) e.preventDefault();
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, []);

  const queueInfo = QUEUES.find((q) => q.key === queue);
  const groupCount = total ?? groups?.length ?? 0;
  const photoCount = groups?.reduce((s, g) => s + g.photo_count, 0) ?? 0;
  const restGroups = ordered.slice(shown.length);
  const restPhotos = restGroups.reduce((s, g) => s + g.photo_count, 0);
  const restCount = restGroups.length + Math.max(0, (total ?? 0) - (groups?.length ?? 0));

  const picker = showLists && (
    <select
      className="input"
      aria-label="List"
      value={sidecars ? "sidecars" : queue ?? ""}
      onChange={(e) => {
        if (e.target.value === "sidecars") onOther("Notes files disagree", null);
        else onQueue?.(e.target.value as ReviewQueue);
      }}
    >
      {QUEUES.map((q) => (
        <option key={q.key} value={q.key}>
          {q.label} {counts ? `(${counts[q.key]})` : ""}
        </option>
      ))}
      <option value="sidecars">Notes files disagree</option>
    </select>
  );

  if (sidecars) {
    return (
      <ReviewPane
        label="Needs review"
        tab={tabWords({ kind: "sidecars" })}
        onClose={onClose}
        head={
          <>
            <strong className="rv-title">Notes files disagree</strong>
            <span className="spacer" />
            {picker}
          </>
        }
        why="A photo and its notes file say different things. Nothing changes until you finish in compare."
        asideLabel="Decision"
        aside={
          <div className="rv-box">
            <div className="title">Which details are right?</div>
            <span className="muted">The photo and its notes file (.xmp) say different things. Compare shows them side by side; you choose each detail.</span>
          </div>
        }
      >
        <SidecarList onCompare={onCompareSidecar} refreshToken={refreshToken + token} />
      </ReviewPane>
    );
  }

  return (
    <ReviewPane
      label="Needs review"
      tab={tabWords({ kind: "queue", queue: queue ?? "needs_review" })}
      onClose={onClose}
      head={
        <>
          <strong className="rv-title">{queueInfo?.label ?? "Needs review"}</strong>
          <span className="muted">{groups ? `${plural(photoCount, "photo")} in ${plural(groupCount, "group")}` : "Loading…"}</span>
          {queue === "quick_review" && !sidecars && (counts?.quick_review ?? 0) > 0 && (
            <button className="btn primary rv-accept-all" onClick={() => void acceptAll()}>
              {counts?.quick_review === 1 ? "Accept the suggested date" : `Accept all ${counts?.quick_review.toLocaleString()} suggested dates`}
            </button>
          )}
          {picker}
          <span className="spacer" />
          <label className="rv-groupby muted">
            Group by{" "}
            <select className="input" aria-label="Group by" value={groupBy} onChange={(e) => setGroupBy(e.target.value as GroupBy)}>
              {GROUP_BY.map((g) => (
                <option key={g.key} value={g.key}>
                  {g.label}
                </option>
              ))}
            </select>
          </label>
          <KeyHint keys={[<ArrowUp key="u" size={11} aria-label="Up" />, <ArrowDown key="d" size={11} aria-label="Down" />]}>Change group</KeyHint>
          <KeyHint keys={["Enter"]}>Accept</KeyHint>
          <KeyHint keys={["L"]}>Later</KeyHint>
          <KeyHint keys={["Space"]}>Full view</KeyHint>
        </>
      }
      why={queueInfo?.why}
      asideLabel="Decision"
      aside={
        !current ? (
          <div className="empty-aside">{groups ? "Nothing to decide here" : "Loading…"}</div>
        ) : (
          <>
            {focusId !== null && photos?.length ? (
              <div className="preview rv-preview">
                <img alt="The photo" src={photoImage((photos.find((p) => p.photo.photo_id === focusId) ?? photos[0]).photo, "medium")} onDoubleClick={openLarge} />
                <button className="preview-btn" aria-label="Open large" title="Open large (Space)" onClick={openLarge}>
                  <Maximize2 size={14} aria-hidden="true" />
                </button>
              </div>
            ) : null}
            <div className="rv-box rv-question">
              <div className="dr-line">
                <span className="title">{noIdea ? "Do you know the date?" : current.shift ? "Move all of them by the same amount?" : ownDates ? "Are these dates right?" : current.question}</span>
                <span className="muted rv-n">{plural(n, "photo")}</span>
              </div>
              <span className="rv-why-text">{ownDates ? "Each photo has its own clue: the date under each one comes from its own file name or file date." : whyWords(current, review, noIdea)}</span>
              {noIdea ? (
                <DateEntry exact={exact} setExact={setExact} value={typed} setValue={setTyped} unknown={unknown} setUnknown={setUnknown} near={current.suggested?.value} onSubmit={() => void accept()} onCancel={onClose} />
              ) : (
                <div className="answers" role="radiogroup" aria-label={current.question}>
                  {current.shift && <Answer id="shift" choice={choice} setChoice={setChoice} title={shiftShort(current.shift)} note="Each photo keeps its own time" tag="Suggested" />}
                  {current.suggested && !current.suggested.is_limit && (
                    <Answer
                      id="suggested"
                      choice={choice}
                      setChoice={setChoice}
                      title={current.shift ? "Keep the camera dates" : ownDates ? "Each photo's own date" : queue === "spot_check" ? `${takenWords(current.suggested)} is right` : takenWords(current.suggested)}
                      note={current.shift ? takenWords(current.suggested) : ownDates ? "The date under each photo" : sourceWords(current.suggested)}
                      tag={current.shift ? (review?.flags.includes("unset_clock") ? "Date/time never set" : cameraClash ? "Clash" : undefined) : "Suggested"}
                      bad={!!current.shift}
                    />
                  )}
                  {answers.map((a, i) => {
                    const clash = review?.evidence?.dates_found?.some((d) => d.value === a.date.value && d.is_conflict);
                    return <Answer key={i} id={`a${i}`} choice={choice} setChoice={setChoice} title={takenWords(a.date)} note={dateSourceWords(a.label)} tag={clash ? "Clash" : undefined} bad={clash} />;
                  })}
                  <label className={`answer${choice === "other" ? " picked" : ""}`}>
                    <input type="radio" name="rv-answer" checked={choice === "other"} onChange={() => setChoice("other")} />
                    <span className="answer-text">
                      <strong>Another date</strong>
                    </span>
                    {choice !== "other" && <span className="muted rv-tag-plain">Day, month, year or unknown</span>}
                  </label>
                  {choice === "other" && <DateEntry exact={exact} setExact={setExact} value={typed} setValue={setTyped} unknown={unknown} setUnknown={setUnknown} near={current.suggested?.value} onSubmit={() => void accept()} onCancel={onClose} />}
                </div>
              )}
              {(!noIdea || typedDate || unknown) && (
                <button className="btn primary wide" onClick={() => void accept()}>
                  {busy ? "Working…" : buttonWords}
                </button>
              )}
              <div className="rv-row-split">
                {!current.shift && (
                  <button className="btn" onClick={noDate}>
                    There is no date
                  </button>
                )}
                <button className="btn" onClick={leaveForLater}>
                  Leave for later <span className="kbd">L</span>
                </button>
              </div>
            </div>
            {review && <Found review={review} />}
          </>
        )
      }
    >
      {groups && !ordered.length && <EmptyList queue={queue} counts={counts} onQueue={onQueue} />}
      {shown.map((g) => {
        const i = ordered.indexOf(g);
        const open = g.group_id === currentId;
        const kind = `${GROUP_BY_WORDS[g.group_by]}, ${plural(g.photo_count, "photo")}`;
        const right = g.shift ? shiftShort(g.shift) : g.suggested ? (g.suggested.is_limit ? "No suggestion" : takenWords(g.suggested).replace(", month not known", "").replace(", day not known", "")) : "No suggestion";
        if (!open) {
          return (
            <button key={g.group_id} className="rv-group closed" aria-expanded={false} onClick={() => setIndex(i)}>
              <ChevronRight size={14} className="rv-chev" aria-hidden="true" />
              <span className="rv-strip">
                {(strips[g.group_id] ?? []).map((p) => (
                  <Thumb key={p.photo_id} photo={p} size="small" inline />
                ))}
              </span>
              <span className="rv-group-words">
                <strong>{pathWords(g.heading)}</strong>
                <span className="muted">
                  {kind}
                  {later.has(g.group_id) && (
                    <>
                      {" · "}
                      <span className="later">Left for later</span>
                    </>
                  )}
                </span>
              </span>
              <span className="spacer" />
              <span className="rv-group-right">{right}</span>
            </button>
          );
        }
        return (
          <div key={g.group_id} className="rv-group open">
            <div className="rv-group-head">
              <button className="rv-fold" aria-expanded onClick={() => setIndex(i)} aria-label={g.heading}>
                <ChevronDown size={14} aria-hidden="true" />
              </button>
              <strong>{pathWords(g.heading)}</strong>
              <span className="muted">{kind}</span>
              {later.has(g.group_id) && <span className="later">Left for later</span>}
              <span className="spacer" />
              <button
                className="link"
                title="Untick a photo and it stays in the list for its own decision"
                onClick={() => setUnticked(unticked.size ? new Set() : new Set((photos ?? []).map((p) => p.photo.photo_id)))}
              >
                {unticked.size ? "Tick all" : "Untick all"}
              </button>
            </div>
            {photos === null ? (
              <p className="rv-empty">Loading…</p>
            ) : (
              <div className="rv-thumbs">
                {photos.map((p) => (
                  <ReviewThumb
                    key={p.photo.photo_id}
                    item={p}
                    move={moved.get(p.photo.photo_id) ?? null}
                    ticked={!unticked.has(p.photo.photo_id)}
                    focused={focusId === p.photo.photo_id}
                    onTick={(on) =>
                      setUnticked((s) => {
                        const next = new Set(s);
                        if (on) next.delete(p.photo.photo_id);
                        else next.add(p.photo.photo_id);
                        return next;
                      })
                    }
                    onFocus={() => setFocusId(p.photo.photo_id)}
                    onOpen={() => onOpenLarge(photos.map((x) => x.photo.photo_id), p.photo.photo_id)}
                  />
                ))}
              </div>
            )}
          </div>
        );
      })}
      {restCount > 0 && (
        <p className="rv-more muted">
          and {plural(restCount, "more group")}
          {restPhotos ? `, ${plural(restPhotos, "photo")}` : ""}
        </p>
      )}
    </ReviewPane>
  );
}

/** A folder path in the boards' words: "Laptop › Scans › Greece 1987". */
function pathWords(heading: string): string {
  return heading.replace(/\s*[/\\]\s*/g, " › ");
}

/** Why the question is asked, in plain words. */
function whyWords(g: ReviewGroup, review: DateReview | null, noIdea: boolean): string {
  if (g.shift) {
    const ref = review?.evidence?.dates_found?.find((d) => d.family === "gps" && !d.is_conflict);
    return `The camera clock was wrong. ${ref ? "The GPS times of these photos show" : "The photos around them show"} how far it is out.`;
  }
  if (noIdea) {
    const limit = g.suggested?.is_limit ? ` They were taken before ${plainDate(g.suggested.value)}, when the files were saved.` : "";
    return `Nothing says when these were taken.${limit}`;
  }
  return review?.why ?? "";
}

/** What the app found: each date with where it came from and its points (or Clash, or Taken before this). */
function Found({ review }: { review: DateReview }) {
  const rows = review.evidence?.dates_found ?? [];
  return (
    <div className="rv-box rv-found">
      <div className="rv-found-head">
        <strong>What the app found</strong>
        <span className="muted">{review.date_score !== null ? sureWords(review.date_score) : ""}</span>
      </div>
      <div className="rv-found-rows">
        {rows.map((r, i) => {
          const v = foundVerdict(r);
          return (
            <div key={i} className="rv-found-row">
              <span className="muted">{dateSourceWords(r.label)}</span>
              <span className={r.is_conflict ? "bad" : ""}>{takenWords({ value: r.value, precision: r.precision, source: r.family })}</span>
              <span className={v.bad ? "bad" : "muted"}>{v.text}</span>
            </div>
          );
        })}
        {!rows.length &&
          review.answers.map((a, i) => (
            <div key={`a${i}`} className="rv-found-row">
              <span className="muted">{dateSourceWords(a.label)}</span>
              <span>{takenWords(a.date)}</span>
              <span />
            </div>
          ))}
        {review.flags.map((f) => (
          <div key={f} className="rv-found-row">
            <span className="muted">Warning</span>
            <span className="bad">{FLAG_WORDS[f]}</span>
            <span />
          </div>
        ))}
      </div>
    </div>
  );
}

/** Enter the date: Day, Month or Year, then the date at that exactness, or Date unknown with "About when?"
 * (the shared date picker). */
function DateEntry({ exact, setExact, value, setValue, unknown, setUnknown, near, onSubmit, onCancel }: { exact: Exactness; setExact: (e: Exactness) => void; value: string; setValue: (v: string) => void; unknown: DateUnknown | null; setUnknown: (about: DateUnknown | null) => void; near?: string | null; onSubmit: () => void; onCancel: () => void }) {
  return (
    <div className="rv-date-entry">
      <strong>Enter the date</strong>
      <DatePicker
        precision={exact}
        value={value}
        near={near}
        onChange={(v, p) => {
          setValue(v);
          setExact(p);
        }}
        onSubmit={onSubmit}
        onCancel={onCancel}
        unknown={unknown}
        onUnknown={setUnknown}
      />
    </div>
  );
}

function Answer({ id, choice, setChoice, title, note, tag, bad }: { id: Choice; choice: Choice; setChoice: (c: Choice) => void; title: string; note: string; tag?: string; bad?: boolean }) {
  return (
    <label className={`answer${choice === id ? " picked" : ""}`}>
      <input type="radio" name="rv-answer" checked={choice === id} onChange={() => setChoice(id)} />
      <span className="answer-text">
        <strong>{title}</strong>
        <span className="muted">{note}</span>
      </span>
      {tag && <span className={bad ? "rv-tag bad" : "rv-tag good"}>{tag}</span>}
    </label>
  );
}

function ReviewThumb({ item, move, ticked, focused, onTick, onFocus, onOpen }: {
  item: ReviewPhoto;
  move: ShiftRow | null;
  ticked: boolean;
  focused: boolean;
  onTick: (on: boolean) => void;
  onFocus: () => void;
  onOpen: () => void;
}) {
  const from = move?.old ?? item.current;
  // Only a limit (the day the file was saved): the photo gets no date from it, so it is never shown as one.
  const limit = !move && item.will_get?.is_limit ? item.will_get : null;
  const to = move?.new ?? (limit ? null : item.will_get);
  const changes = !!(to && from && to.value !== from.value);
  return (
    <div className={`rv-thumb${ticked ? "" : " off"}${focused ? " focused" : ""}`}>
      <span className="rv-thumb-pic">
        <Thumb photo={item.photo} size="small" alt={item.photo.file_name} onClick={onFocus} onDoubleClick={onOpen} />
        <input type="checkbox" aria-label={`Include ${item.photo.file_name}`} checked={ticked} onChange={(e) => onTick(e.target.checked)} />
      </span>
      {changes ? (
        <>
          <span className="old">{shortDate(from)}</span>
          <span className="new">{shortDate(to)}</span>
        </>
      ) : limit && !from ? (
        <span className="muted">before {shortDate(limit)}</span>
      ) : (
        <span className={to ? "new" : "muted"}>{shortDate(to ?? from)}</span>
      )}
    </div>
  );
}

/** Notes files disagree: each photo opens side by side with its notes file. */
function SidecarList({ onCompare, refreshToken }: { onCompare: (id: number) => void; refreshToken: number }) {
  const { fail } = useNotices();
  const [items, setItems] = useState<PhotoSummary[] | null>(null);
  useEffect(() => {
    let live = true;
    call("filters/list_tree_nodes", { tree: "needs_review", page_size: 100 })
      .then((p) => {
        const node = p.items.find((x) => x.label === "Notes files disagree");
        if (!node) return { items: [] as PhotoSummary[] };
        return call("filters/get_node_filter", { node_ref: node.node_ref }).then((filter) => call("filters/list_photos", { filter, page_size: 500 }));
      })
      .then((p) => live && setItems(p.items))
      .catch((e) => {
        if (!live) return;
        setItems([]);
        fail(e, "Listing the notes files that disagree");
      });
    return () => {
      live = false;
    };
  }, [refreshToken, fail]);
  if (items === null) return <p className="rv-empty">Loading…</p>;
  if (!items.length) return <p className="rv-empty">No notes files disagree with their photos.</p>;
  return (
    <div className="dp-cards">
      {items.map((p) => (
        <div key={p.photo_id} className="dp-card">
          <span className="dp-photo">
            <Thumb photo={p} size="small" alt={p.file_name} />
          </span>
          <span className="words">
            <strong>{p.file_name}</strong>
            <span className="muted">{takenWords(p.taken)}</span>
          </span>
          <button className="btn" onClick={() => onCompare(p.photo_id)}>
            Compare
          </button>
        </div>
      ))}
    </div>
  );
}

/** An empty list: no photos yet (Import…), or nothing left here and where photos still wait. */
function EmptyList({ queue, counts, onQueue }: { queue: ReviewQueue | null; counts: ReviewCounts | null; onQueue?: (q: ReviewQueue) => void }) {
  const library = useLibraryCount(counts);
  if (library === 0)
    return (
      <EmptyState
        icon={<Images size={30} strokeWidth={1.6} aria-hidden="true" />}
        title="No photos yet"
        actions={
          <button className="btn primary" onClick={() => runMenu("file.import")}>
            Import…
          </button>
        }
      >
        Import photos first. Any whose date needs a decision wait here, grouped so that one answer settles many.
      </EmptyState>
    );
  const other = counts ? QUEUES.find((q) => q.key !== queue && counts[q.key] > 0) : undefined;
  return (
    <EmptyState
      title="Nothing left to check here"
      actions={
        other && onQueue ? (
          <button className="btn" onClick={() => onQueue(other.key)}>
            Open {other.label} ({counts?.[other.key].toLocaleString()})
          </button>
        ) : undefined
      }
    >
      {other && counts
        ? `${plural(counts[other.key], "photo")} still ${counts[other.key] === 1 ? "waits" : "wait"} in ${other.label}.`
        : "Every date in this list has been settled. Photos that need a look after the next import show up here."}
    </EmptyState>
  );
}
