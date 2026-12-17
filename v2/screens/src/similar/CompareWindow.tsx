/**
 * Compare copies and similar photos (Spec 7; Spec 3, Comparing before choosing). Every photo of
 * the group side by side, one column each, more than four scroll sideways. Zoom is locked: zooming
 * or dragging one moves them all. Details sit under each photo, rows that differ highlighted and
 * blanks saying Blank. K keeps, D sends to Trash, O keeps only this one, I hides the details,
 * Enter finishes, Esc goes back, Space opens the large view.
 *
 * The right panel says what keeping will do before anything changes (the metadata merge's view,
 * C4). Nothing changes until Finish, which is one action with one Undo. The suggested pick is only
 * marked, never chosen for the operator. Controls are never greyed out: one that cannot act says why.
 */
import { useCallback, useEffect, useMemo, useRef, useState, type PointerEvent, type WheelEvent } from "react";
import { call, photoImage } from "../api/client";
import type { MergeKind, MergeView } from "../api/types";
import { ChevronLeft, Info, ZoomIn, ZoomOut } from "lucide-react";
import { RedX } from "../components/PhotoCell";
import { useNotices } from "../state/notices";
import { finishWords, labelList, letterOf, letters, otherDetailsWords, outcome, pathWords, rowLabel, showValue, titleWords, type Decision } from "./words";
import "./similar.css";

const ZOOMS = [1, 1.5, 2, 3, 4, 6];

interface Props {
  kind?: MergeKind;
  targetId: number;
  subtitle?: string;
  onClose: () => void;
  /** After Finish (and after Undo): reload what the grid shows. next: open the next group, if any. */
  onFinished: (next: boolean) => void;
  onOpenLarge?: (ids: number[], start: number) => void;
}

export function CompareWindow({ kind = "similar_group", targetId, subtitle = "Taken seconds apart", onClose, onFinished, onOpenLarge }: Props) {
  const { notify, fail } = useNotices();
  const [base, setBase] = useState<MergeView | null>(null);
  const [preview, setPreview] = useState<MergeView | null>(null);
  const [decisions, setDecisions] = useState<Record<number, Decision>>({});
  const [choices, setChoices] = useState<Record<string, string>>({});
  const [linkAsEdit, setLinkAsEdit] = useState(false);
  const [focus, setFocus] = useState(0);
  const [details, setDetails] = useState(true);
  const [showAll, setShowAll] = useState(false);
  const [zoom, setZoom] = useState(1);
  const [offset, setOffset] = useState({ x: 0, y: 0 });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const drag = useRef<{ x: number; y: number; ox: number; oy: number } | null>(null);

  useEffect(() => {
    let live = true;
    call("merge/get_merge_view", { kind, target_id: targetId })
      .then((v) => {
        if (!live) return;
        setBase(v);
        const pick = v.columns.findIndex((c) => c.source === v.suggestion);
        if (pick > 0) setFocus(pick);
      })
      .catch((e) => live && setError(e?.plain ?? String(e)));
    return () => {
      live = false;
    };
  }, [kind, targetId]);

  const columns = base?.columns ?? [];
  const kept = useMemo(() => columns.filter((c) => c.photo && decisions[c.photo.photo_id] === "keep").map((c) => c.photo!.photo_id), [columns, decisions]);

  useEffect(() => {
    if (!kept.length) {
      setPreview(null);
      return;
    }
    let live = true;
    call("merge/preview_merge", { kind, target_id: targetId, kept_photo_ids: kept, choices })
      .then((v) => live && setPreview(v))
      .catch((e) => live && fail(e, "Showing what keeping does"));
    return () => {
      live = false;
    };
  }, [kind, targetId, kept, choices, fail]);

  const decide = useCallback(
    (idx: number, d: Decision | "only") => {
      const col = columns[idx];
      if (!col?.photo) {
        notify("This column is a notes file, not a photo; its values can be chosen on the right.");
        return;
      }
      const id = col.photo.photo_id;
      setDecisions((cur) => {
        if (d === "only") return Object.fromEntries(columns.filter((c) => c.photo).map((c) => [c.photo!.photo_id, c.photo!.photo_id === id ? "keep" : "trash"]));
        const next = { ...cur };
        if (next[id] === d) delete next[id];
        else next[id] = d;
        return next;
      });
      setLinkAsEdit(false);
    },
    [columns, notify],
  );

  const keepOnly = (id: number) => setDecisions(Object.fromEntries(columns.filter((c) => c.photo).map((c) => [c.photo!.photo_id, c.photo!.photo_id === id ? "keep" : "trash"])));
  const keepAll = () => setDecisions(Object.fromEntries(columns.filter((c) => c.photo).map((c) => [c.photo!.photo_id, "keep"])));

  const keptLetters = columns.filter((c) => outcome(c, decisions, kept.length) === "keep").map((c) => c.letter);
  const trashLetters = columns.filter((c) => outcome(c, decisions, kept.length) === "trash").map((c) => c.letter);
  const suggestion = base?.suggestion ?? null;
  const view = preview ?? base;

  const finish = useCallback(async () => {
    if (!kept.length) {
      notify("Choose at least one photo to keep first: K keeps, O keeps only that one.");
      return;
    }
    if (!preview) {
      notify("Still working out what keeping does; try again in a moment.");
      return;
    }
    if (!preview.can_finish) {
      notify(`Choose ${preview.choices_needed} detail${preview.choices_needed === 1 ? "" : "s"} on the right first: the photos disagree there.`);
      return;
    }
    if (busy) return;
    setBusy(true);
    try {
      const r = await call("merge/approve_merge", { kind, target_id: targetId, kept_photo_ids: kept, choices, link_as_edit: linkAsEdit });
      const gone = r.sent_to_vault.length;
      notify(
        gone ? `Kept ${letters(keptLetters)}; ${gone} photo${gone === 1 ? "" : "s"} moved to the delete vault.` : `Kept all ${r.kept_photo_ids.length}; this group will not be flagged again.`,
        "done",
        {
          label: "Undo",
          run: () =>
            void call("merge/undo_merge", { merge_id: r.merge_id })
              .then(() => {
                notify("Undone: the photos are back as they were.", "done");
                onFinished(false);
              })
              .catch((e) => fail(e, "Undo")),
        },
      );
      onFinished(true);
    } catch (e) {
      fail(e, "Finishing");
    } finally {
      setBusy(false);
    }
  }, [kept, preview, busy, kind, targetId, choices, linkAsEdit, keptLetters, notify, fail, onFinished]);

  const zoomStep = (dir: 1 | -1 | 0) =>
    setZoom((z) => {
      if (dir === 0) {
        setOffset({ x: 0, y: 0 });
        return 1;
      }
      const i = ZOOMS.findIndex((x) => x >= z);
      const next = ZOOMS[Math.max(0, Math.min(ZOOMS.length - 1, (i < 0 ? ZOOMS.length - 1 : i) + dir))];
      if (next === 1) setOffset({ x: 0, y: 0 });
      return next;
    });

  // Keys: captured so Photo Review's own keys wait while compare is open.
  const keyState = useRef({ focus, columns, decide, finish, onClose, onOpenLarge });
  keyState.current = { focus, columns, decide, finish, onClose, onOpenLarge };
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement | null;
      if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT")) return;
      if (document.querySelector(".large-view")) return; // the large view opened from here has the keys
      const st = keyState.current;
      const ctrl = e.ctrlKey || e.metaKey;
      const k = e.key.toLowerCase();
      let handled = true;
      if (ctrl && (e.key === "+" || e.key === "=")) zoomStep(1);
      else if (ctrl && (e.key === "-" || e.key === "_")) zoomStep(-1);
      else if (ctrl && e.key === "0") zoomStep(0);
      else if (ctrl) handled = false;
      else if (e.key === "Escape") st.onClose();
      else if (e.key === "ArrowRight") setFocus((f) => Math.min(st.columns.length - 1, f + 1));
      else if (e.key === "ArrowLeft") setFocus((f) => Math.max(0, f - 1));
      else if (k === "k") st.decide(st.focus, "keep");
      else if (k === "d") st.decide(st.focus, "trash");
      else if (k === "o") st.decide(st.focus, "only");
      else if (k === "i") setDetails((d) => !d);
      else if (e.key === "Enter") void st.finish();
      else if (e.key === " ") {
        const ids = st.columns.flatMap((c) => (c.photo ? [c.photo.photo_id] : []));
        if (st.onOpenLarge && ids.length) st.onOpenLarge(ids, ids[Math.min(st.focus, ids.length - 1)]);
      } else handled = false;
      if (handled) e.preventDefault();
      e.stopPropagation(); // Photo Review's grid keys wait while compare is open
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, []);

  const onPointerDown = (e: PointerEvent) => {
    if (zoom === 1) return;
    drag.current = { x: e.clientX, y: e.clientY, ox: offset.x, oy: offset.y };
    (e.target as Element).setPointerCapture?.(e.pointerId);
  };
  const onPointerMove = (e: PointerEvent) => {
    const d = drag.current;
    if (d) setOffset({ x: d.ox + (e.clientX - d.x) / zoom, y: d.oy + (e.clientY - d.y) / zoom });
  };
  const onWheel = (e: WheelEvent) => {
    if (e.ctrlKey || e.metaKey) zoomStep(e.deltaY < 0 ? 1 : -1);
  };

  return (
    <div className="compare-view" role="dialog" aria-label="Compare side by side">
      <header className="compare-top">
        <button className="btn" onClick={onClose}>
          <ChevronLeft size={14} aria-hidden="true" /> Back <span className="kbd">Esc</span>
        </button>
        <strong className="compare-title">{base ? (kind === "duplicate_group" ? `${columns.length} copies of the same photo` : titleWords(columns.length)) : "Compare side by side"}</strong>
        <span className="muted">{subtitle}</span>
        <span className="spacer" />
        <span className="muted">Zoom moves every photo together</span>
        <div className="seg">
          <button className={zoom === 1 ? "on" : ""} onClick={() => zoomStep(0)}>
            Fit
          </button>
          <button aria-label="Zoom in" title="Zoom in (Ctrl +)" onClick={() => zoomStep(1)}>
            <ZoomIn size={14} aria-hidden="true" />
          </button>
          <button aria-label="Zoom out" title="Zoom out (Ctrl −)" onClick={() => zoomStep(-1)}>
            <ZoomOut size={14} aria-hidden="true" />
          </button>
        </div>
        <button className={`btn${details ? " on" : ""}`} aria-pressed={details} onClick={() => setDetails((d) => !d)}>
          <Info size={14} aria-hidden="true" /> Details <span className="kbd">I</span>
        </button>
      </header>
      {error && <div className="compare-error">{error}</div>}
      {!base && !error && <div className="compare-empty muted">Opening the photos…</div>}
      {base && view && (
        <div className="compare-main">
          <div className="compare-columns" style={{ gridTemplateColumns: `repeat(${columns.length}, minmax(${columns.length > 4 ? "300px" : "0"}, 1fr))` }}>
            {columns.map((col, i) => {
              const out = outcome(col, decisions, kept.length);
              const isPick = suggestion === col.source;
              return (
                <section
                  key={col.source}
                  className={`compare-col${i === focus ? " focused" : ""}${out ? ` ${out}` : ""}`}
                  aria-label={`Photo ${col.letter}`}
                  onClick={() => setFocus(i)}
                >
                  <div className="compare-col-head">
                    <span className={`letter${out ? ` ${out}` : ""}`}>{col.letter}</span>
                    {isPick && <span className="pick">{kind === "similar_group" ? "Sharpest" : largestOf(columns) === i ? "Larger" : "Suggested"}</span>}
                    <span className="spacer" />
                    {out === "keep" && <span className="state keep">Keeping</span>}
                    {out === "trash" && <span className="state trash">Going to Trash</span>}
                  </div>
                  <div className="compare-stage" onPointerDown={onPointerDown} onPointerMove={onPointerMove} onPointerUp={() => (drag.current = null)} onWheel={onWheel}>
                    {col.photo ? (
                      <div className="compare-photo" style={{ transform: `scale(${zoom}) translate(${offset.x}px, ${offset.y}px)` }}>
                        <img src={photoImage(col.photo, "screen")} alt={col.photo.file_name} draggable={false} />
                        {out === "trash" && <RedX />}
                      </div>
                    ) : (
                      <span className="muted">Notes file (.xmp)</span>
                    )}
                  </div>
                  <div className="compare-actions">
                    <button className="btn" onClick={(e) => (e.stopPropagation(), decide(i, "only"))}>
                      Keep only this <span className="kbd">O</span>
                    </button>
                    <button className={`btn${out === "keep" ? " keep-on" : ""}`} aria-pressed={out === "keep"} onClick={(e) => (e.stopPropagation(), decide(i, "keep"))}>
                      Keep <span className="kbd">K</span>
                    </button>
                    <button className={`btn${col.photo && decisions[col.photo.photo_id] === "trash" ? " trash-on" : ""}`} onClick={(e) => (e.stopPropagation(), decide(i, "trash"))}>
                      Trash <span className="kbd">D</span>
                    </button>
                  </div>
                  {details && (
                    <dl className="compare-rows">
                      {base.rows.map((row) => {
                        const v = showValue(row.field, row.values[i]?.value ?? null, col);
                        const smaller = row.field === "size" && row.differs && columns.some((c) => (c.width ?? 0) * (c.height ?? 0) > (col.width ?? 0) * (col.height ?? 0));
                        return (
                          <div key={row.field} className={`compare-row${row.differs ? " differs" : ""}`}>
                            <dt>{rowLabel(row.field, row.label)}</dt>
                            <dd className={v === null ? "blank" : row.field === "favourite" && v === "No" ? "plain" : smaller ? "worse" : ""}>{v ?? "Blank"}</dd>
                          </div>
                        );
                      })}
                    </dl>
                  )}
                </section>
              );
            })}
          </div>
          <aside className="compare-panel" aria-label="What happens">
            {!kept.length ? (
              <>
                <h2>Which do you want to keep?</h2>
                <p className="muted">
                  {base.rows.some((r) => r.differs)
                    ? `Their details are not the same: ${letters(base.rows.filter((r) => r.differs).map((r) => rowLabel(r.field, r.label).toLowerCase()))}. You will see what happens to them before anything changes.`
                    : "Their details are the same. You will see what happens before anything changes."}
                </p>
                {suggestion && (
                  <button className="btn primary wide" onClick={() => keepOnly(Number(suggestion.split(":")[1]))}>
                    Keep only {letterOf(base, suggestion)}
                    {kind === "similar_group" ? ", the sharpest" : ", the suggestion"}
                  </button>
                )}
                <button className="btn wide" onClick={keepAll}>
                  Keep all {columns.filter((c) => c.photo).length}
                </button>
              </>
            ) : (
              <KeepPanel
                view={view}
                keptLetters={keptLetters}
                trashLetters={trashLetters}
                choices={choices}
                onChoose={(field, source) => setChoices((c) => ({ ...c, [field]: source }))}
                onKeepInstead={(id) => keepOnly(id)}
                showAll={showAll}
                onShowAll={() => setShowAll((s) => !s)}
                linkAsEdit={linkAsEdit}
                onLinkAsEdit={(on) => setLinkAsEdit(on)}
              />
            )}
            {kept.length > 0 && (
              <div className={`compare-finish${preview && preview.choices_needed > 0 ? " waiting" : ""}`}>
                <button className="btn primary wide" onClick={() => void finish()}>
                  {busy ? "Finishing…" : finishWords(preview, keptLetters, trashLetters)}
                </button>
              </div>
            )}
          </aside>
        </div>
      )}
    </div>
  );
}

/** The column with the most pixels, when one is larger than every other; else -1. */
function largestOf(columns: { width: number | null; height: number | null }[]): number {
  const px = columns.map((c) => (c.width ?? 0) * (c.height ?? 0));
  const most = Math.max(...px);
  return most > 0 && px.filter((p) => p === most).length === 1 ? px.indexOf(most) : -1;
}

interface KeepProps {
  view: MergeView;
  keptLetters: string[];
  trashLetters: string[];
  choices: Record<string, string>;
  onChoose: (field: string, source: string) => void;
  onKeepInstead: (photoId: number) => void;
  showAll: boolean;
  onShowAll: () => void;
  linkAsEdit: boolean;
  onLinkAsEdit: (on: boolean) => void;
}

function KeepPanel({ view, keptLetters, trashLetters, choices, onChoose, onKeepInstead, showAll, onShowAll, linkAsEdit, onLinkAsEdit }: KeepProps) {
  const who = letters(keptLetters);
  const o = view.other_details;
  const otherCount = o.filled_in + o.staying + o.blank_everywhere + o.not_copied + o.kept_on_record;
  // The details shown under the photos that keeping does not change (size and folder have their own words).
  const changed = new Set([...view.filled_in.map((f) => f.field), ...view.differences.map((d) => d.field), "size", "folder"]);
  const stays = view.rows.filter((r) => !changed.has(r.field) && r.values.some((v) => v.value !== null && v.value !== "")).map((r) => r.label);
  return (
    <>
      <h2>You are keeping {who}</h2>
      {view.differences.length > 0 && (
        <div className="keep-box choose">
          <div className="keep-box-head">
            {view.differences.length} detail{view.differences.length === 1 ? " needs" : "s need"} your choice
          </div>
          {view.differences.map((d) => (
            <div key={d.field} className="choice" role="radiogroup" aria-label={d.label}>
              <strong>{rowLabel(d.field, d.label)}</strong>
              {d.options.map((opt) => {
                const on = (choices[d.field] ?? d.chosen) === opt.source;
                return (
                  <label key={opt.source} className={`choice-opt${on ? " on" : ""}`}>
                    <input type="radio" name={`choice-${d.field}`} checked={on} onChange={() => onChoose(d.field, opt.source)} />
                    <span className="choice-value">{showValue(d.field, opt.value ?? null) ?? "Blank"}</span>
                    <span className="muted">From {letterOf(view, opt.source)}</span>
                  </label>
                );
              })}
            </div>
          ))}
        </div>
      )}
      {view.filled_in.length > 0 && (
        <div className="keep-box filled">
          <div className="keep-box-head">
            {who} {keptLetters.length > 1 ? "are" : "is"} missing {view.filled_in.length === 1 ? "this" : `these ${view.filled_in.length}`}. {view.filled_in.length === 1 ? "It" : "They"} will be filled in
          </div>
          <dl className="facts">
            {view.filled_in.map((f) => (
              <div key={f.field} className="fact-row">
                <dt>{f.label}</dt>
                <dd>
                  {showValue(f.field, f.value) ?? f.value} <span className="muted">from {letterOf(view, f.source)}</span>
                </dd>
              </div>
            ))}
          </dl>
        </div>
      )}
      {view.poorer_picture && (
        <div className="keep-box warn">
          <div className="keep-box-head">
            {letterOf(view, view.poorer_picture.kept_photo_id)} is {view.poorer_picture.reason === "smaller" ? "smaller" : "less sharp"} than{" "}
            {letterOf(view, view.poorer_picture.better_photo_id)}
          </div>
          <button className="btn wide" onClick={() => onKeepInstead(view.poorer_picture!.better_photo_id)}>
            Keep {letterOf(view, view.poorer_picture.better_photo_id)} instead
          </button>
        </div>
      )}
      <div className="keep-box">
        <div className="keep-box-head">Came from</div>
        <div className="came-row">
          <span>{view.came_from.kept_folder ? pathWords(view.came_from.kept_folder) : "Blank"}</span>
          <span className="muted">from {who}</span>
        </div>
        {view.came_from.added_folders.map((f) => (
          <div key={f} className="came-row">
            <span>{pathWords(f)}</span>
            <span className="muted">added</span>
          </div>
        ))}
        <p className="muted small">
          {view.came_from.added_folders.length
            ? "Every folder is remembered. Searching for any of them finds this photo."
            : view.kind === "similar_group"
              ? `${who} ${keptLetters.length > 1 ? "are their own shots, so they keep their" : "is its own shot, so it keeps its"} own folder.`
              : "The kept photo keeps its own folder."}
        </p>
      </div>
      {stays.length > 0 && (
        <div className="keep-box">
          <div className="keep-box-head">Stays as it is</div>
          <p>{labelList(stays)}</p>
        </div>
      )}
      <div className="keep-box">
        <div className="keep-box-head">{otherCount} other details checked</div>
        <p className="small">{otherDetailsWords(o)}</p>
        {otherCount > 0 && (
          <button className="link" onClick={onShowAll}>
            {showAll ? "Hide" : `Show all ${otherCount}`}
          </button>
        )}
        {showAll && (
          <ul className="plain-list">
            {o.fields.map((f) => (
              <li key={f.field}>
                {f.field}: {f.value ?? "Blank"} <span className="muted">({f.outcome.replace(/_/g, " ")})</span>
              </li>
            ))}
          </ul>
        )}
      </div>
      {keptLetters.length === 2 && view.kind !== "sidecar_conflict" && (
        <label className="check-line">
          <input type="checkbox" checked={linkAsEdit} onChange={(e) => onLinkAsEdit(e.target.checked)} /> Keep both linked: {keptLetters[1]} is an edited version of{" "}
          {keptLetters[0]} (it shows beside it and takes its date)
        </label>
      )}
      {view.still_blank.length > 0 && <p className="muted small">Still blank, because no copy has it: {labelList(view.still_blank).toLowerCase()}.</p>}
      <p className="muted small">
        {trashLetters.length
          ? `${letters(trashLetters)} ${trashLetters.length === 1 ? "goes" : "go"} to Trash. You can bring ${trashLetters.length === 1 ? "it" : "them"} back, and every detail stays on record.`
          : "Nothing goes to Trash."}
      </p>
    </>
  );
}
