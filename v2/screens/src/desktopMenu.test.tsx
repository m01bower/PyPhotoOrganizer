import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { App } from "./App";
import { MENU_COMMANDS } from "./PhotoReview";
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

describe("one menu bar (D-41)", () => {
  it("the desktop window has no menu of its own", () => {
    const main = readFileSync(resolve(__dirname, "../../desktop/src/main.js"), "utf8");
    expect(main).toMatch(/setApplicationMenu\(process\.platform === 'darwin' \? Menu\.buildFromTemplate\(macAppMenu\(\)\) : null\)/);
    expect(main).toMatch(/autoHideMenuBar: true/);
  });

  it("the page's menu bar has the five menus", async () => {
    render(<App />);
    await screen.findByRole("gridcell", { name: /IMG_1001/ });
    const bar = screen.getByRole("navigation", { name: "Menu bar" });
    expect(within(bar).getAllByRole("button").map((b) => b.textContent)).toEqual(["Import", "Review", "Albums", "Settings", "Help"]);
  });

  it("every menu command names an item that exists in the page's menus", async () => {
    render(<App />);
    await screen.findByRole("gridcell", { name: /IMG_1001/ });
    const missing: string[] = [];
    for (const [command, [menu, label]] of Object.entries(MENU_COMMANDS)) {
      const bar = screen.getByRole("navigation", { name: "Menu bar" });
      fireEvent.click(within(bar).getByRole("button", { name: menu }));
      const items = screen.queryAllByRole("menuitem").map((el) => el.textContent ?? "");
      if (!items.some((t) => t.includes(label))) missing.push(`${command} → ${menu} › ${label}`);
      fireEvent.click(within(bar).getByRole("button", { name: menu }));
    }
    expect(missing).toEqual([]);
  });

  it("Review › Photo grid closes the Import window and goes back to the grid", async () => {
    render(<App />);
    await screen.findByRole("gridcell", { name: /IMG_1001/ });
    send("file.import");
    expect(await screen.findByRole("dialog", { name: "Import" })).toBeInTheDocument();
    send("view.grid");
    expect(screen.queryByRole("dialog", { name: "Import" })).toBeNull();
    expect(screen.getByRole("gridcell", { name: /IMG_1001/ })).toBeInTheDocument();
  });

  it("the Needs review and Filter window commands open their windows", async () => {
    render(<App />);
    await screen.findByRole("gridcell", { name: /IMG_1001/ });
    send("actions.needs-review");
    expect(await screen.findByRole("dialog", { name: "Needs review" })).toBeInTheDocument();
  });

  it("filter.window opens the filter window", async () => {
    render(<App />);
    await screen.findByRole("gridcell", { name: /IMG_1001/ });
    send("filter.window");
    const win = await screen.findByRole("dialog", { name: /Filter/ });
    expect(within(win).getAllByRole("button").length).toBeGreaterThan(0);
  });
});
