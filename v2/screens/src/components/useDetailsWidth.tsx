/**
 * The right panel's width (item 9d): a draggable divider between the main area and the right panel,
 * as the sidebar has (useSidebarLayout): the arrow keys when it has the focus, double-click for the
 * usual width, kept between sessions. Photo Review's grid takes its last column from --details-w.
 */
import { useCallback, useRef, useState, type CSSProperties, type KeyboardEvent as ReactKeyboardEvent, type MouseEvent as ReactMouseEvent } from "react";
import { keepChoice, readChoice, useChoiceElsewhere } from "../state/choices";
import { pageZoom } from "../state/pageZoom";

export const DETAILS_DEFAULT = 352;
export const DETAILS_MIN = 280;
export const DETAILS_MAX = 640;
const STORE = "pyphoto.details";

export const clampDetails = (w: number) => Math.round(Math.min(DETAILS_MAX, Math.max(DETAILS_MIN, w)));

function read(): number {
  try {
    const kept = JSON.parse(readChoice(STORE) ?? "{}");
    return typeof kept.width === "number" ? clampDetails(kept.width) : DETAILS_DEFAULT;
  } catch {
    return DETAILS_DEFAULT;
  }
}

export function useDetailsWidth(shown: boolean) {
  const [width, setWidth] = useState(read);
  const now = useRef(width);
  now.current = width;

  useChoiceElsewhere(STORE, () => setWidth(read()));

  const resize = useCallback((w: number) => {
    const v = clampDetails(w);
    setWidth(v);
    keepChoice(STORE, JSON.stringify({ width: v }));
  }, []);

  // the panel is on the right: dragging left makes it wider
  const startDrag = (e: ReactMouseEvent) => {
    if (e.button !== 0) return;
    e.preventDefault();
    const x0 = e.clientX;
    const w0 = now.current;
    document.body.classList.add("side-resizing");
    const move = (m: MouseEvent) => setWidth(clampDetails(w0 - (m.clientX - x0) / pageZoom()));
    const up = (m: MouseEvent) => {
      window.removeEventListener("mousemove", move);
      window.removeEventListener("mouseup", up);
      document.body.classList.remove("side-resizing");
      resize(w0 - (m.clientX - x0) / pageZoom());
    };
    window.addEventListener("mousemove", move);
    window.addEventListener("mouseup", up);
  };
  const onKeyDown = (e: ReactKeyboardEvent) => {
    const step = e.shiftKey ? 48 : 16;
    if (e.key === "ArrowLeft") resize(now.current + step);
    else if (e.key === "ArrowRight") resize(now.current - step);
    else if (e.key === "Home") resize(DETAILS_MIN);
    else if (e.key === "End") resize(DETAILS_MAX);
    else return;
    e.preventDefault();
  };

  const divider = shown ? (
    <div
      className="details-resizer"
      role="separator"
      aria-orientation="vertical"
      aria-label="Right panel width"
      aria-valuenow={width}
      aria-valuemin={DETAILS_MIN}
      aria-valuemax={DETAILS_MAX}
      tabIndex={0}
      title="Drag to widen or narrow the right panel; double-click for the usual width"
      onMouseDown={startDrag}
      onDoubleClick={() => resize(DETAILS_DEFAULT)}
      onKeyDown={onKeyDown}
    />
  ) : null;

  const style = { "--details-w": `${width}px` } as CSSProperties;
  return { width, style, divider };
}
