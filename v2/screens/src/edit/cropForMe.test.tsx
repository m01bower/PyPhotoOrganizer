import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import type { CropSuggestion, Edit, EditList } from "../api/types";
import { KEY_GROUPS } from "../help/keys";
import { detail, FakeError, fakeEngine, photo, type FakeEngine } from "../test/fakeEngine";
import { inShape, ranked } from "./cropForMe";

let engine: FakeEngine;
let pictures: { fn: string; params: Record<string, unknown> }[];

beforeEach(() => {
  localStorage.clear();
  engine = fakeEngine(6);
  pictures = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      pictures.push({ fn: url.replace(/^\/api\/v1\//, ""), params: JSON.parse(String(init?.body ?? "{}")) });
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

function key(k: string, extra: Partial<KeyboardEventInit> = {}) {
  act(() => {
    document.body.dispatchEvent(new KeyboardEvent("keydown", { key: k, bubbles: true, ...extra }));
  });
}

/** An engine keeping one photo's instructions in order, as the real one does (add_edit appends). */
function editsEngine(start: Omit<Edit, "position">[] = []) {
  let edits: Edit[] = start.map((e, i) => ({ ...e, position: i + 1 }));
  let next = 100;
  const listOf = (id: number): EditList => ({ photo_id: id, edits: edits.map((e, i) => ({ ...e, position: i + 1 })), quarter_turns: 0, can_undo: true, can_redo: false });
  engine.on("edits/get_edits", (p) => listOf(p.photo_id as number));
  engine.on("edits/add_edit", (p) => {
    const e = p.edit as { kind: Edit["kind"]; params: Record<string, unknown> };
    edits = [...edits, { edit_id: next++, kind: e.kind, name: e.kind, position: 0, params: e.params }];
    return { changed: 1, failed: [] };
  });
  engine.on("edits/update_edit", (p) => {
    edits = edits.map((e) => (e.edit_id === p.edit_id ? { ...e, params: p.params as Record<string, unknown> } : e));
    return listOf(p.photo_id as number);
  });
  engine.on("edits/remove_edit", (p) => {
    edits = edits.filter((e) => e.edit_id !== p.edit_id);
    return listOf(p.photo_id as number);
  });
  return { edits: () => edits.map((e) => ({ kind: e.kind, params: e.params })) };
}

const box = (left: number, top: number, right: number, bottom: number, shape: CropSuggestion["crop"]["shape"] = "free", orientation: "wide" | "tall" = "wide") => ({ shape, orientation, left, top, right, bottom });
const FACES: CropSuggestion = { kind: "framing", crop: box(0.1, 0, 0.9, 0.8, "as_taken"), angle: null, reason: "Puts the two faces on the upper third" };
const SQUARE: CropSuggestion = { kind: "framing", crop: box(0.2, 0, 0.8, 0.8, "square"), angle: null, reason: "Puts the two faces in the centre" };
const BORDER: CropSuggestion = { kind: "border", crop: box(0.05, 0.06, 0.95, 0.93), angle: -2.5, reason: "Removes the scanner's white border and squares the crooked print" };
const WHOLE: CropSuggestion = { kind: "corners", crop: box(0, 0, 1, 1, "as_taken"), angle: null, reason: "Trims the empty corners left by straightening" };

async function openEdit() {
  render(<App />);
  await screen.findByRole("gridcell", { name: /IMG_1001/ });
  fireEvent.click(screen.getByRole("gridcell", { name: /IMG_1001/ }));
  key("e");
  const view = await screen.findByRole("dialog", { name: "Edit view" });
  await within(view).findByRole("img", { name: /edited/ });
  return view;
}
const cropBox = (view: HTMLElement) => {
  const st = (view.querySelector(".ed-crop") as HTMLElement).style;
  return [st.left, st.top, st.width, st.height].map((v) => Math.round(parseFloat(v)));
};
const previews = () => pictures.filter((p) => p.fn === "edits/preview_edit");
const changes = () => engine.calls.filter((c) => /^edits\/(add|update|remove)_edit$/.test(c.fn));

describe("Crop for me: the order and shapes", () => {
  it("puts a border first, then framing, then corners, and leaves out a corners crop that trims nothing", () => {
    const corners = { ...WHOLE, crop: box(0.1, 0.1, 0.9, 0.9, "square") };
    expect(ranked([WHOLE, corners, FACES, BORDER]).map((s) => s.kind)).toEqual(["border", "framing", "corners"]);
  });

  it("keeps the suggestions of the shape chosen; As taken counts for the shape that is the photo's own", () => {
    expect(inShape([FACES, SQUARE, BORDER], "square", "wide", 4 / 3)).toEqual([SQUARE]);
    expect(inShape([FACES, SQUARE, BORDER], "free", "wide", 4 / 3)).toEqual([BORDER]);
    const own = inShape([FACES, SQUARE], "4:3", "wide", 4 / 3);
    expect(own).toHaveLength(1);
    expect(own[0].crop.shape).toBe("4:3");
    expect(inShape([FACES], "4:3", "tall", 4 / 3)).toEqual([]);
  });
});

describe("Crop for me in the edit view", () => {
  it("shows the best suggestion's box and reason, steps through the others, and shows the notes", async () => {
    editsEngine();
    engine.on("edits/find_crop_suggestions", () => ({ photo_id: 1, angle: 0, suggestions: [WHOLE, FACES, SQUARE], notes: ["No scanner border was found."] }));
    const view = await openEdit();
    fireEvent.click(within(view).getByRole("button", { name: /Crop for me/ }));
    expect(await within(view).findByText("Suggestion 1 of 2")).toBeInTheDocument();
    expect(engine.callsTo("edits/find_crop_suggestions")).toEqual([{ photo_id: 1 }]);
    expect(within(view).getByText("Crop for me", { selector: ".box-title" })).toBeInTheDocument();
    expect(within(view).getByRole("button", { name: "Puts the two faces on the upper third (as taken)" })).toHaveAttribute("aria-pressed", "true");
    expect(within(view).getByText("No scanner border was found.")).toBeInTheDocument();
    expect(within(view).queryByText(/empty corners/)).toBeNull(); // trims nothing, so not offered
    expect(cropBox(view)).toEqual([10, 0, 80, 80]);

    fireEvent.click(within(view).getByRole("button", { name: "Next suggestion" }));
    expect(within(view).getByText("Suggestion 2 of 2")).toBeInTheDocument();
    expect(within(view).getByRole("button", { name: "Puts the two faces in the centre (square)" })).toHaveAttribute("aria-pressed", "true");
    expect(cropBox(view)).toEqual([20, 0, 60, 80]);
    key("ArrowDown"); // round to the first
    expect(within(view).getByText("Suggestion 1 of 2")).toBeInTheDocument();
    key("ArrowUp");
    expect(cropBox(view)).toEqual([20, 0, 60, 80]);
    fireEvent.click(within(view).getByRole("button", { name: "Puts the two faces on the upper third (as taken)" }));
    expect(cropBox(view)).toEqual([10, 0, 80, 80]);

    // the box can still be moved before accepting (jsdom has no PointerEvent: a mouse event stands in)
    if (typeof window.PointerEvent === "undefined") vi.stubGlobal("PointerEvent", class extends MouseEvent {});
    const frame = view.querySelector(".ed-frame") as HTMLElement;
    frame.getBoundingClientRect = () => ({ left: 0, top: 0, width: 100, height: 100, right: 100, bottom: 100, x: 0, y: 0, toJSON: () => ({}) });
    fireEvent.pointerDown(view.querySelector(".ed-crop")!, { clientX: 50, clientY: 50 });
    fireEvent.pointerMove(frame, { clientX: 55, clientY: 60 });
    fireEvent.pointerUp(frame);
    expect(cropBox(view)).toEqual([15, 10, 80, 80]);
    expect(within(view).getByText(/You moved the box/)).toBeInTheDocument();
    key("Enter");
    await waitFor(() => expect(engine.callsTo("edits/add_edit")).toHaveLength(1));
    expect(engine.callsTo("edits/add_edit")[0]).toEqual({ photo_ids: [1], edit: { kind: "crop", params: { shape: "as_taken", orientation: "wide", left: 0.15, top: 0.1, right: 0.95, bottom: 0.9 } } });
  });

  it("opens from Shift+C; accepting a border suggestion straightens first, then crops after the straighten", async () => {
    const eng = editsEngine([
      { edit_id: 1, kind: "crop", name: "Crop", params: box(0.1, 0.1, 0.9, 0.9) },
      { edit_id: 2, kind: "straighten", name: "Straighten", params: { angle: 3 } },
    ]);
    engine.on("edits/find_crop_suggestions", () => ({ photo_id: 1, angle: 3, suggestions: [FACES, BORDER], notes: [] }));
    const view = await openEdit();
    key("C", { shiftKey: true });
    expect(await within(view).findByText(/Removes the scanner's white border/)).toBeInTheDocument();
    // the box is on the picture straightened by the border's angle, without the photo's crop
    await waitFor(() => expect(previews().at(-1)!.params.edits).toEqual([{ kind: "straighten", params: { angle: -2.5 } }]));
    expect(cropBox(view)).toEqual([5, 6, 90, 87]);
    expect(changes()).toHaveLength(0);

    fireEvent.click(within(view).getByRole("button", { name: /^Crop Enter/ }));
    await waitFor(() => expect(eng.edits()).toEqual([
      { kind: "straighten", params: { angle: -2.5 } },
      { kind: "crop", params: box(0.05, 0.06, 0.95, 0.93) },
    ]));
    // straighten first; the old crop sat before the straighten, so it is taken out and added after it
    expect(changes().map((c) => c.fn)).toEqual(["edits/update_edit", "edits/remove_edit", "edits/add_edit"]);
    expect(changes()[0].params).toEqual({ photo_id: 1, edit_id: 2, params: { angle: -2.5 } });
    await waitFor(() => expect(view.querySelector(".ed-crop")).toBeNull());
  });

  it("Cancel and Esc change nothing", async () => {
    const eng = editsEngine([{ edit_id: 2, kind: "straighten", name: "Straighten", params: { angle: 3 } }]);
    engine.on("edits/find_crop_suggestions", () => ({ photo_id: 1, angle: 3, suggestions: [BORDER, FACES], notes: [] }));
    const view = await openEdit();
    fireEvent.click(within(view).getByRole("button", { name: /Crop for me/ }));
    await within(view).findByText("Suggestion 1 of 2");
    fireEvent.click(within(view).getByRole("button", { name: "Cancel" }));
    expect(view.querySelector(".ed-crop")).toBeNull();
    await waitFor(() => expect(previews().at(-1)!.params.edits).toEqual([{ kind: "straighten", params: { angle: 3 } }]));
    key("C", { shiftKey: true });
    await within(view).findByText("Suggestion 1 of 2");
    key("Escape");
    expect(view.querySelector(".ed-crop")).toBeNull();
    expect(screen.getByRole("dialog", { name: "Edit view" })).toBeInTheDocument();
    expect(changes()).toHaveLength(0);
    expect(eng.edits()).toEqual([{ kind: "straighten", params: { angle: 3 } }]);
  });

  it("asks again in the shape chosen, and says so when there is nothing in that shape", async () => {
    editsEngine();
    engine.on("edits/find_crop_suggestions", () => ({ photo_id: 1, angle: 0, suggestions: [FACES, SQUARE], notes: [] }));
    const view = await openEdit();
    fireEvent.click(within(view).getByRole("button", { name: /Crop for me/ }));
    await within(view).findByText("Suggestion 1 of 2");
    fireEvent.click(within(view).getByRole("button", { name: "Square" }));
    await waitFor(() => expect(engine.callsTo("edits/find_crop_suggestions").at(-1)).toEqual({ photo_id: 1, shape: "square", orientation: "wide" }));
    expect(await within(view).findByRole("button", { name: "Puts the two faces in the centre (square)" })).toBeInTheDocument();
    expect(within(view).queryByText("Suggestion 1 of 2")).toBeNull();
    expect(cropBox(view)).toEqual([20, 0, 60, 80]);

    fireEvent.click(within(view).getByRole("button", { name: "16 : 9" }));
    expect(await within(view).findByText(/Nothing to suggest in the 16 : 9 shape/)).toBeInTheDocument();
    expect(cropBox(view)).toEqual([0, 13, 100, 75]); // the largest 16 : 9 in the middle
  });

  it("says plainly when there is nothing to suggest, for a video, and when the engine refuses the photo", async () => {
    editsEngine();
    engine.on("edits/find_crop_suggestions", () => ({ photo_id: 1, angle: 0, suggestions: [], notes: ["No scanner border was found."] }));
    const view = await openEdit();
    fireEvent.click(within(view).getByRole("button", { name: /Crop for me/ }));
    expect(await screen.findByText("Crop for me has no crop to suggest for this photo. No scanner border was found.")).toBeInTheDocument();
    expect(view.querySelector(".ed-crop")).toBeNull();

    engine.on("edits/find_crop_suggestions", () => {
      throw new FakeError(400, "INVALID_INPUT", "This photo cannot be read as a picture.");
    });
    fireEvent.click(within(view).getByRole("button", { name: /Crop for me/ }));
    expect(await screen.findByText(/^Crop for me cannot work on this photo:/)).toBeInTheDocument();
  });

  it("tells a video plainly, without asking the engine", async () => {
    editsEngine();
    engine.on("filters/list_photos", () => ({ items: [photo(1, { media_kind: "video" })], next_cursor: null, total: 1 }));
    engine.on("filters/get_photo", () => detail(photo(1, { media_kind: "video" })));
    render(<App />);
    fireEvent.click(await screen.findByRole("gridcell", { name: /IMG_1001/ }));
    key("e");
    const view = await screen.findByRole("dialog", { name: "Edit view" });
    fireEvent.click(within(view).getByRole("button", { name: /Crop for me/ }));
    expect(await screen.findAllByText("Videos cannot be edited; only photos can.")).not.toHaveLength(0);
    expect(engine.callsTo("edits/find_crop_suggestions")).toHaveLength(0);
  });

  it("offers the corners crop live while straightening a square-cropped photo by hand, asking once the slider rests", async () => {
    editsEngine([
      { edit_id: 1, kind: "straighten", name: "Straighten", params: { angle: 1 } },
      { edit_id: 2, kind: "crop", name: "Crop", params: box(0.2, 0.1, 0.8, 0.9, "square") },
    ]);
    const corners: CropSuggestion = { ...WHOLE, crop: box(0.15, 0.05, 0.85, 0.95, "square") };
    engine.on("edits/find_crop_suggestions", (p) => ({ photo_id: 1, angle: p.angle as number, suggestions: [corners], notes: [] }));
    const view = await openEdit();
    const slider = within(view).getByRole("slider", { name: "Angle" });
    for (let i = 1; i <= 10; i++) {
      fireEvent.change(slider, { target: { value: String(1 + i * 0.5) } });
      await new Promise((r) => setTimeout(r, 20));
    }
    expect(engine.callsTo("edits/find_crop_suggestions")).toHaveLength(0); // still moving
    expect(await within(view).findByText(/trims the empty corners left by straightening, keeping the Square shape/)).toBeInTheDocument();
    expect(engine.callsTo("edits/find_crop_suggestions")).toEqual([{ photo_id: 1, kinds: ["corners"], angle: 6, shape: "square", orientation: "wide" }]);

    fireEvent.pointerUp(slider);
    await waitFor(() => expect(engine.callsTo("edits/update_edit")).toHaveLength(1));
    fireEvent.click(within(view).getByRole("button", { name: "Show it" }));
    expect(cropBox(view)).toEqual([15, 5, 70, 90]);
    key("Enter");
    await waitFor(() => expect(engine.callsTo("edits/update_edit")).toHaveLength(2));
    expect(engine.callsTo("edits/update_edit")[1]).toEqual({ photo_id: 1, edit_id: 2, params: box(0.15, 0.05, 0.85, 0.95, "square") });
  });

  it("makes no offer for a photo cropped to its own shape", async () => {
    editsEngine([{ edit_id: 2, kind: "crop", name: "Crop", params: box(0.2, 0.1, 0.8, 0.9, "as_taken") }]);
    engine.on("edits/find_crop_suggestions", () => ({ photo_id: 1, angle: 0, suggestions: [], notes: [] }));
    const view = await openEdit();
    fireEvent.change(within(view).getByRole("slider", { name: "Angle" }), { target: { value: "4" } });
    await new Promise((r) => setTimeout(r, 400));
    expect(engine.callsTo("edits/find_crop_suggestions")).toHaveLength(0);
  });

  // The freeze of 17 Dec: a second Straighten for me finding the angle already saved (and a slider let go
  // where it already was) left an empty slot in the moving settings, and drawing the screen then failed.
  it("Turn, Straighten for me, Crop for me in another shape, Crop, then Straighten for me again keeps the editor working", async () => {
    const eng = editsEngine();
    engine.on("edits/update_orientation", () => ({ changed: 1, failed: [] }));
    engine.on("edits/get_straighten_angle", () => ({ photo_id: 1, angle: 0.53, confident: true }));
    engine.on("edits/find_crop_suggestions", () => ({ photo_id: 1, angle: 0.53, suggestions: [FACES, SQUARE], notes: [] }));
    const view = await openEdit();
    key("r");
    await waitFor(() => expect(engine.callsTo("edits/update_orientation")).toHaveLength(1));
    key("s");
    await waitFor(() => expect(eng.edits()).toEqual([{ kind: "straighten", params: { angle: 0.53 } }]));
    key("C", { shiftKey: true });
    await within(view).findByText("Suggestion 1 of 2");
    fireEvent.click(within(view).getByRole("button", { name: "Square" }));
    expect(await within(view).findByRole("button", { name: "Puts the two faces in the centre (square)" })).toBeInTheDocument();
    key("Enter");
    await waitFor(() => expect(eng.edits().map((e) => e.kind)).toEqual(["straighten", "crop"]));
    await waitFor(() => expect(view.querySelector(".ed-crop")).toBeNull());

    key("s"); // the same angle again: nothing to change, and it says so
    expect(await screen.findByText("This photo is already straightened by +0.53°.")).toBeInTheDocument();
    await new Promise((r) => setTimeout(r, 50));
    expect(screen.getByRole("dialog", { name: "Edit view" })).toBeInTheDocument();
    expect(within(view).getByRole("img", { name: /edited/ })).toBeInTheDocument();
    expect(changes().filter((c) => c.fn !== "edits/add_edit")).toHaveLength(0);

    // a different angle is saved over the old one, and the editor still answers
    engine.on("edits/get_straighten_angle", () => ({ photo_id: 1, angle: -1.2, confident: true }));
    key("s");
    await waitFor(() => expect(eng.edits()[0]).toEqual({ kind: "straighten", params: { angle: -1.2 } }));
    fireEvent.change(within(view).getByRole("slider", { name: "Angle" }), { target: { value: "2" } });
    fireEvent.pointerUp(within(view).getByRole("slider", { name: "Angle" }));
    await waitFor(() => expect(eng.edits()[0]).toEqual({ kind: "straighten", params: { angle: 2 } }));
  });

  it("a straighten slider let go where it already is, after a crop, keeps the editor working", async () => {
    editsEngine([{ edit_id: 2, kind: "crop", name: "Crop", params: box(0.2, 0.1, 0.8, 0.9) }]);
    const view = await openEdit();
    const slider = within(view).getByRole("slider", { name: "Angle" });
    fireEvent.change(slider, { target: { value: "3" } });
    fireEvent.change(slider, { target: { value: "0" } });
    fireEvent.pointerUp(slider); // back at 0 with no straighten saved: nothing to save
    fireEvent.keyUp(slider); // a key let go on the slider saves the same value again
    await new Promise((r) => setTimeout(r, 400));
    expect(screen.getByRole("dialog", { name: "Edit view" })).toBeInTheDocument();
    expect(within(view).getByRole("img", { name: /edited/ })).toBeInTheDocument();
    expect(changes()).toHaveLength(0);
  });

  it("lists Shift+C with the edit view's keys in Help and Settings › Keys", () => {
    const edit = KEY_GROUPS.find((g) => g.group === "Edit view")!;
    expect(edit.items).toContainEqual({ keys: "Shift+C", words: "Crop for me: suggested crops (Edit view)" });
  });
});
