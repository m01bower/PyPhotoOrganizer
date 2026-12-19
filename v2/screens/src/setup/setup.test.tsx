/** CC-059: the first-start Setup screen: one base folder, four folders under it, one button that works. */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { SetupFolder, SetupFolderCheck } from "../api/types";
import { App } from "../App";
import { NoticeArea, NoticeProvider } from "../state/notices";
import { FakeError, fakeEngine, type FakeEngine } from "../test/fakeEngine";
import { parentOf, joinPath, SetupScreen } from "./SetupScreen";
import { yesThisFolder } from "../test/folderConfirm";

const BASE = "/home/you/PyPhotoOrganizer";
const DB_DIR = "/home/you/PyPhotoOrganizer-DB";
const NAMES = ["PhotoVault", "VideoVault", "PhotoRevisions", "DeletedVault"];
let engine: FakeEngine;
/** Folders that are there already, by path: [files, folders]. */
let there: Record<string, [number, number]>;
let problems: Record<string, string>;

function checked(f: SetupFolder): SetupFolderCheck {
  const held = there[f.path];
  return {
    kind: f.kind, name: f.name, path: f.path, exists: !!held, files: held?.[0] ?? 0, folders: held?.[1] ?? 0, counted_all: true,
    free_bytes: 400 * 1024 ** 3, problem: problems[f.path] ?? null, in_use: false, there: !!held,
  };
}

const DB = { path: "/home/you/.config/PyPhotoOrganizer/PyPhotoOrganizer.pyphoto.db", folder: "/home/you/.config/PyPhotoOrganizer", suggested: DB_DIR, can_move: true, why_not: null };
const IN_PHOTOS = "The database can't go inside a photo folder: cleaning, moving or syncing photos could damage it";

function dbChecked(folder: string, photos: string[]) {
  const inside = photos.some((p) => folder === p || folder.startsWith(`${p}/`));
  return { folder, path: `${folder}/PyPhotoOrganizer.pyphoto.db`, exists: false, free_bytes: 400 * 1024 ** 3,
    problem: inside ? IN_PHOTOS : folder.startsWith("//") ? "The database can't go on a network share: a share that drops or syncs could damage it" : null,
    same: folder === DB.folder };
}

const defaults = (base = BASE): SetupFolder[] =>
  (["archive", "video", "prior_revision", "delete_vault"] as const).map((kind, i) => ({ kind, name: NAMES[i], path: `${base}/${NAMES[i]}` }));

beforeEach(() => {
  engine = fakeEngine(0);
  there = {};
  problems = {};
  engine.on("storage/get_setup", () => ({ needed: true, archived_files: 0, base: BASE, folders: defaults().map(checked), database: DB }));
  engine.on("storage/preview_setup", (p) => (p.folders as SetupFolder[]).map(checked));
  engine.on("storage/set_up_folders", () => []);
  engine.on("backup/get_backup_suggestion", () => ({
    folder: "/media/me/Passport/PyPhotoOrganizer-Backup", name: "PyPhotoOrganizer-Backup", disk: "/media/me/Passport", other_disk: true, free_bytes: 9e11, words: "", why: "",
  }));
  engine.on("backup/set_backup_later", () => ({}));
  engine.on("storage/preview_database_place", (p) => dbChecked(String(p.folder), (p.photo_folders as string[]) ?? []));
  engine.on("storage/set_database_place", (p) => ({ path: `${p.folder}/PyPhotoOrganizer.pyphoto.db`, restarting: false }));
});
afterEach(() => {
  engine.restore();
  delete (window as unknown as { pyphotoDesktop?: unknown }).pyphotoDesktop;
});

async function laterIsThere() {
  await screen.findByRole("button", { name: "Later" });
}

/** The last step, "Where should your backup go?" (CC-077): Later. */
async function laterForTheBackup() {
  fireEvent.click(await screen.findByRole("button", { name: "Later" }));
}

function shown(onDone = vi.fn(), onLater = vi.fn()) {
  render(
    <NoticeProvider>
      <SetupScreen onDone={onDone} onLater={onLater} />
      <NoticeArea />
    </NoticeProvider>,
  );
  return { onDone, onLater };
}

const rowOf = (name: RegExp) => within(screen.getByRole("list", { name: "The four folders" })).getByRole("listitem", { name });

describe("the Setup screen", () => {
  it("keeps every card to two lines, with the buttons in a footer that stays in view", async () => {
    shown();
    const row = await screen.findByRole("listitem", { name: /^PhotoVault/ });
    expect(row.querySelectorAll(".setup-line")).toHaveLength(2);
    expect(within(row).getByText("Your photos, in year, month and day folders")).toHaveAttribute("title", "Your photos, in year, month and day folders");
    const footer = screen.getByRole("button", { name: "Set up and start" }).closest("footer");
    expect(footer).toHaveClass("setup-footer");
    expect(within(footer as HTMLElement).getByRole("button", { name: "Change names or places" })).toBeInTheDocument();
  });

  it("suggests a base folder and the four folders, and Set up and start just works", async () => {
    const { onDone } = shown();
    expect(await screen.findByRole("heading", { name: "Welcome to PyPhotoOrganizer" })).toBeInTheDocument();
    await waitFor(() => expect(screen.getByLabelText("Base folder")).toHaveValue(BASE));
    for (const n of NAMES) expect(screen.getByText(`${BASE}/${n}`)).toBeInTheDocument();
    expect(within(rowOf(/^PhotoVault/)).getByText("New folder · 400 GB free")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Set up and start" }));
    await laterForTheBackup();
    await waitFor(() => expect(onDone).toHaveBeenCalled());
    expect(engine.callsTo("storage/set_up_folders")).toEqual([{ folders: defaults(), use_anyway: [] }]);
    expect(engine.callsTo("storage/set_database_place")).toEqual([{ folder: DB_DIR }]);
  });

  it("a typed base folder moves all four", async () => {
    const { onDone } = shown();
    await waitFor(() => expect(screen.getByLabelText("Base folder")).toHaveValue(BASE));
    fireEvent.change(screen.getByLabelText("Base folder"), { target: { value: "/media/big/Family" } });
    expect(await screen.findByText("/media/big/Family/VideoVault")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Set up and start" }));
    await laterForTheBackup();
    await waitFor(() => expect(onDone).toHaveBeenCalled());
    expect(engine.callsTo("storage/set_up_folders")[0].folders).toEqual(defaults("/media/big/Family"));
  });

  it("Change names or places renames a folder and puts another one somewhere else", async () => {
    const { onDone } = shown();
    await waitFor(() => expect(screen.getByLabelText("Base folder")).toHaveValue(BASE));
    fireEvent.click(screen.getByRole("button", { name: "Change names or places" }));
    fireEvent.change(screen.getByLabelText("Name of the photo archive folder"), { target: { value: "Family photos" } });
    fireEvent.change(screen.getByLabelText("Where the videos folder goes"), { target: { value: "/media/other disk" } });
    expect(await screen.findByText(`${BASE}/Family photos`)).toBeInTheDocument();
    expect(screen.getByText("/media/other disk/VideoVault")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Set up and start" }));
    await laterForTheBackup();
    await waitFor(() => expect(onDone).toHaveBeenCalled());
    const sent = engine.callsTo("storage/set_up_folders")[0].folders as SetupFolder[];
    expect(sent[0]).toEqual({ kind: "archive", name: "Family photos", path: `${BASE}/Family photos` });
    expect(sent[1]).toEqual({ kind: "video", name: "VideoVault", path: "/media/other disk/VideoVault" });
  });

  it("Back inside the base folder puts a moved folder back", async () => {
    shown();
    await waitFor(() => expect(screen.getByLabelText("Base folder")).toHaveValue(BASE));
    fireEvent.click(screen.getByRole("button", { name: "Change names or places" }));
    fireEvent.change(screen.getByLabelText("Where the videos folder goes"), { target: { value: "/media/other disk" } });
    expect(await screen.findByText("/media/other disk/VideoVault")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Back inside the base folder" }));
    expect(await screen.findByText(`${BASE}/VideoVault`)).toBeInTheDocument();
  });

  it("with the desktop app, each folder has its own folder picker, and picking the folder itself is understood", async () => {
    const pickFolder = vi.fn().mockResolvedValueOnce("/media/big/VideoVault").mockResolvedValueOnce("/mnt/disk2");
    (window as unknown as { pyphotoDesktop: unknown }).pyphotoDesktop = { pickFolder };
    shown();
    await waitFor(() => expect(screen.getByLabelText("Base folder")).toHaveValue(BASE));
    fireEvent.click(screen.getByRole("button", { name: "Change names or places" }));
    fireEvent.click(within(rowOf(/^VideoVault/)).getByRole("button", { name: /Put it somewhere else/ }));
    // the exact folder is shown before anything is used (CC-078): the VideoVault picked, not one inside it
    expect(await screen.findByTestId("folder-confirm-path")).toHaveTextContent(/^\/media\/big\/VideoVault$/);
    await yesThisFolder();
    expect(await screen.findByText("/media/big/VideoVault")).toBeInTheDocument();       // not /media/big/VideoVault/VideoVault
    fireEvent.click(within(rowOf(/^DeletedVault/)).getByRole("button", { name: /Put it somewhere else/ }));
    expect(await screen.findByTestId("folder-confirm-path")).toHaveTextContent(/^\/mnt\/disk2\/DeletedVault$/);
    await yesThisFolder();
    expect(await screen.findByText("/mnt/disk2/DeletedVault")).toBeInTheDocument();
    expect(pickFolder).toHaveBeenCalledTimes(2);
  });

  it("asks before using a folder that already holds files: Use it anyway", async () => {
    there[`${BASE}/PhotoVault`] = [1234, 12];
    const { onDone } = shown();
    expect(await screen.findByText(/Already there with 1,234 files: you will be asked first/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Set up and start" }));
    const ask = await screen.findByRole("alertdialog", { name: "This folder is not empty" });
    expect(within(ask).getByRole("heading", { name: "PhotoVault already has 1,234 files in it" })).toBeInTheDocument();
    expect(engine.callsTo("storage/set_up_folders")).toEqual([]);                      // nothing before the answer
    fireEvent.click(within(ask).getByRole("button", { name: "Use it anyway" }));
    await laterForTheBackup();
    await waitFor(() => expect(onDone).toHaveBeenCalled());
    expect(engine.callsTo("storage/set_up_folders")[0].use_anyway).toEqual(["archive"]);
  });

  it("asks before using a folder that already holds files: Choose another sets up nothing", async () => {
    there[`${BASE}/VideoVault`] = [0, 3];
    const { onDone } = shown();
    await screen.findByText(/Already there with 3 folders: you will be asked first/);
    fireEvent.click(screen.getByRole("button", { name: "Set up and start" }));
    const ask = await screen.findByRole("alertdialog");
    expect(within(ask).getByRole("heading", { name: "VideoVault already has 3 folders in it" })).toBeInTheDocument();
    fireEvent.click(within(ask).getByRole("button", { name: "Choose another" }));
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(await screen.findByLabelText("Where the videos folder goes")).toBeInTheDocument();   // the choices are open
    expect(screen.getByRole("alert")).toHaveTextContent("Choose another place for VideoVault");
    expect(engine.callsTo("storage/set_up_folders")).toEqual([]);
    expect(onDone).not.toHaveBeenCalled();
  });

  it("a folder that cannot be used says why and nothing is set up", async () => {
    problems[`${BASE}/DeletedVault`] = "it cannot be written to";
    const { onDone } = shown();
    expect(await screen.findByText("Can't be used: it cannot be written to.", { exact: false })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Set up and start" }));
    await waitFor(() => expect(screen.getByText("DeletedVault: it cannot be written to.")).toBeInTheDocument());
    expect(engine.callsTo("storage/set_up_folders")).toEqual([]);
    expect(onDone).not.toHaveBeenCalled();
  });

  it("when making a folder fails, the screen says why and stays", async () => {
    engine.on("storage/set_up_folders", () => {
      throw new FakeError(502, "EXTERNAL_FAILED", "the folder PhotoVault could not be made at /x (No space left on device). Nothing was set up");
    });
    const { onDone } = shown();
    await waitFor(() => expect(screen.getByLabelText("Base folder")).toHaveValue(BASE));
    fireEvent.click(screen.getByRole("button", { name: "Set up and start" }));
    expect(await screen.findByText(/Nothing was set up: The folder PhotoVault could not be made at \/x \(No space left on device\)/)).toBeInTheDocument();
    expect(onDone).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Set up and start" })).toBeEnabled();
  });

  it("an empty base folder is asked for, not guessed", async () => {
    shown();
    await waitFor(() => expect(screen.getByLabelText("Base folder")).toHaveValue(BASE));
    fireEvent.change(screen.getByLabelText("Base folder"), { target: { value: "" } });
    fireEvent.click(screen.getByRole("button", { name: "Set up and start" }));
    expect(await screen.findByText("Choose a base folder first, or type its full path.")).toBeInTheDocument();
    expect(engine.callsTo("storage/set_up_folders")).toEqual([]);
  });

  it("paths are joined the way the computer writes them", () => {
    expect(joinPath("/home/you/", "PhotoVault")).toBe("/home/you/PhotoVault");
    expect(joinPath("D:\\Photos", "PhotoVault")).toBe("D:\\Photos\\PhotoVault");
    expect(parentOf("/media/big/VideoVault")).toBe("/media/big");
    expect(parentOf("D:\\VideoVault")).toBe("D:\\");
    expect(parentOf("/VideoVault")).toBe("/");
  });
});

describe("the database's place on the Setup screen", () => {
  it("defaults to a visible folder beside the base folder (<base>-DB), moved after the folders are made", async () => {
    engine.on("storage/set_database_place", (p) => ({ path: `${p.folder}/PyPhotoOrganizer.pyphoto.db`, restarting: true }));
    const { onDone } = shown();
    const row = await screen.findByRole("listitem", { name: /^Database/ });
    expect(await within(row).findByText(`${DB_DIR}/PyPhotoOrganizer.pyphoto.db`)).toBeInTheDocument();
    expect(within(row).getByText(/It moves here when you press Set up and start · \d+ GB free/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Set up and start" }));
    expect(await screen.findByText(/closes and opens again to move the database/)).toBeInTheDocument();
    expect(screen.getByText(`${DB_DIR}/PyPhotoOrganizer.pyphoto.db`)).toBeInTheDocument();
    const order = engine.calls.map((c) => c.fn).filter((f) => f === "storage/set_up_folders" || f === "storage/set_database_place");
    expect(order).toEqual(["storage/set_up_folders", "storage/set_database_place"]);
    expect(onDone).not.toHaveBeenCalled();
  });

  it("follows the base folder; inside the base folder it is allowed with a warning", async () => {
    shown();
    await waitFor(() => expect(screen.getByLabelText("Base folder")).toHaveValue(BASE));
    fireEvent.change(screen.getByLabelText("Base folder"), { target: { value: "/data/Family" } });
    const row = screen.getByRole("listitem", { name: /^Database \(kept apart from the photos\)/ });
    expect(await within(row).findByText("/data/Family-DB/PyPhotoOrganizer.pyphoto.db")).toBeInTheDocument();
    expect(within(row).queryByRole("note")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Change names or places" }));
    fireEvent.change(screen.getByLabelText("Folder for the database"), { target: { value: "/data/Family/Database" } });
    expect(await within(row).findByRole("note")).toHaveTextContent(
      "Inside the base folder. If you delete, rename or sync this folder, the database goes with it.");
  });

  it("refuses a place inside a photo folder and says why; nothing is set up", async () => {
    shown();
    await waitFor(() => expect(screen.getByLabelText("Base folder")).toHaveValue(BASE));
    fireEvent.click(screen.getByRole("button", { name: "Change names or places" }));
    fireEvent.change(screen.getByLabelText("Folder for the database"), { target: { value: `${BASE}/PhotoVault/db` } });
    const row = screen.getByRole("listitem", { name: /^Database/ });
    expect(await within(row).findByText(`Can't be used: ${IN_PHOTOS}.`)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Set up and start" }));
    expect(await screen.findByText(`Database: ${IN_PHOTOS}.`)).toBeInTheDocument();
    expect(engine.callsTo("storage/set_up_folders")).toEqual([]);
    expect(engine.callsTo("storage/set_database_place")).toEqual([]);
  });

  it("a database opened by name stays where it is and is not moved", async () => {
    engine.on("storage/get_setup", () => ({ needed: true, archived_files: 0, base: BASE, folders: defaults().map(checked),
      database: { ...DB, can_move: false, why_not: "this database was opened by name" } }));
    const { onDone } = shown();
    expect(await screen.findByText("It stays where it is: this database was opened by name.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Set up and start" }));
    await laterForTheBackup();
    await waitFor(() => expect(onDone).toHaveBeenCalled());
    expect(engine.callsTo("storage/set_database_place")).toEqual([]);
  });

  it("when the move is refused after the folders are made, it says so and goes on", async () => {
    engine.on("storage/set_database_place", () => {
      throw new FakeError(502, "EXTERNAL_FAILED", "the folder /x could not be made or written (Permission denied); the database stays where it is");
    });
    const { onDone } = shown();
    await waitFor(() => expect(screen.getByLabelText("Base folder")).toHaveValue(BASE));
    fireEvent.click(screen.getByRole("button", { name: "Set up and start" }));
    expect(await screen.findByText(/Your folders are set up, but the database could not be moved/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Go on to the photos" }));
    expect(onDone).toHaveBeenCalled();
  });
});

describe("Setup's last step: where the backup goes (CC-077)", () => {
  it("suggests another disk; Use this place shows the exact folder, and only Yes chooses it; no backup starts", async () => {
    engine.on("backup/check_backup_place", (p) => ({
      folder: p.location, exists: false, same_disk: false, warning: null, problem: null, free_bytes: 9e11, backup_here: false, whole_disk: false,
    }));
    engine.on("backup/set_backup_place", (p) => ({ state: "never_run", folder: p.location }));
    const { onDone } = shown();
    await waitFor(() => expect(screen.getByLabelText("Base folder")).toHaveValue(BASE));
    fireEvent.click(screen.getByRole("button", { name: "Set up and start" }));
    expect(await screen.findByRole("heading", { name: "Where should your backup go?" })).toBeInTheDocument();
    expect(screen.getByText("Keep a second copy on a different disk, so one broken disk can't lose your photos.")).toBeInTheDocument();
    expect(await screen.findByText("/media/me/Passport/PyPhotoOrganizer-Backup")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Use this place" }));
    expect(await screen.findByTestId("folder-confirm-path")).toHaveTextContent("/media/me/Passport/PyPhotoOrganizer-Backup");
    expect(screen.getByText("This folder is made when you say Yes.")).toBeInTheDocument();
    expect(engine.callsTo("backup/set_backup_place")).toEqual([]);
    await yesThisFolder();
    await waitFor(() => expect(onDone).toHaveBeenCalled());
    expect(engine.callsTo("backup/set_backup_place")).toEqual([
      { location: "/media/me/Passport/PyPhotoOrganizer-Backup", same_disk_ok: false, make_folder: false },
    ]);
    expect(engine.callsTo("backup/start_backup_now")).toEqual([]);
  });

  it("warns about the photos' own disk in the question, and Yes uses it anyway", async () => {
    engine.on("backup/get_backup_suggestion", () => ({ folder: null, name: "PyPhotoOrganizer-Backup", disk: null, other_disk: false, free_bytes: null, words: "No other disk is connected now.", why: "" }));
    engine.on("backup/check_backup_place", (p) => ({
      folder: p.location, exists: true, same_disk: true, warning: "This place is on the same disk as your photos.", problem: null, free_bytes: 1,
      backup_here: false, whole_disk: false,
    }));
    engine.on("backup/set_backup_place", (p) => ({ state: "never_run", folder: p.location }));
    const { onDone } = shown();
    await waitFor(() => expect(screen.getByLabelText("Base folder")).toHaveValue(BASE));
    fireEvent.click(screen.getByRole("button", { name: "Set up and start" }));
    expect(await screen.findByText("No other disk is connected now.")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Backup folder on this computer"), { target: { value: "/home/me/Backup" } });
    fireEvent.click(screen.getByRole("button", { name: /Choose a place/ }));
    expect(await screen.findByText("This place is on the same disk as your photos.")).toBeInTheDocument();
    expect(engine.callsTo("backup/set_backup_place")).toEqual([]);
    fireEvent.click(screen.getByRole("button", { name: "Yes, use this folder anyway" }));
    await waitFor(() => expect(onDone).toHaveBeenCalled());
    expect(engine.callsTo("backup/set_backup_place")).toEqual([{ location: "/home/me/Backup", same_disk_ok: true, make_folder: false }]);
  });

  it("a whole disk picked: the one folder it makes is shown, and made only with that button", async () => {
    (window as unknown as { pyphotoDesktop: unknown }).pyphotoDesktop = { pickFolder: vi.fn(async () => "/media/me/Windows-SSD") };
    engine.on("backup/check_backup_place", (p) => ({
      folder: `${p.location}/PyPhotoOrganizer-Backup`, exists: false, same_disk: false, warning: "whole disk", problem: null, free_bytes: 1,
      backup_here: false, whole_disk: true,
    }));
    engine.on("backup/set_backup_place", (p) => ({ state: "never_run", folder: p.location }));
    const { onDone } = shown();
    await waitFor(() => expect(screen.getByLabelText("Base folder")).toHaveValue(BASE));
    fireEvent.click(screen.getByRole("button", { name: "Set up and start" }));
    await laterIsThere();
    fireEvent.click(screen.getByRole("button", { name: /Choose another place|Choose a place/ }));
    expect(await screen.findByTestId("folder-confirm-path")).toHaveTextContent("/media/me/Windows-SSD/PyPhotoOrganizer-Backup");
    expect(screen.getByText("You picked the whole disk. Backups need a folder of their own.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Yes, use this folder/ })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Make the folder PyPhotoOrganizer-Backup here" }));
    await waitFor(() => expect(onDone).toHaveBeenCalled());
    expect(engine.callsTo("backup/set_backup_place")).toEqual([{ location: "/media/me/Windows-SSD", same_disk_ok: false, make_folder: true }]);
  });

  it("the picker handing back $Windows.~WS is refused; Up one level, then the one folder", async () => {
    (window as unknown as { pyphotoDesktop: unknown }).pyphotoDesktop = { pickFolder: vi.fn(async () => "/media/me/Windows-SSD/$Windows.~WS") };
    engine.on("backup/check_backup_place", (p) => ({
      folder: `${p.location}/PyPhotoOrganizer-Backup`, exists: false, same_disk: false, warning: null, problem: null, free_bytes: 1,
      backup_here: false, whole_disk: true,
    }));
    engine.on("backup/set_backup_place", (p) => ({ state: "never_run", folder: p.location }));
    shown();
    await waitFor(() => expect(screen.getByLabelText("Base folder")).toHaveValue(BASE));
    fireEvent.click(screen.getByRole("button", { name: "Set up and start" }));
    await laterIsThere();
    fireEvent.click(screen.getByRole("button", { name: /Choose another place|Choose a place/ }));
    expect(await screen.findByText(/"\$Windows\.~WS" is a hidden or system folder/)).toBeInTheDocument();
    expect(engine.callsTo("backup/check_backup_place")).toEqual([]);                  // refused before the engine is asked
    fireEvent.click(screen.getByRole("button", { name: /Up one level/ }));
    fireEvent.click(await screen.findByRole("button", { name: "Make the folder PyPhotoOrganizer-Backup here" }));
    await waitFor(() => expect(engine.callsTo("backup/set_backup_place")).toEqual([{ location: "/media/me/Windows-SSD", same_disk_ok: false, make_folder: true }]));
  });

  it("Later is remembered and goes on to the photos", async () => {
    const { onDone } = shown();
    await waitFor(() => expect(screen.getByLabelText("Base folder")).toHaveValue(BASE));
    fireEvent.click(screen.getByRole("button", { name: "Set up and start" }));
    await laterForTheBackup();
    await waitFor(() => expect(onDone).toHaveBeenCalled());
    expect(engine.callsTo("backup/set_backup_later")).toHaveLength(1);
  });
});

describe("the first start", () => {
  it("shows Setup before anything else, and Not now goes on to the photos", async () => {
    render(<App />);
    expect(await screen.findByRole("heading", { name: "Welcome to PyPhotoOrganizer" })).toBeInTheDocument();
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: /Not now/ }));
    });
    expect(screen.queryByRole("heading", { name: "Welcome to PyPhotoOrganizer" })).toBeNull();
  });

  it("goes straight to the photos when the library is set up", async () => {
    engine.on("storage/get_setup", () => ({ needed: false, archived_files: 9, base: BASE, folders: [] }));
    render(<App />);
    await waitFor(() => expect(engine.callsTo("storage/get_setup").length).toBeGreaterThan(0));
    expect(screen.queryByRole("heading", { name: "Welcome to PyPhotoOrganizer" })).toBeNull();
  });
});

describe("Settings › Archive and disks afterwards", () => {
  it("shows the four folders with their names and places, and one that is not there", async () => {
    const { YourFolders } = await import("./YourFolders");
    engine.on("storage/get_setup", () => ({
      needed: false, archived_files: 9, base: BASE,
      folders: defaults().map((f) => ({ ...checked(f), in_use: true, there: f.kind !== "video", exists: f.kind !== "video",
        problem: f.kind === "video" ? "the folder is not there: connect its disk or choose its place" : null })),
    }));
    render(<YourFolders />);
    const box = await screen.findByRole("region", { name: "Your folders" });
    expect(screen.queryByRole("region", { name: "The database" })).toBeNull();      // not given: not shown
    for (const n of NAMES) {
      expect(within(box).getByText(n)).toBeInTheDocument();
      expect(within(box).getByText(`${BASE}/${n}`)).toBeInTheDocument();
    }
    expect(within(box).getByText(/the folder is not there: connect its disk/)).toBeInTheDocument();
  });
});

describe("Settings › Archive and disks: the database", () => {
  it("shows where it is and moves it with a checked copy at the next start", async () => {
    const { YourFolders } = await import("./YourFolders");
    engine.on("storage/get_setup", () => ({ needed: false, archived_files: 9, base: BASE, folders: [], database: DB }));
    engine.on("storage/set_database_place", (p) => ({ path: `${p.folder}/PyPhotoOrganizer.pyphoto.db`, restarting: true }));
    render(<YourFolders />);
    const box = await screen.findByRole("region", { name: "The database" });
    expect(within(box).getByText(DB.path)).toBeInTheDocument();
    fireEvent.change(within(box).getByLabelText("Folder for the database"), { target: { value: "//nas/photos" } });
    fireEvent.click(within(box).getByRole("button", { name: "Move the database…" }));
    expect(await within(box).findByRole("alert")).toHaveTextContent("network share");
    fireEvent.change(within(box).getByLabelText("Folder for the database"), { target: { value: "/home/you/Library" } });
    fireEvent.click(within(box).getByRole("button", { name: "Move the database…" }));
    fireEvent.click(await within(box).findByRole("button", { name: "Move it now" }));
    expect(await within(box).findByRole("status")).toHaveTextContent("/home/you/Library/PyPhotoOrganizer.pyphoto.db");
    expect(engine.callsTo("storage/set_database_place")).toEqual([{ folder: "/home/you/Library" }]);
  });
});
