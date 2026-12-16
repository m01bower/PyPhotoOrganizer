import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { App } from "./App";
import { DESKTOP_COMMANDS } from "./PhotoReview";
import { fakeEngine, type FakeEngine } from "./test/fakeEngine";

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

describe("the desktop menu bar", () => {
  it("lists every command the desktop menu sends", () => {
    const menu = readFileSync(resolve(__dirname, "../../desktop/src/menu.js"), "utf8");
    const sent = [...menu.matchAll(/\['[^']+', '([a-z]+\.[a-z-]+)'/g)].map((m) => m[1]);
    expect(sent.length).toBeGreaterThan(20);
    expect(sent.filter((c) => !(c in DESKTOP_COMMANDS))).toEqual([]);
  });

  it("each command names an item that exists in the page's own menus", async () => {
    render(<App />);
    await screen.findByRole("gridcell", { name: /IMG_1001/ });
    const missing: string[] = [];
    const byMenu = new Map<string, [string, string][]>();
    for (const [command, [menu, label]] of Object.entries(DESKTOP_COMMANDS)) {
      byMenu.set(menu, [...(byMenu.get(menu) ?? []), [command, label]]);
    }
    for (const [menu, wanted] of byMenu) {
      fireEvent.click(within(screen.getByRole("navigation", { name: "Menu bar" })).getByRole("button", { name: menu }));
      const items = [...screen.queryAllByRole("menuitem"), ...screen.queryAllByRole("menuitemcheckbox"), ...screen.queryAllByRole("menuitemradio")].map((el) => el.textContent ?? "");
      for (const [command, label] of wanted) {
        if (!items.some((t) => t.includes(label))) missing.push(`${command} → ${menu} › ${label}`);
      }
      fireEvent.click(within(screen.getByRole("navigation", { name: "Menu bar" })).getByRole("button", { name: menu }));
    }
    expect(missing).toEqual([]);
  });

  it("View › Photo grid closes the Import window and goes back to the grid", async () => {
    render(<App />);
    await screen.findByRole("gridcell", { name: /IMG_1001/ });
    send("file.import");
    expect(await screen.findByRole("dialog", { name: "Import" })).toBeInTheDocument();
    send("view.grid");
    expect(screen.queryByRole("dialog", { name: "Import" })).toBeNull();
    expect(screen.getByRole("gridcell", { name: /IMG_1001/ })).toBeInTheDocument();
  });

  it("an unbuilt item says so instead of doing nothing", async () => {
    render(<App />);
    await screen.findByRole("gridcell", { name: /IMG_1001/ });
    send("actions.needs-review");
    expect(await screen.findByText(/The Needs review window is not built in the screens yet/)).toBeInTheDocument();
  });

  it("Filter › Filter window… opens the filter window", async () => {
    render(<App />);
    await screen.findByRole("gridcell", { name: /IMG_1001/ });
    send("filter.window");
    const win = await screen.findByRole("dialog", { name: /Filter/ });
    expect(within(win).getAllByRole("button").length).toBeGreaterThan(0);
  });
});
