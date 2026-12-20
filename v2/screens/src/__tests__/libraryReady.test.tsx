/** Getting your library ready (CC-089): said while it runs, what came of it, once; nothing when nothing was given. */
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { JobStatus, LostMark } from "../api/types";
import { LibraryReady, lostWords, readyWords } from "../components/LibraryReady";
import { fakeEngine, type FakeEngine } from "../test/fakeEngine";
import { noteCall } from "../state/changes";

let engine: FakeEngine;
let jobs: JobStatus[];
const job = (extra: Partial<JobStatus>): JobStatus => ({
  job_id: 4, type: "prepare_library", state: "running", progress_done: 0, progress_total: 0, message: null, result: null, errors: [],
  created: "2026-12-19T10:00:00Z", started: "2026-12-19T10:00:00Z", finished: null, ...extra,
});
beforeEach(() => {
  localStorage.clear();
  engine = fakeEngine(1);
  engine.on("jobs/list_jobs", () => ({ items: jobs.slice(0, 1), next_cursor: "", total: jobs.length }));
  engine.on("jobs/get_job", () => jobs[0]);
  engine.on("merge/list_lost_marks", () => []);
});
afterEach(() => engine.restore());
const open = (show = vi.fn()) => render(<LibraryReady onShowPhotos={show} />);
const given = { photos: 13, stars: 13, labels: 1, tags: 0, favourites: 0, lost_marks: 0, waits_for_run_now: 0 };

describe("Getting your library ready", () => {
  it("says what it does with how far it is, then the result, and once closed never again", async () => {
    jobs = [job({ progress_done: 1200, progress_total: 3500 })];
    const first = open();
    expect(await screen.findByText(/1,200 of 3,500 photos looked at/)).toBeInTheDocument();
    expect(screen.getByRole("progressbar", { name: "Photos looked at" })).toHaveAttribute("aria-valuenow", "34");
    jobs = [job({ state: "succeeded", result: given })];
    expect(await screen.findByText(/Your library is ready\. 13 photos have their stars back, 1 photo has its colour label back/, undefined, { timeout: 3000 })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Close message" }));
    expect(screen.queryByText(/Your library is ready/)).toBeNull();
    first.unmount();
    open();
    await waitFor(() => expect(engine.callsTo("jobs/list_jobs")).toHaveLength(2));
    await act(() => new Promise((r) => setTimeout(r, 20)));
    expect(screen.queryByText(/Your library is ready/)).toBeNull();
  });

  it("says nothing when there was nothing to give, when it never ran, and after a stop", async () => {
    for (const list of [[], [job({ state: "succeeded", result: { ...given, stars: 0, labels: 0 } })], [job({ state: "interrupted" })]]) {
      jobs = list;
      const view = open();
      await act(() => new Promise((r) => setTimeout(r, 20)));
      expect(view.container).toBeEmptyDOMElement();
      view.unmount();
    }
  });

  it("names the photos an earlier version took stars from, and shows them", async () => {
    const lost: LostMark[] = [{ photo_id: 7, file_name: "BEACH.jpg", rating: "4", colour_label: "Red", written: "2026-12-01T10:00:00Z" }];
    engine.on("merge/list_lost_marks", () => lost);
    jobs = [job({ state: "succeeded", result: { ...given, lost_marks: 1 } })];
    const show = vi.fn();
    open(show);
    expect(await screen.findByText(/took stars or a label out of 1 photo file: BEACH\.jpg had 4 stars and the label Red\. Nothing was changed/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Show them" }));
    expect(JSON.stringify(show.mock.calls[0][0])).toContain('"photo_ids":[7]');
  });

  it("the number that waits for Run now is the number now: once all is written, the sentence goes (CC-091)", async () => {
    let photos = 432;
    engine.on("filewriter/get_pending_writes_summary", () => ({ photos, by_kind: {} }));
    jobs = [job({ state: "succeeded", result: { ...given, waits_for_run_now: 638 } })];
    open();
    expect(await screen.findByText(/Changes to 432 photos wait/)).toBeInTheDocument();
    photos = 0;
    act(() => noteCall("ratings/set_rating", {}));
    await waitFor(() => expect(screen.queryByText(/wait to be written/)).toBeNull());
    expect(screen.getByText(/13 photos have their stars back/)).toBeInTheDocument();
  });

  it("says once that photos dated 1900 became Date unknown, and shows them, also with nothing else to say (CC-091)", async () => {
    engine.on("review/list_made_old", () => [{ photo_id: 5, when: "2026-12-20T10:00:00Z" }, { photo_id: 6, when: "2026-12-20T10:00:00Z" }]);
    jobs = [];
    const show = vi.fn();
    const first = open(show);
    expect(await screen.findByText(/2 photos you had dated 1900 are now marked .Date unknown, old photo \(before 1950\)/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Show them" }));
    expect(JSON.stringify(show.mock.calls[0][0])).toContain('"photo_ids":[5,6]');
    fireEvent.click(screen.getByRole("button", { name: "Close message" }));
    first.unmount();
    const again = open();
    await waitFor(() => expect(engine.callsTo("review/list_made_old")).toHaveLength(2));
    await act(() => new Promise((r) => setTimeout(r, 20)));
    expect(again.container).toBeEmptyDOMElement();
  });

  it("words: the changes that wait for Run now; a rejected photo's rating", () => {
    expect(readyWords({ stars: 1 }, 2400)).toMatch(/1 photo has its stars back.*Changes to 2,400 photos wait to be written into the files/);
    expect(readyWords({})).toBe("");
    expect(lostWords([{ photo_id: 1, file_name: "A.jpg", rating: "-1", colour_label: null, written: "" }])).toBe("A.jpg had the rating -1");
  });
});
