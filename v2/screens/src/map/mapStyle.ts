/**
 * The map's look: a MapLibre style over the Protomaps basemap files the engine serves from this
 * machine's maps folder (Spec 3, Map files; Spec 7, Map data). No map server, account or key.
 *
 * - The built-in world map (zoom 0 to 10) is drawn everywhere.
 * - Each downloaded area (street level, zoom up to 15) is drawn on top of it from zoom 10, so the
 *   places in the operator's photos show every street.
 * - "© OpenStreetMap contributors" is shown, as the data licence requires, and Protomaps (CC-099).
 *
 * Layers follow the Protomaps basemap schema (v4): earth, water, landcover, landuse, roads,
 * boundaries, buildings, places. Muted colours, the same in both themes (Spec 7, Light mode), so
 * the blue photo bubbles stand out.
 */
import type { FilterSpecification, LayerSpecification, SourceSpecification, StyleSpecification } from "maplibre-gl";

export const MAPS_BASE = "/maps";
export const ATTRIBUTION =
  '<a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer">© OpenStreetMap contributors</a>' +
  ' · <a href="https://protomaps.com" target="_blank" rel="noreferrer">Protomaps</a>';
/** Areas draw from zoom 9: a country in more detail starts there, over the world map's zoom 0-8 (CC-099). */
export const AREA_FROM_ZOOM = 9;
const FONT = ["Noto Sans Regular"];
/** Fill layers draw areas only: rivers and streams in the same source layer are lines. */
const POLYGONS: FilterSpecification = ["==", ["geometry-type"], "Polygon"];
const FONT_BOLD = ["Noto Sans Medium"];

const C = {
  earth: "#ece8dc",
  water: "#a9c7d6",
  park: "#d3e2c2",
  forest: "#c6d9b3",
  urban: "#e3ded2",
  building: "#d8d2c4",
  road: "#ffffff",
  major: "#fbe4b4",
  highway: "#f2c77a",
  casing: "#cfc7b6",
  boundary: "#9a8fa8",
  label: "#3b3a36",
  halo: "rgba(255,255,255,0.85)",
  waterLabel: "#3f6b80",
};

/** The address MapLibre fetches pmtiles from, absolute (the pmtiles protocol needs a full URL). */
export function pmtilesUrl(origin: string, file: string): string {
  return `pmtiles://${origin}${MAPS_BASE}/${file}`;
}

export interface MapFiles {
  /** this page's origin, e.g. http://127.0.0.1:8765 */
  origin: string;
  /** area IDs (list_map_areas) of downloaded areas */
  areas: string[];
}

function source(url: string): SourceSpecification {
  return { type: "vector", url, attribution: ATTRIBUTION };
}

/** The basemap layers for one source; minzoom keeps an area's layers to street level. */
export function basemapLayers(src: string, minzoom = 0): LayerSpecification[] {
  const z = (layer: LayerSpecification): LayerSpecification => (minzoom > 0 ? { ...layer, minzoom } : layer);
  const id = (name: string) => `${src}-${name}`;
  const line = (name: string, kinds: string[], color: string, width: number[], from = 0): LayerSpecification =>
    z({
      id: id(name),
      type: "line",
      source: src,
      "source-layer": "roads",
      minzoom: Math.max(from, minzoom),
      filter: ["in", ["get", "kind"], ["literal", kinds]],
      layout: { "line-cap": "round", "line-join": "round" },
      paint: {
        "line-color": color,
        "line-width": ["interpolate", ["exponential", 1.6], ["zoom"], ...width],
      },
    } as LayerSpecification);
  return [
    z({ id: id("earth"), type: "fill", source: src, "source-layer": "earth", paint: { "fill-color": C.earth } }),
    z({
      id: id("landcover"),
      type: "fill",
      source: src,
      "source-layer": "landcover",
      filter: POLYGONS,
      paint: {
        "fill-color": ["match", ["get", "kind"], ["forest", "wood"], C.forest, ["grassland", "scrub"], C.park, C.earth],
        "fill-opacity": 0.6,
      },
    }),
    z({
      id: id("landuse"),
      type: "fill",
      source: src,
      "source-layer": "landuse",
      filter: POLYGONS,
      paint: {
        "fill-color": [
          "match",
          ["get", "kind"],
          ["park", "nature_reserve", "golf_course", "grass", "meadow"],
          C.park,
          ["forest", "wood"],
          C.forest,
          C.urban,
        ],
        "fill-opacity": 0.7,
      },
    }),
    z({
      id: id("water"),
      type: "fill",
      source: src,
      "source-layer": "water",
      filter: POLYGONS,
      paint: { "fill-color": C.water },
    }),
    z({
      id: id("rivers"),
      type: "line",
      source: src,
      "source-layer": "water",
      minzoom: Math.max(9, minzoom),
      filter: ["==", ["geometry-type"], "LineString"],
      paint: { "line-color": C.water, "line-width": ["interpolate", ["linear"], ["zoom"], 9, 0.5, 15, 2.5] },
    }),
    z({
      id: id("boundaries"),
      type: "line",
      source: src,
      "source-layer": "boundaries",
      filter: ["<=", ["get", "kind_detail"], 4],
      paint: {
        "line-color": C.boundary,
        "line-width": ["match", ["get", "kind_detail"], 2, 1.2, 0.6],
        "line-dasharray": [3, 2],
      },
    }),
    z({
      id: id("buildings"),
      type: "fill",
      source: src,
      "source-layer": "buildings",
      minzoom: Math.max(14, minzoom),
      paint: { "fill-color": C.building },
    }),
    line("minor", ["minor_road", "path", "other"], C.road, [11, 0.4, 16, 6], 11),
    line("major-casing", ["major_road", "highway"], C.casing, [5, 0.8, 16, 12], 5),
    line("major", ["major_road"], C.major, [5, 0.5, 16, 9], 5),
    line("highway", ["highway"], C.highway, [3, 0.6, 16, 10], 3),
    z({
      id: id("water-names"),
      type: "symbol",
      source: src,
      "source-layer": "water",
      filter: ["has", "name"],
      layout: { "text-field": ["get", "name"], "text-font": FONT, "text-size": 11 },
      paint: { "text-color": C.waterLabel, "text-halo-color": C.halo, "text-halo-width": 1 },
    }),
    z({
      id: id("road-names"),
      type: "symbol",
      source: src,
      "source-layer": "roads",
      minzoom: Math.max(13, minzoom),
      filter: ["has", "name"],
      layout: { "symbol-placement": "line", "text-field": ["get", "name"], "text-font": FONT, "text-size": 10 },
      paint: { "text-color": C.label, "text-halo-color": C.halo, "text-halo-width": 1 },
    }),
    z({
      id: id("places"),
      type: "symbol",
      source: src,
      "source-layer": "places",
      filter: ["in", ["get", "kind"], ["literal", ["country", "region", "locality", "neighbourhood"]]],
      layout: {
        // Countries and regions in English, as the rest of the app; towns keep their own names.
        "text-field": ["match", ["get", "kind"], ["country", "region"], ["coalesce", ["get", "name:en"], ["get", "name"]], ["get", "name"]],
        "text-font": ["match", ["get", "kind"], ["country", "region"], ["literal", FONT_BOLD], ["literal", FONT]],
        "text-size": ["match", ["get", "kind"], "country", 13, "region", 11, "locality", 12, 10],
        "text-transform": ["match", ["get", "kind"], "region", "uppercase", "none"],
        "symbol-sort-key": ["get", "min_zoom"],
      },
      paint: { "text-color": C.label, "text-halo-color": C.halo, "text-halo-width": 1.2 },
    }),
  ];
}

/** The whole style: the world map, then each downloaded area on top from street level. */
export function mapStyle({ origin, areas }: MapFiles): StyleSpecification {
  const sources: Record<string, SourceSpecification> = { world: source(pmtilesUrl(origin, "world.pmtiles")) };
  const layers: LayerSpecification[] = [
    { id: "background", type: "background", paint: { "background-color": C.water } },
    ...basemapLayers("world"),
  ];
  for (const areaId of areas) {
    const src = `area-${areaId}`;
    sources[src] = source(pmtilesUrl(origin, `area/${areaId}.pmtiles`));
    layers.push(...basemapLayers(src, AREA_FROM_ZOOM));
  }
  return {
    version: 8,
    glyphs: `${origin}${MAPS_BASE}/fonts/{fontstack}/{range}.pbf`,
    sources,
    layers,
  };
}
