/**
 * CC-071, CC-072 and CC-073 (the final key map) on the screens' side:
 * - titles: the details panel's Title and Caption (Enter keeps, Esc puts back; several photos at once, "Different
 *   titles"), right-click › Title & caption… and I, View › Titles under photos;
 * - one right-click menu: no text bar under several chosen photos; the menu has its actions and Deselect all;
 * - keys (CC-073): X red X, D dates (one photo: the details' date choice; several: Correct date…), T Tag…, Enter
 *   the Title in the right panel, I All file information, Ctrl+I Import, Ctrl+H Photos, Ctrl+L Albums,
 *   Ctrl+U Utilities, Ctrl+P Print;
 * - groups: Expand all / Collapse all, and When opened kept for the Photos view;
 * - the one tree picker (PickTree): closed at first, opened with its arrow;
 * - All file information: headings, the find box, Copy all, stepping through the chosen photos, the disk-away note.
 */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import type { FileInfo, PhotoSummary } from "../api/types";
import { PickTree, visibleLines, type PickNode } from "../albums/PickTree";
import { KEY_GROUPS, CHANGEABLE } from "../help/keys";
import { fileInfoText } from "../components/FileInfoWindow";
import { detail, fakeEngine, photo, type FakeEngine } from "../test/fakeEngine";

const page = <T,>(items: T[]) => ({ items, next_cursor: "", total: items.length });

let engine: FakeEngine;
beforeEach(() => {
  localStorage.clear();
  engine = fakeEngine(6);
});
afterEach(() => engine.restore());

const cell = (id: number) => screen.getByRole("gridcell", { name: new RegExp(`IMG_${1000 + id}`) });
const details = () => screen.getByRole("complementary", { name: "Details" });
const key = (k: string, mods: KeyboardEventInit = {}) =>
  act(() => {
    window.dispatchEvent(new KeyboardEvent("keydown", { key: k, bubbles: true, ...mods }));
  });

/** Photos 1 and 2 have titles; photo 3 none. set_photo_text changes them. */
function library() {
  const state = new Map<number, PhotoSummary>();
  for (let i = 1; i <= 6; i++) state.set(i, photo(i, { title: null, caption: null }));
  state.set(1, photo(1, { title: "Lighthouse", caption: "From the ferry" }));
  state.set(2, photo(2, { title: "Harbour", caption: "From the ferry" }));
  engine.on("filters/list_photos", () => page([...state.values()]));
  engine.on("filters/get_photo", (p) => {
    const s = state.get(p.photo_id as number)!;
    return detail(s, { title: s.title ?? null, caption: s.caption ?? null });
  });
  engine.on("ratings/set_photo_text", (p) => {
    for (const id of p.photo_ids as number[]) {
      const s = state.get(id)!;
      state.set(id, { ...s, ...(p.title !== undefined ? { title: (p.title as string) || null } : {}), ...(p.caption !== undefined ? { caption: (p.caption as string) || null } : {}) });
    }
    return { changed: (p.photo_ids as number[]).length, failed: [] };
  });
  engine.on("ratings/undo_last_apply", () => ({ changed: 1, failed: [] }));
  return state;
}

async function start() {
  render(<App />);
  await screen.findByRole("gridcell", { name: /IMG_1001/ });
}

describe("the title and caption", () => {
  it("are at the top of the details panel: Enter keeps a title, Esc puts it back", async () => {
    library();
    await start();
    fireEvent.click(cell(3));
    const title = await within(details()).findByRole("textbox", { name: "Title" });
    expect(within(details()).getByRole("textbox", { name: "Caption" })).toBeInTheDocument();
    fireEvent.focus(title);
    fireEvent.change(title, { target: { value: "Grandma's 80th" } });
    fireEvent.keyDown(title, { key: "Escape" });
    await waitFor(() => expect(title).toHaveValue(""));
    expect(engine.callsTo("ratings/set_photo_text")).toEqual([]);
    fireEvent.focus(title);
    fireEvent.change(title, { target: { value: "Grandma's 80th" } });
    fireEvent.keyDown(title, { key: "Enter" });
    fireEvent.blur(title);
    await waitFor(() => expect(engine.callsTo("ratings/set_photo_text")).toEqual([{ photo_ids: [3], title: "Grandma's 80th" }]));
    expect(await screen.findByText(/Title set on the photo/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Undo" })).toBeInTheDocument();
  });

  it("with several photos: 'Different titles', '2 of 3 already have a title', and it asks before replacing", async () => {
    library();
    await start();
    fireEvent.click(cell(1));
    fireEvent.click(cell(3), { shiftKey: true });
    const title = await within(details()).findByRole("textbox", { name: "Title" });
    expect(title).toHaveAttribute("placeholder", expect.stringMatching(/^Different titles/));
    expect(within(details()).getByText("2 of 3 already have a title")).toBeInTheDocument();
    fireEvent.focus(title);
    fireEvent.change(title, { target: { value: "Summer trip" } });
    fireEvent.keyDown(title, { key: "Enter" });
    fireEvent.blur(title);
    // two have a different title: nothing is saved until the question is answered
    const ask = await screen.findByRole("dialog", { name: "Replace titles?" });
    expect(ask).toHaveTextContent("2 of the 3 photos already have a different title");
    expect(engine.callsTo("ratings/set_photo_text")).toEqual([]);
    fireEvent.click(within(ask).getByRole("button", { name: "Only the 1 without a title" }));
    await waitFor(() => expect(engine.callsTo("ratings/set_photo_text")).toEqual([{ photo_ids: [3], title: "Summer trip" }]));
    // again, replacing on all
    fireEvent.focus(title);
    fireEvent.change(title, { target: { value: "Ferry day" } });
    fireEvent.keyDown(title, { key: "Enter" });
    fireEvent.blur(title);
    fireEvent.click(within(await screen.findByRole("dialog", { name: "Replace titles?" })).getByRole("button", { name: "Replace on all 3" }));
    await waitFor(() => expect(engine.callsTo("ratings/set_photo_text")[1]).toEqual({ photo_ids: [1, 2, 3], title: "Ferry day" }));
  });

  it("several photos with no title: what is typed goes on all of them without asking", async () => {
    library();
    await start();
    fireEvent.click(cell(4));
    fireEvent.click(cell(5), { shiftKey: true });
    const title = await within(details()).findByRole("textbox", { name: "Title" });
    expect(within(details()).queryByText(/already have a title/)).toBeNull();
    fireEvent.focus(title);
    fireEvent.change(title, { target: { value: "Picnic" } });
    fireEvent.keyDown(title, { key: "Enter" });
    fireEvent.blur(title);
    await waitFor(() => expect(engine.callsTo("ratings/set_photo_text")).toEqual([{ photo_ids: [4, 5], title: "Picnic" }]));
  });

  it("Enter puts the cursor in the right panel's Title, opening the panel if it was hidden; Enter keeps it", async () => {
    library();
    await start();
    fireEvent.click(cell(4));
    await within(details()).findByRole("textbox", { name: "Title" });
    fireEvent.click(screen.getByRole("button", { name: "Show or hide the details" }));
    await waitFor(() => expect(screen.queryByRole("complementary", { name: "Details" })).toBeNull());
    key("Enter");
    const title = await within(await screen.findByRole("complementary", { name: "Details" })).findByRole("textbox", { name: "Title" });
    await waitFor(() => expect(document.activeElement).toBe(title));
    expect(screen.queryByRole("dialog", { name: "Title and caption" })).toBeNull();
    fireEvent.focus(title);
    fireEvent.change(title, { target: { value: "Picnic" } });
    fireEvent.keyDown(title, { key: "Enter" });
    fireEvent.blur(title);
    await waitFor(() => expect(engine.callsTo("ratings/set_photo_text")).toEqual([{ photo_ids: [4], title: "Picnic" }]));
  });

  it("Enter on a focused button keeps the button's own meaning", async () => {
    library();
    await start();
    fireEvent.click(cell(4));
    const btn = screen.getByRole("button", { name: "Show or hide the sidebar" });
    btn.focus();
    act(() => {
      btn.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
    });
    const title = await within(details()).findByRole("textbox", { name: "Title" });
    expect(document.activeElement).not.toBe(title);
  });

  it("View › Titles shows each photo's title under it", async () => {
    library();
    await start();
    expect(document.querySelector(".cell-title")).toBeNull();
    fireEvent.click(within(screen.getByRole("toolbar", { name: "View" })).getByRole("button", { name: /^View/ }));
    const panel = await screen.findByRole("dialog", { name: "View" });
    fireEvent.click(within(within(panel).getByRole("group", { name: "Titles" })).getByRole("button", { name: "Under photos" }));
    await waitFor(() => expect(cell(1).querySelector(".cell-title")).toHaveTextContent("Lighthouse"));
    expect(cell(3).querySelector(".cell-title")).toBeNull();
  });
});

describe("one right-click menu", () => {
  it("no text bar under several chosen photos; right-click has the actions, their keys and Deselect all", async () => {
    library();
    await start();
    fireEvent.click(cell(1));
    fireEvent.click(cell(3), { shiftKey: true });
    expect(screen.queryByRole("region", { name: "Selection" })).toBeNull();
    fireEvent.contextMenu(cell(2));
    const menu = await screen.findByRole("menu");
    expect(within(menu).getByText("3 photos")).toBeInTheDocument();
    for (const [label, k] of [
      ["Red X (mark to delete)", "X"], ["Correct date…", "D"], ["Title…", "Enter"], ["Tag…", "T"], ["Add to album…", "A"],
      ["Compare side by side", "C"], ["Edit", "E"], ["Underwater fix", "U"], ["Print…", "Ctrl+P"], ["All file information…", "I"], ["Delete marked photos…", "Del"], ["Deselect all", "Esc"],
    ]) {
      const item = within(menu).getByRole("button", { name: new RegExp(`^${label.replace(/[()…]/g, (c) => `\\${c}`)}`) });
      expect(item).toHaveTextContent(k);
    }
    fireEvent.click(within(menu).getByRole("button", { name: /^Deselect all/ }));
    await waitFor(() => expect(cell(1)).toHaveAttribute("aria-selected", "false"));
  });

  it("stars for several photos go on at once, with Undo (no Apply)", async () => {
    library();
    engine.on("ratings/set_rating", (p) => ({ changed: (p.photo_ids as number[]).length, failed: [] }));
    await start();
    fireEvent.click(cell(1));
    fireEvent.click(cell(2), { shiftKey: true });
    key("4");
    await waitFor(() => expect(engine.callsTo("ratings/set_rating")).toEqual([{ photo_ids: [1, 2], rating: 4 }]));
  });
});

describe("the keys", () => {
  it("X marks with the red X; D no longer does", async () => {
    library();
    engine.on("ratings/toggle_red_x", (p) => ({ action: "added", changed: (p.photo_ids as number[]).length, failed: [] }));
    await start();
    fireEvent.click(cell(2));
    key("x");
    await waitFor(() => expect(engine.callsTo("ratings/toggle_red_x")).toEqual([{ photo_ids: [2] }]));
    key("d");
    await new Promise((r) => setTimeout(r, 30));
    expect(engine.callsTo("ratings/toggle_red_x")).toHaveLength(1);
  });

  it("D with one photo opens Correct date in its details; with several, Correct date… for all", async () => {
    library();
    await start();
    fireEvent.click(cell(3));
    await within(details()).findByRole("textbox", { name: "Title" });
    // a settled date: the Date section is folded, with the date in its heading (CC-073)
    await waitFor(() => expect(within(details()).getByRole("button", { name: "Date" })).toHaveAttribute("aria-expanded", "false"));
    key("d");
    expect(await within(details()).findByRole("textbox", { name: "Correct date" })).toBeInTheDocument();
    fireEvent.click(cell(4));
    fireEvent.click(cell(5), { shiftKey: true });
    key("d");
    expect(await screen.findByRole("dialog", { name: "Correct date for 2 photos" })).toBeInTheDocument();
  });

  it("D on a photo whose dates disagree opens the Issues box on Another date", async () => {
    const state = library();
    state.set(6, photo(6, { review_status: "Pending", date_level: 3, has_issue: true }));
    engine.on("filters/get_photo", (p) => {
      const s = state.get(p.photo_id as number)!;
      return detail(s, { issues: p.photo_id === 6 ? ["dates_disagree"] : [] });
    });
    engine.on("review/get_date_review", (p) => ({
      photo: photo(p.photo_id as number),
      issue: "dates_disagree",
      question: "Which date is right?",
      why: "Two dates disagree.",
      suggested: { value: "2019-06-14", precision: "day", source: "camera" },
      answers: [{ evidence_id: null, date: { value: "2019-06-14", precision: "day", source: "camera" }, label: "Camera", is_suggestion: true }],
      date_score: 60,
      date_level: 3,
      review_status: "Pending",
      flags: [],
      in_spot_check: false,
      sidecars: [],
    }));
    await start();
    fireEvent.click(cell(6));
    const issues = await within(details()).findByRole("region", { name: "Issues" });
    await waitFor(() => expect(within(issues).getByRole("radio", { name: /Camera/ })).toBeChecked());
    key("d");
    await waitFor(() => expect(within(issues).getByRole("radio", { name: /Another date/ })).toBeChecked());
  });

  it("T opens Tag…; I All file information; Ctrl+P Print…; Ctrl+I Import; Ctrl+H Photos", async () => {
    library();
    engine.on("images/get_file_info", (p) => fileInfo(p.photo_id as number));
    await start();
    fireEvent.click(cell(1));
    key("t");
    expect(await screen.findByRole("dialog", { name: /Tag/ })).toBeInTheDocument();
    key("Escape");
    await waitFor(() => expect(screen.queryByRole("dialog", { name: /Tag/ })).toBeNull());
    key("i");
    expect(await screen.findByRole("dialog", { name: "All file information" })).toBeInTheDocument();
    expect(screen.queryByRole("dialog", { name: "Import" })).toBeNull();
    key("Escape");
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "All file information" })).toBeNull());
    key("p", { ctrlKey: true });
    expect(await screen.findByRole("dialog", { name: "Print" })).toBeInTheDocument();
    key("Escape");
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Print" })).toBeNull());
    key("i", { ctrlKey: true });
    expect(await screen.findByRole("dialog", { name: "Import" })).toBeInTheDocument();
    expect(screen.queryByRole("dialog", { name: "All file information" })).toBeNull();
    key("h", { ctrlKey: true });
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Import" })).toBeNull());
    expect(screen.getByRole("gridcell", { name: /IMG_1001/ })).toBeInTheDocument();
  });

  it("the keys list says the new keys, each changeable key once", () => {
    const all = KEY_GROUPS.flatMap((g) => g.items);
    const words = (k: string) => all.filter((i) => i.keys === k).map((i) => i.words).join(" | ");
    expect(words("X")).toMatch(/Red X/);
    expect(words("D")).toMatch(/Dates/);
    expect(words("I")).toMatch(/All file information/);
    expect(words("Enter")).toMatch(/Title/);
    expect(words("T")).toMatch(/Tag/);
    expect(words("C")).toMatch(/Compare/);
    expect(words("A")).toMatch(/Add to album/);
    expect(words("Ctrl+I")).toMatch(/^Import/);
    expect(words("Ctrl+H")).toMatch(/Photos/);
    expect(words("Ctrl+L")).toMatch(/Albums/);
    expect(words("Ctrl+U")).toMatch(/Utilities/);
    expect(words("Ctrl+P")).toMatch(/Print/);
    expect(words("Ctrl+A")).toMatch(/Select every/);
    expect(words("Ctrl+Shift+I")).toBe("");
    const stds = CHANGEABLE.map((i) => i.std!.toLowerCase());
    expect(new Set(stds).size).toBe(stds.length);
  });
});

describe("groups", () => {
  function grouped() {
    library();
    engine.on("filters/list_viewer_tabs", () => ({
      items: [{ tab_id: 1, title: "All photos", node_ref: null, filter: null, group_by: ["day"], sort: [], selection: [], scroll_anchor: null, pinned: false, position: 0 }],
      next_cursor: "",
    }));
    engine.on("filters/list_photo_groups", () => ({
      groups: page([
        { keys: ["2019-06-14"], label: "Friday 14 June 2019", level: 1, count: 2 },
        { keys: ["2019-06-15"], label: "Saturday 15 June 2019", level: 1, count: 1 },
      ]),
      photo_count: 3,
    }));
    engine.on("filters/list_photos", (p) => ((p.group_keys as string[])[0] === "2019-06-14" ? page([photo(1), photo(2)]) : page([photo(3)])));
  }
  const heads = () => screen.getAllByRole("button", { expanded: true }).concat(screen.queryAllByRole("button", { expanded: false })).filter((b) => b.classList.contains("group-fold"));

  it("Expand all and Collapse all open and close every group", async () => {
    grouped();
    render(<App />);
    await screen.findByRole("gridcell", { name: /IMG_1003/ });
    fireEvent.click(screen.getByRole("button", { name: /Collapse all/ }));
    await waitFor(() => expect(screen.queryByRole("gridcell", { name: /IMG_1001/ })).toBeNull());
    expect(heads().every((h) => h.getAttribute("aria-expanded") === "false")).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: /Expand all/ }));
    expect(await screen.findByRole("gridcell", { name: /IMG_1001/ })).toBeInTheDocument();
    expect(heads().every((h) => h.getAttribute("aria-expanded") === "true")).toBe(true);
  });

  it("When opened: Groups collapsed is kept for the Photos view", async () => {
    grouped();
    render(<App />);
    await screen.findByRole("gridcell", { name: /IMG_1003/ });
    fireEvent.click(within(screen.getByRole("toolbar", { name: "View" })).getByRole("button", { name: /^View/ }));
    const panel = await screen.findByRole("dialog", { name: "View" });
    fireEvent.click(within(within(panel).getByRole("group", { name: "When opened" })).getByRole("button", { name: "Groups collapsed" }));
    await waitFor(() => expect(screen.queryByRole("gridcell", { name: /IMG_1001/ })).toBeNull());
    expect(localStorage.getItem("pyphoto.groupsOpen.photos")).toBe("collapsed");
  });
});

describe("the one tree picker", () => {
  const nodes: PickNode[] = [
    { key: "a", depth: 0, label: "Trips", hasChildren: true },
    { key: "a/1", depth: 1, label: "Italy", hasChildren: true },
    { key: "a/1/x", depth: 2, label: "Rome", hasChildren: false },
    { key: "b", depth: 0, label: "Family", hasChildren: false },
  ];
  it("starts closed: the top level only; the arrow opens a line", () => {
    expect(visibleLines(nodes, new Set()).map((n) => n.label)).toEqual(["Trips", "Family"]);
    expect(visibleLines(nodes, new Set(["a"])).map((n) => n.label)).toEqual(["Trips", "Italy", "Family"]);
    expect(visibleLines(nodes, new Set(["a", "a/1"])).map((n) => n.label)).toEqual(["Trips", "Italy", "Rome", "Family"]);
    const toggle = vi.fn();
    const pick = vi.fn();
    render(<PickTree nodes={nodes} label="Albums" picked={null} opened={new Set()} onToggle={toggle} onPick={pick} />);
    const tree = screen.getByRole("tree", { name: "Albums" });
    expect(within(tree).getAllByRole("treeitem")).toHaveLength(2);
    fireEvent.click(within(tree).getByRole("button", { name: "Open Trips" }));
    expect(toggle).toHaveBeenCalledWith("a");
    fireEvent.click(within(tree).getByRole("button", { name: /Family/ }));
    expect(pick).toHaveBeenCalledWith("b");
  });
});

function fileInfo(id: number): FileInfo {
  return {
    photo_id: id,
    file_name: `IMG_${1000 + id}.jpg`,
    from_file: id !== 2,
    note: id === 2 ? "The disk with this photo is not connected, so this is what was read from the file when it was imported." : null,
    groups: [
      { heading: "Camera (EXIF)", family: "EXIF", rows: [{ name: "Make", value: "Canon" }, { name: "ThumbnailImage", value: "(binary data, 5,413 bytes)" }] },
      { heading: "XMP", family: "XMP", rows: [{ name: "Title", value: `Photo ${id}` }] },
      { heading: "Sidecar: IMG_1001.xmp (as read at import)", family: "Sidecar", rows: [{ name: "Description", value: "From the sidecar" }] },
    ],
  };
}

describe("All file information", () => {
  it("shows every group, finds rows, copies all as text and steps through the chosen photos", async () => {
    library();
    engine.on("images/get_file_info", (p) => fileInfo(p.photo_id as number));
    const writeText = vi.fn(() => Promise.resolve());
    Object.assign(navigator, { clipboard: { writeText } });
    await start();
    fireEvent.click(cell(1));
    fireEvent.click(cell(2), { shiftKey: true });
    fireEvent.contextMenu(cell(1));
    fireEvent.click(within(await screen.findByRole("menu")).getByRole("button", { name: /^All file information/ }));
    const win = await screen.findByRole("dialog", { name: "All file information" });
    expect(await within(win).findByRole("region", { name: "Camera (EXIF)" })).toHaveTextContent("Canon");
    expect(within(win).getByText("(binary data, 5,413 bytes)")).toBeInTheDocument();
    expect(within(win).getByRole("region", { name: /^Sidecar: IMG_1001.xmp/ })).toBeInTheDocument();
    fireEvent.change(within(win).getByRole("textbox", { name: "Find a field" }), { target: { value: "make" } });
    expect(within(win).queryByRole("region", { name: "XMP" })).toBeNull();
    expect(within(win).getByRole("region", { name: "Camera (EXIF)" })).toBeInTheDocument();
    fireEvent.click(within(win).getByRole("button", { name: /Copy all/ }));
    await waitFor(() => expect(writeText).toHaveBeenCalledWith(fileInfoText(fileInfo(1))));
    expect(fileInfoText(fileInfo(1))).toContain("Camera (EXIF)\n  Make: Canon");
    fireEvent.click(within(win).getByRole("button", { name: "Next photo" }));
    expect(await within(win).findByText(/disk with this photo is not connected/)).toBeInTheDocument();
    expect(within(win).getByText("2 of 2")).toBeInTheDocument();
    expect(engine.callsTo("images/get_file_info")).toEqual([{ photo_id: 1 }, { photo_id: 2 }]);
  });
});

describe("Undo of a removed tag", () => {
  it("takes back that step itself, so the next Undo takes back the change before it", async () => {
    engine.on("filters/get_photo", (p) => detail(photo(p.photo_id as number), { tags: ["Family"] }));
    engine.on("ratings/remove_tags", () => ({ changed: 1, failed: [] }));
    engine.on("ratings/undo_last_apply", () => ({ changed: 1, failed: [] }));
    await start();
    fireEvent.click(cell(1));
    fireEvent.click(await within(details()).findByRole("button", { name: /^Tags/ }));
    fireEvent.click(await within(details()).findByRole("button", { name: "Remove tag Family" }));
    await waitFor(() => expect(engine.callsTo("ratings/remove_tags")).toHaveLength(1));
    key("z", { ctrlKey: true });
    await waitFor(() => expect(engine.callsTo("ratings/undo_last_apply")).toHaveLength(1));
    expect(engine.callsTo("ratings/add_tags")).toHaveLength(0);
  });

  it("a mark that changed nothing leaves nothing to undo", async () => {
    engine.on("ratings/set_rating", () => ({ changed: 0, failed: [] }));
    await start();
    fireEvent.click(cell(1));
    key("3");
    await waitFor(() => expect(engine.callsTo("ratings/set_rating")).toHaveLength(1));
    key("z", { ctrlKey: true });
    expect(await screen.findByText(/Nothing to undo yet/)).toBeInTheDocument();
    expect(engine.callsTo("ratings/undo_last_apply")).toHaveLength(0);
  });
});
