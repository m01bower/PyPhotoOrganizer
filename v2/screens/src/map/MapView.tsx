/**
 * The map (Spec 7, Map and location review): numbered bubbles that split as the map zooms in,
 * the photos of a clicked bubble in the panel on the right, the year bar along the bottom, and
 * how many photos have no position, pointing to Location review.
 *
 * The engine groups the positions into cells per zoom (places/list_map_bubbles); the screen asks
 * again only when the map stops moving (about 0.2 seconds) and keeps answers per view, so going
 * back is instant.
 */
import { Marker, type Map as MlMap } from "maplibre-gl";
import { useCallback, useEffect, useRef, useState } from "react";
import { call, callAll, photoImage } from "../api/client";
import type { MapBounds, MapBubble, MapSummary, PhotoSummary } from "../api/types";
import { useNotices } from "../state/notices";
import { MapCanvas, viewBounds, viewZoom } from "./MapCanvas";
import { BackToPhotos } from "../components/BackToPhotos";

const SETTLE_MS = 200;
const MAX_BUBBLES = 2000;

interface Props {
  /** The current filter (C8 JSON), so the map shows the same photos as the grid; null for all. */
  query?: Record<string, unknown> | null;
  onLocationReview: () => void;
  onMapStorage: () => void;
  /** Use visible area as filter: the visible area becomes the location part of the filter. */
  onUseArea?: (bounds: MapBounds) => void;
  onOpenPhotos?: (ids: number[], start: number) => void;
  /** Told the visible area whenever the map settles (Map storage offers it for Add an area…). */
  onView?: (bounds: MapBounds) => void;
  onClose: () => void;
}

export function bubbleClass(b: MapBubble, selected: boolean): string {
  const guessed = b.precision.estimated + b.precision.area > b.count / 2;
  return ["map-bubble", b.count === 1 ? "single" : "", guessed ? "guessed" : "", selected ? "selected" : ""]
    .filter(Boolean)
    .join(" ");
}

export function MapView({
  query = null,
  onLocationReview,
  onMapStorage,
  onUseArea,
  onOpenPhotos,
  onView,
  onClose,
}: Props) {
  const { fail, notify } = useNotices();
  const mapRef = useRef<MlMap | null>(null);
  const markers = useRef<Marker[]>([]);
  const cache = useRef(new Map<string, { bubbles: MapBubble[]; summary: MapSummary }>());
  const timer = useRef<number | undefined>(undefined);
  const [bubbles, setBubbles] = useState<MapBubble[]>([]);
  const [summary, setSummary] = useState<MapSummary | null>(null);
  const [year, setYear] = useState<number | null>(null);
  const [picked, setPicked] = useState<{ key: string; photos: PhotoSummary[] } | null>(null);
  const [bounds, setBounds] = useState<MapBounds | null>(null);
  const yearRef = useRef(year);
  yearRef.current = year;

  const load = useCallback(async () => {
    const map = mapRef.current;
    if (!map) return;
    const view = viewBounds(map);
    const zoom = viewZoom(map);
    setBounds(view);
    onView?.(view);
    const key = JSON.stringify([view, zoom, yearRef.current, query]);
    try {
      let got = cache.current.get(key);
      if (!got) {
        const [b, s] = await Promise.all([
          callAll<"places/list_map_bubbles", MapBubble>(
            "places/list_map_bubbles",
            { bounds: view, zoom, query, year: yearRef.current, page_size: 1000 },
            MAX_BUBBLES,
          ),
          call("places/get_map_summary", { bounds: view, query }),
        ]);
        got = { bubbles: b, summary: s };
        cache.current.set(key, got);
      }
      setBubbles(got.bubbles);
      setSummary(got.summary);
    } catch (e) {
      fail(e, "The map could not load its photos");
    }
  }, [fail, query, onView]);

  const settle = useCallback(() => {
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => void load(), SETTLE_MS);
  }, [load]);

  useEffect(() => () => window.clearTimeout(timer.current), []);
  useEffect(() => {
    void load();
  }, [year, load]);

  const open = useCallback(
    async (b: MapBubble) => {
      try {
        const photos = await callAll<"places/list_map_photos", PhotoSummary>(
          "places/list_map_photos",
          { bounds: b.bounds, query, year: yearRef.current, page_size: 1000 },
          1000,
        );
        setPicked({ key: JSON.stringify(b.bounds), photos });
      } catch (e) {
        fail(e, "The photos of this bubble could not be listed");
      }
    },
    [fail, query],
  );

  // Draw the bubbles as markers: blue with a white edge, the opened one with an amber ring.
  useEffect(() => {
    const map = mapRef.current;
    markers.current.forEach((m) => m.remove());
    markers.current = [];
    if (!map) return;
    for (const b of bubbles) {
      const el = document.createElement("button");
      el.className = bubbleClass(b, picked?.key === JSON.stringify(b.bounds));
      el.textContent = b.count === 1 ? "" : String(b.count);
      el.title = b.count === 1 ? "1 photo" : `${b.count} photos`;
      el.setAttribute("aria-label", el.title);
      el.addEventListener("click", (e) => {
        e.stopPropagation();
        void open(b);
      });
      el.addEventListener("dblclick", (e) => {
        e.stopPropagation();
        map.flyTo({ center: [b.longitude, b.latitude], zoom: Math.min(22, map.getZoom() + 3) });
      });
      markers.current.push(new Marker({ element: el }).setLngLat([b.longitude, b.latitude]).addTo(map));
    }
  }, [bubbles, picked, open]);

  const ready = useCallback(
    (map: MlMap) => {
      mapRef.current = map;
      map.on("moveend", settle);
      void load();
    },
    [settle, load],
  );

  const years = summary?.years ?? [];
  const most = Math.max(1, ...years.map((y) => y.count));
  return (
    <div className="map-window" role="dialog" aria-label="Map">
      <header className="map-head">
        <BackToPhotos onBack={onClose} esc />
        <strong>Map</strong>
        <span className="muted">{summary ? `${summary.photos_in_view} photos in view` : "Loading…"}</span>
        <span className="spacer" />
        <button className="btn" onClick={onLocationReview}>
          Location review
        </button>
        <button className="btn" onClick={onMapStorage}>
          Map storage
        </button>
        <button className="btn ghost" aria-label="Close the map" onClick={onClose}>
          ×
        </button>
      </header>
      <div className="map-body">
        <MapCanvas onReady={ready} />
        <aside className="map-panel" aria-label="Photos here">
          {picked ? (
            <>
              <div className="map-panel-head">
                <strong>{picked.photos.length === 1 ? "1 photo here" : `${picked.photos.length} photos here`}</strong>
                <button className="btn ghost" aria-label="Close the photo panel" onClick={() => setPicked(null)}>
                  ×
                </button>
              </div>
              <div className="map-thumbs">
                {picked.photos.map((p, i) => (
                  <img
                    key={p.photo_id}
                    src={photoImage(p, "small")}
                    alt={p.file_name}
                    title={p.file_name}
                    tabIndex={0}
                    onDoubleClick={() =>
                      onOpenPhotos?.(
                        picked.photos.map((x) => x.photo_id),
                        i,
                      )
                    }
                    onKeyDown={(e) =>
                      e.key === " " &&
                      onOpenPhotos?.(
                        picked.photos.map((x) => x.photo_id),
                        i,
                      )
                    }
                  />
                ))}
              </div>
            </>
          ) : (
            <div className="map-panel-info">
              <p>Click a bubble to see its photos here.</p>
              {summary && summary.no_position_count > 0 && (
                <p>
                  {summary.no_position_count} photos have no position.{" "}
                  <button className="link" onClick={onLocationReview}>
                    Location review
                  </button>
                </p>
              )}
            </div>
          )}
          <p className="map-hint muted">Space opens the large view. Double-click a bubble to zoom in.</p>
        </aside>
      </div>
      <footer className="map-years" aria-label="Years">
        <span className="muted">Years</span>
        <button className={`year${year === null ? " on" : ""}`} onClick={() => setYear(null)}>
          <span className="bar" style={{ height: 0 }} />
          All
        </button>
        {years.map((y) => (
          <button
            key={y.year}
            className={`year${year === y.year ? " on" : ""}`}
            title={`${y.count} photos`}
            onClick={() => setYear(year === y.year ? null : y.year)}
          >
            <span className="bar" style={{ height: `${Math.max(3, (y.count / most) * 40)}px` }} />
            {y.year}
          </button>
        ))}
        <span className="spacer" />
        <button
          className="btn"
          onClick={() =>
            bounds && onUseArea
              ? onUseArea(bounds)
              : notify("Use visible area as filter is not joined to the filter bar yet.")
          }
        >
          Use visible area as filter
        </button>
      </footer>
    </div>
  );
}
