/**
 * The sidebar's width and hiding: a draggable divider between the sidebar and the main area
 * (kept between sessions, double-click for the usual width), Ctrl+B and the toolbar button to
 * hide and show it (kept too), and the screens beside the sidebar following its width.
 */
import { readFileSync, readdirSync } from "node:fs";
import { join, resolve } from "node:path";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { App } from "../App";
import { SIDE_DEFAULT, SIDE_MAX, SIDE_MIN } from "../components/useSidebarLayout";
import { CHANGEABLE, KEY_GROUPS } from "../help/keys";
import { aliases, passOn } from "../settings/keyBindings";
import { NoticeProvider } from "../state/notices";
import { SettingsWindow } from "../settings/SettingsWindow";
import { fakeEngine, type FakeEngine } from "../test/fakeEngine";

let engine: FakeEngine;
beforeEach(() => {
  localStorage.clear();
  engine = fakeEngine(3);
});
afterEach(() => engine.restore());

async function start() {
  const r = render(<App />);
  await screen.findByRole("gridcell", { name: /IMG_1001/ });
  return r;
}
const app = () => document.querySelector(".app") as HTMLElement;
const width = () => app().style.getPropertyValue("--side-w");
const divider = () => screen.getByRole("separator", { name: "Sidebar width" });
const sidebar = () => screen.queryByRole("navigation", { name: "Sidebar" });
const kept = () => JSON.parse(localStorage.getItem("pyphoto.sidebar") ?? "{}");
const ctrlB = (target: Element | Window = window) => fireEvent.keyDown(target, { key: "b", ctrlKey: true });

function drag(from: number, to: number) {
  fireEvent.mouseDown(divider(), { button: 0, clientX: from });
  fireEvent.mouseMove(window, { clientX: to });
  fireEvent.mouseUp(window, { clientX: to });
}

describe("the sidebar divider", () => {
  it("drags wider and narrower, stops at its limits and is kept", async () => {
    await start();
    expect(width()).toBe(`${SIDE_DEFAULT}px`);
    drag(248, 348);
    expect(width()).toBe(`${SIDE_DEFAULT + 100}px`);
    expect(divider()).toHaveAttribute("aria-valuenow", String(SIDE_DEFAULT + 100));
    expect(kept().width).toBe(SIDE_DEFAULT + 100);
    drag(348, 2000);
    expect(width()).toBe(`${SIDE_MAX}px`);
    drag(480, 0);
    expect(width()).toBe(`${SIDE_MIN}px`);
  });

  it("moves with the arrow keys", async () => {
    await start();
    fireEvent.keyDown(divider(), { key: "ArrowRight" });
    expect(width()).toBe(`${SIDE_DEFAULT + 16}px`);
    fireEvent.keyDown(divider(), { key: "Home" });
    expect(width()).toBe(`${SIDE_MIN}px`);
  });

  it("double-click puts the usual width back", async () => {
    await start();
    drag(248, 400);
    fireEvent.doubleClick(divider());
    expect(width()).toBe(`${SIDE_DEFAULT}px`);
    expect(kept().width).toBe(SIDE_DEFAULT);
  });

  it("keeps the width between sessions", async () => {
    const r = await start();
    drag(248, 320);
    r.unmount();
    await start();
    expect(width()).toBe("320px");
  });

  it("a kept width out of range comes back inside it", async () => {
    localStorage.setItem("pyphoto.sidebar", JSON.stringify({ width: 9000, shown: true }));
    await start();
    expect(width()).toBe(`${SIDE_MAX}px`);
  });

  it("long names are cut with the whole name as a tooltip", async () => {
    engine.on("filters/list_tree_nodes", () => ({
      items: [{ node_ref: "library:all", label: "A very long library name that will not fit", count: 3, has_children: false }],
      next_cursor: "",
      total: 1,
    }));
    await start();
    const text = (await within(sidebar()!).findAllByText("A very long library name that will not fit"))[0];
    expect(text).toHaveClass("node-text");
    expect(text).toHaveAttribute("title", "A very long library name that will not fit");
  });
});

describe("hiding the sidebar", () => {
  it("Ctrl+B hides and shows it, and the toolbar button too; the divider goes with it", async () => {
    await start();
    ctrlB();
    expect(sidebar()).toBeNull();
    expect(screen.queryByRole("separator", { name: "Sidebar width" })).toBeNull();
    expect(app()).toHaveClass("no-sidebar");
    ctrlB();
    expect(sidebar()).not.toBeNull();
    const button = screen.getByRole("button", { name: "Show or hide the sidebar" });
    fireEvent.click(button);
    expect(sidebar()).toBeNull();
    expect(button).toHaveAttribute("aria-pressed", "false");
    fireEvent.click(button);
    expect(sidebar()).not.toBeNull();
  });

  it("Ctrl+B in a text box is left to the text box", async () => {
    await start();
    const box = document.querySelector("input") as HTMLInputElement;
    ctrlB(box);
    expect(sidebar()).not.toBeNull();
  });

  it("stays hidden in the next session, at the same width when shown", async () => {
    const r = await start();
    drag(248, 300);
    ctrlB();
    expect(kept()).toEqual({ width: 300, shown: false });
    r.unmount();
    await start();
    expect(sidebar()).toBeNull();
    ctrlB();
    await waitFor(() => expect(sidebar()).not.toBeNull());
    expect(width()).toBe("300px");
  });
});

describe("the Ctrl+B key", () => {
  it("is listed in Settings › Keys and no other action has it", async () => {
    const item = CHANGEABLE.find((i) => i.id === "sidebar")!;
    expect(item).toMatchObject({ keys: "Ctrl+B", std: "Ctrl+B", words: "Show or hide the sidebar" });
    const all = KEY_GROUPS.flatMap((g) => g.items);
    expect(all.filter((i) => /\bCtrl\+B\b/i.test(i.keys))).toHaveLength(1);
    const stds = CHANGEABLE.map((i) => i.std!.toLowerCase());
    expect(new Set(stds).size).toBe(stds.length);

    engine.on("settings/get_key_bindings", () => ({}));
    render(
      <NoticeProvider>
        <SettingsWindow page="keys" onPage={() => undefined} theme={{ choice: "dark", setChoice: () => undefined }} onClose={() => undefined} />
      </NoticeProvider>,
    );
    expect(await screen.findByText("Show or hide the sidebar")).toBeInTheDocument();
  });

  it("a changed key arrives as Ctrl+B", async () => {
    await start();
    const pairs = aliases({ sidebar: "Ctrl+J" });
    const onKey = (e: KeyboardEvent) => void passOn(e, pairs);
    window.addEventListener("keydown", onKey, true);
    act(() => {
      document.body.dispatchEvent(new KeyboardEvent("keydown", { key: "j", ctrlKey: true, bubbles: true, cancelable: true }));
    });
    window.removeEventListener("keydown", onKey, true);
    expect(sidebar()).toBeNull();
  });
});

describe("screens beside the sidebar", () => {
  it("take the sidebar's width from --side-w, never a fixed column", () => {
    const src = resolve(__dirname, "..");
    const css = (dir: string): string[] =>
      readdirSync(dir, { withFileTypes: true }).flatMap((d) =>
        d.isDirectory() ? css(join(dir, d.name)) : d.name.endsWith(".css") ? [readFileSync(join(dir, d.name), "utf8")] : [],
      );
    const all = css(src).join("\n");
    // Photo Review's grid: the sidebar column is the kept width
    expect(all).toMatch(/\.app \{[^}]*grid-template-columns: var\(--side-w, 248px\)/);
    expect(all).not.toMatch(/grid-template-columns: 248px/);
    // Needs review and Duplicates sit in that grid, beside the sidebar, so they follow it
    expect(all).toMatch(/\.rv-pane \{[^}]*grid-column: centre-start \/ details-end/);
    // nothing else places itself beside the sidebar by a fixed left offset
    expect(all).not.toMatch(/left: 248px/);
  });
});
