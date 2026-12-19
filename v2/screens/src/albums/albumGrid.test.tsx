/**
 * The photos inside an album have the Photos grid's controls (usePhotoGridControls): right-click, the
 * selection bar, the keys; a hand-picked album adds Remove from album and Delete asks to take photos out.
 */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { App } from "../App";
import { makeFilter } from "../api/filters";
import type { AlbumDetail, AlbumNode, Filter } from "../api/types";
import { fakeEngine, photo, type FakeEngine } from "../test/fakeEngine";

const page = <T,>(items: T[]) => ({ items, next_cursor: "", total: items.length });

function album(album_id: number, name: string, membership: "hand_picked" | "filter", photo_count: number): AlbumNode {
  return {
    album_id, name, parent_id: null, membership, group_by: [], write_tags: true, is_protected: false, is_pinned: false,
    export_enabled: false, export_shape: "one_folder", target_type: null, owner_id: 1, photo_count, shared_with: [],
    has_children: false, path: [name], photo_count_with_sub_albums: photo_count,
  };
}

function detailOf(a: AlbumNode): AlbumDetail {
  return {
    ...a,
    rules: a.membership === "filter" ? makeFilter([{ type: "rule", kind: "rating", number_ranges: [{ min: 4, max: null }] }]) : null,
    suggest_filter_id: null, sort: [], tag_mode: "album_path", tag_path: null, is_folder_tree: false, holiday_key: null,
    export_root_id: null, target_ref: null, copy_name_mode: "archive", copy_name_template: null, sync_deletions: false, last_refresh: null,
  };
}

let engine: FakeEngine;
let inVenice: number[];
beforeEach(() => {
  localStorage.clear();
  engine = fakeEngine(9);
  inVenice = [1, 2, 3];
  const albums = [album(4, "Venice", "hand_picked", 3), album(5, "Sunsets", "filter", 2)];
  engine.on("albums/list_albums", (p) => page(p.parent_id ? [] : albums));
  engine.on("albums/get_album", (p) => detailOf({ ...albums.find((a) => a.album_id === p.album_id)!, photo_count: p.album_id === 4 ? inVenice.length : 2 }));
  engine.on("albums/list_album_photos", () => page([photo(1)]));
  engine.on("albums/list_recent_albums", () => page([]));
  engine.on("settings/list_people", () => []);
  // The album's photos: Venice holds inVenice, a smart album's rules find photos 7 and 8, Photos shows all 9.
  engine.on("filters/list_photos", (p) => {
    const f = JSON.stringify(p.filter as Filter | null);
    const ids = f.includes('"in_album"') ? inVenice : f.includes('"rating"') ? [7, 8] : [1, 2, 3, 4, 5, 6, 7, 8, 9];
    return { items: ids.map((i) => photo(i)), next_cursor: "", total: ids.length };
  });
  engine.on("albums/remove_from_album", (p) => {
    const out = p.photo_ids as number[];
    inVenice = inVenice.filter((id) => !out.includes(id));
    return { changed: out.length, failed: [] };
  });
});
afterEach(() => engine.restore());

function key(k: string, extra: Partial<KeyboardEventInit> = {}, target: EventTarget = document.body) {
  act(() => {
    target.dispatchEvent(new KeyboardEvent("keydown", { key: k, bubbles: true, ...extra }));
  });
}

async function openAlbum(name: string) {
  render(<App />);
  await screen.findByRole("gridcell", { name: /IMG_1001/ });
  fireEvent.click(within(screen.getByRole("navigation", { name: "Places" })).getByRole("button", { name: "Albums" }));
  fireEvent.click(await within(await screen.findByRole("region", { name: "Albums" })).findByText(name));
  await screen.findByLabelText("Album settings");
  const region = screen.getByRole("region", { name: "Albums" });
  return region;
}

const albumCell = (region: HTMLElement, id: number) => within(region).getByRole("gridcell", { name: new RegExp(`IMG_${1000 + id}`) });

describe("the photos inside an album", () => {
  it("right-click opens the photo menu, with Remove from album in a hand-picked album", async () => {
    const region = await openAlbum("Venice");
    const c = await within(region).findByRole("gridcell", { name: /IMG_1002/ });
    fireEvent.contextMenu(c);
    const menu = await screen.findByRole("menu");
    for (const item of ["Open large", "Edit", "Compare side by side", "Add to album…", "Mark for delete (red X)", "Remove from album", "Delete marked photos…"])
      expect(within(menu).getByRole("button", { name: new RegExp(item.replace(/[()…]/g, ".")) })).toBeInTheDocument();
    fireEvent.click(within(menu).getByRole("button", { name: /Mark for delete/ }));
    await waitFor(() => expect(engine.callsTo("ratings/toggle_red_x")).toEqual([{ photo_ids: [2] }]));
    // Remove from album in the menu takes it out at once (with Undo) and the album loads again
    fireEvent.contextMenu(albumCell(region, 3));
    fireEvent.click(within(await screen.findByRole("menu")).getByRole("button", { name: /Remove from album/ }));
    await waitFor(() => expect(engine.callsTo("albums/remove_from_album")).toEqual([{ album_id: 4, photo_ids: [3] }]));
    expect(await screen.findByText(/1 photo taken out of Venice\. They stay in your archive/)).toBeInTheDocument();
    await waitFor(() => expect(within(region).queryByRole("gridcell", { name: /IMG_1003/ })).toBeNull());
    expect(within(region).getByText(/^2 photos/)).toBeInTheDocument();
    // Ctrl+Z in the album grid takes back the newest change once (the removal), not the Red X before it
    act(() => void fireEvent.keyDown(window, { key: "z", ctrlKey: true }));
    await waitFor(() => expect(engine.callsTo("albums/add_to_album")).toEqual([{ album_id: 4, photo_ids: [3] }]));
    expect(engine.callsTo("ratings/undo_last_apply")).toHaveLength(0);
    expect(screen.getByRole("button", { name: "Undo" })).toHaveAttribute("title", expect.stringMatching(/^Undo: Red X on: 1 photo/));
  });

  it("a smart album has no Remove from album (its rules decide what it holds)", async () => {
    const region = await openAlbum("Sunsets");
    fireEvent.contextMenu(await within(region).findByRole("gridcell", { name: /IMG_1007/ }));
    const menu = await screen.findByRole("menu");
    expect(within(menu).getByRole("button", { name: /Favourite/ })).toBeInTheDocument();
    expect(within(menu).queryByRole("button", { name: /Remove from album/ })).toBeNull();
  });

  it("two or more chosen: right-click has every action, no bar comes up; the right panel keeps showing the album", async () => {
    const region = await openAlbum("Venice");
    fireEvent.click(await within(region).findByRole("gridcell", { name: /IMG_1001/ }));
    fireEvent.click(albumCell(region, 2), { ctrlKey: true });
    expect(within(region).queryByRole("region", { name: "Selection" })).toBeNull();
    fireEvent.contextMenu(albumCell(region, 2));
    const menu = await screen.findByRole("menu");
    expect(menu).toHaveTextContent("2 photos");
    for (const b of [/Favourite/, /Mark for delete/, /Add to album/, /Correct date/, /^Title…/, /Tag/, /Print…/, /Remove from album/, /Set as album cover/, /Deselect all/])
      expect(within(menu).getByRole("button", { name: b })).toBeInTheDocument();
    fireEvent.keyDown(window, { key: "Escape" });
    // the album stays on the right: no details
    expect(within(region).getByLabelText("Album settings")).toBeInTheDocument();
    expect(within(region).queryByRole("complementary", { name: "Details" })).toBeNull();
    expect(within(region).queryByText("Photo details")).toBeNull();
    // stars go on both at once, as in Photos
    key("3");
    await waitFor(() => expect(engine.callsTo("ratings/set_rating")).toEqual([{ photo_ids: [1, 2], rating: 3 }]));
  });

  it("the keys work on the album's photos, not on the Photos grid behind, and not while typing", async () => {
    const region = await openAlbum("Venice");
    fireEvent.click(await within(region).findByRole("gridcell", { name: /IMG_1001/ }));
    key("ArrowRight");
    expect(albumCell(region, 2)).toHaveAttribute("aria-selected", "true");
    const before = engine.callsTo("filters/list_photos").length;
    key("x");
    await waitFor(() => expect(engine.callsTo("ratings/toggle_red_x")).toEqual([{ photo_ids: [2] }]));
    // a change loads the album's photos and count again
    await waitFor(() => expect(engine.callsTo("filters/list_photos").length).toBeGreaterThan(before));
    key("4");
    await waitFor(() => expect(engine.callsTo("ratings/set_rating")).toEqual([{ photo_ids: [2], rating: 4 }]));
    key("f");
    await waitFor(() => expect(engine.callsTo("ratings/toggle_favourite")).toEqual([{ photo_ids: [2] }]));
    key("a", { ctrlKey: true });
    await waitFor(() => expect(albumCell(region, 3)).toHaveAttribute("aria-selected", "true"));
    // typing in the album's name field is typing
    const name = within(region).getByLabelText("Name");
    key("x", {}, name);
    key("f", {}, name);
    expect(engine.callsTo("ratings/toggle_red_x")).toHaveLength(1);
    expect(engine.callsTo("ratings/toggle_favourite")).toHaveLength(1);
    // Esc lets the photos go, then goes back to the cover wall
    key("Escape");
    await waitFor(() => expect(albumCell(region, 3)).toHaveAttribute("aria-selected", "false"));
    key("Escape");
    expect(await screen.findByRole("region", { name: "Not in a group" })).toBeInTheDocument();
  });

  it("Delete in a hand-picked album asks to take the photos out of the album, not to delete them", async () => {
    const region = await openAlbum("Venice");
    fireEvent.click(await within(region).findByRole("gridcell", { name: /IMG_1002/ }));
    key("Delete");
    const ask = await screen.findByRole("dialog", { name: "Remove from album" });
    expect(ask).toHaveTextContent(/Take 1 photo out of Venice\? It stays in your archive/);
    expect(screen.queryByRole("dialog", { name: "Trash" })).toBeNull();
    // keys go to the question, not the photos
    key("x");
    expect(engine.callsTo("ratings/toggle_red_x")).toHaveLength(0);
    fireEvent.click(within(ask).getByRole("button", { name: "Remove from album" }));
    await waitFor(() => expect(engine.callsTo("albums/remove_from_album")).toEqual([{ album_id: 4, photo_ids: [2] }]));
    await waitFor(() => expect(within(region).queryByRole("gridcell", { name: /IMG_1002/ })).toBeNull());
  });

  it("Delete in a smart album opens Delete marked photos, as in Photos", async () => {
    const region = await openAlbum("Sunsets");
    fireEvent.click(await within(region).findByRole("gridcell", { name: /IMG_1007/ }));
    key("Delete");
    expect(await screen.findByRole("dialog", { name: "Trash" })).toBeInTheDocument();
    expect(screen.queryByRole("dialog", { name: "Remove from album" })).toBeNull();
  });

  it("one photo chosen keeps the album panel", async () => {
    const region = await openAlbum("Venice");
    fireEvent.click(await within(region).findByRole("gridcell", { name: /IMG_1001/ }));
    expect(within(region).getByLabelText("Album settings")).toBeInTheDocument();
    expect(within(region).queryByRole("complementary", { name: "Details" })).toBeNull();
  });

  it("right-click › Details shows the photo's details; Back to album shows the album again", async () => {
    const region = await openAlbum("Venice");
    fireEvent.contextMenu(await within(region).findByRole("gridcell", { name: /IMG_1002/ }));
    fireEvent.click(within(await screen.findByRole("menu")).getByRole("button", { name: /^Details/ }));
    expect(await within(region).findByText("Photo details")).toBeInTheDocument();
    expect(within(region).getByRole("complementary", { name: "Details" })).toBeInTheDocument();
    expect(within(region).queryByLabelText("Album settings")).toBeNull();
    // changing the chosen photos while details are open shows theirs
    fireEvent.click(albumCell(region, 3));
    expect(albumCell(region, 3)).toHaveAttribute("aria-selected", "true");
    expect(within(region).getByText("Photo details")).toBeInTheDocument();
    fireEvent.click(within(region).getByRole("button", { name: /Back to album/ }));
    expect(within(region).getByLabelText("Album settings")).toBeInTheDocument();
    expect(within(region).queryByText("Photo details")).toBeNull();
    // the photo stays chosen
    expect(albumCell(region, 3)).toHaveAttribute("aria-selected", "true");
  });

  it("D shows the details on the date; Esc goes back to the album first, then lets the photos go, then the wall", async () => {
    const region = await openAlbum("Venice");
    key("d");
    expect(await screen.findByText(/Choose a photo first/)).toBeInTheDocument();
    expect(within(region).queryByText("Photo details")).toBeNull();
    fireEvent.click(await within(region).findByRole("gridcell", { name: /IMG_1001/ }));
    key("d");
    expect(await within(region).findByText("Photo details")).toBeInTheDocument();
    key("Escape");
    expect(within(region).getByLabelText("Album settings")).toBeInTheDocument();
    expect(albumCell(region, 1)).toHaveAttribute("aria-selected", "true");
    key("Escape");
    await waitFor(() => expect(albumCell(region, 1)).toHaveAttribute("aria-selected", "false"));
    key("Escape");
    expect(await screen.findByRole("region", { name: "Not in a group" })).toBeInTheDocument();
  });

  it("Enter opens the photo details with the cursor in the Title; it goes on every chosen photo (CC-073)", async () => {
    engine.on("ratings/set_photo_text", (p) => ({ changed: (p.photo_ids as number[]).length, failed: [] }));
    const region = await openAlbum("Venice");
    fireEvent.click(await within(region).findByRole("gridcell", { name: /IMG_1001/ }));
    fireEvent.click(albumCell(region, 2), { ctrlKey: true });
    key("Enter");
    expect(await within(region).findByText("Photo details")).toBeInTheDocument();
    const title = await within(region).findByRole("textbox", { name: "Title" });
    await waitFor(() => expect(document.activeElement).toBe(title));
    fireEvent.focus(title);
    fireEvent.change(title, { target: { value: "Gondolas" } });
    fireEvent.keyDown(title, { key: "Enter" });
    fireEvent.blur(title);
    await waitFor(() => expect(engine.callsTo("ratings/set_photo_text")).toEqual([{ photo_ids: [1, 2], title: "Gondolas" }]));
  });

  it("opening another album shows the album panel again", async () => {
    const region = await openAlbum("Venice");
    fireEvent.click(await within(region).findByRole("gridcell", { name: /IMG_1001/ }));
    key("d");
    expect(await within(region).findByText("Photo details")).toBeInTheDocument();
    fireEvent.click(within(region).getByRole("button", { name: /Sunsets/ }));
    await within(region).findByRole("gridcell", { name: /IMG_1007/ });
    expect(within(region).queryByText("Photo details")).toBeNull();
    expect(within(region).getByLabelText("Album settings")).toBeInTheDocument();
  });
});
