/** Findings of the third walkthrough (2026-12-19), one test each: F4, F6, F8, F9, F10, F11, F12; and the lost Rotate. */
import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { readFileSync } from "node:fs";
import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { App } from "../App";
import { DatePicker, type DatePrecision } from "../components/DatePicker";
import { groupSectionsFor, sectionsFor } from "../api/filters";
import { keyGroupsFor } from "../help/keys";
import { MapStorage } from "../map/MapStorage";
import { NoticeArea, NoticeProvider, useNotices } from "../state/notices";
import { detail, fakeEngine, photo, type FakeEngine } from "../test/fakeEngine";
import { keepChoice } from "../state/choices";
import { THEME_KEY } from "../theme/useTheme";
import { PhotoWindow } from "../viewer/PhotoWindow";

let engine: FakeEngine;
beforeEach(() => {
  engine = fakeEngine(9);
});
afterEach(() => {
  engine.restore();
  localStorage.clear();
  delete document.documentElement.dataset.theme;
});

const key = (k: string, extra: object = {}) => act(() => void fireEvent.keyDown(document.activeElement ?? document.body, { key: k, bubbles: true, ...extra }));
const otherWindow = (topics: string[]) =>
  act(() => void window.dispatchEvent(new StorageEvent("storage", { key: "pyphoto.changed", newValue: JSON.stringify({ n: String(Math.random()), topics }) })));

describe("F6: every open window shows the same", () => {
  it("a photo's own window shows a turn, stars, favourite and red X given in the main window, and follows the theme", async () => {
    let p = photo(1);
    engine.on("filters/get_photo", () => detail(p));
    keepChoice(THEME_KEY, "light");
    const { container } = render(<NoticeProvider><PhotoWindow photoId={1} /></NoticeProvider>);
    const before = (await screen.findByRole("img", { name: "IMG_1001.jpg" })).getAttribute("src");
    expect(document.documentElement.dataset.theme).toBe("light");
    p = photo(1, { rating: 4, favourite: true, red_x: true, thumbnail_version: 2 });
    otherWindow(["marks"]); // edits and marks are news of this kind
    expect(await screen.findByTitle("4 stars")).toBeInTheDocument();
    expect(screen.getByTitle("Favourite")).toBeInTheDocument();
    expect(screen.getByText("Marked to delete")).toBeInTheDocument();
    expect(container.querySelector(".red-x")).not.toBeNull();
    expect(screen.getByRole("img", { name: "IMG_1001.jpg" }).getAttribute("src")).not.toBe(before);
  });

  it("the main window reads its photos again for a star given in another window", async () => {
    render(<App />);
    await screen.findByRole("gridcell", { name: /IMG_1001/ });
    engine.on("filters/list_photos", () => ({ items: [photo(1, { rating: 3 })], next_cursor: "", total: 1 }));
    otherWindow(["marks"]);
    expect(await screen.findByRole("gridcell", { name: /IMG_1001.jpg, 3 stars/ })).toBeInTheDocument();
  });
});

describe("F8: tags switched off are hidden everywhere", () => {
  const off = (f: string) => f !== "tags";
  it("T does nothing; no Tag… on right-click, in the right panel, on the tool bar or in the search box", async () => {
    engine.on("settings/get_features", () => [{ feature: "tags", on: false }]);
    render(<App />);
    const cell = await screen.findByRole("gridcell", { name: /IMG_1001/ });
    fireEvent.click(cell);
    expect(await screen.findByPlaceholderText("Search photos, albums and folders")).toBeInTheDocument();
    key("t");
    expect(screen.queryByRole("dialog", { name: "Tag" })).toBeNull();
    fireEvent.contextMenu(cell);
    const menu = await screen.findByRole("menu");
    expect(within(menu).queryByRole("button", { name: /Tag/ })).toBeNull();
    expect(within(menu).getByRole("button", { name: /Rotate/ })).toBeInTheDocument();
    const panel = await screen.findByRole("complementary", { name: "Details" });
    await within(panel).findByText("Albums");
    expect(within(panel).queryByText("Tags")).toBeNull();
    expect(within(screen.getByRole("toolbar", { name: "Tool bar" })).queryByText("Tags")).toBeNull();
  });

  it("nor among the filters, the groups and the keys", () => {
    expect(sectionsFor(off).flatMap((s) => s.kinds)).not.toContain("tag");
    expect(sectionsFor(() => true).flatMap((s) => s.kinds)).toContain("tag");
    expect(groupSectionsFor(off).flatMap((s) => s.levels)).not.toContain("tag");
    expect(keyGroupsFor(off).flatMap((g) => g.items).some((i) => i.id === "tag")).toBe(false);
  });
});

it("F10: Map storage offers no area to add while this computer can't download one, and says why", async () => {
  engine.on("places/get_map_data", () => ({ world_map: true, place_names: true, map_labels: true, can_add_areas: false }));
  engine.on("places/list_map_areas", () => ({ items: [], next_cursor: "", total: 0 }));
  render(<NoticeProvider><MapStorage visible={null} onClose={() => undefined} /></NoticeProvider>);
  expect(await screen.findByText(/Areas can't be downloaded here yet/)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /Add an area/ })).toBeNull();
});

it("F11: the date box opens with its date selected, so typing replaces it", () => {
  function Box() {
    const [v, setV] = useState<{ value: string; p: DatePrecision }>({ value: "2012-06-08", p: "day" });
    return <DatePicker value={v.value} precision={v.p} autoFocus onChange={(value, p) => setV({ value, p })} />;
  }
  render(<Box />);
  const box = screen.getByRole<HTMLInputElement>("textbox", { name: "The date" });
  expect([box.selectionStart, box.selectionEnd]).toEqual([0, 10]);
  fireEvent.change(box, { target: { value: "2" } }); // typing on is not selected again
  expect(box.selectionStart).toBe(box.selectionEnd);
});

it("F12: Ctrl+A selects no words on the page, only in a text box; the key itself still arrives", async () => {
  render(<App />);
  const cell = await screen.findByRole("gridcell", { name: /IMG_1001/ });
  const selects = () => !document.body.dispatchEvent(new Event("selectstart", { bubbles: true, cancelable: true }));
  fireEvent.keyDown(cell, { key: "a", ctrlKey: true });
  expect(selects()).toBe(true); // stopped
  await act(() => new Promise((r) => setTimeout(r, 5)));
  expect(selects()).toBe(false); // the mouse still selects words to copy
  fireEvent.keyDown(screen.getByRole("textbox", { name: /Search photos/ }), { key: "a", ctrlKey: true });
  expect(selects()).toBe(false);
  expect(await screen.findByText("9 photos chosen")).toBeInTheDocument();
});

describe("what only the style sheets do", () => {
  const css = (f: string) => readFileSync(`src/${f}`, "utf8");
  it("F1: the import table becomes blocks in a narrow place, and never runs out of its box unreachable", () => {
    expect(css("import/import.css")).toMatch(/\.iw-sources-fit \{[^}]*container-type: inline-size;[^}]*overflow-x: auto/);
    expect(css("import/import.css")).toMatch(/@container \(max-width: 760px\)[\s\S]*?td\[data-label\]::before \{ content: attr\(data-label\)/);
  });
  it("a title under its photo has a strip of its own: the picture ends above it", () => {
    expect(css("styles.css")).toMatch(/\.cell\.titled > img,[^{]*\{ height: calc\(100% - 25px\)/);
  });
  it("F4: while cropping, the photo keeps clear of Previous and Next (16 px in, 34 px wide)", () => {
    const pad = /\.ed-stage\.cropping \{ padding-left: (\d+)px; padding-right: (\d+)px/.exec(css("edit/edit.css"))!;
    expect(Math.min(Number(pad[1]), Number(pad[2]))).toBeGreaterThan(16 + 34);
  });
});

it("F9: one Undo after making an album in the Add window takes the album away, photos and all", async () => {
  engine.on("albums/list_albums", () => ({ items: [], next_cursor: "", total: 0 }));
  engine.on("albums/list_recent_albums", () => ({ items: [], next_cursor: "", total: 0 }));
  engine.on("albums/create_album", (p) => ({ album_id: 77, name: (p.album as { name: string }).name, path: ["Picnic"], membership: "hand_picked" }));
  engine.on("albums/add_to_album", () => ({ changed: 1, failed: [] }));
  engine.on("albums/undo_album_change", () => ({ entry_id: 1, words: "" }));
  render(<App />);
  fireEvent.click(await screen.findByRole("gridcell", { name: /IMG_1001/ }));
  await key("a");
  const add = await screen.findByRole("dialog", { name: /to an album/ });
  fireEvent.click(within(add).getByRole("button", { name: /New album/ }));
  fireEvent.change(await screen.findByPlaceholderText("Name this album"), { target: { value: "Picnic" } });
  fireEvent.keyDown(screen.getByPlaceholderText("Name this album"), { key: "Enter" });
  expect((await screen.findAllByText(/Made the album Picnic/)).length).toBeGreaterThan(0);
  (document.activeElement as HTMLElement | null)?.blur();
  await key("z", { ctrlKey: true });
  expect((await screen.findAllByText(/Undone: Made the album Picnic/)).length).toBeGreaterThan(0);
  expect(engine.callsTo("albums/undo_album_change")).toEqual([{ album_id: 77 }]);
  expect(engine.callsTo("albums/remove_from_album")).toEqual([]);
});

it("a message never lies over a button: it goes up until it is clear, so the next press of Rotate counts", async () => {
  function Say() {
    const { notify } = useNotices();
    return <button onClick={() => notify("Could not turn it", "error")}>Rotate</button>;
  }
  render(<NoticeProvider><Say /><NoticeArea /></NoticeProvider>);
  const button = screen.getByRole("button", { name: "Rotate" });
  // the messages at 950–980 of a 1000 px window; the buttons from 940 down
  const rect = HTMLElement.prototype.getBoundingClientRect;
  HTMLElement.prototype.getBoundingClientRect = function () {
    return this.classList.contains("notices") ? new DOMRect(400, 950, 300, 30) : new DOMRect(0, 0, 0, 0);
  };
  const doc = document as unknown as { elementsFromPoint?: (x: number, y: number) => Element[] };
  const had = doc.elementsFromPoint;
  doc.elementsFromPoint = (_x, y) => (y >= 940 ? [button, document.body] : [document.body]);
  try {
    fireEvent.click(button);
    await screen.findByText("Could not turn it");
    const up = parseInt(document.querySelector<HTMLElement>(".notices")!.style.marginBottom, 10);
    expect(980 - up).toBeLessThan(940);
    expect(up).toBeLessThan(60); // and no higher than it must
  } finally {
    HTMLElement.prototype.getBoundingClientRect = rect;
    doc.elementsFromPoint = had;
  }
});
