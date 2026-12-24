/**
 * Location review (Spec 3, Location review window; Spec 7, Map and location review): suggestion
 * groups on the left, most reliable first; the map in the centre with solid pins for known
 * positions, hollow pins for suggestions (drag one to move it before accepting) and a location
 * track as a dashed line; the group's thumbnails at the bottom, each ticked by default.
 * Accept, Move, Set place…, Reject and Skip; keys A or Enter accept, R rejects, N or S skips.
 * Nothing is placed without the operator: every pin here is only a suggestion, and nothing is saved until a person
 * accepts it (CC-096). "I don't need places for these" puts the ticked photos' suggestions away (Undo brings them back).
 */
import { useLibraryVersion } from "../state/changes";
import { keepChoice, readChoice } from "../state/choices";
import { MapPin, Search } from "lucide-react";
import { Marker, type GeoJSONSource, type Map as MlMap } from "maplibre-gl";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { call, callAll } from "../api/client";
import { Thumb } from "../components/Thumb";
import type {
  LocationGroup,
  LocationSuggestion,
  MapBounds,
  MapBubble,
  Method,
  NewPlace,
  PlaceName,
  Reliability,
  SavedPlace,
  TrackPoint,
} from "../api/types";
import { useNotices } from "../state/notices";
import { MapCanvas, frameOnPhotos, type MapProblem } from "./MapCanvas";
import { MapPictureNote } from "./MapData";
import { PROBLEM_WORDS } from "./MapPlaces";
import { useFindPositions } from "./useFindPositions";
import { BackToPhotos } from "../components/BackToPhotos";
import { windowOver } from "../state/keyScope";
import { CloseButton } from "../components/CloseButton";

const METHOD_WORDS: Record<Method, string> = {
  camera: "Camera GPS",
  neighbour: "From photos taken before and after",
  track: "From a location track",
  place_name: "From place words",
  saved_place: "Saved place",
  area: "Area only",
  operator: "Set by hand",
};
/** CC-096: said at the top of the window. */
export const SUGGESTION_WORDS = "These places are only suggestions. Nothing is saved until you accept it, and you do not have to.";
/** The start of a suggestion's reason when the upgrade turned an approved-by-nobody place back (core.places._positions.TURNED_BACK). */
export const TURNED_BACK = "Was placed without your OK";
const TURNED_BACK_SEEN = "pyphoto.places.turnedBackSaid";

const RELIABILITY_WORDS: Record<Reliability, string> = { high: "High", area_only: "Area only", none: "None" };

/** The badge on a thumbnail. */
export function badge(s: LocationSuggestion, moved: boolean): string {
  if (moved) return "Moved";
  return s.latitude === null ? "Area only" : "Estimated";
}

/** The area around the suggestions, a little wider, for the known positions and the map view. */
export function around(items: LocationSuggestion[]): MapBounds | null {
  const pts = items.filter((s) => s.latitude !== null && s.longitude !== null);
  if (!pts.length) return null;
  const lats = pts.map((s) => s.latitude as number);
  const lons = pts.map((s) => s.longitude as number);
  const pad = 0.02;
  return {
    south: Math.max(-90, Math.min(...lats) - pad),
    north: Math.min(90, Math.max(...lats) + pad),
    west: Math.max(-180, Math.min(...lons) - pad),
    east: Math.min(180, Math.max(...lons) + pad),
  };
}

interface Props {
  onBack: () => void;
  onClose: () => void;
}

export function LocationReview({ onBack, onClose }: Props) {
  const { fail, notify } = useNotices();
  const [method, setMethod] = useState<Method | "">("");
  const [reliability, setReliability] = useState<Reliability | "">("");
  const [groups, setGroups] = useState<LocationGroup[] | null>(null);
  const [current, setCurrent] = useState<string | null>(null);
  const [items, setItems] = useState<LocationSuggestion[]>([]);
  const [ticked, setTicked] = useState<Set<number>>(new Set());
  const [moved, setMoved] = useState<Map<number, [number, number]>>(new Map());
  const [placing, setPlacing] = useState(false);
  const mapRef = useRef<MlMap | null>(null);
  const [mapReady, setMapReady] = useState(false);
  const [problem, setProblem] = useState<MapProblem | null>(null);
  const pins = useRef<Marker[]>([]);
  /** Photos with no position at all (null until known): what the empty list talks about. */
  const [unplaced, setUnplaced] = useState<number | null>(null);

  const loadGroups = useCallback(async () => {
    try {
      const got = await callAll<"places/list_location_groups", LocationGroup>("places/list_location_groups", {
        method: method || null,
        reliability: reliability || null,
      });
      setGroups(got);
      setCurrent((c) => (c && got.some((g) => g.group_id === c) ? c : (got[0]?.group_id ?? null)));
    } catch (e) {
      fail(e, "The suggestion groups could not be listed");
    }
  }, [method, reliability, fail]);

  const version = useLibraryVersion("photos");
  useEffect(() => {
    void loadGroups();
  }, [loadGroups, version]);

  const find = useFindPositions(() => void loadGroups());

  // With nothing to review, the map shows where the photos with a position are, and the list
  // says how many have none.
  const empty = groups !== null && !groups.length;
  useEffect(() => {
    if (!empty) return;
    call("places/get_map_summary", { bounds: { south: -90, west: -180, north: 90, east: 180 }, query: null })
      .then((s) => setUnplaced(s.no_position_count))
      .catch(() => setUnplaced(null));
    const map = mapRef.current;
    if (!map || !mapReady) return;
    let gone = false;
    void frameOnPhotos(map)
      .catch(() => false)
      .then(() =>
        callAll<"places/list_map_bubbles", MapBubble>("places/list_map_bubbles", {
          bounds: { south: -90, west: -180, north: 90, east: 180 },
          zoom: Math.round(map.getZoom()) + 2,
          page_size: 1000,
        }),
      )
      .then((known) => {
        if (gone) return;
        for (const b of known) {
          const el = document.createElement("div");
          el.className = "map-pin solid";
          el.title = b.count === 1 ? "Known position" : `${b.count} known positions`;
          pins.current = [...pins.current, new Marker({ element: el }).setLngLat([b.longitude, b.latitude]).addTo(map)];
        }
      })
      .catch(() => undefined);
    return () => {
      gone = true;
    };
  }, [empty, mapReady]);

  /** Why a review button cannot act when no suggestion is waiting (null when one is). */
  const nothing = useCallback((): boolean => {
    if (groups?.length) return false;
    notify(
      groups === null
        ? "The suggestions are still loading."
        : "No suggestions are waiting, so there is nothing to accept, move or skip. Look for positions now finds more.",
    );
    return true;
  }, [groups, notify]);

  useEffect(() => {
    setMoved(new Map());
    if (!current) {
      setItems([]);
      return;
    }
    callAll<"places/list_location_suggestions", LocationSuggestion>("places/list_location_suggestions", {
      group_id: current,
    })
      .then((got) => {
        setItems(got);
        setTicked(new Set(got.map((s) => s.suggestion_id)));
      })
      .catch((e) => fail(e, "The suggestions could not be listed"));
  }, [current, fail]);

  const group = groups?.find((g) => g.group_id === current) ?? null;

  // The map: known positions (solid), suggestions (hollow, draggable) and the track (dashed).
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady) return;
    pins.current.forEach((p) => p.remove());
    pins.current = [];
    const area = around(items);
    for (const s of items) {
      if (s.latitude === null || s.longitude === null) continue;
      const el = document.createElement("div");
      el.className = "map-pin hollow";
      el.title = `${s.photo.file_name}: ${s.reason}`;
      const pin = new Marker({ element: el, draggable: true }).setLngLat([s.longitude, s.latitude]).addTo(map);
      pin.on("dragend", () => {
        const at = pin.getLngLat();
        setMoved((m) => new Map(m).set(s.suggestion_id, [at.lat, at.lng]));
      });
      pins.current.push(pin);
    }
    if (!area) return;
    map.fitBounds(
      [
        [area.west, area.south],
        [area.east, area.north],
      ],
      { padding: 60, maxZoom: 15, duration: 0 },
    );
    let gone = false;
    callAll<"places/list_map_bubbles", MapBubble>("places/list_map_bubbles", {
      bounds: area,
      zoom: 18,
      page_size: 1000,
    })
      .then((known) => {
        if (gone) return;
        for (const b of known) {
          const el = document.createElement("div");
          el.className = "map-pin solid";
          el.title = b.count === 1 ? "Known position" : `${b.count} known positions`;
          pins.current.push(new Marker({ element: el }).setLngLat([b.longitude, b.latitude]).addTo(map));
        }
      })
      .catch(() => undefined);
    const day = group?.first_taken?.slice(0, 10);
    if (day) {
      const from = new Date(`${day}T00:00:00Z`);
      const to = new Date(`${(group?.last_taken ?? day).slice(0, 10)}T00:00:00Z`);
      from.setUTCDate(from.getUTCDate() - 1);
      to.setUTCDate(to.getUTCDate() + 2);
      callAll<"places/list_track_points", TrackPoint>(
        "places/list_track_points",
        { date_from: from.toISOString(), date_to: to.toISOString(), page_size: 1000 },
        20000,
      )
        .then((points) => !gone && drawTrack(map, points))
        .catch(() => undefined);
    } else {
      drawTrack(map, []);
    }
    return () => {
      gone = true;
    };
  }, [items, group, mapReady]);

  const tickedItems = useMemo(() => items.filter((s) => ticked.has(s.suggestion_id)), [items, ticked]);

  const next = useCallback(() => {
    if (nothing() || !groups) return;
    const i = groups.findIndex((g) => g.group_id === current);
    setCurrent(groups[(i + 1) % groups.length].group_id);
  }, [groups, current, nothing]);

  const accept = useCallback(async () => {
    if (nothing()) return;
    if (!tickedItems.length) {
      notify("Tick the photos to accept first.");
      return;
    }
    try {
      const r = await call("places/approve_location_suggestions", {
        items: tickedItems.map((s) => {
          const at = moved.get(s.suggestion_id);
          return at
            ? { suggestion_id: s.suggestion_id, latitude: at[0], longitude: at[1] }
            : { suggestion_id: s.suggestion_id };
        }),
      });
      notify(`${r.changed} photos placed${r.failed.length ? `; ${r.failed.length} could not be` : ""}.`, "done", undefined, { final: "give the photos another place on the map." });
      await loadGroups();
    } catch (e) {
      fail(e, "The positions could not be accepted");
    }
  }, [tickedItems, moved, notify, fail, loadGroups, nothing]);

  // CC-096: said once, the first time a place the upgrade turned back into a suggestion is shown.
  useEffect(() => {
    if (!items.some((s) => (s.reason ?? "").startsWith(TURNED_BACK))) return;
    if (readChoice(TURNED_BACK_SEEN)) return;
    keepChoice(TURNED_BACK_SEEN, "1");
    notify("Some places had been set by the app without your OK. They are suggestions again: accept the ones you want. Nothing was deleted and no file was changed.");
  }, [items, notify]);

  const notNeeded = useCallback(async () => {
    if (nothing()) return;
    if (!tickedItems.length) {
      notify("Tick the photos first.");
      return;
    }
    const ids = [...new Set(tickedItems.map((s) => s.photo.photo_id))];
    try {
      const r = await call("places/set_places_not_needed", { photo_ids: ids, not_needed: true });
      notify(`${r.changed} photos will not be offered places. Nothing was saved to them.`, "done", {
        label: "Undo",
        run: () => call("places/set_places_not_needed", { photo_ids: ids, not_needed: false }).then(() => void loadGroups()),
      });
      await loadGroups();
    } catch (e) {
      fail(e, "The suggestions could not be put away");
    }
  }, [tickedItems, notify, fail, loadGroups, nothing]);

  const reject = useCallback(async () => {
    if (nothing()) return;
    if (!tickedItems.length) {
      notify("Tick the suggestions to reject first.");
      return;
    }
    try {
      const r = await call("places/reject_location_suggestions", {
        suggestion_ids: tickedItems.map((s) => s.suggestion_id),
      });
      notify(`${r.changed} suggestions dropped; they will not be offered again.`, "done", undefined, { final: "place the photos on the map yourself." });
      await loadGroups();
    } catch (e) {
      fail(e, "The suggestions could not be rejected");
    }
  }, [tickedItems, notify, fail, loadGroups, nothing]);

  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (placing || windowOver(".map-window") || (e.target instanceof HTMLElement && e.target.closest("input, select, textarea"))) return;
      const k = e.key.toLowerCase();
      if (k === "a" || k === "enter") void accept();
      else if (k === "r") void reject();
      else if (k === "n" || k === "s") next();
      else if (k === "escape") onClose();
      else return;
      e.preventDefault();
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [accept, reject, next, onClose, placing]);

  return (
    <div className="map-window" role="dialog" aria-label="Location review">
      <header className="map-head">
        <BackToPhotos onBack={onClose} escHint />
        <strong className="map-title">
          <MapPin size={15} aria-hidden /> Location review
        </strong>
        <span className="muted">{groups ? `${groups.length} groups left` : "Loading…"}</span>
        <span className="muted review-says">{SUGGESTION_WORDS}</span>
        <span className="spacer" />
        <button className="btn" onClick={onBack}>
          Map
        </button>
        <CloseButton onClose={onClose} label="Close location review" />
      </header>
      <div className="review-body">
        <aside className="review-groups">
          <div className="review-filters">
            <select className="input" aria-label="Method" value={method} onChange={(e) => setMethod(e.target.value as Method | "")}>
              <option value="">Every method</option>
              {(["track", "neighbour", "place_name"] as Method[]).map((m) => (
                <option key={m} value={m}>
                  {METHOD_WORDS[m]}
                </option>
              ))}
            </select>
            <select
              className="input"
              aria-label="Reliability"
              value={reliability}
              onChange={(e) => setReliability(e.target.value as Reliability | "")}
            >
              <option value="">Any reliability</option>
              <option value="high">High</option>
              <option value="area_only">Area only</option>
            </select>
          </div>
          <div className="review-heading muted">Suggested positions</div>
          <ul>
            {groups?.map((g) => (
              <li key={g.group_id}>
                <button
                  className={`review-group${g.group_id === current ? " on" : ""}`}
                  onClick={() => setCurrent(g.group_id)}
                >
                  <span className="review-group-top">
                    <strong>{g.label}</strong>
                    <span className="muted">{g.count === 1 ? "1 photo" : `${g.count} photos`}</span>
                  </span>
                  <span className="muted">
                    {METHOD_WORDS[g.method]} · {RELIABILITY_WORDS[g.reliability]}
                  </span>
                </button>
              </li>
            ))}
          </ul>
          {empty && (
            <div className="map-empty review-empty" role="note">
              <strong>No suggestions are waiting</strong>
              <p>
                {unplaced
                  ? `${unplaced.toLocaleString()} photo${unplaced === 1 ? " has" : "s have"} no position. Location suggestions looks for clues to where they were taken.`
                  : unplaced === 0
                    ? "No photo is without a position, so there is nothing to place."
                    : "Location suggestions looks for clues to where photos without a position were taken."}
              </p>
              <button className="btn primary map-icon-btn" onClick={find.start}>
                <Search size={14} aria-hidden /> {find.running ? "Looking for positions…" : "Look for positions now"}
              </button>
            </div>
          )}
          <p className="muted pad">Nothing is placed without you. Every accepted position records how it was found.</p>
        </aside>
        <section className="review-main">
          {group ? (
            <div className="review-title">
              <strong>{group.label}</strong>
              <span className="muted">{items[0]?.reason}</span>
            </div>
          ) : (
            empty && (
              <div className="review-title">
                <strong>Nothing to review</strong>
                <span className="muted">The map shows where your photos with a position were taken. Suggested positions appear here, one group at a time, for you to accept.</span>
              </div>
            )
          )}
          <div className="review-map">
            <MapCanvas
              onReady={(m) => {
                mapRef.current = m;
                setMapReady(true);
                setProblem(null);
              }}
              onProblem={setProblem}
            />
            {!problem && <MapPictureNote />}
            {problem && (
              <div className="map-cant">
                <div className="map-empty" role="status">
                  <strong>{PROBLEM_WORDS[problem].title}</strong>
                  <p>
                    {PROBLEM_WORDS[problem].why} You can still review: the photos and the suggested places are listed here, and Accept, Skip
                    and Set place… work without the map.
                  </p>
                </div>
              </div>
            )}
            <div className="map-legend">
              <span className="map-pin solid" /> Known <span className="map-pin hollow" /> Suggested{" "}
              <span className="legend-track" /> Track
            </div>
          </div>
          <div className="review-thumbs" hidden={!items.length} style={items.length ? undefined : { display: "none" }}>
            {items.map((s) => (
              <label
                key={s.suggestion_id}
                className={`review-thumb${ticked.has(s.suggestion_id) ? " on" : ""}`}
                title={s.reason}
              >
                <input
                  type="checkbox"
                  checked={ticked.has(s.suggestion_id)}
                  onChange={() =>
                    setTicked((t) => {
                      const n = new Set(t);
                      if (n.has(s.suggestion_id)) n.delete(s.suggestion_id);
                      else n.add(s.suggestion_id);
                      return n;
                    })
                  }
                  aria-label={s.photo.file_name}
                />
                <Thumb photo={s.photo} size="small" />
                <span className="badge">{badge(s, moved.has(s.suggestion_id))}</span>
              </label>
            ))}
          </div>
          <footer className="review-foot">
            <span className="muted">{tickedItems.length} photos ticked · Enter accepts, S skips</span>
            <span className="spacer" />
            <button className="btn" onClick={() => void notNeeded()} title="No places for the ticked photos; Undo brings the suggestions back">
              I don't need places for these
            </button>
            <button className="btn" onClick={() => void reject()}>
              Reject
            </button>
            <button className="btn" onClick={next}>
              Skip
            </button>
            <button
              className="btn"
              onClick={() => !nothing() && notify("Drag a hollow pin on the map to where the photo was taken, then accept.")}
            >
              Move
            </button>
            <button className="btn" onClick={() => !nothing() && setPlacing(true)}>
              Set place…
            </button>
            <button className="btn primary" onClick={() => void accept()}>
              Accept {tickedItems.length} photos
            </button>
          </footer>
        </section>
      </div>
      {placing && (
        <SetPlace
          photoIds={tickedItems.map((s) => s.photo.photo_id)}
          onDone={() => {
            setPlacing(false);
            void loadGroups();
          }}
          onCancel={() => setPlacing(false)}
        />
      )}
    </div>
  );
}

function drawTrack(map: MlMap, points: TrackPoint[]): void {
  const data = {
    type: "Feature" as const,
    properties: {},
    geometry: { type: "LineString" as const, coordinates: points.map((p) => [p.longitude, p.latitude]) },
  };
  const src = map.getSource("track") as GeoJSONSource | undefined;
  if (src) {
    src.setData(data);
    return;
  }
  map.addSource("track", { type: "geojson", data });
  map.addLayer({
    id: "track",
    type: "line",
    source: "track",
    paint: { "line-color": "#e8934a", "line-width": 2.5, "line-dasharray": [2, 2] },
  });
}

/** Set place…: a saved place, or the area only (a country, region or town from the offline list). */
export function SetPlace({
  photoIds,
  onDone,
  onCancel,
}: {
  photoIds: number[];
  onDone: () => void;
  onCancel: () => void;
}) {
  const { fail, notify } = useNotices();
  const [saved, setSaved] = useState<SavedPlace[]>([]);
  const [text, setText] = useState("");
  const [found, setFound] = useState<PlaceName[]>([]);

  useEffect(() => {
    callAll<"places/list_saved_places", SavedPlace>("places/list_saved_places", {})
      .then(setSaved)
      .catch((e) => fail(e, "The saved places could not be listed"));
  }, [fail]);

  useEffect(() => {
    if (!text.trim()) {
      setFound([]);
      return;
    }
    const t = window.setTimeout(() => {
      call("places/find_places", { text, page_size: 12 })
        .then((p) => setFound(p.items))
        .catch(() => setFound([]));
    }, 200);
    return () => window.clearTimeout(t);
  }, [text]);

  const place = async (how: NewPlace) => {
    if (!photoIds.length) {
      notify("Tick the photos to place first.");
      return;
    }
    try {
      const r = await call("places/set_photo_place", { photo_ids: photoIds, place: how });
      notify(`${r.changed} photos placed.`, "done", undefined, { final: "give the photos another place on the map." });
      onDone();
    } catch (e) {
      fail(e, "The photos could not be placed");
    }
  };

  return (
    <div className="modal-back" onClick={onCancel}>
      <div className="modal" role="dialog" aria-label="Set place" onClick={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <strong>Set place for {photoIds.length} photos</strong>
          <span className="spacer" />
          <CloseButton onClose={onCancel} esc={false} />
        </div>
        <div className="modal-body">
          <div className="muted">Saved places</div>
          <div className="place-list">
            {saved.map((s) => (
              <button
                key={s.place_id}
                className="btn"
                onClick={() => void place({ how: "saved_place", saved_place_id: s.place_id })}
              >
                {s.name}
              </button>
            ))}
            {!saved.length && <span className="muted">No saved places yet.</span>}
          </div>
          <div className="muted">Area only: a town, region or country</div>
          <input
            autoFocus
            placeholder="Type a place name"
            aria-label="Place name"
            value={text}
            onChange={(e) => setText(e.target.value)}
          />
          <ul className="place-found">
            {found.map((p) => (
              <li key={`${p.level}|${p.country}|${p.region}|${p.city}`}>
                <button
                  className="link"
                  onClick={() => void place({ how: "area", country: p.country, region: p.region, city: p.city })}
                >
                  {[p.city, p.region, p.country].filter(Boolean).join(", ")}
                </button>
                {p.photo_count > 0 && <span className="muted"> · {p.photo_count} photos</span>}
              </li>
            ))}
          </ul>
        </div>
      </div>
    </div>
  );
}
