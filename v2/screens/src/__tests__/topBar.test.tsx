/**
 * The top bar (operator, 2026-12-17: Picasa-like simplicity): plain tabs to one place each, no
 * drop-down menus; the desktop window keeps only the native menu each OS needs; every item of the
 * old menus (Import, Review, Albums, Settings, Help) still has a home, and each home opens.
 */
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { resolve } from "node:path";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { App } from "../App";
import { makeFilter } from "../api/filters";
import { COMMAND_HOMES, OLD_MENU_HOMES } from "../PhotoReview";
import { fakeEngine, type FakeEngine } from "../test/fakeEngine";

let engine: FakeEngine;
beforeEach(() => {
  localStorage.clear();
  engine = fakeEngine(3);
});
afterEach(() => engine.restore());

const send = (command: string) =>
  act(() => {
    window.dispatchEvent(new CustomEvent("pyphoto:menu", { detail: command }));
  });
const key = (k: string, ctrl = false) =>
  act(() => {
    window.dispatchEvent(new KeyboardEvent("keydown", { key: k, ctrlKey: ctrl, bubbles: true }));
  });
const places = () => screen.getByRole("navigation", { name: "Places" });
const tools = () => screen.getByRole("navigation", { name: "Tools" });
const tab = (name: string) => within(name === "Utilities" ? tools() : places()).getByRole("button", { name });
const sidebar = () => screen.getByRole("navigation", { name: "Sidebar" });
const cell = (n: number) => screen.getByRole("gridcell", { name: new RegExp(`IMG_100${n}`) });
const rightClick = (item: RegExp, n = 1) => {
  fireEvent.contextMenu(cell(n));
  fireEvent.click(within(document.querySelector(".popover.context") as HTMLElement).getByRole("button", { name: item }));
};
async function start() {
  render(<App />);
  await screen.findByRole("gridcell", { name: /IMG_1001/ });
}

describe("the desktop window's own menu", () => {
  it("is null on Linux and Windows and only Quit plus Edit on a Mac", () => {
    const main = readFileSync(resolve(__dirname, "../../../desktop/src/main.js"), "utf8");
    expect(main).toMatch(/setApplicationMenu\(process\.platform === 'darwin' \? Menu\.buildFromTemplate\(macAppMenu\(\)\) : null\)/);
    expect(main).toMatch(/autoHideMenuBar: true/);
    const { macAppMenu } = createRequire(import.meta.url)(resolve(__dirname, "../../../desktop/src/menu.js")) as {
      macAppMenu: () => { label: string; submenu: { role?: string }[] }[];
    };
    const menu = macAppMenu();
    expect(menu.map((m) => m.label)).toEqual(["PyPhotoOrganizer", "Edit"]);
    expect(menu[0].submenu.map((i) => i.role)).toEqual(["quit"]);
    const edit = menu[1].submenu.map((i) => i.role).filter(Boolean);
    for (const r of ["copy", "paste"]) expect(edit).toContain(r);
    expect(edit.every((r) => ["undo", "redo", "cut", "copy", "paste", "selectAll", "delete", "pasteAndMatchStyle"].includes(r!))).toBe(true);
  });
});

describe("the top bar", () => {
  it("has plain tabs (Photos, Albums, Import), then Utilities, a gear and ?; no drop-downs, nothing greyed out", async () => {
    await start();
    expect(within(places()).getAllByRole("button").map((b) => b.textContent)).toEqual(["Photos", "Albums", "Import"]);
    expect(within(tools()).getAllByRole("button").map((b) => b.textContent || b.getAttribute("aria-label"))).toEqual(["Utilities", "Undo", "Settings", "Help"]);
    const bar = document.querySelector("header.topbar") as HTMLElement;
    expect(bar.querySelectorAll("[aria-haspopup]")).toHaveLength(0);
    expect(bar.querySelectorAll("button:disabled, [aria-disabled='true']")).toHaveLength(0);
    expect(within(bar).getByRole("textbox", { name: /Search photos/ })).toBeInTheDocument();
    expect(screen.queryByRole("navigation", { name: "Menu bar" })).toBeNull();
    expect(screen.queryAllByRole("menuitem")).toHaveLength(0);
  });

  it("shows which tab is open, and each tab goes to its one place", async () => {
    await start();
    expect(tab("Photos")).toHaveAttribute("aria-current", "page");

    fireEvent.click(tab("Import"));
    expect(await screen.findByRole("dialog", { name: "Import" })).toBeInTheDocument();
    expect(tab("Import")).toHaveAttribute("aria-current", "page");
    expect(tab("Photos")).not.toHaveAttribute("aria-current");

    fireEvent.click(tab("Albums"));
    expect(await screen.findByRole("region", { name: "Albums" })).toBeInTheDocument();
    expect(screen.queryByRole("dialog", { name: "Import" })).toBeNull();
    expect(tab("Albums")).toHaveAttribute("aria-current", "page");

    fireEvent.click(tab("Utilities"));
    expect(await screen.findByRole("dialog", { name: "Utilities" })).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Albums" })).toBeNull();
    expect(tab("Utilities")).toHaveAttribute("aria-current", "page");

    fireEvent.click(tab("Photos"));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Utilities" })).toBeNull());
    expect(tab("Photos")).toHaveAttribute("aria-current", "page");
    expect(cell(1)).toBeInTheDocument();
  });

  it("the Photos tab also closes Needs review and goes back to the grid", async () => {
    await start();
    send("actions.needs-review");
    expect(await screen.findByRole("dialog", { name: "Needs review" })).toBeInTheDocument();
    fireEvent.click(tab("Photos"));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Needs review" })).toBeNull());
  });

  it("the gear opens Settings and ? opens Help", async () => {
    await start();
    fireEvent.click(within(tools()).getByRole("button", { name: "Settings" }));
    expect(await screen.findByRole("dialog", { name: "Settings" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Close Settings" }));
    fireEvent.click(within(tools()).getByRole("button", { name: "Help" }));
    expect(await screen.findByRole("dialog", { name: "Help" })).toBeInTheDocument();
  });

  it("the Import screen holds Waiting for approval, Import history, Checked-out photos and the move from 2.x", async () => {
    await start();
    fireEvent.click(tab("Import"));
    const win = await screen.findByRole("dialog", { name: "Import" });
    const nav = within(win).getByRole("navigation", { name: "Import views" });
    fireEvent.click(within(nav).getByRole("button", { name: /Waiting for approval/ }));
    expect(within(nav).getByRole("button", { name: /Waiting for approval/ })).toHaveAttribute("aria-current", "page");
    fireEvent.click(within(nav).getByRole("button", { name: /Import history/ }));
    expect(within(nav).getByRole("button", { name: /Import history/ })).toHaveAttribute("aria-current", "page");
    fireEvent.click(within(nav).getByRole("button", { name: "Move over from PyPhotoOrganizer 2.x…" }));
    expect(await screen.findByRole("dialog", { name: "Move over from PyPhotoOrganizer 2.x" })).toBeInTheDocument();
  });
});

/** Each old menu item, how to reach its new home, and what shows when it opens. */
const REACH: Record<string, [() => unknown, () => Promise<unknown>, ((e: FakeEngine) => void)?]> = {
  "Import › Import…": [() => fireEvent.click(tab("Import")), () => screen.findByRole("dialog", { name: "Import" })],
  "Import › Waiting for approval": [
    () => {
      fireEvent.click(tab("Import"));
      fireEvent.click(screen.getByRole("button", { name: /^Waiting for approval/ }));
    },
    async () => expect(screen.getByRole("button", { name: /^Waiting for approval/ })).toHaveAttribute("aria-current", "page"),
  ],
  "Import › Import history": [
    () => {
      fireEvent.click(tab("Import"));
      fireEvent.click(screen.getByRole("button", { name: /^Import history/ }));
    },
    async () => expect(screen.getByRole("button", { name: /^Import history/ })).toHaveAttribute("aria-current", "page"),
  ],
  "Import › Utilities…": [() => fireEvent.click(tab("Utilities")), () => screen.findByRole("dialog", { name: "Utilities" })],
  "Import › Migrate from 2.x…": [
    () => {
      fireEvent.click(tab("Import"));
      fireEvent.click(screen.getByRole("button", { name: /Move over from PyPhotoOrganizer 2\.x/ }));
    },
    () => screen.findByRole("dialog", { name: "Move over from PyPhotoOrganizer 2.x" }),
  ],
  "Review › Photo grid": [
    () => {
      fireEvent.click(tab("Import"));
      fireEvent.click(tab("Photos"));
    },
    async () => {
      expect(screen.queryByRole("dialog", { name: "Import" })).toBeNull();
      expect(cell(1)).toBeInTheDocument();
    },
  ],
  "Review › Large photo": [() => rightClick(/^Open large/), () => screen.findByRole("dialog", { name: "Large photo view" })],
  "Review › Needs review": [async () => fireEvent.click(await within(sidebar()).findByRole("button", { name: /^Needs review/ })), () => screen.findByRole("dialog", { name: "Needs review" })],
  "Review › Duplicates": [async () => fireEvent.click(await within(sidebar()).findByRole("button", { name: /^Duplicates/ })), () => screen.findByRole("dialog", { name: "Duplicates" })],
  "Review › Duplicate rules…": [
    async () => {
      fireEvent.click(await within(sidebar()).findByRole("button", { name: /^Duplicates/ }));
      fireEvent.click(within(await screen.findByRole("dialog", { name: "Duplicates" })).getAllByRole("button", { name: /Rules$/ })[0]);
    },
    () => screen.findByRole("region", { name: "Duplicate rules" }),
    (e) => {
      e.on("merge/list_duplicate_groups", () => ({ items: [], next_cursor: "", total: 0 }));
      e.on("merge/get_duplicate_rules", () => ({ same_picture: "normal", tie_order: ["best_quality"], preferred_folder: null, stars: "ask", captions: "ask", similar_seconds: 10 }));
    },
  ],
  "Review › Similar photos": [async () => fireEvent.click(await within(sidebar()).findByRole("button", { name: /^Similar photos/ })), () => screen.findByRole("dialog", { name: "Similar photos" })],
  "Review › Filter window…": [() => fireEvent.click(screen.getByRole("button", { name: /^Filter/ })), () => screen.findByRole("dialog", { name: /Filter/ })],
  "Review › Saved filters…": [
    async () => {
      // saved searches are smart albums now (D-44): they live on the Albums tab
      fireEvent.click(tab("Albums"));
    },
    () => screen.findByRole("region", { name: "Albums" }),
  ],
  "Review › Edit": [() => rightClick(/^Edit/), () => screen.findByRole("dialog", { name: "Edit view" })],
  "Review › Underwater fix": [() => rightClick(/^Underwater fix/), () => screen.findByRole("dialog", { name: "Underwater fix" })],
  "Review › Set owner…": [() => rightClick(/^Set owner/), () => screen.findByRole("dialog", { name: "Set owner" })],
  "Review › Delete marked photos…": [() => rightClick(/^Delete marked photos/), () => screen.findByRole("dialog", { name: "Trash" })],
  "Review › Delete vault": [
    async () => {
      fireEvent.click(await within(sidebar()).findByRole("button", { name: "Open Trash" }));
      fireEvent.click(await within(sidebar()).findByRole("button", { name: /^Delete vault/ }));
    },
    () => screen.findByRole("dialog", { name: "Trash" }),
  ],
  "Albums › Album editor…": [() => fireEvent.click(tab("Albums")), () => screen.findByRole("region", { name: "Albums" })],
  "Albums › New album…": [async () => fireEvent.click(await within(sidebar()).findByRole("button", { name: /^New album/ })), () => screen.findByRole("button", { name: /Create album/ })],
  "Albums › Add to album…": [() => rightClick(/^Add to album/), () => screen.findByRole("dialog", { name: /to an album/ })],
  "Albums › Save as album…": [
    () => {
      fireEvent.click(screen.getByRole("button", { name: /Save as smart album/ }));
    },
    () => screen.findByRole("dialog", { name: "Save as smart album" }),
    (e) => e.on("filters/get_node_filter", () => makeFilter([{ type: "rule", kind: "favourite" }])),
  ],
  "Albums › Export to a photo frame…": [
    async () => {
      fireEvent.click(tab("Albums"));
      fireEvent.click(await within(await screen.findByRole("region", { name: "Albums" })).findByRole("button", { name: /Export to a photo frame/ }));
    },
    () => screen.findByRole("dialog", { name: "Export to a photo frame" }),
    // the button sits on the cover wall, so the library has an album
    (e) => e.on("albums/list_albums", (p) => ({
      items: p.parent_id == null ? [{ album_id: 1, name: "Family", parent_id: null, membership: "hand_picked", group_by: [], write_tags: true, is_protected: false, is_pinned: false, export_enabled: false, export_shape: "one_folder", target_type: null, owner_id: 1, photo_count: 2, photo_count_with_sub_albums: 2, shared_with: [], has_children: false, path: ["Family"] }] : [],
      next_cursor: "",
      total: p.parent_id == null ? 1 : 0,
    })),
  ],
  "Albums › Export…": [() => rightClick(/^Export…/), () => screen.findByRole("dialog", { name: /^Export 1 photo/ })],
  "Albums › Checked-out photos": [
    () => {
      fireEvent.click(tab("Import"));
      fireEvent.click(screen.getByRole("button", { name: /^Checked-out photos/ }));
    },
    () => screen.findByRole("dialog", { name: "Checked-out photos" }),
  ],
  "Settings › (each page)": [() => fireEvent.click(within(tools()).getByRole("button", { name: "Settings" })), () => screen.findByRole("navigation", { name: "Settings pages" })],
  "Settings › People…": [
    async () => {
      fireEvent.click(within(tools()).getByRole("button", { name: "Settings" }));
      fireEvent.click(await screen.findByRole("button", { name: "People…" }));
    },
    () => screen.findByRole("dialog", { name: /People/ }),
  ],
  "Help › Help": [() => fireEvent.click(within(tools()).getByRole("button", { name: "Help" })), () => screen.findByRole("dialog", { name: "Help" })],
  "Help › Keyboard shortcuts": [() => key("?"), () => screen.findByRole("dialog", { name: "Keyboard shortcuts" })],
  "Help › Copy or Move: your originals": [
    () => {
      fireEvent.click(within(tools()).getByRole("button", { name: "Help" }));
      fireEvent.click(screen.getByRole("button", { name: /^Importing/ }));
      fireEvent.click(screen.getByRole("button", { name: /^Copy or Move/ }));
    },
    () => screen.findByRole("heading", { level: 1, name: "Copy or Move: your originals" }),
  ],
  "Help › Show log folder": [
    () => {
      fireEvent.click(within(tools()).getByRole("button", { name: "Help" }));
      fireEvent.click(screen.getByRole("button", { name: /Show log folder/ }));
    },
    () => screen.findByText(/The log folder opens from the desktop app/),
  ],
};

/** Opened by a command the sidebar sends: their windows need the map, so the command is checked. */
const BY_COMMAND: Record<string, [string, string]> = {
  "Review › Location review": ["Location review", "review.location"],
  "Review › Map": ["Map", "view.map.all"],
};

/** Photo actions that open over the grid only with the right photos; their right-click item is checked. */
const BY_ITEM: Record<string, RegExp> = {
  "Review › Compare side by side": /^Compare side by side/,
};

describe("every item of the old menus has a home", () => {
  it("the list names each old item once, and each has a home", () => {
    const names = OLD_MENU_HOMES.map(([m, i]) => `${m} › ${i}`);
    expect(new Set(names).size).toBe(names.length);
    for (const n of names) expect(n in REACH || n in BY_COMMAND || n in BY_ITEM, n).toBe(true);
    for (const [, , home] of OLD_MENU_HOMES) expect(home.length).toBeGreaterThan(5);
  });

  it.each(Object.keys(REACH))("%s opens from its new home", async (name) => {
    engine.on("ratings/list_red_x_photos", () => ({ photos: { items: [], next_cursor: "", total: 0 }, count: 0, total_bytes: 0 }));
    const [go, shown, setup] = REACH[name];
    setup?.(engine);
    await start();
    fireEvent.click(cell(1));
    await go();
    await shown();
    expect(screen.queryByText(/not built in the screens/i)).toBeNull();
  });

  it.each(Object.keys(BY_COMMAND))("%s opens from the sidebar", async (name) => {
    const [label, command] = BY_COMMAND[name];
    const sent: string[] = [];
    const spy = (e: Event) => sent.push((e as CustomEvent<string>).detail);
    window.addEventListener("pyphoto:menu", spy);
    await start();
    await waitFor(() => expect(within(sidebar()).getAllByRole("button", { name: new RegExp(`^${label}`) }).length).toBeGreaterThan(0));
    fireEvent.click(within(sidebar()).getAllByRole("button", { name: new RegExp(`^${label}`) })[0]);
    window.removeEventListener("pyphoto:menu", spy);
    expect(sent).toEqual([command]);
    expect(COMMAND_HOMES[command]).toMatch(/sidebar/);
  });

  it.each(Object.keys(BY_ITEM))("%s is on right-click, for one photo and for several", async (name) => {
    await start();
    fireEvent.contextMenu(cell(1));
    expect(within(document.querySelector(".popover.context") as HTMLElement).getByRole("button", { name: BY_ITEM[name] })).toBeInTheDocument();
    fireEvent.keyDown(window, { key: "Escape" });
    fireEvent.click(cell(1));
    fireEvent.click(cell(2), { ctrlKey: true });
    expect(screen.queryByRole("region", { name: "Selection" })).toBeNull();
    fireEvent.contextMenu(cell(2));
    const menu = document.querySelector(".popover.context") as HTMLElement;
    expect(menu).toHaveTextContent("2 photos");
    for (const b of [BY_ITEM[name], /^Edit/, /^Compare/, /^Underwater fix/, /^Add to album/, /^Delete marked/]) expect(within(menu).getByRole("button", { name: b })).toBeInTheDocument();
  });

  it("Ctrl+F still opens the filter window; Ctrl+I the Import tab, Ctrl+L Albums, Ctrl+U Utilities, Ctrl+H Photos (CC-073)", async () => {
    await start();
    act(() => void fireEvent.keyDown(window, { key: "I", ctrlKey: true, shiftKey: true }));
    await new Promise((r) => setTimeout(r, 30));
    expect(screen.queryByRole("dialog", { name: "Import" })).toBeNull();
    act(() => void fireEvent.keyDown(window, { key: "i", ctrlKey: true }));
    expect(await screen.findByRole("dialog", { name: "Import" })).toBeInTheDocument();
    expect(tab("Import")).toHaveAttribute("aria-current", "page");
    act(() => void fireEvent.keyDown(window, { key: "h", ctrlKey: true }));
    await waitFor(() => expect(tab("Photos")).toHaveAttribute("aria-current", "page"));
    act(() => void fireEvent.keyDown(window, { key: "l", ctrlKey: true }));
    await waitFor(() => expect(tab("Albums")).toHaveAttribute("aria-current", "page"));
    act(() => void fireEvent.keyDown(window, { key: "u", ctrlKey: true }));
    await waitFor(() => expect(tab("Utilities")).toHaveAttribute("aria-current", "page"));
    fireEvent.click(tab("Photos"));
    key("f", true);
    expect(await screen.findByRole("dialog", { name: /Filter/ })).toBeInTheDocument();
  });

  it("every command another window sends has a home, and the Help pages' buttons use them", async () => {
    await start();
    send("file.import");
    expect(await screen.findByRole("dialog", { name: "Import" })).toBeInTheDocument();
    send("view.grid");
    expect(screen.queryByRole("dialog", { name: "Import" })).toBeNull();
    send("albums.editor");
    expect(await screen.findByRole("region", { name: "Albums" })).toBeInTheDocument();
    expect(tab("Albums")).toHaveAttribute("aria-current", "page");
    send("file.migrate");
    expect(await screen.findByRole("dialog", { name: "Move over from PyPhotoOrganizer 2.x" })).toBeInTheDocument();
    expect(tab("Import")).toHaveAttribute("aria-current", "page");
    for (const home of Object.values(COMMAND_HOMES)) expect(home).not.toMatch(/›.*menu|\bmenu\b/i);
  });
});
