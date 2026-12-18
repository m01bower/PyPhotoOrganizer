/**
 * D-48: compare with many photos. A grid that fits, the short line, Keep only this one, "D all but
 * three", Apply sending the right sets, all marked asking twice, and the remembered layout.
 */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { MergeView } from "../api/types";
import { NoticeArea, NoticeProvider } from "../state/notices";
import { fakeEngine, photo, type FakeEngine } from "../test/fakeEngine";
import { CompareWindow } from "./CompareWindow";
import { applyMark, gridShape, shortLine, statusWords, tally } from "./compareModel";

const LETTERS = "ABCDEFGHIJKL";

function view(n = 12, extra: Partial<MergeView> = {}): MergeView {
  const cols = Array.from({ length: n }, (_, i) => ({
    source: `photo:${i + 1}`,
    letter: LETTERS[i],
    photo: photo(i + 1),
    width: i === 4 ? 4000 : 3000,
    height: i === 4 ? 3000 : 2000,
    file_bytes: 2_800_000,
    sharpness: i === 1 ? 90 : 40,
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
      { field: "taken", label: "Date taken", values: cols.map((c, i) => ({ source: c.source, value: `2019-06-14T20:41:${String(i).padStart(2, "0")}` })), differs: true },
      { field: "place", label: "Place", values: cols.map((c, i) => ({ source: c.source, value: i === 2 ? "Venice, Veneto, Italy" : null })), differs: true },
      { field: "camera", label: "Camera", values: cols.map((c) => ({ source: c.source, value: "Canon EOS 80D" })), differs: false },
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
  window.localStorage.clear();
  engine = fakeEngine(3);
  engine.on("merge/get_merge_view", () => view());
  engine.on("merge/preview_merge", (p) => view(12, { kept_photo_ids: p.kept_photo_ids as number[] }));
  engine.on("merge/approve_merge", (p) => {
    const kept = p.kept_photo_ids as number[];
    return { merge_id: 7, kept_photo_ids: kept, sent_to_vault: view().columns.map((c) => c.photo!.photo_id).filter((id) => !kept.includes(id)), fields_filled: 0, folders_added: 0 };
  });
});
afterEach(() => engine.restore());

function open(onFinished = vi.fn()) {
  render(
    <NoticeProvider>
      <CompareWindow targetId={10} onClose={() => undefined} onFinished={onFinished} onOpenLarge={() => undefined} />
      <NoticeArea />
    </NoticeProvider>,
  );
  return onFinished;
}

const cell = (letter: string) => screen.getByRole("region", { name: `Photo ${letter}` });
const status = () => document.querySelector(".compare-status")?.textContent?.trim();

describe("the grid's shape", () => {
  it("picks the columns and rows that make each photo biggest, never wider than the window", () => {
    expect(gridShape(12, 1250, 900)).toMatchObject({ cols: 4, rows: 3 });
    expect(gridShape(12, 2400, 700)).toMatchObject({ cols: 6, rows: 2 });
    expect(gridShape(5, 1250, 900).cols).toBe(3);
    for (const [w, h] of [[1250, 900], [800, 600], [300, 300]]) {
      const s = gridShape(12, w, h);
      expect(s.cols * s.rows).toBeGreaterThanOrEqual(12);
      expect((w - 10 * (s.cols - 1)) / s.cols).toBeGreaterThan(0); // columns share the width: no sideways scroll
    }
  });

  it("says in one short line when, how big, and what this photo has that the others lack", () => {
    const v = view();
    const line = shortLine(v, 2, (t) => t.slice(11), () => "3000 × 2000");
    expect(line.text).toBe("20:41:02 · 3000 × 2000");
    expect(line.better).toEqual(["has GPS"]);
    expect(line.worse).toEqual(["smaller"]);
    expect(shortLine(v, 4, (t) => t, () => null).better).toContain("largest");
    expect(shortLine(v, 1, (t) => t, () => null).better).toContain("sharpest");
  });
});

describe("the marks", () => {
  const cols = view().columns;
  it("Keep only this one marks the other 11; D on 9 leaves 3 kept", () => {
    const only = applyMark(cols, {}, 5, "only");
    expect(tally(cols, only)).toMatchObject({ keep: [5] });
    expect(tally(cols, only).trash).toHaveLength(11);
    expect(statusWords(tally(cols, only))).toBe("Keeping 1, 11 marked to delete.");
    let d = {};
    for (const id of [1, 2, 3, 4, 6, 7, 9, 10, 12]) d = applyMark(cols, d, id, "delete");
    expect(tally(cols, d).keep).toEqual([5, 8, 11]);
    expect(statusWords(tally(cols, d))).toBe("Keeping 3, 9 marked to delete.");
    d = applyMark(cols, d, 1, "delete"); // D again unmarks: kept
    expect(tally(cols, d).keep).toEqual([1, 5, 8, 11]);
  });

  it("a change never flips another photo the operator can see", () => {
    const k = applyMark(cols, {}, 1, "keep"); // only keepers chosen: the others go
    expect(tally(cols, k).trash).toHaveLength(11);
    const kd = applyMark(cols, k, 2, "delete"); // B was going: D brings it back
    expect(tally(cols, kd).keep).toEqual([1, 2]);
    expect(tally(cols, kd).trash).toHaveLength(10);
    const back = applyMark(cols, applyMark(cols, {}, 3, "delete"), 3, "delete");
    expect(statusWords(tally(cols, back))).toMatch(/^Nothing marked yet/);
  });
});

describe("compare with 12 photos", () => {
  it("switches to a grid with no sideways scroll, a short line per photo, and the details on I", async () => {
    open();
    await screen.findByText("12 photos that are almost the same");
    const grid = document.querySelector(".compare-columns") as HTMLElement;
    expect(grid.classList.contains("grid")).toBe(true);
    expect(grid.style.gridTemplateColumns).toBe("repeat(4, minmax(0, 1fr))");
    expect(grid.style.gridTemplateColumns).not.toMatch(/\dpx/);
    expect(screen.getByRole("button", { name: /Grid/ }).getAttribute("aria-pressed")).toBe("true");
    expect(within(cell("C")).getByText("has GPS")).toBeTruthy();
    expect(within(cell("C")).queryByText("Camera")).toBeNull(); // details collapsed under the photos
    expect(within(screen.getByRole("complementary", { name: "What happens" })).getByText("Canon EOS 80D")).toBeTruthy(); // the focused photo's on the right
    key("i");
    expect(within(cell("C")).getByText("Camera")).toBeTruthy();
    expect(screen.getByRole("button", { name: /Details/ }).getAttribute("aria-pressed")).toBe("true");
  });

  it("Keep only this one from the right-click menu marks the other 11", async () => {
    open();
    await screen.findByText("12 photos that are almost the same");
    fireEvent.contextMenu(cell("E"));
    fireEvent.click(within(screen.getByRole("menu", { name: "Photo E" })).getByRole("menuitem", { name: /Keep only this one/ }));
    await waitFor(() => expect(status()).toBe("Keeping 1, 11 marked to delete."));
    expect(within(cell("E")).getByText("Keeping")).toBeTruthy();
    expect(screen.getAllByText("Going to Trash")).toHaveLength(11);
    expect(document.querySelectorAll(".compare-col .red-x")).toHaveLength(11);
  });

  it("D on 9 photos keeps the other 3, says so, and Apply sends exactly those sets", async () => {
    const done = open();
    await screen.findByText("12 photos that are almost the same");
    fireEvent.click(cell("A"));
    for (const l of "ABCDEFGHIJKL") {
      if (!"EHK".includes(l)) {
        fireEvent.click(cell(l));
        key("d");
      }
    }
    expect(status()).toBe("Keeping 3, 9 marked to delete.");
    for (const l of "EHK") expect(within(cell(l)).getByText("Keeping")).toBeTruthy();
    expect(engine.callsTo("merge/approve_merge")).toHaveLength(0); // nothing changes before Apply
    const apply = await screen.findByRole("button", { name: "Keep E, H and K, move 9 photos to Trash" });
    fireEvent.click(apply);
    await waitFor(() => expect(done).toHaveBeenCalledWith(true));
    expect(engine.callsTo("merge/approve_merge")[0]).toMatchObject({ kind: "similar_group", target_id: 10, kept_photo_ids: [5, 8, 11] });
    expect(await screen.findByText("Kept E, H and K; 9 photos moved to the delete vault.")).toBeTruthy();
    act(() => void fireEvent.keyDown(window, { key: "z", ctrlKey: true })); // Ctrl+Z: the app's undo
    // compare keeps Ctrl+Z for its own marks while it is open: the applied change is not taken back by it
    expect(engine.callsTo("merge/undo_merge")).toHaveLength(0);
  });

  it("Ctrl+Z takes back the last mark; Enter keeps only the chosen photo", async () => {
    open();
    await screen.findByText("12 photos that are almost the same");
    key("d"); // B, the sharpest, is chosen first
    expect(status()).toBe("Keeping 11, 1 marked to delete.");
    key("z", true);
    expect(status()).toMatch(/^Nothing marked yet/);
    key("ArrowDown"); // four to a row: F
    key("Enter");
    expect(status()).toBe("Keeping 1, 11 marked to delete.");
    expect(within(cell("F")).getByText("Keeping")).toBeTruthy();
  });

  it("all marked warns plainly, asks once more on screen, then deletes through the Delete flow", async () => {
    engine.on("ratings/toggle_red_x", (p) => ({ action: "on", changed: (p.photo_ids as number[]).length, failed: [] }));
    engine.on("ratings/delete_red_x_photos", (p) => ({ changed: (p.photo_ids as number[]).length, failed: [] }));
    const done = open();
    await screen.findByText("12 photos that are almost the same");
    for (const l of LETTERS) {
      fireEvent.click(cell(l));
      key("d");
    }
    expect(status()).toBe("All 12 are marked to delete — nothing will be kept.");
    fireEvent.click(screen.getByRole("button", { name: "Delete all 12…" }));
    expect(engine.callsTo("ratings/delete_red_x_photos")).toHaveLength(0);
    expect(screen.getByText(/Are you sure\? All 12 go to the delete vault/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Yes, delete all 12" }));
    await waitFor(() => expect(done).toHaveBeenCalledWith(true));
    expect(engine.callsTo("merge/approve_merge")).toHaveLength(0);
    expect(engine.callsTo("ratings/toggle_red_x")[0]).toMatchObject({ photo_ids: [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12] });
    expect(engine.callsTo("ratings/delete_red_x_photos")[0]).toMatchObject({ photo_ids: [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12] });
  });

  it("remembers Side by side or Grid", async () => {
    open();
    await screen.findByText("12 photos that are almost the same");
    fireEvent.click(screen.getByRole("button", { name: /Side by side/ }));
    expect(document.querySelector(".compare-columns")!.classList.contains("side")).toBe(true);
    expect((document.querySelector(".compare-columns") as HTMLElement).style.gridTemplateColumns).toBe("repeat(12, minmax(0, 1fr))");
    expect(window.localStorage.getItem("pyphoto.compare.layout")).toBe("side");
  });

  it("opens in the remembered layout next time, even for three photos", async () => {
    window.localStorage.setItem("pyphoto.compare.layout", "grid");
    engine.on("merge/get_merge_view", () => view(3));
    open();
    await screen.findByText("3 photos that are almost the same");
    expect(document.querySelector(".compare-columns")!.classList.contains("grid")).toBe(true);
    key("g");
    expect(document.querySelector(".compare-columns")!.classList.contains("side")).toBe(true);
    expect(window.localStorage.getItem("pyphoto.compare.layout")).toBe("side");
  });
  // The operator's reports on the build before D-48: one source of truth for marks.
  const trashButton = (l: string) => within(cell(l)).getByRole("button", { name: /Trash/ });
  const hasX = (l: string) => !!cell(l).querySelector(".red-x");

  it("K: every other photo's X and its Trash button agree (both on)", async () => {
    window.localStorage.setItem("pyphoto.compare.layout", "side"); // the buttons show side by side
    open();
    await screen.findByText("12 photos that are almost the same");
    fireEvent.click(cell("A"));
    key("k");
    for (const l of "BCDEFGHIJKL") {
      expect(hasX(l)).toBe(true);
      expect(trashButton(l).classList.contains("trash-on")).toBe(true);
      expect(trashButton(l).getAttribute("aria-pressed")).toBe("true");
    }
    expect(hasX("A")).toBe(false);
    expect(trashButton("A").classList.contains("trash-on")).toBe(false);
  });

  it("the bottom says it in one short line, not a list of every photo; the names are on hover", async () => {
    open();
    await screen.findByText("12 photos that are almost the same");
    fireEvent.click(cell("A"));
    key("k");
    expect(status()).toBe("Keeping 1, 11 marked to delete.");
    const apply = await screen.findByRole("button", { name: "Keep A, move 11 photos to Trash" });
    expect(apply.getAttribute("title")).toBe("Keeping A; to Trash: B, C, D, E, F, G, H, I, J, K and L");
    expect(screen.getByText(/^11 photos go to Trash\./)).toBeTruthy();
    expect(screen.queryByText(/B, C, D, E, F/)).toBeNull();
  });

  it("D again and again on the chosen photo turns its X and its Trash button on and off together", async () => {
    window.localStorage.setItem("pyphoto.compare.layout", "side");
    open();
    await screen.findByText("12 photos that are almost the same");
    fireEvent.click(cell("C"));
    for (let i = 0; i < 5; i++) {
      key("d");
      const on = i % 2 === 0;
      expect(hasX("C")).toBe(on);
      expect(trashButton("C").classList.contains("trash-on")).toBe(on);
    }
    key("k"); // after K the others go: D on one of them brings it back, X and button together
    fireEvent.click(cell("D"));
    for (let i = 0; i < 4; i++) {
      const before = hasX("D");
      key("d");
      expect(hasX("D")).toBe(!before);
      expect(trashButton("D").classList.contains("trash-on")).toBe(!before);
    }
  });
});
