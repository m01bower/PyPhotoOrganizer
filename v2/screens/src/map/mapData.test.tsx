/** CC-087: a computer without the world map says so, on the map and in Map storage (it said "Built in, Up to date, 0 bytes"). */
import { render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it } from "vitest";
import { NoticeProvider } from "../state/notices";
import { fakeEngine, type FakeEngine } from "../test/fakeEngine";
import { MapPictureNote } from "./MapData";
import { MapStorage } from "./MapStorage";

let engine: FakeEngine;
const world = (status: string, size_bytes: number) => ({ items: [{ area_id: "world", name: "World (built in)", status, size_bytes, automatic: false, job_id: null }], next_cursor: "", total: 1 });
const data = (on: boolean) => () => ({ world_map: on, place_names: on, map_labels: on, can_add_areas: on });
beforeEach(() => {
  engine = fakeEngine(1);
});
afterEach(() => engine.restore());
const show = () => render(<NoticeProvider><MapPictureNote /><MapStorage visible={null} onClose={() => undefined} /></NoticeProvider>);

it("says the map picture is missing, never that it is up to date", async () => {
  engine.on("places/get_map_data", data(false));
  engine.on("places/list_map_areas", () => world("missing", 0));
  show();
  expect(await screen.findByText("Not on this computer")).toBeInTheDocument();
  await waitFor(() => expect(screen.getAllByText(/The map picture is not on this computer/)).toHaveLength(2));
  for (const w of [/Up to date/, /Built in/, /Always kept/, /plus the world map/]) expect(screen.queryByText(w)).toBeNull();
  expect(screen.getByText("—")).toBeInTheDocument(); // no size for a file that is not there
  expect(screen.getByText(/list of town and country names is not on this computer/)).toBeInTheDocument();
});

it("says nothing of it when the files are there", async () => {
  engine.on("places/get_map_data", data(true));
  engine.on("places/list_map_areas", () => world("built_in", 3_800_000_000));
  show();
  expect(await screen.findByText("Always kept")).toBeInTheDocument();
  expect(screen.queryByText(/not on this computer/)).toBeNull();
});
