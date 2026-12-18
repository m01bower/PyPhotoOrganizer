/**
 * Show last export folder (CC-061): "Last export: <folder> · Show folder" stays in the Export window and in
 * Utilities, after the notice has faded and in a later session. The page passes no path: the desktop asks the
 * engine and opens the folder only if it is there.
 */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { LastExport, Utility } from "../api/types";
import { NoticeArea, NoticeProvider } from "../state/notices";
import { fakeEngine, type FakeEngine } from "../test/fakeEngine";
import { UtilitiesWindow } from "../utilities/UtilitiesWindow";
import { ExportDialog } from "./ExportDialog";
import { LastExportLine } from "./LastExport";

const LAST: LastExport = { exported: "2026-12-17T15:20:00Z", destination_name: "Lightroom in", photos: 12, folder: "/media/Photos/Lightroom in", exists: true };
const page = <T,>(items: T[]) => ({ items, next_cursor: "", total: items.length });

let engine: FakeEngine;
beforeEach(() => {
  engine = fakeEngine(3);
  engine.on("checkout/get_last_export", () => LAST);
  engine.on("checkout/get_sidecar_formats", () => ["xmp"]);
  engine.on("checkout/preview_export", () => ({ photos: 1, files: 2, warnings: [], images: { copy: 1 }, notes: [], sample: [] }));
});
afterEach(() => {
  engine.restore();
  delete (window as unknown as { pyphotoDesktop?: unknown }).pyphotoDesktop;
});

function desktop(answer: { ok: boolean; reason?: string }) {
  const showLastExportFolder = vi.fn(async () => answer);
  (window as unknown as { pyphotoDesktop: unknown }).pyphotoDesktop = { showLastExportFolder };
  return showLastExportFolder;
}

function line() {
  render(
    <NoticeProvider>
      <LastExportLine />
      <NoticeArea />
    </NoticeProvider>,
  );
  return screen.findByRole("note", { name: "Last export" });
}

describe("Show last export folder", () => {
  it("the Export window says where the last export went, with Show folder", async () => {
    const show = desktop({ ok: true });
    render(
      <NoticeProvider>
        <ExportDialog photoIds={[1]} onClose={() => undefined} onShowCheckOuts={() => undefined} />
      </NoticeProvider>,
    );
    const note = await screen.findByRole("note", { name: "Last export" });
    expect(note).toHaveTextContent("Last export: Lightroom in");
    expect(note).toHaveTextContent("12 photos");
    fireEvent.click(within(note).getByRole("button", { name: "Show folder" }));
    await waitFor(() => expect(show).toHaveBeenCalledTimes(1));
    expect(show).toHaveBeenCalledWith(); // no path from the page
  });

  it("says why when the folder is not there, and what to do in a browser", async () => {
    desktop({ ok: false, reason: "missing" });
    const note = await line();
    fireEvent.click(within(note).getByRole("button", { name: "Show folder" }));
    expect(await screen.findByText(/Lightroom in is not there now/)).toBeInTheDocument();
    delete (window as unknown as { pyphotoDesktop?: unknown }).pyphotoDesktop;
    fireEvent.click(within(note).getByRole("button", { name: "Show folder" }));
    expect(await screen.findByText(/needs the desktop app. The photos are in \/media\/Photos\/Lightroom in/)).toBeInTheDocument();
  });

  it("shows nothing when nothing was ever exported", async () => {
    engine.on("checkout/get_last_export", () => null);
    render(
      <NoticeProvider>
        <LastExportLine />
      </NoticeProvider>,
    );
    await waitFor(() => expect(engine.callsTo("checkout/get_last_export")).toHaveLength(1));
    expect(screen.queryByRole("note", { name: "Last export" })).toBeNull();
  });

  it("Utilities › Refresh all exports shows it too", async () => {
    const show = desktop({ ok: true });
    const util: Utility = {
      utility: "refresh_all_exports", name: "Refresh all exports", group: "Export and backup", description: "Refreshes every exported album.",
      owner: "L1", can_run: true, can_schedule: false, has_preview: true, feature: null, last_job_id: null, last_run: null, last_state: null, found_problems: false,
    };
    engine.on("utilities/list_utilities", () => page([util]));
    engine.on("utilities/list_schedules", () => page([]));
    engine.on("utilities/get_scheduler_status", () => ({ running: false, last_seen: null, running_job_id: null, waiting: [] }));
    engine.on("albumexport/list_exported_albums", () => page([]));
    render(
      <NoticeProvider>
        <UtilitiesWindow start="refresh_all_exports" onOpenImportHistory={() => undefined} onClose={() => undefined} />
      </NoticeProvider>,
    );
    const note = await screen.findByRole("note", { name: "Last export" });
    fireEvent.click(within(note).getByRole("button", { name: "Show folder" }));
    await waitFor(() => expect(show).toHaveBeenCalledTimes(1));
  });
});
