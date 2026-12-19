import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { MergeView } from "../api/types";
import { PhotoCell } from "../components/PhotoCell";
import { NoticeArea, NoticeProvider } from "../state/notices";
import { fakeEngine, photo, type FakeEngine } from "../test/fakeEngine";
import { CompareWindow } from "./CompareWindow";
import { FindSimilarUtility } from "./FindSimilarUtility";
import { SimilarWindow } from "./SimilarWindow";
import { OPEN_STACK_EVENT, loadStacks, stackStore } from "./stacks";
import { SimilarIssue } from "./SimilarIssue";
import { HOW_ALIKE_STOPS, closenessWords, dateTimeWords, finishWords, labelList, letters, nearestStop, outcome, pathWords, showValue, sizeWords } from "./words";

const page = <T,>(items: T[]) => ({ items, next_cursor: "", total: items.length });

function view(extra: Partial<MergeView> = {}): MergeView {
  const cols = [1, 2, 3].map((id, i) => ({
    source: `photo:${id}`,
    letter: "ABC"[i],
    photo: photo(id),
    width: 4000,
    height: 3000,
    file_bytes: 2_800_000,
    sharpness: id === 2 ? 90 : 40,
    original_folder: "Laptop/Photos/Italy 2019",
  }));
  return {
    kind: "similar_group",
    target_id: 10,
    columns: cols,
    suggestion: "photo:2",
    kept_photo_ids: [],
    to_vault: [],
    rows: [
      { field: "taken", label: "Date taken", values: cols.map((c) => ({ source: c.source, value: "14 June 2019" })), differs: false },
      { field: "caption", label: "Caption", values: cols.map((c, i) => ({ source: c.source, value: i === 2 ? "Last night" : null })), differs: true },
    ],
    filled_in: [],
    still_blank: [],
    differences: [],
    came_from: { kept_folder: "Laptop/Photos/Italy 2019", added_folders: [] },
    other_details: { filled_in: 0, staying: 10, blank_everywhere: 1, not_copied: 4, kept_on_record: 1, fields: [] },
    poorer_picture: null,
    choices_needed: 0,
    can_finish: true,
    ...extra,
  };
}

function key(k: string, ctrlKey = false) {
  act(() => {
    window.dispatchEvent(new KeyboardEvent("keydown", { key: k, ctrlKey, bubbles: true }));
  });
}

let engine: FakeEngine;
beforeEach(() => {
  engine = fakeEngine(3);
});
afterEach(() => {
  engine.restore();
  stackStore.set([]);
});

describe("compare words", () => {
  it("says what finishing does, or what is still needed", () => {
    expect(letters(["A", "B", "C"])).toBe("A, B and C");
    expect(finishWords(null, [], [])).toBe("Choose a photo to keep");
    expect(finishWords(view(), ["B"], ["A", "C"])).toBe("Keep B, move A and C to Trash");
    expect(finishWords(view({ choices_needed: 1 }), ["B"], ["A"])).toBe("Choose 1 detail above to finish");
    expect(finishWords(view(), ["A", "B", "C"], [])).toBe("Keep all 3");
    const col = view().columns[0];
    expect(outcome(col, {})).toBeNull();
    expect(outcome(col, { 2: "keep" })).toBe("trash"); // not kept once another one is
    expect(outcome(col, { 2: "trash" })).toBe("keep"); // kept once another one is marked to delete
    expect(outcome(col, { 1: "keep" })).toBe("keep");
  });

  it("shows each value in plain words, as the boards do", () => {
    expect(dateTimeWords("2019-06-14T20:41:06")).toBe("14 June 2019, 20:41:06");
    expect(showValue("taken", "2019-06-14T10:00:00")).toBe("14 June 2019, 10:00:00");
    expect(showValue("rating", "4")).toBe("4 stars");
    expect(showValue("favourite", null)).toBe("No");
    expect(showValue("favourite", "Favourite")).toBe("Yes");
    expect(showValue("tags", "Trips|Italy, Sunset")).toBe("Italy, Sunset");
    expect(showValue("folder", "Laptop/Photos/Italy 2019")).toBe("Laptop › Photos › Italy 2019");
    expect(showValue("caption", null)).toBeNull();
    expect(pathWords("D:/Cards/2019 Tuscany")).toBe("D: › Cards › 2019 Tuscany");
    expect(sizeWords({ width: 3000, height: 2000, file_bytes: 2_800_000 }, null)).toBe("3000 × 2000, 2.8 MB");
    expect(sizeWords({ width: 160, height: 120, file_bytes: 12_000 }, null)).toBe("160 × 120, 12 KB");
    expect(labelList(["Date taken", "Stars", "Albums", "Camera"])).toBe("Date taken, stars, albums and camera");
  });
});

describe("compare side by side", () => {
  function open(onFinished = vi.fn()) {
    render(
      <NoticeProvider>
        <CompareWindow targetId={10} onClose={() => undefined} onFinished={onFinished} />
        <NoticeArea />
      </NoticeProvider>,
    );
    return onFinished;
  }

  it("shows every photo with its details, marks the sharpest and keeps only it after Finish", async () => {
    engine.on("merge/get_merge_view", () => view());
    engine.on("merge/preview_merge", (p) => view({ kept_photo_ids: p.kept_photo_ids as number[], to_vault: [1, 3] }));
    engine.on("merge/approve_merge", () => ({ merge_id: 7, kept_photo_ids: [2], sent_to_vault: [1, 3], fields_filled: 1, folders_added: 0 }));
    const done = open();
    await screen.findByText("3 photos that are almost the same");
    expect(screen.getByText("Sharpest")).toBeTruthy();
    expect(screen.getAllByText("Blank")).toHaveLength(2);
    expect(screen.queryByRole("button", { name: "Choose a photo to keep" })).toBeNull(); // the board shows no finish button yet
    key("Enter", true); // Ctrl+Enter applies; nothing marked yet, so it explains
    expect(await screen.findByText(/Nothing to apply yet: no photo is marked/)).toBeTruthy();
    expect(engine.callsTo("merge/approve_merge")).toHaveLength(0);
    fireEvent.click(screen.getByRole("button", { name: "Keep only B, the sharpest" }));
    await screen.findByText("You are keeping B");
    expect(engine.callsTo("merge/preview_merge").at(-1)).toMatchObject({ kept_photo_ids: [2] });
    expect(screen.getAllByText("Going to Trash")).toHaveLength(2);
    fireEvent.click(await screen.findByRole("button", { name: "Keep B, move A and C to Trash" }));
    await waitFor(() => expect(done).toHaveBeenCalledWith(true));
    expect(engine.callsTo("merge/approve_merge")[0]).toMatchObject({ kind: "similar_group", target_id: 10, kept_photo_ids: [2], link_as_edit: false });
    act(() => void fireEvent.keyDown(window, { key: "z", ctrlKey: true })); // Ctrl+Z: the app's undo
    // compare keeps Ctrl+Z for its own marks while it is open: the applied change is not taken back by it
    expect(engine.callsTo("merge/undo_merge")).toHaveLength(0);
  });

  it("uses K, O and Ctrl+Enter, and waits for a detail to be chosen", async () => {
    engine.on("merge/get_merge_view", () => view());
    engine.on("merge/preview_merge", (p) => {
      const chosen = (p.choices as Record<string, string>).caption ?? null;
      return view({
        kept_photo_ids: p.kept_photo_ids as number[],
        differences: [{ field: "caption", label: "Caption", options: [{ source: "photo:1", value: "Sea" }, { source: "photo:3", value: "Lagoon" }], chosen }],
        choices_needed: chosen ? 0 : 1,
        can_finish: !!chosen,
      });
    });
    engine.on("merge/approve_merge", () => ({ merge_id: 8, kept_photo_ids: [1, 3], sent_to_vault: [2], fields_filled: 0, folders_added: 0 }));
    open();
    await screen.findByText("3 photos that are almost the same");
    key("ArrowLeft"); // the sharpest, B, is focused first
    key("k"); // A
    key("ArrowRight");
    key("ArrowRight");
    key("k"); // C
    await screen.findByText("You are keeping A and C");
    expect(await screen.findByRole("button", { name: "Choose 1 detail above to finish" })).toBeTruthy();
    key("Enter", true);
    expect(engine.callsTo("merge/approve_merge")).toHaveLength(0);
    expect(screen.getByText("1 detail needs your choice")).toBeTruthy();
    fireEvent.click(screen.getByRole("radio", { name: /Lagoon\s*From C/ }));
    await screen.findByRole("button", { name: "Keep A and C, move B to Trash" });
    expect(screen.getByText(/Keep both linked/)).toBeTruthy();
    key("Enter", true);
    await waitFor(() => expect(engine.callsTo("merge/approve_merge")).toHaveLength(1));
    expect(engine.callsTo("merge/approve_merge")[0]).toMatchObject({ kept_photo_ids: [1, 3], choices: { caption: "photo:3" } });
    key("o"); // keep only C
    await screen.findByText("You are keeping C");
  });
});

describe("the Issues box's Several almost the same", () => {
  it("shows the stack as A, B and C with the sharpest, what differs, and keeps all of them in one step with Undo", async () => {
    engine.on("similar/list_similar_groups", () => page([{ group_id: 10, pick_photo_id: 2, status: "open", count: 3, first_taken: null }]));
    engine.on("merge/get_merge_view", () => view());
    engine.on("merge/approve_merge", () => ({ merge_id: 9, kept_photo_ids: [1, 2, 3], sent_to_vault: [], fields_filled: 0, folders_added: 0 }));
    engine.on("merge/undo_merge", () => ({ changed: 3, failed: [] }));
    engine.on("filters/list_photos", () => page([]));
    const seen = vi.fn();
    window.addEventListener(OPEN_STACK_EVENT, (e) => seen((e as CustomEvent<number>).detail), { once: true });
    const changed = vi.fn();
    render(
      <NoticeProvider>
        <SimilarIssue photoId={1} onChanged={changed} />
        <NoticeArea />
      </NoticeProvider>,
    );
    expect(await screen.findByText("3 photos, taken seconds apart.")).toBeTruthy();
    expect(screen.getByText("Sharpest")).toBeTruthy();
    expect(screen.getByText("Different in each: caption")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Compare all 3 side by side" }));
    expect(seen).toHaveBeenCalledWith(1);
    fireEvent.click(screen.getByRole("button", { name: "Keep all 3" }));
    await waitFor(() => expect(engine.callsTo("merge/approve_merge")[0]).toEqual({ kind: "similar_group", target_id: 10, kept_photo_ids: [1, 2, 3], choices: {} }));
    expect(changed).toHaveBeenCalled();
    act(() => void fireEvent.keyDown(window, { key: "z", ctrlKey: true })); // Ctrl+Z: the app's undo
    await waitFor(() => expect(engine.callsTo("merge/undo_merge")[0]).toEqual({ merge_id: 9 }));
  });
});

describe("stacks in the grid", () => {
  it("shows the stack badge, with the stack's size, only on stacked photos and opens compare from it", async () => {
    engine.on("filters/list_photos", () => page([photo(2)]));
    engine.on("similar/list_similar_groups", () => page([{ group_id: 10, pick_photo_id: 2, status: "open", count: 3, first_taken: null }]));
    await act(() => loadStacks());
    const seen = vi.fn();
    window.addEventListener(OPEN_STACK_EVENT, (e) => seen((e as CustomEvent<number>).detail), { once: true });
    render(
      <>
        <PhotoCell photo={photo(1)} photoId={1} size="medium" selected={false} focused={false} />
        <PhotoCell photo={photo(2)} photoId={2} size="medium" selected={false} focused={false} />
      </>,
    );
    const badges = screen.getAllByRole("button", { name: "Similar photos: compare side by side" });
    expect(badges).toHaveLength(1);
    await waitFor(() => expect(badges[0].textContent).toBe("3"));
    fireEvent.click(badges[0]);
    expect(seen).toHaveBeenCalledWith(2);
    expect(engine.callsTo("filters/list_photos")[0].filter).toMatchObject({ root: { items: [{ node: { kind: "issue", issues: ["similar_stack"] } }] } });
  });

  it("lists the stacks oldest first and finds look-alikes across the library", async () => {
    engine.on("similar/list_similar_groups", () => page([{ group_id: 10, pick_photo_id: 2, status: "open", count: 3, first_taken: "2019-06-14T10:00:00" }]));
    engine.on("similar/get_similar_group", () => ({
      group_id: 10,
      pick_photo_id: 2,
      status: "open",
      count: 3,
      first_taken: "2019-06-14T10:00:00",
      members: [2, 1, 3].map((id, i) => ({ photo: photo(id), closeness_bits: i * 3, decision: null })),
    }));
    engine.on("similar/find_similar", (p) => page(p.scope === "whole_library" ? [{ photo: photo(3, { taken: null }), closeness_bits: 4 }] : []));
    const compare = vi.fn();
    render(
      <NoticeProvider>
        <SimilarWindow photoId={1} onCompare={compare} onOpenLarge={() => undefined} onClose={() => undefined} />
        <NoticeArea />
      </NoticeProvider>,
    );
    // the first stack is open from the start, and its row shows a few of its photos
    expect(await screen.findByText(/Sharpest/)).toBeTruthy();
    await waitFor(() => expect(screen.getByRole("button", { name: /3 photos/ }).querySelectorAll("img")).toHaveLength(3));
    fireEvent.click(screen.getByRole("button", { name: "Compare side by side" }));
    expect(compare).toHaveBeenCalledWith(10);
    fireEvent.click(screen.getByRole("button", { name: "Look-alikes" }));
    expect(await screen.findByText(/Nearly identical/)).toBeTruthy();
    expect(screen.queryByText(/of 64/)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Shots taken around the same time" }));
    expect(await screen.findByText(/Nothing looks like this photo/)).toBeTruthy();
  });
});

describe("the stacks window with nothing to look at", () => {
  it("says so in the middle and leads to Find similar photos; on a library with no photos, to Import…", async () => {
    engine.on("similar/list_similar_groups", () => page([]));
    const menu = vi.fn();
    const onMenu = (e: Event) => menu((e as CustomEvent<string>).detail);
    window.addEventListener("pyphoto:menu", onMenu);
    const shown = () =>
      render(
        <NoticeProvider>
          <SimilarWindow photoId={null} onCompare={() => undefined} onOpenLarge={() => undefined} onClose={() => undefined} />
        </NoticeProvider>,
      );
    const first = shown();
    expect(await screen.findByRole("status", { name: "Nothing left to check here" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Open Utilities" }));
    expect(menu).toHaveBeenCalledWith("file.utilities");
    first.unmount();
    engine.on("filters/list_tree_nodes", () => page([{ node_ref: "library:all", label: "All photos", count: 0, has_children: false }]));
    shown();
    fireEvent.click(await screen.findByRole("button", { name: "Import…" }));
    expect(menu).toHaveBeenCalledWith("file.import");
    window.removeEventListener("pyphoto:menu", onMenu);
  });
});

describe("how alike, in words (CC-073)", () => {
  it("never shows the fingerprint numbers: nearly identical, very alike, alike", () => {
    expect([0, 4, 5, 10, 11, 30].map(closenessWords)).toEqual(["Nearly identical", "Nearly identical", "Very alike", "Very alike", "Alike", "Alike"]);
    expect(HOW_ALIKE_STOPS.map((s) => s.words)).toEqual(["Only near copies", "Very alike", "Alike (standard)", "Loosely alike"]);
    expect(nearestStop(10)).toBe(2);
    expect(nearestStop(12)).toBe(2);
    expect(nearestStop(1)).toBe(0);
  });
});

describe("Find similar photos utility", () => {
  it("runs over a date range, follows the job and saves the settings", async () => {
    engine.on("similar/get_similar_settings", () => ({ on_import: true, time_window_seconds: 10, threshold_bits: 10 }));
    engine.on("similar/update_similar_settings", (p) => ({ on_import: true, time_window_seconds: 10, threshold_bits: 10, ...(p.changes as object) }));
    engine.on("similar/start_find_similar", () => 5);
    engine.on("jobs/get_job", () => ({ job_id: 5, type: "find_similar", state: "succeeded", progress_done: 3, progress_total: 3, message: null, result: { hashes_made: 4, groups_found: 2 }, errors: [], created: "", started: null, finished: null }));
    render(
      <NoticeProvider>
        <FindSimilarUtility selectedIds={[]} />
        <NoticeArea />
      </NoticeProvider>,
    );
    await screen.findByText("Find similar photos after import");
    fireEvent.click(screen.getByLabelText(/The 0 selected photos/));
    fireEvent.click(screen.getByRole("button", { name: "Run now" }));
    expect(await screen.findByText(/Select some photos in Photo Review first/)).toBeTruthy();
    fireEvent.change(screen.getByLabelText("From"), { target: { value: "2019-06-01" } });
    fireEvent.change(screen.getByLabelText("To"), { target: { value: "2019-06-30" } });
    fireEvent.click(screen.getByRole("button", { name: "Run now" }));
    expect(await screen.findByText(/4 fingerprints made, 2 stacks found or grown/)).toBeTruthy();
    expect(engine.callsTo("similar/start_find_similar")[0]).toMatchObject({ scope: "date_range", date_from: "2019-06-01", date_to: "2019-06-30", photo_ids: null });
    // How alike: a slider in plain words, from "Only near copies" to "Loosely alike" (CC-073); no fingerprint numbers
    const slider = screen.getByRole("slider", { name: "How alike" });
    expect(slider.getAttribute("aria-valuetext")).toBe("Alike (standard)");
    expect(screen.getByText("Only near copies")).toBeTruthy();
    expect(screen.getByText("Loosely alike")).toBeTruthy();
    expect(screen.queryByText(/of 64|bits/)).toBeNull();
    fireEvent.change(slider, { target: { value: "0" } });
    fireEvent.blur(slider);
    await waitFor(() => expect(engine.callsTo("similar/update_similar_settings")[0]).toEqual({ changes: { threshold_bits: 4 } }));
  });
});
