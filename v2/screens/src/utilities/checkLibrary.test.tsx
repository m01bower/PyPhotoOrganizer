/** Check my library, the Advanced group and Apply rotations' warning (CC-079). */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import type { JobStatus, Utility } from "../api/types";
import { NoticeArea, NoticeProvider } from "../state/notices";
import { fakeEngine, type FakeEngine } from "../test/fakeEngine";
import { UtilitiesWindow } from "./UtilitiesWindow";

const page = <T,>(items: T[]) => ({ items, next_cursor: "", total: items.length });
const util = (key: Utility["utility"], name: string, group: Utility["group"], description: string, extra: Partial<Utility> = {}): Utility => ({
  utility: key, name, group, description, owner: "test", can_run: true, can_schedule: true, has_preview: false, feature: null,
  last_job_id: null, last_run: null, last_state: null, found_problems: false, ...extra,
});

const LINES = [
  { check: "files", name: "Files are safe", outcome: "found", summary: "12 files checked and safe" },
  { check: "in_files", name: "Your changes are in the files", outcome: "found", summary: "Checked" },
  { check: "live_photos", name: "Live Photos are paired", outcome: "not_available", summary: "Not available yet: this version of the app does not pair Live Photos." },
  { check: "complete", name: "Nothing missing, nothing extra", outcome: "all_good", summary: "Every photo has its file" },
  { check: "counts", name: "Counts agree", outcome: "all_good", summary: "40 counts compared" },
];
const FINDINGS = [
  { finding_id: "disk:1", check: "files", kind: "disk_not_connected", title: "The disk with your PhotoVault folder isn't connected",
    detail: "3,321 photos on it could not be checked.", count: 3321, photo_ids: [], examples: [], fix: null,
    what_to_do: "Plug in the disk that holds your PhotoVault folder, then check again." },
  { finding_id: "in_files:dates", check: "in_files", kind: "dates_not_sent", title: "2 accepted dates were never written into the files",
    detail: "You accepted these dates, but the files were never asked to hold them.", count: 2, photo_ids: [5, 6], examples: [],
    fix: "Write them into the files", what_to_do: null },
];

function job(extra: Partial<JobStatus> = {}): JobStatus {
  return {
    job_id: 7, type: "check_archive", state: "succeeded", progress_done: 5, progress_total: 5, message: null,
    result: { changed: 0, failed: [], checks: LINES, findings: FINDINGS, all_good: false }, errors: [],
    created: "2026-12-08T02:00:00Z", started: "2026-12-08T02:00:00Z", finished: "2026-12-08T02:01:00Z", ...extra,
  };
}

let engine: FakeEngine;
beforeEach(() => {
  engine = fakeEngine();
  engine.on("utilities/list_utilities", () =>
    page([
      util("check_archive", "Check my library", "Archive maintenance", "Checks that your files are safe.", { last_job_id: 7, last_state: "succeeded", last_run: "2026-12-08T02:00:00Z" }),
      util("write_to_files", "Write changes to files", "Dates and places", "Writes."),
      util("apply_rotations", "Apply rotations", "Advanced", "WARNING: Makes a new copy of each photo with the turn drawn in. Most people never need this."),
    ]),
  );
  engine.on("utilities/list_schedules", () => page([]));
  engine.on("jobs/get_job", () => job());
  engine.on("edits/preview_apply_rotations", () => ({ files: 3, quarter_turns: 2, straightens: 1, sample: [] }));
  engine.on("filewriter/preview_write_to_files", () => ({ files: 0, videos: 0, sidecars: 0, by_kind: {} }));
});
afterEach(() => engine.restore());

function show(start: Utility["utility"], shown: number[] = []) {
  render(
    <NoticeProvider>
      <UtilitiesWindow start={start} onShowPhoto={(id) => shown.push(id)} onOpenImportHistory={() => undefined} onClose={() => undefined} />
      <NoticeArea />
    </NoticeProvider>,
  );
}

describe("Check my library", () => {
  it("ticks every check, Check all runs them all, and Check runs only the ticked ones", async () => {
    engine.on("utilities/start_utility", () => 8);
    show("check_archive");
    await screen.findByRole("heading", { name: "Check my library" });
    expect(screen.queryByRole("button", { name: /Run now/ })).toBeNull();
    const choices = screen.getByRole("region", { name: "What to check" });
    for (const name of ["Files are safe", "Your changes are in the files", "Live Photos are paired", "Nothing missing, nothing extra", "Counts agree"])
      expect(within(choices).getByRole("checkbox", { name: new RegExp(name) })).toBeChecked();
    fireEvent.click(screen.getByRole("button", { name: /Check all/ }));
    await waitFor(() => expect(engine.callsTo("utilities/start_utility")).toHaveLength(1));
    expect(engine.callsTo("utilities/start_utility")[0]).toEqual({
      utility: "check_archive", options: { checks: ["files", "in_files", "live_photos", "complete", "counts"] },
    });
    fireEvent.click(within(choices).getByRole("checkbox", { name: /Counts agree/ }));
    fireEvent.click(within(choices).getByRole("checkbox", { name: /Live Photos are paired/ }));
    fireEvent.click(screen.getByRole("button", { name: /^Check$/ }));
    await waitFor(() => expect(engine.callsTo("utilities/start_utility")).toHaveLength(2));
    expect(engine.callsTo("utilities/start_utility")[1].options).toEqual({ checks: ["files", "in_files", "complete"] });
  });

  it("reports in plain words: each finding, Fix it where the app can, what to do where it cannot", async () => {
    engine.on("dates/start_library_fix", () => ({ finding_id: "in_files:dates", done: true, job_id: 9, message: "Writing 2 photos into their files." }));
    const shown: number[] = [];
    show("check_archive", shown);
    const report = await screen.findByRole("region", { name: "What the check found" });
    expect(within(report).getByText("2 things to look at")).toBeInTheDocument();
    expect(within(report).getByText(/Not available yet/)).toBeInTheDocument();
    const disk = within(report).getByText("The disk with your PhotoVault folder isn't connected").closest("li")!;
    expect(within(disk).queryByRole("button", { name: /Fix it/ })).toBeNull();
    expect(disk).toHaveTextContent("What to do: Plug in the disk");
    const dates = within(report).getByText(/2 accepted dates were never written/).closest("li")!;
    fireEvent.click(within(dates).getByRole("button", { name: "Show the first photo" }));
    expect(shown).toEqual([5]);
    fireEvent.click(within(dates).getByRole("button", { name: /Fix it/ }));
    await waitFor(() => expect(engine.callsTo("dates/start_library_fix")).toEqual([{ job_id: 7, finding_id: "in_files:dates" }]));
    expect(await within(dates).findByText("Writing 2 photos into their files.")).toBeInTheDocument();
  });

  it("says All good when nothing was found", async () => {
    engine.on("jobs/get_job", () => job({ result: { changed: 0, failed: [], checks: LINES.map((l) => ({ ...l, outcome: "all_good" })), findings: [], all_good: true } }));
    show("check_archive");
    const report = await screen.findByRole("region", { name: "What the check found" });
    expect(within(report).getByRole("status")).toHaveTextContent("All good");
    expect(screen.getAllByText("All good")).toHaveLength(2);                   // the report and the Result line
  });
});

describe("Apply rotations in Advanced", () => {
  it("sits in its own Advanced group with a visible WARNING: label", async () => {
    show("apply_rotations");
    const list = await screen.findByRole("navigation", { name: "Utilities list" });
    const names = [...list.querySelectorAll(".ut-group-name")].map((g) => g.textContent);
    expect(names[names.length - 1]).toBe("Advanced");
    const label = await screen.findByText("WARNING:");
    expect(label.tagName).toBe("STRONG");
    expect(label.parentElement).toHaveTextContent("WARNING: Makes a new copy of each photo with the turn drawn in. Most people never need this.");
  });

  it("asks first: Cancel runs nothing, Continue runs it, and the straightened words show", async () => {
    engine.on("utilities/start_utility", () => 8);
    show("apply_rotations");
    await screen.findByRole("heading", { name: "Apply rotations" });
    fireEvent.click(screen.getByRole("button", { name: /Run now/ }));
    const warn = await screen.findByRole("dialog", { name: "Before Apply rotations" });
    expect(warn).toHaveTextContent(/new copy of each photo/);
    expect(warn).toHaveTextContent(/original is kept in revisions/);
    expect(warn).toHaveTextContent(/use Export instead/);
    expect(await within(warn).findByText(/These photos will be redrawn level\. The corners are cut a little/)).toBeInTheDocument();
    expect(warn).toHaveTextContent(/may no longer be recognised as the same picture/);
    fireEvent.click(within(warn).getByRole("button", { name: "Cancel" }));
    expect(engine.callsTo("utilities/start_utility")).toEqual([]);
    fireEvent.click(screen.getByRole("button", { name: /Run now/ }));
    fireEvent.click(within(await screen.findByRole("dialog", { name: "Before Apply rotations" })).getByRole("button", { name: "Continue" }));
    await waitFor(() => expect(engine.callsTo("utilities/start_utility")).toHaveLength(1));
  });
});
