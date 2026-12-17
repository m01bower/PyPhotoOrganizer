import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import type { Edit, EditList, Touchups, UnderwaterFix } from "../api/types";
import { FakeError, fakeEngine, photo, type FakeEngine } from "../test/fakeEngine";
import { changeWords, proposed } from "./engine";
import { depthColour, zoomStep } from "./Stage";


let engine: FakeEngine;
let pictures: { fn: string; params: Record<string, unknown> }[];

beforeEach(() => {
  localStorage.clear();
  engine = fakeEngine(6);
  pictures = [];
  // Pictures (preview_edit, get_depth_map) answer with image bytes, outside the JSON client.
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      const fn = url.replace(/^\/api\/v1\//, "");
      const params = JSON.parse(String(init?.body ?? "{}"));
      pictures.push({ fn, params });
      if (fn === "underwater/get_depth_map" && params.photo_id === 3)
        return new Response(JSON.stringify({ code: "PRECONDITION_FAILED", message: "not worked out" }), { status: 412 });
      return new Response(new Blob(["img"], { type: "image/webp" }), { status: 200 });
    }),
  );
  URL.createObjectURL = vi.fn(() => `blob:pic${pictures.length}`);
  URL.revokeObjectURL = vi.fn();
});
afterEach(() => {
  engine.restore();
  vi.unstubAllGlobals();
});

async function start() {
  render(<App />);
  await screen.findByRole("gridcell", { name: /IMG_1001/ });
}
const cell = (id: number) => screen.getByRole("gridcell", { name: new RegExp(`IMG_${1000 + id}`) });

/** Keys go to the focused element, as in the app (the edit screens catch them on the way). */
function key(k: string, extra: Partial<KeyboardEventInit> = {}) {
  act(() => {
    document.body.dispatchEvent(new KeyboardEvent("keydown", { key: k, bubbles: true, ...extra }));
  });
}

/** An engine that keeps one photo's instructions, with Undo. */
function editsEngine() {
  let edits: Edit[] = [];
  let turns = 0;
  const past: { edits: Edit[]; turns: number }[] = [];
  let next = 1;
  const listOf = (id: number): EditList => ({ photo_id: id, edits, quarter_turns: turns, can_undo: past.length > 0, can_redo: false });
  const keep = () => past.push({ edits: [...edits], turns });
  engine.on("edits/get_edits", (p) => listOf(p.photo_id as number));
  engine.on("edits/add_edit", (p) => {
    keep();
    const e = p.edit as { kind: Edit["kind"]; params: Record<string, unknown> };
    edits = [...edits, { edit_id: next++, kind: e.kind, name: e.kind === "brightness" ? `Brightness +${e.params.amount}` : "Quick Fix", position: edits.length + 1, params: e.params }];
    return { changed: 1, failed: [] };
  });
  engine.on("edits/update_edit", (p) => {
    keep();
    edits = edits.map((e) => (e.edit_id === p.edit_id ? { ...e, params: p.params as Record<string, unknown> } : e));
    return listOf(p.photo_id as number);
  });
  engine.on("edits/remove_edit", (p) => {
    keep();
    edits = edits.filter((e) => e.edit_id !== p.edit_id);
    return listOf(p.photo_id as number);
  });
  engine.on("edits/undo_edit", () => {
    const back = past.pop();
    if (!back) throw new FakeError(409, "CONFLICT", "nothing to undo");
    edits = back.edits;
    turns = back.turns;
    return { changed: 1, failed: [] };
  });
  engine.on("edits/update_orientation", (p) => {
    keep();
    turns = (turns + (p.quarter_turns as number)) % 4;
    return { changed: 1, failed: [] };
  });
  return { edits: () => edits };
}

describe("the preview list", () => {
  it("swaps in the setting being moved, adds a new one, and leaves zero out", () => {
    const e: Edit[] = [{ edit_id: 1, kind: "brightness", name: "Brightness +20", position: 1, params: { amount: 20 } }];
    expect(proposed(e, { brightness: { amount: 35 } })).toEqual([{ kind: "brightness", params: { amount: 35 } }]);
    expect(proposed(e, { contrast: { amount: 10 } })).toEqual([
      { kind: "brightness", params: { amount: 20 } },
      { kind: "contrast", params: { amount: 10 } },
    ]);
    expect(proposed(e, { saturation: { amount: 0 } })).toHaveLength(1);
    expect(proposed(e, {}, ["brightness"])).toEqual([]);
  });
});

describe("board helpers", () => {
  it("words each change with its setting, as What you changed lists it", () => {
    const e = (kind: Edit["kind"], params: Record<string, unknown>): Edit => ({ edit_id: 1, kind, name: "x", position: 1, params });
    expect(changeWords(e("straighten", { angle: -3 }))).toEqual({ label: "Straightened", detail: "−3°" });
    expect(changeWords(e("saturation", { amount: 12 }))).toEqual({ label: "Saturation", detail: "+12" });
    expect(changeWords(e("quick_fix", {}))).toEqual({ label: "Quick Fix", detail: "Levels, contrast and colour" });
    expect(changeWords(e("crop", { shape: "4:3", orientation: "tall" })).detail).toBe("4 : 3 tall");
    expect(changeWords(e("underwater", { water_type: "blue_ocean" }), true).detail).toBe("Blue ocean, touched up");
  });

  it("zooms in steps from fit and back, and colours the depth map near light, far dark", () => {
    expect(zoomStep(1, 1)).toBe(1.5);
    expect(zoomStep(4, 1)).toBe(4);
    expect(zoomStep(2, -1)).toBe(1.5);
    expect(zoomStep(3, 0)).toBe(1);
    const near = depthColour(1);
    const far = depthColour(0);
    expect(near.reduce((a, b) => a + b)).toBeGreaterThan(far.reduce((a, b) => a + b) + 400);
  });
});

describe("Edit view", () => {
  it("opens from Review › Edit and from the E key, and asks for a photo first", async () => {
    editsEngine();
    await start();
    fireEvent.click(within(screen.getByRole("navigation", { name: "Menu bar" })).getByRole("button", { name: "Review" }));
    fireEvent.click(screen.getByRole("menuitem", { name: /^Edit/ }));
    expect(await screen.findByText(/Select a photo first, then press E/)).toBeInTheDocument();
    expect(screen.queryByRole("dialog", { name: "Edit view" })).toBeNull();

    fireEvent.click(cell(2));
    fireEvent.click(within(screen.getByRole("navigation", { name: "Menu bar" })).getByRole("button", { name: "Review" }));
    fireEvent.click(screen.getByRole("menuitem", { name: /^Edit/ }));
    const view = await screen.findByRole("dialog", { name: "Edit view" });
    expect(within(view).getByText("Edit IMG_1002.jpg")).toBeInTheDocument();
    key("Escape");
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Edit view" })).toBeNull());

    key("e");
    expect(await screen.findByRole("dialog", { name: "Edit view" })).toBeInTheDocument();
    expect(screen.queryByText(/not built/)).toBeNull();
  });

  it("draws the photo through the engine as a slider moves and saves it when let go", async () => {
    const eng = editsEngine();
    await start();
    fireEvent.click(cell(1));
    key("E");
    await screen.findByRole("img", { name: "IMG_1001.jpg, edited" });
    expect(pictures[0]).toEqual({ fn: "edits/preview_edit", params: { photo_id: 1, edits: [], size: "screen" } });

    const slider = screen.getByRole("slider", { name: "Brightness" });
    fireEvent.change(slider, { target: { value: "20" } });
    await waitFor(() =>
      expect(pictures.some((p) => JSON.stringify(p.params.edits) === JSON.stringify([{ kind: "brightness", params: { amount: 20 } }]))).toBe(true),
    );
    expect(engine.callsTo("edits/add_edit")).toHaveLength(0); // nothing saved while it moves
    fireEvent.pointerUp(slider);
    await waitFor(() => expect(engine.callsTo("edits/add_edit")).toEqual([{ photo_ids: [1], edit: { kind: "brightness", params: { amount: 20 } } }]));
    expect(await screen.findByRole("button", { name: "Remove Brightness" })).toBeInTheDocument();
    expect(screen.getByText("+20", { selector: ".ed-change-detail" })).toBeInTheDocument();

    // A second move changes the same instruction rather than adding another.
    fireEvent.change(slider, { target: { value: "35" } });
    fireEvent.pointerUp(slider);
    await waitFor(() => expect(engine.callsTo("edits/update_edit")).toEqual([{ photo_id: 1, edit_id: 1, params: { amount: 35 } }]));
    expect(eng.edits()[0].params).toEqual({ amount: 35 });
  });

  it("applies Quick Fix and Turn, takes one back with Undo and Ctrl+Z, and removes one from the list", async () => {
    const eng = editsEngine();
    await start();
    fireEvent.click(cell(1));
    key("e");
    const view = await screen.findByRole("dialog", { name: "Edit view" });
    await within(view).findByRole("img", { name: /edited/ });

    fireEvent.click(within(view).getByRole("button", { name: /Quick Fix/ }));
    await within(view).findByRole("button", { name: "Remove Quick Fix" });
    key("r");
    await within(view).findByText("Right", { selector: ".ed-change-detail" });
    expect(engine.callsTo("edits/update_orientation")).toEqual([{ photo_ids: [1], quarter_turns: 1 }]);

    fireEvent.click(within(view).getByRole("button", { name: /Undo/ }));
    await waitFor(() => expect(within(view).queryByText("Right", { selector: ".ed-change-detail" })).toBeNull());
    key("z", { ctrlKey: true });
    await waitFor(() => expect(within(view).queryByText("Quick Fix", { selector: ".ed-change span" })).toBeNull());
    expect(engine.callsTo("edits/undo_edit")).toEqual([{ photo_id: 1 }, { photo_id: 1 }]);
    // Ctrl+Z went to the edit view, not to the grid's marks.
    expect(engine.callsTo("ratings/undo_last_apply")).toHaveLength(0);

    // Undo with nothing left explains instead of calling.
    fireEvent.click(within(view).getByRole("button", { name: /Undo/ }));
    expect(await screen.findByText("Nothing to undo on this photo.")).toBeInTheDocument();

    fireEvent.click(within(view).getByRole("button", { name: /Quick Fix/ }));
    fireEvent.click(await within(view).findByRole("button", { name: "Remove Quick Fix" }));
    await waitFor(() => expect(engine.callsTo("edits/remove_edit")).toHaveLength(1));
    expect(eng.edits()).toEqual([]);
  });

  it("fits the photo, zooms in with the button and Ctrl +, and Fit or Ctrl 0 goes back", async () => {
    editsEngine();
    await start();
    fireEvent.click(cell(1));
    key("e");
    const view = await screen.findByRole("dialog", { name: "Edit view" });
    await within(view).findByRole("img", { name: /edited/ });
    fireEvent.click(within(view).getByRole("button", { name: "Zoom in" }));
    expect(within(view).getByRole("button", { name: "150%" })).toBeInTheDocument();
    key("+", { ctrlKey: true });
    expect(within(view).getByRole("button", { name: "200%" })).toBeInTheDocument();
    fireEvent.click(within(view).getByRole("button", { name: "Zoom out" }));
    expect(within(view).getByRole("button", { name: "150%" })).toBeInTheDocument();
    key("0", { ctrlKey: true });
    expect(within(view).getByRole("button", { name: "Fit" })).toBeInTheDocument();
    expect(within(view).queryByRole("button", { name: "Zoom out" })).toBeNull();
  });

  it("shows Original and Edited side by side, each labelled on the photo", async () => {
    editsEngine();
    await start();
    fireEvent.click(cell(1));
    key("e");
    const view = await screen.findByRole("dialog", { name: "Edit view" });
    fireEvent.click(within(view).getByRole("button", { name: "Side by side" }));
    await within(view).findByRole("img", { name: "IMG_1001.jpg, original" });
    await within(view).findByRole("img", { name: "IMG_1001.jpg, edited" });
    expect(within(view).getByText("Original", { selector: ".ed-badge" })).toBeInTheDocument();
    expect(within(view).getByText("Edited", { selector: ".ed-badge" })).toBeInTheDocument();
  });

  it("explains failures in plain words", async () => {
    editsEngine();
    engine.on("edits/get_straighten_angle", () => ({ angle: 0, confident: false }));
    engine.on("edits/add_edit", () => {
      throw new FakeError(502, "EXTERNAL_FAILED", "cannot read");
    });
    await start();
    fireEvent.click(cell(1));
    key("e");
    const view = await screen.findByRole("dialog", { name: "Edit view" });
    await within(view).findByRole("img", { name: /edited/ });
    fireEvent.click(within(view).getByRole("button", { name: /Quick Fix/ }));
    expect(await screen.findByText("Quick Fix: The photo's file could not be read. Is its disk connected?")).toBeInTheDocument();
    fireEvent.click(within(view).getByRole("button", { name: /Straighten for me/ }));
    expect(await screen.findByText(/No clear horizon or edge was found/)).toBeInTheDocument();
    fireEvent.click(within(view).getByRole("button", { name: "Back to the original" }));
    expect(await screen.findByText(/already shows the original/)).toBeInTheDocument();
  });
});

describe("Underwater fix", () => {
  const measured: Touchups = { water_type: "blue_ocean", depth: 50, strength: 100, warmth: 0, tint: 0, brightness: 0, contrast: 0, saturation: 0 };

  function underwaterEngine({ downloaded = true } = {}) {
    const on = new Set<number>();
    const touch = new Map<number, Touchups>();
    const fixOf = (id: number): UnderwaterFix => ({
      photo_id: id,
      on: on.has(id),
      recognised: true,
      measured,
      touchups: on.has(id) ? (touch.get(id) ?? measured) : null,
      touched_by_operator: touch.has(id),
      needs_check: id === 3,
      check_reason: id === 3 ? "Mostly open water: the distance is a guess" : null,
      dive_key: "d1",
      depth_map_ready: true,
    });
    let model = downloaded;
    engine.on("underwater/get_underwater_model", () => ({ downloaded: model, name: "Depth Anything V2 Small", licence: "Apache-2.0", size_bytes: 100_000_000, download_job_id: null }));
    engine.on("underwater/start_underwater_model_download", () => {
      model = true;
      return 9;
    });
    engine.on("jobs/get_job", (p) => ({ job_id: p.job_id, type: "x", state: "succeeded", progress_done: 3, progress_total: 3, message: null, result: null, errors: [], created: "", started: null, finished: null }));
    engine.on("underwater/get_dive", () => ({ dive_key: "d1", photo_ids: [1, 2, 3], first_taken: null, last_taken: null, gap_minutes: 45 }));
    engine.on("underwater/add_underwater_fix", (p) => {
      (p.photo_ids as number[]).forEach((id) => on.add(id));
      return { changed: (p.photo_ids as number[]).length, failed: [], job_id: 7 };
    });
    engine.on("underwater/get_underwater_fix", (p) => fixOf(p.photo_id as number));
    engine.on("underwater/set_underwater_touchups", (p) => {
      const ids = p.photo_ids as number[];
      ids.forEach((id) => touch.set(id, { ...(touch.get(id) ?? measured), ...(p.touchups as Partial<Touchups>) }));
      return { changed: ids.length, failed: [], kept_own: 0 };
    });
    engine.on("underwater/set_underwater_touchups_for_dive", () => ({ changed: 2, failed: [], kept_own: 1 }));
    engine.on("edits/get_edits", (p) => ({
      photo_id: p.photo_id,
      edits: on.has(p.photo_id as number) ? [{ edit_id: 5, kind: "underwater", name: "Underwater fix", position: 1, params: touch.get(p.photo_id as number) ?? measured }] : [],
      quarter_turns: 0,
      can_undo: true,
      can_redo: false,
    }));
    engine.on("edits/undo_edit", () => {
      on.clear();
      return { changed: 1, failed: [] };
    });
    return { on };
  }

  it("opens from the U key and the menu, turns the fix on with a progress job, and previews a slider", async () => {
    const uw = underwaterEngine();
    await start();
    key("u");
    expect(await screen.findByText(/Select a photo first, then press U/)).toBeInTheDocument();

    fireEvent.click(cell(1));
    fireEvent.click(within(screen.getByRole("navigation", { name: "Menu bar" })).getByRole("button", { name: "Review" }));
    fireEvent.click(screen.getByRole("menuitem", { name: /Underwater fix/ }));
    const view = await screen.findByRole("dialog", { name: "Underwater fix" });
    await within(view).findByRole("img", { name: "IMG_1001.jpg, with the underwater fix" });
    expect(engine.callsTo("underwater/add_underwater_fix")).toEqual([{ photo_ids: [1] }]);
    expect(engine.callsTo("jobs/get_job")).toEqual([{ job_id: 7 }]);
    expect(uw.on.has(1)).toBe(true);
    expect(within(view).getByRole("button", { name: "Whole dive (3)" })).toBeInTheDocument();

    const strength = within(view).getByRole("slider", { name: "Strength" });
    fireEvent.change(strength, { target: { value: "85" } });
    await waitFor(() =>
      expect(pictures.some((p) => p.fn === "edits/preview_edit" && (p.params.edits as { params: { strength: number } }[])[0]?.params.strength === 85)).toBe(true),
    );
    fireEvent.pointerUp(strength);
    await waitFor(() => expect(engine.callsTo("underwater/set_underwater_touchups")).toEqual([{ photo_ids: [1], touchups: { strength: 85 } }]));

    fireEvent.click(within(view).getByRole("button", { name: "Apply these touch-ups to the rest of the dive" }));
    expect(await screen.findByText(/Copied to 2 photos of the dive. 1 photo you touched up yourself keeps its own settings./)).toBeInTheDocument();

    fireEvent.click(within(view).getByRole("button", { name: /Undo/ }));
    await waitFor(() => expect(engine.callsTo("edits/undo_edit")).toHaveLength(1));
  });

  it("fixes the whole dive, shows the photo to check, and explains a missing depth map", async () => {
    underwaterEngine();
    await start();
    fireEvent.click(cell(1));
    key("u");
    const view = await screen.findByRole("dialog", { name: "Underwater fix" });
    await within(view).findByRole("img", { name: /with the underwater fix/ });
    fireEvent.click(within(view).getByRole("button", { name: "Whole dive (3)" }));
    expect(await within(view).findByText("3 photos fixed, each one measured by itself.")).toBeInTheDocument();
    expect(engine.callsTo("underwater/add_underwater_fix")).toEqual([{ photo_ids: [1] }, { photo_ids: [2, 3] }]);
    expect(within(view).getByText("Check this one")).toBeInTheDocument();

    fireEvent.click(within(view).getByRole("button", { name: /1 photo to check/ }));
    expect(await within(view).findByText(/Mostly open water/)).toBeInTheDocument();
    key("m");
    expect(await within(view).findByText(/depth map is not ready yet/)).toBeInTheDocument();
  });

  it("opens from the selection bar, and lists the fix under What you changed with its water type", async () => {
    underwaterEngine();
    await start();
    fireEvent.click(cell(1));
    fireEvent.click(cell(2), { shiftKey: true });
    fireEvent.click(within(screen.getByRole("region", { name: "Selection" })).getByRole("button", { name: /Underwater fix/ }));
    const view = await screen.findByRole("dialog", { name: "Underwater fix" });
    expect(await within(view).findByText(/2 photos fixed/)).toBeInTheDocument();
    fireEvent.click(within(view).getByRole("button", { name: "Touch up IMG_1001.jpg" }));
    await within(view).findByRole("img", { name: /with the underwater fix/ });
    expect(await within(view).findByText("Blue ocean", { selector: ".ed-change-detail" })).toBeInTheDocument();
    expect(within(view).getByRole("button", { name: "Zoom in" })).toBeInTheDocument();
    fireEvent.click(within(view).getByRole("button", { name: "Side by side" }));
    await within(view).findByRole("img", { name: "IMG_1001.jpg, original" });
  });

  it("downloads the depth model first, with a progress bar", async () => {
    underwaterEngine({ downloaded: false });
    await start();
    fireEvent.click(cell(1));
    key("u");
    const view = await screen.findByRole("dialog", { name: "Underwater fix" });
    // the photo stays in view behind the card that asks for the download
    const card = await within(view).findByRole("region", { name: "One download first" });
    expect(within(view).getByRole("img", { name: photo(1).file_name })).toBeInTheDocument();
    expect(within(card).getByRole("button", { name: "Not now" })).toBeInTheDocument();
    fireEvent.click(await within(view).findByRole("button", { name: "Download the depth model" }));
    await within(view).findByRole("img", { name: /with the underwater fix/ });
    expect(engine.callsTo("underwater/start_underwater_model_download")).toHaveLength(1);
    expect(engine.callsTo("jobs/get_job")).toEqual([{ job_id: 9 }, { job_id: 7 }]);
  });

  it("says plainly when the fix is switched off", async () => {
    engine.on("underwater/get_underwater_model", () => {
      throw new FakeError(403, "NOT_AVAILABLE", "underwater_fix is off");
    });
    await start();
    fireEvent.click(cell(1));
    key("u");
    expect(await screen.findByText(/The underwater fix is switched off. Turn it on in Settings/)).toBeInTheDocument();
    expect(screen.queryByText(/underwater_fix/)).toBeNull();
  });
});
