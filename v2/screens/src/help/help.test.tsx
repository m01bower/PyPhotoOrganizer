import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { KEYS } from "../components/Dialogs";
import { COMMAND_HOMES } from "../PhotoReview";
import { fakeEngine, type FakeEngine } from "../test/fakeEngine";
import { pageForWindow } from "./context";
import { PAGES, pageById } from "./pages";
import { searchHelp } from "./search";

/** A window as the screens draw it: a dialog with its name, and optionally its parts' nav. */
function dialog(name: string, inner = "", parent: Element = document.body): HTMLElement {
  const el = document.createElement("div");
  el.setAttribute("role", "dialog");
  el.setAttribute("aria-label", name);
  el.innerHTML = inner;
  parent.appendChild(el);
  return el;
}

const importNav = (part: string) =>
  `<nav><button class="iw-nav-item" aria-current="page"><span class="iw-nav-label">${part}</span></button><button class="iw-nav-item"><span class="iw-nav-label">Import history</span></button></nav>`;

describe("F1 finds the page for the window in front", () => {
  afterEach(() => {
    document.body.innerHTML = "";
  });

  it("is Photo Review's page when no window is open", () => {
    expect(pageForWindow()).toBe("photo-review");
  });

  it.each([
    ["Large photo view", "large-view"],
    ["Needs review", "needs-review"],
    ["Duplicates", "copies"],
    ["Similar photos", "copies"],
    ["Compare side by side", "compare"],
    ["Edit view", "editing"],
    ["Underwater fix", "editing"],
    ["Albums", "albums"],
    ["Add 3 photos to an album", "albums"],
    ["New album", "albums"],
    ["Export to a photo frame", "albums"],
    ["Filter", "finding"],
    ["Saved filters", "finding"],
    ["Map", "map"],
    ["Location review", "map"],
    ["Utilities", "utilities"],
    ["Delete marked photos", "deleting"],
    ["Delete vault", "deleting"],
    ["Trash", "deleting"],
    ["Settings › Owners", "owners"],
    ["Set owner", "owners"],
    ["Move over from PyPhotoOrganizer 2.x", "migration"],
    ["Export 4 photos", "export"],
    ["Checked-out photos in Lightroom in", "export"],
    ["Keyboard shortcuts", "keys"],
  ])("%s → %s", (name, page) => {
    dialog(name);
    expect(pageForWindow()).toBe(page);
    expect(pageById(page)).toBeDefined();
  });

  it.each([
    ["New import", "importing"],
    ["Importing", "import-running"],
    ["Paused", "import-running"],
    ["Waiting for approval", "import-waiting"],
    ["Import history", "import-history"],
  ])("the Import window's %s part → %s", (part, page) => {
    dialog("Import", importNav(part));
    expect(pageForWindow()).toBe(page);
  });

  it("the Settings window's pages", () => {
    const nav = (label: string) => `<nav><button class="st-nav-item">Appearance</button><button class="st-nav-item" aria-current="page">${label}</button></nav>`;
    dialog("Settings", nav("Archive and disks"));
    expect(pageForWindow()).toBe("archive-disks");
    document.body.innerHTML = "";
    dialog("Settings", nav("Appearance"));
    expect(pageForWindow()).toBe("settings");
  });

  it("a small dialog with no page gives way to the window under it; the newest window wins", () => {
    const imp = dialog("Import", importNav("New import"));
    dialog("Add a source", "", imp);
    expect(pageForWindow()).toBe("importing");
    dialog("Utilities");
    expect(pageForWindow()).toBe("utilities");
  });

  it("the window holding the focus comes first", () => {
    const edit = dialog("Edit view", "<button>Quick Fix</button>");
    dialog("Map");
    edit.querySelector("button")!.focus();
    expect(pageForWindow()).toBe("editing");
  });
});

describe("the pages", () => {
  it("every link, See also and button goes somewhere real", () => {
    for (const p of PAGES) {
      expect(p.text.trim().length, p.id).toBeGreaterThan(100);
      for (const id of p.related) expect(pageById(id), `${p.id} → ${id}`).toBeDefined();
      for (const m of p.text.matchAll(/\]\(#([^)]+)\)/g)) expect(pageById(m[1]), `${p.id} links to ${m[1]}`).toBeDefined();
      if (p.opens) expect(COMMAND_HOMES[p.opens.command], p.id).toBeDefined();
    }
  });

  it("names the places as they are now: no menus, so never a menu path such as Review › Edit or Import › Import…", () => {
    for (const p of PAGES) {
      expect(p.text, p.id).not.toMatch(/\b(File|Filter|View|Actions|Help|Albums|Import) ›/);
      expect(p.text, p.id).not.toMatch(/(?<!sidebar's )\*\*Review ›/);
      expect(p.text, p.id).not.toMatch(/\bmenu\b/i);
    }
  });

  it("the key list has the board's Review and compare keys, each one a real key of its window", () => {
    const words = KEYS.map(([k, w]) => `${k}: ${w}`);
    for (const line of ["A, X, D: Approve, reject", "K, X, O: Keep, Trash, keep only this", "L: Leave this group for later", "Enter: Accept the suggested fix", "Ctrl+Enter: Start the import"]) {
      expect(words.some((w) => w.startsWith(line))).toBe(true);
    }
  });

  it("the Keyboard shortcuts page is made from the ? window's key list", () => {
    const keys = pageById("keys")!.text;
    for (const [k, what] of KEYS) expect(keys).toContain(`\`${k}\`: ${what}`);
  });

  it("Copy or Move states the safety rules", () => {
    const text = pageById("copy-or-move")!.text;
    expect(text).toMatch(/read back and compared/);
    expect(text).toMatch(/Nothing is deleted until the whole import has finished/);
    expect(text).toMatch(/Companion files \(.xmp, .myb/);
  });
});

describe("search", () => {
  it("finds pages by title first, then by their words, with where the match is", () => {
    const hits = searchHelp("copy or move");
    expect(hits[0].page.id).toBe("copy-or-move");
    const myb = searchHelp("myb");
    expect(myb.map((h) => h.page.id)).toContain("importing");
    expect(myb.find((h) => h.page.id === "importing")!.snippet).toMatch(/myb/);
  });

  it("needs every word, and finds nothing for nonsense", () => {
    expect(searchHelp("backup disk").map((h) => h.page.id)).toContain("utilities");
    expect(searchHelp("zebra quantum")).toEqual([]);
    expect(searchHelp("   ")).toEqual([]);
  });
});

describe("Help in Photo Review", () => {
  let engine: FakeEngine;
  beforeEach(() => {
    localStorage.clear();
    engine = fakeEngine(3);
  });
  afterEach(() => {
    engine.restore();
    delete (window as unknown as { pyphotoDesktop?: unknown }).pyphotoDesktop;
  });

  async function start() {
    render(<App />);
    await screen.findByRole("gridcell", { name: /IMG_1001/ });
  }
  const key = (k: string) =>
    act(() => {
      window.dispatchEvent(new KeyboardEvent("keydown", { key: k, bubbles: true }));
    });
  // The top bar's ? opens Help; the rest is inside the Help window.
  const openHelp = () => fireEvent.click(within(screen.getByRole("navigation", { name: "Tools" })).getByRole("button", { name: "Help" }));
  const inHelp = (name: RegExp) => fireEvent.click(within(screen.getByRole("dialog", { name: "Help" })).getAllByRole("button", { name })[0]);

  it("About PyPhotoOrganizer is at the top: version, build date, places, licence, map credit, and Copy details (CC-102)", async () => {
    engine.on("storage/get_about", () => ({
      version: "3.0.0-rc.1", build_date: "2026-12-26", database: "/home/me/Photos-DB/library.pyphoto.db",
      disks: [{ name: "Windows-SSD", kind: "archive", location: "/media/me/Windows-SSD/PhotoVault", there: true },
              { name: "Backup", kind: "backup", location: null, there: false }],
      settings_folder: "/home/me/.config/PyPhotoOrganizer", log_folder: "/home/me/.config/PyPhotoOrganizer/logs",
      system: "Linux 6.17; Python 3.12.3",
    }));
    const written: string[] = [];
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText: async (t: string) => { written.push(t); } } });
    await start();
    openHelp();
    const help = screen.getByRole("dialog", { name: "Help" });
    const nav = within(help).getByRole("navigation", { name: "Help contents" });
    const first = nav.querySelector("button.hp-page-link");
    expect(first).toHaveTextContent("About PyPhotoOrganizer");
    fireEvent.click(first!);
    expect(within(help).getByRole("heading", { level: 1, name: "About PyPhotoOrganizer" })).toBeInTheDocument();
    expect(await within(help).findByText("3.0.0-rc.1")).toBeInTheDocument();
    expect(within(help).getByText("2026-12-26")).toBeInTheDocument();
    expect(within(help).getByText("/home/me/Photos-DB/library.pyphoto.db")).toBeInTheDocument();
    expect(within(help).getByText(/Archive disk “Windows-SSD”/)).toBeInTheDocument();
    expect(within(help).getByText(/© OpenStreetMap contributors · Protomaps/)).toBeInTheDocument();
    expect(within(help).getByText(/^Licence:/)).toBeInTheDocument();
    fireEvent.click(within(help).getByRole("button", { name: /Copy details/ }));
    await waitFor(() => expect(written).toHaveLength(1));
    expect(written[0]).toContain("PyPhotoOrganizer 3.0.0-rc.1");
    expect(written[0]).toContain("Library database: /home/me/Photos-DB/library.pyphoto.db");
    expect(written[0]).toContain("Backup folder “Backup”: this computer does not know where it is yet");
    expect(await screen.findByText(/Copied the details/)).toBeInTheDocument();
  });

  it("F1 on the grid opens Photo Review's page; Esc closes Help, and keys never reach the grid", async () => {
    await start();
    key("F1");
    const help = screen.getByRole("dialog", { name: "Help" });
    expect(within(help).getByRole("heading", { level: 1, name: "Photos: the main window" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("gridcell", { name: /IMG_1001/ }));
    key("d");
    expect(engine.callsTo("ratings/toggle_red_x")).toEqual([]);
    key("Escape");
    expect(screen.queryByRole("dialog", { name: "Help" })).toBeNull();
  });

  it("F1 in the Import window opens the Importing page, and its button goes back to the window", async () => {
    await start();
    act(() => {
      window.dispatchEvent(new CustomEvent("pyphoto:menu", { detail: "file.import" }));
    });
    await screen.findByRole("dialog", { name: "Import" });
    key("F1");
    const help = screen.getByRole("dialog", { name: "Help" });
    expect(within(help).getByRole("heading", { level: 1, name: "Importing" })).toBeInTheDocument();
    fireEvent.click(within(help).getAllByRole("button", { name: "Copy or Move: your originals" })[0]);
    expect(within(help).getByRole("heading", { level: 1, name: "Copy or Move: your originals" })).toBeInTheDocument();
    fireEvent.click(within(help).getByRole("button", { name: /Open the Import window/ }));
    expect(screen.queryByRole("dialog", { name: "Help" })).toBeNull();
    expect(screen.getByRole("dialog", { name: "Import" })).toBeInTheDocument();
  });

  it.each([
    ["actions.needs-review", "Needs review", "Needs review and dates"],
    ["actions.duplicates", "Duplicates", "Copies, duplicates and similar shots"],
    ["file.delete-vault", "Trash", "Deleting: Trash and the delete vault"],
  ])("F1 in the window %s opens its page", async (command, name, title) => {
    await start();
    act(() => {
      window.dispatchEvent(new CustomEvent("pyphoto:menu", { detail: command }));
    });
    await screen.findByRole("dialog", { name });
    key("F1");
    expect(within(screen.getByRole("dialog", { name: "Help" })).getByRole("heading", { level: 1, name: title })).toBeInTheDocument();
  });

  it("the top bar's ? opens the start page; search opens a page with Enter", async () => {
    await start();
    openHelp();
    const help = screen.getByRole("dialog", { name: "Help" });
    expect(within(help).getByRole("heading", { name: "How can we help?" })).toBeInTheDocument();
    // a new user lands on Getting started open, its pages listed
    expect(within(help).getByRole("button", { name: "Getting started", expanded: true })).toBeInTheDocument();
    expect(within(help).getByRole("button", { name: "Importing", expanded: false })).toBeInTheDocument();
    const box = within(help).getByRole("searchbox", { name: "Search help" });
    fireEvent.change(box, { target: { value: "delete vault" } });
    const results = within(help).getByRole("list", { name: "Search results" });
    expect(within(results).getAllByRole("button").length).toBeGreaterThan(0);
    act(() => {
      box.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
    });
    expect(within(help).getByRole("heading", { level: 1 })).not.toHaveTextContent("How can we help?");
  });

  it("Copy or Move is in Help's contents, and Keyboard shortcuts is one click away", async () => {
    await start();
    openHelp();
    inHelp(/^Importing/);
    inHelp(/^Copy or Move/);
    const help = screen.getByRole("dialog", { name: "Help" });
    expect(within(help).getByRole("heading", { level: 1, name: "Copy or Move: your originals" })).toBeInTheDocument();
    fireEvent.click(within(help).getByRole("button", { name: /Keyboard shortcuts/ }));
    expect(within(help).getByRole("heading", { level: 1, name: "Keyboard shortcuts" })).toBeInTheDocument();
  });

  it("Help's Show log folder asks the desktop app to open it", async () => {
    const showLogFolder = vi.fn(() => Promise.resolve());
    (window as unknown as { pyphotoDesktop: unknown }).pyphotoDesktop = { showLogFolder };
    await start();
    openHelp();
    inHelp(/Show log folder/);
    expect(showLogFolder).toHaveBeenCalledTimes(1);
  });

  it("in a browser, Show log folder explains where the messages are", async () => {
    await start();
    openHelp();
    inHelp(/Show log folder/);
    expect(await screen.findByText(/The log folder opens from the desktop app/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Where things are kept" }));
    expect(within(screen.getByRole("dialog", { name: "Help" })).getByRole("heading", { level: 1, name: "Where things are kept" })).toBeInTheDocument();
  });
});
