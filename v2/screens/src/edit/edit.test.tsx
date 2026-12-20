import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { call } from "../api/client";
import type { Edit, EditList, NewEdit, Touchups, UnderwaterFix } from "../api/types";
import { detail, FakeError, fakeEngine, photo, type FakeEngine } from "../test/fakeEngine";
import { changeWords, liveLook, proposed, turnCrop } from "./engine";
import { depthColour, zoomStep } from "./Stage";
import { EditFailed } from "./useEditScreens";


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
  const listOf = (id: number): EditList => ({ photo_id: id, edits, quarter_turns: turns, can_undo: past.length > 0, can_redo: false, undo_steps: past.length, iphone: null });
  const keep = () => past.push({ edits: [...edits], turns });
  engine.on("edits/get_edits", (p) => listOf(p.photo_id as number));
  engine.on("edits/add_edit", (p) => {
    keep();
    const e = p.edit as { kind: Edit["kind"]; params: Record<string, unknown> };
    edits = [...edits, { edit_id: next++, from_iphone: false, kind: e.kind, name: e.kind === "brightness" ? `Brightness +${e.params.amount}` : "Quick Fix", position: edits.length + 1, params: e.params }];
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
  return {
    edits: () => edits,
    clear: () => {
      keep();
      edits = [];
      turns = 0;
    },
  };
}

describe("the preview list", () => {
  it("swaps in the setting being moved, adds a new one, and leaves zero out", () => {
    const e: Edit[] = [{ edit_id: 1, from_iphone: false, kind: "brightness", name: "Brightness +20", position: 1, params: { amount: 20 } }];
    expect(proposed(e, { brightness: { amount: 35 } })).toEqual([{ kind: "brightness", params: { amount: 35 } }]);
    expect(proposed(e, { contrast: { amount: 10 } })).toEqual([
      { kind: "brightness", params: { amount: 20 } },
      { kind: "contrast", params: { amount: 10 } },
    ]);
    expect(proposed(e, { saturation: { amount: 0 } })).toHaveLength(1);
    expect(proposed(e, {}, ["brightness"])).toEqual([]);
  });

  it("skips a setting that stopped moving (an empty slot) instead of failing", () => {
    const e: Edit[] = [{ edit_id: 1, from_iphone: false, kind: "straighten", name: "Straighten", position: 1, params: { angle: 0.53 } }];
    expect(proposed(e, { straighten: undefined })).toEqual([{ kind: "straighten", params: { angle: 0.53 } }]);
    expect(proposed([], { straighten: undefined, brightness: undefined })).toEqual([]);
  });
});

describe("an edit screen that fails to draw", () => {
  it("says so with the way back, and logs the error, instead of leaving an empty window", () => {
    const logged = vi.spyOn(console, "error").mockImplementation(() => undefined);
    const back = vi.fn();
    const Broken = () => {
      throw new Error("drawing failed");
    };
    render(
      <EditFailed onBack={back}>
        <Broken />
      </EditFailed>,
    );
    expect(screen.getByText(/The editor hit a problem.*Your saved changes are kept/)).toBeInTheDocument();
    fireEvent.click(screen.getAllByRole("button", { name: /Back to photos/ })[0]);
    expect(back).toHaveBeenCalled();
    expect(logged.mock.calls.some((c) => String(c[0]).includes("The edit screen failed to draw"))).toBe(true);
    logged.mockRestore();
  });
});

describe("board helpers", () => {
  it("words each change with its setting, as What you changed lists it", () => {
    const e = (kind: Edit["kind"], params: Record<string, unknown>): Edit => ({ edit_id: 1, from_iphone: false, kind, name: "x", position: 1, params });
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
  it("opens from right-click › Edit and from the E key, and asks for a photo first", async () => {
    editsEngine();
    await start();
    key("e");
    expect(await screen.findByText(/Select a photo first, then press E/)).toBeInTheDocument();
    expect(screen.queryByRole("dialog", { name: "Edit view" })).toBeNull();

    fireEvent.contextMenu(cell(2));
    fireEvent.click(screen.getByRole("button", { name: /^Edit/ }));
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

  it("puts Quick Fix on once: pressed again it adds nothing, and stacked ones show as one line that takes them all off", async () => {
    const eng = editsEngine();
    await start();
    fireEvent.click(cell(1));
    key("e");
    const view = await screen.findByRole("dialog", { name: "Edit view" });
    await within(view).findByRole("img", { name: /edited/ });
    fireEvent.click(within(view).getByRole("button", { name: /Quick Fix/ }));
    await within(view).findByRole("button", { name: "Remove Quick Fix" });
    fireEvent.click(within(view).getByRole("button", { name: /Quick Fix.*Levels/ }));
    expect(await screen.findByText(/Quick Fix is already on this photo/)).toBeInTheDocument();
    key("q");
    expect(engine.callsTo("edits/add_edit")).toHaveLength(1);
    expect(eng.edits().filter((e) => e.kind === "quick_fix")).toHaveLength(1);
  });

  it("puts Auto Enhance on once too: pressed again it says so and adds nothing", async () => {
    editsEngine();
    await start();
    fireEvent.click(cell(1));
    key("e");
    const view = await screen.findByRole("dialog", { name: "Edit view" });
    await within(view).findByRole("img", { name: /edited/ });
    fireEvent.click(within(view).getByRole("button", { name: /^Enhance/ }));
    await within(view).findByRole("button", { name: "Remove Auto Enhance" });
    fireEvent.click(within(view).getByRole("button", { name: /^Enhance/ }));
    expect(await screen.findByText(/Auto Enhance is already on this photo/)).toBeInTheDocument();
    expect(engine.callsTo("edits/add_edit")).toHaveLength(1);
  });

  it("The tool bar under the photos (was Quick edits): Quick Fix again says the photo has it, Undo is one step, and a turn's Undo turns it back", async () => {
    const eng = editsEngine();
    await start();
    fireEvent.click(cell(1));
    fireEvent.click(cell(2), { shiftKey: true });
    const quick = () => document.querySelectorAll<HTMLButtonElement>(".photo-toolbar button.quick");
    const press = (name: string) => fireEvent.click([...quick()].find((b) => b.textContent?.endsWith(name))!);
    await waitFor(() => expect(quick().length).toBeGreaterThan(0));
    engine.on("edits/add_edit", (p) => ({ changed: (p.photo_ids as number[]).length, failed: [] }));
    engine.on("edits/undo_edit", () => ({ changed: 2, failed: [] }));
    press("Quick Fix");
    expect(await screen.findByText("Quick Fix on 2 photos")).toBeInTheDocument();
    fireEvent.click(await screen.findByRole("button", { name: "Undo" }));
    // one Undo step for the whole selection: undo_edit once, not once per photo
    await waitFor(() => expect(engine.callsTo("edits/undo_edit")).toHaveLength(1));
    engine.on("edits/add_edit", () => ({ changed: 0, failed: [] }));
    press("Quick Fix");
    expect(await screen.findByText("2 already had Quick Fix")).toBeInTheDocument();
    press("Rotate");
    expect(await screen.findByText(/a quarter to the right/)).toBeInTheDocument();
    const undos = screen.getAllByRole("button", { name: "Undo" });
    fireEvent.click(undos[undos.length - 1]);
    // the turn's own step is taken back: no second change of three more turns (CC-090)
    await waitFor(() => expect(engine.callsTo("edits/undo_edit")).toHaveLength(2));
    expect(engine.callsTo("edits/update_orientation").map((c) => c.quarter_turns)).toEqual([1]);
    expect(eng.edits()).toEqual([]);
  });

  it("makes Quick Fixes stacked by an earlier build one when Quick Fix is pressed, and says so", async () => {
    const eng = editsEngine();
    await start();
    fireEvent.click(cell(1));
    key("e");
    const view = await screen.findByRole("dialog", { name: "Edit view" });
    await within(view).findByRole("img", { name: /edited/ });
    for (let i = 0; i < 3; i++) await act(() => call("edits/add_edit", { photo_ids: [1], edit: { kind: "quick_fix", params: {} } }));
    // reopened: one line that says how many, not three
    key("Escape");
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Edit view" })).toBeNull());
    key("e");
    const again = await screen.findByRole("dialog", { name: "Edit view" });
    expect(await within(again).findByText("Levels, contrast and colour, applied 3 times")).toBeInTheDocument();
    expect(within(again).getAllByRole("button", { name: "Remove Quick Fix" })).toHaveLength(1);
    fireEvent.click(within(again).getByRole("button", { name: /Quick Fix.*Levels/ }));
    expect(await screen.findByText(/Quick Fix was on this photo 3 times; it is on once now/)).toBeInTheDocument();
    expect(eng.edits().filter((e) => e.kind === "quick_fix")).toHaveLength(1);
    expect(engine.callsTo("edits/remove_edit")).toHaveLength(2);
    expect(await within(again).findByText("Levels, contrast and colour", { selector: ".ed-change-detail" })).toBeInTheDocument();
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
    expect(within(view).getByText("With changes", { selector: ".ed-badge" })).toBeInTheDocument();
  });

  it("says plainly when a photo has no changes: the switch, the state label and the original", async () => {
    editsEngine();
    await start();
    fireEvent.click(cell(1));
    key("e");
    const view = await screen.findByRole("dialog", { name: "Edit view" });
    await within(view).findByRole("img", { name: /edited/ });
    expect(within(view).getByText("Show:")).toBeInTheDocument();
    expect(within(view).getByRole("button", { name: "No changes yet" })).toHaveAttribute("aria-pressed", "true");
    expect(within(view).getByText("Not edited", { selector: ".ed-state" })).toBeInTheDocument();
    // Original and Side by side still work, and say the picture is the same
    fireEvent.click(within(view).getByRole("button", { name: "Original" }));
    await within(view).findByRole("img", { name: "IMG_1001.jpg, original" });
    expect(within(view).getByText("This photo has no changes")).toBeInTheDocument();
    fireEvent.click(within(view).getByRole("button", { name: "Side by side" }));
    await within(view).findByRole("img", { name: "IMG_1001.jpg, edited" });
    expect(within(view).getAllByText("This photo has no changes")).toHaveLength(1);
  });

  it("the state label and the switch follow every change, Undo and Back to the original", async () => {
    const eng = editsEngine();
    engine.on("edits/delete_edits", () => {
      eng.clear();
      return { changed: 1, failed: [] };
    });
    await start();
    fireEvent.click(cell(1));
    key("e");
    const view = await screen.findByRole("dialog", { name: "Edit view" });
    await within(view).findByText("Not edited", { selector: ".ed-state" });
    key("q");
    expect(await within(view).findByText("Edited", { selector: ".ed-state" })).toBeInTheDocument();
    expect(within(view).getByRole("button", { name: "With changes" })).toBeInTheDocument();
    expect(within(view).queryByText("This photo has no changes")).toBeNull();
    key("z", { ctrlKey: true });
    expect(await within(view).findByText("Not edited", { selector: ".ed-state" })).toBeInTheDocument();
    expect(within(view).getByRole("button", { name: "No changes yet" })).toBeInTheDocument();
    key("q");
    await within(view).findByText("Edited", { selector: ".ed-state" });
    fireEvent.click(within(view).getByRole("button", { name: "Back to the original" }));
    expect(await within(view).findByText("Not edited", { selector: ".ed-state" })).toBeInTheDocument();
    expect(within(view).getByRole("button", { name: "No changes yet" })).toBeInTheDocument();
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

describe("crop and turn helpers", () => {
  const box = { shape: "free", orientation: "wide" as const, left: 0.25, top: 0, right: 0.75, bottom: 0.5 };

  it("keeps a crop on the same part of the photo through each quarter turn, both ways", () => {
    expect(turnCrop(box, 1)).toMatchObject({ left: 0.5, top: 0.25, right: 1, bottom: 0.75 });
    expect(turnCrop(box, 2)).toMatchObject({ left: 0.25, top: 0.5, right: 0.75, bottom: 1 });
    expect(turnCrop(box, 3)).toMatchObject({ left: 0, top: 0.25, right: 0.5, bottom: 0.75 });
    expect(turnCrop(turnCrop(box, 1), 3)).toMatchObject(box);
    expect(turnCrop(turnCrop(turnCrop(turnCrop(box, 1), 1), 1), 1)).toMatchObject(box);
    expect(turnCrop(box, -1)).toEqual(turnCrop(box, 3));
  });

  it("turns a 4 : 3 crop tall on a quarter turn and leaves As taken, Square and Free as they are", () => {
    expect(turnCrop({ ...box, shape: "4:3" }, 1).orientation).toBe("tall");
    expect(turnCrop({ ...box, shape: "4:3" }, 2).orientation).toBe("wide");
    expect(turnCrop({ ...box, shape: "16:9", orientation: "tall" }, 3).orientation).toBe("wide");
    for (const shape of ["as_taken", "square", "free"]) expect(turnCrop({ ...box, shape }, 1).orientation).toBe("wide");
  });

  it("shows a slider's move on the picture on screen: turned just enough to hide the corners, and filtered", () => {
    expect(liveLook([], [], { w: 400, h: 300 })).toBeUndefined();
    const turned = liveLook([{ kind: "straighten", params: { angle: 2 } }], [{ kind: "straighten", params: { angle: 5 } }], { w: 400, h: 300 })!;
    expect(turned.transform).toMatch(/^rotate\(3deg\) scale\(1\.0\d+\)$/);
    expect(liveLook([], [{ kind: "brightness", params: { amount: 20 } }], { w: 4, h: 3 })).toEqual({ filter: "brightness(1.200)" });
    expect(liveLook([{ kind: "contrast", params: { amount: 50 } }], [{ kind: "contrast", params: { amount: 20 } }], { w: 4, h: 3 })).toEqual({ filter: "contrast(0.800)" });
  });
});

describe("Edit view: Turn, crop and sliders", () => {
  /** The photo's picture as the edited view shows it. */
  const shown = (view: HTMLElement) => within(view).getByRole("img", { name: /edited/ }) as HTMLImageElement;
  const previews = () => pictures.filter((p) => p.fn === "edits/preview_edit");

  /** An engine whose saved crop turns with the photo, as the real one does, and whose turns raise the thumbnail version. */
  function turningEngine() {
    let edits: Edit[] = [];
    let turns = 0;
    let version = 1;
    const past: { edits: Edit[]; turns: number }[] = [];
    const listOf = (id: number): EditList => ({ photo_id: id, edits, quarter_turns: turns, can_undo: past.length > 0, can_redo: false, undo_steps: past.length, iphone: null });
    engine.on("edits/get_edits", (p) => listOf(p.photo_id as number));
    engine.on("filters/get_photo", (p) => detail(photo(p.photo_id as number, { thumbnail_version: version })));
    engine.on("edits/add_edit", (p) => {
      past.push({ edits, turns });
      const e = p.edit as { kind: Edit["kind"]; params: Record<string, unknown> };
      edits = [...edits, { edit_id: edits.length + 1, from_iphone: false, kind: e.kind, name: e.kind, position: edits.length + 1, params: e.params }];
      version++;
      return { changed: 1, failed: [] };
    });
    engine.on("edits/update_orientation", (p) => {
      past.push({ edits, turns });
      const q = p.quarter_turns as number;
      turns = (turns + q) % 4;
      edits = edits.map((e) => (e.kind === "crop" ? { ...e, params: turnCrop(e.params as never, q) } : e));
      version++;
      return { changed: 1, failed: [] };
    });
    engine.on("edits/undo_edit", () => {
      const back = past.pop()!;
      edits = back.edits;
      turns = back.turns;
      version++;
      return { changed: 1, failed: [] };
    });
    return { edits: () => edits };
  }

  async function openTwo() {
    await start();
    fireEvent.click(cell(1));
    fireEvent.click(cell(2), { shiftKey: true });
    key("e");
    const view = await screen.findByRole("dialog", { name: "Edit view" });
    await within(view).findByRole("img", { name: /edited/ });
    return view;
  }

  it("shows a turn at once: the preview is drawn again, and the strip's and grid's thumbnails are new", async () => {
    turningEngine();
    const view = await openTwo();
    const before = previews().length;
    const firstSrc = shown(view).src;
    expect(within(view).getByText("Edit IMG_1002.jpg")).toBeInTheDocument(); // the focused photo of the two
    const strip = () => within(view).getByRole("button", { name: "IMG_1002.jpg" }).querySelector("img")!.getAttribute("src")!;
    const stripBefore = strip();
    key("r");
    await within(view).findByText("Right", { selector: ".ed-change-detail" });
    await waitFor(() => expect(previews().length).toBe(before + 1));
    await waitFor(() => expect(shown(view).src).not.toBe(firstSrc));
    await waitFor(() => expect(strip()).not.toBe(stripBefore));
    expect(strip()).toBe("/img/2/hash2/2/small"); // the thumbnail version the turn raised
    // the grid behind shows the new thumbnail too
    expect(cell(2).querySelector("img")!.getAttribute("src")).toMatch(/^\/img\/2\/hash2\/2\//);

    // Undo takes the turn back, and the picture is drawn again for that too
    const turned = shown(view).src;
    fireEvent.click(within(view).getByRole("button", { name: /Undo/ }));
    await waitFor(() => expect(within(view).queryByText("Right", { selector: ".ed-change-detail" })).toBeNull());
    await waitFor(() => expect(previews().length).toBe(before + 2));
    await waitFor(() => expect(shown(view).src).not.toBe(turned));
  });

  it("Turn left draws the picture again at once (a HEIC's turn was lost on screen), and again on each press", async () => {
    turningEngine();
    const view = await openTwo();
    const seen = [shown(view).src];
    for (const [n, words] of [[1, "Left"], [2, "Upside down"]] as const) {
      const before = previews().length;
      fireEvent.click(within(view).getByRole("button", { name: /Turn left/ }));
      await within(view).findByText(words, { selector: ".ed-change-detail" });
      await waitFor(() => expect(previews().length).toBe(before + 1));
      await waitFor(() => expect(seen).not.toContain(shown(view).src));
      seen.push(shown(view).src);
      expect(engine.callsTo("edits/update_orientation")).toHaveLength(n);
    }
    expect(engine.callsTo("edits/update_orientation").every((c) => c.quarter_turns === 3)).toBe(true);
    // the turn names the picture: each preview after a turn is a new picture, never the one before
    expect(new Set(seen).size).toBe(3);
  });

  it("turns the crop being drawn with the photo, sends it turned, and Undo brings back the crop and the turn", async () => {
    const eng = turningEngine();
    const view = await openTwo();
    key("c");
    fireEvent.click(within(view).getByRole("button", { name: "16 : 9" }));
    const box = () => {
      const st = (view.querySelector(".ed-crop") as HTMLElement).style;
      return [st.left, st.top, st.width, st.height].map((v) => Math.round(parseFloat(v)));
    };
    // the fake picture is 4 x 3: a 16 : 9 band across the middle
    expect(box()).toEqual([0, 13, 100, 75]);
    key("r");
    await within(view).findByText("Right", { selector: ".ed-change-detail" });
    // the same band of the photo, now standing: 16 : 9 tall, the photo's whole height
    expect(box()).toEqual([13, 0, 75, 100]);
    expect(within(view).getByRole("button", { name: "Make it wide" })).toBeInTheDocument();
    key("r");
    await within(view).findByText("Upside down", { selector: ".ed-change-detail" });
    expect(box()).toEqual([0, 13, 100, 75]);
    key("Enter");
    await waitFor(() => expect(engine.callsTo("edits/add_edit")).toHaveLength(1));
    const sent = (engine.callsTo("edits/add_edit")[0].edit as { params: Record<string, unknown> }).params;
    expect(sent).toEqual({ shape: "16:9", orientation: "wide", left: 0, top: 0.125, right: 1, bottom: 0.875 });

    // a saved crop turned by the engine: the screen draws what the engine now holds
    key("r");
    await within(view).findByText("Left", { selector: ".ed-change-detail" });
    const turnedCrop = eng.edits()[0].params;
    expect(turnedCrop.orientation).toBe("tall");
    await waitFor(() => expect(previews().at(-1)!.params.edits).toEqual([{ kind: "crop", params: turnedCrop }]));

    fireEvent.click(within(view).getByRole("button", { name: /Undo/ }));
    await within(view).findByText("Upside down", { selector: ".ed-change-detail" });
    await waitFor(() => expect(previews().at(-1)!.params.edits).toEqual([{ kind: "crop", params: sent }]));
  });

  it("asks for one picture for a burst of slider moves, turns the one on screen meanwhile, and never shows an empty stage", async () => {
    editsEngine();
    const view = await openTwo();
    const before = previews().length;
    const angle = within(view).getByRole("slider", { name: "Angle" });
    for (let i = 1; i <= 20; i++) {
      fireEvent.change(angle, { target: { value: String(i * 0.5) } });
      expect(shown(view)).toBeInTheDocument(); // the old picture stays
      await new Promise((r) => setTimeout(r, 15));
    }
    // during the drag the picture on screen is turned by CSS, with the guide over it
    expect(shown(view).style.transform).toMatch(/^rotate\(10deg\)/);
    expect(view.querySelector(".ed-guide")).not.toBeNull();
    await waitFor(() => expect(previews().length).toBeGreaterThan(before));
    await new Promise((r) => setTimeout(r, 400));
    expect(previews().length - before).toBeLessThanOrEqual(2);
    expect(previews().at(-1)!.params.edits).toEqual([{ kind: "straighten", params: { angle: 10 } }]);
    // once the engine's picture is in, it is shown as drawn
    await waitFor(() => expect(shown(view).style.transform).toBe(""));
  });

  it("keeps a newer picture when an older answer comes back late", async () => {
    editsEngine();
    let slow: (() => void) | null = null;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, init?: RequestInit) => {
        const params = JSON.parse(String(init?.body ?? "{}"));
        pictures.push({ fn: url.replace(/^\/api\/v1\//, ""), params });
        const amount = (params.edits as NewEdit[]).find((e) => e.kind === "brightness")?.params.amount ?? 0;
        // the first brightness picture answers late, whatever the screen did meanwhile
        if (amount === 10) await new Promise<void>((r) => (slow = r));
        return new Response(new Blob(["img"]), { status: 200, headers: { "Content-Type": `image/x-${amount}` } });
      }),
    );
    URL.createObjectURL = vi.fn((b: Blob) => `blob:${b.type}`);
    const view = await openTwo();
    const bright = within(view).getByRole("slider", { name: "Brightness" });
    fireEvent.change(bright, { target: { value: "10" } });
    await waitFor(() => expect(slow).not.toBeNull()); // asked once it rested; the answer is slow
    fireEvent.change(bright, { target: { value: "30" } });
    await waitFor(() => expect(shown(view).getAttribute("src")).toBe("blob:image/x-30"));
    slow!();
    await new Promise((r) => setTimeout(r, 50));
    expect(shown(view).getAttribute("src")).toBe("blob:image/x-30");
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
      edits: on.has(p.photo_id as number) ? [{ edit_id: 5, from_iphone: false, kind: "underwater", name: "Underwater fix", position: 1, params: touch.get(p.photo_id as number) ?? measured }] : [],
      quarter_turns: 0,
      can_undo: true,
      can_redo: false,
      undo_steps: 1,
    }));
    engine.on("edits/undo_edit", () => {
      on.clear();
      return { changed: 1, failed: [] };
    });
    return { on };
  }

  it("opens from the U key and right-click, turns the fix on with a progress job, and previews a slider", async () => {
    const uw = underwaterEngine();
    await start();
    key("u");
    expect(await screen.findByText(/Select a photo first, then press U/)).toBeInTheDocument();

    fireEvent.contextMenu(cell(1));
    fireEvent.click(screen.getByRole("button", { name: /^Underwater fix/ }));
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

  it("opens from the right-click menu on several photos, and lists the fix under What you changed with its water type", async () => {
    underwaterEngine();
    await start();
    fireEvent.click(cell(1));
    fireEvent.click(cell(2), { shiftKey: true });
    fireEvent.contextMenu(cell(2));
    fireEvent.click(within(await screen.findByRole("menu")).getByRole("button", { name: /Underwater fix/ }));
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
    fireEvent.click(await within(view).findByRole("button", { name: "Download the helper file" }));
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

describe("The straighten note (CC-079)", () => {
  it("shows the first time a photo is straightened, not again, and again from the ?", async () => {
    editsEngine();
    let angle = 2;
    engine.on("edits/get_straighten_angle", () => ({ angle: (angle += 0.5), confident: true }));
    await start();
    fireEvent.click(cell(2));
    key("e");
    const view = await screen.findByRole("dialog", { name: "Edit view" });
    expect(within(view).queryByRole("note", { name: "About straightening" })).toBeNull();
    fireEvent.click(within(view).getByRole("button", { name: /Straighten for me/ }));
    const note = await within(view).findByRole("note", { name: "About straightening" });
    expect(note).toHaveTextContent(/Straightening is kept in this app only\. Your photo file is not changed/);
    expect(note).toHaveTextContent(/When you export the photo, or use Apply rotations, the straightened picture is drawn in/);
    fireEvent.click(within(note).getByRole("button", { name: "Got it" }));
    expect(within(view).queryByRole("note", { name: "About straightening" })).toBeNull();
    key("Escape");
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Edit view" })).toBeNull());
    fireEvent.click(cell(3));
    key("e");
    const again = await screen.findByRole("dialog", { name: "Edit view" });
    fireEvent.click(within(again).getByRole("button", { name: /Straighten for me/ }));
    await waitFor(() => expect(engine.callsTo("edits/add_edit").length + engine.callsTo("edits/update_edit").length).toBe(2));
    expect(within(again).queryByRole("note", { name: "About straightening" })).toBeNull();   // only the first time
    fireEvent.click(within(again).getByRole("button", { name: "About straightening" }));
    expect(await within(again).findByRole("note", { name: "About straightening" })).toBeInTheDocument();
  });
});
