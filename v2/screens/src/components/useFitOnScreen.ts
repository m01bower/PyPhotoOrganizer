/**
 * Keep a menu opened at the pointer fully inside the window.
 *
 * What: the menu opens with its top-left corner at the pointer. When that would run past the bottom
 * of the window it opens upwards (its bottom at the pointer); when that would run past the top as
 * well, it sits against the top edge. The same for the right edge (it opens to the left). A window
 * too small for the whole menu shows it from the top edge, scrolling inside (max-height in CSS).
 * Why: a right-click on a photo low in the grid cut the menu off at the bottom of the app.
 */
import { useLayoutEffect, useRef, useState, type CSSProperties } from "react";
import { pageZoom } from "../state/pageZoom";

const EDGE = 8;

/** Where a box of size w×h opened at (x, y) fits in a window of size vw×vh. */
export function fitAt(x: number, y: number, w: number, h: number, vw: number, vh: number): { left: number; top: number } {
  // Down/right from the pointer; else up/left from it; else as close to the far edge as fits.
  const place = (p: number, size: number, room: number) => {
    if (p + size <= room - EDGE) return p;
    if (p - size >= EDGE) return p - size;
    return Math.max(EDGE, room - EDGE - size);
  };
  return { left: place(x, w, vw), top: place(y, h, vh) };
}

/** A ref for the menu and its fixed position, moved after the first layout so it fits. */
export function useFitOnScreen<T extends HTMLElement>(x: number, y: number): { ref: React.RefObject<T>; style: CSSProperties } {
  const ref = useRef<T>(null);
  const [pos, setPos] = useState<{ left: number; top: number }>({ left: x / pageZoom(), top: y / pageZoom() });
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const r = el.getBoundingClientRect();
    const z = pageZoom();
    setPos(fitAt(x / z, y / z, r.width / z, r.height / z, window.innerWidth / z, window.innerHeight / z));
  }, [x, y]);
  return { ref, style: { position: "fixed", left: pos.left, top: pos.top, maxHeight: `calc(var(--vh, 1vh) * 100 - ${2 * EDGE}px)`, overflowY: "auto" } };
}
