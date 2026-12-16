/**
 * The large photo view (Spec 7): Space or double-click opens it, Esc or Space goes back.
 * Arrow keys, the side arrows or the strip step through the photos (only the selected ones when
 * several are selected). Ctrl + / Ctrl − zoom, Ctrl 0 fits, double-click jumps to full size,
 * drag moves. 1–5, 0, F, D mark the photo shown; I shows the details. Behind the photo stays
 * dark grey in both themes.
 */
import { useCallback, useEffect, useRef, useState, type PointerEvent } from "react";
import { photoImage } from "../api/client";
import { issueWords, sortIssues } from "../api/filters";
import { photoStore, usePhotoStoreVersion } from "../state/photoStore";
import { useNotices } from "../state/notices";
import type { Marks } from "../state/useMarks";
import { DetailsPanel } from "./DetailsPanel";
import { takenWords } from "./IssuesBox";
import { Colours, Stars } from "./DetailsPanel";
import { LevelBadge, RedX } from "./PhotoCell";
import { call } from "../api/client";

const ZOOMS = [1, 1.5, 2, 3, 4, 6];
const STRIP_EACH_SIDE = 8;

interface Props {
  ids: number[];
  startId: number;
  marks: Marks;
  onClose: (lastId: number) => void;
  onChanged: (ids: number[]) => void;
}

export function LargeView({ ids, startId, marks, onClose, onChanged }: Props) {
  usePhotoStoreVersion();
  const { notify } = useNotices();
  const [current, setCurrent] = useState(startId);
  const [zoom, setZoom] = useState(1);
  const [offset, setOffset] = useState({ x: 0, y: 0 });
  const [details, setDetails] = useState(false);
  const [issues, setIssues] = useState<string[]>([]);
  const drag = useRef<{ x: number; y: number; ox: number; oy: number } | null>(null);
  const at = Math.max(0, ids.indexOf(current));
  const photo = photoStore.get(current);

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
    setIssues([]);
    call("filters/get_photo", { photo_id: current })
      .then((d) => live && setIssues(sortIssues(d.issues)))
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [current]);

  const setZoomStep = useCallback((dir: 1 | -1 | 0) => {
    setZoom((z) => {
      if (dir === 0) return 1;
      const i = ZOOMS.findIndex((x) => x >= z);
      const next = ZOOMS[Math.max(0, Math.min(ZOOMS.length - 1, (i < 0 ? ZOOMS.length - 1 : i) + dir))];
      if (next === 1) setOffset({ x: 0, y: 0 });
      return next;
    });
  }, []);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      if (target && (target.tagName === "INPUT" || target.tagName === "TEXTAREA")) return;
      const ctrl = e.ctrlKey || e.metaKey;
      const one = [current];
      let handled = true;
      if (ctrl && (e.key === "+" || e.key === "=")) setZoomStep(1);
      else if (ctrl && (e.key === "-" || e.key === "_")) setZoomStep(-1);
      else if (ctrl && e.key === "0") setZoomStep(0);
      else if (ctrl) handled = false;
      else if (e.key === "Escape" || e.key === " ") onClose(current);
      else if (e.key === "ArrowRight" || e.key === "ArrowDown") go(1);
      else if (e.key === "ArrowLeft" || e.key === "ArrowUp") go(-1);
      else if (e.key === "Home") go(-ids.length);
      else if (e.key === "End") go(ids.length);
      else if (/^[0-5]$/.test(e.key)) void marks.setRating(one, Number(e.key));
      else if (e.key === "f" || e.key === "F") void marks.toggleFavourite(one);
      else if (e.key === "d" || e.key === "D") void marks.toggleRedX(one);
      else if (e.key === "i" || e.key === "I") setDetails((d) => !d);
      else handled = false;
      if (handled) {
        e.preventDefault();
        e.stopPropagation();
      }
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [current, go, ids.length, marks, onClose, setZoomStep]);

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
    setOffset({ x: drag.current.ox + e.clientX - drag.current.x, y: drag.current.oy + e.clientY - drag.current.y });
  };
  const onPointerUp = () => {
    drag.current = null;
  };

  return (
    <div className="large-view" role="dialog" aria-label="Large photo view" aria-modal="true">
      <div className="large-top">
        <button className="btn" onClick={() => onClose(current)}>
          ‹ Back to photos <span className="kbd">Esc</span>
        </button>
        <strong className="large-name">{photo?.file_name ?? ""}</strong>
        <span className="muted">{photo ? takenWords(photo.taken) : ""}</span>
        <span className="spacer" />
        {issues.length > 0 && (
          <button className="btn issue-btn" onClick={() => setDetails(true)}>
            ⚠ {issueWords(issues[0])}
          </button>
        )}
        <span className="muted">
          {at + 1} of {ids.length}
        </span>
        <button className="btn" onClick={() => setZoomStep(0)} title="Fit to screen (Ctrl 0)">
          {zoom === 1 ? "Fit" : `${Math.round(zoom * 100)}%`}
        </button>
        <button className="btn" onClick={() => setZoomStep(1)} aria-label="Zoom in" title="Zoom in (Ctrl +)">
          ＋
        </button>
        <button className="btn" onClick={() => setZoomStep(-1)} aria-label="Zoom out" title="Zoom out (Ctrl −)">
          －
        </button>
        <button className={`btn${details ? " on" : ""}`} onClick={() => setDetails((d) => !d)}>
          ⓘ Details <span className="kbd">I</span>
        </button>
      </div>
      <div className="large-main">
        <div
          className="large-stage"
          onPointerDown={onPointerDown}
          onPointerMove={onPointerMove}
          onPointerUp={onPointerUp}
          onDoubleClick={() => {
            setZoom((z) => (z === 1 ? 3 : 1));
            setOffset({ x: 0, y: 0 });
          }}
        >
          <button className="large-arrow left" aria-label="Previous photo" onClick={() => go(-1)}>
            ‹
          </button>
          {photo && (
            <div className="large-photo" style={{ transform: `translate(${offset.x}px, ${offset.y}px) scale(${zoom})`, cursor: zoom > 1 ? "grab" : "default" }}>
              <img src={photoImage(photo, zoom > 1.5 ? "full" : "screen")} alt={photo.file_name} draggable={false} />
              {photo.red_x && <RedX />}
              <div className="corner tl big-badges">
                <LevelBadge level={photo.date_level} />
                {issues.length > 0 && <span className="badge warn">⚠</span>}
              </div>
              <div className="corner tr">
                <button className={`badge heart-btn${photo.favourite ? " on" : ""}`} aria-label="Favourite" onClick={() => void marks.toggleFavourite(one)}>
                  {photo.favourite ? "♥" : "♡"}
                </button>
              </div>
              <div className="corner bl">
                <div className="badge stars-badge">
                  <Stars value={photo.rating} onSet={(n) => void marks.setRating(one, n)} />
                </div>
              </div>
            </div>
          )}
          <button className="large-arrow right" aria-label="Next photo" onClick={() => go(1)}>
            ›
          </button>
        </div>
        {details && (
          <DetailsPanel
            ids={one}
            focus={current}
            marks={marks}
            staged={{}}
            onStage={() => undefined}
            onOpenLarge={() => undefined}
            onNextIssue={() => notify("Go back to the photos (Esc) and press N for the next photo with an issue.")}
            onChanged={onChanged}
          />
        )}
      </div>
      <div className="large-strip" aria-label="Photo strip">
        {strip.map((id) => {
          const p = photoStore.get(id);
          return (
            <button key={id} className={`strip-cell${id === current ? " on" : ""}`} onClick={() => setCurrent(id)} aria-label={p?.file_name ?? `Photo ${id}`}>
              {p && <img src={photoImage(p, "small")} alt="" />}
              {p?.red_x && <RedX />}
            </button>
          );
        })}
      </div>
      <div className="large-bottom">
        <Stars value={photo?.rating ?? 0} onSet={(n) => void marks.setRating(one, n)} />
        <Colours value={photo?.colour_label} onSet={(c) => void marks.setColour(one, c)} />
        <button className={`btn${photo?.favourite ? " on" : ""}`} onClick={() => void marks.toggleFavourite(one)}>
          ♥ Favourite <span className="kbd">F</span>
        </button>
        <button className={`btn${photo?.red_x ? " on danger" : ""}`} onClick={() => void marks.toggleRedX(one)}>
          ✕ Red X <span className="kbd">D</span>
        </button>
        <span className="spacer" />
        <button className="btn ghost" onClick={() => notify("Quick Fix is not built in the screens yet; it comes with the edit view.")}>
          ✦ Quick Fix
        </button>
        <button className="btn ghost" onClick={() => notify("Rotate is not built in the screens yet; it comes with the edit view.")}>
          ↻ Rotate <span className="kbd">R</span>
        </button>
        <button className="btn ghost" onClick={() => notify("The edit view is not built in the screens yet.")}>
          ✎ Edit <span className="kbd">E</span>
        </button>
        <button className="btn ghost" onClick={() => setDetails(true)}>
          Correct date
        </button>
        <button className="btn ghost" onClick={() => notify("Add to album is not built in the screens yet.")}>
          Add to album
        </button>
        <button className="btn ghost" onClick={() => notify("Delete marked photos is not built in the screens yet; mark it with Red X (D) for now.")}>
          Delete <span className="kbd">Del</span>
        </button>
      </div>
    </div>
  );
}
