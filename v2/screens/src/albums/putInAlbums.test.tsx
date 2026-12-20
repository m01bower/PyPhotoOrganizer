/**
 * What the operator found testing the app (CC-069):
 * - a folder's count is what opening it shows: the sidebar's album and folder lines show photos still in
 *   review too, as their counts count them;
 * - the Folders view: the folder tiles and this folder's photos scroll together, like a file manager;
 * - a group heading's tick box chooses every photo of the group, however many (pages of at most 1000);
 * - right-click › Tag… adds tags to every chosen photo, with Undo; Rotate is there and turns the photos.
 */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { App } from "../App";
import { makeFilter } from "../api/filters";
import type { AlbumDetail, AlbumFolder, AlbumNode, Filter } from "../api/types";
import { fakeEngine, photo, type FakeEngine } from "../test/fakeEngine";

const page = <T,>(items: T[]) => ({ items, next_cursor: "", total: items.length });
const NAME = "Family houses";

function f(folder: string, direct: number, total: number, hasChildren = false): AlbumFolder {
  const path = folder ? folder.split("/") : [];
  return { folder, name: path.at(-1) ?? NAME, path, depth: path.length, photo_count: direct, total_count: total, cover_photo_id: total ? 1 : null, has_children: hasChildren, made_here: false };
}

const FOLDERS = [f("", 1, 3, true), f("Porch", 2, 2)];

let engine: FakeEngine;
beforeEach(() => {
  localStorage.clear();
  engine = fakeEngine(9);
  const tree: AlbumNode = {
    album_id: 4, name: NAME, parent_id: null, membership: "filter", group_by: ["folder"], write_tags: true, is_protected: false, is_pinned: false,
    export_enabled: false, export_shape: "one_folder", target_type: null, owner_id: 1, photo_count: 3, shared_with: [],
    has_children: false, path: [NAME], photo_count_with_sub_albums: 3,
  };
  engine.on("albums/list_albums", (p) => page(p.parent_id ? [] : [tree]));
  engine.on("albums/get_album", (): AlbumDetail => ({
    ...tree, rules: makeFilter([{ type: "rule", kind: "original_folder", folder: "/d/Family houses" }]), suggest_filter_id: null, sort: [],
    tag_mode: "custom", tag_path: NAME, is_folder_tree: true, holiday_key: null, export_root_id: null, target_ref: null,
    copy_name_mode: "archive", copy_name_template: null, sync_deletions: false, last_refresh: null,
  }));
  engine.on("albums/get_album_cover", () => photo(1));
  engine.on("albums/list_recent_albums", () => page([]));
  engine.on("albums/list_album_folders", () => FOLDERS);
  engine.on("settings/list_people", () => []);
});
afterEach(() => engine.restore());

const gridFilters = () => engine.callsTo("filters/list_photos").map((c) => c.filter as Filter).filter((x) => x && !JSON.stringify(x).includes('"photo_ids"'));

describe("counts are what opening shows", () => {
  it("a folder of an album in the Photos sidebar shows its photos still in review, as its count does", async () => {
    render(<App />);
    await screen.findByRole("gridcell", { name: /IMG_1001/ });
    const side = screen.getByRole("navigation", { name: "Sidebar" });
    fireEvent.click(await within(side).findByText(NAME));
    fireEvent.click(await within(side).findByText("Porch"));
    await waitFor(() => expect(JSON.stringify(gridFilters().at(-1))).toContain('"folder":"Porch"'));
    expect(gridFilters().at(-1)!.include_in_review).toBe(true);
  });
});

describe("the Folders view scrolls like a file manager", () => {
  it("the folder tiles sit in the photos' own scrolling area, above this folder's photos", async () => {
    render(<App />);
    await screen.findByRole("gridcell", { name: /IMG_1001/ });
    fireEvent.click(within(screen.getByRole("navigation", { name: "Places" })).getByRole("button", { name: "Albums" }));
    const region = await screen.findByRole("region", { name: "Albums" });
    fireEvent.click(await within(region).findByText(NAME));
    await screen.findByLabelText("Album settings");
    const tiles = await within(screen.getByRole("region", { name: "Albums" })).findByRole("region", { name: `Folders in ${NAME}` }, { timeout: 3000 });
    const scroller = tiles.closest(".grid-scroll");
    expect(scroller).not.toBeNull();
    await waitFor(() => expect(within(scroller as HTMLElement).getAllByRole("gridcell").length).toBeGreaterThan(0));
    // the tiles come first, then the photos
    const cell = within(scroller as HTMLElement).getAllByRole("gridcell")[0];
    expect(tiles.compareDocumentPosition(cell) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });
});

describe("a group heading's tick box", () => {
  it("chooses every photo of a group over 1000, a page of at most 1000 at a time", async () => {
    engine.on("filters/list_viewer_tabs", () => ({
      items: [{ tab_id: 1, title: "All photos", node_ref: null, filter: null, group_by: ["year"], sort: [], selection: [], scroll_anchor: null, pinned: false, position: 0 }],
      next_cursor: "",
    }));
    engine.on("filters/list_photo_groups", () => ({ groups: page([{ keys: ["1960"], label: "1960", level: 1, count: 1500 }]), photo_count: 1500 }));
    const all = Array.from({ length: 1500 }, (_, i) => i + 1);
    engine.on("filters/list_group_photo_ids", (p) => {
      const size = p.page_size as number;
      if (size > 1000) throw Object.assign(new Error("page size must be 1 to 1000"), { code: "INVALID_INPUT" });
      const start = p.cursor ? Number(p.cursor) : 0;
      const items = all.slice(start, start + size);
      return { items, next_cursor: start + size < all.length ? String(start + size) : "", total: all.length };
    });
    render(<App />);
    await screen.findByText("1960");
    const box = screen.getByText("1960").closest(".group-head")!.querySelector('input[type="checkbox"]') as HTMLInputElement;
    act(() => void fireEvent.click(box));
    await waitFor(() => expect(engine.callsTo("filters/list_group_photo_ids").length).toBe(2));
    expect(engine.callsTo("filters/list_group_photo_ids").every((c) => (c.page_size as number) <= 1000)).toBe(true);
    // the tool bar under the photos says "1,500 photos chosen" too (CC-081)
    expect((await screen.findAllByText(/1,500/)).length).toBeGreaterThan(0);
    expect(screen.getByText("1,500 photos chosen")).toBeInTheDocument();
    expect(screen.queryByText(/page size/)).toBeNull();
  });
});

describe("the photo menu", () => {
  it("Tag… adds the tags typed to every chosen photo, with Undo; Rotate turns them", async () => {
    engine.on("ratings/add_tags", (p) => ({ changed: (p.photo_ids as number[]).length, failed: [] }));
    engine.on("ratings/find_tags", () => page([]));
    engine.on("edits/update_orientation", (p) => ({ changed: (p.photo_ids as number[]).length, failed: [] }));
    engine.on("edits/get_edits", (p) => ({ photo_id: p.photo_id, edits: [], quarter_turns: 1, can_undo: true, can_redo: false, undo_steps: 1, iphone: null }));
    render(<App />);
    const cell = await screen.findByRole("gridcell", { name: /IMG_1001/ });
    fireEvent.contextMenu(cell);
    fireEvent.click(within(await screen.findByRole("menu")).getByRole("button", { name: /^Tag…/ }));
    const dialog = await screen.findByRole("dialog", { name: "Tag" });
    const field = within(dialog).getByLabelText("Tag to add");
    fireEvent.change(field, { target: { value: "Trips › Italy" } });
    fireEvent.keyDown(field, { key: "Enter" });
    fireEvent.change(field, { target: { value: "Family" } });
    fireEvent.keyDown(field, { key: "Enter" });
    fireEvent.click(within(dialog).getByRole("button", { name: /Add 2 tags/ }));
    await waitFor(() => expect(engine.callsTo("ratings/add_tags")).toEqual([{ photo_ids: [1], tag_paths: ["Trips|Italy", "Family"] }]));
    expect(await screen.findByText(/Added 2 tags to 1 photo/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Undo" }));
    await waitFor(() => expect(engine.callsTo("ratings/undo_last_apply").length).toBe(1));

    fireEvent.contextMenu(cell);
    fireEvent.click(within(await screen.findByRole("menu")).getByRole("button", { name: /Rotate/ }));
    await waitFor(() => expect(engine.callsTo("edits/update_orientation")).toEqual([{ photo_ids: [1], quarter_turns: 1 }]));
    expect(screen.queryByText(/not built/)).toBeNull();
  });
});
