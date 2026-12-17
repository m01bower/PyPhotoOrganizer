import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { LocationGroup, LocationSuggestion, MapArea, MapBubble } from "../api/types";
import { NoticeArea, NoticeProvider } from "../state/notices";
import { fakeEngine, photo, type FakeEngine } from "../test/fakeEngine";
import { LocationReview, around, badge } from "./LocationReview";
import { photoExtent } from "./MapCanvas";
import { foundWords } from "./useFindPositions";
import { MapStorage, sizeWords } from "./MapStorage";
import { MapView, bubbleClass, joinOverlapping, noPositions } from "./MapView";
import { AREA_FROM_ZOOM, ATTRIBUTION, mapStyle } from "./mapStyle";

// jsdom has no WebGL: the map itself is replaced by a stand-in that loads at once, on the world.
const fitted: unknown[] = [];
vi.mock("maplibre-gl", () => {
  class FakeMap {
    on(event: string, run: () => void) {
      if (event === "load") setTimeout(run, 0);
    }
    addControl() {}
    remove() {}
    getBounds() {
      return { getSouth: () => -60, getNorth: () => 80, getWest: () => -180, getEast: () => 180 };
    }
    getZoom() {
      return 1.5;
    }
    fitBounds(b: unknown) {
      fitted.push(b);
    }
    project() {
      return { x: 0, y: 0 };
    }
    getSource() {
      return undefined;
    }
    addSource() {}
    addLayer() {}
  }
  class FakeMarker {
    setLngLat() {
      return this;
    }
    addTo() {
      return this;
    }
    on() {}
    remove() {}
  }
  return {
    Map: FakeMap,
    Marker: FakeMarker,
    NavigationControl: class {},
    ScaleControl: class {},
    addProtocol: () => undefined,
    setWorkerUrl: () => undefined,
  };
});
vi.mock("pmtiles", () => ({
  Protocol: class {
    tile = () => undefined;
  },
}));
vi.mock("maplibre-gl/dist/maplibre-gl.css", () => ({}));
vi.mock("maplibre-gl/dist/maplibre-gl-worker.mjs?url", () => ({ default: "/worker.mjs" }));

const page = <T,>(items: T[]) => ({ items, next_cursor: "", total: items.length });

let engine: FakeEngine;
beforeEach(() => {
  engine = fakeEngine(3);
  engine.on("places/list_map_areas", () => page([]));
});
afterEach(() => {
  engine.restore();
  fitted.length = 0;
});

const bubble = (lat: number, lon: number, count: number): MapBubble => ({
  latitude: lat,
  longitude: lon,
  count,
  photo_id: null,
  bounds: { south: lat - 0.1, west: lon - 0.1, north: lat + 0.1, east: lon + 0.1 },
  precision: { exact: count, estimated: 0, area: 0, operator: 0 },
});
const WORLD_SUMMARY = (photos: number, none: number) => ({
  years: photos ? [{ year: 2019, count: photos }] : [],
  photos_in_view: photos,
  no_position_count: none,
});

describe("a fresh library on the map", () => {
  it("opens on where the photos are, not the world", async () => {
    engine.on("places/list_map_bubbles", () => page([bubble(43.3, 11.3, 10), bubble(36.7, -3.9, 10)]));
    engine.on("places/get_map_summary", () => WORLD_SUMMARY(20, 4));
    render(
      <NoticeProvider>
        <MapView onLocationReview={() => undefined} onMapStorage={() => undefined} onClose={() => undefined} />
      </NoticeProvider>,
    );
    await waitFor(() => expect(fitted).toHaveLength(1));
    const [[west, south], [east, north]] = fitted[0] as [[number, number], [number, number]];
    expect([south < 36.6, north > 43.4, west < -4, east > 11.4]).toEqual([true, true, true, true]);
    expect(photoExtent([])).toBeNull();
  });

  it("with no photos at all says so and offers Import, with the year strip explained", async () => {
    engine.on("places/list_map_bubbles", () => page([]));
    engine.on("places/get_map_summary", () => WORLD_SUMMARY(0, 0));
    const closed = vi.fn();
    const menu = vi.fn();
    window.addEventListener("pyphoto:menu", menu);
    render(
      <NoticeProvider>
        <MapView onLocationReview={() => undefined} onMapStorage={() => undefined} onClose={closed} />
      </NoticeProvider>,
    );
    expect(await screen.findByText("No photos yet")).toBeInTheDocument();
    expect(screen.getByText(/Each year with photos on the map shows here once photos are imported/)).toBeInTheDocument();
    expect(fitted).toHaveLength(0);
    fireEvent.click(screen.getByRole("button", { name: /Import photos…/ }));
    expect(closed).toHaveBeenCalled();
    expect((menu.mock.calls[0][0] as CustomEvent).detail).toBe("file.import");
    window.removeEventListener("pyphoto:menu", menu);
  });

  it("with photos but no positions, looks for positions from the map itself and says what it found", async () => {
    engine.on("places/list_map_bubbles", () => page([]));
    engine.on("places/get_map_summary", () => WORLD_SUMMARY(0, 26));
    engine.on("utilities/start_utility", () => 9);
    engine.on("jobs/get_job", () => ({
      job_id: 9, type: "location_suggestions", state: "succeeded", progress_done: 1, progress_total: 1, message: null,
      result: { changed: 0, failed: [], suggested: 0 }, errors: [], created: "", started: "", finished: "",
    }));
    render(
      <NoticeProvider>
        <MapView onLocationReview={() => undefined} onMapStorage={() => undefined} onClose={() => undefined} />
        <NoticeArea />
      </NoticeProvider>,
    );
    fireEvent.click(await screen.findByRole("button", { name: /Look for positions now/ }));
    await waitFor(() => expect(engine.callsTo("utilities/start_utility")).toEqual([{ utility: "location_suggestions", options: {} }]));
    expect(await screen.findByText(/found no clue/, {}, { timeout: 3000 })).toBeInTheDocument();
  });

  it("joins bubbles that would overlap on screen, adding up their photos", () => {
    const at: Record<number, { x: number; y: number }> = { 10: { x: 100, y: 100 }, 4: { x: 110, y: 104 }, 3: { x: 400, y: 100 } };
    const out = joinOverlapping([bubble(43.3, 11.3, 4), bubble(43.7, 11.2, 10), bubble(36.7, -3.9, 3)], (b) => at[b.count]);
    expect(out.map((b) => b.count)).toEqual([14, 3]);
    expect(out[0].bounds.north).toBeCloseTo(43.8);
  });

  it("words what Location suggestions found", () => {
    const j = (suggested: number) => ({
      job_id: 1, type: "location_suggestions", state: "succeeded" as const, progress_done: 1, progress_total: 1, message: null,
      result: { changed: 0, failed: [], suggested }, errors: [], created: "", started: "", finished: "",
    });
    expect(foundWords(j(3)).text).toMatch(/found 3 suggested positions; they wait in Location review/);
    expect(foundWords(j(0)).tone).toBe("info");
  });
});

describe("location review with nothing waiting", () => {
  it("says how many photos have no position, looks for positions, and the review buttons say why they cannot act", async () => {
    engine.on("places/list_location_groups", () => page([]));
    engine.on("places/get_map_summary", () => WORLD_SUMMARY(40, 26));
    engine.on("places/list_map_bubbles", () => page([bubble(43.3, 11.3, 40)]));
    engine.on("utilities/start_utility", () => 9);
    engine.on("jobs/get_job", () => ({
      job_id: 9, type: "location_suggestions", state: "running", progress_done: 0, progress_total: null, message: null,
      result: null, errors: [], created: "", started: "", finished: null,
    }));
    render(
      <NoticeProvider>
        <LocationReview onBack={() => undefined} onClose={() => undefined} />
        <NoticeArea />
      </NoticeProvider>,
    );
    expect(await screen.findByText("No suggestions are waiting")).toBeInTheDocument();
    expect(await screen.findByText(/26 photos have no position/)).toBeInTheDocument();
    expect(screen.getByText("Nothing to review")).toBeInTheDocument();
    await waitFor(() => expect(fitted).toHaveLength(1));
    for (const name of ["Skip", "Reject", "Set place…"]) {
      fireEvent.click(screen.getByRole("button", { name }));
    }
    expect(await screen.findAllByText(/No suggestions are waiting, so there is nothing to accept/)).not.toHaveLength(0);
    expect(screen.queryByRole("dialog", { name: "Set place" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Look for positions now/ }));
    await waitFor(() => expect(engine.callsTo("utilities/start_utility")).toHaveLength(1));
  });
});

describe("map style", () => {
  it("draws the world map and each downloaded area from street level, crediting OpenStreetMap", () => {
    const style = mapStyle({ origin: "http://127.0.0.1:8765", areas: ["3"] });
    expect(style.sources.world).toMatchObject({
      url: "pmtiles://http://127.0.0.1:8765/maps/world.pmtiles",
      attribution: ATTRIBUTION,
    });
    expect(style.sources["area-3"]).toMatchObject({ url: "pmtiles://http://127.0.0.1:8765/maps/area/3.pmtiles" });
    expect(ATTRIBUTION).toContain("© OpenStreetMap contributors");
    expect(style.glyphs).toBe("http://127.0.0.1:8765/maps/fonts/{fontstack}/{range}.pbf");
    const areaLayers = style.layers.filter((l) => "source" in l && l.source === "area-3");
    expect(areaLayers.length).toBeGreaterThan(5);
    expect(areaLayers.every((l) => (l.minzoom ?? 0) >= AREA_FROM_ZOOM)).toBe(true);
    const water = style.layers.find((l) => l.id === "world-water");
    expect(water && "filter" in water && water.filter).toEqual(["==", ["geometry-type"], "Polygon"]);
  });

  it("knows when no photo has a position (a migrated archive before Location suggestions has run)", () => {
    expect(noPositions({ years: [], photos_in_view: 0, no_position_count: 2916 })).toBe(true);
    expect(noPositions({ years: [{ year: 2019, count: 0 }], photos_in_view: 0, no_position_count: 5 })).toBe(true);
    expect(noPositions({ years: [{ year: 2019, count: 3 }], photos_in_view: 0, no_position_count: 5 })).toBe(false);
  });

  it("marks single, guessed and opened bubbles", () => {
    const b: MapBubble = {
      latitude: 1,
      longitude: 1,
      count: 3,
      photo_id: null,
      bounds: { south: 0, west: 0, north: 2, east: 2 },
      precision: { exact: 1, estimated: 2, area: 0, operator: 0 },
    };
    expect(bubbleClass(b, false)).toBe("map-bubble guessed");
    expect(
      bubbleClass({ ...b, count: 1, photo_id: 4, precision: { exact: 1, estimated: 0, area: 0, operator: 0 } }, true),
    ).toBe("map-bubble single selected");
  });
});

describe("map storage", () => {
  it("lists the world map as always kept, sizes in plain words, and removes an area", async () => {
    let areas: MapArea[] = [
      {
        area_id: "world",
        name: "World (built in)",
        status: "built_in",
        size_bytes: 3_800_000_000,
        automatic: false,
        job_id: null,
      },
      {
        area_id: "2",
        name: "Nerja, Spain",
        status: "downloaded",
        size_bytes: 6_200_000,
        automatic: true,
        job_id: null,
      },
    ];
    engine.on("places/list_map_areas", () => page(areas));
    engine.on("places/delete_map_area", (p) => {
      areas = areas.filter((a) => a.area_id !== p.area_id);
      return null;
    });
    render(
      <NoticeProvider>
        <MapStorage visible={null} onClose={() => undefined} />
      </NoticeProvider>,
    );
    expect(await screen.findByText("Nerja, Spain")).toBeInTheDocument();
    expect(screen.getByText("Always kept")).toBeInTheDocument();
    expect(screen.getByText("6 MB")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Remove" }));
    await waitFor(() => expect(screen.queryByText("Nerja, Spain")).not.toBeInTheDocument());
    expect(engine.callsTo("places/delete_map_area")).toEqual([{ area_id: "2" }]);
    expect(sizeWords(3_800_000_000)).toBe("3.8 GB");
  });

  it("with no map open, finds the place by name and downloads the area around it", async () => {
    engine.on("places/find_places", () => ({
      items: [{ name: "Andalusia", level: "region", country: "Spain", region: "Andalusia", city: null, latitude: 37.5, longitude: -4.5, photo_count: 1 }],
      next_cursor: "",
      total: 1,
    }));
    engine.on("places/start_map_area_download", () => 5);
    render(
      <NoticeProvider>
        <MapStorage visible={null} onClose={() => undefined} />
      </NoticeProvider>,
    );
    fireEvent.click(await screen.findByRole("button", { name: "Add an area…" }));
    fireEvent.change(screen.getByLabelText("Place to add"), { target: { value: "Andalusia" } });
    fireEvent.click(screen.getByRole("button", { name: "Find" }));
    expect(engine.callsTo("places/start_map_area_download")).toEqual([]);
    fireEvent.click(await screen.findByRole("button", { name: "Download" }));
    await waitFor(() =>
      expect(engine.callsTo("places/start_map_area_download")).toEqual([
        { name: "Andalusia", bounds: { south: 36, north: 39, west: -6, east: -3 } },
      ]),
    );
  });
});

describe("location review", () => {
  const group: LocationGroup = {
    group_id: "2019-06-14|neighbour|high",
    label: "14 June 2019, Siena",
    method: "neighbour",
    reliability: "high",
    count: 2,
    first_taken: "2019-06-14T10:00:00",
    last_taken: "2019-06-14T11:00:00",
  };
  const sugg = (id: number, lat: number | null): LocationSuggestion => ({
    suggestion_id: id,
    photo: photo(id),
    latitude: lat,
    longitude: lat === null ? null : 11.3,
    precision: lat === null ? "area" : "estimated",
    method: "neighbour",
    reliability: "high",
    reason: "14 minutes after IMG_2041, 120 m away",
    based_on_photo_ids: [9],
    country: "Italy",
    region: "Tuscany",
    city: "Siena",
  });

  it("shows groups most reliable first and accepts the ticked photos", async () => {
    engine.on("places/list_location_groups", () => page([group]));
    engine.on("places/list_location_suggestions", () => page([sugg(1, 43.3), sugg(2, 43.31)]));
    engine.on("places/approve_location_suggestions", (p) => ({ changed: (p.items as unknown[]).length, failed: [] }));
    render(
      <NoticeProvider>
        <LocationReview onBack={() => undefined} onClose={() => undefined} />
      </NoticeProvider>,
    );
    expect(await screen.findAllByText("14 June 2019, Siena")).not.toHaveLength(0);
    const second = await screen.findByLabelText("IMG_1002.jpg");
    fireEvent.click(second); // untick one
    fireEvent.click(screen.getByRole("button", { name: "Accept 1 photos" }));
    await waitFor(() =>
      expect(engine.callsTo("places/approve_location_suggestions")).toEqual([{ items: [{ suggestion_id: 1 }] }]),
    );
  });

  it("rejects with R", async () => {
    engine.on("places/list_location_groups", () => page([group]));
    engine.on("places/list_location_suggestions", () => page([sugg(1, 43.3)]));
    engine.on("places/reject_location_suggestions", () => ({ changed: 1, failed: [] }));
    render(
      <NoticeProvider>
        <LocationReview onBack={() => undefined} onClose={() => undefined} />
      </NoticeProvider>,
    );
    await screen.findByLabelText("IMG_1001.jpg");
    fireEvent.keyDown(window, { key: "r" });
    await waitFor(() =>
      expect(engine.callsTo("places/reject_location_suggestions")).toEqual([{ suggestion_ids: [1] }]),
    );
  });

  it("words badges and the area around the suggestions", () => {
    expect(badge(sugg(1, 43.3), false)).toBe("Estimated");
    expect(badge(sugg(1, null), false)).toBe("Area only");
    expect(badge(sugg(1, 43.3), true)).toBe("Moved");
    expect(around([sugg(1, null)])).toBeNull();
    const a = around([sugg(1, 43.3)])!;
    expect([a.south, a.north, a.west, a.east].map((v) => v.toFixed(2))).toEqual(["43.28", "43.32", "11.28", "11.32"]);
  });
});
