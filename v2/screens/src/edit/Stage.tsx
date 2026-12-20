/**
 * The picture area of the edit screens (boards EditView, EditBeforeAfter, UnderwaterPhoto):
 * - FitPicture: the photo fitted to the room it has (made larger or smaller), or zoomed in from
 *   there with scroll bars and drag to move (the middle mouse button always moves it; Space held
 *   shows a grab hand); overlays (the crop box, labels) sit on the photo.
 * - ZoomButtons: Fit and the zoom-in button of the top bar (Ctrl + / Ctrl − / Ctrl 0).
 * - useColouredDepth: the engine's depth map (light is near, dark is far) in the board's
 *   colours, near light yellow to far dark purple.
 */
import { ZoomIn, ZoomOut } from "lucide-react";
import { useEffect, useLayoutEffect, useRef, useState, type CSSProperties, type ReactNode, type Ref, type MouseEvent as ReactMouseEvent, type PointerEvent as ReactPointerEvent } from "react";
import { pageZoom } from "../state/pageZoom";

export const ZOOMS = [1, 1.5, 2, 3, 4];

/** One step in (1), out (-1) or back to fit (0). */
export function zoomStep(z: number, dir: 1 | -1 | 0): number {
  if (dir === 0) return 1;
  if (dir === 1) return ZOOMS.find((s) => s > z) ?? z;
  return [...ZOOMS].reverse().find((s) => s < z) ?? 1;
}

export function ZoomButtons({ zoom, onZoom }: { zoom: number; onZoom: (dir: 1 | -1 | 0) => void }) {
  return (
    <span className="btn-pair">
      <button className="btn" onClick={() => onZoom(0)} title="Fit the photo to the window (Ctrl 0)">
        {zoom === 1 ? "Fit" : `${Math.round(zoom * 100)}%`}
      </button>
      <button className="btn" onClick={() => onZoom(1)} aria-label="Zoom in" title="Zoom in (Ctrl +)">
        <ZoomIn size={14} aria-hidden="true" />
      </button>
      {zoom > 1 && (
        <button className="btn" onClick={() => onZoom(-1)} aria-label="Zoom out" title="Zoom out (Ctrl −)">
          <ZoomOut size={14} aria-hidden="true" />
        </button>
      )}
    </span>
  );
}

interface FitProps {
  src: string;
  alt: string;
  zoom: number;
  /** A label on the photo's top left ("Original", "Edited"). */
  label?: string;
  frameRef?: Ref<HTMLDivElement>;
  frameClass?: string;
  onClick?: (e: ReactMouseEvent) => void;
  onPointerMove?: (e: ReactPointerEvent) => void;
  onPointerUp?: (e: ReactPointerEvent) => void;
  /** The picture's own size, once loaded. */
  onSize?: (size: { w: number; h: number }) => void;
  /** Drag to move a zoomed photo: always, never, or for the drags this says (the crop box keeps its own). */
  pan?: boolean | ((e: ReactPointerEvent) => boolean);
  /** Space is held: a grab hand, and every drag moves the photo. */
  grabbing?: boolean;
  /** A move was asked for (Space or the middle button) with nothing to move: the photo is at Fit. */
  onPanAtFit?: () => void;
  /** The picture's live look while a slider moves (a turn, filters), before the engine draws it. */
  imgStyle?: CSSProperties;
  /** Ctrl + the mouse wheel zooms in (1) or out (-1); without Ctrl the wheel scrolls a zoomed photo. */
  onZoom?: (dir: 1 | -1) => void;
  children?: ReactNode;
}

export function FitPicture({ src, alt, zoom, label, frameRef, frameClass = "", onClick, onPointerMove, onPointerUp, onSize, pan = true, grabbing = false, onPanAtFit, imgStyle, onZoom, children }: FitProps) {
  const box = useRef<HTMLDivElement>(null);
  const [room, setRoom] = useState({ w: 0, h: 0 });
  const [own, setOwn] = useState<{ w: number; h: number } | null>(null);
  const grab = useRef<{ x: number; y: number; left: number; top: number } | null>(null);
  const [moving, setMoving] = useState(false);

  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    const measure = () => setRoom({ w: el.clientWidth, h: el.clientHeight });
    measure();
    if (typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const fit = own && room.w > 0 && room.h > 0 ? Math.min(room.w / own.w, room.h / own.h) : null;
  const style = fit && own ? { width: Math.round(own.w * fit * zoom), height: Math.round(own.h * fit * zoom) } : undefined;

  // Keep the middle in view when zooming.
  const last = useRef(zoom);
  useEffect(() => {
    const el = box.current;
    if (!el || last.current === zoom) return;
    const k = zoom / last.current;
    last.current = zoom;
    el.scrollLeft = (el.scrollLeft + el.clientWidth / 2) * k - el.clientWidth / 2;
    el.scrollTop = (el.scrollTop + el.clientHeight / 2) * k - el.clientHeight / 2;
  }, [zoom]);

  // Ctrl + wheel zooms (a listener that may stop the browser's own page zoom)
  const zoomRef = useRef(onZoom);
  zoomRef.current = onZoom;
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const onWheel = (e: WheelEvent) => {
      if (!(e.ctrlKey || e.metaKey) || !zoomRef.current) return;
      e.preventDefault();
      zoomRef.current(e.deltaY < 0 ? 1 : -1);
    };
    el.addEventListener("wheel", onWheel, { passive: false });
    return () => el.removeEventListener("wheel", onWheel);
  }, []);

  const zoomed = zoom > 1;
  const panning = zoomed && (pan !== false || grabbing);
  const end = () => {
    grab.current = null;
    setMoving(false);
  };
  return (
    <div
      className={`ed-fit${panning ? " panning" : ""}${grabbing ? " grab" : ""}${moving ? " moving" : ""}`}
      ref={box}
      onPointerDown={(e) => {
        const el = box.current;
        if (!el) return;
        const middle = e.button === 1;
        if (!middle && e.button !== 0) return;
        const asked = middle || grabbing; // a move asked for plainly, whatever is under the pointer
        if (!asked && !(pan === true || (typeof pan === "function" && pan(e)))) return;
        if (middle) e.preventDefault(); // no autoscroll
        if (!zoomed) {
          if (asked) onPanAtFit?.();
          return;
        }
        grab.current = { x: e.clientX, y: e.clientY, left: el.scrollLeft, top: el.scrollTop };
        try {
          el.setPointerCapture?.(e.pointerId);
        } catch {
          /* a made-up pointer (tests) cannot be captured */
        }
        setMoving(true);
      }}
      onPointerMove={(e) => {
        const g = grab.current;
        if (!g || !box.current) return;
        box.current.scrollLeft = g.left - (e.clientX - g.x) / pageZoom();
        box.current.scrollTop = g.top - (e.clientY - g.y) / pageZoom();
      }}
      onPointerUp={end}
      onPointerCancel={end}
      onAuxClick={(e) => e.button === 1 && e.preventDefault()}
    >
      <div className={`ed-frame${style ? " fitted" : ""}${imgStyle ? " live" : ""} ${frameClass}`} style={style} ref={frameRef} onClick={onClick} onPointerMove={onPointerMove} onPointerUp={onPointerUp}>
        <img
          src={src}
          alt={alt}
          draggable={false}
          style={imgStyle}
          onLoad={(e) => {
            const img = e.currentTarget;
            if (!img.naturalWidth) return;
            const size = { w: img.naturalWidth, h: img.naturalHeight };
            setOwn(size);
            onSize?.(size);
          }}
        />
        {label && <span className="ed-badge">{label}</span>}
        {children}
      </div>
    </div>
  );
}

/** The size to ask the engine to draw at for a stage of this room: no larger than the screen shows. */
export function stageSize(room: { w: number; h: number }, pixelRatio = typeof window === "undefined" ? 1 : window.devicePixelRatio || 1): "screen" | "large" {
  const long = Math.max(room.w, room.h) * pixelRatio;
  return long > 0 && long <= 800 ? "large" : "screen";
}

/** The room an element has, kept up to date as the window changes. */
export function useRoom(ref: { current: HTMLElement | null }): { w: number; h: number } {
  const [room, setRoom] = useState({ w: 0, h: 0 });
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const measure = () => setRoom((r) => (r.w === el.clientWidth && r.h === el.clientHeight ? r : { w: el.clientWidth, h: el.clientHeight }));
    measure();
    if (typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, [ref]);
  return room;
}

/** Magma-like colours from far (0) to near (1). */
const STOPS: [number, [number, number, number]][] = [
  [0, [12, 7, 38]],
  [0.3, [81, 18, 124]],
  [0.55, [183, 55, 121]],
  [0.78, [252, 137, 97]],
  [1, [252, 236, 175]],
];

export function depthColour(t: number): [number, number, number] {
  const v = Math.min(1, Math.max(0, t));
  for (let i = 1; i < STOPS.length; i++) {
    const [t1, c1] = STOPS[i];
    const [t0, c0] = STOPS[i - 1];
    if (v <= t1) {
      const f = (v - t0) / (t1 - t0);
      return [0, 1, 2].map((k) => Math.round(c0[k] + (c1[k] - c0[k]) * f)) as [number, number, number];
    }
  }
  return STOPS[STOPS.length - 1][1];
}

/** CSS gradient of the legend, near on the left. */
export const DEPTH_LEGEND = `linear-gradient(to right, ${[...STOPS].reverse().map(([t, c]) => `rgb(${c.join(",")}) ${Math.round((1 - t) * 100)}%`).join(", ")})`;

/** The depth map in colour; the grey one when the browser cannot draw (it stays readable). */
export function useColouredDepth(url: string | null): string | null {
  const [out, setOut] = useState<string | null>(null);
  useEffect(() => {
    setOut(null);
    if (!url) return;
    let live = true;
    const img = new Image();
    img.onload = () => {
      if (!live) return;
      try {
        const c = document.createElement("canvas");
        c.width = img.naturalWidth;
        c.height = img.naturalHeight;
        const g = c.getContext("2d");
        if (!g || !c.width) throw new Error("no canvas");
        g.drawImage(img, 0, 0);
        const data = g.getImageData(0, 0, c.width, c.height);
        const lut = Array.from({ length: 256 }, (_, i) => depthColour(i / 255));
        for (let i = 0; i < data.data.length; i += 4) {
          const [r, gr, b] = lut[data.data[i]];
          data.data[i] = r;
          data.data[i + 1] = gr;
          data.data[i + 2] = b;
        }
        g.putImageData(data, 0, 0);
        setOut(c.toDataURL("image/png"));
      } catch {
        setOut(url);
      }
    };
    img.onerror = () => live && setOut(url);
    img.src = url;
    return () => {
      live = false;
    };
  }, [url]);
  return out ?? url;
}
