/**
 * A folder-tree album opens as the tree on the drive (Spec 3, Imported folder trees; CC-064): each folder by
 * its own name, nested, opened and closed with its arrow; a folder shows its photos and its folders' photos.
 */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { App } from "../App";
import { makeFilter } from "../api/filters";
import type { AlbumDetail, AlbumNode, Filter, PhotoGroup } from "../api/types";
import { fakeEngine, photo, type FakeEngine } from "../test/fakeEngine";
import { folderNodes } from "./FolderTree";

const page = <T,>(items: T[]) => ({ items, next_cursor: "", total: items.length });
const group = (key: string, label: string, level: number, count: number): PhotoGroup => ({ keys: [key], label, level, count });

const HOMES: PhotoGroup[] = [
  group("/d/My Homes/Boston", "Boston", 1, 2),
  group("/d/My Homes/NH", "NH", 1, 3),
  group("/d/My Homes/Stockholm", "Stockholm", 1, 0),
  group("/d/My Homes/Stockholm/Kitchen", "Kitchen", 2, 4),
];

describe("folderNodes", () => {
  it("nests the folders, counts each with the folders inside it, and keeps every name its own", () => {
    const nodes = folderNodes(HOMES, "My Homes");
    expect(nodes.map((n) => [n.depth, n.name, n.count, n.hasChildren])).toEqual([
      [1, "Boston", 2, false], [1, "NH", 3, false], [1, "Stockholm", 4, true], [2, "Kitchen", 4, false]]);
    expect(nodes[3].path).toEqual(["Stockholm", "Kitchen"]);
  });

  it("a top folder that holds photos itself is the album: its folders sit directly under it", () => {
    const xmas = [group("/d/Xmas", "Xmas", 1, 1), group("/d/Xmas/2023", "2023", 2, 1), group("/d/Xmas/2025", "2025", 2, 2)];
    expect(folderNodes(xmas, "Xmas").map((n) => [n.depth, n.name])).toEqual([[1, "2023"], [1, "2025"]]);
    expect(folderNodes([group("none", "No original folder", 1, 3)], "X")).toEqual([]);
  });
});

function album(album_id: number, name: string): AlbumNode {
  return {
    album_id, name, parent_id: null, membership: "filter", group_by: ["folder"], write_tags: true, is_protected: false, is_pinned: false,
    export_enabled: false, export_shape: "one_folder", target_type: null, owner_id: 1, photo_count: 9, shared_with: [],
    has_children: false, path: [name], photo_count_with_sub_albums: 9,
  };
}

let engine: FakeEngine;
beforeEach(() => {
  localStorage.clear();
  engine = fakeEngine(9);
  const homes = album(4, "My Homes");
  engine.on("albums/list_albums", (p) => page(p.parent_id ? [] : [homes]));
  engine.on("albums/get_album", (): AlbumDetail => ({
    ...homes, rules: makeFilter([{ type: "rule", kind: "original_folder", folder: "/d/My Homes" }]), suggest_filter_id: null, sort: [],
    tag_mode: "custom", tag_path: "My Homes", is_folder_tree: true, holiday_key: null, export_root_id: null, target_ref: null,
    copy_name_mode: "archive", copy_name_template: null, sync_deletions: false, last_refresh: null,
  }));
  engine.on("albums/list_recent_albums", () => page([]));
  engine.on("settings/list_people", () => []);
  engine.on("filters/list_photo_groups", (p) =>
    (p.group_by as string[])[0] === "folder" ? { groups: page(HOMES), photo_count: 9 } : { groups: page([]), photo_count: 9 });
  engine.on("filters/list_photos", (p) => {
    const f = JSON.stringify(p.filter as Filter);
    const ids = f.includes("Stockholm") ? [7, 8] : [1, 2, 3, 4, 5, 6, 7, 8, 9];
    return { items: ids.map((i) => photo(i)), next_cursor: "", total: ids.length };
  });
});
afterEach(() => engine.restore());

describe("the folder tree in the Albums tab", () => {
  it("shows the album's folders as a tree; a folder shows its photos; its arrow closes it", async () => {
    render(<App />);
    await screen.findByRole("gridcell", { name: /IMG_1001/ });
    fireEvent.click(within(screen.getByRole("navigation", { name: "Places" })).getByRole("button", { name: "Albums" }));
    fireEvent.click(await within(await screen.findByRole("region", { name: "Albums" })).findByText("My Homes"));
    const tree = await screen.findByRole("tree", { name: "Folders" });
    expect(within(tree).getAllByRole("treeitem").map((t) => t.textContent)).toEqual(["Boston2", "NH3", "Stockholm4", "Kitchen4"]);
    expect(within(tree).queryByText(/\/d\//)).toBeNull();                       // never a disk path

    fireEvent.click(within(tree).getByRole("button", { name: /^Stockholm/ }));
    await waitFor(() => expect(screen.getByText("My Homes › Stockholm")).toBeInTheDocument());
    await waitFor(() => {
      const last = engine.callsTo("filters/list_photos").at(-1)!.filter as Filter;
      expect(JSON.stringify(last)).toContain('"folder":"/d/My Homes/Stockholm"');
    });
    const region = screen.getByRole("region", { name: "Albums" });
    await waitFor(() => expect(within(region).queryByRole("gridcell", { name: /IMG_1001/ })).toBeNull());

    fireEvent.click(within(tree).getByRole("button", { name: "Close Stockholm" }));
    expect(within(tree).queryByText("Kitchen")).toBeNull();
    fireEvent.click(within(tree).getByRole("button", { name: "Open Stockholm" }));
    expect(within(tree).getByText("Kitchen")).toBeInTheDocument();
  });
});
