import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { JobStatus, Schedule, Utility } from "../api/types";
import { NoticeArea, NoticeProvider } from "../state/notices";
import { FakeError, fakeEngine, type FakeEngine } from "../test/fakeEngine";
import { UtilitiesWindow } from "./UtilitiesWindow";
import { useUtilitiesScreens } from "./useUtilitiesScreens";
import { resultWords, scheduleWords } from "./words";

const page = <T,>(items: T[]) => ({ items, next_cursor: "", total: items.length });

function util(key: Utility["utility"], name: string, group: Utility["group"], extra: Partial<Utility> = {}): Utility {
  return {
    utility: key, name, group, description: `${name} does its work.`, owner: "test", can_run: key !== "import_logs",
    can_schedule: !["import_logs", "purge_audit", "refresh_all_exports"].includes(key), has_preview: false, feature: null,
    last_job_id: null, last_run: null, last_state: null, found_problems: false, ...extra,
  };
}

function job(id: number, extra: Partial<JobStatus> = {}): JobStatus {
  return {
    job_id: id, type: "check_archive", state: "succeeded", progress_done: 10, progress_total: 10, message: null,
    result: { changed: 10, failed: [] }, errors: [], created: "2026-12-08T02:00:00Z", started: "2026-12-08T02:00:00Z",
    finished: "2026-12-08T05:12:00Z", ...extra,
  };
}

let engine: FakeEngine;
let schedules: Schedule[];
let utilities: Utility[];

beforeEach(() => {
  engine = fakeEngine();
  schedules = [];
  utilities = [
    util("import_logs", "Import logs", "Import"),
    util("rebuild_thumbnails", "Rebuild thumbnails", "Archive maintenance", {
      last_job_id: 7, last_run: "2026-12-08T02:00:00Z", last_state: "succeeded", found_problems: true,
    }),
    util("rename_archive_files", "Rename archive files", "Archive maintenance", { has_preview: true }),
    util("purge_audit", "Purge audit history", "Archive maintenance"),
    util("write_to_files", "Write changes to files", "Dates and places"),
    util("refresh_all_exports", "Refresh all exports", "Export and backup"),
  ];
  engine.on("utilities/list_utilities", () => page(utilities));
  engine.on("utilities/list_schedules", () => page(schedules));
  engine.on("jobs/get_job", (p) =>
    p.job_id === 7
      ? job(7, { errors: [{ id: 41, code: "EXTERNAL_FAILED", reason: "Missing: the file is not on disk Photos A any more." }] })
      : job(p.job_id as number, { type: "write_to_files", state: "running", progress_done: 42, progress_total: 100, message: "Writing" }),
  );
  engine.on("archive/preview_rename_archive_files", () => ({
    files_to_rename: 2, files_unchanged: 3, sample: [{ photo_id: 1, old_name: "IMG_4471.JPG", new_name: "2019-06-16_18-42-07.jpg" }],
  }));
  engine.on("archive/get_filename_template", () => ({ template: "{year}-{month}-{day}-{hour}{minute}{second}", placeholders: [] }));
  engine.on("archive/set_filename_template", (p) => ({ template: p.template as string, placeholders: [] }));
  engine.on("filewriter/preview_write_to_files", () => ({ files: 12, videos: 0, sidecars: 0, by_kind: { rating: 12 } }));
  engine.on("utilities/get_scheduler_status", () => ({ running: false, last_seen: null, running_job_id: null, waiting: [] }));
});

afterEach(() => engine.restore());

function show(extra: { start?: Utility["utility"]; onOpenImportHistory?: () => void } = {}) {
  render(
    <NoticeProvider>
      <UtilitiesWindow start={extra.start} onOpenImportHistory={extra.onOpenImportHistory ?? (() => undefined)} onClose={() => undefined} />
      <NoticeArea />
    </NoticeProvider>,
  );
}

describe("Utilities window", () => {
  it("lists Owners… at the foot, which opens Settings › Owners (26 Dec 2026)", async () => {
    const sent: string[] = [];
    const onMenu = (e: Event) => sent.push((e as CustomEvent<string>).detail);
    window.addEventListener("pyphoto:menu", onMenu);
    show();
    const list = await screen.findByRole("navigation", { name: "Utilities list" });
    fireEvent.click(within(list).getByRole("button", { name: /Owners…/ }));
    window.removeEventListener("pyphoto:menu", onMenu);
    expect(sent).toEqual(["settings.people"]);
  });

  it("lists the utilities in their groups, with the warning mark and the last run's problems", async () => {
    show({ start: "rebuild_thumbnails" });
    const list = await screen.findByRole("navigation", { name: "Utilities list" });
    expect(within(list).getByText("Archive maintenance")).toBeInTheDocument();
    expect(within(list).getByLabelText("The last run found problems")).toBeInTheDocument();
    expect(await screen.findByText(/Missing: the file is not on disk/)).toBeInTheDocument();
    expect(screen.getByText(/10 done, 1 problem/)).toBeInTheDocument();
    expect(screen.getByText("Only when you run it")).toBeInTheDocument();
  });

  it("Run now hands over and follows the run", async () => {
    engine.on("utilities/start_utility", () => 9);
    show({ start: "write_to_files" });
    expect(await screen.findByText(/12 files waiting to be written/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Run now/ }));
    await waitFor(() => expect(engine.callsTo("utilities/start_utility")).toEqual([{ utility: "write_to_files", options: {} }]));
    expect(await screen.findByRole("region", { name: "Running" })).toBeInTheDocument();
    expect(screen.getByText(/42 of 100/)).toBeInTheDocument();
    expect(await screen.findByText("Running 42%")).toBeInTheDocument();
  });

  it("controls that cannot act explain why when clicked", async () => {
    show({ start: "purge_audit" });
    await screen.findByRole("heading", { name: "Remove old change history" });
    fireEvent.click(screen.getByRole("button", { name: /Run now/ }));
    expect(await screen.findByText(/Choose the day/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Schedule…/ })).toBeNull(); // it is never scheduled, so it isn't offered
    expect(engine.callsTo("utilities/start_utility")).toEqual([]);
  });

  it("the rename preview shows a sample", async () => {
    show({ start: "rename_archive_files" });
    expect(await screen.findByText("IMG_4471.JPG")).toBeInTheDocument();
    expect(screen.getByText(/2 of 5 files change name/)).toBeInTheDocument();
  });

  it("the rename template is chosen from three and saved at once; the preview reads again", async () => {
    show({ start: "rename_archive_files" });
    const own = await screen.findByRole("radio", { name: "Date and time" });
    expect(own).toBeChecked();
    fireEvent.click(screen.getByRole("radio", { name: "Keep the original name" }));
    await waitFor(() => expect(engine.callsTo("archive/set_filename_template")).toEqual([{ template: "{original_name}" }]));
    await waitFor(() => expect(engine.callsTo("archive/preview_rename_archive_files").length).toBe(2));
  });

  it("Find similar photos asks where to look and passes it on", async () => {
    engine.on("utilities/start_utility", () => 9);
    engine.on("utilities/list_utilities", () => page([util("find_similar", "Find similar photos", "Archive maintenance")]));
    render(
      <NoticeProvider>
        <UtilitiesWindow start="find_similar" selectedIds={[4, 5]} onOpenImportHistory={() => undefined} onClose={() => undefined} />
        <NoticeArea />
      </NoticeProvider>,
    );
    fireEvent.click(await screen.findByRole("radio", { name: /The 2 selected photos/ }));
    fireEvent.click(screen.getByRole("button", { name: /Run now/ }));
    await waitFor(() =>
      expect(engine.callsTo("utilities/start_utility")).toEqual([{ utility: "find_similar", options: { scope: "photos", photo_ids: [4, 5] } }]),
    );
  });

  it("Find similar photos has the How alike slider, in words, and saves it (CC-073)", async () => {
    let similar = { on_import: true, time_window_seconds: 10, threshold_bits: 10 };
    engine.on("similar/get_similar_settings", () => similar);
    engine.on("similar/update_similar_settings", (p) => (similar = { ...similar, ...(p.changes as object) }));
    engine.on("utilities/list_utilities", () => page([util("find_similar", "Find similar photos", "Archive maintenance")]));
    render(
      <NoticeProvider>
        <UtilitiesWindow start="find_similar" selectedIds={[]} onOpenImportHistory={() => undefined} onClose={() => undefined} />
        <NoticeArea />
      </NoticeProvider>,
    );
    const slider = await screen.findByRole("slider", { name: "How alike" });
    await waitFor(() => expect(slider.getAttribute("aria-valuetext")).toBe("Alike (standard)"));
    expect(screen.getByText("Only near copies")).toBeInTheDocument();
    expect(screen.queryByText(/of 64|bits/)).toBeNull();
    fireEvent.change(slider, { target: { value: "0" } });
    fireEvent.blur(slider);
    await waitFor(() => expect(engine.callsTo("similar/update_similar_settings")[0]).toEqual({ changes: { threshold_bits: 4 } }));
    fireEvent.click(screen.getByRole("radio", { name: "1 minute" }));
    await waitFor(() => expect(engine.callsTo("similar/update_similar_settings")[1]).toEqual({ changes: { time_window_seconds: 60 } }));
  });

  it("a check's problems show the file and what is wrong, with a way to the photo", async () => {
    const shown: number[] = [];
    engine.on("jobs/get_job", (p) =>
      job(p.job_id as number, { errors: [{ id: 41, code: "NOT_FOUND", reason: "2009/11/26/a.jpg is missing" }], result: { changed: 0, checked: 10 } }),
    );
    render(
      <NoticeProvider>
        <UtilitiesWindow start="rebuild_thumbnails" onShowPhoto={(id) => shown.push(id)} onOpenImportHistory={() => undefined} onClose={() => undefined} />
      </NoticeProvider>,
    );
    expect(await screen.findByText("2009/11/26/a.jpg")).toBeInTheDocument();
    expect(screen.getByText("Missing")).toBeInTheDocument();
    expect(screen.getByText("9 files fine, 1 problem")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Show the photo" }));
    expect(shown).toEqual([41]);
  });

  it("a failed start is explained in plain words", async () => {
    engine.on("utilities/start_utility", () => {
      throw new FakeError(412, "PRECONDITION_FAILED", "Rebuild thumbnails cannot be started from here yet");
    });
    show({ start: "rebuild_thumbnails" });
    await screen.findByRole("heading", { name: "Rebuild thumbnails" });
    fireEvent.click(screen.getByRole("button", { name: /Run now/ }));
    expect(await screen.findByText(/cannot be started from here yet/)).toBeInTheDocument();
  });

  it("Schedule… saves every Sunday at 02:00 and the list shows it", async () => {
    engine.on("utilities/create_schedule", (p) => {
      const spec = p.spec as Schedule;
      schedules = [{ ...spec, schedule_id: 1, next_run: "2026-12-20T02:00:00Z", last_run: null, last_job_id: null, last_state: null }];
      return schedules[0];
    });
    show({ start: "rename_archive_files" });
    await screen.findByRole("heading", { name: "Rename archive files" });
    fireEvent.click(screen.getByRole("button", { name: /Schedule…/ }));
    const dialog = await screen.findByRole("dialog", { name: /Schedule Rename archive files/ });
    fireEvent.click(within(dialog).getByLabelText(/On these days/));
    fireEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(engine.callsTo("utilities/create_schedule")).toHaveLength(1));
    expect(engine.callsTo("utilities/create_schedule")[0].spec).toMatchObject({
      utility: "rename_archive_files", days: [6], day_of_month: null, time_of_day: "02:00", enabled: true,
    });
    expect(await screen.findAllByText("Every Sunday at 02:00")).not.toHaveLength(0);
    fireEvent.click(screen.getByRole("button", { name: /^Schedules/ }));
    expect(await screen.findByText(/scheduler service is not running/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Turn off" })).toBeInTheDocument();
  });

  it("Import logs opens Import history", async () => {
    const open = vi.fn();
    show({ start: "import_logs", onOpenImportHistory: open });
    fireEvent.click(await screen.findByRole("button", { name: "Open Import history" }));
    expect(open).toHaveBeenCalled();
  });
});

describe("the scheduler notice at start", () => {
  function Host() {
    const u = useUtilitiesScreens([], () => undefined);
    return <>{u.element}</>;
  }

  it("says when the service is not running and work waits, with Run now", async () => {
    engine.on("utilities/get_scheduler_status", () => ({
      running: false, last_seen: null, running_job_id: null, waiting: [{ utility: "write_to_files", count: 1240 }],
    }));
    engine.on("utilities/start_utility", () => 3);
    render(
      <NoticeProvider>
        <Host />
        <NoticeArea />
      </NoticeProvider>,
    );
    expect(await screen.findByText(/not running: 1,240 photos wait to be written/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Run now" }));
    await waitFor(() => expect(engine.callsTo("utilities/start_utility")).toHaveLength(1));
  });
});

describe("schedule words", () => {
  it("reads like the board", () => {
    const base = { time_of_day: "02:00", enabled: true, day_of_month: null };
    expect(scheduleWords({ ...base, days: [0, 1, 2, 3, 4, 5, 6] })).toBe("Every night at 02:00");
    expect(scheduleWords({ ...base, days: [6] })).toBe("Every Sunday at 02:00");
    expect(scheduleWords({ ...base, days: [0, 2] })).toBe("Mon and Wed at 02:00");
    expect(scheduleWords({ ...base, days: [], day_of_month: 1 })).toBe("The 1st of each month at 02:00");
  });
});

describe("a fresh library", () => {
  it("with no archive disk, says so on a utility that works on the archive, and Run now says why instead of running", async () => {
    engine.on("storage/list_storage_roots", () => page([]));
    engine.on("utilities/start_utility", () => 3);
    const onOpenDisks = vi.fn();
    render(
      <NoticeProvider>
        <UtilitiesWindow start="rename_archive_files" onOpenImportHistory={() => undefined} onOpenDisks={onOpenDisks} onClose={() => undefined} />
        <NoticeArea />
      </NoticeProvider>,
    );
    expect(await screen.findByText("No archive disk yet")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Run now/ }));
    expect(await screen.findAllByText(/There is no archive disk yet, so there are no photos for this to work on/)).toHaveLength(2);
    expect(engine.callsTo("utilities/start_utility")).toEqual([]);
    fireEvent.click(screen.getByRole("button", { name: /Archive and disks…/ }));
    expect(onOpenDisks).toHaveBeenCalled();
  });

  it("Import points to the Import window, and Schedule… says why it cannot be scheduled from here", async () => {
    utilities = [util("import", "Import", "Import"), ...utilities];
    engine.on("storage/list_storage_roots", () => page([{ root_id: 1, kind: "archive", name: "Archive" }]));
    const onOpenImport = vi.fn();
    render(
      <NoticeProvider>
        <UtilitiesWindow start="import" onOpenImportHistory={() => undefined} onOpenImport={onOpenImport} onClose={() => undefined} />
        <NoticeArea />
      </NoticeProvider>,
    );
    fireEvent.click(await screen.findByRole("button", { name: "Open Import…" }));
    expect(onOpenImport).toHaveBeenCalled();
    expect(screen.queryByRole("button", { name: /Run now/ })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Schedule…/ }));
    expect(await screen.findByText(/Import runs from the Import window/)).toBeInTheDocument();
    expect(screen.queryByText("No archive disk yet")).not.toBeInTheDocument();
    // Spec 7's list has no Import utility: it is not listed (only reachable when opened on it, as here).
    const list = screen.getByRole("navigation", { name: "Utilities list" });
    expect(within(list).queryByRole("button", { name: /^Import$/ })).toBeNull();
    expect(within(list).getByRole("button", { name: /Import logs/ })).toBeInTheDocument();
  });

  it("Rename says there is nothing to rename when every name already follows the template", async () => {
    engine.on("archive/preview_rename_archive_files", () => ({ files_to_rename: 0, files_unchanged: 66, sample: [] }));
    show({ start: "rename_archive_files" });
    expect(await screen.findByText(/0 of 66 files change name/)).toBeInTheDocument();
    expect(screen.getByText(/Every file already has its name from this template/)).toBeInTheDocument();
    expect(document.querySelector(".ut-sample")).toBeNull();
  });

  it("words what Find similar photos and Location suggestions found", () => {
    expect(resultWords(job(1, { type: "find_similar", result: { changed: 1, failed: [], groups_found: 1 } })).text).toBe(
      "1 new group of similar photos found",
    );
    expect(resultWords(job(1, { type: "find_similar", result: { changed: 0, failed: [], groups_found: 0 } })).text).toBe("No new similar photos found");
    expect(resultWords(job(1, { type: "location_suggestions", result: { changed: 0, failed: [], suggested: 0 } })).text).toBe(
      "No new positions suggested",
    );
  });
});
