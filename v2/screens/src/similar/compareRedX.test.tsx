/**
 * The operator's report: a photo with the Red X in the grid showed no X in compare; K there and going
 * back lost the marks without a word, and the old X came back. Compare now opens with the Red X
 * marked, has an Apply button that says what it does, and asks on screen before leaving unapplied marks.
 */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { MergeView } from "../api/types";
import { NoticeArea, NoticeProvider } from "../state/notices";
import { fakeEngine, photo, type FakeEngine } from "../test/fakeEngine";
import { CompareWindow } from "./CompareWindow";
import { applyWords, NOTHING_TO_APPLY, tally } from "./compareModel";

function view(redX: number[], kept: number[] = []): MergeView {
  const cols = [1, 2, 3, 4].map((id, i) => ({
    source: `photo:${id}`,
    letter: "ABCD"[i],
    photo: photo(id, { red_x: redX.includes(id) }),
    width: 4000,
    height: 3000,
    file_bytes: 2_000_000,
    sharpness: 50,
    original_folder: "Photos",
  }));
  return {
    kind: "similar_group",
    target_id: 10,
    columns: cols,
    suggestion: null,
    kept_photo_ids: kept,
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

function key(k: string, ctrl = false) {
  act(() => {
    window.dispatchEvent(new KeyboardEvent("keydown", { key: k, ctrlKey: ctrl, bubbles: true }));
  });
}

const cell = (l: string) => screen.getByRole("region", { name: `Photo ${l}` });
const status = () => document.querySelector(".compare-status")?.textContent?.trim();
const headerApply = () => document.querySelector(".compare-apply") as HTMLElement;

let engine: FakeEngine;
beforeEach(() => {
  engine = fakeEngine(9);
  window.localStorage.clear();
});
afterEach(() => engine.restore());

function open(redX: number[]) {
  engine.on("merge/get_merge_view", () => view(redX));
  engine.on("merge/preview_merge", (p) => view(redX, p.kept_photo_ids as number[]));
  engine.on("merge/approve_merge", (p) => {
    const kept = p.kept_photo_ids as number[];
    return { merge_id: 5, kept_photo_ids: kept, sent_to_vault: [1, 2, 3, 4].filter((id) => !kept.includes(id)), fields_filled: 0, folders_added: 0 };
  });
  engine.on("ratings/toggle_red_x", (p) => ({ action: "removed", changed: (p.photo_ids as number[]).length, failed: [] }));
  const onClose = vi.fn();
  const onFinished = vi.fn();
  render(
    <NoticeProvider>
      <CompareWindow targetId={10} onClose={onClose} onFinished={onFinished} />
      <NoticeArea />
    </NoticeProvider>,
  );
  return { onClose, onFinished };
}

describe("compare and the Red X", () => {
  it("a photo with the Red X opens marked to delete, with the badge, and is counted", async () => {
    open([3]);
    await screen.findByText("4 photos that are almost the same");
    expect(within(cell("C")).getByText("Going to Trash")).toBeTruthy();
    expect(cell("C").querySelector(".red-x")).toBeTruthy();
    expect(document.querySelectorAll(".compare-col .red-x")).toHaveLength(1);
    expect(status()).toBe("Keeping 3, 1 marked to delete.");
    expect(headerApply().textContent).toContain("Apply: keep 3, move 1 to the delete vault");
  });

  it("K on another photo then Apply saves: the merge keeps it and sends the others", async () => {
    const { onFinished } = open([]);
    await screen.findByText("4 photos that are almost the same");
    fireEvent.click(cell("B"));
    key("k");
    expect(status()).toBe("Keeping 1, 3 marked to delete.");
    fireEvent.click(headerApply());
    await waitFor(() => expect(onFinished).toHaveBeenCalledWith(true));
    expect(engine.callsTo("merge/approve_merge")[0]).toMatchObject({ kept_photo_ids: [2] });
  });

  it("K with a Red X already there keeps it marked, and Apply moves it to the delete vault", async () => {
    const { onFinished } = open([1]);
    await screen.findByText("4 photos that are almost the same");
    fireEvent.click(cell("B"));
    key("k");
    expect(within(cell("A")).getByText("Going to Trash")).toBeTruthy();
    key("Enter", true);
    await waitFor(() => expect(onFinished).toHaveBeenCalledWith(true));
    expect(engine.callsTo("merge/approve_merge")[0]).toMatchObject({ kept_photo_ids: [2, 3, 4] });
    expect(engine.callsTo("ratings/toggle_red_x")).toHaveLength(0);
  });

  it("D again on a photo that had the Red X, then Apply, takes the X off", async () => {
    const { onFinished, onClose } = open([3]);
    await screen.findByText("4 photos that are almost the same");
    fireEvent.click(cell("C"));
    key("d");
    expect(cell("C").querySelector(".red-x")).toBeNull();
    expect(status()).toBe("The Red X comes off 1 photo.");
    expect(headerApply().textContent).toContain("Apply: take the Red X off 1 photo");
    fireEvent.click(headerApply());
    await waitFor(() => expect(engine.callsTo("ratings/toggle_red_x")).toEqual([{ photo_ids: [3] }]));
    expect(engine.callsTo("merge/approve_merge")).toHaveLength(0);
    await waitFor(() => expect(onFinished).toHaveBeenCalledWith(false));
    expect(onClose).toHaveBeenCalled();
  });

  it("keeping a photo that had the Red X takes the X off along with the merge", async () => {
    open([3]);
    await screen.findByText("4 photos that are almost the same");
    fireEvent.click(cell("C"));
    key("k"); // C kept now; the rest were keepers already, so nothing is going
    expect(headerApply().textContent).toContain("Apply: keep all 4, take the Red X off 1 photo");
    fireEvent.click(headerApply());
    await waitFor(() => expect(engine.callsTo("ratings/toggle_red_x")).toEqual([{ photo_ids: [3] }]));
    expect(engine.callsTo("merge/approve_merge")[0]).toMatchObject({ kept_photo_ids: [1, 2, 3, 4] });
  });
});

describe("leaving with marks not applied", () => {
  async function marked() {
    const r = open([]);
    await screen.findByText("4 photos that are almost the same");
    fireEvent.click(cell("B"));
    key("k");
    key("Escape");
    expect(screen.getByRole("alertdialog", { name: "Marks not applied" })).toBeTruthy();
    expect(screen.getByText("You marked photos but didn't apply.")).toBeTruthy();
    expect(r.onClose).not.toHaveBeenCalled();
    return r;
  }

  it("Esc with no changes leaves at once, also with a Red X shown as it was", async () => {
    const { onClose } = open([3]);
    await screen.findByText("4 photos that are almost the same");
    key("Escape");
    expect(onClose).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("alertdialog")).toBeNull();
  });

  it("Back with changes shows the bar too", async () => {
    const { onClose } = open([]);
    await screen.findByText("4 photos that are almost the same");
    key("d");
    fireEvent.click(screen.getByRole("button", { name: /Back/ }));
    expect(screen.getByRole("alertdialog", { name: "Marks not applied" })).toBeTruthy();
    expect(onClose).not.toHaveBeenCalled();
  });

  it("Apply on the bar applies (and Enter does the same)", async () => {
    const { onFinished } = await marked();
    fireEvent.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: /^Apply/ }));
    await waitFor(() => expect(onFinished).toHaveBeenCalledWith(true));
    expect(engine.callsTo("merge/approve_merge")[0]).toMatchObject({ kept_photo_ids: [2] });
  });

  it("Enter on the bar applies", async () => {
    const { onFinished } = await marked();
    key("Enter");
    await waitFor(() => expect(onFinished).toHaveBeenCalledWith(true));
    expect(engine.callsTo("merge/approve_merge")).toHaveLength(1);
  });

  it("Leave without changes leaves and saves nothing; Esc again does the same", async () => {
    const { onClose } = await marked();
    fireEvent.click(screen.getByRole("button", { name: /Leave without changes/ }));
    expect(onClose).toHaveBeenCalledTimes(1);
    expect(engine.callsTo("merge/approve_merge")).toHaveLength(0);
  });

  it("Esc again leaves without changes", async () => {
    const { onClose } = await marked();
    key("Escape");
    expect(onClose).toHaveBeenCalledTimes(1);
    expect(engine.callsTo("merge/approve_merge")).toHaveLength(0);
  });

  it("Stay closes the bar and keeps the marks", async () => {
    const { onClose } = await marked();
    fireEvent.click(screen.getByRole("button", { name: "Stay" }));
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(onClose).not.toHaveBeenCalled();
    expect(status()).toBe("Keeping 1, 3 marked to delete.");
  });
});

describe("the Apply button", () => {
  it("says what it will do", () => {
    const t = (keep: number[], trash: number[], undecided = 0) => ({ keep, trash, undecided, total: keep.length + trash.length + undecided });
    expect(applyWords(t([1], [2, 3, 4]), 0)).toBe("Apply: keep 1, move 3 to the delete vault");
    expect(applyWords(t([], [], 4), 1)).toBe("Apply: take the Red X off 1 photo");
    expect(applyWords(t([1, 2], []), 0)).toBe("Apply: keep all 2");
    expect(applyWords(t([], [1, 2]), 0)).toBe("Apply: move all 2 to the delete vault");
    expect(applyWords(t([], [], 3), 0)).toBe("Apply");
    expect(tally([], {}).total).toBe(0);
  });

  it("is always shown and, with nothing marked, explains on screen that there is nothing to apply", async () => {
    const { onClose } = open([]);
    await screen.findByText("4 photos that are almost the same");
    const b = headerApply();
    expect(b.textContent?.trim()).toBe("Apply");
    expect((b as HTMLButtonElement).disabled).toBe(false);
    fireEvent.click(b);
    expect(await screen.findByText(NOTHING_TO_APPLY)).toBeTruthy();
    expect(engine.callsTo("merge/approve_merge")).toHaveLength(0);
    expect(onClose).not.toHaveBeenCalled();
  });
});
