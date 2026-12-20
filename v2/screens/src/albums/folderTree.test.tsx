/**
 * A folder-tree album's own folders (Spec 3, Imported folder trees; CC-064, CC-067): a true tree at every
 * depth in the album list, opened with the album; Folders view (path, tiles, the photos directly here) and
 * List view (grouped by folder, remembered per album); photos dragged onto a folder or moved with Move to
 * folder… go there; groups always start open when an album is opened; the Photos sidebar shows the tree too.
 */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { App } from "../App";
import { makeFilter } from "../api/filters";
import type { AlbumDetail, AlbumFolder, AlbumNode, Filter } from "../api/types";
import { fakeEngine, photo, type FakeEngine } from "../test/fakeEngine";
import { DRAG_PHOTOS, subFolders } from "./FolderTree";

const page = <T,>(items: T[]) => ({ items, next_cursor: "", total: items.length });
const NAME = "Old Bower Pictures";

function f(folder: string, direct: number, total: number, hasChildren = false, cover: number | null = 1): AlbumFolder {
  const path = folder ? folder.split("/") : [];
  return { folder, name: path.at(-1) ?? NAME, path, depth: path.length, photo_count: direct, total_count: total, cover_photo_id: total ? cover : null, has_children: hasChildren, made_here: false };
}

const FOLDERS: AlbumFolder[] = [
  f("", 1, 9, true),
  f("1957", 0, 5, true, 2),
  f("1957/(07) July", 3, 3, true, 2),
  f("1957/(07) July/Lake", 1, 1, false, 5),
  f("1957/(08) August", 1, 1, false, 6),
  f("Disk 4 - 1961-1965", 3, 3, false, 7),
];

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
  const tree = album(4, NAME);
  engine.on("albums/list_albums", (p) => page(p.parent_id ? [] : [tree]));
  engine.on("albums/get_album", (): AlbumDetail => ({
    ...tree, rules: makeFilter([{ type: "rule", kind: "original_folder", folder: "/d/Old Bower Pictures" }]), suggest_filter_id: null, sort: [],
    tag_mode: "custom", tag_path: NAME, is_folder_tree: true, holiday_key: null, export_root_id: null, target_ref: null,
    copy_name_mode: "archive", copy_name_template: null, sync_deletions: false, last_refresh: null,
  }));
  engine.on("albums/get_album_cover", () => photo(1));
  engine.on("albums/list_recent_albums", () => page([]));
  engine.on("albums/list_album_folders", () => FOLDERS);
  engine.on("albums/list_album_targets", () => [
    { album_id: 4, name: NAME, parent_id: null, path: [NAME], depth: 0, membership: "filter", is_folder_tree: true, is_protected: false, add_by: "folder", tags: [], reason: null },
  ]);
  engine.on("albums/set_album_folder", (p) => ({ changed: (p.photo_ids as number[]).length, failed: [], folder: p.folder, name: String(p.folder).split("/").pop() || NAME }));
  engine.on("albums/undo_album_change", () => ({ album_id: 4, action: "folders", old_name: NAME, new_name: "moved", old_parent: null, new_parent: null, when: "", description: "" }));
  engine.on("settings/list_people", () => []);
  engine.on("filters/list_photo_groups", (p) => {
    const f = JSON.stringify(p.filter as Filter);
    const groups = f.includes('"album_folder"')
      ? [{ keys: ["/"], label: NAME, level: 1, count: 1 }, { keys: ["/1957"], label: "1957", level: 1, count: 0 }, { keys: ["/1957/(07) July"], label: "(07) July", level: 2, count: 3 }]
      : [];
    return { groups: page(groups), photo_count: 9 };
  });
  engine.on("filters/list_photos", (p) => {
    const f = JSON.stringify(p.filter as Filter);
    const ids = f.includes('"photo_ids"') ? [2, 5, 6, 7] : f.includes('"folder":"1957/(07) July"') ? [2, 3, 4] : f.includes('"album_folder"') ? [1] : [1, 2, 3, 4, 5, 6, 7, 8, 9];
    return { items: ids.map((i) => photo(i)), next_cursor: "", total: ids.length };
  });
});
afterEach(() => engine.restore());

async function openTheAlbum() {
  render(<App />);
  await screen.findByRole("gridcell", { name: /IMG_1001/ });
  fireEvent.click(within(screen.getByRole("navigation", { name: "Places" })).getByRole("button", { name: "Albums" }));
  const region = await screen.findByRole("region", { name: "Albums" });
  fireEvent.click(await within(region).findByText(NAME));
  await screen.findByLabelText("Album settings");
  return screen.getByRole("region", { name: "Albums" });
}

/** The newest grid query (a folder tile's cover query left out). */
const lastFilter = (fn: "filters/list_photos" | "filters/list_photo_groups") =>
  JSON.stringify(engine.callsTo(fn).filter((c) => !JSON.stringify(c.filter).includes('"photo_ids"')).at(-1)!.filter);
const gridOf = () => screen.getByRole("region", { name: "Albums" }).querySelector(".al-grid") as HTMLElement;

function drop(target: Element, ids: number[]) {
  const dataTransfer = { types: [DRAG_PHOTOS], getData: (k: string) => (k === DRAG_PHOTOS ? JSON.stringify(ids) : ""), setData: () => undefined };
  fireEvent.dragOver(target, { dataTransfer });
  fireEvent.drop(target, { dataTransfer });
}

describe("subFolders", () => {
  it("gives the folders directly inside one folder", () => {
    expect(subFolders(FOLDERS, "").map((x) => x.name)).toEqual(["1957", "Disk 4 - 1961-1965"]);
    expect(subFolders(FOLDERS, "1957").map((x) => x.name)).toEqual(["(07) July", "(08) August"]);
    expect(subFolders(FOLDERS, "1957/(07) July").map((x) => x.name)).toEqual(["Lake"]);
  });
});

describe("a folder-tree album in the Albums tab", () => {
  it("opening the album opens its tree, nested at every depth, each folder with its own name and count", async () => {
    await openTheAlbum();
    const tree = await screen.findByRole("tree", { name: `Folders of ${NAME}` });
    const items = within(tree).getAllByRole("treeitem");
    expect(items.map((t) => [t.getAttribute("aria-level"), t.textContent])).toEqual([
      ["1", "19575"], ["2", "(07) July3"], ["3", "Lake1"], ["2", "(08) August1"], ["1", "Disk 4 - 1961-19653"]]);
    expect(within(tree).queryByText(/\/d\//)).toBeNull();          // never a disk path
    fireEvent.click(within(tree).getByRole("button", { name: "Close 1957" }));
    expect(within(tree).queryByText("Lake")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: `Close the folders of ${NAME}` }));
    expect(screen.queryByRole("tree", { name: `Folders of ${NAME}` })).toBeNull();
  });

  it("the settings say it is shown as its folders, never Group into sub-albums (no grouping levels to change)", async () => {
    await openTheAlbum();
    const panel = screen.getByLabelText("Album settings");
    expect(within(panel).getByText("Shown as its folders")).toBeInTheDocument();
    expect(within(panel).getByText(/Opens as the folders it came from on your drive/)).toBeInTheDocument();
    expect(within(panel).queryByText(/sub-albums/i)).toBeNull();
    expect(within(panel).queryByRole("button", { name: /Add a level/ })).toBeNull();
    expect(within(panel).getByText("Write its folder names into the photo files")).toBeInTheDocument();
  });

  it("Folders view: the path, a tile per folder, the photos directly here; a tile and the path go down and up", async () => {
    const region = await openTheAlbum();
    expect(await within(region).findByRole("button", { name: "Folders", pressed: true })).toBeInTheDocument();
    const tiles = await within(region).findByRole("region", { name: `Folders in ${NAME}` });
    expect(within(tiles).getByText("1957")).toBeInTheDocument();
    expect(within(tiles).getByText("Disk 4 - 1961-1965")).toBeInTheDocument();
    await waitFor(() => expect(lastFilter("filters/list_photos")).toContain('"album_folder"'));
    expect(lastFilter("filters/list_photos")).toContain('"include_below":false');

    fireEvent.click(within(tiles).getByText("1957").closest("button")!);
    const inside = await within(region).findByRole("region", { name: `Folders in ${NAME} › 1957` });
    fireEvent.click(within(inside).getByText("(07) July").closest("button")!);
    const path = within(region).getByRole("navigation", { name: "Where you are in the album" });
    await waitFor(() => expect(within(path).getAllByRole("button").map((b) => b.textContent)).toEqual([NAME, "1957", "(07) July"]));
    await waitFor(() => expect(lastFilter("filters/list_photos")).toContain('"folder":"1957/(07) July"'));
    expect(await within(region).findByText("3 photos directly in (07) July")).toBeInTheDocument();
    fireEvent.click(within(path).getByRole("button", { name: NAME }));
    expect(await within(region).findByRole("region", { name: `Folders in ${NAME}` })).toBeInTheDocument();
  });

  it("List view: the long list with a heading per folder; the album remembers it", async () => {
    const region = await openTheAlbum();
    fireEvent.click(await within(region).findByRole("button", { name: "List" }));
    await waitFor(() => expect(engine.callsTo("filters/list_photo_groups").some((c) => (c.group_by as string[])[0] === "folder" && JSON.stringify(c.filter).includes('"include_below":true'))).toBe(true));
    await waitFor(() => expect(within(gridOf()).getByText("(07) July")).toBeInTheDocument());
    expect(within(region).queryByRole("region", { name: `Folders in ${NAME}` })).toBeNull();
    expect(localStorage.getItem("pyphoto.albumFolderView.4")).toBe("list");
  });

  it("photos dragged onto a folder of the tree move there, with Undo", async () => {
    const region = await openTheAlbum();
    const tree = await screen.findByRole("tree", { name: `Folders of ${NAME}` });
    drop(within(tree).getByText("(08) August").closest("button")!, [2, 3]);
    await waitFor(() => expect(engine.callsTo("albums/set_album_folder")).toEqual([{ album_id: 4, photo_ids: [2, 3], folder: "1957/(08) August" }]));
    expect(await screen.findByText(/Moved 2 photos to \(08\) August/)).toBeInTheDocument();
    // a tile takes dropped photos too
    const tiles = await within(region).findByRole("region", { name: `Folders in ${NAME}` });
    drop(within(tiles).getByText("Disk 4 - 1961-1965").closest("button")!, [1]);
    await waitFor(() => expect(engine.callsTo("albums/set_album_folder").at(-1)).toEqual({ album_id: 4, photo_ids: [1], folder: "Disk 4 - 1961-1965" }));
  });

  it("right-click › Move to album folder… opens the tree picker, closed at first; Move here moves the chosen photos", async () => {
    const region = await openTheAlbum();
    fireEvent.contextMenu(await within(region).findByRole("gridcell", { name: /IMG_1001/ }));
    fireEvent.click(within(await screen.findByRole("menu")).getByRole("button", { name: /Move to album folder/ }));
    const picker = await screen.findByRole("dialog", { name: "Move to album folder" });
    const levels = () => within(picker).getAllByRole("treeitem").map((r) => r.getAttribute("aria-level"));
    // the album and its top folders only, as the left panel starts
    expect(levels()).toEqual(["1", "2", "2"]);
    expect(within(picker).queryByText("Lake")).toBeNull();
    // opened with the arrows, at every depth
    fireEvent.click(within(picker).getByRole("button", { name: "Open 1957" }));
    fireEvent.click(within(picker).getByRole("button", { name: "Open (07) July" }));
    expect(levels()).toEqual(["1", "2", "3", "4", "3", "2"]);
    fireEvent.click(within(picker).getByRole("button", { name: /Move here/ }));
    expect(await screen.findByText("Click the folder to move them to first.")).toBeInTheDocument();
    fireEvent.click(within(picker).getByText("Lake").closest("button")!);
    fireEvent.click(within(picker).getByRole("button", { name: /Move here/ }));
    await waitFor(() => expect(engine.callsTo("albums/set_album_folder")).toEqual([{ album_id: 4, photo_ids: [1], folder: "1957/(07) July/Lake" }]));
  });

  it("New folder here… names an empty folder inside the folder", async () => {
    engine.on("albums/create_album_folder", (p) => f(`${p.parent ? `${p.parent}/` : ""}${p.name}`, 0, 0));
    const region = await openTheAlbum();
    fireEvent.click(await within(region).findByRole("button", { name: /New folder here/ }));
    const dialog = await screen.findByRole("dialog", { name: "New folder" });
    fireEvent.change(within(dialog).getByLabelText("Folder name"), { target: { value: "1958" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Make folder" }));
    await waitFor(() => expect(engine.callsTo("albums/create_album_folder")).toEqual([{ album_id: 4, parent: "", name: "1958" }]));
  });

  it("every group is open again each time the album is opened", async () => {
    localStorage.setItem("pyphoto.albumFolderView.4", "list");
    const region = await openTheAlbum();
    const heading = () => within(gridOf()).getByText("(07) July").closest("[aria-expanded]")!;
    await waitFor(() => expect(heading()).toBeTruthy());
    expect(heading().getAttribute("aria-expanded")).toBe("true");
    fireEvent.click(heading());
    await waitFor(() => expect(heading().getAttribute("aria-expanded")).toBe("false"));
    fireEvent.click(within(region).getByRole("button", { name: /All albums/ }));
    fireEvent.click(await within(screen.getByRole("region", { name: "Albums" })).findByText(NAME));
    await screen.findByLabelText("Album settings");
    await waitFor(() => expect(heading().getAttribute("aria-expanded")).toBe("true"));
  });
});

describe("a folder-tree album in the Photos sidebar", () => {
  it("clicking the album opens its folders as a tree; a folder shows its photos and takes dropped photos", async () => {
    render(<App />);
    await screen.findByRole("gridcell", { name: /IMG_1001/ });
    const side = screen.getByRole("navigation", { name: "Sidebar" });
    fireEvent.click(await within(side).findByText(NAME));
    const y1957 = await within(side).findByText("1957");
    fireEvent.click(within(side).getByRole("button", { name: "Open 1957" }));
    expect(await within(side).findByText("(07) July")).toBeInTheDocument();
    fireEvent.click(within(side).getByRole("button", { name: "Open (07) July" }));
    expect(await within(side).findByText("Lake")).toBeInTheDocument();
    fireEvent.click(y1957);
    await waitFor(() => expect(lastFilter("filters/list_photos")).toContain('"kind":"album_folder"'));
    drop(within(side).getByText("Lake").closest(".node")!, [5]);
    await waitFor(() => expect(engine.callsTo("albums/set_album_folder")).toEqual([{ album_id: 4, photo_ids: [5], folder: "1957/(07) July/Lake" }]));
    // the album's own line takes photos too: they go to its top folder (CC-069's put-in rules, CC-073)
    drop(within(side).getByText(NAME).closest(".node")!, [6, 7]);
    await waitFor(() => expect(engine.callsTo("albums/set_album_folder")[1]).toEqual({ album_id: 4, photo_ids: [6, 7], folder: "" }));
  });

  it("in the Photos grid a photo is what drags, not the whole grid; several chosen go together (CC-073)", async () => {
    render(<App />);
    const one = await screen.findByRole("gridcell", { name: /IMG_1001/ });
    expect(one).toHaveAttribute("draggable", "true");
    expect(document.querySelector(".grid-area")?.getAttribute("draggable")).not.toBe("true");
    fireEvent.click(one);
    fireEvent.click(screen.getByRole("gridcell", { name: /IMG_1003/ }), { shiftKey: true });
    const data: Record<string, string> = {};
    const dataTransfer = { setData: (k: string, v: string) => (data[k] = v), setDragImage: () => undefined, effectAllowed: "" };
    fireEvent.dragStart(screen.getByRole("gridcell", { name: /IMG_1002/ }), { dataTransfer });
    expect(JSON.parse(data[DRAG_PHOTOS])).toEqual([1, 2, 3]);
  });
});

describe("groups start open in the Photos tab", () => {
  it("a group folded in one view is open again when an album is opened from the sidebar", async () => {
    engine.on("filters/list_viewer_tabs", () => ({
      items: [{ tab_id: 1, title: "All photos", node_ref: null, filter: null, group_by: ["day"], sort: [], selection: [], scroll_anchor: null, pinned: false, position: 0 }],
      next_cursor: "",
    }));
    engine.on("filters/list_photo_groups", () => ({ groups: page([{ keys: ["2019-06-14"], label: "Friday 14 June 2019", level: 1, count: 2 }]), photo_count: 2 }));
    render(<App />);
    const fold = () => screen.getByText("Friday 14 June 2019").closest(".grid-area")!.querySelector(".group-fold")!;
    await screen.findByText("Friday 14 June 2019");
    fireEvent.click(fold());
    await waitFor(() => expect(fold().getAttribute("aria-expanded")).toBe("false"));
    fireEvent.click(await within(screen.getByRole("navigation", { name: "Sidebar" })).findByText(NAME));
    await waitFor(() => expect(fold().getAttribute("aria-expanded")).toBe("true"));
  });
});

describe("Ctrl+A in a folder-tree album", () => {
  it("chooses the photos of the folder shown, not the whole album's", async () => {
    const region = await openTheAlbum();
    await within(gridOf()).findByRole("gridcell", { name: /IMG_1001/ });
    act(() => {
      window.dispatchEvent(new KeyboardEvent("keydown", { key: "a", ctrlKey: true, bubbles: true }));
    });
    // the album holds 9 photos; its top folder, which is open, holds 1
    await waitFor(() => expect(region.querySelector(".photo-toolbar-count")).toHaveTextContent("1 photo chosen"));
    expect(lastFilter("filters/list_photos")).toContain('"album_folder"');
  });
});
