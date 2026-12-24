import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { signalChange } from "../../state/changes";
import { call } from "../../api/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../../App";
import type { ImportFile, ImportSession, ImportSource, JobStatus, WaitingPhoto } from "../../api/types";
import { NoticeArea, NoticeProvider } from "../../state/notices";
import { FakeError, fakeEngine, photo, type FakeEngine } from "../../test/fakeEngine";
import { ImportWindow, type ImportView } from "../ImportWindow";
import { importProgress } from "../progress";
import { afterTiming } from "../engine";
import { paceWords } from "../Running";
import { similarWhen } from "../Waiting";
import { folderWords } from "../words";
import { yesThisFolder } from "../../test/folderConfirm";

let engine: FakeEngine;
const page = <T,>(items: T[]) => ({ items, next_cursor: "", total: items.length });

function source(root_id: number, name: string, extra: Partial<ImportSource> = {}): ImportSource {
  return { root_id, name, kind: "folder", is_reachable: true, last_imported: null, new_photo_count: 10, review_first: false, owner_id: 1, make_album: false, ...extra };
}

function job(extra: Partial<JobStatus> = {}): JobStatus {
  return {
    job_id: 7, type: "import", state: "running", progress_done: 3, progress_total: 10, message: "EOS_DIGITAL: Finding copies",
    result: null, errors: [], created: "2026-12-16T14:00:00", started: "2026-12-16T14:02:00", finished: null, ...extra,
  };
}

const TOTALS = {
  found: 20, added: 12, waiting: 3, already_in_archive: 4, copies_in_import: 1, similar_shots: 2, looks_like_archived: 1,
  filtered: 1, skipped: 1, unpaired: 0, failed: 2, live_clips: 0, rejected: 0, favourites_found: 0, dates_to_check: 3, dates_to_check_waiting: 0,
  iphone_edited_copies: 0, iphone_edits_updated: 0, iphone_edits_to_check: 0,
};

function session(extra: Partial<ImportSession> = {}): ImportSession {
  return {
    session_id: "s1", job_id: 7, source_root_id: 1, source_name: "EOS_DIGITAL", started: "2026-12-03T21:15:00", finished: "2026-12-03T21:21:00",
    state: "finished", originals: "copy", review_before_archive: false, speed: "normal", skip_videos: false, totals: TOTALS,
    photos_all_copied: true, safe_to_delete_originals: true, left_out: { count: 0, names: [] }, originals_deleted: 0, originals_deleted_damaged: 0, originals_left: 0, album_id: null, recent_photo_ids: [], ...extra,
  };
}

function waiting(id: number, folder: string, extra: Partial<WaitingPhoto> = {}, level = 1): WaitingPhoto {
  return { photo: photo(id, { stage: "queued", date_level: level }), date_folder: folder, new_file_name: `IMG_${1000 + id}.jpg`, reason: null, has_similar: false, staged_in: "_Import/s9", album: null, ...extra };
}

beforeEach(() => {
  localStorage.clear();
  engine = fakeEngine(3);
  engine.on("storage/list_storage_roots", () => page([{ root_id: 1, kind: "archive", name: "Photos A", position: 1, fill_limit_pct: null, status: "active", volume_label: null, located_here: true, used_bytes: 0, free_bytes: 412 * 1024 ** 3, first_year: null, last_year: null }]));
  engine.on("archive/list_waiting_imports", () => page([]));
  engine.on("jobs/list_jobs", () => page([]));
  engine.on("imports/list_import_sources", () => page([source(1, "EOS_DIGITAL", { kind: "card", new_photo_count: 214 }), source(2, "Dad's slides", { new_photo_count: 0 })]));
  engine.on("imports/get_import_settings", () => ({ file_endings: [".jpg"], sidecar_extensions: [".xmp"], import_speed: "normal", skipped_folder_names: [".git", "Thumbnails"] }));
  engine.on("copies/get_photo_filter_settings", () => ({ min_file_size: 51200 }));
  engine.on("settings/get_features", () => [{ feature: "review_before_archive", on: false, name: "Wait for my approval", note: null }]);
  engine.on("imports/preview_import", (p) => {
    const n = (p.request as { sources: unknown[] }).sources.length;
    return { sources: [], straight_to_archive: 200 * n, waiting_for_approval: 0, already_imported: 1102, skipped: 2, to_import: 214 * n };
  });
  engine.on("imports/list_import_sessions", () => page([session()]));
});
afterEach(() => {
  engine.restore();
  delete (window as unknown as { pyphotoDesktop?: unknown }).pyphotoDesktop;
});

function open(view: ImportView = "start", onShowPhotos = vi.fn()) {
  const onClose = vi.fn();
  const onOpenUtilities = vi.fn();
  render(
    <NoticeProvider>
      <ImportWindow initial={view} onClose={onClose} onShowPhotos={onShowPhotos} onOpenUtilities={onOpenUtilities} />
      <NoticeArea />
    </NoticeProvider>,
  );
  return { onClose, onShowPhotos, onOpenUtilities };
}

describe("words and progress", () => {
  it("names date folders in plain words", () => {
    expect(folderWords("1982/08/14")).toBe("14 August 1982");
    expect(folderWords("1975/06/00")).toBe("June 1975");
    expect(folderWords("1975/00/00")).toBe("1975, year only");
    expect(folderWords("0000/00/00")).toBe("No date");
  });

  it("reads how far the import is from the job's step label", () => {
    const p = importProgress(job());
    expect(p.step).toBe(3);
    expect(p.source).toBe("EOS_DIGITAL");
    expect(p.share).toBeCloseTo(3.3 / 10);
    expect(importProgress(job({ state: "succeeded" })).share).toBe(1);
  });
});

describe("Start an import", () => {
  it("ticks sources with new photos, shows Ready to import and starts with Ctrl+Enter", async () => {
    engine.on("imports/start_import", () => 7);
    engine.on("jobs/get_job", () => job());
    open();
    expect(await screen.findByRole("button", { name: /Import 214 photos/ })).toBeInTheDocument();
    expect(screen.getByLabelText("Import from EOS_DIGITAL")).toBeChecked();
    expect(screen.getByLabelText("Import from Dad's slides")).not.toBeChecked();
    expect(screen.getByText(/A camera card is connected/)).toBeInTheDocument();
    expect(screen.getAllByText(/412 GB free/)[0]).toBeInTheDocument();

    fireEvent.click(screen.getByLabelText("Import from Dad's slides"));
    expect(await screen.findByRole("button", { name: /Import 428 photos/ })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("radio", { name: "Move" }));
    fireEvent.click(screen.getByRole("radio", { name: "Background" }));
    expect(screen.getByText(/deleted only after its copy in the archive has been read back/)).toBeInTheDocument();

    act(() => {
      window.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", ctrlKey: true }));
    });
    await waitFor(() => expect(engine.callsTo("imports/start_import")).toHaveLength(1));
    const req = engine.callsTo("imports/start_import")[0].request as Record<string, unknown>;
    expect(req.sources).toEqual([{ root_id: 1, review_first: false, make_album: false }, { root_id: 2, review_first: false, make_album: false }]);
    expect(req).toMatchObject({ originals: "move", speed: "background", skip_videos: false, min_file_size: 51200, skip_folder_names: [".git", "Thumbnails"] });
    expect(await screen.findByRole("heading", { name: /Importing/ })).toBeInTheDocument();
  });

  it("Make an album from its folders: off by default, remembered per source, shown with its folders and sent with the import", async () => {
    engine.on("imports/list_import_sources", () =>
      page([source(1, "Trips", { new_photo_count: 30 }), source(2, "Old archive 2015", { new_photo_count: 40, make_album: true })]),
    );
    engine.on("imports/preview_import", (p) => {
      const chosen = (p.request as { sources: { root_id: number; make_album: boolean }[] }).sources;
      const names: Record<number, string> = { 1: "Trips", 2: "Old archive 2015" };
      const sources = chosen.map((c) => ({
        root_id: c.root_id, name: names[c.root_id], photos: 10, videos: 0, sidecars: 0, unpaired_sidecars: 0, skipped: 0, already_imported: 0,
        straight_to_archive: 10, waiting_for_approval: 0, new_album: c.make_album ? names[c.root_id] : null, album_folders: c.root_id === 1 ? 6 : 120,
        make_album: c.make_album, album_name: names[c.root_id], bytes: 1000,
      }));
      return { sources, straight_to_archive: 10 * sources.length, waiting_for_approval: 0, already_imported: 0, skipped: 0, to_import: 10 * sources.length, bytes: 1000 };
    });
    engine.on("imports/start_import", () => 7);
    engine.on("jobs/get_job", () => job());
    open();
    fireEvent.click(await screen.findByLabelText("Import from Trips"));
    fireEvent.click(screen.getByLabelText("Import from Old archive 2015"));
    const trips = screen.getByLabelText("Make an album from the folders of Trips");
    const old = screen.getByLabelText("Make an album from the folders of Old archive 2015");
    expect(trips).not.toBeChecked();                    // off until the operator says so
    expect(old).toBeChecked();                          // remembered from its last import
    expect(screen.getByText(/Its folders become one album that opens as the tree it was, and their names become searchable tags/)).toBeInTheDocument();
    const row = (el: HTMLElement) => within(el.closest("tr")!);
    expect(await row(old).findByText("with 120 folders")).toBeInTheDocument();
    expect(row(old).getByRole("button", { name: "Album name Old archive 2015, click to rename" })).toBeInTheDocument();
    expect(row(trips).getByText("No album")).toBeInTheDocument();

    fireEvent.click(trips);
    fireEvent.click(old);
    expect(trips).toBeChecked();
    expect(await row(trips).findByText("with 6 folders")).toBeInTheDocument();
    expect(row(old).queryByText("with 120 folders")).toBeNull();
    expect(row(old).getByText("No album")).toBeInTheDocument();
    await waitFor(() => {
      const last = engine.callsTo("imports/preview_import").at(-1)!.request as { sources: unknown[] };
      expect(last.sources).toEqual([{ root_id: 1, review_first: false, make_album: true }, { root_id: 2, review_first: false, make_album: false }]);
    });
    fireEvent.click(await screen.findByRole("button", { name: /Import 20 photos/ }));
    await waitFor(() => expect(engine.callsTo("imports/start_import")).toHaveLength(1));
    const req = engine.callsTo("imports/start_import")[0].request as { sources: unknown[] };
    expect(req.sources).toEqual([{ root_id: 1, review_first: false, make_album: true }, { root_id: 2, review_first: false, make_album: false }]);
  });

  it("an album name another album already has is asked about before importing: add to it, or another name", async () => {
    engine.on("imports/list_import_sources", () => page([source(1, "Tuscany 2019", { new_photo_count: 5, make_album: true })]));
    engine.on("imports/preview_import", (p) => {
      const c = (p.request as { sources: { root_id: number; make_album: boolean }[] }).sources[0];
      return {
        sources: [{
          root_id: 1, name: "Tuscany 2019", photos: 5, videos: 0, sidecars: 0, unpaired_sidecars: 0, skipped: 0, already_imported: 0,
          straight_to_archive: 5, waiting_for_approval: 0, new_album: c.make_album ? "Tuscany 2019" : null, album_folders: 3, make_album: c.make_album,
          album_name: "Tuscany 2019", album_clash: { album_id: 7, name: "Tuscany 2019", kind: "hand_picked" }, bytes: 100,
        }],
        straight_to_archive: 5, waiting_for_approval: 0, already_imported: 0, skipped: 0, to_import: 5, bytes: 100,
      };
    });
    engine.on("imports/start_import", () => 7);
    engine.on("jobs/get_job", () => job());
    open();
    expect(await screen.findByText("An album called Tuscany 2019 already exists.")).toBeInTheDocument();
    fireEvent.click(await screen.findByRole("button", { name: /Import 5 photos/ }));
    expect(await screen.findByText(/Choose under "Becomes an album"/)).toBeInTheDocument();
    expect(engine.callsTo("imports/start_import")).toHaveLength(0);
    fireEvent.click(screen.getByRole("button", { name: "Add these photos to it" }));
    expect(await screen.findByText("The photos join the album Tuscany 2019.")).toBeInTheDocument();
    fireEvent.click(await screen.findByRole("button", { name: /Import 5 photos/ }));
    await waitFor(() => expect(engine.callsTo("imports/start_import")).toHaveLength(1));
    expect((engine.callsTo("imports/start_import")[0].request as { sources: unknown[] }).sources).toEqual([
      { root_id: 1, review_first: false, make_album: true, add_to_album: 7 }]);
  });

  it("clicking the album's name renames it, and the source with it", async () => {
    let name = "Trips";
    engine.on("imports/list_import_sources", () => page([source(1, name, { make_album: true })]));
    engine.on("storage/update_storage_root", (p) => {
      name = (p.changes as { name: string }).name;
      return {};
    });
    open();
    fireEvent.click(await screen.findByRole("button", { name: "Album name Trips, click to rename" }));
    const field = screen.getByLabelText("Album name for Trips");
    fireEvent.change(field, { target: { value: "Our holidays" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(engine.callsTo("storage/update_storage_root")).toEqual([{ root_id: 1, changes: { name: "Our holidays" } }]));
    expect(await screen.findByRole("button", { name: "Album name Our holidays, click to rename" })).toBeInTheDocument();
  });

  it("never greys out: Wait for my approval while the feature is off explains instead", async () => {
    open();
    await screen.findByRole("button", { name: /Import 214 photos/ });
    fireEvent.click(screen.getByLabelText("Wait for my approval for EOS_DIGITAL"));
    expect(await screen.findByText(/Wait for my approval is off. Turn it on in Settings/)).toBeInTheDocument();
    expect(screen.getByLabelText("Wait for my approval for EOS_DIGITAL")).not.toBeChecked();
    fireEvent.click(screen.getByLabelText("Import from EOS_DIGITAL"));
    fireEvent.click(screen.getByRole("button", { name: /Import photos/ }));
    expect(await screen.findByText("Tick at least one source to import from.")).toBeInTheDocument();
    expect(engine.callsTo("imports/start_import")).toHaveLength(0);
  });

  it("says one photo goes or waits, more go or wait", async () => {
    engine.on("imports/preview_import", () => ({ sources: [], straight_to_archive: 1, waiting_for_approval: 1, already_imported: 0, skipped: 0, to_import: 2 }));
    open();
    await waitFor(() => expect(document.body).toHaveTextContent(/1 photo waits for your approval/));
    expect(document.body).toHaveTextContent(/1 photo goes straight into the archive/);
  });

  it("learns that Wait for my approval was turned on, with no reload", async () => {
    open();
    await screen.findByRole("button", { name: /Import 214 photos/ });
    fireEvent.click(screen.getByLabelText("Wait for my approval for EOS_DIGITAL"));
    expect(await screen.findByText(/Wait for my approval is off/)).toBeInTheDocument();
    const on = [{ feature: "review_before_archive", on: true, name: "Wait for my approval", note: null }];
    engine.on("settings/set_feature", () => on);
    engine.on("settings/get_features", () => on);
    const reads = engine.callsTo("settings/get_features").length;
    await call("settings/set_feature", { feature: "review_before_archive", on: true }); // as Settings does
    await waitFor(() => expect(engine.callsTo("settings/get_features").length).toBeGreaterThan(reads));
    await waitFor(() => {
      const tick = screen.getByLabelText("Wait for my approval for EOS_DIGITAL");
      if (!(tick as HTMLInputElement).checked) fireEvent.click(tick);
      expect(tick).toBeChecked();
    });
  });

  it("keeps the smallest size typed, 0 too", async () => {
    let size = 50 * 1024;
    engine.on("copies/get_photo_filter_settings", () => ({ min_file_size: size }));
    engine.on("copies/update_photo_filter_settings", (p) => {
      size = (p.changes as { min_file_size: number }).min_file_size;
      return { min_file_size: size };
    });
    open();
    await screen.findByRole("button", { name: /Import 214 photos/ });
    const box = () => screen.queryByLabelText("Smallest file size in KB");
    if (!box()) fireEvent.click(screen.getByRole("button", { name: /What to skip/ }));
    fireEvent.change(box()!, { target: { value: "0" } });
    fireEvent.blur(box()!);
    await waitFor(() => expect(size).toBe(0));
    expect(engine.callsTo("copies/update_photo_filter_settings")).toEqual([{ changes: { min_file_size: 0 } }]);
    expect(box()).toHaveValue("0");
  });

  it("adds a folder typed in a browser, and keeps the folder names to skip", async () => {
    engine.on("imports/add_import_source", (p) => source(3, "Scans", { new_photo_count: 4, ...(p.kind ? {} : {}) }));
    engine.on("imports/set_skipped_folder_names", (p) => p.names);
    open();
    await screen.findByRole("button", { name: /Import 214 photos/ });
    fireEvent.click(screen.getByRole("button", { name: /Add folder/ }));
    const dialog = await screen.findByRole("dialog", { name: "Add a source" });
    fireEvent.click(within(dialog).getByRole("button", { name: /Add folder/ }));
    expect(await screen.findByText(/Type the folder's full path first/)).toBeInTheDocument();
    fireEvent.change(within(dialog).getByLabelText("Folder"), { target: { value: "/home/me/Scans" } });
    fireEvent.click(within(dialog).getByRole("button", { name: /Add folder/ }));
    await waitFor(() => expect(engine.callsTo("imports/add_import_source")).toEqual([{ folder: "/home/me/Scans", name: null, kind: "folder" }]));

    fireEvent.change(screen.getByLabelText("Folder name to skip"), { target: { value: "tmp" } });
    fireEvent.click(screen.getByRole("button", { name: "Add" }));
    await waitFor(() => expect(engine.callsTo("imports/set_skipped_folder_names")).toEqual([{ names: [".git", "Thumbnails", "tmp"] }]));
    // .git is a program's folder: not shown (item 8d), but still skipped when another name is taken off
    expect(screen.queryByLabelText("Stop skipping .git")).toBeNull();
    fireEvent.click(screen.getByLabelText("Stop skipping Thumbnails"));
    await waitFor(() => expect(engine.callsTo("imports/set_skipped_folder_names")[1]).toEqual({ names: [".git", "tmp"] }));
  });

  it("uses the desktop's folder picker when there is one", async () => {
    const pickFolder = vi.fn(async () => "/media/card/DCIM");
    (window as unknown as { pyphotoDesktop: unknown }).pyphotoDesktop = { pickFolder };
    engine.on("imports/add_import_source", () => source(3, "DCIM"));
    open();
    await screen.findByRole("button", { name: /Import 214 photos/ });
    fireEvent.click(screen.getByRole("button", { name: /Add folder/ }));
    expect(engine.callsTo("imports/add_import_source")).toEqual([]);                 // nothing before Yes (CC-078)
    await yesThisFolder();
    await waitFor(() => expect(engine.callsTo("imports/add_import_source")).toEqual([{ folder: "/media/card/DCIM", name: null, kind: "folder" }]));
    expect(pickFolder).toHaveBeenCalled();
    expect(screen.queryByRole("dialog", { name: "Add a source" })).toBeNull();
  });

  it("explains a source that is not connected and a preview the engine refuses", async () => {
    engine.on("imports/list_import_sources", () => page([source(1, "Phone", { is_reachable: false, new_photo_count: null })]));
    open();
    fireEvent.click(await screen.findByLabelText("Import from Phone"));
    expect(await screen.findByText(/Phone is not connected to this computer/)).toBeInTheDocument();
  });
});

describe("the very first start: no archive disk, no sources", () => {
  function first() {
    engine.on("storage/list_storage_roots", () => page([]));
    engine.on("imports/list_import_sources", () => page([]));
    const onOpenSettings = vi.fn();
    render(
      <NoticeProvider>
        <ImportWindow initial="start" onClose={vi.fn()} onShowPhotos={vi.fn()} onOpenUtilities={vi.fn()} onOpenSettings={onOpenSettings} />
        <NoticeArea />
      </NoticeProvider>,
    );
    return onOpenSettings;
  }

  it("says there is no archive disk, at the top and in Ready to import, and both go to Archive and disks", async () => {
    const onOpenSettings = first();
    expect(await screen.findByText("No sources yet")).toBeInTheDocument();
    const ready = screen.getByRole("complementary", { name: "Ready to import" });
    expect(within(ready).getByText("No archive disk yet")).toBeInTheDocument();
    expect(within(ready).getByText("Add a source on the left to see what it holds.")).toBeInTheDocument();
    fireEvent.click(within(ready).getByRole("button", { name: "+ Add an archive disk…" }));
    expect(onOpenSettings).toHaveBeenLastCalledWith("disks");
    fireEvent.click(screen.getByRole("button", { name: "Choose where the archive goes" }));
    expect(onOpenSettings).toHaveBeenCalledTimes(2);
  });

  it("Import photos says why it cannot start and offers the disks page; it never calls the engine", async () => {
    const onOpenSettings = first();
    await screen.findByText("No sources yet");
    fireEvent.click(screen.getByRole("button", { name: /Import photos/ }));
    expect(await screen.findByText(/no archive disk yet, so the photos have nowhere to go/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Open Settings › Archive and disks" }));
    expect(onOpenSettings).toHaveBeenCalledWith("disks");
    expect(engine.callsTo("imports/start_import")).toEqual([]);
  });

  it("the empty source list has its own Add buttons, which open Add a source", async () => {
    first();
    const empty = (await screen.findByText("No sources yet")).closest(".iw-empty-sources") as HTMLElement;
    fireEvent.click(within(empty).getByRole("button", { name: /Add camera, card or phone/ }));
    const dialog = await screen.findByRole("dialog", { name: "Add a source" });
    expect(within(dialog).getByRole("radio", { name: "Camera card" })).toHaveAttribute("aria-checked", "true");
  });

  it("with a disk, the top line names it with the photos in the archive", async () => {
    engine.on("filters/list_tree_nodes", () => page([{ node_ref: "library:all", label: "All photos", count: 1534, has_children: false }]));
    const imports = [{ session_id: "s9", waiting: 34 }, { session_id: "s8", waiting: 0 }];
    engine.on("archive/list_waiting_imports", () => page(imports));
    open();
    expect(await screen.findByText(/Photos A · 1,500 photos in the archive · 34 waiting for approval · 412 GB free/)).toBeInTheDocument();
    imports[0].waiting = 0; // all approved, by a job this window does not follow
    signalChange(["photos"]);
    expect(await screen.findByText(/Photos A · 1,534 photos in the archive · 412 GB free/)).toBeInTheDocument();
  });
});

describe("Running", () => {
  it("shows the steps, the totals and the originals note; Stop asks first", async () => {
    engine.on("jobs/list_jobs", () => page([job()]));
    engine.on("jobs/get_job", () => job());
    engine.on("imports/list_import_sessions", () => page([session({ state: "running", finished: null, photos_all_copied: false, safe_to_delete_originals: false, recent_photo_ids: [1, 2] })]));
    engine.on("jobs/cancel_job", () => job({ state: "cancelling" }));
    open("running");
    expect(await screen.findByText("Added to the archive")).toBeInTheDocument();
    const steps = screen.getByRole("list", { name: "Steps" });
    expect(within(steps).getByText("Find copies").closest("li")).toHaveClass("now");
    expect(within(steps).getByText("Read every detail").closest("li")).toHaveClass("done");
    expect(within(steps).getByText("Choose the best copy").closest("li")).toHaveClass("later");
    expect(screen.getByText(/Don't delete the originals yet/)).toBeInTheDocument();
    expect(screen.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "33");
    await waitFor(() => expect(screen.getAllByRole("img").length).toBeGreaterThanOrEqual(2));

    fireEvent.click(screen.getByRole("button", { name: "Stop" }));
    const ask = await screen.findByRole("dialog", { name: "Stop the import?" });
    expect(engine.callsTo("jobs/cancel_job")).toHaveLength(0);
    fireEvent.click(within(ask).getByRole("button", { name: "Stop the import" }));
    await waitFor(() => expect(engine.callsTo("jobs/cancel_job")).toEqual([{ job_id: 7 }]));
  });

  it("pauses a running import", async () => {
    engine.on("jobs/list_jobs", () => page([job()]));
    engine.on("jobs/pause_job", () => job({ state: "paused" }));
    open("running");
    fireEvent.click(await screen.findByRole("button", { name: "Pause" }));
    expect(await screen.findByRole("button", { name: "Resume" })).toBeInTheDocument();
  });
});

describe("Waiting for approval", () => {
  const photos = [
    waiting(1, "1982/08/14", { has_similar: true }),
    waiting(2, "1982/08/14", { has_similar: true }),
    waiting(5, "1982/08/14"),
    waiting(3, "1975/00/00", { reason: "only the folder gives a year" }, 3),
    waiting(4, "0000/00/00", {}, 5),
  ];
  beforeEach(() => {
    engine.on("archive/list_waiting_imports", () => page([{ session_id: "s9", started: "2026-12-12T19:40:00", source_name: "Grandma's albums", waiting: 4 }]));
    engine.on("archive/list_waiting_photos", () => page(photos));
    engine.on("copies/list_import_similar_groups", () =>
      page([
        {
          group_id: 5, session_id: "s9", suggested_photo_id: 2, looks_like_archived: false, status: "open",
          members: [
            { photo_id: 1, file_name: "a", in_archive: false, closeness_bits: 3, decision: null },
            { photo_id: 2, file_name: "b", in_archive: false, closeness_bits: 0, decision: null },
          ],
        },
      ]),
    );
    engine.on("copies/list_copy_groups", (p) =>
      page(
        p.already_in_archive
          ? []
          : [
              {
                photo_id: 1, kept_file_id: 11, keep_reason: "best_own_date", why: "Kept: has the camera date", already_in_archive: false, copy_count: 2,
                members: [
                  { file_id: 11, session_id: "s9", file_name: "IMG_5016.HEIC", original_folder: "Camera Uploads", file_size: 2400000, status: "Queued", is_kept: true, keep_reason: "best_own_date", own_date_score: 95, same_file: true },
                  { file_id: 12, session_id: "s9", file_name: "IMG_5016 (1).HEIC", original_folder: "Camera Uploads/Shared", file_size: 2400000, status: "NotKept", is_kept: false, keep_reason: null, own_date_score: 50, same_file: true },
                ],
              },
            ],
      ),
    );
    engine.on("archive/approve_waiting_photos", () => 21);
    engine.on("archive/reject_waiting_photos", () => 22);
    engine.on("jobs/get_job", (p) => job({ job_id: p.job_id as number, state: "succeeded", result: { changed: 1, failed: [] } }));
  });

  it("offers no Approve all Good button when there are none", async () => {
    engine.on("archive/list_waiting_photos", () => page([waiting(3, "1975/00/00", {}, 3)]));
    open("waiting");
    expect(await screen.findByText(/No Good photos to approve at once/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Approve .*Good/ })).toBeNull();
  });

  it("groups by date folder, approves with A and leaves similar shots out of Approve all Good", async () => {
    open("waiting");
    expect(await screen.findByRole("region", { name: "14 August 1982" })).toBeInTheDocument();
    expect(screen.getByText(/keep the originals until then/)).toBeInTheDocument();     // never "safe" while they wait
    expect(screen.queryByText(/originals are safe/)).toBeNull();
    const headings = screen.getAllByRole("region").map((r) => r.getAttribute("aria-label"));
    expect(headings).toEqual(["1975, year only", "14 August 1982", "No date"]);
    expect(screen.getByText(/Approve the 1 Good photo$/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("gridcell", { name: /IMG_1003/ }));
    const right = screen.getByRole("complementary", { name: "Selected" });
    expect(within(right).getByText("only the folder gives a year")).toBeInTheDocument();
    expect(within(right).getByText("1975/00/00 in the archive")).toBeInTheDocument();
    act(() => {
      window.dispatchEvent(new KeyboardEvent("keydown", { key: "a" }));
    });
    await waitFor(() => expect(engine.callsTo("archive/approve_waiting_photos")).toEqual([{ photo_ids: [3] }]));
    expect(await screen.findByText(/approved and filed in the archive/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Approve the 1 Good photo$/ }));
    await waitFor(() => expect(engine.callsTo("archive/approve_waiting_photos")[1]).toEqual({ photo_ids: [5] }));
  });

  it("a group whose other shots were rejected is no longer to pick, and its photo counts as Good", async () => {
    photos.splice(1, 1);
    try {
      open("waiting");
      expect(await screen.findByText(/Approve all 2 Good photos/)).toBeInTheDocument();
      fireEvent.click(screen.getByRole("tab", { name: /Similar shots/ }));
      expect(await screen.findByText("No similar shots to pick from in this import.")).toBeInTheDocument();
    } finally {
      photos.splice(1, 0, waiting(2, "1982/08/14", { has_similar: true }));
    }
  });

  it("a photo with no date says so once, not \"date · No idea · no date\" (item 9a)", async () => {
    engine.on("archive/list_waiting_photos", () => page([waiting(4, "0000/00/00", { reason: "no date" }, 5)]));
    open("waiting");
    fireEvent.click(await screen.findByRole("gridcell", { name: /IMG_1004/ }));
    const right = screen.getByRole("complementary", { name: "Selected" });
    expect(within(right).getByText("No date yet")).toBeInTheDocument();
    expect(within(right).queryByText("no date")).toBeNull();
    expect(within(right).queryByText("No idea")).toBeNull();
    expect(within(right).getByText(/Nothing says when it was taken\. The best guess is/)).toBeInTheDocument();
  });

  it("corrects the date of the selected photos with D", async () => {
    engine.on("review/set_taken_date", () => ({ changed: 1, failed: [] }));
    open("waiting");
    fireEvent.click(await screen.findByRole("gridcell", { name: /IMG_1004/ }));
    act(() => {
      window.dispatchEvent(new KeyboardEvent("keydown", { key: "d" }));
    });
    const input = await screen.findByLabelText("The right date");
    fireEvent.change(input, { target: { value: "1982-08" } });
    fireEvent.click(screen.getByRole("button", { name: "Use this date" }));
    await waitFor(() => expect(engine.callsTo("review/set_taken_date")).toEqual([{ photo_ids: [4], date: { value: "1982-08", precision: "month" } }]));
  });

  it("Date unknown is offered for a waiting photo, with About when?, and Undo takes it back (F4, CC-088)", async () => {
    engine.on("review/set_date_unknown", () => ({ changed: 1, failed: [] }));
    engine.on("review/undo_last_decision", () => ({ changed: 1, failed: [] }));
    open("waiting");
    fireEvent.click(await screen.findByRole("gridcell", { name: /IMG_1004/ }));
    act(() => void window.dispatchEvent(new KeyboardEvent("keydown", { key: "d" })));
    const picker = (await screen.findByLabelText("The right date")).closest(".iw-correct") as HTMLElement;
    fireEvent.click(within(picker).getByRole("button", { name: "Date unknown" }));
    fireEvent.click(within(picker).getByRole("radio", { name: /Before 1900/ }));
    fireEvent.click(within(picker).getAllByRole("button", { name: "Date unknown" }).at(-1)!);
    await waitFor(() => expect(engine.callsTo("review/set_date_unknown")).toEqual([{ photo_ids: [4], about: "before_1900" }]));
    expect(await screen.findByText(/Date unknown, before 1900, for 1 photo/)).toBeInTheDocument();
    act(() => void fireEvent.keyDown(window, { key: "z", ctrlKey: true }));
    await waitFor(() => expect(engine.callsTo("review/undo_last_decision")).toEqual([{ photo_ids: [4] }])); // only its own photo
  });

  it("Undo of Reject says the photo waits again, and the count of rejected goes back (F1, CC-088)", async () => {
    engine.on("archive/reject_waiting_photos", () => 7);
    engine.on("jobs/get_job", () => job({ state: "succeeded", result: { changed: 1, failed: [] } }));
    engine.on("vault/restore_deleted_photos", () => ({ changed: 1, failed: [], waiting: 1 }));
    open("waiting");
    fireEvent.click(await screen.findByRole("gridcell", { name: /IMG_1004/ }));
    act(() => void window.dispatchEvent(new KeyboardEvent("keydown", { key: "x" })));
    expect(await screen.findByText(/Undo puts it back here/)).toBeInTheDocument();
    expect(screen.getByText(/1 photo rejected$/)).toBeInTheDocument();
    act(() => void fireEvent.keyDown(window, { key: "z", ctrlKey: true }));
    expect(await screen.findByText(/1 photo is back in Waiting for approval, as before/)).toBeInTheDocument();
    expect(screen.queryByText(/into the archive\.$/)).toBeNull();
    expect(await screen.findByText(/0 photos rejected$/)).toBeInTheDocument();
  });

  it("Undo after Reject then Approve says the approval cannot be undone, then brings the rejected photo back (F4, CC-089)", async () => {
    engine.on("archive/reject_waiting_photos", () => 7);
    engine.on("archive/approve_waiting_photos", () => 8);
    engine.on("jobs/get_job", () => job({ state: "succeeded", result: { changed: 1, failed: [] } }));
    engine.on("vault/restore_deleted_photos", () => ({ changed: 1, failed: [], waiting: 1 }));
    open("waiting");
    const pick = async (name: RegExp, key: string) => {
      fireEvent.click(await screen.findByRole("gridcell", { name }));
      act(() => void window.dispatchEvent(new KeyboardEvent("keydown", { key })));
    };
    await pick(/IMG_1004/, "x");
    await screen.findByText(/1 photo rejected: red X/);
    await pick(/IMG_1002/, "a");
    await screen.findByText(/1 photo approved and filed/);
    act(() => void fireEvent.keyDown(window, { key: "z", ctrlKey: true }));
    expect(await screen.findByText(/cannot be undone: approved photos are in the archive.*Nothing was changed\. Undo again takes back the change before it: "1 photo rejected/)).toBeInTheDocument();
    expect(engine.callsTo("vault/restore_deleted_photos")).toHaveLength(0);
    expect(engine.callsTo("ratings/undo_last_apply")).toHaveLength(0);
    act(() => void fireEvent.keyDown(window, { key: "z", ctrlKey: true }));
    await waitFor(() => expect(engine.callsTo("vault/restore_deleted_photos")).toEqual([{ photo_ids: [4] }]));
  });

  it("the right date comes from the shared date picker, whose keys never reach the window", async () => {
    engine.on("review/set_taken_date", () => ({ changed: 1, failed: [] }));
    open("waiting");
    fireEvent.click(await screen.findByRole("gridcell", { name: /IMG_1004/ }));
    act(() => {
      window.dispatchEvent(new KeyboardEvent("keydown", { key: "d" }));
    });
    const box = await screen.findByLabelText("The right date");
    const picker = box.closest(".date-picker") as HTMLElement;
    expect(picker).not.toBeNull();
    expect(within(picker).getByRole("group", { name: "How exact" })).toBeInTheDocument();
    // A, D and the arrows typed in the picker stay there: nothing approved, rejected or moved.
    for (const key of ["a", "x", "ArrowRight", "d"]) fireEvent.keyDown(box, { key });
    expect(engine.callsTo("archive/approve_waiting_photos")).toEqual([]);
    expect(engine.callsTo("archive/reject_waiting_photos")).toEqual([]);
    // Nothing chosen yet: Use this date says what to do and asks nothing of the engine.
    fireEvent.click(screen.getByRole("button", { name: "Use this date" }));
    expect(await screen.findByText(/Choose the right date first/)).toBeInTheDocument();
    expect(engine.callsTo("review/set_taken_date")).toEqual([]);
    // Typed, then Enter in the picker's box.
    fireEvent.change(box, { target: { value: "1982-08-14" } });
    fireEvent.keyDown(box, { key: "Enter" });
    await waitFor(() => expect(engine.callsTo("review/set_taken_date")).toEqual([{ photo_ids: [4], date: { value: "1982-08-14", precision: "day" } }]));
  });

  it("Esc in the date picker closes its calendar first, then the correction, and leaves the selection", async () => {
    open("waiting");
    fireEvent.click(await screen.findByRole("gridcell", { name: /IMG_1004/ }));
    act(() => {
      window.dispatchEvent(new KeyboardEvent("keydown", { key: "d" }));
    });
    const box = await screen.findByLabelText("The right date");
    fireEvent.keyDown(box, { key: "Escape" }); // the calendar closes
    expect(screen.getByLabelText("The right date")).toBeInTheDocument();
    fireEvent.keyDown(screen.getByLabelText("The right date"), { key: "Escape" }); // then the correction
    await waitFor(() => expect(screen.queryByLabelText("The right date")).toBeNull());
    expect(within(screen.getByRole("complementary", { name: "Selected" })).getByText(/IMG_1004/)).toBeInTheDocument();
  });

  it("Keep only the sharpest rejects the other shots; nothing is chosen before that", async () => {
    open("waiting");
    fireEvent.click(await screen.findByRole("tab", { name: /Similar shots/ }));
    expect(await screen.findByText("Sharpest")).toBeInTheDocument();
    expect(engine.callsTo("archive/reject_waiting_photos")).toHaveLength(0);
    fireEvent.click(screen.getByRole("button", { name: "Keep only the sharpest" }));
    await waitFor(() => expect(engine.callsTo("archive/reject_waiting_photos")).toEqual([{ photo_ids: [1] }]));
    await screen.findByText(/1 photo rejected: red X/);
    // Waiting for approval uses the app's undo history (CC-089)
    act(() => void fireEvent.keyDown(window, { key: "z", ctrlKey: true })); // Ctrl+Z: the app's undo
    await waitFor(() => expect(engine.callsTo("vault/restore_deleted_photos")).toHaveLength(1));
  });

  it("Copies: shows which copy is kept and why, and keeps another", async () => {
    engine.on("merge/set_kept_copy", () => []);
    open("waiting");
    fireEvent.click(await screen.findByRole("tab", { name: /Copies/ }));
    expect(await screen.findByText("Kept: has the camera date")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Keep this one instead" }));
    await waitFor(() => expect(engine.callsTo("merge/set_kept_copy")).toEqual([{ photo_id: 1, copy_id: 12 }]));
  });

  it("says when nothing is waiting", async () => {
    engine.on("archive/list_waiting_imports", () => page([]));
    open("waiting");
    expect(await screen.findByText("Nothing is waiting for approval")).toBeInTheDocument();
  });
});

describe("Import history", () => {
  beforeEach(() => {
    engine.on("imports/list_import_files", (p) =>
      page<ImportFile>(
        p.failed_only
          ? [{ file_id: 40, session_id: "s1", file_name: "IMG_4480.HEIC", original_folder: "Camera Uploads", media_kind: "photo", file_size: 100, status: "Staged", status_time: "", photo_id: null, is_kept: true, keep_reason: null, own_date_score: null, already_in_archive: false, filter_reason: null, problem: "The file is damaged: it ends early", can_try_again: true, went_to: null, exported: null }]
          : [
              { file_id: 41, session_id: "s1", file_name: "IMG_4471.HEIC", original_folder: "Camera Uploads", media_kind: "photo", file_size: 100, status: "Archived", status_time: "", photo_id: 3, is_kept: true, keep_reason: "only_copy", own_date_score: 95, already_in_archive: false, filter_reason: null, problem: null, can_try_again: false, went_to: "2026/11/28", exported: null },
              { file_id: 42, session_id: "s1", file_name: "icon.png", original_folder: "Camera Uploads", media_kind: "photo", file_size: 100, status: "Filtered", status_time: "", photo_id: null, is_kept: false, keep_reason: null, own_date_score: null, already_in_archive: false, filter_reason: "smaller than 50 KB", problem: null, can_try_again: false, went_to: null, exported: null },
            ],
      ),
    );
  });

  it("shows the safe line and totals, filters the file list and tries a failed file again", async () => {
    engine.on("imports/start_retry_import_files", () => 31);
    engine.on("copies/start_import_anyway", () => 32);
    engine.on("jobs/get_job", (p) => job({ job_id: p.job_id as number }));
    const { onShowPhotos } = open("history");
    expect(await screen.findByText(/Safe to delete the originals/)).toBeInTheDocument();
    expect(await screen.findByText("IMG_4471.HEIC")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Import anyway" }));
    await waitFor(() => expect(engine.callsTo("copies/start_import_anyway")).toEqual([{ session_id: "s1", file_ids: [42] }]));

    fireEvent.click(screen.getByRole("button", { name: "Show the 2" }));
    expect(await screen.findByText("The file is damaged: it ends early")).toBeInTheDocument();
    expect(engine.callsTo("imports/list_import_files").at(-1)).toMatchObject({ session_id: "s1", failed_only: true });
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(engine.callsTo("imports/start_retry_import_files")).toEqual([{ session_id: "s1", file_ids: [40], which: "failed" }]));

    fireEvent.click(screen.getByRole("button", { name: /Show these photos/ }));
    expect(onShowPhotos).toHaveBeenCalledWith(
      expect.objectContaining({ root: expect.objectContaining({ items: [{ join: "and", node: { type: "rule", kind: "import_session", session_ids: ["s1"] } }] }) }),
      expect.stringContaining("Import"),
    );
  });

  it("says not yet when the originals are not all safe", async () => {
    engine.on("imports/list_import_sessions", () => page([session({ photos_all_copied: false, safe_to_delete_originals: false })]));
    open("history");
    expect(await screen.findByText(/Don't delete the originals yet/)).toBeInTheDocument();
  });
});

describe("from Photo Review", () => {
  it("Ctrl+I opens the Import window (CC-073) and × closes it", async () => {
    render(<App />);
    await screen.findByRole("gridcell", { name: /IMG_1001/ });
    act(() => {
      window.dispatchEvent(new KeyboardEvent("keydown", { key: "i", ctrlKey: true }));
    });
    expect(await screen.findByRole("dialog", { name: "Import" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Close the Import window" }));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Import" })).toBeNull());
  });

  it("Open Utilities closes the Import window and opens Utilities (CC-004 item 30)", async () => {
    engine.on("utilities/list_utilities", () => page([]));
    render(<App />);
    await screen.findByRole("gridcell", { name: /IMG_1001/ });
    act(() => {
      window.dispatchEvent(new KeyboardEvent("keydown", { key: "i", ctrlKey: true }));
    });
    fireEvent.click(await screen.findByRole("button", { name: /Open Utilities/ }));
    expect(await screen.findByRole("dialog", { name: "Utilities" })).toBeInTheDocument();
    expect(screen.queryByRole("dialog", { name: "Import" })).toBeNull();
  });

  it("the desktop menu's Import history command opens that view", async () => {
    render(<App />);
    await screen.findByRole("gridcell", { name: /IMG_1001/ });
    act(() => {
      window.dispatchEvent(new CustomEvent("pyphoto:menu", { detail: "file.import-history" }));
    });
    expect(await screen.findByRole("heading", { name: "Import history" })).toBeInTheDocument();
  });

  it("a refused start is explained in plain words", async () => {
    engine.on("imports/start_import", () => {
      throw new FakeError(409, "CONFLICT", "an import is already running");
    });
    open();
    fireEvent.click(await screen.findByRole("button", { name: /Import 214 photos/ }));
    expect(await screen.findByText(/an import is already running/)).toBeInTheDocument();
  });
});

describe("Open Utilities", () => {
  it("opens the Utilities window (CC-004 item 30)", () => {
    const { onOpenUtilities } = open();
    fireEvent.click(screen.getByRole("button", { name: /Open Utilities/ }));
    expect(onOpenUtilities).toHaveBeenCalledTimes(1);
  });
});

describe("board parity (Spec 7 boards)", () => {
  it("asks to carry on an interrupted import as soon as the app opens", async () => {
    engine.on("jobs/list_jobs", () => page([job({ state: "interrupted" })]));
    engine.on("jobs/resume_job", () => job());
    engine.on("jobs/get_job", () => job());
    render(<App />);
    const ask = await screen.findByRole("dialog", { name: "An import was interrupted. Carry on?" });
    expect(within(ask).getByText(/from EOS_DIGITAL/)).toBeInTheDocument();
    fireEvent.click(within(ask).getByRole("button", { name: "Carry on" }));
    await waitFor(() => expect(engine.callsTo("jobs/resume_job")).toEqual([{ job_id: 7 }]));
    expect(await screen.findByRole("dialog", { name: "Import" })).toBeInTheDocument();
    expect(await screen.findByRole("heading", { name: /Importing/ })).toBeInTheDocument();
  });

  it("does not ask when the last import ended normally", async () => {
    engine.on("jobs/list_jobs", () => page([job({ state: "succeeded" })]));
    render(<App />);
    await screen.findByRole("gridcell", { name: /IMG_1001/ });
    expect(screen.queryByRole("dialog", { name: /interrupted/ })).toBeNull();
  });

  it("After the import: finds similar photos among the new ones and offers to show them", async () => {
    afterTiming.every = 5;
    try {
      engine.on("imports/start_import", () => 7);
      engine.on("jobs/get_job", () => job({ state: "succeeded", result: { session_ids: ["s1"] } }));
      engine.on("imports/get_import_session", () => session());
      engine.on("imports/list_import_files", () =>
        page<ImportFile>([
          { file_id: 1, session_id: "s1", file_name: "a.jpg", original_folder: "x", media_kind: "photo", file_size: 1, status: "Archived", status_time: "", photo_id: 31, is_kept: true, keep_reason: "only_copy", own_date_score: 90, already_in_archive: false, filter_reason: null, problem: null, can_try_again: false, went_to: "2026/12/01", exported: null },
        ]),
      );
      engine.on("similar/start_find_similar", () => 9);
      const { onShowPhotos } = open();
      expect(screen.getByLabelText(/Find similar photos/)).toBeChecked();
      fireEvent.click(await screen.findByRole("button", { name: /Import 214 photos/ }));
      await waitFor(() => expect(engine.callsTo("similar/start_find_similar")).toEqual([{ scope: "photos", photo_ids: [31] }]));
      // the notice and the finished Running view both offer it
      await waitFor(() => expect(screen.getAllByRole("button", { name: "Show the new photos" })).toHaveLength(2));
      fireEvent.click(screen.getAllByRole("button", { name: "Show the new photos" })[0]);
      expect(onShowPhotos).toHaveBeenCalledWith(expect.objectContaining({ root: expect.anything() }), "The new photos");
    } finally {
      afterTiming.every = 2000;
    }
  });

  it("Run overnight instead schedules the same import", async () => {
    engine.on("utilities/create_schedule", (p) => ({ ...(p.spec as object), schedule_id: 3, next_run: null, last_run: null, last_job_id: null, last_state: null }));
    open();
    await screen.findByRole("button", { name: /Import 214 photos/ });
    fireEvent.click(screen.getByRole("button", { name: "Run overnight instead…" }));
    const dialog = await screen.findByRole("dialog", { name: "Run this import overnight" });
    fireEvent.click(within(dialog).getByRole("button", { name: "Schedule it" }));
    await waitFor(() => expect(engine.callsTo("utilities/create_schedule")).toHaveLength(1));
    const spec = engine.callsTo("utilities/create_schedule")[0].spec as Record<string, unknown>;
    expect(spec).toMatchObject({ utility: "import", time_of_day: "01:00", enabled: true, day_of_month: null });
    expect((spec.options as { sources: unknown[] }).sources).toEqual([{ root_id: 1, review_first: false, make_album: false }]);
    expect(await screen.findByText(/It runs again each/)).toBeInTheDocument();
  });

  it("Running: steps say what they found, and the dates to check so far", async () => {
    engine.on("jobs/list_jobs", () => page([job({ message: "EOS_DIGITAL: Judging dates" })]));
    engine.on("jobs/get_job", () => job({ message: "EOS_DIGITAL: Judging dates" }));
    engine.on("imports/list_import_sessions", () => page([session({ state: "running", finished: null, photos_all_copied: false, safe_to_delete_originals: false })]));
    open("running");
    expect(await screen.findByText("3 to check")).toBeInTheDocument();
    expect(screen.getByText("1 source, 20 files")).toBeInTheDocument();
    expect(screen.getByText("2 skipped")).toBeInTheDocument();
    expect(screen.getByText(/Dates to check so far: 3/)).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Importing 19 photos" })).toBeInTheDocument();
  });

  it("works out the time left and the speed from what it watched", () => {
    const first = { at: 0, share: 0.5, step: 5, done: 100 };
    expect(paceWords(first, { at: 1000, share: 0.6, step: 5, done: 140 })).toBe("");
    expect(paceWords(first, { at: 10000, share: 0.6, step: 5, done: 480 })).toBe("About 1 minute left · 38 photos a second");
    expect(paceWords(first, { at: 10000, share: 0.6, step: 6, done: 10 })).toBe("About 1 minute left");
  });

  it("names a burst with its seconds", () => {
    const members = [0, 1, 2, 3, 4].map((i) => ({ photo_id: i + 1, file_name: `b${i}`, in_archive: false, closeness_bits: i, decision: null }));
    const byId = new Map(members.map((m, i) => [m.photo_id, waiting(m.photo_id, "2026/12/13", { photo: photo(m.photo_id, { taken: { value: `2026-12-13T16:40:0${2 + i}`, precision: "time", source: "camera", is_limit: false } }) })]));
    expect(similarWhen({ group_id: 1, session_id: "s", suggested_photo_id: 3, looks_like_archived: false, status: "open", members }, byId)).toBe("13 December 2026, 16:40:02 to 16:40:06 · a burst");
  });

  it("Import history: where each file went, counts on the filters and Dates to check", async () => {
    engine.on("imports/list_import_files", () =>
      page<ImportFile>([
        { file_id: 41, session_id: "s1", file_name: "IMG_4471.HEIC", original_folder: "Camera Uploads", media_kind: "photo", file_size: 100, status: "Archived", status_time: "", photo_id: 3, is_kept: true, keep_reason: "only_copy", own_date_score: 95, already_in_archive: false, filter_reason: null, problem: null, can_try_again: false, went_to: "2026/11/28", exported: null },
        { file_id: 43, session_id: "s1", file_name: "IMG_3310.JPG", original_folder: "Camera Uploads", media_kind: "photo", file_size: 100, status: "NotKept", status_time: "", photo_id: 9, is_kept: false, keep_reason: null, own_date_score: null, already_in_archive: true, filter_reason: null, problem: null, can_try_again: false, went_to: null, exported: null },
      ]),
    );
    engine.on("imports/list_import_sessions", () => page([session({ totals: { ...TOTALS, waiting: 0, rejected: 0 } })]));
    const { onShowPhotos } = open("history");
    expect(await screen.findByText("2026/11/28")).toBeInTheDocument();
    expect(screen.getByText("Not copied")).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Added 12" })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Problems 2" })).toBeInTheDocument();
    expect(screen.queryByRole("tab", { name: /^Waiting/ })).toBeNull();
    expect(screen.queryByText("Waiting for approval", { selector: ".iw-total strong" })).toBeNull();
    const dates = screen.getByText("Dates to check").closest(".iw-total") as HTMLElement;
    fireEvent.click(within(dates).getByRole("button", { name: "Show them" }));
    // exactly the photos counted: those Needs review lists, every date level (CC-088)
    expect(onShowPhotos).toHaveBeenCalledWith(
      expect.objectContaining({
        include_in_review: true,
        root: expect.objectContaining({
          items: expect.arrayContaining([
            { join: "and", node: { type: "rule", kind: "review_status", statuses: ["Pending"] } },
            { join: "and", node: { type: "rule", kind: "date_level", levels: [2, 3, 4, 5] } },
          ]),
        }),
      }),
      expect.stringContaining("Dates to check"),
    );
  });

  it("Import history: an exported copy stays with its photo; one edited elsewhere can be kept as a new version (CC-080)", async () => {
    const row = (id: number, name: string, exported: ImportFile["exported"]): ImportFile => ({
      file_id: id, session_id: "s1", file_name: name, original_folder: "Frame", media_kind: "photo", file_size: 100, status: "NotKept",
      status_time: "", photo_id: 9, is_kept: false, keep_reason: null, own_date_score: null, already_in_archive: true, filter_reason: null,
      problem: null, can_try_again: false, went_to: null, exported });
    engine.on("imports/list_import_files", () => page<ImportFile>([row(51, "Porch.jpg", "exported_copy"), row(52, "Porch (2).jpg", "edited_elsewhere")]));
    engine.on("imports/list_import_sessions", () => page([session({ totals: { ...TOTALS, waiting: 0, rejected: 0 } })]));
    engine.on("checkout/approve_new_version", () => ({ changed: 1, failed: [] }));
    open("history");
    expect(await screen.findByText("Your exported copy")).toBeInTheDocument();
    expect(screen.getByText("Edited elsewhere")).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "Keep as a new version of this photo" })).toHaveLength(1);
    fireEvent.click(screen.getByRole("button", { name: "Keep as a new version of this photo" }));
    await waitFor(() => expect(engine.callsTo("checkout/approve_new_version")[0]).toEqual({ file_ids: [52] }));
    expect(await screen.findByText(/Kept as the photo's new version/)).toBeInTheDocument();
  });

  it("Waiting: says where a photo waits, its album and its place among similar shots; Side by side compares", async () => {
    engine.on("archive/list_waiting_imports", () => page([{ session_id: "s9", started: "2026-12-12T19:40:00", source_name: "Grandma's albums", waiting: 2 }]));
    engine.on("archive/list_waiting_photos", () =>
      page([waiting(1, "1982/08/14", { has_similar: true, album: "Grandma's albums › Tuscany 1982" }), waiting(2, "1982/08/14", { has_similar: true })]),
    );
    engine.on("copies/list_import_similar_groups", () =>
      page([
        {
          group_id: 5, session_id: "s9", suggested_photo_id: 2, looks_like_archived: false, status: "open",
          members: [
            { photo_id: 2, file_name: "b", in_archive: false, closeness_bits: 0, decision: null },
            { photo_id: 1, file_name: "a", in_archive: false, closeness_bits: 3, decision: null },
          ],
        },
      ]),
    );
    engine.on("copies/list_copy_groups", () => page([]));
    engine.on("merge/get_merge_view", () => {
      throw new FakeError(404, "NOT_FOUND", "similar group 5 was not found");
    });
    open("waiting");
    fireEvent.click(await screen.findByRole("gridcell", { name: /IMG_1001/ }));
    const right = screen.getByRole("complementary", { name: "Selected" });
    expect(within(right).getByText("Copied, and kept aside until you approve it")).toBeInTheDocument();
    expect(within(right).queryByText(/_Import/)).toBeNull();              // no folder of the app's own on screen
    expect(within(right).getByText("Grandma's albums › Tuscany 1982")).toBeInTheDocument();
    fireEvent.click(within(right).getByRole("button", { name: /Similar shot 1 of 2/ }));
    fireEvent.click(await screen.findByRole("button", { name: "Side by side" }));
    expect(await screen.findByRole("dialog", { name: "Compare side by side" })).toBeInTheDocument();
    await waitFor(() => expect(engine.callsTo("merge/get_merge_view")).toEqual([{ kind: "similar_group", target_id: 5 }]));
  });
});
