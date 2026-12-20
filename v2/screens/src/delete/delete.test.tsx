import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import type { DeletedPhoto } from "../api/types";
import { NoticeArea, NoticeProvider } from "../state/notices";
import { FakeError, fakeEngine, photo, type FakeEngine } from "../test/fakeEngine";
import { trashWords } from "../components/Sidebar";
import { signalChange } from "../state/changes";
import { TRASH_LINE, Trash, type TrashStart } from "./Trash";

const page = <T,>(items: T[]) => ({ items, next_cursor: "", total: items.length });
const MB = 1024 * 1024;

let engine: FakeEngine;
beforeEach(() => {
  engine = fakeEngine(9);
});
afterEach(() => engine.restore());

function shown(start: TrashStart = "marked", offerIds: number[] = [], onChanged = () => {}, onClose = () => {}) {
  return render(
    <NoticeProvider>
      <Trash start={start} offerIds={offerIds} onClose={onClose} onChanged={onChanged} />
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

function vault(rows: DeletedPhoto[]) {
  engine.on("vault/list_deleted_photos", () => page(rows));
}

const markedPart = () => screen.getByRole("region", { name: /Marked to delete/ });
const vaultPart = () => screen.getByRole("region", { name: /In the delete vault/ });
/** The pinned action bar at the bottom of the window: the buttons of the section in view. */
const barPart = () => screen.getByRole("region", { name: "Buttons for the section in view" });
const switchTo = (name: RegExp) => fireEvent.click(within(screen.getByRole("group", { name: "Which section the buttons act on" })).getByRole("button", { name }));

/**
 * A small engine that keeps its state, as the real one does: the red-X photos, the vault's records,
 * erasing (record kept, marked erased) and forgetting (record gone). Jobs finish at once.
 */
function library(red: number[], inVault: DeletedPhoto[] = []) {
  const redX = new Set(red);
  let rows = [...inVault];
  let lastJob: { changed: number; failed: never[]; bytes_freed: number } = { changed: 0, failed: [], bytes_freed: 0 };
  let jobs = 0;
  const today = "2026-12-17T09:00:00";
  engine.on("ratings/list_red_x_photos", () => ({ photos: page([...redX].map((id) => photo(id, { red_x: true }))), count: redX.size, total_bytes: redX.size * 2 * MB }));
  let before: number[] = [];
  engine.on("ratings/toggle_red_x", (p) => {
    const ids = p.photo_ids as number[];
    before = [...redX];
    const add = ids.some((id) => !redX.has(id));
    ids.forEach((id) => (add ? redX.add(id) : redX.delete(id)));
    return { action: add ? "added" : "removed", changed: ids.length, failed: [] };
  });
  engine.on("ratings/undo_last_apply", () => {
    redX.clear();
    before.forEach((id) => redX.add(id));
    return { changed: 1, failed: [] };
  });
  engine.on("ratings/delete_red_x_photos", (p) => {
    const ids = p.photo_ids as number[];
    ids.forEach((id, i) => {
      redX.delete(id);
      rows = [vaultRow(id, { deleted_id: 500 + ids.length * jobs + i, deleted: today }), ...rows];
    });
    return { changed: ids.length, failed: [] };
  });
  engine.on("vault/list_deleted_photos", () => page(rows));
  engine.on("vault/restore_deleted_photos", (p) => {
    const ids = p.photo_ids as number[];
    rows = rows.filter((r) => !ids.includes(r.photo.photo_id));
    return { changed: ids.length, failed: [] };
  });
  const erase = (ids: number[]) => {
    const hit = rows.filter((r) => ids.includes(r.photo.photo_id) && !r.purged);
    rows = rows.map((r) => (hit.includes(r) ? { ...r, purged: today } : r));
    lastJob = { changed: hit.length, failed: [], bytes_freed: hit.length * 3 * MB };
    return ++jobs;
  };
  engine.on("vault/start_purge_deleted_photos", (p) => erase(p.photo_ids as number[]));
  engine.on("vault/start_purge_vault", () => erase(rows.map((r) => r.photo.photo_id)));
  engine.on("vault/preview_purge_vault", () => {
    const waiting = rows.filter((r) => !r.purged);
    return { files: waiting.length, total_bytes: waiting.length * 3 * MB, oldest_deleted: waiting.length ? waiting[waiting.length - 1].deleted : null };
  });
  engine.on("vault/start_forget_deleted_photos", (p) => {
    const ids = p.photo_ids as number[];
    const hit = rows.filter((r) => ids.includes(r.photo.photo_id));
    rows = rows.filter((r) => !hit.includes(r));
    lastJob = { changed: hit.length, failed: [], bytes_freed: hit.filter((r) => !r.purged).length * 3 * MB };
    return ++jobs;
  });
  engine.on("jobs/get_job", (p) => ({ job_id: p.job_id, type: "purge_vault", state: "succeeded", progress_done: 1, progress_total: 1, message: null, result: lastJob, errors: [], created: "", started: null, finished: null }));
}

/** What the window shows, as text: the same after a reopen. */
const words = () => screen.getByRole("dialog", { name: "Trash" }).textContent;

describe("Trash: one window, two ways in (D-46)", () => {
  it("the Delete-key way opens at Marked to delete, with both sections and the explanation", async () => {
    library([1, 2, 3], [vaultRow(7)]);
    shown("marked");
    const dialog = await screen.findByRole("dialog", { name: "Trash" });
    expect(within(dialog).getByText(TRASH_LINE)).toBeInTheDocument();
    expect(await within(markedPart()).findByRole("listitem", { name: "IMG_1001.jpg: delete" })).toBeInTheDocument();
    expect(within(markedPart()).getByText(/not deleted yet/)).toBeInTheDocument();
    expect(within(barPart()).getByText(/will go to the delete vault · 6.0 MB/)).toBeInTheDocument();
    expect(await within(vaultPart()).findByText("IMG_1007.jpg")).toBeInTheDocument();
    expect(within(barPart()).getByRole("button", { name: /Delete 3 photos/ })).toBeInTheDocument();
  });

  it("the sidebar way opens at In the delete vault; an empty section says so in plain words", async () => {
    library([], []);
    const scrolled = vi.fn();
    Element.prototype.scrollIntoView = scrolled;
    shown("vault");
    expect(await within(markedPart()).findByRole("status", { name: "Nothing is marked to delete" })).toBeInTheDocument();
    expect(await within(vaultPart()).findByRole("status", { name: "The delete vault is empty" })).toBeInTheDocument();
    await waitFor(() => expect(scrolled).toHaveBeenCalled());
    // nothing greyed out, nothing to act on: no buttons with 0
    expect(screen.queryByRole("button", { name: /Delete 0 photos/ })).toBeNull();
    expect(screen.queryByRole("button", { name: /Restore 0 photos/ })).toBeNull();
  });

  it("after Delete the window stays open and the photos show in the delete vault; Undo brings them back", async () => {
    library([1, 2, 3]);
    const onChanged = vi.fn();
    const onClose = vi.fn();
    shown("marked", [], onChanged, onClose);
    fireEvent.click(await screen.findByRole("listitem", { name: "IMG_1002.jpg: delete" }));
    expect(screen.getByText(/1 photo unmarked: they stay in the archive/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Delete 2 photos/ }));
    expect(await within(vaultPart()).findByText("IMG_1001.jpg")).toBeInTheDocument();
    expect(within(vaultPart()).getByText("IMG_1003.jpg")).toBeInTheDocument();
    expect(engine.callsTo("ratings/toggle_red_x")).toEqual([{ photo_ids: [2] }]);
    expect(engine.callsTo("ratings/delete_red_x_photos")).toEqual([{ photo_ids: [1, 3] }]);
    expect(onClose).not.toHaveBeenCalled();
    expect(onChanged).toHaveBeenCalled();
    expect(await screen.findByText(/2 photos moved to the delete vault, shown below/)).toBeInTheDocument();
    act(() => void fireEvent.keyDown(window, { key: "z", ctrlKey: true })); // Ctrl+Z: the app's undo
    await waitFor(() => expect(engine.callsTo("vault/restore_deleted_photos")).toEqual([{ photo_ids: [1, 3], keep_red_x: true }]));
    await waitFor(() => expect(within(vaultPart()).queryByText("IMG_1001.jpg")).toBeNull());
  });

  it("Unmark all is saved at once: Trash opened again has nothing marked; Mark all again and Undo work too", async () => {
    library([1, 2]);
    const first = shown("marked");
    await screen.findByRole("listitem", { name: "IMG_1001.jpg: delete" });
    fireEvent.click(screen.getByRole("button", { name: /Unmark all/ }));
    await waitFor(() => expect(engine.callsTo("ratings/toggle_red_x")).toEqual([{ photo_ids: [1, 2] }]));
    expect(screen.getByRole("listitem", { name: /IMG_1001.jpg: keep/ })).toBeInTheDocument(); // still in view, to mark again
    first.unmount();
    const again = shown("marked");
    expect(await within(markedPart()).findByRole("status", { name: "Nothing is marked to delete" })).toBeInTheDocument();
    again.unmount();

    library([1, 2]);
    shown("marked");
    await screen.findByRole("listitem", { name: "IMG_1001.jpg: delete" });
    fireEvent.click(screen.getByRole("button", { name: /Unmark all/ }));
    expect(await screen.findByText("Unmarked 2 photos: not to be deleted.")).toBeInTheDocument();
    act(() => void fireEvent.keyDown(window, { key: "z", ctrlKey: true }));
    expect(await screen.findByRole("listitem", { name: "IMG_1001.jpg: delete" })).toBeInTheDocument();
    expect(engine.callsTo("ratings/undo_last_apply")).toHaveLength(1);
  });

  it("Ctrl+Z after Restore or Erase says it can't be undone, and takes back nothing older", async () => {
    library([1], [vaultRow(7)]);
    shown("vault");
    fireEvent.click(await screen.findByRole("listitem", { name: "IMG_1001.jpg: delete" })); // the older change
    await waitFor(() => expect(engine.callsTo("ratings/toggle_red_x")).toHaveLength(1));
    switchTo(/In the vault/);
    fireEvent.click(await screen.findByRole("checkbox", { name: "Tick IMG_1007.jpg" }));
    fireEvent.click(screen.getByRole("button", { name: /^Restore 1 photo/ }));
    await waitFor(() => expect(engine.callsTo("vault/restore_deleted_photos")).toHaveLength(1));
    await waitFor(() => expect(within(vaultPart()).queryByText("IMG_1007.jpg")).toBeNull());
    act(() => void fireEvent.keyDown(window, { key: "z", ctrlKey: true }));
    expect(await screen.findByText(/can(no|')t be undone/i)).toBeInTheDocument();
    expect(engine.callsTo("ratings/undo_last_apply")).toHaveLength(0);
  });

  it("Erase N files for good keeps the record, in the Erased files group", async () => {
    library([], [vaultRow(1), vaultRow(2)]);
    shown("vault");
    fireEvent.click(await screen.findByRole("checkbox", { name: "Tick IMG_1001.jpg" }));
    fireEvent.click(screen.getByRole("button", { name: "Erase 1 file for good…" }));
    const ask = screen.getByRole("alertdialog", { name: "Erase for good" });
    expect(within(ask).getByText(/cannot be restored afterwards/)).toBeInTheDocument();
    expect(engine.callsTo("vault/start_purge_deleted_photos")).toEqual([]);
    fireEvent.click(within(ask).getByRole("button", { name: "Yes, erase 1 file for good" }));
    expect(await screen.findByText(/1 file erased for good, 3.0 MB freed. Their records stay in the vault under “Erased files”/)).toBeInTheDocument();
    const group = await within(vaultPart()).findByRole("button", { name: /Erased files \(1\): records kept, files gone/ });
    expect(group).toHaveAttribute("aria-expanded", "true");            // opened, so the row is seen to stay
    expect(within(vaultPart()).getByText("IMG_1001.jpg")).toBeInTheDocument();
    expect(within(vaultPart()).getByText("File erased 17 Dec 2026")).toBeInTheDocument();
    fireEvent.click(group);
    expect(within(vaultPart()).queryByText("IMG_1001.jpg")).toBeNull();
    expect(within(vaultPart()).getByText("IMG_1002.jpg")).toBeInTheDocument();
  });

  it("Empty the vault does the same: every record stays, in the Erased files group", async () => {
    library([], [vaultRow(1), vaultRow(2)]);
    shown("vault");
    fireEvent.click(await within(barPart()).findByRole("button", { name: "Empty the vault…" }));
    expect(await screen.findByText(/erase 2 files \(6.0 MB\)/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Yes, erase 2 files for good" }));
    expect(await within(vaultPart()).findByRole("button", { name: /Erased files \(2\): records kept, files gone/ })).toBeInTheDocument();
    expect(within(vaultPart()).getByText("No photos are waiting in the vault: nothing can be restored.")).toBeInTheDocument();
    expect(within(vaultPart()).getAllByText("File erased 17 Dec 2026")).toHaveLength(2);
  });

  it("a reopen shows exactly what was there before closing", async () => {
    library([4], [vaultRow(1), vaultRow(2)]);
    const first = shown("vault");
    fireEvent.click(await screen.findByRole("checkbox", { name: "Tick IMG_1001.jpg" }));
    fireEvent.click(screen.getByRole("button", { name: "Erase 1 file for good…" }));
    fireEvent.click(screen.getByRole("button", { name: "Yes, erase 1 file for good" }));
    await within(vaultPart()).findByText("File erased 17 Dec 2026");
    switchTo(/^Marked to delete/);
    fireEvent.click(within(barPart()).getByRole("button", { name: /Delete 1 photo/ }));
    await within(vaultPart()).findByText("IMG_1004.jpg");
    await screen.findByText(/1 photo moved to the delete vault/);
    const before = words();
    first.unmount();
    shown("vault");
    await within(vaultPart()).findByText("IMG_1004.jpg");
    fireEvent.click(within(vaultPart()).getByRole("button", { name: /Erased files \(1\)/ }));   // closed on a reopen: open it as it was
    await within(vaultPart()).findByText("File erased 17 Dec 2026");
    expect(words()).toBe(before);
  });

  it("restores the ticked photos; an erased one cannot come back and says why", async () => {
    library([], [vaultRow(1), vaultRow(2, { reason: "duplicate" }), vaultRow(3, { purged: "2026-04-03T09:00:00" })]);
    const onChanged = vi.fn();
    shown("vault", [], onChanged);
    expect(await screen.findByText("A copy settled as a duplicate")).toBeInTheDocument();
    expect(screen.getByText(/2 photos can be restored · 6.0 MB · 1 file erased/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Restore 0 photos" }));
    expect(await screen.findByText(/Tick the photos to bring back first/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Erased files \(1\)/ }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Tick IMG_1003.jpg" }));
    fireEvent.click(screen.getByRole("button", { name: "Restore 0 photos" }));
    expect(await screen.findByText(/were erased, so they cannot come back/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("checkbox", { name: "Tick IMG_1002.jpg" }));
    fireEvent.click(screen.getByRole("button", { name: "Restore 1 photo" }));
    await waitFor(() => expect(engine.callsTo("vault/restore_deleted_photos")).toEqual([{ photo_ids: [2] }]));
    expect(await screen.findByText(/1 photo brought back to their date folders/)).toBeInTheDocument();
    await waitFor(() => expect(within(vaultPart()).queryByText("IMG_1002.jpg")).toBeNull());
    expect(onChanged).toHaveBeenCalled();
  });

  it("a photo rejected while waiting goes back to Waiting for approval, and the message says so (F1, CC-088)", async () => {
    library([], [vaultRow(1), vaultRow(2, { reason: "rejected" })]);
    engine.on("vault/restore_deleted_photos", () => ({ changed: 2, failed: [], waiting: 1 }));
    shown("vault");
    fireEvent.click(await screen.findByRole("checkbox", { name: "Tick IMG_1001.jpg" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Tick IMG_1002.jpg" }));
    fireEvent.click(screen.getByRole("button", { name: "Restore 2 photos" }));
    expect(await screen.findByText(/1 photo brought back to their date folders.*1 photo is back in Waiting for approval, as before/)).toBeInTheDocument();
  });

  it("Erase and forget completely spells out the difference, then the rows leave the list, erased ones too", async () => {
    library([], [vaultRow(1), vaultRow(2), vaultRow(3, { purged: "2026-04-03T09:00:00" })]);
    shown("vault");
    fireEvent.click(await within(barPart()).findByRole("button", { name: "Erase and forget completely…" }));
    expect(await screen.findByText(/Tick the photos to forget first/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("checkbox", { name: "Tick IMG_1001.jpg" }));
    fireEvent.click(screen.getByRole("button", { name: /Erased files \(1\)/ }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Tick IMG_1003.jpg" }));
    fireEvent.click(screen.getByRole("button", { name: "Erase and forget completely…" }));
    const ask = screen.getByRole("alertdialog", { name: "Erase and forget completely" });
    expect(ask).toHaveTextContent(
      "Erase for good: the file is gone, a record stays so the app can recognise the photo if it turns up again. Erase and forget completely: the file and every record are gone; if the photo is imported again it comes back as new.",
    );
    expect(ask).toHaveTextContent("(1 of them erased already.)");
    expect(engine.callsTo("vault/start_forget_deleted_photos")).toEqual([]);
    fireEvent.click(within(ask).getByRole("button", { name: "Keep them" }));
    expect(screen.queryByRole("alertdialog")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Erase and forget completely…" }));
    fireEvent.click(screen.getByRole("button", { name: "Yes, erase and forget 2 photos" }));
    await waitFor(() => expect(engine.callsTo("vault/start_forget_deleted_photos")).toEqual([{ photo_ids: [1, 3] }]));
    expect(await screen.findByText(/2 photos forgotten completely, 3.0 MB freed: their files and every record are gone, so they have left this list/)).toBeInTheDocument();
    await waitFor(() => expect(within(vaultPart()).queryByText("IMG_1001.jpg")).toBeNull());
    expect(within(vaultPart()).queryByText("IMG_1003.jpg")).toBeNull();
    expect(within(vaultPart()).queryByRole("button", { name: /Erased files/ })).toBeNull();
    expect(within(vaultPart()).getByText("IMG_1002.jpg")).toBeInTheDocument();
  });

  it("a refused erase is explained on screen", async () => {
    vault([vaultRow(1)]);
    marked([]);
    engine.on("vault/preview_purge_vault", () => ({ files: 1, total_bytes: 3 * MB, oldest_deleted: "2026-11-02T10:00:00" }));
    engine.on("vault/start_purge_vault", () => {
      throw new FakeError(409, "CONFLICT", "a vault purge is already running");
    });
    shown("vault");
    fireEvent.click(await screen.findByRole("button", { name: "Empty the vault…" }));
    fireEvent.click(await screen.findByRole("button", { name: "Yes, erase 1 file for good" }));
    expect(await screen.findByText(/a vault purge is already running/)).toBeInTheDocument();
  });
});

describe("Trash while something changes elsewhere", () => {
  it("reads both lists again and leaves every tick as it was: a photo you chose to keep stays kept", async () => {
    library([1, 2, 3], [vaultRow(7)]);
    shown("marked");
    fireEvent.click(await within(markedPart()).findByRole("listitem", { name: "IMG_1002.jpg: delete" }));
    expect(await within(markedPart()).findByRole("listitem", { name: /IMG_1002.jpg: keep/ })).toBeInTheDocument();
    marked([1, 3, 4]); // a photo was marked in another window
    act(() => signalChange(["marks"]));
    expect(await within(markedPart()).findByRole("listitem", { name: "IMG_1004.jpg: delete" })).toBeInTheDocument();
    expect(within(markedPart()).getByRole("listitem", { name: /IMG_1002.jpg: keep/ })).toBeInTheDocument();
    expect(within(barPart()).getByRole("button", { name: /Delete 3 photos/ })).toBeInTheDocument();
  });

  it("the sidebar says in words what its Trash number counts", () => {
    expect(trashWords({ marked: 2, vault: 1 })).toBe("2 marked to delete, 1 deleted (you can bring it back)");
    expect(trashWords({ marked: 0, vault: 3 })).toBe("3 deleted (you can bring them back)");
    expect(trashWords({ marked: 0, vault: 0 })).toBe("");
  });
});

describe("Trash with many photos: every action within reach (the operator: \"the button is way down\")", () => {
  const range = (from: number, n: number) => Array.from({ length: n }, (_, i) => from + i);
  const long = () => library(range(1, 200), range(1001, 300).map((id) => vaultRow(id)));
  const inFoot = (el: HTMLElement) => {
    expect(el.closest(".modal-foot")).not.toBeNull();       // the pinned bar, outside the scrolling list
    expect(el.closest(".modal-body")).toBeNull();
  };

  it("opened by the Delete key: the Delete button is pinned, not at the end of 200 photos; the vault list is collapsed", async () => {
    long();
    shown("marked");
    const del = await within(barPart()).findByRole("button", { name: /Delete 200 photos/ });
    inFoot(del);
    expect(within(barPart()).getByText(/will go to the delete vault/)).toBeInTheDocument();
    expect(within(markedPart()).getAllByRole("listitem")).toHaveLength(200);           // the section opened at is whole
    await within(vaultPart()).findByText("IMG_2001.jpg");
    expect(within(vaultPart()).getAllByRole("checkbox")).toHaveLength(6);              // the other is a few rows
    fireEvent.click(within(vaultPart()).getByRole("button", { name: "Show all 300 photos" }));
    expect(within(vaultPart()).getAllByRole("checkbox")).toHaveLength(300);
    expect(within(vaultPart()).queryByRole("button", { name: /Show all/ })).toBeNull();
  });

  it("opened from the delete vault: its buttons are pinned; the marked photos are collapsed", async () => {
    long();
    const into: Element[] = [];
    Element.prototype.scrollIntoView = function (this: Element) {
      into.push(this);
    };
    shown("vault");
    const restore = await within(barPart()).findByRole("button", { name: "Restore 0 photos" });
    await waitFor(() => expect(into).toContain(vaultPart().parentElement));   // once both lists are in
    inFoot(restore);
    for (const name of ["Tick all", "Erase 0 files for good…", "Erase and forget completely…", "Empty the vault…"]) inFoot(within(barPart()).getByRole("button", { name }));
    expect(await within(vaultPart()).findAllByRole("checkbox")).toHaveLength(300);
    expect(await within(markedPart()).findAllByRole("listitem")).toHaveLength(12);
    fireEvent.click(within(markedPart()).getByRole("button", { name: "Show all 200 photos" }));
    expect(within(markedPart()).getAllByRole("listitem")).toHaveLength(200);
  });

  it("the switch on the bar changes its buttons, and shows each section's count", async () => {
    long();
    shown("marked");
    await within(barPart()).findByRole("button", { name: /Delete 200 photos/ });
    await waitFor(() => expect(screen.getByRole("button", { name: "In the vault · 300" })).toHaveAttribute("aria-pressed", "false"));
    expect(screen.getByRole("button", { name: "Marked to delete · 200" })).toHaveAttribute("aria-pressed", "true");
    switchTo(/^In the vault/);
    expect(within(barPart()).queryByRole("button", { name: /Delete 200 photos/ })).toBeNull();
    expect(within(barPart()).getByRole("button", { name: "Empty the vault…" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "In the vault · 300" })).toHaveAttribute("aria-pressed", "true");
    switchTo(/^Marked to delete/);
    expect(within(barPart()).getByRole("button", { name: /Delete 200 photos/ })).toBeInTheDocument();
    expect(within(barPart()).getByRole("button", { name: "Unmark all" })).toBeInTheDocument();
  });

  it("the bar follows the section last clicked, and the section scrolled into view", async () => {
    long();
    shown("marked");
    fireEvent.click(await within(vaultPart()).findByRole("checkbox", { name: "Tick IMG_2001.jpg" }));
    expect(within(barPart()).getByText("1 ticked")).toBeInTheDocument();
    expect(within(barPart()).getByRole("button", { name: "Restore 1 photo" })).toBeInTheDocument();
    fireEvent.click(within(markedPart()).getByRole("listitem", { name: "IMG_1001.jpg: delete" }));
    expect(within(barPart()).getByRole("button", { name: /Delete 199 photos/ })).toBeInTheDocument();
    // scrolled so the vault fills the list: the bar shows the vault's buttons
    const body = document.querySelector(".modal-body") as HTMLElement;
    const rect = (top: number, bottom: number) => ({ top, bottom, left: 0, right: 0, width: 0, height: bottom - top, x: 0, y: top, toJSON: () => ({}) });
    body.getBoundingClientRect = () => rect(0, 600);
    markedPart().parentElement!.getBoundingClientRect = () => rect(-3000, 80);
    vaultPart().parentElement!.getBoundingClientRect = () => rect(80, 4000);
    fireEvent.scroll(body);
    expect(within(barPart()).getByRole("button", { name: "Empty the vault…" })).toBeInTheDocument();
  });

  it("Ctrl+Delete deletes the marked photos even while the bar shows the vault", async () => {
    long();
    shown("vault");
    await within(barPart()).findByRole("button", { name: "Empty the vault…" });
    await within(markedPart()).findAllByRole("listitem");
    act(() => {
      window.dispatchEvent(new KeyboardEvent("keydown", { key: "Delete", ctrlKey: true, bubbles: true }));
    });
    await waitFor(() => expect(engine.callsTo("ratings/delete_red_x_photos").flatMap((c) => c.photo_ids as number[])).toHaveLength(200));
    expect(await screen.findByText(/200 photos moved to the delete vault/)).toBeInTheDocument();
    await waitFor(() => expect(within(barPart()).getByRole("button", { name: "Empty the vault…" })).toBeInTheDocument());
  });

  it("the erase confirmations show right above the pinned bar, never scrolled away", async () => {
    long();
    shown("vault");
    fireEvent.click(await within(vaultPart()).findByRole("checkbox", { name: "Tick IMG_2001.jpg" }));
    fireEvent.click(within(barPart()).getByRole("button", { name: "Erase 1 file for good…" }));
    inFoot(screen.getByRole("alertdialog", { name: "Erase for good" }));
    fireEvent.click(screen.getByRole("button", { name: "Keep them" }));
    fireEvent.click(within(barPart()).getByRole("button", { name: "Erase and forget completely…" }));
    inFoot(screen.getByRole("alertdialog", { name: "Erase and forget completely" }));
    fireEvent.click(screen.getByRole("button", { name: "Keep them" }));
    fireEvent.click(within(barPart()).getByRole("button", { name: "Empty the vault…" }));
    const empty = await screen.findByRole("alertdialog", { name: "Erase for good" });
    inFoot(empty);
    expect(empty).toHaveTextContent("erase 300 files");
  });
});

describe("Marked to delete", () => {
  it("Ctrl+Delete in the window deletes; failures are explained and not offered for Undo", async () => {
    marked([1, 2]);
    vault([]);
    engine.on("ratings/delete_red_x_photos", () => ({ changed: 1, failed: [{ id: 2, code: "CONFLICT", reason: "the photo no longer has the red X" }] }));
    engine.on("vault/restore_deleted_photos", (p) => ({ changed: (p.photo_ids as number[]).length, failed: [] }));
    shown();
    await screen.findByRole("listitem", { name: "IMG_1001.jpg: delete" });
    act(() => {
      window.dispatchEvent(new KeyboardEvent("keydown", { key: "Delete", ctrlKey: true, bubbles: true }));
    });
    expect(await screen.findByText(/1 photo moved to the delete vault.*1 could not be moved: the photo no longer has the red X/)).toBeInTheDocument();
    act(() => void fireEvent.keyDown(window, { key: "z", ctrlKey: true })); // Ctrl+Z: the app's undo
    await waitFor(() => expect(engine.callsTo("vault/restore_deleted_photos")).toEqual([{ photo_ids: [1], keep_red_x: true }]));
  });

  it("groups the photos by why they were marked, with the photo kept instead and each size", async () => {
    const why = (photo_id: number, reason: "similar" | "copy" | "marked", kept: string | null, title: string | null = null) => ({
      photo_id, reason, kept_photo_id: kept ? 50 : null, kept_name: kept, title, file_size: 3 * MB, marked: "2026-12-14T10:00:00",
    });
    vault([]);
    engine.on("ratings/list_red_x_photos", () => ({
      photos: page([1, 2, 3].map((id) => photo(id, { red_x: true }))),
      count: 3,
      total_bytes: 9 * MB,
      reasons: [why(1, "similar", "Farmhouse", "Hills in haze"), why(2, "copy", "Canal"), why(3, "marked", null)],
    }));
    shown();
    const similar = await screen.findByRole("region", { name: "Similar shots you decided on" });
    expect(within(similar).getByRole("listitem", { name: "Hills in haze: delete" })).toBeInTheDocument();
    expect(within(similar).getByText("Kept “Farmhouse” instead")).toBeInTheDocument();
    expect(within(screen.getByRole("region", { name: "Copies of photos you keep" })).getByText("Copy of “Canal”")).toBeInTheDocument();
    expect(within(screen.getByRole("region", { name: "Marked with X in Photos" })).getByText("Marked 14 Dec 2026")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("listitem", { name: "Hills in haze: delete" }));
    expect(screen.getByText(/will go to the delete vault · 6.0 MB/)).toBeInTheDocument();
  });

  it("offers to mark the selected photos and delete them, then shows them in the vault", async () => {
    library([]);
    shown("marked", [4, 5]);
    fireEvent.click(await screen.findByRole("button", { name: "Mark these 2 photos and delete" }));
    await waitFor(() => expect(engine.callsTo("ratings/delete_red_x_photos")).toEqual([{ photo_ids: [4, 5] }]));
    expect(engine.callsTo("ratings/toggle_red_x")).toEqual([{ photo_ids: [4, 5] }]);
    expect(await within(vaultPart()).findByText("IMG_1005.jpg")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Mark these 2 photos and delete" })).toBeNull();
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

  it("the Delete key opens Trash at the red-X photos, never deleting by itself", async () => {
    marked([2]);
    vault([]);
    await start();
    fireEvent.click(screen.getByRole("gridcell", { name: /IMG_1001/ }));
    key("Delete");
    expect(await screen.findByRole("listitem", { name: "IMG_1002.jpg: delete" })).toBeInTheDocument();
    expect(engine.callsTo("ratings/delete_red_x_photos")).toEqual([]);
    // Keys inside the window stay there: X does not mark a photo in the grid.
    act(() => {
      screen.getByRole("dialog", { name: "Trash" }).dispatchEvent(new KeyboardEvent("keydown", { key: "x", bubbles: true }));
    });
    expect(engine.callsTo("ratings/toggle_red_x")).toEqual([]);
  });

  it("the Delete key with nothing marked offers to mark the selection", async () => {
    marked([]);
    vault([]);
    await start();
    fireEvent.click(screen.getByRole("gridcell", { name: /IMG_1003/ }));
    key("Delete");
    expect(await screen.findByRole("button", { name: "Mark this photo and delete" })).toBeInTheDocument();
  });

  it("Ctrl+Delete opens Trash without an offer", async () => {
    marked([]);
    vault([]);
    await start();
    fireEvent.click(screen.getByRole("gridcell", { name: /IMG_1003/ }));
    key("Delete", true);
    expect(await screen.findByRole("status", { name: "Nothing is marked to delete" })).toBeInTheDocument();
  });

  it("the sidebar's Delete vault and right-click › Delete marked photos… open the same window", async () => {
    vault([vaultRow(8)]);
    marked([]);
    await start();
    const side = within(screen.getByRole("navigation", { name: "Sidebar" }));
    fireEvent.click(await side.findByRole("button", { name: /^Trash/ }));
    fireEvent.click(await side.findByRole("button", { name: /^Delete vault/ }));
    expect(await screen.findByRole("dialog", { name: "Trash" })).toBeInTheDocument();
    expect(await within(vaultPart()).findByText("IMG_1008.jpg")).toBeInTheDocument();
    expect(within(markedPart()).getByRole("status", { name: "Nothing is marked to delete" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    fireEvent.contextMenu(screen.getByRole("gridcell", { name: /IMG_1001/ }));
    fireEvent.click(screen.getByRole("button", { name: /^Delete marked photos/ }));
    expect(await screen.findByRole("dialog", { name: "Trash" })).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "Mark this photo and delete" })).toBeInTheDocument();
    expect(await within(vaultPart()).findByText("IMG_1008.jpg")).toBeInTheDocument();
  });

  it("the right-click menu adds to an album, marks for delete and opens Trash", async () => {
    marked([]);
    vault([]);
    engine.on("albums/list_recent_albums", () => page([]));
    await start();
    const rightClick = async () => {
      fireEvent.contextMenu(screen.getByRole("gridcell", { name: /IMG_1004/ }));
      return screen.findByRole("menu");
    };
    fireEvent.click(within(await rightClick()).getByRole("button", { name: /Red X/ }));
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
    vault([]);
    engine.on("storage/get_root_in_use", () => ({
      root: { root_id: 7, kind: "delete_vault", name: "Delete vault", position: null, fill_limit_pct: null, status: "active", volume_label: null, located_here: true, used_bytes: 0, free_bytes: 0, first_year: null, last_year: null },
      created: true, folder_name: "Photos - Delete vault", untidy: false,
    }));
    engine.on("ratings/delete_red_x_photos", (p) => ({ changed: (p.photo_ids as number[]).length, failed: [] }));
    shown("marked", [1, 2]);
    fireEvent.click(await screen.findByRole("button", { name: "Mark these 2 photos and delete" }));
    expect(await screen.findByText(/Deleted photos now go to a new folder named “Photos - Delete vault”, beside your archive folder/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Change it in Settings › Archive and disks" })).toBeInTheDocument();
    await waitFor(() => expect(engine.callsTo("ratings/delete_red_x_photos")).toEqual([{ photo_ids: [1, 2] }]));
    expect(await screen.findByText(/2 photos moved to the delete vault/)).toBeInTheDocument();
  });

  it("when it cannot be made, asks where deleted photos go, shows the folder, then carries on", async () => {
    marked([]);
    vault([]);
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
    shown("marked", [1, 2]);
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
