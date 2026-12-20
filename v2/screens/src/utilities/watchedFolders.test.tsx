import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import type { JobStatus, Utility, WatchedFolder, WatchedFolders } from "../api/types";
import { NoticeArea, NoticeProvider } from "../state/notices";
import { FakeError, fakeEngine, type FakeEngine } from "../test/fakeEngine";
import { UtilitiesWindow } from "./UtilitiesWindow";
import { MOVE_WARNING } from "./WatchedFolders";
import { yesThisFolder } from "../test/folderConfirm";

const page = <T,>(items: T[]) => ({ items, next_cursor: "", total: items.length });

function util(key: Utility["utility"], name: string, group: Utility["group"], extra: Partial<Utility> = {}): Utility {
  return {
    utility: key, name, group, description: `${name} does its work.`, owner: "test", can_run: true, can_schedule: true,
    has_preview: false, feature: null, last_job_id: null, last_run: null, last_state: null, found_problems: false, ...extra,
  };
}

function folder(extra: Partial<WatchedFolder> = {}): WatchedFolder {
  return {
    watch_id: 1, root_id: 21, name: "Old Bower Pictures", folder: "/home/me/Old Bower Pictures", is_reachable: true,
    new_photo_count: 12, album_mode: "folder_tree", album_id: 5, album_name: "Old Bower Pictures", album_clash: null,
    originals: "copy", owner_id: 1, review_first: true, run_when: "schedule", enabled: true,
    last_run: "2026-12-18T02:00:00Z",
    last_run_words: "12 new photos from 'Xmas/2026' added to Old Bower Pictures › Xmas › 2026.", ...extra,
  };
}

let engine: FakeEngine;
let watched: WatchedFolders;

beforeEach(() => {
  engine = fakeEngine();
  watched = {
    folders: [folder()], review_available: true, last_job_id: 4, last_run: "2026-12-18T02:00:00Z",
    last_run_words: ["12 new photos from 'Xmas/2026' added to Old Bower Pictures › Xmas › 2026."],
  };
  engine.on("utilities/list_utilities", () => page([
    util("watched_folders", "Watched folders", "Import"),
    util("backup_database", "Back up the database", "Export and backup"),
  ]));
  engine.on("utilities/list_schedules", () => page([]));
  engine.on("imports/list_watched_folders", () => watched);
  engine.on("settings/list_people", () => [
    { person_id: 1, name: "Me", is_operator: true, created: "" }, { person_id: 2, name: "Anna", is_operator: false, created: "" },
  ]);
  engine.on("albums/list_album_targets", () => [
    { album_id: 7, name: "Scans", parent_id: null, path: [], depth: 0, membership: "hand_picked", is_folder_tree: false, is_protected: false, add_by: "hand_picked", tags: [], reason: null },
  ]);
  engine.on("imports/update_watched_folder", (p) => {
    const f = { ...watched.folders[0], ...(p.changes as Partial<WatchedFolder>) };
    watched = { ...watched, folders: [f] };
    return f;
  });
  engine.on("jobs/get_job", (p) => ({
    job_id: p.job_id, type: "auto_import", state: "succeeded", progress_done: 1, progress_total: 1, message: null,
    result: { changed: 12, failed: [] }, errors: [], created: "", started: "", finished: "",
  }) as JobStatus);
});
afterEach(() => engine.restore());

function show(start: Utility["utility"]) {
  render(
    <NoticeProvider>
      <UtilitiesWindow start={start} onOpenImportHistory={() => undefined} onClose={() => undefined} />
      <NoticeArea />
    </NoticeProvider>,
  );
}

describe("Utilities › Watched folders (CC-077)", () => {
  it("lists the watched folders at the top with their choices, then Run now and the last run in words", async () => {
    show("watched_folders");
    const card = await screen.findByRole("article", { name: "Watched folder Old Bower Pictures" });
    expect(within(card).getByText("/home/me/Old Bower Pictures")).toBeInTheDocument();
    expect(within(card).getByText(/12 new photos waiting to be brought in/)).toBeInTheDocument();
    expect(within(card).getByRole("radio", { name: /Make it a folder-tree album/ })).toBeChecked();
    expect(within(card).getByRole("radio", { name: /Wait for my approval/ })).toBeChecked();
    expect(within(card).getByRole("radio", { name: /Copy/ })).toBeChecked();
    expect(within(card).getByRole("switch", { name: "On" })).toHaveAttribute("aria-checked", "true");
    const last = screen.getByLabelText("The last run");
    expect(within(last).getByText("12 new photos from 'Xmas/2026' added to Old Bower Pictures › Xmas › 2026.")).toBeInTheDocument();
    // the list comes before Run now
    const list = screen.getByRole("region", { name: "Your watched folders" });
    const run = screen.getByRole("region", { name: "Run the watched folders" });
    expect(list.compareDocumentPosition(run) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.getAllByRole("button", { name: /Run now/ })).toHaveLength(1);
  });

  it("shows each person and each album once", async () => {
    engine.on("albums/list_album_targets", () => [
      { album_id: 7, name: "Holiday", parent_id: null, path: ["Holiday"], depth: 0, membership: "hand_picked", is_folder_tree: false, is_protected: false, add_by: "hand_picked", tags: [], reason: null },
      { album_id: 8, name: "Spain", parent_id: 7, path: ["Holiday", "Spain"], depth: 1, membership: "hand_picked", is_folder_tree: false, is_protected: false, add_by: "hand_picked", tags: [], reason: null },
    ]);
    watched = { ...watched, folders: [folder({ album_mode: "album", album_id: 7, album_name: "Holiday" })] };
    show("watched_folders");
    const card = await screen.findByRole("article", { name: "Watched folder Old Bower Pictures" });
    expect(await within(card).findByRole("option", { name: "Holiday › Spain" })).toBeInTheDocument();
    expect(within(card).getByRole("option", { name: "Holiday" })).toBeInTheDocument();
    expect(await within(card).findByRole("option", { name: "Me" })).toBeInTheDocument();
    expect(within(card).queryByText(/\(me\)/)).toBeNull();
  });

  it("each choice saves at once: Move shows its warning, owner, when, and Paused keeps the choices", async () => {
    show("watched_folders");
    const card = await screen.findByRole("article", { name: "Watched folder Old Bower Pictures" });
    fireEvent.click(within(card).getByRole("radio", { name: "Move" }));
    expect(await within(card).findByText(new RegExp(MOVE_WARNING.replace(/[.?]/g, "\\$&")))).toBeInTheDocument();
    fireEvent.change(within(card).getByLabelText("Whose photos Old Bower Pictures holds"), { target: { value: "2" } });
    fireEvent.click(within(card).getByRole("radio", { name: /Only when I click Run now/ }));
    fireEvent.click(within(card).getByRole("switch", { name: "On" }));
    await waitFor(() => expect(engine.callsTo("imports/update_watched_folder")).toHaveLength(4));
    expect(engine.callsTo("imports/update_watched_folder").map((c) => c.changes)).toEqual([
      { originals: "move" }, { owner_id: 2 }, { run_when: "manual" }, { enabled: false },
    ]);
    expect(await within(card).findByRole("switch", { name: "Paused" })).toBeInTheDocument();
  });

  it("an album picked from the list; a name clash asks before adding to that album", async () => {
    show("watched_folders");
    const card = await screen.findByRole("article", { name: "Watched folder Old Bower Pictures" });
    fireEvent.change(within(card).getByLabelText("Album the new photos of Old Bower Pictures go to"), { target: { value: "7" } });
    await waitFor(() => expect(engine.callsTo("imports/update_watched_folder")[0].changes).toEqual({ album_mode: "album", album_id: 7 }));
    engine.on("imports/update_watched_folder", (p) => {
      const c = p.changes as Record<string, unknown>;
      if (c.album_mode === "folder_tree" && c.album_id === undefined)
        throw new FakeError(409, "CONFLICT", "An album called Trips already exists", { album_id: 3, name: "Trips", root_id: 21 });
      return watched.folders[0];
    });
    fireEvent.click(within(card).getByRole("radio", { name: /Make it a folder-tree album/ }));
    fireEvent.click(await within(card).findByRole("button", { name: "Add them to Trips" }));
    await waitFor(() => expect(engine.callsTo("imports/update_watched_folder").at(-1)?.changes).toEqual({ album_mode: "folder_tree", album_id: 3 }));
  });

  it("wait for approval while it is switched off explains instead of saving", async () => {
    watched = { ...watched, review_available: false, folders: [folder({ review_first: false })] };
    show("watched_folders");
    const card = await screen.findByRole("article", { name: "Watched folder Old Bower Pictures" });
    fireEvent.click(within(card).getByRole("radio", { name: /Wait for my approval/ }));
    expect(await screen.findByText(/Wait for my approval is off/)).toBeInTheDocument();
    expect(engine.callsTo("imports/update_watched_folder")).toEqual([]);
  });

  it("Add a watched folder, and Run now starts the utility", async () => {
    engine.on("imports/add_watched_folder", (p) => folder({ watch_id: 2, name: "Scans", folder: p.folder as string }));
    engine.on("utilities/start_utility", () => 9);
    show("watched_folders");
    await screen.findByRole("article", { name: "Watched folder Old Bower Pictures" });
    fireEvent.change(screen.getByLabelText("Folder to watch"), { target: { value: "/home/me/Scans" } });
    fireEvent.click(screen.getByRole("button", { name: /Add a watched folder/ }));
    await waitFor(() => expect(engine.callsTo("imports/add_watched_folder")).toEqual([{ folder: "/home/me/Scans", changes: null }]));
    fireEvent.click(screen.getByRole("button", { name: /Run now/ }));
    await waitFor(() => expect(engine.callsTo("utilities/start_utility")).toEqual([{ utility: "watched_folders", options: {} }]));
  });

  it("with nothing watched yet, says so and Run now explains", async () => {
    watched = { ...watched, folders: [], last_run_words: [], last_run: null, last_job_id: null };
    show("watched_folders");
    expect(await screen.findByText("No folders are watched yet")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Run now/ }));
    expect(await screen.findByText(/Add a watched folder first/)).toBeInTheDocument();
    expect(engine.callsTo("utilities/start_utility")).toEqual([]);
  });
});

describe("Utilities › Back up the database with no backup folder (CC-077)", () => {
  it("asks where the backup goes instead of an error, then runs", async () => {
    let chosen = false;
    engine.on("utilities/start_utility", () => {
      if (!chosen) throw new FakeError(412, "PRECONDITION_FAILED", "There is no backup folder yet", { reason: "no_backup_root" });
      return 11;
    });
    engine.on("backup/get_backup_suggestion", () => ({
      folder: "/media/me/Passport/PyPhotoOrganizer-Backup", other_disk: true, free_bytes: 9e11, words: "", why: "",
    }));
    engine.on("backup/check_backup_place", (p) => ({ folder: p.location, exists: false, same_disk: false, warning: null, problem: null, free_bytes: 1, backup_here: false, whole_disk: false }));
    engine.on("backup/set_backup_place", () => {
      chosen = true;
      return { state: "never_run" };
    });
    show("backup_database");
    fireEvent.click(await screen.findByRole("button", { name: /Run now/ }));
    const ask = await screen.findByRole("dialog", { name: "Where should your backup go?" });
    expect(screen.queryByText(/There is no backup folder yet/)).toBeNull();
    fireEvent.click(await within(ask).findByRole("button", { name: "Use this place" }));
    await yesThisFolder();
    await waitFor(() => expect(engine.callsTo("utilities/start_utility")).toHaveLength(2));
    expect(screen.queryByRole("dialog", { name: "Where should your backup go?" })).toBeNull();
  });
});
