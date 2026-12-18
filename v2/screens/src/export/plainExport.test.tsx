/**
 * Export is a plain copy unless the operator chooses to check out (operator, 2026-12-17: "what if I
 * just want a copy … then it goes to another window that says Approve changes"). From the whole app:
 * right-click › Export… opens unticked, the button says Export, a plain export ends with a notice and
 * Show folder and never opens Bring back changes; a check-out is never kept for the next export, and
 * Bring back changes opens only from the notice (or the Import tab).
 */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import type { ExportPreview } from "../api/types";
import { fakeEngine, type FakeEngine } from "../test/fakeEngine";
import { folderName } from "./folder";

const CHECK_OUT = "Edit them in another app and bring the changes back (check out)";
const PREVIEW: ExportPreview = {
  photos: 1, files: 2, warnings: [], images: { copy_with_metadata: 1 }, notes: [],
  sample: [{ photo_id: 1, image_action: "copy_with_metadata", sidecars: [], warnings: [] }],
};

let engine: FakeEngine;
beforeEach(() => {
  localStorage.clear();
  engine = fakeEngine(3);
  engine.on("checkout/get_sidecar_formats", () => ["xmp"]);
  engine.on("checkout/preview_export", () => PREVIEW);
  engine.on("checkout/start_export", () => 41);
  engine.on("checkout/list_check_outs", () => ({ items: [], next_cursor: "", total: 0 }));
  engine.on("jobs/get_job", (p) => ({ job_id: p.job_id, type: "export_photos", state: "succeeded", progress_done: 1, progress_total: 1,
    message: null, result: { changed: 1, failed: [], files: 2 }, errors: [], created: "", started: null, finished: null }));
});
afterEach(() => {
  engine.restore();
  delete (window as unknown as { pyphotoDesktop?: unknown }).pyphotoDesktop;
});

const cell = (n: number) => screen.getByRole("gridcell", { name: new RegExp(`IMG_100${n}`) });
async function rightClickExport(n = 1) {
  fireEvent.contextMenu(cell(n));
  fireEvent.click(within(document.querySelector(".popover.context") as HTMLElement).getByRole("button", { name: /^Export…/ }));
  return screen.findByRole("dialog", { name: /^Export 1 photo/ });
}
async function start() {
  render(<App />);
  await screen.findByRole("gridcell", { name: /IMG_1001/ });
}
const exportTo = async (dialog: HTMLElement, folder: string, button: string) => {
  fireEvent.change(within(dialog).getByLabelText("Folder"), { target: { value: folder } });
  fireEvent.click(within(dialog).getByRole("button", { name: button }));
  await waitFor(() => expect(screen.queryByRole("dialog", { name: /^Export/ })).toBeNull());
};

describe("Export is a plain copy by default", () => {
  it("opens from right-click with the check-out not ticked, tucked under More, and the button saying Export", async () => {
    await start();
    const dialog = await rightClickExport();
    expect(within(dialog).getByRole("button", { name: "Export 1 photo" })).toBeInTheDocument();
    expect(within(dialog).queryByRole("button", { name: /^Check out/ })).toBeNull();
    // the check-out is a separate choice: hidden until More is opened, and never ticked at the start
    expect(within(dialog).queryByRole("checkbox", { name: CHECK_OUT })).toBeNull();
    const more = within(dialog).getByRole("button", { name: "More: edit in another app" });
    expect(more).toHaveAttribute("aria-expanded", "false");
    // a plain export never talks of checking out or in
    expect(dialog.textContent).not.toMatch(/check(ed|ing)? ?(out|in)\b/i);
    fireEvent.click(more);
    const box = within(dialog).getByRole("checkbox", { name: CHECK_OUT });
    expect(box).not.toBeChecked();
    expect(within(dialog).getByText(/When you have finished editing, choose Bring back/)).toBeInTheDocument();
    fireEvent.click(box);
    expect(within(dialog).getByRole("button", { name: "Check out 1 photo" })).toBeInTheDocument();
    fireEvent.click(box);
    expect(within(dialog).getByRole("button", { name: "Export 1 photo" })).toBeInTheDocument();
  });

  it("exports a plain copy, says where with Show folder, and never opens Bring back changes", async () => {
    const showPickedFolder = vi.fn(async () => true);
    (window as unknown as { pyphotoDesktop: unknown }).pyphotoDesktop = { showPickedFolder };
    await start();
    await exportTo(await rightClickExport(), "/media/Photos/For Mum", "Export 1 photo");
    expect(engine.callsTo("checkout/start_export")[0]).toMatchObject({ check_out: false, destination: "/media/Photos/For Mum" });
    const notice = (await screen.findByText("Exported 1 photo to For Mum.")).closest(".notice") as HTMLElement;
    expect(screen.queryByRole("dialog", { name: /Bring back changes/ })).toBeNull();
    expect(within(notice).queryByRole("button", { name: "Bring back changes" })).toBeNull();
    fireEvent.click(within(notice).getByRole("button", { name: "Show folder" }));
    await waitFor(() => expect(showPickedFolder).toHaveBeenCalledWith("/media/Photos/For Mum"));
    // nothing opens later either
    await act(() => new Promise((r) => setTimeout(r, 50)));
    expect(screen.queryByRole("dialog", { name: /Bring back changes/ })).toBeNull();
    expect(engine.callsTo("checkout/list_check_outs")).toEqual([]);
  });

  it("explains Show folder in a browser, where no folder can be opened", async () => {
    await start();
    await exportTo(await rightClickExport(), "/media/Photos/For Mum", "Export 1 photo");
    const notice = (await screen.findByText("Exported 1 photo to For Mum.")).closest(".notice") as HTMLElement;
    fireEvent.click(within(notice).getByRole("button", { name: "Show folder" }));
    expect(await screen.findByText("Opening a folder needs the desktop app. The photos are in For Mum.")).toBeInTheDocument();
  });

  it("does not keep a check-out for the next export, and opens Bring back changes only from its notice", async () => {
    await start();
    let dialog = await rightClickExport();
    fireEvent.click(within(dialog).getByRole("button", { name: "More: edit in another app" }));
    fireEvent.click(within(dialog).getByRole("checkbox", { name: CHECK_OUT }));
    await exportTo(dialog, "/media/Photos/Lightroom in", "Check out 1 photo");
    expect(engine.callsTo("checkout/start_export")[0]).toMatchObject({ check_out: true });
    const text = await screen.findByText("1 photo is checked out to Lightroom in. Bring the changes back when you're done.");
    // a gentle notice; the review is not opened by itself
    await act(() => new Promise((r) => setTimeout(r, 50)));
    expect(screen.queryByRole("dialog", { name: /Bring back changes/ })).toBeNull();

    // the next export starts plain again
    dialog = await rightClickExport(2);
    expect(within(dialog).getByRole("button", { name: "Export 1 photo" })).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "More: edit in another app" })).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(within(dialog).getByRole("button", { name: "More: edit in another app" }));
    expect(within(dialog).getByRole("checkbox", { name: CHECK_OUT })).not.toBeChecked();
    fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));

    fireEvent.click(within(text.closest(".notice") as HTMLElement).getByRole("button", { name: "Bring back changes" }));
    expect(await screen.findByRole("dialog", { name: "Bring back changes from Lightroom in" })).toBeInTheDocument();
  });

  it("names the folder by its last part only", () => {
    expect(folderName("/media/Photos/Lightroom in/")).toBe("Lightroom in");
    expect(folderName("C:\\Photos\\For Mum")).toBe("For Mum");
  });
});
