/**
 * CC-102 (owner 26 Dec 2026): "Stack these" where it was missing. Right-click on two or more photos in the grid,
 * a button in Compare side by side on a selection, and, opened from Look-alikes' ticks, an on-screen ask when
 * leaving without stacking: "Stack these N photos?" Stack / Leave them apart. Two open stacks: the engine's plain
 * refusal is shown.
 */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { NoticeArea, NoticeProvider } from "../state/notices";
import { FakeError, fakeEngine, type FakeEngine } from "../test/fakeEngine";
import { CompareWindow } from "./CompareWindow";

let engine: FakeEngine;
const made = (p: Record<string, unknown>) => ({ group_id: 9, pick_photo_id: 1, status: "open", count: (p.photo_ids as number[]).length, first_taken: null });

beforeEach(() => {
  localStorage.clear();
  engine = fakeEngine(6);
  engine.on("similar/list_similar_groups", () => ({ items: [], next_cursor: "", total: 0 }));
});
afterEach(() => engine.restore());

function key(k: string) {
  act(() => {
    window.dispatchEvent(new KeyboardEvent("keydown", { key: k, bubbles: true }));
  });
}

function compare(extra: { askStack?: boolean; onClose?: () => void; onFinished?: (n: boolean) => void } = {}) {
  render(
    <NoticeProvider>
      <CompareWindow targetId={0} photoIds={[1, 2, 3]} askStack={extra.askStack} onClose={extra.onClose ?? (() => undefined)} onFinished={extra.onFinished ?? (() => undefined)} />
      <NoticeArea />
    </NoticeProvider>,
  );
}

describe("Stack these", () => {
  it("is in the grid's right-click menu for two or more photos, not for one", async () => {
    const stacked = vi.fn(made);
    engine.on("similar/create_similar_stack", stacked);
    render(<App />);
    const cell = (id: number) => screen.getByRole("gridcell", { name: new RegExp(`IMG_${1000 + id}`) });
    fireEvent.click(await screen.findByRole("gridcell", { name: /IMG_1002/ }));
    fireEvent.contextMenu(cell(2));
    expect(screen.queryByRole("button", { name: /^Stack these/ })).toBeNull();
    fireEvent.keyDown(window, { key: "Escape" });
    fireEvent.click(cell(4), { shiftKey: true });
    fireEvent.contextMenu(cell(3));
    fireEvent.click(await screen.findByRole("button", { name: /^Stack these/ }));
    await waitFor(() => expect(stacked).toHaveBeenCalledTimes(1));
    expect(stacked.mock.calls[0][0]).toEqual({ photo_ids: [2, 3, 4] });
    expect(await screen.findByText("Stacked: 3 photos are now in one stack.")).toBeInTheDocument();
  });

  it("says the engine's plain words when the photos are in two open stacks", async () => {
    engine.on("similar/create_similar_stack", () => {
      throw new FakeError(409, "CONFLICT", "These photos are in two different stacks. Open each stack to change it.");
    });
    compare();
    fireEvent.click(await screen.findByRole("button", { name: "Stack these" }));
    expect(await screen.findByText(/These photos are in two different stacks/)).toBeInTheDocument();
  });

  it("Compare side by side on a selection has its own Stack these", async () => {
    const stacked = vi.fn(made);
    engine.on("similar/create_similar_stack", stacked);
    const onClose = vi.fn();
    compare({ onClose });
    fireEvent.click(await screen.findByRole("button", { name: "Stack these" }));
    await waitFor(() => expect(stacked.mock.calls[0]?.[0]).toEqual({ photo_ids: [1, 2, 3] }));
    expect(await screen.findByText("Stacked: 3 photos are now in one stack.")).toBeInTheDocument();
    // not opened from Look-alikes: Back leaves at once, nothing asked
    fireEvent.click(screen.getByRole("button", { name: /Back/ }));
    expect(onClose).toHaveBeenCalled();
    expect(screen.queryByRole("alertdialog", { name: "Stack these photos?" })).toBeNull();
  });

  it("opened from Look-alikes, leaving without stacking asks; Stack stacks them, Leave them apart does not", async () => {
    const stacked = vi.fn(made);
    engine.on("similar/create_similar_stack", stacked);
    const onClose = vi.fn();
    const onFinished = vi.fn();
    compare({ askStack: true, onClose, onFinished });
    await screen.findByRole("region", { name: "Photo A" });
    key("Escape");
    const ask = await screen.findByRole("alertdialog", { name: "Stack these photos?" });
    expect(ask).toHaveTextContent("Stack these 3 photos?");
    expect(onClose).not.toHaveBeenCalled();
    fireEvent.click(within(ask).getByRole("button", { name: /Leave them apart/ }));
    expect(onClose).toHaveBeenCalledTimes(1);
    expect(stacked).not.toHaveBeenCalled();
  });

  it("the ask's Stack stacks the photos and closes; after stacking, leaving asks nothing", async () => {
    const stacked = vi.fn(made);
    engine.on("similar/create_similar_stack", stacked);
    const onFinished = vi.fn();
    compare({ askStack: true, onFinished });
    await screen.findByRole("region", { name: "Photo A" });
    fireEvent.click(screen.getByRole("button", { name: /Back/ }));
    const ask = await screen.findByRole("alertdialog", { name: "Stack these photos?" });
    fireEvent.click(within(ask).getByRole("button", { name: /^Stack/ }));
    await waitFor(() => expect(stacked).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(onFinished).toHaveBeenCalledWith(false));
  });
});
