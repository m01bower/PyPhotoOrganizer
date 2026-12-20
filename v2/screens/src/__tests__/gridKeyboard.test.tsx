/**
 * The keyboard stays with the photos, and Ctrl+A means every photo.
 * - After Enter was used once, a click on any photo put the cursor in its Title as soon as the details had loaded
 *   (the request stayed set), and the next letter key was typed into the title.
 * - Ctrl+A chose only the photos the grid had loaded; closed and not yet loaded groups were left out.
 */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { App } from "../App";
import { detail, fakeEngine, photo, type FakeEngine } from "../test/fakeEngine";

let engine: FakeEngine;
beforeEach(() => {
  localStorage.clear();
  engine = fakeEngine(6);
});
afterEach(() => engine.restore());

const cell = (id: number) => screen.getByRole("gridcell", { name: new RegExp(`IMG_${1000 + id}`) });
const details = () => screen.getByRole("complementary", { name: "Details" });
const title = () => within(details()).findByRole("textbox", { name: "Title" });
const key = (k: string, mods: KeyboardEventInit = {}) =>
  act(() => {
    window.dispatchEvent(new KeyboardEvent("keydown", { key: k, bubbles: true, ...mods }));
  });
const settle = () => act(() => new Promise<void>((r) => setTimeout(r, 30)));

async function start() {
  render(<App />);
  await screen.findByRole("gridcell", { name: /IMG_1001/ });
}

describe("a click on a photo leaves the keyboard with the photos", () => {
  it("also after Enter has put the cursor in a Title before", async () => {
    await start();
    fireEvent.click(cell(1));
    await title();
    key("Enter");
    await waitFor(async () => expect(await title()).toHaveFocus());
    fireEvent.keyDown(await title(), { key: "Escape" });
    act(() => (document.activeElement as HTMLElement | null)?.blur());
    for (const id of [2, 3, 1, 4]) {
      fireEvent.click(cell(id));
      const box = await title();
      await settle();
      expect(box).not.toHaveFocus();
    }
  });

  it("also when Enter was pressed for a photo whose details were still loading", async () => {
    let answer: (() => void) | null = null;
    engine.on("filters/get_photo", (p) => {
      const d = detail(photo(p.photo_id as number));
      return p.photo_id === 1 ? (new Promise((r) => (answer = () => r(d))) as never) : d;
    });
    await start();
    fireEvent.click(cell(1));
    key("Enter");
    fireEvent.click(cell(2));
    await title();
    act(() => answer?.());
    await settle();
    expect(await title()).not.toHaveFocus();
  });

  it("D asked for one photo does not open the date choice of the next", async () => {
    await start();
    fireEvent.click(cell(1));
    await title();
    key("d");
    await waitFor(() => expect(document.querySelector(".date-correct")).not.toBeNull());
    fireEvent.click(cell(2));
    await title();
    await settle();
    expect(document.querySelector(".date-correct")).toBeNull();
  });

  it("a title being typed is kept on its own photo", async () => {
    await start();
    fireEvent.click(cell(1));
    const box = await title();
    act(() => box.focus());
    fireEvent.change(box, { target: { value: "Harbour" } });
    fireEvent.click(cell(2));
    await waitFor(() => expect(engine.callsTo("ratings/set_photo_text")).toHaveLength(1));
    expect(engine.callsTo("ratings/set_photo_text")[0]).toMatchObject({ photo_ids: [1], title: "Harbour" });
    expect(await title()).not.toHaveValue("Harbour");
  });
});

describe("Ctrl+A", () => {
  it("chooses every photo of the view, a page at a time, also those in groups not loaded", async () => {
    // 2,500 photos in two closed days: the grid has loaded none of them
    const all = Array.from({ length: 2500 }, (_, i) => photo(i + 1));
    engine.on("filters/list_viewer_tabs", () => ({
      items: [{ tab_id: 1, title: "All photos", node_ref: null, filter: null, group_by: ["day"], sort: [], selection: [], scroll_anchor: null, pinned: false, position: 0 }],
      next_cursor: "",
    }));
    engine.on("filters/list_photo_groups", () => ({
      groups: { items: [{ keys: ["2020-01-01"], label: "1 January 2020", level: 1, count: 1200 }, { keys: ["2020-01-02"], label: "2 January 2020", level: 1, count: 1300 }], next_cursor: "", total: 2 },
      photo_count: 2500,
    }));
    engine.on("filters/list_photos", (p) => {
      const from = Number(p.cursor ?? 0);
      const size = Number(p.page_size ?? 100);
      const of = p.group_keys ? all.slice(0, 60) : all;
      return { items: of.slice(from, from + size), next_cursor: from + size < of.length ? String(from + size) : "", total: of.length };
    });
    localStorage.setItem("pyphoto.groupsOpen.photos", "collapsed");
    render(<App />);
    await screen.findByRole("checkbox", { name: "Select every photo in 1 January 2020" });
    key("a", { ctrlKey: true });
    expect(await screen.findByText(/^2,500 photos chosen$/)).toBeInTheDocument();
    for (const box of screen.getAllByRole("checkbox", { name: /January 2020/ })) expect(box).toBeChecked();
  });

  it("photos on more than 1,000 days load (their headings come in several pages)", async () => {
    engine.on("filters/list_viewer_tabs", () => ({
      items: [{ tab_id: 1, title: "All photos", node_ref: null, filter: null, group_by: ["day"], sort: [], selection: [], scroll_anchor: null, pinned: false, position: 0 }],
      next_cursor: "",
    }));
    const days = Array.from({ length: 1500 }, (_, i) => ({ keys: [`d${i}`], label: `Day ${i}`, level: 1, count: 1 }));
    engine.on("filters/list_photo_groups", (p) => {
      const from = Number(p.cursor ?? 0);
      return { groups: { items: days.slice(from, from + 1000), next_cursor: from + 1000 < days.length ? String(from + 1000) : "", total: days.length }, photo_count: days.length };
    });
    render(<App />);
    expect(await screen.findByText("Day 0")).toBeInTheDocument();
    expect(screen.queryByText("The photos could not be loaded.")).toBeNull();
    expect(engine.callsTo("filters/list_photo_groups").filter((p) => p.cursor === "1000").length).toBeGreaterThan(0);
  });
});
