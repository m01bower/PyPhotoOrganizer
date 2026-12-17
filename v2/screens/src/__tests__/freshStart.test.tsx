/**
 * Photo Review as a new user meets it: the very first start (no archive disk, no photos), then a
 * fresh library (imported photos; no tags, albums or saved filters of the operator's own). Every
 * empty place says what goes there and offers the way on.
 */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { FilterLine } from "../components/FilterLine";
import { GridEmpty } from "../components/GridEmpty";
import { SavedFiltersWindow } from "../albums/SavedFilters";
import { NoticeProvider } from "../state/notices";
import { fakeEngine, type FakeEngine } from "../test/fakeEngine";

let engine: FakeEngine;
beforeEach(() => {
  localStorage.clear();
  engine = fakeEngine(0);
});
afterEach(() => engine.restore());

const page = <T,>(items: T[]) => ({ items, next_cursor: "", total: items.length });
const disk = { root_id: 1, kind: "archive", name: "Photos A", position: 1, fill_limit_pct: null, status: "active", volume_label: null, located_here: true, used_bytes: 0, free_bytes: 1e12, first_year: null, last_year: null };

describe("the very first start", () => {
  it("the empty grid gives the first steps, and each button opens its window", async () => {
    engine.on("storage/list_storage_roots", () => page([]));
    render(<App />);
    const card = await screen.findByRole("region", { name: "Getting started" });
    expect(within(card).getByRole("heading", { name: "No photos yet" })).toBeInTheDocument();
    expect(within(card).getByText(/choose the disk the archive goes on/)).toBeInTheDocument();
    fireEvent.click(within(card).getByRole("button", { name: /Choose the archive disk/ }));
    expect(await screen.findByRole("heading", { name: "Archive and disks" })).toBeInTheDocument();
  });

  it("with an archive disk, step 1 is ticked and Import… opens the Import window", async () => {
    engine.on("storage/list_storage_roots", () => page([disk]));
    render(<App />);
    const card = await screen.findByRole("region", { name: "Getting started" });
    expect(within(card).getByText(/Done: 1 archive disk/)).toBeInTheDocument();
    fireEvent.click(within(card).getByRole("button", { name: /Import…/ }));
    expect(await screen.findByRole("heading", { name: "New import" })).toBeInTheDocument();
  });

  it("the details panel says what it will show when no photo is chosen", async () => {
    engine.on("storage/list_storage_roots", () => page([]));
    render(<App />);
    const none = await screen.findByRole("region", { name: "No photo chosen" });
    expect(within(none).getByText(/Click a photo to see its date, marks, place/)).toBeInTheDocument();
  });

  it("the Pinned section says how an album gets there", async () => {
    engine.on("storage/list_storage_roots", () => page([]));
    render(<App />);
    expect(await screen.findByText(/No pinned albums. Pin an album in the album editor/)).toBeInTheDocument();
  });
});

describe("a view with no photos in a library that has some", () => {
  it("says so and offers Clear the filter and Show all photos", async () => {
    engine.on("filters/list_photos", () => ({ items: [], next_cursor: "", total: 66 }));
    engine.on("storage/list_storage_roots", () => page([disk]));
    const clear = vi.fn();
    const all = vi.fn();
    render(<GridEmpty filtered narrowed={false} title="All photos" onDisks={vi.fn()} onImport={vi.fn()} onHelp={vi.fn()} onClearFilter={clear} onAllPhotos={all} />);
    const card = await screen.findByRole("region", { name: "No photos here" });
    expect(card).toHaveTextContent("No photo of All photos matches the filter on the bar. The archive holds 66 photos.");
    fireEvent.click(within(card).getByRole("button", { name: "Clear the filter" }));
    fireEvent.click(within(card).getByRole("button", { name: "Show all photos" }));
    expect(clear).toHaveBeenCalled();
    expect(all).toHaveBeenCalled();
  });
});

describe("a fresh library", () => {
  it("the first All photos tab opens By day, the engine's default for a new library (CC-016)", async () => {
    engine = (engine.restore(), fakeEngine(3));
    engine.on("storage/list_storage_roots", () => page([disk]));
    engine.on("filters/get_filter_defaults", () => ({ default_radius_m: 100, default_holiday_ids: [], default_group_by: ["day"], immediate_write_limit: 200 }));
    const made: Record<string, unknown>[] = [];
    engine.on("filters/list_viewer_tabs", () => page(made));      // a new library: no tabs yet
    engine.on("filters/create_viewer_tab", (p) => {
      const t = { tab_id: 1, title: "All photos", node_ref: "library:all", filter: null, group_by: [], sort: [], selection: [], scroll_anchor: null, pinned: false, position: 0, ...(p.tab as object) };
      made.push(t);
      return t;
    });
    render(<App />);
    await waitFor(() => expect(engine.callsTo("filters/create_viewer_tab")).toHaveLength(1));
    expect(engine.callsTo("filters/create_viewer_tab")[0]).toMatchObject({ tab: { node_ref: "library:all", group_by: ["day"] } });
    expect(await screen.findByText(/By day, oldest first/)).toBeInTheDocument();
  });

  it("the sidebar's closed Tags and Saved filters headings show their counts (the system filters listed, not counted)", async () => {
    engine = (engine.restore(), fakeEngine(3));
    engine.on("storage/list_storage_roots", () => page([disk]));
    const filter = (filter_id: number, name: string, is_system: boolean) => ({ filter_id, name, description: null, is_system, used_in_count: 0 });
    engine.on("filters/list_saved_filters", () => page([filter(1, "Before 1900", true), filter(2, "Level 3 dates", true), filter(9, "Trips", false)]));
    engine.on("ratings/list_tags", () => page([{ tag_path: "Trips", name: "Trips", count: 4, has_children: false }, { tag_path: "Sea", name: "Sea", count: 2, has_children: false }]));
    render(<App />);
    await screen.findByRole("gridcell", { name: /IMG_1001/ });
    const sidebar = screen.getByRole("navigation", { name: "Sidebar" });
    const head = (name: string) => within(sidebar).getByRole("button", { name }).parentElement!;
    await waitFor(() => expect(head("Tags").querySelector(".box-summary")).toHaveTextContent("2"));
    expect(within(sidebar).getByRole("button", { name: "Tags" })).toHaveAttribute("aria-expanded", "false");
    await waitFor(() => expect(head("Saved filters").querySelector(".box-summary")).toHaveTextContent(/^1$/));
  });

  it("a filter line whose list is empty says so", async () => {
    render(<FilterLine kind="tag" rule={undefined} onChange={vi.fn()} open={false} onToggle={vi.fn()} />);
    expect(await screen.findByText("No tags yet")).toBeInTheDocument();
  });

  it("the Year line offers the years the library has photos in, newest first", async () => {
    engine.on("filters/list_photo_groups", () => ({
      groups: page([2018, 2024, 2021, 2019].map((y) => ({ key: String(y), keys: [String(y)], label: String(y), level: 1, count: 3, leaf: true }))),
      photo_count: 12,
    }));
    const change = vi.fn();
    render(<FilterLine kind="years" rule={undefined} onChange={change} open={false} onToggle={vi.fn()} />);
    const picks = await screen.findAllByRole("button", { name: /^Year: / });
    expect(picks.map((b) => b.textContent)).toEqual(["2024", "2021", "2019"]);
    expect(screen.getByRole("button", { name: "All 4 Year" })).toBeInTheDocument();
    fireEvent.click(picks[0]);
    expect(change).toHaveBeenCalledWith(expect.objectContaining({ kind: "years", years: [2024] }));
  });

  it("Saved filters with only the system lists opens on one with photos and says Yours is empty", async () => {
    const sys = (filter_id: number, name: string) => ({ filter_id, name, description: null, is_system: true, used_in_count: 0 });
    const filter = (n: number) => ({ version: 1, include_in_review: true, root: { type: "group", negate: false, items: n ? [{ join: "and", node: { type: "rule", kind: "issue", issues: ["similar_stack"] } }] : [] } });
    engine.on("filters/list_saved_filters", () => page([sys(1, "Before 1900"), sys(2, "Similar photos")]));
    engine.on("filters/get_saved_filter", (p) => ({ ...sys(p.filter_id as number, p.filter_id === 1 ? "Before 1900" : "Similar photos"), filter: filter(p.filter_id === 2 ? 1 : 0), group_by: [], sort: [] }));
    engine.on("filters/preview_filter", (p) => ({ count: ((p.filter as ReturnType<typeof filter>).root.items.length ? 2 : 0), description: "Similar-photo stacks" }));
    engine.on("filters/list_filter_usage", () => page([]));
    render(
      <NoticeProvider>
        <SavedFiltersWindow onClose={vi.fn()} onOpen={vi.fn()} />
      </NoticeProvider>,
    );
    expect(await screen.findByRole("heading", { name: "Similar photos" })).toBeInTheDocument();
    const yours = screen.getByRole("list", { name: "Your filters" });
    expect(within(yours).getByText("None yet")).toBeInTheDocument();
  });
});
