import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import type { ImportSource, StorageRoot } from "../api/types";
import { ImportWindow } from "../import/ImportWindow";
import { NoticeArea, NoticeProvider } from "../state/notices";
import { FakeError, fakeEngine, type FakeEngine } from "../test/fakeEngine";
import { ArchiveDisks } from "./ArchiveDisks";
import { yesThisFolder } from "../test/folderConfirm";

const page = <T,>(items: T[]) => ({ items, next_cursor: "", total: items.length });
let engine: FakeEngine;
let roots: StorageRoot[];

function root(root_id: number, name: string, extra: Partial<StorageRoot> = {}): StorageRoot {
  return {
    root_id, kind: "archive", name, position: 1, fill_limit_pct: 90, status: "active", volume_label: null, located_here: true,
    used_bytes: 120 * 1024 **3, free_bytes: 300 * 1024 ** 3, first_year: 2001, last_year: 2019, ...extra,
  };
}

function shown(ui: JSX.Element) {
  return render(
    <NoticeProvider>
      {ui}
      <NoticeArea />
    </NoticeProvider>,
  );
}

beforeEach(() => {
  localStorage.clear();
  engine = fakeEngine(3);
  roots = [];
  engine.on("storage/list_storage_roots", () => page(roots));
  engine.on("storage/create_storage_root", (p) => {
    const spec = p.spec as { kind: StorageRoot["kind"]; name: string; fill_limit_pct?: number };
    const made = root(roots.length + 1, spec.name, {
      kind: spec.kind, located_here: false, used_bytes: null, free_bytes: null, first_year: null, last_year: null,
      position: spec.kind === "archive" ? 1 : null, fill_limit_pct: spec.fill_limit_pct ?? null,
    });
    roots = [...roots, made];
    return made;
  });
  engine.on("storage/set_root_location", (p) => {
    if (p.location === "/media/full") throw new FakeError(502, "EXTERNAL_FAILED", "that folder cannot be found or read on this computer");
    roots = roots.map((r) => (r.root_id === p.root_id ? { ...r, located_here: true, used_bytes: 0, free_bytes: 900 * 1024 ** 3 } : r));
    return roots.find((r) => r.root_id === p.root_id);
  });
  engine.on("storage/update_storage_root", (p) => {
    roots = roots.map((r) => (r.root_id === p.root_id ? { ...r, ...(p.changes as object) } : r));
    return roots.find((r) => r.root_id === p.root_id);
  });
});
afterEach(() => {
  engine.restore();
  delete (window as unknown as { pyphotoDesktop?: unknown }).pyphotoDesktop;
});

describe("Settings › Archive and disks", () => {
  it("lists each disk with its kind, where it is, use, fill limit and status", async () => {
    roots = [
      root(1, "Photos A"),
      root(2, "Photos B", { position: 2, located_here: false, used_bytes: null, free_bytes: null, first_year: null, last_year: null }),
      root(3, "Old versions", { kind: "prior_revision", position: null, fill_limit_pct: null, volume_label: "SEAGATE" }),
    ];
    shown(<ArchiveDisks />);
    const table = await screen.findByRole("table", { name: "Disks" });
    const rows = await within(table).findAllByRole("row");
    expect(rows).toHaveLength(4);
    expect(within(rows[1]).getByText("Archive disk 1")).toBeInTheDocument();
    expect(within(rows[1]).getByText("120 GB used · 300 GB free")).toBeInTheDocument();
    expect(within(rows[1]).getByText("90%")).toBeInTheDocument();
    expect(within(rows[1]).getByText("2001 to 2019")).toBeInTheDocument();
    expect(within(rows[2]).getAllByText("Not found on this computer")).toHaveLength(2);
    expect(within(rows[3]).getByText("Prior revisions")).toBeInTheDocument();
    expect(within(rows[3]).getByText("On this computer, disk SEAGATE")).toBeInTheDocument();
    expect(screen.queryByText(/No archive disk yet/)).toBeNull();
  });

  it("on a new database says there is no archive disk and adds one with a typed folder", async () => {
    shown(<ArchiveDisks />);
    expect(await screen.findByText("No archive disk yet. Add one so imports have somewhere to go.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Add an archive disk/ }));

    // Never greyed out: a click that cannot work says why.
    fireEvent.click(screen.getByRole("button", { name: "Add the disk" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Give the disk a name first");
    expect(engine.callsTo("storage/create_storage_root")).toHaveLength(0);

    fireEvent.change(screen.getByLabelText("Disk name"), { target: { value: "Photos A" } });
    fireEvent.change(screen.getByLabelText("Folder on this computer"), { target: { value: "/media/photos/archive" } });
    fireEvent.change(screen.getByLabelText("Fill limit"), { target: { value: "85" } });
    fireEvent.click(screen.getByRole("button", { name: "Add the disk" }));

    await waitFor(() => expect(engine.callsTo("storage/set_root_location")).toEqual([{ root_id: 1, location: "/media/photos/archive" }]));
    expect(engine.callsTo("storage/create_storage_root")).toEqual([{ spec: { kind: "archive", name: "Photos A", fill_limit_pct: 85 } }]);
    expect(await screen.findByText(/Photos A is ready\. Imports go to it\./)).toBeInTheDocument();
    const table = await screen.findByRole("table", { name: "Disks" });
    await waitFor(() => expect(within(table).getByText(/900 GB free/)).toBeInTheDocument());
    expect(screen.queryByText(/No archive disk yet/)).toBeNull();
  });

  it("uses the desktop folder picker when there is one", async () => {
    const pickFolder = vi.fn(async () => "/media/photos/archive");
    (window as unknown as { pyphotoDesktop?: unknown }).pyphotoDesktop = { pickFolder };
    shown(<ArchiveDisks />);
    fireEvent.click(await screen.findByRole("button", { name: /Add an archive disk/ }));
    fireEvent.click(screen.getByRole("radio", { name: /Backup disk/ }));
    expect(screen.queryByLabelText("Fill limit")).toBeNull();
    fireEvent.change(screen.getByLabelText("Disk name"), { target: { value: "Backup" } });
    fireEvent.click(screen.getByRole("button", { name: /Choose folder/ }));
    await yesThisFolder();
    expect(await screen.findByText("/media/photos/archive")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Add the disk" }));
    await waitFor(() => expect(engine.callsTo("storage/set_root_location")).toHaveLength(1));
    expect(engine.callsTo("storage/create_storage_root")).toEqual([{ spec: { kind: "backup", name: "Backup" } }]);
  });

  it("shows the engine's refusal plainly and lets the folder be chosen again", async () => {
    shown(<ArchiveDisks />);
    fireEvent.click(await screen.findByRole("button", { name: /Add an archive disk/ }));
    fireEvent.change(screen.getByLabelText("Disk name"), { target: { value: "Photos A" } });
    fireEvent.change(screen.getByLabelText("Folder on this computer"), { target: { value: "/media/full" } });
    fireEvent.click(screen.getByRole("button", { name: "Add the disk" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Photos A was added, but that folder cannot be used: that folder cannot be found or read on this computer.",
    );
    expect(await screen.findAllByText("Not found on this computer")).not.toHaveLength(0);

    fireEvent.change(screen.getByLabelText("Where it is on this computer"), { target: { value: "/media/photos" } });
    fireEvent.click(screen.getByRole("button", { name: "Use this folder" }));
    expect(await screen.findByText(/Photos A is found on this computer/)).toBeInTheDocument();
    expect(engine.callsTo("storage/set_root_location").at(-1)).toEqual({ root_id: 1, location: "/media/photos" });
  });

  it("a refused new disk keeps the form with the engine's words", async () => {
    engine.on("storage/create_storage_root", () => {
      throw new FakeError(409, "CONFLICT", "another archive disk is number 1");
    });
    shown(<ArchiveDisks />);
    fireEvent.click(await screen.findByRole("button", { name: /Add an archive disk/ }));
    fireEvent.change(screen.getByLabelText("Disk name"), { target: { value: "Photos A" } });
    fireEvent.change(screen.getByLabelText("Folder on this computer"), { target: { value: "/media/photos" } });
    fireEvent.click(screen.getByRole("button", { name: "Add the disk" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("The disk was not added: another archive disk is number 1.");
    expect(screen.getByLabelText("Disk name")).toHaveValue("Photos A");
  });

  it("changes a disk's name, fill limit and order as they are typed", async () => {
    roots = [root(1, "Photos A"), root(2, "Photos B", { position: 2 })];
    shown(<ArchiveDisks />);
    fireEvent.click(await screen.findByRole("button", { name: "Photos B" }));
    const panel = screen.getByRole("complementary", { name: "Chosen disk" });
    fireEvent.change(within(panel).getByLabelText("Disk name"), { target: { value: "Photos Two" } });
    fireEvent.blur(within(panel).getByLabelText("Disk name"));
    await waitFor(() => expect(engine.callsTo("storage/update_storage_root")).toEqual([{ root_id: 2, changes: { name: "Photos Two" } }]));
    fireEvent.change(within(panel).getByLabelText("Fill limit"), { target: { value: "150" } });
    fireEvent.blur(within(panel).getByLabelText("Fill limit"));
    expect(await within(panel).findByRole("alert")).toHaveTextContent("whole number from 1 to 100");
    fireEvent.change(within(panel).getByLabelText("Fill order"), { target: { value: "1" } });
    fireEvent.blur(within(panel).getByLabelText("Fill order"));
    await waitFor(() => expect(engine.callsTo("storage/update_storage_root")).toHaveLength(2));
    expect(engine.callsTo("storage/update_storage_root")[1]).toEqual({ root_id: 2, changes: { position: 1 } });
  });
});

describe("the Import window offers the page", () => {
  function source(root_id: number, name: string): ImportSource {
    return { root_id, name, kind: "folder", is_reachable: true, last_imported: null, new_photo_count: 10, review_first: false, owner_id: 1, make_album: false };
  }
  beforeEach(() => {
    engine.on("archive/list_waiting_imports", () => page([]));
    engine.on("jobs/list_jobs", () => page([]));
    engine.on("imports/list_import_sources", () => page([source(1, "Pictures")]));
    engine.on("imports/get_import_settings", () => ({ file_endings: [".jpg"], sidecar_extensions: [".xmp"], import_speed: "normal", skipped_folder_names: [] }));
    engine.on("copies/get_photo_filter_settings", () => ({ min_file_size: 51200 }));
    engine.on("settings/get_features", () => []);
    engine.on("imports/preview_import", () => ({ sources: [], straight_to_archive: 10, waiting_for_approval: 0, already_imported: 0, skipped: 0, to_import: 10 }));
    engine.on("imports/start_import", () => {
      throw new FakeError(412, "PRECONDITION_FAILED", "no archive disk with room is connected to this machine");
    });
    roots = [root(1, "Photos A", { located_here: false, free_bytes: null })];   // a disk, but not on this computer
  });

  it("a start refused for want of an archive disk links to Settings › Archive and disks", async () => {
    const onOpenSettings = vi.fn();
    shown(<ImportWindow initial="start" onClose={vi.fn()} onShowPhotos={vi.fn()} onOpenUtilities={vi.fn()} onOpenSettings={onOpenSettings} />);
    fireEvent.click(await screen.findByRole("button", { name: /Import 10 photos/ }));
    expect(await screen.findByText(/no archive disk with room is connected to this machine/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Open Settings › Archive and disks" }));
    expect(onOpenSettings).toHaveBeenCalledWith("disks");
  });

  it("in the app, the Import window offers the Setup screen (CC-059)", async () => {
    roots = [];   // no archive disk at all: the Import window says so before asking the engine
    render(<App />);
    await screen.findByRole("gridcell", { name: /IMG_1001/ });
    act(() => {
      window.dispatchEvent(new CustomEvent("pyphoto:menu", { detail: "file.import" }));
    });
    fireEvent.click(await screen.findByRole("button", { name: /Import 10 photos/ }));
    const offers = await screen.findAllByRole("button", { name: "Set up my folders…" });   // in the window and in the message
    fireEvent.click(offers[offers.length - 1]);
    expect(await screen.findByRole("main", { name: "Set up your folders" })).toBeInTheDocument();
    expect(screen.queryByRole("dialog", { name: "Import" })).toBeNull();
  });

  it("the top bar's gear opens Settings, whose pages are down its left; file.settings opens Appearance", async () => {
    render(<App />);
    await screen.findByRole("gridcell", { name: /IMG_1001/ });
    const gear = () => within(screen.getByRole("navigation", { name: "Tools" })).getByRole("button", { name: "Settings" });
    fireEvent.click(gear());
    let win = await screen.findByRole("dialog", { name: "Settings" });
    fireEvent.click(within(win).getByRole("button", { name: "Archive and disks" }));
    expect(within(win).getByRole("button", { name: "Archive and disks" })).toHaveAttribute("aria-current", "page");
    fireEvent.click(within(win).getByRole("button", { name: "Close Settings" }));
    fireEvent.click(gear());
    win = await screen.findByRole("dialog", { name: "Settings" });
    expect(within(win).getByRole("radiogroup", { name: "Theme" })).toBeInTheDocument();
    // People… is at the foot of the pages; it opens over Settings, and closing it comes back to Settings
    fireEvent.click(within(win).getByRole("button", { name: "Owners…" }));
    const people = await screen.findByRole("dialog", { name: /Owners/ });
    expect(screen.getByRole("dialog", { name: "Settings" })).toBeInTheDocument();
    fireEvent.click(within(people).getByRole("button", { name: "Close" }));
    expect(screen.queryByRole("dialog", { name: /Owners/ })).toBeNull();
    win = screen.getByRole("dialog", { name: "Settings" });
    fireEvent.click(within(win).getByRole("button", { name: "Close Settings" }));
    expect(screen.queryByRole("dialog", { name: "Settings" })).toBeNull();
    act(() => {
      window.dispatchEvent(new CustomEvent("pyphoto:menu", { detail: "file.settings" }));
    });
    expect(await screen.findByRole("dialog", { name: "Settings" })).toBeInTheDocument();
  });
});
