import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import type { MigrationCheck, MigrationReport } from "../api/types";
import { NoticeArea, NoticeProvider } from "../state/notices";
import { fakeEngine, type FakeEngine } from "../test/fakeEngine";
import { MigrationWindow } from "./MigrationWindow";

const CHECK: MigrationCheck = {
  old_database_name: "PhotoDB.db", old_schema_version: 9, photos: 8, revision_chains: 7, can_start: true, blockers: [],
  tables: [{ table: "UniquePhotos", rows: 8, action: "copy_with_photo_ids" }, { table: "ThumbnailCache", rows: 2, action: "rebuilt" },
    { table: "FavoritesArchive", rows: 1, action: "dropped" }],
};
const REPORT: MigrationReport = {
  job_id: 5, state: "succeeded", finished: "2026-12-16T10:00:00Z", old_database_name: "PhotoDB.db", ok: true,
  tables: [{ table: "UniquePhotos", old_rows: 8, new_rows: 8, action: "copy_with_photo_ids", matches: true },
    { table: "FavoritesArchive", old_rows: 1, new_rows: 0, action: "dropped", matches: true }],
  sample_files: [{ photo_id: 1, root_id: 1, relative_path: "2019/a.jpg", found: true }],
};

let engine: FakeEngine;
beforeEach(() => {
  engine = fakeEngine(1);
});
afterEach(() => engine.restore());

function show() {
  render(
    <NoticeProvider>
      <MigrationWindow onClose={() => undefined} />
      <NoticeArea />
    </NoticeProvider>,
  );
}

describe("migration window", () => {
  it("checks the old database, migrates and shows the report", async () => {
    engine.on("migration/preview_migration", () => CHECK);
    engine.on("migration/start_migration", () => 5);
    engine.on("jobs/get_job", () => ({ job_id: 5, type: "migration", state: "succeeded", progress_done: 40, progress_total: 40,
      message: null, result: { changed: 40, failed: [], report_file: "v2 migration report 5.txt" }, errors: [], created: "",
      started: null, finished: null }));
    engine.on("migration/get_migration_report", () => REPORT);
    show();
    fireEvent.click(screen.getByRole("button", { name: "Start migration" }));
    expect(await screen.findByText(/Choose Check first/)).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Today's database"), { target: { value: "/media/PhotoDB.db" } });
    fireEvent.click(screen.getByRole("button", { name: "Check" }));
    expect(await screen.findByText("Not copied (made again by version 2)")).toBeInTheDocument();
    expect(screen.getByText("Not carried over")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Start migration" }));
    expect(await screen.findByText("Everything matches and every sampled file was found.")).toBeInTheDocument();
    expect(screen.getByText(/v2 migration report 5.txt/)).toBeInTheDocument();
    expect(screen.getAllByText("Not carried over")).toHaveLength(1);           // the report replaces the check
    expect(engine.callsTo("migration/start_migration")).toEqual([{ old_database: "/media/PhotoDB.db" }]);
  });

  it("names the blockers and does not start", async () => {
    engine.on("migration/preview_migration", () => ({ ...CHECK, can_start: false,
      blockers: [{ table: "PendingOperations", rows: 1, message: "Finish the crash recovery in today's app first" }] }));
    show();
    fireEvent.change(screen.getByLabelText("Today's database"), { target: { value: "/media/PhotoDB.db" } });
    fireEvent.click(screen.getByRole("button", { name: "Check" }));
    expect(await screen.findByText(/PendingOperations has 1 row/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Start migration" }));
    await waitFor(() => expect(screen.getByText(/cannot start until the blockers/)).toBeInTheDocument());
    expect(engine.callsTo("migration/start_migration")).toEqual([]);
  });
});
