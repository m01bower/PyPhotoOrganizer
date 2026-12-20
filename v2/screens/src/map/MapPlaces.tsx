/**
 * The photos' places as a list, for when the map itself can't be shown: the computer can't draw it (no WebGL2),
 * it failed, or it is taking very long. Says so in plain words, with Try again. A place's photos open in the
 * panel on the right, as a bubble's do.
 */
import { MapPin, RefreshCw } from "lucide-react";
import { useEffect, useState } from "react";
import { call } from "../api/client";
import { FILTER_VERSION } from "../api/filters";
import type { Filter, FilterRule, GroupLevel, PhotoGroup, PhotoGroups } from "../api/types";
import { useNotices } from "../state/notices";
import type { MapProblem } from "./MapCanvas";

export const PROBLEM_WORDS: Record<MapProblem, { title: string; why: string }> = {
  "cannot-draw": {
    title: "This computer can't draw the map",
    why: "Its graphics are too old, or are switched off. Your photos and their places are safe.",
  },
  failed: { title: "The map could not be shown", why: "Something went wrong while it was opening. Your photos and their places are safe." },
  slow: { title: "The map is taking a long time", why: "It shows here by itself as soon as it is ready." },
};

export interface PlaceRow {
  key: string;
  name: string;
  count: number;
  /** A country's heading line; its towns follow it. */
  heading: boolean;
  filter: Filter;
  keys: string[];
}

export const PLACE_LEVELS: GroupLevel[] = ["country", "city"];
const NO_PLACE = "No location"; // the engine's heading for photos without a place name (core/filters/_photos.py)
const ANYWHERE: FilterRule = { type: "rule", kind: "gps_area", area: { shape: "box", south: -90, west: -180, north: 90, east: 180, include_estimated: true } };

/** The photos the map shows (its query and year) as a filter, with more rules when given. */
export function mapFilter(query: Record<string, unknown> | null, year: number | null, more: FilterRule[] = []): Filter {
  const given = query as unknown as Filter | null;
  const rules: FilterRule[] = [...(year === null ? [] : [{ type: "rule" as const, kind: "years" as const, years: [year] }]), ...more];
  return {
    version: FILTER_VERSION,
    include_in_review: given?.include_in_review ?? true,
    root: {
      type: "group",
      negate: false,
      items: [...(given?.root.items.length ? [given.root] : []), ...rules].map((node) => ({ join: "and" as const, node })),
    },
  } as Filter;
}

async function groupsOf(filter: Filter): Promise<PhotoGroup[]> {
  const out: PhotoGroup[] = [];
  let cursor: string | null = null;
  do {
    const r: PhotoGroups = await call("filters/list_photo_groups", { filter, group_by: PLACE_LEVELS, page_size: 1000, cursor });
    out.push(...r.groups.items);
    cursor = r.groups.next_cursor || null;
  } while (cursor);
  return out;
}

/** The list: each country with its towns, then the photos whose position has no place name. */
export function placeRows(named: PhotoGroup[], placed: PhotoGroup[], all: Filter, withPosition: Filter): PlaceRow[] {
  const rows: PlaceRow[] = [];
  let country: string | null = null;
  for (const g of named) {
    if (g.level === 1) country = g.label === NO_PLACE ? null : g.label;
    if (country === null) continue;
    const name = g.level === 1 ? g.label : g.label === NO_PLACE ? `Elsewhere in ${country}` : g.label;
    rows.push({ key: g.keys.join("|"), name, count: g.count, heading: g.level === 1, filter: all, keys: g.keys });
  }
  const unnamed = placed.find((g) => g.level === 1 && g.label === NO_PLACE);
  if (unnamed) rows.push({ key: "unnamed", name: "Other places, name not known", count: unnamed.count, heading: true, filter: withPosition, keys: unnamed.keys });
  return rows;
}

interface Props {
  problem: MapProblem;
  query: Record<string, unknown> | null;
  year: number | null;
  picked: string | null;
  onPick: (row: PlaceRow) => void;
  onRetry: () => void;
}

export function MapPlaces({ problem, query, year, picked, onPick, onRetry }: Props) {
  const { fail } = useNotices();
  const [rows, setRows] = useState<PlaceRow[] | null>(null);
  const asked = JSON.stringify([query, year]);
  useEffect(() => {
    let live = true;
    const all = mapFilter(query, year);
    const withPosition = mapFilter(query, year, [ANYWHERE]);
    setRows(null);
    Promise.all([groupsOf(all), groupsOf(withPosition)])
      .then(([named, placed]) => live && setRows(placeRows(named, placed, all, withPosition)))
      .catch((e) => {
        if (!live) return;
        setRows([]);
        fail(e, "The places could not be listed");
      });
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [asked, fail]);

  const words = PROBLEM_WORDS[problem];
  return (
    <section className="map-places" aria-label="Places">
      <div className="map-empty" role="status">
        <strong>{words.title}</strong>
        <p>
          {words.why} {rows?.length ? "Here are the places instead: click one to see its photos." : ""}
        </p>
        <button className="btn map-icon-btn" onClick={onRetry}>
          <RefreshCw size={14} aria-hidden /> Try the map again
        </button>
      </div>
      {rows === null ? (
        <p className="muted">Looking for the places…</p>
      ) : !rows.length ? (
        <p className="muted">None of these photos has a place yet.</p>
      ) : (
        <ul>
          {rows.map((r) => (
            <li key={r.key}>
              <button className={`map-place${r.heading ? " heading" : ""}${picked === r.key ? " on" : ""}`} aria-pressed={picked === r.key} onClick={() => onPick(r)}>
                {r.heading && <MapPin size={16} aria-hidden />}
                <span className="map-place-name">{r.name}</span>
                <span className="muted">
                  {r.count.toLocaleString()} photo{r.count === 1 ? "" : "s"}
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
