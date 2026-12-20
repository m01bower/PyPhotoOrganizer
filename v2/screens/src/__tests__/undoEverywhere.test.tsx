/** Every way of changing a photo adds its own Undo step, so Ctrl+Z never takes back something older (walkthrough F3, F5). */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { App } from "../App";
import { EditSession } from "../edit/editUndo";
import { changesSettled, inTurn, startChange } from "../state/pending";
import { fakeEngine, type FakeEngine } from "../test/fakeEngine";

let engine: FakeEngine;
let steps: Map<number, number>;
beforeEach(() => {
  engine = fakeEngine(9);
  steps = new Map();
  const bump = (ids: number[], by: number) => ids.forEach((id) => steps.set(id, (steps.get(id) ?? 0) + by));
  engine.on("edits/update_orientation", (p) => {
    bump(p.photo_ids as number[], 1);
    return { changed: (p.photo_ids as number[]).length, failed: [] };
  });
  engine.on("edits/undo_edit", (p) => {
    bump([p.photo_id as number], -1);
    return { changed: 1, failed: [] };
  });
  engine.on("edits/restore_edit", (p) => {
    bump([p.photo_id as number], 1);
    return { changed: 1, failed: [] };
  });
  engine.on("edits/get_edits", (p) => {
    const n = steps.get(p.photo_id as number) ?? 0;
    return { photo_id: p.photo_id, edits: [], quarter_turns: n % 4, can_undo: n > 0, can_redo: false, undo_steps: n, iphone: null };
  });
});
afterEach(() => engine.restore());

const key = (k: string, extra: object = {}) => act(() => void fireEvent.keyDown(document.activeElement ?? document.body, { key: k, bubbles: true, ...extra }));
const undo = () => key("z", { ctrlKey: true });

async function starred() {
  render(<App />);
  const cell = await screen.findByRole("gridcell", { name: /IMG_1001/ });
  fireEvent.click(cell);
  key("5");
  await waitFor(() => expect(engine.callsTo("ratings/set_rating")).toHaveLength(1));
  return cell;
}

describe("Ctrl+Z takes back the newest change, whichever way it was made", () => {
  it("R, then Ctrl+Z at once, turns the photo back and leaves the stars", async () => {
    await starred();
    key("r");
    undo(); // before the engine has answered the turn
    await waitFor(() => expect(engine.callsTo("edits/undo_edit")).toEqual([{ photo_id: 1 }]));
    expect(engine.callsTo("ratings/undo_last_apply")).toHaveLength(0);
    expect(steps.get(1)).toBe(0);
    undo();
    await waitFor(() => expect(engine.callsTo("ratings/undo_last_apply")).toHaveLength(1));
  });

  it("Rotate in the right-click menu has its step too; Ctrl+Z while that menu is open does nothing", async () => {
    const cell = await starred();
    fireEvent.contextMenu(cell);
    const menu = await screen.findByRole("menu");
    undo();
    await act(() => changesSettled().then(() => undefined));
    expect(engine.callsTo("ratings/undo_last_apply")).toHaveLength(0);
    fireEvent.click(within(menu).getByRole("button", { name: /Rotate/ }));
    await screen.findByText(/a quarter to the right/);
    undo();
    await waitFor(() => expect(engine.callsTo("edits/undo_edit")).toHaveLength(1));
    expect(engine.callsTo("ratings/undo_last_apply")).toHaveLength(0);
  });

  it("a turn changed again since, elsewhere, is refused, and nothing is taken back", async () => {
    await starred();
    key("r");
    await screen.findByText(/a quarter to the right/);
    steps.set(1, 2); // another window
    undo();
    expect(await screen.findByText(/changed again since/)).toBeInTheDocument();
    expect(engine.callsTo("edits/undo_edit")).toHaveLength(0);
  });
});

describe("the changes of one visit to the Edit window are one step", () => {
  it("takes back only the visit's own steps, and nothing when nothing changed", async () => {
    steps.set(1, 3);
    const visit = new EditSession();
    visit.note(1, 3);
    expect(await visit.undo()).toBeNull();
    steps.set(1, 5);
    visit.changed.add(1);
    const back = await visit.undo();
    await back!.run();
    expect(steps.get(1)).toBe(3);
  });
});

describe("changes being saved", () => {
  it("run in the order asked, and settled waits for all of them", async () => {
    const done: number[] = [];
    void inTurn(() => new Promise<void>((r) => setTimeout(() => (done.push(1), r()), 20)));
    void inTurn(async () => void done.push(2));
    expect(await changesSettled()).toBe(true);
    expect(done).toEqual([1, 2]);
    const end = startChange();
    expect(await changesSettled(10)).toBe(false);
    end();
  });
});
