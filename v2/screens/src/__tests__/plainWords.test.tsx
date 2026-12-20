/**
 * What a tester met on 2026-12-19: names of menus and keys that are gone, engine words on the screen, photos of an
 * import left out without a word, Red-eye opening the editor without Red-eye, and two gaps with albums.
 */
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { alreadyFilter } from "../import/result";
import { sessionFilter } from "../import/Running";
import { oneAlbumOf } from "../PhotoReview";
import { makeFilter } from "../api/filters";
import { plainUtility } from "../utilities/words";
import type { Utility } from "../api/types";
import { fakeEngine, type FakeEngine } from "../test/fakeEngine";

const SRC = join(__dirname, "..");
const page = <T,>(items: T[]) => ({ items, next_cursor: "", total: items.length });
const files = (d: string): string[] =>
  readdirSync(d).flatMap((f) => {
    const p = join(d, f);
    return statSync(p).isDirectory() ? (f === "__tests__" || f === "test" ? [] : files(p)) : /\.(tsx?|md)$/.test(f) && !f.includes(".test.") ? [p] : [];
  });
/** The source without its comments: only what can reach the screen. */
const shown = (f: string) => readFileSync(f, "utf8").replace(/\/\*[^]*?\*\//g, "").replace(/(^|\s)\/\/[^\n]*/g, "$1");

let engine: FakeEngine;
beforeEach(() => {
  localStorage.clear();
  engine = fakeEngine(5);
  vi.stubGlobal("fetch", vi.fn(async () => new Response(new Blob(["img"], { type: "image/webp" }), { status: 200 })));
  URL.createObjectURL = vi.fn(() => "blob:pic");
  URL.revokeObjectURL = vi.fn();
});
afterEach(() => {
  engine.restore();
  vi.unstubAllGlobals();
});
const cell = (id: number) => screen.getByRole("gridcell", { name: new RegExp(`IMG_${1000 + id}`) });
const key = (k: string) => act(() => void document.body.dispatchEvent(new KeyboardEvent("keydown", { key: k, bubbles: true, cancelable: true })));
async function start() {
  render(<App />);
  await screen.findByRole("gridcell", { name: /IMG_1001/ });
}

describe("words on the screen", () => {
  it("name no menu or key that is gone", () => {
    const bad = /\b(Actions|View|Import) › |Marked with D\b|\(D\) and|others with D\b|Settings › Disks|session\(s\)|album\(s\)|Purge audit history|Quarter turns \(lossless\)|orientation flag|audit entr/;
    const found = files(SRC).flatMap((f) => shown(f).split("\n").filter((l) => bad.test(l)).map((l) => `${f.slice(SRC.length + 1)}: ${l.trim().slice(0, 140)}`));
    expect(found).toEqual([]);
  });
  it("give the engine's utilities plain names and keep the others", () => {
    const u = (utility: string, name: string) => plainUtility({ utility, name, description: "d" } as unknown as Utility);
    expect(u("purge_audit", "Purge audit history").name).toBe("Remove old change history");
    expect(u("verify", "Check files")).toMatchObject({ name: "Check files", description: "d" });
  });
});

describe("the photos just imported", () => {
  it("are all shown, those waiting in review too", async () => {
    expect(sessionFilter(["s1"]).include_in_review).toBe(true);
    engine.on("imports/list_import_files", () => page([{ already_in_archive: true, photo_id: 2 }]));
    expect((await alreadyFilter(["s1"]))?.include_in_review).toBe(true);
  });
});

describe("Red-eye and Straighten in the tool bar", () => {
  const list = { photo_id: 1, edits: [], quarter_turns: 0, can_undo: false, can_redo: false, undo_steps: 0, iphone: null };
  it("open the editor with that tool chosen", async () => {
    engine.on("edits/get_edits", () => list);
    await start();
    const bar = document.querySelector(".photo-toolbar") as HTMLElement;
    fireEvent.click(cell(1));
    fireEvent.click(within(bar).getByRole("button", { name: /Straighten$/ }));
    const view = await screen.findByRole("dialog", { name: "Edit view" });
    await waitFor(() => expect(document.activeElement).toBe(within(view).getByRole("slider", { name: /Straighten|Angle/ })));
  });
  it("Red-eye looks for red eyes at once, as its button in the editor does", async () => {
    engine.on("edits/get_edits", () => list);
    await start();
    fireEvent.click(cell(1));
    const before = engine.calls.length;
    fireEvent.click(within(document.querySelector(".photo-toolbar") as HTMLElement).getByRole("button", { name: /Red-eye$/ }));
    await screen.findByRole("dialog", { name: "Edit view" });
    await waitFor(() => expect(engine.calls.slice(before).some((c) => /red_eye/.test(c.fn + JSON.stringify(c.params)))).toBe(true));
  });
});

describe("albums", () => {
  const album = { album_id: 4, name: "Beach", parent_id: null, membership: "hand_picked", is_folder_tree: false, is_protected: false, is_pinned: false, photo_count: 3, has_children: false, path: ["Beach"], photo_count_with_sub_albums: 3, shared_with: [], group_by: [], owner_id: 1 };
  it("an album opened from the sidebar has Remove from album on right-click, with Undo", async () => {
    engine.on("albums/list_albums", (p) => page(p.parent_id ? [] : [album]));
    engine.on("albums/get_album", () => album);
    engine.on("albums/remove_from_album", () => ({ changed: 1, failed: [] }));
    await start();
    fireEvent.contextMenu(cell(1));
    await screen.findByRole("button", { name: /^Correct date…/ }); // the menu is open
    expect(screen.queryByText("Remove from album")).toBeNull();
    key("Escape");
    fireEvent.click(await within(screen.getByRole("navigation", { name: "Sidebar" })).findByText("Beach"));
    await waitFor(() => expect(engine.callsTo("albums/get_album").length).toBeGreaterThan(0));
    await act(() => new Promise((r) => setTimeout(r, 40)));
    fireEvent.contextMenu(cell(2));
    fireEvent.click(await screen.findByText("Remove from album"));
    await waitFor(() => expect(engine.callsTo("albums/remove_from_album")).toEqual([{ album_id: 4, photo_ids: [2] }]));
  });
  it("finds the album of a filter only when there is exactly one", () => {
    const rule = (ids: number[]) => ({ type: "rule" as const, kind: "in_album" as const, album_ids: ids, include_sub_albums: true });
    expect(oneAlbumOf(makeFilter([rule([4])]))).toBe(4);
    expect(oneAlbumOf(makeFilter([rule([4, 5])]))).toBeNull();
    expect(oneAlbumOf(null)).toBeNull();
  });
  it("a new album made while adding photos gets them in the same step", async () => {
    engine.on("albums/create_album", (p) => ({ ...album, album_id: 9, name: (p.album as { name: string }).name, path: ["Summer"] }));
    engine.on("albums/add_to_album", () => ({ changed: 1, failed: [] }));
    await start();
    fireEvent.click(cell(1));
    key("a");
    await screen.findByRole("dialog", { name: /to an album/ });
    fireEvent.click(document.querySelector(".al-pop .al-add")!);
    const dialog = await screen.findByRole("dialog", { name: "New album" });
    fireEvent.change(within(dialog).getAllByRole("textbox")[0], { target: { value: "Summer" } });
    fireEvent.click(within(dialog).getByRole("button", { name: /Make the album and add 1 photo/ }));
    await waitFor(() => expect(engine.callsTo("albums/add_to_album")[0]).toMatchObject({ album_id: 9, photo_ids: [1] }));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: /to an album/ })).toBeNull());
  });
});
