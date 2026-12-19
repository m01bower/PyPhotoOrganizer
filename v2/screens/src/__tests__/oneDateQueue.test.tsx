/**
 * One definition of a date to check (CC-068), on the screens' side:
 * - waitingLevel is the engine's rule: an archived photo whose review is Pending at level 2 to 5;
 * - a settled photo (accepted at import, its dates agreeing) shows no Accept or Correct prompt;
 * - Accept date on a waiting photo sticks: the panel shows it settled and every count is asked again;
 * - the selection's "dates to check" counts only waiting photos;
 * - Correct date… in the right-click menu sets one date on every chosen photo in one call (one Undo);
 * - a date job finishing in the background (the start-up rescore) has the counts asked again.
 */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import type { PhotoSummary } from "../api/types";
import { waitingLevel } from "../components/PhotoCell";
import { detail, fakeEngine, photo, type FakeEngine } from "../test/fakeEngine";

const page = <T,>(items: T[]) => ({ items, next_cursor: "", total: items.length });

let engine: FakeEngine;
beforeEach(() => {
  localStorage.clear();
  engine = fakeEngine(9);
});
afterEach(() => engine.restore());

const cell = (id: number) => screen.getByRole("gridcell", { name: new RegExp(`IMG_${1000 + id}`) });
const details = () => screen.getByRole("complementary", { name: "Details" });

/** Photo 2 waits at Quick review, photo 3 is a month-only date the operator already accepted (level 2, Approved). */
function library() {
  const state = new Map<number, PhotoSummary>();
  for (let i = 1; i <= 9; i++) state.set(i, photo(i));
  state.set(2, photo(2, { review_status: "Pending", date_level: 2 }));
  state.set(3, photo(3, { review_status: "Approved", date_level: 2, taken: { value: "1957-07", precision: "month", source: "operator" } }));
  engine.on("filters/list_photos", () => page([...state.values()]));
  engine.on("filters/get_photo", (p) => detail(state.get(p.photo_id as number)!));
  engine.on("review/set_taken_date", (p) => {
    for (const id of p.photo_ids as number[]) state.set(id, { ...state.get(id)!, review_status: "Approved", date_level: 1 });
    return { changed: (p.photo_ids as number[]).length, failed: [] };
  });
  engine.on("review/undo_last_decision", () => ({ changed: 1, failed: [] }));
  return state;
}

describe("waitingLevel: the engine's one definition", () => {
  it("is the level only while an archived photo's review is Pending at level 2 to 5", () => {
    expect(waitingLevel(photo(1, { review_status: "Pending", date_level: 2 }))).toBe(2);
    expect(waitingLevel(photo(1, { review_status: "Pending", date_level: 5 }))).toBe(5);
    expect(waitingLevel(photo(1))).toBeNull(); // accepted at import
    expect(waitingLevel(photo(1, { review_status: null, date_level: 2 }))).toBeNull(); // a month the operator gave
    expect(waitingLevel(photo(1, { review_status: "Approved", date_level: 2 }))).toBeNull();
    expect(waitingLevel(photo(1, { review_status: "Pending", date_level: 1 }))).toBeNull(); // a spot-check pick
    expect(waitingLevel(photo(1, { review_status: "Pending", date_level: 3, stage: "queued" }))).toBeNull(); // import approval
  });
});

describe("the details panel's dates", () => {
  it("a settled photo shows no Accept or Correct prompt", async () => {
    library();
    render(<App />);
    fireEvent.click(await screen.findByRole("gridcell", { name: /IMG_1001/ }));
    // settled: the Date section is folded (CC-073); opened, it says so
    const date = await within(details()).findByRole("button", { name: "Date" });
    await waitFor(() => expect(date).toHaveAttribute("aria-expanded", "false"));
    fireEvent.click(date);
    expect(await within(details()).findByText(/Date settled: nothing to check/)).toBeInTheDocument();
    expect(within(details()).queryByRole("button", { name: "Accept date" })).toBeNull();
    expect(within(details()).queryByRole("button", { name: "Correct date" })).toBeNull();
    expect(within(details()).getByRole("button", { name: "Change the date" })).toBeInTheDocument();
  });

  it("Accept date on a waiting photo sticks: settled at once, and the counts are asked again", async () => {
    library();
    render(<App />);
    fireEvent.click(await screen.findByRole("gridcell", { name: /IMG_1002/ }));
    const accept = await within(details()).findByRole("button", { name: "Accept date" });
    const counted = engine.callsTo("filters/list_tree_nodes").length;
    fireEvent.click(accept);
    await waitFor(() => expect(engine.callsTo("review/set_taken_date")).toEqual([{ photo_ids: [2], use_suggestion: true }]));
    // once settled, the Date section folds (CC-073)
    const date = within(details()).getByRole("button", { name: "Date" });
    await waitFor(() => expect(date).toHaveAttribute("aria-expanded", "false"));
    fireEvent.click(date);
    expect(await within(details()).findByText(/Date settled: nothing to check/)).toBeInTheDocument();
    expect(within(details()).queryByRole("button", { name: "Accept date" })).toBeNull();
    await waitFor(() => expect(engine.callsTo("filters/list_tree_nodes").length).toBeGreaterThan(counted));
    expect(await screen.findByText("Date accepted")).toBeInTheDocument();
  });

  it("several selected: only the waiting photos are dates to check", async () => {
    library();
    render(<App />);
    fireEvent.click(await screen.findByRole("gridcell", { name: /IMG_1001/ }));
    fireEvent.click(cell(3), { shiftKey: true });
    expect(await within(details()).findByText("1 date to check")).toBeInTheDocument();
  });
});

describe("Correct date… in the right-click menu", () => {
  it("sets one date on every chosen photo in one call, with Undo", async () => {
    library();
    render(<App />);
    fireEvent.click(await screen.findByRole("gridcell", { name: /IMG_1004/ }));
    fireEvent.click(cell(6), { shiftKey: true });
    fireEvent.contextMenu(cell(5));
    fireEvent.click(await screen.findByRole("button", { name: /^Correct date…/ }));
    const dialog = await screen.findByRole("dialog", { name: "Correct date for 3 photos" });
    fireEvent.change(within(dialog).getByRole("textbox", { name: "Correct date" }), { target: { value: "1987-06-01" } });
    fireEvent.click(within(dialog).getByRole("button", { name: /^Use .* for 3 photos$/ }));
    await waitFor(() => expect(engine.callsTo("review/set_taken_date")).toHaveLength(1));
    expect(engine.callsTo("review/set_taken_date")[0]).toEqual({ photo_ids: [4, 5, 6], date: { value: "1987-06-01", precision: "day" } });
    expect(await screen.findByText(/Date set to .* for 3 photos\./)).toBeInTheDocument();
    expect(screen.queryByRole("dialog", { name: "Correct date for 3 photos" })).toBeNull();
    expect(screen.queryByText(/not built/)).toBeNull();
  });
});

describe("a date job finishing in the background", () => {
  it("has the sidebar's counts asked again", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      let state = "running";
      engine.on("jobs/list_jobs", (p) =>
        page(p.job_type === "rescore" ? [{ job_id: 7, type: "rescore", state, progress_done: 0, progress_total: 10, message: null, result: null, errors: [], created: "", started: null, finished: null }] : []),
      );
      render(<App />);
      await screen.findByRole("gridcell", { name: /IMG_1001/ });
      await waitFor(() => expect(engine.callsTo("jobs/list_jobs").length).toBeGreaterThan(0));
      const counted = engine.callsTo("filters/list_tree_nodes").length;
      state = "succeeded";
      await act(async () => {
        await vi.advanceTimersByTimeAsync(2500);
      });
      await waitFor(() => expect(engine.callsTo("filters/list_tree_nodes").length).toBeGreaterThan(counted));
    } finally {
      vi.useRealTimers();
    }
  });
});
