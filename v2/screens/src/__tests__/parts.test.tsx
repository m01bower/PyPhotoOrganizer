import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { App } from "../App";
import { SavedFiltersWindow } from "../components/Dialogs";
import { parseAnswer, takenWords } from "../components/IssuesBox";
import { NoticeArea, NoticeProvider } from "../state/notices";
import { fakeEngine, type FakeEngine } from "../test/fakeEngine";

let engine: FakeEngine;
beforeEach(() => {
  localStorage.clear();
  engine = fakeEngine(6);
});
afterEach(() => engine.restore());

describe("dates in plain words", () => {
  it("reads typed answers as a day, a month or a year", () => {
    expect(parseAnswer("1988")).toEqual({ value: "1988", precision: "year" });
    expect(parseAnswer("1988-7")).toEqual({ value: "1988-07", precision: "month" });
    expect(parseAnswer("1988-07-14")).toEqual({ value: "1988-07-14", precision: "day" });
    expect(parseAnswer("14/07/1988")).toBeNull();
    expect(parseAnswer("1988-13")).toBeNull();
  });

  it("says what is not known", () => {
    expect(takenWords({ value: "2019-06-16T19:48:00", precision: "time", source: "camera" })).toBe("16 June 2019, 19:48");
    expect(takenWords({ value: "1988-07", precision: "month", source: "folder" })).toBe("July 1988, day not known");
    expect(takenWords({ value: "1988", precision: "year", source: "folder" })).toBe("1988, month not known");
    expect(takenWords(null)).toBe("No date");
  });
});

describe("saved filters window", () => {
  const rating = (min: number) => ({ version: 1, include_in_review: false, root: { type: "group", negate: false, items: [{ join: "and", node: { type: "rule", kind: "rating", number_ranges: [{ min, max: null }] } }] } });
  beforeEach(() => {
    engine.on("filters/list_saved_filters", () => ({
      items: [
        { filter_id: 1, name: "Needs a date", description: null, is_system: true, used_in_count: 0 },
        { filter_id: 2, name: "Venice", description: null, is_system: false, used_in_count: 1 },
        { filter_id: 3, name: "Old", description: null, is_system: false, used_in_count: 0 },
      ],
      next_cursor: "",
    }));
    engine.on("filters/get_saved_filter", (p) => ({
      filter_id: p.filter_id,
      name: ({ 1: "Needs a date", 2: "Venice", 3: "Old" } as Record<number, string>)[p.filter_id as number],
      description: null,
      is_system: p.filter_id === 1,
      used_in_count: p.filter_id === 2 ? 1 : 0,
      filter: rating(4),
      group_by: [],
      sort: [],
    }));
    engine.on("filters/list_filter_usage", (p) => ({ items: p.filter_id === 2 ? [{ album_id: 9, path: ["Trips", "Venice 2022"], role: "filter" }] : [], next_cursor: "" }));
    engine.on("albums/get_album", () => ({ album_id: 9, scope: "parent", photo_count: 4, membership: "filter" }));
    engine.on("filters/preview_update_saved_filter", () => ({ items: [{ album_id: 9, path: ["Trips", "Venice 2022"], join: 4, leave: 0, before: 4, after: 8 }], next_cursor: "" }));
    engine.on("filters/update_saved_filter", () => ({ saved_filter: {}, job_id: 5 }));
    engine.on("filters/delete_saved_filter", () => null);
    engine.on("filters/create_saved_filter_copy", () => ({ filter_id: 4, name: "Needs a date (copy)" }));
  });
  const show = () =>
    render(
      <NoticeProvider>
        <SavedFiltersWindow onOpen={() => undefined} onClose={() => undefined} />
        <NoticeArea />
      </NoticeProvider>,
    );
  const row = (name: string) => within(document.querySelector(".sf-list") as HTMLElement).getByRole("button", { name: new RegExp(`^${name}`) });

  it("shows the chosen filter: its conditions, matches and the albums that use it", async () => {
    show();
    expect(await screen.findByRole("heading", { name: "Venice" })).toBeInTheDocument();
    expect(await screen.findByText("4 stars or more")).toBeInTheDocument();
    expect(await screen.findByText("Trips › Venice 2022")).toBeInTheDocument();
    expect(screen.getByText("Within the parent")).toBeInTheDocument();
    expect(screen.getByText("4 photos now")).toBeInTheDocument();
  });

  it("locks a system filter: only Copy to change", async () => {
    show();
    await screen.findByRole("heading", { name: "Venice" });
    fireEvent.click(row("Needs a date"));
    expect(await screen.findByText("System filter, comes with the app")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Edit" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /Copy to change/ }));
    await waitFor(() => expect(engine.callsTo("filters/create_saved_filter_copy")).toEqual([{ filter_id: 1, name: "Needs a date (copy)" }]));
  });

  it("changing a filter shows what happens to its albums before saving", async () => {
    show();
    await screen.findByRole("heading", { name: "Venice" });
    await screen.findByText("Trips › Venice 2022");
    fireEvent.click(screen.getByRole("button", { name: "Edit" }));
    fireEvent.click(screen.getByRole("button", { name: "4 stars or more" }));
    fireEvent.click(screen.getByRole("button", { name: "3 or more" }));
    expect(await screen.findByText("4 join (4 to 8)")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Save and update 1 album" }));
    await waitFor(() => expect(engine.callsTo("filters/update_saved_filter")).toEqual([{ filter_id: 2, filter: rating(3) }]));
  });

  it("a filter albums use cannot be deleted; one no album uses is deleted after a second click", async () => {
    show();
    await screen.findByRole("heading", { name: "Venice" });
    await screen.findByText("Trips › Venice 2022");
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    expect(await screen.findByText("It can't be deleted while albums use it.")).toBeInTheDocument();
    expect(engine.callsTo("filters/delete_saved_filter")).toHaveLength(0);
    fireEvent.click(row("Old"));
    await screen.findByRole("heading", { name: "Old" });
    await screen.findByText("Not used by any album");
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    fireEvent.click(within(await screen.findByRole("alert")).getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(engine.callsTo("filters/delete_saved_filter")).toEqual([{ filter_id: 3 }]));
  });
});

describe("tabs and sidebar", () => {
  it("opens a new tab, keeps the last one open, and a sidebar node sets the view", async () => {
    engine.on("filters/list_tree_nodes", (p) =>
      p.tree === "library"
        ? { items: [{ node_ref: "library:recent", label: "Recent imports", count: 2, has_children: false }], next_cursor: "" }
        : { items: [], next_cursor: "" },
    );
    render(<App />);
    await screen.findByRole("gridcell", { name: /IMG_1001/ });
    fireEvent.click(screen.getByRole("button", { name: "Close All photos" }));
    expect(await screen.findByText(/last tab, so it stays open/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "New tab" }));
    await waitFor(() => expect(screen.getAllByRole("tab")).toHaveLength(2));

    fireEvent.click(await screen.findByRole("button", { name: /^Just imported/ }));
    await waitFor(() => expect(engine.callsTo("filters/get_node_filter")).toContainEqual({ node_ref: "library:recent" }));
    await waitFor(() => expect(screen.getByText("Just imported", { selector: ".grid-title" })).toBeInTheDocument());
  });
});
