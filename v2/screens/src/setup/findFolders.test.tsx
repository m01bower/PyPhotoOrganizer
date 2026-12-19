/** CC-083: "We can't find your folders" at start: one Find it… finds all four; a folder still missing is asked for by itself. */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { FolderSearch, MissingFolder } from "../api/types";
import { App } from "../App";
import { fakeEngine, type FakeEngine } from "../test/fakeEngine";

const OLD = "/home/you/PyPhotoOrganizer";
const NEW = "/home/you/Mina foton";
const KINDS = [["archive", "PhotoVault"], ["video", "VideoVault"], ["prior_revision", "PhotoRevisions"], ["delete_vault", "DeletedVault"]] as const;
let engine: FakeEngine;
let lost: MissingFolder[];
let elsewhere: boolean;

function search(folder: string): FolderSearch {
  const folders = lost.map((m) => {
    const here = folder === NEW && !(elsewhere && m.kind === "delete_vault");
    const alone = folder === "/media/big/Raderade" && m.kind === "delete_vault";
    return { ...m, found_path: here ? `${NEW}/${m.name}` : alone ? folder : null, found_by: here || alone ? ("marker" as const) : null, problem: null };
  });
  const found = folders.filter((f) => f.found_path).length;
  return { folder, folders, found, still_missing: folders.length - found };
}

beforeEach(() => {
  engine = fakeEngine(3);
  elsewhere = false;
  lost = KINDS.map(([kind, name], i) => ({ root_id: i + 1, kind, name, last_path: `${OLD}/${name}` }));
  engine.on("storage/list_missing_folders", () => lost);
  engine.on("storage/preview_find_folders", (p) => search(String(p.folder)));
  engine.on("storage/set_found_folders", (p) => {
    const s = search(String(p.folder));
    const got = new Set(s.folders.filter((f) => f.found_path).map((f) => f.root_id));
    lost = lost.filter((m) => !got.has(m.root_id));
    return s;
  });
});
afterEach(() => {
  engine.restore();
  delete (window as unknown as { pyphotoDesktop?: unknown }).pyphotoDesktop;
});

function picks(...folders: string[]) {
  const pickFolder = vi.fn(async () => folders.shift() ?? null);
  (window as unknown as { pyphotoDesktop: unknown }).pyphotoDesktop = { pickFolder };
  return pickFolder;
}

/** CC-078: every folder choice is confirmed first ("Is this the right folder?"). */
const confirmYes = async () => fireEvent.click(await screen.findByRole("button", { name: /^Yes, use this folder/ }));

describe("We can't find your folders", () => {
  it("comes before the photos, and one Find it… finds all four from the renamed folder", async () => {
    picks(NEW);
    render(<App />);
    const page = await screen.findByRole("main", { name: "Find your folders" });
    expect(within(page).getByText("We can't find your folders")).toBeInTheDocument();
    expect(within(page).getByText(`${OLD}/PhotoVault`)).toBeInTheDocument();          // where it was
    expect(screen.queryByRole("gridcell")).toBeNull();
    fireEvent.click(within(page).getByRole("button", { name: /^Find it…$/ }));
    await confirmYes();
    expect(await within(page).findByText(`${NEW}/PhotoVault`)).toBeInTheDocument();
    expect(within(page).getAllByText(/recognised by the note PyPhotoOrganizer keeps in it/)).toHaveLength(4);
    expect(engine.callsTo("storage/set_found_folders")).toHaveLength(0);                 // only looked so far
    fireEvent.click(within(page).getByRole("button", { name: "Use these folders" }));
    await screen.findByRole("gridcell", { name: /IMG_1001/ });
    expect(engine.callsTo("storage/set_found_folders")[0].folder).toBe(NEW);
    expect(await screen.findByText(/Your folders are found again/)).toBeInTheDocument();
  });

  it("asks only for a folder that was put somewhere else, with its own Find it…", async () => {
    elsewhere = true;
    picks(NEW, "/media/big/Raderade");
    render(<App />);
    const page = await screen.findByRole("main", { name: "Find your folders" });
    fireEvent.click(within(page).getByRole("button", { name: /^Find it…$/ }));
    await confirmYes();
    fireEvent.click(await within(page).findByRole("button", { name: "Use these folders" }));
    expect(await within(page).findByText(/One is still missing/)).toBeInTheDocument();
    const list = within(page).getByRole("list", { name: "Missing folders" });
    expect(within(list).getAllByRole("listitem")).toHaveLength(1);
    expect(within(list).getByText("DeletedVault")).toBeInTheDocument();
    fireEvent.click(within(page).getByRole("button", { name: /^Find it…$/ }));
    await confirmYes();
    fireEvent.click(await within(page).findByRole("button", { name: "Use these folders" }));
    await screen.findByRole("gridcell", { name: /IMG_1001/ });
  });

  it("says so in plain words when nothing is found there, and Not now goes on to the photos", async () => {
    picks("/home/you/Downloads");
    render(<App />);
    const page = await screen.findByRole("main", { name: "Find your folders" });
    fireEvent.click(within(page).getByRole("button", { name: /^Find it…$/ }));
    await confirmYes();
    expect(await within(page).findByRole("alert")).toHaveTextContent("None of your folders are in /home/you/Downloads");
    fireEvent.click(within(page).getByRole("button", { name: "Not now" }));
    await waitFor(() => expect(screen.queryByRole("main", { name: "Find your folders" })).toBeNull());
    await screen.findByRole("gridcell", { name: /IMG_1001/ });
  });
});
