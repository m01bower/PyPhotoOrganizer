import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { DuplicateGroupSummary, DuplicateRules, ReviewGroup } from "../api/types";
import { App } from "../App";
import { NoticeArea, NoticeProvider } from "../state/notices";
import { detail, fakeEngine, photo, type FakeEngine } from "../test/fakeEngine";
import { DuplicatesWindow } from "./DuplicatesWindow";
import { NeedsReviewWindow } from "./NeedsReviewWindow";
import { differWords, fillWords, keepWords, rulesCountWords, shiftWords } from "./words";

const page = <T,>(items: T[]) => ({ items, next_cursor: "", total: items.length });
const COUNTS = { quick_review: 0, needs_review: 2, problems: 1, no_idea: 0, before_1900: 0, spot_check: 0, total: 3 };

function key(k: string) {
  act(() => {
    window.dispatchEvent(new KeyboardEvent("keydown", { key: k, bubbles: true }));
  });
}

const groups: ReviewGroup[] = [
  {
    group_id: "folder:1",
    group_by: "folder",
    heading: "Laptop › Scans › Greece 1987",
    photo_count: 2,
    suggested: { value: "1987", precision: "year", source: "folder" },
    question: "Is 1987 right?",
    lowest_score: 35,
    folder_reliability: 0.8,
    shift: null,
  },
  {
    group_id: "folder:2",
    group_by: "folder",
    heading: "Picasa › Kitchen",
    photo_count: 1,
    suggested: null,
    question: "When was this taken?",
    lowest_score: 10,
    folder_reliability: null,
    shift: null,
  },
];

const clockGroup: ReviewGroup = {
  ...groups[0],
  group_id: "camera:1",
  group_by: "camera_batch",
  heading: "Canon EOS 80D, Florence",
  question: "Move all of them by the same amount?",
  suggested: null,
  shift: { years: 9, months: 5, days: 13 },
};

function reviewEngine(engine: FakeEngine, list: ReviewGroup[] = groups) {
  let left = [...list];
  engine.on("review/get_review_counts", () => COUNTS);
  engine.on("filters/list_tree_nodes", () =>
    page([
      { node_ref: "filter:9", label: "Problems", count: 77, has_children: false },
      { node_ref: "filter:10", label: "Notes files disagree", count: 1, has_children: false },
      { node_ref: "filter:11", label: "Duplicates", count: 0, has_children: false },
      { node_ref: "filter:12", label: "Similar photos", count: 94, has_children: false },
      { node_ref: "filter:13", label: "Underwater check", count: 1, has_children: false },
    ]),
  );
  engine.on("review/list_review_groups", () => page(left));
  engine.on("review/list_review_photos", (p) =>
    page(
      (p.group_id === "folder:2" ? [3] : [1, 2]).map((id) => ({
        photo: photo(id),
        current: { value: "2009-03-14", precision: "day", source: "file" },
        will_get: { value: "1987", precision: "year", source: "folder" },
        date_score: 35,
        date_level: 3,
        flags: [],
      })),
    ),
  );
  engine.on("review/get_date_review", (p) => ({
    photo: photo(p.photo_id as number),
    issue: "dates_disagree",
    question: "Which date is right?",
    why: "These are scanned prints. The only clue is the year in the folder name.",
    suggested: { value: "1987", precision: "year", source: "folder" },
    answers: [
      { evidence_id: null, date: { value: "1987", precision: "year", source: "folder" }, label: "Folder name, year only", is_suggestion: true },
      { evidence_id: 44, date: { value: "2009-03-14", precision: "day", source: "file" }, label: "Written by the scanner", is_suggestion: false },
    ],
    date_score: 35,
    date_level: 3,
    review_status: "Pending",
    flags: ["impossible_date"],
    in_spot_check: false,
    sidecars: [],
    evidence: {},
    last_decision: null,
  }));
  const settle = (p: Record<string, unknown>) => {
    left = left.slice(1);
    return { changed: (p.photo_ids as number[]).length, failed: [] };
  };
  engine.on("review/set_taken_date", settle);
  engine.on("review/set_no_date", settle);
  engine.on("review/undo_last_decision", () => ({ changed: 2, failed: [] }));
}

let engine: FakeEngine;
beforeEach(() => {
  engine = fakeEngine(3);
});
afterEach(() => engine.restore());

describe("review words", () => {
  it("says what each choice will do", () => {
    expect(shiftWords({ years: 9, months: 5, days: 13 })).toBe("Move forward 9 years, 5 months and 13 days");
    expect(shiftWords({ hours: -1 })).toBe("Move back 1 hour");
    expect(keepWords({ keep_rule: "largest", photos: [photo(1), photo(2)] })).toBe("Larger one kept");
    expect(keepWords({ keep_rule: "best_quality", photos: [photo(1), photo(2)] })).toBe("Same size. Kept: best quality file");
    expect(fillWords({ blanks_filled: 11, folders_added: 0 })).toBe("Fills in 11 blank details");
    expect(fillWords({ blanks_filled: 0, folders_added: 0 })).toBe("Nothing to fill in");
    expect(differWords(["Stars"])).toBe("Not the same: stars");
    expect(rulesCountWords(17, 5)).toBe("17 groups can be settled together, 5 need you");
  });
});

describe("Needs review window", () => {
  function open(extra: Partial<Parameters<typeof NeedsReviewWindow>[0]> = {}) {
    const props = { onClose: vi.fn(), onOther: vi.fn(), onCompareSidecar: vi.fn(), onOpenLarge: vi.fn(), onChanged: vi.fn(), ...extra };
    render(
      <NoticeProvider>
        <NeedsReviewWindow {...props} />
        <NoticeArea />
      </NoticeProvider>,
    );
    return props;
  }

  it("lists the queues and other lists with counts, opens the first group ticked, and Enter uses the suggestion for the whole group", async () => {
    reviewEngine(engine);
    const props = open();
    expect(await screen.findByText("3 photos waiting")).toBeTruthy();
    expect(screen.getByRole("button", { name: /Similar photos\s*94/ })).toBeTruthy();
    expect(await screen.findByRole("button", { name: "Use 1987, month not known for 2 photos" })).toBeTruthy();
    expect(screen.getAllByRole("checkbox").every((c) => (c as HTMLInputElement).checked)).toBe(true);
    expect(engine.callsTo("review/list_review_groups")[0]).toMatchObject({ filter: { queue: "needs_review" }, group_by: "folder" });
    key("Enter");
    await waitFor(() => expect(engine.callsTo("review/set_taken_date")).toHaveLength(1));
    expect(engine.callsTo("review/set_taken_date")[0]).toEqual({ photo_ids: [1, 2], use_suggestion: true });
    expect(await screen.findByText(/used for 2 photos/)).toBeTruthy();
    expect(props.onChanged).toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Undo" }));
    await waitFor(() => expect(engine.callsTo("review/undo_last_decision")).toHaveLength(1));
  });

  it("an unticked photo is left out; a typed date and No date apply to the ticked photos", async () => {
    reviewEngine(engine);
    open();
    await screen.findByRole("button", { name: "Use 1987, month not known for 2 photos" });
    fireEvent.click(screen.getByRole("checkbox", { name: "Include IMG_1002.jpg" }));
    fireEvent.click(screen.getByRole("radio", { name: /Another date/ }));
    fireEvent.click(screen.getByRole("button", { name: "Use this date" })); // never greyed out: explains
    expect(await screen.findByText(/Type a year, a month or a day/)).toBeTruthy();
    fireEvent.change(screen.getByRole("textbox", { name: "Another date" }), { target: { value: "1987-08" } });
    fireEvent.click(screen.getByRole("button", { name: "Use August 1987 for 1 photo" }));
    await waitFor(() => expect(engine.callsTo("review/set_taken_date")[0]).toEqual({ photo_ids: [1], date: { value: "1987-08", precision: "month" } }));
    // the next group: No date
    fireEvent.click(await screen.findByRole("button", { name: "There is no date" }));
    fireEvent.click(await screen.findByRole("button", { name: /There is no date for/ }));
    await waitFor(() => expect(engine.callsTo("review/set_no_date")).toHaveLength(1));
  });

  it("uses one found date for one photo by its evidence, and shows what the app found", async () => {
    reviewEngine(engine, [groups[1]]);
    open();
    const scanner = await screen.findByRole("radio", { name: /14 March 2009\s*Written by the scanner/ });
    expect(screen.getByText("Impossible date")).toBeTruthy();
    fireEvent.click(scanner);
    fireEvent.click(screen.getByRole("button", { name: "Use 14 March 2009 for 1 photo" }));
    await waitFor(() => expect(engine.callsTo("review/set_taken_date")[0]).toEqual({ photo_ids: [3], evidence_id: 44 }));
  });

  it("L leaves a group for later, arrows and N change group, Space opens the large view, Esc closes", async () => {
    reviewEngine(engine);
    const props = open();
    await screen.findByRole("button", { name: "Use 1987, month not known for 2 photos" });
    key("l");
    expect(await screen.findByText("Left for later")).toBeTruthy();
    expect(await screen.findByRole("button", { name: /^Use this date$/ })).toBeTruthy(); // Kitchen opened: no suggestion
    expect(engine.callsTo("review/set_taken_date")).toHaveLength(0); // nothing stored
    key("ArrowDown");
    await screen.findByRole("button", { name: "Use 1987, month not known for 2 photos" });
    key("ArrowUp");
    await waitFor(() => expect(screen.getByRole("button", { name: /Picasa › Kitchen/ }).getAttribute("aria-expanded")).toBe("true"));
    key("n");
    await screen.findByRole("button", { name: "Use 1987, month not known for 2 photos" });
    await waitFor(() => expect(engine.callsTo("review/get_date_review").length).toBeGreaterThan(0));
    key(" ");
    expect(props.onOpenLarge).toHaveBeenCalledWith([1, 2], 1);
    key("Escape");
    expect(props.onClose).toHaveBeenCalled();
  });

  it("a camera with a wrong clock moves every ticked photo by the same amount in one job", async () => {
    reviewEngine(engine, [clockGroup]);
    engine.on("review/start_time_shift", () => 5);
    engine.on("jobs/get_job", () => ({ job_id: 5, type: "time_shift", state: "succeeded", progress_done: 2, progress_total: 2, message: null, result: { changed: 2, failed: [] }, errors: [], created: "", started: null, finished: null }));
    open();
    expect(await screen.findByRole("radio", { name: /Move forward 9 years, 5 months and 13 days/ })).toBeTruthy();
    fireEvent.click(await screen.findByRole("button", { name: "Move 2 photos" }));
    await waitFor(() => expect(engine.callsTo("review/start_time_shift")[0]).toEqual({ photo_ids: [1, 2], shift: { years: 9, months: 5, days: 13 } }));
    expect(await screen.findByText(/Moved forward 9 years, 5 months and 13 days for 2 photos/)).toBeTruthy();
  });

  it("the other lists open their own windows; notes files open side by side", async () => {
    reviewEngine(engine, []);
    engine.on("filters/list_photos", () => page([photo(2)]));
    const props = open();
    expect(await screen.findByText(/Nothing waits in this list/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /^Duplicates/ }));
    expect(props.onOther).toHaveBeenCalledWith("Duplicates", expect.objectContaining({ count: 0 }));
    fireEvent.click(screen.getByRole("button", { name: /^Similar photos/ }));
    expect(props.onOther).toHaveBeenCalledWith("Similar photos", expect.objectContaining({ count: 94 }));
    fireEvent.click(screen.getByRole("button", { name: /^Notes files disagree/ }));
    fireEvent.click(await screen.findByRole("button", { name: "Compare" }));
    expect(props.onCompareSidecar).toHaveBeenCalledWith(2);
    key("Enter"); // nothing to accept: says so, never breaks
  });
});

function dupGroup(id: number, kind: DuplicateGroupSummary["list_kind"], extra: Partial<DuplicateGroupSummary> = {}): DuplicateGroupSummary {
  return {
    group_id: id,
    list_kind: kind,
    step: "normal",
    photos: [photo(id * 2 - 1), photo(id * 2)],
    kept_photo_id: id * 2 - 1,
    keep_rule: "largest",
    to_vault: [id * 2],
    blanks_filled: kind === "nothing_to_choose" ? 11 : 0,
    folders_added: 1,
    differences: kind === "needs_operator" ? ["Stars"] : [],
    ...extra,
  };
}

const RULES: DuplicateRules = {
  same_picture: "normal",
  tie_order: ["best_quality", "camera_date", "most_details", "preferred_folder"],
  preferred_folder: null,
  stars: "ask",
  captions: "ask",
  similar_seconds: 10,
};

describe("Duplicates window", () => {
  function open(startWithRules = false) {
    const props = { onClose: vi.fn(), onCompare: vi.fn(), onOpenLarge: vi.fn(), onChanged: vi.fn() };
    render(
      <NoticeProvider>
        <DuplicatesWindow startWithRules={startWithRules} {...props} />
        <NoticeArea />
      </NoticeProvider>,
    );
    return props;
  }

  function dupEngine() {
    let list = [dupGroup(1, "nothing_to_choose"), dupGroup(2, "nothing_to_choose", { keep_rule: "best_quality" }), dupGroup(3, "needs_operator")];
    engine.on("merge/list_duplicate_groups", () => page(list));
    engine.on("merge/preview_settle_duplicates", (p) => {
      const n = (p.group_ids as number[]).length;
      return { groups: [], photos_kept: n, blanks_filled: 11 * n, folders_added: n, copies_deleted: n, failed: [] };
    });
    engine.on("merge/start_settle_duplicates", (p) => {
      list = list.filter((g) => !(p.group_ids as number[]).includes(g.group_id));
      return 8;
    });
    engine.on("jobs/get_job", () => ({ job_id: 8, type: "settle_duplicates", state: "succeeded", progress_done: 1, progress_total: 1, message: null, result: { changed: 1, failed: [], merge_id: 21, copies_deleted: 1 }, errors: [], created: "", started: null, finished: null }));
    engine.on("merge/undo_merge", () => ({ changed: 2, failed: [] }));
  }

  it("settles the ticked groups with nothing to choose in one job with one Undo", async () => {
    dupEngine();
    const props = open();
    expect(await screen.findByText("2 groups with nothing to choose")).toBeTruthy();
    expect(screen.getAllByText("Larger one kept")).toHaveLength(1);
    expect(screen.getAllByText("Not the same: stars")).toHaveLength(1);
    expect(await screen.findByText("22 blank details, from the other copies")).toBeTruthy();
    fireEvent.click(screen.getByRole("checkbox", { name: "Settle IMG_1003.jpg" }));
    await waitFor(() => expect(engine.callsTo("merge/preview_settle_duplicates").at(-1)).toEqual({ group_ids: [1] }));
    fireEvent.click(screen.getByRole("button", { name: "Settle 1 group" }));
    await waitFor(() => expect(engine.callsTo("merge/start_settle_duplicates")[0]).toEqual({ group_ids: [1] }));
    expect(await screen.findByText("1 group settled, 1 copy moved to Trash")).toBeTruthy();
    expect(props.onChanged).toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Undo" }));
    await waitFor(() => expect(engine.callsTo("merge/undo_merge")[0]).toEqual({ merge_id: 21 }));
  });

  it("groups that need you open in compare; Enter compares the first; Space shows it large", async () => {
    dupEngine();
    const props = open();
    const panel = await screen.findByRole("complementary", { name: "Settle" });
    fireEvent.click(await within(panel).findByRole("button", { name: "Compare the first of 1" }));
    expect(props.onCompare).toHaveBeenCalledWith(3);
    key("Enter");
    expect(props.onCompare).toHaveBeenCalledTimes(2);
    key(" ");
    expect(props.onOpenLarge).toHaveBeenCalledWith([5, 6], 5);
    key("Escape");
    expect(props.onClose).toHaveBeenCalled();
  });

  it("with nothing to settle, the button says so instead of being greyed out", async () => {
    engine.on("merge/list_duplicate_groups", () => page([]));
    open();
    expect(await screen.findByText(/No duplicates to settle/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Settle 0 groups" }));
    expect(await screen.findByText("No groups can be settled together right now.")).toBeTruthy();
    expect(engine.callsTo("merge/start_settle_duplicates")).toHaveLength(0);
  });

  it("Duplicate rules: each change is saved and the counts change with it", async () => {
    dupEngine();
    engine.on("merge/get_duplicate_rules", () => RULES);
    engine.on("merge/set_duplicate_rules", (p) => ({ rules: p.rules, nothing_to_choose: 3, needs_operator: 0 }));
    engine.on("merge/restore_standard_duplicate_rules", () => ({ rules: RULES, nothing_to_choose: 2, needs_operator: 1 }));
    engine.on("filters/list_tree_nodes", () => page([{ node_ref: "orig:1", label: "Laptop", count: 5, has_children: true }]));
    open(true);
    expect(await screen.findByText("2 groups can be settled together, 1 needs you")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Keep highest" }));
    await waitFor(() => expect(engine.callsTo("merge/set_duplicate_rules")[0]).toEqual({ rules: { ...RULES, stars: "keep_highest" } }));
    expect(await screen.findByText("3 groups can be settled together, 0 need you")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Move up: Has the camera's date" }));
    await waitFor(() => expect((engine.callsTo("merge/set_duplicate_rules")[1].rules as DuplicateRules).tie_order[0]).toBe("camera_date"));
    fireEvent.click(screen.getByRole("button", { name: "Loose" }));
    fireEvent.click(screen.getByRole("button", { name: "Laptop" }));
    fireEvent.click(screen.getByRole("button", { name: "1 minute" }));
    await waitFor(() => expect(engine.callsTo("merge/set_duplicate_rules")).toHaveLength(5));
    fireEvent.click(screen.getByRole("button", { name: "Back to the standard rules" }));
    expect(await screen.findByText("Back to the standard rules", { selector: "div *, div" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Done" }));
    expect(await screen.findByRole("button", { name: /^Settle/ })).toBeTruthy();
  });
});

describe("Photo Review menu", () => {
  it("Actions › Needs review, Duplicates and Duplicate rules… open their windows; the grid keys wait", async () => {
    reviewEngine(engine);
    engine.on("merge/list_duplicate_groups", () => page([]));
    engine.on("merge/get_duplicate_rules", () => RULES);
    render(<App />);
    await screen.findByRole("gridcell", { name: /IMG_1001/ });
    const menu = (item: string) => {
      fireEvent.click(screen.getByRole("button", { name: "Actions" }));
      fireEvent.click(screen.getByRole("menuitem", { name: new RegExp(`^${item}`) }));
    };
    menu("Needs review");
    const win = await screen.findByRole("dialog", { name: "Needs review" });
    await within(win).findByRole("button", { name: "Use 1987, month not known for 2 photos" });
    key("f"); // F is Favourite in the grid; it must not reach it
    expect(engine.callsTo("ratings/toggle_favourite")).toHaveLength(0);
    fireEvent.click(within(win).getByRole("button", { name: /^Duplicates/ }));
    expect(await screen.findByRole("dialog", { name: "Duplicates" })).toBeTruthy();
    expect(screen.queryByRole("dialog", { name: "Needs review" })).toBeNull();
    key("Escape");
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Duplicates" })).toBeNull());
    menu("Duplicate rules");
    expect(await screen.findByRole("region", { name: "Duplicate rules" })).toBeTruthy();
    key("Escape");
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Duplicates" })).toBeNull());
    // Underwater check opens the Underwater fix screen on the photos waiting for a check
    engine.on("filters/list_photos", (p) => page(p.filter && (p.page_size as number) === 500 ? [photo(3)] : [photo(1), photo(2), photo(3)]));
    menu("Needs review");
    const again = await screen.findByRole("dialog", { name: "Needs review" });
    fireEvent.click(within(again).getByRole("button", { name: /^Underwater check/ }));
    expect(await screen.findByRole("dialog", { name: "Underwater fix" })).toBeTruthy();
  });

  it("the Issues box's Compare side by side on a likely duplicate opens its group in compare", async () => {
    engine.on("filters/get_photo", (p) => detail(photo(p.photo_id as number), { issues: ["likely_duplicate"] }));
    engine.on("merge/list_duplicate_groups", () => page([dupGroup(4, "needs_operator", { photos: [photo(1), photo(2)] })]));
    engine.on("merge/get_merge_view", () => {
      throw new Error("not needed");
    });
    render(<App />);
    fireEvent.click(await screen.findByRole("gridcell", { name: /IMG_1001/ }));
    const box = await screen.findByRole("region", { name: "Issues" });
    fireEvent.click(within(box).getByRole("button", { name: "Compare side by side" }));
    expect(await screen.findByRole("dialog", { name: "Compare side by side" })).toBeTruthy();
    expect(engine.callsTo("merge/get_merge_view")[0]).toMatchObject({ kind: "duplicate_group", target_id: 4 });
  });
});
