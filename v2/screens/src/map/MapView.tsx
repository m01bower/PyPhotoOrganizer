/**
 * The map (Spec 7, Map and location review): numbered bubbles that split as the map zooms in,
 * the photos of a clicked bubble in the panel on the right, the year bar along the bottom, and
 * how many photos have no position, pointing to Location review.
 *
 * The engine groups the positions into cells per zoom (places/list_map_bubbles); the screen asks
 * again only when the map stops moving (about 0.2 seconds) and keeps answers per view, so going
 * back is instant.
 *
 * The divider between the map and the photos drags, and three buttons in the top bar pick a large
 * map, half and half, or mostly photos (mapLayout.ts); the photos flow into as many columns as fit
 * and are browsed in place like the grid (MapPhotos.tsx).
 */
import { useLibraryChanges } from "../state/changes";
import { Columns2, Download, Filter, Map as MapIcon, MapPin, LayoutGrid, Search } from "lucide-react";
import { Marker, type Map as MlMap } from "maplibre-gl";
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { call, callAll } from "../api/client";
import type { MapBounds, MapBubble, MapSummary, PhotoSummary } from "../api/types";
import { useNotices } from "../state/notices";
import { photoStore } from "../state/photoStore";
import { useMarks, type Marks } from "../state/useMarks";
import type { GridSize } from "../components/PhotoGrid";
import { DIVIDER, PRESETS, useMapLayout, type MapPreset } from "./mapLayout";
import { MapPhotos } from "./MapPhotos";
import { MapCanvas, frameOnPhotos, viewBounds, viewZoom, type MapProblem } from "./MapCanvas";
import { MapPictureNote } from "./MapData";
import { WorldMapDownload } from "./WorldMapDownload";
import { MapPlaces, PLACE_LEVELS, type PlaceRow } from "./MapPlaces";
import { useFindPositions } from "./useFindPositions";
import { BackToPhotos } from "../components/BackToPhotos";
import { CloseButton } from "../components/CloseButton";

const SETTLE_MS = 200;
const MAX_BUBBLES = 2000;
const WORLD: MapBounds = { south: -90, west: -180, north: 90, east: 180 };

interface Props {
  /** The current filter (C8 JSON), so the map shows the same photos as the grid; null for all. */
  query?: Record<string, unknown> | null;
  /** What query finds, in words ("Needs a date", an album's name): said above the map with Show all photos. */
  scopeTitle?: string;
  onLocationReview: () => void;
  onMapStorage: () => void;
  /** Use visible area as filter: the visible area becomes the location part of the filter. */
  onUseArea?: (bounds: MapBounds) => void;
  /** Opens the large view on ids at start; back is called with the last photo shown when it closes. */
  onOpenPhotos?: (ids: number[], start: number, back?: (last: number) => void) => void;
  /** The grid's thumbnail size, so the photos beside the map are as large as in the grid. */
  size?: GridSize;
  showMarks?: boolean;
  /** Photo Review's marks (one Undo for both); the map makes its own when alone. */
  marks?: Marks;
  /** Delete marked photos… for these photos (the right-click menu). */
  onDeleteMarked?: (ids: number[]) => void;
  /** Told the visible area whenever the map settles (Map storage offers it for Add an area…). */
  onView?: (bounds: MapBounds) => void;
  onClose: () => void;
}

const photoCount = (n: number) => `${n.toLocaleString()} photo${n === 1 ? "" : "s"}`;

export function bubbleClass(b: MapBubble, selected: boolean): string {
  const guessed = b.precision.estimated + b.precision.area > b.count / 2;
  return ["map-bubble", b.count === 1 ? "single" : "", guessed ? "guessed" : "", selected ? "selected" : ""]
    .filter(Boolean)
    .join(" ");
}

/** A bubble's width on screen: 16 px for one photo, 30 px for 2, up to 54 px for 100 or more. */
export function bubbleSize(count: number): number {
  return count === 1 ? 16 : Math.round(30 + Math.min(24, 8 * Math.log10(count)));
}

/**
 * Bubbles that would overlap on screen joined into one (the engine's cells can sit side by side,
 * so two bubbles of neighbouring cells drew on top of each other): the count added up, the place
 * weighted by count, the bounds joined. project gives a bubble's screen point.
 */
export function joinOverlapping(bubbles: MapBubble[], project: (b: MapBubble) => { x: number; y: number }): MapBubble[] {
  const out: { b: MapBubble; x: number; y: number }[] = [];
  for (const b of [...bubbles].sort((p, q) => q.count - p.count)) {
    const at = project(b);
    const near = out.find((o) => Math.hypot(o.x - at.x, o.y - at.y) < (bubbleSize(o.b.count) + bubbleSize(b.count)) / 2 + 2);
    if (!near) {
      out[out.length] = { b, ...at };
      continue;
    }
    const a = near.b;
    const n = a.count + b.count;
    near.b = {
      latitude: (a.latitude * a.count + b.latitude * b.count) / n,
      longitude: (a.longitude * a.count + b.longitude * b.count) / n,
      count: n,
      photo_id: null,
      bounds: {
        south: Math.min(a.bounds.south, b.bounds.south),
        west: Math.min(a.bounds.west, b.bounds.west),
        north: Math.max(a.bounds.north, b.bounds.north),
        east: Math.max(a.bounds.east, b.bounds.east),
      },
      precision: {
        exact: a.precision.exact + b.precision.exact,
        estimated: a.precision.estimated + b.precision.estimated,
        area: a.precision.area + b.precision.area,
        operator: a.precision.operator + b.precision.operator,
      },
    };
  }
  return out.map((o) => o.b);
}

/** True when no photo has a position at all, so the map can only show the base map. */
export function noPositions(summary: MapSummary): boolean {
  return !summary.years.some((y) => y.count > 0);
}

const PRESET_ICONS: Record<MapPreset, ReactNode> = {
  map: <MapIcon size={16} aria-hidden />,
  half: <Columns2 size={16} aria-hidden />,
  photos: <LayoutGrid size={16} aria-hidden />,
};

export function MapView({
  query: givenQuery = null,
  scopeTitle,
  onLocationReview,
  onMapStorage,
  onUseArea,
  onOpenPhotos,
  onView,
  onClose,
  size = "medium",
  showMarks = true,
  marks: givenMarks,
  onDeleteMarked,
}: Props) {
  const { fail, notify } = useNotices();
  const ownMarks = useMarks();
  const marks = givenMarks ?? ownMarks;
  const bodyRef = useRef<HTMLDivElement>(null);
  const layout = useMapLayout(bodyRef);
  const mapRef = useRef<MlMap | null>(null);
  const [liveMap, setLiveMap] = useState<MlMap | null>(null);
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
  // Opened from a list or an album the map shows only its photos; Show all photos widens it to the library.
  const [all, setAll] = useState(false);
  const query = all ? null : givenQuery;
  /** Photos with a position in the whole library, asked only when the photos shown have none. */
  /** Why the map isn't shown (null: it is, or is still opening): the places are listed in its stead. */
  const [problem, setProblem] = useState<MapProblem | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [libraryPlaced, setLibraryPlaced] = useState<number | null | undefined>(undefined);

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
  useLibraryChanges(["photos"], () => {
    cache.current.clear(); // photos came, went or moved: the same view is asked for again
    void load();
  });

  const settle = useCallback(() => {
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => void load(), SETTLE_MS);
  }, [load]);

  useEffect(
    () => () => {
      window.clearTimeout(timer.current);
      markers.current.forEach((m) => m.remove());
    },
    [],
  );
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
        photoStore.put(photos);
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
    const shown = joinOverlapping(bubbles, (b) => map.project([b.longitude, b.latitude]));
    for (const b of shown) {
      const el = document.createElement("button");
      el.className = bubbleClass(b, picked?.key === JSON.stringify(b.bounds));
      if (b.count > 1) {
        const size = bubbleSize(b.count);
        el.style.height = `${size}px`;
        el.style.minWidth = `${size}px`;
        el.style.borderRadius = `${size / 2}px`;
      }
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

  // The map opens on where the photos are (the boards open on Italy, not the world); with no
  // positions it stays on the world.
  const ready = useCallback(
    (map: MlMap) => {
      mapRef.current = map;
      setLiveMap(map);
      setProblem(null); // a slow map that came after all
      setPicked(null);
      map.on("moveend", settle);
      void frameOnPhotos(map, query)
        .catch(() => false)
        .then(() => load());
    },
    [settle, load, query],
  );

  // Without the map the counts and the year bar are the whole world's.
  useEffect(() => {
    if (!problem) return;
    let live = true;
    setBubbles([]);
    call("places/get_map_summary", { bounds: WORLD, query })
      .then((s) => live && setSummary(s))
      .catch((e) => live && fail(e, "The map could not load its photos"));
    return () => {
      live = false;
    };
  }, [problem, query, fail]);
  useEffect(() => {
    if (problem) setPicked(null); // the list starts again for another year or other photos
  }, [problem, year, query]);
  const onProblem = useCallback((why: MapProblem) => {
    mapRef.current = null;
    setLiveMap(null);
    setProblem(why);
  }, []);
  const retry = () => {
    cache.current.clear();
    mapRef.current = null;
    setLiveMap(null);
    setProblem(null);
    setPicked(null);
    setSummary(null);
    setAttempt((n) => n + 1);
  };
  const openPlace = async (row: PlaceRow) => {
    try {
      const photos = await callAll<"filters/list_photos", PhotoSummary>(
        "filters/list_photos",
        { filter: row.filter, group_by: PLACE_LEVELS, group_keys: row.keys, page_size: 1000 },
        1000,
      );
      photoStore.put(photos);
      setPicked({ key: row.key, photos });
    } catch (e) {
      fail(e, "The photos of this place could not be listed");
    }
  };

  // The map re-fits whenever its share of the window changes.
  useEffect(() => {
    const id = window.requestAnimationFrame(() => mapRef.current?.resize());
    return () => window.cancelAnimationFrame(id);
  }, [layout.width, layout.body]);

  // Show all photos (or back): frame the map on the photos now shown and ask again.
  const firstQuery = useRef(true);
  useEffect(() => {
    if (firstQuery.current) {
      firstQuery.current = false;
      return;
    }
    cache.current.clear();
    setPicked(null);
    const map = mapRef.current;
    if (map) void frameOnPhotos(map, query).catch(() => false).then(() => load());
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [all]);

  // The photos shown have no position: does the library have some? Then say so, with Show all photos.
  const scoped = query !== null;
  const noneHere = !!summary && noPositions(summary);
  useEffect(() => {
    if (!scoped || !noneHere) return;
    let live = true;
    call("places/get_map_summary", { bounds: { south: -90, west: -180, north: 90, east: 180 }, query: null })
      .then((s) => live && setLibraryPlaced(s.photos_in_view))
      .catch(() => live && setLibraryPlaced(null));
    return () => {
      live = false;
    };
  }, [scoped, noneHere]);

  const find = useFindPositions(() => {
    cache.current.clear();
    const map = mapRef.current;
    if (map) void frameOnPhotos(map, query).catch(() => false).then(() => load());
  });

  const importPhotos = () => {
    onClose();
    window.dispatchEvent(new CustomEvent("pyphoto:menu", { detail: "file.import" }));
  };

  const years = summary?.years ?? [];
  const most = Math.max(1, ...years.map((y) => y.count));
  return (
    <div className="map-window" role="dialog" aria-label="Map">
      <header className="map-head">
        <BackToPhotos onBack={onClose} esc />
        <strong className="map-title">
          <MapPin size={15} aria-hidden /> Map
        </strong>
        <span className="muted">{summary ? `${photoCount(summary.photos_in_view)} ${problem ? "with a place" : "in view"}` : "Loading…"}</span>
        {givenQuery !== null && (
          <span className="map-scope" role="status">
            {all ? (
              <>
                All photos ·{" "}
                <button className="link" onClick={() => setAll(false)}>
                  Only {scopeTitle ? `“${scopeTitle}”` : "the photos shown"}
                </button>
              </>
            ) : (
              <>
                Only {scopeTitle ? `“${scopeTitle}”` : "the photos shown"} ·{" "}
                <button className="link" onClick={() => setAll(true)}>
                  Show all photos
                </button>
              </>
            )}
          </span>
        )}
        <span className="spacer" />
        <div className="map-sizes" role="group" aria-label="Map and photos sizes">
          {PRESETS.map((p) => (
            <button
              key={p.key}
              className={`btn ghost map-size${layout.preset === p.key ? " on" : ""}`}
              title={p.label}
              aria-label={p.label}
              aria-pressed={layout.preset === p.key}
              onClick={() => layout.choose(p.key)}
            >
              {PRESET_ICONS[p.key]}
            </button>
          ))}
        </div>
        <button className="btn" onClick={onLocationReview}>
          Location review
        </button>
        <button className="btn" onClick={onMapStorage}>
          Map storage
        </button>
        <CloseButton onClose={onClose} label="Close the map" />
      </header>
      <div className="map-body" ref={bodyRef}>
        <div className="map-stage">
          <MapCanvas key={attempt} onReady={ready} onProblem={onProblem} />
          {!problem && <MapPictureNote />}
          <WorldMapDownload map={problem ? null : liveMap} />
          {problem && <MapPlaces problem={problem} query={query} year={year} picked={picked?.key ?? null} onPick={(r) => void openPlace(r)} onRetry={retry} />}
        </div>
        <div
          className="map-divider"
          role="separator"
          aria-orientation="vertical"
          aria-label="Drag to give the map or the photos more room"
          title="Drag to give the map or the photos more room"
          aria-valuenow={layout.width}
          tabIndex={0}
          style={{ width: DIVIDER }}
          onMouseDown={(e) => {
            e.preventDefault();
            layout.startDrag(e.clientX);
          }}
          onKeyDown={(e) => {
            if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
              e.preventDefault();
              layout.nudge((e.key === "ArrowLeft" ? 1 : -1) * (e.shiftKey ? 100 : 20));
            }
          }}
        />
        <aside className="map-panel" aria-label="Photos here" style={{ width: layout.width }}>
          {picked ? (
            <>
              <div className="map-panel-head">
                <strong>{picked.photos.length === 1 ? "1 photo here" : `${picked.photos.length} photos here`}</strong>
                <CloseButton onClose={() => setPicked(null)} label="Close the photo panel" esc={false} />
              </div>
              <MapPhotos
                key={picked.key}
                photos={picked.photos}
                width={layout.width}
                size={size}
                showMarks={showMarks}
                marks={marks}
                onOpenPhotos={onOpenPhotos}
                onDeleteMarked={onDeleteMarked}
              />
            </>
          ) : (
            <div className="map-panel-info">
              {summary && !noPositions(summary) && <strong>{photoCount(summary.photos_in_view)} {problem ? "with a place" : "in view"}</strong>}
              {summary && noPositions(summary) && summary.no_position_count === 0 ? (
                <div className="map-empty" role="note">
                  <strong>No photos yet</strong>
                  <p>Photos whose camera or phone saved where they were taken show here as numbered bubbles once they are imported.</p>
                  <button className="btn primary map-icon-btn" onClick={importPhotos}>
                    <Download size={14} aria-hidden /> Import photos…
                  </button>
                </div>
              ) : summary && noPositions(summary) && scoped && libraryPlaced === undefined ? (
                <p className="muted">Looking…</p>
              ) : summary && noPositions(summary) && scoped && libraryPlaced ? (
                <div className="map-empty" role="note">
                  <strong>None of these photos has a position</strong>
                  <p>
                    The map shows only {scopeTitle ? `“${scopeTitle}”` : "the photos shown"}, and none of them has a position.{" "}
                    {photoCount(libraryPlaced)} in the library {libraryPlaced === 1 ? "has" : "have"} one.
                  </p>
                  <button className="btn primary map-icon-btn" onClick={() => setAll(true)}>
                    <MapPin size={14} aria-hidden /> Show all photos on the map
                  </button>
                </div>
              ) : summary && noPositions(summary) ? (
                <div className="map-empty" role="note">
                  <strong>No photo has a position yet</strong>
                  <p>
                    Positions are read from the camera when photos are imported. Location suggestions looks for clues to the
                    others: a phone&apos;s location track, photos taken just before or after, place names in folders.
                  </p>
                  <button className="btn primary map-icon-btn" onClick={find.start}>
                    <Search size={14} aria-hidden /> {find.running ? "Looking for positions…" : "Look for positions now"}
                  </button>
                </div>
              ) : (
                <p>{problem ? "Click a place in the list to see its photos." : "Click a bubble to see its photos. Bubbles split as you zoom in."}</p>
              )}
              {summary && summary.no_position_count > 0 && (
                <p>
                  {photoCount(summary.no_position_count)} {summary.no_position_count === 1 ? "has" : "have"} no position. They are listed under{" "}
                  <button className="link" onClick={onLocationReview}>
                    Location review
                  </button>
                  .
                </p>
              )}
            </div>
          )}
          <p className="map-hint muted">Space opens the large view.{problem ? "" : " Double-click a bubble to zoom in."}</p>
        </aside>
      </div>
      <footer className="map-years" aria-label="Years">
        <span className="muted">Years</span>
        <button className={`year${year === null ? " on" : ""}`} onClick={() => setYear(null)}>
          <span className="bar" style={{ height: 0 }} />
          All
        </button>
        {summary && !years.length && (
          <span className="muted map-years-none">
            {summary.no_position_count ? "Each year with photos on the map shows here." : "Each year with photos on the map shows here once photos are imported."}
          </span>
        )}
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
          className="btn map-icon-btn"
          onClick={() =>
            problem
              ? notify("The map isn't shown, so there is no visible area to use. Click a place in the list to see its photos.")
              : bounds && onUseArea
              ? onUseArea(bounds)
              : notify("Use visible area as filter is not joined to the filter bar yet.")
          }
        >
          <Filter size={14} aria-hidden /> Use visible area as filter
        </button>
      </footer>
    </div>
  );
}
