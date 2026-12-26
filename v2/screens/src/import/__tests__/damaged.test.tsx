/** CC-103: a damaged file on the photo itself (Details line, thumbnail mark, Issues box Keep / Trash), New import's
 * "Last time: N problems · Show them" and files not imported last time, Import history's full problem text, and the
 * words for an iPhone edited copy kept as its photo's version. */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ImportFile, ImportSession, ImportSource, ImportTotals } from "../../api/types";
import { NoticeArea, NoticeProvider } from "../../state/notices";
import { detail, fakeEngine, photo, type FakeEngine } from "../../test/fakeEngine";
import { ImportWindow } from "../ImportWindow";
import { iphoneWords } from "../result";
import { notImportedWords, skippedBeforeWords } from "../StartImport";
import { IssuesBox } from "../../components/IssuesBox";
import { PhotoCell } from "../../components/PhotoCell";

let engine: FakeEngine;
const page = <T,>(items: T[]) => ({ items, next_cursor: "", total: items.length });
const CUT = "This video is damaged or cut off: part of it is missing. It was copied as it is.";

const TOTALS: ImportTotals = {
  found: 8, added: 5, waiting: 0, already_in_archive: 0, copies_in_import: 0, similar_shots: 0, looks_like_archived: 0,
  filtered: 1, skipped: 0, unpaired: 0, failed: 6, live_clips: 0, rejected: 0, favourites_found: 0, dates_to_check: 2, dates_to_check_waiting: 0,
  iphone_edited_copies: 0, iphone_edits_updated: 0, iphone_edits_to_check: 0,
};

function source(extra: Partial<ImportSource> = {}): ImportSource {
  return { root_id: 1, name: "Damaged", kind: "card", is_reachable: true, last_imported: "2026-12-25T22:00:00", new_photo_count: 0, review_first: false, owner_id: 1, make_album: false, ...extra };
}

function session(extra: Partial<ImportSession> = {}): ImportSession {
  return {
    session_id: "s9", job_id: 7, source_root_id: 1, source_name: "Damaged", started: "2026-12-25T22:00:00", finished: "2026-12-25T22:01:00",
    state: "finished", originals: "copy", review_before_archive: false, speed: "normal", skip_videos: false, totals: TOTALS,
    photos_all_copied: false, safe_to_delete_originals: false, left_out: { count: 0, names: [] }, originals_deleted: 0, originals_deleted_damaged: 0, originals_left: 0, album_id: null, recent_photo_ids: [], ...extra,
  };
}

const file = (extra: Partial<ImportFile>): ImportFile => ({
  file_id: 1, session_id: "s9", file_name: "08 video cut off.mp4", original_folder: "Damaged", media_kind: "video", file_size: 100, status: "Archived", status_time: "",
  photo_id: 5, is_kept: true, keep_reason: "only_copy", own_date_score: null, already_in_archive: false, filter_reason: null, problem: CUT, can_try_again: false, went_to: "No date", exported: null, ...extra,
});

beforeEach(() => {
  localStorage.clear();
  engine = fakeEngine(3);
  engine.on("storage/list_storage_roots", () => page([{ root_id: 1, kind: "archive", name: "Photos A", position: 1, fill_limit_pct: null, status: "active", volume_label: null, located_here: true, used_bytes: 0, free_bytes: 412 * 1024 ** 3, first_year: null, last_year: null }]));
  engine.on("archive/list_waiting_imports", () => page([]));
  engine.on("jobs/list_jobs", () => page([]));
  engine.on("imports/get_import_settings", () => ({ file_endings: [".jpg"], sidecar_extensions: [".xmp"], import_speed: "normal", skipped_folder_names: [] }));
  engine.on("copies/get_photo_filter_settings", () => ({ min_file_size: 51200 }));
  engine.on("settings/get_features", () => [{ feature: "review_before_archive", on: false, name: "Wait for my approval", note: null }]);
  engine.on("imports/list_import_sessions", () => page([session()]));
  engine.on("imports/list_import_files", (p) => page<ImportFile>(p.failed_only ? [file({})] : [file({}), file({ file_id: 2, file_name: "01 good.jpg", problem: null, photo_id: 1 })]));
});
afterEach(() => engine.restore());

describe("New import: last time's problems (CC-103)", () => {
  it("shows them in red and opens that import's record on its Problems list; failed files are not new photos", async () => {
    engine.on("imports/list_import_sources", () => page([source({ not_imported_count: 1, skipped_last_time_count: 49, last_problems: { session_id: "s9", count: 5 } })]));
    engine.on("imports/preview_import", () => ({ sources: [], straight_to_archive: 0, waiting_for_approval: 0, already_imported: 44, skipped: 0, to_import: 0 }));
    render(
      <NoticeProvider>
        <ImportWindow initial="start" onClose={vi.fn()} onShowPhotos={vi.fn()} onOpenUtilities={vi.fn()} />
        <NoticeArea />
      </NoticeProvider>,
    );
    expect(await screen.findByText("Nothing new")).toBeInTheDocument();
    expect(screen.getByText("1 file not imported last time")).toBeInTheDocument();
    expect(screen.getByText("49 skipped last time; checked again with your current settings")).toBeInTheDocument();
    expect(screen.getByText(/Last time: 5 problems/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Show them" }));
    expect(await screen.findByText(CUT)).toBeInTheDocument();
    await waitFor(() => expect(engine.callsTo("imports/list_import_files").at(-1)).toMatchObject({ session_id: "s9", failed_only: true }));
    expect(screen.getByRole("tab", { name: /Problems/ })).toHaveAttribute("aria-selected", "true");
    // the problem is read in full, not cut off behind a tooltip
    const cell = screen.getByText(CUT);
    expect(cell).toHaveClass("iw-why-full");
    expect(cell).not.toHaveAttribute("title");
  });

  it("words", () => {
    expect(notImportedWords(0)).toBe("");
    expect(notImportedWords(null)).toBe("");
    expect(notImportedWords(1)).toBe("1 file not imported last time");
    expect(notImportedWords(3)).toBe("3 files not imported last time");
    expect(skippedBeforeWords(0)).toBe("");
    expect(skippedBeforeWords(2)).toBe("2 skipped last time; checked again with your current settings");
  });
});

describe("A damaged file on the photo (CC-103)", () => {
  it("the thumbnail has its own mark", () => {
    render(<PhotoCell photo={photo(5, { damaged: true })} photoId={5} size="small" selected={false} focused={false} />);
    expect(screen.getByLabelText("Damaged file")).toBeInTheDocument();
  });

  it("the Issues box says what is wrong and keeps it (with Undo) or offers Trash", async () => {
    engine.on("imports/set_damaged_files_kept", () => ({ changed: 1, failed: [] }));
    const onChanged = vi.fn();
    const trash = vi.fn();
    window.addEventListener("pyphoto:trash", trash);
    const d = detail(photo(5, { has_issue: true, damaged: true, media_kind: "video" }), { issues: ["damaged_file"], damage: CUT });
    render(
      <NoticeProvider>
        <IssuesBox detail={d} onChanged={onChanged} onNext={vi.fn()} />
        <NoticeArea />
      </NoticeProvider>,
    );
    const box = screen.getByRole("region", { name: "Issues" });
    expect(within(box).getByText("This file is damaged")).toBeInTheDocument();
    expect(within(box).getByText(/part of it is missing/)).toBeInTheDocument();
    fireEvent.click(within(box).getByRole("button", { name: "Move to Trash…" }));
    expect((trash.mock.calls[0][0] as CustomEvent).detail).toEqual([5]);
    fireEvent.click(within(box).getByRole("button", { name: "Keep it as it is" }));
    await waitFor(() => expect(engine.callsTo("imports/set_damaged_files_kept")).toEqual([{ photo_ids: [5] }]));
    expect(onChanged).toHaveBeenCalled();
    act(() => void fireEvent.keyDown(window, { key: "z", ctrlKey: true })); // Ctrl+Z: the app's undo
    await waitFor(() => expect(engine.callsTo("imports/set_damaged_files_kept")[1]).toEqual({ photo_ids: [5], kept: false }));
    window.removeEventListener("pyphoto:trash", trash);
  });
});

describe("iPhone edited copies (CC-103)", () => {
  it("one kept as its photo's version is never called only used for the edits", () => {
    expect(iphoneWords({ ...TOTALS, iphone_edited_copies: 1, iphone_edited_kept: 1 })).toBe("1 iPhone edited copy, kept as its photo's edited version.");
    expect(iphoneWords({ ...TOTALS, iphone_edited_copies: 3, iphone_edited_kept: 2 })).toBe(
      "2 iPhone edited copies, kept as their photos' edited versions. 1 iPhone edited copy, used for the edits.",
    );
    expect(iphoneWords({ ...TOTALS, iphone_edited_copies: 2 })).toBe("2 iPhone edited copies, used for the edits.");
  });
});
