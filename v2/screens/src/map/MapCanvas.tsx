/**
 * One MapLibre map reading the local Protomaps files through the engine (/maps/...), with the
 * downloaded areas on top of the world map. Used by the map view and the location review window.
 */
import { Map as MlMap, NavigationControl, ScaleControl, addProtocol, setWorkerUrl } from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
// MapLibre finds its worker next to its own module, which a bundle moves: give it the bundled file.
import workerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?url";
import { Protocol } from "pmtiles";
import { useEffect, useRef } from "react";
import { callAll } from "../api/client";
import type { MapArea, MapBounds, MapBubble } from "../api/types";
import { MAPS_BASE, mapStyle } from "./mapStyle";

/** How close the map may zoom (CC-099): to what is downloaded, the closest of the world map and the areas on this
 * computer (a street-level area 15, a country 10 or 11). null: MapLibre's own limit (an engine that can't say). */
export async function closestZoom(areas: string[]): Promise<number | null> {
  try {
    const listed = await callAll<"places/list_map_areas", MapArea>("places/list_map_areas", {});
    const zooms = listed
      .filter((a) => a.area_id === "world" ? a.status === "built_in" : areas.includes(a.area_id))
      .map((a) => a.max_zoom ?? 0);
    return zooms.length ? Math.max(...zooms) : null;
  } catch {
    return null;
  }
}

let protocolAdded = false;
function addPmtilesProtocol(): void {
  if (protocolAdded) return;
  setWorkerUrl(workerUrl);
  const protocol = new Protocol();
  addProtocol("pmtiles", protocol.tile);
  protocolAdded = true;
}

/** The downloaded areas the map draws on top of the world map: those whose file is on this computer
 * (an area downloaded on another computer of the same library is listed but has no file here). */
export async function readyAreas(): Promise<string[]> {
  const areas = await callAll<"places/list_map_areas", MapArea>("places/list_map_areas", {});
  const here = await Promise.all(
    areas
      .filter((a) => a.status === "downloaded")
      .map((a) =>
        fetch(`${MAPS_BASE}/area/${a.area_id}.pmtiles`, { method: "HEAD", credentials: "same-origin" })
          .then((r) => (r.ok ? a.area_id : null))
          .catch(() => null),
      ),
  );
  return here.filter((id): id is string => id !== null);
}

/** The visible area as MapBounds: latitudes kept to the map, longitudes to -180..180. */
export function viewBounds(map: MlMap): MapBounds {
  const b = map.getBounds();
  const clampLat = (v: number) => Math.max(-90, Math.min(90, v));
  const wrap = (v: number) => ((((v + 180) % 360) + 360) % 360) - 180;
  const whole = b.getEast() - b.getWest() >= 360;
  return {
    south: clampLat(b.getSouth()),
    north: clampLat(b.getNorth()),
    west: whole ? -180 : wrap(b.getWest()),
    east: whole ? 180 : wrap(b.getEast()),
  };
}

export function viewZoom(map: MlMap): number {
  return Math.max(0, Math.min(22, Math.round(map.getZoom())));
}

/** Why the map isn't shown: this computer can't draw it, it failed, or it is still not there after SLOW_MS. */
export type MapProblem = "cannot-draw" | "failed" | "slow";
/** A map that hasn't appeared after this long is said to be slow (it is usually there in 1 to 2 s). */
export const SLOW_MS = 12_000;
/** After an error while opening, the map gets this long to appear all the same (one missing file is no disaster). */
export const ERROR_GRACE_MS = 3_000;

/** Whether an error means the graphics can't draw a map at all (MapLibre's GPUInitializationError). */
export function cannotDraw(e: unknown): boolean {
  return /webgl|gpu|graphics|context/i.test(`${(e as Error)?.name ?? ""} ${(e as Error)?.message ?? String(e)}`);
}

interface Props {
  onReady: (map: MlMap) => void;
  /** The map can't be shown, or not yet ("slow": onReady may still follow). */
  onProblem?: (why: MapProblem) => void;
  center?: [number, number];
  zoom?: number;
  className?: string;
}

export function MapCanvas({ onReady, onProblem, center = [10, 30], zoom = 1.5, className }: Props) {
  const box = useRef<HTMLDivElement>(null);
  const ready = useRef(onReady);
  ready.current = onReady;
  const problem = useRef(onProblem);
  problem.current = onProblem;

  useEffect(() => {
    let map: MlMap | null = null;
    let gone = false;
    let loaded = false;
    let lost: number | undefined;
    const say = (why: MapProblem) => {
      if (!gone) problem.current?.(why);
    };
    let wait = window.setTimeout(() => say("slow"), SLOW_MS);
    const broke = (e: unknown) => {
      window.clearTimeout(wait);
      console.warn("The map could not be drawn:", e);
      say(cannotDraw(e) ? "cannot-draw" : "failed");
    };
    addPmtilesProtocol();
    readyAreas()
      .catch(() => [] as string[])
      .then(async (areas) => [areas, await closestZoom(areas)] as const)
      .then(([areas, maxZoom]) => {
        if (gone || !box.current) return;
        const at = box.current;
        // Made inside a try: without WebGL2 the map throws here, and nothing else would ever say so.
        const made = new MlMap({
          container: at,
          style: mapStyle({ origin: window.location.origin, areas }),
          center,
          zoom,
          ...(maxZoom != null ? { maxZoom } : {}),
          attributionControl: { compact: false },
          dragRotate: false,
        });
        made.addControl(new NavigationControl({ showCompass: false }), "top-right");
        made.addControl(new ScaleControl({ unit: "metric" }), "bottom-right");
        map = made;
        made.on("load", () => {
          loaded = true;
          window.clearTimeout(wait);
          ready.current(made);
        });
        let erred = false;
        made.on("error", (e) => {
          if (loaded || erred) return; // a tile missing later leaves a map that works
          erred = true;
          window.clearTimeout(wait);
          wait = window.setTimeout(() => broke(e.error), ERROR_GRACE_MS);
        });
        // The graphics can go away while the map is open (sleep, a driver update); it usually comes back by itself.
        made.on("webglcontextlost", () => {
          window.clearTimeout(lost);
          lost = window.setTimeout(() => say("cannot-draw"), ERROR_GRACE_MS);
        });
        made.on("webglcontextrestored", () => window.clearTimeout(lost));
      })
      .catch(broke);
    return () => {
      gone = true;
      window.clearTimeout(wait);
      window.clearTimeout(lost);
      map?.remove();
    };
    // The map is made once; center and zoom are only where it starts.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return <div ref={box} className={className ?? "map-canvas"} data-testid="map-canvas" />;
}

/** The area all the bubbles' photos lie in (null when there are none), a little wider than the photos. */
export function photoExtent(bubbles: MapBubble[]): MapBounds | null {
  if (!bubbles.length) return null;
  const pad = 0.05;
  return {
    south: Math.max(-85, Math.min(...bubbles.map((b) => b.bounds.south)) - pad),
    north: Math.min(85, Math.max(...bubbles.map((b) => b.bounds.north)) + pad),
    west: Math.max(-180, Math.min(...bubbles.map((b) => b.bounds.west)) - pad),
    east: Math.min(180, Math.max(...bubbles.map((b) => b.bounds.east)) + pad),
  };
}

const WORLD: MapBounds = { south: -90, west: -180, north: 90, east: 180 };
/** Coarse cells: enough to find where the photos are without asking for every position. */
const EXTENT_ZOOM = 3;
/** The world map goes down to zoom 8 to 10 (what is downloaded); framing stops short of 10. */
const FRAME_MAX_ZOOM = 9;

/**
 * Open the map on where the photos are (the photos of query, null for all), as the boards do
 * (MapItaly opens on Italy, not on the world). Returns false when no photo has a position, so
 * the map stays on the world.
 */
export async function frameOnPhotos(map: MlMap, query: Record<string, unknown> | null = null): Promise<boolean> {
  const cells = await callAll<"places/list_map_bubbles", MapBubble>(
    "places/list_map_bubbles",
    { bounds: WORLD, zoom: EXTENT_ZOOM, query, year: null, page_size: 1000 },
    5000,
  );
  const area = photoExtent(cells);
  if (!area) return false;
  map.fitBounds(
    [
      [area.west, area.south],
      [area.east, area.north],
    ],
    { padding: 60, maxZoom: FRAME_MAX_ZOOM, duration: 0 },
  );
  return true;
}
