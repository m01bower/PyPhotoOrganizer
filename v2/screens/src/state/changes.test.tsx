/**
 * The one way screens learn that something changed (state/changes.ts): from the calls themselves and from
 * jobs that end, whoever started them; small events stay small; the grid keeps its photos and selection.
 */
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { call } from "../api/client";
import { fakeEngine, photo, type FakeEngine } from "../test/fakeEngine";
import { changedBy, changedByJob, useLibraryChanges, type Topic } from "./changes";

const page = <T,>(items: T[]) => ({ items, next_cursor: "", total: items.length });
const job = (job_id: number, type: string, state: string) => ({ job_id, type, state, progress_done: 0, progress_total: null, message: null, result: null, errors: [], created: "", started: null, finished: null });

let engine: FakeEngine;
beforeEach(() => {
  localStorage.clear();
  engine = fakeEngine(3);
});
afterEach(() => engine.restore());

describe("what a call changed", () => {
  it("knows it from the call: reads and job starts change nothing, marks are only marks", () => {
    expect(changedBy("filters/list_photos")).toEqual([]);
    expect(changedBy("merge/preview_merge")).toEqual([]);
    expect(changedBy("imports/start_import")).toEqual([]);
    expect(changedBy("archive/approve_waiting_photos")).toEqual([]);
    expect(changedBy("filters/update_viewer_tab")).toEqual([]);
    expect(changedBy("ratings/set_rating")).toEqual(["marks"]);
    expect(changedBy("settings/set_feature")).toContain("settings");
    expect(changedBy("vault/restore_deleted_photos")).toEqual(["photos"]);
    expect(changedByJob("approve_staged")).toContain("photos");
    expect(changedByJob("some_new_job")).toContain("photos"); // a job nobody described counts
    expect(changedByJob("backup_database")).toEqual(["copies"]);
  });
});

describe("a screen that listens", () => {
  function Listener({ topics, heard }: { topics: Topic[]; heard: (t: Topic[]) => void }) {
    const handled = useLibraryChanges(topics, (t) => heard([...t]));
    return <button onClick={() => handled()}>handled</button>;
  }

  it("hears a burst of changes once, and not what it has read again itself", async () => {
    engine.on("vault/restore_deleted_photos", () => ({ changed: 1, failed: [] }));
    const heard = vi.fn();
    render(<Listener topics={["photos"]} heard={heard} />);
    await act(async () => {
      for (let i = 0; i < 5; i++) await call("vault/restore_deleted_photos", { photo_ids: [i] });
      await call("ratings/set_rating", { photo_ids: [1], rating: 3 });
    });
    await waitFor(() => expect(heard).toHaveBeenCalledTimes(1));
    expect(heard).toHaveBeenCalledWith(["photos"]);

    await act(async () => void (await call("vault/restore_deleted_photos", { photo_ids: [9] })));
    fireEvent.click(screen.getByText("handled"));
    await act(() => new Promise((r) => setTimeout(r, 400)));
    expect(heard).toHaveBeenCalledTimes(1);
  });

  it("hears a change made in another window of the app", async () => {
    const heard = vi.fn();
    render(<Listener topics={["photos"]} heard={heard} />);
    act(() => void window.dispatchEvent(new StorageEvent("storage", { key: "pyphoto.changed", newValue: JSON.stringify({ n: "1", topics: ["photos"] }) })));
    await waitFor(() => expect(heard).toHaveBeenCalledTimes(1));
  });
});

describe("Photo Review", () => {
  const cell = (id: number) => screen.findByRole("gridcell", { name: new RegExp(`IMG_${1000 + id}`) });

  it("shows the photos of a job nobody follows, and keeps the selection", async () => {
    let n = 3;
    let jobs = [job(4, "import", "succeeded")];
    engine.on("jobs/list_jobs", () => page(jobs));
    engine.on("filters/list_photos", () => page(Array.from({ length: n }, (_, i) => photo(i + 1))));
    engine.on("filters/list_tree_nodes", () => page([{ node_ref: "library:all", label: "All photos", count: n, has_children: false }]));
    engine.on("archive/approve_waiting_photos", () => 5);
    render(<App />);
    fireEvent.click(await cell(2));
    await waitFor(() => expect(engine.callsTo("jobs/list_jobs").length).toBeGreaterThan(0));
    const before = engine.callsTo("filters/list_photos").length;

    // an approval files a photo: the job is over before anyone asks about it
    n = 4;
    jobs = [job(5, "approve_staged", "succeeded"), ...jobs];
    await act(async () => void (await call("archive/approve_waiting_photos", { photo_ids: [4] })));
    expect(await screen.findByRole("gridcell", { name: /IMG_1004/ }, { timeout: 4000 })).toBeInTheDocument();
    await waitFor(() => expect(document.querySelector(".side-all")).toHaveTextContent(/All photos\s*4/));
    expect(await cell(2)).toHaveAttribute("aria-selected", "true");
    expect(engine.callsTo("filters/list_photos").length).toBeGreaterThan(before);
  });

  it("does not load the photos again for a star, nor for jobs that ended before it opened", async () => {
    engine.on("jobs/list_jobs", () => page([job(4, "import", "succeeded")]));
    render(<App />);
    fireEvent.click(await cell(1));
    await act(() => new Promise((r) => setTimeout(r, 500)));
    const before = engine.callsTo("filters/list_photos").length;
    await act(async () => void (await call("ratings/set_rating", { photo_ids: [1], rating: 4 })));
    await act(() => new Promise((r) => setTimeout(r, 600)));
    // the counts, the selection and the issue list are asked for; the photos themselves are not
    const grid = engine.callsTo("filters/list_photos").slice(before).filter((p) => !/"kind":/.test(JSON.stringify(p)));
    expect(grid).toEqual([]);
  });
});
