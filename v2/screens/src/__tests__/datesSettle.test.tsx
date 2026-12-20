/**
 * Setting dates on old photos (a year or a month and year from the folder): a date set in a filtered view
 * such as Needs a date takes the photo out of it at once, the counts drop and the next photo is shown; a
 * year picked from the folder name stays after looking at another photo; with several photos selected,
 * Use the suggested dates gives each photo its own date and says plainly what it skipped. Quick review (where
 * photos whose own dates agree wait, CC-066) accepts every suggested date with one button.
 */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { NeedsReviewWindow } from "../review/NeedsReviewWindow";
import { NoticeArea, NoticeProvider } from "../state/notices";
import type { PhotoSummary, TakenDate } from "../api/types";
import { suggestedWords } from "../components/IssuesBox";
import { nextInView } from "../state/useSelectionPrune";
import { detail, fakeEngine, photo, type FakeEngine } from "../test/fakeEngine";

const page = <T,>(items: T[]) => ({ items, next_cursor: "", total: items.length });
const FOLDER_YEAR: TakenDate = { value: "1967", precision: "year", source: "folder" };

let engine: FakeEngine;
beforeEach(() => {
  localStorage.clear();
  engine = fakeEngine(9);
});
afterEach(() => engine.restore());

const cell = (id: number) => screen.getByRole("gridcell", { name: new RegExp(`IMG_${1000 + id}`) });
const queryCell = (id: number) => screen.queryByRole("gridcell", { name: new RegExp(`IMG_${1000 + id}`) });

/** Old photos 1 to 3 have only clues: a folder year (and photos 1 and 2 a month from the file name). The
 * engine keeps their dates as the real one does: a date set clears the photo's date questions. `onlyUndated`
 * is the Needs a date view: the grid lists only the photos still without a date of their own. */
function oldPhotos(onlyUndated: boolean) {
  const taken = new Map<number, TakenDate | null>();
  for (let i = 1; i <= 9; i++) taken.set(i, i <= 3 ? null : photo(i).taken);
  const undated = () => [...taken].filter(([, t]) => t === null).map(([id]) => id);
  const summary = (id: number): PhotoSummary => photo(id, { taken: taken.get(id) ?? null, has_issue: taken.get(id) === null });
  const suggestion = (id: number): TakenDate | null => (id === 3 ? null : { value: `195${id}-07`, precision: "month", source: "filename" });

  engine.on("filters/list_photos", (p) => {
    const only = (p.filter as { root?: { items?: { node: { kind?: string; photo_ids?: number[] } }[] } } | null)?.root?.items
      ?.map((i) => i.node)
      .find((n) => n.kind === "photo_ids")?.photo_ids;
    const ids = (onlyUndated ? undated() : [...taken.keys()]).filter((id) => !only || only.includes(id));
    return page(ids.map(summary));
  });
  engine.on("filters/list_tree_nodes", (p) =>
    p.tree === "needs_review"
      ? page([{ node_ref: "filter:1", label: "Needs a date", count: undated().length, has_children: false }])
      : page([{ node_ref: "library:all", label: "All photos", count: 9, has_children: false }]),
  );
  engine.on("filters/get_photo", (p) => {
    const id = p.photo_id as number;
    return detail(summary(id), { issues: taken.get(id) === null ? ["partial_date", "impossible_date"] : [] });
  });
  engine.on("review/get_date_review", (p) => {
    const id = p.photo_id as number;
    const s = suggestion(id);
    return {
      issue: "clues_only",
      question: "Is this right?",
      why: "The photo has no date of its own, only clues.",
      flags: ["impossible_date"],
      suggested: s,
      answers: [
        ...(s ? [{ evidence_id: 10 + id, date: s, label: "Date in the file name", is_suggestion: true }] : []),
        { evidence_id: 20 + id, date: FOLDER_YEAR, label: "Folder name", is_suggestion: false },
      ],
    };
  });
  engine.on("review/set_taken_date", (p) => {
    const ids = p.photo_ids as number[];
    if (p.evidence_id) {
      const id = ids[0];
      taken.set(id, p.evidence_id === 20 + id ? { ...FOLDER_YEAR, source: "operator" } : { ...suggestion(id)!, source: "operator" });
      return { changed: 1, failed: [] };
    }
    const failed = [];
    let changed = 0;
    for (const id of ids) {
      const s = suggestion(id);
      if (!s) failed.push({ id, code: "CONFLICT", reason: "there is no suggested date" });
      else {
        taken.set(id, { ...s, source: "operator" });
        changed++;
      }
    }
    return { changed, failed };
  });
  return taken;
}

/** Pick the folder's year in the Issues box and use it. */
async function useFolderYear() {
  const box = await screen.findByRole("region", { name: "Issues" });
  fireEvent.click(await within(box).findByRole("radio", { name: /1967, month not known.*Folder name/ }));
  fireEvent.click(within(box).getByRole("button", { name: "Use 1967, month not known" }));
}

const sideCount = async (name: RegExp) =>
  (await within(screen.getByRole("navigation", { name: "Sidebar" })).findByRole("button", { name })).querySelector(".count")?.textContent;

describe("a date set on an old photo", () => {
  it("in Needs a date: the photo leaves the grid at once, the count drops and the next photo is shown", async () => {
    oldPhotos(true);
    render(<App />);
    fireEvent.click(await screen.findByRole("gridcell", { name: /IMG_1001/ }));
    await waitFor(async () => expect(await sideCount(/^Needs a date/)).toBe("3"));
    await useFolderYear();

    expect(engine.callsTo("review/set_taken_date").at(-1)).toEqual({ photo_ids: [1], evidence_id: 21 });
    await waitFor(() => expect(queryCell(1)).toBeNull());
    await waitFor(async () => expect(await sideCount(/^Needs a date/)).toBe("2"));
    await waitFor(() => expect(cell(2)).toHaveAttribute("aria-selected", "true"));
    expect(await screen.findByText("Date set to 1967, month not known")).toBeInTheDocument();
  });

  it("a year picked from the folder name stays after looking at another photo", async () => {
    oldPhotos(false);
    render(<App />);
    fireEvent.click(await screen.findByRole("gridcell", { name: /IMG_1001/ }));
    await useFolderYear();
    await waitFor(() => expect(screen.queryByRole("region", { name: "Issues" })).toBeNull());

    fireEvent.click(cell(5));
    await waitFor(() => expect(document.querySelector(".details .big")).not.toHaveTextContent("1967"));
    fireEvent.click(cell(1));
    await waitFor(() => expect(document.querySelector(".details .big")).toHaveTextContent("1967, month not known"));
    // the folded Date section (CC-073) opens to say where the date came from
    const date = within(document.querySelector(".details") as HTMLElement).getByRole("button", { name: "Date" });
    if (date.getAttribute("aria-expanded") === "false") fireEvent.click(date);
    expect(await screen.findByText(/You gave this date/)).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Issues" })).toBeNull();
  });
});

describe("Use the suggested dates with several photos selected", () => {
  it("asks for each photo's own suggestion (no one date for all) and names the photos it skipped", async () => {
    const taken = oldPhotos(false);
    render(<App />);
    fireEvent.click(await screen.findByRole("gridcell", { name: /IMG_1001/ }));
    fireEvent.click(cell(3), { shiftKey: true });
    const use = await screen.findByRole("button", { name: "Use the suggested dates for 3 photos" });
    fireEvent.click(use);

    await waitFor(() => expect(engine.callsTo("review/set_taken_date")).toHaveLength(1));
    const sent = engine.callsTo("review/set_taken_date")[0];
    expect(sent).toEqual({ photo_ids: [1, 2, 3], use_suggestion: true });
    expect(taken.get(1)).toEqual({ value: "1951-07", precision: "month", source: "operator" });
    expect(taken.get(2)).toEqual({ value: "1952-07", precision: "month", source: "operator" });
    expect(await screen.findByText("Set 2 dates. 1 photo had no suggested date and was left as it was.")).toBeInTheDocument();
    // asked again: only photo 3 (no suggestion) still has its date questions
    expect(await screen.findByRole("button", { name: "Use the suggested dates for 1 photo" })).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Issues" })).toHaveTextContent("1 of 3 photos have issues");
  });

  it("says what it did in plain words", () => {
    const none = { reason: "there is no suggested date" };
    expect(suggestedWords(8, [none, none])).toBe("Set 8 dates. 2 photos had no suggested date and were left as they were.");
    expect(suggestedWords(1, [])).toBe("Set 1 date.");
    expect(suggestedWords(0, [{ reason: "photo not found" }])).toBe("Set 0 dates. 1 photo could not be changed.");
  });
});

describe("the next photo after the selection leaves the view", () => {
  it("is the one after it in the order shown before, else the one before", () => {
    expect(nextInView([1, 2, 3, 4], [2, 3, 4], 1, new Set([1]))).toBe(2);
    expect(nextInView([1, 2, 3, 4], [1, 2, 3], 4, new Set([4]))).toBe(3);
    expect(nextInView([1, 2, 3, 4], [4], 2, new Set([1, 2, 3]))).toBe(4);
    expect(nextInView([1, 2], [], 1, new Set([1, 2]))).toBeNull();
  });
});

describe("Quick review: Accept all suggested dates", () => {
  it("accepts every photo in the list with its own date in one call, and the list empties", async () => {
    let waiting = [11, 12, 13];
    const counts = () => ({ quick_review: waiting.length, needs_review: 0, problems: 0, no_idea: 0, before_1900: 0, spot_check: 0, total: waiting.length });
    engine.on("review/get_review_counts", counts);
    engine.on("review/list_review_groups", () =>
      page(waiting.length ? [{ group_id: "folder:1", group_by: "folder", heading: "Old Pictures › 1957", photo_count: waiting.length, suggested: null, question: "Is this right?", lowest_score: 70, folder_reliability: null, shift: null }] : []),
    );
    engine.on("review/list_review_photos", () =>
      page(waiting.map((id) => ({ photo: photo(id), current: null, will_get: { value: "1957-07", precision: "month", source: "iptc" }, date_score: 70, date_level: 2, flags: [] }))),
    );
    engine.on("review/get_date_review", (p) => ({ photo: photo(p.photo_id as number), issue: "quick_look", question: "Is July 1957 right?", why: "3 dates in the file agree", suggested: null, answers: [], date_score: 70, date_level: 2, review_status: "Pending", flags: [], in_spot_check: false, sidecars: [], evidence: {}, last_decision: null }));
    engine.on("review/set_taken_date", (p) => {
      const ids = p.photo_ids as number[];
      waiting = waiting.filter((id) => !ids.includes(id) || id === 13);
      return { changed: 2, failed: [{ id: 13, code: "CONFLICT", reason: "there is no suggested date" }] };
    });
    const onChanged = vi.fn();
    render(
      <NoticeProvider>
        <NeedsReviewWindow queue="quick_review" onClose={vi.fn()} onOther={vi.fn()} onCompareSidecar={vi.fn()} onOpenLarge={vi.fn()} onChanged={onChanged} onQueue={vi.fn()} />
        <NoticeArea />
      </NoticeProvider>,
    );
    fireEvent.click(await screen.findByRole("button", { name: "Accept all 3 suggested dates" }));
    await waitFor(() => expect(engine.callsTo("review/set_taken_date")).toHaveLength(1));
    expect(engine.callsTo("review/set_taken_date")[0]).toEqual({ photo_ids: [11, 12, 13], use_suggestion: true });
    expect(await screen.findByText("Set 2 dates. 1 photo had no suggested date and was left as it was.")).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "Accept the suggested date" })).toBeInTheDocument();
    expect(onChanged).toHaveBeenCalled();
  });
});
