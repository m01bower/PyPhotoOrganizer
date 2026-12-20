import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { DuplicateGroupSummary, DuplicateRules, ReviewGroup } from "../api/types";
import { App } from "../App";
import { NoticeArea, NoticeProvider } from "../state/notices";
import { detail, fakeEngine, photo, type FakeEngine } from "../test/fakeEngine";
import { DuplicatesWindow } from "./DuplicatesWindow";
import { NeedsReviewWindow } from "./NeedsReviewWindow";
import { typedAnswer } from "./NeedsReviewWindow";
import { differWords, fillWords, foundVerdict, keepWords, listForLabel, rulesCountWords, shiftShort, shiftWords, shortDate, sourceWords, tabWords } from "./words";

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

  it("names dates, lists and clues the way the boards do", () => {
    expect(shortDate({ value: "1987", precision: "year", source: "folder" })).toBe("1987");
    expect(shortDate({ value: "1987-08", precision: "month", source: "folder" })).toBe("Aug 1987");
    expect(shortDate({ value: "2019-06-14T10:02:00", precision: "time", source: "camera" })).toBe("14 Jun 2019, 10:02");
    expect(shortDate(null)).toBe("No date yet");
    expect(shiftShort({ years: 9, months: 5, days: 13, hours: 9, minutes: 50 })).toBe("Move forward 9 years, 5 months, 13 days and 9:50");
    expect(shiftShort({ years: 1 })).toBe("Move forward 1 year");
    expect(sourceWords({ value: "1987", precision: "year", source: "folder" })).toBe("Folder name, year only");
    expect(listForLabel("Level 4 dates")).toEqual({ kind: "queue", queue: "problems" });
    expect(listForLabel("No idea")).toEqual({ kind: "queue", queue: "no_idea" });
    expect(listForLabel("Duplicates")).toEqual({ kind: "duplicates" });
    expect(listForLabel("All photos")).toBeNull();
    expect(tabWords({ kind: "queue", queue: "problems" })).toBe("Needs review: Problems");
    expect(tabWords({ kind: "queue", queue: "needs_review" })).toBe("Needs review");
    expect(foundVerdict({ is_conflict: true, role: "candidate", points: 3 })).toEqual({ text: "Clash", bad: true });
    expect(foundVerdict({ is_conflict: false, role: "limit", points: 3 })).toEqual({ text: "Taken before this", bad: false });
    expect(typedAnswer("day", "1988-07-14")).toEqual({ value: "1988-07-14", precision: "day" });
    expect(typedAnswer("year", "88")).toBeNull();
  });
});

describe("Needs review window", () => {
  function open(extra: Partial<Parameters<typeof NeedsReviewWindow>[0]> = {}) {
    const props = { onClose: vi.fn(), onOther: vi.fn(), onCompareSidecar: vi.fn(), onOpenLarge: vi.fn(), onChanged: vi.fn(), onQueue: vi.fn(), ...extra };
    render(
      <NoticeProvider>
        <NeedsReviewWindow {...props} />
        <NoticeArea />
      </NoticeProvider>,
    );
    return props;
  }

  it("opens on the first list with photos, in a tab, with the first group ticked; Enter uses the suggestion for the whole group", async () => {
    reviewEngine(engine);
    const props = open();
    expect(await screen.findByRole("tab", { name: "Needs review" })).toBeTruthy();
    expect(await screen.findByText("3 photos in 2 groups")).toBeTruthy();
    expect(await screen.findByRole("button", { name: "Use 1987 for 2 photos" })).toBeTruthy();
    expect(screen.getByRole("radio", { name: /1987, month not known\s*Folder name, year only/ })).toBeTruthy();
    expect(screen.getAllByRole("checkbox").every((c) => (c as HTMLInputElement).checked)).toBe(true);
    expect(engine.callsTo("review/list_review_groups")[0]).toMatchObject({ filter: { queue: "needs_review" }, group_by: "folder" });
    expect(engine.callsTo("review/list_review_photos")[0]).toMatchObject({ group_id: "folder:1", filter: { queue: "needs_review" } });
    expect(props.onQueue).toHaveBeenCalledWith("needs_review");
    // the closed group shows a strip of its photos and what holds it together
    const closed = await screen.findByRole("button", { name: /Picasa › Kitchen\s*Folder, 1 photo/ });
    await waitFor(() => expect(closed.querySelectorAll("img").length).toBe(1));
    key("Enter");
    await waitFor(() => expect(engine.callsTo("review/set_taken_date")).toHaveLength(1));
    expect(engine.callsTo("review/set_taken_date")[0]).toEqual({ photo_ids: [1, 2], use_suggestion: true });
    expect(await screen.findByText(/used for 2 photos/)).toBeTruthy();
    expect(props.onChanged).toHaveBeenCalled();
    act(() => void fireEvent.keyDown(window, { key: "z", ctrlKey: true })); // Ctrl+Z: the app's undo
    await waitFor(() => expect(engine.callsTo("review/undo_last_decision")).toHaveLength(1));
  });

  it.each(["quick_review", "needs_review", "problems", "no_idea", "before_1900", "spot_check"] as const)(
    "Date unknown with About when? is offered in %s and settles the ticked photos (CC-082)",
    async (queue) => {
      const engine = fakeEngine();
      reviewEngine(engine, [queue === "problems" ? clockGroup : queue === "no_idea" ? groups[1] : groups[0]]);
      if (queue === "no_idea") engine.on("review/get_date_review", (p) => ({ photo: photo(p.photo_id as number), issue: "nothing_says_when", question: "", why: "", suggested: null, answers: [], evidence: { dates_found: [] }, flags: [], date_score: 0, date_level: 5 }));
      engine.on("review/set_date_unknown", (p) => ({ changed: (p.photo_ids as number[]).length, failed: [] }));
      render(
        <NoticeProvider>
          <NeedsReviewWindow queue={queue} onClose={() => undefined} onOther={() => undefined} onCompareSidecar={() => undefined} onOpenLarge={() => undefined} onChanged={() => undefined} />
          <NoticeArea />
        </NoticeProvider>,
      );
      if (queue !== "no_idea") fireEvent.click(await screen.findByRole("radio", { name: /Another date/ }));
      fireEvent.click(await screen.findByRole("button", { name: "Date unknown" }));
      expect(screen.getByText("About when?")).toBeInTheDocument();
      fireEvent.click(screen.getByRole("radio", { name: /Before 1900/ }));
      fireEvent.click(await screen.findByRole("button", { name: /^Date unknown for/ }));
      const ids = queue === "no_idea" ? [3] : [1, 2];
      await waitFor(() => expect(engine.callsTo("review/set_date_unknown")).toEqual([{ photo_ids: ids, about: "before_1900" }]));
      expect(await screen.findByText(/^Date unknown \(before 1900\) for/)).toBeInTheDocument();
    },
  );

  it("an unticked photo is left out; a date entered as a day, month or year, and There is no date, apply to the ticked photos", async () => {
    reviewEngine(engine);
    open({ queue: "needs_review" });
    await screen.findByRole("button", { name: "Use 1987 for 2 photos" });
    fireEvent.click(screen.getByRole("checkbox", { name: "Include IMG_1002.jpg" }));
    fireEvent.click(screen.getByRole("radio", { name: /Another date/ }));
    fireEvent.click(screen.getByRole("button", { name: "Use this date" })); // never greyed out: explains
    expect(await screen.findByText(/Choose a day, or switch to Month or Year/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Month" }));
    fireEvent.change(screen.getByLabelText("The date"), { target: { value: "1987-08" } });
    fireEvent.click(screen.getByRole("button", { name: "Use August 1987 for 1 photo" }));
    await waitFor(() => expect(engine.callsTo("review/set_taken_date")[0]).toEqual({ photo_ids: [1], date: { value: "1987-08", precision: "month" } }));
    // the next group: There is no date acts at once
    await screen.findByRole("button", { name: /Picasa › Kitchen/ });
    fireEvent.click(await screen.findByRole("button", { name: "There is no date" }));
    await waitFor(() => expect(engine.callsTo("review/set_no_date")).toHaveLength(1));
    expect(engine.callsTo("review/set_no_date")[0]).toEqual({ photo_ids: [3] });
  });

  it("uses one found date for one photo by its evidence, and shows what the app found with points and clashes", async () => {
    reviewEngine(engine, [groups[1]]);
    engine.on("review/get_date_review", (p) => ({
      photo: photo(p.photo_id as number),
      issue: "dates_disagree",
      question: "Which date is right?",
      why: "Two dates disagree.",
      suggested: null,
      answers: [{ evidence_id: 44, date: { value: "2009-03-14", precision: "day", source: "file" }, label: "Written by the scanner", is_suggestion: false }],
      date_score: 35,
      date_level: 3,
      review_status: "Pending",
      flags: ["impossible_date"],
      in_spot_check: false,
      sidecars: [],
      evidence: {
        photo_id: 3, suggested: null, date_score: 35, date_level: 3, conflicts: 1, reasons: [], folder: null, rules_version: 1,
        dates_found: [
          { value: "2009-03-14", precision: "day", family: "os", label: "Scanner date", role: "candidate", points: 0, is_conflict: true, note: null, evidence_id: 44 },
          { value: "1987", precision: "year", family: "folder", label: "Original folder", role: "candidate", points: 35, is_conflict: false, note: null, evidence_id: 45 },
        ],
      },
      last_decision: null,
    }));
    open({ queue: "needs_review" });
    const scanner = await screen.findByRole("radio", { name: /14 March 2009\s*Written by the scanner/ });
    expect(screen.getByText("Impossible date")).toBeTruthy();
    expect(screen.getByText("Not sure")).toBeTruthy();
    expect(screen.getAllByText("Clash").length).toBeGreaterThan(0);
    expect(screen.getByText("35 points")).toBeTruthy();
    fireEvent.click(scanner);
    fireEvent.click(screen.getByRole("button", { name: "Use 14 Mar 2009 for 1 photo" }));
    await waitFor(() => expect(engine.callsTo("review/set_taken_date")[0]).toEqual({ photo_ids: [3], evidence_id: 44 }));
  });

  it("L leaves a group for later, arrows and N change group, Space opens the large view, Esc closes", async () => {
    reviewEngine(engine);
    const props = open({ queue: "needs_review" });
    await screen.findByRole("button", { name: "Use 1987 for 2 photos" });
    key("l");
    expect(await screen.findByText("Left for later")).toBeTruthy();
    expect(await screen.findByRole("button", { name: /^Use this date$/ })).toBeTruthy(); // Kitchen opened: no suggestion
    expect(engine.callsTo("review/set_taken_date")).toHaveLength(0); // nothing stored
    key("ArrowDown");
    await screen.findByRole("button", { name: "Use 1987 for 2 photos" });
    key("ArrowUp");
    await waitFor(() => expect(screen.getByRole("button", { name: /Picasa › Kitchen/ }).getAttribute("aria-expanded")).toBe("true"));
    key("n");
    await screen.findByRole("button", { name: "Use 1987 for 2 photos" });
    await waitFor(() => expect(engine.callsTo("review/get_date_review").length).toBeGreaterThan(0));
    key(" ");
    expect(props.onOpenLarge).toHaveBeenCalledWith([1, 2], 1);
    key("Escape");
    expect(props.onClose).toHaveBeenCalled();
  });

  it("a camera with a wrong clock shows each date crossed out and moved, and moves every ticked photo by the same amount in one job", async () => {
    reviewEngine(engine, [clockGroup]);
    engine.on("review/preview_time_shift", (p) => ({
      rows: page((p.photo_ids as number[]).map((id) => ({ photo_id: id, old: { value: `2010-01-01T00:1${id}:00`, precision: "time", source: "camera" }, new: { value: `2019-06-14T10:0${id}:00`, precision: "time", source: "operator" } }))),
      count: 2,
      failed: [],
    }));
    engine.on("review/start_time_shift", () => 5);
    engine.on("jobs/get_job", () => ({ job_id: 5, type: "time_shift", state: "succeeded", progress_done: 2, progress_total: 2, message: null, result: { changed: 2, failed: [] }, errors: [], created: "", started: null, finished: null }));
    open({ queue: "problems" });
    expect(await screen.findByText("Move all of them by the same amount?")).toBeTruthy();
    expect(await screen.findByRole("radio", { name: /Move forward 9 years, 5 months and 13 days/ })).toBeTruthy();
    expect(await screen.findByText("1 Jan 2010, 00:11")).toBeTruthy();
    expect(screen.getByText("14 Jun 2019, 10:01")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "There is no date" })).toBeNull();
    fireEvent.click(await screen.findByRole("button", { name: "Move 2 photos" }));
    await waitFor(() => expect(engine.callsTo("review/start_time_shift")[0]).toEqual({ photo_ids: [1, 2], shift: { years: 9, months: 5, days: 13 } }));
    expect(await screen.findByText(/Moved forward 9 years, 5 months and 13 days for 2 photos/)).toBeTruthy();
  });

  it("a change elsewhere reads the list again and keeps the open group and its ticks", async () => {
    reviewEngine(engine);
    const props = { onClose: vi.fn(), onOther: vi.fn(), onCompareSidecar: vi.fn(), onOpenLarge: vi.fn(), onChanged: vi.fn(), onQueue: vi.fn() };
    const at = (refreshToken: number) => (
      <NoticeProvider>
        <NeedsReviewWindow {...props} refreshToken={refreshToken} />
      </NoticeProvider>
    );
    const view = render(at(0));
    const tick = (await screen.findAllByRole("checkbox"))[0] as HTMLInputElement;
    await waitFor(() => expect(tick).toBeChecked());
    fireEvent.click(tick);
    expect(tick).not.toBeChecked();
    const asked = engine.callsTo("review/list_review_groups").length;
    view.rerender(at(1));
    await waitFor(() => expect(engine.callsTo("review/list_review_groups").length).toBeGreaterThan(asked));
    await act(() => new Promise((r) => setTimeout(r, 50)));
    expect(tick.isConnected).toBe(true); // never blanked
    expect(tick).not.toBeChecked();
  });

  it("No idea asks for the date as a day, a month or a year", async () => {
    reviewEngine(engine, [{ ...groups[1], suggested: { value: "2016-03-02", precision: "day", source: "os", is_limit: true } }]);
    engine.on("review/get_date_review", (p) => ({ photo: photo(p.photo_id as number), issue: "nothing_says_when", question: "When?", why: "", suggested: null, answers: [], date_score: 12, date_level: 5, review_status: "Pending", flags: [], in_spot_check: false, sidecars: [], evidence: { dates_found: [] }, last_decision: null }));
    open({ queue: "no_idea" });
    expect(await screen.findByText("Do you know the date?")).toBeTruthy();
    expect(screen.getByText(/taken before 2 March 2016, when the files were saved/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Year" }));
    // the calendar opens near the photo's date (2016); two decades back, then keys: Enter picks the
    // year and never uses the date or moves to another group
    fireEvent.click(screen.getByRole("button", { name: "Earlier years" }));
    fireEvent.click(screen.getByRole("button", { name: "Earlier years" }));
    const y1996 = within(screen.getByRole("grid", { name: "Years" })).getByRole("gridcell", { name: "1996" });
    y1996.focus();
    fireEvent.keyDown(y1996, { key: "ArrowLeft" });
    fireEvent.keyDown(document.activeElement!, { key: "ArrowLeft" });
    fireEvent.keyDown(document.activeElement!, { key: "Enter" });
    expect(screen.getByLabelText("The date")).toHaveValue("1994");
    expect(engine.callsTo("review/set_taken_date")).toHaveLength(0);
    expect(screen.getByText("Do you know the date?")).toBeTruthy();
    fireEvent.click(await screen.findByRole("button", { name: "Use 1994 for 1 photo" }));
    await waitFor(() => expect(engine.callsTo("review/set_taken_date")[0]).toEqual({ photo_ids: [3], date: { value: "1994", precision: "year" } }));
  });

  it("notes files open side by side; without the sidebar a list picker chooses the list", async () => {
    reviewEngine(engine, []);
    engine.on("filters/get_node_filter", () => ({ version: 1, root: { type: "group", op: "and", children: [] }, include_in_review: true }));
    engine.on("filters/list_photos", () => page([photo(2)]));
    const props = open({ sidecars: true, showLists: true });
    expect(await screen.findByRole("tab", { name: "Needs review: Notes files disagree" })).toBeTruthy();
    fireEvent.click(await screen.findByRole("button", { name: "Compare" }));
    expect(props.onCompareSidecar).toHaveBeenCalledWith(2);
    fireEvent.change(screen.getByRole("combobox", { name: "List" }), { target: { value: "problems" } });
    expect(props.onQueue).toHaveBeenCalledWith("problems");
    key("Enter"); // nothing to accept: says so, never breaks
  });

  it("an empty list says so in the middle, and leads to the list where photos still wait", async () => {
    reviewEngine(engine, []);
    const props = open({ queue: "before_1900" });
    expect(await screen.findByRole("status", { name: "Nothing left to check here" })).toBeTruthy();
    expect(screen.getByText("2 photos still wait in Needs review.")).toBeTruthy();
    expect(screen.getByRole("tab", { name: "Needs review: Before 1900" })).toBeTruthy();
    expect(screen.getByText("Nothing to decide here")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Open Needs review (2)" }));
    expect(props.onQueue).toHaveBeenCalledWith("needs_review");
  });

  it("on a first start with no photos, says so and offers Import…", async () => {
    reviewEngine(engine, []);
    engine.on("review/get_review_counts", () => ({ ...COUNTS, needs_review: 0, problems: 0, total: 0 }));
    engine.on("filters/list_tree_nodes", () => page([{ node_ref: "library:all", label: "All photos", count: 0, has_children: false }]));
    const menu = vi.fn();
    window.addEventListener("pyphoto:menu", (e) => menu((e as CustomEvent<string>).detail));
    open({ queue: "needs_review" });
    expect(await screen.findByRole("status", { name: "No photos yet" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Import…" }));
    expect(menu).toHaveBeenCalledWith("file.import");
  });

  it("a date that is only a limit is shown as one, never as the date the photo gets", async () => {
    reviewEngine(engine, [groups[0]]);
    engine.on("review/list_review_photos", () =>
      page([{ photo: photo(1), current: null, will_get: { value: "2026-12-20", precision: "day", source: "os", is_limit: true }, date_score: 0, date_level: 5, flags: [] }]),
    );
    open({ queue: "needs_review" });
    expect(await screen.findByText("before 20 Dec 2026")).toBeTruthy();
    expect(screen.queryByText("20 Dec 2026")).toBeNull();
  });

  it("a group whose photos each have their own date offers each photo's own date, never one date for all", async () => {
    reviewEngine(engine, [{ ...groups[0], suggested: { value: "2020-03-08", precision: "day", source: "filename" }, question: "Is 8 March 2020 right?" }]);
    engine.on("review/list_review_photos", () =>
      page([1, 2].map((id) => ({ photo: photo(id), current: null, will_get: { value: id === 1 ? "2020-03-08" : "2021-07-14", precision: "day", source: "filename" }, date_score: 50, date_level: 3, flags: [] }))),
    );
    engine.on("review/set_taken_date", (p) => ({ changed: (p.photo_ids as number[]).length, failed: [] }));
    open({ queue: "needs_review" });
    expect(await screen.findByText("Are these dates right?")).toBeTruthy();
    expect(screen.queryByText("Is 8 March 2020 right?")).toBeNull();
    fireEvent.click(await screen.findByRole("button", { name: "Use each photo's own date for 2 photos" }));
    await waitFor(() => expect(engine.callsTo("review/set_taken_date")[0]).toEqual({ photo_ids: [1, 2], use_suggestion: true }));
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
    act(() => void fireEvent.keyDown(window, { key: "z", ctrlKey: true })); // Ctrl+Z: the app's undo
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

  it("with nothing to settle, says so in the middle and how many copies the imports left out", async () => {
    engine.on("merge/list_duplicate_groups", () => page([]));
    engine.on("filters/list_tree_nodes", () => page([{ node_ref: "library:all", label: "All photos", count: 66, has_children: false }]));
    const totals = (copies: number, already: number) => ({ copies_in_import: copies, already_in_archive: already });
    engine.on("imports/list_import_sessions", () => page([{ session_id: "a", totals: totals(3, 0) }, { session_id: "b", totals: totals(0, 2) }]));
    const menu = vi.fn();
    window.addEventListener("pyphoto:menu", (e) => menu((e as CustomEvent<string>).detail));
    open();
    expect(await screen.findByRole("status", { name: "Nothing left to check here" })).toBeTruthy();
    expect(await screen.findByText(/Your imports found 5 exact copies of photos already kept/)).toBeTruthy();
    expect(screen.getByText("Nothing to settle")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Settle 0 groups" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Open Import history" }));
    expect(menu).toHaveBeenCalledWith("file.import-history");
    fireEvent.click(screen.getByRole("button", { name: "Duplicate rules" }));
    expect(await screen.findByRole("button", { name: /Rules/, pressed: true })).toBeTruthy();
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
  it("Review › Needs review opens beside the sidebar, whose Needs review lists choose what it shows; the grid keys wait", async () => {
    reviewEngine(engine);
    engine.on("filters/list_tree_nodes", (p) =>
      p.tree === "library"
        ? page([{ node_ref: "library:all", label: "All photos", count: 3, has_children: false }])
        : page([
            { node_ref: "filter:4", label: "Level 4 dates", count: 16, has_children: false },
            { node_ref: "filter:9", label: "Problems", count: 77, has_children: false },
            { node_ref: "filter:11", label: "Duplicates", count: 0, has_children: false },
            { node_ref: "filter:13", label: "Underwater check", count: 1, has_children: false },
          ]),
    );
    engine.on("merge/list_duplicate_groups", () => page([]));
    engine.on("merge/get_duplicate_rules", () => RULES);
    render(<App />);
    await screen.findByRole("gridcell", { name: /IMG_1001/ });
    const side = (label: string) => within(screen.getByRole("navigation", { name: "Sidebar" })).getAllByRole("button", { name: new RegExp(`^${label}`) })[0];
    // There are no menus: Needs review opens from the sidebar's Review section.
    const openNeedsReview = async () => fireEvent.click(await waitFor(() => side("Needs review")));
    await openNeedsReview();
    const win = await screen.findByRole("dialog", { name: "Needs review" });
    await within(win).findByRole("button", { name: "Use 1987 for 2 photos" });
    expect(screen.getByRole("navigation", { name: "Sidebar" })).toBeTruthy(); // the sidebar stays
    key("f"); // F is Favourite in the grid; it must not reach it
    expect(engine.callsTo("ratings/toggle_favourite")).toHaveLength(0);
    // a Needs review list in the sidebar: shown in Needs review, camera batches first for Problems
    await waitFor(() => expect(side("Problems")).toBeTruthy());
    // the sidebar names the levels as the boards do: "4 Problems" is Level 4 dates
    fireEvent.click(side("Problems"));
    expect(await screen.findByRole("tab", { name: "Needs review: Problems" })).toBeTruthy();
    await waitFor(() => expect(engine.callsTo("review/list_review_groups").at(-1)).toMatchObject({ filter: { queue: "problems" }, group_by: "camera_batch" }));
    await waitFor(() => expect(side("Problems").parentElement?.className).toMatch(/active/));
    fireEvent.click(side("Dates that look wrong")); // the engine's Problems list: the same date list
    expect(screen.getByRole("tab", { name: "Needs review: Problems" })).toBeTruthy();
    fireEvent.click(side("Duplicates"));
    expect(await screen.findByRole("dialog", { name: "Duplicates" })).toBeTruthy();
    expect(screen.getByRole("tab", { name: "Needs review: Duplicates" })).toBeTruthy();
    expect(screen.queryByRole("dialog", { name: "Needs review" })).toBeNull();
    key("Escape");
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Duplicates" })).toBeNull());
    // Duplicate rules… lives inside Duplicates: its Rules button
    fireEvent.click(side("Duplicates"));
    fireEvent.click(within(await screen.findByRole("dialog", { name: "Duplicates" })).getAllByRole("button", { name: /Rules$/ })[0]);
    expect(await screen.findByRole("region", { name: "Duplicate rules" })).toBeTruthy();
    key("Escape");
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Duplicates" })).toBeNull());
    // any other sidebar node goes back to the photos
    await openNeedsReview();
    await screen.findByRole("dialog", { name: "Needs review" });
    const notReview = within(screen.getByRole("navigation", { name: "Sidebar" })).getByRole("button", { name: /^All photos/ });
    fireEvent.click(notReview);
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Needs review" })).toBeNull());
    // Underwater check opens the Underwater fix screen on the photos waiting for a check
    engine.on("filters/list_photos", (p) => page(p.filter && (p.page_size as number) === 500 ? [photo(3)] : [photo(1), photo(2), photo(3)]));
    await openNeedsReview();
    await screen.findByRole("dialog", { name: "Needs review" });
    fireEvent.click(side("Underwater check"));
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
