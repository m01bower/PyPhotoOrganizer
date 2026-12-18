/**
 * Settings, Help and the keys window over every place (operator, 2026-12-17: "When in Albums, if I
 * press the Settings button it does nothing. Same within Utilities"; Settings opened under the
 * place). The layers are named once in styles.css; the window in front is worked out from the CSS
 * as written (test/stacking.ts).
 */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { App } from "../App";
import { fakeEngine, type FakeEngine } from "../test/fakeEngine";
import { front, layers, zRules } from "../test/stacking";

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
const ctrlComma = () =>
  act(() => {
    window.dispatchEvent(new KeyboardEvent("keydown", { key: ",", ctrlKey: true, bubbles: true }));
  });
const esc = () =>
  act(() => {
    window.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
  });
const places = () => screen.getByRole("navigation", { name: "Places" });
const tools = () => screen.getByRole("navigation", { name: "Tools" });
const tab = (name: string) => within(name === "Utilities" ? tools() : places()).getByRole("button", { name });
const gear = () => within(tools()).getByRole("button", { name: "Settings" });
const help = () => within(tools()).getByRole("button", { name: "Help" });
async function start() {
  render(<App />);
  await screen.findByRole("gridcell", { name: /IMG_1001/ });
}

/** Each place the top bar goes to, and the window that shows it (none for Photos: the grid). */
const PLACES: [string, () => Promise<HTMLElement | null>][] = [
  ["Photos", async () => null],
  ["Albums", () => screen.findByRole("region", { name: "Albums" })],
  ["Import", () => screen.findByRole("dialog", { name: "Import" })],
  ["Utilities", () => screen.findByRole("dialog", { name: "Utilities" })],
];

describe("the layers", () => {
  it("are named once in styles.css, and every window's z-index is one of them", () => {
    const z = layers();
    for (const name of ["--z-place", "--z-window", "--z-editor", "--z-large", "--z-dialog", "--z-top", "--z-over-top", "--z-notice", "--z-menu"]) {
      expect(z[name], name).toBeTypeOf("number");
    }
    // Settings, Help and the keys window are above every place and window, dialogs included
    const below = zRules().filter((r) => !/st-window|hp-window|kw-window|over-top|notices|compare-menu/.test(r.selector) && r.z >= 40);
    expect(below.length).toBeGreaterThan(10);
    for (const r of below) expect(r.z, r.selector).toBeLessThan(z["--z-top"]);
    for (const sel of [".st-window", ".hp-window", ".kw-window"]) expect(zRules().find((r) => r.selector === sel)?.z, sel).toBe(z["--z-top"]);
    // the Edit view (edit.css keeps its number) sits where --z-editor says
    expect(zRules().find((r) => r.selector === ".ed-view")?.z).toBe(z["--z-editor"]);
    expect(z["--z-over-top"]).toBeGreaterThan(z["--z-top"]);
  });
});

describe("Settings from every place", () => {
  for (const [name, shown] of PLACES) {
    it(`${name}: the gear shows Settings in front; closing it leaves ${name} as it was`, async () => {
      await start();
      fireEvent.click(tab(name));
      const place = await shown();
      fireEvent.click(gear());
      const win = await screen.findByRole("dialog", { name: "Settings" });
      expect(front()).toBe(win);
      fireEvent.click(within(win).getByRole("button", { name: "Close Settings" }));
      expect(screen.queryByRole("dialog", { name: "Settings" })).toBeNull();
      if (place) {
        expect(place).toBeInTheDocument();
        expect(front()).toBe(place);
      }
      expect(tab(name)).toHaveAttribute("aria-current", "page");
    });

    it(`${name}: Ctrl+, shows Settings in front, Esc closes it and ${name} stays`, async () => {
      await start();
      fireEvent.click(tab(name));
      const place = await shown();
      ctrlComma();
      const win = await screen.findByRole("dialog", { name: "Settings" });
      expect(front()).toBe(win);
      esc();
      await waitFor(() => expect(screen.queryByRole("dialog", { name: "Settings" })).toBeNull());
      if (place) expect(place).toBeInTheDocument();
    });

    it(`${name}: Help shows in front`, async () => {
      await start();
      fireEvent.click(tab(name));
      await shown();
      fireEvent.click(help());
      expect(front()).toBe(await screen.findByRole("dialog", { name: "Help" }));
    });
  }

  it("over the large view, a dialog (Trash) and Needs review: Ctrl+, or a link shows Settings in front", async () => {
    await start();
    fireEvent.click(screen.getByRole("gridcell", { name: /IMG_1001/ }));
    act(() => {
      window.dispatchEvent(new KeyboardEvent("keydown", { key: " ", bubbles: true }));
    });
    await screen.findByRole("dialog", { name: "Large photo view" });
    ctrlComma();
    expect(front()).toBe(await screen.findByRole("dialog", { name: "Settings" }));
    esc();
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Settings" })).toBeNull());
    expect(document.querySelector(".large-view")).not.toBeNull();
    esc();
    await waitFor(() => expect(document.querySelector(".large-view")).toBeNull());

    send("file.delete-vault");
    const trash = await screen.findByRole("dialog", { name: "Trash" });
    send("settings.disks"); // Trash's "Choose where deleted photos go" link
    expect(front()).toBe(await screen.findByRole("dialog", { name: "Settings" }));
    esc();
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Settings" })).toBeNull());
    expect(trash).toBeInTheDocument();
    fireEvent.click(within(trash).getByRole("button", { name: "Close" }));

    send("actions.needs-review");
    await screen.findByRole("dialog", { name: "Needs review" });
    ctrlComma();
    expect(front()).toBe(await screen.findByRole("dialog", { name: "Settings" }));
  });

  it("the keys window (?) shows in front", async () => {
    await start();
    fireEvent.click(tab("Albums"));
    await screen.findByRole("region", { name: "Albums" });
    send("view.grid");
    act(() => {
      window.dispatchEvent(new KeyboardEvent("keydown", { key: "?", bubbles: true }));
    });
    expect(front()).toBe(await screen.findByRole("dialog", { name: "Keyboard shortcuts" }));
  });
});

describe("windows opened from Settings", () => {
  it("People… opens over Settings; closing People comes back to Settings, then to Albums", async () => {
    await start();
    fireEvent.click(tab("Albums"));
    const albums = await screen.findByRole("region", { name: "Albums" });
    fireEvent.click(gear());
    const win = await screen.findByRole("dialog", { name: "Settings" });
    fireEvent.click(within(win).getByRole("button", { name: "People…" }));
    const people = await screen.findByRole("dialog", { name: /People/ });
    expect(front()).toBe(people.closest(".modal-back"));
    expect(within(people).getByRole("button", { name: /Back to Settings/ })).toBeInTheDocument();
    esc(); // Esc closes People only
    await waitFor(() => expect(screen.queryByRole("dialog", { name: /People/ })).toBeNull());
    expect(front()).toBe(screen.getByRole("dialog", { name: "Settings" }));
    esc();
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Settings" })).toBeNull());
    expect(front()).toBe(albums);
  });

  it("what Settings draws inside itself (pages, pickers, confirmations, menus) is inside its window", async () => {
    await start();
    fireEvent.click(gear());
    const win = await screen.findByRole("dialog", { name: "Settings" });
    fireEvent.click(within(win).getByRole("button", { name: "Archive and disks" }));
    await waitFor(() => expect(within(win).getByRole("button", { name: "Archive and disks" })).toHaveAttribute("aria-current", "page"));
    // nothing Settings opens is left outside it, under it
    for (const back of document.querySelectorAll(".modal-back, .popover")) expect(win.contains(back) || back.matches(".over-top")).toBe(true);
    expect(front()).toBe(win);
  });

  it("a link to another place (Change in Utilities…) closes Settings so the place shows", async () => {
    await start();
    fireEvent.click(gear());
    await screen.findByRole("dialog", { name: "Settings" });
    send("file.utilities");
    const ut = await screen.findByRole("dialog", { name: "Utilities" });
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Settings" })).toBeNull());
    expect(front()).toBe(ut);
  });

  it("Ctrl+, while Settings is open leaves its page as it is", async () => {
    await start();
    send("settings.disks");
    const win = await screen.findByRole("dialog", { name: "Settings" });
    ctrlComma();
    expect(within(win).getByRole("button", { name: "Archive and disks" })).toHaveAttribute("aria-current", "page");
  });
});
