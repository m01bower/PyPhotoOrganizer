import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import type { CheckOut, ExportPreview } from "../api/types";
import { NoticeArea, NoticeProvider } from "../state/notices";
import { fakeEngine, photo, type FakeEngine } from "../test/fakeEngine";
import { kindsOf } from "./picture";
import { summarise } from "./summary";
import { CheckOutsWindow } from "./CheckOutsWindow";
import { ExportDialog } from "./ExportDialog";

const page = <T,>(items: T[]) => ({ items, next_cursor: "", total: items.length });

const PREVIEW: ExportPreview = {
  photos: 1,
  files: 2,
  warnings: ["Edits made in Lightroom stay in its catalog"],
  sample: [{ photo_id: 1, image_action: "copy_raw_untouched", sidecars: [{ name: "IMG_1.xmp", action: "updated" }], warnings: [] }],
  images: { copy_raw_untouched: 1 },
  notes: [],
};

function checkOut(id: number, status: CheckOut["status"], extra: Partial<CheckOut> = {}): CheckOut {
  return {
    check_out_id: id, photo: photo(id), status, mode: "enriched", checked_out: "2026-11-20T10:00:00Z",
    checked_in: null, destination_name: "Lightroom out", outcome: null, changes: 0, has_conflict: false, ...extra,
  };
}

let engine: FakeEngine;
beforeEach(() => {
  localStorage.clear();
  engine = fakeEngine(3);
  engine.on("checkout/get_sidecar_formats", () => ["xmp"]);
  engine.on("checkout/preview_export", () => PREVIEW);
});
afterEach(() => engine.restore());

describe("export dialog", () => {
  it("checks out to the typed folder only when ticked, and opens Bring back changes only from the notice", async () => {
    engine.on("checkout/start_export", () => 41);
    engine.on("jobs/get_job", () => ({ job_id: 41, type: "export_photos", state: "succeeded", progress_done: 1, progress_total: 1,
      message: null, result: { changed: 1, failed: [], files: 2 }, errors: [], created: "", started: null, finished: null }));
    let shown: string | undefined | false = false;
    render(
      <NoticeProvider>
        <ExportDialog photoIds={[1]} onClose={() => undefined} onShowCheckOuts={(f) => (shown = f)} />
        <NoticeArea />
      </NoticeProvider>,
    );
    expect(await screen.findByText("Edits made in Lightroom stay in its catalog.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Show each photo" }));
    expect(await screen.findByText("IMG_1.xmp: updated with the app's dates, tags and ratings")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("checkbox", { name: "Edit them in another app and bring the changes back (check out)" }));
    fireEvent.click(screen.getByRole("button", { name: "Check out 1 photo" }));
    expect(await screen.findByText(/Choose the folder|Type the folder/)).toBeInTheDocument();
    expect(engine.callsTo("checkout/start_export")).toEqual([]);
    fireEvent.change(screen.getByLabelText("Folder"), { target: { value: "/media/Photos/Lightroom in" } });
    fireEvent.click(screen.getByRole("button", { name: "Check out 1 photo" }));
    const notice = await screen.findByText("1 photo is checked out to Lightroom in. Bring the changes back when you're done.");
    expect(shown).toBe(false); // nothing opens by itself after a check-out
    fireEvent.click(within(notice.closest(".notice") ?? document.body).getByRole("button", { name: "Bring back changes" }));
    expect(shown).toBe("Lightroom in");
    expect(engine.callsTo("checkout/start_export")).toEqual([
      { photo_ids: [1], destination: "/media/Photos/Lightroom in", mode: "enriched", check_out: true, sidecar_formats: ["xmp"], picture: "edited", upright: false },
    ]);
  });

  it("explains instead of exporting when nothing is selected", async () => {
    render(
      <NoticeProvider>
        <ExportDialog photoIds={[]} onClose={() => undefined} onShowCheckOuts={() => undefined} />
        <NoticeArea />
      </NoticeProvider>,
    );
    fireEvent.click(screen.getByRole("button", { name: "Export 0 photos" }));
    expect(await screen.findByText(/Select the photos to export first/)).toBeInTheDocument();
  });
});

describe("export dialog: the pictures (CC-029)", () => {
  const ORIGINAL = "The original picture goes out, without the edits made in the app";
  const selection = [
    photo(1, { is_edited: true }),
    photo(2, { is_edited: true }),
    photo(3),
    photo(4, { file_name: "IMG_4.CR2", is_edited: true }),
    photo(5, { file_name: "clip.mp4", media_kind: "video" }),
  ];
  beforeEach(() => {
    engine.on("filters/list_photos", () => page(selection));
    engine.on("checkout/preview_export", (p) => ({
      ...PREVIEW,
      photos: 5,
      sample: [1, 2].map((id) => ({ photo_id: id, image_action: p.picture === "original" ? "copy" : "copy_edited", sidecars: [],
        warnings: p.picture === "original" ? [ORIGINAL] : [] })),
      images: p.picture === "original" ? { copy: 5 } : { copy_edited: 2, copy: 3 },
      notes: p.picture === "original" ? [{ text: ORIGINAL, photos: 2 }] : [],
    }));
  });

  const open = () =>
    render(
      <NoticeProvider>
        <ExportDialog photoIds={[1, 2, 3, 4, 5]} onClose={() => undefined} onShowCheckOuts={() => undefined} />
        <NoticeArea />
      </NoticeProvider>,
    );

  it("sends the photos as you see them by default, and says RAW files and videos go as they are", async () => {
    open();
    const edited = await screen.findByRole("radio", { name: "Photos as you see them (with your edits)" });
    expect(edited).toBeChecked();
    expect(screen.getByRole("radio", { name: "The original files, without edits" })).not.toBeChecked();
    expect(await screen.findByText("2 photos are RAW files or videos. They always go out as they are, without edits drawn in.")).toBeInTheDocument();
    await waitFor(() => expect(engine.callsTo("checkout/preview_export").at(-1)?.picture).toBe("edited"));
    expect(screen.queryByText(/have edits/)).toBeNull();
    fireEvent.change(screen.getByLabelText("Folder"), { target: { value: "/media/out" } });
    engine.on("checkout/start_export", () => 41);
    engine.on("jobs/get_job", () => ({ job_id: 41, type: "export_photos", state: "succeeded", progress_done: 1, progress_total: 1,
      message: null, result: { changed: 5, failed: [], files: 5 }, errors: [], created: "", started: null, finished: null }));
    fireEvent.click(screen.getByRole("button", { name: "Export 5 photos" }));
    await waitFor(() => expect(engine.callsTo("checkout/start_export")[0]?.picture).toBe("edited"));
  });

  it("sends the originals when chosen, warns how many have edits, and remembers the choice", async () => {
    const first = open();
    fireEvent.click(await screen.findByRole("radio", { name: "The original files, without edits" }));
    expect(await screen.findByText("2 of them have edits in the app; the edits do not go out.")).toBeInTheDocument();
    await waitFor(() => expect(engine.callsTo("checkout/preview_export").at(-1)?.picture).toBe("original"));
    fireEvent.change(screen.getByLabelText("Folder"), { target: { value: "/media/out" } });
    engine.on("checkout/start_export", () => 41);
    engine.on("jobs/get_job", () => ({ job_id: 41, type: "export_photos", state: "succeeded", progress_done: 1, progress_total: 1,
      message: null, result: { changed: 5, failed: [], files: 5 }, errors: [], created: "", started: null, finished: null }));
    fireEvent.click(screen.getByRole("button", { name: "Export 5 photos" }));
    await waitFor(() => expect(engine.callsTo("checkout/start_export")[0]?.picture).toBe("original"));
    first.unmount();

    open();
    expect(await screen.findByRole("radio", { name: "The original files, without edits" })).toBeChecked();
    await waitFor(() => expect(engine.callsTo("checkout/preview_export").at(-1)?.picture).toBe("original"));
  });

  it("turns photos upright for old photo frames only when ticked, and remembers it (CC-080)", async () => {
    const first = open();
    const box = await screen.findByRole("checkbox", { name: "Turn photos upright for old photo frames" });
    expect(box).not.toBeChecked();
    await waitFor(() => expect(engine.callsTo("checkout/preview_export").at(-1)?.upright).toBe(false));
    fireEvent.click(box);
    await waitFor(() => expect(engine.callsTo("checkout/preview_export").at(-1)?.upright).toBe(true));
    fireEvent.change(screen.getByLabelText("Folder"), { target: { value: "/media/frame" } });
    engine.on("checkout/start_export", () => 41);
    engine.on("jobs/get_job", () => ({ job_id: 41, type: "export_photos", state: "succeeded", progress_done: 1, progress_total: 1,
      message: null, result: { changed: 5, failed: [], files: 5 }, errors: [], created: "", started: null, finished: null }));
    fireEvent.click(screen.getByRole("button", { name: "Export 5 photos" }));
    await waitFor(() => expect(engine.callsTo("checkout/start_export")[0]?.upright).toBe(true));
    first.unmount();

    open();
    expect(await screen.findByRole("checkbox", { name: "Turn photos upright for old photo frames" })).toBeChecked();
    localStorage.removeItem("pyphoto.exportUpright");
  });

  it("counts edited photos apart from RAW files and videos", () => {
    expect(kindsOf(selection)).toEqual({ edited: 2, asIs: 2 });
  });
});

describe("export dialog: the preview in short (CC-048)", () => {
  const ORIGINAL = "The original picture goes out, without the edits made in the app";
  const WAITING = "The date is waiting for review, so it goes out as it was imported";
  const LIGHTROOM = 'Edits made in Lightroom with "Automatically write changes into XMP" off stay in its catalog and cannot come back';
  const ids = [970, 971, 966, 959];
  const names: Record<number, string> = { 970: "Beach 1.jpg", 971: "Beach 2.jpg", 966: "Dog.jpg", 959: "Cake.jpg" };
  const edited = [966, 959];
  let warnings: string[] = [];
  beforeEach(() => {
    warnings = [];
    localStorage.setItem("pyphoto.exportPicture", "original");
    engine.on("filters/list_photos", () => page(ids.map((id) => photo(id, { file_name: names[id], is_edited: edited.includes(id) }))));
    engine.on("checkout/preview_export", () => ({
      photos: 4,
      files: 4,
      warnings,
      sample: ids.map((id) => ({ photo_id: id, image_action: "copy_with_metadata", sidecars: [],
        warnings: edited.includes(id) ? [ORIGINAL, WAITING] : [WAITING] })),
      images: { copy_with_metadata: 4 },
      notes: [{ text: ORIGINAL, photos: 2 }, { text: WAITING, photos: 4 }],
    }));
  });
  const open = () =>
    render(
      <NoticeProvider>
        <ExportDialog photoIds={ids} onClose={() => undefined} onShowCheckOuts={() => undefined} />
        <NoticeArea />
      </NoticeProvider>,
    );

  it("says each outcome once with its count, never a photo's number", async () => {
    open();
    const summary = await screen.findByRole("list", { name: "In short" });
    expect(summary).toHaveTextContent("4 photos go out as their original files, with the app's dates, tags and ratings written in.");
    expect(summary).toHaveTextContent("2 of them have edits in the app; the edits do not go out.");
    expect(summary).toHaveTextContent("4 dates are still waiting for review, so they go out as they were imported.");
    expect(screen.getAllByText(/waiting for review/)).toHaveLength(1);
    const panel = screen.getByRole("complementary", { name: "What the export writes" });
    expect(panel.textContent).not.toMatch(/Lightroom/);
    expect(panel.textContent).not.toMatch(/\b(970|971|966|959)\b/);
  });

  it("lists each photo by thumbnail and name only when asked, with what differs from the summary", async () => {
    open();
    const toggle = await screen.findByRole("button", { name: "Show each photo" });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("list", { name: "Each photo" })).toBeNull();
    fireEvent.click(toggle);
    const each = await screen.findByRole("list", { name: "Each photo" });
    await waitFor(() => expect(each).toHaveTextContent("Dog.jpg"));
    const rows = within(each).getAllByRole("listitem");
    expect(rows).toHaveLength(4);
    expect(rows[0].querySelector("img")).not.toBeNull();
    // the date line is true of every photo, so it is said once above; the edits left out only of Dog and Cake
    expect(within(each).queryByText(/waiting for review/)).toBeNull();
    expect(within(rows[2]).getByText(`${ORIGINAL}.`)).toBeInTheDocument();
    expect(within(rows[0]).getByText("Nothing more than the summary says.")).toBeInTheDocument();
    expect(each.textContent).not.toMatch(/\b(970|971|966|959)\b/);
    fireEvent.click(screen.getByRole("button", { name: "Hide each photo" }));
    expect(screen.queryByRole("list", { name: "Each photo" })).toBeNull();
  });

  it("shows the Lightroom note only when the engine sends it, and names a missing photo by its file", async () => {
    warnings = [LIGHTROOM, "photo 971 was not found"];
    open();
    expect(await screen.findByText(`${LIGHTROOM}.`)).toBeInTheDocument();
    expect(await screen.findByText("Beach 2.jpg is no longer in the archive and left out.")).toBeInTheDocument();
  });

  it("counts from the photos shown when the engine gives no counts", () => {
    const preview: ExportPreview = {
      photos: 2, files: 2, warnings: [],
      sample: [1, 2].map((id) => ({ photo_id: id, image_action: "copy" as const, sidecars: [], warnings: [WAITING] })),
    } as unknown as ExportPreview;
    const lines = summarise({ preview, mode: "original", picture: "original", kinds: null, photos: new Map() }).map((l) => l.text);
    expect(lines).toEqual(["2 photos go out as their original files, exactly as in the archive.",
      "2 dates are still waiting for review, so they go out as they were imported."]);
  });
});

describe("bring back changes (the checked-out photos)", () => {
  it("lists check-outs, shows what came back and keeps the changes of the one in review", async () => {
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
    expect(screen.getByRole("dialog", { name: "Checked-out photos" })).toBeInTheDocument();
    expect(screen.queryByText(/Approve/)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Bring changes back" }));
    expect(await screen.findByText("Only photos that are still out can have their changes brought back.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Keep changes" }));
    await waitFor(() => expect(engine.callsTo("checkout/approve_check_in")).toEqual([{ check_out_ids: [1] }]));
    expect(await screen.findByText("Kept the changes of 1 photo.")).toBeInTheDocument();
  });

  it("is titled with the folder when opened from the notice", async () => {
    engine.on("checkout/list_check_outs", () => page([]));
    render(
      <NoticeProvider>
        <CheckOutsWindow folder="Lightroom in" onClose={() => undefined} />
      </NoticeProvider>,
    );
    expect(await screen.findByRole("dialog", { name: "Checked-out photos in Lightroom in" })).toBeInTheDocument();
  });
});
