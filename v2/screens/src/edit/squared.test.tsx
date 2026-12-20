/**
 * "Finds the print and squares it" in the edit view (CC-049): the print's own corners drawn over the
 * photo with no straighten, each dragged freely with the loupe centred on the pointer, saved as one
 * perspective crop (one call, one Undo step), listed in What you changed, and opened again by Crop.
 */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import type { CropSuggestion, Edit, EditList } from "../api/types";
import { fakeEngine, type FakeEngine } from "../test/fakeEngine";
import { dragQuad, nudgeQuad, quadBounds, quadOk } from "./cropBox";
import { changeWords, turnCrop } from "./engine";
import { outlineOnPicture, pictureToPhoto } from "./cropForMe";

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
  if (typeof window.PointerEvent === "undefined") vi.stubGlobal("PointerEvent", class extends MouseEvent {});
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

/** An engine keeping one photo's instructions; a crop with corners goes first and the straighten goes, as the real one does. */
function editsEngine(start: Omit<Edit, "position">[] = [], quarterTurns = 0) {
  let edits: Edit[] = start.map((e, i) => ({ ...e, position: i + 1 }));
  let next = 100;
  const listOf = (id: number): EditList => ({ photo_id: id, edits: edits.map((e, i) => ({ ...e, position: i + 1 })), quarter_turns: quarterTurns, can_undo: true, can_redo: false, undo_steps: 0, iphone: null });
  const squaredFirst = (e: Edit) => [e, ...edits.filter((x) => x.kind !== "crop" && x.kind !== "straighten")];
  engine.on("edits/get_edits", (p) => listOf(p.photo_id as number));
  engine.on("edits/add_edit", (p) => {
    const e = p.edit as { kind: Edit["kind"]; params: Record<string, unknown> };
    const made: Edit = { edit_id: next++, from_iphone: false, kind: e.kind, name: e.kind, position: 0, params: e.params };
    edits = e.params.corners ? squaredFirst(made) : [...edits, made];
    return { changed: 1, failed: [] };
  });
  engine.on("edits/update_edit", (p) => {
    const old = edits.find((e) => e.edit_id === p.edit_id)!;
    const made = { ...old, params: p.params as Record<string, unknown> };
    edits = made.params.corners ? squaredFirst(made) : edits.map((e) => (e.edit_id === p.edit_id ? made : e));
    return listOf(p.photo_id as number);
  });
  return { edits: () => edits.map((e) => ({ kind: e.kind, params: e.params })) };
}

const CORNERS = [[0.2, 0.15], [0.85, 0.1], [0.9, 0.85], [0.1, 0.8]];
const SQUARES: CropSuggestion = {
  kind: "border",
  crop: { shape: "free", orientation: "wide", left: 0.1, top: 0.1, right: 0.9, bottom: 0.85, corners: CORNERS },
  angle: 0,
  reason: "Finds the print and squares it",
  print_corners: CORNERS,
};
const rect = (w: number, h: number) => () => ({ left: 0, top: 0, width: w, height: h, right: w, bottom: h, x: 0, y: 0, toJSON: () => ({}) });

async function openEdit() {
  render(<App />);
  await screen.findByRole("gridcell", { name: /IMG_1001/ });
  fireEvent.click(screen.getByRole("gridcell", { name: /IMG_1001/ }));
  key("e");
  const view = await screen.findByRole("dialog", { name: "Edit view" });
  await within(view).findByRole("img", { name: /edited/ });
  return view;
}
function sized(view: HTMLElement) {
  const frame = view.querySelector(".ed-frame") as HTMLElement;
  frame.getBoundingClientRect = rect(100, 100);
  (view.querySelector(".ed-stage") as HTMLElement).getBoundingClientRect = rect(1000, 800);
  return frame;
}
const dots = (view: HTMLElement) =>
  [...view.querySelectorAll<HTMLElement>(".ed-quad-corner")].map((d) => [Math.round(parseFloat(d.style.left)), Math.round(parseFloat(d.style.top))]);
const outlinePoints = (view: HTMLElement) =>
  within(view).getByRole("img", { name: "The print found" }).querySelector("polygon.line")!.getAttribute("points")!.split(" ").map((p) => p.split(",").map((n) => Math.round(Number(n))));
const previews = () => pictures.filter((p) => p.fn === "edits/preview_edit");
const changes = () => engine.calls.filter((c) => /^edits\/(add|update|remove)_edit$/.test(c.fn));

describe("A print's corners, dragged one by one", () => {
  it("a corner goes exactly where the pointer is; the others stay; no shape is kept", () => {
    const moved = dragQuad(CORNERS, "q2", { x: 0.97, y: 0.6 });
    expect(moved).toEqual([[0.2, 0.15], [0.85, 0.1], [0.97, 0.6], [0.1, 0.8]]);
    expect(dragQuad(CORNERS, "q0", { x: -0.3, y: 0.05 })[0]).toEqual([0, 0.05]); // kept on the picture
    expect(nudgeQuad(CORNERS, "q1", 0.01, -0.02)[1]).toEqual([0.86, 0.08]);
  });

  it("a move that would fold the outline over is not made", () => {
    expect(quadOk(CORNERS)).toBe(true);
    expect(dragQuad(CORNERS, "q0", { x: 0.95, y: 0.95 })).toBe(CORNERS); // past the opposite corner
    expect(quadOk([[0.1, 0.1], [0.1, 0.9], [0.9, 0.9], [0.9, 0.1]])).toBe(false); // anticlockwise
    expect(quadBounds(CORNERS)).toEqual({ left: 0.1, top: 0.1, right: 0.9, bottom: 0.85 });
  });

  it("turns with the photo, the corner now at the top left first, as the engine turns it", () => {
    const turned = turnCrop({ ...SQUARES.crop, corners: CORNERS }, 1);
    expect(turned.corners!.map(([x, y]) => [+x.toFixed(4), +y.toFixed(4)])).toEqual([[0.2, 0.1], [0.85, 0.2], [0.9, 0.85], [0.15, 0.9]]);
    // turned back: the corners as they were; a straight box gets none
    expect(turnCrop(turned, 3).corners!.map(([x, y]) => [+x.toFixed(4), +y.toFixed(4)])).toEqual(CORNERS);
    const { corners: _c, ...box } = SQUARES.crop;
    expect("corners" in turnCrop(box, 1)).toBe(false);
  });

  it("is listed in What you changed as squared", () => {
    const e: Edit = { edit_id: 1, from_iphone: false, kind: "crop", name: "Crop squared", position: 1, params: SQUARES.crop as unknown as Record<string, unknown> };
    expect(changeWords(e)).toEqual({ label: "Squared", detail: "Print found, perspective fixed" });
  });
});

describe("Finds the print and squares it, in the edit view", () => {
  it("draws the real corners on the photo, drags one freely with the loupe on the pointer, and saves one perspective crop", async () => {
    const eng = editsEngine([{ edit_id: 2, from_iphone: false, kind: "brightness", name: "Brightness", params: { amount: 10 } }]);
    engine.on("edits/find_crop_suggestions", () => ({ photo_id: 1, angle: 3, suggestions: [SQUARES], notes: [] }));
    const view = await openEdit();
    key("C", { shiftKey: true });
    expect(await within(view).findByRole("button", { name: "Finds the print and squares it" })).toHaveAttribute("aria-pressed", "true");
    // the picture under the corners: the photo with every change but its crop
    await waitFor(() => expect(previews().at(-1)!.params.edits).toEqual([{ kind: "brightness", params: { amount: 10 } }]));
    // the real quad, not a box: four corner handles where the print's corners are, and its outline
    expect(dots(view)).toEqual([[20, 15], [85, 10], [90, 85], [10, 80]]);
    expect(outlinePoints(view)).toEqual([[20, 15], [85, 10], [90, 85], [10, 80]]);
    expect(view.querySelector(".ed-crop:not(.ed-quad)")).toBeNull();
    expect(within(view).getAllByRole("button", { name: /^The print's .* corner: drag it/ })).toHaveLength(4);
    expect(within(view).getByText(/Drag any corner of the print on its own/)).toBeInTheDocument();

    const frame = sized(view);
    fireEvent.pointerDown(within(view).getByRole("button", { name: /^The print's bottom right corner/ }), { clientX: 90, clientY: 85 });
    fireEvent.pointerMove(frame, { clientX: 400, clientY: 300 });
    const loupe = view.querySelector<HTMLElement>(".ed-loupe")!;
    expect(loupe.dataset.place).toBe("pointer");
    expect([loupe.style.left, loupe.style.top]).toEqual(["310px", "210px"]); // centred on (400, 300)
    expect(loupe.querySelector(".ed-loupe-crop")).toBeNull(); // the quad, not a box, in the loupe
    fireEvent.pointerMove(frame, { clientX: 97, clientY: 60 });
    fireEvent.pointerUp(frame);
    expect(view.querySelector(".ed-loupe")).toBeNull();
    expect(within(view).getByText(/You moved a corner/)).toBeInTheDocument();
    // that corner went exactly to the pointer, on its own; the others stayed
    expect(dots(view)).toEqual([[20, 15], [85, 10], [97, 60], [10, 80]]);
    expect(outlinePoints(view)).toEqual([[20, 15], [85, 10], [97, 60], [10, 80]]);
    // the arrow keys move the corner grabbed last
    key("ArrowLeft", { shiftKey: true });
    expect(dots(view)).toEqual([[20, 15], [85, 10], [87, 60], [10, 80]]);

    key("Enter");
    await waitFor(() => expect(changes()).toHaveLength(1)); // one call: one Undo step
    expect(changes()[0]).toEqual({
      fn: "edits/add_edit",
      params: { photo_ids: [1], edit: { kind: "crop", params: { shape: "free", orientation: "wide", corners: [[0.2, 0.15], [0.85, 0.1], [0.87, 0.6], [0.1, 0.8]] } } },
    });
    await waitFor(() => expect(eng.edits().map((e) => e.kind)).toEqual(["crop", "brightness"]));
    await waitFor(() => expect(view.querySelector(".ed-quad")).toBeNull());
    expect(await within(view).findByText("Squared")).toBeInTheDocument();
    expect(within(view).getByText("Print found, perspective fixed")).toBeInTheDocument();
  });

  it("Crop opens a squared photo on its corners, and saving them again changes that crop", async () => {
    editsEngine([{ edit_id: 7, from_iphone: false, kind: "crop", name: "Crop squared", params: SQUARES.crop as unknown as Record<string, unknown> }]);
    const view = await openEdit();
    key("c");
    await waitFor(() => expect(dots(view)).toEqual([[20, 15], [85, 10], [90, 85], [10, 80]]));
    await waitFor(() => expect(previews().at(-1)!.params.edits).toEqual([]));
    const frame = sized(view);
    fireEvent.pointerDown(within(view).getByRole("button", { name: /^The print's top left corner/ }), { clientX: 20, clientY: 15 });
    fireEvent.pointerMove(frame, { clientX: 25, clientY: 20 });
    fireEvent.pointerUp(frame);
    key("Enter");
    await waitFor(() => expect(changes()).toHaveLength(1));
    expect(changes()[0].fn).toBe("edits/update_edit");
    expect((changes()[0].params as { params: { corners: number[][] } }).params.corners[0]).toEqual([0.25, 0.2]);
  });

  it("choosing a shape turns the corners back into a straight box", async () => {
    editsEngine();
    engine.on("edits/find_crop_suggestions", (p) => ({ photo_id: 1, angle: 0, suggestions: p.shape ? [] : [SQUARES], notes: [] }));
    const view = await openEdit();
    key("C", { shiftKey: true });
    await waitFor(() => expect(dots(view)).toHaveLength(4));
    fireEvent.click(within(view).getByRole("button", { name: "Square" }));
    await waitFor(() => expect(view.querySelector(".ed-quad")).toBeNull());
    expect(view.querySelector(".ed-crop")).not.toBeNull();
  });
});

describe("A straightened photo stays straight in the crop tool", () => {
  const ANGLE = 3;
  const RATIO = 4 / 3; // the crop tool picture's shape until it has loaded (EditView's first size)
  const seen = (c: number[][]) => outlineOnPicture(c, ANGLE, RATIO).map((p) => [Math.round(p.x * 100), Math.round(p.y * 100)]);

  it("the print's corners map onto the straightened picture and back, exactly", () => {
    const shown = outlineOnPicture(CORNERS, ANGLE, RATIO);
    const back = shown.map((p) => pictureToPhoto(p, ANGLE, RATIO));
    back.forEach((p, i) => {
      expect(p.x).toBeCloseTo(CORNERS[i][0], 9);
      expect(p.y).toBeCloseTo(CORNERS[i][1], 9);
    });
    expect(pictureToPhoto({ x: 0.3, y: 0.4 }, null, RATIO)).toEqual({ x: 0.3, y: 0.4 });
  });

  it("Crop for me on a turned, straightened photo shows it straightened with its other changes, the corners on that picture; Crop saves the same corners as before", async () => {
    const eng = editsEngine(
      [
        { edit_id: 1, from_iphone: false, kind: "straighten", name: "Straighten", params: { angle: ANGLE } },
        { edit_id: 2, from_iphone: false, kind: "quick_fix", name: "Quick Fix", params: {} },
        { edit_id: 3, from_iphone: false, kind: "brightness", name: "Brightness", params: { amount: 10 } },
      ],
      1,
    );
    engine.on("edits/find_crop_suggestions", () => ({ photo_id: 1, angle: ANGLE, suggestions: [SQUARES], notes: [] }));
    const view = await openEdit();
    key("C", { shiftKey: true });
    await waitFor(() => expect(dots(view)).toHaveLength(4));
    // the turn is the engine's (quarter turns, drawn upright); the straighten and every other change are asked for
    await waitFor(() =>
      expect(previews().at(-1)!.params.edits).toEqual([
        { kind: "straighten", params: { angle: ANGLE } },
        { kind: "quick_fix", params: {} },
        { kind: "brightness", params: { amount: 10 } },
      ]),
    );
    // never the un-straightened photo while the crop tool is open, not even for a moment
    const straightens = previews().map((p) => (p.params.edits as { kind: string; params: { angle?: number } }[]).find((e) => e.kind === "straighten")?.params.angle);
    expect(straightens.every((a) => a === ANGLE)).toBe(true);
    // the corners are drawn where the print is on the straightened picture
    expect(dots(view)).toEqual(seen(CORNERS));
    expect(outlinePoints(view)).toEqual(seen(CORNERS));
    // Crop untouched: the very corners the engine found, on the photo upright (the result is unchanged)
    key("Enter");
    await waitFor(() => expect(changes()).toHaveLength(1));
    expect(changes()[0]).toEqual({ fn: "edits/add_edit", params: { photo_ids: [1], edit: { kind: "crop", params: { shape: "free", orientation: "wide", corners: CORNERS } } } });
    await waitFor(() => expect(eng.edits().map((e) => e.kind)).toEqual(["crop", "quick_fix", "brightness"]));
  });

  it("a corner dragged on the straightened picture is saved where it is on the photo upright", async () => {
    editsEngine([{ edit_id: 1, from_iphone: false, kind: "straighten", name: "Straighten", params: { angle: ANGLE } }]);
    engine.on("edits/find_crop_suggestions", () => ({ photo_id: 1, angle: ANGLE, suggestions: [SQUARES], notes: [] }));
    const view = await openEdit();
    key("C", { shiftKey: true });
    await waitFor(() => expect(dots(view)).toHaveLength(4));
    const frame = sized(view);
    fireEvent.pointerDown(within(view).getByRole("button", { name: /^The print's bottom right corner/ }), { clientX: 90, clientY: 85 });
    fireEvent.pointerMove(frame, { clientX: 95, clientY: 70 });
    fireEvent.pointerUp(frame);
    expect(dots(view)[2]).toEqual([95, 70]);
    key("Enter");
    await waitFor(() => expect(changes()).toHaveLength(1));
    const saved = (changes()[0].params as { edit: { params: { corners: number[][] } } }).edit.params.corners;
    const want = pictureToPhoto({ x: 0.95, y: 0.7 }, ANGLE, RATIO);
    expect(saved[2][0]).toBeCloseTo(want.x, 3);
    expect(saved[2][1]).toBeCloseTo(want.y, 3);
    expect(saved.filter((_, i) => i !== 2)).toEqual(CORNERS.filter((_, i) => i !== 2));
  });

  it("the crop tool opened by hand on a straightened photo shows the straighten and the other changes", async () => {
    editsEngine([
      { edit_id: 1, from_iphone: false, kind: "straighten", name: "Straighten", params: { angle: ANGLE } },
      { edit_id: 2, from_iphone: false, kind: "quick_fix", name: "Quick Fix", params: {} },
      { edit_id: 3, from_iphone: false, kind: "crop", name: "Crop", params: { shape: "free", orientation: "wide", left: 0.1, top: 0.1, right: 0.9, bottom: 0.9 } },
    ]);
    const view = await openEdit();
    key("c");
    await waitFor(() => expect(view.querySelector(".ed-crop")).not.toBeNull());
    await waitFor(() =>
      expect(previews().at(-1)!.params.edits).toEqual([
        { kind: "straighten", params: { angle: ANGLE } },
        { kind: "quick_fix", params: {} },
      ]),
    );
  });
});
