import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import type { CropSuggestion, Edit, EditList } from "../api/types";
import { KEY_GROUPS } from "../help/keys";
import { detail, FakeError, fakeEngine, photo, type FakeEngine } from "../test/fakeEngine";
import { inShape, outlineOnPicture, printNotes, ranked } from "./cropForMe";
import { dragBox, loupePlace, nudgeBox } from "./cropBox";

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
  const listOf = (id: number): EditList => ({ photo_id: id, edits: edits.map((e, i) => ({ ...e, position: i + 1 })), quarter_turns: 0, can_undo: true, can_redo: false, undo_steps: 0, iphone: null });
  engine.on("edits/get_edits", (p) => listOf(p.photo_id as number));
  engine.on("edits/add_edit", (p) => {
    const e = p.edit as { kind: Edit["kind"]; params: Record<string, unknown> };
    edits = [...edits, { edit_id: next++, from_iphone: false, kind: e.kind, name: e.kind, position: 0, params: e.params }];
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
const BORDER: CropSuggestion = { kind: "border", crop: box(0.05, 0.06, 0.95, 0.93), angle: -2.5, reason: "Finds the print and squares it", print_corners: [[0.03, 0.05], [0.96, 0.02], [0.98, 0.95], [0.02, 0.97]] };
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

describe("Crop for me: the print found, on the crop tool's picture", () => {
  it("is where the engine found it when nothing is straightened", () => {
    expect(outlineOnPicture([[0.1, 0.2], [0.9, 0.2], [0.9, 0.8], [0.1, 0.8]], null, 4 / 3)).toEqual([
      { x: 0.1, y: 0.2 }, { x: 0.9, y: 0.2 }, { x: 0.9, y: 0.8 }, { x: 0.1, y: 0.8 },
    ]);
  });

  it("is squared by the angle that straightens it, as the engine draws the picture", () => {
    // a print 0.6 by 0.5 of a 4 : 3 photo, turned 5 degrees clockwise about the middle
    const w = 4 / 3;
    const a = (5 * Math.PI) / 180;
    const rect = [[-0.3, -0.25], [0.3, -0.25], [0.3, 0.25], [-0.3, 0.25]].map(([x, y]) => [x * w, y]);
    const turned = rect.map(([x, y]) => [(w / 2 + x * Math.cos(a) - y * Math.sin(a)) / w, 0.5 + x * Math.sin(a) + y * Math.cos(a)]);
    const out = outlineOnPicture(turned, -5, w);
    // square again: the top edge level, the sides upright, and still in the middle
    expect(out[0].y).toBeCloseTo(out[1].y, 6);
    expect(out[0].x).toBeCloseTo(out[3].x, 6);
    expect((out[0].x + out[2].x) / 2).toBeCloseTo(0.5, 6);
    expect((out[0].y + out[2].y) / 2).toBeCloseTo(0.5, 6);
    // larger than before: the straighten keeps the middle of the turned picture, enlarged
    expect(out[1].x - out[0].x).toBeGreaterThan(0.6);
  });

  it("keeps the notes that belong beside the outline", () => {
    expect(printNotes(["No print with clear edges was found.", "3 prints were found; splitting them into separate photos is not available yet"])).toEqual([
      "3 prints were found; splitting them into separate photos is not available yet",
    ]);
  });
});

describe("Crop for me in the edit view", () => {
  it("shows the best suggestion's box and reason, steps through the others, and shows the notes", async () => {
    editsEngine();
    engine.on("edits/find_crop_suggestions", () => ({ photo_id: 1, angle: 0, suggestions: [WHOLE, FACES, SQUARE], notes: ["No print with clear edges was found."] }));
    const view = await openEdit();
    fireEvent.click(within(view).getByRole("button", { name: /Crop for me/ }));
    expect(await within(view).findByText("Suggestion 1 of 2")).toBeInTheDocument();
    expect(engine.callsTo("edits/find_crop_suggestions")).toEqual([{ photo_id: 1 }]);
    expect(within(view).getByText("Crop for me", { selector: ".box-title" })).toBeInTheDocument();
    expect(within(view).getByRole("button", { name: "Puts the two faces on the upper third (as taken)" })).toHaveAttribute("aria-pressed", "true");
    expect(within(view).getByText("No print with clear edges was found.")).toBeInTheDocument();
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
      { edit_id: 1, from_iphone: false, kind: "crop", name: "Crop", params: box(0.1, 0.1, 0.9, 0.9) },
      { edit_id: 2, from_iphone: false, kind: "straighten", name: "Straighten", params: { angle: 3 } },
    ]);
    engine.on("edits/find_crop_suggestions", () => ({ photo_id: 1, angle: 3, suggestions: [FACES, BORDER], notes: [] }));
    const view = await openEdit();
    key("C", { shiftKey: true });
    expect(await within(view).findByText(/Finds the print and squares it/)).toBeInTheDocument();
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
    const eng = editsEngine([{ edit_id: 2, from_iphone: false, kind: "straighten", name: "Straighten", params: { angle: 3 } }]);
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
    engine.on("edits/find_crop_suggestions", () => ({ photo_id: 1, angle: 0, suggestions: [], notes: ["No print with clear edges was found."] }));
    const view = await openEdit();
    fireEvent.click(within(view).getByRole("button", { name: /Crop for me/ }));
    // said plainly, in the panel and on the picture; the crop tool stays open on the whole photo
    expect(await within(view).findByText("Crop for me found nothing to suggest. The box takes in the whole photo: drag its corners to crop by hand.")).toBeInTheDocument();
    expect(within(view).getByText("No print with clear edges was found.", { selector: ".ed-note" })).toBeInTheDocument();
    expect(view.querySelector(".ed-found-none")!.textContent).toBe("No print with clear edges was found. Drag the corners to crop by hand.");
    expect(cropBox(view)).toEqual([0, 0, 100, 100]);
    expect(view.querySelector(".ed-outline")).toBeNull();
    // cropping by hand from there works as the crop tool always does
    if (typeof window.PointerEvent === "undefined") vi.stubGlobal("PointerEvent", class extends MouseEvent {});
    const frame = view.querySelector(".ed-frame") as HTMLElement;
    frame.getBoundingClientRect = () => ({ left: 0, top: 0, width: 100, height: 100, right: 100, bottom: 100, x: 0, y: 0, toJSON: () => ({}) });
    fireEvent.pointerDown(view.querySelector(".ed-corner.br")!, { clientX: 100, clientY: 100 });
    fireEvent.pointerMove(frame, { clientX: 70, clientY: 60 });
    fireEvent.pointerUp(frame);
    key("Enter");
    await waitFor(() => expect(engine.callsTo("edits/add_edit")).toHaveLength(1));
    expect(engine.callsTo("edits/add_edit")[0]).toEqual({ photo_ids: [1], edit: { kind: "crop", params: { shape: "free", orientation: "wide", left: 0, top: 0, right: 0.7, bottom: 0.6 } } });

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
      { edit_id: 1, from_iphone: false, kind: "straighten", name: "Straighten", params: { angle: 1 } },
      { edit_id: 2, from_iphone: false, kind: "crop", name: "Crop", params: box(0.2, 0.1, 0.8, 0.9, "square") },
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
    editsEngine([{ edit_id: 2, from_iphone: false, kind: "crop", name: "Crop", params: box(0.2, 0.1, 0.8, 0.9, "as_taken") }]);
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
    editsEngine([{ edit_id: 2, from_iphone: false, kind: "crop", name: "Crop", params: box(0.2, 0.1, 0.8, 0.9) }]);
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

  it("draws the print found as an outline with corner dots, the crop box inside it", async () => {
    editsEngine();
    const flat: CropSuggestion = { ...BORDER, angle: 0, reason: "Finds the print and crops to it" };
    engine.on("edits/find_crop_suggestions", () => ({ photo_id: 1, angle: 0, suggestions: [flat, FACES], notes: [] }));
    const view = await openEdit();
    fireEvent.click(within(view).getByRole("button", { name: /Crop for me/ }));
    expect(await within(view).findByRole("button", { name: "Finds the print and crops to it" })).toHaveAttribute("aria-pressed", "true");
    const outline = within(view).getByRole("img", { name: "The print found" });
    const points = outline.querySelector("polygon.line")!.getAttribute("points")!.split(" ").map((p) => p.split(",").map((n) => Math.round(Number(n))));
    expect(points).toEqual([[3, 5], [96, 2], [98, 95], [2, 97]]);
    const dots = [...view.querySelectorAll<HTMLElement>(".ed-outline-dot")].map((d) => [Math.round(parseFloat(d.style.left)), Math.round(parseFloat(d.style.top))]);
    expect(dots).toEqual(points);
    expect(cropBox(view)).toEqual([5, 6, 90, 87]);
    // a framing suggestion has no outline
    fireEvent.click(within(view).getByRole("button", { name: "Next suggestion" }));
    expect(within(view).queryByRole("img", { name: "The print found" })).toBeNull();
    key("ArrowUp");
    expect(within(view).getByRole("img", { name: "The print found" })).toBeInTheDocument();
  });

  it("shows the note beside the outline when several prints were found", async () => {
    editsEngine();
    const angled: CropSuggestion = { ...BORDER, angle: 0, reason: "Finds the print and crops to it", print_corners: [[0.12, 0.3], [0.88, 0.32], [0.95, 0.9], [0.04, 0.88]] };
    const note = "3 prints were found; splitting them into separate photos is not available yet";
    engine.on("edits/find_crop_suggestions", () => ({ photo_id: 1, angle: 0, suggestions: [angled], notes: [note] }));
    const view = await openEdit();
    key("C", { shiftKey: true });
    await within(view).findByRole("img", { name: "The print found" });
    const beside = view.querySelector<HTMLElement>(".ed-outline-note")!;
    expect(beside.textContent).toBe(note);
    expect(parseFloat(beside.style.left)).toBeCloseTo(4, 0); // at the outline's left edge, just above its top
    expect(parseFloat(beside.style.bottom)).toBeCloseTo(71, 0);
    expect(within(view).getByText(note, { selector: ".ed-note" })).toBeInTheDocument(); // and in the panel
  });

  it("says it is looking for the print while the engine works, and a late answer is ignored", async () => {
    editsEngine();
    engine.on("edits/find_crop_suggestions", () => ({ photo_id: 1, angle: 0, suggestions: [BORDER], notes: [] }));
    const view = await openEdit();
    fireEvent.click(within(view).getByRole("button", { name: /Crop for me/ }));
    // at once, before the answer: the button and the picture say so; the button still answers clicks
    const button = within(view).getByRole("button", { name: /Crop for me: looking for the print…/ });
    expect(button).toHaveAttribute("aria-busy", "true");
    expect(button).not.toBeDisabled();
    expect(view.querySelector(".ed-looking")!.textContent).toContain("Looking for the print…");
    await within(view).findByRole("img", { name: "The print found" });
    expect(view.querySelector(".ed-looking")).toBeNull();
    expect(within(view).queryByText(/looking for the print/i)).toBeNull();

    // asked again, then cancelled before the answer: the answer is thrown away
    key("Escape");
    fireEvent.click(within(view).getByRole("button", { name: /Crop for me/ }));
    expect(view.querySelector(".ed-looking")).not.toBeNull();
    key("Escape"); // the crop tool is not open yet: Esc cancels the asking
    await new Promise((r) => setTimeout(r, 50));
    expect(view.querySelector(".ed-crop")).toBeNull();
    expect(view.querySelector(".ed-looking")).toBeNull();
    expect(screen.getByRole("dialog", { name: "Edit view" })).toBe(view); // still open
  });

  it("only the latest ask counts: two quick presses show one answer", async () => {
    editsEngine();
    let n = 0;
    engine.on("edits/find_crop_suggestions", () => (++n === 1 ? { photo_id: 1, angle: 0, suggestions: [FACES], notes: [] } : { photo_id: 1, angle: 0, suggestions: [BORDER], notes: [] }));
    const view = await openEdit();
    fireEvent.click(within(view).getByRole("button", { name: /Crop for me/ }));
    fireEvent.click(within(view).getByRole("button", { name: /Crop for me/ }));
    expect(await within(view).findByRole("button", { name: /Finds the print and squares it/ })).toBeInTheDocument();
    await new Promise((r) => setTimeout(r, 50));
    expect(within(view).queryByRole("button", { name: /upper third/ })).toBeNull();
  });

  it("lists Shift+C with the edit view's keys in Help and Settings › Keys", () => {
    const edit = KEY_GROUPS.find((g) => g.group === "Edit view")!;
    expect(edit.items).toContainEqual({ keys: "Shift+C", words: "Crop for me: finds a print on a desk, carpet or scanner, or suggests a crop (Edit view)" });
    expect(edit.items.map((i) => i.keys)).toEqual(expect.arrayContaining(["Arrow keys, Shift+arrow", "Ctrl+wheel, Space+drag"]));
  });
});

describe("The crop box's handles", () => {
  const B = { left: 0.2, top: 0.2, right: 0.6, bottom: 0.5 };
  const pc = (b: { left: number; top: number; right: number; bottom: number }) => [b.left, b.top, b.right, b.bottom].map((n) => Math.round(n * 100));
  it("a side moves only that side; inside the box moves the whole box", () => {
    expect(pc(dragBox(B, "r", { x: 0.6, y: 0.3 }, { x: 0.8, y: 0.9 }, null))).toEqual([20, 20, 80, 50]);
    expect(pc(dragBox(B, "t", { x: 0.4, y: 0.2 }, { x: 0.1, y: 0.1 }, null))).toEqual([20, 10, 60, 50]);
    expect(pc(dragBox(B, "move", { x: 0.4, y: 0.3 }, { x: 0.5, y: 0.4 }, null))).toEqual([30, 30, 70, 60]);
  });

  it("a side keeps a fixed shape, growing the other way about the middle", () => {
    // ratio 4 / 3 in fractions: the box 0.4 wide, 0.3 tall
    const out = dragBox(B, "r", { x: 0.6, y: 0.35 }, { x: 0.68, y: 0.35 }, 4 / 3);
    expect(out.left).toBeCloseTo(0.2);
    expect(out.right).toBeCloseTo(0.68);
    expect((out.top + out.bottom) / 2).toBeCloseTo(0.35); // the middle stays
    expect((out.right - out.left) / (out.bottom - out.top)).toBeCloseTo(4 / 3);
    // no room to grow taller than the picture: the side stops where the shape still fits
    const big = dragBox(B, "b", { x: 0.4, y: 0.5 }, { x: 0.4, y: 1 }, 4 / 3);
    expect(big.top).toBeGreaterThanOrEqual(0);
    expect(big.bottom).toBeLessThanOrEqual(1);
    expect((big.right - big.left) / (big.bottom - big.top)).toBeCloseTo(4 / 3);
  });

  it("an arrow nudge moves the chosen corner or side only across itself", () => {
    expect(pc(nudgeBox(B, "l", 0.01, 0.05, null))).toEqual([21, 20, 60, 50]);
    expect(pc(nudgeBox(B, "br", -0.1, 0.1, null))).toEqual([20, 20, 50, 60]);
  });

  it("centres the loupe on the pointer, and near an edge shifts it just enough to stay whole", () => {
    expect(loupePlace({ x: 500, y: 400 }, { w: 1000, h: 800 }, 180)).toEqual({ left: 410, top: 310, place: "pointer" });
    expect(loupePlace({ x: 300, y: 650 }, { w: 1000, h: 800 }, 180)).toEqual({ left: 210, top: 560, place: "pointer" });
    // top left corner of the stage: pushed right and down only as far as needed
    expect(loupePlace({ x: 20, y: 30 }, { w: 1000, h: 800 }, 180)).toEqual({ left: 0, top: 0, place: "shifted" });
    expect(loupePlace({ x: 120, y: 30 }, { w: 1000, h: 800 }, 180)).toEqual({ left: 30, top: 0, place: "shifted" });
    // bottom right: pulled back in
    expect(loupePlace({ x: 990, y: 790 }, { w: 1000, h: 800 }, 180)).toEqual({ left: 820, top: 620, place: "shifted" });
    // a stage smaller than the loupe: its top left
    expect(loupePlace({ x: 50, y: 50 }, { w: 100, h: 100 }, 180)).toEqual({ left: 0, top: 0, place: "shifted" });
  });
});

describe("Cropping by hand in the edit view", () => {
  const rect = (w: number, h: number) => () => ({ left: 0, top: 0, width: w, height: h, right: w, bottom: h, x: 0, y: 0, toJSON: () => ({}) });
  async function openCrop() {
    editsEngine();
    if (typeof window.PointerEvent === "undefined") vi.stubGlobal("PointerEvent", class extends MouseEvent {});
    const view = await openEdit();
    key("c");
    await waitFor(() => expect(view.querySelector(".ed-crop")).not.toBeNull());
    const frame = view.querySelector(".ed-frame") as HTMLElement;
    frame.getBoundingClientRect = rect(100, 100);
    (view.querySelector(".ed-stage") as HTMLElement).getBoundingClientRect = rect(1000, 800);
    return { view, frame };
  }
  const handle = (view: HTMLElement, name: RegExp) => within(view).getByRole("button", { name });

  it("a side drag changes only that edge, an inside drag moves the box", async () => {
    const { view, frame } = await openCrop();
    fireEvent.pointerDown(handle(view, /^Right side/), { clientX: 100, clientY: 50 });
    fireEvent.pointerMove(frame, { clientX: 70, clientY: 20 });
    fireEvent.pointerUp(frame);
    expect(cropBox(view)).toEqual([0, 0, 70, 100]);
    fireEvent.pointerDown(handle(view, /^Top side/), { clientX: 30, clientY: 0 });
    fireEvent.pointerMove(frame, { clientX: 90, clientY: 25 });
    fireEvent.pointerUp(frame);
    expect(cropBox(view)).toEqual([0, 25, 70, 75]);
    fireEvent.pointerDown(view.querySelector(".ed-crop")!, { clientX: 30, clientY: 50 });
    fireEvent.pointerMove(frame, { clientX: 40, clientY: 45 });
    fireEvent.pointerUp(frame);
    expect(cropBox(view)).toEqual([10, 20, 70, 75]);
  });

  it("a side drag keeps a fixed shape", async () => {
    const { view, frame } = await openCrop();
    fireEvent.click(within(view).getByRole("button", { name: "Square" }));
    const [l0, t0, w0, h0] = cropBox(view);
    expect(w0 / h0).toBeCloseTo(3 / 4, 1); // square on a 4 : 3 picture
    fireEvent.pointerDown(handle(view, /^Left side/), { clientX: l0, clientY: 50 });
    fireEvent.pointerMove(frame, { clientX: l0 + 15, clientY: 10 });
    fireEvent.pointerUp(frame);
    const [l, t, w, h] = cropBox(view);
    expect(l).toBe(l0 + 15);
    expect(l + w).toBe(l0 + w0); // the right side stays
    expect(w / h).toBeCloseTo(w0 / h0, 1);
    expect(Math.abs(t + h / 2 - (t0 + h0 / 2))).toBeLessThanOrEqual(1); // about the middle
  });

  it("shows the loupe centred on the pointer while a corner is dragged, and hides it on release", async () => {
    const { view, frame } = await openCrop();
    expect(view.querySelector(".ed-loupe")).toBeNull();
    fireEvent.pointerDown(handle(view, /^Top left corner/), { clientX: 0, clientY: 0 });
    fireEvent.pointerMove(frame, { clientX: 20, clientY: 10 });
    let loupe = view.querySelector<HTMLElement>(".ed-loupe")!;
    expect(loupe).not.toBeNull();
    // the pointer is at the stage's top left: the loupe as near as it can be, whole
    expect(loupe.dataset.place).toBe("shifted");
    expect([loupe.style.left, loupe.style.top]).toEqual(["0px", "0px"]);
    expect(getComputedStyle(loupe).pointerEvents).toBe("none");
    fireEvent.pointerMove(frame, { clientX: 400, clientY: 300 });
    loupe = view.querySelector<HTMLElement>(".ed-loupe")!;
    expect(loupe.dataset.place).toBe("pointer");
    expect([loupe.style.left, loupe.style.top]).toEqual(["310px", "210px"]); // centred on (400, 300)
    // its cross is the point under the pointer: the magnified picture puts that point at the middle
    const world = loupe.querySelector<HTMLElement>(".ed-loupe-world")!;
    expect([parseFloat(world.style.left), parseFloat(world.style.top)]).toEqual([90 - 1 * 350, 90 - 1 * 350]);
    fireEvent.pointerMove(frame, { clientX: 20, clientY: 10 });
    expect(loupe.querySelector(".ed-loupe-crop")).not.toBeNull();
    expect(loupe.querySelectorAll(".ed-loupe-cross")).toHaveLength(2);
    // the loupe's sharp picture is asked for at a size preview_edit draws ("full" was refused with a 400)
    await waitFor(() => expect(previews().some((p) => p.params.size === "screen")).toBe(true));
    expect(previews().every((p) => ["screen", "large", "medium"].includes(String(p.params.size)))).toBe(true);
    fireEvent.pointerUp(frame);
    expect(view.querySelector(".ed-loupe")).toBeNull();
    expect(cropBox(view)).toEqual([20, 10, 80, 90]);
  });

  it("the arrow keys nudge the corner or side grabbed last, by 1 screen dot or 10 with Shift", async () => {
    const { view, frame } = await openCrop();
    fireEvent.pointerDown(handle(view, /^Bottom side/), { clientX: 50, clientY: 100 });
    fireEvent.pointerUp(frame);
    key("ArrowUp");
    expect(cropBox(view)).toEqual([0, 0, 100, 99]);
    key("ArrowUp", { shiftKey: true });
    expect(cropBox(view)).toEqual([0, 0, 100, 89]);
    key("ArrowLeft"); // a bottom side does not move sideways, and the photo stays the same
    expect(cropBox(view)).toEqual([0, 0, 100, 89]);
    expect(within(view).getByText("1 of 1")).toBeInTheDocument();
    act(() => handle(view, /^Right side/).focus()); // a handle chosen from the keyboard
    key("ArrowLeft", { shiftKey: true });
    expect(cropBox(view)).toEqual([0, 0, 90, 89]);
  });

  it("crops at any zoom: Zoom in, Ctrl+wheel, and the handles still work", async () => {
    const { view, frame } = await openCrop();
    fireEvent.click(within(view).getByRole("button", { name: "Zoom in" }));
    expect(within(view).getByText("150%")).toBeInTheDocument();
    const fit = view.querySelector(".ed-fit") as HTMLElement;
    fit.dispatchEvent(new WheelEvent("wheel", { deltaY: -100, ctrlKey: true, bubbles: true, cancelable: true }));
    expect(await within(view).findByText("200%")).toBeInTheDocument();
    expect(view.querySelector(".ed-crop")).not.toBeNull();
    // the frame is now twice as large on screen: the pointer works in its own size
    frame.getBoundingClientRect = rect(200, 200);
    fireEvent.pointerDown(handle(view, /^Bottom right corner/), { clientX: 200, clientY: 200 });
    fireEvent.pointerMove(frame, { clientX: 150, clientY: 100 });
    fireEvent.pointerUp(frame);
    expect(cropBox(view)).toEqual([0, 0, 75, 50]);
    // Space held: a drag moves the zoomed photo, not the box
    act(() => {
      window.dispatchEvent(new KeyboardEvent("keydown", { key: " ", bubbles: true }));
    });
    fireEvent.pointerDown(handle(view, /^Bottom right corner/), { clientX: 150, clientY: 100 });
    fireEvent.pointerMove(frame, { clientX: 100, clientY: 50 });
    fireEvent.pointerUp(frame);
    expect(cropBox(view)).toEqual([0, 0, 75, 50]);
    act(() => {
      window.dispatchEvent(new KeyboardEvent("keyup", { key: " ", bubbles: true }));
    });
    key("Enter");
    await waitFor(() => expect(engine.callsTo("edits/add_edit")).toHaveLength(1));
    expect(engine.callsTo("edits/add_edit")[0]).toEqual({ photo_ids: [1], edit: { kind: "crop", params: { shape: "free", orientation: "wide", left: 0, top: 0, right: 0.75, bottom: 0.5 } } });
  });

  /** The stage's scroll position, which jsdom does not keep by itself. */
  function scrollable(fit: HTMLElement) {
    const at = { left: 300, top: 200 };
    Object.defineProperty(fit, "scrollLeft", { configurable: true, get: () => at.left, set: (v: number) => (at.left = v) });
    Object.defineProperty(fit, "scrollTop", { configurable: true, get: () => at.top, set: (v: number) => (at.top = v) });
    return at;
  }
  const space = (type: "keydown" | "keyup", extra: KeyboardEventInit = {}) => {
    const e = new KeyboardEvent(type, { key: " ", bubbles: true, cancelable: true, ...extra });
    act(() => {
      window.dispatchEvent(e);
    });
    return e;
  };

  it("Space + drag moves the zoomed photo with a grab hand, over the box too, and Space does nothing else", async () => {
    const { view, frame } = await openCrop();
    fireEvent.click(within(view).getByRole("button", { name: "Zoom in" }));
    const fit = view.querySelector(".ed-fit") as HTMLElement;
    const at = scrollable(fit);
    const down = space("keydown");
    expect(down.defaultPrevented).toBe(true);
    expect(frame.className).toContain("spacing");
    expect(fit.className).toContain("grab");
    space("keydown", { repeat: true }); // the key's own repeat changes nothing
    fireEvent.pointerDown(handle(view, /^Top left corner/), { clientX: 10, clientY: 10, button: 0 });
    expect(fit.className).toContain("moving");
    fireEvent.pointerMove(fit, { clientX: 60, clientY: 40 });
    expect(at).toEqual({ left: 250, top: 170 });
    fireEvent.pointerUp(fit);
    expect(fit.className).not.toContain("moving");
    expect(cropBox(view)).toEqual([0, 0, 100, 100]); // the box stayed
    expect(view.querySelector(".ed-loupe")).toBeNull();
    // a focused button is not pressed by Space's key-up
    const up = space("keyup");
    expect(up.defaultPrevented).toBe(true);
    expect(frame.className).not.toContain("spacing");
    expect(within(view).getByText("1 of 1")).toBeInTheDocument();
    // from a slider just used (the turn's Angle, say), Space still means "hold to move the photo"; typed text keeps it
    for (const [type, moves] of [["range", true], ["text", false]] as const) {
      const field = document.createElement("input");
      field.type = type;
      view.querySelector(".ed-panel")!.appendChild(field);
      act(() => field.focus());
      const e = new KeyboardEvent("keydown", { key: " ", bubbles: true, cancelable: true });
      act(() => {
        field.dispatchEvent(e);
      });
      expect(e.defaultPrevented).toBe(moves);
      expect(frame.className.includes("spacing")).toBe(moves);
      space("keyup");
      field.remove();
    }
  });

  it("the middle button, and a plain drag outside the box, move a zoomed photo; a drag on the box still crops", async () => {
    const { view, frame } = await openCrop();
    fireEvent.click(within(view).getByRole("button", { name: "Zoom in" }));
    const fit = view.querySelector(".ed-fit") as HTMLElement;
    const at = scrollable(fit);
    // the middle button on a corner: the photo moves, the corner does not
    fireEvent.pointerDown(handle(view, /^Bottom right corner/), { clientX: 100, clientY: 100, button: 1 });
    fireEvent.pointerMove(fit, { clientX: 80, clientY: 90 });
    fireEvent.pointerUp(fit);
    expect(at).toEqual({ left: 320, top: 210 });
    expect(cropBox(view)).toEqual([0, 0, 100, 100]);
    // a smaller box, then a plain drag on the picture outside it
    fireEvent.pointerDown(handle(view, /^Bottom right corner/), { clientX: 100, clientY: 100, button: 0 });
    fireEvent.pointerMove(frame, { clientX: 50, clientY: 50 });
    fireEvent.pointerUp(frame);
    expect(cropBox(view)).toEqual([0, 0, 50, 50]);
    fireEvent.pointerDown(frame.querySelector("img")!, { clientX: 90, clientY: 90, button: 0 });
    fireEvent.pointerMove(fit, { clientX: 70, clientY: 95 });
    fireEvent.pointerUp(fit);
    expect(at).toEqual({ left: 340, top: 205 });
    expect(cropBox(view)).toEqual([0, 0, 50, 50]);
    // inside the box a plain drag still moves the box, not the photo
    fireEvent.pointerDown(view.querySelector(".ed-crop")!, { clientX: 20, clientY: 20, button: 0 });
    fireEvent.pointerMove(frame, { clientX: 30, clientY: 30 });
    fireEvent.pointerUp(frame);
    expect(cropBox(view)).toEqual([10, 10, 50, 50]);
    expect(at).toEqual({ left: 340, top: 205 });
  });

  it("at Fit there is nothing to move: Space, Space + drag and the middle button say to zoom in first", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      const { view, frame } = await openCrop();
      const fit = view.querySelector(".ed-fit") as HTMLElement;
      const at = scrollable(fit);
      const hint = "Zoom in first (Ctrl+scroll) to move around";
      space("keydown");
      expect(within(view).getByText(hint)).toBeInTheDocument();
      expect(frame.className).toContain("spacing"); // the grab hand still shows
      act(() => {
        vi.advanceTimersByTime(3000);
      });
      expect(within(view).queryByText(hint)).toBeNull();
      fireEvent.pointerDown(handle(view, /^Top left corner/), { clientX: 0, clientY: 0, button: 0 });
      fireEvent.pointerMove(fit, { clientX: 30, clientY: 30 });
      fireEvent.pointerUp(fit);
      expect(within(view).getByText(hint)).toBeInTheDocument();
      expect(cropBox(view)).toEqual([0, 0, 100, 100]);
      space("keyup");
      act(() => {
        vi.advanceTimersByTime(3000);
      });
      fireEvent.pointerDown(frame, { clientX: 50, clientY: 50, button: 1 });
      expect(within(view).getByText(hint)).toBeInTheDocument();
      expect(at).toEqual({ left: 300, top: 200 });
      // a plain drag outside the box at Fit is no request to move: no hint
      act(() => {
        vi.advanceTimersByTime(3000);
      });
      fireEvent.pointerDown(frame.querySelector("img")!, { clientX: 50, clientY: 50, button: 0 });
      expect(within(view).queryByText(hint)).toBeNull();
    } finally {
      vi.useRealTimers();
    }
  });
});
