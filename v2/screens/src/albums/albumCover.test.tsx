/**
 * Set as album cover (CC-062): from a photo's right-click and the selection bar inside an album, hand-picked
 * or smart, for one photo; the cover wall shows the cover the engine gives (the chosen one, or the first photo
 * once the chosen one has left the album), and a cover's right-click goes back to the first photo.
 */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { App } from "../App";
import { makeFilter } from "../api/filters";
import { photoImage } from "../api/client";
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
let members: Record<number, number[]>;
let chosen: Record<number, number | null>;
beforeEach(() => {
  localStorage.clear();
  engine = fakeEngine(9);
  members = { 4: [1, 2, 3], 5: [7, 8] };
  chosen = { 4: null, 5: null };
  const albums = () => [album(4, "Venice", "hand_picked", members[4].length), album(5, "Sunsets", "filter", 2)];
  engine.on("albums/list_albums", (p) => page(p.parent_id ? [] : albums()));
  engine.on("albums/get_album", (p) => detailOf(albums().find((a) => a.album_id === p.album_id)!));
  engine.on("albums/list_recent_albums", () => page([]));
  engine.on("settings/list_people", () => []);
  engine.on("filters/list_photos", (p) => {
    const f = JSON.stringify(p.filter as Filter | null);
    const ids = f.includes('"in_album"') ? members[4] : f.includes('"rating"') ? members[5] : [1, 2, 3, 4, 5, 6, 7, 8, 9];
    return page(ids.map((i) => photo(i)));
  });
  // The engine's rule (CC-062): the chosen cover while it is in the album, else the first photo.
  engine.on("albums/get_album_cover", (p) => {
    const id = p.album_id as number;
    const c = chosen[id];
    return photo(c !== null && members[id].includes(c) ? c : members[id][0]);
  });
  engine.on("albums/set_album_cover", (p) => {
    chosen[p.album_id as number] = p.photo_id as number | null;
    return null;
  });
  engine.on("albums/remove_from_album", (p) => {
    const out = p.photo_ids as number[];
    members[4] = members[4].filter((id) => !out.includes(id));
    return { changed: out.length, failed: [] };
  });
});
afterEach(() => engine.restore());

async function wall() {
  render(<App />);
  await screen.findByRole("gridcell", { name: /IMG_1001/ });
  fireEvent.click(within(screen.getByRole("navigation", { name: "Places" })).getByRole("button", { name: "Albums" }));
  return screen.findByRole("region", { name: "Albums" });
}

async function openAlbum(name: string) {
  const region = await wall();
  fireEvent.click(await within(region).findByText(name));
  await screen.findByLabelText("Album settings");
  return screen.getByRole("region", { name: "Albums" });
}

/** The cover image of an album on the wall. */
function coverSrc(name: string): string | null | undefined {
  const button = within(screen.getByRole("region", { name: "Albums" })).getByText(name).closest("button");
  return button?.querySelector(".al-cover-img img")?.getAttribute("src");
}

async function backToWall() {
  fireEvent.click(within(screen.getByRole("region", { name: "Albums" })).getByRole("button", { name: /All albums/ }));
  await screen.findByRole("button", { name: /New smart album/ });
}

describe("Set as album cover", () => {
  it("right-click a photo in a hand-picked album: it becomes the cover the wall shows", async () => {
    const region = await openAlbum("Venice");
    fireEvent.contextMenu(await within(region).findByRole("gridcell", { name: /IMG_1002/ }));
    fireEvent.click(within(await screen.findByRole("menu")).getByRole("button", { name: /Set as album cover/ }));
    await waitFor(() => expect(engine.callsTo("albums/set_album_cover")).toEqual([{ album_id: 4, photo_id: 2 }]));
    expect(await screen.findByText("This photo is now the cover of Venice.")).toBeInTheDocument();
    await backToWall();
    await waitFor(() => expect(coverSrc("Venice")).toBe(photoImage(photo(2), "medium")));
  });

  it("works in a smart album too, from the right-click menu, for one photo only", async () => {
    const region = await openAlbum("Sunsets");
    fireEvent.click(await within(region).findByRole("gridcell", { name: /IMG_1007/ }));
    fireEvent.click(within(region).getByRole("gridcell", { name: /IMG_1008/ }), { ctrlKey: true });
    fireEvent.contextMenu(within(region).getByRole("gridcell", { name: /IMG_1008/ }));
    fireEvent.click(within(await screen.findByRole("menu")).getByRole("button", { name: /Set as album cover/ }));
    expect(await screen.findByText("Choose just one photo to be the cover of Sunsets.")).toBeInTheDocument();
    expect(engine.callsTo("albums/set_album_cover")).toEqual([]);
    fireEvent.click(within(region).getByRole("gridcell", { name: /IMG_1008/ }));
    fireEvent.contextMenu(within(region).getByRole("gridcell", { name: /IMG_1008/ }));
    fireEvent.click(within(await screen.findByRole("menu")).getByRole("button", { name: /Set as album cover/ }));
    await waitFor(() => expect(engine.callsTo("albums/set_album_cover")).toEqual([{ album_id: 5, photo_id: 8 }]));
  });

  it("when the cover leaves the album the wall shows the first photo again", async () => {
    chosen[4] = 3;
    const region = await openAlbum("Venice");
    fireEvent.contextMenu(await within(region).findByRole("gridcell", { name: /IMG_1003/ }));
    fireEvent.click(within(await screen.findByRole("menu")).getByRole("button", { name: /Remove from album/ }));
    await waitFor(() => expect(engine.callsTo("albums/remove_from_album")).toHaveLength(1));
    await backToWall();
    await waitFor(() => expect(coverSrc("Venice")).toBe(photoImage(photo(1), "medium")));
  });

  it("the cover wall: right-click a cover to go back to its first photo, or to choose its cover", async () => {
    chosen[4] = 2;
    const region = await wall();
    await waitFor(() => expect(coverSrc("Venice")).toBe(photoImage(photo(2), "medium")));
    fireEvent.contextMenu(within(region).getByText("Venice").closest("button")!);
    const menu = await screen.findByRole("dialog", { name: "Venice: cover" });
    fireEvent.click(within(menu).getByRole("button", { name: "Use its first photo as cover" }));
    await waitFor(() => expect(engine.callsTo("albums/set_album_cover")).toEqual([{ album_id: 4, photo_id: null }]));
    expect(await screen.findByText("Venice shows its first photo as its cover again.")).toBeInTheDocument();
    await waitFor(() => expect(coverSrc("Venice")).toBe(photoImage(photo(1), "medium")));
    fireEvent.contextMenu(within(screen.getByRole("region", { name: "Albums" })).getByText("Venice").closest("button")!);
    fireEvent.click(within(await screen.findByRole("dialog", { name: "Venice: cover" })).getByRole("button", { name: "Choose its cover…" }));
    expect(await screen.findByLabelText("Album settings")).toBeInTheDocument();
    expect(await screen.findByText(/Right-click the photo you want on the cover/)).toBeInTheDocument();
  });
});
