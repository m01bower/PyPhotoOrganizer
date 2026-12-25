/** CC-098: the world map is downloaded the first time the map opens, after asking (size, Cancel); progress; offline; Try again. */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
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
