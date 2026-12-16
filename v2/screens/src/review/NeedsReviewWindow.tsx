/**
 * Needs review (Spec 7): one decision settles a whole group, not photo by photo. The date lists
 * (Quick review, Needs review, Problems, No idea, Before 1900, Spot-check) are on the left with
 * their counts, then the other lists the engine reports (places, notes files, duplicates, similar
 * photos). The groups of the chosen list are in the middle, the open one with every photo ticked:
 * untick a photo and it stays in the list for its own decision. The question and its answers are on
 * the right, the suggestion already picked, the button saying exactly what it does.
 *
 * Keys: up and down change group, Enter accepts, L leaves the group for later (screen only: the
 * photos stay waiting), N goes to the next group, Space opens the large view, Esc closes.
 * Every decision is one Undo step. Controls are never greyed out: one that cannot act says why.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { call, photoImage } from "../api/client";
import { plainDate } from "../api/filters";
import type { DateAnswer, DateReview, GroupBy, PhotoSummary, ReviewCounts, ReviewGroup, ReviewPhoto, ReviewQueue, TreeNode } from "../api/types";
import { parseAnswer, takenWords } from "../components/IssuesBox";
import { jobFailures, waitForJob } from "../import/engine";
import { useNotices } from "../state/notices";
import { FLAG_WORDS, GROUP_BY, GROUP_BY_WORDS, QUEUES, plural, shiftWords } from "./words";
import "./review.css";
import { BackToPhotos } from "../components/BackToPhotos";

/** The other Needs review lists, by the name the engine gives them (Spec 3, System filters). */
export type OtherList = "Places disagree" | "Notes files disagree" | "Duplicates" | "Similar photos" | "Underwater check";
const OTHER: OtherList[] = ["Places disagree", "Notes files disagree", "Duplicates", "Similar photos", "Underwater check"];

interface Props {
  onClose: () => void;
  /** Another list chosen on the left: Photo Review opens its own window for it. */
  onOther: (list: OtherList, node: TreeNode | null) => void;
  /** Compare a photo with its notes file (merge view of kind sidecar_conflict). */
  onCompareSidecar: (photoId: number) => void;
  onOpenLarge: (ids: number[], start: number) => void;
  /** Dates changed: Photo Review reloads its grid. */
  onChanged: () => void;
  /** Bumped by Photo Review after a compare finishes, to reload the lists. */
  refreshToken?: number;
}

type Choice = "suggested" | "shift" | "keep" | "other" | "nodate" | `a${number}`;

function defaultChoice(queue: ReviewQueue, g: ReviewGroup | undefined): Choice {
  if (queue === "spot_check") return "keep";
  if (g?.shift) return "shift";
  if (g?.suggested) return "suggested";
  return "other";
}

/** A found date as a typed answer, for giving it to several photos at once. */
function answerOf(value: string, precision: string): DateAnswer {
  if (precision === "year") return { value: value.slice(0, 4), precision: "year" };
  if (precision === "month") return { value: value.slice(0, 7), precision: "month" };
  return { value: value.slice(0, 10), precision: "day" };
}

export function NeedsReviewWindow({ onClose, onOther, onCompareSidecar, onOpenLarge, onChanged, refreshToken = 0 }: Props) {
  const { notify, fail } = useNotices();
  const [counts, setCounts] = useState<ReviewCounts | null>(null);
  const [others, setOthers] = useState<TreeNode[]>([]);
  const [queue, setQueue] = useState<ReviewQueue | null>(null);
  const [pane, setPane] = useState<"dates" | "sidecars">("dates");
  const [groupBy, setGroupBy] = useState<GroupBy>("folder");
  const [groups, setGroups] = useState<ReviewGroup[] | null>(null);
  const [total, setTotal] = useState<number | null>(null);
  const [later, setLater] = useState<Set<string>>(new Set());
  const [index, setIndex] = useState(0);
  const [photos, setPhotos] = useState<ReviewPhoto[] | null>(null);
  const [unticked, setUnticked] = useState<Set<number>>(new Set());
  const [focusId, setFocusId] = useState<number | null>(null);
  const [review, setReview] = useState<DateReview | null>(null);
  const [choice, setChoice] = useState<Choice>("other");
  const [typed, setTyped] = useState("");
  const [busy, setBusy] = useState(false);
  const [token, setToken] = useState(0);

  // Counts for the left: the date lists from review, the other lists from the Needs review tree.
  useEffect(() => {
    let live = true;
    call("review/get_review_counts", {})
      .then((c) => {
        if (!live) return;
        setCounts(c);
        setQueue((q) => q ?? QUEUES.find((x) => c[x.key] > 0)?.key ?? "needs_review");
      })
      .catch((e) => {
        if (!live) return;
        setQueue((q) => q ?? "needs_review");
        fail(e, "Counting what needs review");
      });
    call("filters/list_tree_nodes", { tree: "needs_review", page_size: 100 })
      .then((p) => live && setOthers(p.items.filter((n) => (OTHER as string[]).includes(n.label))))
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [token, refreshToken, fail]);

  // The groups of the chosen list.
  useEffect(() => {
    if (!queue) return;
    let live = true;
    setGroups(null);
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
  }, [queue, groupBy, token, refreshToken, fail]);

  // Groups left for later go to the end.
  const ordered = useMemo(() => {
    const all = groups ?? [];
    return [...all.filter((g) => !later.has(g.group_id)), ...all.filter((g) => later.has(g.group_id))];
  }, [groups, later]);
  const current = ordered[Math.min(index, Math.max(0, ordered.length - 1))] as ReviewGroup | undefined;
  const currentId = current?.group_id ?? null;

  // The open group's photos, all ticked.
  useEffect(() => {
    setPhotos(null);
    setUnticked(new Set());
    setTyped("");
    if (!currentId) return;
    let live = true;
    call("review/list_review_photos", { group_id: currentId, page_size: 500 })
      .then((p) => {
        if (!live) return;
        setPhotos(p.items);
        setFocusId(p.items[0]?.photo.photo_id ?? null);
      })
      .catch((e) => {
        if (!live) return;
        setPhotos([]);
        fail(e, "Opening the group");
      });
    return () => {
      live = false;
    };
  }, [currentId, fail]);

  useEffect(() => setChoice(defaultChoice(queue ?? "needs_review", current)), [current, queue]);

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
  const answers = useMemo(() => (review?.answers ?? []).filter((a) => !a.is_suggestion || !current?.suggested), [review, current]);
  const typedAnswer = parseAnswer(typed);
  const n = ticked.length;
  const forN = `for ${plural(n, "photo")}`;

  let buttonWords: string;
  if (choice === "suggested") buttonWords = current?.suggested ? `Use ${takenWords(current.suggested)} ${forN}` : "Use the suggested date";
  else if (choice === "shift") buttonWords = `Move ${plural(n, "photo")}`;
  else if (choice === "keep") buttonWords = `The date is right ${forN}`;
  else if (choice === "nodate") buttonWords = `There is no date ${forN}`;
  else if (choice === "other") buttonWords = typedAnswer ? `Use ${plainDate(typedAnswer.value)} ${forN}` : "Use this date";
  else {
    const a = answers[Number(choice.slice(1))];
    buttonWords = a ? `Use ${takenWords(a.date)} ${forN}` : "Use this date";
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

  const undo = useCallback(async () => {
    try {
      await call("review/undo_last_decision", {});
      notify("Undone", "info");
      onChanged();
      setToken((t) => t + 1);
    } catch (e) {
      fail(e, "Undo");
    }
  }, [notify, fail, onChanged]);

  const accept = useCallback(async () => {
    if (busy) return;
    if (!current) {
      notify("Nothing waits in this list. Choose another list on the left.", "info");
      return;
    }
    if (!n) {
      notify("Every photo is unticked. Tick the photos this answer is for.", "info");
      return;
    }
    let run: () => Promise<{ changed: number; failed: { reason: string }[] }>;
    let done: string;
    if (choice === "suggested") {
      if (!current.suggested) {
        notify("This group has no suggested date. Choose another answer or type a date.", "info");
        return;
      }
      run = () => call("review/set_taken_date", { photo_ids: ticked, use_suggestion: true });
      done = `${takenWords(current.suggested)} used`;
    } else if (choice === "shift") {
      if (!current.shift) {
        notify("No clock correction was found for this group. Choose another answer.", "info");
        return;
      }
      const shift = current.shift;
      run = async () => {
        const end = await waitForJob(await call("review/start_time_shift", { photo_ids: ticked, shift }));
        if (end.state !== "succeeded") throw new Error(jobFailures(end)[0] ?? `The move ended: ${end.state}`);
        const r = end.result as { changed?: number } | null;
        return { changed: r?.changed ?? 0, failed: jobFailures(end).map((reason) => ({ reason })) };
      };
      done = shiftWords(shift).replace(/^Move/, "Moved");
    } else if (choice === "keep") {
      run = () => call("review/remove_from_spot_check", { photo_ids: ticked });
      done = "Checked";
    } else if (choice === "nodate") {
      run = () => call("review/set_no_date", { photo_ids: ticked });
      done = "Marked as No date";
    } else if (choice === "other") {
      if (!typedAnswer) {
        notify("Type a year, a month or a day, such as 1988, 1988-07 or 1988-07-14.", "info");
        return;
      }
      run = () => call("review/set_taken_date", { photo_ids: ticked, date: typedAnswer });
      done = `${plainDate(typedAnswer.value)} used`;
    } else {
      const a = answers[Number(choice.slice(1))];
      if (!a) return;
      if (a.is_suggestion) run = () => call("review/set_taken_date", { photo_ids: ticked, use_suggestion: true });
      else if (n === 1 && a.evidence_id !== null) run = () => call("review/set_taken_date", { photo_ids: ticked, evidence_id: a.evidence_id });
      else run = () => call("review/set_taken_date", { photo_ids: ticked, date: answerOf(a.date.value, a.date.precision) });
      done = `${takenWords(a.date)} used`;
    }
    setBusy(true);
    try {
      const r = await run();
      const failedWords = r.failed.length ? `; ${plural(r.failed.length, "photo")} could not: ${r.failed[0].reason}` : "";
      notify(`${done} for ${plural(r.changed, "photo")}${failedWords}`, r.failed.length ? "warn" : "done", { label: "Undo", run: () => void undo() });
      onChanged();
      setToken((t) => t + 1);
    } catch (e) {
      fail(e, "Settling the group");
    } finally {
      setBusy(false);
    }
  }, [busy, current, n, choice, ticked, typedAnswer, answers, notify, fail, onChanged, undo]);

  const openLarge = useCallback(() => {
    const ids = (photos ?? []).map((p) => p.photo.photo_id);
    if (!ids.length) {
      notify("Open a group first; Space shows its photos large.", "info");
      return;
    }
    onOpenLarge(ids, focusId ?? ids[0]);
  }, [photos, focusId, onOpenLarge, notify]);

  const keyState = useRef({ goTo, index, accept, leaveForLater, openLarge, onClose });
  keyState.current = { goTo, index, accept, leaveForLater, openLarge, onClose };
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (document.querySelector(".large-view, .compare-view, .similar-back, .modal-back")) return;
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
  const groupCount = groups?.length ?? 0;
  const photoCount = groups?.reduce((s, g) => s + g.photo_count, 0) ?? 0;

  const pickOther = (label: OtherList) => {
    if (label === "Notes files disagree") setPane("sidecars");
    else onOther(label, others.find((o) => o.label === label) ?? null);
  };

  return (
    <div className="rv-window" role="dialog" aria-label="Needs review">
      <header className="rv-top">
        <BackToPhotos onBack={onClose} escHint />
        <strong>Needs review</strong>
        {counts && <span className="muted">{plural(counts.total, "photo")} waiting</span>}
        <span className="spacer" />
        <span className="keys">
          <span><span className="kbd">↑</span> <span className="kbd">↓</span> Change group</span>
          <span><span className="kbd">Enter</span> Accept</span>
          <span><span className="kbd">L</span> Later</span>
          <span><span className="kbd">Space</span> Full view</span>
        </span>
        <button className="btn ghost" aria-label="Close" onClick={onClose}>
          ×
        </button>
      </header>
      <div className="rv-main">
        <nav className="rv-lists" aria-label="Lists">
          <h3>Dates</h3>
          {QUEUES.map((q) => (
            <button
              key={q.key}
              className={`rv-list-item${pane === "dates" && queue === q.key ? " on" : ""}`}
              onClick={() => {
                setPane("dates");
                setQueue(q.key);
                setIndex(0);
              }}
            >
              <span>{q.label}</span>
              <span className="count">{counts ? counts[q.key].toLocaleString("en-GB") : ""}</span>
            </button>
          ))}
          <h3>Other things to look at</h3>
          {OTHER.map((label) => {
            const node = others.find((o) => o.label === label);
            return (
              <button key={label} className={`rv-list-item${label === "Notes files disagree" && pane === "sidecars" ? " on" : ""}`} onClick={() => pickOther(label)}>
                <span>{label}</span>
                <span className="count">{node ? node.count.toLocaleString("en-GB") : ""}</span>
              </button>
            );
          })}
          <h3>Group by</h3>
          <select className="input" aria-label="Group by" value={groupBy} onChange={(e) => setGroupBy(e.target.value as GroupBy)}>
            {GROUP_BY.map((g) => (
              <option key={g.key} value={g.key}>
                {g.label}
              </option>
            ))}
          </select>
        </nav>
        {pane === "sidecars" ? (
          <SidecarList node={others.find((o) => o.label === "Notes files disagree") ?? null} onCompare={onCompareSidecar} refreshToken={refreshToken + token} />
        ) : (
          <section className="rv-middle" aria-label="Groups">
            <div className="rv-head">
              <span>
                <strong>{queueInfo?.label ?? "Needs review"}</strong>{" "}
                <span className="muted">
                  {groups ? `${plural(photoCount, "photo")} in ${plural(total ?? groupCount, "group")}` : "Loading…"}
                </span>
              </span>
              <span className="muted">{queueInfo?.why}</span>
            </div>
            {groups && !ordered.length && <p className="rv-empty">Nothing waits in this list. Choose another list on the left.</p>}
            {ordered.map((g, i) => {
              const open = g.group_id === currentId;
              return (
                <div key={g.group_id} className={`rv-group${open ? " open" : ""}`}>
                  <button className="rv-group-head" aria-expanded={open} onClick={() => setIndex(i)}>
                    <span>{open ? "▾" : "›"}</span>
                    <strong>{g.heading}</strong>
                    <span className="muted">
                      {GROUP_BY_WORDS[g.group_by]}, {plural(g.photo_count, "photo")}
                    </span>
                    {later.has(g.group_id) && <span className="later">Left for later</span>}
                    <span className="spacer" />
                    <span>{g.shift ? shiftWords(g.shift) : g.suggested ? takenWords(g.suggested) : "No suggestion"}</span>
                  </button>
                  {open && (
                    <>
                      <div className="row-split" style={{ padding: "4px 10px 0" }}>
                        <span className="muted">Untick a photo to keep it for its own decision.</span>
                        <span className="spacer" />
                        <button className="link" onClick={() => setUnticked(unticked.size ? new Set() : new Set((photos ?? []).map((p) => p.photo.photo_id)))}>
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
                    </>
                  )}
                </div>
              );
            })}
            {total !== null && groups && total > groups.length && (
              <p className="muted">and {plural(total - groups.length, "more group")}; they come up as these are settled.</p>
            )}
          </section>
        )}
        <aside className="rv-panel" aria-label="Decision">
          {pane === "sidecars" ? (
            <div className="rv-box">
              <div className="title">Which details are right?</div>
              <span className="muted">The photo and its notes file (.xmp) say different things. Compare shows them side by side; you choose each detail.</span>
            </div>
          ) : !current ? (
            <div className="rv-box">
              <div className="title">Nothing to decide here</div>
              <span className="muted">Choose another list on the left.</span>
            </div>
          ) : (
            <>
              {focusId !== null && photos?.length ? (
                <img
                  alt="The photo"
                  style={{ width: "100%", borderRadius: 6, cursor: "zoom-in" }}
                  src={photoImage((photos.find((p) => p.photo.photo_id === focusId) ?? photos[0]).photo, "medium")}
                  onDoubleClick={openLarge}
                />
              ) : null}
              <div className="rv-box">
                <div className="dr-line">
                  <span className="title">{current.question}</span>
                  <span className="muted">{plural(n, "photo")}</span>
                </div>
                {review?.why && <span className="muted">{review.why}</span>}
                <div className="answers" role="radiogroup" aria-label={current.question}>
                  {queue === "spot_check" && (
                    <Answer id="keep" choice={choice} setChoice={setChoice} title="The date is right" note="Keep the date it has" />
                  )}
                  {current.shift && (
                    <Answer id="shift" choice={choice} setChoice={setChoice} title={shiftWords(current.shift)} note="Each photo keeps its own time" suggested />
                  )}
                  {current.suggested && (
                    <Answer id="suggested" choice={choice} setChoice={setChoice} title={takenWords(current.suggested)} note="The date most of the group would get" suggested={!current.shift} />
                  )}
                  {answers.map((a, i) => (
                    <Answer key={i} id={`a${i}`} choice={choice} setChoice={setChoice} title={takenWords(a.date)} note={a.label} suggested={a.is_suggestion} />
                  ))}
                  <label className={`answer${choice === "other" ? " picked" : ""}`}>
                    <input type="radio" name="rv-answer" checked={choice === "other"} onChange={() => setChoice("other")} />
                    <span className="answer-text">
                      <strong>Another date</strong>
                      {choice === "other" ? (
                        <input className="input" aria-label="Another date" placeholder="1988, 1988-07 or 1988-07-14" value={typed} onChange={(e) => setTyped(e.target.value)} />
                      ) : (
                        <span className="muted">Day, month or year</span>
                      )}
                    </span>
                  </label>
                </div>
                <button className="btn primary wide" onClick={() => void accept()}>
                  {busy ? "Working…" : buttonWords}
                </button>
                <div className="rv-row-split">
                  <button className="btn" onClick={() => setChoice("nodate")}>
                    There is no date
                  </button>
                  <button className="btn" onClick={leaveForLater}>
                    Leave for later <span className="kbd">L</span>
                  </button>
                </div>
              </div>
              {review && (
                <div className="rv-box">
                  <div className="dr-line">
                    <strong>What the app found</strong>
                    <span className="muted">{review.date_score !== null ? `Date score ${review.date_score}` : ""}</span>
                  </div>
                  <div className="rv-facts">
                    {review.answers.map((a, i) => (
                      <FactRow key={i} label={a.label} value={takenWords(a.date)} />
                    ))}
                    {review.flags.map((f) => (
                      <FactRow key={f} label="Warning" value={FLAG_WORDS[f]} bad />
                    ))}
                  </div>
                </div>
              )}
            </>
          )}
        </aside>
      </div>
    </div>
  );
}

function FactRow({ label, value, bad }: { label: string; value: string; bad?: boolean }) {
  return (
    <>
      <span className="muted">{label}</span>
      <span className={bad ? "bad" : ""}>{value}</span>
    </>
  );
}

function Answer({ id, choice, setChoice, title, note, suggested }: { id: Choice; choice: Choice; setChoice: (c: Choice) => void; title: string; note: string; suggested?: boolean }) {
  return (
    <label className={`answer${choice === id ? " picked" : ""}`}>
      <input type="radio" name="rv-answer" checked={choice === id} onChange={() => setChoice(id)} />
      <span className="answer-text">
        <strong>{title}</strong>
        <span className="muted">{note}</span>
      </span>
      {suggested && <span className="tag-suggested">Suggested</span>}
    </label>
  );
}

function ReviewThumb({ item, ticked, focused, onTick, onFocus, onOpen }: {
  item: ReviewPhoto;
  ticked: boolean;
  focused: boolean;
  onTick: (on: boolean) => void;
  onFocus: () => void;
  onOpen: () => void;
}) {
  const changes = item.will_get && item.current && item.will_get.value !== item.current.value;
  return (
    <div className={`rv-thumb${ticked ? "" : " off"}${focused ? " focused" : ""}`}>
      <img alt={item.photo.file_name} src={photoImage(item.photo, "small")} onClick={onFocus} onDoubleClick={onOpen} />
      <input type="checkbox" aria-label={`Include ${item.photo.file_name}`} checked={ticked} onChange={(e) => onTick(e.target.checked)} />
      {changes ? (
        <>
          <span className="old">{takenWords(item.current)}</span>
          <span className="new">{takenWords(item.will_get)}</span>
        </>
      ) : (
        <span className={item.will_get ? "new" : "muted"}>{takenWords(item.will_get ?? item.current)}</span>
      )}
    </div>
  );
}

/** Notes files disagree: each photo opens side by side with its notes file. */
function SidecarList({ node, onCompare, refreshToken }: { node: TreeNode | null; onCompare: (id: number) => void; refreshToken: number }) {
  const { fail } = useNotices();
  const [items, setItems] = useState<PhotoSummary[] | null>(null);
  useEffect(() => {
    if (!node) {
      setItems([]);
      return;
    }
    let live = true;
    call("filters/get_node_filter", { node_ref: node.node_ref })
      .then((filter) => call("filters/list_photos", { filter, page_size: 500 }))
      .then((p) => live && setItems(p.items))
      .catch((e) => {
        if (!live) return;
        setItems([]);
        fail(e, "Listing the notes files that disagree");
      });
    return () => {
      live = false;
    };
  }, [node, refreshToken, fail]);
  return (
    <section className="rv-middle" aria-label="Notes files disagree">
      <div className="rv-head">
        <strong>Notes files disagree</strong>
        <span className="muted">A photo and its notes file say different things. Nothing changes until you finish in compare.</span>
      </div>
      {items === null ? (
        <p className="rv-empty">Loading…</p>
      ) : !items.length ? (
        <p className="rv-empty">No notes files disagree with their photos.</p>
      ) : (
        <div className="dp-cards">
          {items.map((p) => (
            <div key={p.photo_id} className="dp-card">
              <span className="dp-photo">
                <img alt={p.file_name} src={photoImage(p, "small")} />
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
      )}
    </section>
  );
}
