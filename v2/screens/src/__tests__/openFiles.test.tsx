/**
 * Open a photo's files in the system viewer "just to check things" (operator, 2026-12-18; CC-056): the
 * right-click menu and the Details panel's Information section offer Open original, Show original in
 * folder, Open archive copy and Show archive copy in folder in the desktop app; the page passes only the
 * photo, which file and how, never a path; a missing original is explained, naming its folder; in the
 * browser the items are not there.
 */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import type { PhotoFiles } from "../api/types";
import { fakeEngine, photo, type FakeEngine } from "../test/fakeEngine";

let engine: FakeEngine;
let files: PhotoFiles;
const openPhotoFile = vi.fn(async () => ({ ok: true }));

function filesOf(id: number, extra: Partial<PhotoFiles> = {}): PhotoFiles {
  return {
    photo_id: id,
    original: { path: `/media/phone/DCIM/IMG_${1000 + id}.jpg`, folder: "/media/phone/DCIM", exists: true, root: null, disk_name: null },
    copy: { path: `/archive/2019/06/14/IMG_${1000 + id}.jpg`, folder: "/archive/2019/06/14", exists: true, root: "/archive", disk_name: "Archive disk A" },
    copy_place: "archive",
    ...extra,
  };
}

beforeEach(() => {
  localStorage.clear();
  localStorage.setItem("pyphoto.folds", JSON.stringify({ "d.file": true }));
  engine = fakeEngine(3);
  files = filesOf(1);
  engine.on("archive/get_photo_files", (p) => ({ ...files, photo_id: p.photo_id }));
  openPhotoFile.mockClear();
  (window as unknown as { pyphotoDesktop: unknown }).pyphotoDesktop = { openPhotoFile };
});
afterEach(() => {
  engine.restore();
  delete (window as unknown as { pyphotoDesktop?: unknown }).pyphotoDesktop;
});

const cell = (n: number) => screen.getByRole("gridcell", { name: new RegExp(`IMG_100${n}`) });
const menu = () => document.querySelector(".popover.context") as HTMLElement;
async function start() {
  render(<App />);
  await screen.findByRole("gridcell", { name: /IMG_1001/ });
}
/** The file links are in the right panel's Information section, folded at first (CC-073). */
async function details() {
  fireEvent.click(cell(1));
  fireEvent.click(await screen.findByRole("button", { name: "Information" }));
  return screen.findByRole("group", { name: "Open the photo's files" });
}

describe("the right-click menu", () => {
  it("opens and shows the original and the archive copy, passing only the photo", async () => {
    await start();
    const cases: [string, object][] = [
      ["Open original", { which: "original", how: "open" }],
      ["Show original in folder", { which: "original", how: "folder" }],
      ["Open archive copy", { which: "archive", how: "open" }],
      ["Show archive copy in folder", { which: "archive", how: "folder" }],
    ];
    for (const [label, want] of cases) {
      fireEvent.contextMenu(cell(2));
      fireEvent.click(await within(menu()).findByRole("button", { name: label }));
      await waitFor(() => expect(openPhotoFile).toHaveBeenLastCalledWith({ photoId: 2, ...want }));
    }
    expect(openPhotoFile).toHaveBeenCalledTimes(4);
    for (const call of openPhotoFile.mock.calls as unknown as unknown[][]) expect(JSON.stringify(call)).not.toMatch(/\/media|\/archive/);
    expect(engine.callsTo("archive/get_photo_files").every((p) => p.photo_id === 2)).toBe(true);
  });

  it("names the copy in the delete vault", async () => {
    files = filesOf(1, { copy_place: "vault" });
    await start();
    fireEvent.contextMenu(cell(1));
    expect(await within(menu()).findByRole("button", { name: "Open copy in delete vault" })).toBeInTheDocument();
    expect(within(menu()).getByRole("button", { name: "Show copy in delete vault in folder" })).toBeInTheDocument();
  });

  it("says where the original was when it is gone, and does not ask the desktop", async () => {
    files = filesOf(1, { original: { path: "/media/phone/DCIM/IMG_1001.jpg", folder: "/media/phone/DCIM", exists: false, root: null, disk_name: null } });
    await start();
    fireEvent.contextMenu(cell(1));
    fireEvent.click(await within(menu()).findByRole("button", { name: "Open original" }));
    expect(await screen.findByText("The original is no longer at /media/phone/DCIM, or that drive isn't connected.")).toBeInTheDocument();
    expect(openPhotoFile).not.toHaveBeenCalled();
  });

  it("is not offered for several photos", async () => {
    await start();
    fireEvent.click(cell(1));
    fireEvent.click(cell(2), { ctrlKey: true });
    fireEvent.contextMenu(cell(2));
    expect(within(menu()).getByRole("button", { name: /^Export…/ })).toBeInTheDocument();
    expect(within(menu()).queryByRole("button", { name: "Open original" })).toBeNull();
  });

  it("is not offered in the browser, with no desktop app", async () => {
    delete (window as unknown as { pyphotoDesktop?: unknown }).pyphotoDesktop;
    await start();
    fireEvent.contextMenu(cell(1));
    expect(within(menu()).getByRole("button", { name: /^Export…/ })).toBeInTheDocument();
    expect(within(menu()).queryByRole("button", { name: "Open original" })).toBeNull();
    expect(engine.callsTo("archive/get_photo_files")).toEqual([]);
  });
});

describe("an album's photos (the shared grid controls)", () => {
  it("have the same items on their right-click menu", async () => {
    const venice = { album_id: 4, name: "Venice", parent_id: null, membership: "hand_picked", group_by: [], write_tags: true,
      is_protected: false, is_pinned: false, export_enabled: false, export_shape: "one_folder", target_type: null, owner_id: 1,
      photo_count: 3, shared_with: [], has_children: false, path: ["Venice"], photo_count_with_sub_albums: 3 };
    engine.on("albums/list_albums", (p) => ({ items: p.parent_id ? [] : [venice], next_cursor: "", total: p.parent_id ? 0 : 1 }));
    engine.on("albums/get_album", () => ({ ...venice, rules: null, suggest_filter_id: null, sort: [], tag_mode: "album_path", tag_path: null,
      is_folder_tree: false, holiday_key: null, export_root_id: null, target_ref: null, copy_name_mode: "archive", copy_name_template: null,
      sync_deletions: false, last_refresh: null }));
    engine.on("albums/list_album_photos", () => ({ items: [], next_cursor: "", total: 0 }));
    engine.on("albums/list_recent_albums", () => ({ items: [], next_cursor: "", total: 0 }));
    engine.on("settings/list_people", () => []);
    engine.on("filters/list_photos", () => ({ items: [1, 2, 3].map((i) => photo(i)), next_cursor: "", total: 3 }));
    await start();
    fireEvent.click(within(screen.getByRole("navigation", { name: "Places" })).getByRole("button", { name: "Albums" }));
    const region = await screen.findByRole("region", { name: "Albums" });
    fireEvent.click(await within(region).findByText("Venice"));
    await screen.findByLabelText("Album settings");
    const opened = screen.getByRole("region", { name: "Albums" });
    fireEvent.contextMenu(await within(opened).findByRole("gridcell", { name: /IMG_1003/ }));
    fireEvent.click(await within(await screen.findByRole("menu")).findByRole("button", { name: "Open archive copy" }));
    await waitFor(() => expect(openPhotoFile).toHaveBeenLastCalledWith({ photoId: 3, which: "archive", how: "open" }));
  });
});

describe("the Details panel's file section", () => {
  it("has the four links, and they pass only the photo", async () => {
    await start();
    const links = await details();
    fireEvent.click(within(links).getByRole("button", { name: "Open original" }));
    await waitFor(() => expect(openPhotoFile).toHaveBeenLastCalledWith({ photoId: 1, which: "original", how: "open" }));
    fireEvent.click(within(links).getByRole("button", { name: "Show archive copy in folder" }));
    await waitFor(() => expect(openPhotoFile).toHaveBeenLastCalledWith({ photoId: 1, which: "archive", how: "folder" }));
    expect(within(links).getByRole("button", { name: "Show original in folder" })).toBeInTheDocument();
    expect(within(links).getByRole("button", { name: "Open archive copy" })).toBeInTheDocument();
  });

  it("notes a missing original, naming its folder", async () => {
    files = filesOf(1, { original: { path: "/media/phone/DCIM/IMG_1001.jpg", folder: "/media/phone/DCIM", exists: false, root: null, disk_name: null } });
    await start();
    const links = await details();
    expect(await within(links).findByText("The original is no longer at /media/phone/DCIM, or that drive isn't connected.")).toBeInTheDocument();
  });

  it("explains a file the desktop found gone after all", async () => {
    openPhotoFile.mockResolvedValueOnce({ ok: false, reason: "missing" } as never);
    await start();
    const links = await details();
    fireEvent.click(within(links).getByRole("button", { name: "Open archive copy" }));
    expect(await screen.findByText("The archive copy is no longer at /archive/2019/06/14, or that drive isn't connected.")).toBeInTheDocument();
  });

  it("is not shown in the browser", async () => {
    delete (window as unknown as { pyphotoDesktop?: unknown }).pyphotoDesktop;
    await start();
    fireEvent.click(cell(1));
    fireEvent.click(await screen.findByRole("button", { name: "Information" }));
    expect(await screen.findByText("Camera")).toBeInTheDocument();
    expect(screen.queryByRole("group", { name: "Open the photo's files" })).toBeNull();
  });
});
