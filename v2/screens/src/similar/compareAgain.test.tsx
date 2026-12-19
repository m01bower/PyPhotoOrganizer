/**
 * CC-046, the operator's report: six similar photos, all but two removed, and back in Photos the panel
 * still said "Compare 6" and its button failed; the photos left could not be seen side by side; and
 * compare refused photos that were not in a stack.
 */
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import type { MergeView, SimilarGroup } from "../api/types";
import { NoticeArea, NoticeProvider } from "../state/notices";
import { fakeEngine, photo, type FakeEngine } from "../test/fakeEngine";
import { SimilarAgain } from "./SimilarAgain";
import { SimilarIssue } from "./SimilarIssue";
import { openStack, reloadStacks, stackStore } from "./stacks";
import { useSimilar } from "./useSimilar";

const page = <T,>(items: T[]) => ({ items, next_cursor: "", total: items.length });
const group = (status: SimilarGroup["status"], count: number): SimilarGroup => ({ group_id: 10, pick_photo_id: 1, status, count, first_taken: null });

function view(ids: number[]): MergeView {
  const cols = ids.map((id, i) => ({ source: `photo:${id}`, letter: "ABCDEF"[i], photo: photo(id), width: 4000, height: 3000, file_bytes: 2_000_000, sharpness: 50, original_folder: "Photos" }));
  return {
    kind: "similar_group",
    target_id: 10,
    columns: cols,
    suggestion: null,
    kept_photo_ids: [],
    to_vault: [],
    rows: [{ field: "taken", label: "Date taken", values: cols.map((c) => ({ source: c.source, value: "2019-06-14T10:00:00" })), differs: false }],
    filled_in: [],
    still_blank: [],
    differences: [],
    came_from: { kept_folder: "Photos", added_folders: [] },
    other_details: { filled_in: 0, staying: 0, blank_everywhere: 0, not_copied: 0, kept_on_record: 0, fields: [] },
    poorer_picture: null,
    choices_needed: 0,
    can_finish: true,
  };
}

function key(k: string) {
  act(() => {
    window.dispatchEvent(new KeyboardEvent("keydown", { key: k, bubbles: true }));
  });
}

/** Photo Review's use of the hook: C (compare) with the selection, and the windows. */
function Review({ selected, focus = null }: { selected: number[]; focus?: number | null }) {
  const similar = useSimilar({ focusId: focus, selectedIds: selected, onChanged: () => undefined, onOpenLarge: () => undefined });
  return (
    <>
      <button onClick={similar.compare}>Compare (C)</button>
      {similar.element}
    </>
  );
}

let engine: FakeEngine;
beforeEach(() => {
  engine = fakeEngine(9);
});
afterEach(() => {
  engine.restore();
  stackStore.set([]);
});

describe("the details panel after a stack decision", () => {
  it("reloads the count from the engine, and offers the kept photos again once the stack is decided", async () => {
    let state: { g: SimilarGroup; ids: number[] } = { g: group("open", 6), ids: [1, 2, 3, 4, 5, 6] };
    engine.on("similar/list_similar_groups", (p) => page(p.status === "open" && state.g.status !== "open" ? [] : [state.g]));
    engine.on("merge/get_merge_view", () => view(state.ids));
    render(
      <NoticeProvider>
        <SimilarIssue photoId={1} onChanged={() => undefined} />
        <SimilarAgain photoId={1} />
      </NoticeProvider>,
    );
    expect(await screen.findByRole("button", { name: "Compare all 6 side by side" })).toBeTruthy();
    expect(screen.queryByText(/Compare these/)).toBeNull(); // an open stack shows in the Issues box only

    state = { g: group("settled", 2), ids: [1, 2] }; // all but two removed
    await act(() => reloadStacks());
    await waitFor(() => expect(screen.queryByRole("button", { name: "Compare all 6 side by side" })).toBeNull());
    expect(await screen.findByRole("button", { name: "Compare these 2 again" })).toBeTruthy();
    expect(screen.getByText(/You kept these 2/)).toBeTruthy();

    state = { g: group("settled", 1), ids: [1] }; // one left: nothing to compare, nothing shown
    await act(() => reloadStacks());
    await waitFor(() => expect(screen.queryByText(/Compare these/)).toBeNull());
  });
});

describe("compare again", () => {
  it("opens a decided stack on the photos kept, marked as kept, and applies a change of mind", async () => {
    engine.on("similar/list_similar_groups", () => page([group("settled", 3)]));
    engine.on("merge/get_merge_view", () => view([1, 2, 3]));
    engine.on("merge/preview_merge", (p) => ({ ...view([1, 2, 3]), kept_photo_ids: p.kept_photo_ids as number[], to_vault: [3] }));
    engine.on("merge/approve_merge", () => ({ merge_id: 4, kept_photo_ids: [1, 2], sent_to_vault: [3], fields_filled: 0, folders_added: 0 }));
    render(
      <NoticeProvider>
        <Review selected={[]} />
        <NoticeArea />
      </NoticeProvider>,
    );
    act(() => openStack(1));
    expect(await screen.findByText("The 3 you kept")).toBeTruthy();
    expect(screen.getByRole("heading", { name: "You kept these 3" })).toBeTruthy();
    expect(screen.getAllByText("You kept this")).toHaveLength(3);
    key("ArrowRight");
    key("ArrowRight");
    key("x"); // C goes after all
    fireEvent.click(await screen.findByRole("button", { name: "Keep A and B, move C to Trash" }));
    await waitFor(() => expect(engine.callsTo("merge/approve_merge")[0]).toMatchObject({ target_id: 10, kept_photo_ids: [1, 2] }));
  });
});

describe("compare on a selection", () => {
  it("always opens two or more selected photos, in a stack or not, and Apply moves the marked ones to Trash", async () => {
    engine.on("similar/list_similar_groups", () => page([]));
    engine.on("ratings/delete_red_x_photos", (p) => ({ changed: (p.photo_ids as number[]).length, failed: [] }));
    render(
      <NoticeProvider>
        <Review selected={[4, 5, 6]} />
        <NoticeArea />
      </NoticeProvider>,
    );
    fireEvent.click(screen.getByRole("button", { name: "Compare (C)" }));
    expect(await screen.findByText("3 selected photos")).toBeTruthy();
    expect(screen.queryByText(/not in a stack/)).toBeNull();
    expect(engine.callsTo("merge/get_merge_view")).toHaveLength(0);
    key("x"); // A (photo 4) goes
    fireEvent.click(await screen.findByRole("button", { name: "Keep B and C, move A to Trash" }));
    await waitFor(() => expect(engine.callsTo("ratings/delete_red_x_photos")[0]).toEqual({ photo_ids: [4] }));
    expect(await screen.findByText(/Kept B and C; 1 photo moved to the delete vault/)).toBeTruthy();
  });

  it("opens the stack itself when the selection is exactly a stack's photos", async () => {
    engine.on("similar/list_similar_groups", () => page([group("open", 2)]));
    engine.on("similar/get_similar_group", () => ({ ...group("open", 2), members: [1, 2].map((id) => ({ photo: photo(id), closeness_bits: 0, decision: null })) }));
    engine.on("merge/get_merge_view", () => view([1, 2]));
    render(
      <NoticeProvider>
        <Review selected={[1, 2]} />
      </NoticeProvider>,
    );
    fireEvent.click(screen.getByRole("button", { name: "Compare (C)" }));
    expect(await screen.findByText("2 photos that are almost the same")).toBeTruthy();
  });
});

describe("the not-in-a-stack message", () => {
  it("shows only for one photo's stack, and then offers the selection", async () => {
    engine.on("similar/list_similar_groups", () => page([]));
    render(
      <NoticeProvider>
        <Review selected={[7, 8]} />
        <NoticeArea />
      </NoticeProvider>,
    );
    act(() => openStack(7)); // the stack badge or the Issues box: stack-specific
    expect(await screen.findByText(/This photo is not in a stack to look at/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Compare the 2 selected photos" }));
    expect(await screen.findByText("2 selected photos")).toBeTruthy();
  });

  it("C on one photo with no stack says so, and offers Look-alikes", async () => {
    engine.on("similar/list_similar_groups", () => page([]));
    render(
      <NoticeProvider>
        <Review selected={[]} focus={3} />
        <NoticeArea />
      </NoticeProvider>,
    );
    fireEvent.click(screen.getByRole("button", { name: "Compare (C)" }));
    expect(await screen.findByText(/This photo is not in a stack to look at/)).toBeTruthy();
    expect(screen.getByRole("button", { name: "Look-alikes" })).toBeTruthy();
  });
});
