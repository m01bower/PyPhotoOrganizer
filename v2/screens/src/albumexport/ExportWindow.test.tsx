import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { AlbumExport, AlbumNode, ExportPlan, GoogleAccount } from "../api/types";
import { NoticeArea, NoticeProvider } from "../state/notices";
import { FakeError, fakeEngine, type FakeEngine } from "../test/fakeEngine";
import { COPIES_ONLY, ExportWindow, MIRROR_WORDS, UPRIGHT_WORDS, noRulesWords, NUMBERED_TEMPLATE, planWords, refreshLines, sinceWords } from "./ExportWindow";

const plan = (p: Partial<ExportPlan> = {}): ExportPlan => ({ add: 0, replace: 0, remove: 0, missing: 0, extra_files: [], left_alone: [], mirror: true, no_rules: null, ...p });
const page = <T,>(items: T[]) => ({ items, next_cursor: "", total: items.length });

function node(album_id: number, name: string, extra: Partial<AlbumNode> = {}): AlbumNode {
  return {
    album_id, name, parent_id: null, membership: "hand_picked", group_by: [], write_tags: true, shared_with: [],
    is_protected: false, is_pinned: false, export_enabled: false, export_shape: "one_folder", target_type: null, owner_id: 1,
    photo_count: 5, photo_count_with_sub_albums: 5, has_children: false, path: [name], ...extra,
  };
}

let state: AlbumExport;
let account: GoogleAccount;
let engine: FakeEngine;

beforeEach(() => {
  state = {
    album_id: 2, enabled: true, target_type: "folder", target_name: "Frame SD card", shape: "one_folder", copy_name_mode: "archive",
    copy_name_template: null, sync_deletions: true, new: 2, changed: 1, gone: 0, exported_count: 4,
    last_refresh: "2026-12-02T20:14:00Z", last_rebuild: null, no_rules: null, upright: false,
  };
  account = { signed_in: false, email: null, expires: null, needs_sign_in_again: false };
  engine = fakeEngine(3);
  engine.on("albums/list_albums", (p) =>
    p.parent_id == null ? page([node(1, "Trips", { has_children: true }), node(4, "Best of")]) : page([node(2, "Kitchen frame", { parent_id: 1, export_enabled: true, target_type: "folder" })]),
  );
  engine.on("albumexport/get_album_export", (p) => ({ ...state, album_id: p.album_id as number }));
  engine.on("albumexport/update_album_export", (p) => {
    const c = p.changes as Record<string, unknown>;
    if (c.folder) state = { ...state, target_name: String(c.folder).split("/").pop() ?? null };
    if (c.target_type === "google_photos") state = { ...state, target_name: "Kitchen frame" };
    state = { ...state, ...(c as Partial<AlbumExport>) };
    return state;
  });
  engine.on("albumexport/preview_copy_names", (p) => ({
    sample: [{ photo_id: 1, copy_name: p.mode === "template" ? "0001_IMG_1001.jpg" : "IMG_1001.jpg" }],
    clashes: 0,
  }));
  engine.on("albumexport/preview_refresh_export", () => plan({ add: 2, replace: 1, mirror: state.sync_deletions }));
  engine.on("albumexport/start_refresh_export", () => 11);
  engine.on("jobs/get_job", () => ({
    job_id: 11, type: "export_album", state: "succeeded", progress_done: 3, progress_total: null, message: null,
    result: { added: 2, replaced: 1, removed: 0, recognised: 4, failed: [], changed: 7 }, errors: [], created: "", started: "", finished: "",
  }));
  engine.on("albumexport/get_google_account", () => account);
});
afterEach(() => engine.restore());

function open() {
  return render(
    <NoticeProvider>
      <ExportWindow onClose={vi.fn()} />
      <NoticeArea />
    </NoticeProvider>,
  );
}

describe("Ctrl+Z in this window (CC-091)", () => {
  it.each([["Keep the tree", "shape", "tree", "one_folder"], [UPRIGHT_WORDS.label, "upright", true, false]])(
    "takes back %s, straight after the click",
    async (label, field, on, was) => {
      open();
      const box = await screen.findByLabelText(new RegExp(label as string));
      box.focus(); // as a click does in a browser
      fireEvent.click(box);
      await waitFor(() => expect(engine.callsTo("albumexport/update_album_export")).toEqual([{ album_id: 2, changes: { [field as string]: on } }]));
      await screen.findByText(/Changed the album's export settings/);
      fireEvent.keyDown(box, { key: "z", ctrlKey: true });
      await waitFor(() => expect(engine.callsTo("albumexport/update_album_export").at(-1)).toEqual({ album_id: 2, changes: { [field as string]: was } }));
      fireEvent.keyDown(box, { key: "z", ctrlKey: true });
      expect(await screen.findByText(/nothing to undo in this window/)).toBeInTheDocument();
    },
  );

  it("a text field keeps its own undo", async () => {
    open();
    fireEvent.click(await screen.findByLabelText(/Keep the tree/));
    await screen.findByText(/Changed the album's export settings/);
    fireEvent.click(screen.getByLabelText(/Own template/));
    fireEvent.keyDown(await screen.findByLabelText("Copy name template"), { key: "z", ctrlKey: true });
    await new Promise((r) => setTimeout(r, 20));
    expect(engine.callsTo("albumexport/update_album_export")).toHaveLength(1);
  });
});

describe("words", () => {
  it("says what changed since the last Refresh and what a Refresh will do", () => {
    expect(sinceWords(state)).toBe("2 new, 1 changed");
    expect(sinceWords({ ...state, new: 0, changed: 0 })).toBe("up to date");
    expect(planWords(plan({ add: 2, remove: 4 }))).toBe("copy 2, remove 4");
    expect(refreshLines(plan({ add: 2, replace: 1, missing: 1, remove: 3, extra_files: ["a.txt"] }), "folder")).toEqual([
      "2 new", "1 replaced", "1 missing, put back", "3 removed (left the album)", "1 file this album didn't make will be removed",
    ]);
    expect(refreshLines(plan({ add: 2, mirror: false }), "folder")).toEqual(["2 new", "0 replaced"]);
    expect(refreshLines(plan({ add: 1, remove: 2 }), "google_photos")).toEqual(["1 new", "0 replaced", "2 removed (left the album)"]);
  });
});

describe("Export to a photo frame", () => {
  it("opens on the exporting album with its counts, and Refresh previews before it copies", async () => {
    open();
    expect(await screen.findByText("2 new, 1 changed")).toBeTruthy();
    expect(screen.getAllByText(/Frame SD card/).length).toBeGreaterThan(0);
    fireEvent.click(screen.getByRole("button", { name: /Refresh$/ }));
    const dialog = await screen.findByRole("dialog", { name: "Refresh the copies" });
    expect(within(dialog).getByText("2 new")).toBeTruthy();
    expect(within(dialog).getByText("1 replaced")).toBeTruthy();
    expect(engine.callsTo("albumexport/start_refresh_export")).toHaveLength(0);
    fireEvent.click(within(dialog).getByRole("button", { name: "Refresh" }));
    expect(await screen.findByText(/Refresh: 2 copied, 1 replaced, 0 removed, 4 already there/)).toBeTruthy();
    expect(engine.callsTo("albumexport/start_refresh_export")).toEqual([{ album_id: 2 }]);
  });

  it("with the folder kept like the album, lists every file it would remove and removes nothing until confirmed", async () => {
    const extras = Array.from({ length: 30 }, (_, i) => `Old trip/IMG_${1000 + i}.JPG`);
    engine.on("albumexport/preview_refresh_export", () =>
      plan({ add: 2, missing: 1, remove: 1, extra_files: ["notes.txt", ...extras], left_alone: [{ path: ".DS_Store", why: "system" }, { path: "linked", why: "link" }] }),
    );
    open();
    await screen.findByText("2 new, 1 changed");
    fireEvent.click(screen.getByRole("button", { name: /Refresh$/ }));
    const dialog = await screen.findByRole("dialog", { name: "Refresh the copies" });
    expect(within(dialog).getByText("Keep the folder exactly like the album.")).toBeTruthy();
    expect(within(dialog).getByText("1 missing, put back")).toBeTruthy();
    expect(within(dialog).getByText("1 removed (left the album)")).toBeTruthy();
    expect(within(dialog).getByText("31 files this album didn't make will be removed")).toBeTruthy();
    const list = within(dialog).getByRole("list", { name: "Files that will be removed" });
    expect(within(list).getAllByRole("listitem")).toHaveLength(31);
    expect(within(list).getByText("Old trip/IMG_1029.JPG")).toBeTruthy();
    const left = within(dialog).getByRole("list", { name: "Files left alone" });
    expect(within(left).getByText(".DS_Store")).toBeTruthy();
    expect(within(dialog).getByText(/Files the computer makes \(such as .DS_Store/)).toBeTruthy();
    // Cancel: nothing starts
    fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(engine.callsTo("albumexport/start_refresh_export")).toHaveLength(0);
    fireEvent.click(screen.getByRole("button", { name: /Refresh$/ }));
    const again = await screen.findByRole("dialog", { name: "Refresh the copies" });
    fireEvent.click(within(again).getByRole("button", { name: "Refresh and remove 31 files" }));
    await waitFor(() => expect(engine.callsTo("albumexport/start_refresh_export")).toEqual([{ album_id: 2, remove_files: ["notes.txt", ...extras] }]));
  });

  it("with copies only, says files already in the folder are left as they are and removes nothing", async () => {
    state = { ...state, sync_deletions: false };
    open();
    await screen.findByText("2 new, 1 changed");
    expect(screen.getByLabelText(MIRROR_WORDS.label)).toHaveProperty("checked", false);
    fireEvent.click(screen.getByRole("button", { name: /Refresh$/ }));
    const dialog = await screen.findByRole("dialog", { name: "Refresh the copies" });
    expect(within(dialog).getByText(COPIES_ONLY)).toBeTruthy();
    expect(within(dialog).queryByText(/missing, put back/)).toBeNull();
    expect(within(dialog).queryByRole("list", { name: "Files that will be removed" })).toBeNull();
    fireEvent.click(within(dialog).getByRole("button", { name: "Refresh" }));
    await waitFor(() => expect(engine.callsTo("albumexport/start_refresh_export")).toEqual([{ album_id: 2 }]));
  });

  it("names the setting plainly and saves it as sync deletions", async () => {
    open();
    await screen.findByText("2 new, 1 changed");
    expect(screen.getByText(MIRROR_WORDS.on)).toBeTruthy();
    expect(screen.getByText(MIRROR_WORDS.off)).toBeTruthy();
    fireEvent.click(screen.getByLabelText(MIRROR_WORDS.label));
    await waitFor(() => expect(engine.callsTo("albumexport/update_album_export")).toContainEqual({ album_id: 2, changes: { sync_deletions: false } }));
  });

  it("turns photos upright for old photo frames only when ticked (CC-080)", async () => {
    open();
    await screen.findByText("2 new, 1 changed");
    const box = screen.getByLabelText(UPRIGHT_WORDS.label);
    expect(box).not.toBeChecked();
    fireEvent.click(box);
    await waitFor(() => expect(engine.callsTo("albumexport/update_album_export")).toContainEqual({ album_id: 2, changes: { upright: true } }));
    await waitFor(() => expect(screen.getByLabelText(UPRIGHT_WORDS.label)).toBeChecked());
  });

  it("for a Google Photos album, says missing photos are put back and others are left alone", async () => {
    state = { ...state, target_type: "google_photos", target_name: "Kitchen frame" };
    open();
    await screen.findByText("2 new, 1 changed");
    fireEvent.click(screen.getByRole("button", { name: /Refresh$/ }));
    const dialog = await screen.findByRole("dialog", { name: "Refresh the copies" });
    expect(within(dialog).getByText(/Google Photos does not let the app remove them/)).toBeTruthy();
    expect(within(dialog).queryByText(/missing, put back/)).toBeNull();
  });

  it("saves names and shape at once, and shows the names copies would get", async () => {
    open();
    await screen.findByText("2 new, 1 changed");
    fireEvent.click(screen.getByLabelText(/Numbered in order/));
    await waitFor(() =>
      expect(engine.callsTo("albumexport/update_album_export")).toContainEqual({
        album_id: 2,
        changes: { copy_name_mode: "template", copy_name_template: NUMBERED_TEMPLATE },
      }),
    );
    expect(await screen.findByText(/0001_IMG_1001.jpg/)).toBeTruthy();
    fireEvent.click(screen.getByLabelText(/Keep the tree/));
    await waitFor(() => expect(engine.callsTo("albumexport/update_album_export")).toContainEqual({ album_id: 2, changes: { shape: "tree" } }));
  });

  it("asks for a typed folder in a browser, and explains an engine refusal", async () => {
    engine.on("albumexport/get_album_export", (p) => ({ ...state, album_id: p.album_id as number, enabled: false, target_type: null, target_name: null }));
    engine.on("albumexport/update_album_export", () => {
      throw new FakeError(400, "INVALID_INPUT", "folder: choose a folder (an absolute place on disk) with the folder picker");
    });
    open();
    fireEvent.click(await screen.findByRole("radio", { name: "Folder" }));
    const dialog = await screen.findByRole("dialog", { name: "Where the copies go" });
    fireEvent.change(within(dialog).getByLabelText("Folder"), { target: { value: "relative" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Use this folder" }));
    expect(await screen.findByText(/absolute place on disk/)).toBeTruthy();
  });

  it("Google Photos: says when the feature is off, and signs in with the code Google hands back", async () => {
    engine.on("albumexport/get_google_account", () => {
      throw new FakeError(409, "NOT_AVAILABLE", "off");
    });
    state = { ...state, target_type: "google_photos", target_name: "Kitchen frame" };
    const view = open();
    expect(await screen.findByText(/Turn on Google Photos export/)).toBeTruthy();
    view.unmount();

    engine.on("albumexport/get_google_account", () => account);
    engine.on("albumexport/create_google_sign_in", () => ({ auth_url: "https://accounts.example.test/auth", state: "s1", expires: "" }));
    engine.on("albumexport/set_google_sign_in_code", (p) => {
      expect(p).toEqual({ state: "s1", code: "4/abc" });
      account = { signed_in: true, email: "me@example.com", expires: null, needs_sign_in_again: false };
      return account;
    });
    const openWindow = vi.spyOn(window, "open").mockReturnValue(null);
    open();
    fireEvent.click(await screen.findByRole("button", { name: /Sign in with Google/ }));
    expect(await screen.findByLabelText("Code from Google")).toBeTruthy();
    expect(openWindow).toHaveBeenCalledWith("https://accounts.example.test/auth", "_blank", "noopener");
    fireEvent.change(screen.getByLabelText("Code from Google"), { target: { value: "4/abc" } });
    fireEvent.click(screen.getByRole("button", { name: "Finish signing in" }));
    expect(await screen.findByText(/Signed in as me@example.com/)).toBeTruthy();
    openWindow.mockRestore();
  });
});

describe("a smart album with no rules (D-47, CC-042)", () => {
  const all = { photos: 2310, bytes: Math.round(9.4 * 1024 ** 3) };
  const words = "This smart album has no rules, so it holds all 2,310 photos (9.4 GB). Add a rule first if you only want some.";

  it("says plainly what it holds", () => {
    expect(noRulesWords(all)).toBe(words);
    expect(noRulesWords({ photos: 1, bytes: 2 * 1024 ** 2 })).toBe("This smart album has no rules, so it holds all 1 photo (2.0 MB). Add a rule first if you only want some.");
  });

  it("warns by the settings, in the Refresh preview and before Rebuild, and both still go ahead", async () => {
    state = { ...state, no_rules: all };
    engine.on("albumexport/preview_refresh_export", () => plan({ add: 2310, no_rules: all }));
    engine.on("albumexport/preview_rebuild_export", () => plan({ add: 2310, mirror: false, no_rules: all }));
    engine.on("albumexport/start_rebuild_export", () => 11);
    open();
    expect(await screen.findByText(words)).toBeTruthy();                        // by the target and the sync setting
    fireEvent.click(screen.getByRole("button", { name: /Refresh$/ }));
    const dialog = await screen.findByRole("dialog", { name: "Refresh the copies" });
    expect(within(dialog).getByText(words)).toBeTruthy();
    fireEvent.click(within(dialog).getByRole("button", { name: "Refresh" }));
    await waitFor(() => expect(engine.callsTo("albumexport/start_refresh_export")).toEqual([{ album_id: 2 }]));
    fireEvent.click(screen.getByRole("button", { name: "Rebuild" }));
    const rebuild = await screen.findByRole("dialog", { name: "Rebuild the copies" });
    expect(within(rebuild).getByText(words)).toBeTruthy();
    fireEvent.click(within(rebuild).getByRole("button", { name: "Rebuild" }));
    await waitFor(() => expect(engine.callsTo("albumexport/start_rebuild_export")).toEqual([{ album_id: 2 }]));
  });

  it("says nothing for an album with rules", async () => {
    open();
    await screen.findByText("2 new, 1 changed");
    expect(screen.queryByText(/has no rules/)).toBeNull();
  });
});
