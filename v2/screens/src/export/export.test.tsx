import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import type { CheckOut, ExportPreview } from "../api/types";
import { NoticeArea, NoticeProvider } from "../state/notices";
import { fakeEngine, photo, type FakeEngine } from "../test/fakeEngine";
import { CheckOutsWindow } from "./CheckOutsWindow";
import { ExportDialog } from "./ExportDialog";

const page = <T,>(items: T[]) => ({ items, next_cursor: "", total: items.length });

const PREVIEW: ExportPreview = {
  photos: 1,
  files: 2,
  warnings: ["Edits made in Lightroom stay in its catalog"],
  sample: [{ photo_id: 1, image_action: "copy_raw_untouched", sidecars: [{ name: "IMG_1.xmp", action: "updated" }], warnings: [] }],
};

function checkOut(id: number, status: CheckOut["status"], extra: Partial<CheckOut> = {}): CheckOut {
  return {
    check_out_id: id, photo: photo(id), status, mode: "enriched", checked_out: "2026-11-20T10:00:00Z",
    checked_in: null, destination_name: "Lightroom out", outcome: null, changes: 0, has_conflict: false, ...extra,
  };
}

let engine: FakeEngine;
beforeEach(() => {
  engine = fakeEngine(3);
  engine.on("checkout/get_sidecar_formats", () => ["xmp"]);
  engine.on("checkout/preview_export", () => PREVIEW);
});
afterEach(() => engine.restore());

describe("export dialog", () => {
  it("shows what goes out and exports with check-out to the typed folder", async () => {
    engine.on("checkout/start_export", () => 41);
    engine.on("jobs/get_job", () => ({ job_id: 41, type: "export_photos", state: "succeeded", progress_done: 1, progress_total: 1,
      message: null, result: { changed: 1, failed: [], files: 2 }, errors: [], created: "", started: null, finished: null }));
    let shown = false;
    render(
      <NoticeProvider>
        <ExportDialog photoIds={[1]} onClose={() => undefined} onShowCheckOuts={() => (shown = true)} />
        <NoticeArea />
      </NoticeProvider>,
    );
    expect(await screen.findByText("IMG_1.xmp: updated with the archive's knowledge")).toBeInTheDocument();
    expect(screen.getByText("Edits made in Lightroom stay in its catalog")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Check out 1 photo" }));
    expect(await screen.findByText(/Choose the folder|Type the folder/)).toBeInTheDocument();
    expect(engine.callsTo("checkout/start_export")).toEqual([]);
    fireEvent.change(screen.getByLabelText("Folder"), { target: { value: "/media/Photos/Lightroom in" } });
    fireEvent.click(screen.getByRole("button", { name: "Check out 1 photo" }));
    await waitFor(() => expect(shown).toBe(true));
    expect(engine.callsTo("checkout/start_export")).toEqual([
      { photo_ids: [1], destination: "/media/Photos/Lightroom in", mode: "enriched", check_out: true, sidecar_formats: ["xmp"] },
    ]);
  });

  it("explains instead of exporting when nothing is selected", async () => {
    render(
      <NoticeProvider>
        <ExportDialog photoIds={[]} onClose={() => undefined} onShowCheckOuts={() => undefined} />
        <NoticeArea />
      </NoticeProvider>,
    );
    fireEvent.click(screen.getByRole("button", { name: "Check out 0 photos" }));
    expect(await screen.findByText(/Select the photos to export first/)).toBeInTheDocument();
  });
});

describe("checked-out photos", () => {
  it("lists check-outs, shows what came back and approves the one in review", async () => {
    let items = [checkOut(2, "Out"), checkOut(1, "In review", { checked_in: "2026-12-01T18:30:00Z", outcome: "metadata_changed", changes: 1, has_conflict: true })];
    engine.on("checkout/list_check_outs", () => page(items));
    engine.on("checkout/list_check_in_changes", () => page([{ field: "Date", old: "2019-06-14", new: "2019-06-15", conflict: true }]));
    engine.on("checkout/approve_check_in", (p) => {
      items = items.map((c) => ((p.check_out_ids as number[]).includes(c.check_out_id) ? { ...c, status: "Accepted" as const } : c));
      return { changed: 1, failed: [] };
    });
    engine.on("checkout/get_check_out", (p) => items.find((c) => c.check_out_id === p.check_out_id));
    render(
      <NoticeProvider>
        <CheckOutsWindow onClose={() => undefined} />
        <NoticeArea />
      </NoticeProvider>,
    );
    fireEvent.click(await screen.findByText("IMG_1001.jpg"));
    expect(await screen.findByText(/2019-06-14 → 2019-06-15/)).toBeInTheDocument();
    expect(screen.getByText("(disagrees with the archive)")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Check in" }));
    expect(await screen.findByText("Only photos that are still Out can be checked in.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Approve changes" }));
    await waitFor(() => expect(engine.callsTo("checkout/approve_check_in")).toEqual([{ check_out_ids: [1] }]));
    expect(await screen.findByText("Accepted the changes of 1 photo.")).toBeInTheDocument();
  });
});
