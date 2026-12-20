/**
 * The sidebar's width and whether it is shown, for Photo Review's layout:
 * - a draggable divider between the sidebar and the main area (also the arrow keys when it has
 *   the focus); double-click puts the default width back;
 * - Ctrl+B (Settings › Keys can change it) and the toolbar button hide and show the sidebar;
 * - both are kept between sessions, as the sidebar's open and closed sections are.
 * Everything beside the sidebar sits in Photo Review's grid, whose first column is --side-w.
 */
import { useCallback, useEffect, useRef, useState, type CSSProperties, type KeyboardEvent as ReactKeyboardEvent, type MouseEvent as ReactMouseEvent } from "react";
import { keepChoice, readChoice, useChoiceElsewhere } from "../state/choices";
import { gridCovered, windowOver } from "../state/keyScope";
import { pageZoom } from "../state/pageZoom";

export const SIDE_DEFAULT = 248;
export const SIDE_MIN = 180;
export const SIDE_MAX = 480;
const STORE = "pyphoto.sidebar";

export const clampWidth = (w: number) => Math.round(Math.min(SIDE_MAX, Math.max(SIDE_MIN, w)));

function read(): { width: number; shown: boolean } {
  try {
    const kept = JSON.parse(readChoice(STORE) ?? "{}");
    return { width: typeof kept.width === "number" ? clampWidth(kept.width) : SIDE_DEFAULT, shown: kept.shown !== false };
  } catch {
    return { width: SIDE_DEFAULT, shown: true };
  }
}

function save(width: number, shown: boolean): void {
  keepChoice(STORE, JSON.stringify({ width, shown }));
}

function typing(t: EventTarget | null): boolean {
  const el = t as HTMLElement | null;
  return !!el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA" || el.tagName === "SELECT" || el.isContentEditable);
}

export function useSidebarLayout() {
  const [kept] = useState(read);
  const [width, setWidth] = useState(kept.width);
  const [shown, setShownState] = useState(kept.shown);
  const now = useRef({ width, shown });
  now.current = { width, shown };

  useChoiceElsewhere(STORE, () => {
    const k = read();
    setWidth(k.width);
    setShownState(k.shown);
  });

  const setShown = useCallback((next: boolean | ((s: boolean) => boolean)) => {
    setShownState((s) => {
      const v = typeof next === "function" ? next(s) : next;
      save(now.current.width, v);
      return v;
    });
  }, []);
  const resize = useCallback((w: number) => {
    const v = clampWidth(w);
    setWidth(v);
    save(v, now.current.shown);
  }, []);

  // Ctrl+B: hide or show the sidebar (a changed key in Settings › Keys arrives as Ctrl+B).
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!(e.ctrlKey || e.metaKey) || e.altKey || e.shiftKey || e.key.toLowerCase() !== "b" || typing(e.target) || windowOver(null) || gridCovered()) return;
      e.preventDefault();
      setShown((s) => !s);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [setShown]);

  const startDrag = (e: ReactMouseEvent) => {
    if (e.button !== 0) return;
    e.preventDefault();
    const x0 = e.clientX;
    const w0 = now.current.width;
    document.body.classList.add("side-resizing");
    const move = (m: MouseEvent) => setWidth(clampWidth(w0 + (m.clientX - x0) / pageZoom()));
    const up = (m: MouseEvent) => {
      window.removeEventListener("mousemove", move);
      window.removeEventListener("mouseup", up);
      document.body.classList.remove("side-resizing");
      resize(w0 + (m.clientX - x0) / pageZoom());
    };
    window.addEventListener("mousemove", move);
    window.addEventListener("mouseup", up);
  };
  const onKeyDown = (e: ReactKeyboardEvent) => {
    const step = e.shiftKey ? 48 : 16;
    if (e.key === "ArrowLeft") resize(now.current.width - step);
    else if (e.key === "ArrowRight") resize(now.current.width + step);
    else if (e.key === "Home") resize(SIDE_MIN);
    else if (e.key === "End") resize(SIDE_MAX);
    else return;
    e.preventDefault();
  };

  const divider = shown ? (
    <div
      className="side-resizer"
      role="separator"
      aria-orientation="vertical"
      aria-label="Sidebar width"
      aria-valuenow={width}
      aria-valuemin={SIDE_MIN}
      aria-valuemax={SIDE_MAX}
      tabIndex={0}
      title="Drag to widen or narrow the sidebar; double-click for the usual width"
      onMouseDown={startDrag}
      onDoubleClick={() => resize(SIDE_DEFAULT)}
      onKeyDown={onKeyDown}
    />
  ) : null;

  const style = { "--side-w": `${width}px` } as CSSProperties;
  return { width, shown, setShown, style, divider };
}
