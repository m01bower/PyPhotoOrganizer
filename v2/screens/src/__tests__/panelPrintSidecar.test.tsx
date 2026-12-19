/**
 * CC-073 and CC-074 on the screens' side:
 * - the right panel's order for one photo: the photo, its marks bar, Title, Date (folded once settled), the
 *   folded sections ("Information", not "File and camera"), and "All file information…" at the very bottom;
 *   for several photos the same order, with "One date for all" and "+ Tag for all";
 * - Print: Ctrl+P and right-click › Print…, a page per photo turned to its shape, titles on or off (kept),
 *   Print… opening the computer's print window;
 * - the notes-file question: what differs with both values, Keep the photo's / Keep the notes file's per
 *   detail or for all, with Undo; "Clear this issue" when nothing differs any more.
 */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import type { PhotoSummary, SidecarConflict } from "../api/types";
import { pageTurn, printWords } from "../components/PrintWindow";
import { sidecarValueWords } from "../components/SidecarIssue";
import { detail, fakeEngine, photo, type FakeEngine } from "../test/fakeEngine";

const page = <T,>(items: T[]) => ({ items, next_cursor: "", total: items.length });

let engine: FakeEngine;
beforeEach(() => {
  localStorage.clear();
  engine = fakeEngine(4);
});
afterEach(() => engine.restore());

const cell = (id: number) => screen.getByRole("gridcell", { name: new RegExp(`IMG_${1000 + id}`) });
const details = () => screen.getByRole("complementary", { name: "Details" });
const key = (k: string, mods: KeyboardEventInit = {}) =>
  act(() => {
    window.dispatchEvent(new KeyboardEvent("keydown", { key: k, bubbles: true, ...mods }));
  });

function library(extra: (id: number) => Partial<PhotoSummary> = () => ({})) {
  const state = new Map<number, PhotoSummary>();
  for (let i = 1; i <= 4; i++) state.set(i, photo(i, { title: i === 1 ? "Lighthouse" : null, ...extra(i) }));
  engine.on("filters/list_photos", () => page([...state.values()]));
  engine.on("filters/get_photo", (p) => {
    const s = state.get(p.photo_id as number)!;
    return detail(s, { title: s.title ?? null, issues: s.has_issue ? ["sidecar_conflict"] : [] });
  });
  return state;
}

async function start() {
  render(<App />);
  await screen.findByRole("gridcell", { name: /IMG_1001/ });
}

/** The panel's parts in the order they are on the screen. */
function order(): string[] {
  const panel = details();
  const marks = [
    ["preview", panel.querySelector(".preview, .details-preview, img")],
    ["marks", within(panel).queryByRole("group", { name: /^Marks/ })],
    ["title", within(panel).queryByRole("textbox", { name: "Title" })],
    ["date", within(panel).queryByRole("button", { name: "Date" })],
    ["information", within(panel).queryByRole("button", { name: "Information" })],
    ["all file information", within(panel).queryByRole("button", { name: /All file information/ })],
  ] as const;
  return marks
    .filter(([, el]) => !!el)
    .sort(([, a], [, b]) => (a!.compareDocumentPosition(b!) & Node.DOCUMENT_POSITION_FOLLOWING ? -1 : 1))
    .map(([name]) => name);
}

describe("the right panel's order (CC-073)", () => {
  it("one photo: the photo, its marks, Title, Date, then the folded sections, All file information at the bottom", async () => {
    library();
    await start();
    fireEvent.click(cell(1));
    await within(details()).findByRole("textbox", { name: "Title" });
    await waitFor(() => expect(order()).toEqual(["preview", "marks", "title", "date", "information", "all file information"]));
    expect(within(details()).getByRole("button", { name: "Information" })).toHaveAttribute("aria-expanded", "false");
    for (const name of ["Location", "Tags", "Albums"]) {
      const head = within(details()).queryByRole("button", { name });
      if (head) expect(head).toHaveAttribute("aria-expanded", "false");
    }
    expect(within(details()).queryByText("File and camera")).toBeNull();
    // the marks bar marks the photo
    engine.on("ratings/toggle_favourite", (p) => ({ changed: (p.photo_ids as number[]).length, failed: [] }));
    fireEvent.click(within(within(details()).getByRole("group", { name: "Marks" })).getByRole("button", { name: "Favourite" }));
    await waitFor(() => expect(engine.callsTo("ratings/toggle_favourite")).toEqual([{ photo_ids: [1] }]));
  });

  it("several photos: marks for all, one Title, one date for all, a tag for all", async () => {
    library();
    await start();
    fireEvent.click(cell(1));
    fireEvent.click(cell(3), { shiftKey: true });
    expect(await within(details()).findByRole("group", { name: "Marks for all 3" })).toBeInTheDocument();
    expect(within(details()).getByText("1 of 3 already have a title")).toBeInTheDocument();
    const date = within(details()).getByRole("button", { name: "Date" });
    if (date.getAttribute("aria-expanded") === "false") fireEvent.click(date);
    expect(await within(details()).findByRole("button", { name: /One date for all 3/ })).toBeInTheDocument();
    // tags for all of them: folded at first, like a single photo's Tags
    expect(within(details()).getByRole("button", { name: "Tags" })).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(within(details()).getByRole("button", { name: "Tags" }));
    expect(within(details()).getByRole("textbox", { name: "Add a tag to all 3" })).toBeInTheDocument();
  });
});

describe("Print (CC-073)", () => {
  it("a wide photo prints on a landscape page, a tall one on a portrait page", () => {
    expect(pageTurn(4000, 3000)).toBe("landscape");
    expect(pageTurn(3000, 4000)).toBe("portrait");
    expect(pageTurn(3000, 3000)).toBe("portrait");
    expect(printWords(1)).toBe("Print this photo");
    expect(printWords(3)).toBe("Print 3 photos, one on each page");
  });

  it("Ctrl+P and right-click › Print… show the pages; titles on or off are kept; Print… opens the print window", async () => {
    library();
    const print = vi.spyOn(window, "print").mockImplementation(() => {
      window.dispatchEvent(new Event("afterprint"));
    });
    await start();
    fireEvent.click(cell(1));
    fireEvent.click(cell(2), { shiftKey: true });
    key("p", { ctrlKey: true });
    const win = await screen.findByRole("dialog", { name: "Print" });
    expect(win).toHaveTextContent("Print 2 photos, one on each page");
    // the grid took the key: the app-wide "choose photos first" is not said as well
    await new Promise((r) => setTimeout(r, 20));
    expect(screen.queryByText(/then press Ctrl\+P to print them/)).toBeNull();
    expect(within(win).getAllByRole("figure")).toHaveLength(2);
    expect(within(win).getByText("Lighthouse")).toBeInTheDocument();
    const titles = within(win).getByRole("checkbox", { name: "Title under each photo" });
    expect(titles).toBeChecked();
    fireEvent.click(titles);
    expect(within(win).queryByText("Lighthouse")).toBeNull();
    expect(localStorage.getItem("pyphoto.print.titles")).toBe("off");
    fireEvent.click(within(win).getByRole("button", { name: /Print…/ }));
    // the full-size pages are drawn for the printer; once their pictures are in, the print window opens
    await waitFor(() => expect(document.querySelectorAll(".print-sheets .print-page")).toHaveLength(2));
    expect([...document.querySelectorAll(".print-sheets img")].every((i) => i.getAttribute("src")!.endsWith("/full"))).toBe(true);
    document.querySelectorAll(".print-sheets img").forEach((i) => fireEvent.load(i));
    await waitFor(() => expect(print).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(document.querySelectorAll(".print-sheets .print-page")).toHaveLength(0));
    fireEvent.click(within(win).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Print" })).toBeNull());

    fireEvent.contextMenu(cell(3));
    fireEvent.click(within(await screen.findByRole("menu")).getByRole("button", { name: /^Print…/ }));
    const again = await screen.findByRole("dialog", { name: "Print" });
    expect(again).toHaveTextContent("Print this photo"); // the photo right-clicked, not the two chosen before
    expect(within(again).getByRole("checkbox", { name: "Title under each photo" })).not.toBeChecked();
    print.mockRestore();
  });
});

describe("the photo and its notes file disagree (CC-074)", () => {
  const conflict = (fields: SidecarConflict["fields"]): SidecarConflict => ({ photo_id: 2, notes_file: "IMG_1002.xmp", fields });

  it("says what differs with both values, and settles one detail or all of them, with Undo", async () => {
    library((id) => (id === 2 ? { has_issue: true } : {}));
    let left: SidecarConflict["fields"] = [
      { field: "taken", label: "Date taken", photo_value: "2007-01-06 10:00:00", notes_value: "1957-01-01 00:00:00" },
      { field: "caption", label: "Caption", photo_value: "At the lake", notes_value: "Lake trip" },
    ];
    engine.on("merge/get_sidecar_conflict", () => conflict(left));
    engine.on("merge/set_sidecar_choice", (p) => {
      const keep = p.keep as Record<string, string>;
      left = left.filter((f) => !(f.field in keep));
      return { merge_id: 9, settled: Object.keys(keep), left: left.map((f) => f.field) };
    });
    engine.on("merge/undo_merge", () => ({ merge_id: 9, undone: true }));
    await start();
    fireEvent.click(cell(2));
    const issues = await within(details()).findByRole("region", { name: "Issues" });
    expect(await within(issues).findByText(/A notes file is the small .xmp file beside the photo/)).toBeInTheDocument();
    expect(within(issues).queryByRole("button", { name: /Compare side by side/ })).toBeNull();
    expect(within(issues).queryByText(/no longer in a group of copies/)).toBeNull();
    const date = within(issues).getByText("Date taken").closest("li")!;
    expect(date).toHaveTextContent(`The photo says ${sidecarValueWords("taken", "2007-01-06 10:00:00")}`);
    expect(date).toHaveTextContent(`The notes file (IMG_1002.xmp) says ${sidecarValueWords("taken", "1957-01-01 00:00:00")}`);
    fireEvent.click(within(date).getByRole("button", { name: "Keep the photo's" }));
    await waitFor(() => expect(engine.callsTo("merge/set_sidecar_choice")).toEqual([{ photo_id: 2, keep: { taken: "photo" } }]));
    expect(await screen.findByText(/Kept the photo's date taken. 1 more to choose./)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Undo" }));
    await waitFor(() => expect(engine.callsTo("merge/undo_merge")).toEqual([{ merge_id: 9 }]));
  });

  it("for all at once, and Clear this issue when nothing differs any more", async () => {
    library((id) => (id === 2 ? { has_issue: true } : {}));
    let left: SidecarConflict["fields"] = [
      { field: "rating", label: "Stars", photo_value: "2", notes_value: "4" },
      { field: "title", label: "Title", photo_value: null, notes_value: "Grandma" },
    ];
    engine.on("merge/get_sidecar_conflict", () => conflict(left));
    engine.on("merge/set_sidecar_choice", (p) => {
      left = [];
      return { merge_id: 3, settled: Object.keys(p.keep as object), left: [] };
    });
    await start();
    fireEvent.click(cell(2));
    const issues = await within(details()).findByRole("region", { name: "Issues" });
    expect(await within(issues).findByText("4 stars")).toBeInTheDocument();
    expect(within(issues).getByText("nothing")).toBeInTheDocument();
    fireEvent.click(within(issues).getByRole("button", { name: "Keep the notes file's for all" }));
    await waitFor(() => expect(engine.callsTo("merge/set_sidecar_choice")).toEqual([{ photo_id: 2, keep: { rating: "notes_file", title: "notes_file" } }]));
    expect(await screen.findByText(/The photo and its notes file agree now/)).toBeInTheDocument();
  });

  it("nothing differs any more: one button clears the issue", async () => {
    library((id) => (id === 2 ? { has_issue: true } : {}));
    engine.on("merge/get_sidecar_conflict", () => conflict([]));
    engine.on("merge/set_sidecar_choice", () => ({ merge_id: 4, settled: [], left: [] }));
    await start();
    fireEvent.click(cell(2));
    const issues = await within(details()).findByRole("region", { name: "Issues" });
    fireEvent.click(await within(issues).findByRole("button", { name: "Clear this issue" }));
    await waitFor(() => expect(engine.callsTo("merge/set_sidecar_choice")).toEqual([{ photo_id: 2, keep: {} }]));
  });
});

describe("the large view's keys (CC-073)", () => {
  it("Enter opens the details on the Title, I all file information, Ctrl+P Print", async () => {
    library();
    engine.on("images/get_file_info", (p) => ({ photo_id: p.photo_id as number, file_name: "IMG_1002.jpg", from_file: true, note: null, groups: [] }));
    await start();
    fireEvent.click(cell(2));
    key(" ");
    const large = await screen.findByRole("dialog", { name: "Large photo view" });
    key("Enter");
    const title = await within(await within(large).findByRole("complementary", { name: "Details" })).findByRole("textbox", { name: "Title" });
    await waitFor(() => expect(document.activeElement).toBe(title));
    act(() => title.blur());
    key("i");
    expect(await screen.findByRole("dialog", { name: "All file information" })).toBeInTheDocument();
    key("Escape");
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "All file information" })).toBeNull());
    key("p", { ctrlKey: true });
    expect(await screen.findByRole("dialog", { name: "Print" })).toHaveTextContent("Print this photo");
  });
});
