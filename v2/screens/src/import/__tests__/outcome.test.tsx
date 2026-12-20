/**
 * An import reads only what was picked; Stop says it ends within seconds; and every import that
 * ends says what it came to (nothing found, all already in the archive, the counts). Just imported,
 * when empty, explains itself.
 */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ImportFile, ImportSession, ImportSource, ImportTotals, JobStatus } from "../../api/types";
import { GridEmpty } from "../../components/GridEmpty";
import { NoticeArea, NoticeProvider } from "../../state/notices";
import { FakeError, fakeEngine, type FakeEngine } from "../../test/fakeEngine";
import { ImportWindow, type ImportView } from "../ImportWindow";
import { InterruptedImport } from "../InterruptedImport";
import { JustImportedBanner } from "../JustImportedNote";
import { endingsWords, importOutcome, justImportedWords, originalsNote, moveWords, notYetWords } from "../result";
import { yesThisFolder } from "../../test/folderConfirm";

let engine: FakeEngine;
const page = <T,>(items: T[]) => ({ items, next_cursor: "", total: items.length });
const ENDINGS = [".jpg", ".jpeg", ".heic", ".png", ".mov", ".mp4", ".tif"];

function source(root_id: number, name: string, extra: Partial<ImportSource> = {}): ImportSource {
  return { root_id, name, kind: "folder", is_reachable: true, last_imported: "2026-12-16T10:00:00", new_photo_count: 10, review_first: false, owner_id: 1, make_album: false, ...extra };
}

function totals(extra: Partial<ImportTotals> = {}): ImportTotals {
  return {
    found: 0, added: 0, waiting: 0, already_in_archive: 0, copies_in_import: 0, similar_shots: 0, looks_like_archived: 0,
    filtered: 0, skipped: 0, unpaired: 0, failed: 0, live_clips: 0, rejected: 0, favourites_found: 0, dates_to_check: 0, dates_to_check_waiting: 0,
  iphone_edited_copies: 0, iphone_edits_updated: 0, iphone_edits_to_check: 0, ...extra,
  };
}

function session(extra: Partial<ImportSession> = {}, t: Partial<ImportTotals> = {}): ImportSession {
  return {
    session_id: "s9", job_id: 9, source_root_id: 6, source_name: "Trip duplicates", started: "2026-12-17T02:04:00", finished: "2026-12-17T02:04:01",
    state: "finished", originals: "copy", review_before_archive: false, speed: "normal", skip_videos: false, totals: totals(t),
    photos_all_copied: true, safe_to_delete_originals: true, left_out: { count: 0, names: [] }, originals_deleted: 0, originals_deleted_damaged: 0, originals_left: 0, album_id: null, recent_photo_ids: [], ...extra,
  };
}

function job(extra: Partial<JobStatus> = {}): JobStatus {
  return {
    job_id: 9, type: "import", state: "succeeded", progress_done: 0, progress_total: 0, message: null,
    result: { session_ids: ["s9"] }, errors: [], created: "2026-12-17T02:04:00", started: "2026-12-17T02:04:00", finished: "2026-12-17T02:04:01", ...extra,
  };
}

beforeEach(() => {
  localStorage.clear();
  engine = fakeEngine(3);
  engine.on("storage/list_storage_roots", () => page([{ root_id: 1, kind: "archive", name: "Photos A", position: 1, fill_limit_pct: null, status: "active", volume_label: null, located_here: true, used_bytes: 0, free_bytes: 412 * 1024 ** 3, first_year: null, last_year: null }]));
  engine.on("archive/list_waiting_imports", () => page([]));
  engine.on("jobs/list_jobs", () => page([]));
  engine.on("imports/get_import_settings", () => ({ file_endings: ENDINGS, sidecar_extensions: [".xmp"], import_speed: "normal", skipped_folder_names: [] }));
  engine.on("copies/get_photo_filter_settings", () => ({ min_file_size: 51200 }));
  engine.on("settings/get_features", () => [{ feature: "review_before_archive", on: false, name: "Wait for my approval", note: null }]);
  engine.on("imports/preview_import", (p) => {
    const n = (p.request as { sources: unknown[] }).sources.length;
    return { sources: [], straight_to_archive: 5 * n, waiting_for_approval: 0, already_imported: 0, skipped: 0, to_import: 5 * n };
  });
});
afterEach(() => {
  engine.restore();
  delete (window as unknown as { pyphotoDesktop?: unknown }).pyphotoDesktop;
});

function open(view: ImportView = "start") {
  const onShowPhotos = vi.fn();
  const { unmount } = render(
    <NoticeProvider>
      <ImportWindow initial={view} onClose={vi.fn()} onShowPhotos={onShowPhotos} onOpenUtilities={vi.fn()} />
      <NoticeArea />
    </NoticeProvider>,
  );
  return { onShowPhotos, unmount };
}

describe("an import reads only the folders picked", () => {
  beforeEach(() => {
    // two saved folders, both with photos the window counts as new, as on the operator's computer
    engine.on("imports/list_import_sources", () => page([source(1, "Pictures", { new_photo_count: 1642 }), source(2, "Old phone", { new_photo_count: 12 })]));
  });

  it("opening the window ticks no saved folder", async () => {
    open();
    expect(await screen.findByLabelText("Import from Pictures")).not.toBeChecked();
    expect(screen.getByLabelText("Import from Old phone")).not.toBeChecked();
    expect(screen.getByText(/Only ticked sources are imported/)).toBeInTheDocument();
  });

  it("with a single saved folder that has new photos, that one is ticked", async () => {
    engine.on("imports/list_import_sources", () => page([source(1, "Pictures", { new_photo_count: 4 })]));
    open();
    await waitFor(() => expect(screen.getByLabelText("Import from Pictures")).toBeChecked());
  });

  it("a folder just picked is ticked on its own and is the only one imported", async () => {
    const pickFolder = vi.fn(async () => "/media/drive/Trip duplicates");
    (window as unknown as { pyphotoDesktop: unknown }).pyphotoDesktop = { pickFolder };
    let list = [source(1, "Pictures", { new_photo_count: 1642 }), source(2, "Old phone", { new_photo_count: 12 })];
    engine.on("imports/list_import_sources", () => page(list));
    engine.on("imports/add_import_source", () => {
      list = [...list, source(6, "Trip duplicates", { last_imported: null, new_photo_count: 37 })];
      return list[2];
    });
    engine.on("imports/start_import", () => 9);
    engine.on("jobs/get_job", () => job({ state: "running", result: null, finished: null }));
    open();
    fireEvent.click(await screen.findByLabelText("Import from Pictures")); // ticked by hand before picking
    fireEvent.click(await screen.findByRole("button", { name: /Add folder/ }));
    await yesThisFolder();
    expect(await screen.findByLabelText("Import from Trip duplicates")).toBeChecked();
    expect(screen.getByLabelText("Import from Pictures")).not.toBeChecked();
    expect(screen.getByText(/Only it is ticked: tick a saved source as well/)).toBeInTheDocument();

    fireEvent.click(await screen.findByRole("button", { name: /Import 5 photos/ }));
    await waitFor(() => expect(engine.callsTo("imports/start_import")).toHaveLength(1));
    expect((engine.callsTo("imports/start_import")[0].request as { sources: unknown[] }).sources).toEqual([{ root_id: 6, review_first: false, make_album: false }]);
  });

  it("looking in a saved folder as well is an explicit tick", async () => {
    engine.on("imports/start_import", () => 9);
    engine.on("jobs/get_job", () => job({ state: "running", result: null, finished: null }));
    open();
    fireEvent.click(await screen.findByLabelText("Import from Old phone"));
    fireEvent.click(await screen.findByRole("button", { name: /Import 5 photos/ }));
    await waitFor(() => expect(engine.callsTo("imports/start_import")).toHaveLength(1));
    expect((engine.callsTo("imports/start_import")[0].request as { sources: unknown[] }).sources).toEqual([{ root_id: 2, review_first: false, make_album: false }]);
  });

  it("picking a folder that is already saved ticks it on its own instead of failing", async () => {
    (window as unknown as { pyphotoDesktop: unknown }).pyphotoDesktop = { pickFolder: async () => "/media/drive/Old phone" };
    engine.on("imports/add_import_source", () => {
      throw new FakeError(409, "CONFLICT", "this folder is already a source", { root_id: 2 });
    });
    open();
    fireEvent.click(await screen.findByLabelText("Import from Pictures"));
    fireEvent.click(screen.getByRole("button", { name: /Add folder/ }));
    await yesThisFolder();
    expect(await screen.findByText(/Old phone is already on the list. It is ticked on its own/)).toBeInTheDocument();
    expect(screen.getByLabelText("Import from Old phone")).toBeChecked();
    expect(screen.getByLabelText("Import from Pictures")).not.toBeChecked();
  });
});

describe("what an import came to, in words", () => {
  it("an empty folder: no photos found, and what was looked for", () => {
    const o = importOutcome([session({}, { found: 0 })], "succeeded", ENDINGS);
    expect(o.text).toBe("No photos found in Trip duplicates. Looked for .jpg, .jpeg, .heic, .png, .mov and 2 more, in sub-folders too unless they are skipped.");
    expect(o.show).toBeNull();
    expect(endingsWords([".jpg", ".heic"])).toBe(".jpg and .heic");
  });

  it("all already in the archive", () => {
    const o = importOutcome([session({}, { found: 37, already_in_archive: 37 })], "succeeded", ENDINGS);
    expect(o.text).toBe("37 photos found in Trip duplicates; all 37 are already in your archive. Nothing new to import.");
    expect(o.show).toBe("already");
  });

  it("new, already there and skipped", () => {
    const o = importOutcome([session({}, { found: 40, added: 12, already_in_archive: 25, filtered: 3 })], "succeeded", ENDINGS);
    expect(o.text).toBe("12 new photos imported, 25 already in your archive, 3 left out (small pictures or icons, see What to skip).");
    expect(o.show).toBe("new");
  });

  it("stopped", () => {
    const o = importOutcome([session({ state: "cancelled" }, { found: 1642, already_in_archive: 20 })], "cancelled", ENDINGS);
    expect(o.text).toMatch(/^Import stopped. Nothing new came in before it stopped; 20 already in your archive. Files it had not reached are found again/);
  });

  it("Just imported, empty, says why", () => {
    expect(justImportedWords([session({}, { found: 37, already_in_archive: 37 }), session({ job_id: 8 }, { found: 3, added: 3 })], ENDINGS)).toBe(
      "Your last import added no new photos: the 37 photos it found were all already in the archive.",
    );
    expect(justImportedWords([session({}, { found: 0 })], [".jpg"])).toBe("Your last import added no new photos: no photos were found in Trip duplicates (looked for .jpg).");
    expect(justImportedWords([], ENDINGS)).toMatch(/No import yet/);
  });
});

describe("the originals note", () => {
  it("is safe only when photos were found and the engine says every file has a checked copy", () => {
    expect(originalsNote([session({}, { found: 0 })])).toBe("nothing");
    expect(originalsNote([session({}, { found: 2, skipped: 2 })])).toBe("nothing");        // only files that are not photos
    expect(originalsNote([session({ state: "running", finished: null, photos_all_copied: false, safe_to_delete_originals: false }, { found: 0 })])).toBe("not_yet");
    expect(originalsNote([session({}, { found: 5, added: 5 })])).toBe("safe");
    expect(originalsNote([session({ photos_all_copied: false, safe_to_delete_originals: false }, { found: 5, added: 4, failed: 1 })])).toBe("not_yet");
    // two sources, one of them empty: the photos of the other decide
    expect(originalsNote([session({}, { found: 5, added: 5 }), session({ session_id: "s10" }, { found: 0 })])).toBe("safe");
    expect(originalsNote([])).toBe("not_yet");
  });

  it("is not safe while photos wait for approval, and says why (CC-088)", () => {
    const waits = [session({ state: "waiting_for_approval", photos_all_copied: false, safe_to_delete_originals: false }, { found: 5, waiting: 2, added: 3 })];
    expect(originalsNote(waits)).toBe("not_yet");
    expect(notYetWords(waits)).toBe("2 photos still wait for your approval.");
    expect(notYetWords([session({ photos_all_copied: false, safe_to_delete_originals: false }, { found: 5, added: 3, rejected: 1, failed: 1 })]))
      .toBe("1 photo was rejected, so it is not in the archive; 1 file had a problem.");
  });

  it("a file with no copy is never under a green line: it is named, and all of them can be seen (CC-091)", async () => {
    const kept = session({ safe_to_delete_originals: false, left_out: { count: 7, names: ["tiny.jpg", "a.txt", "b.txt", "c.txt", "Thumbnails/"] } }, { found: 11, added: 4, filtered: 1, skipped: 5 });
    engine.on("imports/list_import_sessions", () => page([kept]));
    engine.on("jobs/list_jobs", () => page([job()]));
    engine.on("imports/list_left_out_files", () => ({
      ...page([{ file_name: "tiny.jpg", original_folder: "/cards/one", why: "filtered" }, { file_name: "c2.txt", original_folder: "/cards/one", why: "not_photo" }]),
      next_cursor: "",
    }));
    for (const view of ["history", "running"] as const) {
      const { unmount } = open(view);
      const words = await screen.findByText(/All your photos are copied/);
      const note = words.closest(".iw-callout")!;
      expect(note).toHaveTextContent("All your photos are copied. Before you delete this folder, keep these files, they have no copy: tiny.jpg, a.txt, b.txt, c.txt, Thumbnails/ and 2 more. See all 7");
      expect(note).not.toHaveClass("green");
      expect(screen.queryByText(/Safe to delete/)).not.toBeInTheDocument();
      fireEvent.click(screen.getByRole("button", { name: "See all 7" }));
      expect(await screen.findByText("c2.txt")).toBeInTheDocument();
      unmount();
    }
  });

  it("Move says exactly what was and was not removed (CC-091)", () => {
    const move = (extra: Partial<ImportSession>, t = { found: 150, added: 137 }) => [session({ originals: "move", safe_to_delete_originals: false, ...extra }, t)];
    expect(moveWords(move({ state: "interrupted", finished: null, originals_deleted: 137, originals_left: 13 }))).toBe(
      "137 originals were already removed, each after its copy in the archive was checked. 13 files were not removed and are still where they were.");
    expect(moveWords(move({ state: "running", finished: null, originals_left: 150 }))).toMatch(/^no original has been removed so far/);
    expect(moveWords(move({ originals_deleted: 3, originals_deleted_damaged: 1 }))).toBe(
      "3 originals were removed, each after its copy in the archive was checked. 1 of them was damaged already; the archive has an exact copy of it.");
    expect(originalsNote(move({ originals_deleted: 150 }))).toBe("moved");
    expect(originalsNote(move({ originals_deleted: 149, originals_left: 1 }))).toBe("move");          // not green: a file is still there
    expect(originalsNote(move({ originals_deleted: 150, left_out: { count: 1, names: ["Old/"] } }))).toBe("move");
  });

  it("the question after an interrupted Move does not say nothing was deleted (CC-091)", async () => {
    engine.on("jobs/list_jobs", () => page([job({ state: "interrupted" })]));
    let s = session({ originals: "move", state: "interrupted", finished: null, originals_deleted: 137, originals_left: 13 });
    engine.on("imports/list_import_sessions", () => page([s, session({ job_id: 1 })]));
    const { unmount } = render(<NoticeProvider><InterruptedImport onShow={() => undefined} /></NoticeProvider>);
    expect(await screen.findByText(/137 originals were already removed.*13 files were not removed.*Carry on goes on with the rest/)).toBeInTheDocument();
    expect(screen.queryByText(/nothing is deleted/i)).not.toBeInTheDocument();
    unmount();
    s = session({ state: "interrupted", finished: null });
    render(<NoticeProvider><InterruptedImport onShow={() => undefined} /></NoticeProvider>);
    expect(await screen.findByText(/Nothing is deleted from your originals/)).toBeInTheDocument();
  });

  it("Import history leaves the note out for an import that found nothing", async () => {
    engine.on("imports/list_import_sessions", () => page([session({}, { found: 0 })]));
    engine.on("imports/list_import_files", () => page([]));
    open("history");
    expect(await screen.findByText("Added to the archive")).toBeInTheDocument();
    expect(screen.queryByText(/Safe to delete the originals/)).not.toBeInTheDocument();
  });
});

describe("a folder the import passed over (CC-089)", () => {
  it("Import anyway says how to import it, not that its type is unknown", async () => {
    engine.on("imports/list_import_sessions", () => page([session({}, { found: 2 })]));
    engine.on("imports/list_import_files", () =>
      page<ImportFile>([{
        file_id: 1, session_id: "s1", file_name: ".thumbnails/", original_folder: "x", media_kind: null, file_size: 0, status: "Skipped", status_time: "",
        photo_id: null, is_kept: false, keep_reason: null, own_date_score: null, already_in_archive: false, filter_reason: null, problem: null, can_try_again: false, went_to: null, exported: null,
      }]));
    open("history");
    fireEvent.click(await screen.findByRole("button", { name: "Import anyway" }));
    expect(await screen.findByText(/add this folder itself in New import/)).toBeInTheDocument();
    expect(screen.queryByText(/not a type the app reads/)).not.toBeInTheDocument();
  });
});

describe("the Running view once the import has ended", () => {
  it("an empty folder says no photos were found", async () => {
    engine.on("jobs/list_jobs", () => page([job()]));
    engine.on("imports/list_import_sessions", () => page([session({}, { found: 0 })]));
    open("running");
    expect(await screen.findByText(/No photos found in Trip duplicates. Looked for .jpg/)).toBeInTheDocument();
  });

  it("an import that found nothing never says it is safe to delete the originals", async () => {
    engine.on("jobs/list_jobs", () => page([job()]));
    // the engine's flag is true for no files at all ("every file has a copy"): the window must not trust it alone
    engine.on("imports/list_import_sessions", () => page([session({ safe_to_delete_originals: true }, { found: 0 })]));
    open("running");
    expect(await screen.findByText(/No photos found in Trip duplicates/)).toBeInTheDocument();
    expect(screen.queryByText(/Safe to delete the originals/)).not.toBeInTheDocument();
    expect(screen.queryByText(/Don't delete the originals yet/)).not.toBeInTheDocument();
  });

  it("says it is safe once photos were found and every one has a checked copy", async () => {
    engine.on("jobs/list_jobs", () => page([job()]));
    engine.on("imports/list_import_sessions", () => page([session({ safe_to_delete_originals: true }, { found: 3, added: 3 })]));
    open("running");
    expect(await screen.findByText(/Safe to delete the originals/)).toBeInTheDocument();
  });

  it("all duplicates: the counts, and Show them opens those archive photos", async () => {
    engine.on("jobs/list_jobs", () => page([job()]));
    engine.on("imports/list_import_sessions", () => page([session({}, { found: 2, already_in_archive: 2 })]));
    const file = (id: number, photo_id: number): ImportFile => ({
      file_id: id, session_id: "s9", file_name: `IMG_${id}.jpg`, original_folder: "x", media_kind: "photo", file_size: 1, status: "NotKept", status_time: "",
      photo_id, is_kept: false, keep_reason: null, own_date_score: null, already_in_archive: true, filter_reason: null, problem: null, can_try_again: false, went_to: null, exported: null,
    });
    engine.on("imports/list_import_files", () => page([file(1, 31), file(2, 32)]));
    const { onShowPhotos } = open("running");
    expect(await screen.findByText(/all 2 are already in your archive. Nothing new to import./)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Show them" }));
    await waitFor(() =>
      expect(onShowPhotos).toHaveBeenCalledWith(
        expect.objectContaining({ root: expect.objectContaining({ items: [{ join: "and", node: { type: "rule", kind: "photo_ids", photo_ids: [31, 32] } }] }) }),
        "Already in your archive",
      ),
    );
    expect(engine.callsTo("imports/list_import_files")[0]).toMatchObject({ session_id: "s9", status: "NotKept" });
  });

  it("while stopping, says it ends within seconds", async () => {
    engine.on("jobs/list_jobs", () => page([job({ state: "cancelling", result: null, finished: null, message: "Pictures: Reading metadata", progress_total: 1642 })]));
    engine.on("jobs/get_job", () => job({ state: "cancelling", result: null, finished: null }));
    engine.on("imports/list_import_sessions", () => page([session({ state: "running", source_name: "Pictures" }, { found: 1642 })]));
    open("running");
    expect(await screen.findByText(/Stopping: the files in hand are finished first, which takes a few seconds/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Stop" }));
    expect(await screen.findByText(/Already stopping: it ends within a few seconds/)).toBeInTheDocument();
  });
});

describe("Just imported, empty", () => {
  it("explains that the last import added nothing new", async () => {
    engine.on("imports/list_import_sessions", () => page([session({}, { found: 37, already_in_archive: 37 })]));
    const onImport = vi.fn();
    render(
      <GridEmpty filtered={false} narrowed title="Just imported" justImported onDisks={vi.fn()} onImport={onImport} onHelp={vi.fn()} onClearFilter={vi.fn()} onAllPhotos={vi.fn()} />,
    );
    expect(await screen.findByText("Your last import added no new photos: the 37 photos it found were all already in the archive.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Import…/ }));
    expect(onImport).toHaveBeenCalled();
  });
});

describe("Just imported, showing earlier imports", () => {
  it("says the last import added nothing, above the photos of earlier imports", async () => {
    engine.on("imports/list_import_sessions", () => page([session({}, { found: 37, already_in_archive: 37 }), session({ job_id: 8, session_id: "s8" }, { found: 60, added: 60 })]));
    render(<JustImportedBanner />);
    expect(await screen.findByText(/^Your last import added no new photos: the 37 photos it found were all already in the archive. The photos below are from your earlier recent imports.$/)).toBeInTheDocument();
  });

  it("says nothing when the last import added photos", async () => {
    engine.on("imports/list_import_sessions", () => page([session({}, { found: 3, added: 3 })]));
    const { container } = render(<JustImportedBanner />);
    await waitFor(() => expect(engine.callsTo("imports/list_import_sessions")).toHaveLength(1));
    await new Promise((r) => setTimeout(r, 20));
    expect(container.textContent).toBe("");
  });
});

describe("Just imported after a stopped import", () => {
  it("says the import was stopped before anything new came in", () => {
    expect(justImportedWords([session({ state: "cancelled", source_name: "Old drive" }, { found: 414 })], ENDINGS)).toBe(
      "Your last import, from Old drive, was stopped before any new photo came in.",
    );
    expect(justImportedWords([session({}, { found: 5, already_in_archive: 3, filtered: 2 })], ENDINGS)).toBe(
      "Your last import added no new photos: of the 5 photos it found in Trip duplicates, 3 already in your archive, 2 left out (small pictures or icons, see What to skip).",
    );
  });
});

describe("iPhone edits in the outcome (CC-058)", () => {
  it("says which photos' iPhone edits were updated and counts the edited copies, not as photos", () => {
    const out = importOutcome([session({}, { found: 4, already_in_archive: 4, iphone_edits_updated: 3, iphone_edited_copies: 2 })], "succeeded", ENDINGS);
    expect(out.text).toContain("all 4 are already in your archive");
    expect(out.text).toContain("Updated iPhone edits on 3 photos already in your archive.");
    expect(out.text).toContain("2 iPhone edited copies, used for the edits.");
  });

  it("points to Needs review when the iPhone and the operator changed the same thing", () => {
    const out = importOutcome([session({}, { found: 1, already_in_archive: 1, iphone_edits_to_check: 1 })], "succeeded", ENDINGS);
    expect(out.text).toContain("1 photo edited both on the iPhone and here: it waits for your choice in Needs review.");
  });
});

describe("the end of an import (N1, N2, F6, CC-089)", () => {
  it("says nothing of the outcome until the last counts are read", async () => {
    let first = true;
    engine.on("imports/list_import_sessions", () => {
      const s = first ? session({ state: "running", finished: null }, { found: 27 }) : session({ state: "waiting_for_approval" }, { found: 27, live_clips: 2, waiting: 25 });
      first = false;
      return page([s]);
    });
    engine.on("jobs/list_jobs", () => page([job()]));
    engine.on("jobs/get_job", () => job());
    engine.on("filewriter/get_pending_writes_summary", () => ({ photos: 0, videos: 0, by_kind: {} }));
    render(
      <NoticeProvider>
        <ImportWindow initial="running" onClose={vi.fn()} onShowPhotos={vi.fn()} onOpenUtilities={vi.fn()} />
        <NoticeArea />
      </NoticeProvider>,
    );
    await waitFor(() => expect(engine.callsTo("imports/list_import_sessions").length).toBeGreaterThan(0));
    expect(screen.queryByText(/Nothing new imported/)).toBeNull();
    const box = await screen.findByRole("status", { name: "What the import came to" }, { timeout: 4000 });
    expect(box).toHaveTextContent("25 new photos waiting for your approval.");
  });

  it("a large import says its details wait for Run now; a Live Photo is one photo", async () => {
    engine.on("imports/list_import_sessions", () => page([session({}, { found: 232, live_clips: 2, added: 230 })]));
    engine.on("jobs/get_job", () => job());
    engine.on("jobs/list_jobs", (p) => page(p.job_type === "write_to_files" ? [] : [job()]));
    engine.on("filewriter/get_pending_writes_summary", () => ({ photos: 230, videos: 0, by_kind: {} }));
    render(
      <NoticeProvider>
        <ImportWindow initial="running" onClose={vi.fn()} onShowPhotos={vi.fn()} onOpenUtilities={vi.fn()} />
      </NoticeProvider>,
    );
    expect(await screen.findByText(/230 photos wait to get their details written into the files/)).toHaveTextContent("Run now");
    expect(importOutcome([session({}, { found: 7, live_clips: 1, already_in_archive: 6 })], "succeeded", ENDINGS).text).toMatch(/^6 photos found .*all 6 are already in your archive/);
  });
});
