/**
 * How the map window shares its width between the map and the photos beside it (operator,
 * 2026-12-17: "60 photos in that narrow column is not much space"). A divider between them drags;
 * three buttons pick a large map, half and half, or mostly photos with a small map. The photo
 * panel's width is kept on this device, like the grid's thumbnail size. The first open is the
 * boards' layout: a 340 px panel beside a large map.
 */
import { useCallback, useEffect, useLayoutEffect, useRef, useState, type RefObject } from "react";

export const PANEL_DEFAULT = 340;
/** Below this the panel cannot show two thumbnails side by side. */
export const PANEL_MIN = 260;
/** The map never gets narrower than this while the window has room for it. */
export const MAP_MIN = 240;
export const DIVIDER = 6;
export const PANEL_KEY = "pyphoto.mapPanelWidth";

export type MapPreset = "map" | "half" | "photos";

export const PRESETS: { key: MapPreset; label: string }[] = [
  { key: "map", label: "Large map" },
  { key: "half", label: "Half map, half photos" },
  { key: "photos", label: "Mostly photos, small map" },
];

export function readPanelWidth(): number {
  try {
    const v = Number(localStorage.getItem(PANEL_KEY));
    return Number.isFinite(v) && v >= PANEL_MIN ? Math.round(v) : PANEL_DEFAULT;
  } catch {
    return PANEL_DEFAULT;
  }
}

function savePanelWidth(w: number): void {
  try {
    localStorage.setItem(PANEL_KEY, String(Math.round(w)));
  } catch {
    /* private mode: the width lasts this visit */
  }
}

/** The panel width that fits a body this wide (0: not measured yet, taken as it is). */
export function clampPanel(width: number, body: number): number {
  if (!body) return Math.max(PANEL_MIN, Math.round(width));
  const most = body - DIVIDER - MAP_MIN;
  return Math.round(Math.max(PANEL_MIN, Math.min(width, most)));
}

/** The panel width each quick-size button gives in a body this wide. */
export function presetWidth(p: MapPreset, body: number): number {
  if (p === "map") return PANEL_DEFAULT;
  if (p === "half") return clampPanel((body - DIVIDER) / 2, body);
  return clampPanel(body - DIVIDER - Math.max(MAP_MIN, Math.round(body * 0.25)), body);
}

/** The button that gave this width, if any (so it shows as chosen). */
export function presetOf(width: number, body: number): MapPreset | null {
  for (const p of PRESETS) if (Math.abs(presetWidth(p.key, body) - width) <= 2) return p.key;
  return null;
}

export interface MapLayout {
  /** The panel's width as shown: the chosen width kept inside the window. */
  width: number;
  body: number;
  preset: MapPreset | null;
  choose: (p: MapPreset) => void;
  /** Mouse down on the divider: dragging it left widens the photos. */
  startDrag: (clientX: number) => void;
  /** Arrow keys on the divider: step pixels, plus widens the photos. */
  nudge: (step: number) => void;
}

export function useMapLayout(bodyRef: RefObject<HTMLElement | null>): MapLayout {
  const [chosen, setChosen] = useState(readPanelWidth);
  const [body, setBody] = useState(0);
  const latest = useRef({ chosen, body });
  latest.current = { chosen, body };

  useLayoutEffect(() => {
    const el = bodyRef.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const measure = () => {
      if (el.clientWidth) setBody(el.clientWidth);
    };
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    measure();
    return () => ro.disconnect();
  }, [bodyRef]);

  const keep = useCallback((w: number) => {
    const next = clampPanel(w, latest.current.body);
    setChosen(next);
    savePanelWidth(next);
  }, []);

  const choose = useCallback((p: MapPreset) => keep(presetWidth(p, latest.current.body)), [keep]);
  const nudge = useCallback((step: number) => keep(clampPanel(latest.current.chosen, latest.current.body) + step), [keep]);

  const drag = useRef<{ x: number; w: number } | null>(null);
  const startDrag = useCallback((clientX: number) => {
    drag.current = { x: clientX, w: clampPanel(latest.current.chosen, latest.current.body) };
    document.body.classList.add("map-resizing");
  }, []);
  useEffect(() => {
    const move = (e: MouseEvent) => {
      const d = drag.current;
      if (!d) return;
      setChosen(clampPanel(d.w + (d.x - e.clientX), latest.current.body));
    };
    const up = () => {
      if (!drag.current) return;
      drag.current = null;
      document.body.classList.remove("map-resizing");
      savePanelWidth(latest.current.chosen);
    };
    window.addEventListener("mousemove", move);
    window.addEventListener("mouseup", up);
    return () => {
      window.removeEventListener("mousemove", move);
      window.removeEventListener("mouseup", up);
      document.body.classList.remove("map-resizing");
    };
  }, []);

  const width = clampPanel(chosen, body);
  return { width, body, preset: body ? presetOf(width, body) : chosen === PANEL_DEFAULT ? "map" : null, choose, startDrag, nudge };
}
