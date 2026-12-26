/**
 * Compare copies and similar photos (Spec 7; Spec 3, Comparing before choosing; D-48). Two to four
 * photos sit side by side as the boards show; five or more fill a grid that fits the window, never
 * scrolling sideways, each photo as big as it can be (the Side by side / Grid toggle overrides this
 * and is remembered). Zoom is locked: zooming or dragging one moves them all.
 *
 * Details: side by side shows every detail under each photo, rows that differ highlighted; the grid
 * shows one short line (when, how big, and what this one has that others lack). I shows or hides the
 * full details; the photo under the mouse, or the chosen one, shows its details on the right.
 *
 * Keeping (D-48): K keeps, X marks to delete and unmarks, Enter or O keeps only this one, arrows
 * move, Space opens it large, Esc goes back, Ctrl+Z undoes a mark, Ctrl+Enter applies. Right-click
 * gives the same choices. Once photos are marked with X, the others are the keepers; while only
 * keepers are chosen, the others go. The status line says exactly what Apply does, and nothing
 * changes until Apply: one action with one Undo. All marked to delete asks once more, on screen.
 * The suggested pick is only marked, never chosen. Controls are never greyed out.
 *
 * Red X: a photo that already has the Red X opens marked to delete, as the grid shows it; X on it
 * again means Apply takes the X off. The Apply button in the header says what it will do. Leaving
 * (Esc or Back) with marks not applied asks on screen: Apply, Leave without changes, or Stay.
 *
 * CC-046: a stack already decided opens again on the photos kept ("You kept these"), and a change of
 * mind is applied the same way. Compare on a selection (photoIds) shows any photos, in a stack or
 * not; nothing is merged there, and Apply moves the ones marked to delete to the delete vault.
 *
 * CC-102: compare on a selection has "Stack these" (the photos into one similar stack). Opened from Look-alikes'
 * ticks (askStack), leaving without stacking or applying asks on screen: "Stack these N photos?" Stack, or Leave
 * them apart.
 */
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type PointerEvent, type WheelEvent } from "react";
import { call, photoImage } from "../api/client";
import type { MergeKind, MergeView, PhotoSummary } from "../api/types";
import { Check, ChevronLeft, Columns3, Info, LayoutGrid, TriangleAlert, ZoomIn, ZoomOut } from "lucide-react";
import { RedX } from "../components/PhotoCell";
import { CheckedOutBadge, EditedBadge } from "../components/Thumb";
import { useNotices } from "../state/notices";
import { pageZoom } from "../state/pageZoom";
import { selectionView } from "./selectionView";
import {
  applyMark,
  applyWords,
  changedSince,
  chooseLayout,
  filledOnce,
  gridShape,
  NOTHING_TO_APPLY,
  once,
  redXOff,
  rememberLayout,
  rememberedLayout,
  shortLine,
  startingMarks,
  statusWords,
  tally,
  usualAspect,
  type Layout,
  type Mark,
} from "./compareModel";
import { dateTimeWords, finishWords, labelList, letterOf, letters, otherDetailsWords, outcome, pathWords, rowLabel, showValue, sizeWords, titleWords, type Decision } from "./words";
import "./similar.css";
import { useFitOnScreen } from "../components/useFitOnScreen";
import { windowOver } from "../state/keyScope";
import { CloseButton } from "../components/CloseButton";
import { stackThese } from "./stacks";

const ZOOMS = [1, 1.5, 2, 3, 4, 6];

interface Props {
  kind?: MergeKind;
  targetId: number;
  /** Compare on a selection: these photos, whatever stack they are in (targetId is then unused). */
  photoIds?: number[];
  /** The stack was decided before: its photos left are the ones kept (CC-046). */
  settled?: boolean;
  subtitle?: string;
  onClose: () => void;
  /** After Finish (and after Undo): reload what the grid shows. next: open the next group, if any. */
  onFinished: (next: boolean) => void;
  onOpenLarge?: (ids: number[], start: number) => void;
  /**
   * Every photo marked to delete: how they go (Waiting for approval rejects its own photos). Returns
   * how to undo it, or null when the caller offers its own Undo. Default: the Delete flow.
   */
  onDeleteAll?: (photos: PhotoSummary[]) => Promise<(() => Promise<void>) | null>;
  /** Opened from Look-alikes' ticks (CC-102): leaving without stacking or applying asks "Stack these N photos?". */
  askStack?: boolean;
}

/**
 * The Delete flow for photos in the archive: mark them with the red X, then Delete marked photos
 * moves them to the delete vault. Returns the Undo: back from the vault, red X as it was.
 */
export async function sendToDeleteVault(photos: PhotoSummary[]): Promise<() => Promise<void>> {
  const marked = photos.filter((p) => !p.red_x).map((p) => p.photo_id);
  if (marked.length) await call("ratings/toggle_red_x", { photo_ids: marked });
  const r = await call("ratings/delete_red_x_photos", { photo_ids: photos.map((p) => p.photo_id) });
  const failed = new Set(r.failed.map((f) => Number(f.id)));
  const moved = photos.map((p) => p.photo_id).filter((id) => !failed.has(id));
  if (r.failed.length) throw new Error(`${r.failed.length} of ${photos.length} could not be moved to the delete vault: ${r.failed[0].reason}`);
  return async () => {
    if (moved.length) await call("vault/restore_deleted_photos", { photo_ids: moved, keep_red_x: true });
    if (marked.length) await call("ratings/undo_last_apply", {});
  };
}

/** Takes the Red X off photos that all have it (the toggle rule); returns the Undo that puts it back. */
async function takeRedXOff(ids: number[]): Promise<() => Promise<void>> {
  if (!ids.length) return async () => undefined;
  await call("ratings/toggle_red_x", { photo_ids: ids });
  return async () => {
    await call("ratings/undo_last_apply", {});
  };
}

function xOffWords(n: number): string {
  return n ? `; the Red X is off ${n} photo${n === 1 ? "" : "s"}` : "";
}

export function CompareWindow({ kind = "similar_group", targetId, photoIds, settled = false, subtitle, onClose, onFinished, onOpenLarge, onDeleteAll, askStack = false }: Props) {
  const selection = photoIds !== undefined;
  const photoKey = photoIds?.join(",") ?? "";
  const { notify, fail } = useNotices();
  const [base, setBase] = useState<MergeView | null>(null);
  const [preview, setPreview] = useState<MergeView | null>(null);
  const [decisions, setDecisions] = useState<Record<number, Decision>>({});
  /** The marks compare opened with (each Red X marked to delete): what "changed" is measured against. */
  const [start, setStart] = useState<Record<number, Decision>>({});
  const [leaving, setLeaving] = useState(false);
  /** Stack these was done here (CC-102), and the ask on leaving is showing. */
  const [stacked, setStacked] = useState(false);
  const [askingStack, setAskingStack] = useState(false);
  const [hint, setHint] = useState<string | null>(null);
  const history = useRef<Record<number, Decision>[]>([]);
  const [choices, setChoices] = useState<Record<string, string>>({});
  const [linkAsEdit, setLinkAsEdit] = useState(false);
  const [focus, setFocus] = useState(0);
  const [hover, setHover] = useState<number | null>(null);
  const [detailsChoice, setDetailsChoice] = useState<boolean | null>(null);
  const [layoutChoice, setLayoutChoice] = useState<Layout | null>(rememberedLayout);
  const [confirmAll, setConfirmAll] = useState(false);
  const [menu, setMenu] = useState<{ x: number; y: number; index: number } | null>(null);
  const [area, setArea] = useState({ width: 0, height: 0 });
  const [showAll, setShowAll] = useState(false);
  const [zoom, setZoom] = useState(1);
  const [offset, setOffset] = useState({ x: 0, y: 0 });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const drag = useRef<{ x: number; y: number; ox: number; oy: number } | null>(null);
  const columnsRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    let live = true;
    const ids = photoKey ? photoKey.split(",").map(Number) : null;
    (ids
      ? Promise.all(ids.map((photo_id) => call("filters/get_photo", { photo_id }))).then(selectionView)
      : call("merge/get_merge_view", { kind, target_id: targetId })
    )
      .then((v) => {
        if (!live) return;
        setBase(v);
        const marks = startingMarks(v.columns);
        history.current = [];
        setStart(marks);
        setDecisions(marks);
        const pick = v.columns.findIndex((c) => c.source === v.suggestion);
        if (pick > 0) setFocus(pick);
      })
      .catch((e) => live && setError(e?.plain ?? String(e)));
    return () => {
      live = false;
    };
  }, [kind, targetId, photoKey]);

  const columns = useMemo(() => base?.columns ?? [], [base]);
  const photoCount = columns.filter((c) => c.photo).length;
  const layout = chooseLayout(photoCount, layoutChoice);
  const details = detailsChoice ?? layout === "side";
  const counts = useMemo(() => tally(columns, decisions), [columns, decisions]);
  const kept = counts.keep;
  const allMarked = counts.total > 0 && !kept.length && counts.trash.length === counts.total;
  const off = useMemo(() => redXOff(columns, decisions), [columns, decisions]);
  const changed = useMemo(() => changedSince(columns, start, decisions), [columns, start, decisions]);

  // The grid's area, measured, so the photos fill it without scrolling sideways.
  useLayoutEffect(() => {
    const el = columnsRef.current;
    if (!el) return;
    const measure = () => setArea({ width: Math.max(0, el.clientWidth - 20), height: Math.max(0, el.clientHeight - 20) });
    measure();
    const RO = (window as { ResizeObserver?: typeof ResizeObserver }).ResizeObserver;
    const ro = RO ? new RO(measure) : null;
    ro?.observe(el);
    window.addEventListener("resize", measure);
    return () => {
      ro?.disconnect();
      window.removeEventListener("resize", measure);
    };
  }, [base, layout]);
  const shape = useMemo(() => gridShape(columns.length, area.width, area.height, usualAspect(columns)), [columns, area]);
  const perRow = layout === "grid" ? shape.cols : columns.length;

  useEffect(() => {
    if (!kept.length || selection) {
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
  }, [kind, targetId, kept, choices, fail, selection]);

  const setMarks = useCallback((next: Record<number, Decision>) => {
    setDecisions((cur) => {
      history.current.push(cur);
      return next;
    });
    setConfirmAll(false);
    setLinkAsEdit(false);
    setHint(null);
  }, []);

  const decide = useCallback(
    (idx: number, mark: Mark) => {
      const col = columns[idx];
      if (!col?.photo) {
        notify("This column is a notes file, not a photo; its values can be chosen on the right.");
        return;
      }
      setMarks(applyMark(columns, decisions, col.photo.photo_id, mark));
    },
    [columns, decisions, notify, setMarks],
  );

  const undoMark = useCallback(() => {
    const prev = history.current.pop();
    if (!prev) {
      notify("No mark to undo here. Nothing has changed yet: nothing is deleted until you apply.");
      return;
    }
    setDecisions(prev);
    setConfirmAll(false);
  }, [notify]);

  const keepOnly = (id: number) => setMarks(applyMark(columns, decisions, id, "only"));
  const keepAll = () => setMarks(Object.fromEntries(columns.filter((c) => c.photo).map((c) => [c.photo!.photo_id, "keep"])));

  const keptLetters = columns.filter((c) => outcome(c, decisions) === "keep").map((c) => c.letter);
  const trashLetters = columns.filter((c) => outcome(c, decisions) === "trash").map((c) => c.letter);
  const suggestion = base?.suggestion ?? null;
  const view = preview ?? base;

  const deleteAll = useCallback(async () => {
    const photos = columns.flatMap((c) => (c.photo ? [c.photo] : []));
    setBusy(true);
    try {
      const undo = onDeleteAll ? await onDeleteAll(photos) : await sendToDeleteVault(photos);
      if (undo)
        notify(`All ${photos.length} moved to the delete vault; nothing kept.`, "done", {
          label: "Undo",
          run: () =>
            undo()
              .then(() => {
                onFinished(false);
                return "Undone: the photos are back as they were.";
              }),
        });
      onFinished(true);
    } catch (e) {
      fail(e, "Deleting the photos");
    } finally {
      setBusy(false);
    }
  }, [columns, onDeleteAll, notify, fail, onFinished]);

  // A selection: nothing is merged; the photos marked to delete go to the delete vault, one Undo.
  const finishSelection = useCallback(async () => {
    const gone = columns.flatMap((c) => (c.photo && outcome(c, decisions) === "trash" ? [c.photo] : []));
    if (!gone.length && !off.length) {
      notify("Nothing is marked to delete, so nothing changes: the photos stay as they are.");
      onClose();
      return;
    }
    setBusy(true);
    try {
      const undoX = await takeRedXOff(off);
      const undoVault = gone.length ? await sendToDeleteVault(gone) : null;
      const undo = async () => {
        if (undoVault) await undoVault();
        await undoX();
      };
      const moved = gone.length ? `; ${gone.length} photo${gone.length === 1 ? "" : "s"} moved to the delete vault` : "";
      notify(`Kept ${few(keptLetters)}${moved}${xOffWords(off.length)}.`, "done", {
        label: "Undo",
        run: () =>
          undo()
            .then(() => {
              onFinished(false);
              return "Undone: the photos are back as they were.";
            }),
      });
      onFinished(false);
    } catch (e) {
      fail(e, "Moving the photos to the delete vault");
    } finally {
      setBusy(false);
    }
  }, [columns, decisions, off, keptLetters, notify, fail, onClose, onFinished]);

  const finish = useCallback(async () => {
    if (busy) {
      notify("Still finishing the last step; a moment.");
      return;
    }
    if (!kept.length && !counts.trash.length) {
      if (!off.length) {
        setHint(NOTHING_TO_APPLY);
        return;
      }
      // only Red X taken off: nothing kept or deleted, the stack stays as it is
      setBusy(true);
      try {
        const undo = await takeRedXOff(off);
        notify(`The Red X is off ${off.length} photo${off.length === 1 ? "" : "s"}.`, "done", {
          label: "Undo",
          run: () =>
            undo()
              .then(() => {
                onFinished(false);
                return "Undone: the Red X is back.";
              }),
        });
        onFinished(false);
        onClose();
      } catch (e) {
        fail(e, "Taking the Red X off");
      } finally {
        setBusy(false);
      }
      return;
    }
    if (!kept.length) {
      if (!confirmAll) {
        setConfirmAll(true);
        return;
      }
      await deleteAll();
      return;
    }
    if (selection) {
      await finishSelection();
      return;
    }
    // Apply straight after a mark: what keeping does is worked out now rather than asking to wait
    let shown = preview;
    if (!shown) {
      try {
        shown = await call("merge/preview_merge", { kind, target_id: targetId, kept_photo_ids: kept, choices });
      } catch (e) {
        fail(e, "Showing what keeping does");
        return;
      }
    }
    if (!shown.can_finish) {
      notify(`Choose ${shown.choices_needed} detail${shown.choices_needed === 1 ? "" : "s"} on the right first: the photos disagree there.`);
      return;
    }
    setBusy(true);
    try {
      const r = await call("merge/approve_merge", { kind, target_id: targetId, kept_photo_ids: kept, choices, link_as_edit: linkAsEdit });
      // a kept photo that had the Red X: the X comes off too (the marks are written exactly)
      const undoX = await takeRedXOff(off.filter((id) => r.kept_photo_ids.includes(id)));
      const gone = r.sent_to_vault.length;
      const who = few(keptLetters);
      notify(
        (gone ? `Kept ${who}; ${gone} photo${gone === 1 ? "" : "s"} moved to the delete vault` : `Kept all ${r.kept_photo_ids.length}; this group will not be flagged again`) + `${xOffWords(off.length)}.`,
        "done",
        {
          label: "Undo",
          run: () =>
            undoX()
              .then(() => call("merge/undo_merge", { merge_id: r.merge_id }))
              .then(() => {
                onFinished(false);
                return "Undone: the photos are back as they were.";
              }),
        },
      );
      onFinished(true);
    } catch (e) {
      fail(e, "Finishing");
    } finally {
      setBusy(false);
    }
  }, [kept, counts, off, confirmAll, deleteAll, finishSelection, selection, preview, busy, kind, targetId, choices, linkAsEdit, keptLetters, notify, fail, onFinished, onClose]);

  /** Stack these (CC-102): the selection's photos into one similar stack. */
  const stackHere = useCallback(async () => {
    const ids = photoKey ? photoKey.split(",").map(Number) : [];
    const made = await stackThese(ids, notify, fail);
    if (made !== null) setStacked(true);
    return made !== null;
  }, [photoKey, notify, fail]);

  /** Leave without applying: opened from Look-alikes and not stacked, ask first (CC-102). */
  const closeOrAsk = useCallback(() => {
    setLeaving(false);
    if (askStack && selection && !stacked) setAskingStack(true);
    else onClose();
  }, [askStack, selection, stacked, onClose]);

  const stackAndLeave = useCallback(() => {
    setAskingStack(false);
    void stackHere().then((ok) => ok && onFinished(false));
  }, [stackHere, onFinished]);

  /** Esc or Back: with marks not applied, ask on screen first; else leave at once. */
  const leave = useCallback(() => {
    if (changed) setLeaving(true);
    else closeOrAsk();
  }, [changed, closeOrAsk]);

  const applyFromBar = useCallback(() => {
    setLeaving(false);
    void finish();
  }, [finish]);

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

  const pickLayout = useCallback((l: Layout) => {
    rememberLayout(l);
    setLayoutChoice(l);
  }, []);

  const openLarge = useCallback(
    (index: number) => {
      const ids = columns.flatMap((c) => (c.photo ? [c.photo.photo_id] : []));
      const id = columns[index]?.photo?.photo_id;
      if (!onOpenLarge) notify("The large view is not available here.");
      else if (ids.length) onOpenLarge(ids, id ?? ids[0]);
    },
    [columns, onOpenLarge, notify],
  );

  // Keys: captured so Photo Review's own keys wait while compare is open.
  const keyState = useRef({ focus, columns, perRow, layout, menu, confirmAll, leaving, decide, finish, undoMark, onClose, leave, applyFromBar, openLarge, pickLayout, askingStack, stackAndLeave, closeOrAsk });
  keyState.current = { focus, columns, perRow, layout, menu, confirmAll, leaving, decide, finish, undoMark, onClose, leave, applyFromBar, openLarge, pickLayout, askingStack, stackAndLeave, closeOrAsk };
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement | null;
      if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT")) return;
      const st = keyState.current;
      if (!st.menu && windowOver(".compare-view")) return; // the large view opened from here has the keys
      const ctrl = e.ctrlKey || e.metaKey;
      const k = e.key.toLowerCase();
      const last = st.columns.length - 1;
      let handled = true;
      if (st.askingStack && !ctrl && (e.key === "Escape" || e.key === "Enter")) {
        e.preventDefault();
        e.stopPropagation();
        if (e.key === "Enter") st.stackAndLeave();
        else st.onClose();                     // Esc: leave them apart
        return;
      }
      if (ctrl && (e.key === "+" || e.key === "=")) zoomStep(1);
      else if (ctrl && (e.key === "-" || e.key === "_")) zoomStep(-1);
      else if (ctrl && e.key === "0") zoomStep(0);
      else if (ctrl && k === "z") st.undoMark();
      else if (ctrl && e.key === "Enter") (st.leaving ? st.applyFromBar() : void st.finish());
      else if (ctrl) handled = false;
      else if (e.key === "Escape") {
        if (st.menu) setMenu(null);
        else if (st.leaving) st.closeOrAsk(); // Esc again: leave without changes
        else if (st.confirmAll) setConfirmAll(false);
        else st.leave();
      } else if (st.leaving && e.key === "Enter") st.applyFromBar();
      else if (e.key === "ArrowRight") setFocus((f) => Math.min(last, f + 1));
      else if (e.key === "ArrowLeft") setFocus((f) => Math.max(0, f - 1));
      else if (e.key === "ArrowDown") setFocus((f) => (f + st.perRow <= last ? f + st.perRow : f));
      else if (e.key === "ArrowUp") setFocus((f) => (f - st.perRow >= 0 ? f - st.perRow : f));
      else if (k === "k") st.decide(st.focus, "keep");
      else if (k === "x") st.decide(st.focus, "delete"); // X marks to delete, as in the grid (CC-071)
      else if (k === "o" || e.key === "Enter") st.decide(st.focus, "only");
      else if (k === "i") setDetailsChoice((d) => !(d ?? st.layout === "side"));
      else if (k === "g") st.pickLayout(st.layout === "grid" ? "side" : "grid");
      else if (e.key === " ") st.openLarge(st.focus);
      else handled = false;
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
    if (d) setOffset({ x: d.ox + (e.clientX - d.x) / (zoom * pageZoom()), y: d.oy + (e.clientY - d.y) / (zoom * pageZoom()) });
  };
  const onWheel = (e: WheelEvent) => {
    if (e.ctrlKey || e.metaKey) zoomStep(e.deltaY < 0 ? 1 : -1);
  };

  const grid = layout === "grid";
  const timeOf = (v: string) => (photoCount > 1 && sameDay(base) ? dateTimeWords(v).split(", ")[1] ?? dateTimeWords(v) : dateTimeWords(v));
  const status = statusWords(counts, off.length);
  const applyLabel = busy ? "Applying…" : applyWords(counts, off.length);
  const shown = hover ?? focus;
  const columnsStyle = grid
    ? { gridTemplateColumns: `repeat(${shape.cols}, minmax(0, 1fr))`, gridAutoRows: details ? "max-content" : shape.cellHeight ? `${shape.cellHeight}px` : "auto" }
    : { gridTemplateColumns: `repeat(${Math.max(1, columns.length)}, minmax(0, 1fr))` };

  return (
    <div className="compare-view" role="dialog" aria-label="Compare side by side">
      <header className="compare-top">
        <button className="btn head-btn" onClick={leave}>
          <ChevronLeft size={20} aria-hidden="true" /> Back <span className="kbd">Esc</span>
        </button>
        <strong className="compare-title">
          {!base ? "Compare side by side" : selection ? `${columns.length} selected photos` : kind === "duplicate_group" ? `${columns.length} copies of the same photo` : settled ? `The ${columns.length} you kept` : titleWords(columns.length)}
        </strong>
        <span className="muted compare-sub">{subtitle ?? (selection ? "Side by side, as you selected them" : settled ? "Decided before; you can change your mind" : "Taken seconds apart")}</span>
        <span className="spacer" />
        <div className="seg" role="group" aria-label="Layout">
          <button className={!grid ? "on" : ""} aria-pressed={!grid} title="Side by side (G)" onClick={() => pickLayout("side")}>
            <Columns3 size={14} aria-hidden="true" /> Side by side
          </button>
          <button className={grid ? "on" : ""} aria-pressed={grid} title="Grid (G)" onClick={() => pickLayout("grid")}>
            <LayoutGrid size={14} aria-hidden="true" /> Grid
          </button>
        </div>
        <div className="seg" role="group" aria-label="Zoom: every photo moves together" title="Zoom moves every photo together">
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
        <button className={`btn${details ? " on" : ""}`} aria-pressed={details} onClick={() => setDetailsChoice(!details)}>
          <Info size={14} aria-hidden="true" /> Details <span className="kbd">I</span>
        </button>
        {selection && (
          <button className="btn compare-stack" onClick={() => (stacked ? notify("These photos are in one stack now.", "info") : void stackHere())}>
            Stack these
          </button>
        )}
        <button className="btn primary compare-apply" title="Apply (Ctrl+Enter)" onClick={() => void finish()}>
          <Check size={18} aria-hidden="true" /> {applyLabel}
        </button>
        <CloseButton onClose={leave} />
      </header>
      {error && <div className="compare-error">{error}</div>}
      {!base && !error && <div className="compare-empty muted">Opening the photos…</div>}
      {base && view && (
        <div className="compare-main">
          <div className="compare-left">
            <div ref={columnsRef} className={`compare-columns ${grid ? "grid" : "side"}${details ? " with-details" : ""}`} style={columnsStyle} data-cols={grid ? shape.cols : columns.length}>
              {columns.map((col, i) => {
                const out = outcome(col, decisions);
                const isPick = suggestion === col.source;
                const line = shortLine(base, i, timeOf, (c) => sizeWords(c, null));
                return (
                  <section
                    key={col.source}
                    className={`compare-col${i === focus ? " focused" : ""}${out ? ` ${out}` : ""}`}
                    aria-label={`Photo ${col.letter}`}
                    aria-current={i === focus ? "true" : undefined}
                    onClick={() => setFocus(i)}
                    onDoubleClick={() => openLarge(i)}
                    onContextMenu={(e) => {
                      e.preventDefault();
                      setFocus(i);
                      setMenu({ x: e.clientX, y: e.clientY, index: i });
                    }}
                    onMouseEnter={() => setHover(i)}
                    onMouseLeave={() => setHover((h) => (h === i ? null : h))}
                  >
                    <div className="compare-col-head">
                      <span className={`letter${out ? ` ${out}` : ""}`}>{col.letter}</span>
                      {isPick && <span className="pick">{kind === "similar_group" ? "Sharpest" : largestOf(columns) === i ? "Larger" : "Suggested"}</span>}
                      <CheckedOutBadge photo={col.photo} />
                      <EditedBadge photo={col.photo} />
                      <span className="spacer" />
                      {out === "keep" && <span className="state keep">Keeping</span>}
                      {!out && settled && col.photo && <span className="state kept-before">You kept this</span>}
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
                    {!grid && (
                      <div className="compare-actions">
                        <button className="btn" onClick={(e) => (e.stopPropagation(), decide(i, "only"))}>
                          Keep only this <span className="kbd">O</span>
                        </button>
                        <button className={`btn${out === "keep" ? " keep-on" : ""}`} aria-pressed={out === "keep"} onClick={(e) => (e.stopPropagation(), decide(i, "keep"))}>
                          Keep <span className="kbd">K</span>
                        </button>
                        <button className={`btn${out === "trash" ? " trash-on" : ""}`} aria-pressed={out === "trash"} onClick={(e) => (e.stopPropagation(), decide(i, "delete"))}>
                          Trash <span className="kbd">X</span>
                        </button>
                      </div>
                    )}
                    {!details && col.photo && (
                      <div className="compare-line" title={`${col.letter}: ${line.text}`}>
                        <span className="compare-line-text">{line.text}</span>
                        {line.better.map((w) => (
                          <span key={w} className="diff better">
                            {w}
                          </span>
                        ))}
                        {line.worse.map((w) => (
                          <span key={w} className="diff worse">
                            {w}
                          </span>
                        ))}
                      </div>
                    )}
                    {details && <DetailRows view={base} index={i} />}
                  </section>
                );
              })}
            </div>
            {(grid || counts.keep.length + counts.trash.length + off.length > 0) && (
              <div className={`compare-status${allMarked ? " warn" : ""}`} role="status">
                {allMarked && <TriangleAlert size={14} aria-hidden="true" />} {status}
              </div>
            )}
          </div>
          <aside className="compare-panel" aria-label="What happens">
            {grid && !details && columns[shown] && (
              <div className="keep-box photo-details" aria-label={`Details of ${columns[shown].letter}`}>
                <div className="keep-box-head">
                  {columns[shown].letter}: {columns[shown].photo?.file_name ?? "Notes file"}
                </div>
                <DetailRows view={base} index={shown} />
              </div>
            )}
            {allMarked ? (
              <div className="keep-box warn all-marked">
                <div className="keep-box-head">
                  <TriangleAlert size={14} aria-hidden="true" /> All {counts.total} are marked to delete — nothing will be kept.
                </div>
                {confirmAll ? (
                  <>
                    <p>Are you sure? All {counts.total} go to the delete vault. You can bring them back from Trash until it is emptied.</p>
                    <button className="btn danger wide" onClick={() => void finish()}>
                      {busy ? "Deleting…" : `Yes, delete all ${counts.total}`}
                    </button>
                    <button className="btn wide" onClick={() => setConfirmAll(false)}>
                      Go back <span className="kbd">Esc</span>
                    </button>
                  </>
                ) : (
                  <p className="small">Press X on a photo to keep it, or Ctrl+Z to undo the last mark.</p>
                )}
              </div>
            ) : !kept.length && settled ? (
              <>
                <h2>You kept these {photoCount}</h2>
                <p className="muted">
                  You decided this stack before; the photos it sent to Trash are not shown. To change your mind, press X on a photo you no longer want, then apply. Nothing changes until then.
                </p>
              </>
            ) : !kept.length && selection ? (
              <>
                <h2>Which do you want to keep?</h2>
                <p className="muted">
                  Press X on a photo you do not want; the others are kept. These photos are compared as you selected them, so nothing is merged: the ones you keep stay exactly as they are.
                </p>
              </>
            ) : selection && kept.length ? (
              <>
                <h2>You are keeping {few(keptLetters)}</h2>
                <p className="muted small">
                  {trashLetters.length
                    ? `${few(trashLetters)} ${trashLetters.length === 1 ? "goes" : "go"} to Trash. You can bring ${trashLetters.length === 1 ? "it" : "them"} back from Trash until it is emptied.`
                    : "Nothing goes to Trash."}
                </p>
              </>
            ) : !kept.length ? (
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
            {(kept.length > 0 || (allMarked && !confirmAll)) && (
              <div className={`compare-finish${preview && kept.length && preview.choices_needed > 0 ? " waiting" : ""}`}>
                <button
                  className={`btn wide ${allMarked ? "danger" : "primary"}`}
                  title={keptLetters.length + trashLetters.length > 4 ? `Keeping ${letters(keptLetters) || "none"}; to Trash: ${letters(trashLetters) || "none"}` : undefined}
                  onClick={() => void finish()}
                >
                  {busy ? "Finishing…" : allMarked ? `Delete all ${counts.total}…` : finishWords(preview, keptLetters, trashLetters)}
                </button>
              </div>
            )}
          </aside>
          {menu && columns[menu.index] && (
            <CompareMenu
              x={menu.x}
              y={menu.y}
              letter={columns[menu.index].letter}
              marked={!!(columns[menu.index].photo && decisions[columns[menu.index].photo!.photo_id])}
              onPick={(m) => {
                const idx = menu.index;
                setMenu(null);
                if (m === "large") openLarge(idx);
                else decide(idx, m);
              }}
              onClose={() => setMenu(null)}
            />
          )}
        </div>
      )}
      {hint && !leaving && (
        <div className="compare-bar" role="status">
          <span>{hint}</span>
          <button className="btn big" onClick={() => setHint(null)}>
            OK
          </button>
        </div>
      )}
      {leaving && (
        <div className="compare-bar leave" role="alertdialog" aria-label="Marks not applied">
          <strong>You marked photos but didn't apply.</strong>
          <span className="muted">{applyWords(counts, off.length).replace(/^Apply: /, "Apply will ")}.</span>
          <span className="spacer" />
          <button className="btn primary big" onClick={applyFromBar}>
            Apply <span className="kbd">Enter</span>
          </button>
          <button className="btn big" onClick={closeOrAsk}>
            Leave without changes <span className="kbd">Esc</span>
          </button>
          <button className="btn big" onClick={() => setLeaving(false)}>
            Stay
          </button>
        </div>
      )}
      {askingStack && (
        <div className="compare-bar leave" role="alertdialog" aria-label="Stack these photos?">
          <strong>Stack these {columns.length} photos?</strong>
          <span className="muted">You ticked them in Look-alikes. Stacked, they show as one stack, so you can keep the best.</span>
          <span className="spacer" />
          <button className="btn primary big" autoFocus onClick={stackAndLeave}>
            Stack <span className="kbd">Enter</span>
          </button>
          <button className="btn big" onClick={onClose}>
            Leave them apart <span className="kbd">Esc</span>
          </button>
        </div>
      )}
    </div>
  );
}

/** Whether every photo was taken the same day: the short line then shows only the time. */
function sameDay(view: MergeView | null): boolean {
  const taken = view?.rows.find((r) => r.field === "taken");
  if (!taken) return false;
  const days = new Set(taken.values.map((v) => (v.value ?? "").slice(0, 10)).filter(Boolean));
  return days.size === 1 && taken.values.every((v) => /T|\s\d\d:/.test(v.value ?? ""));
}

/** Every detail of one photo, rows that differ highlighted and blanks saying Blank (the boards). */
function DetailRows({ view, index }: { view: MergeView; index: number }) {
  const columns = view.columns;
  const col = columns[index];
  return (
    <dl className="compare-rows">
      {view.rows.map((row) => {
        const v = showValue(row.field, row.values[index]?.value ?? null, col);
        const smaller = row.field === "size" && row.differs && columns.some((c) => (c.width ?? 0) * (c.height ?? 0) > (col.width ?? 0) * (col.height ?? 0));
        return (
          <div key={row.field} className={`compare-row${row.differs ? " differs" : ""}`}>
            <dt>{rowLabel(row.field, row.label)}</dt>
            <dd className={v === null ? "blank" : row.field === "favourite" && v === "No" ? "plain" : smaller ? "worse" : ""}>{v ?? "Blank"}</dd>
          </div>
        );
      })}
    </dl>
  );
}

/** Right-click on a photo: the same choices as the keys. */
function CompareMenu({ x, y, letter, marked, onPick, onClose }: { x: number; y: number; letter: string; marked: boolean; onPick: (m: Mark | "large") => void; onClose: () => void }) {
  useEffect(() => {
    const close = () => onClose();
    const t = setTimeout(() => document.addEventListener("mousedown", close), 0);
    return () => {
      clearTimeout(t);
      document.removeEventListener("mousedown", close);
    };
  }, [onClose]);
  const item = (label: string, m: Mark | "large", keys?: string) => (
    <li>
      <button className="menu-item" role="menuitem" onMouseDown={(e) => e.stopPropagation()} onClick={() => onPick(m)}>
        <span className="menu-label">{label}</span>
        {keys && <span className="menu-keys">{keys}</span>}
      </button>
    </li>
  );
  const fit = useFitOnScreen<HTMLDivElement>(x, y);
  return (
    <div ref={fit.ref} className="popover menu-list context compare-menu" style={fit.style} role="menu" aria-label={`Photo ${letter}`} onMouseDown={(e) => e.stopPropagation()}>
      <div className="menu-heading">Photo {letter}</div>
      <ul>
        {item("Keep this one", "keep", "K")}
        {item("Keep only this one", "only", "Enter")}
        {item("Red X", "delete", "X")}
        {item("Unmark", "unmark", marked ? undefined : "not marked")}
        <li className="sep" role="separator" />
        {item("Open large", "large", "Space")}
      </ul>
    </div>
  );
}

/** Letters while short ("A and C"), a count when long ("11 photos"): one short line, never a long list. */
function few(list: string[]): string {
  return list.length > 4 ? `${list.length} photos` : letters(list);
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
  const who = few(keptLetters);
  const o = view.other_details;
  const filledIn = filledOnce(view.filled_in);
  const otherFields = once(o.fields, (f) => `${f.field}\u001f${f.outcome}`);
  const otherCount = o.filled_in + o.staying + o.blank_everywhere + o.not_copied + o.kept_on_record;
  // The details shown under the photos that keeping does not change (size and folder have their own words).
  const changed = new Set([...filledIn.map((f) => f.field), ...view.differences.map((d) => d.field), "size", "folder"]);
  const stays = [...new Set(view.rows.filter((r) => !changed.has(r.field) && r.values.some((v) => v.value !== null && v.value !== "")).map((r) => r.label))];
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
      {filledIn.length > 0 && (
        <div className="keep-box filled">
          <div className="keep-box-head">
            {keptLetters.length > 1
              ? `${filledIn.length === 1 ? "1 detail" : `${filledIn.length} details`} missing in ${who} will be filled in, in each one that lacks ${filledIn.length === 1 ? "it" : "them"}`
              : `${who} is missing ${filledIn.length === 1 ? "this" : `these ${filledIn.length}`}. ${filledIn.length === 1 ? "It" : "They"} will be filled in`}
          </div>
          <dl className="facts">
            {filledIn.map((f) => (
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
            {otherFields.map((f) => (
              <li key={`${f.field}:${f.outcome}`}>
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
          ? `${few(trashLetters)} ${trashLetters.length === 1 ? "goes" : "go"} to Trash. You can bring ${trashLetters.length === 1 ? "it" : "them"} back, and every detail stays on record.`
          : "Nothing goes to Trash."}
      </p>
    </>
  );
}
