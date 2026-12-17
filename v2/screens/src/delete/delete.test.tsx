import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import type { DeletedPhoto } from "../api/types";
import { NoticeArea, NoticeProvider } from "../state/notices";
import { FakeError, fakeEngine, photo, type FakeEngine } from "../test/fakeEngine";
import { DeleteMarked } from "./DeleteMarked";
import { DeleteVault } from "./DeleteVault";

const page = <T,>(items: T[]) => ({ items, next_cursor: "", total: items.length });
const MB = 1024 * 1024;

let engine: FakeEngine;
beforeEach(() => {
  engine = fakeEngine(9);
});
afterEach(() => engine.restore());

function shown(ui: JSX.Element) {
  return render(
    <NoticeProvider>
      {ui}
      <NoticeArea />
    </NoticeProvider>,
  );
}

function marked(ids: number[]) {
  engine.on("ratings/list_red_x_photos", () => ({ photos: page(ids.map((id) => photo(id, { red_x: true }))), count: ids.length, total_bytes: ids.length * 2 * MB }));
}

function vaultRow(id: number, extra: Partial<DeletedPhoto> = {}): DeletedPhoto {
  return { deleted_id: 100 + id, photo: photo(id, { stage: "in_vault" }), deleted: "2026-11-02T10:00:00", reason: "red_x", file_size: 3 * MB, purged: null, ...extra };
}

describe("Delete marked photos", () => {
  it("shows every red-X photo with count and size, and explains the vault", async () => {
    marked([1, 2, 3]);
    shown(<DeleteMarked offerIds={[]} onClose={() => {}} onDone={() => {}} />);
    expect(await screen.findByRole("listitem", { name: "IMG_1001.jpg: delete" })).toBeInTheDocument();
    const dialog = screen.getByRole("dialog", { name: "Delete marked photos" });
    expect(within(dialog).getByText(/go to the delete vault · 6.0 MB/)).toBeInTheDocument();
    expect(within(dialog).getByText(/Nothing is erased/)).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: /Delete 3 photos/ })).toBeInTheDocument();
  });

  it("unmarked photos stay and lose the red X; Delete sends only the others, and Undo restores them", async () => {
    marked([1, 2, 3]);
    engine.on("ratings/toggle_red_x", () => ({ action: "removed", changed: 1, failed: [] }));
    engine.on("ratings/delete_red_x_photos", (p) => ({ changed: (p.photo_ids as number[]).length, failed: [] }));
    engine.on("vault/restore_deleted_photos", (p) => ({ changed: (p.photo_ids as number[]).length, failed: [] }));
    const onDone = vi.fn();
    const onClose = vi.fn();
    shown(<DeleteMarked offerIds={[]} onClose={onClose} onDone={onDone} />);
    fireEvent.click(await screen.findByRole("listitem", { name: "IMG_1002.jpg: delete" }));
    expect(screen.getByRole("listitem", { name: "IMG_1002.jpg: keep" })).toBeInTheDocument();
    expect(screen.getByText(/1 photo unmarked: they stay in the archive/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Delete 2 photos/ }));
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(engine.callsTo("ratings/toggle_red_x")).toEqual([{ photo_ids: [2] }]);
    expect(engine.callsTo("ratings/delete_red_x_photos")).toEqual([{ photo_ids: [1, 3] }]);
    expect(onDone).toHaveBeenCalledTimes(1);
    fireEvent.click(await screen.findByRole("button", { name: "Undo" }));
    await waitFor(() => expect(engine.callsTo("vault/restore_deleted_photos")).toEqual([{ photo_ids: [1, 3] }]));
    expect(await screen.findByText(/2 photos brought back/)).toBeInTheDocument();
  });

  it("Ctrl+Delete in the window deletes; failures are explained and not offered for Undo", async () => {
    marked([1, 2]);
    engine.on("ratings/delete_red_x_photos", () => ({ changed: 1, failed: [{ id: 2, code: "CONFLICT", reason: "the photo no longer has the red X" }] }));
    shown(<DeleteMarked offerIds={[]} onClose={() => {}} onDone={() => {}} />);
    await screen.findByRole("listitem", { name: "IMG_1001.jpg: delete" });
    act(() => {
      window.dispatchEvent(new KeyboardEvent("keydown", { key: "Delete", ctrlKey: true, bubbles: true }));
    });
    expect(await screen.findByText(/1 photo moved to the delete vault.*1 could not be moved: the photo no longer has the red X/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Undo" }));
    await waitFor(() => expect(engine.callsTo("vault/restore_deleted_photos")).toEqual([{ photo_ids: [1] }]));
  });

  it("groups the photos by why they were marked, with the photo kept instead and each size", async () => {
    const why = (photo_id: number, reason: "similar" | "copy" | "marked", kept: string | null, title: string | null = null) => ({
      photo_id, reason, kept_photo_id: kept ? 50 : null, kept_name: kept, title, file_size: 3 * MB, marked: "2026-12-14T10:00:00",
    });
    engine.on("ratings/list_red_x_photos", () => ({
      photos: page([1, 2, 3].map((id) => photo(id, { red_x: true }))),
      count: 3,
      total_bytes: 9 * MB,
      reasons: [why(1, "similar", "Farmhouse", "Hills in haze"), why(2, "copy", "Canal"), why(3, "marked", null)],
    }));
    shown(<DeleteMarked offerIds={[]} onClose={() => {}} onDone={() => {}} />);
    const similar = await screen.findByRole("region", { name: "Similar shots you decided on" });
    expect(within(similar).getByRole("listitem", { name: "Hills in haze: delete" })).toBeInTheDocument();
    expect(within(similar).getByText("Kept “Farmhouse” instead")).toBeInTheDocument();
    expect(within(screen.getByRole("region", { name: "Copies of photos you keep" })).getByText("Copy of “Canal”")).toBeInTheDocument();
    expect(within(screen.getByRole("region", { name: "Marked with D in Photo Review" })).getByText("Marked 14 Dec 2026")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("listitem", { name: "Hills in haze: delete" }));
    expect(screen.getByText(/go to the delete vault · 6.0 MB/)).toBeInTheDocument();
  });

  it("with nothing marked, says how to mark; with everything unmarked, explains instead of deleting", async () => {
    marked([]);
    shown(<DeleteMarked offerIds={[]} onClose={() => {}} onDone={() => {}} />);
    expect(await screen.findByRole("status", { name: "Nothing is marked for delete" })).toBeInTheDocument();
    expect(screen.getByText("Nothing marked")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Delete 0 photos/ })).toBeNull();
    expect(screen.queryByRole("button", { name: "Unmark all" })).toBeNull();
    expect(engine.callsTo("ratings/delete_red_x_photos")).toEqual([]);
  });

  it("offers to mark the selected photos and delete them", async () => {
    marked([]);
    engine.on("ratings/delete_red_x_photos", (p) => ({ changed: (p.photo_ids as number[]).length, failed: [] }));
    shown(<DeleteMarked offerIds={[4, 5]} onClose={() => {}} onDone={() => {}} />);
    fireEvent.click(await screen.findByRole("button", { name: "Mark these 2 photos and delete" }));
    await waitFor(() => expect(engine.callsTo("ratings/delete_red_x_photos")).toEqual([{ photo_ids: [4, 5] }]));
    expect(engine.callsTo("ratings/toggle_red_x")).toEqual([{ photo_ids: [4, 5] }]);
  });
});

describe("The delete vault", () => {
  const rows = () => [vaultRow(1), vaultRow(2, { reason: "duplicate" }), vaultRow(3, { purged: "2026-04-03T09:00:00" })];

  it("lists what is in the vault, why and when", async () => {
    engine.on("vault/list_deleted_photos", () => page(rows()));
    shown(<DeleteVault onClose={() => {}} onChanged={() => {}} />);
    expect(await screen.findByText("A copy settled as a duplicate")).toBeInTheDocument();
    expect(screen.getAllByText("Marked with D in Photo Review")).toHaveLength(2);
    expect(screen.getByText(/2 photos can be restored · 6.0 MB/)).toBeInTheDocument();
    expect(screen.getByText("File erased 3 Apr 2026")).toBeInTheDocument();
    // An erased photo cannot be ticked: it can never come back.
    expect(screen.queryByRole("checkbox", { name: "Tick IMG_1003.jpg" })).toBeNull();
  });

  it("restores the ticked photos", async () => {
    engine.on("vault/list_deleted_photos", () => page(rows()));
    engine.on("vault/restore_deleted_photos", (p) => ({ changed: (p.photo_ids as number[]).length, failed: [] }));
    const onChanged = vi.fn();
    shown(<DeleteVault onClose={() => {}} onChanged={onChanged} />);
    fireEvent.click(await screen.findByRole("button", { name: "Restore 0 photos" }));
    expect(await screen.findByText(/Tick the photos to bring back first/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("checkbox", { name: "Tick IMG_1002.jpg" }));
    fireEvent.click(screen.getByRole("button", { name: "Restore 1 photo" }));
    await waitFor(() => expect(engine.callsTo("vault/restore_deleted_photos")).toEqual([{ photo_ids: [2] }]));
    expect(await screen.findByText(/1 photo brought back to their date folders/)).toBeInTheDocument();
    expect(onChanged).toHaveBeenCalled();
  });

  it("erasing chosen files asks twice on screen, then runs the purge job", async () => {
    engine.on("vault/list_deleted_photos", () => page(rows()));
    engine.on("vault/start_purge_deleted_photos", () => 77);
    engine.on("jobs/get_job", () => ({ job_id: 77, type: "vault_purge", state: "succeeded", progress_done: 1, progress_total: 1, message: null, result: { changed: 1, failed: [], bytes_freed: 3 * MB }, errors: [], created: "", started: null, finished: null }));
    shown(<DeleteVault onClose={() => {}} onChanged={() => {}} />);
    fireEvent.click(await screen.findByRole("checkbox", { name: "Tick IMG_1001.jpg" }));
    fireEvent.click(screen.getByRole("button", { name: "Erase 1 file for good…" }));
    const ask = screen.getByRole("alertdialog", { name: "Erase for good" });
    expect(within(ask).getByText(/cannot be restored afterwards/)).toBeInTheDocument();
    expect(engine.callsTo("vault/start_purge_deleted_photos")).toEqual([]);
    fireEvent.click(within(ask).getByRole("button", { name: "Yes, erase 1 file for good" }));
    await waitFor(() => expect(engine.callsTo("vault/start_purge_deleted_photos")).toEqual([{ photo_ids: [1] }]));
    expect(await screen.findByText(/1 file erased for good, 3.0 MB freed/)).toBeInTheDocument();
  });

  it("Empty the vault shows what will go; Keep them changes nothing", async () => {
    engine.on("vault/list_deleted_photos", () => page(rows()));
    engine.on("vault/preview_purge_vault", () => ({ files: 2, total_bytes: 6 * MB, oldest_deleted: "2026-11-02T10:00:00" }));
    engine.on("vault/start_purge_vault", () => {
      throw new FakeError(409, "CONFLICT", "a vault purge is already running");
    });
    shown(<DeleteVault onClose={() => {}} onChanged={() => {}} />);
    fireEvent.click(await screen.findByRole("button", { name: "Empty the vault…" }));
    expect(await screen.findByText(/erase 2 files \(6.0 MB\), the oldest deleted on 2 Nov 2026/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Keep them" }));
    expect(screen.queryByRole("alertdialog")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Empty the vault…" }));
    fireEvent.click(await screen.findByRole("button", { name: "Yes, erase 2 files for good" }));
    expect(await screen.findByText(/a vault purge is already running/)).toBeInTheDocument();
  });
});

describe("in Photo Review", () => {
  async function start() {
    render(<App />);
    await screen.findByRole("gridcell", { name: /IMG_1001/ });
  }
  const key = (k: string, ctrlKey = false) =>
    act(() => {
      window.dispatchEvent(new KeyboardEvent("keydown", { key: k, ctrlKey, bubbles: true }));
    });

  it("the Delete key opens Delete marked photos for the red-X photos, never deleting by itself", async () => {
    marked([2]);
    await start();
    fireEvent.click(screen.getByRole("gridcell", { name: /IMG_1001/ }));
    key("Delete");
    expect(await screen.findByRole("listitem", { name: "IMG_1002.jpg: delete" })).toBeInTheDocument();
    expect(engine.callsTo("ratings/delete_red_x_photos")).toEqual([]);
    // Keys inside the window stay there: D does not mark a photo in the grid.
    act(() => {
      screen.getByRole("dialog", { name: "Delete marked photos" }).dispatchEvent(new KeyboardEvent("keydown", { key: "d", bubbles: true }));
    });
    expect(engine.callsTo("ratings/toggle_red_x")).toEqual([]);
  });

  it("the Delete key with nothing marked offers to mark the selection", async () => {
    marked([]);
    await start();
    fireEvent.click(screen.getByRole("gridcell", { name: /IMG_1003/ }));
    key("Delete");
    expect(await screen.findByRole("button", { name: "Mark this photo and delete" })).toBeInTheDocument();
  });

  it("Ctrl+Delete opens the last look without an offer", async () => {
    marked([]);
    await start();
    fireEvent.click(screen.getByRole("gridcell", { name: /IMG_1003/ }));
    key("Delete", true);
    expect(await screen.findByRole("status", { name: "Nothing is marked for delete" })).toBeInTheDocument();
  });

  it("the sidebar's Delete vault and right-click › Delete marked photos… open their windows", async () => {
    engine.on("vault/list_deleted_photos", () => page([]));
    marked([]);
    await start();
    const side = within(screen.getByRole("navigation", { name: "Sidebar" }));
    fireEvent.click(await side.findByRole("button", { name: /^Trash/ }));
    fireEvent.click(await side.findByRole("button", { name: /^Delete vault/ }));
    expect(await screen.findByRole("status", { name: "The delete vault is empty" })).toBeInTheDocument();
    expect(screen.getByText("Nothing in the vault")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Restore 0 photos/ })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    fireEvent.contextMenu(screen.getByRole("gridcell", { name: /IMG_1001/ }));
    fireEvent.click(screen.getByRole("button", { name: /^Delete marked photos/ }));
    expect(await screen.findByRole("dialog", { name: "Delete marked photos" })).toBeInTheDocument();
  });

  it("the right-click menu adds to an album, marks for delete and opens Delete marked photos", async () => {
    marked([]);
    engine.on("albums/list_recent_albums", () => page([]));
    await start();
    const rightClick = async () => {
      fireEvent.contextMenu(screen.getByRole("gridcell", { name: /IMG_1004/ }));
      return screen.findByRole("menu");
    };
    fireEvent.click(within(await rightClick()).getByRole("button", { name: /Mark for delete/ }));
    await waitFor(() => expect(engine.callsTo("ratings/toggle_red_x")).toEqual([{ photo_ids: [4] }]));
    fireEvent.click(within(await rightClick()).getByRole("button", { name: /Add to album/ }));
    expect(await screen.findByRole("dialog", { name: "Add 1 photo to an album" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    fireEvent.click(within(await rightClick()).getByRole("button", { name: /Delete marked photos/ }));
    expect(await screen.findByRole("button", { name: "Mark this photo and delete" })).toBeInTheDocument();
  });
});

describe("Delete with no delete vault yet (CC-026)", () => {
  it("makes the vault beside the archive, says where once, and moves the photos", async () => {
    marked([]);
    engine.on("storage/get_root_in_use", () => ({
      root: { root_id: 7, kind: "delete_vault", name: "Delete vault", position: null, fill_limit_pct: null, status: "active", volume_label: null, located_here: true, used_bytes: 0, free_bytes: 0, first_year: null, last_year: null },
      created: true, folder_name: "Photos - Delete vault", untidy: false,
    }));
    engine.on("ratings/delete_red_x_photos", (p) => ({ changed: (p.photo_ids as number[]).length, failed: [] }));
    shown(<DeleteMarked offerIds={[1, 2]} onClose={() => {}} onDone={() => {}} />);
    fireEvent.click(await screen.findByRole("button", { name: "Mark these 2 photos and delete" }));
    expect(await screen.findByText(/Deleted photos now go to a new folder named “Photos - Delete vault”, beside your archive folder/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Change it in Settings › Archive and disks" })).toBeInTheDocument();
    await waitFor(() => expect(engine.callsTo("ratings/delete_red_x_photos")).toEqual([{ photo_ids: [1, 2] }]));
    expect(await screen.findByText(/2 photos moved to the delete vault/)).toBeInTheDocument();
  });

  it("when it cannot be made, asks where deleted photos go, shows the folder, then carries on", async () => {
    marked([]);
    let placed = false;
    engine.on("storage/get_root_in_use", () => {
      if (placed) return { root: { root_id: 8, kind: "delete_vault", name: "Delete vault", position: null, fill_limit_pct: null, status: "active", volume_label: null, located_here: true, used_bytes: 0, free_bytes: 0, first_year: null, last_year: null }, created: false, folder_name: null, untidy: false };
      throw new FakeError(412, "PRECONDITION_FAILED", "the folder Photos - Delete vault could not be made beside the archive folder (Permission denied)", { needs: "choose_folder", kind: "delete_vault" });
    });
    engine.on("storage/preview_root_place", (p) => `${p.location}/Delete vault`);
    engine.on("storage/set_root_place", () => ({
      ...((placed = true) && {}),
      root: { root_id: 8, kind: "delete_vault", name: "Delete vault", position: null, fill_limit_pct: null, status: "active", volume_label: null, located_here: true, used_bytes: 0, free_bytes: 0, first_year: null, last_year: null },
      created: true, folder_name: null, untidy: false,
    }));
    engine.on("ratings/delete_red_x_photos", (p) => ({ changed: (p.photo_ids as number[]).length, failed: [] }));
    shown(<DeleteMarked offerIds={[1, 2]} onClose={() => {}} onDone={() => {}} />);
    fireEvent.click(await screen.findByRole("button", { name: "Mark these 2 photos and delete" }));
    expect(await screen.findByText("Deleted photos need a place to go before they can be moved.")).toBeInTheDocument();
    expect(screen.getByText(/could not be made beside the archive folder \(Permission denied\)\. Nothing has been moved or marked yet\./)).toBeInTheDocument();
    expect(engine.callsTo("ratings/toggle_red_x")).toHaveLength(0);
    fireEvent.click(screen.getByRole("button", { name: "Choose where deleted photos go…" }));
    expect(await screen.findByText(/Type the full path of a folder first/)).toBeInTheDocument();     // never greyed out: it says why
    fireEvent.change(screen.getByLabelText("Folder on this computer"), { target: { value: "/media/usb" } });
    fireEvent.click(screen.getByRole("button", { name: "Choose where deleted photos go…" }));
    expect(await screen.findByText("/media/usb/Delete vault")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Use this place" }));
    await waitFor(() => expect(engine.callsTo("storage/set_root_place")).toEqual([{ kind: "delete_vault", location: "/media/usb" }]));
    expect(await screen.findByText(/Deleted photos now go to \/media\/usb\/Delete vault/)).toBeInTheDocument();
    await waitFor(() => expect(engine.callsTo("ratings/delete_red_x_photos")).toEqual([{ photo_ids: [1, 2] }]));
  });
});
