/**
 * The large photo view (Spec 7, boards LargePhoto and LargePhotoIssue): Space or double-click opens
 * it, Esc or Space goes back. Arrow keys, the side arrows or the strip step through the photos (only
 * the selected ones when several are selected). Ctrl + / Ctrl − zoom, Ctrl 0 fits, double-click
 * jumps to 300%, drag moves. 1–5, 0, F, X mark the photo shown; D opens its date choice in the details;
 * Enter puts the cursor in its Title in the details; I shows all its file information; Ctrl+P prints it;
 * R turns it; E edits it; Del offers it for deleting (CC-071, CC-073). The photo's title, when it has one, is the top bar's name.
 * The thin top bar: Back to photos, the photo's name, date and place, its issue as a coloured
 * button, n of m, zoom, Details and Open in its own window. The marks sit on the photo in the
 * grid's corners. Behind the photo follows the theme (D-42).
 */
import {
  Calendar, ChevronLeft, ChevronRight, ExternalLink, Heart, Info, Pencil, RotateCw, SquarePlus, Trash2, TriangleAlert, Wand2,
  Printer, Type, X, ZoomIn, ZoomOut,
} from "lucide-react";
import { useCallback, useEffect, useLayoutEffect, useRef, useState, type PointerEvent, type ReactNode } from "react";
import { call, photoImage } from "../api/client";
import { CheckedOutBadge, Thumb } from "./Thumb";
import { issueSeriousness, issueWords, sortIssues } from "../api/filters";
import type { PhotoDetail } from "../api/types";
import { photoStore, usePhotoStoreVersion } from "../state/photoStore";
import type { Marks } from "../state/useMarks";
import { useAsk } from "../state/useAsk";
import { Colours, DetailsPanel, Stars, runMenu, useQuickEdits } from "./DetailsPanel";
import { photoDateWords } from "./IssuesBox";
import { LevelBadge, RedX, waitingLevel } from "./PhotoCell";
import { keepsOwnKeys, tookPrintKey, windowOver } from "../state/keyScope";
import { CloseButton } from "./CloseButton";
import { VideoPlayer } from "./VideoPlayer";
import { LiveBadge, LiveMotion } from "./livePhoto";
import { MOTION_WITHOUT_PHOTO } from "./PhotoCell";
import { openOwnWindow } from "../viewer/ownWindow";
import { FitGhost, MoreMenu, useFitBar } from "./fitBar";
import { useNotices } from "../state/notices";
import { pageZoom } from "../state/pageZoom";
import { useLoadPhotos } from "../state/loadPhotos";

const ZOOMS = [1, 1.5, 2, 3, 4, 6];
const STRIP_EACH_SIDE = 8;

/** The bottom bar's buttons from the one used most to the one used least (they go behind More from the end). */
export const LARGE_BY_USE = ["Delete", "Rotate", "Edit", "Title", "Correct date", "Add to album", "Quick Fix", "Information", "Print"];

/** The issue button's words: the same headings as the Issues box, short. */
const ISSUE_BUTTON: Record<string, string> = {
  dates_disagree: "The dates disagree",
  no_date: "No date of its own",
  partial_date: "This date needs a quick look",
  unset_clock: "Date/time never set",
  likely_duplicate: "Looks like a duplicate",
  similar_stack: "Several almost the same",
};

interface Props {
  ids: number[];
  startId: number;
  marks: Marks;
  onClose: (lastId: number) => void;
  onChanged: (ids: number[]) => void;
  /** Del: go back to the photos and offer this one in Delete marked photos. */
  onDelete?: (id: number) => void;
  /** I: All file information for this photo. */
  onFileInfo?: (id: number) => void;
  /** Ctrl+P: Print… this photo (CC-073). */
  onPrint?: (id: number) => void;
}

export function LargeView({ ids, startId, marks, onClose, onChanged, onDelete, onFileInfo, onPrint }: Props) {
  usePhotoStoreVersion();
  const [current, setCurrent] = useState(startId);
  const [zoom, setZoom] = useState(1);
  const [offset, setOffset] = useState({ x: 0, y: 0 });
  const [details, setDetails] = useState(false);
  const datesAsk = useAsk(current);
  /** Enter: the details open with the cursor in the Title (CC-073). */
  const titleAsk = useAsk(current);
  const [detail, setDetail] = useState<PhotoDetail | null>(null);
  const [stage, setStage] = useState({ w: 0, h: 0 });
  const [natural, setNatural] = useState<{ w: number; h: number } | null>(null);
  const stageRef = useRef<HTMLDivElement>(null);
  const drag = useRef<{ x: number; y: number; ox: number; oy: number } | null>(null);
  const at = Math.max(0, ids.indexOf(current));
  // Photos not on the grid's page (opened from Compare, Look-alikes, a stack) are fetched: never a white stage.
  const near = ids.slice(Math.max(0, at - 2 * STRIP_EACH_SIDE), at + 2 * STRIP_EACH_SIDE + 1);
  const loaded = useLoadPhotos(near.includes(current) ? near : [current, ...near]);
  const photo = photoStore.get(current);
  const issues = detail && detail.summary.photo_id === current ? sortIssues(detail.issues) : [];
  const quickEdit = useQuickEdits(onChanged);
  const { notify } = useNotices();
  const isVideo = photo?.media_kind === "video";
  const clip = photo?.live_motion_id ?? null;
  const [moving, setMoving] = useState(false);          // the LIVE button: the Live Photo's motion plays (CC-075)
  useEffect(() => setMoving(false), [current]);

  const go = useCallback(
    (step: number) => {
      const next = ids[Math.max(0, Math.min(ids.length - 1, at + step))];
      if (next !== undefined) {
        setCurrent(next);
        setZoom(1);
        setOffset({ x: 0, y: 0 });
      }
    },
    [ids, at],
  );

  useEffect(() => {
    let live = true;
    setNatural(null);
    call("filters/get_photo", { photo_id: current })
      .then((d) => live && setDetail(d))
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [current, photo?.thumbnail_version, photo?.date_level, photo?.review_status]);

  // The photo is fitted to the stage (scaled up too), so its corners carry the marks.
  useLayoutEffect(() => {
    const el = stageRef.current;
    if (!el) return;
    const measure = () => setStage({ w: el.clientWidth, h: el.clientHeight });
    measure();
    if (typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, [details]);

  const setZoomStep = useCallback((dir: 1 | -1 | 0) => {
    setZoom((z) => {
      if (dir === 0) return 1;
      const i = ZOOMS.findIndex((x) => x >= z);
      const next = ZOOMS[Math.max(0, Math.min(ZOOMS.length - 1, (i < 0 ? ZOOMS.length - 1 : i) + dir))];
      if (next === 1) setOffset({ x: 0, y: 0 });
      return next;
    });
  }, []);

  /** Leave the view, then run a Photo Review menu item on this photo (it is the selection then). */
  const thenMenu = useCallback(
    (command: string) => {
      onClose(current);
      setTimeout(() => runMenu(command), 0);
    },
    [current, onClose],
  );

  /** Enter: the details open with the cursor in the Title. */
  const askTitle = useCallback(() => {
    setDetails(true);
    titleAsk.ask();
  }, [titleAsk]);

  /** D: the details open on the date choice (Another date in the Issues box, or Correct date). */
  const correctDate = useCallback(() => {
    setDetails(true);
    datesAsk.ask();
  }, [datesAsk]);

  const del = useCallback(() => {
    onClose(current);
    if (onDelete) onDelete(current);
    else setTimeout(() => runMenu("review.delete"), 0);
  }, [current, onClose, onDelete]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      // A window over the view (All file information, Print) has the keyboard.
      if (windowOver(".large-view") || keepsOwnKeys(e) || (target && (target.tagName === "INPUT" || target.tagName === "TEXTAREA"))) return;
      // A playing video keeps Space (play and pause) and the arrows (jump back and on) for itself; Esc still goes back.
      if (target?.tagName === "VIDEO" && (e.key === " " || e.key === "ArrowLeft" || e.key === "ArrowRight")) return;
      const ctrl = e.ctrlKey || e.metaKey;
      const one = [current];
      let handled = true;
      if (ctrl && (e.key === "+" || e.key === "=")) setZoomStep(1);
      else if (ctrl && (e.key === "-" || e.key === "_")) setZoomStep(-1);
      else if (ctrl && e.key === "0") setZoomStep(0);
      else if (ctrl && !e.shiftKey && (e.key === "p" || e.key === "P") && onPrint) {
        tookPrintKey(e);
        onPrint(current);
      }
      else if (ctrl) handled = false;
      else if (e.key === "Escape" || e.key === " ") onClose(current);
      else if (e.key === "ArrowRight") go(1);
      else if (e.key === "ArrowLeft") go(-1);
      // Up and Down do nothing here (CC-097): kept for opening and closing a stack in 4.0. Taken, so the list behind
      // the large view does not move either.
      else if (e.key === "ArrowUp" || e.key === "ArrowDown") { /* nothing yet */ }
      else if (e.key === "Home") go(-ids.length);
      else if (e.key === "End") go(ids.length);
      else if (/^[0-5]$/.test(e.key)) void marks.setRating(one, Number(e.key));
      else if (e.key === "f" || e.key === "F") void marks.toggleFavourite(one);
      else if (e.key === "x" || e.key === "X") void marks.toggleRedX(one);
      else if (e.key === "d" || e.key === "D") correctDate();
      else if ((e.key === "i" || e.key === "I") && onFileInfo) onFileInfo(current);
      else if (e.key === "Enter" && !e.shiftKey && !(target?.closest?.("button, a"))) askTitle();
      else if (e.key === "r" || e.key === "R") void quickEdit("Rotate", one);
      else if (e.key === "e" || e.key === "E") thenMenu("review.edit");
      else if (e.key === "Delete") del();
      else handled = false;
      if (handled) {
        e.preventDefault();
        e.stopPropagation();
      }
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [current, go, ids.length, marks, onClose, setZoomStep, correctDate, quickEdit, thenMenu, del, askTitle, onFileInfo, onPrint]);

  const stripStart = Math.max(0, at - STRIP_EACH_SIDE);
  const strip = ids.slice(stripStart, at + STRIP_EACH_SIDE + 1);
  const one = [current];

  const onPointerDown = (e: PointerEvent) => {
    if (zoom === 1) return;
    drag.current = { x: e.clientX, y: e.clientY, ox: offset.x, oy: offset.y };
    (e.target as Element).setPointerCapture?.(e.pointerId);
  };
  const onPointerMove = (e: PointerEvent) => {
    if (!drag.current) return;
    const z = pageZoom();
    setOffset({ x: drag.current.ox + (e.clientX - drag.current.x) / z, y: drag.current.oy + (e.clientY - drag.current.y) / z });
  };
  const onPointerUp = () => {
    drag.current = null;
  };

  // The fitted box: the whole stage height or width, keeping the photo's shape.
  const aspect = natural ? natural.w / natural.h : detail?.width && detail?.height ? detail.width / detail.height : 4 / 3;
  const box = stage.w && stage.h ? (stage.w / stage.h > aspect ? { w: stage.h * aspect, h: stage.h } : { w: stage.w, h: stage.w / aspect }) : null;
  const place = detail?.place?.city ?? detail?.place?.region ?? null;
  const name = detail?.title || photo?.file_name || "";
  const level = photo ? waitingLevel(photo) : null;
  const worst = issues[0];
  // The Issues box's "n of m": the photos with an issue among those the view steps through.
  const withIssue = ids.filter((id) => id === current ? issues.length > 0 : photoStore.get(id)?.has_issue);
  const issueAt = withIssue.indexOf(current);
  const issueNav =
    issueAt < 0
      ? null
      : {
          at: issueAt + 1,
          total: withIssue.length,
          prev: () => setCurrent(withIssue[(issueAt - 1 + withIssue.length) % withIssue.length]),
          next: () => setCurrent(withIssue[(issueAt + 1) % withIssue.length]),
        };

  // The bottom bar's buttons, in their places; those the window has no room for are behind More, least used last.
  const tools: { name: string; icon: ReactNode; keys?: string; run: () => void; tip?: string; push?: boolean }[] = [
    { name: "Quick Fix", icon: <Wand2 size={14} aria-hidden="true" />, run: () => void quickEdit("Quick Fix", one) },
    { name: "Rotate", icon: <RotateCw size={14} aria-hidden="true" />, keys: "R", run: () => void quickEdit("Rotate", one) },
    { name: "Edit", icon: <Pencil size={14} aria-hidden="true" />, keys: "E", run: () => thenMenu("review.edit") },
    { name: "Title", icon: <Type size={14} aria-hidden="true" />, keys: "Enter", run: askTitle, push: true },
    ...(onFileInfo ? [{ name: "Information", icon: <Info size={14} aria-hidden="true" />, keys: "I", run: () => onFileInfo(current), tip: "All file information: every field in the photo's file" }] : []),
    ...(onPrint ? [{ name: "Print", icon: <Printer size={14} aria-hidden="true" />, keys: "Ctrl+P", run: () => onPrint(current) }] : []),
    { name: "Correct date", icon: <Calendar size={14} aria-hidden="true" />, keys: "D", run: correctDate },
    { name: "Add to album", icon: <SquarePlus size={14} aria-hidden="true" />, run: () => thenMenu("albums.add") },
    { name: "Delete", icon: <Trash2 size={14} aria-hidden="true" />, keys: "Del", run: del },
  ];
  const fit = useFitBar(LARGE_BY_USE.filter((n) => tools.some((t) => t.name === n)));
  const face = (t: (typeof tools)[number]) => (
    <>
      {t.icon} {t.name} {t.keys && <span className="kbd">{t.keys}</span>}
    </>
  );
  const inBar = tools.filter((t) => !fit.hidden.includes(t.name));
  const pushed = inBar.find((t) => tools.indexOf(t) >= tools.findIndex((x) => x.push))?.name; // the right-hand half starts here

  return (
    <div className="large-view" role="dialog" aria-label="Large photo view" aria-modal="true">
      <div className="large-top">
        <button className="btn head-btn" onClick={() => onClose(current)}>
          <ChevronLeft size={20} aria-hidden="true" /> Back to photos <span className="kbd">Esc</span>
        </button>
        <strong className={`large-name${detail?.title ? " large-title" : ""}`} title={detail?.title ? `${detail.title} (${photo?.file_name ?? ""})` : photo?.file_name}>
          {name}
        </strong>
        <span className="muted large-when">
          {photoDateWords(photo)}
          {place ? ` · ${place}` : ""}
        </span>
        <span className="spacer" />
        {worst && !details && (
          <button className={`btn issue-btn ${issueSeriousness(worst)}`} onClick={() => setDetails(true)} title="Show the Issues box">
            <TriangleAlert size={14} aria-hidden="true" /> {ISSUE_BUTTON[worst] ?? issueWords(worst)}
          </button>
        )}
        <span className="muted">
          {at + 1} of {ids.length}
        </span>
        <span className="btn-pair">
          <button className="btn" onClick={() => setZoomStep(0)} title="Fit to screen (Ctrl 0)">
            {zoom === 1 ? "Fit" : `${Math.round(zoom * 100)}%`}
          </button>
          <button className="btn" onClick={() => setZoomStep(1)} aria-label="Zoom in" title="Zoom in (Ctrl +)">
            <ZoomIn size={14} aria-hidden="true" />
          </button>
          {zoom > 1 && (
            <button className="btn" onClick={() => setZoomStep(-1)} aria-label="Zoom out" title="Zoom out (Ctrl −)">
              <ZoomOut size={14} aria-hidden="true" />
            </button>
          )}
        </span>
        {clip !== null && (
          <button className="btn live-button" aria-pressed={moving} onClick={() => setMoving((m) => !m)}
                  title={moving ? "Click to stop the movement" : "Live Photo: click to see it move"} aria-label="LIVE: play the movement">
            <LiveBadge big />
          </button>
        )}
        {photo?.motion_without_photo && <span className="motion-note">{MOTION_WITHOUT_PHOTO}</span>}
        <button className={`btn${details ? " on" : ""}`} aria-pressed={details} onClick={() => setDetails((d) => !d)}>
          <Info size={14} aria-hidden="true" /> Details
        </button>
        {photo && (
          <button className="btn icon-only" onClick={() => void openOwnWindow(photo.photo_id, notify)} aria-label="Open in its own window" title="Open in its own window">
            <ExternalLink size={14} aria-hidden="true" />
          </button>
        )}
        <CloseButton onClose={() => onClose(current)} />
      </div>
      <div className="large-main">
        <div
          ref={stageRef}
          className="large-stage"
          onPointerDown={onPointerDown}
          onPointerMove={onPointerMove}
          onPointerUp={onPointerUp}
          onDoubleClick={() => {
            if (isVideo) return; // a video's own double-click is full screen
            setZoom((z) => (z === 1 ? 3 : 1));
            setOffset({ x: 0, y: 0 });
          }}
        >
          <button className="large-arrow left" aria-label="Previous photo" onClick={() => go(-1)}>
            <ChevronLeft size={22} aria-hidden="true" />
          </button>
          {!photo && (
            <div className="large-loading muted" role="status">
              {loaded(current) === "missing" ? "This photo could not be found. It may have been deleted." : "Loading…"}
            </div>
          )}
          {photo && (
            <div
              className={`large-photo${photo.rating ? " rated" : ""}${isVideo ? " video" : ""}`}
              style={{
                width: box?.w,
                height: box?.h,
                transform: `translate(${offset.x}px, ${offset.y}px) scale(${zoom})`,
                cursor: zoom > 1 ? "grab" : "default",
              }}
            >
              {isVideo ? (
                <VideoPlayer photo={photo} onSize={setNatural} />
              ) : (
                <img
                  src={photoImage(photo, zoom > 1.5 ? "full" : "screen")}
                  alt={photo.file_name}
                  draggable={false}
                  onLoad={(e) => setNatural({ w: e.currentTarget.naturalWidth, h: e.currentTarget.naturalHeight })}
                />
              )}
              {moving && clip !== null && (
                <LiveMotion clipId={clip} size="full" className="large-live-motion" onEnded={() => setMoving(false)} />
              )}
              {photo.red_x && <RedX />}
              <div className="corner tl big-badges">
                <LevelBadge level={level} />
                {issues.length > 0 && (
                  <button className={`badge warn ${worst ? issueSeriousness(worst) : ""}`} aria-label="Show the issues" title="Show the issues" onClick={() => setDetails(true)}>
                    <TriangleAlert size={20} strokeWidth={2.2} aria-hidden="true" />
                  </button>
                )}
              </div>
              <div className="corner tr">
                <button className={`badge heart-btn${photo.favourite ? " on" : ""}`} aria-label="Favourite" aria-pressed={photo.favourite} onClick={() => void marks.toggleFavourite(one)}>
                  <Heart size={18} fill={photo.favourite ? "currentColor" : "none"} aria-hidden="true" />
                </button>
              </div>
              <div className="corner bl">
                <div className="badge stars-badge">
                  <Stars value={photo.rating} onSet={(n) => void marks.setRating(one, n)} />
                </div>
              </div>
              <div className="corner br">
                <CheckedOutBadge photo={photo} large />
              </div>
            </div>
          )}
          <button className="large-arrow right" aria-label="Next photo" onClick={() => go(1)}>
            <ChevronRight size={22} aria-hidden="true" />
          </button>
        </div>
        {details && (
          <DetailsPanel
            ids={one}
            focus={current}
            marks={marks}
            onOpenLarge={() => undefined}
            onNextIssue={() => {
              const next = ids.slice(at + 1).find((id) => photoStore.get(id)?.has_issue);
              if (next !== undefined) setCurrent(next);
              else go(1);
            }}
            onChanged={onChanged}
            issueNav={issueNav}
            inLarge
            datesAsk={datesAsk}
            titleAsk={titleAsk}
          />
        )}
      </div>
      <div className="large-strip" aria-label="Photo strip">
        {strip.map((id) => {
          const p = photoStore.get(id);
          const lvl = p ? waitingLevel(p) : null;
          return (
            <button key={id} className={`strip-cell${id === current ? " on" : ""}`} onClick={() => setCurrent(id)} aria-label={p?.file_name ?? `Photo ${id}`}>
              {p ? <Thumb photo={p} size="small" /> : <span className="strip-loading muted">{loaded(id) === "missing" ? "?" : "…"}</span>}
              {p?.red_x && <RedX />}
              {p && (lvl || p.has_issue) && <span className={`strip-dot ${lvl ? `level-${lvl}` : "issue"}`} title={lvl ? `Date level ${lvl}` : "Has an issue"} />}
              {p?.damaged && <span className="strip-damaged" title="Damaged file" aria-label="Damaged file" />}
            </button>
          );
        })}
      </div>
      <div className="large-bottom">
        <Stars value={photo?.rating ?? 0} onSet={(n) => void marks.setRating(one, n)} />
        <Colours value={photo?.colour_label} onSet={(c) => void marks.setColour(one, c)} />
        <span className="bar-sep" />
        <button className="btn" aria-pressed={!!photo?.favourite} onClick={() => void marks.toggleFavourite(one)}>
          <Heart size={13} className={`heart-icon${photo?.favourite ? " on" : ""}`} fill={photo?.favourite ? "currentColor" : "none"} aria-hidden="true" /> Favourite <span className="kbd">F</span>
        </button>
        <button className={`btn${photo?.red_x ? " on danger" : ""}`} aria-pressed={!!photo?.red_x} onClick={() => void marks.toggleRedX(one)}>
          <X size={13} aria-hidden="true" /> Red X <span className="kbd">X</span>
        </button>
        <span className="bar-sep" />
        <FitGhost ghostRef={fit.ghostRef} className="btn ghost" items={tools.map((t) => ({ name: t.name, face: face(t) }))} />
        <div className="large-tools" ref={fit.rowRef}>
          {inBar.map((t) => (
            <button key={t.name} className={`btn ghost${t.name === pushed ? " push" : ""}`} title={t.tip} onClick={t.run}>
              {face(t)}
            </button>
          ))}
          <MoreMenu className="btn ghost" items={fit.hidden.map((n) => tools.find((t) => t.name === n)!)} />
        </div>
      </div>
    </div>
  );
}

