/**
 * Compare's "missing these, they will be filled in" list (CompareKeep board) says each detail once. With two
 * photos kept the engine filled each on its own, and every line came twice; "Stays as it is" and "Show all"
 * keep to one line a detail too.
 */
import { fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import type { FilledIn, MergeView } from "../api/types";
import { NoticeProvider } from "../state/notices";
import { fakeEngine, photo, type FakeEngine } from "../test/fakeEngine";
import { CompareWindow } from "./CompareWindow";
import { filledOnce, once } from "./compareModel";

const fill = (field: string, label: string, value: string, source: string): FilledIn => ({ field, label, value, source });
const PLACE = fill("place", "Place", "Venice, Veneto, Italy", "photo:1");
const CAPTION = fill("caption", "Caption", "Last night on the lagoon", "photo:3");

function view(extra: Partial<MergeView> = {}): MergeView {
  const cols = [1, 2, 3].map((id, i) => ({ source: `photo:${id}`, letter: "ABC"[i], photo: photo(id), width: 3000, height: 2000, file_bytes: 2_800_000, sharpness: null, original_folder: "Laptop/Photos" }));
  const row = (field: string, label: string, values: (string | null)[]) => ({ field, label, values: cols.map((c, i) => ({ source: c.source, value: values[i] })), differs: new Set(values).size > 1 });
  return {
    kind: "similar_group", target_id: 10, columns: cols, suggestion: "photo:2", kept_photo_ids: [], to_vault: [],
    rows: [row("taken", "Date taken", ["2019-06-14T20:41:06", "2019-06-14T20:41:08", "2019-06-14T20:41:09"]), row("place", "Place", ["Venice, Veneto, Italy", null, "Venice, Veneto, Italy"]), row("caption", "Caption", [null, null, "Last night on the lagoon"]), row("camera", "Camera", ["Canon", "Canon", "Canon"])],
    filled_in: [], still_blank: [], differences: [], came_from: { kept_folder: "Laptop/Photos", added_folders: [] },
    other_details: { filled_in: 0, staying: 1, blank_everywhere: 0, not_copied: 0, kept_on_record: 0, fields: [] },
    poorer_picture: null, choices_needed: 0, can_finish: true, ...extra,
  };
}

let engine: FakeEngine;
beforeEach(() => {
  engine = fakeEngine(3);
});
afterEach(() => engine.restore());

describe("the filled-in list", () => {
  it("filledOnce keeps one line per detail and value, in order", () => {
    expect(filledOnce([PLACE, CAPTION, { ...PLACE }, { ...CAPTION, source: "photo:1" }])).toEqual([PLACE, CAPTION]);
    expect(once([1, 2, 1, 3, 2], String)).toEqual([1, 2, 3]);
  });

  it("two photos kept: each filled-in detail is listed once, and counted once", async () => {
    engine.on("merge/get_merge_view", () => view());
    engine.on("merge/preview_merge", (p) =>
      view({
        kept_photo_ids: p.kept_photo_ids as number[],
        to_vault: [3],
        // as the engine sent it before CC-053: the same two lines for each kept photo
        filled_in: [PLACE, CAPTION, PLACE, CAPTION],
        other_details: { filled_in: 0, staying: 2, blank_everywhere: 0, not_copied: 0, kept_on_record: 0, fields: [{ field: "lens", value: "EF 50", outcome: "staying" }, { field: "lens", value: "EF 50", outcome: "staying" }] },
      }),
    );
    render(<NoticeProvider><CompareWindow targetId={10} onClose={() => undefined} onFinished={() => undefined} /></NoticeProvider>);
    await screen.findByText("3 photos that are almost the same");
    const colC = screen.getByRole("region", { name: "Photo C" });
    fireEvent.click(within(colC).getByRole("button", { name: /^Trash/ }));
    const head = await screen.findByText("2 details missing in A and B will be filled in, in each one that lacks them");
    const box = head.closest(".keep-box")!;
    expect(within(box as HTMLElement).getAllByText("Place")).toHaveLength(1);
    expect(within(box as HTMLElement).getAllByText("Caption")).toHaveLength(1);
    fireEvent.click(screen.getByRole("button", { name: /^Show all/ }));
    expect(screen.getAllByText(/^lens: EF 50/)).toHaveLength(1);
    expect(screen.getByText("Date taken and camera")).toBeInTheDocument(); // stays as it is, once each
  });
});
