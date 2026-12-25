import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { LocationGroup, LocationSuggestion, MapArea, MapBubble } from "../api/types";
import { NoticeArea, NoticeProvider, useNotices } from "../state/notices";

/** Ctrl+Z's undo, as a button (the status line shows its own Undo only when floating). */
function UndoButton() {
  const { undo } = useNotices();
  return <button onClick={() => void undo()}>Test undo</button>;
}
import { fakeEngine, photo, type FakeEngine } from "../test/fakeEngine";
import { LocationReview, around, badge } from "./LocationReview";
import { photoExtent } from "./MapCanvas";
import { foundWords } from "./useFindPositions";
import { MapStorage, sizeWords } from "./MapStorage";
import { MapView, bubbleClass, joinOverlapping, noPositions } from "./MapView";
import { MAP_MIN, PANEL_DEFAULT, PANEL_KEY, PANEL_MIN, clampPanel, presetWidth } from "./mapLayout";
import { panelColumns } from "./MapPhotos";
import { AREA_FROM_ZOOM, ATTRIBUTION, mapStyle } from "./mapStyle";

// jsdom has no WebGL: the map itself is replaced by a stand-in that loads at once, on the world.
const fitted: unknown[] = [];
const resized: number[] = [];
const made: number[] = [];
/** How the stand-in map fails: it throws (no WebGL2), an error comes instead of the map, or nothing ever comes. */
const broken = vi.hoisted(() => ({ how: null as null | "throws" | "error" | "never" }));
vi.mock("maplibre-gl", () => {
  class FakeMap {
    constructor() {
      if (broken.how === "throws") throw Object.assign(new Error("WebGL2 is required to display this map."), { name: "GPUInitializationError" });
      made.push(1);
    }
    resize() {
      resized.push(1);
    }
    on(event: string, run: (e?: unknown) => void) {
      if (event === "error" && broken.how === "error") setTimeout(() => run({ error: new Error("the map file is damaged") }), 0);
      if (event === "load" && !broken.how) setTimeout(run, 0);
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
  // The bubble markers go into the page, so a test can click them.
  class FakeMarker {
    el: HTMLElement | undefined;
    constructor(opts?: { element?: HTMLElement }) {
      this.el = opts?.element;
    }
    setLngLat() {
      return this;
    }
    addTo() {
      if (this.el) document.body.appendChild(this.el);
      return this;
    }
    on() {}
    remove() {
      this.el?.remove();
    }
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
  resized.length = 0;
  made.length = 0;
  localStorage.clear();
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

describe("a map opened on a list or an album", () => {
  const NEEDS_A_DATE = { version: 1, include_in_review: true, root: { type: "group", negate: false, items: [{ join: "and", node: { type: "rule", kind: "issue", negate: false, issues: ["no_date"] } }] } };

  it("says the photos shown have no position when the library has some, and Show all photos shows them", async () => {
    // the list has no positioned photo; the whole library has 570
    engine.on("places/list_map_bubbles", (p) => page(p.query ? [] : [bubble(43.7, -71.6, 568), bubble(36.7, -3.9, 2)]));
    engine.on("places/get_map_summary", (p) => (p.query ? WORLD_SUMMARY(0, 253) : WORLD_SUMMARY(570, 2887)));
    render(
      <NoticeProvider>
        <MapView query={NEEDS_A_DATE} scopeTitle="Needs a date" onLocationReview={() => undefined} onMapStorage={() => undefined} onClose={() => undefined} />
      </NoticeProvider>,
    );
    expect(await screen.findByText("None of these photos has a position")).toBeInTheDocument();
    expect(screen.getByText(/570 photos in the library have one/)).toBeInTheDocument();
    expect(screen.queryByText("No photo has a position yet")).toBeNull();
    expect(screen.getByRole("status")).toHaveTextContent("Only “Needs a date”");
    fireEvent.click(screen.getByRole("button", { name: /Show all photos on the map/ }));
    // the stand-in map puts every bubble on one spot, so they join into one of 570
    await waitFor(() => expect(document.querySelector(".map-bubble")).toHaveTextContent("570"));
    expect(engine.callsTo("places/list_map_bubbles").at(-1)?.query).toBeNull();
    expect(screen.getByRole("status")).toHaveTextContent("All photos");
    expect(screen.getByText("570 photos in view", { selector: ".muted" })).toBeInTheDocument();
    // and back to the list
    fireEvent.click(screen.getByRole("button", { name: "Only “Needs a date”" }));
    await waitFor(() => expect(engine.callsTo("places/list_map_bubbles").at(-1)?.query).toEqual(NEEDS_A_DATE));
  });

  it("opened on the whole library it does not offer Show all photos", async () => {
    engine.on("places/list_map_bubbles", () => page([bubble(43.3, 11.3, 10)]));
    engine.on("places/get_map_summary", () => WORLD_SUMMARY(10, 0));
    render(
      <NoticeProvider>
        <MapView onLocationReview={() => undefined} onMapStorage={() => undefined} onClose={() => undefined} />
      </NoticeProvider>,
    );
    await waitFor(() => expect(document.querySelectorAll(".map-bubble")).toHaveLength(1));
    expect(screen.queryByRole("button", { name: /Show all photos/ })).toBeNull();
  });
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
        max_zoom: 8,
      },
      {
        area_id: "2",
        name: "Nerja, Spain",
        status: "downloaded",
        size_bytes: 6_200_000,
        automatic: true,
        job_id: null,
        max_zoom: 15,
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

  it("says the places are only suggestions, and puts them away with Undo (CC-096)", async () => {
    engine.on("places/list_location_groups", () => page([group]));
    engine.on("places/list_location_suggestions", () => page([sugg(1, 43.3)]));
    engine.on("places/set_places_not_needed", () => ({ changed: 1, failed: [] }));
    render(
      <NoticeProvider>
        <UndoButton />
        <LocationReview onBack={() => undefined} onClose={() => undefined} />
      </NoticeProvider>,
    );
    await screen.findByLabelText("IMG_1001.jpg");
    expect(screen.getByText(/only suggestions\. Nothing is saved until you accept it/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "I don't need places for these" }));
    await waitFor(() => expect(engine.callsTo("places/set_places_not_needed")).toEqual([{ photo_ids: [sugg(1, 43.3).photo.photo_id], not_needed: true }]));
    fireEvent.click(screen.getByRole("button", { name: "Test undo" }));
    await waitFor(() => expect(engine.callsTo("places/set_places_not_needed")).toHaveLength(2));
    expect(engine.callsTo("places/set_places_not_needed")[1]).toEqual({ photo_ids: [sugg(1, 43.3).photo.photo_id], not_needed: false });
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

describe("more room for the photos beside the map", () => {
  const WIDE = 1000; // the test setup gives every element this width
  const showMap = (extra: Partial<Parameters<typeof MapView>[0]> = {}) =>
    render(
      <NoticeProvider>
        <MapView onLocationReview={() => undefined} onMapStorage={() => undefined} onClose={() => undefined} {...extra} />
      </NoticeProvider>,
    );
  const panel = () => screen.getByRole("complementary", { name: "Photos here" });
  const panelWidth = () => parseInt(panel().style.width, 10);

  beforeEach(() => {
    localStorage.clear();
    engine.on("places/list_map_bubbles", () => page([bubble(43.3, 11.3, 3)]));
    engine.on("places/get_map_summary", () => WORLD_SUMMARY(3, 0));
    engine.on("places/list_map_photos", () => page([photo(1), photo(2), photo(3)]));
  });

  it("opens as the boards show it, and the size buttons and the divider share the width, the map re-fitting", async () => {
    showMap();
    await waitFor(() => expect(fitted).toHaveLength(1));
    expect(panelWidth()).toBe(PANEL_DEFAULT);
    expect(screen.getByRole("button", { name: "Large map" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: "Large map" })).toHaveAttribute("title", "Large map");

    resized.length = 0;
    fireEvent.click(screen.getByRole("button", { name: "Half map, half photos" }));
    expect(panelWidth()).toBe(Math.round((WIDE - 6) / 2));
    expect(screen.getByRole("button", { name: "Half map, half photos" })).toHaveAttribute("aria-pressed", "true");
    await waitFor(() => expect(resized.length).toBeGreaterThan(0));

    fireEvent.click(screen.getByRole("button", { name: "Mostly photos, small map" }));
    expect(panelWidth()).toBe(presetWidth("photos", WIDE));
    expect(WIDE - 6 - panelWidth()).toBeGreaterThanOrEqual(MAP_MIN);

    fireEvent.click(screen.getByRole("button", { name: "Large map" }));
    const divider = screen.getByRole("separator");
    fireEvent.mouseDown(divider, { clientX: 1000 });
    fireEvent.mouseMove(window, { clientX: 900 });
    fireEvent.mouseUp(window);
    expect(panelWidth()).toBe(PANEL_DEFAULT + 100);
    expect(localStorage.getItem(PANEL_KEY)).toBe(String(PANEL_DEFAULT + 100));

    // The divider stops: the photos never narrower than two thumbnails, the map never narrower than its least.
    fireEvent.mouseDown(divider, { clientX: 1000 });
    fireEvent.mouseMove(window, { clientX: 1300 });
    expect(panelWidth()).toBe(PANEL_MIN);
    fireEvent.mouseMove(window, { clientX: 0 });
    expect(panelWidth()).toBe(WIDE - 6 - MAP_MIN);
    fireEvent.mouseUp(window);
    fireEvent.keyDown(divider, { key: "ArrowRight" });
    expect(panelWidth()).toBe(WIDE - 6 - MAP_MIN - 20);
  });

  it("works in a small window: the panel and the map keep their least widths without overlapping", () => {
    expect(clampPanel(PANEL_DEFAULT, 560)).toBe(560 - 6 - MAP_MIN);
    expect(clampPanel(2000, 900)).toBe(900 - 6 - MAP_MIN);
    expect(clampPanel(100, 900)).toBe(PANEL_MIN);
    expect(presetWidth("photos", 600)).toBe(600 - 6 - MAP_MIN);
    expect(panelColumns(PANEL_DEFAULT, "medium")).toBe(2); // the boards' two columns
    expect(panelColumns(1000, "medium")).toBe(4);
    expect(panelColumns(1000, "small")).toBe(7);
  });

  it("remembers the chosen width between sessions and flows the photos into more columns", async () => {
    const first = showMap();
    await waitFor(() => expect(fitted).toHaveLength(1));
    fireEvent.click(screen.getByRole("button", { name: "Mostly photos, small map" }));
    const wide = panelWidth();
    expect(localStorage.getItem(PANEL_KEY)).toBe(String(wide));
    first.unmount();

    showMap();
    expect(panelWidth()).toBe(wide);
    fireEvent.click(await screen.findByRole("button", { name: "3 photos" }));
    const grid = await screen.findByRole("grid", { name: "Photos here" });
    expect(grid).toHaveAttribute("aria-colcount", String(panelColumns(wide, "medium")));
    expect(Number(grid.getAttribute("aria-colcount"))).toBeGreaterThan(2);
  });

  it("browses in place: selects like the grid, opens the large view and comes back with the map, selection and scroll kept", async () => {
    let back: ((last: number) => void) | undefined;
    const opened: [number[], number][] = [];
    const closed = vi.fn();
    showMap({
      onClose: closed,
      onOpenPhotos: (ids, start, b) => {
        opened.push([ids, start]);
        back = b;
      },
    });
    fireEvent.click(await screen.findByRole("button", { name: "3 photos" }));
    await screen.findByText("3 photos here");
    const cell = (id: number) => document.querySelector(`.map-thumbs [data-photo-id="${id}"]`) as HTMLElement;
    const chosen = () => [1, 2, 3].filter((id) => cell(id).getAttribute("aria-selected") === "true");

    fireEvent.click(cell(1));
    fireEvent.click(cell(3), { shiftKey: true });
    expect(chosen()).toEqual([1, 2, 3]);
    fireEvent.click(cell(2), { ctrlKey: true });
    expect(chosen()).toEqual([1, 3]);
    fireEvent.click(cell(1));
    fireEvent.keyDown(document.body, { key: "ArrowRight" });
    expect(chosen()).toEqual([2]);
    fireEvent.keyDown(document.body, { key: "ArrowRight", shiftKey: true });
    expect(chosen()).toEqual([2, 3]);

    const scroller = screen.getByRole("grid", { name: "Photos here" });
    scroller.scrollTop = 40;
    fireEvent.keyDown(document.body, { key: " " });
    expect(opened).toEqual([[[2, 3], 1]]);

    // The large view covers the map; its Esc does not close the map.
    const large = document.createElement("div");
    large.className = "large-view";
    document.body.appendChild(large);
    fireEvent.keyDown(document.body, { key: "Escape" });
    fireEvent.keyDown(document.body, { key: "ArrowLeft" });
    expect(closed).not.toHaveBeenCalled();
    large.remove();
    act(() => back?.(2));
    expect(chosen()).toEqual([2, 3]);
    expect(cell(2).className).toContain("focused");
    expect(scroller.scrollTop).toBe(40);
    expect(screen.getByText("3 photos here")).toBeInTheDocument();
    expect(made).toHaveLength(1);
    expect(fitted).toHaveLength(1);

    fireEvent.doubleClick(cell(1));
    expect(opened[1]).toEqual([[1, 2, 3], 0]);
  });

  it("gives the grid's right-click menu for the photos here", async () => {
    engine.on("ratings/toggle_favourite", () => ({ changed: 2, failed: [] }));
    showMap();
    fireEvent.click(await screen.findByRole("button", { name: "3 photos" }));
    await screen.findByText("3 photos here");
    const cell = (id: number) => document.querySelector(`.map-thumbs [data-photo-id="${id}"]`) as HTMLElement;
    fireEvent.click(cell(1));
    fireEvent.click(cell(2), { ctrlKey: true });
    fireEvent.contextMenu(cell(2), { clientX: 50, clientY: 60 });
    const menu = screen.getByRole("menu");
    expect(menu).toHaveTextContent("2 photos");
    expect(menu).toHaveTextContent("Add to album…");
    expect(menu).toHaveTextContent("Open large");
  });
});

describe("a map that can't be shown", () => {
  const groups = (items: [string[], number][]) => ({ groups: page(items.map(([keys, count]) => ({ keys, label: keys.at(-1)!, level: keys.length, count }))), photo_count: 9 });
  const open = () =>
    render(
      <NoticeProvider>
        <NoticeArea />
        <MapView onLocationReview={() => undefined} onMapStorage={() => undefined} onClose={() => undefined} />
      </NoticeProvider>,
    );
  beforeEach(() => {
    engine.on("places/get_map_summary", () => WORLD_SUMMARY(9, 2));
    engine.on("filters/list_photo_groups", (p) =>
      JSON.stringify(p.filter).includes("gps_area") ? groups([[["Italy"], 7], [["Italy", "Siena"], 7], [["No location"], 2]]) : groups([[["Italy"], 7], [["Italy", "Siena"], 7], [["No location"], 40]]),
    );
  });
  afterEach(() => {
    broken.how = null;
    vi.useRealTimers();
  });

  it("says so in plain words and lists the places, whose photos open beside it", async () => {
    broken.how = "throws";
    open();
    expect(await screen.findByText("This computer can't draw the map")).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/WebGL/i);
    expect(await screen.findByText("9 photos with a place", { selector: ".muted" })).toBeInTheDocument();
    expect(screen.queryByText("Loading…")).toBeNull();
    // the photos with a position but no name are there too, not the 40 without any position
    expect(await screen.findByRole("button", { name: /Other places, name not known.*2 photos/ })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Siena/ }));
    expect(await screen.findByText("3 photos here")).toBeInTheDocument();
    expect(engine.callsTo("filters/list_photos").at(-1)?.group_keys).toEqual(["Italy", "Siena"]);
    // Try again, now that it works
    broken.how = null;
    engine.on("places/list_map_bubbles", () => page([bubble(43.3, 11.3, 9)]));
    fireEvent.click(screen.getByRole("button", { name: /Try the map again/ }));
    await waitFor(() => expect(document.querySelector(".map-bubble")).toHaveTextContent("9"));
    expect(screen.queryByText("This computer can't draw the map")).toBeNull();
  });

  it.each([["never", 12_100, "The map is taking a long time"], ["error", 3_100, "The map could not be shown"]] as const)("a map that gives %s is explained after a while", async (how, ms, words) => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    broken.how = how;
    open();
    await act(() => vi.advanceTimersByTimeAsync(500));
    expect(screen.queryByText(words)).toBeNull();
    await act(() => vi.advanceTimersByTimeAsync(ms));
    expect(screen.getByText(words)).toBeInTheDocument();
  });
});
