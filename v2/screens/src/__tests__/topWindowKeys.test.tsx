/**
 * While Settings, Help or the keys window (the --z-top layer) is open, it has the keyboard: the window
 * underneath ignores its key shortcuts (Ctrl+Enter in Import started an import under Settings). Esc and
 * Ctrl+, stay the top windows' own. Each window under the top layer checks src/state/keyScope.ts.
 */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import type { ImportSource } from "../api/types";
import { topWindowOpen } from "../state/keyScope";
import { fakeEngine, type FakeEngine } from "../test/fakeEngine";

let engine: FakeEngine;
const page = <T,>(items: T[]) => ({ items, next_cursor: "", total: items.length });

beforeEach(() => {
  localStorage.clear();
  engine = fakeEngine(3);
  // Pictures (the edit view's preview) answer with image bytes, outside the JSON client.
  vi.stubGlobal("fetch", vi.fn(async () => new Response(new Blob(["img"], { type: "image/webp" }), { status: 200 })));
  URL.createObjectURL = vi.fn(() => "blob:pic");
  URL.revokeObjectURL = vi.fn();
});
afterEach(() => {
  engine.restore();
  vi.unstubAllGlobals();
});

function key(k: string, extra: Partial<KeyboardEventInit> = {}) {
  act(() => {
    document.body.dispatchEvent(new KeyboardEvent("keydown", { key: k, bubbles: true, cancelable: true, ...extra }));
  });
}
const ctrlComma = () => key(",", { ctrlKey: true });
const esc = () => key("Escape");
const cell = (id: number) => screen.getByRole("gridcell", { name: new RegExp(`IMG_${1000 + id}`) });
/** Let any call a key would have started reach the fake engine. */
const settle = () => act(() => new Promise((r) => setTimeout(r, 30)));

async function start() {
  render(<App />);
  await screen.findByRole("gridcell", { name: /IMG_1001/ });
}

async function openSettings() {
  ctrlComma();
  await screen.findByRole("dialog", { name: "Settings" });
  expect(topWindowOpen()).toBe(true);
}

async function closeSettings() {
  esc();
  await waitFor(() => expect(screen.queryByRole("dialog", { name: "Settings" })).toBeNull());
  expect(topWindowOpen()).toBe(false);
}

describe("keys while a top window is open", () => {
  it("Import: Ctrl+Enter under Settings starts nothing; with Settings closed it starts the import", async () => {
    const source: ImportSource = { root_id: 1, name: "EOS_DIGITAL", kind: "card", is_reachable: true, last_imported: null, new_photo_count: 214, review_first: false, owner_id: 1, make_album: false };
    engine.on("storage/list_storage_roots", () => page([{ root_id: 1, kind: "archive", name: "Photos A", position: 1, fill_limit_pct: null, status: "active", volume_label: null, located_here: true, used_bytes: 0, free_bytes: 412 * 1024 ** 3, first_year: null, last_year: null }]));
    engine.on("imports/list_import_sources", () => page([source]));
    engine.on("imports/list_import_sessions", () => page([]));
    engine.on("archive/list_waiting_imports", () => page([]));
    engine.on("jobs/list_jobs", () => page([]));
    engine.on("imports/get_import_settings", () => ({ file_endings: [".jpg"], sidecar_extensions: [".xmp"], import_speed: "normal", skipped_folder_names: [] }));
    engine.on("copies/get_photo_filter_settings", () => ({ min_file_size: 51200 }));
    engine.on("settings/get_features", () => [{ feature: "review_before_archive", on: false, name: "Review before archive", note: null }]);
    engine.on("imports/preview_import", () => ({ sources: [], straight_to_archive: 214, waiting_for_approval: 0, already_imported: 0, skipped: 0, to_import: 214 }));
    engine.on("imports/start_import", () => 7);
    await start();
    key("I", { ctrlKey: true, shiftKey: true });
    const win = await screen.findByRole("dialog", { name: "Import" });
    expect(await within(win).findByRole("button", { name: /Import 214 photos/ })).toBeInTheDocument();

    await openSettings();
    key("Enter", { ctrlKey: true });
    await settle();
    expect(engine.callsTo("imports/start_import")).toHaveLength(0);

    await closeSettings();
    key("Enter", { ctrlKey: true });
    await waitFor(() => expect(engine.callsTo("imports/start_import")).toHaveLength(1));
  });

  it("the grid: X, Ctrl+K and R do nothing under Settings, the keys window or Help; closed, they work again", async () => {
    await start();
    fireEvent.click(cell(2));
    const search = document.getElementById("search-box");

    const tryKeys = async () => {
      key("x");
      key("k", { ctrlKey: true });
      key("r");
      await settle();
    };

    await openSettings();
    await tryKeys();
    expect(document.activeElement).not.toBe(search);
    await closeSettings();

    key("?");                                                        // the keys window
    const keys = await screen.findByRole("dialog", { name: "Keyboard shortcuts" });
    await tryKeys();
    esc();
    await waitFor(() => expect(keys).not.toBeInTheDocument());

    fireEvent.click(within(screen.getByRole("navigation", { name: "Tools" })).getByRole("button", { name: "Help" }));
    await screen.findByRole("dialog", { name: "Help" });
    await tryKeys();
    esc();
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Help" })).toBeNull());

    expect(engine.callsTo("ratings/toggle_red_x")).toHaveLength(0);
    expect(engine.callsTo("edits/update_orientation")).toHaveLength(0);

    key("x");
    await waitFor(() => expect(engine.callsTo("ratings/toggle_red_x")).toEqual([{ photo_ids: [2] }]));
    key("r");
    await waitFor(() => expect(engine.callsTo("edits/update_orientation")).toEqual([{ photo_ids: [2], quarter_turns: 1 }]));
    key("k", { ctrlKey: true });
    if (search) expect(document.activeElement).toBe(search);
  });

  it("the edit view: R, Q and Ctrl+Z under Settings do nothing, and Settings' own Esc leaves the editor open", async () => {
    engine.on("edits/get_edits", (p) => ({ photo_id: p.photo_id as number, edits: [], quarter_turns: 0, can_undo: false, can_redo: false }));
    engine.on("edits/update_orientation", () => ({ changed: 1, failed: [] }));
    await start();
    fireEvent.click(cell(1));
    key("e");
    const view = await screen.findByRole("dialog", { name: "Edit view" });
    await within(view).findByRole("img", { name: /edited/ });

    await openSettings();
    key("r");
    key("q");
    key("z", { ctrlKey: true });
    await settle();
    expect(engine.callsTo("edits/update_orientation")).toHaveLength(0);
    expect(engine.callsTo("edits/add_edit")).toHaveLength(0);
    expect(engine.callsTo("edits/undo_edit")).toHaveLength(0);
    await closeSettings();
    expect(view).toBeInTheDocument();                                // Esc closed Settings only

    key("r");
    await waitFor(() => expect(engine.callsTo("edits/update_orientation")).toEqual([{ photo_ids: [1], quarter_turns: 1 }]));
  });
});
