/** CC-098: the world map is downloaded the first time the map opens, after asking (size, Cancel); progress; offline; Try again. */
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it } from "vitest";
import { NoticeProvider } from "../state/notices";
import { fakeEngine, type FakeEngine } from "../test/fakeEngine";
import { forgetWorldMapAsked, WorldMapDownload } from "./WorldMapDownload";

let engine: FakeEngine;
const GB = 3_600_000_000;
const offer = (state: string, extra: Record<string, unknown> = {}) => ({ state, size_bytes: GB, downloaded_bytes: 0, job_id: null, problem: null, offline: false, ...extra });
beforeEach(() => {
  engine = fakeEngine(1);
  forgetWorldMapAsked();
});
afterEach(() => engine.restore());
const show = () => render(<NoticeProvider><WorldMapDownload pollMs={20} /></NoticeProvider>);

it("asks first, with the size, and Cancel downloads nothing", async () => {
  engine.on("places/get_world_map_offer", () => offer("not_downloaded"));
  show();
  expect(await screen.findByRole("dialog", { name: "Download the map?" })).toBeInTheDocument();
  expect(screen.getByText(/about 3.6 GB/)).toBeInTheDocument();
  fireEvent.click(screen.getByText("Cancel"));
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(engine.callsTo("places/start_world_map_download")).toHaveLength(0);
  expect(screen.getByText("Download the map…")).toBeInTheDocument();
});

it("is not asked again in the same run, and never when the map is there", async () => {
  engine.on("places/get_world_map_offer", () => offer("not_downloaded"));
  const first = show();
  fireEvent.click(await screen.findByText("Cancel"));
  first.unmount();
  show();
  expect(await screen.findByText("Download the map…")).toBeInTheDocument();
  expect(screen.queryByRole("dialog")).toBeNull();
  first.unmount();
});

it("downloads with progress after Download", async () => {
  let state = offer("not_downloaded");
  engine.on("places/get_world_map_offer", () => state);
  engine.on("places/start_world_map_download", () => {
    state = offer("downloading", { job_id: 7, downloaded_bytes: GB / 4 });
    return 7;
  });
  show();
  fireEvent.click(await screen.findByText("Download (3.6 GB)"));
  expect(await screen.findByRole("progressbar", { name: "Map download" })).toHaveAttribute("value", "25");
  state = offer("on_computer", { downloaded_bytes: GB });
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
});

it("says plainly when offline, and Try again goes on", async () => {
  engine.on("places/get_world_map_offer", () => offer("stopped", { offline: true, downloaded_bytes: 1_000_000_000, problem: "x" }));
  engine.on("places/start_world_map_download", () => 8);
  show();
  expect(await screen.findByText(/not connected to the internet/)).toBeInTheDocument();
  expect(screen.getByText(/1.0 GB of 3.6 GB is already here/)).toBeInTheDocument();
  fireEvent.click(screen.getByText("Try again"));
  await waitFor(() => expect(engine.callsTo("places/start_world_map_download")).toHaveLength(1));
});

/** CC-099: zooming stops at what is downloaded; at the closest zoom the foot of the map offers more, asking first. */
function fakeMap(zoom: number, maxZoom = 8) {
  const handlers: Record<string, () => void> = {};
  const m = {
    z: zoom,
    max: maxZoom,
    getZoom: () => m.z,
    getMaxZoom: () => m.max,
    setMaxZoom: (v: number) => (m.max = v),
    on: (ev: string, f: () => void) => (handlers[ev] = f),
    off: () => undefined,
    zoomTo: (v: number) => {
      m.z = v;
      handlers.zoomend?.();
    },
  };
  return m;
}
const more = (state = "available", extra: Record<string, unknown> = {}) => ({ zoom: 9, size_bytes: 1_036_000_000, state, downloaded_bytes: 0, job_id: null, problem: null, offline: false, ...extra });
const here = (m: unknown, max = 8) => offer("on_computer", { size_bytes: 566_000_000, downloaded_bytes: 566_000_000, max_zoom: max, build: "x", more: m });

it("offers more detail only at the closest zoom, asking first with the size", async () => {
  let state = here(more());
  engine.on("places/get_world_map_offer", () => state);
  engine.on("places/start_world_map_download", () => {
    state = here(more("downloading", { job_id: 9, downloaded_bytes: 518_000_000 }));
    return 9;
  });
  const map = fakeMap(5);
  render(<NoticeProvider><WorldMapDownload pollMs={20} map={map as never} /></NoticeProvider>);
  await waitFor(() => expect(engine.callsTo("places/get_world_map_offer").length).toBeGreaterThan(0));
  expect(screen.queryByText("Download more map…")).toBeNull();
  expect(screen.queryByRole("dialog")).toBeNull(); // the map is here: nothing is asked at open
  act(() => map.zoomTo(8));
  expect(await screen.findByText("For more detail:")).toBeInTheDocument();
  fireEvent.click(screen.getByText("Download more map…"));
  expect(screen.getByRole("dialog", { name: "Download more map?" })).toBeInTheDocument();
  expect(screen.getByText(/Level 9 adds more detail for the whole world: about 1.0 GB/)).toBeInTheDocument();
  fireEvent.click(screen.getByText("Download (1.0 GB)"));
  await waitFor(() => expect(engine.callsTo("places/start_world_map_download")[0]).toEqual({ more: true }));
  expect(await screen.findByRole("progressbar", { name: "Map download" })).toHaveAttribute("value", "50");
  state = here(more("available", { zoom: 10, size_bytes: 2_246_000_000 }), 9);
  await waitFor(() => expect(map.max).toBe(9)); // the map may now zoom one level closer
});

it("says nothing more at zoom 10", async () => {
  engine.on("places/get_world_map_offer", () => here(null, 10));
  const map = fakeMap(10, 10);
  render(<NoticeProvider><WorldMapDownload map={map as never} /></NoticeProvider>);
  await waitFor(() => expect(engine.callsTo("places/get_world_map_offer").length).toBeGreaterThan(0));
  expect(screen.queryByText("For more detail:")).toBeNull();
});
