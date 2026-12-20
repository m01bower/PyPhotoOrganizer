/**
 * Keys never act on the screen behind an open window. Ctrl+Z pressed with "Add to album" open took photos out of the
 * album behind it (an album went from 5 photos to 0), and every handler had its own list of windows to wait for.
 */
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import type { AlbumTarget } from "../api/types";
import { frontWindow, ownsUndo, windowOver } from "../state/keyScope";
import { fakeEngine, photo, type FakeEngine } from "../test/fakeEngine";

let engine: FakeEngine;
const TARGET: AlbumTarget = { album_id: 4, name: "Beach", parent_id: null, path: ["Beach"], depth: 0, membership: "hand_picked", is_folder_tree: false, is_protected: false, add_by: "photos", tags: [], reason: null };
beforeEach(() => {
  localStorage.clear();
  engine = fakeEngine(5);
  engine.on("albums/list_album_targets", () => [TARGET]);
  const all = { items: [1, 2, 3, 4, 5].map((i) => photo(i)), next_cursor: "", total: 5 };
  // the album holds none of them yet
  engine.on("filters/list_photos", (p) => (JSON.stringify(p).includes('"in_album"') ? { items: [], next_cursor: "", total: 0 } : all));
  engine.on("albums/add_to_album", (p) => ({ changed: (p.photo_ids as number[]).length, failed: [] }));
  engine.on("albums/remove_from_album", (p) => ({ changed: (p.photo_ids as number[]).length, failed: [] }));
  vi.stubGlobal("fetch", vi.fn(async () => new Response(new Blob(["img"], { type: "image/webp" }), { status: 200 })));
  URL.createObjectURL = vi.fn(() => "blob:pic");
  URL.revokeObjectURL = vi.fn();
});
afterEach(() => {
  engine.restore();
  vi.unstubAllGlobals();
  document.body.innerHTML = "";
});

const key = (k: string, extra: Partial<KeyboardEventInit> = {}) =>
  act(() => {
    document.body.dispatchEvent(new KeyboardEvent("keydown", { key: k, bubbles: true, cancelable: true, ...extra }));
  });
const settle = () => act(() => new Promise((r) => setTimeout(r, 40)));
const cell = (id: number) => screen.getByRole("gridcell", { name: new RegExp(`IMG_${1000 + id}`) });
async function start() {
  render(<App />);
  await screen.findByRole("gridcell", { name: /IMG_1001/ });
}
const CHANGES = ["ratings/toggle_red_x", "ratings/toggle_favourite", "ratings/set_rating", "albums/remove_from_album", "albums/undo_album_change", "ratings/undo_last_apply", "edits/add_edit"] as const;
const changes = () => CHANGES.reduce((n, fn) => n + engine.callsTo(fn).length, 0);

describe("the window in front has the keys", () => {
  it("Ctrl+Z with Add to album open changes nothing behind it and says so; closed, it undoes", async () => {
    await start();
    fireEvent.click(cell(1));
    key("a");
    let dialog = await screen.findByRole("dialog", { name: /to an album/ });
    fireEvent.click(await within(dialog).findByRole("button", { name: /^Beach/ }));
    fireEvent.click(document.querySelector(".al-pop-foot .btn.primary")!);
    await waitFor(() => expect(engine.callsTo("albums/add_to_album")).toHaveLength(1));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: /to an album/ })).toBeNull());
    const before = changes();
    key("a");
    dialog = await screen.findByRole("dialog", { name: /to an album/ });
    key("z", { ctrlKey: true });
    await settle();
    expect(changes()).toBe(before);
    expect(document.body.textContent).toMatch(/Nothing was undone/);
    key("Escape");
    await waitFor(() => expect(screen.queryByRole("dialog", { name: /to an album/ })).toBeNull());
    key("z", { ctrlKey: true });
    await waitFor(() => expect(changes()).toBeGreaterThan(before));
  });

  it.each([
    ["Settings", () => key(",", { ctrlKey: true }), /^Settings$/],
    ["Utilities", () => key("u", { ctrlKey: true }), /^Utilities$/],
    ["Filter", () => key("f", { ctrlKey: true }), /^Filter$/],
    ["Add to album", () => key("a"), /to an album/],
  ])("marks, stars and edits do nothing to the photos behind %s", async (_n, open, name) => {
    await start();
    fireEvent.click(cell(1));
    open();
    await screen.findByRole("dialog", { name });
    const before = changes();
    for (const k of ["x", "f", "3", "q", "r", "Delete"]) key(k);
    key("z", { ctrlKey: true });
    await settle();
    expect(changes()).toBe(before);
  });
});

describe("keyScope", () => {
  const put = (html: string) => {
    document.body.innerHTML = html;
  };
  it("knows which window lies over which", () => {
    put('<div class="rv-pane"></div><div class="large-view"></div><div class="modal-back" id="m"></div>');
    expect(windowOver(".rv-pane")).toBe(true);
    expect(windowOver(".large-view")).toBe(true);
    expect(windowOver(document.getElementById("m"))).toBe(false);
    expect(windowOver(null)).toBe(true);
    expect(frontWindow()?.id).toBe("m");
  });
  it("gives Ctrl+Z to the underwater fix, not to the app's history", () => {
    put('<div class="ed-view uw-view"></div>');
    expect(ownsUndo()).toBe(true);
    put('<div class="uw-view"></div><div class="modal-back"></div>');
    expect(ownsUndo()).toBe(false);
  });
  it("lists every window of the app", () => {
    const src = join(__dirname, "..");
    const files = (d: string): string[] =>
      readdirSync(d).flatMap((f) => {
        const p = join(d, f);
        return statSync(p).isDirectory() ? files(p) : f.endsWith(".tsx") && !f.includes(".test.") ? [p] : [];
      });
    const scope = readFileSync(join(src, "state/keyScope.ts"), "utf8");
    const missing = files(src).flatMap((f) =>
      [...readFileSync(f, "utf8").matchAll(/className=(?:"|\{`)([\w -]+)[^>]*role="dialog"/g)]
        .map((m) => m[1].trim().split(" "))
        // .modal, .al-pop: the box inside a listed back; Import and Utilities are places (gridCovered)
        .filter((c) => !["modal", "al-pop"].includes(c[0]) && !c.some((x) => new RegExp(`\\.${x}(?![\\w-])`).test(scope)))
        .map((c) => `${f.slice(src.length + 1)}: ${c.join(" ")}`),
    );
    expect(missing).toEqual([]);
  });
});
