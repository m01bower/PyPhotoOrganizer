/**
 * Coming back to the grid never loses the person's place: after the editor (with a real change to the
 * picture, which loads the grid again), the large view, or any reload, the grid stays where it was and
 * the photo last shown is focused, in view.
 *
 * jsdom does no layout, so the grid gets a browser's scrolling here: its scroll position can never pass
 * the end of its content, and when the content shrinks the position is pulled back, as a browser does
 * (that is how the grid used to go to the top: it emptied while it loaded again).
 */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import type { Edit, EditList, Filter } from "../api/types";
import { fakeEngine, photo, type FakeEngine } from "../test/fakeEngine";

const N = 300;
const VIEW_H = 800; // the grid's height in tests (test/setup.ts)
const page = <T,>(items: T[]) => ({ items, next_cursor: "", total: items.length });

let engine: FakeEngine;
beforeEach(() => {
  localStorage.clear();
  engine = fakeEngine(N);
  // The editor: one photo's instructions; Quick Fix is a real change to how the picture looks.
  let edits: Edit[] = [];
  const listOf = (id: number): EditList => ({ photo_id: id, edits, quarter_turns: 0, can_undo: edits.length > 0, can_redo: false, undo_steps: edits.length, iphone: null });
  engine.on("edits/get_edits", (p) => listOf(p.photo_id as number));
  engine.on("edits/add_edit", (p) => {
    const e = p.edit as { kind: Edit["kind"]; params: Record<string, unknown> };
    edits = [...edits, { edit_id: edits.length + 1, from_iphone: false, kind: e.kind, name: "Quick Fix", position: edits.length + 1, params: e.params }];
    return { changed: 1, failed: [] };
  });
  // Pictures come as image bytes, outside the JSON client.
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => new Response(new Blob(["img"], { type: "image/webp" }), { status: 200 })),
  );
  URL.createObjectURL = vi.fn(() => "blob:pic");
  URL.revokeObjectURL = vi.fn();
});
afterEach(() => {
  engine.restore();
  vi.unstubAllGlobals();
});

/** A browser's scrolling for one grid: scrollTo works, and the position stays within the content. */
function browserScroll(grid: HTMLElement) {
  let top = 0;
  const inner = () => [...grid.children].find((c) => (c as HTMLElement).style.position === "relative") as HTMLElement | undefined;
  const max = () => Math.max(0, parseFloat(inner()?.style.height || "0") - VIEW_H);
  Object.defineProperty(grid, "scrollTop", {
    configurable: true,
    get: () => top,
    set: (v: number) => {
      top = Math.max(0, Math.min(v, max()));
      grid.dispatchEvent(new Event("scroll"));
    },
  });
  (grid as unknown as { scrollTo: (o: { top?: number }) => void }).scrollTo = (o) => {
    if (o.top !== undefined) grid.scrollTop = o.top;
  };
  const watch = new MutationObserver(() => {
    if (top > max()) {
      top = max();
      grid.dispatchEvent(new Event("scroll"));
    }
  });
  watch.observe(grid, { subtree: true, childList: true, attributes: true, attributeFilter: ["style"] });
  return {
    scrollTo: (y: number) => act(() => void (grid.scrollTop = y)),
    get top() {
      return top;
    },
  };
}

function key(k: string, extra: Partial<KeyboardEventInit> = {}) {
  act(() => {
    document.body.dispatchEvent(new KeyboardEvent("keydown", { key: k, bubbles: true, ...extra }));
  });
}

const cellIn = (where: HTMLElement, id: number) => within(where).queryByRole("gridcell", { name: new RegExp(`IMG_${1000 + id}\\b`) });

async function startPhotos() {
  render(<App />);
  await screen.findByRole("gridcell", { name: /IMG_1001\b/ });
  const grid = screen.getByRole("grid", { name: "Photos" });
  return { grid, scroll: browserScroll(grid) };
}

/** Opens the editor on the chosen photo, puts Quick Fix on it (a real change to the picture) and closes. */
async function editAndClose(arrows: string[] = []) {
  key("e");
  const view = await screen.findByRole("dialog", { name: "Edit view" });
  for (const a of arrows) key(a);
  await act(async () => void (await new Promise((r) => setTimeout(r, 50)))); // the photo's changes are loaded
  fireEvent.click(within(view).getByRole("button", { name: /Quick Fix/ }));
  await within(view).findByRole("button", { name: "Remove Quick Fix" });
  key("Escape");
  await waitFor(() => expect(screen.queryByRole("dialog", { name: "Edit view" })).toBeNull());
}

/** The grid loaded again after the change, and has settled. */
async function reloaded(listCallsBefore: number) {
  await waitFor(() => expect(engine.callsTo("filters/list_photos").length).toBeGreaterThan(listCallsBefore));
  await act(async () => {
    await new Promise((r) => setTimeout(r, 50));
  });
}

function expectFocused(cell: HTMLElement | null) {
  expect(cell).not.toBeNull();
  expect(cell!).toHaveClass("focused");
  expect(cell!).toHaveAttribute("aria-selected", "true");
}

describe("back to the grid from the editor", () => {
  it("after a real change to a photo far down, the grid stays where it was with that photo focused", async () => {
    const { grid, scroll } = await startPhotos();
    scroll.scrollTo(6500);
    const target = await waitFor(() => {
      const c = cellIn(grid, 250);
      expect(c).not.toBeNull();
      return c!;
    });
    fireEvent.click(target);
    const before = scroll.top;
    expect(before).toBeGreaterThan(6000);
    const calls = engine.callsTo("filters/list_photos").length;
    await editAndClose();
    await reloaded(calls);
    expect(scroll.top).toBe(before); // on the same screen: not moved at all
    expectFocused(cellIn(grid, 250));
  });

  it("goes to the photo last shown in the editor after moving with the arrows, keeping the selection", async () => {
    const { grid, scroll } = await startPhotos();
    fireEvent.click(cellIn(grid, 5)!);
    scroll.scrollTo(6500);
    await waitFor(() => expect(cellIn(grid, 250)).not.toBeNull());
    fireEvent.click(cellIn(grid, 250)!, { ctrlKey: true }); // photos 5 and 250 chosen, 250 in front
    const calls = engine.callsTo("filters/list_photos").length;
    await editAndClose(["ArrowLeft"]); // the editor goes from 250 to 5, and 5 is changed
    await reloaded(calls);
    // Photo 5 is near the top: the grid went to it, and it is focused; both photos stay chosen.
    expect(scroll.top).toBeLessThan(VIEW_H);
    await waitFor(() => expectFocused(cellIn(grid, 5)));
    expect(within(grid).getAllByRole("gridcell", { selected: true }).length).toBeGreaterThanOrEqual(1);
    // both stay chosen: the details panel speaks of the two
    expect(within(screen.getByRole("complementary", { name: "Details" })).getAllByText("2 photos").length).toBeGreaterThan(0);
  });
});

describe("back to the grid from the large view", () => {
  it("keeps the place and focuses the photo last shown", async () => {
    const { grid, scroll } = await startPhotos();
    scroll.scrollTo(6500);
    await waitFor(() => expect(cellIn(grid, 250)).not.toBeNull());
    fireEvent.click(cellIn(grid, 250)!);
    const before = scroll.top;
    key(" ");
    await screen.findByRole("dialog", { name: /IMG_1250/ }).catch(() => undefined);
    act(() => void fireEvent.keyDown(window, { key: "ArrowRight" }));
    act(() => void fireEvent.keyDown(window, { key: "Escape" }));
    await waitFor(() => expectFocused(cellIn(grid, 251)));
    expect(scroll.top).toBe(before);
  });
});

describe("a reload of the grid", () => {
  it("never empties the grid meanwhile, so the scroll stays", async () => {
    const { grid, scroll } = await startPhotos();
    scroll.scrollTo(6500);
    await waitFor(() => expect(cellIn(grid, 250)).not.toBeNull());
    // Turning more than 60 chosen photos loads the whole grid again.
    engine.on("edits/update_orientation", () => ({ changed: N, failed: [] }));
    key("a", { ctrlKey: true }); // all chosen, the last photo in front
    scroll.scrollTo(6500);
    await waitFor(() => expect(cellIn(grid, 250)).not.toBeNull());
    const before = scroll.top;
    const calls = engine.callsTo("filters/list_photos").length;
    key("r");
    await reloaded(calls);
    expect(engine.callsTo("edits/update_orientation")).toHaveLength(1);
    expect(scroll.top).toBe(before);
    expect(cellIn(grid, 250)).not.toBeNull();
  });
});

describe("back to an album's grid", () => {
  it("after the editor changes a photo far down in the album, the album grid stays there with it focused", async () => {
    engine.on("albums/list_albums", (p) =>
      page(
        p.parent_id
          ? []
          : [{ album_id: 4, name: "Venice", parent_id: null, membership: "hand_picked", group_by: [], write_tags: true, is_protected: false, is_pinned: false, export_enabled: false, export_shape: "one_folder", target_type: null, owner_id: 1, photo_count: N, shared_with: [], has_children: false, path: ["Venice"], photo_count_with_sub_albums: N }],
      ),
    );
    engine.on("albums/get_album", () => ({
      album_id: 4, name: "Venice", parent_id: null, membership: "hand_picked", group_by: [], write_tags: true, is_protected: false, is_pinned: false,
      export_enabled: false, export_shape: "one_folder", target_type: null, owner_id: 1, photo_count: N, shared_with: [], has_children: false,
      path: ["Venice"], photo_count_with_sub_albums: N, rules: null, suggest_filter_id: null, sort: [], tag_mode: "album_path", tag_path: null,
      is_folder_tree: false, holiday_key: null, export_root_id: null, target_ref: null, copy_name_mode: "archive", copy_name_template: null,
      sync_deletions: false, last_refresh: null,
    }));
    engine.on("albums/list_album_photos", () => page([photo(1)]));
    engine.on("albums/list_recent_albums", () => page([]));
    engine.on("settings/list_people", () => []);
    engine.on("filters/list_photos", (p) => {
      void (p.filter as Filter | null);
      const items = Array.from({ length: N }, (_, i) => photo(i + 1));
      return { items, next_cursor: "", total: N };
    });
    render(<App />);
    await screen.findByRole("gridcell", { name: /IMG_1001\b/ });
    fireEvent.click(within(screen.getByRole("navigation", { name: "Places" })).getByRole("button", { name: "Albums" }));
    fireEvent.click(await within(await screen.findByRole("region", { name: "Albums" })).findByText("Venice"));
    await screen.findByLabelText("Album settings");
    const region = screen.getByRole("region", { name: "Albums" });
    await within(region).findByRole("gridcell", { name: /IMG_1001\b/ });
    const grid = within(region).getByRole("grid", { name: "Photos" });
    const scroll = browserScroll(grid);
    scroll.scrollTo(3000);
    const target = await waitFor(() => {
      const ids = within(grid).getAllByRole("gridcell").map((c) => Number(/IMG_(\d+)/.exec(c.getAttribute("aria-label") ?? c.textContent ?? "")?.[1] ?? 0) - 1000);
      const mid = ids[Math.floor(ids.length / 2)];
      expect(mid).toBeGreaterThan(150);
      return mid;
    });
    fireEvent.click(cellIn(grid, target)!);
    const before = scroll.top;
    expect(before).toBeGreaterThan(2500);
    const calls = engine.callsTo("filters/list_photos").length;
    await editAndClose();
    await reloaded(calls);
    expect(scroll.top).toBe(before);
    expectFocused(cellIn(grid, target));
  });
});
