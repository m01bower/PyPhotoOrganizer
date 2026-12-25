/** CC-099: at the first start, "Which countries do you want in more detail?": search, sizes (about), zoom 11, total, one job. */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { NoticeProvider } from "../state/notices";
import { fakeEngine, type FakeEngine } from "../test/fakeEngine";
import { CountryChooser } from "./CountryChooser";

let engine: FakeEngine;
const item = (code: string, name: string, size: number, chosen: number | null = null) =>
  ({ code, name, size_bytes: size, size_bytes_more: size * 2, chosen_zoom: chosen, area_id: chosen ? "4" : null });
beforeEach(() => {
  engine = fakeEngine(1);
  engine.on("places/get_map_country_choices", () => ({
    items: [item("ESP", "Spain", 62_000_000), item("SWE", "Sweden", 194_000_000), item("USA", "United States of America", 366_000_000, 10)],
    world_on_computer: false, world_size_bytes: 566_000_000, offline: false, build: "x",
  }));
});
afterEach(() => engine.restore());

it("always includes the world, shows each country's size and the total, and starts one job", async () => {
  engine.on("places/start_map_countries_download", () => 5);
  const started = vi.fn();
  render(<NoticeProvider><CountryChooser onStarted={started} onSkip={() => undefined} /></NoticeProvider>);
  expect(await screen.findByText(/world map comes with it.*about 566 MB/)).toBeInTheDocument();
  expect(screen.getByText("on this computer (level 10)")).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("Find a country"), { target: { value: "sw" } });
  expect(screen.queryByText("Spain")).toBeNull();
  fireEvent.click(screen.getByLabelText("Sweden"));
  fireEvent.click(screen.getByText(/Even more detail \(zoom 11\)/));
  fireEvent.change(screen.getByLabelText("Find a country"), { target: { value: "" } });
  fireEvent.click(screen.getByLabelText("Spain"));
  expect(screen.getByText("2 countries · in all about 1.0 GB")).toBeInTheDocument(); // 566 + 388 + 62 MB
  fireEvent.click(screen.getByText("Download (about 1.0 GB)"));
  await waitFor(() => expect(started).toHaveBeenCalledWith(5));
  expect(engine.callsTo("places/start_map_countries_download")[0]).toEqual({
    countries: [{ code: "SWE", max_zoom: 11 }, { code: "ESP", max_zoom: 10 }],
  });
});

it("Skip for now downloads nothing", async () => {
  const skip = vi.fn();
  render(<NoticeProvider><CountryChooser onStarted={() => undefined} onSkip={skip} /></NoticeProvider>);
  fireEvent.click(await screen.findByText("Skip for now"));
  expect(skip).toHaveBeenCalled();
  expect(engine.callsTo("places/start_map_countries_download")).toHaveLength(0);
});
