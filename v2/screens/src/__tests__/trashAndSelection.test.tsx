/**
 * The sidebar's Trash counts match the Trash window after every change, and photos that leave the view
 * leave the selection ("N selected" never counts photos that are gone).
 */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { App } from "../App";
import type { DeletedPhoto, Filter, FilterGroup, FilterRule } from "../api/types";
import { trashCounts, trashTotal } from "../components/Sidebar";
import { EMPTY_SELECTION, pruneSelection } from "../state/selection";
import { fakeEngine, photo, type FakeEngine } from "../test/fakeEngine";

const page = <T,>(items: T[]) => ({ items, next_cursor: "", total: items.length });

let engine: FakeEngine;
beforeEach(() => {
  engine = fakeEngine(9);
});
afterEach(() => engine.restore());

/** The photo_ids rule anywhere in a filter, if any. */
function idsIn(f: Filter | null | undefined): number[] | null {
  const walk = (n: FilterGroup | FilterRule): number[] | null => {
    if (n.type === "rule") return n.kind === "photo_ids" ? (n.photo_ids ?? []) : null;
    for (const it of n.items) {
      const got = walk(it.node);
      if (got) return got;
    }
    return null;
  };
  return f ? walk(f.root) : null;
}

/** An engine that keeps its state as the real one does: the grid shows what is not in the vault. */
function library(red: number[], inVault: number[] = []) {
  const redX = new Set(red);
  let rows: DeletedPhoto[] = inVault.map((id) => row(id));
  const all = Array.from({ length: 9 }, (_, i) => i + 1);
  function row(id: number): DeletedPhoto {
    return { deleted_id: 100 + id, photo: photo(id, { stage: "in_vault" }), deleted: "2026-12-17T09:00:00", reason: "red_x", file_size: 1024, purged: null };
  }
  const shown = () => all.filter((id) => !rows.some((r) => r.photo.photo_id === id));
  engine.on("filters/list_photos", (p) => {
    const only = idsIn(p.filter as Filter);
    const ids = shown().filter((id) => !only || only.includes(id));
    return page(ids.map((id) => photo(id, { red_x: redX.has(id) })));
  });
  engine.on("ratings/list_red_x_photos", () => ({ photos: page([...redX].map((id) => photo(id, { red_x: true }))), count: redX.size, total_bytes: redX.size * 1024 }));
  engine.on("ratings/toggle_red_x", (p) => {
    (p.photo_ids as number[]).forEach((id) => redX.add(id));
    return { action: "added", changed: (p.photo_ids as number[]).length, failed: [] };
  });
  engine.on("ratings/delete_red_x_photos", (p) => {
    const ids = p.photo_ids as number[];
    ids.forEach((id) => redX.delete(id));
    rows = [...ids.map(row), ...rows];
    return { changed: ids.length, failed: [] };
  });
  engine.on("vault/list_deleted_photos", () => page(rows));
  engine.on("vault/restore_deleted_photos", (p) => {
    const ids = p.photo_ids as number[];
    rows = rows.filter((r) => !ids.includes(r.photo.photo_id));
    return { changed: ids.length, failed: [] };
  });
  engine.on("filters/list_edited_photos", () => []);
}

const side = () => within(screen.getByRole("navigation", { name: "Sidebar" }));
/** The count a sidebar line shows. */
async function sideCount(name: RegExp): Promise<string | null> {
  const line = await side().findByRole("button", { name });
  return line.querySelector(".count")?.textContent ?? null;
}
/** The Trash window's two counts, as its section switch shows them. */
function windowCounts() {
  const sw = within(screen.getByRole("group", { name: "Which section the buttons act on" }));
  const n = (re: RegExp) => sw.getByRole("button", { name: re }).querySelector(".dl-switch-count")?.textContent?.replace(/\D/g, "") ?? null;
  return { marked: n(/^Marked to delete/), vault: n(/^In the vault/) };
}

/** Unfold the sidebar's Trash line (its fold is remembered between tests). */
async function openTrash() {
  const trash = await side().findByRole("button", { name: /^Trash/ });
  if (!side().queryByRole("button", { name: /^Marked with Red X/ })) fireEvent.click(trash);
}

async function start() {
  render(<App />);
  await screen.findByRole("gridcell", { name: /IMG_1001/ });
}

describe("the sidebar's Trash counts", () => {
  it("come from the Trash window's own lists: marked, in the vault, and both together", async () => {
    library([1, 2], [7]);
    expect(await trashCounts()).toEqual({ marked: 2, vault: 1 });
    expect(trashTotal({ marked: 2, vault: 1 })).toBe(3);
    expect(trashTotal({ marked: undefined, vault: undefined })).toBeUndefined();
    engine.on("vault/list_deleted_photos", () => {
      throw new Error("down");
    });
    expect(await trashCounts()).toEqual({ marked: 2, vault: undefined });
  });

  it("match the window after a delete and after a restore", async () => {
    library([1, 2], [7]);
    await start();
    await openTrash();
    expect(await sideCount(/^Marked with Red X/)).toBe("2");
    expect(await sideCount(/^Delete vault/)).toBe("1");
    expect(await sideCount(/^Trash/)).toBe("3");

    fireEvent.click(await side().findByRole("button", { name: /^Delete vault/ }));
    await screen.findByRole("dialog", { name: "Trash" });
    await waitFor(() => expect(windowCounts()).toEqual({ marked: "2", vault: "1" }));
    fireEvent.click(within(screen.getByRole("group", { name: "Which section the buttons act on" })).getByRole("button", { name: /^Marked to delete/ }));
    fireEvent.click(await screen.findByRole("button", { name: /Delete 2 photos/ }));
    await waitFor(() => expect(windowCounts()).toEqual({ marked: "0", vault: "3" }));
    await waitFor(async () => expect(await sideCount(/^Marked with Red X/)).toBe("0"));
    expect(await sideCount(/^Delete vault/)).toBe("3");
    expect(await sideCount(/^Trash/)).toBe("3");

    fireEvent.click(await screen.findByRole("checkbox", { name: "Tick IMG_1007.jpg" }));
    fireEvent.click(screen.getByRole("button", { name: /Restore 1 photo/ }));
    await waitFor(() => expect(windowCounts()).toEqual({ marked: "0", vault: "2" }));
    await waitFor(async () => expect(await sideCount(/^Delete vault/)).toBe("2"));
    expect(await sideCount(/^Trash/)).toBe("2");
  });

  it("follow D in the grid at once", async () => {
    library([], []);
    await start();
    await openTrash();
    expect(await sideCount(/^Marked with Red X/)).toBe("0");
    fireEvent.click(screen.getByRole("gridcell", { name: /IMG_1003/ }));
    act(() => {
      window.dispatchEvent(new KeyboardEvent("keydown", { key: "d", bubbles: true }));
    });
    await waitFor(async () => expect(await sideCount(/^Marked with Red X/)).toBe("1"));
    expect(await sideCount(/^Trash/)).toBe("1");
  });
});

describe("the selection after photos leave the view", () => {
  it("pruneSelection drops the photos that are gone, and the focus with them", () => {
    const sel = { ids: new Set([1, 2, 3]), anchor: 1, focus: 3 };
    expect(pruneSelection(sel, new Set([9]))).toBe(sel);
    expect(pruneSelection(sel, new Set([1, 3]))).toEqual({ ids: new Set([2]), anchor: null, focus: null });
    expect(pruneSelection(sel, new Set([1, 2, 3]))).toBe(EMPTY_SELECTION);
  });

  it("after a delete the selection bar counts only the photos left, then hides", async () => {
    library([], []);
    await start();
    fireEvent.click(screen.getByRole("gridcell", { name: /IMG_1001/ }));
    fireEvent.click(screen.getByRole("gridcell", { name: /IMG_1002/ }), { ctrlKey: true });
    fireEvent.click(screen.getByRole("gridcell", { name: /IMG_1004/ }), { ctrlKey: true });
    expect(await screen.findByText("3 selected")).toBeInTheDocument();

    // two of them go to Trash (the third stays): the bar says 1 is left... and hides, as one photo is no selection bar
    await act(async () => {
      engine.on("ratings/list_red_x_photos", () => ({ photos: page([photo(1, { red_x: true }), photo(2, { red_x: true })]), count: 2, total_bytes: 2 }));
    });
    act(() => {
      window.dispatchEvent(new KeyboardEvent("keydown", { key: "Delete", ctrlKey: true, bubbles: true }));
    });
    fireEvent.click(await screen.findByRole("button", { name: /Delete 2 photos/ }));
    await waitFor(() => expect(screen.queryByRole("gridcell", { name: /IMG_1001/ })).toBeNull());
    await waitFor(() => expect(screen.queryByText(/\d selected/)).toBeNull());
    expect(screen.getByRole("gridcell", { name: /IMG_1004/ })).toHaveAttribute("aria-selected", "true");
  });

  it("after everything selected is deleted nothing stays selected", async () => {
    library([], []);
    await start();
    fireEvent.click(screen.getByRole("gridcell", { name: /IMG_1005/ }));
    fireEvent.click(screen.getByRole("gridcell", { name: /IMG_1006/ }), { ctrlKey: true });
    expect(await screen.findByText("2 selected")).toBeInTheDocument();
    act(() => {
      window.dispatchEvent(new KeyboardEvent("keydown", { key: "Delete", bubbles: true }));
    });
    fireEvent.click(await screen.findByRole("button", { name: "Mark these 2 photos and delete" }));
    await waitFor(() => expect(screen.queryByRole("gridcell", { name: /IMG_1005/ })).toBeNull());
    await waitFor(() => expect(screen.queryByText("2 selected")).toBeNull());
    expect(screen.queryAllByRole("gridcell").filter((c) => c.getAttribute("aria-selected") === "true")).toHaveLength(0);
  });
});
