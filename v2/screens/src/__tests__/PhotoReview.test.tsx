import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { App } from "../App";
import { buildRows } from "../components/PhotoGrid";
import type { GridGroup } from "../state/useGridData";
import { FakeError, detail, fakeEngine, photo, type FakeEngine } from "../test/fakeEngine";

let engine: FakeEngine;
beforeEach(() => {
  localStorage.clear();
  engine = fakeEngine(9);
});
afterEach(() => engine.restore());

async function start() {
  render(<App />);
  await screen.findByRole("gridcell", { name: /IMG_1001/ });
}

function cell(id: number) {
  return screen.getByRole("gridcell", { name: new RegExp(`IMG_${1000 + id}`) });
}

function key(k: string, extra: Partial<KeyboardEventInit> = {}) {
  act(() => {
    window.dispatchEvent(new KeyboardEvent("keydown", { key: k, bubbles: true, ...extra }));
  });
}

describe("grid rows", () => {
  const g = (key: string, level: number, count: number, leaf: boolean): GridGroup => ({ key, keys: key.split("/"), label: key, level, count, leaf });

  it("makes a heading per group and rows of photos, and folds", () => {
    const groups = [g("a", 1, 5, true), g("b", 1, 2, true)];
    const rows = buildRows(groups, new Set(), 2, true);
    expect(rows.map((r) => r.kind)).toEqual(["header", "photos", "photos", "photos", "header", "photos"]);
    const folded = buildRows(groups, new Set(["a"]), 2, true);
    expect(folded.map((r) => r.kind)).toEqual(["header", "header", "photos"]);
  });

  it("a folded top heading hides its sub-headings", () => {
    const groups = [g("x", 1, 3, false), g("x/1", 2, 3, true), g("y", 1, 1, false), g("y/1", 2, 1, true)];
    const rows = buildRows(groups, new Set(["x"]), 4, true);
    expect(rows.map((r) => (r.kind === "header" ? r.group.key : "p"))).toEqual(["x", "y", "y/1", "p"]);
  });

  it("without grouping there are no headings", () => {
    expect(buildRows([g("", 0, 3, true)], new Set(), 2, false).map((r) => r.kind)).toEqual(["photos", "photos"]);
  });
});

describe("Photo Review", () => {
  it("shows the photos with their marks and the top bar's tabs", async () => {
    engine.on("filters/list_photos", () => ({ items: [photo(1, { rating: 4, favourite: true }), photo(2, { red_x: true })], next_cursor: "", total: 2 }));
    await start();
    expect(cell(1).querySelector(".badge.rating")).toHaveTextContent("4");
    expect(cell(1).querySelector('[title="Favourite"]')).not.toBeNull();
    expect(cell(2).querySelector(".red-x")).not.toBeNull();
    const bar = screen.getByRole("navigation", { name: "Places" });
    for (const m of ["Photos", "Albums", "Import"]) expect(within(bar).getByRole("button", { name: m })).toBeInTheDocument();
    const tools = screen.getByRole("navigation", { name: "Tools" });
    for (const m of ["Utilities", "Settings", "Help"]) expect(within(tools).getByRole("button", { name: m })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Favourite/ })).toBeInTheDocument();
  });

  it("click selects and the details panel follows; F, D and stars go to ratings", async () => {
    await start();
    fireEvent.click(cell(2));
    expect(cell(2)).toHaveAttribute("aria-selected", "true");
    const details = screen.getByRole("complementary", { name: "Details" });
    await within(details).findByText("Canon EOS 80D", {}, { timeout: 2000 }).catch(() => undefined);
    await waitFor(() => expect(within(details).getByText(/Siena, Tuscany, Italy/)).toBeInTheDocument());

    key("f");
    await waitFor(() => expect(engine.callsTo("ratings/toggle_favourite")).toEqual([{ photo_ids: [2] }]));
    await waitFor(() => expect(cell(2).querySelector('[title="Favourite"]')).not.toBeNull());
    key("d");
    await waitFor(() => expect(engine.callsTo("ratings/toggle_red_x")).toEqual([{ photo_ids: [2] }]));
    key("4");
    await waitFor(() => expect(engine.callsTo("ratings/set_rating")).toEqual([{ photo_ids: [2], rating: 4 }]));
    await waitFor(() => expect(cell(2).querySelector(".badge.rating")).toHaveTextContent("4"));
    key("0");
    await waitFor(() => expect(engine.callsTo("ratings/set_rating")).toHaveLength(2));
    // no message with an Undo button: the top bar's Undo names the newest change, and Ctrl+Z takes it back once
    const undo = screen.getByRole("button", { name: "Undo" });
    await waitFor(() => expect(undo).toHaveAttribute("title", "Undo: Stars cleared: 1 photo (Ctrl+Z)"));
    act(() => void fireEvent.keyDown(window, { key: "z", ctrlKey: true })); // Ctrl+Z: the app's undo
    await waitFor(() => expect(engine.callsTo("ratings/undo_last_apply")).toHaveLength(1));
    await new Promise((r) => setTimeout(r, 50));
    expect(engine.callsTo("ratings/undo_last_apply")).toHaveLength(1);
    expect(undo).toHaveAttribute("title", "Undo: 4 stars: 1 photo (Ctrl+Z)");
  });

  it("ctrl and shift click select several; stars wait for Apply in the selection bar", async () => {
    await start();
    fireEvent.click(cell(1));
    fireEvent.click(cell(3), { shiftKey: true });
    fireEvent.click(cell(5), { ctrlKey: true });
    const bar = await screen.findByRole("region", { name: "Selection" });
    expect(bar).toHaveTextContent("4 selected");
    key("3");
    expect(bar).toHaveTextContent("Change to 3 stars");
    expect(engine.callsTo("ratings/set_rating")).toHaveLength(0);
    fireEvent.click(within(bar).getByRole("button", { name: "Apply to 4 photos" }));
    await waitFor(() => expect(engine.callsTo("ratings/set_rating")).toEqual([{ photo_ids: [1, 2, 3, 5], rating: 3 }]));
    // Favourite happens at once for the whole selection.
    key("f");
    await waitFor(() => expect(engine.callsTo("ratings/toggle_favourite")[0].photo_ids).toEqual([1, 2, 3, 5]));
  });

  it("arrow keys move, Space opens the large view, arrows step, Esc goes back", async () => {
    await start();
    fireEvent.click(cell(1));
    key("ArrowRight");
    expect(cell(2)).toHaveAttribute("aria-selected", "true");
    key(" ");
    const large = await screen.findByRole("dialog", { name: "Large photo view" });
    expect(within(large).getByText("IMG_1002.jpg")).toBeInTheDocument();
    expect(large).toHaveTextContent("2 of 9");
    key("ArrowRight");
    expect(large).toHaveTextContent("3 of 9");
    key("5");
    await waitFor(() => expect(engine.callsTo("ratings/set_rating")).toEqual([{ photo_ids: [3], rating: 5 }]));
    key("Escape");
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Large photo view" })).toBeNull());
    expect(cell(3)).toHaveAttribute("aria-selected", "true");
  });

  it("Ctrl + and Ctrl − change the thumbnail size and Ctrl 0 goes back to medium", async () => {
    await start();
    expect(cell(1).querySelector("img")!.getAttribute("src")).toMatch(/\/medium$/);
    key("+", { ctrlKey: true });
    await waitFor(() => expect(cell(1).querySelector("img")!.getAttribute("src")).toMatch(/\/large$/));
    key("-", { ctrlKey: true });
    key("-", { ctrlKey: true });
    await waitFor(() => expect(cell(1).querySelector("img")!.getAttribute("src")).toMatch(/\/small$/));
    key("0", { ctrlKey: true });
    await waitFor(() => expect(cell(1).querySelector("img")!.getAttribute("src")).toMatch(/\/medium$/));
  });

  it("shows group headings and asks for each group's photos", async () => {
    engine.on("filters/list_viewer_tabs", () => ({
      items: [{ tab_id: 1, title: "All photos", node_ref: null, filter: null, group_by: ["day"], sort: [], selection: [], scroll_anchor: null, pinned: false, position: 0 }],
      next_cursor: "",
    }));
    engine.on("filters/list_photo_groups", () => ({
      groups: { items: [{ keys: ["2019-06-14"], label: "Friday 14 June 2019", level: 1, count: 2 }, { keys: ["2019-06-15"], label: "Saturday 15 June 2019", level: 1, count: 1 }], next_cursor: "" },
      photo_count: 3,
    }));
    engine.on("filters/list_photos", (p) =>
      (p.group_keys as string[])[0] === "2019-06-14"
        ? { items: [photo(1), photo(2)], next_cursor: "" }
        : { items: [photo(3)], next_cursor: "" },
    );
    render(<App />);
    expect(await screen.findByText("Friday 14 June 2019")).toBeInTheDocument();
    await screen.findByRole("gridcell", { name: /IMG_1003/ });
    expect(engine.callsTo("filters/list_photos").map((c) => c.group_keys)).toEqual(expect.arrayContaining([["2019-06-14"], ["2019-06-15"]]));
    engine.on("filters/list_group_photo_ids", () => ({ items: [1, 2], next_cursor: "" }));
    fireEvent.click(screen.getByRole("checkbox", { name: /Friday 14 June 2019/ }));
    await waitFor(() => expect(cell(1)).toHaveAttribute("aria-selected", "true"));
    expect(cell(2)).toHaveAttribute("aria-selected", "true");
  });

  it("a failed call is explained, not broken", async () => {
    engine.on("ratings/toggle_favourite", () => {
      throw new FakeError(409, "CONFLICT", "the photo is checked out");
    });
    await start();
    fireEvent.click(cell(1));
    key("f");
    expect(await screen.findByText(/the photo is checked out/)).toBeInTheDocument();
  });

  it("the top bar's ? opens Help (nothing there is unbuilt)", async () => {
    await start();
    fireEvent.click(screen.getByRole("button", { name: "Help" }));
    expect(await screen.findByRole("dialog", { name: /Help/ })).toBeInTheDocument();
    expect(screen.queryByText(/is not built/i)).toBeNull();
  });

  it("the Issues box offers the suggested date and uses it", async () => {
    engine.on("filters/get_photo", (p) => detail(photo(p.photo_id as number), { issues: ["dates_disagree"] }));
    engine.on("review/get_date_review", () => ({
      question: "Which date is right?",
      why: "The camera and the folder disagree.",
      answers: [
        { evidence_id: 11, date: { value: "2019-06-16T19:48:00", precision: "time", source: "camera" }, label: "Camera date", is_suggestion: true },
        { evidence_id: 12, date: { value: "2019-06-01", precision: "day", source: "folder" }, label: "Folder", is_suggestion: false },
      ],
    }));
    engine.on("review/set_taken_date", () => ({ changed: 1, failed: [] }));
    await start();
    fireEvent.click(cell(1));
    const box = await screen.findByRole("region", { name: "Issues" });
    const use = await within(box).findByRole("button", { name: "Use 16 June 2019, 19:48" });
    fireEvent.click(use);
    await waitFor(() => expect(engine.callsTo("review/set_taken_date")).toEqual([{ photo_ids: [1], use_suggestion: true }]));
    expect(await within(screen.getByRole("region", { name: "Issues" })).findByText(/Date set to 16 June 2019, 19:48/)).toBeInTheDocument();
  });

  it("the filter bar sets a filter from a shortcut and shows it with ×", async () => {
    await start();
    fireEvent.click(screen.getByRole("button", { name: /^Favourite$/ }));
    const pop = await screen.findByRole("dialog", { name: "Favourite" });
    fireEvent.click(within(pop).getByRole("button", { name: "Yes" }));
    await waitFor(() =>
      expect(engine.callsTo("filters/list_photos").some((c) => JSON.stringify(c.filter).includes('"kind":"favourite"'))).toBe(true),
    );
    const inUse = screen.getByLabelText("Filters in use");
    expect(inUse).toHaveTextContent("Favourite");
    fireEvent.click(within(inUse).getByRole("button", { name: "Remove this filter" }));
    await waitFor(() => expect(screen.queryByLabelText("Filters in use")).toBeNull());
  });

  it("the filter window builds a filter with groups and shows the sentence and count", async () => {
    engine.on("filters/preview_filter", (p) => {
      const f = p.filter as { root: { items: unknown[] } };
      return { count: f.root.items.length ? 4 : 9, description: f.root.items.length ? "Favourite" : "All photos" };
    });
    await start();
    key("f", { ctrlKey: true });
    const win = await screen.findByRole("dialog", { name: "Filter" });
    fireEvent.click(within(win).getByRole("button", { name: /^Favourite$/ }));
    fireEvent.click(within(win).getByRole("button", { name: "Yes" }));
    await waitFor(() => expect(win).toHaveTextContent("4 of 9 photos"));
    expect(within(win).getByLabelText("Your filter")).toHaveTextContent("Favourite");
    fireEvent.click(within(win).getByRole("button", { name: "Add a group" }));
    expect(within(win).getByText("New rules go here")).toBeInTheDocument();
    fireEvent.click(within(win).getByRole("button", { name: "Show photos" }));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Filter" })).toBeNull());
  });

  it("the view buttons above the grid set grouping, order, size, sidebar and details (D-41)", async () => {
    await start();
    const bar = screen.getByRole("toolbar", { name: "View" });
    fireEvent.click(within(bar).getByRole("button", { name: /^View .*oldest first/ }));
    const panel = screen.getByRole("dialog", { name: "View" });
    fireEvent.click(within(panel).getByRole("button", { name: "Hidden" }));
    expect(cell(1).querySelector(".badge.rating")).toBeNull();
    fireEvent.click(within(panel).getByRole("button", { name: "Newest first" }));
    fireEvent.click(within(panel).getByRole("menuitemradio", { name: "Location" }));
    fireEvent.click(within(panel).getByRole("tab", { name: /Then by/ }));
    fireEvent.click(within(panel).getByRole("menuitemradio", { name: "Day" }));
    expect(within(panel).getByRole("tab", { name: /Then by/ })).toHaveTextContent("Then by Day");
    fireEvent.click(within(panel).getByRole("button", { name: "Done" }));
    expect(within(bar).getByRole("button", { name: /^View By location, then day, newest first/ })).toBeInTheDocument();
    fireEvent.click(within(bar).getByRole("button", { name: "large thumbnails" }));
    expect(localStorage.getItem("pyphoto.gridSize")).toBe("large");
    expect(within(bar).getByRole("button", { name: "large thumbnails" })).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(within(bar).getByRole("button", { name: "Show or hide the sidebar" }));
    expect(document.querySelector(".app.no-sidebar")).not.toBeNull();
    fireEvent.click(within(bar).getByRole("button", { name: "Show or hide the details" }));
    expect(document.querySelector(".app.no-details")).not.toBeNull();
  });

  it("the theme follows the choice and is kept on this device", async () => {
    await start();
    fireEvent.click(within(screen.getByRole("toolbar", { name: "View" })).getByRole("button", { name: /Theme/ }));
    fireEvent.click(screen.getByRole("menuitemradio", { name: /Light/ }));
    await waitFor(() => expect(document.documentElement.dataset.theme).toBe("light"));
    expect(localStorage.getItem("pyphoto.theme")).toBe("light");
  });
});
